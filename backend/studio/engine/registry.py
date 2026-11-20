"""Models as named groups: at most one on the GPU, as many in system RAM as the budget allows.

A group leaves the GPU for system RAM when another is fetched, and comes back without a reload.
Before a group is loaded from disk, the least recently used others are dropped from RAM until it
fits: within `ram_budget_gb`, and within what the machine has free right now. Groups of another
family never stay alongside: fetching one drops them first (Anima's 7 GB beside Wan's 34 GB paged
a 64 GB machine for minutes; user choice 2026-09-26).
"""

import gc
import json
import logging
import re
from collections import Counter, OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from studio.engine import timing
from studio.settings import Settings

log = logging.getLogger(__name__)

ANIMA = "anima-2.9b"
ANIMA_FOLDER = "diffusion_models/anima-2.9b"
ANIMA_BASE_FOLDER = "diffusion_models/anima-base"  # read only by tools/convert_anima29b.py
# Written by tools/convert_anima29b.py: base block b sits at block_map[b] in 2.9B.
BLOCK_MAP = "block_map.json"
# Written by tools/quantize_anima.py into ANIMA_FOLDER; read with STUDIO_ANIMA_INT8 (speed plan 3).
ANIMA_INT8 = "anima-2.9b-int8-convrot.safetensors"
# The block linears it holds in INT8, by diffusers module name. Cross-attention k and v stay bf16:
# over 512 text rows INT8 is slower (0.099 vs 0.050 ms).
INT8_LINEARS = re.compile(r"^transformer_blocks\.\d+\.(?:attn1\.(?:to_q|to_k|to_v|to_out\.0)|attn2\.(?:to_q|to_out\.0)|ff\.net\.0\.proj|ff\.net\.2)$")
CONVROT = 256
# Anima offloaded: the 2.9B transformer, Qwen3-0.6B and the VAE, in bf16 (parameter count × 2 B).
ANIMA_RAM_GB = 7.0
GiB = 1024**3


@dataclass(frozen=True)
class Group:
    load: Callable[[], Any]
    ram_gb: float = 0.0  # what the group holds in system RAM once loaded
    family: str = ""  # groups of different families are never resident together


