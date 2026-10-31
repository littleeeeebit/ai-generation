"""Gelbooru tag dictionary: check LLM tags against it, fix typos, and assemble Anima's tag order.

Anima order: [locked] [rating] [1girl/1boy…], per subject [character] [series] [appearance]
[clothing] [expression and pose], then [composition] [setting] [lighting], and the caption as its
own sentence (the model card mixes tags and prose in any order; its own example
is `tags. Sentence…`).
"""

import csv
import difflib
import re
from collections import Counter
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
# Posts under which a kept tag is flagged as rare in origin: Anima saw it in few images. A third of
# the characters and a quarter of the general tags in the count >= 50 dictionary are under it.
FLOOR = 100
TOKEN = re.compile(r"[a-z0-9]+")
# The 2.9B model card's own composition words (overview facts table), which the instructions ask
# for: not dictionary tags, so kept as written rather than dropped or repaired to `dutch angle`.
CARD_TAGS = {"cinematic_composition", "dynamic_angle"}
# The endings a fix may add to or take from a word (see _word_tier).
SUFFIXES = ("s", "es", "d", "ed", "ing", "al", "ic", "y", "ly")


@dataclass
class Dictionary:
    types: dict[str, int]  # normalised name -> Gelbooru type
    counts: dict[str, int] = field(default_factory=dict)  # normalised name -> posts
    # The names the fixer and the repair may land on: never an artist or a deprecated tag, which
    # are dropped (and deprecated typo aliases are heavily used: `1firl` has 8.5 M posts).
    buckets: dict[str, list[str]] = field(default_factory=dict)  # first char -> names
    tokens: dict[str, list[str]] = field(default_factory=dict)  # word -> names

    def __post_init__(self):
        for name, kind in self.types.items():
            if kind not in (ARTIST, DEPRECATED):
                self.buckets.setdefault(name[:1], []).append(name)
                for t in set(TOKEN.findall(name)):
                    self.tokens.setdefault(t, []).append(name)

    def candidates(self, name: str, k: int = 8) -> list[str]:
        """The repair round's offer for an unknown tag: names sharing the most words with it, from
        every first letter; among equal overlap the one with fewer other words, then the most
        posts, then the name. (Overlap and posts alone offered `street_fighter` before `street`.
        Without the name, ties followed set order, which changes with each process's string hash
        seed: `snowy_owl` and `mountain_climbing` swapped places, review round 2.)"""
        shared = Counter(n for t in set(TOKEN.findall(normalise(name))) for n in self.tokens.get(t, ()))
        return sorted(shared, key=lambda n: (-shared[n], -shared[n] / len(set(TOKEN.findall(n))),
                                             -self.counts.get(n, 0), n))[:k]


@cache
def load(path: Path) -> Dictionary:
    """The CSV (`name,type,count`), once per process."""
    # ponytail: whole dictionary in memory (~100k rows, a few MB); an index file if start-up measures slow.
    if not path.is_file():
        raise RuntimeError(
            f"tag dictionary {path} not found; run `python tools/fetch_gelbooru_tags.py`"
        )
    with path.open(encoding="utf-8", newline="") as f:
        rows = [(normalise(r["name"]), int(r["type"]), int(r["count"] or 0)) for r in csv.DictReader(f)]
    return Dictionary({n: t for n, t, _ in rows}, {n: c for n, _, c in rows})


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


def closeness(a: str, b: str) -> int | None:
    """How near a fix from `a` to `b` is, or None when it would change a word. 0: only the
    separators differ (`fire light` → `firelight`), or word for word they are equal, a
    transposition typo (`lnog` → `long`) or a plural (`clouds` → `cloud`); 1: another inflection
    of some word (`tiled` → `tile`). Letter similarity alone fixed `plants` to `pants` and
    `wrinkled sheets` to `wrinkled feet`, and the most used match `sandwiches` to `sandwiched`
    (eval set and live check, 2026-10-28)."""
    wa, wb = TOKEN.findall(a), TOKEN.findall(b)
    if not wa or not wb:  # a face such as `^__^` has no word to keep: never fixed, so it is dropped
        return None
    if "".join(wa) == "".join(wb):
        return 0
    if len(wa) != len(wb):
        return None
    tiers = [_word_tier(x, y) for x, y in zip(wa, wb)]
    return None if None in tiers else max(tiers)


def _word_tier(x: str, y: str) -> int | None:
    """0: equal, one adjacent swap (not any anagram: `seashore` is not `seahorse`) or a plural;
    1: a word of four letters or more with an English suffix, a final e or y dropped first
    (`tile` → `tiled`, `spiky` → `spiked`). Any other ending is another word: `root` → `roof`,
    `moody` → `moodyz`, `shadow` → `shade`, `drizzle` → `drizzile` (a Pokémon)."""
    short, long = sorted((x, y), key=len)
    swaps = [i for i in range(len(x)) if len(x) == len(y) and x[i] != y[i]]
    if x == y or (len(swaps) == 2 and swaps[1] == swaps[0] + 1 and x[swaps[0]] == y[swaps[1]]
                  and x[swaps[1]] == y[swaps[0]]):
        return 0
    if long in (short + "s", short + "es") or (short.endswith("y") and long == short[:-1] + "ies"):
        return 0
    stems = (short, short[:-1]) if short[-1:] in ("e", "y") else (short,)
    if len(short) >= 4 and any(long.startswith(s) and long[len(s):] in SUFFIXES for s in stems):
        return 1
    return None


