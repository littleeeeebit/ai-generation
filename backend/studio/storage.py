"""Artifact files. The PNG carries its own generation parameters; the DB is only an index over them."""

import io
import json
import secrets
from datetime import date
from pathlib import Path

from PIL import Image
from PIL.PngImagePlugin import PngInfo

META_KEY = "studio"


def encode_png(image: Image.Image, meta: dict) -> bytes:
    """The slow half (PNG compression); needs no artifact id, so it runs before the DB insert."""
    info = PngInfo()
    # ASCII-escaped, so it always fits a tEXt chunk
    info.add_text(META_KEY, json.dumps(meta))
    buf = io.BytesIO()
    image.save(buf, format="PNG", pnginfo=info)
    return buf.getvalue()


def write_png(data_dir: Path, artifact_id: int, data: bytes) -> str:
    """Write encoded PNG bytes under outputs/; return the path relative to data_dir (posix)."""
    day = date.today().isoformat()  # noqa: DTZ011 - folders follow the user's local day
    # The suffix keeps names unique although ids are not: SQLite hands a rolled-back row's id to
    # the next insert, and that row's file may already exist (write done, commit never happened).
    rel = Path("outputs") / day / f"{artifact_id}-{secrets.token_hex(4)}.png"
    path = data_dir / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    # "x": never overwrite an existing image, whoever wrote it.
    with open(path, "xb") as f:
        f.write(data)
    return rel.as_posix()


def read_meta(path: Path) -> dict:
    with Image.open(path) as im:
        return json.loads(im.text[META_KEY])
