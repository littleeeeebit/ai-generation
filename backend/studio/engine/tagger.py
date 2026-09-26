"""WD tagger (SmilingWolf/wd-eva02-large-tagger-v3, Apache-2.0) through timm: an image's tags,
and a prompt made of them in Anima's order.

Preprocessing as SmilingWolf's wdv3-timm: alpha flattened onto white, padded to a white square,
the model's own timm transform (448², bicubic, normalised), then RGB -> BGR.
"""

import copy
import csv
import gc
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

from studio.engine import prompt, tags

GENERAL, CHARACTER, RATING = 0, 4, 9  # selected_tags.csv categories
THRESHOLDS = {GENERAL: 0.35, CHARACTER: 0.85}
# WD's ratings -> the ones Anima was trained with (engine/tags.py RATINGS).
RATINGS = {"general": "safe", "sensitive": "sensitive", "questionable": "nsfw", "explicit": "explicit"}
FILES = ("config.json", "model.safetensors", "selected_tags.csv")


class TaggerUnavailable(Exception):
    pass


@dataclass
class Tag:
    name: str  # Danbooru spelling, underscores
    category: int
    score: float


def pick(names: list[str], categories: list[int], probs: list[float]) -> list[Tag]:
    """The best rating, then characters and general tags over their thresholds, by score."""
    ratings = [Tag(n, c, p) for n, c, p in zip(names, categories, probs) if c == RATING]
    out = [max(ratings, key=lambda t: t.score)] if ratings else []
    for cat, threshold in THRESHOLDS.items():
        found = [Tag(n, c, p) for n, c, p in zip(names, categories, probs) if c == cat and p > threshold]
        out += sorted(found, key=lambda t: -t.score)
    return out


def to_prompt(found: list[Tag]) -> str:
    """Rating, counts, characters, then general, as tags.assemble orders them; rendered with
    spaces and escaped for the engine 2 weight syntax, since the prompt fills a new request."""
    rating = [RATINGS.get(t.name, t.name) for t in found if t.category == RATING]
    general = [tags.render(t.name) for t in found if t.category == GENERAL]
    counts = [t for t in general if tags.COUNT.match(t) or t == "no humans"]
    ordered = [
        *rating,
        *counts,
        *(tags.render(t.name) for t in found if t.category == CHARACTER),
        *(t for t in general if t not in counts),
    ]
    return ", ".join(prompt.escape(t) for t in ordered)


def _square(image: Image.Image) -> Image.Image:
    image = image.convert("RGBA")
    side = max(image.size)
    canvas = Image.new("RGB", (side, side), (255, 255, 255))
    canvas.paste(image, ((side - image.width) // 2, (side - image.height) // 2), image)
    return canvas


class Tagger:
    """Loaded on first use and kept in system RAM (fp32, 1.3 GB); tag() may be called from
    several threads. When the model registry allows it (`gpu_ok`, set by ModelRegistry for its
    small models), an fp16 copy (0.6 GB) runs on the GPU and stays there until release()."""

    def __init__(self, model_dir: Path):
        self.dir = model_dir
        self._lock = threading.Lock()
        self._loaded = None
        self._gpu = None  # the fp16 copy on the GPU
        self.gpu_ok = lambda: False
        self.last_seconds: float | None = None  # the last tag() call, for /health

    @property
    def available(self) -> bool:
        return all((self.dir / f).is_file() for f in FILES)

    def _load(self):
        """Called with the lock held."""
        if self._loaded is None:
            if not self.available:
                raise TaggerUnavailable(
                    f"WD tagger not found in {self.dir}; run `python tools/fetch_models.py wd-eva02-large-tagger-v3`"
                )
            import timm

            model = timm.create_model(f"local-dir:{self.dir}", pretrained=True).eval()
            cfg = timm.data.resolve_data_config(model.pretrained_cfg, model=model)
            with (self.dir / "selected_tags.csv").open(encoding="utf-8", newline="") as f:
                rows = list(csv.DictReader(f))
            self._loaded = (
                model,
                timm.data.create_transform(**cfg),
                [r["name"] for r in rows],
                [int(r["category"]) for r in rows],
            )
        return self._loaded

    def tag(self, image: Image.Image) -> list[Tag]:
        import torch

        with self._lock:
            start = time.perf_counter()
            model, transform, names, categories = self._load()
            x = transform(_square(image))[None][:, [2, 1, 0]]
            if self.gpu_ok():
                if self._gpu is None:
                    # A copy: the fp32 weights in RAM stay exact for CPU runs.
                    self._gpu = copy.deepcopy(model).to("cuda", torch.float16)
                model, x = self._gpu, x.to("cuda", torch.float16)
            else:
                self._release()
            with torch.inference_mode():
                probs = torch.sigmoid(model(x).float())[0].tolist()
            self.last_seconds = time.perf_counter() - start
        return pick(names, categories, probs)

    def residency(self) -> str:
        return "gpu" if self._gpu is not None else "ram" if self._loaded is not None else "disk"

    def release(self) -> None:
        """Off the GPU; the RAM copy stays."""
        with self._lock:
            self._release()

    def _release(self) -> None:
        if self._gpu is not None:
            self._gpu = None
            gc.collect()
            sys.modules["torch"].cuda.empty_cache()

    def unload(self) -> None:
        with self._lock:
            self._release()
            self._loaded = None
            gc.collect()
