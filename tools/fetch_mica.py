"""Fetch local Mica (comic phase 12) at its pins: the code, the Q5_K_M weights and llama.cpp's
Windows CUDA 12.4 runtime, each checked against its sha256 in studio.comic.mica.

    python tools/fetch_mica.py [code] [weights] [runtime]     (all three when none is named)

code     github.com/akivet/Mica-v0.1-4B at CODE_COMMIT: the helper's files, LICENSE and NOTICE
         -> <data_dir>/vendor/mica-v0.1-4b
weights  huggingface.co/sky7350/Mica-v0.1-4B at WEIGHT_REVISION: the GGUF and the tokenizer files
         -> <data_dir>/models/llm/mica-v0.1-4b
runtime  llama.cpp release b11010, the CUDA 12.4 build and its CUDA runtime DLLs
         -> <data_dir>/vendor/llama-b11010-cuda12.4

A part whose manifest already names the pins is skipped. Downloads stream through a `.part` file
and are hashed before they are kept; a mismatch deletes them and exits 1. Once a part is checked,
manifest.json is written beside it (pins, hashes, licence); the backend reads only that. Nothing
outside these three folders is written, and no DLL goes anywhere near the Python environment.
STUDIO_DATA_DIR as for the backend.
"""

import argparse
import hashlib
import io
import json
import shutil
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

from studio import settings as settings_mod
from studio.comic import mica

CHUNK = 1 << 20


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while b := f.read(CHUNK):
            h.update(b)
    return h.hexdigest()


def download(url: str | urllib.request.Request, dest: Path, want: str) -> None:
    """`url` to `dest` through `dest.part`, kept only when its sha256 is `want`."""
    if dest.is_file() and sha256(dest) == want:
        print(f"  {dest.name} present")
        return
    part = dest.with_name(dest.name + ".part")
    dest.parent.mkdir(parents=True, exist_ok=True)
    print(f"  fetching {dest.name}")
    h, done = hashlib.sha256(), 0
    with urllib.request.urlopen(url, timeout=60) as r, part.open("wb") as f:
        total = int(r.headers.get("content-length") or 0)
        while b := r.read(CHUNK):
            f.write(b)
            h.update(b)
            done += len(b)
            if total and done % (256 * CHUNK) < CHUNK:
                print(f"    {done / total:.0%}", flush=True)
    if h.hexdigest() != want:
        part.unlink()
        raise SystemExit(f"{dest.name}: sha256 {h.hexdigest()} is not the pinned {want}")
    part.replace(dest)


def manifest(d: Path, pins: dict, **more) -> None:
    tmp = d / (mica.MANIFEST + ".tmp")
    tmp.write_text(json.dumps({"pins": pins, **more}, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(d / mica.MANIFEST)


def ready(d: Path, pins: dict) -> bool:
    try:
        return json.loads((d / mica.MANIFEST).read_text(encoding="utf-8")).get("pins") == pins
    except (OSError, ValueError):
        return False


def fetch_code(dest: Path) -> None:
    if ready(dest, mica.CODE_FILES):
        print(f"code: {mica.CODE_COMMIT[:8]} present")
        return
    print(f"code: {mica.CODE_REPO}@{mica.CODE_COMMIT[:8]}")
    with urllib.request.urlopen(f"https://codeload.github.com/{mica.CODE_REPO}/zip/{mica.CODE_COMMIT}", timeout=60) as r:
        data = r.read()
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        [top] = {n.split("/")[0] for n in zf.namelist()}
        files = {name: zf.read(f"{top}/{name}") for name in mica.CODE_FILES}
    bad = [n for n, b in files.items() if hashlib.sha256(b).hexdigest() != mica.CODE_FILES[n]]
    if bad:
        raise SystemExit(f"code: {', '.join(bad)} differ from the pins at {mica.CODE_COMMIT[:8]}")
    shutil.rmtree(dest, ignore_errors=True)
    for name, b in files.items():
        (dest / name).parent.mkdir(parents=True, exist_ok=True)
        (dest / name).write_bytes(b)
    manifest(dest, mica.CODE_FILES, repo=mica.CODE_REPO, commit=mica.CODE_COMMIT, licence="Apache-2.0 (LICENSE, NOTICE)")
    print(f"code: ready in {dest}")


def fetch_weights(dest: Path) -> None:
    if ready(dest, mica.WEIGHT_FILES):
        print(f"weights: {mica.WEIGHT_REVISION[:8]} present")
        return
    print(f"weights: {mica.WEIGHT_REPO}@{mica.WEIGHT_REVISION[:8]}")
    base = f"https://huggingface.co/{mica.WEIGHT_REPO}/resolve/{mica.WEIGHT_REVISION}"
    for name, want in mica.WEIGHT_FILES.items():
        download(f"{base}/{name}", dest / name, want)
    manifest(dest, mica.WEIGHT_FILES, repo=mica.WEIGHT_REPO, revision=mica.WEIGHT_REVISION, quant=mica.QUANT,
             licence="Apache-2.0; a fine-tune of Qwen/Qwen3.5-4B (Apache-2.0)")  # fmt: skip
    print(f"weights: ready in {dest}")


def fetch_runtime(dest: Path) -> None:
    if ready(dest, mica.RUNTIME_ZIPS):
        print(f"runtime: {mica.RUNTIME_TAG} present")
        return
    print(f"runtime: llama.cpp {mica.RUNTIME_TAG}, CUDA 12.4")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        out = Path(tmp) / "runtime"
        files = {}
        for name, want in mica.RUNTIME_ZIPS.items():
            z = Path(tmp) / name
            download(f"https://github.com/ggml-org/llama.cpp/releases/download/{mica.RUNTIME_TAG}/{name}", z, want)
            with zipfile.ZipFile(z) as zf:
                zf.extractall(out)  # zipfile drops absolute and ".." parts of member names
                files |= {n: name for n in zf.namelist() if not n.endswith("/")}
        if not (out / "llama.dll").is_file() or not (out / "ggml.dll").is_file():
            raise SystemExit(f"runtime: llama.dll or ggml.dll missing from {', '.join(mica.RUNTIME_ZIPS)}")
        shutil.rmtree(dest, ignore_errors=True)
        shutil.move(out, dest)
    manifest(dest, mica.RUNTIME_ZIPS, tag=mica.RUNTIME_TAG, files=files,
             licence="llama.cpp: MIT (LICENSE in the archive); CUDA runtime DLLs: NVIDIA's redistribution terms")  # fmt: skip
    print(f"runtime: ready in {dest}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("parts", nargs="*", choices=["code", "weights", "runtime"])
    parts = ap.parse_args().parts or ["code", "weights", "runtime"]
    settings = settings_mod.load()
    for part in parts:
        {"code": lambda: fetch_code(mica.code_dir(settings)),
         "weights": lambda: fetch_weights(mica.weights_dir(settings)),
         "runtime": lambda: fetch_runtime(mica.runtime_dir(settings))}[part]()  # fmt: skip
    if why := mica.missing(settings):
        sys.exit(why)


if __name__ == "__main__":
    main()
