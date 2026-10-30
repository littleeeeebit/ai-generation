"""Prompt expansion by an LLM, for images (Anima tags) and for video (a motion paragraph for Wan):
Gemini through its OpenAI-compatible endpoint, DeepSeek through its own (api.deepseek.com, the
same openai client), or a local model
through Ollama's native /api/chat (only it takes keep_alive). The local model runs on the GPU while
Anima waits in system RAM (ModelRegistry.offload), and is unloaded as soon as it answers.
All answer the same schema, so everything after the call is shared.

Logs carry provider, model, latency and token counts, never the idea, the prompt or the key.
"""

import json
import logging
import os
import re
import time
import urllib.error
import urllib.request
from typing import Literal

import openai
from pydantic import BaseModel, ValidationError

from studio.engine.tags import RATINGS, normalise, render

# The only models a request may name (LOCAL_MODELS: uncensored builds only), kept in settings so
# the settings screen offers the same list.
from studio.settings import DEEPSEEK_MODELS, DEEPSEEK_OUTPUT, LOCAL_MODELS, MODELS, Settings

log = logging.getLogger(__name__)

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
DEEPSEEK_URL = "https://api.deepseek.com"
# The hosted providers: their key variables and the names messages use.
KEYS = {"gemini": "GEMINI_API_KEY", "deepseek": "DEEPSEEK_API_KEY"}
NAMES = {"gemini": "Gemini", "deepseek": "DeepSeek"}
# Seconds one hosted call may take. DeepSeek wrote a 4-page panel script (3080 tokens) in 16 s,
# about 190 tokens/s (2026-10-28): 60 s would cut a 16-page one (~12K tokens), 300 s holds ~57K.
TIMEOUTS = {"gemini": 60, "deepseek": 300}
# No safety settings are sent: the OpenAI-compatible endpoint rejects them in every form
# (measured 2026-09-25), and Google documents the default block threshold as Off for Gemini 2.5
# and 3 models, the lowest level there is.
# DeepSeek answers response_format json_schema with HTTP 400 "This response_format type is
# unavailable now" (measured 2026-10-28): it runs JSON Output mode, the schema rides in the system
# message (its docs ask for the word json and the shape), and pydantic checks the answer as it
# checks Ollama's. Thinking is off: the default high effort is slow for a tag list.
JSON_REPLY = "\nReply with one JSON object that validates against this JSON schema:\n{schema}\n"
HANGUL = re.compile("[가-힣]")
# Local calls never go through a proxy set for the dictionary tool.
_direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))

