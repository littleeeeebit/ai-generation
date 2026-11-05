"""The page layout library (phase 9): rectangular templates derived from MangaZero's frame boxes.

A MangaZero row (`annotations.json`) is two source pages side by side: the first `meta.width1`
pixels are one page, the next `meta.width2` the other. Its `frames` are axis-aligned boxes
`[x1, y1, x2, y2]` in that joined image, listed page by page in the dataset's reading order (the
right-hand page first). Nothing in a row gives a page's height, margins, bleed or a diagonal
border, so the import keeps only what the boxes establish:

- Split at `width1`, move the second page's boxes to its own x origin; a box reaching at most
  `SPLIT_SLACK` of the narrower page past the split is annotation noise and is clipped.
- Reject a whole half (each reason counted): a nonfinite or degenerate box, a box outside the
  row's width, a box across the split (both halves), no box, more than MAX_PANELS, a half wider
  than its boxes' envelope is tall (a spread inside the page), boxes overlapping by more than
  `OVERLAP` of the smaller (mostly diagonal borders, whose boxes collide), a frame narrower than
  MIN_FRAME once placed, or a reading order the RTL row check contradicts. A smaller overlap is
  border noise, split at its middle so no two retained frames overlap. Same-side edges within
  SNAP of each other are one hand-drawn line and share one coordinate, so stacked frames align;
  frames facing each other across less than the page's gutter once placed are moved apart to it
  (models.GUTTER side by side, TIER_GUTTER one above the other: twice as wide in pixels).
  A row missing either width cannot be split and is rejected whole.
- Normalization is `frame-envelope`: the retained boxes' bounding envelope, scaled uniformly and
  centred into the B5 page's default inset (models.PANEL_BOX). Relative boxes survive; the
  source page's own margins do not, and nothing here claims to be the original page. Then every
  frame side with no frame beyond it moves out to the inset (`square`), so the outline is the
  inset's rectangle: the uniform fit's leftover band and the hand-drawn ragged margins both go,
  and a template from a page of another shape stretches its outer frames rather than floating.
- The order is kept as the dataset lists it, never re-sorted. A pair the RTL row check cannot
  confirm (a frame above and left of the one before: column reading) tags the template
  `order: "review"` instead of `"rtl"`.
- Templates whose boxes agree at 0.01 of the page are one template; every duplicate's row and
  half stay in its provenance. The id hashes that rounded geometry, so it does not depend on
  which row came first. Border and bleed are not in the boxes: every template is bordered and
  bleeds nowhere (phase 10 edits both).

Only geometry and provenance ids are read; captions, characters, dialogue and image URLs are not
copied anywhere. `tools/fetch_comic_layouts.py` downloads the pinned file and writes the assets.
"""

import functools
import hashlib
import itertools
import json
import math
import random
from pathlib import Path

from studio.comic.lettering import H, W
from studio.comic.models import GUTTER, MAX_PANELS, PANEL_BOX, TIER_GUTTER
from studio.settings import REPO_ROOT

DATASET = "jianzongwu/MangaZero"
LAYOUTS_DIR = REPO_ROOT / "assets" / "comic" / "layouts"
VERSION = 3  # of the import rules below; a change re-derives every template (2: outer sides squared,
# 3: the gutters of models.GUTTER / TIER_GUTTER, twice as wide between tiers)
NORMALIZATION = "frame-envelope"

SPLIT_SLACK = 0.02  # of the narrower page: how far a box may cross the split and still be one page's
OVERLAP = 0.02  # of the smaller box's area: more is a frame drawn over another, not border noise
SNAP = 0.015  # of the envelope's width (height): same-side edges this close are one line drawn by hand
MIN_FRAME = 0.04  # of the page's width (height): a thinner frame once placed is rejected
# The least frame, as shares of the page's width and height, the hybrid renderer detects between
# gutters (hybrid.MIN_FRAME). Live: a template's 4.5%-high strip was never drawn as a frame of its
# own, so the page stopped; a template with a thinner frame is never shortlisted, and Draw refuses
# a page that has one.
DRAWN = (0.12, 0.08)
ROW_OVERLAP = 0.5  # of the shorter frame's height: two frames sharing this much are in one row
DEDUP = 2  # decimals of the page the duplicate check compares
UNIT = 10_000  # stored coordinates are integers in 1/UNIT of the page: 4 decimals, as the editor rounds
SHAPES = {"wide": 1.5, "tall": 1 / 1.5}  # a frame's w/h in page pixels past these; square between
# Text capacity: a default balloon (models.blank_page's, 0.3 × 0.14 of the page) per this much of
# a frame's area; a frame is not all text.
BALLOON = 0.3 * 0.14
TEXT_SHARE = 0.25

