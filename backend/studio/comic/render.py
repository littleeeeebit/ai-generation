"""The canonical page SVG, and the PNG made from it.

One SVG serves both sides: the editor shows it as an image and the export renders it with resvg.
It holds everything it needs as data (panel art as PNG data URIs, the fonts as @font-face data
URIs subset to the page's text), so neither side fetches anything. resvg ignores @font-face and
reads the same font files from disk instead; system fonts are never consulted, so a font missing
here shows up as missing text in the preview and the export alike, not as a substitute.

Text is placed explicitly (lettering: a tspan per font run, an x per character): no renderer
wraps or lays out. Panel art first, then SFX set behind the balloons, the balloons, the other SFX.

A monochrome panel's art is greyscaled here (phase 8), after every pass that made it: whatever
colour a render left in it never reaches the preview or an export.

Each panel's art fills its frame's bounding box (cover or contain about the focal point) and is
clipped to its polygon (phase 10); a render's size is the box's ratio within what t2i can make
(service._ratio), so a frame narrower than 1:4 shows a crop of it. The page is the trim: art on a
bleeding panel stops at the page edge.
"""

import base64
import io
from collections.abc import Callable, Collection
from functools import lru_cache
from xml.sax.saxutils import quoteattr

from studio.comic import lettering
from studio.comic.lettering import FONTS_DIR, H, Layout, W, num
from studio.comic.models import Crop, Page, Panel, edges, on_side


@lru_cache(maxsize=64)
def _subset(font_id: str, chars: str) -> str:
    """The font cut down to `chars`, as base64: a few KB instead of megabytes per preview.
    Glyph outlines and advances are copied, not re-derived, so layout matches the full file."""
    from fontTools import subset

    options = subset.Options()
    options.name_IDs = ["*"]
    options.notdef_outline = True
    font = subset.load_font(str(FONTS_DIR / lettering.manifest()[font_id]["file"]), options)
    sub = subset.Subsetter(options)
    sub.populate(text=chars)
    sub.subset(font)
    buf = io.BytesIO()
    font.save(buf)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def data_uri(data: bytes) -> str:
    return "data:image/png;base64," + base64.b64encode(data).decode("ascii")


def font_face(layouts: list[Layout], src: Callable[[str, str], str] | None = None) -> str:
    """@font-face rules for the characters each font draws on the page. `src(font_id, chars)`: the
    rule's url() target (the layered package's relative font file); a subset data URI otherwise."""
    chars: dict[str, set[str]] = {}
    for lay in layouts:
        for text in lay.lines:
            for fid, advances in lettering.runs(text, lay.font_id):
                chars.setdefault(fid, set()).update(text[: len(advances)])
                text = text[len(advances) :]
    rules = []
    for fid, cs in sorted(chars.items()):
        kind = "otf" if lettering.manifest()[fid]["file"].endswith(".otf") else "ttf"
        url = src(fid, "".join(sorted(cs))) if src else f"data:font/{kind};base64,{_subset(fid, ''.join(sorted(cs)))}"
        rules.append(f"@font-face{{font-family:{quoteattr(lettering.font(fid).family)};src:url({url})}}")
    return "".join(rules)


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


@lru_cache(maxsize=32)
def greyscale(data: bytes) -> bytes:
    """An image as greyscale PNG (ITU-R 601 luma, as PIL's L), its alpha kept: drawn, every pixel
    has equal red, green and blue. The same bytes give the same bytes."""
    from PIL import Image

    with Image.open(io.BytesIO(data)) as im:
        grey = im.convert("LA" if "A" in im.getbands() else "L")
    buf = io.BytesIO()
    grey.save(buf, "PNG")
    return buf.getvalue()


