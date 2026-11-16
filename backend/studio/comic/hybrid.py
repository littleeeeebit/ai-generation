"""Image-derived geometry and safety checks for the shared MOSS/Anima comic recipe."""

import itertools
import math

import cv2
import numpy as np
from PIL import Image, ImageChops, ImageFilter

from studio.comic import identity, layouts, staging, prompts
from studio.engine.preprocess import RTMW_THRESHOLD
from studio.engine.tags import render as tag_text

VERSION = 5  # Scoped wardrobe prompts must not reuse corrections made with sheet clothes.
CANVAS = (1024, 1440)
# SDXL's standard sizes (about 1 MP, multiples of 64), wide and tall. A frame redraw or a person's
# correction is drawn at the one nearest its shape and cut to its shape, never stretched (the
# person's rule, 2026-11-05). Live, frame redraws drawn at the frame's own shape were stretched by
# up to 33% and drawn at 0.26 MP; person corrections ran up to 6.7:1.
BUCKETS = tuple(sorted({s for w, h in ((1024, 1024), (1152, 896), (1216, 832), (1344, 768), (1536, 640))
                        for s in ((w, h), (h, w))}))
CORRECTION = {"strength": .55, "steps": 30, "cfg": 4.5, "cfg_end": 1, "engine": 2,
              "batch": 1, "grow": 0, "feather": 8}
NEGATIVE = "worst quality, low quality, blurry, bad anatomy, extra people, multiple views, chibi, text, speech bubble, comic, border"


class Review(ValueError):
    """The saved work needs an explicit correction before this recipe can continue."""


def _bands(values):
    edges = np.flatnonzero(np.diff(np.r_[False, values, False]))
    return [(int(a), int(b)) for a, b in edges.reshape(-1, 2)]


def _gutters(white, ink, gap, requested=()):
    """Allow small art intrusions, but require frame ink beside an interior gutter."""
    found = []
    reach = max(6, gap * 3)
    for a, b in _bands(white > .88):
        if b - a < gap:
            continue
        # A requested outer border followed by white sky and a horizon is still one scene.
        if any((0 <= a-lo <= SOFT_ROWS + BORDER_WIDTH*(hi-lo) and b < hi
                and np.any(ink[max(0, math.floor(lo)-SOFT_ROWS):a] > .65))
               or (0 <= hi-b <= SOFT_ROWS + BORDER_WIDTH*(hi-lo) and a > lo
                   and np.any(ink[b:min(len(ink), math.ceil(hi)+SOFT_ROWS)] > .65))
               for lo, hi in requested):
            continue
        before = a == 0 or np.any(ink[max(0, a-reach):a] > .65)
        after = b == len(white) or np.any(ink[b:min(len(ink), b+reach)] > .65)
        if before and after:
            found.append((a, b))
    return found


# A frame whose people fail is redrawn from its scaffold this many times before the page stops
# for review. Live, a hard frame failed its drawing and two redraws, each rightly (a back view's
# wrong pose, four people for two, the two's colours swapped); the person chose four redraws.
FRAME_REDRAWS = 4
# How much of the schedule a frame redraw runs from a saved drawing whose people passed: its big
# shapes stay and its figures are drawn again. A redraw with no such drawing starts from noise
# (strength 1); its scaffold is a flat grey a reference-free redraw kept (live: 4 of 4).
REDRAW_STRENGTH = 0.9

# A page composition whose frames cannot be read (MOSS merged a requested strip into the panel
# below it: three frames for four) is drawn again with the next seed this many times. A page costs
# about four minutes, a frame redraw well under one, hence fewer than FRAME_REDRAWS.
PAGE_REDRAWS = 2

MIN_FRAME = layouts.DRAWN  # a frame's least width and height as shares of the page's
INK = 90  # a pixel whose brightest channel is under this is ink: borders and line art


def frames(image: Image.Image, count: int, requested=None) -> list[tuple[int, int, int, int]]:
    """Find white-gutter tiers, then their panels in RTL order, at the image's own size.
    `requested`: the polygons (page px) the composition was drawn from; with them, frames short
    of the count are split on shared borders (see _shared_borders)."""
    if not 1 <= count <= 8:
        raise Review("a comic page needs between one and eight panels")
    w, h = image.size
    pixels = np.asarray(image.convert("RGB"))
    white = pixels.min(axis=2) >= 244
    ink = pixels.max(axis=2) < INK
    gap = max(2, round(min(w, h) * .003))
    wanted = [(min(x for x, _ in p), min(y for _, y in p),
               max(x for x, _ in p), max(y for _, y in p)) for p in requested] if requested else []
    rows = _gutters(white.mean(axis=1), ink.mean(axis=1), gap, [(b,d) for a,b,c,d in wanted])
    tiers, start = [], 0
    for a, b in [*rows, (h, h)]:
        if a - start >= h * MIN_FRAME[1]:
            tiers.append((start, a))
        start = b
    found = []
    for top, bottom in tiers:
        columns = _gutters(white[top:bottom].mean(axis=0), ink[top:bottom].mean(axis=0), gap,
                           [(a,c) for a,b,c,d in wanted if b < bottom and d > top])
        row, start = [], 0
        for a, b in [*columns, (w, w)]:
            if a - start >= w * MIN_FRAME[0]:
                row.append((start, top, a, bottom))
            start = b
        found.extend(reversed(row))
    if len(found) < count and requested:
        found = _shared_borders(ink, found, count, requested)
    if len(found) != count:
        raise Review(f"found {len(found)} readable frames for {count} scripted panels; inspect the page borders")
    return [_trim_strips(white, ink, f, gap, r) for f, r in zip(found, wanted or [None] * count, strict=True)]


# Live: MOSS drew a thin empty strip panel (6% of the frame high) above a frame, against its border;
# the frame was found with the strip in it, and its cut carried a white band and a second border.
STRIP_BAND = .1  # how deep into a frame such a strip may reach: the outer band _border_lines leaves to its own border
BLANK_ROW = .97  # the white share of a row (or column) of the strip
SOFT_ROWS = 2  # rows a line's anti-aliased edge spans (live: one grey row each side of a 4-row line)


def _trim_strips(white, ink, box, gap, requested=None):
    """The frame without an empty strip panel along any side: from the edge inward, its border line,
    at least `gap` blank rows (a gutter's width, as frames reads gutters), then another full line
    before the art. A white sky beside the border (no second line) is art and stays."""
    a, b, c, d = box
    sides = ((1, b, d, a, c, 1), (1, d - 1, b - 1, a, c, -1), (0, a, c, b, d, 1), (0, c - 1, a - 1, b, d, -1))
    out = [a, b, c, d]
    for axis, start, stop, lo, hi, step in sides:
        band = round(abs(stop - start) * STRIP_BAND)
        kinds = []
        for i in range(start, start + step * band, step):
            row_ink = ink[i, lo:hi] if axis == 1 else ink[lo:hi, i]
            row_white = white[i, lo:hi] if axis == 1 else white[lo:hi, i]
            kinds.append("line" if row_ink.mean() >= SHARED_BORDER else "white" if row_white.mean() >= BLANK_ROW else "art")
        runs, at = [], 0  # (kind, offset from the edge, rows); a line's anti-aliased edge rows are not art
        for k, g in itertools.groupby(kinds):
            n = len(list(g))
            if not (k == "art" and n <= SOFT_ROWS and at + n < len(kinds)) and not (runs and runs[-1][0] == k):
                runs.append((k, at, n))
            elif runs and runs[-1][0] == k:
                runs[-1] = (k, runs[-1][1], runs[-1][2] + n)
            at += n
        names = [k for k, *_ in runs]
        # border line (or none at the very edge), blank, a second line, then the art
        first = 1 if names[:1] == ["line"] else 0
        if requested is not None and names[:1] == ["art"]:
            # A neighbouring picture may precede the gutter; the requested edge must favour
            # its far border. Without that evidence, parallel scene lines stay scene detail.
            first = 2 if names[1:3] == ["line", "white"] else first
        if names[first:first + 3] == ["white", "line", "art"] and runs[first][2] >= gap:
            inner = start + step * runs[first + 1][1]  # where the second line begins
            if requested is not None:
                edge = requested[axis + (0 if step > 0 else 2)]
                near = start + step * (runs[first - 1][1] if first else 0)
                if abs(edge - inner) >= abs(edge - near):continue
            out[axis + (0 if step > 0 else 2)] = inner if step > 0 else inner + 1
    return tuple(out)