@dataclass
class Checked:
    by_type: dict[int, list[str]] = field(default_factory=dict)  # rendered, in LLM order
    fixed: list[tuple[str, str]] = field(default_factory=list)
    repaired: list[tuple[str, str]] = field(default_factory=list)  # picked by the repair call
    dropped: list[tuple[str, str]] = field(default_factory=list)
    rare: list[tuple[str, int]] = field(default_factory=list)  # kept, under FLOOR posts

    def repairable(self) -> list[str]:
        """Dropped for not being a usable dictionary tag: unknown, or deprecated (`gojou satoru`,
        `clouds`: Gelbooru's retired spellings)."""
        return [tag for tag, why in self.dropped if why in ("unknown", "deprecated")]


def check(d: Dictionary, tags: list[str], repairs: dict[str, str] | None = None) -> Checked:
    """Keep dictionary tags. An unknown or deprecated one is fixed to a near name that keeps its
    words (the closest, and among equally close the most used), else takes its pick from
    `repairs` (normalised tag -> dictionary name), else is dropped. The dictionary's type decides
    the slot."""
    out = Checked()
    for tag in tags:
        _check_one(d, tag, repairs, out)
    return out


def _check_one(d: Dictionary, tag: str, repairs: dict[str, str] | None, out: Checked) -> str | None:
    """check() for one tag, recorded in `out`: the rendered name kept, or None."""
    name = normalise(tag)
    if not name:
        return None
    kind = GENERAL if name in CARD_TAGS else d.types.get(name)
    if kind in (None, DEPRECATED):
        # ponytail: difflib over one first-letter bucket; rapidfuzz if a miss costs over 50 ms.
        # 0.85, not the plan's 0.9: a transposition in a 9-letter tag (lnog_hair) scores 0.889.
        # Every name over the cutoff, not difflib's top few: the ranking is closeness and
        # posts, and a top five by letters can leave out the most used spelling.
        bucket = d.buckets.get(name[:1], [])
        near = [(c, -d.counts.get(n, 0), n) for n in
                difflib.get_close_matches(name, bucket, n=max(len(bucket), 1), cutoff=0.85)
                if (c := closeness(name, n)) is not None]
        if near:
            name = min(near)[2]
            out.fixed.append((tag, render(name)))
        elif (repairs or {}).get(name) in d.types:
            name = repairs[name]
            out.repaired.append((tag, render(name)))
        else:
            out.dropped.append((tag, "unknown" if kind is None else "deprecated"))
            return None
        kind = d.types[name]
    if kind == DEPRECATED:  # a repair can name only candidates, which never are; kept as a guard
        out.dropped.append((tag, "deprecated"))
    elif kind == ARTIST:  # artists change the style wholesale; only the user locks them
        out.dropped.append((tag, "artist"))
    else:
        out.by_type.setdefault(kind, []).append(render(name))
        if name in d.counts and d.counts[name] < FLOOR:
            out.rare.append((render(name), d.counts[name]))
        return render(name)
    return None


def offers(d: Dictionary, tags: list[str], k: int = 8) -> dict[str, list[str]]:
    """What the repair call is asked about: each tag still unknown or deprecated after the fixer
    (normalised, once) with its candidates; a tag with none is left out."""
    out = {}
    for tag in check(d, tags).repairable():
        name = normalise(tag)
        if name not in out and (c := d.candidates(name, k)):
            out[name] = c
    return out


def counts(tags: list[str]) -> list[str]:
    """The subjects' count tags summed per kind (1girl and 1girl: 2girls; 6 or more: 6+girls), in
    the order the kinds come; any other (no humans, multiple girls) once. No humans goes when a
    person is counted."""
    n, rest = Counter(), []
    for t in tags:
        if m := re.fullmatch(r"(\d)(girl|boy|other)s?", normalise(t)):
            n[m[2]] += int(m[1])
        elif normalise(t) not in map(normalise, rest):
            rest.append(t)
    out = [f"{k}{w}" if k == 1 else f"{min(k, 6)}{'+' if k >= 6 else ''}{w}s" for w, k in n.items()]
    return out + [t for t in rest if not (n and normalise(t) == "no_humans")]


def assemble(
    d: Dictionary,
    locked: str,
    rating: str,
    blocks: list[list[str]],
    caption: str,
    escape: bool = False,
    repairs: dict[str, str] | None = None,
    own: list[str] = (),
) -> tuple[str, Checked]:
    """One variant's prompt: the locked tags, the rating, then `blocks` in the order given (the
    count tags, each subject's tags, the scene's), each tag once, then the caption. The locked
    tags lead verbatim and are never checked or dropped, nor are `own` (a character sheet's tags,
    in the sheet's spelling), which replace the model's copy of them. `escape` (engine 2, ComfyUI
    weight syntax): parentheses in dictionary tags and the caption become literal; the locked and
    own tags are the user's own syntax and stay as typed."""
    esc = prompt.escape if escape else str
    # Under the weight syntax a locked `rem \(re:zero\)` spells the dictionary tag; engine 1
    # reads backslashes as text, as phase 3 did.
    key = (lambda t: normalise(t.replace("\\", ""))) if escape else normalise
    locked = locked.strip().rstrip(",").strip()
    seen = {key(p) for p in locked.split(",") if p.strip()}
    mine = {key(t): t for t in own}
    c = Checked()
    out = [locked] if locked else []
    if not seen & set(RATINGS):  # a rating the user locked wins
        seen.add(rating)
        out.append(rating)
    for block in blocks:
        for tag in block:
            if key(tag) in mine:
                tag = mine[key(tag)]
            elif (kept := _check_one(d, tag, repairs, c)) is not None:
                tag = esc(kept)
            else:
                continue
            if key(tag) not in seen:
                seen.add(key(tag))
                out.append(tag)
    text = ", ".join(out)
    caption = esc(caption.strip())
    return (f"{text}. {caption}" if text and caption else text or caption), c
