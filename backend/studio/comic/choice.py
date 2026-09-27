"""A page's layout as a typed Choice (phase 11): one question per page, built once, asked of hosted
Jev (TypeSafe) here and of local Mica in phase 12, word for word.

The question: `state` holds the page's intent (side, turn hook, emphasis hint and, per panel in
reading order, shot, angle, action tags, each written line's length and emphasis; never a line's
text, an image, a sheet or a note; the hook, hint and tags go as written, names in them included)
and each shortlisted layout's frames on one line each; the one named
question `layout` offers L01…Lnn, the shortlist (layouts.shortlist) in its order, plus NONE, which
takes the generated layout (layouts.fallback). The sidecar `mapping` names the layout each label
stands for and `frames` its geometry; neither is sent. `hash` covers exactly what is sent and the
mapping, so two providers asked the same hash were asked the same thing.

Size: phase 12's Mica holds 4096 tokens with its template and answer. A question over BUDGET
estimated tokens (TOKENS_PER_BYTE, measured on Jev) is made shorter step by step (LEVELS), the
same way for every provider.

The adapter never makes an answer up: a missing key, a refused or failed call, or an answer that
names no offered label or carries a probability that is not a finite 0–1 is a ChoiceError the
user sees and asks again after. The SDK retries only 408/429/5xx, timeouts and dropped
connections, twice within RETRY_SECONDS.
"""

import json
import math
import os
import time

import httpx2
from typesafe_sdk import (
    RetryPolicy,
    TypeSafeAPIConnectionError,
    TypeSafeAPIError,
    TypeSafeAPIResponseValidationError,
    TypeSafeAPITimeoutError,
    TypeSafeAuthenticationError,
    TypeSafeClient,
    TypeSafeError,
    TypeSafePermissionDeniedError,
    TypeSafeRateLimitError,
)

from studio.comic import layouts
from studio.comic.models import length
from studio.comic.prompts import digest

VERSION = 1  # of the question's form; a change makes every stored answer stale
PROVIDER = "jev"
MODEL = "jev-latest"  # the alias asked; each answer stores the concrete model that answered
KEY = "TYPESAFE_API_KEY"
NONE = "NONE"
BUDGET = 3072
TIMEOUT = 20.0  # seconds per HTTP attempt
RETRY_SECONDS = 45.0
INSTRUCTIONS = (
    "Choose the layout for this manga page. It reads right to left, then top to bottom; panel n takes "
    "frame n. Pick the layout whose frames best fit each panel's shot, action, dialogue and emphasis, "
    "the most emphasized panel in the largest frame; NONE if none fits. Frames are listed in reading "
    "order as 'n: x<left>-<right> y<top>-<bottom>' in page fractions from the top left, then shape and "
    "share of the panel area. line_lengths: characters per written line."
)
NONE_TEXT = "No candidate fits; a layout is generated from the page intent instead."
# Each step makes the question shorter: 1 cuts the action tags and hints to TRIM characters, 2 drops
# each frame's shape and area (its coordinates hold both), 3 drops the action tags and hints, 4
# sends no frames, only each layout's description. Measured on the shipped library at 12
# candidates (tokens as estimated below): every count 1–8 keeps its frames' coordinates, 8 panels
# at level 2 without script text and at level 3 with 200-character hooks, hints and action tags.
LEVELS = 5
TRIM = 60
# Tokens per UTF-8 byte of the sent JSON. Jev counted 2436 and 2109 input tokens for 4182 and 3664
# bytes (0.58, 2026-09-27); rounded up. Phase 12 counts with Mica's own tokenizer and refuses what
# still does not fit.
TOKENS_PER_BYTE = 0.6


class ChoiceError(Exception):
    """A layout Choice that did not answer; the message says why and never holds the key."""


def key_set() -> bool:
    return bool(os.environ.get(KEY, "").strip())  # read per call: settings.load() reads .env at start


