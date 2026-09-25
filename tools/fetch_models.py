"""Download a model the backend reads from <data_dir>/models, at a pinned revision.

python tools/fetch_models.py sam2.1-hiera-large wd-eva02-large-tagger-v3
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
