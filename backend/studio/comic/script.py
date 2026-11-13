"""The script's three calls: a situation and chosen leads to story beats (phase 5), accepted
beats to a page split (phase 6), the accepted split to the panel script (phase 7).

The model answers a loose schema (`Draft`) with short keys it makes up itself (`b1`, …) and names
leads by the keys the prompt gives them (`c1`, …); the server checks the answer, gives each beat a
UUID and maps the lead keys to sheet ids. An answer that fails the checks is sent back once with
the reasons (one repair); a second failure fails the run and leaves the stored beats as they were.

The situation and the answer stay Korean: nothing here goes through the image-idea translation.
"""

import itertools
import json
import re
import statistics
import unicodedata
import uuid
from typing import Annotated, Literal, get_args

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    field_validator,
    model_validator,
)

from studio.comic import layouts, prompts
from studio.comic.models import (
    DEFAULT_PAGES,
    MAX_BEATS,
    MAX_BREAKS,
    MAX_CAST,
    MAX_EXTRAS,
    MAX_LEADS,
    MAX_PAGES,
    MAX_PANEL_EXTRAS,
    MAX_PANEL_SFX,
    MAX_PANELS,
    MAX_SCENES,
    MAX_SFX,
    MAX_STAGED,
    PROSE,
    PROSE_CEILING,
    SETTING,
    Angle,
    Beats,
    CastRef,
    CraftChange,
    Emotion,
    EpisodeSettings,
    Line,
    PageSplit,
    PanelsScript,
    Script,
    Shot,
    length,
    side,
    turns,
)
from studio.engine.llm import ExpandError
from studio.settings import HOSTED_LIMITS, MODELS, Provider

MIN_BEATS = 5
# Why an episode with no character cannot be scripted; the 422, the run preflight and both forms
# (frontend doc.ts NO_LEAD) show this exact text, in Korean as the user chose.
NO_LEAD = "인물을 하나 이상 고름: 인물 시트가 없으면 컷마다 같은 사람으로 그릴 수 없음"
MAX_SITUATION = 2000  # code points
MAX_LOCATIONS = 8
SNAPSHOT_VERSION = 1


class BeatsInput(BaseModel):
    """What a beats run is asked for; stored on the run, so the form opens with it again."""

    model_config = ConfigDict(extra="forbid")
    situation: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    page_count: int = Field(DEFAULT_PAGES, ge=1, le=MAX_PAGES)
    lead_ids: list[int] = Field([], max_length=MAX_CAST)  # character sheets, in the order they are introduced
    location_ids: list[int] = Field([], max_length=MAX_LOCATIONS)
    provider: Provider = "gemini"
    model: str | None = None  # None: the provider's default, resolved when the job runs

    @model_validator(mode="after")
    def _check(self):
        self.situation = unicodedata.normalize("NFC", self.situation)
        if len(self.situation) > MAX_SITUATION:
            raise ValueError(f"the situation holds at most {MAX_SITUATION} characters")
        if len(set(self.lead_ids)) != len(self.lead_ids) or len(set(self.location_ids)) != len(self.location_ids):
            raise ValueError("a lead or location is chosen twice")
        allowed = MODELS[self.provider]
        if self.model not in (None, *allowed):
            raise ValueError(f"{self.provider} model must be one of {', '.join(allowed)}")
        return self


def snapshot(sc: Script, inp: BeatsInput, limits: EpisodeSettings) -> dict:
    """What the model is shown, from the episode's sheet copies (the caller binds them first):
    the situation, the page count, each lead's and location's name and tags, the line limits the
    later calls write within. Its digest is the run's input hash."""
    held = (sc.sheets.characters, sc.sheets.locations)
    return {
        "version": SNAPSHOT_VERSION,
        "situation": inp.situation,
        "page_count": inp.page_count,
        "leads": [{"id": i, "name": held[0][i].name, "tags": held[0][i].tags} for i in inp.lead_ids],
        "locations": [{"id": i, "name": held[1][i].name, "tags": held[1][i].tags} for i in inp.location_ids],
        "limits": {"max_chars": limits.max_chars, "bubbles_per_panel": limits.bubbles_per_panel},
    }


INSTRUCTIONS = f"""\
You plan a short Japanese-style manga episode, read right to left, from a situation and its cast. \
Write its story beats: the moments the episode moves through, in order.

For each beat return:
- key: a short key of your own, unique within the answer: b1, b2, …
- summary: one or two Korean sentences saying what happens.
- scene_hint: in Korean, where and when it happens, in a few words.
- purpose: in Korean, what the beat does for the story (introduces, raises the stakes, turns, \
pays off, …), in a few words.
- cast: the keys (c1, c2, …) of the listed characters in the beat. Only listed keys; empty when \
none of them appears. Other people may appear in the summary without a key.

Rules:
- Write every text field in Korean. Keep character names as the list writes them.
- Between {MIN_BEATS} and {MAX_BEATS} beats, paced for the page count: about two beats a page.
- No dialogue yet: the lines are written later, within the line limits given.
- Build a small arc with a beginning, a turn and an ending, and keep it to the situation.
"""


def messages(snap: dict) -> list[dict]:
    leads = "\n".join(f"c{i}: {c['name']} ({c['tags'] or 'no tags'})" for i, c in enumerate(snap["leads"], 1))
    places = "\n".join(f"- {p['name']} ({p['tags'] or 'no tags'})" for p in snap["locations"])
    limits = snap["limits"]
    return [
        {"role": "system", "content": INSTRUCTIONS},
        {
            "role": "user",
            "content": f"Situation: {snap['situation']}\n"
            f"Pages: {snap['page_count']}\n"
            f"Characters:\n{leads or '(none listed)'}\n"
            f"Locations:\n{places or '(none listed)'}\n"
            f"Line limits for later: {limits['max_chars']} characters a balloon, "
            f"{limits['bubbles_per_panel']} balloons a panel",
        },
    ]


class DraftBeat(BaseModel):
    key: str
    summary: str
    scene_hint: str
    purpose: str
    cast: list[str]


class Draft(BaseModel):
    """What the model answers. Loose on purpose: the checks are the server's (`build`), so a
    failure names what to repair."""

    beats: list[DraftBeat]


class Rejected(ExpandError):
    """No valid beats after the repair; the message carries the last reasons."""


def build(draft: Draft, snap: dict) -> Beats:
    """The draft as stored beats, or ValueError listing every reason it is refused."""
    keys = {f"c{i}": c["id"] for i, c in enumerate(snap["leads"], 1)}
    errors, seen = [], set()
    if not MIN_BEATS <= len(draft.beats) <= MAX_BEATS:
        errors.append(f"beats: {len(draft.beats)} beats; write {MIN_BEATS} to {MAX_BEATS}")
    for i, b in enumerate(draft.beats):
        key = b.key.strip()
        if not key:
            errors.append(f"beats[{i}].key: empty")
        elif key in seen:
            errors.append(f"beats[{i}].key: {key!r} is used twice")
        seen.add(key)
        for ref in b.cast:
            if ref.strip() not in keys:
                errors.append(f"beats[{i}].cast: {ref!r} is not a listed character key ({', '.join(keys) or 'none listed'})")
    if errors:
        raise ValueError(errors)
    raw = {
        "beats": [
            {"summary": b.summary.strip(), "scene_hint": b.scene_hint.strip(), "purpose": b.purpose.strip(),
             "cast_refs": list(dict.fromkeys(keys[r.strip()] for r in b.cast))}
            for b in draft.beats
        ],
        "source_snapshot_hash": prompts.digest(snap),
    }  # fmt: skip
    try:
        return Beats.model_validate(raw)
    except ValidationError as e:
        raise ValueError(reasons(e)) from None


def reasons(e: ValidationError, limit: int = 8) -> list[str]:
    """A validation error as short `path: message` lines."""
    return [f"{'.'.join(map(str, x['loc'])) or 'answer'}: {x['msg']}" for x in e.errors()[:limit]]


REPAIR = "Your answer was refused:\n{}\nAnswer again with the whole corrected JSON."
REPAIR_REASONS, REPAIR_CHARS = 8, 240  # what a repair sends at most, so budget() can reserve it


def repair(errors: list[str]) -> str:
    shown = [f"- {r[:REPAIR_CHARS]}" for r in errors[:REPAIR_REASONS]]
    if len(errors) > REPAIR_REASONS:
        shown.append("- and more of the same kind")
    return REPAIR.format("\n".join(shown))


def generate(expander, base: list[dict], draft_schema, make, what: str, provider: str, model: str, check_cancel,
             context: int | None = None, last=None):
    """A script document from the model, with one repair: (the document, one entry per call: its
    usage when it answered, and `refused`, why its answer was sent back). `make` turns an answer
    into the document or raises ValueError with the reasons; `last`, when given, takes its place
    for the repaired answer. Raises Rejected after the repair fails, ExpandError when the provider
    does. `context`: a local call's num_ctx."""
    errors, usage = None, []
    for attempt in range(2):
        check_cancel()
        sent = base if errors is None else [*base, {"role": "user", "content": repair(errors)}]
        try:
            draft, used = expander.generate_structured(sent, provider, model, draft_schema, context)
        except ValidationError as e:
            errors = reasons(e)
            # The refused answer was billed: keep its usage beside the reasons
            usage.append({**(getattr(expander, "last_usage", None) or {}), "refused": errors})
            continue
        usage.append(used)
        try:
            if draft is None:
                raise ValueError(["answer: no JSON object"])
            return (last if attempt and last else make)(draft), usage
        except ValueError as e:
            errors = used["refused"] = e.args[0]
    raise Rejected(f"{provider} model {model} gave no valid {what} after one repair: " + "; ".join(errors))