def outline(p: Panel) -> str:
    """The frame's stroke: none when borderless; the edges on its bleed sides left out, since a
    bleeding edge is the page's own and the art runs off it."""
    if not p.border.enabled:
        return ""
    stroke = f'fill="none" stroke="#000" stroke-width="{num(p.border.width)}"'
    pts = [(num(x * W), num(y * H)) for x, y in p.polygon]
    bled = [any(on_side(a, b, s) for s in p.bleed_edges) for a, b in edges(p.polygon)]
    if not any(bled):
        return f'<polygon points="{" ".join(f"{x},{y}" for x, y in pts)}" {stroke}/>'
    n = len(pts)
    start = bled.index(True) + 1  # walk from just after a bleeding edge, so every run is whole
    d, pen = [], False
    for k in range(n):
        i = (start + k) % n
        if bled[i]:
            pen = False
            continue
        if not pen:
            d.append(f"M{pts[i][0]},{pts[i][1]}")
            pen = True
        d.append(f"L{pts[(i + 1) % n][0]},{pts[(i + 1) % n][1]}")
    return f'<path d="{" ".join(d)}" stroke-linejoin="miter" {stroke}/>'


def page_svg(page: Page, image: Callable[[int], bytes | None], layouts: dict[str, Layout] | None = None,
             grey: Collection = frozenset(), href: Callable[[bytes], str] = data_uri,
             font_src: Callable[[str, str], str] | None = None) -> str:
    """`image(id)`: an artifact's PNG bytes, None when it is gone (the panel shows empty).
    Panels are drawn in their reading order, each clipped to its frame; the art of those in `grey`
    (panel ids: the monochrome ones) greyscaled. `layouts`: the page's lettering when the caller
    already has it (the preview returns it too), laid out here otherwise. `href(png)` and
    `font_src`: where an image and a font are referenced from (phase 22's layered SVG points at
    packaged files); embedded as data URIs otherwise."""
    from PIL import Image

    body = []
    for p in page.in_order():
        points = f'points="{" ".join(f"{num(x * W)},{num(y * H)}" for x, y in p.polygon)}"'
        clip = f"clip-{p.id}"
        body.append(f'<clipPath id="{clip}"><polygon {points}/></clipPath>')
        data = image(p.image_id) if p.image_id is not None else None
        if data is not None and p.id in grey:
            data = greyscale(data)
        if data is None:
            body.append(f'<polygon {points} fill="#e5e5e5"/>')
        else:
            x, y, w, h = p.bounds
            with Image.open(io.BytesIO(data)) as im:  # reads the header only
                ix, iy, iw, ih = placement((x * W, y * H, w * W, h * H), im.size, p.crop)
            ref = href(data)
            body.append(
                f'<image x="{num(ix)}" y="{num(iy)}" width="{num(iw)}" height="{num(ih)}" '
                f'preserveAspectRatio="none" clip-path="url(#{clip})" href="{ref}"/>'
            )
            for b in page.bubbles:
                g = b.generated
                if b.mode != "generated" or g is None or g.detection == "fallback_vector" or g.source_id != p.image_id:
                    continue
                if not any(line.id == b.line_id for line in p.lines):
                    continue
                art, mask = image(g.art_id), image(g.mask_id)
                if art is None or mask is None:
                    continue
                with Image.open(io.BytesIO(art)) as im:
                    layer = im.convert("RGBA")
                with Image.open(io.BytesIO(mask)) as im:
                    # The saved composite already has feathered edges; alpha only selects its ROI.
                    layer.putalpha(im.convert("L").point(lambda v: 255 if v else 0))
                buf = io.BytesIO()
                layer.save(buf, "PNG")
                data = greyscale(buf.getvalue()) if p.id in grey else buf.getvalue()
                ref = href(data)
                body.append(f'<image data-balloon-art="{b.id}" x="{num(ix)}" y="{num(iy)}" width="{num(iw)}" '
                            f'height="{num(ih)}" preserveAspectRatio="none" clip-path="url(#{clip})" href="{ref}"/>')
        body.append(outline(p))
    layouts = lettering.page(page) if layouts is None else layouts
    bubbles = [f'<g data-id="{b.id}">{lettering.bubble_svg(layouts[str(b.id)])}</g>' for b in page.bubbles if str(b.id) in layouts]
    sfx = {s.behind_bubbles: [] for s in page.sfx}
    for s in page.sfx:
        if str(s.id) in layouts:
            sfx[s.behind_bubbles].append(f'<g data-id="{s.id}">{lettering.sfx_svg(layouts[str(s.id)], s)}</g>')
    body += sfx.get(True, []) + bubbles + sfx.get(False, [])
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">'
        f"<style>{font_face(list(layouts.values()), font_src)}</style>"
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
            font_files=lettering.font_files(),
            text_rendering="geometric_precision",
        )
    )
