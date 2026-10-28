"""Gelbooru tag dictionary: check LLM tags against it, fix typos, and assemble Anima's tag order.

Anima order: [locked] [rating] [metadata] [1girl/1boy…] [character] [series] [general], then the
caption as its own sentence (the model card mixes tags and prose in any order; its own example
is `tags. Sentence…`).
"""

import csv
import difflib
import re
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path

from studio.engine import prompt

# Gelbooru tag types.
GENERAL, ARTIST, COPYRIGHT, CHARACTER, METADATA, DEPRECATED = 0, 1, 3, 4, 5, 6
# The tagger's two categories with no Gelbooru type (stored tag rows only).
STYLE, RATING = 7, 8
RATINGS = ("safe", "sensitive", "nsfw", "explicit")
COUNT = re.compile(r"^(\d\+?|6\+|multiple )(girl|boy|other)s?$")


@dataclass
class Dictionary:
    types: dict[str, int]  # normalised name -> Gelbooru type
    buckets: dict[str, list[str]] = field(default_factory=dict)  # first char -> names

    def __post_init__(self):
        for name in self.types:
            self.buckets.setdefault(name[:1], []).append(name)


@cache
def load(path: Path) -> Dictionary:
    """The CSV (`name,type,count`), once per process."""
    # ponytail: whole dictionary in memory (~100k rows, a few MB); an index file if start-up measures slow.
    if not path.is_file():
        raise RuntimeError(
            f"tag dictionary {path} not found; run `python tools/fetch_gelbooru_tags.py`"
        )
    with path.open(encoding="utf-8", newline="") as f:
        return Dictionary({normalise(r["name"]): int(r["type"]) for r in csv.DictReader(f)})


@cache
def _by_count(path: Path) -> list[tuple[str, int, int]]:
    """(normalised name, type, post count), most used first; deprecated tags left out."""
    with path.open(encoding="utf-8", newline="") as f:
        rows = [(normalise(r["name"]), int(r["type"]), int(r["count"] or 0)) for r in csv.DictReader(f)]
    return sorted((r for r in rows if r[1] != DEPRECATED), key=lambda r: -r[2])


def suggest(path: Path, prefix: str, limit: int = 10) -> list[tuple[str, int, int]]:
    """The gallery search's autocomplete: dictionary tags starting with `prefix`, by post count;
    none when the dictionary is not there."""
    # ponytail: a linear scan per keystroke (~100k rows, a few ms); a sorted prefix index if it shows.
    prefix = normalise(prefix)
    if not prefix or not path.is_file():
        return []
    out = []
    for row in _by_count(path):
        if row[0].startswith(prefix):
            out.append(row)
            if len(out) == limit:
                break
    return out


def normalise(tag: str) -> str:
    return tag.strip().lower().replace(" ", "_")


def render(name: str) -> str:
    """Anima reads tags with spaces; faces such as `^_^` and `o_o` keep their underscores."""
    return name.replace("_", " ") if re.search(r"[^\W\d_]{2}", name) else name


@dataclass
class Checked:
    by_type: dict[int, list[str]] = field(default_factory=dict)  # rendered, in LLM order
    fixed: list[tuple[str, str]] = field(default_factory=list)
    dropped: list[tuple[str, str]] = field(default_factory=list)


def check(d: Dictionary, tags: list[str]) -> Checked:
    """Keep dictionary tags (fixing near misses); the dictionary's type decides the slot."""
    out = Checked()
    for tag in tags:
        name = normalise(tag)
        if not name:
            continue
        if name not in d.types:
            # ponytail: difflib over one first-letter bucket; rapidfuzz if a miss costs over 50 ms.
            # 0.85, not the plan's 0.9: a transposition in a 9-letter tag (lnog_hair) scores 0.889.
            near = difflib.get_close_matches(name, d.buckets.get(name[:1], []), n=1, cutoff=0.85)
            if not near:
                out.dropped.append((tag, "unknown"))
                continue
            name = near[0]
            out.fixed.append((tag, render(name)))
        kind = d.types[name]
        if kind == DEPRECATED:
            out.dropped.append((tag, "deprecated"))
        elif kind == ARTIST:  # artists change the style wholesale; only the user locks them
            out.dropped.append((tag, "artist"))
        else:
            out.by_type.setdefault(kind, []).append(render(name))
    return out


def assemble(
    d: Dictionary,
    locked: str,
    rating: str,
    tags: list[str],
    caption: str,
    escape: bool = False,
) -> tuple[str, Checked]:
    """One variant's prompt. The locked tags lead verbatim and are never checked or dropped.
    `escape` (engine 2, ComfyUI weight syntax): parentheses in dictionary tags and the caption
    become literal; the locked tags are the user's own syntax and stay as typed."""
    esc = prompt.escape if escape else str
    locked = locked.strip().rstrip(",").strip()
    pieces = [p.strip() for p in locked.split(",")]
    # Under the weight syntax a locked `rem \(re:zero\)` spells the dictionary tag; engine 1
    # reads backslashes as text, as phase 3 did.
    seen = {normalise(p.replace("\\", "") if escape else p) for p in pieces if p}
    c = check(d, tags)
    general = c.by_type.get(GENERAL, [])
    counts = [t for t in general if COUNT.match(t) or t == "no humans"]
    ordered = [
        *([] if seen & set(RATINGS) else [rating]),  # a rating the user locked wins
        *c.by_type.get(METADATA, []),
        *counts,
        *c.by_type.get(CHARACTER, []),
        *c.by_type.get(COPYRIGHT, []),
        *[t for t in general if t not in counts],
    ]
    out = [locked] if locked else []
    for tag in ordered:
        if normalise(tag) not in seen:
            seen.add(normalise(tag))
            out.append(esc(tag))
    text = ", ".join(out)
    caption = esc(caption.strip())
    return (f"{text}. {caption}" if text and caption else text or caption), c