class ModelRegistry:
    def __init__(
        self,
        loaders: dict[str, Callable[[], Any] | Group],
        before_gpu: Callable[[], None] | None = None,
        ram_budget_gb: float = 52.0,
        available_gb: Callable[[], float] | None = None,
        smalls: dict[str, Any] | None = None,
    ):
        self._groups = {n: g if isinstance(g, Group) else Group(g) for n, g in loaders.items()}
        # Small models kept beside whichever group is loaded (the tagger): each has residency(),
        # release() (off the GPU) and unload(). They leave the GPU first when a group needs it,
        # and ask small_on_gpu() where to run.
        self.smalls = smalls or {}
        for s in self.smalls.values():
            s.gpu_ok = self.small_on_gpu
        # Called before a model is loaded onto or moved back to the GPU; raises when another
        # process (a local LLM) still holds it. The one gate for every job and every path.
        self.before_gpu = before_gpu
        self.ram_budget_gb = ram_budget_gb
        self._available_gb = available_gb or _available_gb
        self._models: OrderedDict[str, Any] = OrderedDict()  # least recently used first
        self.loaded: str | None = None  # the group on the GPU (or last there, when offloaded)
        self._offloaded = False
        # Whether the small models may use the GPU; written on the GPU thread only, read by
        # small_on_gpu() from any. False until something is known about who holds the GPU.
        self._small_gpu = False
        # Per model: loads from disk, and moves back to the GPU from system RAM. /health reports
        # them, so a round trip through a subprocess (upscale) is checked by numbers, not logs.
        self.loads: Counter[str] = Counter()
        self.moves: Counter[str] = Counter()

    def has(self, name: str) -> bool:
        """Whether this registry loads `name` (a test's registry loads nothing)."""
        return name in self._groups

    def get(self, name: str) -> Any:
        if name == self.loaded and not self._offloaded:
            self._models.move_to_end(name)
            return self._models[name]
        family = self._groups[name].family
        for other in [n for n in self._models if self._groups[n].family != family]:
            log.info("dropping model %s: %s is another family", other, name)
            self.drop(other)
        self.offload()  # whichever group is on the GPU goes to system RAM first
        if self.before_gpu:
            self.before_gpu()  # raising leaves every model in system RAM for the next job
        if name in self._models:
            log.info("moving model %s back to the GPU", name)
            with timing.phase("model move"):
                self._models[name].to("cuda")
            self.moves[name] += 1
        else:
            self._make_room(name)
            log.info("loading model %s", name)
            with timing.phase("model load"):
                self._models[name] = self._groups[name].load()
            self.loads[name] += 1
        self._models.move_to_end(name)
        self.loaded, self._offloaded = name, False
        return self._models[name]

    def offload(self) -> None:
        """Move the group on the GPU to system RAM and free its VRAM, so another group or
        process (a local LLM, SeedVR2) can use the GPU; the next get() moves it back. Parameters
        keep their identity through .to(), so LoRA state keyed by them stays valid. Small
        models leave the GPU first, and stay off it until a get() or lend_to_smalls(): whoever
        asked for the GPU (a local LLM, a group about to load) has it."""
        self._release_smalls()
        model = self._models.get(self.loaded)
        if model is None or self._offloaded:
            return
        log.info("offloading model %s to system RAM", self.loaded)
        with timing.phase("model move"):
            model.to("cpu")
            self._offloaded = True
            gc.collect()
            _empty_cuda_cache()

    def resident_gb(self, name: str) -> float:
        """A resident group's size in system RAM; Anima's LoRA backups count toward it."""
        backups = getattr(getattr(self._models.get(name), "studio_lora", None), "backups", {})
        return self._groups[name].ram_gb + sum(t.numel() * t.element_size() for t in backups.values()) / GiB

    def _make_room(self, name: str) -> None:
        need = self._groups[name].ram_gb
        while self._models:
            used = sum(self.resident_gb(n) for n in self._models)
            if used + need <= self.ram_budget_gb and need <= self._available_gb():
                return
            victim = next(iter(self._models))  # least recently used
            log.info("dropping model %s from system RAM to make room for %s", victim, name)
            self.drop(victim)

    def drop(self, name: str) -> None:
        """Forget a resident group: its RAM and VRAM go back; the next get() loads it again. It
        moves to the CPU first, which unpins Wan's pinned RAM before that memory is freed."""
        model = self._models.pop(name, None)
        if model is None:
            return
        model.to("cpu")
        del model
        if self.loaded == name:
            self.loaded = None
        gc.collect()
        _empty_cuda_cache()

    def clear(self) -> None:
        """Drop every group, for a process that needs the machine's RAM and VRAM (SeedVR2 on a
        clip, after Wan)."""
        self._release_smalls()
        for name in list(self._models):
            self.drop(name)

    def _release_smalls(self) -> None:
        # The flag first: a tag() that starts now runs on the CPU, and release() waits for one
        # already running on the GPU to finish.
        self._small_gpu = False
        for s in self.smalls.values():
            s.release()

    def lend_to_smalls(self) -> None:
        """The GPU for the small models alone (the tag backfill): every group off it, and past
        the before_gpu gate."""
        self.offload()
        if self.before_gpu:
            self.before_gpu()
        self._small_gpu = _cuda()

    def lend_if_cheap(self) -> None:
        """Inside a job, between its models (never while one is mid-run): the GPU for the small
        models when what holds it moves cheaply, nothing or an image group (Anima: about 2.5 s to
        system RAM, 1.5 s back on the next get(); MOSS's 5 GiB alike). A video group stays, and so
        does a GPU another process holds (before_gpu refuses); the small models then run on the CPU."""
        if self._small_gpu:
            return
        if self.loaded is not None and not self._offloaded and self._groups[self.loaded].family not in ("anima", "moss"):
            return
        try:
            self.lend_to_smalls()
        except Exception as e:  # noqa: BLE001 - a local LLM holds the GPU: the CPU, and the job goes on
            log.info("small models stay on the CPU: %s", e)

    def small_on_gpu(self) -> bool:
        """Whether a small model may run on the GPU now: only while it is lent to them
        (lend_to_smalls). Never beside a group: PixAI's 1 GB beside Anima's 8 GB spilled past the
        10 GB card (a render stalled at its first step, a tag took 189 s instead of 1)."""
        return self._small_gpu

    def status(self) -> dict[str, str]:
        """Per group and small model: "gpu", "ram" or "disk" (not loaded)."""
        out = {n: "ram" if n in self._models else "disk" for n in self._groups}
        if self.loaded in self._models and not self._offloaded:
            out[self.loaded] = "gpu"
        return out | {n: s.residency() for n, s in self.smalls.items()}

    def unload(self, name: str) -> None:
        """Forget a group or a small model; KeyError for a name it does not know."""
        if name in self.smalls:
            self.smalls[name].unload()
        elif name in self._groups:
            self.drop(name)
        else:
            raise KeyError(name)


