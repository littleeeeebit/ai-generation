"""One grid image of results, for the user to look at: a row per artifact with its source, the
mask drawn over the source (magenta, as the editor shows it; SAM's click points as dots), each
control map, the original a face-detailed copy came from, the result, and the prompt and
settings written underneath. An upscale row adds the same centre crop of source and result, the
source enlarged by Lanczos, so the detail shows at grid size; a video shows its poster.

python tools/contact_sheet.py 28,30,32 --out sheet.png [--api http://127.0.0.1:8765] [--open]

It reads artifacts over the app's API, so run it against the backend that made them.
"""

import argparse
import io
import json
import os
import textwrap
import urllib.request
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

CELL = 384  # cell height, px
PAD = 12
OVERLAY = (214, 41, 181)  # DESIGN.md mask-overlay, oklch(0.65 0.26 330)
BG, FG, MUTED = (23, 23, 23), (250, 250, 250), (161, 161, 161)


def get(api: str, path: str):
    with urllib.request.urlopen(api + path, timeout=30) as r:
        data = r.read()
    return data if path.endswith(("/file", "/poster")) else json.loads(data)


def font(size: int):
    for name in ("malgun.ttf", "arial.ttf"):  # malgun covers Hangul in an idea
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def image(api: str, id: int) -> Image.Image:
    video = get(api, f"/artifacts/{id}")["kind"] == "video"
    return Image.open(io.BytesIO(get(api, f"/artifacts/{id}/{'poster' if video else 'file'}"))).convert("RGB")


def centre(im: Image.Image, frac: float, size: int) -> Image.Image:
    """The centre square, `frac` of the short side, resized to `size`."""
    s = min(im.size) * frac
    box = ((im.width - s) / 2, (im.height - s) / 2, (im.width + s) / 2, (im.height + s) / 2)
    return im.resize((size, size), Image.Resampling.LANCZOS, box=box)


def fit(im: Image.Image) -> Image.Image:
    return im.resize((round(im.width * CELL / im.height), CELL), Image.Resampling.LANCZOS)


def masked(api: str, source: Image.Image, mask_id: int) -> Image.Image:
    art = get(api, f"/artifacts/{mask_id}")
    m = image(api, mask_id).convert("L").resize(source.size, Image.Resampling.NEAREST)
    tint = Image.new("RGB", source.size, OVERLAY)
    out = Image.composite(Image.blend(source, tint, 0.5), source, m)
    if art["pipeline"] == "sam.mask":
        d = ImageDraw.Draw(out)
        r = max(6, source.width // 100)
        for p in json.loads(art["request_json"])["points"]:
            color = (80, 220, 120) if p["positive"] else (240, 80, 70)
            d.ellipse((p["x"] - r, p["y"] - r, p["x"] + r, p["y"] + r), fill=color, outline=BG, width=3)
    return out


def row(api: str, id: int) -> tuple[list[tuple[str, Image.Image]], list[str]]:
    art = get(api, f"/artifacts/{id}")
    req = json.loads(art["request_json"])
    pipeline = art["pipeline"]
    if pipeline == "upload":
        tags = [t["tag"] for t in get(api, f"/artifacts/{id}/tags")]
        return [(f"#{id} upload", image(api, id))], [
            f"#{id} upload · {req.get('filename') or 'pasted'} · WD tagger, {len(tags)} tags",
            "tags: " + ", ".join(tags),
        ]
    cells = []
    shown = {req.get("source"), req.get("mask"), req.get("reference")}
    if "source" in req:
        source = image(api, req["source"])
        cells.append((f"source #{req['source']}", source))
        if "mask" in req:
            cells.append((f"mask #{req['mask']} (magenta)", masked(api, source, req["mask"])))
    if "reference" in req:  # comic.colour_match: the panel whose colours the source takes
        cells.append((f"reference #{req['reference']}", image(api, req["reference"])))
    for c in req.get("controls") or []:
        cells.append((f"{c['type']} #{c['map']} · S {c['strength']} · {c['start']}–{c['end']}", image(api, c["map"])))
        shown.add(c["map"])
    for p in json.loads(art["parent_ids"] or "[]"):
        if p not in shown:  # the original a `detail_faces` copy was made from
            cells.append((f"original #{p}", image(api, p)))
    result = image(api, id)
    cells.append((f"result #{id}", result))
    if pipeline == "upscale.seedvr2":
        cells.append(("source, centre crop (Lanczos)", centre(source, 0.25, CELL)))
        cells.append(("result, centre crop", centre(result, 0.25, CELL)))
    keys = ["scale", "color_correction", "batch_size", "strength", "lllite_strength", "grow", "feather", "crop_factor", "megapixels", "steps", "cfg",
            "sampler", "scheduler", "seed"]
    settings = " · ".join(f"{k} {req[k]}" for k in keys if req.get(k) is not None)
    lines = [f"#{id} {pipeline} · {settings}", f"prompt: {req.get('prompt', '')}"]
    if "reference" in req:  # a colour match has no prompt of its own: write in both panels'
        lines[1:] = [f"{k} #{req[k]} prompt: {json.loads(get(api, f'/artifacts/{req[k]}')['request_json']).get('prompt', '')}"
                     for k in ("source", "reference")]
    if req.get("detail_faces"):
        lines.append("detail_faces: " + ", ".join(f"{k} {v}" for k, v in req["detail_faces"].items()))
    if req.get("face_prompt"):
        lines.append(f"face prompt: {req['face_prompt']}")
    return cells, lines


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("ids", help="comma-separated artifact ids, one row each")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--api", default="http://127.0.0.1:8765")
    ap.add_argument("--open", action="store_true", help="open the sheet in the default viewer")
    args = ap.parse_args()

    label_f, text_f = font(15), font(17)
    rows = []
    for i in args.ids.split(","):
        cells, lines = row(args.api, int(i))
        rows.append(([(label, fit(im)) for label, im in cells], lines))
    width = max(900, PAD + max(sum(im.width + PAD for _, im in cells) for cells, _ in rows))
    wrap = max(40, (width - 2 * PAD) // 9)
    blocks = []
    for cells, lines in rows:
        text = [ln for line in lines for ln in textwrap.wrap(line, wrap)]
        blocks.append((cells, text, CELL + 28 + len(text) * 24 + PAD * 2))
    sheet = Image.new("RGB", (width, sum(h for *_, h in blocks) + PAD), BG)
    d = ImageDraw.Draw(sheet)
    y = PAD
    for cells, text, h in blocks:
        x = PAD
        for label, im in cells:
            d.text((x, y), label, fill=MUTED, font=label_f)
            sheet.paste(im, (x, y + 22))
            x += im.width + PAD
        ty = y + 22 + CELL + 10
        for i, line in enumerate(text):
            d.text((PAD, ty + i * 24), line, fill=FG if i else MUTED, font=text_f)
        y += h
        d.line((PAD, y - PAD // 2, width - PAD, y - PAD // 2), fill=(60, 60, 60))
    sheet.save(args.out)
    print(f"{len(rows)} rows -> {args.out}")
    if args.open:
        os.startfile(args.out)  # the user's default image viewer


if __name__ == "__main__":
    main()
