"""The identity check (comic plan 24): does a candidate show its leads as their sheets say?

The leads' identity tags are the sheet tags the dictionary files as general tags and that name hair
(colour, length, style), eye colour or an outfit noun, never a state (DROP: closed eyes, a hand in
the hair). A sheet tag the dictionary does not know but that reads as hair traits ("short black
hair") counts as the known tags it is made of (short_hair, black_hair). Only tags the final prompt
still asks for count: monochrome drops the colours, an expansion may change the outfit.

A candidate's agreement is the share of those the tagger found on it (tagger.adherence; a tag
outside the tagger's vocabulary counts neither way). Under THRESHOLD it is dropped before aesthetic
scoring; when every candidate is, the panel renders once more at SnapRef strength + RETRY_STRENGTH.
"""

import re

from studio.comic import prompts
from studio.engine import tagger, tags
from studio.engine.tags import GENERAL
from studio.pipelines.cast import CLOTHING, DROP, TRAIT

# Measured in plan 24's grid: the leads' tags a candidate shows for it to count as them.
THRESHOLD = 0.6
RETRY_STRENGTH = 1.0
HAIR = frozenset({"hair", "bangs", "sidelocks", "ponytail", "twintails", "braid", "braids", "bun", "ahoge", "bob", "cut",
                  "hime", "drill"})  # fmt: skip
EYES = frozenset({"eyes"})
WEIGHT = re.compile(r"[()]|:\s*-?\d+(?:\.\d+)?")


def _words(name: str) -> set[str]:
    return set(tags.TOKEN.findall(name))


def _kept(name: str) -> bool:
    w = _words(name)
    return not w & DROP and bool(w & (HAIR | EYES) or w & CLOTHING)


def _parts(name: str, d: tags.Dictionary) -> list[str]:
    """A known general tag as it is; an unknown hair phrase ("long blonde hair") as its known
    `<trait>_hair` tags; anything else as nothing."""
    if d.types.get(name) == GENERAL:
        return [name]
    w = name.split("_")
    if w[-1] == "hair" and len(w) > 2 and set(w[:-1]) <= TRAIT:
        return [f"{t}_hair" for t in w[:-1] if d.types.get(f"{t}_hair") == GENERAL]
    return []


def pieces(prompt: str) -> set[str]:
    """The prompt's tags, normalised, weights and escapes off."""
    return {tags.normalise(WEIGHT.sub("", p.replace("\\", "")).strip()) for p in prompt.split(",") if p.strip()}


def tags_of(sheets: list[str], prompt: str, d: tags.Dictionary, monochrome: bool = False) -> list[str]:
    """The identity tags of the leads' sheets (`sheets`: each lead's tags as typed) the final
    `prompt` asks for, in sheet order."""
    asked = pieces(prompt)
    out = []
    for sheet in sheets:
        for raw in filter(None, (t.strip() for t in sheet.split(","))):
            name = tags.normalise(WEIGHT.sub("", raw.replace("\\", "")).strip())
            for t in _parts(name, d):
                if not _kept(t) or (monochrome and prompts.names_colour(t)):
                    continue
                if name in asked or t in asked:
                    out.append(t)
    return list(dict.fromkeys(out))


def check(requested: list[str], found: set[str], vocabulary: frozenset[str]) -> dict:
    """models.Identity for one candidate: what of `requested` the tagger found and missed."""
    a = tagger.adherence(requested, found, vocabulary)
    n = len(a["found"]) + len(a["missed"])
    return {"agreement": round(len(a["found"]) / n, 3) if n else None, "found": a["found"], "missed": a["missed"]}


def agrees(identity: dict | None) -> bool:
    return identity is None or identity["agreement"] is None or identity["agreement"] >= THRESHOLD