def _available_gb() -> float:
    import psutil

    return psutil.virtual_memory().available / GiB


def gpu_name() -> str | None:
    import torch

    return torch.cuda.get_device_name(0) if torch.cuda.is_available() else None


def _cuda() -> bool:
    import torch

    return torch.cuda.is_available()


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


def load_int8_transformer(folder: Path) -> Any:
    """Anima's transformer from ANIMA_INT8: built on meta from the folder's config, the file's
    quantized layers swapped for QuantLinear, then filled from it, on the CPU."""
    import torch
    from accelerate import init_empty_weights
    from diffusers import CosmosTransformer3DModel
    from safetensors.torch import load_file

    from studio.engine import quant

    path = folder / ANIMA_INT8
    if not path.is_file():
        raise RuntimeError(f"{path} not found (STUDIO_ANIMA_INT8 is on); run `python tools/quantize_anima.py`")
    with init_empty_weights():
        model = CosmosTransformer3DModel.from_config(CosmosTransformer3DModel.load_config(folder / "transformer"))
    sd = load_file(path)
    prefixes = {k.removesuffix("comfy_quant") for k in sd if k.endswith(".comfy_quant")}
    formats = {p: (quant.layer_format(sd, p), quant.convrot_group(sd, p)) for p in prefixes}
    replaced = {f"{n}." for n in quant.quantize(model, formats)}
    if replaced != prefixes:
        raise RuntimeError(f"{path.name}: quantized layers match no Linear: {sorted(prefixes - replaced)[:3]}")
    state = {k: v if v.dtype == torch.int8 else v.to(torch.bfloat16)
             for k, v in sd.items() if not k.endswith(quant.QUANT_SUFFIXES)}  # fmt: skip
    model.load_state_dict(state, strict=True, assign=True)
    for p in prefixes:
        model.get_submodule(p[:-1]).scale = quant.layer_scale(sd, p)
    return model.eval().requires_grad_(False)