REASONS = (
    "missing_width",  # a row without width1 or width2: nowhere to split
    "nonfinite",  # a box that is not four finite numbers: the whole row
    "degenerate",  # x2 <= x1 or y2 <= y1
    "out_of_width",  # a box past the row's width, or above its top
    "crossing",  # a box across the split: both halves
    "empty",  # a half with no box
    "too_many",  # more than MAX_PANELS boxes
    "spread",  # half width / envelope height > 1: a spread inside the page
    "overlap",  # frames overlapping by more than OVERLAP
    "small",  # a frame thinner than MIN_FRAME once placed
    "order",  # the dataset's order contradicts right-to-left rows
)


def _finite(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def halves(row: dict) -> tuple[list[tuple[int, int, list[list[float]]]], dict[str, int]]:
    """A row's pages as (half, width, boxes moved to the half's origin), and the halves each
    reason dropped. Half 0 is the first `width1` pixels (`url1`), half 1 the rest."""
    meta = row.get("meta") or {}
    w1, w2 = meta.get("width1"), meta.get("width2")
    if not (_finite(w1) and _finite(w2) and w1 > 0 and w2 > 0):
        return [], {"missing_width": 2}
    boxes = [f.get("bbox") for f in row.get("frames") or []]
    if not all(isinstance(b, list) and len(b) == 4 and all(map(_finite, b)) for b in boxes):
        return [], {"nonfinite": 2}
    spans = [(0, w1), (w1, w1 + w2)]
    slack = SPLIT_SLACK * min(w1, w2)
    kept: list[list[list[float]]] = [[], []]
    bad: dict[int, str] = {}
    for x1, y1, x2, y2 in boxes:
        inside = [max(0, min(x2, b) - max(x1, a)) for a, b in spans]
        h = 0 if x1 + x2 < 2 * w1 else 1  # the half holding most of it, or beside it when off the page
        hit = (0, 1) if min(inside) > slack else (h,)  # every half a bad box reaches is rejected
        reason = (
            "degenerate" if x2 <= x1 or y2 <= y1
            else "out_of_width" if x1 < 0 or x2 > w1 + w2 or y1 < 0  # only the split has slack
            else "crossing" if len(hit) == 2
            else None
        )  # fmt: skip
        if reason:
            for k in hit:
                bad.setdefault(k, reason)
        else:  # its centre is in its half, so the cut at the split leaves it a width
            a, b = spans[h]
            kept[h].append([max(x1, a) - a, y1, min(x2, b) - a, y2])
    out, dropped = [], {}
    for h, width in ((0, w1), (1, w2)):
        if h in bad:
            dropped[bad[h]] = dropped.get(bad[h], 0) + 1
        elif not kept[h]:
            dropped["empty"] = dropped.get("empty", 0) + 1
        else:
            out.append((h, width, kept[h]))
    return out, dropped


def _pairs(boxes):
    """Each overlapping pair and its overlap's width and height, in source pixels."""
    for i, a in enumerate(boxes):
        for b in boxes[i + 1 :]:
            w = min(a[2], b[2]) - max(a[0], b[0])
            h = min(a[3], b[3]) - max(a[1], b[1])
            if w > 0 and h > 0:
                yield a, b, w, h


def separate(boxes: list[list[float]]) -> bool:
    """Frames overlapping by at most OVERLAP of the smaller are border noise: each such overlap is
    split at its middle across its thinner side, so no two frames overlap. False (the half is
    dropped) when a pair overlaps by more, or a split left another pair overlapping."""
    for a, b, w, h in list(_pairs(boxes)):
        if w * h > OVERLAP * min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1])):
            return False
        axis = 0 if w <= h else 1  # 0: the overlap is narrow, split along x
        first, second = (a, b) if a[axis] + a[axis + 2] <= b[axis] + b[axis + 2] else (b, a)
        first[axis + 2] = second[axis] = (second[axis] + first[axis + 2]) / 2
    return next(_pairs(boxes), None) is None


def snap(boxes: list[list[float]]) -> None:
    """Edges that are one line on the page, drawn a few pixels apart by hand: each side's
    coordinates (every left edge, every right edge, every top, every bottom) within SNAP of the
    envelope of the first of a run take the run's mean, so stacked frames share their edges."""
    spans = (max(b[2] for b in boxes) - min(b[0] for b in boxes), max(b[3] for b in boxes) - min(b[1] for b in boxes))
    for side in range(4):
        tol = SNAP * spans[side % 2]
        order = sorted(range(len(boxes)), key=lambda i: boxes[i][side])
        run: list[int] = []
        for i in [*order, None]:
            if i is not None and (not run or boxes[i][side] - boxes[run[0]][side] <= tol):
                run.append(i)
                continue
            mean = sum(boxes[j][side] for j in run) / len(run)
            for j in run:
                boxes[j][side] = mean
            run = [i]