def generate_beats(expander, snap: dict, provider: str, model: str, check_cancel) -> tuple[Beats, list[dict]]:
    return generate(expander, messages(snap), Draft, lambda d: build(d, snap), "beats", provider, model, check_cancel)


# --- the second call (phase 6): accepted beats to a page split


class PanelsInput(BaseModel):
    """What a panel script run is asked for; the beats, the split and the line limits are the
    episode's accepted ones."""

    model_config = ConfigDict(extra="forbid")
    provider: Provider = "gemini"
    model: str | None = None

    @model_validator(mode="after")
    def _check(self):
        allowed = MODELS[self.provider]
        if self.model not in (None, *allowed):
            raise ValueError(f"{self.provider} model must be one of {', '.join(allowed)}")
        return self


class PagesInput(PanelsInput):
    """What a page split run is asked for; the beats are the episode's accepted ones."""

    page_count: int = Field(DEFAULT_PAGES, ge=1, le=MAX_PAGES)


def pages_snapshot(sc: Script, inp: PagesInput) -> dict:
    """What the split call is shown: the beats in order with their leads' names, each lead's and
    each location's name and tags from the episode's copies, and the page count. Its digest is the
    run's input hash, so an edit to the beats makes a result still out stale."""
    chars, beats = sc.sheets.characters, sc.beats.beats
    lead_ids = list(dict.fromkeys(i for b in beats for i in b.cast_refs))
    name = lambda i: chars[i].name if i in chars else f"#{i}"
    return {
        "version": SNAPSHOT_VERSION,
        "page_count": inp.page_count,
        "beats": [
            {"id": str(b.id), "summary": b.summary, "scene_hint": b.scene_hint, "purpose": b.purpose,
             "cast": [name(i) for i in b.cast_refs]}
            for b in beats
        ],
        "leads": [{"id": i, "name": name(i), "tags": chars[i].tags if i in chars else ""} for i in lead_ids],
        "locations": [{"id": s.id, "name": s.name, "tags": s.tags} for s in sc.sheets.locations.values()],
    }  # fmt: skip


PAGE_INSTRUCTIONS = f"""\
You split a short Japanese-style manga episode, read right to left, into pages. Its story beats \
are given in order with keys b1, b2, …; the number of pages is fixed.

For each page return:
- page: its number, 1 to the page count, in order.
- side: "left" or "right", as the page list says (page 1 is a left page, then they alternate).
- beat_ids: the keys of the beats on the page, in story order.
- continued_beat_ids: [] or, when the page's first beat carries over from the page before, that \
beat's key; the beat is then in beat_ids on both pages.
- summary: one or two Korean sentences saying what the page shows.
- target_panel_count: how many panels the page needs: 4 to 6 by default (1 to {MAX_PANELS} allowed; \
fewer only for a page given to one big moment).
- emphasis_hint: in Korean, in a few words, the moment on the page that gets the most room: its one \
dominant panel. A page of 3 or more panels has exactly one, clearly larger than the rest; panels all \
the same size read as no hierarchy.
- turn_hook: only on a page the list marks "ends before a page turn": one Korean sentence on what \
makes the reader turn the page (a question, a reveal about to come, a look off-panel; it need not \
be a cliffhanger). null on every other page.

Rules:
- Exactly the page count given: never more pages, never fewer.
- Every beat on at least one page, in order: the pages take the beats first to last, and a beat \
is on a later page only when it carries over from the page right before (a big moment may run \
over several pages).
- Write every text field in Korean. No dialogue yet: the lines are written later.
- Pace by the beats: quiet beats may share a page, a big moment may take a page of its own.
"""


def page_plan(count: int) -> list[str]:
    return [
        f"Page {i + 1}: {side(i)}"
        + (", ends before a page turn" if turns(i, count) else (", the last page" if i == count - 1 else "") + ", turn_hook null")
        for i in range(count)
    ]


def page_messages(snap: dict) -> list[dict]:
    beats = "\n".join(
        f"b{i}: {b['summary']} ({'; '.join(x for x in (b['scene_hint'], b['purpose'], ', '.join(b['cast'])) if x) or 'no hints'})"
        for i, b in enumerate(snap["beats"], 1)
    )
    leads = "\n".join(f"- {c['name']} ({c['tags'] or 'no tags'})" for c in snap["leads"])
    places = "\n".join(f"- {p['name']} ({p['tags'] or 'no tags'})" for p in snap["locations"])
    return [
        {"role": "system", "content": PAGE_INSTRUCTIONS},
        {
            "role": "user",
            "content": f"Beats:\n{beats}\n"
            f"Characters:\n{leads or '(none listed)'}\n"
            f"Locations:\n{places or '(none listed)'}\n"
            f"Pages: {snap['page_count']}\n" + "\n".join(page_plan(snap["page_count"])),
        },
    ]


class DraftPage(BaseModel):
    page: int
    side: str
    beat_ids: list[str]
    continued_beat_ids: list[str] = []
    summary: str
    target_panel_count: int
    emphasis_hint: str = ""
    turn_hook: str | None = None


class SplitDraft(BaseModel):
    """What the model answers for the split; the checks are build_split's."""

    pages: list[DraftPage]


def check(split: PageSplit, order: list[uuid.UUID], label=lambda i: f"beat {i + 1}") -> list[str]:
    """Why `split` does not place the beats in `order`, or []: every beat on a page, the pages
    taking them first to last, and a beat on more than one page only across consecutive pages,
    each after the first marking it continued (it then ends the page before and starts this one;
    a big moment may run over several pages). `label` names a beat by its position."""
    pos = {id: i for i, id in enumerate(order)}
    errors = [
        f"pages.{i}.beat_ids: {id} is not one of the episode's beats"
        for i, p in enumerate(split.pages) for id in p.beat_ids if id not in pos
    ]  # fmt: skip
    if errors:
        return errors
    placed: dict[int, list[int]] = {}  # beat position -> the pages it starts on
    taken = []  # the beats in the order the pages take them, a carried-over one once
    for i, p in enumerate(split.pages):
        for id in p.continued_beat_ids:
            before = split.pages[i - 1].beat_ids if i else []
            if not before or before[-1] != id or p.beat_ids[0] != id:
                errors.append(f"pages.{i}.continued_beat_ids: {label(pos[id])} does not end page {i} and start page {i + 1}; "
                              "a beat carries over only from the page right before")  # fmt: skip
        for id in p.beat_ids:
            if id not in p.continued_beat_ids:
                placed.setdefault(pos[id], []).append(i)
                taken.append(pos[id])
    for b in range(len(order)):
        on = placed.get(b, [])
        if not on:
            errors.append(f"pages: {label(b)} is on no page")
        elif len(on) > 1:
            errors.append(f"pages: {label(b)} is on pages {' and '.join(str(i + 1) for i in on)}; a beat is on a later page "
                          "only when it carries over from the page right before (continued_beat_ids)")  # fmt: skip
    for a, b in itertools.pairwise(taken):
        if b < a:
            errors.append(f"pages: {label(b)} comes after {label(a)}; the pages take the beats in story order")
            break
    return errors


def build_split(draft: SplitDraft, snap: dict, page_ids: list[str]) -> PageSplit:
    """The draft as a stored split, or ValueError listing every reason it is refused. Page i takes
    the id of the episode's page i (`page_ids`), so accepting it keeps that document; a page past
    them gets a new id. Never adds or drops a page to fit the count."""
    n, keys = snap["page_count"], {f"b{i}": b["id"] for i, b in enumerate(snap["beats"], 1)}
    errors = []
    if len(draft.pages) != n:
        errors.append(f"pages: {len(draft.pages)} pages; write exactly {n}")
    for i, p in enumerate(draft.pages):
        if p.page != i + 1:
            errors.append(f"pages.{i}.page: {p.page}; number the pages 1 to {len(draft.pages)} in order")
        if p.side != side(i):
            errors.append(f"pages.{i}.side: {p.side!r}; page {i + 1} is a {side(i)} page")
        for f in ("beat_ids", "continued_beat_ids"):
            for k in getattr(p, f):
                if k.strip() not in keys:
                    errors.append(f"pages.{i}.{f}: {k!r} is not a listed beat key")
    if errors:
        raise ValueError(errors)
    raw = {
        "pages": [
            {"id": page_ids[i] if i < len(page_ids) else str(uuid.uuid4()), "index": i, "side": side(i),
             "beat_ids": [keys[k.strip()] for k in p.beat_ids],
             "continued_beat_ids": [keys[k.strip()] for k in p.continued_beat_ids],
             "summary": p.summary.strip(), "target_panel_count": p.target_panel_count,
             "emphasis_hint": p.emphasis_hint.strip(), "turn_hook": p.turn_hook}
            for i, p in enumerate(draft.pages)
        ],
        "source_snapshot_hash": prompts.digest(snap),
    }  # fmt: skip
    try:
        split = PageSplit.model_validate(raw)
    except ValidationError as e:
        raise ValueError(reasons(e)) from None
    if errors := check(split, [uuid.UUID(b["id"]) for b in snap["beats"]], lambda i: f"b{i + 1}"):
        raise ValueError(errors)
    return split


