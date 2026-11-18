"""A step cache on Anima's transformer: diffusers' MagCache, which skips whole forwards while the
calibrated change between steps stays small and reuses the residual of the last computed one
(speed plan 1: 1.76x at the smallest pixel difference of the three caches measured).

Two things diffusers leaves to its own pipelines, done here for Anima's modular one:

- `CosmosTransformerBlock` is not in diffusers' block registry, so the hooks cannot read its
  output. It returns one tensor, its hidden states.
- The cache keeps one state per pass and needs to be told which pass is running. Anima's loop runs
  one forward per guider batch (CFG: the conditional pass, then the unconditional one) and names
  none, so the guider names them as it prepares each (`pass1`, `pass2`), and the first pass of
  step 0 resets every state: a new image never reuses the last one's residuals.

MagCache's ratios belong to one trajectory: RATIOS were calibrated on Anima-2.9B at euler,
sgm_uniform, shift 3, full denoise, 30 steps (tools/step_cache_bench.py). So the cache is installed
idle and skips only inside `active()`, which t2i sampling enters when its run matches that
trajectory (`eligible`); a redraw from a source, the face detailer and Turbo's 10 steps compute
every step. Installed at load, after the LLLites (they sit inside the blocks it hooks) and before
`compile`; the hooks keep their blocks out of the transformer's graph, so `compile_blocks` compiles
each block where its hook calls it.
"""

import contextlib
from collections.abc import Iterator
from typing import Any

import torch
from diffusers.hooks import (
    FirstBlockCacheConfig,
    HookRegistry,
    MagCacheConfig,
    TaylorSeerCacheConfig,
    apply_first_block_cache,
    apply_mag_cache,
    apply_taylorseer_cache,
)
from diffusers.hooks._helpers import TransformerBlockMetadata, TransformerBlockRegistry
from diffusers.hooks.hooks import CacheContext, _set_cache_context
from diffusers.hooks.mag_cache import nearest_interp
from diffusers.models.transformers.transformer_cosmos import CosmosTransformerBlock

# The conditional pass's residual magnitude ratios, step to step, over a 30-step uncached render
# (prompt 0 of tools/speed_gate.py, seed 101, CFG 4.5), 2026-10-29.
RATIOS = [1.0, 0.9994, 0.9979, 0.9992, 0.9977, 0.9971, 0.998, 0.993, 0.9981, 0.9976, 0.9968, 0.9981, 0.9978, 0.9969,
          0.9987, 0.9977, 0.9942, 0.9978, 0.9979, 0.9937, 0.9957, 0.9915, 0.9912, 0.9873, 0.9828, 0.9784, 0.9613, 0.9408,
          0.8956, 0.7943]
IDLE = -1.0  # a threshold no accumulated error is under: every step computes
MIN_STEPS = 20  # below this the steps are too far apart for ratios interpolated from 30

APPLY = {
    FirstBlockCacheConfig: apply_first_block_cache,
    MagCacheConfig: apply_mag_cache,
    TaylorSeerCacheConfig: apply_taylorseer_cache,
}
# Every hook name the three register, for remove().
HOOKS = ("fbc_leader_block_hook", "fbc_block_hook", "mag_cache_leader_block_hook", "mag_cache_block_hook",
         "taylorseer_cache")


def install(pipe, threshold: float) -> None:
    """MagCache on `pipe.transformer`, idle until `active()`; `threshold` is what it skips under
    then (STUDIO_STEP_CACHE)."""
    apply(pipe, MagCacheConfig(threshold=IDLE, num_inference_steps=len(RATIOS), mag_ratios=list(RATIOS)))
    pipe.transformer.studio_step_threshold = threshold