def load_anima(settings: Settings) -> Any:
    import torch
    from diffusers import ModularPipeline

    from studio.engine import attention, lllite, lora, parity, snapref

    from studio.engine import quant

    if settings.anima_int8 and (problem := quant.kitchen_problem()):
        # The eager INT8 fallback would run instead (2–18× slower than kitchen, phase 9): refuse
        # rather than pass it off as the measured INT8 path.
        raise RuntimeError(f"STUDIO_ANIMA_INT8 is on, but {problem}; or set STUDIO_ANIMA_INT8=0 on the settings screen")
    folder = settings.models_dir / ANIMA_FOLDER
    check_modular_index(folder)
    pipe = ModularPipeline.from_pretrained(str(folder))
    parity.install(pipe)
    if settings.anima_int8:
        pipe.load_components([n for n in pipe.pretrained_component_names if n != "transformer"], dtype=torch.bfloat16)
        pipe.update_components(transformer=load_int8_transformer(folder))
    else:
        pipe.load_components(dtype=torch.bfloat16)
    pipe.to("cuda")
    if settings.vae_tiling:
        pipe.vae.enable_tiling()
    attention.select(pipe.transformer, pipe.text_conditioner, sage=settings.sage)
    lllite.install(pipe, folder / BLOCK_MAP)  # before compile: the graph is traced over it
    snapref.install(pipe, settings.snapref_path, folder / BLOCK_MAP)  # after the LLLites: it wraps their linears
    if settings.step_cache > 0:  # after the LLLites, which sit inside the blocks it hooks; before compile
        from studio.engine import step_cache

        step_cache.install(pipe, settings.step_cache)
    if settings.compile:
        # Every set of active LLLites (none, inpainting, each control, stacks) is its own graph;
        # past dynamo's default of 8 the transformer would silently run eager.
        torch._dynamo.config.recompile_limit = 64
        pipe.transformer.compile()  # lazy: the first forward pays for it
        if settings.step_cache > 0:
            step_cache.compile_blocks(pipe)
    lora.attach(pipe, folder / BLOCK_MAP)
    return pipe


def default_registry(
    settings: Settings, before_gpu: Callable[[], None] | None = None, smalls: dict[str, Any] | None = None
) -> ModelRegistry:
    from studio.engine import birefnet, flux3, freefield_krea, freefield_text, freefield_upscale, freefield_z, h3, moge3, moss, wan, qwen21, qwen2509

    groups = {
        birefnet.NAME: Group(lambda: birefnet.load(settings.models_dir), 1.0, "birefnet"),
        flux3.NAME: Group(lambda: flux3.load(settings.models_dir), 12.0, "flux3"),
        qwen2509.NAME: Group(lambda: qwen2509.load(settings.models_dir), 31.0, "qwen2509"),
        freefield_z.NAME: Group(lambda: freefield_z.Models(settings.models_dir), 12.0, "z-image"),
        freefield_krea.NAME: Group(lambda: freefield_krea.Models(settings.models_dir), 23.0, "krea2"),
        freefield_upscale.NAME: Group(lambda: freefield_upscale.Models(settings.models_dir), 4.0, "seedvr2"),
        freefield_text.MOSS: Group(lambda: freefield_text.MossImage(settings.models_dir), 7.0, "freefield-moss"),
        **{name: Group(lambda n=name: freefield_text.load(settings.models_dir, n), 8.0, name)
           for name in (freefield_text.MOSS_WRITER, freefield_text.FLUX_WRITER)},
        "moge2-vitl": Group(lambda: moge3.load_v2(settings.models_dir), 1.5, "moge2"),
        moge3.NAME: Group(lambda: moge3.load(settings.models_dir), 3.0, "moge3"),
        qwen21.NAME: Group(lambda: qwen21.load(settings.models_dir / qwen21.FOLDER), 20.0, "qwen21"),
        ANIMA: Group(lambda: load_anima(settings), ANIMA_RAM_GB, "anima"),
        wan.WAN: Group(
            lambda: wan.load(settings.wan_high_path, settings.wan_low_path, settings.umt5_path,
                             settings.wan_vae_path, sage=settings.sage),
            wan.WAN_RAM_GB,
            "wan",
        ),
        # Its own family: fetching it drops Wan and Anima (25 GiB beside 34 would page the machine).
        h3.H3: Group(lambda: h3.load(settings.h3_dir, sage=settings.sage), h3.H3_RAM_GB, "h3"),
        # Base and SFT: one family, so both may wait in system RAM, never beside another family.
        **{
            group: Group(lambda v=variant: moss.load(settings.moss_dir, v, vae_tiling=settings.vae_tiling),
                         moss.MOSS_RAM_GB, "moss")
            for variant, (group, _) in moss.VARIANTS.items()
        },
    }
    return ModelRegistry(groups, before_gpu, settings.ram_budget_gb, smalls=smalls)
