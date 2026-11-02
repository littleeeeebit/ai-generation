"""A panel's render request resolved from the episode: its prompt and LoRAs (phase 4).

Tags join in layers: the panel's own prompt (an accepted panel script writes its action,
composition and visual tags there), the episode's style tags, its shot size and camera angle (phase 7, SHOTS and ANGLES),
then each lead's tags in lead order, the extras' (phase 7), the location's, the scene's lighting
and time of day. A tag a layer before already holds is left out, so each appears once; the panel's prompt is
kept as typed, weights and schedules included, and a later layer is cut only at top-level commas,
so a weighted group stays whole. LoRAs join in precedence order: the episode's style LoRAs, the
leads', the location's; a name already there keeps the earlier strengths.

The sheets are the episode's copies (models.Script.sheets), so a live sheet edited or deleted
after binding changes no render until the episode refreshes it. The request this makes carries
no `characters`: the queue must not add the same tags again.

Monochrome (phase 8) is the last step before anything reaches Anima: `finalise` takes the joined
prompt (and, for an expanding render, the expansion's prompt again) and removes every tag naming
a colour by the dictionary in colour_words.json, then leads with MONO_TAGS. Every comic prompt
that reaches Anima passes through it, whatever its purpose. The sheets, the scenes and the panel's
own prompt are never changed: only the request is.
"""

import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Literal

from studio.comic.models import (
    ColourMode,
    EpisodeSettings,
    Extra,
    Panel,
    Scene,
    Script,
    Sheet,
)
from studio.engine import tags
from studio.pipelines import cast


def digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def sheet(row) -> Sheet:
    """A store.Character or store.Location row as the episode keeps it: its tags and its Anima
    LoRAs (a sheet with none for Anima brings none)."""
    t, loras = cast.clean(row.tags), list((row.loras or {}).get("anima", []))
    return Sheet(id=row.id, name=row.name, tags=t, loras=loras, hash=digest({"tags": t, "loras": loras}))


def _escapes(text: str, i: int) -> bool:
    """Whether text[i] escapes the next character. As the engine's parser, only `\\(` and
    `\\)` are escapes; any other backslash is text (engine/prompt.parse)."""
    return text[i] == "\\" and text[i + 1 : i + 2] in ("(", ")")


def split(text: str) -> list[str]:
    """The comma-separated tags of `text` at the top level: `(a, b:1.2)` and `\\(` stay whole."""
    out, cur, depth, escaped = [], "", 0, False
    for i, ch in enumerate(text):
        if escaped:
            escaped = False
        elif _escapes(text, i):
            escaped = True
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth = max(0, depth - 1)
        elif ch == "," and depth == 0:
            out.append(cur)
            cur = ""
            continue
        cur += ch
    out.append(cur)
    return [t.strip() for t in out if t.strip()]


def join(first: str, *layers: str) -> str:
    """`first` as typed, then each later layer's tags not already there (tags.normalise decides
    "the same": case, and spaces against underscores)."""
    seen = {tags.normalise(t) for t in split(first)}
    added = []
    for layer in layers:
        for t in split(layer):
            if (k := tags.normalise(t)) not in seen:
                seen.add(k)
                added.append(t)
    if not added:
        return first  # a panel with nothing bound renders (and hashes) exactly as before phase 4
    head = cast.clean(first)
    return ", ".join([head, *added] if head else added)


def merge(*groups: list[dict]) -> list[dict]:
    """LoRA refs in precedence order; an exact name already taken keeps the earlier ref."""
    out, have = [], set()
    for group in groups:
        for ref in group:
            if ref["name"] not in have:
                have.add(ref["name"])
                out.append(ref)
    return out


# The panel script's closed camera fields as Danbooru tags, one place to maintain them. Eye level
# is the default view and adds nothing.
SHOTS = {"close_up": "close-up", "bust": "upper body", "cowboy": "cowboy shot", "full_body": "full body", "wide": "wide shot"}
ANGLES = {"eye_level": "", "above": "from above", "below": "from below", "dutch": "dutch angle"}


