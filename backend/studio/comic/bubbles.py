"""Automatic balloon placement (phase 19): what a panel's art holds, where each line's balloon goes
and where its tail points. No model is asked anything: the detections come from comic.bubbles
(studio.recipes.comic), the rest is arithmetic on them. The spec is docs/knowledge/manga-craft.md §6.

Occupancy. The detectors run on the image the page shows for the panel (its unifying pass or colour
match while current, else its art). Their boxes are kept as fractions of that image with their
confidence and are put on the page through the panel's crop (render.placement), so a new crop, frame
or a larger copy of the same image never needs detecting again. Faces grow by FACE_GROW of their
size on each side, bodies by BODY_GROW. The user's protected rectangles (models.Region) count as
faces. A panel reads `uncertain` when it has no art, was not detected on the image it shows, a
detector could not run, a detection is under UNCERTAIN confidence, or it holds fewer faces and
protected rectangles than the people it names: a region nothing was found in is never called safe.

Placement. Lines are placed panel by panel in reading order, each panel's lines in their order.
Each balloon is first sized as the phase 3 lettering draws it: the smallest box of its emotion's
shape whose interior holds the text at the size tried, through the panel's range from
lettering.DEFAULT_PX · scale down to MIN_PX · scale (lettering.text_px). Positions are a
GRID × GRID lattice over the panel's bounding box, of the balloon's interior, which
must lie inside the frame, with at most OUTSIDE of the box outside it (and the box inside the
page). Each costs the energy

    E = Σ WEIGHTS[t] · t = 100·face + 30·body + 20·bubble + 8·tail + 2·reading

with face, body and bubble the share of the balloon's box they cover (bubble: the page's other
balloons and its sounds, plus the share of the tail's path crossing them and of earlier balloons'
lines to their speakers crossing the box: tails never cross), tail the attraction to the speaker's
anchor, 1 − exp(−d² / 2σ²) with d the distance from the box to the anchor and σ = SIGMA of the
panel's diagonal (1, the most, when the box is too near the speaker's face for a tail to show), and
reading the box's distance from the panel's top right corner (half across, half down). The
attraction saturates: λ = 8 makes a balloon half a diagonal from its speaker (d = 2σ, 8·(1 − e⁻²)
= 6.9) cost more than one covering a fifth of a body (30 · 0.2 = 6), and covering a tenth of a
face (10) still costs more than the farthest place. A position is inverted when it would read before
a balloon of an earlier line of its panel, or after a locked one of a later line: within a row (the
two overlap vertically by half the lower one) the right one reads first, else the upper one. Clean
positions cover no face and no balloon and invert nothing; while any exists at any size down to
MIN_PX, only those count, and among them first those with room for a tail (not within
TAIL_GAP + 2·MIN_TAIL of the speaker's face), then those whose line to the speaker's anchor crosses
no one else's face or body (a tail pointing over a face, or ending on a body, reads as that
person's; phase 19.5 added the bodies) and no earlier balloon's
line to its speaker (tails never cross), at the largest size that has one. With none at any size, the
same again for a wider text block (WIDE). Otherwise the cheapest position that fits is taken and flagged
`collision`; with none, the balloon is kept at MIN_PX size, capped to the panel, at the cheapest
place, and flagged `overflow`: it is never shrunk below the minimum. Ties go to the upper row, then
the right. A balloon the user placed (position_locked) keeps its box; it is scored, and the others
avoid it, as lettering draws it there (grown when its text needs more room), and it is flagged
`collision` when it covers a face or a balloon, inverts the order or breaks the frame rules above.

Speakers. A line's tail points at its speaker's anchor (models.SpeakerAnchor), a point of the art.
One is proposed (`single_face`, unconfirmed) only while the panel shows exactly one face (its centre
inside the frame: one the crop cuts off is nobody's), the panel
names at most one person and one speaker of its cast speaks; a confirmed anchor is the user's. A
speaker with no anchor, a line naming no speaker, or a speaker outside the panel's cast gets no
tail and `unknown_speaker`: the largest face is never taken for anyone. In a close-up
(UNSEEN_SHOTS) a speaker of the cast with no anchor is an off-panel voice: no tail, no flag. The
tail leaves the balloon
toward the anchor, stops TAIL_GAP short of a face the anchor is on and short of any other balloon,
and reaches at most TAIL_REACH of the balloon's shorter side. Narration has none; a thought's tail
is drawn as dots (lettering.shape).

Sounds. A sound is a lettered object on the same field, scored by the same energy with
SFX_WEIGHTS: faces, balloons and other sounds avoided, bodies allowed (avoided by a sound nobody
makes, AMBIENT_WEIGHTS), no reading term, and the
attraction drawn to its anchor: the body box (the smallest holding the point) of the cast member
it names, at their speaker anchor (the only body, when the panel draws only them and has no
anchor), or the centre of the panel's art for the action (models.Sfx.anchor None). Its font px is
lettering.sfx_px (its size class on the panel's ladder), stepped down by SFX_SHRINK while its
turned, outlined box fits nowhere in the frame (flagged `overflow` when it fits nowhere at
lettering.SFX_PX's floor); its turn is the script's hint, else the bearing from the anchor to its
centre, folded to read left to right and clamped to ±MAX_TURN.
Positions are a GRID × GRID lattice of centres over the panel's bounding box, each scored at its
own turn's bounds, wholly inside the frame (0.97 of it) and the page. Sounds go after the
balloons, panel by panel in reading order, each in the panel whose frame holds its centre (else
the nearest frame: a sound left in a gutter is moved into it): clean
positions (no face, balloon or sound covered) first, else the cheapest that fits, flagged
`collision`; ties are broken by a generator seeded with the panel's and the sound's ids, so a
placement is the same every time and two sounds of a page are not stamped alike. A sound the user
placed (position_locked), or on a page with no panel, keeps its box, and the others avoid it.
"""

import hashlib
import logging
import math
from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image, ImageChops, ImageFilter

from studio.comic import lettering, render
from studio.comic.lettering import H, W
from studio.comic.models import Box, Bubble, Line, Page, Panel, Sfx, SpeakerAnchor
from studio.comic.poses import head_count

log = logging.getLogger(__name__)

