"""Download a model the backend reads from <data_dir>/models, at a pinned revision.

python tools/fetch_models.py sam2.1-hiera-large wd-eva02-large-tagger-v3
python tools/fetch_models.py lllite-pose lllite-depth lllite-any dwpose depth-anything-v2 face-yolo
python tools/fetch_models.py --list

Files already present are skipped (a partial download resumes). Later phases add their entries.
"""

import argparse
from dataclasses import dataclass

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


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("names", nargs="*")
    ap.add_argument("--list", action="store_true")
    args = ap.parse_args()
    unknown = [n for n in args.names if n not in ENTRIES]
    if unknown:
        ap.error(f"unknown {', '.join(unknown)}; one of {', '.join(ENTRIES)}")
    if args.list or not args.names:
        for name, e in ENTRIES.items():
            print(f"{name:28} {e.repo}@{e.revision[:8]} -> models/{e.dir}")
        return
    models = settings_mod.load().models_dir
    for name in args.names:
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
