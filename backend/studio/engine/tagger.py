"""WD tagger (SmilingWolf/wd-eva02-large-tagger-v3, Apache-2.0) through timm: an image's tags,
and a prompt made of them in Anima's order.

Preprocessing as SmilingWolf's wdv3-timm: alpha flattened onto white, padded to a white square,
the model's own timm transform (448², bicubic, normalised), then RGB -> BGR.
"""

import csv
import threading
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
    """Loaded on first use and kept; tag() may be called from several threads."""

    # ponytail: CPU tagging, ~1–3 s per upload; phase 10 decides GPU placement for bulk tagging.
    def __init__(self, model_dir: Path):
        self.dir = model_dir
        self._lock = threading.Lock()
        self._loaded = None

    @property
    def available(self) -> bool:
        return all((self.dir / f).is_file() for f in FILES)

    def _load(self):
        with self._lock:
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

        model, transform, names, categories = self._load()
        x = transform(_square(image))[None][:, [2, 1, 0]]
        with torch.inference_mode():
            probs = torch.sigmoid(model(x))[0].tolist()
        return pick(names, categories, probs)