@dataclass
class Resolved:
    prompt: str
    loras: list[dict]
    leads: list[Sheet]
    location: Sheet | None
    scene: Scene | None
    extras: list[Extra]


class Unbound(ValueError):
    """A panel names a scene or a sheet the episode does not hold."""


def resolve(p: Panel, sc: Script, es: EpisodeSettings | None = None) -> Resolved:
    scene = None
    if p.scene_id is not None:
        scene = next((s for s in sc.scenes if s.id == p.scene_id), None)
        if scene is None:
            raise Unbound(f"panel {p.order + 1} names a scene the episode does not have")
    leads = []
    for id in p.leads:
        if id not in sc.sheets.characters:
            raise Unbound(f"panel {p.order + 1}: character #{id} is not bound to the episode")
        leads.append(sc.sheets.characters[id])
    held = {e.id: e for e in sc.extras}
    extras = []
    for id in p.extras:
        if id not in held:
            raise Unbound(f"panel {p.order + 1} names an extra the episode does not have")
        extras.append(held[id])
    location = None
    if scene is not None and scene.location_id is not None:
        location = sc.sheets.locations.get(scene.location_id)
        if location is None:
            raise Unbound(f"location #{scene.location_id} is not bound to the episode")
    camera = ", ".join(t for t in (SHOTS.get(p.shot or ""), ANGLES.get(p.angle or "")) if t)
    layers = [es.style_tags if es else "", camera, *(s.tags for s in leads), *(e.tags for e in extras), location.tags if location else ""]
    if scene is not None:
        layers += [scene.lighting_tags, scene.time_tags]
    loras = merge([ref.model_dump() for ref in es.style_loras] if es else [], *(s.loras for s in leads), location.loras if location else [])
    return Resolved(join(p.prompt, *layers), loras, leads, location, scene, extras)


# --- monochrome (phase 8) --------------------------------------------------------------------------

COLOUR_WORDS = Path(__file__).with_name("colour_words.json")
MONO_TAGS = ("monochrome", "greyscale", "screentone")
# What a comic prompt is for. Every one reaching Anima goes through finalise: the panel render
# now; the face detail (phase 14), the unifying pass (18) and generated balloons (20) later.
Purpose = Literal["render", "face", "unify", "balloon"]


@cache
def colour_words() -> tuple[int, frozenset[str], tuple[tuple[str, ...], ...]]:
    """(version, words, phrases as word tuples) of the dictionary."""
    d = json.loads(COLOUR_WORDS.read_text(encoding="utf-8"))
    return d["version"], frozenset(d["words"]), tuple(tuple(p.split()) for p in d["phrases"])


def _words(text: str) -> list[str]:
    return re.findall(r"[^\W\d_]+", unicodedata.normalize("NFKC", text).casefold())


def names_colour(tag: str) -> bool:
    """Whether a tag holds a colour word, or a colour phrase as consecutive words."""
    _, words, phrases = colour_words()
    ws = _words(tag)
    if words.intersection(ws):
        return True
    return any(tuple(ws[i : i + len(p)]) == p for p in phrases for i in range(len(ws) - len(p) + 1))


class Syntax(ValueError):
    """Parentheses that do not balance: monochrome cannot tell which tags a weight holds."""


def _pieces(text: str) -> list[list[str]]:
    """[piece, separator] at the top level: `,`, `.` before a space or the end (a caption's
    sentences), or "" for the last. Escaped parentheses are text."""
    out, cur, depth, escaped = [], "", 0, False
    for i, ch in enumerate(text):
        if escaped:
            escaped = False
        elif _escapes(text, i):
            escaped = True
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth < 0:
                raise Syntax(f"a ')' closes nothing near {text[max(0, i - 20) : i + 1]!r}")
        elif depth == 0 and (ch == "," or (ch == "." and text[i + 1 : i + 2] in ("", " ", "\n"))):
            out.append([cur, ch])
            cur = ""
            continue
        cur += ch
    if depth:
        raise Syntax(f"a '(' is never closed in {text.strip()[:60]!r}")
    out.append([cur, ""])
    return out