VERSION = 4  # Exact head checks on stored coordinates; earlier placement receipts must be recomputed.
DETECT_VERSION = 3  # of what a detection record holds (2: each face's identifying tags; 3: PixAI's): a change here detects every panel again
FACE_GROW, BODY_GROW = 0.10, 0.05  # of a box's width and height, added on each side
UNCERTAIN = 0.5  # a detection under this confidence is kept and makes its panel uncertain
GRID = 64  # positions per side of the panel
RASTER = 128  # overlap samples per side of the panel
WEIGHTS = {"face": 100, "body": 30, "bubble": 20, "tail": 8, "reading": 2}  # tail: λ of the attraction
SFX_WEIGHTS = {"face": 100, "body": 0, "bubble": 20, "tail": 8, "reading": 0}  # a sound's: bodies allowed
# A sound nobody makes (rain, wind) avoids bodies as a balloon does. Live: "주룩주룩", drawn to the
# centre of a wide shot's art, covered the walking couple from their shirts to their knees.
AMBIENT_WEIGHTS = {**SFX_WEIGHTS, "body": 30}
SIGMA = 0.25  # the attraction's σ, of the panel's diagonal
MAX_TURN = 45  # degrees: the steepest bearing a sound takes
SFX_SHRINK = 0.92  # a sound's px step down while its turned box fits nowhere in its panel
ASPECT = 1.8  # a text block's width to height before its balloon is sized
# The text block's width to height tried when no position at any size has a clean place for the
# ASPECT one. Live (fifth run, page 4): a long thought in a narrow bust frame was 394×328 px at its
# floor and overlapped the head; at 4.0 it was 426×138 under her chin, clean, with a tail.
WIDE = 4.0
GROW, GROW_STEPS = 1.06, 40  # a balloon too small for its text grows by this, at most this often
TAIL_GAP = 12  # px a tail stops short of its speaker's face, or of another balloon
TAIL_REACH = 0.6  # the longest tail past the balloon's edge, of its shorter side
MIN_TAIL = 12  # px: a shorter tail is not drawn
# A balloon with no room for a tail, set against the head of the only person its panel shows, is
# theirs without one (`tailless` "beside" in its explanation). Live (fifth run, page 1): a thought over a
# close-up girl's hair, her head filling the narrow frame, had no position with room at any size.
BESIDE = TAIL_GAP + 2 * MIN_TAIL  # px: the farthest from that head such a balloon may lie
# Shots that need show only one of their people (hybrid.least_people): a speaker of the cast with no
# anchor there is an off-panel voice, with no tail and no question (`tailless` "unseen"). Live (fifth
# run, page 3): a close-up of both players' fists held a thought of hers, and lettering stopped.
UNSEEN_SHOTS = ("close_up",)
OUTSIDE = 0.2  # the most of a balloon's box that may lie outside its frame (manga-craft §6)

Rect = tuple[float, float, float, float]  # x0, y0, x1, y1 in page px


# --- detection ------------------------------------------------------------------------------


def detect(image, faces, bodies) -> dict:
    """What the detectors find in `image`: boxes as fractions of it (x0, y0, x1, y1) with their
    confidence, and why a detector could not run. `faces`: detect.FaceDetector; `bodies`:
    preprocess.Rtmw (its person boxes). Either may be None (a server without it)."""
    w, h = image.size
    out = {"size": [w, h], "faces": [], "bodies": [], "errors": {}}
    for key, det, method, what in (("faces", faces, "detect", "face"), ("bodies", bodies, "persons", "body")):
        if det is None:
            out["errors"][key] = f"this server has no {what} detector"
            continue
        try:
            found = getattr(det, method)(image)
        except Exception as e:  # noqa: BLE001 - files missing, or it failed: the panel is flagged, never called empty
            log.warning("comic.bubbles: the %s detector failed: %s", what, e)
            out["errors"][key] = f"the {what} detector could not run: {e}"
            continue
        out[key] = [
            {"box": [round(min(max(v / s, 0.0), 1.0), 5) for v, s in zip(b, (w, h, w, h))], "score": round(float(c), 4)}
            for b, c in found
        ]  # fmt: skip
    return out


# --- occupancy ------------------------------------------------------------------------------


def art_rect(p: Panel, size) -> tuple[float, float, float, float]:
    """Where an image of `size` is drawn for the panel: x, y, w, h in page px (render.page_svg's)."""
    x, y, w, h = p.bounds
    return render.placement((x * W, y * H, w * W, h * H), tuple(size), p.crop)


def _on_page(box, art) -> Rect:
    ax, ay, aw, ah = art
    return ax + box[0] * aw, ay + box[1] * ah, ax + box[2] * aw, ay + box[3] * ah


def _shown(p: Panel, art, boxes) -> list[bool]:
    """Which boxes (fractions of the art) the panel shows: their centre lies in its frame (the crop cuts the rest off)."""
    frame = np.array([(u * W, v * H) for u, v in p.polygon], np.float32)
    rects = [_on_page(b, art) for b in boxes]
    return [cv2.pointPolygonTest(frame, ((r[0] + r[2]) / 2, (r[1] + r[3]) / 2), False) >= 0 for r in rects]


def shown_faces(p: Panel, rec: dict) -> list[bool]:
    """Which of rec's faces the panel shows (_shown)."""
    return _shown(p, art_rect(p, rec["size"]), [f["box"] for f in rec["faces"]])


def seen(p: Panel, rec: dict) -> list[dict]:
    """The detected faces the panel shows (_shown)."""
    return [f for f, on in zip(rec["faces"], shown_faces(p, rec)) if on]


def _grow(r: Rect, k: float) -> Rect:
    dx, dy = (r[2] - r[0]) * k, (r[3] - r[1]) * k
    return r[0] - dx, r[1] - dy, r[2] + dx, r[3] + dy


@dataclass
class Occupancy:
    """A panel's occupancy on the page (px): faces (with the user's protected rectangles) and bodies,
    where its art is drawn, and why it is uncertain (None: detected, and nothing missing)."""

    faces: list[Rect]
    bodies: list[Rect]
    art: tuple[float, float, float, float] | None
    uncertain: str | None


def occupancy(p: Panel, rec: dict | None) -> Occupancy:
    """The panel's occupancy from `rec`, its detection of the image the page shows (None: none)."""
    size = rec["size"] if rec else p.render_size
    art = art_rect(p, size) if size else None
    protected = [_on_page((r.x, r.y, r.x + r.w, r.y + r.h), art) for r in p.protected] if art else []
    if p.image_id is None:
        return Occupancy(protected, [], art, "the panel has no art yet, so nothing was detected")
    if rec is None:
        return Occupancy(protected, [], art, "not detected on the image the page shows: Place balloons detects it")
    faces = [_grow(_on_page(f["box"], art), FACE_GROW) for f in rec["faces"]]
    # A fragment (a person drawn as hands or feet, hybrid.fragment) is a body: a balloon may cover it,
    # as manga letters over a hands close-up, and it is one of the people shown.
    fragments = rec.get("fragments", [])
    bodies = [_grow(_on_page(b, art), BODY_GROW) for b in (*(b["box"] for b in rec["bodies"]), *fragments)]
    low = sum(d["score"] < UNCERTAIN for d in (*rec["faces"], *rec["bodies"]))
    people = min(head_count(p), 1) if p.shot in UNSEEN_SHOTS else head_count(p)
    kept = sum(_shown(p, art, [(r.x, r.y, r.x + r.w, r.y + r.h) for r in p.protected] + fragments))  # protected areas and fragments it shows
    why = (
        "; ".join(rec["errors"].values()) if rec["errors"]
        else f"{low} detection{'s' if low != 1 else ''} under {UNCERTAIN:.0%} confidence" if low
        else f"{shown} face{'s' if shown != 1 else ''} found for {people} people: protect what was missed"
        if people > (shown := len(seen(p, rec))) + kept else None
    )  # fmt: skip
    return Occupancy(faces + protected, bodies, art, why)


# --- speakers -------------------------------------------------------------------------------


def speakers(p: Panel) -> list[str]:
    """Whoever speaks in the panel's written lines (narration aside), each once, in line order."""
    return list(dict.fromkeys(x.speaker_ref for x in p.lines if x.emotion != "narration" and x.speaker_ref and x.text.strip()))