SHARED_BORDER = .85  # the share of a frame's width (or height) a shared border line covers in ink
BORDER_WIDTH = .03  # its thickness at most, as a share of the frame's height (or width)
BORDER_SNAP = .05  # how far from a requested frame edge it may lie, as a share of the page's height (or width)


def _border_lines(region, least=SHARED_BORDER):
    """The straight ink lines crossing a region in at least `least` of its width (or height), outside
    its outer 10% (its own border): (mean ink share, axis, start, end), axis 1 a row line. A border
    is a thin line with art on both sides, never a dark area (a black shirt)."""
    for axis, share in ((1, region.mean(axis=1)), (0, region.mean(axis=0))):
        n = len(share)
        for s, e in _bands(share >= least):
            if s < n * .1 or e > n * .9 or e - s > BORDER_WIDTH * n \
                    or share[max(0, s - 4):s].min(initial=1) > .5 or share[e:e + 4].min(initial=1) > .5:
                continue
            yield float(share[s:e].mean()), axis, s, e


# An inner border crosses its frame unbroken; drawn art along a straight line (a shelf's side, a
# door edge) is crossed by something somewhere.
INNER_BORDER = .98


def inner_border(image: Image.Image, bodies, drawing=None):
    """Live: a frame redraw told 'no dividing lines or inner panels' still drew its two people as two
    pictures side by side with a border between them. An unbroken line with people centred on both
    sides shows separate views; a shelf's edge or a door frame beside the people does not. Centres,
    not whole boxes: the boy's outstretched arm reached the border, his box past it.
    `drawing`: (picture, scale, cut box) of a frame drawn alone, from `cover`; the line must then
    cross the whole picture. Live: in strips 5 to 6.6 wide to tall, the cut keeps a band in which a
    window mullion or door edge runs unbroken, though it stops at the sill or ledge in the picture
    (8 of 8 refused drawings); two pictures side by side are divided from edge to edge."""
    if drawing is not None:
        image, k, (x0, y0) = drawing[0], drawing[1], drawing[2][:2]
        bodies = [((a + x0) / k, (b + y0) / k, (c + x0) / k, (d + y0) / k) for a, b, c, d in bodies]
    ink = np.asarray(image.convert("RGB")).max(axis=2) < INK
    for _, axis, s, e in _border_lines(ink, INNER_BORDER):
        lo, hi = (0, 2) if axis == 0 else (1, 3)  # axis 0: a column line, people left and right of it
        centres = [(b[lo] + b[hi]) / 2 for b in bodies]
        if any(c < s for c in centres) and any(c >= e for c in centres):
            side = ("width", "height")[axis]
            raise Review(f"the frame is divided by an inner border line at {(s + e) / 2 / ink.shape[1 - axis]:.0%} "
                         f"of its {side}, with people on both sides")


def _shared_borders(ink, found, count, requested):
    """Live: MOSS sometimes draws two frames against one black border line with no white gutter
    between them. While frames are short of the count, split a found frame along the straight ink
    line that crosses it most completely (its outer 10% excluded: that is its own border), then
    order the frames as the page reads. A tier's border crosses the page: once one frame is split
    on a line, another the same line crosses in ink is split there too, even where art as dark as
    the line (a black shirt) runs into it. Only a line near an edge of the requested frames is a
    border: a bookshelf's straight dark side is not."""
    from studio.comic import layouts

    def cut(box, axis, lo, hi):
        a, b, c, d = box
        return [(a, b, c, lo), (a, hi, c, d)] if axis == 1 else [(a, b, lo, d), (hi, b, c, d)]

    def fits(box, axis, lo, hi):  # both parts a frame, never a margin strip beside its own border
        least = MIN_FRAME[axis] * ink.shape[1 - axis]  # axis 1 (a row line): heights against the page height
        return all(p[axis + 2] - p[axis] >= least for p in cut(box, axis, lo, hi)) and near(axis, (lo + hi) / 2)

    boxes = [(min(x for x, _ in p), min(y for _, y in p), max(x for x, _ in p), max(y for _, y in p)) for p in requested]
    edges = {axis: [v for q in boxes for v in (q[axis], q[axis + 2])] for axis in (0, 1)}

    def near(axis, at):
        return any(abs(at - v) <= BORDER_SNAP * ink.shape[1 - axis] for v in edges[axis])

    found, lines = list(found), []
    while len(found) < count:
        aligned = [(i, axis, lo, hi) for axis, lo, hi in lines for i, box in enumerate(found)
                   if box[axis] + (box[axis + 2] - box[axis]) * .1 <= lo < hi <= box[axis + 2] - (box[axis + 2] - box[axis]) * .1
                   and (ink[lo:hi, box[0]:box[2]] if axis == 1 else ink[box[1]:box[3], lo:hi]).mean() >= SHARED_BORDER
                   and fits(box, axis, lo, hi)]
        if aligned:
            i, axis, lo, hi = aligned[0]
            found[i:i + 1] = cut(found[i], axis, lo, hi)
            continue
        best = None
        for i, (a, b, c, d) in enumerate(found):
            for cover, axis, s, e in _border_lines(ink[b:d, a:c]):
                start = b if axis == 1 else a
                if (best is None or cover > best[0]) and fits(found[i], axis, start + s, start + e):
                    best = (cover, i, axis, start + s, start + e)
        if best is None:
            return found
        _, i, axis, lo, hi = best
        found[i:i + 1] = cut(found[i], axis, lo, hi)
        lines.append((axis, lo, hi))
    order = layouts.reading([list(f) for f in found])
    if order is None:
        raise Review("the split frames have no unambiguous right-to-left order")
    return [found[i] for i in order]


# A body box scoring under BODY_SCORE is a person only when, scoring at least FACE_BODY, it alone
# would hold a detected face no confident body holds (live: a close-up's boy, his body below the
# frame, scored .46 under a .86 face).
BODY_SCORE, FACE_BODY = .5, .3


def holds(body, face) -> bool:
    """Whether a face is where this body's head is: centred across it, starting in its upper half."""
    fx, fy = (face[0] + face[2]) / 2, (face[1] + face[3]) / 2
    return body[0] <= fx <= body[2] and face[1] < body[1] + (body[3] - body[1]) * .5 and fy <= body[3]


def least_people(description: str, count: int) -> int:
    """How many of a frame's `count` scripted people it must show. Live: a page scripted both leads
    as drawn in "close up on the boy's surprised face", and five drawings rightly showed his face
    alone. A close-up's face fills the frame, so it shows at least one of them; whoever it shows is
    still identified among them all (assign)."""
    return min(count, 1) if 'close_up' in {t.strip() for t in description.split(',')} else count


def foreground(found: list, count: int, size: tuple[int, int], faces=(), least=None) -> list[tuple]:
    """Discard only clearly tiny background figures; never choose between comparable people.
    `least`: the fewest people the frame may show (least_people), else `count`."""
    w, h = size
    valid, weak = [], []
    for box, score in found:
        x0, y0, x1, y1 = box
        box = max(0, x0), max(0, y0), min(w, x1), min(h, y1)
        if box[2] <= box[0] or box[3] <= box[1]:
            continue
        if score >= BODY_SCORE:
            valid.append((box, float(score)))
        elif score >= FACE_BODY:
            weak.append((box, float(score)))
    for face, _ in faces:
        if not any(holds(b, face) for b, _ in valid):
            held = [item for item in weak if holds(item[0], face)]
            if held:
                valid.append(max(held, key=lambda item: item[1]));weak.remove(valid[-1])
    area = lambda item: (item[0][2] - item[0][0]) * (item[0][3] - item[0][1])
    valid.sort(key=area, reverse=True)
    if valid:
        largest = area(valid[0])
        valid = [item for item in valid if area(item) >= largest * .025]
    if not count:
        if valid and area(valid[0]) > w * h * .08:
            raise Review("a foreground person was drawn in a panel scripted without people")
        return []
    if len(valid) < (count if least is None else least):
        raise Review(f"found {len(valid)} foreground people for {count} scripted people")
    if len(valid) > count:
        last = valid[count - 1][0]
        for item in valid[count:]:
            b = item[0]
            clearly_smaller = (area(item) < area(valid[count - 1]) * .2 and
                               b[2] - b[0] < (last[2] - last[0]) * .35 and
                               b[3] - b[1] < (last[3] - last[1]) * .7)
            if not clearly_smaller:
                raise Review("extra comparable foreground people were detected; character assignment is unsafe")
    return sorted(valid[:count], key=lambda item: (item[0][0] + item[0][2]) / 2)


