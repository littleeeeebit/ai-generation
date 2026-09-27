"""The script's first two calls: a situation and chosen leads to story beats (phase 5), accepted
beats to a page split (phase 6).

The model answers a loose schema (`Draft`) with short keys it makes up itself (`b1`, …) and names
leads by the keys the prompt gives them (`c1`, …); the server checks the answer, gives each beat a
UUID and maps the lead keys to sheet ids. An answer that fails the checks is sent back once with
the reasons (one repair); a second failure fails the run and leaves the stored beats as they were.

The situation and the answer stay Korean: nothing here goes through the image-idea translation.
"""

import itertools
import unicodedata
import uuid
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    model_validator,
)

from studio.comic import prompts
from studio.comic.models import (
    DEFAULT_PAGES,
    MAX_BEATS,
    MAX_CAST,
    MAX_PAGES,
    MAX_PANELS,
    Beats,
    EpisodeSettings,
    PageSplit,
    Script,
    side,
    turns,
)
from studio.engine.llm import ExpandError
from studio.settings import GEMINI_MODELS, LOCAL_MODELS

MIN_BEATS = 5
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
    provider: Literal["gemini", "local"] = "gemini"
    model: str | None = None  # None: the provider's default, resolved when the job runs

    @model_validator(mode="after")
    def _check(self):
        self.situation = unicodedata.normalize("NFC", self.situation)
        if len(self.situation) > MAX_SITUATION:
            raise ValueError(f"the situation holds at most {MAX_SITUATION} characters")
        if len(set(self.lead_ids)) != len(self.lead_ids) or len(set(self.location_ids)) != len(self.location_ids):
            raise ValueError("a lead or location is chosen twice")
        allowed = GEMINI_MODELS if self.provider == "gemini" else LOCAL_MODELS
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


def generate(expander, base: list[dict], draft_schema, make, what: str, provider: str, model: str, check_cancel):
    """A script document from the model, with one repair: (the document, one entry per call: its
    usage when it answered, and `refused`, why its answer was sent back). `make` turns an answer
    into the document or raises ValueError with the reasons. Raises Rejected after the repair
    fails, ExpandError when the provider does."""
    errors, usage = None, []
    for _ in range(2):
        check_cancel()
        sent = base if errors is None else [*base, {"role": "user", "content": REPAIR.format("\n".join(f"- {r}" for r in errors))}]
        try:
            draft, used = expander.generate_structured(sent, provider, model, draft_schema)
        except ValidationError as e:
            errors = reasons(e)
            usage.append({"refused": errors})
            continue
        usage.append(used)
        try:
            if draft is None:
                raise ValueError(["answer: no JSON object"])
            return make(draft), usage
        except ValueError as e:
            errors = used["refused"] = e.args[0]
    raise Rejected(f"{provider} model {model} gave no valid {what} after one repair: " + "; ".join(errors))


def generate_beats(expander, snap: dict, provider: str, model: str, check_cancel) -> tuple[Beats, list[dict]]:
    return generate(expander, messages(snap), Draft, lambda d: build(d, snap), "beats", provider, model, check_cancel)


# --- the second call (phase 6): accepted beats to a page split


class PagesInput(BaseModel):
    """What a page split run is asked for; the beats are the episode's accepted ones."""

    model_config = ConfigDict(extra="forbid")
    page_count: int = Field(DEFAULT_PAGES, ge=1, le=MAX_PAGES)
    provider: Literal["gemini", "local"] = "gemini"
    model: str | None = None

    @model_validator(mode="after")
    def _check(self):
        allowed = GEMINI_MODELS if self.provider == "gemini" else LOCAL_MODELS
        if self.model not in (None, *allowed):
            raise ValueError(f"{self.provider} model must be one of {', '.join(allowed)}")
        return self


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
- target_panel_count: how many panels the page needs, 1 to {MAX_PANELS}.
- emphasis_hint: in Korean, in a few words, the moment on the page that gets the most room.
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