def page_intent(page, sc) -> dict:
    """What the question tells the chooser about a page (see the module docstring)."""
    written = {p.id: p for p in sc.panels.panels} if sc.panels else {}
    split = next((sp for sp in sc.page_split.pages if sp.id == page.id), None) if sc.page_split else None
    return {
        "side": page.side,
        "turn_hook": split.turn_hook if split else None,
        "emphasis_hint": (split.emphasis_hint or None) if split else None,
        "panels": [
            {"panel": i + 1, "shot": p.shot, "angle": p.angle,
             "action": written[p.id].action_tags if p.id in written else "",
             "line_lengths": [length(x.text) for x in p.lines if x.text.strip()],
             "emphasis": written[p.id].emphasis if p.id in written else 0.5}
            for i, p in enumerate(page.in_order())
        ],
    }  # fmt: skip


def input_hash(want: dict, intent: dict, manifest_hash: str) -> str:
    """What a page's question is made from (the shortlist follows from it): a stored answer whose
    page no longer hashes the same is stale."""
    return digest({"v": VERSION, "rank": layouts.RANK_VERSION, "library": manifest_hash, "want": want, "intent": intent})


def _num(v: float) -> str:
    return f"{v:.2f}".removeprefix("0")  # .06: page fractions, 0–1


def _frames(panels: list[dict], level: int) -> str:
    """A layout's frames on one line, in reading order (the form INSTRUCTIONS explains)."""
    out = []
    for p in panels:
        (x0, y0), _, (x1, y1), _ = p["polygon"]
        more = f" {layouts.shape(p['ratio'])} {round(p['area'] * 100)}%" if level < 2 else ""
        out.append(f"{p['order'] + 1}: x{_num(x0)}-{_num(x1)} y{_num(y0)}-{_num(y1)}{more}")
    return "; ".join(out)


def _at(intent: dict, level: int) -> dict:
    """The intent as sent at `level`: panels in reading order (their place says their number), and
    no key that holds nothing."""
    cut = (lambda s: s) if level == 0 else (lambda s: s[:TRIM] if s else s) if level < 3 else (lambda s: None)
    full = {**intent, "turn_hook": cut(intent["turn_hook"]), "emphasis_hint": cut(intent["emphasis_hint"]),
            "panels": [{k: v for k, v in {**p, "action": cut(p["action"])}.items() if k != "panel" and v not in (None, "", [])}
                       for p in intent["panels"]]}  # fmt: skip
    return {k: v for k, v in full.items() if v is not None}


def tokens(sent: dict) -> int:
    return math.ceil(len(json.dumps(sent, ensure_ascii=False, sort_keys=True).encode()) * TOKENS_PER_BYTE)


def question(intent: dict, candidates: list[dict], fallback: dict, page_hash: str) -> dict:
    """The page's question: what is sent (`state`, `instructions`, `criteria`), the sidecar
    (`mapping`, `frames`), the shortening `level` it took and its `hash`. Candidates as
    layouts.shortlist gives them, at most 12."""
    labels = [f"L{i + 1:02d}" for i in range(len(candidates))]
    for level in range(LEVELS):
        frames_ = {label: _frames(c["template"]["panels"], level) for label, c in zip(labels, candidates)}
        sent = {
            "state": {"page_intent": _at(intent, level), **({"layout_frames": frames_} if level < 4 else {})},
            "instructions": INSTRUCTIONS,
            "criteria": {**{label: c["template"]["description"] for label, c in zip(labels, candidates)}, NONE: NONE_TEXT},
        }
        if tokens(sent) <= BUDGET:
            break
    else:
        raise ChoiceError(f"the page's question is {tokens(sent)} estimated tokens, past {BUDGET} even at its shortest")
    mapping = {**{label: c["layout_id"] for label, c in zip(labels, candidates)}, NONE: fallback["id"]}
    frames = {
        **{label: [p["polygon"] for p in c["template"]["panels"]] for label, c in zip(labels, candidates)},
        NONE: [p["polygon"] for p in fallback["panels"]],
    }
    return {
        "version": VERSION, **sent, "mapping": mapping, "frames": frames, "level": level, "tokens": tokens(sent),
        "input_hash": page_hash, "hash": digest({"v": VERSION, **sent, "mapping": mapping}),
    }  # fmt: skip