INSTRUCTIONS = """\
You expand an image idea into prompts for Anima, an anime image model trained on Danbooru tags \
mixed with natural-language captions. Fill the slots of the schema; code writes them out in \
Anima's tag order, so put each tag in the slot it belongs to.

For each variant return:
- rating: exactly one of safe, sensitive, nsfw, explicit, matching the idea.
- kind: "instruction" when the idea is a request about how to draw rather than a picture of a \
scene: it asks to draw, generate or make the character, or to change or randomise a part (the \
outfit, the pose, the setting), and says little about the scene ("draw her in a random outfit", \
"make one with a random hairstyle", "a summer version", "another pose"). "description" \
when it describes what is in the picture, even when it begins with "draw".
- subjects: one per person or character in the picture, the main one first; empty when there is \
none. Each subject has:
  - count: its count tag, 1girl, 1boy or 1other; no humans for an animal or thing in a picture \
with no people.
  - character: its Danbooru character tag, e.g. "hatsune miku", "rem (re:zero)"; null for an \
unnamed person.
  - series: the copyright tag of that character, e.g. "vocaloid", "re:zero kara hajimeru isekai \
seikatsu"; null when character is null.
  - appearance: many tags of its body: hair, eyes, skin, build (long hair, twintails, blue eyes, \
dark skin, large breasts, pointy ears).
  - clothing: what it wears and carries (school uniform, white dress, thighhighs, hair ribbon, \
holding sword).
  - expression_pose: its expression, pose and action (smile, blush, looking at viewer, sitting, \
arms up).
- composition: camera and framing (cinematic composition, dynamic angle, from above, cowboy shot, \
upper body, close-up).
- setting: the background and place (outdoors, classroom, city, forest, beach, night sky). Always \
give the background.
- lighting: a few tags of light and weather (sunlight, backlighting, sunset, dim lighting, light \
rays, rain); empty when nothing calls for one.
- caption: for an instruction, at most one short clause naming what changed; for a description, \
two or three English sentences describing the scene in natural language.

Rules:
- English only, whatever language the idea is written in.
- Every slot holds only tags that exist on Danbooru, written as Danbooru writes them. Leave a \
slot short or empty rather than invent a phrase (warm light, fair skin, slender, medium shot are \
not tags): what no tag says belongs in the caption.
- Tags are lowercase Danbooru tags with spaces. No weights like (tag:1.2), no escaped \
parentheses, no artist names, no @, no quality, score, year or meta tags (masterpiece, best \
quality, highres, absurdres, score_7, year 2025): those belong to the user.
- The locked tags are the user's own and are placed before yours. Fit every variant to them and \
do not repeat them.
- A character sheet is one of the user's characters: give it a subject, in the sheets' order \
before any other subject. Its identity tags (character, series, hair, eyes, body) are fixed and \
written by code: do not repeat them and never contradict them. Its replaceable tags (clothing, \
pose, setting) are kept, each copied into its slot, unless the idea asks for something else. When \
it asks for other clothes (a random outfit, a costume, swimwear), choose a concrete outfit \
yourself and write its tags into clothing (serafuku, pleated skirt, loafers; a kimono; a maid \
dress), never leaving clothing empty, and leave the sheet's clothing out; the same for a pose or \
a setting the idea changes.
- Every variant keeps the idea. Variants differ from each other in composition, pose, camera, \
background or lighting; where the idea asks for a random choice, each variant picks differently.
"""

# Per video model. Distilled Wan drifts toward slow, floating motion, so the prompt asks for
# visible motion and a pace word.
VIDEO_INSTRUCTIONS = {
    "wan": """\
You write the prompt for Wan 2.2, an image-to-video model. The image is the first frame of the \
clip; your prompt says what happens in the next five seconds.

Return one English paragraph of two to four sentences, in this order: the subject, the action, \
how it moves, the camera move, the pace.

Rules:
- English only, whatever language the idea is written in. Natural sentences: no tags, no lists, \
no weights like (word:1.2).
- Describe visible motion: what moves, in which direction, how far. Name a clear pace with words \
such as quickly, snaps, whips, bursts, darts; this model tends toward slow motion.
- Keep the subject, the outfit and the setting of the source. Do not describe the whole picture \
again, only what changes.
- Name one camera move (static shot, slow push in, pan left, orbit, handheld), or say the camera \
is still.
""",
    # H3 makes the sound in the same pass and speaks 11 languages, so dialogue stays as written.
    "h3": """\
You write the prompt for MiniMax H3, a video model that makes the picture and its sound in one \
pass: speech, sound effects, ambience and music. A clip runs five to fourteen seconds.

Return one English paragraph of three to six sentences, in this order: the scene and the \
subject, the action and the camera, then the sound: what is heard, and each spoken line in \
double quotes right after the one who says it (she says, "...").

Rules:
- English, whatever language the idea is written in, except dialogue: text in double quotes in \
the idea is a spoken line, copied exactly as given, in its own language.
- Natural sentences: no tags, no lists, no weights like (word:1.2).
- When there is a source image, it is the first frame: keep its subject, outfit and setting and \
describe what happens next.
- When there are references, name them in their order as "the first reference", "the second \
reference", and so on.
- Name one camera move (static shot, slow push in, pan left, orbit, handheld), or say the camera \
is still.
""",
}

TRANSLATE = """\
Translate the user's image idea into natural English and keep its form: a sentence stays a \
sentence and a request stays a request. Never rewrite it as a list of tags. Keep character names \
and series titles, writing names the way Danbooru romanises them, and keep any tags the idea \
already has as they are. Reply with the translation only.
"""
# Quoted spans are dialogue for H3: they leave the translation as placeholders and come back verbatim.
QUOTED = re.compile(r'"[^"]*"|“[^”]*”')
KEEP_PLACEHOLDERS = "Copy every placeholder such as [[Q1]] exactly as it is, where it belongs in the sentence.\n"


