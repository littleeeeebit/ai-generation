"""MOSS 4: a page as one MOSS-Image JSON layout (docs/plans/moss/4-page-layout.md).

Geometry. One similarity transform T maps the page (1702 × 2400, lettering.W × H) onto the MOSS
canvas: the largest scale `s` that fits the page under CAP, the canvas the multiples of 16 just
enclosing the scaled page (never over CAP, which is a multiple of 16), the page centred in it.
Every stage keeps page coordinates; only the render leaves through T and its image comes back
through T⁻¹ (comic.page_cut cuts each frame's box out of the image scaled by 1/s).

The model-facing layout is the official MOSS-Image one (USERGUIDE.md, "Layout Prompts"; the
prompt enhancer's compile_prompt.py): `summary` and a flat `items` list, boxes in `yxyx`,
`abs_centralized`. `compile` converts a draft of canvas-pixel xyxy boxes as that compiler does:
left and top floored, right and bottom ceiled, then W // 2 and H // 2 subtracted.

Items. Each panel in reading order is an `object` "panel frame" at its polygon's box. Its people
(its scene's staging, right to left, then anyone of its cast left unstaged) stand in equal columns
of the panel, the first on the right; each one's head box comes from the panel's shot (HEAD: where
the head's top is and how tall it is, as fractions of the panel's height; HEAD_ASPECT its width),
its body box runs down from it BODY heads (head included), cut at the panel's bottom. A lead is a
`character` item captioned with its sheet's tags, an extra with its own. Those boxes make a
synthetic detection record per panel (faces and bodies, as comic.bubbles records them), with each
person anchored at their head, and the phase-19 energy (bubbles.place) chooses each sound's centre,
size and turn on it; a written sound is a `text` item, its Korean text verbatim, at its turned
footprint. There are no balloons: MOSS drew them beside their boxes, lettered garbled text into
them or left them out, so the dialogue's balloons are vector, placed on the cut panels by the bubble
stage, and the prompt asks for none (NEGATIVE, the summary). The stored balloons, anchors and sound
positions are ignored (every sound is placed afresh), so the layout is a function of the script,
the frames and the sheets alone and writing a render's sound places back stales nothing.
"""

import hashlib
import json
import math
from dataclasses import dataclass

from studio.comic import bubbles, prompts, staging
from studio.comic.lettering import H, W
from studio.comic.models import Crop, Page, Panel, Script
from studio.engine.prompt import unescape

CAP = (1024, 1440)  # the canvas's largest sides (1.4 MP: MOSS's 1–2 MP range, inside the 10 GB card's headroom)
PAGE = (W, H)
LABELS = ("object", "character", "text")
CANVASES = ("single", "multi_panel", "collage")
# Per shot: where a head's top sits and how tall the head is, as fractions of the panel's height,
# and how many head heights the body box runs (the head included). A close-up's head fills most of
# the panel; a wide shot's people stand small in its lower half.
HEAD = {
    "close_up": (0.12, 0.55),
    "bust": (0.12, 0.32),
    "cowboy": (0.10, 0.18),
    "full_body": (0.08, 0.11),
    "wide": (0.40, 0.07),
}
BODY = {"close_up": 1.6, "bust": 3.0, "cowboy": 5.0, "full_body": 7.6, "wide": 7.6}
DEFAULT_SHOT = "cowboy"  # a panel the script gave no shot
HEAD_ASPECT = 0.8  # a head box's width to its height, at most COLUMN_FILL of its column
COLUMN_FILL = 0.8
INSET = 0.04  # of a column's width, left on each side of a body box
# A frame is one scene: from the scaffold MOSS kept the frames but split the large ones into panels
# of their own, and drew balloons of its own (the live run, docs/plans/moss/4-page-layout.md).
FRAME_CAPTION = "Manga panel frame with a thin black border, one single scene filling the whole frame, no inner panel borders"
# The negative tags the MOSS-Image user guide recommends as tested and effective, without its
# `nsfw` (the person's choice, 2026-11-05). Every comic MOSS drawing starts its negative with them.
BASELINE = "worst quality, bad anatomy, watermark, jpeg artifact"
# Live: given the episode style "@wagashi \(dagashiya\)", MOSS signed a frame with an @handle.
NEGATIVE = (f"{BASELINE}, signature, artist name, speech balloon, speech bubble, dialogue text, "
            "panel inside a panel, extra panel borders, split panel")


def negative(*parts: str) -> str:
    """Comma-joined negative tags in first-seen order, each once."""
    tags = (t.strip() for part in parts for t in part.split(","))
    return ", ".join(dict.fromkeys(t for t in tags if t))