def _same_row(a, b) -> bool:
    shared = min(a[3], b[3]) - max(a[1], b[1])
    return shared >= ROW_OVERLAP * min(a[3] - a[1], b[3] - b[1])


def order_check(boxes: list[list[float]]) -> str | None:
    """Whether each box follows the one before as right-to-left rows read: in the same row and to
    its left, or below it. "rtl" when every pair does; "review" when a pair only fits column
    reading (above and to the left); None when a pair contradicts both (to the right in the same
    row, or above without moving left)."""
    verdict = "rtl"
    for a, b in itertools.pairwise(boxes):
        # Border noise: a gutter of a few pixels either way still reads as "left of" or "below".
        slack_x = SPLIT_SLACK * max(a[2] - a[0], b[2] - b[0])
        slack_y = SPLIT_SLACK * max(a[3] - a[1], b[3] - b[1])
        left = b[2] <= a[0] + slack_x
        if _same_row(a, b):
            if not left:
                return None
        elif b[1] >= a[3] - slack_y:
            continue  # the next row
        elif left and b[3] <= a[1] + slack_y:
            verdict = "review"  # up to the top of the next column
        else:
            return None
    return verdict


def gutters(boxes: list[list[int]]) -> None:
    """Frames drawn edge to edge (a box annotated to the middle of its gutter) moved apart: two
    frames facing each other across less than the page's gutter (GUTTER side by side,
    TIER_GUTTER one above the other) each give up half of the missing gap. Every pair on one
    line gets the same new coordinates, so snapped edges stay aligned. The source's gaps are
    mostly narrower (in-tier gaps nearly all touch), so the gutters come out as the page's."""
    for axis, g in ((0, GUTTER * UNIT), (1, TIER_GUTTER * UNIT)):
        other = 1 - axis
        was = [list(b) for b in boxes]  # every pair's middle from the edges as placed, not as moved
        for i, a in enumerate(was):
            for j, b in enumerate(was):
                facing = a[axis + 2] <= b[axis] + g and a[axis] < b[axis]  # b after a along this axis
                beside = min(a[other + 2], b[other + 2]) - max(a[other], b[other]) > 0
                if facing and beside and b[axis] - a[axis + 2] < g:
                    mid = (a[axis + 2] + b[axis]) / 2
                    boxes[i][axis + 2] = min(boxes[i][axis + 2], round(mid - g / 2))
                    boxes[j][axis] = max(boxes[j][axis], round(mid + g / 2))


def square(boxes: list[list[int]]) -> None:
    """Hand-drawn pages rarely line up at the margins: every frame side with no frame beyond it
    (sharing some of its span) moves out to the inset, so the frames' outline is the inset's
    rectangle. The swept strip holds no frame, so nothing comes to overlap."""
    ix, iy, iw, ih = PANEL_BOX
    edge = [round(ix * UNIT), round(iy * UNIT), round((ix + iw) * UNIT), round((iy + ih) * UNIT)]
    for side in range(4):
        axis, far = side % 2, side >= 2  # 0 left, 1 top, 2 right, 3 bottom
        other = 1 - axis
        for a in boxes:
            beyond = (
                b is not a and min(a[other + 2], b[other + 2]) > max(a[other], b[other])
                and (b[axis] >= a[axis + 2] if far else b[axis + 2] <= a[axis])
                for b in boxes
            )  # fmt: skip
            if not any(beyond):
                a[side] = edge[side]


def place(width: float, boxes: list[list[float]]) -> list[list[int]] | str:
    """The boxes fitted into the page's default inset by their envelope, as [x0, y0, x1, y1] in
    UNIT of the page, outer sides squared to the inset; or the reason the half is dropped."""
    ex0, ey0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
    ex1, ey1 = max(b[2] for b in boxes), max(b[3] for b in boxes)
    if width / (ey1 - ey0) > 1.0:
        return "spread"
    ix, iy, iw, ih = PANEL_BOX
    s = min(iw * W / (ex1 - ex0), ih * H / (ey1 - ey0))  # page pixels per source pixel
    ox = ix * W + (iw * W - (ex1 - ex0) * s) / 2
    oy = iy * H + (ih * H - (ey1 - ey0) * s) / 2
    out = [
        [round((ox + (x1 - ex0) * s) / W * UNIT), round((oy + (y1 - ey0) * s) / H * UNIT),
         round((ox + (x2 - ex0) * s) / W * UNIT), round((oy + (y2 - ey0) * s) / H * UNIT)]
        for x1, y1, x2, y2 in boxes
    ]  # fmt: skip
    gutters(out)
    if any(b[2] - b[0] < MIN_FRAME * UNIT or b[3] - b[1] < MIN_FRAME * UNIT for b in out):
        return "small"  # as drawn: squaring may widen an outer sliver, never make it a frame
    square(out)
    gutters(out)  # a widened frame may now face one it only met at a corner; outer sides stay
    return out