def propose(p: Panel, rec: dict | None, staged: dict | None = None) -> None:
    """The panel's proposed anchors, made again: unconfirmed proposals go. `staged` (phase 19.5,
    staging.proposals): each speaker's face while the art follows the scene's staging, proposed for
    every one without an anchor (source `staging`). Otherwise one is proposed at the only face while
    the art shows one face, the panel names at most one person and one speaker of its cast speaks
    (any, when the panel names no cast) who has no anchor. Only faces the panel shows count (seen):
    one the crop cuts off is nobody's."""
    p.anchors = [a for a in p.anchors if a.confirmed or a.source == "manual"]
    for ref, point in (staged or {}).items():
        if not any(a.speaker_ref == ref for a in p.anchors):
            p.anchors.append(SpeakerAnchor(speaker_ref=ref, point=point, source="staging", confirmed=False))
    who = speakers(p)
    if rec is None or len(shown := seen(p, rec)) != 1 or head_count(p) > 1 or len(who) != 1:
        return
    if (p.cast() and who[0] not in p.cast()) or any(a.speaker_ref == who[0] for a in p.anchors):
        return
    x0, y0, x1, y1 = shown[0]["box"]
    point = (round((x0 + x1) / 2, 5), round((y0 + y1) / 2, 5))
    p.anchors.append(SpeakerAnchor(speaker_ref=who[0], point=point, source="single_face", confirmed=False))


def anchor_points(p: Panel, occ: Occupancy) -> dict[str, tuple[float, float]]:
    """Each anchored speaker's point on the page (px)."""
    if occ.art is None:
        return {}
    ax, ay, aw, ah = occ.art
    return {a.speaker_ref: (ax + a.point[0] * aw, ay + a.point[1] * ah) for a in p.anchors}


def speaker(line: Line, p: Panel, points: dict) -> tuple[tuple[float, float] | None, str | None]:
    """Where the line's tail points (None: no tail) and why it has none when it should."""
    if line.emotion == "narration":
        return None, None
    if not line.speaker_ref:
        return None, "the line names no speaker"
    if p.cast() and line.speaker_ref not in p.cast():  # before its anchor: one left from when they were in it
        return None, f"{line.speaker_ref} is not in the panel (offscreen): no tail"
    if (at := points.get(line.speaker_ref)) is not None:
        return at, None
    if p.shot in UNSEEN_SHOTS:  # an off-panel voice: no tail
        return None, None
    return None, f"{line.speaker_ref} has no anchor in this panel: place one"


# --- sizing ---------------------------------------------------------------------------------


def size(line: Line, font_id: str, px: int, max_w: float = math.inf, max_h: float = math.inf, aspect: float = ASPECT):
    """The smallest balloon of the line's shape whose interior holds its text at `px` or more:
    (w, h, its interior as x, y, w, h from the box's corner), grown from the text block's size
    (`aspect` its width to height). None when that interior would be wider or taller than max_w,
    max_h (the panel)."""
    text = line.text
    paras = text.split("\n")
    words = [w for para in paras for w in para.split()] or [text]
    longest = max(lettering.width(w, font_id, px) for w in words)
    total = sum(lettering.width(" ".join(para.split()), font_id, px) for para in paras)
    target = max(longest, min(total, math.sqrt(total * px * lettering.LEADING * aspect)))
    rows = lettering.wrap(text, font_id, px, target, force=True)
    k = 1.0 if line.emotion == "narration" else math.sqrt(2)  # an ellipse's inner rectangle is 1/√2 of it
    w = max(lettering.width(t, font_id, px) for t in rows) * k * 1.1 + 16
    h = lettering.block_height(len(rows), px) * k * 1.1 + 16
    for _ in range(GROW_STEPS):
        room = lettering.interior(lettering.shape(line.emotion, (0, 0, w, h), None).body, (0, 0, w, h))
        if room[2] > max_w or room[3] > max_h:
            return None
        got = lettering.fit_text(text, font_id, room, px, px)
        if got is not None and got[0] >= px:
            return w, h, room
        w, h = w * GROW, h * GROW
    return None


# --- the search -----------------------------------------------------------------------------


def _sat(m: np.ndarray) -> np.ndarray:
    return np.pad(m.astype(np.float64).cumsum(0).cumsum(1), ((1, 0), (1, 0)))


def _sum(s: np.ndarray, r0, r1, c0, c1):
    return s[r1, c1] - s[r0, c1] - s[r1, c0] + s[r0, c0]


def _cut(ax, ay, b, c, d) -> np.ndarray:
    """Whether the segments from each (ax, ay) (arrays) to b cross the segment c-d, properly."""

    def side(px, py, qx, qy, rx, ry):
        return np.sign((qx - px) * (ry - py) - (qy - py) * (rx - px))

    return (side(ax, ay, *b, *c) * side(ax, ay, *b, *d) < 0) & (side(*c, *d, ax, ay) * side(*c, *d, *b) < 0)


def before(a, b) -> np.ndarray:
    """Whether box a reads before box b (x0, y0, x1, y1 each, arrays broadcast): in one row (they
    overlap vertically by half the lower one) the right one first, else the upper one."""
    ax0, ay0, ax1, ay1 = a
    bx0, by0, bx1, by1 = b
    row = np.minimum(ay1, by1) - np.maximum(ay0, by0) > 0.5 * np.minimum(ay1 - ay0, by1 - by0)
    return np.where(row, ax0 + ax1 > bx0 + bx1, ay0 + ay1 < by0 + by1)


