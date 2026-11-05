"""PixAI Tagger v1.0 (pixai-labs/pixai-tagger-v1.0, Apache-2.0): an image's tags in six
categories, and a prompt made of them in Anima's order.

The model and its preprocessing (scaled into a 1008² square, padded black) are vendored in
engine/pixai_model.py and built from the folder's config.json and model.safetensors; no remote
code runs.
"""

import gc
import json
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

from studio.engine import prompt, tags
from studio.engine.tags import CHARACTER, COPYRIGHT, GENERAL, METADATA, RATING, STYLE

# The model's categories (config.json tags_split) -> the stored numbers (engine/tags.py).
CATEGORIES = {
    "general": GENERAL, "character": CHARACTER, "copyright": COPYRIGHT,
    "style": STYLE, "meta": METADATA, "rating": RATING,
}  # fmt: skip
# The model card's per-category defaults (config.json category_best_threshold). Rating takes
# the best of its four instead, so every tagged image has a row and a prompt one rating.
THRESHOLDS = {GENERAL: 0.17, CHARACTER: 0.27, COPYRIGHT: 0.24, STYLE: 0.15, METADATA: 0.17}
# PixAI's ratings -> the ones Anima was trained with (engine/tags.py RATINGS).
RATINGS = {"rating:g": "safe", "rating:s": "sensitive", "rating:q": "nsfw", "rating:e": "explicit"}
FILES = ("config.json", "model.safetensors")
FETCH = "python tools/fetch_models.py pixai-tagger-v1.0"


class TaggerUnavailable(Exception):
    pass


@dataclass
class Tag:
    name: str  # Danbooru spelling, underscores
    category: int  # engine/tags.py
    score: float


def pick(names: list[str], categories: list[int], probs: list[float]) -> list[Tag]:
    """The best rating, then each category's tags over its threshold, by score."""
    ratings = [Tag(n, c, p) for n, c, p in zip(names, categories, probs) if c == RATING]
    out = [max(ratings, key=lambda t: t.score)] if ratings else []
    for cat, threshold in THRESHOLDS.items():
        found = [Tag(n, c, p) for n, c, p in zip(names, categories, probs) if c == cat and p > threshold]
        out += sorted(found, key=lambda t: -t.score)
    return out


def to_prompt(found: list[Tag]) -> str:
    """Rating, counts, characters, copyright, then general, as tags.assemble orders them; style
    and meta stay out (stored for search only). Rendered with spaces and escaped for the engine 2
    weight syntax, since the prompt fills a new request."""
    def of(cat):
        return [tags.render(t.name) for t in found if t.category == cat]

    general = of(GENERAL)
    counts = [t for t in general if tags.COUNT.match(t) or t == "no humans"]
    ordered = [
        *(RATINGS.get(t.name, t.name) for t in found if t.category == RATING),
        *counts,
        *of(CHARACTER),
        *of(COPYRIGHT),
        *(t for t in general if t not in counts),
    ]
    return ", ".join(prompt.escape(t) for t in ordered)


def adherence(requested: list[str], found: set[str], vocabulary: frozenset[str]) -> dict:
    """How much of an expansion's request the render shows: each requested tag (normalised) the
    tagger found, missed, or could not have found (outside its vocabulary: not counted)."""
    out = {"found": [], "missed": [], "outside": []}
    for t in dict.fromkeys(requested):
        out["outside" if t not in vocabulary else "found" if t in found else "missed"].append(t)
    return out


def _model(cfg: dict, weights: dict):
    """The model built on the meta device (no random init of 486M weights) with `weights`
    assigned; its rope tables, complex buffers outside the file, made again on the CPU."""
    import torch

    from studio.engine import pixai_model

    with torch.device("meta"):
        model = pixai_model.ViTDetCls(pixai_model.ViTDetClsConfig(**cfg))
    model.load_state_dict(weights, strict=True, assign=True)
    for m in model.modules():
        if isinstance(m, pixai_model.Attention) and m.use_rope:
            m._setup_rope_freqs()
    return model.eval()


def _build(folder: Path):
    """The fp32 model, its config, and each output's name and category."""
    from safetensors.torch import load_file

    cfg = json.loads((folder / "config.json").read_text(encoding="utf-8"))
    categories = [CATEGORIES[c] for c, n in cfg["tags_split"] for _ in range(n)]
    return _model(cfg, load_file(folder / "model.safetensors")), cfg, cfg["tags"], categories


class Tagger:
    """Loaded on first use and kept in system RAM (fp32, 1.9 GB); tag() may be called from
    several threads. While the model registry allows it (`gpu_ok`, set by ModelRegistry for its
    small models: the GPU lent to them), a bf16 copy (1 GB) runs on the GPU and stays there until
    release()."""

    def __init__(self, model_dir: Path):
        self.dir = model_dir
        self._lock = threading.Lock()
        self._loaded = None
        self._gpu = None  # the bf16 copy on the GPU
        self._vocabulary: frozenset[str] | None = None
        self.gpu_ok = lambda: False
        self.last_seconds: float | None = None  # the last tag() call, for /health

    @property
    def available(self) -> bool:
        return all((self.dir / f).is_file() for f in FILES)

    def _load(self):
        """Called with the lock held."""
        if self._loaded is None:
            if not self.available:
                raise TaggerUnavailable(f"PixAI Tagger not found in {self.dir}; run `{FETCH}`")
            self._loaded = _build(self.dir)
        return self._loaded

    def tag(self, image: Image.Image) -> list[Tag]:
        return pick(*self._scores(image))

    def scores(self, image: Image.Image) -> list[Tag]:
        """Every output with its score, under the thresholds too."""
        return [Tag(*t) for t in zip(*self._scores(image), strict=True)]

    def _scores(self, image: Image.Image):
        import torch

        from studio.engine import pixai_model

        with self._lock:
            start = time.perf_counter()
            model, cfg, names, categories = self._load()
            x = pixai_model.preprocess(image, cfg["img_size"])
            if self.gpu_ok():
                if self._gpu is None:
                    # A copy: the fp32 weights in RAM stay exact for CPU runs. Weights only
                    # become bf16; Module.to(dtype) would drop the rope tables' imaginary part.
                    weights = {k: v.to("cuda", torch.bfloat16) for k, v in model.state_dict().items()}
                    self._gpu = _model(cfg, weights).to("cuda")
                model, x = self._gpu, x.to("cuda", torch.bfloat16)
            else:
                self._release()
            with torch.inference_mode():
                probs = torch.sigmoid(model(x).float())[0].tolist()
            self.last_seconds = time.perf_counter() - start
        return names, categories, probs

    def vocabulary(self) -> frozenset[str]:
        """Every name the model can output, from config.json alone; empty when not installed."""
        if self._vocabulary is None and self.available:
            cfg = json.loads((self.dir / "config.json").read_text(encoding="utf-8"))
            self._vocabulary = frozenset(cfg["tags"])
        return self._vocabulary or frozenset()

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