def shape(ratio: float) -> str:
    return "wide" if ratio >= SHAPES["wide"] else "tall" if ratio <= SHAPES["tall"] else "square"


def rows_of(boxes: list[list[int]]) -> list[int]:
    """Frames per row, in reading order: a frame in the same row as the one before (ROW_OVERLAP)
    joins its row; otherwise it starts the next. A tall frame beside two rows counts in the first."""
    rows = [1]
    for a, b in itertools.pairwise(boxes):
        if _same_row(a, b):
            rows[-1] += 1
        else:
            rows.append(1)
    return rows


def features(boxes: list[list[int]]) -> tuple[list[dict], dict]:
    """Per panel: area rank (1 the largest), w/h ratio in page pixels, share of the panels' area
    and balloons it holds (text_capacity). For the page: panel count, frames per row, the
    largest panel's share (emphasis_index: 1/count when all are equal), its shape, and balloons."""
    areas = [(x1 - x0) * (y1 - y0) for x0, y0, x1, y1 in boxes]
    total = sum(areas)
    rank = {i: r + 1 for r, i in enumerate(sorted(range(len(boxes)), key=lambda i: (-areas[i], i)))}
    panels = []
    for i, (x0, y0, x1, y1) in enumerate(boxes):
        a, b, c, d = x0 / UNIT, y0 / UNIT, x1 / UNIT, y1 / UNIT
        panels.append({
            "order": i,
            "polygon": [[a, b], [c, b], [c, d], [a, d]],  # models.rect: clockwise from the top left
            "area_rank": rank[i],
            "area": round(areas[i] / total, 3),
            "ratio": round((x1 - x0) * W / ((y1 - y0) * H), 2),
            "text_capacity": max(1, int(TEXT_SHARE * areas[i] / UNIT**2 / BALLOON)),
        })  # fmt: skip
    top = min(range(len(boxes)), key=lambda i: rank[i])
    return panels, {
        "count": len(boxes),
        "rows": rows_of(boxes),
        "emphasis_index": round(areas[top] / total, 3),
        "main": top,
        "main_shape": shape(panels[top]["ratio"]),
        "text_capacity": sum(p["text_capacity"] for p in panels),
    }


def describe(panels: list[dict], f: dict, order: str) -> str:
    """The template's rhythm in words, from its geometry alone."""
    n, rows = f["count"], f["rows"]
    words = [f"{n} panel{'s' if n > 1 else ''}"]
    if n > 1:
        words.append(f"in {len(rows)} row{'s' if len(rows) > 1 else ''} ({'-'.join(map(str, rows))})")
    text = " ".join(words)
    if n > 1:
        main = panels[f["main"]]
        even = f["emphasis_index"] <= 1.25 / n
        text += (
            "; panels of about equal size" if even
            else f"; panel {f['main'] + 1} leads with {round(main['area'] * 100)}% of the panel area"
        )  # fmt: skip
    shapes = [shape(p["ratio"]) for p in panels]
    extremes = [f"{shapes.count(s)} {s}" for s in ("wide", "tall") if s in shapes]
    if extremes:
        text += f"; {', '.join(extremes)}"
    text += f"; about {f['text_capacity']} balloon{'s' if f['text_capacity'] > 1 else ''}"
    if order == "review":
        text += "; reading order to review (column reading)"
    return text + "."


def prepare(width: float, boxes: list[list[float]]) -> tuple[str, list[list[int]]] | str:
    """One page's boxes cleaned, checked and placed: its order verdict and frames, or why it is
    dropped. Border noise is split and hand-drawn edges snapped before the order is read."""
    if len(boxes) > MAX_PANELS:
        return "too_many"
    if not separate(boxes):
        return "overlap"
    snap(boxes)
    if not separate(boxes):  # a snap that closed a gutter below zero
        return "overlap"
    if (order := order_check(boxes)) is None:
        return "order"
    placed = place(width, boxes)
    return placed if isinstance(placed, str) else (order, placed)


def _id(boxes: list[list[int]]) -> tuple[str, str]:
    """The duplicate key (the geometry at DEDUP decimals of the page, in reading order) and the id
    hashed from it."""
    key = json.dumps([[round(v * 10**DEDUP / UNIT) for v in b] for b in boxes])
    return key, "mz-" + hashlib.sha256(key.encode()).hexdigest()[:12]