class Field:
    """A panel's rasters over its bounding box (RASTER a side): its frame, the faces, the bodies
    and what else is taken (other balloons, sounds), as summed-area tables."""

    def __init__(self, p: Panel, occ: Occupancy, taken: list[Rect], sights: list[Rect] = (), outside: float = OUTSIDE):
        x, y, w, h = p.bounds
        self.outside = outside  # the most of a box that may lie outside the frame
        self.sights = sights  # earlier balloons' lines to their speakers: x0, y0 (centre), x1, y1 (anchor)
        self.x0, self.y0, self.w, self.h = x * W, y * H, w * W, h * H
        self.cw, self.ch = self.w / RASTER, self.h / RASTER
        frame = np.zeros((RASTER, RASTER), np.uint8)
        pts = np.array([((u * W - self.x0) / self.cw, (v * H - self.y0) / self.ch) for u, v in p.polygon])
        cv2.fillPoly(frame, [np.round(pts * 16).astype(np.int32)], 1, lineType=cv2.LINE_8, shift=4)
        self.inside = _sat(frame)
        self.face, self.body = _sat(self._mask(occ.faces)), _sat(self._mask(occ.bodies))
        self.taken_mask = self._mask(taken)
        self.taken, self.others, self.faces, self.bodies = _sat(self.taken_mask), taken, occ.faces, occ.bodies

    def _cells(self, x0, y0, x1, y1, grow: bool = False):
        """Raster rows and columns of boxes (px arrays), clipped; `grow` rounds outward."""
        lo, hi = (np.floor, np.ceil) if grow else (np.round, np.round)
        c0 = np.clip(lo((np.asarray(x0) - self.x0) / self.cw), 0, RASTER).astype(int)
        c1 = np.clip(hi((np.asarray(x1) - self.x0) / self.cw), 0, RASTER).astype(int)
        r0 = np.clip(lo((np.asarray(y0) - self.y0) / self.ch), 0, RASTER).astype(int)
        r1 = np.clip(hi((np.asarray(y1) - self.y0) / self.ch), 0, RASTER).astype(int)
        return r0, r1, c0, np.maximum(c1, c0)

    def _mask(self, rects: list[Rect]) -> np.ndarray:
        m = np.zeros((RASTER, RASTER), np.uint8)
        for r in rects:
            r0, r1, c0, c1 = (int(v) for v in self._cells(*r, grow=True))
            m[r0:r1, c0:c1] = 1
        return m

    def positions(self, w: float, h: float, room) -> tuple[np.ndarray, np.ndarray] | None:
        """The boxes' corners (px) whose interiors lie on the GRID lattice inside the bounding box:
        rows top to bottom, each right to left (the tie order). None when the interior is too big."""
        ix, iy, iw, ih = room
        if iw > self.w + 1e-6 or ih > self.h + 1e-6:
            return None
        xs = self.x0 + np.linspace(max(self.w - iw, 0), 0, GRID)
        ys = self.y0 + np.linspace(0, max(self.h - ih, 0), GRID)
        gx, gy = np.meshgrid(xs, ys)
        return gx.ravel() - ix, gy.ravel() - iy

    def measure(self, bx, by, w, h, room, point, earlier: list[Rect], later: list[Rect],
                weights: dict = WEIGHTS, tail_path: bool = True) -> dict:
        """Each box's terms, cost (the energy under `weights`), whether it fits (its interior inside
        the frame, itself inside the page) and whether it is inverted against the panel's other
        balloons. Boxes are arrays; w, h and room may be too. `tail_path`: a balloon's, whose tail
        is drawn to `point` (a sound has only the attraction)."""
        bx, by = np.asarray(bx, float), np.asarray(by, float)
        ix, iy, iw, ih = room
        r0, r1, c0, c1 = self._cells(bx + ix, by + iy, bx + ix + iw, by + iy + ih, grow=True)
        cells = np.maximum((r1 - r0) * (c1 - c0), 1)
        fits = (_sum(self.inside, r0, r1, c0, c1) >= 0.97 * cells) & (bx >= -0.5) & (by >= -0.5) \
            & (bx + w <= W + 0.5) & (by + h <= H + 0.5) \
            & (bx + ix >= self.x0 - 0.5) & (by + iy >= self.y0 - 0.5) \
            & (bx + ix + iw <= self.x0 + self.w + 0.5) & (by + iy + ih <= self.y0 + self.h + 0.5)  # the raster clips at the panel's bounds: past them is outside  # fmt: skip
        r0, r1, c0, c1 = self._cells(bx, by, bx + w, by + h)
        whole = (w / self.cw) * (h / self.ch)
        fits &= _sum(self.inside, r0, r1, c0, c1) >= (1 - self.outside) * whole
        face = _sum(self.face, r0, r1, c0, c1) / whole
        for a,b,c,d in self.faces:
            overlap=np.maximum(0,np.minimum(bx+w,c)-np.maximum(bx,a))*np.maximum(0,np.minimum(by+h,d)-np.maximum(by,b))
            face=np.maximum(face,overlap/(w*h))
        body = _sum(self.body, r0, r1, c0, c1) / whole
        bubble = _sum(self.taken, r0, r1, c0, c1) / whole
        tail = reading = np.zeros_like(bx)
        crosses = np.zeros(bx.shape, bool)
        near = np.zeros(bx.shape, bool)
        cx, cy = bx + w / 2, by + h / 2
        if point is not None:
            dx = np.maximum.reduce([bx - point[0], np.zeros_like(bx), point[0] - bx - w])
            dy = np.maximum.reduce([by - point[1], np.zeros_like(by), point[1] - by - h])
            sigma = SIGMA * math.hypot(self.w, self.h)
            tail = 1 - np.exp(-(dx**2 + dy**2) / (2 * sigma**2))
        if point is not None and tail_path:
            # The line from the balloon to its speaker over someone else's face: the tail reads as theirs.
            t = np.linspace(0.0, 1.0, 32)[None, :]
            sx, sy = cx[:, None] + t * (point[0] - cx[:, None]), cy[:, None] + t * (point[1] - cy[:, None])
            # Phase 19.5: or over someone else's body, where a short tail ends pointing at them.
            for r in (*self.faces, *self.bodies):
                if not (r[0] <= point[0] <= r[2] and r[1] <= point[1] <= r[3]):
                    crosses |= ((sx >= r[0]) & (sx <= r[2]) & (sy >= r[1]) & (sy <= r[3])).any(axis=1)
            for x0, y0, x1, y1 in self.sights:  # or over an earlier balloon's: the tails cross
                crosses |= _cut(cx, cy, point, (x0, y0), (x1, y1))
            # Too near the speaker's face for a tail to show: as bad as the panel's far corner.
            on = [r for r in self.faces if r[0] <= point[0] <= r[2] and r[1] <= point[1] <= r[3]]
            if on:
                r = min(on, key=lambda r: (r[2] - r[0]) * (r[3] - r[1]))
                gx = np.maximum.reduce([bx - r[2], np.zeros_like(bx), r[0] - bx - w])
                gy = np.maximum.reduce([by - r[3], np.zeros_like(by), r[1] - by - h])
                near = np.hypot(gx, gy) < TAIL_GAP + 2 * MIN_TAIL
                tail = np.where(near, 1.0, tail)
            # the tail's path: its samples outside the balloon that land on something taken
            t = np.linspace(0.1, 1.0, 10)[None, :]
            sx, sy = cx[:, None] + t * (point[0] - cx[:, None]), cy[:, None] + t * (point[1] - cy[:, None])
            out = ~((sx >= bx[:, None]) & (sx <= (bx + w)[:, None]) & (sy >= by[:, None]) & (sy <= (by + h)[:, None]))
            col = np.clip(((sx - self.x0) / self.cw).astype(int), 0, RASTER - 1)
            row = np.clip(((sy - self.y0) / self.ch).astype(int), 0, RASTER - 1)
            onto = (sx >= self.x0) & (sx < self.x0 + self.w) & (sy >= self.y0) & (sy < self.y0 + self.h)
            bubble = bubble + (self.taken_mask[row, col].astype(bool) & out & onto).mean(axis=1)
        for x0, y0, x1, y1 in self.sights:  # a box on an earlier tail's way reads as its continuation
            t = np.linspace(0.0, 1.0, 24)[None, :]
            sx, sy = x0 + t * (x1 - x0), y0 + t * (y1 - y0)
            bubble = bubble + ((sx >= bx[:, None]) & (sx <= (bx + w)[:, None]) & (sy >= by[:, None]) & (sy <= (by + h)[:, None])).mean(axis=1)
        reading = (np.maximum(self.x0 + self.w - bx - w, 0) / self.w + np.maximum(by - self.y0, 0) / self.h) / 2
        box = (bx, by, bx + w, by + h)
        inverted = np.zeros(bx.shape, bool)
        for e in earlier:
            inverted |= ~before(e, box)
        for later_box in later:
            inverted |= ~before(box, later_box)
        terms = {"face": face, "body": body, "bubble": bubble, "tail": tail, "reading": reading}
        cost = sum(weights[k] * v for k, v in terms.items())
        return {"fits": fits, **terms, "inverted": inverted, "crosses": crosses, "near": near, "cost": cost}


def _pick(m: dict, pool: np.ndarray, rng: np.random.Generator | None = None) -> int:
    """The cheapest box of `pool`: on a tie the first in lattice order, or `rng`'s pick."""
    cost = np.where(pool, np.round(m["cost"], 9), np.inf)
    best = np.flatnonzero(cost == cost.min())
    return int(best[0] if rng is None else rng.choice(best))