def clear_gutters(image, boxes):
    """A small intrusion may enter a gutter; a substantial silhouette cannot join its two frames."""
    pixels=np.asarray(image.convert('RGB'))
    white=pixels.min(axis=2)>=244;ink=pixels.max(axis=2)<INK
    for (fi,first),(si,second) in itertools.combinations(enumerate(boxes),2):
        for axis in (0,1):
            other=1-axis
            lo,hi=max(first[other],second[other]),min(first[other+2],second[other+2])
            if lo>=hi:continue
            left,right=sorted((first,second),key=lambda box:box[axis])
            start,stop=left[axis+2],right[axis]
            if stop<=start:continue
            strip=white[lo:hi,start:stop].T if axis==0 else white[start:stop,lo:hi]
            lines=ink[lo:hi,start:stop].T if axis==0 else ink[start:stop,lo:hi]
            if not np.any(strip.mean(axis=1)>.65) and np.any(lines.mean(axis=1)>=INNER_BORDER):continue
            # Shared-border splitting may put the white gutter just inside the returned crop.
            start,stop=max(0,start-2*SOFT_ROWS),min(white.shape[1-axis],stop+2*SOFT_ROWS)
            strip=white[lo:hi,start:stop].T if axis==0 else white[start:stop,lo:hi]
            strip=strip[strip.mean(axis=1)>.65]
            if not len(strip):continue
            if any(b-a>=max(2*SOFT_ROWS+1,round(len(strip[0])*.01)) for a,b in _bands((~strip).all(axis=0))):
                raise Review(f'artwork crosses a white gutter between detected frames {fi+1} and {si+1}; '
                             'its head and clothing cannot be corrected in one frame')