def browse_order(records: list[dict]) -> list[dict]:
    """Smallest panel count first; within a count, one template from each family (frames per row
    and which panel is largest) in turn, the family seen most first, so a page of results shows
    different structures rather than one structure's near copies. Within a family, most seen, then id."""
    families: dict[tuple, list[dict]] = {}
    for r in sorted(records, key=lambda r: (-len(r["duplicates"]), r["id"])):
        f = features(r["boxes"])[1]
        families.setdefault((f["count"], tuple(f["rows"]), f["main"]), []).append(r)
    def seen(fam: list[dict]) -> int:
        return sum(len(r["duplicates"]) + 1 for r in fam)

    out = []
    for count in sorted({k[0] for k in families}):
        fams = sorted((v for k, v in families.items() if k[0] == count), key=lambda v: (-seen(v), v[0]["id"]))
        for i in range(max(map(len, fams))):
            out += [fam[i] for fam in fams if i < len(fam)]
    return out


def build(rows: list[dict]) -> tuple[list[dict], dict]:
    """Every template the rows give, as stored: {id, row, half, boxes (UNIT of the page), order,
    duplicates: [[row, half], …]}, in browse_order; and the counts.
    The first row with a geometry is its source; its later duplicates are listed."""
    counts = {"rows": len(rows), "halves": 0, "retained_halves": 0, "dropped": dict.fromkeys(REASONS, 0)}
    found: dict[str, dict] = {}
    for n, row in enumerate(rows):
        pages, dropped = halves(row)
        counts["halves"] += 2
        for reason, k in dropped.items():
            counts["dropped"][reason] += k
        for half, width, boxes in pages:
            done = prepare(width, boxes)
            if isinstance(done, str):
                counts["dropped"][done] += 1
                continue
            order, placed = done
            counts["retained_halves"] += 1
            key, id = _id(placed)
            if key in found:
                found[key]["duplicates"].append([n, half])
            else:
                found[key] = {"id": id, "row": n, "half": half, "boxes": placed, "order": order, "duplicates": []}
    items = browse_order(list(found.values()))
    counts["layouts"] = len(items)
    counts["review_order"] = sum(t["order"] == "review" for t in items)
    counts["by_count"] = {str(k): sum(len(t["boxes"]) == k for t in items) for k in range(1, MAX_PANELS + 1)}
    return items, counts


def template(record: dict, revision: str) -> dict:
    """A stored record as a LayoutTemplate: provenance, panels with their features, the page's
    features and its description."""
    panels, f = features(record["boxes"])
    f["order"] = record["order"]
    return {
        "id": record["id"],
        "version": VERSION,
        "source": {"dataset": DATASET, "revision": revision, "row": record["row"], "half": record["half"]},
        "duplicates": record["duplicates"],
        "normalization": NORMALIZATION,
        "border": True,
        "bleed": False,
        "panels": panels,
        "features": f,
        "description": describe(panels, f, record["order"]),
    }  # fmt: skip