def generate_split(expander, snap: dict, page_ids: list[str], provider: str, model: str, check_cancel) -> tuple[PageSplit, list[dict]]:
    make = lambda d: build_split(d, snap, page_ids)
    return generate(expander, page_messages(snap), SplitDraft, make, "page split", provider, model, check_cancel)


# --- the third call (phase 7): the accepted split to the panel script


def panels_snapshot(sc: Script, limits: EpisodeSettings) -> dict:
    """What the panel call is shown, all at once: the accepted beats and split, the leads of the
    beats and the bound locations with their tags, the extras the episode already fixed, and the
    line limits as they are now. Its digest is the run's input hash."""
    chars, beats = sc.sheets.characters, sc.beats.beats
    num = {b.id: i for i, b in enumerate(beats, 1)}
    lead_ids = list(dict.fromkeys(i for b in beats for i in b.cast_refs))
    name = lambda i: chars[i].name if i in chars else f"#{i}"
    return {
        "version": SNAPSHOT_VERSION,
        "beats": [{"summary": b.summary, "scene_hint": b.scene_hint, "cast": [name(i) for i in b.cast_refs]} for b in beats],
        "pages": [
            {"id": str(p.id), "beats": [num[b] for b in p.beat_ids], "summary": p.summary, "panels": p.target_panel_count,
             "emphasis": p.emphasis_hint, "turn_hook": p.turn_hook}
            for p in sc.page_split.pages
        ],
        "leads": [{"id": i, "name": name(i), "tags": chars[i].tags if i in chars else ""} for i in lead_ids],
        "locations": [{"id": s.id, "name": s.name, "tags": s.tags} for s in sc.sheets.locations.values()],
        "extras": [e.model_dump(mode="json") for e in sc.extras],
        "limits": {"max_chars": limits.max_chars, "bubbles_per_panel": limits.bubbles_per_panel},
    }  # fmt: skip


# Phase 19.5 (docs/knowledge/manga-craft.md §5): a scene's staging, in the model's words.
STAGING_RULE = "for each scene, list who stands on the right first; the first to speak stands right unless the story puts the stronger side there"
# How the prose speaks of height. Asked for "how tall each is beside the other", the fifth run's prose
# made the gap the subject ("towering a full head above the short girl", "easily reaching the top
# shelf") and MOSS drew the boy with stretched legs, about ten heads tall to the person's eye.
HEIGHTS = ("their heights only as their tags give them, in ordinary proportions, never one person towering "
           "over, looming above or reaching far over the other")
PANEL_TEMPLATE = f"""\
You write the panel script of a short Japanese-style manga episode, read right to left: every \
panel of every page, with its camera, what is drawn as image tags, and its dialogue. The beats \
and the pages are fixed, and each page says how many panels it has.

Return:
- scenes: where and when panels happen. For each: key (s1, s2, …); location: the key of a listed \
location (l1, …) or null; lighting_tags and time_tags: English Danbooru tags ("window light, soft \
lighting"; "rain, afternoon"). Panels of one scene share its light. staging: the keys of the \
{{staged}} of the scene's panels, the one standing on the right first; [] when fewer \
than two people share the scene. setting: the place in English, 2 to 3 sentences (at most {SETTING} characters) as it looks in every panel of the scene: its layout, materials, colours, furniture, light and weather, so every panel of the scene draws the same place.
- extras: {{extras}}. For each: \
key (x followed by a number after the listed extras' keys); name in Korean; tags: fixed English \
Danbooru tags that draw them the same way every time, a count tag first (1girl, 1boy, 1other), \
then hair and clothes. Only new ones: listed extras keep their keys and tags. [] when none.
- panels, in reading order: page 1 first, and within a page in the order read (right to left, \
top to bottom). For each:
  - key: p1, p2, … unique.
  - page: its page number.
  - scene: a scene key.
  - cast: who is drawn, most prominent first: {{cast}}. [] when nobody is.
  - shot: one of close_up, bust, cowboy, full_body, wide.
  - angle: one of eye_level, above, below, dutch.
  - action_tags: English Danbooru tags for what the cast does and shows ("sitting, holding cup, \
looking at another, smile").
  - composition: in English, a few words on where things sit in the frame, people named by what \
they are ("the girl on the right, the boy by the door"), never by their names.
  - visual_tags: English Danbooru tags for the rest: objects, background details, effects.
  - prose: {PROSE[0]} to {PROSE[1]} characters of English prose, the panel as the illustrator draws it: the camera and the depth (what is in the foreground, middle ground and background, the perspective of the floor and walls), where each person stands (on the side the scene's staging gives them: its first key on the right) and how far from the camera, their pose, gesture and expression, what each wears with its colours (the colours their tags give, or when the tags give none one you choose and keep in every panel), and {HEIGHTS}. People are named by what they are ("the short girl", "the boy"), never by their names. The scene's setting is added for you: do not repeat it.
  - emphasis: 0 to 1, how much room the panel deserves on its page.
  - continues_from: null, or the key of an earlier panel this one continues directly: the same \
scene, the same shot and the same angle, a moment later.
  - lines: what is said, in reading order, within the line limits given: speaker (a key from the \
panel's cast; null for narration), emotion (normal, shout, thought, whisper, narration) and text \
in Korean. A line's length counts every character, spaces and punctuation included.
  - sfx: at most {MAX_PANEL_SFX} sound effects: text in Korean, at most 12 characters ("쾅", \
"두근두근"); size: small, medium or large, how loud it is (a heartbeat small, a slammed door \
large; sounds of one page differ when their loudness does); anchor: the cast key of who makes the \
sound, or "action" for the panel's action (rain, a crash); rotation: -45 to 45 degrees, or null.

Rules:
- Exactly the panels each page lists: never more, never fewer.
- Korean for names, lines and sound effects; English in plain ASCII for every tag field and key. No quality, rating or \
artist tags, and no names in tags or composition{{added}}.
- A speaker is always in the panel's cast. A page holds at most {MAX_SFX} sound effects.
- Staging: {STAGING_RULE}. Everyone keeps their side for the whole scene.
- Follow each page's beats, summary and emphasis; the last panel before a page turn sets up its hook.
- Camera (refused otherwise): a scene's first panel is wide or full_body, to show where it happens; \
within a page never the same shot and angle three panels running; never two close_up panels with \
lines one right after the other, across a page turn too.
- On a page of 3 or more panels one panel dominates: its emphasis at least 0.3 above the page's \
median emphasis (e.g. 0.9 against 0.4 to 0.5 for the rest).
"""


def panel_instructions(leads: bool) -> str:
    """The panel call's system text. With no character listed it says so and names only extra
    keys, so the model is never told of character keys (c1, …) the list does not hold."""
    if leads:
        return PANEL_TEMPLATE.format(
            staged="characters and extras", extras="everyone drawn who is not a listed character, the people the beats name "
            "included (a classmate, a waiter, a passer-by)",
            cast=f"the listed character keys only (never a c key the list does not hold) and extra keys (x1, …; "
            f"at most {MAX_PANEL_EXTRAS})",
            added=": each listed character's tags are added for you")  # fmt: skip
    return PANEL_TEMPLATE.format(
        staged="extras", extras="no characters are listed, so every person drawn is an extra with an x key (a waiter, a passer-by, "
        "the people the beats name)", cast=f"extra keys (x1, …; at most {MAX_PANEL_EXTRAS})", added="")  # fmt: skip


PANEL_INSTRUCTIONS = panel_instructions(True)


def panel_messages(snap: dict) -> list[dict]:
    beats = "\n".join(
        f"b{i}: {b['summary']} ({'; '.join(x for x in (b['scene_hint'], ', '.join(b['cast'])) if x) or 'no hints'})"
        for i, b in enumerate(snap["beats"], 1)
    )
    n = len(snap["pages"])
    pages = "\n".join(
        f"Page {i + 1} ({side(i)}{', ends before a page turn' if turns(i, n) else ', the last page' if i == n - 1 else ''}): "
        f"{p['panels']} panel{'s' if p['panels'] > 1 else ''}. Beats {', '.join(f'b{b}' for b in p['beats'])}. {p['summary']}"
        + (f" Emphasis: {p['emphasis']}." if p["emphasis"] else "") + (f" Turn hook: {p['turn_hook']}" if p["turn_hook"] else "")
        for i, p in enumerate(snap["pages"])
    )  # fmt: skip
    leads = "\n".join(f"c{i}: {c['name']} ({c['tags'] or 'no tags'})" for i, c in enumerate(snap["leads"], 1))
    extras = "\n".join(f"x{i}: {e['name']} ({e['tags']})" for i, e in enumerate(snap["extras"], 1))
    places = "\n".join(f"l{i}: {p['name']} ({p['tags'] or 'no tags'})" for i, p in enumerate(snap["locations"], 1))
    limits = snap["limits"]
    return [
        {"role": "system", "content": panel_instructions(bool(leads))},
        {
            "role": "user",
            "content": f"Beats:\n{beats}\nPages:\n{pages}\n"
            + (f"Characters (the English fields call them by what they are, the girl or the boy, never by name):\n{leads}\n"
               if leads else "Characters: none listed; every person drawn is an extra (x1, …)\n")
            + f"Extras already in the episode (keep their keys and tags):\n{extras or '(none yet)'}\n"
            f"Locations:\n{places or '(none listed)'}\n"
            f"Line limits: at most {limits['max_chars']} characters a line, {limits['bubbles_per_panel']} lines a panel",
        },
    ]