SFX_CAPTION = "Bold hand-drawn Korean manga sound effect lettering, {fill} letters with a thick {stroke} outline"
COLOURS = {"#ffffff": "white", "#000000": "black"}
# Of a sound's box, the most that may lie outside its frame: the frame's cut keeps only the frame's
# box, so what the model draws past it is lost (the outline's width is allowed).
OUTSIDE = 0.03


# --- geometry -------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Transform:
    """x' = s·x + ox, y' = s·y + oy: page pixels to canvas pixels."""

    s: float
    ox: float
    oy: float
    width: int
    height: int

    def to_canvas(self, x: float, y: float) -> tuple[float, float]:
        return self.s * x + self.ox, self.s * y + self.oy

    def to_page(self, u: float, v: float) -> tuple[float, float]:
        return (u - self.ox) / self.s, (v - self.oy) / self.s

    def box_to_canvas(self, b) -> tuple[float, float, float, float]:
        return (*self.to_canvas(b[0], b[1]), *self.to_canvas(b[2], b[3]))

    def box_to_page(self, b) -> tuple[float, float, float, float]:
        return (*self.to_page(b[0], b[1]), *self.to_page(b[2], b[3]))

    @property
    def scaled(self) -> tuple[int, int]:
        """The canvas at 1/s: the size the page image is brought back to before it is cut (2400 tall)."""
        return round(self.width / self.s), round(self.height / self.s)

    def cut(self, b) -> tuple[int, int, int, int]:
        """A page-pixel box in the canvas scaled by 1/s (whole pixels): where comic.page_cut cuts it."""
        x0, y0, x1, y1 = self.box_to_canvas(b)
        return round(x0 / self.s), round(y0 / self.s), round(x1 / self.s), round(y1 / self.s)


def _ceil16(v: float) -> int:
    return math.ceil(round(v, 9) / 16) * 16


def transform(page: tuple[int, int] = PAGE, cap: tuple[int, int] = CAP) -> Transform:
    """T for a page of `page` pixels under `cap` (both sides of cap multiples of 16)."""
    s = min(cap[0] / page[0], cap[1] / page[1])
    w, h = _ceil16(page[0] * s), _ceil16(page[1] * s)
    return Transform(s, (w - page[0] * s) / 2, (h - page[1] * s) / 2, w, h)