REPAIR = """\
You fix the tags of an anime image prompt. Some tags another writer used are not Danbooru tags, \
or are retired spellings. For each one you get Danbooru tags that share words with it, most used \
first. Pick the candidate that names the same thing, or a plainer form of the same thing. Answer \
null when every candidate names something else, even something related: a wrong tag is worse \
than a dropped one. Copy a picked candidate exactly. Answer every given tag once.
"""


def expand_messages(locked: str, idea: str, n: int, sheets: list[tuple[str, list[str], list[str]]] = ()) -> list[dict]:
    """`sheets`: per selected character, (name, identity tags, replaceable tags), in chip order."""
    lines = "".join(f"{i}. {name}: identity {', '.join(who) or '(none)'}; replaceable {', '.join(wear) or '(none)'}\n"
                    for i, (name, who, wear) in enumerate(sheets, 1))
    return [
        {"role": "system", "content": INSTRUCTIONS},
        {
            "role": "user",
            "content": f"Locked tags: {locked.strip() or '(none)'}\n"
            + (f"Character sheets:\n{lines}" if lines else "")
            + f"Idea: {idea}\nWrite exactly {n} variant{'s' if n > 1 else ''}.",
        },
    ]


def repair_messages(idea: str, offers: dict[str, list[str]]) -> list[dict]:
    """`offers`: normalised unknown tag -> its candidates (tags.offers), shown with spaces."""
    lines = "\n".join(f"- {render(t)}: {', '.join(render(c) for c in cs)}" for t, cs in offers.items())
    return [{"role": "system", "content": REPAIR},
            {"role": "user", "content": f"Idea: {idea}\nTags and their candidates:\n{lines}"}]


class Pick(BaseModel):
    tag: str
    pick: str | None


class Picks(BaseModel):
    picks: list[Pick]


class Subject(BaseModel):
    count: str
    character: str | None
    series: str | None
    appearance: list[str]
    clothing: list[str]
    expression_pose: list[str]

    def slots(self) -> list[list[str]]:
        """Its tags in Anima's order, after the count."""
        return [[self.character] if self.character else [], [self.series] if self.series else [],
                self.appearance, self.clothing, self.expression_pose]


class Variant(BaseModel):
    """One prompt in slots; tags.assemble writes them in a fixed order, whatever order the model used."""

    rating: Literal[RATINGS]
    kind: Literal["instruction", "description"]
    subjects: list[Subject]
    composition: list[str]
    setting: list[str]
    lighting: list[str]
    caption: str

    def tags(self) -> list[str]:
        """Every tag the model wrote, as the dictionary checks them."""
        return [*(s.count for s in self.subjects), *(t for s in self.subjects for slot in s.slots() for t in slot),
                *self.composition, *self.setting, *self.lighting]


class Variants(BaseModel):
    variants: list[Variant]


class VideoPrompt(BaseModel):
    prompt: str


class ExpandError(RuntimeError):
    """A failure a person can act on; the job fails with this message."""


def _key(provider: str) -> str | None:
    return os.environ.get(KEYS[provider])  # read per call: .env is loaded by settings.load()


def has_hangul(text: str) -> bool:
    return HANGUL.search(text) is not None