def _ascii(v: str) -> str:
    if not v.isascii():
        raise ValueError("English only (ASCII): Korean belongs in names, lines and sounds")
    return v


# What the model writes in English is ASCII, as Danbooru tags are, so budget() prices it at the ASCII
# rate; Korean goes only where it is priced per character (names, lines, sounds).
def English(n: int):
    return Annotated[str, Field(max_length=n), AfterValidator(_ascii)]


Key = English(12)  # s1, x1, c1, l1, p1…: bounded, so budget() bounds an answer
Closed = English(12)  # a shot, angle or emotion, checked against its Literal later


class DraftScene(BaseModel):
    key: Key
    location: Key | None = None
    lighting_tags: English(200) = ""
    time_tags: English(200) = ""
    staging: list[Key] = Field([], max_length=MAX_STAGED)
    setting: English(SETTING) = ""


class DraftExtra(BaseModel):
    key: Key
    name: str = Field(max_length=64)
    tags: English(300)


class DraftLine(BaseModel):
    speaker: Key | None = None
    emotion: Emotion = "normal"  # the schema's enum, as a panel's shot and angle
    text: str

    @field_validator("speaker", mode="before")
    @classmethod
    def _narration(cls, v):  # a model may write narration's null as a string; its meaning is plain
        return None if isinstance(v, str) and v.strip().lower() in ("", "null", "none") else v


class DraftSfx(BaseModel):
    text: str
    size: Closed = "medium"
    anchor: Key | None = "action"  # a cast key of the panel, or "action" (null reads as it)
    rotation: float | None = None


class DraftPanel(BaseModel):
    key: Key
    page: int
    scene: Key
    cast: list[Key] = Field([], max_length=MAX_LEADS + MAX_PANEL_EXTRAS)
    # The camera's closed values as the schema's enums: a constrained answer cannot name another
    # (a free string let Gemini write an angle outside them twice running and stop the episode).
    shot: Shot
    angle: Angle
    action_tags: English(200) = ""
    composition: English(200) = ""
    visual_tags: English(300) = ""
    # An answer may run past PROSE[1] (live: three of 40 panels); build_panels sends it back once
    # and then cuts it (trim_prose). Past this ceiling it is no answer the budget holds.
    prose: English(PROSE_CEILING) = ""
    emphasis: float = 0.5
    continues_from: Key | None = None
    lines: list[DraftLine] = []
    sfx: list[DraftSfx] = []


class PanelsDraft(BaseModel):
    """What the model answers for the panel script; the checks are build_panels' and check_panels'."""

    scenes: list[DraftScene]
    extras: list[DraftExtra] = []
    panels: list[DraftPanel]


def check_panels(doc: PanelsScript, split: PageSplit, limits: EpisodeSettings, leads: set[int]) -> list[str]:
    """Why `doc` is not a complete panel script of `split`, or []: each page holds exactly its
    target panel count, ordered; every scene, lead and extra it names exists (a lead: a sheet the
    episode holds); a speaker is in the panel's cast; the lines keep the episode's limits (NFC code
    points, as lettering counts them); a page keeps MAX_SFX sounds; a continuation names an earlier
    panel of the same scene, shot and angle; a scene stages only people its panels draw (phase
    19.5). Reasons are `path: message` lines."""
    pages = {p.id: p for p in split.pages}
    scenes, extras = {s.id for s in doc.scenes}, {f"extra:{e.id}" for e in doc.extras}
    errors, orders, sounds = [], {}, {}
    for i, p in enumerate(doc.panels):
        at = f"panels.{i}"
        if p.page_id not in pages:
            errors.append(f"{at}.page_id: not a page of the split")
            continue
        orders.setdefault(p.page_id, []).append(p.order)
        sounds[p.page_id] = sounds.get(p.page_id, 0) + len(p.sfx)
        if p.scene_id not in scenes:
            errors.append(f"{at}.scene_id: not one of the script's scenes")
        for r in p.cast_refs:
            kind, _, id = r.partition(":")
            if (kind == "lead" and int(id) not in leads) or (kind == "extra" and r not in extras):
                errors.append(f"{at}.cast_refs: {r} is not a {'lead the episode holds' if kind == 'lead' else 'extra of the script'}")
        if len(p.lines) > limits.bubbles_per_panel:
            errors.append(f"{at}.lines: {len(p.lines)} lines; a panel holds at most {limits.bubbles_per_panel}")
        for j, line in enumerate(p.lines):
            if not line.text.strip():
                errors.append(f"{at}.lines.{j}.text: must not be blank")
            elif (n := length(line.text)) > limits.max_chars:
                errors.append(f"{at}.lines.{j}.text: {n} characters; a line holds at most {limits.max_chars}")
            if line.speaker_ref is not None and line.speaker_ref not in p.cast_refs:
                errors.append(f"{at}.lines.{j}.speaker_ref: {line.speaker_ref} is not in the panel's cast_refs")
        errors += [f"{at}.sfx.{j}.anchor: {x.anchor} is not in the panel's cast_refs"
                   for j, x in enumerate(p.sfx) if x.anchor is not None and x.anchor not in p.cast_refs]
    for sp in split.pages:
        got = sorted(orders.get(sp.id, []))
        if got != list(range(sp.target_panel_count)):
            errors.append(f"panels: page {sp.index + 1} has {len(got)} panel{'' if len(got) == 1 else 's'}"
                          f"{'' if len(set(got)) == len(got) else ', two in one place'}; its split asks for "
                          f"{sp.target_panel_count}, ordered 1 to {sp.target_panel_count}")  # fmt: skip
        if sounds.get(sp.id, 0) > MAX_SFX:
            errors.append(f"panels: page {sp.index + 1} has {sounds[sp.id]} sound effects; a page holds at most {MAX_SFX}")
    drawn: dict = {}  # scene id -> who its panels draw
    for p in doc.panels:
        drawn.setdefault(p.scene_id, set()).update(p.cast_refs)
    for i, s in enumerate(doc.scenes):
        errors += [f"scenes.{i}.staging: {r} is in none of the scene's panels" for r in s.staging if r not in drawn.get(s.id, ())]
    at = {p.id: (pages[p.page_id].index, p.order) if p.page_id in pages else (-1, -1) for p in doc.panels}
    by_id = {p.id: p for p in doc.panels}
    for i, p in enumerate(doc.panels):
        if p.continues_from is None:
            continue
        t = by_id.get(p.continues_from)
        where = f"panels.{i}.continues_from"
        if t is None:
            errors.append(f"{where}: not a panel of the script")
        elif at[t.id] >= at[p.id]:
            errors.append(f"{where}: page {at[t.id][0] + 1}, panel {at[t.id][1] + 1} is not read before this one; "
                          "a panel continues only from an earlier one")  # fmt: skip
        elif (t.scene_id, t.shot, t.angle) != (p.scene_id, p.shot, p.angle):
            errors.append(f"{where}: page {at[t.id][0] + 1}, panel {at[t.id][1] + 1} has another scene, shot or angle; "
                          "a panel continues only from one of the same scene, shot and angle")  # fmt: skip
    return errors + craft_errors(doc, split)


# --- the manga-craft rules a script can be judged by (docs/knowledge/manga-craft.md §3, §5, checklist)
# Four are decidable from the script and fixable by the model, so check_panels refuses them; the
# report (craft_report) also shows rows that are only notices, and the layout's structure scores.

OPENING_SHOTS = ("wide", "full_body")  # a scene opens on one: it shows where it happens
SAME_RUN = 3  # the same shot and angle this many panels running in a page
LEAD_MARGIN = 0.3  # a page of 3+ panels: its top emphasis at least this above the page's median
PANEL_RANGE = (4, 6)  # panels a page reads best with; a notice only, a user-set count stays allowed


def _pages(doc: PanelsScript, split: PageSplit) -> list[tuple]:
    """Each split page with its panels in reading order, as (index into doc.panels, panel)."""
    on: dict = {sp.id: [] for sp in split.pages}
    for i, p in enumerate(doc.panels):
        if p.page_id in on:
            on[p.page_id].append((i, p))
    return [(sp, sorted(on[sp.id], key=lambda t: t[1].order)) for sp in split.pages]


