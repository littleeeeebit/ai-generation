"""The script's first call: a situation and chosen leads to story beats (phase 5).

The model answers a loose schema (`Draft`) with short keys it makes up itself (`b1`, …) and names
leads by the keys the prompt gives them (`c1`, …); the server checks the answer, gives each beat a
UUID and maps the lead keys to sheet ids. An answer that fails the checks is sent back once with
the reasons (one repair); a second failure fails the run and leaves the stored beats as they were.

The situation and the answer stay Korean: nothing here goes through the image-idea translation.
"""

import unicodedata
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
    Beats,
    EpisodeSettings,
    Script,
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


def generate(expander, snap: dict, provider: str, model: str, check_cancel) -> tuple[Beats, list[dict]]:
    """Beats for the snapshot, with one repair: (the beats, one entry per call: its usage when it
    answered, and `refused`, why its answer was sent back). Raises Rejected after the repair
    fails, ExpandError when the provider does."""
    base, errors, usage = messages(snap), None, []
    for _ in range(2):
        check_cancel()
        sent = base if errors is None else [*base, {"role": "user", "content": REPAIR.format("\n".join(f"- {r}" for r in errors))}]
        try:
            draft, used = expander.generate_structured(sent, provider, model, Draft)
        except ValidationError as e:
            errors = reasons(e)
            usage.append({"refused": errors})
            continue
        usage.append(used)
        try:
            if draft is None:
                raise ValueError(["answer: no JSON object"])
            return build(draft, snap), usage
        except ValueError as e:
            errors = used["refused"] = e.args[0]
    raise Rejected(f"{provider} model {model} gave no valid beats after one repair: " + "; ".join(errors))