def _explain(m: dict, i: int, **more) -> dict:
    return {k: round(float(m[k][i]), 4) for k in ("cost", "face", "body", "bubble", "tail", "reading")} \
        | {"inverted": bool(m["inverted"][i]), "crosses": bool(m["crosses"][i])} | more  # fmt: skip


def search(f: Field, line: Line, font_id: str, point, earlier: list[Rect], later: list[Rect], px_range: tuple[int, int]):
    """Where the line's balloon goes: (box x, y, w, h px, font px, explanation, flag or None).
    `px_range`: the panel's (lettering.text_px), tried from the top in steps of 2 px."""
    lo, hi = px_range
    tried = []
    for aspect in (ASPECT, WIDE):  # the wide shape only when the usual one is clean nowhere
        shaped = []
        for px in dict.fromkeys([*range(hi, lo - 1, -2), lo]):
            sized = size(line, font_id, px, f.w, f.h, aspect)
            if sized is None:
                continue
            w, h, room = sized
            w,h=(min(math.ceil(side/page_side*10000)/10000,1)*page_side for side,page_side in ((w,W),(h,H)))
            room=lettering.interior(lettering.shape(line.emotion,(0,0,w,h),None).body,(0,0,w,h))
            if (at := f.positions(w, h, room)) is None:
                continue
            at=tuple(np.clip(np.round(values/page_side,4),0,1-side/page_side)*page_side
                     for values,page_side,side in zip(at,(W,H),(w,h)))
            m = f.measure(*at, w, h, room, point, earlier, later)
            clean = m["fits"] & (m["face"] == 0) & (m["bubble"] == 0) & ~m["inverted"]
            shaped.append((px, w, h, at, m, clean))
        tried += shaped
        # Clean with room for a tail and the way to the speaker clear of other faces, at the largest size
        # that has one; then with room for a tail; then clean. Live: a thought balloon beside a far shot's
        # small head cost no more than the panel's far corner, was taken, and had no tail to draw.
        for pool in (lambda m, clean: clean & ~m["near"] & ~m["crosses"], lambda m, clean: clean & ~m["near"],
                     lambda m, clean: clean & ~m["crosses"], lambda m, clean: clean):
            for px, w, h, at, m, clean in shaped:
                if (ok := pool(m, clean)).any():
                    i = _pick(m, ok)
                    return (at[0][i], at[1][i], w, h), px, _explain(m, i, px=px, fits=int(m["fits"].sum()), clean=int(clean.sum())), None
    for px, w, h, at, m, _ in tried:  # nothing clean at any size: the largest that fits, flagged
        if m["fits"].any():
            i = _pick(m, m["fits"])
            return (at[0][i], at[1][i], w, h), px, _explain(m, i, px=px, fits=int(m["fits"].sum()), clean=0), "collision"
    # Too big for the panel even at its lowest size: kept visible at that size, capped to the panel.
    w, h, _ = size(line, font_id, lo)
    w, h = min(w, f.w), min(h, f.h)
    room = lettering.interior(lettering.shape(line.emotion, (0, 0, w, h), None).body, (0, 0, w, h))
    at = f.positions(w, h, (0, 0, w, h))
    m = f.measure(*at, w, h, room, point, earlier, later)
    i = _pick(m, np.ones_like(m["fits"]))
    return (at[0][i], at[1][i], w, h), lo, _explain(m, i, px=lo, fits=0, clean=0), "overflow"


def _enter(cx, cy, ux, uy, r: Rect) -> float | None:
    """How far along the ray from (cx, cy) along (ux, uy) it enters r (0 when it starts inside)."""
    lo, hi = 0.0, math.inf
    for c, u, a, b in ((cx, ux, r[0], r[2]), (cy, uy, r[1], r[3])):
        if abs(u) < 1e-12:
            if not a <= c <= b:
                return None
            continue
        t0, t1 = sorted(((a - c) / u, (b - c) / u))
        lo, hi = max(lo, t0), min(hi, t1)
    return lo if lo <= hi else None


def tail(box: Rect, point, kind: str, faces: list[Rect], others: list[Rect], rotation: float = 0.0) -> tuple[float, float] | None:
    """The tail's tip for a balloon in `box` (unturned), turned by `rotation` degrees about its
    centre, whose speaker is at `point` (px), or None: narration, no speaker, or a speaker at or
    under the balloon."""
    if kind == "narration" or point is None:
        return None
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    rx, ry = (box[2] - box[0]) / 2, (box[3] - box[1]) / 2
    dist = math.hypot(point[0] - cx, point[1] - cy)
    if dist < 1e-6:
        return None
    ux, uy = (point[0] - cx) / dist, (point[1] - cy) / dist
    a = math.radians(-rotation)  # the way to the speaker in the balloon's own frame
    lx, ly = ux * math.cos(a) - uy * math.sin(a), ux * math.sin(a) + uy * math.cos(a)
    edge = 1 / math.hypot(lx / rx, ly / ry)  # centre to the ellipse's edge toward the speaker
    reach = min(dist, edge + TAIL_REACH * 2 * min(rx, ry))
    face = math.inf
    for fr in faces:  # a face the anchor is on: the tail stops short of it
        if fr[0] <= point[0] <= fr[2] and fr[1] <= point[1] <= fr[3] and (t := _enter(cx, cy, ux, uy, fr)) is not None:
            face = min(face, t)
    reach = min(reach, face - TAIL_GAP)
    other = next((s for s in np.arange(edge, max(reach, edge + MIN_TAIL) + 4, 4.0)
                  if any(o[0] <= cx + ux * s <= o[2] and o[1] <= cy + uy * s <= o[3] for o in others)), math.inf)  # fmt: skip
    reach = min(reach, other - TAIL_GAP)
    if reach < edge + MIN_TAIL:
        # A balloon right against its speaker still points at them: the shortest tail, while it
        # reaches neither the face nor another balloon.
        if min(face, other) <= edge + MIN_TAIL:
            return None
        reach = edge + MIN_TAIL
    return min(max(cx + ux * reach, 0.0), float(W)), min(max(cy + uy * reach, 0.0), float(H))


def beside(p: Panel, rec: dict | None, box: Rect, point, faces: list[Rect]) -> bool:
    """Whether a balloon at `box` whose speaker is at `point` is theirs with no tail: the panel shows
    one person (one face, at most one body, no fragment) and the balloon lies within BESIDE of the
    head `point` is on."""
    if point is None or rec is None or len(seen(p, rec)) != 1 or len(rec["bodies"]) > 1 or rec.get("fragments"):
        return False
    on = [r for r in faces if r[0] <= point[0] <= r[2] and r[1] <= point[1] <= r[3]]
    return any(math.hypot(max(r[0] - box[2], 0, box[0] - r[2]), max(r[1] - box[3], 0, box[1] - r[3])) <= BESIDE for r in on)


# --- a page ---------------------------------------------------------------------------------


def _turned(box, degrees: float, pad: float = 0.0) -> Rect:
    """The bounds of `box` (x, y, w, h px, grown by `pad` a side) turned by `degrees` about its
    centre, as lettering turns balloons and sounds.
    ponytail: the bounds over-reserve a tilted box's corners; its outline if that ever matters."""
    x, y, w, h = box
    c, s = abs(math.cos(math.radians(degrees))), abs(math.sin(math.radians(degrees)))
    rw, rh = (w + 2 * pad) * c + (h + 2 * pad) * s, (w + 2 * pad) * s + (h + 2 * pad) * c
    cx, cy = x + w / 2, y + h / 2
    return cx - rw / 2, cy - rh / 2, cx + rw / 2, cy + rh / 2