def body(q: dict) -> tuple[dict, dict]:
    """The question as every provider sends it: the state and the one named Choice."""
    return q["state"], {"layout": {"type": "choice", "instructions": q["instructions"], "criteria": q["criteria"]}}


def connect(transport: httpx2.BaseTransport | None = None) -> TypeSafeClient:
    """A client for one run: made in the job's thread, used for its pages, closed as it ends (use it
    in `with`); never shared. ChoiceError when there is no key."""
    if not key_set():
        raise ChoiceError(f"{KEY} is not set: enter it in Settings and restart the backend")
    retry = RetryPolicy(max_retries=2, timeout=RETRY_SECONDS)
    return TypeSafeClient(api_key=os.environ[KEY].strip(), model=MODEL, retry=retry, timeout=TIMEOUT, transport=transport)


def _why(e: TypeSafeError) -> str:
    if isinstance(e, (TypeSafeAuthenticationError, TypeSafePermissionDeniedError)):
        return f"Jev refused the key ({e.status}): check {KEY} in Settings"
    if isinstance(e, TypeSafeRateLimitError):
        return "Jev is rate limiting (429) after retries: ask again later"
    if isinstance(e, TypeSafeAPITimeoutError):
        return f"Jev did not answer within {TIMEOUT:.0f} s after retries: ask again"
    if isinstance(e, TypeSafeAPIConnectionError):
        return "Jev could not be reached after retries: check the connection and ask again"
    if isinstance(e, TypeSafeAPIResponseValidationError):
        return f"Jev's answer was malformed at {e.field_path!r}"
    if isinstance(e, TypeSafeAPIError):
        return f"Jev failed: HTTP {e.status}"
    return f"Jev failed: {e}"


def ask(client: TypeSafeClient, q: dict) -> dict:
    """Jev's answer to the question as a stored LayoutChoice; ChoiceError when it gave none."""
    state, questions = body(q)
    start = time.monotonic()
    try:
        res = client.system_one(state, questions, model=MODEL)
    except TypeSafeError as e:
        raise ChoiceError(_why(e)) from None
    return answer(q, res.model, res.answers.get("layout"), time.monotonic() - start, res.usage)


def _unit(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and 0 <= v <= 1


def answer(q: dict, model: str, got, seconds: float, usage) -> dict:
    """An answer checked against the question: its label one of those offered, its confidence and
    every probability a finite number in 0–1, over offered labels only."""
    if got is None or getattr(got, "type", None) != "choice":
        raise ChoiceError("Jev's answer holds no layout choice")
    if got.choice not in q["mapping"]:
        raise ChoiceError(f"Jev chose {got.choice[:40]!r}, which was not offered")
    probs = dict(got.probabilities)
    if not set(probs) <= set(q["mapping"]) or not all(map(_unit, probs.values())) or not _unit(got.confidence):
        raise ChoiceError("Jev's probabilities are malformed: not finite 0–1 values over the offered labels")
    return {
        "provider": PROVIDER,
        "question_version": q["version"],
        "question_hash": q["hash"],
        "input_hash": q["input_hash"],
        "choice": got.choice,
        "layout_id": q["mapping"][got.choice],
        "frames": q["frames"][got.choice],
        "model_requested": MODEL,
        "model": model,
        "confidence": got.confidence,
        "probabilities": probs,
        "seconds": round(seconds, 3),
        "tokens": {"input": usage.input_tokens, "output": usage.output_tokens},
    }