def _measure(doc: PanelsScript, split: PageSplit) -> list[dict]:
    """Per split page, what the craft rules read off it: the panels completing a run of SAME_RUN
    of one shot and angle, the longest run, the scenes it opens (their first panel in reading
    order), the top emphasis over the median (3+ panels), and the close-ups with lines right after
    another one: in reading order across a page turn too, unlike the shot run, which is a page's."""
    out, opened = [], set()
    talk = lambda q: q.shot == "close_up" and any(x.text.strip() for x in q.lines)
    before = None  # the panel read before this one, as (page number, panel number, panel)
    for sp, ps in _pages(doc, split):
        m = {"page": sp, "panels": ps, "repeats": [], "run": 0, "opens": [], "lead": None, "close_ups": []}
        run = 0
        for k, (i, p) in enumerate(ps):
            run = run + 1 if k and (ps[k - 1][1].shot, ps[k - 1][1].angle) == (p.shot, p.angle) else 1
            m["run"] = max(m["run"], run)
            if run >= SAME_RUN:
                m["repeats"].append((i, k, p))
            if p.scene_id not in opened:
                opened.add(p.scene_id)
                m["opens"].append((i, k, p))
            if before and talk(p) and talk(before[2]):
                m["close_ups"].append((i, before[0], before[1], k + 1))
            before = (sp.index + 1, k + 1, p)
        if len(ps) >= 3:
            em = [p.emphasis for _, p in ps]
            top = max(range(len(ps)), key=lambda k: em[k])
            m["lead"] = (round(em[top] - statistics.median(em), 4), ps[top][0], top, em[top], statistics.median(em))
        out.append(m)
    return out


def craft_errors(doc: PanelsScript, split: PageSplit) -> list[str]:
    """The craft rules check_panels refuses on, as `path: message` lines the repair can act on."""
    errors = []
    for m in _measure(doc, split):
        n = m["page"].index + 1
        for i, k, p in m["repeats"]:
            errors.append(f"panels.{i}.shot: shot variety: page {n}, panels {k - 1}–{k + 1} are all {p.shot} at {p.angle}; "
                          f"never the same shot and angle {SAME_RUN} panels running in a page: change this one's shot or angle")  # fmt: skip
        for i, k, p in m["opens"]:
            if p.shot not in OPENING_SHOTS:
                errors.append(f"panels.{i}.shot: opens wide: page {n}, panel {k + 1} opens its scene as {p.shot}; "
                              "a scene's first panel is wide or full_body, to show where it happens")  # fmt: skip
        if m["lead"] and m["lead"][0] < LEAD_MARGIN - 1e-9:
            d, i, k, top, med = m["lead"]
            errors.append(f"panels.{i}.emphasis: dominant panel: page {n}'s highest emphasis {top:g} (panel {k + 1}) is {d:g} "
                          f"above the median {med:g}; one panel dominates a page of 3 or more: make it at least "
                          f"{LEAD_MARGIN:g} above the median")  # fmt: skip
        for i, pn, pk, k in m["close_ups"]:
            was = f"panels {pk} and {k}" if pn == n else f"page {pn}'s last panel and panel {k}"
            errors.append(f"panels.{i}.shot: close-up run: page {n}, {was} are both close_up with lines; "
                          "never two talking close-ups in a row, a page turn included: widen one of them or move its lines")  # fmt: skip
    return errors


def settle_craft(doc: PanelsScript, split: PageSplit) -> tuple[PanelsScript, list[CraftChange]]:
    """`doc` with what craft_errors refuses put right, each by the smallest change in camera or
    emphasis: a scene opens on its panel widened to `wide`; the panel completing a shot run takes
    another angle; the second of two talking close-ups widens to `bust`; a page's top emphasis is
    raised to LEAD_MARGIN over the median (capped at 1, then the median lowered to keep the margin).
    A continuation whose shot or angle no longer matches its source loses the link. Repeats until
    nothing is left or a pass changes nothing. Beside it, every field that ended up changed, in
    reading order: its first value, its last, and the rule that set the last."""
    doc = doc.model_copy(deep=True)
    moved: dict = {}  # (panel id, field) -> [before, after, rule]

    def put(p, name: str, value, rule: str) -> bool:
        if getattr(p, name) == value:
            return False
        moved.setdefault((p.id, name), [getattr(p, name), None, None])[1:] = [value, rule]
        setattr(p, name, value)
        return True

    for _ in range(4 * max(1, len(doc.panels))):
        changed = False
        for m in _measure(doc, split):
            for _, _, p in m["opens"]:
                if p.shot not in OPENING_SHOTS:
                    changed |= put(p, "shot", "wide", "opens_wide")
            for _, k, p in m["repeats"]:
                changed |= put(p, "angle", next(a for a in ("above", "below", "eye_level") if a != m["panels"][k - 1][1].angle), "shots")
            for i, _, _, _ in m["close_ups"]:
                changed |= put(doc.panels[i], "shot", "bust", "close_ups")
            if m["lead"] and m["lead"][0] < LEAD_MARGIN - 1e-9:
                _, i, _, top, med = m["lead"]
                ps = [p for _, p in m["panels"]]
                changed |= put(doc.panels[i], "emphasis", min(1.0, med + LEAD_MARGIN), "dominant")
                for p in ps:
                    if p is not doc.panels[i]:
                        changed |= put(p, "emphasis", min(p.emphasis, round(doc.panels[i].emphasis - LEAD_MARGIN, 4)), "dominant")
        by_id = {p.id: p for p in doc.panels}
        for p in doc.panels:
            t = by_id.get(p.continues_from)
            if t is not None and (t.shot, t.angle) != (p.shot, p.angle):
                changed |= put(p, "continues_from", None, "continuation")
        if not changed:
            break
    plain = lambda v: str(v) if isinstance(v, uuid.UUID) else v
    changes = []
    for sp, ps in _pages(doc, split):
        for k, (_, p) in enumerate(ps):
            for name in ("shot", "angle", "emphasis", "continues_from"):
                was, now, rule = moved.get((p.id, name), (None, None, None))
                if rule is not None and was != now:  # moved away and back: nothing changed
                    changes.append(CraftChange(panel_id=p.id, page=sp.index + 1, panel=k + 1, field=name,
                                               before=plain(was), after=plain(now), rule=rule))  # fmt: skip
    return doc, changes


def craft_report(doc: PanelsScript | None, split: PageSplit | None, limits: EpisodeSettings,
                 frames: dict[str, list[list[float]]]) -> list[dict]:
    """Per split page, every checklist row the script or the layout decides, each
    {rule, status: pass | fail | na, value, limit, refuses}: refuses rows fail check_panels too,
    the rest are notices. `frames`: page id -> its layout's boxes (x0, y0, x1, y1) in reading order,
    for the pages that have a layout (tiers, order, dominant_area); the others read na."""
    if doc is None or split is None:
        return []
    row = lambda rule, ok, value, limit=None, refuses=False: {
        "rule": rule, "status": "na" if ok is None else "pass" if ok else "fail", "value": value, "limit": limit, "refuses": refuses}
    out = []
    for m in _measure(doc, split):
        ps = [p for _, p in m["panels"]]
        n, opens = len(ps), [p.shot for _, _, p in m["opens"]]
        lead = m["lead"][0] if m["lead"] else None
        rows = [
            row("panels", PANEL_RANGE[0] <= n <= PANEL_RANGE[1], n, list(PANEL_RANGE)),
            row("shots", m["run"] < SAME_RUN if n else None, m["run"], SAME_RUN - 1, True),
            row("opens_wide", all(s in OPENING_SHOTS for s in opens) if opens else None, opens, list(OPENING_SHOTS), True),
            row("dominant", None if lead is None else lead >= LEAD_MARGIN - 1e-9, lead, LEAD_MARGIN, True),
            row("close_ups", not m["close_ups"] if n else None, len(m["close_ups"]), 0, True),
            row("sfx", sum(len(p.sfx) for p in ps) <= MAX_SFX, sum(len(p.sfx) for p in ps), MAX_SFX, True),
            row("lines", max((len(p.lines) for p in ps), default=0) <= limits.bubbles_per_panel,
                max((len(p.lines) for p in ps), default=0), limits.bubbles_per_panel, True),
        ]  # fmt: skip
        boxes = frames.get(str(m["page"].id))
        parts = layouts.structure(boxes) if boxes else {}
        rows += [row(rule, None if not parts else parts[k] == 0, round(parts[k], 4) if parts else None, 0)
                 for rule, k in (("tiers", "tiers"), ("order", "order"), ("dominant_area", "dominant"))]  # fmt: skip
        out.append({"page_id": str(m["page"].id), "page": m["page"].index + 1, "rows": rows})
    return out


def voice(line: DraftLine, cast_of: dict) -> dict:
    """A line's speaker_ref and emotion (`cast_of`: answer key -> cast ref). A line naming no
    speaker is narration, as the instructions say, whatever emotion it was given: kept as speech it
    would be a balloon with no tail, which stops an automatic run at the balloons (live: a model
    wrote a speakerless `normal` line)."""
    if line.speaker is not None:
        return {"speaker_ref": cast_of[line.speaker.strip()], "emotion": line.emotion}
    return {"speaker_ref": None, "emotion": "narration"}