def _rect(b: Box) -> Rect:
    return b.x * W, b.y * H, (b.x + b.w) * W, (b.y + b.h) * H


def _box(x: float, y: float, w: float, h: float) -> Box:
    """px as a page box at 4 decimals, kept inside the page."""
    fw, fh = min(round(w / W, 4), 1.0), min(round(h / H, 4), 1.0)
    return Box(x=min(max(round(x / W, 4), 0.0), 1 - fw), y=min(max(round(y / H, 4), 0.0), 1 - fh), w=fw, h=fh)


def _point(pt) -> tuple[float, float] | None:
    return None if pt is None else (min(max(round(pt[0] / W, 4), 0.0), 1.0), min(max(round(pt[1] / H, 4), 0.0), 1.0))


# --- sounds ---------------------------------------------------------------------------------


def home(page: Page, s: Sfx) -> Panel | None:
    """The panel a sound sits in: the first in reading order whose frame holds its centre, else the
    nearest frame (None: the page has none). Live (fifth run, page 10): a sound set at accept time
    in the requested layout's blank band stayed in the gutter between the frames as drawn."""
    best, gap = None, -math.inf
    for p in page.in_order():
        frame = np.array([(u * W, v * H) for u, v in p.polygon], np.float32)
        if (d := cv2.pointPolygonTest(frame, (s.x * W, s.y * H), True)) >= 0:
            return p
        if d > gap:
            best, gap = p, d
    return best


def _centre(r) -> tuple[float, float]:
    return (r[0] + r[2]) / 2, (r[1] + r[3]) / 2


def sound_anchor(p: Panel, s: Sfx, occ: Occupancy, points: dict) -> tuple[float, float]:
    """What a sound is drawn toward (px): its maker's body box centre, or the panel's art centre."""
    if s.anchor is not None and s.anchor in p.cast():
        if (at := points.get(s.anchor)) is not None:
            on = [r for r in occ.bodies if r[0] <= at[0] <= r[2] and r[1] <= at[1] <= r[3]]
            return _centre(min(on, key=lambda r: (r[2] - r[0]) * (r[3] - r[1]))) if on else at
        if len(occ.bodies) == 1 and len(p.cast()) == 1:
            return _centre(occ.bodies[0])
    if occ.art is not None:
        ax, ay, aw, ah = occ.art
        return ax + aw / 2, ay + ah / 2
    x, y, w, h = p.bounds
    return (x + w / 2) * W, (y + h / 2) * H


def bearing(anchor, cx, cy) -> np.ndarray:
    """The turn (degrees, clockwise) along the way from `anchor` to each centre, folded to read
    left to right and clamped to ±MAX_TURN."""
    a = np.degrees(np.arctan2(np.asarray(cy, float) - anchor[1], np.asarray(cx, float) - anchor[0]))
    return np.clip((a + 90) % 180 - 90, -MAX_TURN, MAX_TURN)


def _rng(*ids) -> np.random.Generator:
    return np.random.default_rng(int.from_bytes(hashlib.sha256(":".join(map(str, ids)).encode()).digest()[:8], "little"))


def sound_footprint(s: Sfx) -> Rect:
    """A sound as drawn: turned, with its outline."""
    return _turned(lettering.sfx(s).box, s.rotation, s.stroke_px / 2)


def place_sound(p: Panel, s: Sfx, f: Field, anchor) -> tuple[Sfx, dict]:
    """The sound placed in its panel (module docstring, Sounds) and its record. Its size is the
    ladder's (lettering.sfx_px), stepped down while its turned, outlined box fits nowhere in the
    panel; at the smallest size that still fits nowhere it is flagged `overflow`."""
    gx, gy = np.meshgrid(f.x0 + np.linspace(0, f.w, GRID), f.y0 + np.linspace(0, f.h, GRID))
    cx, cy = gx.ravel(), gy.ravel()
    weights = SFX_WEIGHTS if s.anchor is not None else AMBIENT_WEIGHTS
    turn = np.full(cx.shape, float(s.rotation_hint)) if s.rotation_hint is not None else bearing(anchor, cx, cy)
    c, sn = np.abs(np.cos(np.radians(turn))), np.abs(np.sin(np.radians(turn)))
    top = lettering.sfx_px(p, s.size, s.text, s.font_id)
    for px in dict.fromkeys(max(lettering.SFX_PX[0], round(top * SFX_SHRINK**k)) for k in range(64)):
        stroke = round(min(s.stroke_px / s.font_px * px, 60.0), 2)  # a restyled outline keeps its ratio
        _, _, w, h = lettering.sfx(s.model_copy(update={"font_px": px, "x": 0.0, "y": 0.0})).box
        rw, rh = (w + stroke) * c + (h + stroke) * sn, (w + stroke) * sn + (h + stroke) * c
        m = f.measure(cx - rw / 2, cy - rh / 2, rw, rh, (0, 0, rw, rh), anchor, [], [], weights, tail_path=False)
        if m["fits"].any():
            break
    clean = m["fits"] & (m["face"] == 0) & (m["bubble"] == 0)
    pool, flag = (clean, None) if clean.any() else (m["fits"], "collision") if m["fits"].any() else (np.ones_like(clean), "overflow")
    i = _pick(m, pool, _rng(p.id, s.id))
    placed = s.model_copy(update={"x": round(min(max(cx[i] / W, 0.0), 1.0), 4), "y": round(min(max(cy[i] / H, 0.0), 1.0), 4),
                                  "rotation": round(float(turn[i]), 1), "font_px": px, "stroke_px": stroke})  # fmt: skip
    explain = _explain(m, i, px=px, fits=int(m["fits"].sum()), clean=int(clean.sum()), weights=weights)
    return placed, {"cost": explain["cost"], "attention": [flag] if flag else [], "explain": explain, "px": px,
                    "anchor": [round(anchor[0]), round(anchor[1])], "locked": False, "tail": None}  # fmt: skip


def _sounds(page: Page, occ: dict, points: dict, taken: dict[str, Rect], out: dict, outside: float = OUTSIDE) -> None:
    """Every written sound of `page` that is not locked and sits in a panel placed, in reading
    order of their panels; `taken` (balloons, the sounds that stay) grows by each."""
    homes = {s.id: home(page, s) for s in page.sfx}
    at = {s.id: k for k, s in enumerate(page.sfx)}
    for p in page.in_order():
        for s in [s for s in page.sfx if s.text.strip() and not s.position_locked and homes[s.id] is p]:
            f = Field(p, occ[p.id], [r for k, r in taken.items() if k != str(s.id)], outside=outside)
            placed, out[str(s.id)] = place_sound(p, s, f, sound_anchor(p, s, occ[p.id], points[p.id]))
            page.sfx[at[s.id]] = placed
            taken[str(s.id)] = sound_footprint(placed)


def _fixed_sounds(page: Page) -> dict[str, Rect]:
    """The sounds placement keeps where they are (written, and locked or in no panel), as drawn."""
    return {str(s.id): sound_footprint(s) for s in page.sfx
            if s.text.strip() and (s.position_locked or home(page, s) is None)}  # fmt: skip