def dumps(v) -> str:
    """The assets' byte-stable JSON."""
    return json.dumps(v, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"


# --- the shipped library -------------------------------------------------------------------------


class Library:
    """The imported records with what the filters read, loaded once; a template is expanded only
    when it is asked for. Empty (no manifest) when nothing was imported."""

    def __init__(self, path: Path = LAYOUTS_DIR):
        try:
            raw = (path / "manifest.json").read_bytes()
            self.records = json.loads((path / "layouts.json").read_text(encoding="utf-8"))
        except FileNotFoundError:
            raw, self.records = b"", []
        self.manifest = json.loads(raw) if raw else {}
        self.manifest_hash = hashlib.sha256(raw).hexdigest() if raw else ""
        self.by_id = {r["id"]: r for r in self.records}
        self.keys = [(len(r["boxes"]), features(r["boxes"])[1]["main_shape"], r["order"]) for r in self.records]

    def select(self, panel_count: int | None = None, main_shape: str | None = None, order: str | None = None) -> list[dict]:
        return [
            r for r, (n, shape_, order_) in zip(self.records, self.keys)
            if (panel_count is None or n == panel_count) and (main_shape is None or shape_ == main_shape)
            and (order is None or order_ == order)
        ]  # fmt: skip

    def template(self, record: dict) -> dict:
        return template(record, self.manifest["source"]["revision"])


@functools.cache
def library() -> Library:
    return Library()


# --- phase 10: a shortlist for a scripted page, and a layout for any page ------------------------
#
# Filter: exactly the page's panel count, a right-to-left reading order ("review" templates are
# left to manual browsing); every template's outline is already the page's inset (see `square`).
# Rank, lower first, six parts each normalized to 0–1 and weighted by WEIGHTS. Fit to the script:
#   shot:     per panel with a shot, |ln(frame ratio / SHOT_RATIO[shot])| / ln 3, capped at 1; the mean
#   text:     balloons the page's written lines need beyond each frame's text_capacity, over all of them
#   emphasis: half the L1 distance between the frames' area shares and the script's emphasis
#             (panel weights 0.5 + emphasis; 0.5 each without a panel script)
# Whether the page reads as manga at all (docs/knowledge/manga-craft.md §2–3, `structure`):
#   tiers:    the share of the horizontal gutters' length not on a straight cut across the page
#   order:    1 when the frames' own order is not the one the geometry reads (tiers top down,
#             cells right to left, a stack top down: a stack beside a tall panel is read first)
#   dominant: 1 − (largest area / next largest − 1) / (DOMINANT − 1), clipped to 0–1
# And whether the page can be drawn at all:
#   people:   1 when a panel with two or more people sits in a frame too narrow for them (`narrow`)
# The six fit parts' weights sum to 1 and people weighs as much as all of them together, so a
# layout that squeezes people into a column ranks behind every layout that does not; `shortlist`
# also puts it behind them, since its family interleave would otherwise lift a family's best.
# Panels map to frames in the page's reading order; a template never reorders the story.
# Provisional selection support for phase 11's Choice, not an aesthetic verdict.

RANK_VERSION = 4  # 2: no fill filter, the import squares every outline; 3: structure parts; 4: people
WEIGHTS = {"shot": 0.30, "text": 0.25, "emphasis": 0.10, "tiers": 0.10, "order": 0.15, "dominant": 0.10, "people": 1.0}
# The narrowest frame (w/h in page pixels) per person a panel shows side by side, from two people
# up: two need 0.9, three 1.35. A MOSS page put a two-person wide shot in a 0.4 column and drew
# one of them out of the frame; one person, or none, fits any frame the library holds.
PEOPLE_RATIO = 0.45
DOMINANT = 1.5  # the largest frame this many times the next reads as the page's lead
SHORTLIST = 12
# The frame shape (w/h in page pixels) each shot reads best in; a guess to rank by, nothing more.
SHOT_RATIO = {"close_up": 1.2, "bust": 0.9, "cowboy": 0.75, "full_body": 0.6, "wide": 1.8}


def intent(page, sc) -> dict:
    """What the ranking and the fallback read from a page, in reading order: its panels' shots,
    written lines, the panel script's emphasis and how many people each draws."""
    emph = {p.id: p.emphasis for p in sc.panels.panels} if sc.panels else {}
    ps = page.in_order()
    return {
        "count": len(ps),
        "shots": [p.shot for p in ps],
        "lines": [sum(1 for x in p.lines if x.text.strip()) for p in ps],
        "emphasis": [emph.get(p.id, 0.5) for p in ps],
        "people": [len(p.cast()) for p in ps],
    }


def needs(people: int) -> float:
    """The narrowest frame (w/h in page pixels) a panel of `people` holds them in; 0 below two."""
    return PEOPLE_RATIO * people if people >= 2 else 0.0


def narrow(ratio: float, people: int) -> bool:
    """The one check the ranking, the chooser's question, the fallback, Draw and the run's preflight
    share: a frame of this w/h is too narrow for this many people side by side."""
    return ratio < needs(people)


def _people(want: dict) -> list[int]:
    return want.get("people") or [0] * want["count"]  # an intent written before people counted


def cramped(page) -> list[dict]:
    """The page's panels (in reading order) whose frames are too narrow for their people:
    {panel (its index in reading order), ratio, people, needs}."""
    out = []
    for i, p in enumerate(page.in_order()):
        _, _, w, h = p.bounds
        ratio = round(w * W / (h * H), 2)  # as `features` rounds it, so ranking and Draw agree at the edge
        if narrow(ratio, len(p.cast())):
            out.append({"panel": i, "ratio": ratio, "people": len(p.cast()), "needs": needs(len(p.cast()))})
    return out


def undrawn(page) -> list[dict]:
    """The page's panels (in reading order) whose frames are under DRAWN: {panel, width, height}
    as shares of the page."""
    return [{"panel": i, "width": round(p.bounds[2], 3), "height": round(p.bounds[3], 3)}
            for i, p in enumerate(page.in_order()) if p.bounds[2] < DRAWN[0] or p.bounds[3] < DRAWN[1]]


def _cuts(ids: list[int], boxes, axis: int) -> list[list[int]]:
    """The frames in groups a straight cut across all of them separates along `axis` (1: tiers top
    down, 0: cells left to right), each group's frames in their given order."""
    groups: list[list[int]] = []
    end = 0
    for i in sorted(ids, key=lambda i: boxes[i][axis]):
        if not groups or boxes[i][axis] >= end:
            groups.append([])
        groups[-1].append(i)
        end = max(end, boxes[i][axis + 2])
    return [sorted(g) for g in groups]


def reading(boxes, ids: list[int] | None = None, axis: int = 1) -> list[int] | None:
    """The order the geometry reads right to left: tiers top down, each tier's cells right to left,
    a cell's stack top down, and so on; None when no straight cut divides some group (a pinwheel)."""
    ids = list(range(len(boxes))) if ids is None else ids
    if len(ids) == 1:
        return ids
    groups = _cuts(ids, boxes, axis)
    if len(groups) == 1:
        axis = 1 - axis
        groups = _cuts(ids, boxes, axis)
        if len(groups) == 1:
            return None
    out: list[int] = []
    for g in groups[::-1] if axis == 0 else groups:
        sub = reading(boxes, g, 1 - axis)
        if sub is None:
            return None
        out += sub
    return out


def structure(boxes: list[list[int]]) -> dict:
    """The page's tiers, order and dominant parts (see above), from its frames in reading order."""
    tiers = {i: t for t, g in enumerate(_cuts(list(range(len(boxes))), boxes, 1)) for i in g}
    total = off = 0
    for i, a in enumerate(boxes):
        for j, b in enumerate(boxes):
            span = min(a[2], b[2]) - max(a[0], b[0])
            between = any(
                c[1] >= a[3] and c[3] <= b[1] and min(c[2], a[2], b[2]) > max(c[0], a[0], b[0]) for c in boxes
            )  # fmt: skip
            if b[1] >= a[3] and span > 0 and not between:  # b right under a: a horizontal gutter
                total += span
                off += span if tiers[i] == tiers[j] else 0
    areas = sorted(((b[2] - b[0]) * (b[3] - b[1]) for b in boxes), reverse=True)
    lead = (areas[0] / areas[1] - 1) / (DOMINANT - 1) if len(areas) > 1 else 1.0
    return {
        "tiers": off / total if total else 0.0,
        "order": 0.0 if reading(boxes) == list(range(len(boxes))) else 1.0,
        "dominant": 1 - min(1.0, lead),
    }


def score(panels: list[dict], want: dict, boxes: list[list[int]]) -> tuple[float, dict]:
    """The template's rank (lower is better) and its parts (see above)."""
    shots = [
        min(1.0, abs(math.log(p["ratio"] / SHOT_RATIO[s])) / math.log(3))
        for p, s in zip(panels, want["shots"]) if s is not None
    ]  # fmt: skip
    need = sum(want["lines"])
    short = sum(max(0, n - p["text_capacity"]) for p, n in zip(panels, want["lines"]))
    weights = [0.5 + e for e in want["emphasis"]]
    share = [w / sum(weights) for w in weights]
    parts = {
        "shot": sum(shots) / len(shots) if shots else 0.0,
        "text": short / need if need else 0.0,
        "emphasis": sum(abs(p["area"] - t) for p, t in zip(panels, share)) / 2,
        **structure(boxes),
        "people": float(any(narrow(p["ratio"], n) for p, n in zip(panels, _people(want)))),
    }
    parts = {k: round(v, 4) for k, v in parts.items()}
    return round(sum(WEIGHTS[k] * v for k, v in parts.items()), 4), parts


def shortlist(lib: Library, want: dict) -> tuple[list[dict], int]:
    """The best SHORTLIST templates for the page, each {layout_id, score, parts, template}, and how
    many passed the filter. The best of each family (frames per row and the largest panel, as
    browse_order) come first by score then id, then each family's second best, and so on: a
    shortlist of one structure's near copies leaves nothing to choose. A template too narrow for a
    panel's people (`people` 1) comes after all of those: Draw would refuse it."""
    ranked = []
    for r in lib.select(want["count"], order="rtl"):
        if any(b[2] - b[0] < DRAWN[0] * UNIT or b[3] - b[1] < DRAWN[1] * UNIT for b in r["boxes"]):
            continue  # a frame the renderer cannot find
        panels, f = features(r["boxes"])
        s, parts = score(panels, want, r["boxes"])
        ranked.append([s, r["id"], parts, r, (tuple(f["rows"]), f["main"])])
    ranked.sort(key=lambda t: (t[0], t[1]))
    seen: dict[tuple, int] = {}
    for t in ranked:
        seen[t[4]] = seen.get(t[4], -1) + 1
        t[4] = seen[t[4]]  # its place within its family
    ranked.sort(key=lambda t: (t[2]["people"], t[4], t[0], t[1]))
    return [{"layout_id": id, "score": s, "parts": parts, "template": lib.template(r)} for s, id, parts, r, _ in ranked[:SHORTLIST]], len(ranked)


# The generated fallback: rows top to bottom, cells right to left in each row, cut from the
# page's inset with models.GUTTER between cells and TIER_GUTTER between rows. The emphasized panel
# (the highest emphasis, when the page's emphasis differs at all) takes a row of its own and twice
# a row's height, and so does every panel of two or more people (at a row's height); the rest pair
# up in reading order, and where a run of them is odd the page intent's hash decides whether its
# lone panel comes first or last. Row heights and cell widths follow the weights, and each row of
# two leans by STAGGER, right and left in turn, so the in-tier gutters never line up down the page.
# A row holding people is never taller than keeps their frame `needs` wide; the height it gives up
# goes to the other rows or, when every row is held, stays above and below the frames. A frame
# under MIN_LEAF of the page either way falls back to equal rows of two (leaning the same way,
# people still held), an odd last panel across its row.

MIN_LEAF = 0.12
STAGGER = 1.5  # the wider cell of a row of two over the narrower: 3:2, then 2:3 in the next


def _rows(want: dict, rng) -> tuple[list[list[int]], int | None]:
    e, n = want["emphasis"], want["count"]
    main = e.index(max(e)) if n > 1 and max(e) > min(e) else None
    alone = {main} | {i for i, k in enumerate(_people(want)) if needs(k)}

    def pairs(ids: list[int]) -> list[list[int]]:
        if len(ids) % 2 and len(ids) > 1 and rng.random() < 0.5:
            return [ids[:1], *(ids[i : i + 2] for i in range(1, len(ids), 2))]
        return [ids[i : i + 2] for i in range(0, len(ids), 2)]

    rows, run = [], []
    for i in range(n):
        if i in alone:
            rows += [*pairs(run), [i]]
            run = []
        else:
            run.append(i)
    return rows + pairs(run), main


def _share(total: float, weights: list[float], caps: list[float]) -> list[float]:
    """`total` split by `weights`, no part past its cap; what a capped part gives up goes to the rest."""
    out: list[float | None] = [None] * len(weights)
    while open_ := [k for k, v in enumerate(out) if v is None]:
        unit = total / sum(weights[k] for k in open_)
        over = [k for k in open_ if weights[k] * unit > caps[k]]
        for k in over or open_:
            out[k] = caps[k] if over else weights[k] * unit
            total -= out[k]
    return out


def _cut(rows: list[list[int]], weight, need: list[float]) -> list[tuple[float, float, float, float]]:
    x, y, w, h = PANEL_BOX
    free_h = h - TIER_GUTTER * (len(rows) - 1)
    widths = []
    pairs = 0
    for r in rows:
        free_w = w - GUTTER * (len(r) - 1)
        cell = {i: weight(i) for i in r}
        if len(r) == 2:
            cell[r[pairs % 2]] *= STAGGER
            pairs += 1
        widths.append({i: free_w * cell[i] / sum(cell.values()) for i in r})
    # The tallest a row may be with its people's frames still `need` wide, 1/UNIT under it for the
    # stored rounding.
    caps = [min((cw * W / (need[i] * H) - 1 / UNIT for i, cw in ws.items() if need[i]), default=math.inf) for ws in widths]
    heights = _share(free_h, [max(weight(i) for i in r) for r in rows], caps)
    top = y + (free_h - sum(heights)) / 2  # nothing left over unless every row is held
    boxes: dict[int, tuple] = {}
    for r, ws, rh in zip(rows, widths, heights):
        right = x + w
        for i in r:  # the first of a row on the right
            boxes[i] = (right - ws[i], top, ws[i], rh)
            right -= ws[i] + GUTTER
        top += rh + TIER_GUTTER
    return [boxes[i] for i in range(len(boxes))]


def fallback(want: dict) -> dict:
    """A layout for the page generated from its intent alone, as a template the editor applies:
    {id "gen-…", provenance "generated", panels, features, description}. The same intent gives the
    same layout, never a MangaZero id, and never a frame too narrow for its people (`narrow`)."""
    seed = hashlib.sha256(json.dumps(want, sort_keys=True).encode()).hexdigest()
    rows, main = _rows(want, random.Random(int(seed, 16)))
    need = [needs(k) for k in _people(want)]
    cells = _cut(rows, lambda i: 2.0 if i == main else 1.0, need)
    if any(cw < MIN_LEAF or ch < MIN_LEAF for _, _, cw, ch in cells):
        cells = _cut([list(range(i, min(i + 2, want["count"]))) for i in range(0, want["count"], 2)], lambda i: 1.0, need)
    boxes = [[round(cx * UNIT), round(cy * UNIT), round((cx + cw) * UNIT), round((cy + ch) * UNIT)] for cx, cy, cw, ch in cells]
    panels, f = features(boxes)
    f["order"] = "rtl"
    return {
        "id": "gen-" + hashlib.sha256(json.dumps(boxes).encode()).hexdigest()[:12],
        "provenance": "generated",
        "border": True,
        "bleed": False,
        "panels": panels,
        "features": f,
        "description": describe(panels, f, "rtl"),
    }