def trim_prose(text: str) -> str:
    """A prose cut to PROSE[1] characters: at its last full sentence within them, else its last
    whole word."""
    text = text.strip()
    if len(text) <= PROSE[1]:
        return text
    head = text[:PROSE[1] + 1]
    end = max(head.rfind(". "), head.rfind("! "), head.rfind("? "))
    return head[:end + 1] if end > 0 else head[:head.rfind(" ")].rstrip(" ,;")


def build_panels(draft: PanelsDraft, snap: dict, layout: list[dict], scene_ids: list[str], settle: bool = False) -> PanelsScript:
    """The draft as a stored panel script, or ValueError listing every reason it is refused. Keys
    become ids: panel j of page i takes the id of that page's panel j (`layout[i]`: the episode's
    page with the split page's id, its panels in reading order with their line ids, and its sound
    ids), line k of a panel that panel's line k, and the page's sounds its sound ids in order, so
    accepting updates those objects; scene i takes the episode's scene i (`scene_ids`). The listed
    extras keep their ids; new ones get new ids. `settle`: the craft rules are put right
    (settle_craft) before the check rather than refused, and what that changed is stored as the
    script's `settled`."""
    pages, errors = snap["pages"], []
    fixed = {f"x{i}": f"extra:{e['id']}" for i, e in enumerate(snap["extras"], 1)}
    locs = {f"l{i}": l["id"] for i, l in enumerate(snap["locations"], 1)}

    def keyed(items, what) -> dict[str, int]:
        seen = {}
        for i, x in enumerate(items):
            k = x.key.strip()
            if not k:
                errors.append(f"{what}.{i}.key: empty")
            elif k in seen:
                errors.append(f"{what}.{i}.key: {k!r} is used twice")
            seen.setdefault(k, i)
        return seen

    scene_keys, new_keys, panel_keys = keyed(draft.scenes, "scenes"), keyed(draft.extras, "extras"), keyed(draft.panels, "panels")
    cast_of = {f"c{i}": f"lead:{c['id']}" for i, c in enumerate(snap["leads"], 1)} | fixed
    for k, i in new_keys.items():
        if k in cast_of:
            errors.append(f"extras.{i}.key: {k!r} is already listed; a new extra takes a new key")
    new_ids = {k: str(uuid.uuid4()) for k in new_keys if k not in cast_of}
    cast_of |= {k: f"extra:{v}" for k, v in new_ids.items()}
    # A key the list does not hold is most often a person the beats name who is not a listed
    # character; the message says where such a person goes, so the repair can put them there.
    listed = (", ".join(cast_of) or "none listed") + "; anyone else drawn is declared under extras with a new x key"
    if len(fixed) + len(new_keys) > MAX_EXTRAS:
        errors.append(f"extras: {len(new_keys)} new extras; the episode holds at most {MAX_EXTRAS}")
    used = {p.scene.strip() for p in draft.panels}
    for i, s in enumerate(draft.scenes):
        if s.location is not None and s.location.strip() not in locs:
            errors.append(f"scenes.{i}.location: {s.location!r} is not a listed location key ({', '.join(locs) or 'none listed'})")
        if s.key.strip() not in used:  # so an answer holds no more scenes than panels, as budget() counts
            errors.append(f"scenes.{i}: {s.key.strip()!r} is in no panel; list only the scenes panels happen in")
        errors += [f"scenes.{i}.staging: {r!r} is not a listed character or extra key ({listed})" for r in s.staging if r.strip() not in cast_of]
    for i, p in enumerate(draft.panels):
        cast = [r.strip() for r in p.cast]
        if not 1 <= p.page <= len(pages):
            errors.append(f"panels.{i}.page: {p.page}; the pages are 1 to {len(pages)}")
        if p.scene.strip() not in scene_keys:
            errors.append(f"panels.{i}.scene: {p.scene!r} is not a scene key")
        errors += [f"panels.{i}.cast: {r!r} is not a listed character or extra key ({listed})" for r in cast if r not in cast_of]
        for j, line in enumerate(p.lines):
            if line.speaker is not None and line.speaker.strip() not in cast:
                errors.append(f"panels.{i}.lines.{j}.speaker: {line.speaker!r} is not in the panel's cast")
        for j, x in enumerate(p.sfx):
            if x.size.strip() not in ("small", "medium", "large"):
                errors.append(f"panels.{i}.sfx.{j}.size: {x.size!r}; one of small, medium, large")
            if (x.anchor or "action").strip() not in ("action", *cast):
                errors.append(f"panels.{i}.sfx.{j}.anchor: {x.anchor!r} is neither 'action' nor in the panel's cast")
        if p.continues_from is not None and p.continues_from.strip() not in panel_keys:
            errors.append(f"panels.{i}.continues_from: {p.continues_from!r} is not a panel key")
        # A prose outside PROSE goes back once. The repaired answer (`settle`, as the craft rules)
        # has an overlong prose cut to PROSE[1] (trim_prose) and is judged as stored: it must still
        # hold PROSE[0] characters, or the script is refused rather than stored short.
        if not settle and not PROSE[0] <= len(p.prose.strip()) <= PROSE[1]:
            errors.append(f"panels.{i}.prose: {len(p.prose.strip())} characters; write {PROSE[0]} to {PROSE[1]}")
        elif settle and len(trim_prose(p.prose)) < PROSE[0]:
            errors.append(f"panels.{i}.prose: {len(trim_prose(p.prose))} characters as kept; write {PROSE[0]} to {PROSE[1]}")
    for i, s in enumerate(draft.scenes):
        if not s.setting.strip():
            errors.append(f"scenes.{i}.setting: empty; describe the place in 2 to 3 sentences")
    if errors:
        raise ValueError(errors)

    ids, raw = {}, []
    for pi, page in enumerate(pages):
        known = layout[pi] if pi < len(layout) else {"panels": [], "sfx": []}
        sfx_ids = iter(known["sfx"])
        on_page = [p for p in draft.panels if p.page == pi + 1]
        for order, p in enumerate(on_page):
            held = known["panels"][order] if order < len(known["panels"]) else {"id": str(uuid.uuid4()), "lines": []}
            ids[p.key.strip()] = held["id"]
            line_ids = iter(held["lines"])
            raw.append({
                "id": held["id"], "page_id": page["id"], "order": order, "scene_id": p.scene.strip(),
                "cast_refs": list(dict.fromkeys(cast_of[r.strip()] for r in p.cast)), "shot": p.shot.strip(),
                "angle": p.angle.strip(), "action_tags": p.action_tags.strip(), "composition": p.composition.strip(),
                "visual_tags": p.visual_tags.strip(), "prose": trim_prose(p.prose), "emphasis": p.emphasis, "continues_from": p.continues_from,
                "lines": [{"id": next(line_ids, str(uuid.uuid4())), **voice(line, cast_of),
                           "text": line.text.strip()} for line in p.lines],
                "sfx": [{"id": next(sfx_ids, str(uuid.uuid4())), "text": x.text.strip(), "rotation_hint": x.rotation,
                         "size": x.size.strip(), "anchor": None if (a := (x.anchor or "action").strip()) == "action" else cast_of[a]}
                        for x in p.sfx],
            })  # fmt: skip
    scene_id = {k: scene_ids[i] if i < len(scene_ids) else str(uuid.uuid4()) for k, i in scene_keys.items()}
    for p in raw:
        p["scene_id"] = scene_id[p["scene_id"]]
        p["continues_from"] = ids[p["continues_from"].strip()] if p["continues_from"] is not None else None
    doc = {
        "scenes": [
            {"id": scene_id[s.key.strip()], "location_id": locs[s.location.strip()] if s.location is not None else None,
             "lighting_tags": s.lighting_tags.strip(), "time_tags": s.time_tags.strip(),
             "staging": [cast_of[r.strip()] for r in s.staging], "setting": s.setting.strip()}
            for s in draft.scenes
        ],
        "extras": [*snap["extras"], *({"id": new_ids[x.key.strip()], "name": x.name.strip(), "tags": x.tags.strip()} for x in draft.extras)],
        "panels": raw,
        "source_snapshot_hash": prompts.digest(snap),
    }  # fmt: skip
    try:
        out = PanelsScript.model_validate(doc)
    except ValidationError as e:
        raise ValueError(reasons(e)) from None
    if settle:
        out, changes = settle_craft(out, frame(snap))
        out.settled = changes
    if errors := check_panels(out, frame(snap), EpisodeSettings.model_validate(snap["limits"]), {c["id"] for c in snap["leads"]}):
        raise ValueError(errors)
    return out


def frame(snap: dict) -> PageSplit:
    """The snapshot's pages as a split, for check_panels: only their ids, order and panel counts."""
    return PageSplit.model_validate({"pages": [
        {"id": p["id"], "index": i, "side": side(i), "beat_ids": [uuid.uuid4()], "summary": "-", "target_panel_count": p["panels"]}
        for i, p in enumerate(snap["pages"])
    ]})  # fmt: skip


class DraftMore(BaseModel):
    key: Key
    sentences: English(PROSE[1])


class MoreDraft(BaseModel):
    """What the model answers when asked to lengthen short proses: sentences to append, by panel key."""

    panels: list[DraftMore]


