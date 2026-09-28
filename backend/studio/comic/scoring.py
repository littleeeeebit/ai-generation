"""The provisional candidate scorer (phase 13): cafeai/cafe_aesthetic, a BEiT image classifier
(AGPL-3.0), run on the CPU at batch 1.

A panel's candidates are ranked by the softmax probability of its label 1 (`aesthetic`). That is
the classifier's own output, not a calibrated quality claim and not evidence that it agrees with
anime or manga taste: its card says it tends to call manga-like pages, messy lines and sketches
not aesthetic. The criteria are settled only in a later plan (13.1) from real results; until then
every score is shown as provisional.

`score_images` is the whole boundary: the recipe takes it as a callable, so a later scorer
replaces it without a registry. It loads the model once per call and releases it on return.

Pins: the repository at REVISION, each source file by sha256. tools/fetch_comic_scorer.py
fetches them, loads the PyTorch bin with weights_only (no pickle code runs), refuses any key or
shape that does not fit BeitForImageClassification, writes the weights as safetensors (WEIGHTS,
pinned too) and drops the bin; the backend never unpickles anything. The config's `label2id` is
ImageNet's, left over from the base model: the inverse of `id2label` replaces it before loading.
"""

import json
import math
from pathlib import Path

# Score: value P(aesthetic); version the pinned revision; preprocess its config's sha256
from studio.comic.models import Score
from studio.settings import Settings

REPO = "cafeai/cafe_aesthetic"
REVISION = "48a343764f786abc1ca8aaddfcd60a688a70da9b"
LICENCE = "AGPL-3.0 (the model card's licence field; the repository has no LICENSE file)"
SOURCE = {  # the repository's files at REVISION, by sha256
    "config.json": "58e7aec1b10c986767211be935de2c2b7e25d24c59cc70d77408acbb19c7ebb2",
    "preprocessor_config.json": "597f235506333055f8b757bc37ec251ce0084ffbe16deec00253f0c8385bbc7f",
    "README.md": "c190e5ce4fc2d83b8ec1eabcd82ac8182bcd1c0a774931dab6b9d3abc70511e0",
    "pytorch_model.bin": "c6ec3b57bd37804535ad18b11abb50d951b465bab837fbab172f8277ace2bc8e",  # 375,948,473 bytes
}
# The bin's tensors under transformers 5's BEiT names, written by the fetch tool (343,929,984 bytes).
WEIGHTS = "model.safetensors"
WEIGHTS_SHA256 = "36e784c2c9bb33f43670479e2fea27e208e01eaad557bf8827991f1ebcbd3715"
KEPT = ("config.json", "preprocessor_config.json", "README.md")  # beside WEIGHTS; the bin is dropped
MANIFEST = "manifest.json"
DIR = "cafe-aesthetic"  # under <data_dir>/models
FETCH = "python tools/fetch_comic_scorer.py"
LABELS = {0: "not_aesthetic", 1: "aesthetic"}  # id2label as the config has it
POSITIVE = 1  # the label whose probability is the score
SCORER = "cafe_aesthetic"


class ScoreError(Exception):
    """No score: the model is missing, does not load as pinned, or gave a nonfinite output."""


def model_dir(settings: Settings) -> Path:
    return settings.models_dir / DIR


def pins() -> dict:
    return {"source": SOURCE, WEIGHTS: WEIGHTS_SHA256}


def missing(settings: Settings) -> str | None:
    """Why candidates cannot be scored, or None: the fetched model's manifest must name the pins."""
    d = model_dir(settings)
    try:
        m = json.loads((d / MANIFEST).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        m = None
    if m is None or m.get("pins") != pins() or not all((d / f).is_file() for f in (WEIGHTS, *KEPT)):
        return (f"scoring {'' if m is None else 'at its pinned revision '}needs the provisional scorer ({REPO}): "
                f"fetch it with `{FETCH}` (listed on the Models screen), or render 1 candidate, which is not scored")  # fmt: skip
    return None


def manifest(settings: Settings) -> dict:
    """What score_images loads: the model's folder and what its scores are labelled with.
    ScoreError when it is not fetched at its pins."""
    if why := missing(settings):
        raise ScoreError(why)
    return {"dir": str(model_dir(settings)), "scorer": SCORER, "version": REVISION, "preprocess": SOURCE["preprocessor_config.json"]}


def config(d: Path):
    """The pinned config with label2id rebuilt from id2label (the stored one is ImageNet's)."""
    from transformers import BeitConfig

    cfg = BeitConfig.from_pretrained(d, local_files_only=True)
    id2label = {int(k): v for k, v in cfg.id2label.items()}
    if id2label != LABELS:
        raise ScoreError(f"the scorer's labels are {id2label}, not {LABELS}")
    cfg.num_labels = len(LABELS)
    cfg.id2label, cfg.label2id = dict(LABELS), {v: k for k, v in LABELS.items()}
    return cfg


def load(model_manifest: dict):
    """The classifier on the CPU in eval mode, and its pinned preprocessor. Every tensor must fit
    by name and shape (strict), or ScoreError."""
    from safetensors.torch import load_file
    from transformers import BeitForImageClassification, BeitImageProcessor

    d = Path(model_manifest["dir"])
    try:
        model = BeitForImageClassification(config(d))
        model.load_state_dict(load_file(d / WEIGHTS, device="cpu"), strict=True)
    except (RuntimeError, OSError, ValueError) as e:  # strict: a missing, unexpected or misshapen tensor
        raise ScoreError(f"the scorer does not load as pinned: {str(e).splitlines()[0]}") from None
    return model.eval(), BeitImageProcessor.from_pretrained(d, local_files_only=True)


def probability(logits) -> float:
    """P(label POSITIVE) from one image's two logits; ScoreError unless finite."""
    import torch

    if logits.shape != (1, len(LABELS)) or not torch.isfinite(logits).all():
        raise ScoreError(f"the scorer gave {logits.tolist()}, not {len(LABELS)} finite logits")
    p = float(logits.double().softmax(-1)[0, POSITIVE])
    if not math.isfinite(p):
        raise ScoreError("the scorer's probability is not finite")
    return p


def score_images(paths: list[Path], model_manifest: dict) -> list[Score]:
    """Each image's provisional score, in order: the model loaded once, the images read and scored
    one at a time on the CPU. Any failure is a ScoreError for the whole call; no score is made up."""
    import torch
    from PIL import Image

    model, processor = load(model_manifest)
    label = {k: model_manifest[k] for k in ("scorer", "version", "preprocess")}
    out = []
    with torch.inference_mode():
        for path in paths:
            try:
                with Image.open(path) as im:
                    x = processor(images=im.convert("RGB"), return_tensors="pt")
            except OSError as e:
                raise ScoreError(f"cannot read {Path(path).name}: {e}") from None
            out.append(Score(value=probability(model(**x).logits), **label))
    return out