def _group(piece: str) -> tuple[str, str] | None:
    """A piece that is one weighted group, `(body)` or `(body:1.2)`: (body, ":1.2" or ""). None
    for anything else, a tag with a group inside it included."""
    if not (piece.startswith("(") and piece.endswith(")") and not piece.endswith("\\)")):
        return None
    depth, escaped = 0, False
    for i, ch in enumerate(piece):
        if escaped:
            escaped = False
        elif _escapes(piece, i):
            escaped = True
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0 and i != len(piece) - 1:
                return None  # `(a)(b)`: the first group closes before the end
    inner = piece[1:-1]
    colon = inner.rfind(":")
    if colon > 0 and ")" not in inner[colon:]:
        try:
            float(inner[colon + 1 :])
            return inner[:colon], inner[colon:]
        except ValueError:
            pass
    return inner, ""


def _strip(text: str, removed: list[str]) -> str:
    """`text` without its colour tags, each appended to `removed`; unchanged when it has none. A
    weighted group keeps its weight and loses only its colour tags, or goes when none is left."""
    pieces, kept, before = _pieces(text), [], len(removed)
    for piece, sep in pieces:
        s = piece.strip()
        if not s:
            continue
        if (g := _group(s)) is not None:
            body = _strip(g[0], removed)
            if body.strip() and not g[1] and _group(f"({body})")[1]:
                body += ","  # `(a:1.2, blue hair)` holds the text "a:1.2" at ×1.1; `(a:1.2)` would weigh a 1.2
            s = f"({body}{g[1]})" if body.strip() else ""
        elif names_colour(s):
            removed.append(s)
            s = ""
        if s:
            kept.append([s, sep])
        elif sep == "." and kept:
            kept[-1][1] = "."  # the sentence it ended ends here now
    if len(removed) == before:
        return text
    return "".join(s + {",": ", ", ".": ". ", "": ""}[sep] for s, sep in kept).rstrip(", ")


@dataclass
class Final:
    """What a comic prompt sends to Anima (the plan's ResolvedPrompt, the rest being the request's)."""

    positive: str
    mode: ColourMode
    purpose: Purpose
    removed: list[str] = field(default_factory=list)  # the colour tags monochrome took out
    hint: str = ""  # phase 19.5: the staging sentence ending `positive`, if any

    @property
    def locked(self) -> str:
        """The prompt without its hint: what an expansion expands (the hint joins after it)."""
        return self.positive.removesuffix(self.hint).removesuffix(", ") if self.hint else self.positive

    def mono(self) -> dict:
        return {"enabled": self.mode == "monochrome", "dictionary_version": colour_words()[0],
                "purpose": self.purpose, "removed_tags": self.removed}  # fmt: skip


def finalise(positive: str, mode: ColourMode, purpose: Purpose, hint: str | None = None) -> Final:
    """The positive prompt as it goes to Anima: as given in colour; in monochrome without its
    colour tags and led by MONO_TAGS, each once. Syntax when its parentheses do not balance.
    `hint` (phase 19.5, staging.hint: built for the mode, so never stripped) ends it."""
    if mode == "colour":
        out = Final(positive, mode, purpose)
    else:
        removed: list[str] = []
        kept = _strip(positive, removed)
        have = {tags.normalise(t) for t in split(kept)}
        lead = [t for t in MONO_TAGS if t not in have]
        out = Final(", ".join([*lead, kept.strip()] if kept.strip() else lead), mode, purpose, removed)
    if hint:
        body = out.positive.rstrip(", ")
        out.positive, out.hint = f"{body}, {hint}" if body else hint, hint
    return out


def colour_mode(p: Panel, es: EpisodeSettings) -> ColourMode:
    """The panel's own mode when the user set one, else the episode's."""
    return p.colour_mode or es.colour_mode
