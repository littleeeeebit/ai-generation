"""Korean lettering: the bundled fonts, eojeol wrapping, emotion shapes, the text interior, the
font fit, and the SVG fragments that draw them.

Geometry is in output pixels on the page. A bubble is laid out in its own frame, its box
unrotated; its rotation turns the drawn group about the box centre, so the interior and the line
boxes are in that unrotated frame.

Every character is placed at an x of its own, from the advance of the font that draws it: the
line widths measured here are the widths drawn, in the browser and in resvg alike (phase 1:
letting a renderer lay out a line put Chrome 3 px off resvg at 38 px). Where the chosen font has
no glyph (Black Han Sans and Gaegu cover 2581 and 2350 of the 11172 Hangul syllables, and neither
has "…"), Noto Sans KR draws that character, in a tspan of its own; no renderer picks a fallback.

Scale. Text follows its panel's area, never its shape: scale(panel) = sqrt(A_panel / A_ref), with
A_ref a fifth of the page (REF_SHARE), so a panel of a fifth of the page letters at 1 and one of
four times the area at 2, whatever its aspect. A balloon's fit runs from DEFAULT_PX · scale down to
MIN_PX · scale, never under MIN_PX (24, the floor). A sound's size is a rung of a golden ladder:
SFX_BASE · scale · φ^k, k = -1, 0, 1 for small, medium and large (SFX_STEP; φ the golden ratio),
clamped so its text, outline included (SFX_STROKE em), fits the panel's inscribed box (interior of
its frame) and to the model's 24..400 px.
"""

import hashlib
import json
import math
from dataclasses import dataclass, field
from functools import lru_cache
from xml.sax.saxutils import escape

import cv2
import numpy as np

from studio.comic.models import Bubble, EpisodeSettings, Line, Page, Panel, Sfx, area, length
from studio.settings import REPO_ROOT

W, H = 1702, 2400  # B5 ratio 1:1.41 at 2400 px tall: round(2400 / 1.41)
FONTS_DIR = REPO_ROOT / "assets" / "comic" / "fonts"
FALLBACK = "noto-sans-kr"  # draws every Hangul syllable
EMOTION_FONT = {
    "normal": "noto-sans-kr",
    "narration": "noto-sans-kr",
    "shout": "black-han-sans",
    "thought": "gaegu",
    "whisper": "gowun-dodum",
}
DEFAULT_PX = 38  # the fit starts here (times the panel's scale) and shrinks
MIN_PX = 24  # it ends here (times the scale, never under MIN_PX); below that a line overflows instead
REF_SHARE = 5  # A_ref, the panel lettered at scale 1, is 1 / REF_SHARE of the page
PHI = (1 + math.sqrt(5)) / 2
SFX_BASE = 120  # px of a medium sound in a reference panel
SFX_STEP = {"small": -1, "medium": 0, "large": 1}  # k of φ^k
SFX_STROKE = 0.14  # a sound's outline, in em (placement keeps a restyled one's ratio)
SFX_PX = (24, 400)  # models.Sfx.font_px's bounds
LEADING = 1.3  # baseline to baseline, in em
PAD = 0.08  # the interior's inset, of the bubble's shorter side
TAIL_HALF = 0.22  # half the tail's base, as an angle on the balloon (radians)
OUTLINE_PX = 4
MASK_SIDE = 512  # the interior is found on a mask at most this many samples on a side
GROW_STEPS = 12


@lru_cache(maxsize=1)
def manifest() -> dict:
    return json.loads((FONTS_DIR / "manifest.json").read_text(encoding="utf-8"))["fonts"]


def manifest_hash() -> str:
    return hashlib.sha256((FONTS_DIR / "manifest.json").read_bytes()).hexdigest()


def font_files() -> list[str]:
    return [str(FONTS_DIR / f["file"]) for f in manifest().values()]


