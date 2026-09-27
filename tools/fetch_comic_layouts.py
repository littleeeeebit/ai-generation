"""Import the comic layout library from MangaZero's metadata, at a pinned revision.

    python tools/fetch_comic_layouts.py [--source PATH]

Checks the pinned file against the Hugging Face API (size, LFS sha256, the card's licence),
streams it to <data_dir>/cache/mangazero/<revision>/annotations.json through a `.part` file,
verifies its sha256 and only then renames it; a present file with the right hash is reused.
--source imports a local copy instead (still hash-checked). Only frame boxes, widths and row
provenance are read (studio.comic.layouts); no image URL is fetched and no caption, character
or dialogue is kept. Writes assets/comic/layouts/{layouts.json, manifest.json, LICENSE-MangaZero.txt},
each through a temporary file; an import that retains no layout writes nothing and exits 1.
STUDIO_DATA_DIR as for the backend.
"""

import argparse
import hashlib
import json
import os
import sys
import urllib.request
from pathlib import Path

from studio import settings as settings_mod
from studio.comic import layouts as L

REVISION = "f76afc50889006362bdbdb13cf43bf7eec54082e"  # README.md update, 2024-12-11
FILE = "annotations.json"
SHA256 = "e43501328cf6ec2827ce429e74e0032d3e26db335a1be10ef763853acd594eef"  # its LFS oid
SIZE = 411_925_023
API = f"https://huggingface.co/api/datasets/{L.DATASET}"
URL = f"https://huggingface.co/datasets/{L.DATASET}/resolve/{REVISION}/{FILE}"
LICENCE = f"""MIT License

The layout geometry in this directory (layouts.json) is derived from the frame bounding boxes of
the MangaZero dataset ({L.DATASET} on Hugging Face, revision {REVISION}), whose dataset card
declares `license: mit`. The dataset repository ships no licence file of its own; the notice below
is the MIT text the card names. Only normalized frame rectangles and row numbers are kept: no
image, caption, character or dialogue from the dataset is included.

The source names no copyright holder. MangaZero was published with DiffSensei (Jianzong Wu et
al., arXiv:2412.07589).

Permission is hereby granted, free of charge, to any person obtaining a copy of this software and
associated documentation files (the "Software"), to deal in the Software without restriction,
including without limitation the rights to use, copy, modify, merge, publish, distribute,
sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or
substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT
NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND
NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM,
DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT
OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.
"""


def _json(url: str, data: bytes | None = None):
    req = urllib.request.Request(url, data=data, headers={"content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def check_pin() -> str:
    """The pinned file as the Hub lists it now; the card's licence."""
    [info] = _json(f"{API}/paths-info/{REVISION}", json.dumps({"paths": [FILE], "expand": True}).encode())
    if info.get("size") != SIZE or (info.get("lfs") or {}).get("oid") != SHA256:
        raise SystemExit(f"{FILE}@{REVISION[:8]} is not the pinned file on the Hub: {info.get('size')} bytes, "
                         f"lfs {(info.get('lfs') or {}).get('oid')}")  # fmt: skip
    licence = (_json(f"{API}/revision/{REVISION}").get("cardData") or {}).get("license")
    if licence != "mit":
        raise SystemExit(f"the dataset card at {REVISION[:8]} declares {licence!r}, not mit")
    return licence


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def download(dest: Path) -> None:
    """Stream the pinned file to `dest` through `dest.part`, hashing on the way."""
    part = dest.with_name(dest.name + ".part")
    dest.parent.mkdir(parents=True, exist_ok=True)
    h, done = hashlib.sha256(), 0
    with urllib.request.urlopen(URL, timeout=60) as r, part.open("wb") as f:
        while chunk := r.read(1 << 20):
            f.write(chunk)
            h.update(chunk)
            done += len(chunk)
            print(f"\r{done / 1e6:.0f} / {SIZE / 1e6:.0f} MB", end="", file=sys.stderr)
    print(file=sys.stderr)
    if h.hexdigest() != SHA256:
        part.unlink()
        raise SystemExit(f"downloaded {FILE} has sha256 {h.hexdigest()}, expected {SHA256}")
    os.replace(part, dest)


def write(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(text.encode("utf-8"))  # UTF-8, no BOM, "\n" line ends on every platform
    os.replace(tmp, path)


def write_assets(rows: list[dict], out: Path, source: dict) -> dict:
    """Build the library from `rows` and write it to `out`; the manifest. Nothing is written when
    no layout is retained."""
    items, counts = L.build(rows)
    if not items:
        raise SystemExit(f"the import retained no layout: {json.dumps(counts['dropped'])}")
    layouts = L.dumps(items)
    manifest = {
        "source": source,
        "import": {
            "tool": "tools/fetch_comic_layouts.py",
            "version": L.VERSION,
            "normalization": L.NORMALIZATION,
            "unit": L.UNIT,
            "page": {"width": L.W, "height": L.H, "inset": list(L.PANEL_BOX)},
            "rules": {k: getattr(L, k) for k in ("SPLIT_SLACK", "OVERLAP", "SNAP", "GUTTER", "TIER_GUTTER", "MIN_FRAME", "ROW_OVERLAP", "DEDUP")},
            "border": True,
            "bleed": False,
        },
        "counts": counts,
        "layouts_sha256": hashlib.sha256(layouts.encode()).hexdigest(),
    }
    out.mkdir(parents=True, exist_ok=True)
    write(out / "layouts.json", layouts)
    write(out / "LICENSE-MangaZero.txt", LICENCE)
    write(out / "manifest.json", L.dumps(manifest))  # last: a manifest names only a written library
    return manifest


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", type=Path, help=f"a local copy of {FILE} at the pinned revision")
    ap.add_argument("--out", type=Path, default=L.LAYOUTS_DIR)
    args = ap.parse_args(argv)
    licence = check_pin()
    path = args.source or settings_mod.load().data_dir / "cache" / "mangazero" / REVISION / FILE
    if args.source is None and not (path.is_file() and sha256(path) == SHA256):
        print(f"fetching {URL}", file=sys.stderr)
        download(path)
    elif sha256(path) != SHA256:
        raise SystemExit(f"{path} is not the pinned {FILE} (sha256 differs)")
    rows = json.loads(path.read_text(encoding="utf-8"))
    source = {"dataset": L.DATASET, "revision": REVISION, "file": FILE, "sha256": SHA256, "size": SIZE,
              "url": URL, "licence": licence.upper()}  # fmt: skip
    m = write_assets(rows, args.out, source)
    c = m["counts"]
    print(f"{c['layouts']} layouts from {c['retained_halves']} of {c['halves']} halves ({c['rows']} rows) "
          f"-> {args.out}; dropped {json.dumps({k: v for k, v in c['dropped'].items() if v})}")  # fmt: skip


if __name__ == "__main__":
    main()
