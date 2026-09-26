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
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

from studio.comic.models import Page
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


def page_svg(page: Page, image: Callable[[int], bytes | None]) -> str:
    """`image(id)`: an artifact's PNG bytes, None when it is gone (the panel shows empty)."""
    body, dialogue, sfx_text = [], [], []
    for p in page.panels:
        x, y, w, h = p.box.x * W, p.box.y * H, p.box.w * W, p.box.h * H
        rect = f'x="{_num(x)}" y="{_num(y)}" width="{_num(w)}" height="{_num(h)}"'
        clip = f"clip-{p.id}"
        body.append(f'<clipPath id="{clip}"><rect {rect}/></clipPath>')
        data = image(p.image_id) if p.image_id is not None else None
        if data is None:
            body.append(f'<rect {rect} fill="#e5e5e5"/>')
        else:
            href = "data:image/png;base64," + base64.b64encode(data).decode("ascii")
            body.append(
                f'<image {rect} preserveAspectRatio="xMidYMid slice" clip-path="url(#{clip})" href="{href}"/>'
            )
        body.append(f'<rect {rect} fill="none" stroke="#000" stroke-width="{BORDER_PX}"/>')
    for b in page.bubbles:
        if not b.text.strip():
            continue
        cx, cy = (b.box.x + b.box.w / 2) * W, (b.box.y + b.box.h / 2) * H
        rx, ry = b.box.w * W / 2, b.box.h * H / 2
        body.append(
            f'<ellipse cx="{_num(cx)}" cy="{_num(cy)}" rx="{_num(rx)}" ry="{_num(ry)}" '
            f'fill="#fff" stroke="#000" stroke-width="4"/>'
        )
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