# The calls one answer gets to bring its short proses up to PROSE[0]. Asked for 500 to 700
# characters, Gemini writes a 39-panel answer at a median of 130 to 360 (fifth run: every panel
# short in 9 of 9 first answers, and the whole-answer repair then left up to 32 short or overran
# PROSE_CEILING). Asked for sentences to append, it reached PROSE in two calls in 3 of 3 replays.
PROSE_PASSES = 3
MORE = (
    "You add to the prose descriptions of manga panels for an illustrator. Each prose below is too short by the number "
    "of characters given. For each, write only the new sentences to append after it, at least that many characters of "
    "English prose, on what it does not yet say: the camera and the depth (foreground, middle ground, background, the "
    "perspective of the floor and walls), where each person stands and how far from the camera, their pose, gesture and "
    f"expression, what each wears with its colours, and {HEIGHTS}. Never repeat what it says. "
    "People are named by what they are, never by their names. Answer every key given."
)


def lengthen(expander, draft: PanelsDraft, provider: str, model: str, check_cancel, context: int | None) -> list[dict]:
    """The draft's proses under PROSE[0] lengthened in place: the model writes sentences to append
    and they are appended, cut at PROSE[1] (trim_prose), in at most PROSE_PASSES calls, each asking
    only for the proses still short. A prose stays as the model last left it; build_panels judges
    it. One usage entry per call (`lengthened`: how many proses it was asked for)."""
    usage = []
    for _ in range(PROSE_PASSES):
        short = {p.key.strip(): p for p in draft.panels if len(p.prose.strip()) < PROSE[0]}
        if not short:
            break
        check_cancel()
        listing = "\n".join(json.dumps({"key": k, "shot": p.shot, "angle": p.angle, "composition": p.composition, "prose": p.prose.strip(),
                                        "too short by": PROSE[0] - len(p.prose.strip())}) for k, p in short.items())  # fmt: skip
        try:
            more, used = expander.generate_structured([{"role": "system", "content": MORE}, {"role": "user", "content": listing}],
                                                      provider, model, MoreDraft, context)  # fmt: skip
        except ValidationError as e:  # a refused answer spends the pass; the next one asks again
            usage.append({**(getattr(expander, "last_usage", None) or {}), "lengthened": len(short), "refused": reasons(e)})
            continue
        usage.append({**used, "lengthened": len(short)})
        for x in more.panels if more else []:
            if (p := short.get(x.key.strip())) and x.sentences.strip():
                p.prose = trim_prose(f"{p.prose.strip()} {x.sentences.strip()}")
    return usage


SpokenActor = CastRef | Annotated[str, StringConstraints(pattern=r"^entity:.{1,48}$")] | Literal["none"]


class SpokenMeaning(BaseModel):
    """The model's separate readings of the source and candidate, within the same call."""

    actor: SpokenActor
    recipient: SpokenActor | None
    action: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    qualifiers: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]
    tense: Literal["past", "present", "future", "unspecified"]
    speech_act: Literal["offer", "request", "refusal", "question", "statement", "other"]
    negated: bool
    register_level: Literal["informal", "polite", "formal", "mixed", "neutral"]


class SpokenLine(BaseModel):
    key: Key
    text: str
    source_text: str
    source_meaning: SpokenMeaning | None
    rewritten_meaning: SpokenMeaning | None


class SpokenDraft(BaseModel):
    """What the model answers when asked to rewrite the lines as spoken Korean, by line key."""

    lines: list[SpokenLine]


# The dialogue pass: written inside the English panel script, the Korean lines came out as
# translationese the person could not read (fifth run, 2026-11-09). One more call, instructed in
# Korean, rewrites every line as said aloud; who says it, how, and what it tells stay the same.
SPOKEN = """\
너는 한국 만화의 대사를 다듬는 작가다. 아래 대사는 영어로 생각하고 옮긴 번역투라 어색하다. \
각 대사를 그 장면에서 그 인물이 실제로 입 밖에 낼 말로 다시 써라.
- 구어체로. 문어체 어미, 번역투 표현("그것은", "~하는 중이다", "~하지 않을 수 없다", "정말로", "매우"), \
굳이 없어도 되는 주어와 대명사("나는", "너는", "그녀는")는 빼라.
- 대사가 전하는 뜻(정보, 감정, 의도)은 하나도 빼지 마라. 줄이려고 뜻을 잘라내지 말고, 어색하지 않으면 원래 길이 그대로 둬도 된다.
- 감정을 설명하지 말고 말투로 드러내라. 오글거리는 표현, 상투적인 명대사, 느끼한 고백조는 쓰지 마라.
- 원문의 반말·존댓말, 성격, 나이를 지켜라. 또래라는 이유로 존댓말을 반말로 바꾸지 마라.
- 문장부호는 말투대로 살려라. 묻는 말은 물음표로, 외치거나 놀란 말은 느낌표로 끝내고, 말끝을 흐리면 말줄임표를 써라.
- 생각(thought)은 혼잣말처럼, 외침(shout)은 짧고 세게, 속삭임(whisper)은 낮게.
- 내레이션은 담백한 평서문 한두 마디. 물음표로 끝나는 내레이션, 독자에게 묻는 질문, 교훈조 마무리는 쓰지 마라.
- 줄거리, 정보, 말하는 사람, 대사 순서는 바꾸지 마라. 대사 하나는 공백과 문장부호를 포함해 {max_chars}자 이내.
- 문맥은 생략된 주체를 파악하는 데만 써라. 원문과 장면이 모순되면 대사로 사건을 고치지 말고 원문을 그대로 답하라.
- 도움을 주겠다는 제안과 도움을 달라는 부탁, 도움을 받지 않겠다는 거절을 구분하라. \
행동하는 사람과 받는 사람, 부정의 범위를 바꾸지 마라. 확신할 수 없으면 원문을 그대로 답하라.
- 받은 key마다 하나씩 답하라. source_text에는 원문을 그대로 복사하라.
- source_meaning은 원문에서 먼저, rewritten_meaning은 완성된 text에서 별도로 읽어라. \
actor(실제로 행동할 사람), recipient(그 행동을 받는 사람, 없으면 null)는 이름이 아니라 주어진 인물 ref(예: lead:1)를 그대로 써라. \
사물이나 날씨는 entity:로 시작하는 고유 명칭(예: entity:rain)을 쓰고, 행동이 없으면 actor는 none으로 써라. \
action은 행동과 대상을 짧은 기본형으로, 같은 행동은 같은 표현으로 써라. \
qualifiers에는 소유자, 이유, 조건, 능력, 대상의 한정 등 action만으로 담지 못한 정보를 모두 써라. 없으면 빈 문자열이다. \
tense는 past, present, future, unspecified 중 하나로 사건의 시제를 각각 읽어라. 내레이션도 과거를 현재로 바꾸지 마라. \
원문과 완성된 text에서 각각 읽고 같은 정보만 같은 표현으로 써라. 문맥에서 잃어버린 정보를 채워 넣어 같다고 하지 마라. \
특히 내 짐이 무거워서 남을 못 돕는 말과 남의 짐이 무거워서 못 드는 말을 구분하고, 도움을 주는 뜻의 주다·드리다를 지워 뜻을 흐리지 마라. \
speech_act는 offer(제안), request(부탁), refusal(거절), question(질문), statement(서술), other 중 하나다. \
negated는 그 행동을 부정하는지, register_level은 informal, polite, formal, mixed, neutral 중 하나다. \
여러 행동이나 중의성 때문에 이 한 묶음으로 뜻을 다 담을 수 없으면 두 meaning을 null로 쓰고 원문을 유지하라. \
두 meaning이 다르면 text를 원문으로 되돌리고 다시 읽어라."""


def narration_past(text: str) -> tuple[bool, ...] | None:
    """Past markers in plain Korean declaratives; unknown endings keep their original wording."""
    # shortcut: only plain -다 narration is parsed; keep other forms until broader grammar is justified.
    out = []
    for sentence in filter(None, (s.strip() for s in re.split(r"[.!?…]+", text))):
        if len(sentence) < 2 or not sentence.endswith("다"):
            return None
        ending = sentence[-2]
        # Korean past -았/었- also contracts to 갔/왔/했/렸; present 있다 and future -겠다 are exceptions.
        out.append("가" <= ending <= "힣" and (ord(ending) - ord("가")) % 28 == 20 and ending not in ("있", "겠"))
    return tuple(out) or None


def punctuation(text: str) -> tuple[str, ...]:
    """Keep all Unicode punctuation and symbols, including quotation and narration marks."""
    return tuple(c for c in text if unicodedata.category(c)[0] in "PS")


