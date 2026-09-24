"""Artifact files. The PNG carries its own generation parameters; the DB is only an index over them."""

import json
from datetime import date
from pathlib import Path

from PIL import Image
from PIL.PngImagePlugin import PngInfo

META_KEY = "studio"


def save_png(data_dir: Path, artifact_id: int, image: Image.Image, meta: dict) -> str:
    """Write the image under outputs/ and return its path relative to data_dir (posix)."""
    day = date.today().isoformat()  # noqa: DTZ011 - folders follow the user's local day
    rel = Path("outputs") / day / f"{artifact_id}.png"
    path = data_dir / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    info = PngInfo()
    info.add_text(
        META_KEY, json.dumps(meta)
    )  # ASCII-escaped, so it always fits a tEXt chunk
    # "x": never overwrite an image an older database still knew about.
    with open(path, "xb") as f:
        image.save(f, format="PNG", pnginfo=info)
    return rel.as_posix()


def read_meta(path: Path) -> dict:
    with Image.open(path) as im:
        return json.loads(im.text[META_KEY])