def place_sounds(page: Page, recs: dict[str, dict | None]) -> Page:
    """`page` with its sounds placed around its balloons as they are (no balloon moves): what
    accepting a panel script does (service.panels_plan). `recs` as place's."""
    page = page.model_copy(deep=True)
    occ = {p.id: occupancy(p, recs.get(str(p.id))) for p in page.panels}
    points = {p.id: anchor_points(p, occ[p.id]) for p in page.panels}
    owner = page.owners()
    taken = _fixed_sounds(page) | {str(b.id): _turned(lettering.bubble(b, owner[b.line_id][1], owner[b.line_id][0]).box, b.rotation)
                                   for b in page.bubbles if b.line_id in owner and owner[b.line_id][1].text.strip()}  # fmt: skip
    _sounds(page, occ, points, taken, {})
    return page


def place(page: Page, recs: dict[str, dict | None], prior: dict[str, dict],
          staged: dict[str, dict] | None = None, outside: float = OUTSIDE) -> tuple[Page, dict[str, dict]]:
    """The page with its balloons and sounds placed: every written line's balloon that is not locked moved,
    set upright and its tail redrawn, a locked one kept (its tail redrawn when its speaker's anchor moved since
    `prior`, the last placement's records, or its tip is still where that placement drew it: a
    dragged balloon points at its speaker again, a tip the user moved stays). `recs`: panel id ->
    its detection of the image the page shows, or None. Returns the page and each written line's
    balloon's record: {cost, attention, explain, px, anchor, locked, tail}, and each placed sound's
    (its anchor the point it is drawn to). `staged`: panel id -> its staging proposals (propose).
    `outside`: the most of a box that may lie outside its frame (MOSS 4's page layout keeps them in)."""
    page = page.model_copy(deep=True)
    for b in page.bubbles:
        if b.mode == "generated" and b.generated and b.generated.detection != "fallback_vector":
            b.position_locked = True  # re-letter existing artwork; never move its ROI by placement
    drawn = {b.line_id: b for b in page.bubbles}
    occ, points = {}, {}
    for p in page.panels:
        propose(p, recs.get(str(p.id)), (staged or {}).get(str(p.id)))
        occ[p.id] = occupancy(p, recs.get(str(p.id)))
        points[p.id] = anchor_points(p, occ[p.id])
    taken: dict[str, Rect] = _fixed_sounds(page)  # the sounds that stay, locked balloons and those placed so far
    owner = {x.id: (x, p) for p in page.panels for x in p.lines}

    def footprint(b: Bubble) -> Rect:  # a locked balloon as lettering draws it: grown when its text needs it, and turned
        return _turned(lettering.bubble(b, *owner[b.line_id]).box, b.rotation)

    for b in page.bubbles:  # only a balloon lettering draws (its line written) takes room
        if b.position_locked and b.line_id in owner and owner[b.line_id][0].text.strip():
            taken[str(b.id)] = footprint(b)
    out, sights = {}, []
    for p in page.in_order():
        written = [x for x in p.lines if x.id in drawn and x.text.strip()]
        placed: list[Rect] = []
        for k, line in enumerate(written):
            b: Bubble = drawn[line.id]
            later = [taken[str(drawn[x.id].id)] for x in written[k + 1 :] if drawn[x.id].position_locked]
            point, why = speaker(line, p, points[p.id])
            others = [r for bid, r in taken.items() if bid != str(b.id)]
            f = Field(p, occ[p.id], others, sights, outside)
            font_id = b.style_overrides.font_id or lettering.EMOTION_FONT[line.emotion]
            anchor = point and [round(point[0]), round(point[1])]
            if b.position_locked:
                x0, y0, x1, y1 = box = footprint(b)
                room = lettering.interior(lettering.shape(line.emotion, (0, 0, x1 - x0, y1 - y0), None).body, (0, 0, x1 - x0, y1 - y0))
                m = f.measure([x0], [y0], x1 - x0, y1 - y0, room, point, placed, later)
                lay = lettering.bubble(b, line, p)
                flag = "overflow" if lay.overflow else "collision" \
                    if m["face"][0] > 0 or m["bubble"][0] > 0 or m["inverted"][0] or not m["fits"][0] else None  # fmt: skip
                explain, px = _explain(m, 0, px=lay.font_px, fits=int(m["fits"][0]), clean=int(flag is None)), lay.font_px
                # `auto`: the tip placement drew last, carried while the user's own tip stays
                was = prior.get(str(b.id))
                auto = was and was.get("tail")
                if was is not None and (was.get("anchor") != anchor or auto == (b.tail and list(b.tail))):
                    x, y, w, h = lay.box  # the balloon itself, not its turned bounds
                    b.tail = _point(tail((x, y, x + w, y + h), point, line.emotion, occ[p.id].faces, others, b.rotation))
                    auto = b.tail and list(b.tail)
            else:
                (x, y, w, h), px, explain, flag = search(f, line, font_id, point, placed, later, lettering.text_px(p, font_id))
                b.box, b.rotation = _box(x, y, w, h), 0.0  # placed upright: a turn left by Reset placement goes with the box
                b.tail = _point(tail(box := _rect(b.box), point, line.emotion, occ[p.id].faces, others))
                auto = b.tail and list(b.tail)
            attention = [a for a, on in (("unknown_speaker", why is not None), ("collision", flag == "collision"),
                                         ("overflow", flag == "overflow"), ("uncertain_detection", occ[p.id].uncertain is not None)) if on]  # fmt: skip
            explain |= {"speaker": why, "detection": occ[p.id].uncertain, "weights": WEIGHTS,
                        "tailless": None if b.tail is not None or line.emotion == "narration" or not line.speaker_ref
                        else "unseen" if point is None and why is None
                        else "beside" if beside(p, recs.get(str(p.id)), box, point, occ[p.id].faces) else None}
            out[str(b.id)] = {"cost": explain["cost"], "attention": attention, "explain": explain, "px": px, "anchor": anchor,
                              "locked": b.position_locked, "tail": auto}  # fmt: skip
            taken[str(b.id)] = box
            placed.append(box)
            if b.tail is not None and point is not None:
                sights.append(((box[0] + box[2]) / 2, (box[1] + box[3]) / 2, *point))
    _sounds(page, occ, points, taken, out, outside)
    return page, out


def inputs(page: Page, shown: dict[str, int | None], recs: dict[str, dict | None], stagings: dict[str, dict] | None = None) -> dict:
    """What a page's placement depends on (service hashes it): each panel's frame, crop, the image
    it shows and its detection, its lines, cast, people, anchors and protected rectangles, (phase
    19.5) its staging check (`stagings`: status, staging and order; none without art); each
    balloon's line, font, rotation, lock, box and tail (an unlocked one's are the result: hashed
    after placing, a page whose balloons were moved back, say by an undo, no longer reads current);
    the sounds."""
    return {
        "v": VERSION,
        "detect": DETECT_VERSION,
        "panels": [
            {"id": str(p.id), "polygon": [list(v) for v in p.polygon], "crop": p.crop.model_dump(mode="json"),
             "image": shown.get(str(p.id)), "detected": recs.get(str(p.id)) and {k: v for k, v in recs[str(p.id)].items() if k != "run_id"},
             "size": list(p.render_size) if p.render_size else None, "lines": [x.model_dump(mode="json") for x in p.lines],
             "cast": p.cast(), "people": head_count(p), "anchors": [a.model_dump(mode="json") for a in p.anchors],
             "protected": [r.model_dump(mode="json") for r in p.protected],
             **({"staging": stagings[str(p.id)]} if stagings and str(p.id) in stagings else {})}
            for p in page.in_order()
        ],
        "bubbles": [
            {"id": str(b.id), "line": str(b.line_id), "font": b.style_overrides.font_id, "rotation": b.rotation,
             "locked": b.position_locked, "box": b.box.model_dump(), "tail": b.tail}
            for b in page.bubbles
        ],
        "sfx": [s.model_dump(mode="json") for s in page.sfx],
    }  # fmt: skip


