"""Fetch the provisional candidate scorer (comic phase 13): cafeai/cafe_aesthetic at its pinned
revision, each file checked against its sha256 in studio.comic.scoring.

    python tools/fetch_comic_scorer.py

-> <data_dir>/models/scorers/cafe-aesthetic: config.json, preprocessor_config.json, README.md (the card,
   AGPL-3.0), model.safetensors and manifest.json.

The repository ships only a PyTorch bin. It is loaded here with weights_only=True (tensors only,
no pickled code), must fit BeitForImageClassification with no missing, unexpected or misshapen
tensor, and is written as safetensors, whose sha256 is pinned as well; then the bin is deleted.
The config's label2id (ImageNet's, stale) is replaced by the inverse of id2label before loading.
Nothing is written until every hash matched; manifest.json goes last, and the backend reads only
a folder whose manifest names the pins. STUDIO_DATA_DIR as for the backend.
"""

import json
import shutil
import sys
import tempfile
from pathlib import Path

from fetch_mica import download, sha256  # the same streamed, hash-checked download

from studio import settings as settings_mod
from studio.comic import scoring


def fetch(settings) -> None:
    dest = scoring.model_dir(settings)
    if (why := scoring.unpinned(settings)) is None:  # hashes, not sizes: same-size damage is refetched
        print(f"scorer: {scoring.REVISION[:8]} present in {dest}")
        return
    if dest.exists():
        print(f"scorer: replacing {dest}: {why}")
    print(f"scorer: {scoring.REPO}@{scoring.REVISION[:8]}")
    base = f"https://huggingface.co/{scoring.REPO}/resolve/{scoring.REVISION}"
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        src = Path(tmp) / "source"
        for name, want in scoring.SOURCE.items():
            download(f"{base}/{name}", src / name, want)
        convert(src)
        out = Path(tmp) / "out"
        out.mkdir()
        for name in (*scoring.KEPT, scoring.WEIGHTS):
            shutil.copy2(src / name, out / name)
        (out / scoring.MANIFEST).write_text(json.dumps({
            "pins": scoring.pins(), "repo": scoring.REPO, "revision": scoring.REVISION, "licence": scoring.LICENCE,
            "converted": "pytorch_model.bin loaded with weights_only=True, strict, written as model.safetensors",
        }, indent=1) + "\n", encoding="utf-8")  # fmt: skip
        shutil.rmtree(dest, ignore_errors=True)
        shutil.move(out, dest)
    print(f"scorer: ready in {dest}")


def convert(src: Path) -> None:
    from safetensors.torch import save_file
    from transformers import BeitForImageClassification

    model, info = BeitForImageClassification.from_pretrained(
        src, config=scoring.config(json.loads((src / "config.json").read_text(encoding="utf-8"))), local_files_only=True, use_safetensors=False, weights_only=True,
        output_loading_info=True,
    )  # fmt: skip
    wrong = {k: sorted(map(str, v))[:5] for k, v in info.items() if v}
    if wrong:
        raise SystemExit(f"scorer: the bin does not fit BeitForImageClassification: {wrong}")
    save_file({k: v.contiguous() for k, v in model.state_dict().items()}, src / scoring.WEIGHTS)
    if (got := sha256(src / scoring.WEIGHTS)) != scoring.WEIGHTS_SHA256:
        raise SystemExit(f"scorer: the converted weights hash {got}, not the pinned {scoring.WEIGHTS_SHA256}")


if __name__ == "__main__":
    settings = settings_mod.load()
    fetch(settings)
    if why := scoring.unpinned(settings):
        sys.exit(why)
