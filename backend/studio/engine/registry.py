"""Models: name -> loader, at most one resident on the GPU (phase 1)."""

import gc
import json
import logging
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

from studio.settings import Settings

log = logging.getLogger(__name__)

ANIMA = "anima-2.9b"
ANIMA_FOLDER = "anima-2.9b-diffusers"
# Written by tools/convert_anima29b.py: base block b sits at block_map[b] in 2.9B.
BLOCK_MAP = "block_map.json"


class ModelRegistry:
    # ponytail: one resident model, evict on switch. The VRAM budget + LRU of B1 arrive in phase 6
    # behind this same get() signature.
    def __init__(
        self,
        loaders: dict[str, Callable[[], Any]],
        before_gpu: Callable[[], None] | None = None,
    ):
        self._loaders = loaders
        # Called before a model is loaded onto or moved back to the GPU; raises when another
        # process (a local LLM) still holds it. The one gate for every job and every path.
        self.before_gpu = before_gpu
        self._model: Any = None
        self.loaded: str | None = None
        self._offloaded = False
        # Per model: loads from disk, and moves back to the GPU from system RAM. /health reports
        # them, so a round trip through a subprocess (upscale) is checked by numbers, not logs.
        self.loads: Counter[str] = Counter()
        self.moves: Counter[str] = Counter()

    def get(self, name: str) -> Any:
        if name != self.loaded:
            self._model, self.loaded = None, None
            gc.collect()
            _empty_cuda_cache()
            if self.before_gpu:
                self.before_gpu()
            log.info("loading model %s", name)
            self._model = self._loaders[name]()
            self.loaded = name
            self.loads[name] += 1
        elif self._offloaded:
            if self.before_gpu:
                self.before_gpu()  # raising leaves the model in system RAM for the next job
            log.info("moving model %s back to the GPU", name)
            self._model.to("cuda")
            self.moves[name] += 1
        self._offloaded = False
        return self._model

    def offload(self) -> None:
        """Move the resident model to system RAM and free its VRAM, so another process (a local
        LLM, SeedVR2) can use the GPU; the next get() moves it back. Parameters keep their identity
        through .to(), so LoRA state keyed by them stays valid."""
        if self._model is None or self._offloaded:
            return
        log.info("offloading model %s to system RAM", self.loaded)
        self._model.to("cpu")
        self._offloaded = True
        gc.collect()
        _empty_cuda_cache()


def gpu_name() -> str | None:
    import torch

    return torch.cuda.get_device_name(0) if torch.cuda.is_available() else None


def _empty_cuda_cache() -> None:
    import sys

    if "torch" in sys.modules:
        sys.modules["torch"].cuda.empty_cache()


def check_modular_index(folder: Path) -> None:
    """Every component entry must point at `folder` itself, or loading would reach elsewhere."""
    fix = "run `python tools/convert_anima29b.py --force`"
    index = folder / "modular_model_index.json"
    if not index.is_file():
        raise RuntimeError(f"{index} not found; {fix}")
    for name, entry in json.loads(index.read_text(encoding="utf-8")).items():
        if not isinstance(entry, list):
            continue
        source = entry[2].get("pretrained_model_name_or_path")
        # Resolved: a data dir that reaches models/ through a junction is the same folder.
        if source is not None and Path(source).resolve() != folder.resolve():
            raise RuntimeError(
                f"{name} in {index} points at {source!r}, not this folder (was it moved?); {fix}"
            )


def load_anima(settings: Settings) -> Any:
    import torch
    from diffusers import ModularPipeline

    from studio.engine import attention, lllite, lora, parity

    folder = settings.models_dir / ANIMA_FOLDER
    check_modular_index(folder)
    pipe = ModularPipeline.from_pretrained(str(folder))
    parity.install(pipe)
    pipe.load_components(dtype=torch.bfloat16)
    pipe.to("cuda")
    if settings.vae_tiling:
        pipe.vae.enable_tiling()
    attention.select(pipe.transformer, pipe.text_conditioner, sage=settings.sage)
    lllite.install(pipe, folder / BLOCK_MAP)  # before compile: the graph is traced over it
    if settings.compile:
        # Every set of active LLLites (none, inpainting, each control, stacks) is its own graph;
        # past dynamo's default of 8 the transformer would silently run eager.
        torch._dynamo.config.recompile_limit = 64
        pipe.transformer.compile()  # lazy: the first forward pays for it
    lora.attach(pipe, folder / BLOCK_MAP)
    return pipe


def default_registry(
    settings: Settings, before_gpu: Callable[[], None] | None = None
) -> ModelRegistry:
    return ModelRegistry({ANIMA: lambda: load_anima(settings)}, before_gpu)