# --- optional generated artwork (phase 20) ---------------------------------------------------

BALLOON_SHAPES = {"normal": "oval speech balloon", "shout": "jagged burst speech balloon",
                  "thought": "cloud thought balloon", "whisper": "delicate speech balloon",
                  "narration": "rectangular narration box"}
BALLOON_NEGATIVE = "text, letters, words, dialogue, typography, glyphs, symbols, watermark, signature"


def balloon_prompt(emotion: str, mono: bool) -> str:
    return ("manga, one large empty white " + BALLOON_SHAPES[emotion]
            + ", centered in the masked area, filling the masked area, black outline, blank interior, no text"
            + (", monochrome, greyscale, screentone" if mono else ""))


def balloon_geometry(b: Bubble, p: Panel, size: tuple[int, int], detected: dict | None) -> dict:
    """Page coordinates mapped through the existing art crop, masks confined to the panel frame."""
    ax, ay, aw, ah = art_rect(p, size)
    sx, sy = size[0] / aw, size[1] / ah
    corners = [(b.box.x * W, b.box.y * H), ((b.box.x + b.box.w) * W, (b.box.y + b.box.h) * H)]
    if b.rotation:
        cx, cy = b.box.x * W + b.box.w * W / 2, b.box.y * H + b.box.h * H / 2
        corners = [lettering._rotate(v, (cx, cy), b.rotation) for v in
                   [(corners[0][0], corners[0][1]), (corners[1][0], corners[0][1]),
                    (corners[1][0], corners[1][1]), (corners[0][0], corners[1][1])]]
    xs, ys = [(x - ax) * sx for x, _ in corners], [(y - ay) * sy for _, y in corners]
    roi = (max(0, math.floor(min(xs))), max(0, math.floor(min(ys))),
           min(size[0], math.ceil(max(xs))), min(size[1], math.ceil(max(ys))))
    if roi[2] <= roi[0] or roi[3] <= roi[1]:
        raise ValueError("the balloon box lies outside the panel art")
    guards = [(r.x * size[0], r.y * size[1], (r.x + r.w) * size[0], (r.y + r.h) * size[1]) for r in p.protected]
    for kind in ("faces", "bodies"):
        for d in (detected or {}).get(kind, []):
            x0, y0, x1, y1 = d["box"]
            guards.append((x0 * size[0], y0 * size[1], x1 * size[0], y1 * size[1]))
    return {"roi": roi, "protected": guards,
            "frame": [((x * W - ax) * sx, (y * H - ay) * sy) for x, y in p.polygon],
            "mapping": (ax, ay, aw / size[0], ah / size[1])}


def balloon_crop(size: tuple[int, int], roi) -> tuple[tuple[int, int, int, int], tuple[int, int]]:
    x0, y0, x1, y1 = roi
    mx, my = (x1 - x0) * .25, (y1 - y0) * .25
    rect = (max(0, math.floor(x0 - mx)), max(0, math.floor(y0 - my)),
            min(size[0], math.ceil(x1 + mx)), min(size[1], math.ceil(y1 + my)))
    w, h = rect[2] - rect[0], rect[3] - rect[1]
    k = min(1, math.sqrt(1_000_000 / (w * h)), 2048 / max(w, h))
    rw, rh = [max(256, min(2048, int(s * k) // 16 * 16)) for s in (w, h)]
    while rw * rh > 1_000_000:
        if rw >= rh:
            rw -= 16
        else:
            rh -= 16
    return rect, (rw, rh)


def balloon_mask(size, roi, protected, frame) -> Image.Image:
    a = np.zeros((size[1], size[0]), np.uint8)
    x0, y0, x1, y1 = roi
    a[y0:y1, x0:x1] = 255
    inside = np.zeros_like(a)
    cv2.fillPoly(inside, [np.round(frame).astype(np.int32)], 255)
    a &= inside
    for gx0, gy0, gx1, gy1 in protected:
        a[max(0, math.floor(gy0)):min(size[1], math.ceil(gy1)),
          max(0, math.floor(gx0)):min(size[0], math.ceil(gx1))] = 0
    mask = Image.fromarray(a)
    return ImageChops.multiply(mask.filter(ImageFilter.GaussianBlur(6)), mask)


def detect_interior(image: Image.Image, roi, protected=(), mask: Image.Image | None = None) -> tuple[list[tuple[float, float]], float, str | None]:
    """Only closed light, low-saturation regions in this ROI are candidates, never semantic proof."""
    x0, y0, x1, y1 = roi
    rgb = np.asarray(image.convert("RGB"))[y0:y1, x0:x1]
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    light = ((hsv[:, :, 1] < 45) & (hsv[:, :, 2] >= 205)).astype(np.uint8)
    # A light region alone is insufficient: even a coloured background can hide an open outline.
    traversable = np.pad((hsv[:, :, 2] >= 150).astype(np.uint8), 1, constant_values=1)
    cv2.floodFill(traversable, None, (0, 0), 2)
    enclosed = traversable[1:-1, 1:-1] != 2
    n, labels, stats, _ = cv2.connectedComponentsWithStats(light, 8)
    target = (x1 - x0) * (y1 - y0)
    for i in sorted(range(1, n), key=lambda i: -stats[i, cv2.CC_STAT_AREA]):
        x, y, w, h, area = stats[i]
        if x == 0 or y == 0 or x + w >= light.shape[1] or y + h >= light.shape[0] or area < .3 * target:
            continue
        region = (labels == i).astype(np.uint8)
        if not enclosed[region.astype(bool)].all():
            continue
        contours, _ = cv2.findContours(region, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        contour = max(contours, key=cv2.contourArea)
        filled = np.zeros_like(region)
        cv2.drawContours(filled, [contour], -1, 1, cv2.FILLED)
        if mask is not None and not (np.asarray(mask)[y0:y1, x0:x1] > 0)[filled.astype(bool)].all():
            continue
        if any(filled[max(0, math.floor(gy0 - y0)):min(region.shape[0], math.ceil(gy1 - y0)),
                      max(0, math.floor(gx0 - x0)):min(region.shape[1], math.ceil(gx1 - x0))].any()
               for gx0, gy0, gx1, gy1 in protected):
            continue
        contour = cv2.approxPolyDP(contour, .002 * cv2.arcLength(contour, True), True)
        pts = [(float(px + x0), float(py + y0)) for px, py in contour[:, 0]]
        return pts, min(1.0, float(area / target)), None
    return [], 0, "no closed light interior covering 30% of the ROI without touching its edge or protected regions"


def generated_room(polygon) -> tuple[float, float, float, float]:
    pts = [(x * W, y * H) for x, y in polygon]
    xs, ys = zip(*pts)
    return lettering.interior(pts, (min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)))