def frame_polygons(image: Image.Image, count: int, requested=None) -> list[list[tuple[int, int]]]:
    """Keep slanted closed frame outlines when no straight gutter separates their columns.
    `requested`: the frames the composition was drawn from (see frames)."""
    if not 1 <= count <= 8:raise Review('a comic page needs between one and eight panels')
    try:
        found=frames(image,count,requested)
    except Review as original:
        from studio.comic import layouts

        ink = (np.asarray(image.convert('RGB')).max(axis=2) < INK).astype(np.uint8)
        contours, _ = cv2.findContours(ink, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        polygons = []
        for contour in contours:
            if cv2.contourArea(contour) < image.width * image.height * .03:
                continue
            polygon = cv2.approxPolyDP(contour, .005 * cv2.arcLength(contour, True), True)
            if not 3 <= len(polygon) <= 8 or not cv2.isContourConvex(polygon):
                raise original
            if cv2.contourArea(polygon, oriented=True) < 0:polygon = polygon[::-1]
            polygons.append([tuple(map(int, point)) for point in polygon.reshape(-1,2)])
        if len(polygons) != count:raise original
        boxes = []
        for polygon in polygons:
            xs, ys = zip(*polygon);a,b,c,d = min(xs),min(ys),max(xs),max(ys)
            dx,dy = (c-a)*.02,(d-b)*.02
            boxes.append([a+dx,b+dy,c-dx,d-dy])
        order = layouts.reading(boxes)
        if order is None:raise Review('the detected frame outlines have no unambiguous right-to-left order')
        return [polygons[i] for i in order]
    clear_gutters(image,found)
    return [[(a,b),(c,b),(c,d),(a,d)] for a,b,c,d in found]


def face_owners(bodies, faces):
    """Ignore tiny background heads, then associate each foreground head once."""
    if bodies:
        min_width = min(b[2] - b[0] for b, _ in bodies)
        min_height = min(b[3] - b[1] for b, _ in bodies)
        faces = [(b, score) for b, score in faces
                 if b[2] - b[0] >= min_width * .08 or b[3] - b[1] >= min_height * .08]
    if len(faces) > len(bodies):
        raise Review('more faces than foreground people were detected; inspect extra or duplicated heads')
    owned = [[] for _ in bodies]
    for face, confidence in faces:
        fx = (face[0] + face[2]) / 2
        candidates = [(abs(fx - (b[0] + b[2]) / 2) / max(1, b[2] - b[0]), i)
                      for i, (b, _) in enumerate(bodies) if holds(b, face)]
        if candidates:
            owned[min(candidates)[1]].append((face, confidence))
    if any(len(heads) > 1 for heads in owned):
        raise Review('extra or duplicated heads were detected on one foreground person')
    return owned


# A figure whose detected body is shorter than this share of its frame is distant (a wide shot's
# small figure): its landmarks and face are too few pixels to verify, its body box is not.
DISTANT = 1 / 3


def distant(body, size) -> bool:
    return body[3] - body[1] < DISTANT * size[1]


def fragment(body, faces, keypoints, scores, far: bool = False) -> bool:
    """A near figure showing no face, fewer than two reliable head landmarks and no reliable torso
    landmark is a body part a close-up frames on purpose (her feet on tiptoe, a hand on a book):
    it carries no identity to correct, so it is left as drawn rather than redrawn or refused. A
    distant figure keeps its own seeding (see seeds)."""
    if far or faces:
        return False
    x0, y0, x1, y1 = body
    inside = lambda p: x0 <= p[0] < x1 and y0 <= p[1] < y1
    reliable = lambda ks: sum(scores[k] >= RTMW_THRESHOLD and inside(keypoints[k]) for k in ks)
    return reliable((5, 6, 11, 12)) == 0 and reliable(range(5)) < 2


# A figure's height from its face box's top to its lowest foot landmark, in its face box's heights.
# Fifth run, every standing figure whose ankles showed: the leads measured 6.1 to 7.5; the one the
# person saw as a sudden ten-heads-tall boy (a broom over his shoulder) measured 8.5.
HEADS_MAX = 8.0
ANKLES_AND_FEET = range(15, 23)  # the whole-body pose's ankles, then its six foot points


def heads_tall(faces, keypoints, scores, size) -> float | None:
    """How many face heights tall a person is drawn, when the frame shows a face and a reliable
    ankle; None otherwise. A seated or foreshortened figure only measures shorter."""
    if not faces:
        return None
    (x0, y0, x1, y1), _ = max(faces, key=lambda f: (f[0][2] - f[0][0]) * (f[0][3] - f[0][1]))
    shown = {k: keypoints[k][1] for k in ANKLES_AND_FEET
             if scores[k] >= RTMW_THRESHOLD and 0 <= keypoints[k][0] < size[0] and 0 <= keypoints[k][1] < size[1]}
    if not shown.keys() & {15, 16} or y1 <= y0:
        return None
    return (max(shown.values()) - y0) / (y1 - y0)


def proportion(faces, keypoints, scores, size) -> None:
    """Refuse a figure drawn taller than HEADS_MAX face heights: off model, it is redrawn."""
    tall = heads_tall(faces, keypoints, scores, size)
    if tall is not None and tall > HEADS_MAX:
        raise Review(f'a person is drawn {tall:.1f} heads tall, over {HEADS_MAX}')


EDGE = .03  # a landmark this close to its crop's edge (a share of its size) is not shown in it


def seeds(body, faces, keypoints, scores, neighbours, crop, far: bool = False):
    """Verified torso landmarks plus a head seed; neighbours are explicit negative points. A
    distant figure (`far`, see distant) with no reliable torso is seeded at its body box's centre
    and keeps no unverifiable head seed; a near one is refused for review."""
    x0, y0, x1, y1 = body
    cx0, cy0, cx1, cy1 = crop
    inside = lambda p: x0 <= p[0] < x1 and y0 <= p[1] < y1
    # A landmark at the crop's edge was extrapolated past what the frame shows (live: a close-up's
    # cut-off shoulders put on the frame's bottom border line).
    mx, my = EDGE * (cx1 - cx0), EDGE * (cy1 - cy0)
    shown = lambda p: cx0 + mx <= p[0] < cx1 - mx and cy0 + my <= p[1] < cy1 - my
    reliable = lambda ks: [keypoints[k] for k in ks if scores[k] >= RTMW_THRESHOLD and inside(keypoints[k])]
    # The shoulders when they are reliable: hips are what a desk or a held book hides (live: a seated
    # girl's shoulder-and-hip mean fell on the desk edge), so they seed only without shoulders.
    torso = [p for p in reliable((5, 6)) if shown(p)] or [p for p in reliable((11, 12)) if shown(p)]
    if faces:
        b, _ = max(faces, key=lambda f: (f[0][2] - f[0][0]) * (f[0][3] - f[0][1]))
        head = ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
    else:
        landmarks = [keypoints[k] for k in range(5) if scores[k] >= RTMW_THRESHOLD and inside(keypoints[k])]
        # Seen from behind, a head shows one ear at most (live: a boy at the table, his back to us).
        head = tuple(float(v) for v in np.mean(landmarks, axis=0)) if landmarks else None
    # Its torso is only where the frame ends, or below it: a close-up's body reaching the crop's
    # bottom. Its head is then all there is to seed. A landmark at the edge may lie just past the
    # body box, which stops where the frame does (live: a two-shot's hips 3 px below it).
    near = lambda p: x0 - mx <= p[0] < x1 + mx and y0 - my <= p[1] < y1 + my
    at_edge = [keypoints[k] for k in (5, 6, 11, 12)
               if scores[k] >= RTMW_THRESHOLD and near(keypoints[k]) and not shown(keypoints[k])]
    # Or the face itself meets the frame's bottom (live: a close-up whose weak body box stopped 40 px
    # above its chin at the frame's edge).
    lowest = max([y1, *(f[0][3] for f in faces)])
    cut_off = not torso and head is not None and (bool(at_edge) or lowest >= cy1 - my)
    if not torso and not far and not cut_off:
        raise Review("pose detection found no reliable torso landmark")
    positive = [tuple(float(v) for v in np.mean(torso, axis=0))] if torso         else [] if cut_off and not far else [((x0 + x1) / 2, (y0 + y1) / 2)]
    if head is not None:
        positive.append(head)
    elif not far:
        raise Review('pose detection found no reliable head landmark for a faceless person')
    # No separate hip seed: their midpoint often lands on what the person holds at the waist
    # (live: a book), refusing a good mask.
    negative = [((b[0] + b[2]) / 2, b[1] + (b[3] - b[1]) * .4) for b in neighbours]
    negative = [p for p in negative if cx0 <= p[0] < cx1 and cy0 <= p[1] < cy1]
    return positive, negative


# The least share of a face box's width that must show above the frame's bottom edge when the
# frame cuts it there. An uncut face box is about as tall as it is wide (73 on one run: median
# 1.01, 10th percentile 0.88) with its eyes near the middle; the faces cut through or above the
# eyes measured 0.17 to 0.48, the next 0.74 (most of a face).
FACE_SHOWN = .6


def cut_heads(faces, size) -> None:
    """Refuse a frame whose bottom edge cuts a face above its eyes, leaving only the top of a head.
    Live: a one-person close-up showed only the top of the boy's hair, its face box 360 by 60 at
    the bottom edge, and passed as him. The top edge cutting a head is a staple of hand and body
    shots (live: the boy's chin above the book he holds out, as scripted); a side edge keeps an
    eye; a face cut at the top and the bottom is a close-up's eye strip."""
    w, h = size
    for (x0, y0, x1, y1), _ in faces:
        if y1 >= h - EDGE * h and y0 > EDGE * h and y1 - y0 < FACE_SHOWN * (x1 - x0):
            raise Review("only the top of a head shows above the frame's bottom edge")


FACE_LANDMARKS = slice(23, 91)  # the whole-body pose's 68 face points: jaw, brows, nose, eyes, mouth
FACE_SEEN = .5  # the share of them, reliable and inside the face box, that outline the expression


def head_region(mask: Image.Image, faces, pose=None, scores=None):
    """Protect a detected face or the conservative upper silhouette of a faceless figure. Of a face
    the pose outlines, only the outline (brows to jaw) is protected. Live: a close-up's face box
    held the bangs and braids too, filled the frame, and left its balloon nowhere but on the face;
    manga letters such a close-up over the hair."""
    if faces:
        b, _ = max(faces, key=lambda f: (f[0][2] - f[0][0]) * (f[0][3] - f[0][1]))
        if pose is not None and scores is not None:
            points = np.asarray(pose)[FACE_LANDMARKS][np.asarray(scores)[FACE_LANDMARKS] >= RTMW_THRESHOLD]
            points = points[(points[:, 0] >= b[0]) & (points[:, 0] <= b[2]) & (points[:, 1] >= b[1]) & (points[:, 1] <= b[3])] \
                if len(points) else points
            if len(points) >= FACE_SEEN * (FACE_LANDMARKS.stop - FACE_LANDMARKS.start):
                (a, c), (d, e) = points.min(axis=0), points.max(axis=0)
                return (float(a), float(c), float(d), float(e)), "face"
        return tuple(float(v) for v in b), "face"
    box = mask.getbbox()
    if box is None:
        raise Review("an empty person mask cannot supply head protection")
    if pose is not None and scores is not None:
        points = np.asarray([pose[k] for k in range(5) if scores[k] >= RTMW_THRESHOLD
                             and 0 <= pose[k][0] < mask.width and 0 <= pose[k][1] < mask.height])
        if len(points) >= 3:
            a, b = points.min(axis=0);c, d = points.max(axis=0)
            span = max(c-a, 2*(d-b))
            if span >= (box[2]-box[0])*.08:
                cx = (a+c)/2
                return (max(0, cx-.8*span), max(0, b-.55*span),
                        min(mask.width, cx+.8*span), min(mask.height, d+.75*span)), 'pose_head'
    x0, y0, x1, y1 = box
    fraction = .28 if (y1 - y0) / max(1, x1 - x0) > 2.3 else .55
    return (x0, y0, x1, y0 + (y1 - y0) * fraction), "person_mask"


# The share of a crop side's outermost line a person's mask must cover to count as running off it.
# Live: a close-up's body box stopped 124 px above the frame's bottom while his sweater ran on;
# the mask covered most of the crop's bottom line, and the correction's blue ended in a seam there.
MASK_REACH = .1


def reach(mask: np.ndarray, crop, size) -> list:
    """`crop` (frame coordinates) grown to the frame's edge on each side where the person's `mask`
    (a boolean array over the crop) runs off it while the frame goes on."""
    x0, y0, x1, y1 = crop
    w, h = size
    out = list(crop)
    if y0 > 0 and mask[0].mean() >= MASK_REACH:
        out[1] = 0
    if y1 < h and mask[-1].mean() >= MASK_REACH:
        out[3] = h
    if x0 > 0 and mask[:, 0].mean() >= MASK_REACH:
        out[0] = 0
    if x1 < w and mask[:, -1].mean() >= MASK_REACH:
        out[2] = w
    return out


def crop_box(body, faces, size):
    """Add context and the associated head; full-body detectors can start below the hair."""
    w, h = size
    x0, y0, x1, y1 = body
    related = [b for b, score in faces if score >= .4 and x0 <= (b[0] + b[2]) / 2 <= x1
               and b[1] < y0 + (y1 - y0) * .5]
    for a, b, c, d in related:
        fw, fh = c - a, d - b
        x0, y0, x1, y1 = min(x0, a - fw * .35), min(y0, b - fh * .4), max(x1, c + fw * .35), max(y1, d)
    dx, dy = (x1 - x0) * .12, (y1 - y0) * .08
    return max(0, math.floor(x0 - dx)), max(0, math.floor(y0 - dy)), min(w, math.ceil(x1 + dx)), min(h, math.ceil(y1 + dy))


def buckets(size) -> list[tuple[int, int]]:
    """BUCKETS nearest `size`'s shape first (by the log of the aspect ratio)."""
    w, h = size
    if min(w, h) <= 0:
        raise ValueError("an empty crop cannot be drawn")
    return sorted(BUCKETS, key=lambda b: (abs(math.log(b[0] / b[1]) - math.log(w / h)), b))


# A drawing whose nearest face is under the shot's share by more than this factor is cut closer.
ZOOM_FROM = 1.15
# A closer cut puts the top of the highest face box this many face heights below its own top: the box
# starts near the brows, and the hair above it stays in the cut (live: a boy's hair met the cut's top
# at a tenth of the cut).
HEADROOM = .6


def cover(drawn, size, faces=(), shot=None):
    """How a picture `drawn` big is cut to `size` without stretching: scaled uniformly to `scaled`,
    the least that covers `size`, and cut at the `box` of that size. The box is centred, then moved
    along the cut side just enough to hold the `faces` (boxes in `drawn`). Faces longer than the cut
    keep their top across a too-short cut (manga's eye strip: brows and eyes), their middle across
    a too-narrow one. Live: a close-up drawn at 1536×640 for a frame 4.8 wide to tall was cut through
    the eyes, and its first drawing failed the people check on the chin and shirt the centre kept.
    `shot`: (face share, reach) of the scripted shot (shot_size). A drawing whose tallest face falls
    short of the share is scaled up toward it, as long as every face still fits, every face's body
    keeps `reach` face heights below the face's top (a full-body figure its feet), and the drawing is
    never enlarged past its own pixels; the cut is centred across the faces. Live, frames drawn alone
    showed a scripted waist-up two-shot as small figures behind a large potted plant."""
    k = max(size[0] / drawn[0], size[1] / drawn[1])
    closer = False
    if shot and faces:
        face, reach = shot
        tallest = max(f[3] - f[1] for f in faces)
        span = [max(f[axis + 2] for f in faces) - min(f[axis] for f in faces) for axis in (0, 1)]
        top = min(f[1] for f in faces) - HEADROOM * tallest
        bottom = max(f[1] + reach * (f[3] - f[1]) for f in faces)
        want = min(face * size[1] / max(1, tallest), 1.0,
                   size[0] / max(1, span[0] + tallest), size[1] / max(1, bottom - top))
        if want > k * ZOOM_FROM:
            k, closer = want, True
    scaled = (max(size[0], round(drawn[0] * k)), max(size[1], round(drawn[1] * k)))
    start = []
    for axis in (0, 1):
        room, cut = scaled[axis], size[axis]
        at = (room - cut) // 2
        if closer:
            lo, hi = min(f[axis] for f in faces) * k, max(f[axis + 2] for f in faces) * k
            at = round(lo - HEADROOM * tallest * k) if axis else round((lo + hi - cut) / 2)
            at = min(max(at, 0), room - cut)
        elif faces and room > cut:
            lo = min(f[axis] for f in faces) * k
            hi = max(f[axis + 2] for f in faces) * k
            if hi - lo <= cut:
                at = min(max(at, math.ceil(hi) - cut), math.floor(lo))
            else:
                at = math.floor(lo) if axis else round((lo + hi - cut) / 2)
            at = min(max(at, 0), room - cut)
        start.append(at)
    x, y = start
    return scaled, (x, y, x + size[0], y + size[1])


# A frame drawn alone (a redraw, or every frame of an assembled page) has neither the page's reference
# picture, whose "Same character and art style as Picture 1" set the composed page's cel style, nor
# its ink-framed scaffold. Told only "anime illustration", MOSS drew film-background paintings: soft,
# hazy backgrounds and painted light (live, 2026-11-14: both assembled pages beside their composed
# neighbours). The reference stays off (it was pasted in as a second person), so the style is named,
# without "page" or "panels": worded so (live, 2026-11-15), a solo close-up came back with inset panels.
FRAME_STYLE = ("Drawn in {colour} Japanese manga line art: detailed hand-drawn anime illustration, clean black ink "
               "line art with bold outlines, flat cel shading with crisp shadow edges, and a background drawn in the "
               "same line art and flat colours.")
FRAME_STYLE_NEGATIVE = ("painterly, painting, watercolor, oil painting, photorealistic, realistic, 3d, depth of field, "
                        "bokeh, blurry background, soft focus, haze")
# The nearest person's face box height as a share of the frame's, by scripted shot: the medians of the
# composed frames over the saved runs (close-up .51, bust .33, cowboy .24, full body .15; 186 frames).
# Frames drawn alone measured bust .25 and cowboy .14 to .16: a quarter to a third smaller than scripted.
# The size is kept by the cut (cover), not asked for in words: asked for the nearest head's share and
# told that anyone farther back is smaller by distance (live, 2026-11-15), MOSS kept the small figures
# (faces .19 for .33) and filled solo close-ups with bystanders and a second Mira.
SHOT_FACE = {'close_up': 1 / 2, 'bust': 1 / 3, 'cowboy': 1 / 4, 'full_body': 1 / 7}
# How far below the top of each face box the scripted shot shows its person, in face box heights.
# A full-body shot keeps a figure as tall as the proportion check accepts (HEADS_MAX): the face share
# alone cut the feet off a full-body figure 7.5 face heights tall. The others keep what a frame at the
# shot's own face share holds below the headroom (close-up 1.4, bust 2.4, cowboy 3.4), so every figure
# of a two-shot keeps its shot while the nearest face still reaches the composed pages' size. Bounded
# by the page layout's longer body shares (bust 3.16 face heights), busts drawn alone stayed at faces
# 0.22 to 0.25 of the frame against composed pages' 0.33 (live, 2026-11-16, jobs 31 to 33).
SHOT_REACH = {shot: 1 / share - HEADROOM for shot, share in SHOT_FACE.items()} | {'full_body': HEADS_MAX}


def frame_style(description: str) -> str:
    return FRAME_STYLE.format(colour='black-and-white' if description.startswith('monochrome, greyscale, ') else 'full-colour')


def shot_size(description: str) -> tuple[float, float] | None:
    """The scripted shot's (face share, reach) for cover; None for a wide shot or an unscripted camera."""
    tags = {t.strip() for t in description.split(',')}
    return next(((SHOT_FACE[s], SHOT_REACH[s]) for s in SHOT_FACE if s in tags), None)


def outline(a: np.ndarray) -> tuple[int, int, int, int]:
    """The depth of a frame's ink outline on its top, bottom, left and right (0 where it has none):
    outer stroke-tone lines at least SHARED_BORDER within STRIP_BAND of the edge, starting within
    SOFT_ROWS of it, plus the SOFT_ROWS anti-aliased each side."""
    def depth(side) -> int:
        brightness=side.max(axis=2)
        band = int(len(side) * STRIP_BAND)
        shares=(brightness<INK).mean(axis=1)
        lines = [i for i in range(band) if shares[i] >= SHARED_BORDER]
        if not lines or lines[0] > SOFT_ROWS:
            return 0
        # A dark doorway or shaded garment can meet the ink threshold without being the stroke.
        tone=np.median(brightness[lines[0]:lines[0]+2*SOFT_ROWS+1],axis=1).min()
        shares=(brightness<min(INK,tone+16)).mean(axis=1)
        lines=[i for i in range(band) if shares[i]>=SHARED_BORDER]
        if not lines or lines[0]>SOFT_ROWS:
            return 0
        n = lines[0]
        while n + 1 < band and shares[n + 1] >= SHARED_BORDER:
            n += 1
        return min(n + 1 + SOFT_ROWS, band) if n + 1 < band else 0

    return depth(a), depth(a[::-1]), depth(a.transpose(1,0,2)), depth(a.transpose(1,0,2)[::-1])


def rectangular(polygon):
    return len(polygon) == 4 and len({x for x, _ in polygon}) == 2 and len({y for _, y in polygon}) == 2


def content_box(image, box, polygon, requested, protected, *, source=None):
    """Remove explicitly marked raster scaffolding after the final composite.
    Shaped outlines stay intact; the compositor clips them to the requested shaped frame."""
    # Raster scaffolding is removed even when the requested vector outline has no stroke.
    if not all(rectangular(p) for p in (polygon, requested.polygon)):
        return tuple(box)
    intent=requested.edge_intent if source is not None and requested.edge_source==source else 'unclassified'
    if intent=='scene':
        return tuple(box)
    pixels = np.asarray(image.convert('RGB'))
    wanted = (min(x for x, _ in requested.polygon) * image.width, min(y for _, y in requested.polygon) * image.height,
              max(x for x, _ in requested.polygon) * image.width, max(y for _, y in requested.polygon) * image.height)
    white=pixels.min(axis=2)>=244
    gap=max(2,round(min(image.size)*.003))
    a,b,c,d = _trim_strips(white, pixels.max(axis=2) < INK, box, gap, wanted)
    # Gutter detection can end immediately before the border's last raster rows/columns.
    # Include that small halo as evidence, while the returned crop stays inside its frame.
    halo=SOFT_ROWS*2
    ha,hb,hc,hd=max(0,a-halo),max(0,b-halo),min(image.width,c+halo),min(image.height,d+halo)
    ink = pixels[hb:hd,ha:hc].max(axis=2) < INK
    rows,cols = ink.mean(axis=1),ink.mean(axis=0)
    starts=[np.flatnonzero(side[:max(1,round(len(side)*STRIP_BAND))] >= SHARED_BORDER)
            for side in (rows,rows[::-1],cols,cols[::-1])]
    # Four sides must lie at the detected perimeter; an inset window is still scene detail.
    if not all(len(side) and side[0] <= halo+SOFT_ROWS for side in starts):
        return tuple(box)
    t,bottom,l,r = [int(side[0]) for side in starts]
    trimmed=(a,b,c,d)
    a,b,c,d = ha+l,hb+t,hc-r,hd-bottom
    t,bottom,l,r = outline(pixels[b:d,a:c])
    inside = (max(trimmed[0],a+l),max(trimmed[1],b+t),min(trimmed[2],c-r),min(trimmed[3],d-bottom))
    if intent=='unclassified' and inside!=tuple(box):
        raise Review(f'panel {requested.order+1}: perimeter artwork is unclassified for this image. '
                     'Inspect the correction result, choose Raster frame or Scene edges in Perimeter artwork, '
                     'then use saved-stage processing; no new drawing is needed.')
    field = np.asarray(protected.crop(box)).copy()
    person = protected.crop(box).getbbox()
    if person:
        # Antialias padding may yield to artwork; the confirmed border itself never does.
        left,top,right,bottom_edge = (v+off for v,off in zip(person,(box[0],box[1],box[0],box[1])))
        inside = (max(trimmed[0],a+max(0,l-SOFT_ROWS),min(inside[0],left)),
                  max(trimmed[1],b+max(0,t-SOFT_ROWS),min(inside[1],top)),
                  min(trimmed[2],c-max(0,r-SOFT_ROWS),max(inside[2],right)),
                  min(trimmed[3],d-max(0,bottom-SOFT_ROWS),max(inside[3],bottom_edge)))
    if inside[0] >= inside[2] or inside[1] >= inside[3]:
        raise Review('frame border cleanup left no artwork; inspect its bounds')
    x0,y0,x1,y1 = inside
    field[y0-box[1]:y1-box[1],x0-box[0]:x1-box[0]] = 0
    if field.any():
        raise Review('frame border cleanup would cut protected artwork; inspect its bounds')
    return inside


def reframe_annotations(frames, contents, annotations, detections, panel_ids):
    """Move lettering protection with the actual final crops, without redetecting or redrawing."""
    for old,new,heads,pid in zip(frames,contents,annotations,panel_ids,strict=True):
        dx,dy = new[0]-old[0],new[1]-old[1]
        w,h = old[2]-old[0],old[3]-old[1]
        nw,nh = new[2]-new[0],new[3]-new[1]
        for head in heads:
            head['head'] = [v-off for v,off in zip(head['head'],(dx,dy,dx,dy))]
        rec = detections[pid]
        def moved(box):
            return [(v*size-off)/span for v,size,off,span in zip(box,(w,h,w,h),(dx,dy,dx,dy),(nw,nh,nw,nh))]
        for key in ('faces','bodies','identified_people'):
            for item in rec[key]:item['box'] = moved(item['box'])
        rec['fragments'] = [moved(box) for box in rec['fragments']]
        rec['size'] = [nw,nh]


def boundaries(requested, result):
    """Check the final page after lettering; pixel coverage may antialias by one output pixel."""
    from studio.comic.lettering import W, H
    from studio.comic import render

    rows=[]
    for before,after in zip(requested.in_order(),result.in_order(),strict=True):
        wanted=[[x*W,y*H] for x,y in before.polygon]
        actual=[[x*W,y*H] for x,y in after.polygon]
        if before.id != after.id or wanted != actual or before.bleed_edges != after.bleed_edges or before.border != after.border:
            raise Review('the final page changed its requested frame, border or reading order')
        art = render.placement(tuple(v*s for v,s in zip(after.bounds,(W,H,W,H))), after.render_size, after.crop)
        rows.append({'panel':str(before.id),'requested':wanted,'result':actual,
                     'art_bounds':[art[0],art[1],art[0]+art[2],art[1]+art[3]],
                     'border':after.border.model_dump(mode='json'),'bleed_edges':after.bleed_edges,
                     'edge_intent':after.edge_intent,'edge_source':after.edge_source})
    points=[point for row in rows for point in row['result']]
    return {'resolution':[W,H],'coordinate_tolerance_px':0,'raster_tolerance_px':1,
            'tolerance_reason':'Exact clip coordinates; one pixel of raster antialiasing at each edge.',
            'outer_frame_margins':[min(x for x,y in points),min(y for x,y in points),
                                   W-max(x for x,y in points),H-max(y for x,y in points)],
            'panels':rows}


def pad(image: Image.Image, canvas) -> Image.Image:
    """`image` scaled uniformly into the centre of `canvas`, where cover(canvas, image.size) cuts it
    back out; the margins repeat its edge pixels, so no figure is mirrored into them. An ink outline
    (outer lines at least SHARED_BORDER ink, within STRIP_BAND of the edge) is not repeated: the
    margins repeat the first line inside it. Live: a frame's 6 px border repeated into black bars
    beside it, and MOSS drew them as pillars the cut kept."""
    k = max(image.width / canvas[0], image.height / canvas[1])
    inner = (min(canvas[0], round(image.width / k)), min(canvas[1], round(image.height / k)))
    x, y = (canvas[0] - inner[0]) // 2, (canvas[1] - inner[1]) // 2
    a = np.asarray(image.convert("RGB").resize(inner, Image.Resampling.LANCZOS))
    t, b, l, r = outline(a)
    core = a[t:inner[1] - b, l:inner[0] - r]
    out = np.pad(core, ((y + t, canvas[1] - inner[1] - y + b), (x + l, canvas[0] - inner[0] - x + r), (0, 0)), mode="edge")
    out[y:y + inner[1], x:x + inner[0]] = a
    return Image.fromarray(out)


def bucket_box(box, *bounds):
    """`box` grown (never shrunk) to the shape of the nearest bucket it can take inside the first
    of `bounds` (x0, y0, x1, y1) that holds it, centred on it as far as the bounds allow."""
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    for b in buckets((w, h)):
        r = b[0] / b[1]
        nw, nh = (math.ceil(h * r), h) if w / h < r else (w, math.ceil(w / r))
        for a, c, e, d in bounds:
            if nw > e - a or nh > d - c:
                continue
            left = min(max(a, round((x0 + x1 - nw) / 2)), e - nw)
            top = min(max(c, round((y0 + y1 - nh) / 2)), d - nh)
            return left, top, left + nw, top + nh
    raise Review("no standard drawing shape fits this person's crop")


def working_size(box):
    """The bucket a crop is corrected at: the nearest to its shape (bucket_box made it that shape)."""
    x0, y0, x1, y1 = box
    return buckets((x1 - x0, y1 - y0))[0]


COUNT_TAGS = frozenset({"1girl", "1boy"})
# Distinguishing tags one person needs over another, and what being tagged only with another
# character's count tag (1girl for a 1boy) costs: as much as that margin.
MARGIN = 2


def assign(found: list[set[str]], cast: dict[str, str], fragments: int = 0, least=None) -> list[str]:
    """Require unique, distinguishing appearance evidence, never a positional fallback.
    `fragments`: scripted people drawn only as a body part (see fragment), never identified.
    `least`: the fewest of the cast the frame shows (least_people), else all of them."""
    if not (len(cast) if least is None else least) <= len(found) + fragments <= len(cast):
        raise Review("detected person count differs from the panel's cast")
    marks = {key: {t for t in identity.pieces(value) if identity._kept(t)} | staging.marks(value, False)
             for key, value in cast.items()}
    unique = {key: values - set().union(*(v for k, v in marks.items() if k != key)) for key, values in marks.items()}
    counts = {key: identity.pieces(value) & COUNT_TAGS for key, value in cast.items()}
    result = []
    for tags in found:
        # Live: a girl the composition put in an extra boy's close-up shared only "shirt" with
        # him, so a person tagged only with the other count tag needs more evidence to be them.
        # Never none, though: in a soft style the lead boy, drawn girlish but with his black hair,
        # green eyes and blue sweater, was tagged 1girl.
        seen = tags & COUNT_TAGS
        mismatch = lambda key: MARGIN if seen and counts[key] and not seen & counts[key] else 0
        evidence = sorted(((max(0, len(tags & unique[key]) - mismatch(key)), key) for key in cast), reverse=True)
        best, key = evidence[0]
        second = evidence[1][0] if len(evidence) > 1 else 0
        # One incidental clothing tag must not outweigh several distinguishing appearance tags.
        if not best or (second and best - second < MARGIN):
            raise Review("the masked person's tags do not uniquely identify one scripted character")
        result.append(key)
    if len(set(result)) != len(found):
        raise Review("two detected people identify as the same character")
    return result


MASK_COVER = (.025, .85)  # a person mask's share of its context crop: less is a fragment, more is background


def validate_mask(mask: Image.Image, positive: list[tuple[float, float]], negative: list[tuple[float, float]]):
    a = np.asarray(mask.convert("L")) >= 128
    fraction = float(a.mean())
    if not MASK_COVER[0] <= fraction <= MASK_COVER[1]:
        raise Review(f"person mask covers {fraction:.1%} of its context crop; inspect its segmentation")
    w, h = mask.size
    sample = lambda p: bool(a[min(h - 1, max(0, round(p[1]))), min(w - 1, max(0, round(p[0])))])
    if not positive or not all(map(sample, positive)):
        raise Review("person mask misses a verified foreground point")
    if any(map(sample, negative)):
        raise Review("person mask includes a neighbouring person or verified background point")


def masked_person(image: Image.Image, mask: Image.Image) -> Image.Image:
    return Image.composite(image.convert("RGB"), Image.new("RGB", image.size, (127, 127, 127)), mask.convert("L"))


def validate_separation(mask: Image.Image, occupied: Image.Image):
    """Separate corrections must never repaint pixels assigned to another person."""
    if np.any((np.asarray(mask) >= 128) & (np.asarray(occupied) >= 128)):
        raise Review("person masks overlap; separate their shared region before reference correction")


def split_overlap(later: np.ndarray, earlier: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Two people's page-space mask fields -> the pixels each gives up. A pixel both claim stays
    with the mask it lies deeper inside, farther from that mask's edge (live: one girl's ragged
    fringe lay along the boy's shirt for 150 px, too long for any area share of a seam)."""
    both = later & earlier
    depth = lambda f: cv2.distanceTransform(f.astype(np.uint8), cv2.DIST_L2, 3)
    deeper = depth(later) > depth(earlier)
    return both & ~deeper, both & deeper


def trim(mask: Image.Image, lost: Image.Image) -> list[list[tuple[int, int]]]:
    """The mask without the pixels it gave up, as polygons for comic.hybrid_mask."""
    m, o = np.asarray(mask) >= 128, np.asarray(lost) >= 128
    contours, _ = cv2.findContours((m & ~o).astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    polygons = [[tuple(map(int, p)) for p in c.reshape(-1, 2)] for c in contours if len(c) >= 3]
    if not 1 <= len(polygons) <= 64:
        raise Review("person masks overlap; separate their shared region before reference correction")
    return polygons


def balloon_mask(image: Image.Image, protected: Image.Image) -> Image.Image:
    """Enclosed white text-bearing regions, expanded across their outline, outside people."""
    a = np.asarray(image.convert("RGB"));h, w = a.shape[:2]
    white = ((a.min(axis=2) >= 240) & (a.max(axis=2) - a.min(axis=2) <= 12)).astype("uint8") * 255
    contours, tree = cv2.findContours(white, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    result = np.zeros((h, w), np.uint8)
    if tree is None:
        return Image.fromarray(result)
    ink = a.max(axis=2) < 125
    for i, contour in enumerate(contours):
        x, y, cw, ch = cv2.boundingRect(contour);area = cv2.contourArea(contour)
        if tree[0, i, 3] != -1 or area < w * h * .001 or area > w * h * .3 or min(cw, ch) < min(w, h) * .025:
            continue
        # White reaching the canvas edge is the page's margin and gutters (live: a top frame bled to
        # three edges, cutting the lower tiers' gutters off as one region under the area cap).
        if x == 0 or y == 0 or x + cw == w or y + ch == h:
            continue
        holes, child = [], int(tree[0, i, 2])
        while child != -1:
            if cv2.contourArea(contours[child]) >= 3:
                holes.append(child)
            child = int(tree[0, child, 0])
        if not holes:
            continue
        region = np.zeros_like(result);cv2.drawContours(region, contours, i, 255, cv2.FILLED)
        ring = (cv2.dilate(region, np.ones((5, 5), np.uint8)) > 0) & (region == 0)
        if float(ink[region > 0].mean()) < .02 or not ring.any() or float(ink[ring].mean()) < .15:
            continue
        expanded = cv2.dilate(region, np.ones((11, 11), np.uint8))
        on = expanded > 0
        overlap = float((np.asarray(protected.convert("L"))[on] > 0).mean())
        if overlap > .8:
            continue
        if overlap > .005:
            raise Review("an unwanted text region overlaps a protected person; inspect its cleanup mask")
        result |= expanded
    return Image.fromarray(result)


def paste(page: Image.Image, corrected: Image.Image, mask: Image.Image, box, feather=3):
    """Resample only a crop and composite with a falloff contained inside its original mask."""
    x0, y0, x1, y1 = box;size = x1 - x0, y1 - y0
    m = mask.convert("L").resize(size, Image.Resampling.NEAREST)
    alpha = ImageChops.multiply(m.filter(ImageFilter.GaussianBlur(feather / 2)), m)
    out = page.copy()
    out.paste(Image.composite(corrected.resize(size, Image.Resampling.LANCZOS), page.crop(box), alpha), (x0, y0))
    return out


def scene_prompt(panel: dict, actors: dict[str, dict]) -> str:
    """Describe the complete structured scene identically for page and frame drawing."""
    words = ('zero', 'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight')
    camera = {'wide': 'wide establishing view', 'full_body': 'full-body view', 'cowboy': 'thigh-up view',
              'bust': 'waist-up view', 'close_up': 'close-up view', 'eye_level': 'eye-level camera',
              'above': 'camera from above', 'below': 'camera from below', 'dutch': 'tilted camera'}
    parts = [camera.get(t.strip(), t.strip().replace('_', ' ')) for t in panel['description'].split(',')
             if t.strip() and t.strip() not in {'1boy', '1girl', '2boys', '2girls', 'solo', 'couple', 'male focus', 'female focus'}]
    cast = ', '.join(actors[key]['name'] for key in panel['cast'])
    foreground = (f"Exactly {words[len(panel['cast'])]} foreground people: {cast}. Each appears once, with one head and one body"
                  if cast else 'Show only the scenery, without foreground people')
    from studio.comic import outfits

    wardrobe = '\n'.join(f"{actors[key]['name']}: {outfits.wearing(actors[key]['tags'], panel.get('outfits', {}).get(key))}."
                         for key in panel['cast'])
    if panel.get('prose'):
        # Danbooru tags first: the people counted, then the panel's own tags (its prompt as edited,
        # camera, location, lighting and time), then the prose (the person's rule, 2026-11-05).
        scene = f"{', '.join([*people_tags(panel['cast'], actors), *parts])}. {panel['prose']} {foreground}."
    else:
        scene = f"{', '.join(parts)}. {foreground}."
    return scene + (f'\nCharacter appearances for this frame (these outfits take precedence over sheet clothes and prose):\n{wardrobe}'
                    if wardrobe else '')


def people_tags(cast: list[str], actors: dict[str, dict]) -> list[str]:
    """Danbooru's count tags for a panel's cast (`1girl, 1boy`, `2girls`), from each lead's slot count
    and each extra's own count tag; `no humans` for none; [] when anyone's is unknown."""
    if not cast:
        return ['no humans']
    counts = {}
    for key in cast:
        own = actors[key].get('count') or next((t for t in identity.pieces(actors[key]['tags'])
                                                if t in ('1girl', '1boy', '1other')), None)
        if own is None:
            return []
        counts[own[1:]] = counts.get(own[1:], 0) + 1
    return [f"1{kind}" if n == 1 else f"{n}{kind}s" for kind, n in sorted(counts.items(), key=lambda c: c[0] != 'girl')]


def frame_structure(page) -> tuple[str, list[str]]:
    """The page's frames as the composition prompt reads them: its row/column structure in words
    and each frame's positional label (`TOP RIGHT PANEL`), in reading order. Review when the
    frames have no unambiguous recursive structure or it contradicts the panels' order."""
    from studio.comic import layouts

    # Match frame-outline ordering's border tolerance for slanted neighbouring frames.
    boxes = [(x+w*.02, y+h*.02, x+w*.98, y+h*.98) for x, y, w, h in (p.bounds for p in page.in_order())]
    words = ('zero', 'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight')
    positions = ('first', 'second', 'third', 'fourth', 'fifth', 'sixth', 'seventh', 'eighth')
    labels = {}
    traversal = []

    def describe(ids, axis=1, path=()):
        if len(ids) == 1:
            location = ' '.join(path) if path else 'single full-width'
            if len(path) == 1:
                location += ' full-width' if axis == 0 else ' full-height'
            labels[ids[0]] = f'{location} panel'.upper()
            traversal.extend(ids)
            return 'one panel'
        groups = layouts._cuts(ids, boxes, axis)
        if len(groups) == 1:
            axis = 1 - axis
            groups = layouts._cuts(ids, boxes, axis)
        if len(groups) == 1:
            raise Review('the accepted layout has no unambiguous recursive row/column structure')
        if axis == 0:
            groups.reverse()
        names = ({2: ('top', 'bottom'), 3: ('top', 'middle', 'bottom'),
                  4: ('top', 'upper middle', 'lower middle', 'bottom')}.get(len(groups), positions)
                 if axis else {2: ('right', 'left'), 3: ('right', 'centre', 'left')}.get(
                     len(groups), tuple(f'{p} from right' for p in positions)))
        children = [f'{name}: {describe(group, 1-axis, (*path, name))}' for name, group in zip(names, groups)]
        direction = 'rows from top to bottom' if axis else 'columns from right to left'
        return f"{words[len(groups)]} {direction} ({'; '.join(children)})"

    structure = describe(list(range(len(boxes))))
    if traversal != list(range(len(boxes))):
        raise Review('the accepted panel order contradicts its geometric reading path')
    return structure, [labels[i] for i in range(len(boxes))]


def composition_prompt(page, panels: list[dict], actors: dict[str, dict], style: str) -> str:
    """Compile the ordinary script into natural language; dialogue is never model lettering."""
    structure, labels = frame_structure(page)
    words = ('zero', 'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight')
    from studio.comic import outfits

    people = "\n".join(f"{actor['name']}: {outfits.wearing(actor['tags'], '')}." for actor in actors.values())
    scenes = []
    for label, panel in zip(labels, panels, strict=True):
        scenes.append(f"{label}: {scene_prompt(panel, actors)}")
    scenes = '\n'.join(scenes)
    monochrome = all(p['description'].startswith('monochrome, greyscale, ') for p in panels)
    colour = 'black-and-white' if monochrome else 'full-colour'
    return (
        f"A {colour} Japanese manga page. Read right to left, then down. Exactly {words[len(panels)].upper()} panels: {structure}. "
        "Thin black outer frames and clean white gutters; horizontal tier gutters are wider than vertical gutters. "
        "One scene per frame, no inner borders or additional panels. No duplicated people, extra heads or background bystanders. "
        "Detailed hand-drawn anime illustration. "
        f"Follow Picture 1's art style when present. Episode style: {style}.\n"
        f"The same characters appear throughout, preserving their distinct hair and relative heights:\n{people}\n"
        "Keep each frame's specified garment types and base colours recognizable under its lighting. "
        "Change clothes only as specified for that character in that frame; do not copy the reference picture's clothes over them.\n"
        f"Natural proportions, perspective, cast shadows, expressive relaxed gestures and believable weight.\n{scenes}\n"
        "Artwork only. No speech balloons, thought bubbles, captions, sound-effect lettering, written dialogue or text. "
        "Keep clear background space near the speakers for later lettering."
    )


# Danbooru's facial-expression tags. The correction carries those the tagger found on the composed
# person, so its acting survives the reference (live: smiles redrawn as the sheet's flat look).
EXPRESSIONS = frozenset({
    'smile', 'light_smile', 'grin', 'smirk', 'nervous_smile', 'laughing', 'open_mouth', 'closed_mouth',
    'parted_lips', 'teeth', 'clenched_teeth', 'pout', 'frown', 'closed_eyes', 'half-closed_eyes',
    'one_eye_closed', 'wide-eyed', 'raised_eyebrows', 'furrowed_brow', 'blush', 'light_blush',
    'full-face_blush', 'tears', 'crying', 'tearing_up', 'sweat', 'sweatdrop', 'surprised', 'angry',
    'sad', 'embarrassed', 'flustered', 'expressionless', 'shaded_face', ':d', ':o', ':<', ':3', '^_^'})


def expression(found, actor: dict) -> list[str]:
    """The expression tags found on a composed person that its identity does not already name."""
    own = identity.pieces(actor['tags'])
    return sorted(tag_text(t) for t in set(found) & EXPRESSIONS if t not in own)


def correction_prompt(style: str, actor: dict, description: str, cast: dict[str, dict], expressed=(), outfit=None) -> str:
    """Keep the actor's appearance, the composed expression and shared actions without repeating
    another lead's identity."""
    from studio.comic import outfits

    other = set().union(*(identity.pieces(a['tags']) for a in cast.values()))
    actions = [part.strip() for part in description.split(',')
               if part.strip() and not identity.pieces(part) & other
               and not (outfit is not None and outfits.clothing(part))
               and not any(word in part.lower() for word in ('1boy', '1girl', '2boys', '2girls', 'solo', 'male focus', 'female focus'))]
    text = ", ".join(part for part in (style, "solo", outfits.wearing(actor['tags'], outfit), ", ".join(expressed), ", ".join(actions)) if part)
    return prompts.finalise(text, 'monochrome' if description.startswith('monochrome, greyscale, ') else 'colour', 'render').positive
