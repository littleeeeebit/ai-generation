"""The canonical page SVG, and the PNG made from it.

One SVG serves both sides: the editor shows it as an image and the export renders it with resvg.
It holds everything it needs as data (panel art as PNG data URIs, the font as @font-face data
URIs subset to the page's text), so neither side fetches anything. resvg ignores @font-face and
reads the same font files from disk instead; system fonts are never consulted, so a font missing
here shows up as missing text in the preview and the export alike, not as a substitute.

Text is placed explicitly (one <text> per line, an x per character): no renderer wraps or lays out.
"""

import base64
import io
import math
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

from studio.comic.models import Bubble, Crop, Page
from studio.settings import REPO_ROOT

W, H = 1702, 2400  # B5 ratio 1:1.41 at 2400 px tall: round(2400 / 1.41)
FONTS_DIR = REPO_ROOT / "assets" / "comic" / "fonts"
FAMILY = "Noto Sans KR"
FONTS = {400: "NotoSansKR-Regular.otf", 700: "NotoSansKR-Bold.otf"}
LINE_PX = 38  # dialogue size in output pixels (phase 3 fits it to the bubble)
LEADING = 1.3
# From the baseline to the middle of a Hangul syllable, in em: centres a line on its slot.
MID_EM = 0.36
BORDER_PX = 6
TAIL_HALF = 0.22  # half the tail's base, as an angle on the bubble's ellipse (radians)
SFX_STROKE = 0.14  # outline width per em


def font_files() -> list[Path]:
    return [FONTS_DIR / f for f in FONTS.values()]


@lru_cache(maxsize=64)
def _subset(weight: int, chars: str) -> str:
    """The font cut down to `chars`, as a base64 OTF: a few KB instead of 4.6 MB per preview.
    Glyph outlines and advances are copied, not re-derived, so layout matches the full file."""
    from fontTools import subset

    options = subset.Options()
    options.name_IDs = ["*"]
    options.notdef_outline = True
    font = subset.load_font(str(FONTS_DIR / FONTS[weight]), options)
    sub = subset.Subsetter(options)
    sub.populate(text=chars)
    sub.subset(font)
    buf = io.BytesIO()
    font.save(buf)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def font_face(texts: dict[int, str]) -> str:
    """@font-face rules for the characters each weight draws."""
    rules = []
    for weight, text in texts.items():
        chars = "".join(sorted(set(text) - {"\n"}))
        if chars:
            src = f"url(data:font/otf;base64,{_subset(weight, chars)}) format('opentype')"
            rules.append(f"@font-face{{font-family:'{FAMILY}';font-weight:{weight};src:{src}}}")
    return "".join(rules)


def _num(v: float) -> str:
    return f"{v:.2f}".rstrip("0").rstrip(".")


@lru_cache(maxsize=2)
def _metrics(weight: int) -> tuple[dict[int, int], float]:
    """Code point -> advance in font units, and units per em."""
    from fontTools.ttLib import TTFont

    font = TTFont(str(FONTS_DIR / FONTS[weight]), lazy=True)
    hmtx, notdef = font["hmtx"], font["hmtx"][".notdef"][0]
    adv = {cp: hmtx[name][0] for cp, name in font.getBestCmap().items()}
    adv[-1] = notdef
    return adv, font["head"].unitsPerEm


def _text(s: str, cx: float, y: float, px: float, weight: int, attrs: str) -> str:
    """One line centred on `cx`, every character at an x of its own from the font's advances.
    Browsers round or hint advances differently from resvg (3 px over a 12-character line at
    38 px, measured); explicit positions leave them only the glyphs' rasterisation to differ on."""
    adv, upm = _metrics(weight)
    widths = [adv.get(ord(c), adv[-1]) * px / upm for c in s]
    x, xs = cx - sum(widths) / 2, []
    for w in widths:
        xs.append(_num(x))
        x += w
    return (
        f'<text x="{" ".join(xs)}" y="{_num(y)}" font-size="{_num(px)}" font-weight="{weight}" {attrs}>'
        f"{escape(s)}</text>"
    )


def placement(frame: tuple[float, float, float, float], size: tuple[int, int], crop: Crop) -> tuple[float, ...]:
    """Where an image of `size` goes in a frame (x, y, w, h, all px), scaled to cover or to fit
    it. Along an axis where the image overflows (cover), the focal point is moved to the frame's
    centre as far as the frame stays covered. Where it has room to spare (contain), the focal
    point divides the spare room, as CSS object-position: 0 puts the image at the start, 1 at the
    end. Either way a focal point at 0 shows the start of the image and 1 its end."""
    x, y, w, h = frame
    iw, ih = size
    s = (max if crop.mode == "cover" else min)(w / iw, h / ih)
    dw, dh = iw * s, ih * s

    def axis(start: float, span: float, drawn: float, focal: float) -> float:
        if drawn <= span:
            return start + (span - drawn) * focal
        return start + min(max(span / 2 - focal * drawn, span - drawn), 0.0)

    return axis(x, w, dw, crop.focal[0]), axis(y, h, dh, crop.focal[1]), dw, dh


