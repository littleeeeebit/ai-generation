"""Download a model the backend reads from <data_dir>/models, at a pinned revision.

python tools/fetch_models.py sam2.1-hiera-large wd-eva02-large-tagger-v3
python tools/fetch_models.py lllite-pose lllite-depth lllite-any dwpose depth-anything-v2 face-yolo
python tools/fetch_models.py seedvr2-code
python tools/fetch_models.py --list

Files already present are skipped (a partial download resumes). Later phases add their entries.
Code entries unpack a GitHub commit's archive into <data_dir>/vendor instead.
"""

import argparse
import io
import shutil
import tempfile
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path

from huggingface_hub import hf_hub_download
from studio import settings as settings_mod


@dataclass(frozen=True)
class Entry:
    repo: str
    revision: str  # a commit, so the files never change under the backend
    files: tuple[str, ...]
    dir: str  # under <data_dir>/models; settings.py reads it from there


ENTRIES = {
    # Apache-2.0, ungated. transformers' Sam2Model layout (not the .pt checkpoint).
    "sam2.1-hiera-large": Entry(
        "facebook/sam2.1-hiera-large",
        "665f8e2ad61cf5f53d65644ff27c8ee525124610",
        ("config.json", "model.safetensors", "preprocessor_config.json", "processor_config.json"),
        "sam2.1-hiera-large",
    ),
    # Apache-2.0. timm's local-dir layout: config.json + model.safetensors, and the tag list.
    "wd-eva02-large-tagger-v3": Entry(
        "SmilingWolf/wd-eva02-large-tagger-v3",
        "b25b82a03f7282e41aa2f257a52c7583b710bd1c",
        ("config.json", "model.safetensors", "selected_tags.csv"),
        "wd-tagger",
    ),
    # Phase 6. Control LLLites: circlestone-labs non-commercial licence (personal use). All three
    # are 28-block weights, placed on 2.9B through the block map.
    "lllite-pose": Entry(
        "kohya-ss/Anima-LLLite",
        "36ba7f2f498a1ca63cc77fc7a1298652f72d4524",
        ("anima-lllite-pose-1.safetensors",),
        "anima-lllite",
    ),
    "lllite-depth": Entry(
        "kohya-ss/Anima-LLLite",
        "36ba7f2f498a1ca63cc77fc7a1298652f72d4524",
        ("anima-lllite-depth-1.safetensors",),
        "anima-lllite",
    ),
    "lllite-any": Entry(
        "kohya-ss/Anima-LLLite",
        "36ba7f2f498a1ca63cc77fc7a1298652f72d4524",
        ("anima-lllite-any-test-like-v2.safetensors",),
        "anima-lllite",
    ),
    # Apache-2.0. YOLOX-L person boxes and the 133-keypoint whole-body model, run by onnxruntime.
    "dwpose": Entry(
        "yzd-v/DWPose",
        "1a7144101628d69ee7a3768d1ee3a094070dc388",
        ("yolox_l.onnx", "dw-ll_ucoco_384.onnx"),
        "dwpose",
    ),
    # CC-BY-NC-4.0 (personal use). transformers' depth_anything layout.
    "depth-anything-v2": Entry(
        "depth-anything/Depth-Anything-V2-Large-hf",
        "7581137eff8d4e94f6e796d3baea0e9fa79b22d2",
        ("config.json", "model.safetensors", "preprocessor_config.json"),
        "depth-anything-v2-large",
    ),
    # Apache-2.0. A pickle: pinned by revision, and loaded only from this fetched path.
    "face-yolo": Entry(
        "Bingsu/adetailer",
        "53cc19de382014514d9d4038601d261a7faa9b7b",
        ("face_yolov9c.pt",),
        "adetailer",
    ),
}


@dataclass(frozen=True)
class Code:
    repo: str  # on GitHub
    commit: str
    dir: str  # under <data_dir>/vendor; settings.py reads it from there


CODE = {
    # Apache-2.0. SeedVR2's standalone CLI, run as a subprocess (phase 7). v2.5.24 has no tag
    # upstream; this is the commit that set version = "2.5.24" (2025-12-24).
    "seedvr2-code": Code(
        "numz/ComfyUI-SeedVR2_VideoUpscaler",
        "baec4b634f9b81d74e881f8172e7b25399741e12",
        "seedvr2",
    ),
}
STAMP = ".commit"  # written last: a folder without it is an unfinished unpack


def fetch_code(name: str, c: Code, vendor: Path) -> None:
    dest = vendor / c.dir
    if (dest / STAMP).is_file() and (dest / STAMP).read_text().strip() == c.commit:
        print(f"{name}: {c.commit[:8]} present")
        return
    print(f"{name}: fetching {c.repo}@{c.commit[:8]}")
    url = f"https://codeload.github.com/{c.repo}/zip/{c.commit}"
    with urllib.request.urlopen(url, timeout=60) as r:
        data = r.read()
    vendor.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=vendor) as tmp:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            zf.extractall(tmp)  # zipfile drops absolute and ".." parts of member names
            [top] = {n.split("/")[0] for n in zf.namelist()}
        shutil.rmtree(dest, ignore_errors=True)
        shutil.move(Path(tmp) / top, dest)
    (dest / STAMP).write_text(c.commit)
    print(f"{name}: ready in {dest}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("names", nargs="*")
    ap.add_argument("--list", action="store_true")
    args = ap.parse_args()
    unknown = [n for n in args.names if n not in ENTRIES and n not in CODE]
    if unknown:
        ap.error(f"unknown {', '.join(unknown)}; one of {', '.join([*ENTRIES, *CODE])}")
    if args.list or not args.names:
        for name, e in ENTRIES.items():
            print(f"{name:28} {e.repo}@{e.revision[:8]} -> models/{e.dir}")
        for name, c in CODE.items():
            print(f"{name:28} github.com/{c.repo}@{c.commit[:8]} -> vendor/{c.dir}")
        return
    settings = settings_mod.load()
    models = settings.models_dir
    for name in args.names:
        if name in CODE:
            fetch_code(name, CODE[name], settings.data_dir / "vendor")
            continue
        e = ENTRIES[name]
        dest = models / e.dir
        for f in e.files:
            if (dest / f).is_file():
                print(f"{name}: {f} present")
                continue
            print(f"{name}: fetching {f}")
            hf_hub_download(e.repo, f, revision=e.revision, local_dir=dest)
        print(f"{name}: ready in {dest}")


if __name__ == "__main__":
    main()