@dataclass(frozen=True)
class Font:
    family: str
    advances: dict[int, int]  # code point -> advance, font units
    notdef: int
    upm: int
    mid: float  # baseline to the middle of a Hangul syllable, in em
    size: float  # a Hangul syllable's drawn size, in em: the geometric mean of SIZE_SAMPLE's ink boxes


# The syllables a font's drawn size is measured on: the most frequent in Korean text, with and without
# a final consonant. Measured, Noto Sans KR draws them 0.82 em, Gowun Dodum (whisper) 0.80, Black Han
# Sans (shout) 0.74 and Gaegu (thought) 0.59: at the 24 px floor a thought read as speech at 17 px.
SIZE_SAMPLE = "이다는의에하고가을지한서기로도사를으리나자대어일시"


@lru_cache(maxsize=8)
def font(font_id: str) -> Font:
    from fontTools.pens.boundsPen import BoundsPen
    from fontTools.ttLib import TTFont

    entry = manifest()[font_id]
    f = TTFont(str(FONTS_DIR / entry["file"]), lazy=True)
    cmap, hmtx = f.getBestCmap(), f["hmtx"]
    glyphs = f.getGlyphSet()
    upm = f["head"].unitsPerEm

    def bounds(c):
        pen = BoundsPen(glyphs)
        glyphs[cmap[ord(c)]].draw(pen)
        return pen.bounds

    _, y0, _, y1 = bounds("한")
    boxes = [bounds(c) for c in SIZE_SAMPLE if ord(c) in cmap]
    size = math.exp(sum(math.log((b[2] - b[0]) * (b[3] - b[1])) for b in boxes) / (2 * len(boxes))) / upm
    return Font(entry["family"], {cp: hmtx[g][0] for cp, g in cmap.items()}, hmtx[".notdef"][0], upm, (y0 + y1) / 2 / upm, size)


def missing(text: str) -> str:
    """The characters no bundled font draws (Noto Sans KR, the fallback, has the most)."""
    has = font(FALLBACK).advances
    return "".join(sorted({c for c in text if c != "\n" and ord(c) not in has}))


def runs(text: str, font_id: str) -> list[tuple[str, list[float]]]:
    """The text as (font id, advances in em) runs: each character drawn by the chosen font
    when it has the glyph, by the fallback otherwise."""
    out: list[tuple[str, list[float]]] = []
    for c in text:
        fid = font_id if ord(c) in font(font_id).advances else FALLBACK
        f = font(fid)
        adv = f.advances.get(ord(c), f.notdef) / f.upm
        if out and out[-1][0] == fid:
            out[-1][1].append(adv)
        else:
            out.append((fid, [adv]))
    return out


def width(text: str, font_id: str, px: float) -> float:
    return sum(sum(a) for _, a in runs(text, font_id)) * px


def wrap(text: str, font_id: str, px: float, max_width: float, force: bool = False) -> list[str] | None:
    """Wrapping at eojeol (whitespace) boundaries, explicit breaks kept: as few lines as greedy
    wrapping makes, broken as evenly as they go (_even). None when an eojeol alone is wider than
    `max_width`: Hangul syllables are never split (`force` puts it on a line of its own instead,
    too wide)."""
    out = []
    for para in text.split("\n"):
        words, line, n = para.split(), "", 1
        for word in words:
            if not force and width(word, font_id, px) > max_width:
                return None
            joined = f"{line} {word}" if line else word
            if line and width(joined, font_id, px) > max_width:
                line, n = word, n + 1
            else:
                line = joined
        out.extend(_even(words, n, lambda s: width(s, font_id, px), max_width) if words else [""])
    return out


def _even(words: list[str], n: int, measure, max_width: float) -> list[str]:
    """`words` on `n` lines, each within `max_width` (or one word alone), with the least sum of
    squared slack. Live: greedy breaks at a balloon's narrow width left one short eojeol alone in
    the middle ("혼자서도 할 / 수 / 있었거든요?!"); lettered centred, even lines read as phrases."""
    k = len(words)
    best = {(0, 0): (0.0, [])}
    for lines in range(1, n + 1):
        for end in range(lines, k + 1):
            options = []
            for start in range(lines - 1, end):
                if (start, lines - 1) not in best:
                    continue
                text = " ".join(words[start:end])
                w = measure(text)
                if w > max_width and end - start > 1:
                    continue
                cost, kept = best[(start, lines - 1)]
                options.append((cost + max(0.0, max_width - w) ** 2, [*kept, text]))
            if options:
                best[(end, lines)] = min(options, key=lambda o: o[0])
    return best[(k, n)][1]