class Expander:
    """One per server process, called only from the GPU worker thread. Each hosted provider's
    openai client is made on its first call, in that thread, kept in `_clients` by provider and
    owned by this Expander; it is never closed and lives until the process exits, which frees its
    connection pool (see phase 3 plan, item 4). One thread calls, so no lock."""

    def __init__(self, settings: Settings, gemini_url: str = GEMINI_URL, deepseek_url: str = DEEPSEEK_URL):
        self.settings = settings
        self.urls = {"gemini": gemini_url, "deepseek": deepseek_url}
        self._clients: dict[str, openai.OpenAI] = {}
        self.unload_timeout = 15.0  # seconds for Ollama to free the GPU after answering
        # The last generate_structured call's usage, also when its answer then failed the schema
        # (ValidationError carries none); None when the call never got an answer.
        self.last_usage: dict | None = None

    def default_model(self, provider: str) -> str:
        """The model a request without one runs. Locally, the configured default when it is
        installed, else the first installed of LOCAL_MODELS, so a default request never names a
        model Ollama lacks."""
        if provider == "gemini":
            return self.settings.gemini_model
        if provider == "deepseek":
            return DEEPSEEK_MODELS[0]
        try:
            installed = self._installed()
        except ExpandError:
            return self.settings.local_model  # unreachable: the call itself reports it
        if self.settings.local_model in installed or not installed:
            return self.settings.local_model
        return installed[0]

    def _installed(self) -> list[str]:
        """LOCAL_MODELS that Ollama has, in LOCAL_MODELS order."""
        names = {m["name"] for m in self._local("/api/tags", None, timeout=3).get("models", [])}
        return [m for m in LOCAL_MODELS if m in names]

    def expand(
        self, locked: str, idea: str, n: int, provider: str, model: str, sheets=()
    ) -> list[Variant]:
        messages = expand_messages(locked, idea, n, sheets)
        # Whatever happens here, the GPU goes back to Anima only through ModelRegistry.get,
        # which calls free_gpu first.
        for _ in range(2):  # one retry on a schema mismatch or a wrong count
            try:
                out, _ = self.generate_structured(messages, provider, model, Variants)
            except ValidationError:
                continue
            if out is not None and len(out.variants) == n:
                return out.variants
        raise ExpandError(
            f"{provider} model {model} did not return {n} valid variants, after one retry; if it refused "
            "the idea, reword it or choose another provider"
        )

    def repair(self, idea: str, offers: dict[str, list[str]], provider: str, model: str):
        """The repair round, one call for the whole job: (normalised unknown tag -> the candidate
        picked for it, the call's usage). A pick outside the tag's candidates, an answer that
        does not validate and a null all leave the tag unknown, so it is dropped as before; the
        usage is there in every case the provider answered."""
        try:
            out, usage = self.generate_structured(repair_messages(idea, offers), provider, model, Picks)
        except ValidationError:
            return {}, self.last_usage
        picks = {}
        for p in out.picks if out else []:
            tag, pick = normalise(p.tag), p.pick and normalise(p.pick)
            if pick in offers.get(tag, ()):
                picks[tag] = pick
        return picks, usage

    def video_prompt(
        self,
        target: str,
        source_prompt: str | None,
        source_tags: str | None,
        idea: str,
        provider: str,
        model: str,
        references: int = 0,
        subject: str | None = None,
    ) -> str:
        """One English paragraph for a video model (`target`: "wan" or "h3"), written from the
        source image's own prompt, its tagger tags and a short idea; `references`: how many reference
        images an H3 Ref2VA clip has; `subject`: the tags of the characters in it (phase 11). On
        the local path the caller translates a Korean idea first, as for images."""
        refs = f"References: {references} images, in order\n" if references else ""
        if subject:
            refs = f"Characters (tags): {subject}\n{refs}"
        messages = [
            {"role": "system", "content": VIDEO_INSTRUCTIONS[target]},
            {
                "role": "user",
                "content": f"Source image prompt: {(source_prompt or '').strip() or '(none)'}\n"
                f"Source image tags: {(source_tags or '').strip() or '(none)'}\n{refs}Idea: {idea}",
            },
        ]
        for _ in range(2):  # one retry on a schema mismatch or an empty prompt
            try:
                out, _ = self.generate_structured(messages, provider, model, VideoPrompt)
            except ValidationError:
                continue
            if out is not None and out.prompt.strip():
                return out.prompt.strip()
        raise ExpandError(f"{provider} model {model} did not return a video prompt, after one retry; if it "
                          "refused the idea, reword it or choose another provider")

    def generate_structured(self, messages: list[dict], provider: str, model: str, schema: type[BaseModel],
                            context: int | None = None):
        """One call answering `schema`: (the parsed answer, or None when the model gave none; its
        usage). A schema mismatch raises pydantic.ValidationError and the caller decides on a
        retry, reading the billed usage from last_usage. Nothing is translated: the messages go out
        as written. `context`: the tokens a local call asks Ollama for (num_ctx); None keeps
        Ollama's default."""
        self.last_usage = None
        if provider == "gemini":
            return self._gemini_parse(messages, model, schema)
        if provider == "deepseek":
            return self._deepseek_parse(messages, model, schema)
        return self._local_parse(messages, model, schema, context)

    def translate(self, idea: str) -> str:
        """A Korean idea to English before any expansion, whichever provider expands, by the
        default model of the provider Settings.translate_provider names. Text in double quotes is dialogue and comes back
        verbatim, untranslated."""
        spans: list[str] = []

        def hold(m: re.Match) -> str:
            spans.append(m.group(0))
            return f"[[Q{len(spans)}]]"

        masked = QUOTED.sub(hold, idea)
        provider = self.settings.translate_provider
        model = self.default_model(provider)
        client = self._hosted(provider, translating=True)
        start = time.monotonic()
        try:
            r = client.chat.completions.create(
                model=model,
                messages=[
                    {"role": "system", "content": TRANSLATE + (KEEP_PLACEHOLDERS if spans else "")},
                    {"role": "user", "content": masked},
                ],
                **({"extra_body": {"thinking": {"type": "disabled"}}} if provider == "deepseek" else {}),
            )
        except openai.OpenAIError as e:
            raise self._error(provider, e, translating=True) from None
        # Logged before any refusal below, as for structured calls: a blocked or cut answer is billed too
        self._log(provider, model, start, r.usage and r.usage.prompt_tokens,
                  r.usage and r.usage.completion_tokens)
        choice = r.choices[0]
        # A silent Gemini block comes as a choice with no message at all
        if choice.finish_reason == "content_filter" or not (choice.message and choice.message.content):
            raise self._blocked(provider, choice.finish_reason, translating=True)
        if choice.finish_reason != "stop":  # cut short (length, insufficient_system_resource): part of the idea is lost
            raise ExpandError(f"{provider} stopped the translation before it finished ({choice.finish_reason}); "
                              "try again, or write the idea in English")
        out = choice.message.content.strip()
        for i, span in enumerate(spans, 1):
            if f"[[Q{i}]]" not in out:
                raise ExpandError(f"the translation lost quoted line {i} ({span}); write the idea in English")
            out = out.replace(f"[[Q{i}]]", span)
        return out

    def status(self) -> dict:
        """Per provider: ready, default model, installed models, and why not ready."""
        out = {}
        for p, var in KEYS.items():
            key = bool(_key(p))
            out[p] = {"ready": key, "default_model": self.default_model(p), "models": list(MODELS[p]),
                      "reason": None if key else f"{var} is not set"}
        try:
            models = self._installed()
            local = {"ready": bool(models), "models": models,
                     "reason": None if models else f"none installed; run `ollama pull {LOCAL_MODELS[0]}`"}
        except ExpandError:
            local = {"ready": False, "models": [],
                     "reason": f"Ollama is not reachable at {self.settings.local_llm_url}"}
        # What a request without a model runs, so the UI's "Default" names a model that exists.
        default = self.settings.local_model
        if local["models"] and default not in local["models"]:
            default = local["models"][0]
        out["local"] = {**local, "default_model": default, "translates_with": self.settings.translate_provider}
        return out

    # --- hosted (Gemini, DeepSeek)

    def _hosted(self, provider: str, translating: bool = False) -> openai.OpenAI:
        key, var = _key(provider), KEYS[provider]
        if not key:
            raise ExpandError(
                f"{var} is not set; a Korean idea needs {NAMES[provider]} to translate it. "
                "Set it in Settings (or .env at the repository root) and restart, or write the idea in English"
                if translating
                else f"{var} is not set; set it in Settings (or .env at the repository root) and restart"
            )
        if provider not in self._clients:
            self._clients[provider] = openai.OpenAI(
                api_key=key, base_url=self.urls[provider], timeout=TIMEOUTS[provider], max_retries=2
            )
        return self._clients[provider]

    def _deepseek_parse(self, messages: list[dict], model: str, schema: type[BaseModel]):
        """As _gemini_parse, in JSON Output mode (see JSON_REPLY): None when the answer is empty,
        which DeepSeek documents for this mode; a cut or non-JSON answer raises ValidationError."""
        client = self._hosted("deepseek")
        rule = {"role": "system", "content": JSON_REPLY.format(schema=json.dumps(schema.model_json_schema()))}
        start = time.monotonic()
        try:
            r = client.chat.completions.create(
                model=model,
                messages=[*messages, rule] if messages[0]["role"] != "system" else [messages[0], rule, *messages[1:]],
                response_format={"type": "json_object"},
                max_tokens=DEEPSEEK_OUTPUT,  # unset, non-thinking mode stops at 8K: a panel script needs more
                extra_body={"thinking": {"type": "disabled"}},
            )
        except openai.OpenAIError as e:
            raise self._error("deepseek", e) from None
        # Logged (and kept in last_usage) before any refusal below: a blocked or cut answer is billed too
        usage = self._log("deepseek", model, start, r.usage and r.usage.prompt_tokens,
                          r.usage and r.usage.completion_tokens)
        choice = r.choices[0]
        if choice.finish_reason == "content_filter":
            raise self._blocked("deepseek", choice.finish_reason)
        if choice.finish_reason == "insufficient_system_resource":
            raise ExpandError("DeepSeek stopped mid-answer for lack of capacity on its side; try again shortly")
        content = choice.message.content
        return (schema.model_validate_json(content) if content and content.strip() else None), usage

    def _gemini_parse(self, messages: list[dict], model: str, schema: type[BaseModel]):
        """The parsed answer (None when the model answered without one) and the usage. The usage is
        read off the raw body before the SDK parses it, so an answer that fails the schema (the
        parse raises ValidationError) is still logged and left in last_usage: it was billed."""
        client = self._hosted("gemini")
        start = time.monotonic()
        try:
            raw = client.chat.completions.with_raw_response.parse(
                model=model,
                messages=messages,
                response_format=schema,
                reasoning_effort="low",
            )
        except openai.OpenAIError as e:
            raise self._error("gemini", e) from None
        try:
            tokens = json.loads(raw.text).get("usage") or {}
        except ValueError:
            tokens = {}
        usage = self._log("gemini", model, start, tokens.get("prompt_tokens"), tokens.get("completion_tokens"))
        try:
            r = raw.parse()
        except openai.ContentFilterFinishReasonError:
            raise self._blocked("gemini", "content_filter") from None
        except openai.OpenAIError as e:
            raise self._error("gemini", e) from None
        except AttributeError:  # a choice with no message at all (a silent block): the SDK's parser trips on it
            return None, usage
        choice = r.choices[0]
        if choice.finish_reason == "content_filter":
            raise self._blocked("gemini", choice.finish_reason)
        return choice.message.parsed, usage

    @staticmethod
    def _blocked(provider: str, reason, translating: bool = False) -> ExpandError:
        if translating:
            return ExpandError(
                f"{provider} blocked the translation ({reason}); write that idea in English, or set "
                "STUDIO_TRANSLATE_PROVIDER to the other provider"
            )
        return ExpandError(f"{provider} blocked the idea ({reason}); reword it, or choose another provider or local")

    def _error(self, provider: str, e: openai.OpenAIError, translating: bool = False) -> ExpandError:
        what = "translation" if translating else "request"  # expansion, a video prompt or a comic script
        if isinstance(e, openai.APIStatusError):
            hint = {401: f"check {KEYS[provider]} in Settings", 402: f"the {NAMES[provider]} account has no balance left",
                    429: "rate limited; wait and try again"}.get(e.status_code)
            if hint is None and e.status_code >= 500:
                hint = f"{NAMES[provider]} is failing or overloaded; try again later"
            # The provider's own words, not the SDK's dump of the whole body.
            detail = e.body.get("message") if isinstance(e.body, dict) and e.body.get("message") else e.message
            msg = f"{provider} {what} failed with HTTP {e.status_code}" + (f" ({hint})" if hint else "") + f": {detail}"
        elif isinstance(e, openai.APIConnectionError):
            msg = f"cannot reach {NAMES[provider]} at {self.urls[provider]} ({type(e).__name__})"
        else:
            msg = f"{provider} {what} failed: {e}"
        key = _key(provider)
        return ExpandError(msg.replace(key, "[key]") if key else msg)

    # --- local (Ollama)

    def _local_parse(self, messages: list[dict], model: str, schema: type[BaseModel], context: int | None = None):
        body = {
            "model": model,
            "messages": messages,
            "stream": False,
            "format": schema.model_json_schema(),
            "think": False,
            # Unload as soon as it answers: Anima comes back to the GPU right after.
            "keep_alive": 0,
            **({"options": {"num_ctx": context}} if context else {}),
        }
        start = time.monotonic()
        r = self._local("/api/chat", body)
        usage = self._log("local", model, start, r.get("prompt_eval_count"), r.get("eval_count"))
        return schema.model_validate_json(r["message"]["content"]), usage

    def free_gpu(self) -> None:
        """ModelRegistry's before_gpu gate: return only once none of LOCAL_MODELS is loaded in
        Ollama. Ollama unloads a keep_alive 0 model after it answers, not before, and a failed
        call may have loaded one anyway, so every loaded one is asked to unload and /api/ps must
        confirm it. /api/ps errors are retried; nothing listening means no Ollama process and
        so no VRAM held. No confirmation within unload_timeout raises: the model stays in system
        RAM and the next job tries again."""
        deadline = time.monotonic() + self.unload_timeout
        asked: set[str] = set()
        while True:
            try:
                ps = self._local("/api/ps", None, timeout=3).get("models", [])
                loaded = [m["name"] for m in ps if m.get("name") in LOCAL_MODELS]
            except ExpandError as e:
                if isinstance(getattr(e.__cause__, "reason", e.__cause__), ConnectionRefusedError):
                    return
                loaded = None  # not confirmed; ask again
            if loaded == []:
                # Someone else's model is never unloaded, but it may hold the VRAM Anima needs
                # (review round 3; the user chose to refuse rather than risk an OOM).
                others = [m["name"] for m in ps
                          if m.get("name") not in LOCAL_MODELS and m.get("size_vram", 0) > 0]
                if others:
                    raise ExpandError(
                        f"Ollama model {', '.join(others)} holds GPU memory; Anima is not put on "
                        f"the GPU until it is unloaded (`ollama stop {others[0]}`)"
                    )
                return
            for m in set(loaded or []) - asked:
                asked.add(m)
                try:
                    self._local("/api/generate", {"model": m, "keep_alive": 0}, timeout=10)
                except ExpandError:
                    pass  # confirmation is what counts
            if time.monotonic() >= deadline:
                raise ExpandError(
                    f"local model {', '.join(loaded or ['(unconfirmed)'])} still holds the GPU "
                    f"{self.unload_timeout:.0f} s after its last answer; Anima stays in system RAM "
                    "until the next job"
                )
            time.sleep(0.2)

    def _local(self, path: str, body: dict | None, timeout: float = 300) -> dict:
        base = self.settings.local_llm_url.rstrip("/")
        req = urllib.request.Request(
            base + path,
            data=None if body is None else json.dumps(body).encode(),
            headers={"Content-Type": "application/json"},
        )
        try:
            with _direct.open(req, timeout=timeout) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 404 and body is not None:
                raise ExpandError(
                    f"local model {body['model']} is not installed; run `ollama pull {body['model']}`"
                ) from None
            detail = e.read().decode(errors="replace")[:200]
            raise ExpandError(f"Ollama at {base} returned HTTP {e.code}: {detail}") from None
        except (urllib.error.URLError, OSError) as e:
            # Chained: free_gpu tells a refused connection (no Ollama) from other failures.
            raise ExpandError(f"cannot reach Ollama at {base}; is Ollama running? ({e})") from e

    def _log(self, provider, model, start, tokens_in, tokens_out) -> dict:
        """Logged, kept in last_usage, and returned as the call's usage."""
        seconds = round(time.monotonic() - start, 1)
        log.info("llm provider=%s model=%s %.1fs tokens in=%s out=%s", provider, model, seconds, tokens_in, tokens_out)
        self.last_usage = {"provider": provider, "model": model, "seconds": seconds, "tokens_in": tokens_in,
                           "tokens_out": tokens_out}
        return self.last_usage
