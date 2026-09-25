"""Artifact files. The PNG carries its own generation parameters; the DB is only an index over them."""

import io
import json
import secrets
from datetime import date
from pathlib import Path

from PIL import Image, ImageOps
from PIL.PngImagePlugin import PngInfo

META_KEY = "studio"
UPLOAD_FORMATS = ("PNG", "JPEG", "WEBP")
UPLOAD_SIDES = (64, 4096)
UPLOAD_BYTES = 50 * 1024**2


def read_upload(data: bytes, kind: str) -> Image.Image:
    """The trust boundary for a file from outside. Raises ValueError for anything that is not a
    PNG, JPEG or WebP within the side limits, or that Pillow refuses (its decompression-bomb
    limit included). Returns RGB for an image, L binarised at 128 for a mask, EXIF rotation
    applied; the original bytes are not kept."""
    try:
        im = Image.open(io.BytesIO(data))
        fmt = im.format
    except Exception as e:  # noqa: BLE001 - whatever Pillow refuses is not an image to us
        raise ValueError(f"not a readable image: {e}") from None
    if fmt not in UPLOAD_FORMATS:
        raise ValueError(f"{fmt or 'unknown'} is not accepted; send PNG, JPEG or WebP")
    lo, hi = UPLOAD_SIDES
    if not all(lo <= s <= hi for s in im.size):
        raise ValueError(f"{im.width}×{im.height}: each side must be {lo}–{hi}")
    try:  # a truncated or corrupt body shows up here, on decode
        im = ImageOps.exif_transpose(im)
        if kind == "mask":
            return im.convert("L").point(lambda v: 255 if v >= 128 else 0)
        return im.convert("RGB")
    except Exception as e:  # noqa: BLE001
        raise ValueError(f"not a readable image: {e}") from None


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