def _bubble(b: Bubble) -> str:
    """The balloon's outline: its ellipse, or with a tail, one path of the ellipse's long arc
    and the two edges out to the tip (a tip inside the ellipse draws no tail)."""
    cx, cy = (b.box.x + b.box.w / 2) * W, (b.box.y + b.box.h / 2) * H
    rx, ry = b.box.w * W / 2, b.box.h * H / 2
    paint = 'fill="#fff" stroke="#000" stroke-width="4" stroke-linejoin="round"'
    tip = None if b.tail is None else (b.tail[0] * W, b.tail[1] * H)
    if tip is None or ((tip[0] - cx) / rx) ** 2 + ((tip[1] - cy) / ry) ** 2 <= 1:
        return f'<ellipse cx="{_num(cx)}" cy="{_num(cy)}" rx="{_num(rx)}" ry="{_num(ry)}" {paint}/>'
    t = math.atan2((tip[1] - cy) / ry, (tip[0] - cx) / rx)  # the tip's angle on the ellipse
    ax, ay = cx + rx * math.cos(t + TAIL_HALF), cy + ry * math.sin(t + TAIL_HALF)
    bx, by = cx + rx * math.cos(t - TAIL_HALF), cy + ry * math.sin(t - TAIL_HALF)
    d = (
        f"M{_num(ax)} {_num(ay)} A{_num(rx)} {_num(ry)} 0 1 1 {_num(bx)} {_num(by)} "
        f"L{_num(tip[0])} {_num(tip[1])} Z"
    )
    return f'<path d="{d}" {paint}/>'


def page_svg(page: Page, image: Callable[[int], bytes | None]) -> str:
    """`image(id)`: an artifact's PNG bytes, None when it is gone (the panel shows empty).
    Panels are drawn in their reading order, each clipped to its frame."""
    from PIL import Image

    body, dialogue, sfx_text = [], [], []
    for p in page.in_order():
        points = f'points="{" ".join(f"{_num(x * W)},{_num(y * H)}" for x, y in p.polygon)}"'
        clip = f"clip-{p.id}"
        body.append(f'<clipPath id="{clip}"><polygon {points}/></clipPath>')
        data = image(p.image_id) if p.image_id is not None else None
        if data is None:
            body.append(f'<polygon {points} fill="#e5e5e5"/>')
        else:
            x, y, w, h = p.bounds
            with Image.open(io.BytesIO(data)) as im:  # reads the header only
                ix, iy, iw, ih = placement((x * W, y * H, w * W, h * H), im.size, p.crop)
            href = "data:image/png;base64," + base64.b64encode(data).decode("ascii")
            body.append(
                f'<image x="{_num(ix)}" y="{_num(iy)}" width="{_num(iw)}" height="{_num(ih)}" '
                f'preserveAspectRatio="none" clip-path="url(#{clip})" href="{href}"/>'
            )
        body.append(f'<polygon {points} fill="none" stroke="#000" stroke-width="{BORDER_PX}"/>')
    for b in page.bubbles:
        if not b.text.strip():
            continue
        cx, cy = (b.box.x + b.box.w / 2) * W, (b.box.y + b.box.h / 2) * H
        body.append(_bubble(b))
        lines = b.text.split("\n")
        for i, line in enumerate(lines):
            base = cy + (i - (len(lines) - 1) / 2) * LINE_PX * LEADING + MID_EM * LINE_PX
            body.append(_text(line, cx, base, LINE_PX, 400, 'fill="#000"'))
        dialogue.append(b.text)
    for s in page.sfx:
        if not s.text.strip():
            continue
        x, y = s.x * W, s.y * H
        attrs = (
            f'fill="#fff" stroke="#000" stroke-width="{_num(s.size * SFX_STROKE)}" stroke-linejoin="round" '
            f'paint-order="stroke" transform="rotate({_num(s.rotation)} {_num(x)} {_num(y)})"'
        )
        body.append(_text(s.text, x, y + MID_EM * s.size, s.size, 700, attrs))
        sfx_text.append(s.text)
    style = font_face({400: "".join(dialogue), 700: "".join(sfx_text)})
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
        f'font-family={quoteattr(FAMILY)}>'
        f"<style>{style}</style>"
        f'<rect width="{W}" height="{H}" fill="#fff"/>'
        + "".join(body)
        + "</svg>"
    )


def page_png(svg: str) -> bytes:
    """The SVG at W × H as PNG, with the bundled fonts only."""
    import resvg_py

    return bytes(
        resvg_py.svg_to_bytes(
            svg_string=svg,
            width=W,
            height=H,
            skip_system_fonts=True,
            font_files=[str(f) for f in font_files()],
            text_rendering="geometric_precision",
        )
    )