def compile_blocks(pipe) -> None:
    """Each block's own forward compiled where its cache hook calls it. The hooks are
    `torch.compiler.disable`d, so the whole-transformer compile breaks its graph at every block and
    would leave all 40 to run eager, skipping or not (Turbo: 0.50 -> 0.64 s/step)."""
    for block in pipe.transformer.transformer_blocks:
        registry = HookRegistry.check_if_exists_or_initialize(block)
        for name in HOOKS:
            if (hook := registry.get_hook(name)) is not None and hook.fn_ref.original_forward is not None:
                hook.fn_ref.original_forward = torch.compile(hook.fn_ref.original_forward)


def eligible(sampler: str, scheduler: str, shift: float, steps: int, denoise: float) -> bool:
    """Whether a run follows the trajectory RATIOS were calibrated on."""
    return (sampler, scheduler, shift, denoise) == ("euler", "sgm_uniform", 3.0, 1.0) and steps >= MIN_STEPS


@contextlib.contextmanager
def active(pipe, steps: int) -> Iterator[None]:
    """The cache `install` put on the transformer skipping for one sampling run of `steps` steps;
    a no-op without one, and on a cache `apply` put there (the bench's candidates run as configured).
    The hooks share one config object, so setting it here reaches all of them."""
    transformer = getattr(pipe, "transformer", None)
    config = getattr(transformer, "studio_step_cache", None)
    if not isinstance(config, MagCacheConfig) or getattr(transformer, "studio_step_threshold", None) is None:
        yield
        return
    config.num_inference_steps = steps
    config.mag_ratios = nearest_interp(torch.tensor(RATIOS), steps)
    config.threshold = pipe.transformer.studio_step_threshold
    try:
        yield
    finally:
        config.threshold = IDLE


def apply(pipe, config: Any) -> None:
    """Any of APPLY's caches on `pipe.transformer`, its passes named by `pipe.guider`; the bench
    measures each this way."""
    TransformerBlockRegistry.register(CosmosTransformerBlock, TransformerBlockMetadata(return_hidden_states_index=0))
    APPLY[type(config)](pipe.transformer, config)
    pipe.transformer.studio_step_cache = config
    pipe.transformer.studio_step_threshold = None  # not install's: active() leaves it as configured
    guider = pipe.guider
    if not getattr(type(guider), "_studio_names_passes", False):
        guider.__class__ = type(type(guider).__name__, (_NamesPasses, type(guider)), {})


def remove(pipe) -> None:
    """Every cache hook off the transformer (tools/step_cache_bench.py switches between caches)."""
    for m in pipe.transformer.modules():
        registry = getattr(m, "_diffusers_hook", None)
        for name in HOOKS:
            if registry is not None and registry.get_hook(name) is not None:
                registry.remove_hook(name, recurse=False)
    # The root keeps the registries it names passes on from its first use; the next cache may
    # hook other modules (TaylorSeer's proj_out).
    HookRegistry.check_if_exists_or_initialize(pipe.transformer).invalidate_child_registries_cache()
    pipe.transformer.studio_step_cache = None
    pipe.transformer.studio_step_threshold = None


class _NamesPasses:
    """Mixed in front of the pipeline's guider class: prepare_models names the pass about to run
    for the transformer's cache, and resets the cache on the first pass of step 0."""

    _studio_names_passes = True

    def prepare_models(self, denoiser) -> None:
        super().prepare_models(denoiser)
        if getattr(denoiser, "studio_step_cache", None) is None:
            return
        registry = HookRegistry.check_if_exists_or_initialize(denoiser)
        if self._step == 0 and self._count_prepared == 1:
            registry.reset_stateful_hooks()
        context = CacheContext(name=f"pass{self._count_prepared}", step_index=self._step,
                               num_inference_steps=self._num_inference_steps, timestep=self._timestep)
        _set_cache_context(denoiser, context)

    def cleanup_models(self, denoiser) -> None:
        try:
            super().cleanup_models(denoiser)
        finally:
            if getattr(denoiser, "studio_step_cache", None) is not None:
                _set_cache_context(denoiser, None)
