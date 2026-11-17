"""One grid image of results, for the user to look at: a row per artifact with its source, the
mask drawn over the source (magenta, as the editor shows it; SAM's click points as dots), each
control map, the original a face-detailed copy came from, the result, and the prompt and
settings written underneath (an expanded image adds its idea, adherence and missed tags). An upscale row adds the same centre crop of source and result, the
source enlarged by Lanczos, so the detail shows at grid size; a video shows its poster.
`--comic EPISODE` adds a row per page of a comic episode: each panel's art with what its balloons
avoid drawn over it, the page's latest export, and every line with its placement written in.

python tools/contact_sheet.py 28,30,32 --out sheet.png [--api http://127.0.0.1:8765] [--open]
python tools/contact_sheet.py --comic <episode id> --out sheet.png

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


def get(api: str, path: str, raw: bool = False):
    with urllib.request.urlopen(api + path, timeout=30) as r:
        data = r.read()
    return data if raw or path.endswith(("/file", "/poster")) else json.loads(data)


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
    if pipeline == "comic.balloon_composite":
        req["prompt"] = json.loads(get(api, f"/artifacts/{req['inpaint']}")["request_json"])["prompt"]
    if pipeline == "upload":
        tags = [t["tag"] for t in get(api, f"/artifacts/{id}/tags")]
        return [(f"#{id} upload", image(api, id))], [
            f"#{id} upload · {req.get('filename') or 'pasted'} · tagger, {len(tags)} tags",
            "tags: " + ", ".join(tags),
        ]
    cells = []
    shown = {req.get("source"), req.get("mask"), req.get("reference")}
    # A request may carry these keys as null (an Anima request's unused SnapRef `reference`).
    if req.get("source") is not None:
        source = image(api, req["source"])
        cells.append((f"source #{req['source']}", source))
        if req.get("mask") is not None:
            cells.append((f"mask #{req['mask']} (magenta)", masked(api, source, req["mask"])))
    if req.get("reference") is not None:  # the panel whose colours the source takes, or a SnapRef reference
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
    if origin := req.get("origin"):  # an expanded image: the idea, and what the tagger found of its request
        lines.insert(1, f"idea ({origin['provider']} · {origin['model']}): {origin['idea']}")
        if a := art.get("adherence"):
            outside = f" · {len(a['outside'])} outside PixAI's vocabulary" if a["outside"] else ""
            lines.append(f"adherence: {len(a['found'])} / {len(a['found']) + len(a['missed'])} found{outside}")
            lines.append("missed: " + (", ".join(t.replace("_", " ") for t in a["missed"]) or "none"))
    if pipeline == "comic.colour_match":  # no prompt of its own: write in both panels'
        lines[1:] = [f"{k} #{req[k]} prompt: {json.loads(get(api, f'/artifacts/{req[k]}')['request_json']).get('prompt', '')}"
                     for k in ("source", "reference")]
    if req.get("detail_faces"):
        lines.append("detail_faces: " + ", ".join(f"{k} {v}" for k, v in req["detail_faces"].items()))
    if req.get("face_prompt"):
        lines.append(f"face prompt: {req['face_prompt']}")
    return cells, lines


def comic_rows(api: str, ep_id: str) -> list[tuple[list[tuple[str, Image.Image]], list[str]]]:
    """Per page: each panel's shown art with its occupancy over it (detected faces filled magenta,
    bodies outlined in it, protected areas in white, speaker anchors as green dots), the page's
    latest export, and each line's speaker, font size, cost and flags."""
    ep = get(api, f"/comics/{ep_id}")
    names = {f"lead:{s['id']}": s["name"] for s in ep["sheets"]}
    out = []
    for page in ep["pages"]:
        held = ep["bubbles"].get(page["id"]) or {"status": "none", "placements": {}}
        balloon = {b["line_id"]: b["id"] for b in page["bubbles"]}
        cells, lines = [], [f"{ep['title']} · page {page['index'] + 1} · placement {held['status']}"]
        for n, p in enumerate(page["panels"], 1):
            occ = ep["occupancy"].get(p["id"]) or {}
            if occ.get("image_id") is not None:
                art = image(api, occ["image_id"])
                w, h = art.size
                tint, m = Image.new("RGB", art.size, OVERLAY), Image.new("L", art.size, 0)
                for f in (occ.get("detected") or {}).get("faces", []):
                    ImageDraw.Draw(m).rectangle([f["box"][0] * w, f["box"][1] * h, f["box"][2] * w, f["box"][3] * h], fill=255)
                art = Image.composite(Image.blend(art, tint, 0.45), art, m)
                d = ImageDraw.Draw(art)
                for b in (occ.get("detected") or {}).get("bodies", []):
                    d.rectangle([b["box"][0] * w, b["box"][1] * h, b["box"][2] * w, b["box"][3] * h], outline=OVERLAY, width=4)
                for r in p.get("protected", []):
                    d.rectangle([r["x"] * w, r["y"] * h, (r["x"] + r["w"]) * w, (r["y"] + r["h"]) * h], outline=FG, width=4)
                for a in p.get("anchors", []):
                    x, y, r = a["point"][0] * w, a["point"][1] * h, max(8, w // 60)
                    d.ellipse((x - r, y - r, x + r, y + r), fill=(80, 220, 120), outline=BG, width=3)
                cells.append((f"panel {n} #{occ['image_id']} · occupancy", art))
            for k, ln in enumerate(p["lines"], 1):
                r = held["placements"].get(balloon.get(ln["id"], ""))
                placed = f"{r['px']:g} px · cost {r['cost']:.1f} · {', '.join(r['attention']) or 'no flags'}" if r else "not placed"
                lock = " · placed by hand" if r and r["locked"] else ""
                lines.append(f"{n}.{k} {names.get(ln['speaker_ref'], ln['speaker_ref'] or 'narration')} ({ln['emotion']}): {ln['text']} · {placed}{lock}")
        exports = [x for x in ep["exports"] if x.get("page_id") == page["id"]]  # a PDF or CBZ has no page
        if exports:
            png = get(api, f"/comics/{ep_id}/exports/{exports[-1]['id']}", raw=True)
            cells.append((f"export{' (stale)' if exports[-1]['stale'] else ''}", Image.open(io.BytesIO(png)).convert("RGB")))
        out.append((cells, lines))
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("ids", nargs="?", default="", help="comma-separated artifact ids, one row each")
    ap.add_argument("--comic", help="a comic episode id: a row per page")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--api", default="http://127.0.0.1:8765")
    ap.add_argument("--open", action="store_true", help="open the sheet in the default viewer")
    args = ap.parse_args()

    label_f, text_f = font(15), font(17)
    rows = []
    for i in filter(None, args.ids.split(",")):
        cells, lines = row(args.api, int(i))
        rows.append(([(label, fit(im)) for label, im in cells], lines))
    for cells, lines in comic_rows(args.api, args.comic) if args.comic else []:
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
