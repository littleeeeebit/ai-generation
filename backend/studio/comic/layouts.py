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
  frames facing each other across less than MIN_GUTTER once placed are moved apart to it.
  A row missing either width cannot be split and is rejected whole.
- Normalization is `frame-envelope`: the retained boxes' bounding envelope, scaled uniformly and
  centred into the B5 page's default inset (models.PANEL_BOX). Relative boxes survive; the
  source page's own margins do not, and nothing here claims to be the original page.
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
from pathlib import Path

from studio.comic.lettering import H, W
from studio.comic.models import MAX_PANELS, PANEL_BOX
from studio.settings import REPO_ROOT

DATASET = "jianzongwu/MangaZero"
LAYOUTS_DIR = REPO_ROOT / "assets" / "comic" / "layouts"
VERSION = 1  # of the import rules below; a change re-derives every template
NORMALIZATION = "frame-envelope"

SPLIT_SLACK = 0.02  # of the narrower page: how far a box may cross the split and still be one page's
OVERLAP = 0.02  # of the smaller box's area: more is a frame drawn over another, not border noise
SNAP = 0.015  # of the envelope's width (height): same-side edges this close are one line drawn by hand
MIN_GUTTER = 0.01  # of the page's width (17 px), both ways: frames closer than this are moved apart
MIN_FRAME = 0.04  # of the page's width (height): a thinner frame once placed is rejected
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
        a, b = spans[h]
        clip = [max(x1, a) - a, max(y1, 0), min(x2, b) - a, y2]  # slack past the half's edges cut off
        reason = (
            "degenerate" if x2 <= x1 or y2 <= y1
            else "out_of_width" if x1 < -slack or x2 > w1 + w2 + slack or y1 < -slack
            else "out_of_width" if clip[2] <= clip[0] or clip[3] <= clip[1]  # all of it in the slack
            else "crossing" if len(hit) == 2
            else None
        )  # fmt: skip
        if reason:
            for k in hit:
                bad.setdefault(k, reason)
        else:
            kept[h].append(clip)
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
    frames facing each other across less than MIN_GUTTER of the page's width (the same pixels
    both ways) each give up half of the missing gap. Every pair on one line gets the same new
    coordinates, so snapped edges stay aligned."""
    for axis, g in ((0, MIN_GUTTER * UNIT), (1, MIN_GUTTER * UNIT * W / H)):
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


def place(width: float, boxes: list[list[float]]) -> list[list[int]] | str:
    """The boxes fitted into the page's default inset by their envelope, as [x0, y0, x1, y1] in
    UNIT of the page; or the reason the half is dropped."""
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
        return "small"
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