def centred(box, width: int, height: int) -> list[int]:
    """An xyxy canvas box as the model reads it: enclosed in whole pixels (floor, ceil), less the
    centre, in yxyx. ValueError outside the canvas or empty at that precision."""
    x0, y0, x1, y1 = box
    if not (0 <= x0 < x1 <= width and 0 <= y0 < y1 <= height):
        raise ValueError(f"the box {[round(v, 2) for v in box]} is not inside the {width}×{height} canvas")
    out = [math.floor(round(y0, 9)) - height // 2, math.floor(round(x0, 9)) - width // 2,
           math.ceil(round(y1, 9)) - height // 2, math.ceil(round(x1, 9)) - width // 2]  # fmt: skip
    if out[0] >= out[2] or out[1] >= out[3]:
        raise ValueError(f"the box {list(box)} is empty at whole pixels")
    return out


def compile(draft: dict) -> str:
    """A draft ({width, height, summary, items: [{label, caption, bbox xyxy canvas px, text?}]}) as
    the one line of JSON MOSS reads: the official compiler's checks and conversion."""
    width, height = draft["width"], draft["height"]
    if not all(type(v) is int and v > 0 and v % 16 == 0 for v in (width, height)):
        raise ValueError("the canvas sides must be positive multiples of 16")
    summary = draft["summary"]
    if not summary.get("caption", "").strip() or summary.get("canvas", "single") not in CANVASES:
        raise ValueError("the summary needs a caption and a canvas of single, multi_panel or collage")
    items = []
    for i, it in enumerate(draft["items"]):
        if it["label"] not in LABELS or not it["caption"].strip() or (it["label"] == "text" and not it.get("text", "").strip()):
            raise ValueError(f"item {i}: a label of {', '.join(LABELS)}, a caption, and text for a text item")
        items.append({k: centred(v, width, height) if k == "bbox" else v for k, v in it.items()})
    if not items:
        raise ValueError("a layout has at least one item")
    out = {"summary": summary, "items": items, "bbox_coord_space": "abs_centralized", "bbox_format": "yxyx"}
    return json.dumps(out, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


# --- people -------------------------------------------------------------------------------------


Rect = tuple[float, float, float, float]  # x0, y0, x1, y1, page px


def frame_box(p: Panel) -> Rect:
    x, y, w, h = p.bounds
    return x * W, y * H, (x + w) * W, (y + h) * H


def people(p: Panel, sc: Script, ps: list[Page]) -> list[str]:
    """Who the panel draws, right to left: its scene's staging (staging.of) of its cast, then the rest of its cast."""
    scene = next((s for s in sc.scenes if s.id == p.scene_id), None)
    order = staging.of(scene, [q for page in ps for q in page.in_order() if q.scene_id == p.scene_id]) if scene else []
    staged = [r for r in order if r in p.cast()]
    return staged + [r for r in p.cast() if r not in staged]


def figures(p: Panel, refs: list[str]) -> dict[str, tuple[Rect, Rect]]:
    """Each person's head and body box (page px): equal columns, the first on the right."""
    x0, y0, x1, y1 = frame_box(p)
    fw, fh = x1 - x0, y1 - y0
    top, head = HEAD[p.shot or DEFAULT_SHOT]
    body = BODY[p.shot or DEFAULT_SHOT]
    out = {}
    n = len(refs)
    for k, ref in enumerate(refs):
        cr, cw = x1 - k * fw / n, fw / n
        hh = min(head * fh, COLUMN_FILL * cw / HEAD_ASPECT)
        cx, hy = cr - cw / 2, y0 + top * fh
        hw = hh * HEAD_ASPECT
        face = (cx - hw / 2, hy, cx + hw / 2, hy + hh)
        out[ref] = face, (cr - cw * (1 - INSET), hy, cr - cw * INSET, min(y1, hy + body * hh))
    return out


def _fraction(r: Rect, f: Rect) -> list[float]:
    w, h = f[2] - f[0], f[3] - f[1]
    return [round(min(max(v, 0.0), 1.0), 5) for v in ((r[0] - f[0]) / w, (r[1] - f[1]) / h, (r[2] - f[0]) / w, (r[3] - f[1]) / h)]


def synthetic(p: Panel, figs: dict[str, tuple[Rect, Rect]]) -> dict:
    """A detection record (bubbles.detect's) of the assigned boxes, the frame's box as the art."""
    f = frame_box(p)
    size = [round(f[2] - f[0]), round(f[3] - f[1])]
    return {"size": size, "errors": {}, "synthetic": True,
            "faces": [{"box": _fraction(face, f), "score": 1.0} for face, _ in figs.values()],
            "bodies": [{"box": _fraction(body, f), "score": 1.0} for _, body in figs.values()]}  # fmt: skip


def heads(p: Panel, figs: dict[str, tuple[Rect, Rect]]) -> dict[str, tuple[float, float]]:
    """Each person's anchor at their head's centre, a fraction of the art (staging proposals): a
    speaker's balloon is drawn toward it, a sound toward its maker's body."""
    f = frame_box(p)
    fw, fh = f[2] - f[0], f[3] - f[1]
    return {ref: (round(((face[0] + face[2]) / 2 - f[0]) / fw, 5), round(((face[1] + face[3]) / 2 - f[1]) / fh, 5))
            for ref, (face, _) in figs.items()}  # fmt: skip


def blank(page: Page) -> Page:
    """The page as the layout places it: each panel's art its frame's box (cover, centred), no
    anchors or protected regions; no balloons (they are vector, placed on the cuts by the bubble
    stage); every sound unlocked at its panel's centre at the default size and outline (dropped
    when it sits in no panel)."""
    page = page.model_copy(deep=True)
    homes = {s.id: bubbles.home(page, s) for s in page.sfx}
    for p in page.panels:
        x0, y0, x1, y1 = frame_box(p)
        p.image_id, p.render_size, p.crop = 0, (round(x1 - x0), round(y1 - y0)), Crop()
        p.anchors, p.protected, p.mirror = [], [], False
    page.bubbles = []
    sounds = []
    for s in page.sfx:
        if (h := homes[s.id]) is None:
            continue
        x, y, w, hh = h.bounds
        sounds.append(s.model_copy(update={"x": x + w / 2, "y": y + hh / 2, "position_locked": False, "font_px": 120,
                                           "stroke_px": 17.0, "rotation": -12.0}))  # fmt: skip
    page.sfx = sounds
    return page


# --- the layout ---------------------------------------------------------------------------------


@dataclass
class Layout:
    """A page's layout: the draft and its compiled prompt, what each item is (`roles`), and the page
    as placed (its sounds where the layout put them)."""

    t: Transform
    draft: dict
    roles: list[dict]
    prompt: str
    placed: Page


def _clean(text: str, mono: bool) -> str:
    """Tags as plain caption text: no weight escapes or backslashes (the prompt is JSON), colour
    words taken out in monochrome (phase 8)."""
    text = unescape(text).replace("\\", "")
    return prompts._strip(text, []) if mono else text


def _clip(r: Rect) -> Rect:
    return max(0.0, r[0]), max(0.0, r[1]), min(float(W), r[2]), min(float(H), r[3])


def panel_caption(p: Panel, sc: Script, mono: bool, style_tags: str = "") -> str:
    r = prompts.resolve(p, sc)
    camera = ", ".join(t for t in (prompts.SHOTS.get(p.shot or ""), prompts.ANGLES.get(p.angle or "")) if t)
    scene = [r.scene.lighting_tags, r.scene.time_tags] if r.scene else []
    content = prompts.join(p.prompt, style_tags, camera, r.location.tags if r.location else "", *scene)
    content = _clean(content, mono).strip(", ")
    return f"{FRAME_CAPTION}" + (f". Inside the panel: {content}" if content else "")


def summary(page: Page, mono: bool) -> dict:
    n = len(page.panels)
    look = "black-and-white manga page with screentone shading" if mono else "full-colour anime manga page"
    caption = (f"A {look} of exactly {n} panel{'s' * (n != 1)} read right to left and top to bottom, white gutters between "
               "the panel frames, hand-lettered Korean sound effects, and no speech balloons or dialogue text.")  # fmt: skip
    return {"meta": ["manga", "comic page"], "canvas": "multi_panel", "caption": caption}


def build(page: Page, sc: Script, mono_panels: set, ps: list[Page], t: Transform | None = None, style_tags: str = "") -> Layout:
    """The page's layout (module docstring). `mono_panels`: the ids of its monochrome panels."""
    t = t or transform()
    placing = blank(page)
    sheets = sc.sheets.characters
    extras = {f"extra:{e.id}": e.tags for e in sc.extras}
    figs = {p.id: figures(p, people(p, sc, ps)) for p in placing.panels}
    recs = {str(p.id): synthetic(p, figs[p.id]) for p in placing.panels}
    staged = {str(p.id): heads(p, figs[p.id]) for p in placing.panels}
    placed, _ = bubbles.place(placing, recs, {}, staged, OUTSIDE)
    mono = all(p.id in mono_panels for p in page.panels)
    items, roles = [], []

    def add(label: str, caption: str, box: Rect, role: dict, text: str | None = None) -> None:
        items.append({"label": label, "caption": caption, "bbox": list(t.box_to_canvas(_clip(box))), **({"text": text} if text else {})})
        roles.append(role)

    for p in placed.in_order():
        add("object", panel_caption(p, sc, p.id in mono_panels, style_tags), frame_box(p), {"kind": "panel", "id": str(p.id)})
    for p in placed.in_order():
        pm = p.id in mono_panels
        for ref, (_, body) in figs[p.id].items():
            tags = sheets[int(ref[5:])].tags if ref.startswith("lead:") and int(ref[5:]) in sheets else extras.get(ref, "")
            if tags.strip():
                add("character", _clean(tags, pm), body, {"kind": "character", "id": ref, "panel": str(p.id)})
        for s in placed.sfx:
            if s.text.strip() and bubbles.home(placed, s) is p:
                cap = SFX_CAPTION.format(fill=COLOURS.get(s.fill.lower(), s.fill), stroke=COLOURS.get(s.stroke.lower(), s.stroke))
                add("text", f"{cap}, tilted {round(s.rotation)} degrees", bubbles.sound_footprint(s),
                    {"kind": "sfx", "id": str(s.id), "panel": str(p.id)}, s.text)
    draft = {"width": t.width, "height": t.height, "summary": summary(page, mono), "items": items}
    return Layout(t, draft, roles, compile(draft), placed)


# --- caching ------------------------------------------------------------------------------------

_CACHE: dict[str, Layout] = {}
CACHED = 64


def key(page: Page, sc: Script, mono_panels: set, ps: list[Page], style_tags: str = "") -> str:
    """What build reads, hashed: the page, the people order of each of its panels, the sheet and extra tags, the scenes."""
    data = {"page": blank(page).model_dump(mode="json"), "people": {str(p.id): people(p, sc, ps) for p in page.panels},
            "sheets": {i: s.tags for i, s in sc.sheets.characters.items()}, "locations": {i: s.tags for i, s in sc.sheets.locations.items()},
            "extras": {str(e.id): e.tags for e in sc.extras}, "scenes": [s.model_dump(mode="json") for s in sc.scenes],
            "mono": sorted(str(i) for i in mono_panels), "style_tags": style_tags, "t": [CAP, PAGE]}  # fmt: skip
    return hashlib.sha256(json.dumps(data, sort_keys=True, default=str).encode()).hexdigest()


def cached(page: Page, sc: Script, mono_panels: set, ps: list[Page], style_tags: str = "") -> Layout:
    """build, kept for the latest CACHED page inputs (a view hashes every panel of the page)."""
    k = key(page, sc, mono_panels, ps, style_tags)
    if k not in _CACHE:
        if len(_CACHE) >= CACHED:
            _CACHE.pop(next(iter(_CACHE)))
        _CACHE[k] = build(page, sc, mono_panels, ps, style_tags=style_tags)
    return _CACHE[k]