def speak(expander, doc: PanelsScript, snap: dict, provider: str, model: str, check_cancel, context: int | None) -> dict | None:
    """The script's lines rewritten in place as spoken Korean (SPOKEN), in one call. A line takes
    its rewrite only when its separate source/candidate readings agree, punctuation is kept,
    it is not blank, within max_chars and a valid Line (at most MAX_BREAKS breaks); otherwise, or when the
    answer is refused, it keeps its text. The usage entry (`spoken`: lines asked, `rewritten`: lines
    changed), or None when the script has no lines."""
    names = {f"lead:{c['id']}": c["name"] for c in snap["leads"]} | {f"extra:{e.id}": e.name for e in doc.extras}
    tags = {f"lead:{c['id']}": c.get("tags", "") for c in snap["leads"]} | {f"extra:{e.id}": e.tags for e in doc.extras}
    limit = snap["limits"]["max_chars"]
    summary = {p["id"]: p["summary"] for p in snap["pages"]}
    keyed, listing, pages = {}, [], []
    for p in doc.panels:
        if p.page_id not in pages:
            pages.append(p.page_id)
            listing.append(f"[{len(pages)}쪽] {summary.get(str(p.page_id), '')}")
        listing.append(json.dumps({"panel": str(p.id), "cast": {r: {"name": names.get(r, r), "tags": tags.get(r, "")} for r in p.cast_refs},
                                   "action": p.action_tags, "composition": p.composition, "prose": p.prose},
                                  ensure_ascii=False))
        for line in p.lines:
            keyed[k := f"L{len(keyed) + 1}"] = line
            listing.append(json.dumps({"key": k, "shot": p.shot, "who": [names.get(r, r) for r in p.cast_refs],
                                       "speaker": line.speaker_ref,
                                       "emotion": line.emotion, "text": line.text}, ensure_ascii=False))  # fmt: skip
    if not keyed:
        return None
    check_cancel()
    sent = [{"role": "system", "content": SPOKEN.format(max_chars=limit)},
            {"role": "user", "content": "줄거리: " + " ".join(b["summary"] for b in snap["beats"]) + "\n" + "\n".join(listing)}]
    # The richer answer must still fit the selected model; never split it into extra calls.
    capacity, answer_limit = HOSTED_LIMITS.get(provider, (context or 32768, context or 32768))
    output = tokens('{"lines": []}') + sum(SPOKEN_LINE_FRAME + limit + MAX_BREAKS * 4
                                          + tokens(json.dumps(line.text, ensure_ascii=False)) for line in keyed.values())
    if output > answer_limit or output + sum(tokens(m["content"]) + 8 for m in sent) > capacity:
        return {"spoken": len(keyed), "rewritten": 0, "refused": ["dialogue meaning check exceeds the model token budget"]}
    try:
        spoken, used = expander.generate_structured(sent, provider, model, SpokenDraft, context)
    except ValidationError as e:
        return {**(getattr(expander, "last_usage", None) or {}), "spoken": len(keyed), "rewritten": 0, "refused": reasons(e)}
    changed, retained = 0, []
    counts = {x.key.strip(): 0 for x in spoken.lines} if spoken else {}
    for x in spoken.lines if spoken else []:
        counts[x.key.strip()] += 1
    for x in spoken.lines if spoken else []:
        key = x.key.strip()
        if not (line := keyed.get(key)):
            continue
        t = x.text.strip()
        reason = None
        if counts[key] != 1 or x.source_text != line.text:
            reason = "source_identity"
        elif x.source_meaning is None or x.source_meaning != x.rewritten_meaning:
            reason = "meaning"
        elif any(r and r.startswith(("lead:", "extra:")) and r not in names
                 for r in (x.source_meaning.actor, x.source_meaning.recipient)):
            reason = "meaning"
        elif punctuation(t) != punctuation(line.text):
            reason = "punctuation"
        elif (line.emotion == "narration" or line.speaker_ref is None) and (
            narration_past(line.text) is None or narration_past(t) != narration_past(line.text)
        ):
            reason = "narration_time"
        else:
            try:  # assignment skips Line's validators; validate before storing
                t = Line.model_validate({**line.model_dump(), "text": t}).text
                if not t or length(t) > limit:
                    reason = "format"
            except ValidationError:
                reason = "format"
        if reason:
            retained.append({"key": key, "reason": reason})
        elif t != line.text:
            line.text = t
            changed += 1
    return {**used, "spoken": len(keyed), "rewritten": changed, **({"retained": retained} if retained else {})}


def generate_panels(expander, snap: dict, layout: list[dict], scene_ids: list[str], provider: str, model: str,
                    check_cancel, context: int | None) -> tuple[PanelsScript, list[dict]]:
    # The repaired answer gets the craft rules put right instead of a refusal: one craft slip must
    # not stop a whole episode, and the first refusal still lets the model choose its own fix.
    # Each answer's short proses are lengthened before it is judged.
    more: list[dict] = []

    def built(d: PanelsDraft, settle: bool = False) -> PanelsScript:
        more.extend(lengthen(expander, d, provider, model, check_cancel, context))
        return build_panels(d, snap, layout, scene_ids, settle)

    doc, usage = generate(expander, panel_messages(snap), PanelsDraft, built, "panel script", provider, model, check_cancel,
                          context, lambda d: built(d, settle=True))  # fmt: skip
    said = speak(expander, doc, snap, provider, model, check_cancel, context)
    return doc, usage + more + ([said] if said else [])


# The response budget. No tokenizer is at hand, so the count is a deliberate overestimate: every
# non-ASCII character (Hangul) a token, ASCII three characters a token.


def tokens(text: str) -> int:
    wide = sum(ord(ch) > 127 for ch in text)
    return wide + -(-(len(text) - wide) // 3)


def _frame(draft: BaseModel, depth: int) -> int:
    """The tokens of one draft object's JSON with its free text empty: field names, punctuation,
    and its keys, closed fields and numbers at their longest, written indented as deep as it sits
    in the answer (a model may indent), a list separator included."""
    text = json.dumps(draft.model_dump(mode="json"), indent=2, ensure_ascii=False)
    return tokens(text + " " * (2 * depth) * (text.count("\n") + 1)) + 1


_K, _NUM = "k" * 12, -0.12345678901234567  # the longest key; a float as long as JSON writes one
_LONGEST = lambda closed: max(get_args(closed), key=len)
PANEL_FRAME = _frame(DraftPanel(key=_K, page=16, scene=_K, cast=[_K] * (MAX_LEADS + MAX_PANEL_EXTRAS), shot=_LONGEST(Shot), angle=_LONGEST(Angle),
                                emphasis=_NUM, continues_from=_K), 2)  # fmt: skip
LINE_FRAME = _frame(DraftLine(speaker=_K, emotion=_LONGEST(Emotion), text="\r\n" * MAX_BREAKS), 4)  # breaks are not counted characters; CRLF is one
SFX_FRAME = _frame(DraftSfx(text="", size=_K, anchor=_K, rotation=_NUM), 4)
SCENE_FRAME = _frame(DraftScene(key=_K, location=_K, staging=[_K] * MAX_STAGED), 2)
EXTRA_FRAME = _frame(DraftExtra(key=_K, name="", tags=""), 2)
ANSWER_FRAME = _frame(PanelsDraft(scenes=[], extras=[], panels=[]), 0)
_MEANING = SpokenMeaning(actor="entity:" + "가" * 48, recipient="entity:" + "가" * 48, action="가" * 200,
                         qualifiers="가" * 200, tense="unspecified", speech_act="statement", negated=False, register_level="informal")
SPOKEN_LINE_FRAME = _frame(SpokenLine(key=_K, text="", source_text="", source_meaning=_MEANING, rewritten_meaning=_MEANING), 2)


def budget(snap: dict, provider: str, local_context: int) -> dict:
    """The tokens a panel call may need at worst, checked before anything is sent: the prompt of
    the repair call (the messages as counted and the longest repair() can send), and an answer in which every panel fills its tag fields, its lines and its sounds to
    their bounds, with a scene per panel (up to MAX_SCENES; build_panels refuses a scene no panel
    is in) and every extra still free. Raises
    ValueError when the provider cannot hold it (16 × 8 panels is a schema ceiling, not a promise
    that any model writes them in one answer)."""
    lim, n = snap["limits"], sum(p["panels"] for p in snap["pages"])
    per_panel = (PANEL_FRAME + tokens("x" * (200 + 200 + 300 + PROSE_CEILING)) + lim["bubbles_per_panel"] * (lim["max_chars"] + LINE_FRAME)
                 + MAX_PANEL_SFX * (12 + SFX_FRAME))  # fmt: skip
    per_scene, per_extra = SCENE_FRAME + tokens("x" * (400 + SETTING)), EXTRA_FRAME + 64 + tokens("x" * 300)
    output = ANSWER_FRAME + n * per_panel + min(n, MAX_SCENES) * per_scene + (MAX_EXTRAS - len(snap["extras"])) * per_extra
    # The prompt of the repair call, the larger of the two: the messages and the longest repair.
    worst = repair(["가" * REPAIR_CHARS] * (REPAIR_REASONS + 1))
    prompt = sum(tokens(m["content"]) + 8 for m in [*panel_messages(snap), {"content": worst}])
    context, answer = HOSTED_LIMITS.get(provider, (local_context, local_context))
    out = {"prompt": prompt, "output": output, "panels": n, "context": context, "output_limit": answer}
    if prompt + output > context or output > answer:
        holds = f"{answer} answer tokens" if output > answer else f"{context} tokens"
        other = "; or write with Gemini or DeepSeek" if provider == "local" else ""
        raise ValueError(
            f"the panel script of {n} panels needs up to {prompt + output} tokens ({prompt} prompt, {output} answer at "
            f"worst) and the {provider} model holds {holds}: lower the pages' panel counts or the line limits{other}"
        )
    return out