def block_height(n: int, px: float) -> float:
    """n lines, each a 1 em box about its syllables' middle, LEADING apart."""
    return px * ((n - 1) * LEADING + 1)


# --- shapes ------------------------------------------------------------------------------------


def _ellipse_point(cx, cy, rx, ry, f, t):
    return cx + rx * f * math.cos(t), cy + ry * f * math.sin(t)


def _radial(cx, cy, rx, ry, angles, factors):
    return [_ellipse_point(cx, cy, rx, ry, f, t) for t, f in zip(angles, factors)]


def _factor(angles: np.ndarray, factors: np.ndarray, t: float) -> float:
    """The outline's radius factor at angle t, between its vertices."""
    return float(np.interp(t % (2 * math.pi), np.append(angles, 2 * math.pi), np.append(factors, factors[0])))


def _outline(shape: str, w: float, h: float) -> tuple[np.ndarray, np.ndarray]:
    """The body as vertex angles and radius factors on the box's inscribed ellipse."""
    if shape == "shout":
        # Deterministic spikes: about one per 70 px of perimeter, the points' depth varying in a
        # fixed pattern so it reads hand-drawn without any randomness.
        n = int(np.clip(math.pi * (w + h) / 2 / 70, 10, 36))
        angles = np.arange(2 * n) * math.pi / n
        depth = min(0.22, 60 / min(w, h))
        pattern = np.array([1.0, 0.93, 0.98, 0.9, 1.0, 0.95])
        factors = np.where(np.arange(2 * n) % 2 == 0, pattern[np.arange(2 * n) // 2 % 6], 1 - depth)
        return angles, factors
    if shape == "thought":
        # A cloud: n scallops meeting in inward cusps.
        n = int(np.clip(math.pi * (w + h) / 2 / 90, 8, 24))
        angles = np.linspace(0, 2 * math.pi, 16 * n, endpoint=False)
        return angles, 0.86 + 0.14 * np.sqrt(np.abs(np.sin(n * angles / 2)))
    angles = np.linspace(0, 2 * math.pi, 96, endpoint=False)
    return angles, np.ones_like(angles)


def _rounded_rect(x, y, w, h) -> list[tuple[float, float]]:
    r = 0.12 * min(w, h)
    pts = []
    for cx, cy, a0 in ((x + w - r, y + r, -90), (x + w - r, y + h - r, 0), (x + r, y + h - r, 90), (x + r, y + r, 180)):
        pts += [(cx + r * math.cos(math.radians(a0 + d)), cy + r * math.sin(math.radians(a0 + d))) for d in range(0, 91, 10)]
    return pts


@dataclass
class Shape:
    body: list[tuple[float, float]]  # the balloon without its tail: the interior is inside it
    outline: list[tuple[float, float]]  # what is drawn: the body, and the tail when it has one
    dots: list[tuple[float, float, float]] = field(default_factory=list)  # thought: circles to the tip
    dashed: bool = False


def shape(kind: str, box: tuple[float, float, float, float], tip: tuple[float, float] | None) -> Shape:
    """The balloon for an emotion in `box` (x, y, w, h px), its tail pointing at `tip` (px, in the
    bubble's unrotated frame). A tip inside the balloon, and narration, draw no tail."""
    x, y, w, h = box
    if kind == "narration":
        body = _rounded_rect(x, y, w, h)
        return Shape(body, body)
    cx, cy, rx, ry = x + w / 2, y + h / 2, w / 2, h / 2
    angles, factors = _outline(kind, w, h)
    body = _radial(cx, cy, rx, ry, angles, factors)
    s = Shape(body, body, dashed=kind == "whisper")
    if tip is None:
        return s
    t = math.atan2((tip[1] - cy) / ry, (tip[0] - cx) / rx)
    edge = _factor(angles, factors, t)
    if ((tip[0] - cx) / rx) ** 2 + ((tip[1] - cy) / ry) ** 2 <= edge**2:
        return s
    if kind == "thought":
        # Three shrinking circles from the balloon's edge toward the tip.
        ex, ey = _ellipse_point(cx, cy, rx, ry, edge, t)
        r0 = max(6.0, 0.14 * min(rx, ry))
        s.dots = [(ex + (tip[0] - ex) * k, ey + (tip[1] - ey) * k, r0 * q) for k, q in ((0.3, 1), (0.62, 0.66), (0.92, 0.42))]
        return s
    # The tail: the outline the long way round from one side of the tail's base to the other,
    # then out to the tip.
    t0 = t + TAIL_HALF
    around = t0 + np.linspace(0, 2 * math.pi - 2 * TAIL_HALF, 90)
    if kind == "shout":  # keep the spikes: their vertices inside the span, the ends interpolated
        rel = (angles - t0) % (2 * math.pi)
        inside = np.sort(rel[rel < 2 * math.pi - 2 * TAIL_HALF])
        around = t0 + np.concatenate([[0], inside[inside > 0], [2 * math.pi - 2 * TAIL_HALF]])
    s.outline = [_ellipse_point(cx, cy, rx, ry, _factor(angles, factors, a), a) for a in around] + [tip]
    return s


def interior(body: list[tuple[float, float]], box: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
    """The largest rectangle around the distance transform's maximum whose every point lies at
    least PAD of the shorter side inside the body (x, y, w, h px). Only this temporary mask is
    rasterized; the lettering stays vector."""
    x, y, w, h = box
    s = min(1.0, MASK_SIDE / max(w, h))
    # One empty sample all round: the distance transform measures to the nearest zero, and a body
    # reaching its box's edge (narration fills it) has none past the edge otherwise.
    mw, mh = math.ceil(w * s) + 2, math.ceil(h * s) + 2
    mask = np.zeros((mh, mw), np.uint8)
    pts = np.array([((px - x) * s + 1, (py - y) * s + 1) for px, py in body], np.float64)
    cv2.fillPoly(mask, [np.round(pts * 16).astype(np.int32)], 255, lineType=cv2.LINE_8, shift=4)
    dist = cv2.distanceTransform(mask, cv2.DIST_L2, 5)
    valid = dist > PAD * min(w, h) * s
    if not valid.any():
        return x + w / 2, y + h / 2, 0.0, 0.0
    cy, cx = np.unravel_index(int(np.argmax(dist)), dist.shape)
    # Per column, the valid run through row cy: rows up (cy included) and down.
    up = np.cumprod(valid[cy::-1], axis=0).sum(axis=0)
    down = np.cumprod(valid[cy:], axis=0).sum(axis=0)
    # A rectangle of columns l..r holding cx is as tall as the shortest run in it, and a minimum
    # over l..r is the smaller of the minima over l..cx and cx..r.
    ul, dl = np.minimum.accumulate(up[cx::-1])[::-1], np.minimum.accumulate(down[cx::-1])[::-1]
    ur, dr = np.minimum.accumulate(up[cx:]), np.minimum.accumulate(down[cx:])
    tall = np.minimum(ul[:, None], ur[None, :]) + np.minimum(dl[:, None], dr[None, :]) - 1
    wide = np.arange(cx, mw)[None, :] - np.arange(cx + 1)[:, None] + 1
    area = np.where(tall > 0, tall * wide, 0)
    left, r = np.unravel_index(int(np.argmax(area)), area.shape)  # columns left and cx + r
    top = cy - min(ul[left], ur[r]) + 1
    return x + (left - 1) / s, y + (top - 1) / s, int(wide[0, r] - left) / s, int(tall[left, r]) / s


@dataclass
class Layout:
    """How a bubble or an SFX is lettered, in page pixels."""

    id: str
    box: tuple[float, float, float, float]  # as drawn (a bubble may grow past the stored box)
    rotation: float
    font_id: str
    font_px: float
    lines: list[str]
    line_boxes: list[tuple[float, float, float, float]]  # x, y, w, h: each line's 1 em box
    interior: tuple[float, float, float, float] | None = None  # bubbles only
    overflow: bool = False
    grown: bool = False
    shape: Shape | None = None


def _place(text_lines: list[str], font_id: str, px: float, cx: float, cy: float) -> list[tuple[float, float, float, float]]:
    """1 em boxes of the lines, each centred on cx, the block centred on cy."""
    top = cy - block_height(len(text_lines), px) / 2
    return [
        (cx - width(t, font_id, px) / 2, top + i * px * LEADING, width(t, font_id, px), px)
        for i, t in enumerate(text_lines)
    ]


def scale(p: Panel) -> float:
    """sqrt(A_panel / A_ref): the panel's frame area over a fifth of the page's."""
    return math.sqrt(abs(area(p.polygon)) * REF_SHARE)


def text_px(p: Panel, font_id: str = FALLBACK) -> tuple[int, int]:
    """The balloon fit's range in the panel for `font_id`: (lowest, highest) whole px. A font drawing
    its syllables smaller than the fallback's (Font.size) gets a range that much larger, so every
    emotion's text reaches the same drawn size at the floor."""
    s = scale(p)
    k = max(1.0, font(FALLBACK).size / font(font_id).size)
    lo = round(max(MIN_PX, MIN_PX * s) * k)
    return lo, max(lo, round(DEFAULT_PX * s * k))


def inscribed(p: Panel) -> tuple[float, float, float, float]:
    """The panel's inscribed box (x, y, w, h px): the interior of its frame."""
    pts = [(u * W, v * H) for u, v in p.polygon]
    xs, ys = zip(*pts)
    return interior(pts, (min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)))


def sfx_px(p: Panel, size: str, text: str, font_id: str) -> int:
    """A sound's font px in the panel: SFX_BASE · scale · φ^k, clamped to the inscribed box."""
    px = SFX_BASE * scale(p) * PHI ** SFX_STEP[size]
    _, _, iw, ih = inscribed(p)
    em = width(text, font_id, 1) + SFX_STROKE  # the outline's half on either side
    px = min(px, iw / max(em, 1e-6), ih / (1 + SFX_STROKE))
    return int(min(max(round(px), SFX_PX[0]), SFX_PX[1]))


def fit_text(text: str, font_id: str, room: tuple[float, float, float, float],
             lo: int = MIN_PX, hi: int = DEFAULT_PX) -> tuple[float, list[str]] | None:
    """The largest whole pixel size from `hi` down to `lo` (text_px's range) at which the wrapped
    text fits the room, and its lines; None when it fits at none (binary search)."""
    _, _, w, h = room

    def fits(px):
        lines = wrap(text, font_id, px, w)
        return lines if lines is not None and block_height(len(lines), px) <= h else None

    if (best := fits(lo)) is None:
        return None
    found = (lo, best)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if (lines := fits(mid)) is not None:
            lo, found = mid, (mid, lines)
        else:
            hi = mid - 1
    return found


def _rotate(p: tuple[float, float], c: tuple[float, float], degrees: float) -> tuple[float, float]:
    a = math.radians(degrees)
    dx, dy = p[0] - c[0], p[1] - c[1]
    return c[0] + dx * math.cos(a) - dy * math.sin(a), c[1] + dx * math.sin(a) + dy * math.cos(a)


def _grown(box, k, limit):
    """`box` scaled by k about its centre, then moved (not shrunk) to stay inside `limit`."""
    x, y, w, h = box
    lx, ly, lw, lh = limit
    nw, nh = w * k, h * k
    nx = min(max(x + w / 2 - nw / 2, lx), lx + lw - nw)
    ny = min(max(y + h / 2 - nh / 2, ly), ly + lh - nh)
    return nx, ny, nw, nh


def bubble(b: Bubble, line: Line, owner: Panel) -> Layout:
    """Lay out one bubble. When its text fits at no size down to MIN_PX, the balloon grows about
    its centre as little as makes it fit, within its panel (and its own box, where it already
    reaches outside the panel); failing that it keeps its box and overflows, drawn at the panel's
    lowest size (text_px)."""
    kind = line.emotion
    font_id = b.style_overrides.font_id or EMOTION_FONT[kind]
    px_lo, px_hi = text_px(owner, font_id)
    box = (b.box.x * W, b.box.y * H, b.box.w * W, b.box.h * H)
    if b.mode == "generated" and b.generated and b.generated.detection != "fallback_vector":
        # Generated artwork stays fixed; a capacity failure uses the ordinary vector path.
        from studio.comic.bubbles import generated_room
        room = generated_room(b.generated.interior_polygon)
        fit = fit_text(line.text, font_id, room, px_lo, px_hi) if line.text.strip() else (px_hi, [])
        if fit is not None:
            px, lines = fit
            return Layout(str(b.id), box, 0, font_id, px, lines,
                          _place(lines, font_id, px, room[0] + room[2] / 2, room[1] + room[3] / 2), interior=room)
    tip = None if b.tail is None else (b.tail[0] * W, b.tail[1] * H)

    def attempt(bx):
        c = (bx[0] + bx[2] / 2, bx[1] + bx[3] / 2)
        local_tip = None if tip is None else _rotate(tip, c, -b.rotation)
        sh = shape(kind, bx, local_tip)
        room = interior(sh.body, bx)
        return sh, room, (fit_text(line.text, font_id, room, px_lo, px_hi) if line.text.strip() else (px_hi, []))

    sh, room, fit = attempt(box)
    grown = False
    if fit is None:
        px, py, pw, ph = owner.bounds
        x0, y0 = min(px * W, box[0]), min(py * H, box[1])
        x1, y1 = max((px + pw) * W, box[0] + box[2]), max((py + ph) * H, box[1] + box[3])
        limit = (x0, y0, x1 - x0, y1 - y0)
        kmax = min(limit[2] / box[2], limit[3] / box[3])
        big = attempt(_grown(box, kmax, limit)) if kmax > 1 else None
        if big is not None and big[2] is not None:
            lo, hi, best = 1.0, kmax, (_grown(box, kmax, limit), big)
            for _ in range(GROW_STEPS):
                mid = (lo + hi) / 2
                tried = attempt(_grown(box, mid, limit))
                if tried[2] is not None:
                    hi, best = mid, (_grown(box, mid, limit), tried)
                else:
                    lo = mid
            box, (sh, room, fit) = best
            grown = True
    overflow = fit is None
    # Overflowing text is drawn at the lowest size, wrapped where it can be: visibly past its balloon.
    px, lines = (px_lo, wrap(line.text, font_id, px_lo, room[2], force=True)) if overflow else fit
    cx, cy = room[0] + room[2] / 2, room[1] + room[3] / 2
    return Layout(
        str(b.id), box, b.rotation, font_id, px, lines, _place(lines, font_id, px, cx, cy),
        interior=room, overflow=overflow, grown=grown, shape=sh,
    )  # fmt: skip


def sfx(s: Sfx) -> Layout:
    x, y = s.x * W, s.y * H
    (box,) = _place([s.text], s.font_id, s.font_px, x, y)
    return Layout(str(s.id), box, s.rotation, s.font_id, s.font_px, [s.text], [box])


def page(p: Page) -> dict[str, Layout]:
    """Every lettered object of the page that draws something: bubbles with text, SFX with text."""
    owners = p.owners()
    out = {}
    for b in p.bubbles:
        owner, line = owners[b.line_id]
        if line.text.strip():
            out[str(b.id)] = bubble(b, line, owner)
    for s in p.sfx:
        if s.text.strip():
            out[str(s.id)] = sfx(s)
    return out


def check(pages: list[Page], settings: EpisodeSettings) -> str | None:
    """Why a document breaks the episode's limits, or None. Characters no font draws are the
    export's to refuse (`undrawn`): an upgraded phase 2 line may hold one and must stay savable."""
    for page_ in pages:
        for p in page_.in_order():
            at = f"page {page_.index + 1}, panel {p.order + 1}"
            if len(p.lines) > settings.bubbles_per_panel:
                return f"{at} has {len(p.lines)} lines; the limit is {settings.bubbles_per_panel} per panel"
            for n, line in enumerate(p.lines, 1):
                if (count := length(line.text)) > settings.max_chars:
                    return f"{at}: line {n} has {count} characters; the limit is {settings.max_chars}"
    return None


def undrawn(page_: Page) -> str | None:
    """Why the page would draw a character no bundled font has, or None."""
    for p in page_.in_order():
        for n, line in enumerate(p.lines, 1):
            if gone := missing(line.text):
                return f"page {page_.index + 1}, panel {p.order + 1}: line {n} has characters no bundled font draws: {gone}"
    for n, s in enumerate(page_.sfx, 1):
        if gone := missing(s.text):
            return f"page {page_.index + 1}: sound {n} has characters no bundled font draws: {gone}"
    return None


# --- SVG ---------------------------------------------------------------------------------------


def num(v: float) -> str:
    return f"{v:.2f}".rstrip("0").rstrip(".")


def _path(points) -> str:
    return "M" + " L".join(f"{num(x)} {num(y)}" for x, y in points) + " Z"


def _tspans(text: str, font_id: str, px: float, x: float, baseline: float) -> str:
    """One line as runs of explicitly placed characters, each run in the font that draws it."""
    out = []
    for fid, advances in runs(text, font_id):
        xs = []
        for a in advances:
            xs.append(num(x))
            x += a * px
        chars = text[: len(advances)]
        text = text[len(advances) :]
        family = f"font-family=\"'{font(fid).family}'\""
        out.append(f'<tspan x="{" ".join(xs)}" y="{num(baseline)}" {family}>{escape(chars)}</tspan>')
    return "".join(out)


def _text(lay: Layout, attrs: str) -> str:
    mid = font(lay.font_id).mid * lay.font_px
    spans = "".join(
        _tspans(t, lay.font_id, lay.font_px, bx, by + by_h / 2 + mid)
        for t, (bx, by, _, by_h) in zip(lay.lines, lay.line_boxes)
    )  # fmt: skip
    return f'<text font-size="{num(lay.font_px)}" {attrs}>{spans}</text>'


def _turn(lay: Layout) -> str:
    x, y, w, h = lay.box
    return f' transform="rotate({num(lay.rotation)} {num(x + w / 2)} {num(y + h / 2)})"' if lay.rotation else ""


def bubble_svg(lay: Layout) -> str:
    if lay.shape is None:
        return '<g>' + _text(lay, 'fill="#000"') + '</g>'
    sh = lay.shape
    paint = f'fill="#fff" stroke="#000" stroke-width="{OUTLINE_PX}" stroke-linejoin="round"'
    dash = ' stroke-dasharray="14 10"' if sh.dashed else ""
    dots = "".join(f'<circle cx="{num(x)}" cy="{num(y)}" r="{num(r)}" {paint}/>' for x, y, r in sh.dots)
    return (
        f"<g{_turn(lay)}>"
        f'<path d="{_path(sh.outline)}" {paint}{dash}/>{dots}'
        + _text(lay, 'fill="#000"')
        + "</g>"
    )


def sfx_svg(lay: Layout, s: Sfx) -> str:
    attrs = (
        f'fill="{s.fill}" stroke="{s.stroke}" stroke-width="{num(s.stroke_px)}" stroke-linejoin="round" '
        f'paint-order="stroke"'
    )
    return f"<g{_turn(lay)}>{_text(lay, attrs)}</g>"
