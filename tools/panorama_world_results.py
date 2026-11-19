"""Compare the three captured viewpoints with the regions the native pipeline filled."""

import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageOps

from contact_sheet import font
from image_benchmark import run_folder
from lab import write_atomic


def compare(run: str, case: str):
    folder = run_folder(run)
    sources = json.loads((folder / "sources.json").read_bytes())
    columns = (
        "MOSS original",
        "Anima redraw",
        "Original viewpoint",
        "Moved camera",
        "Missing region",
        "Completed view",
    )
    side, row_height = 244, 286
    sheet = Image.new(
        "RGB", (len(columns) * side, 45 + len(sources) * row_height), "#f5f3ef"
    )
    draw = ImageDraw.Draw(sheet)
    for index, title in enumerate(columns):
        draw.text((index * side + 8, 8), title, font=font(18), fill="#252525")
    metrics = []
    for index, row in enumerate(sources):
        path = folder / case / row["name"]
        receipt = json.loads((path / "receipt.json").read_bytes())
        assert receipt["reopened"] and receipt["source"]["name"] == row["name"]
        files = [folder / row[k]["file"] for k in ("moss", "anima")]
        shot_name = "conditioning-image" if receipt.get("conditioning") else "image"
        mask_name = "conditioning-mask" if receipt.get("conditioning") else "mask"
        files += [path / f"{k}.png" for k in ("before", shot_name, mask_name, "completed")]
        images = []
        for file in files:
            with Image.open(file) as im:
                images.append(im.convert("RGB"))
        before, shot, mask, completed = images[2:]
        missing = np.array(mask.convert("L")) > 0
        changed = (np.array(shot) != np.array(completed)).any(axis=2)
        with Image.open(path / "image.png") as translated:
            moved = (np.array(before) != np.array(translated.convert("RGB"))).any(axis=2)
        if receipt.get("conditioning"):
            assert completed.size == shot.size == (1888, 1056)
            assert receipt["panorama.edit"]["params"]["capture_id"] == receipt["conditioning"]
        assert missing.any() and not missing.all() and moved.any()
        assert (changed & missing).any()
        masked = receipt["panorama.edit"]["params"].get("mask") is not None
        if masked:
            assert not (changed & ~missing).any()
        metrics.append(
            {
                "scene": row["name"],
                "pixels": int(missing.size),
                "missing": int(missing.sum()),
                "filled_changed": int((missing & changed).sum()),
                "known_changed": int((~missing & changed).sum()),
                "masked": masked,
                "moved_pixels": int(moved.sum()),
                "reconstruction_job": receipt["panorama.reconstruct"]["job"],
                "completion_job": receipt["panorama.edit"]["job"],
            }
        )
        tint = Image.blend(shot, Image.new("RGB", shot.size, "#e2349d"), 0.65)
        images[4] = Image.composite(tint, shot, mask.convert("L"))
        y = 45 + index * row_height
        for column, im in enumerate(images):
            im = ImageOps.contain(im, (side - 6, side - 6), Image.Resampling.LANCZOS)
            sheet.paste(im, (column * side + 3, y))
        draw.text(
            (8, y + side),
            f"{row['name'].title()}   ·   {missing.mean():.1%} missing after translation   ·   {'Masked completion' if masked else 'Full-frame AnyAngle'}",
            fill="#252525",
            font=font(17),
        )
    result = folder / case
    sheet.save(result / "comparison.jpg", quality=92)
    write_atomic(result / "pixels.json", json.dumps(metrics, indent=2))
    print(
        f"{case}: {len(metrics)} reopened scenes, {sum(r['known_changed'] for r in metrics)} changed pixels outside the masks"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run")
    parser.add_argument(
        "case", choices=("browser", "desktop", "browser-upstream", "desktop-upstream")
    )
    args = parser.parse_args()
    compare(args.run, args.case)
