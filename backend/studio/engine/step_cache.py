"""A step cache on Anima's transformer: diffusers' block caches, which skip most of the
transformer on steps whose input barely changed and reuse what those blocks added last time
(speed plan 1).

Two things diffusers leaves to its own pipelines, done here for Anima's modular one:

- `CosmosTransformerBlock` is not in diffusers' block registry, so the hooks cannot read its
  output. It returns one tensor, its hidden states.
- The cache keeps one state per pass and needs to be told which pass is running. Anima's loop runs
  one forward per guider batch (CFG: the conditional pass, then the unconditional one) and names
  none, so the guider names them as it prepares each (`pass1`, `pass2`), and the first pass of
  step 0 resets every state: a new image never reuses the last one's residuals.

Installed at load, after the LLLites (they sit inside the blocks the hooks wrap) and before
`compile`, so the traced graph has both.
"""

from typing import Any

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
from diffusers.models.transformers.transformer_cosmos import CosmosTransformerBlock

APPLY = {
    FirstBlockCacheConfig: apply_first_block_cache,
    MagCacheConfig: apply_mag_cache,
    TaylorSeerCacheConfig: apply_taylorseer_cache,
}
# Every hook name the three register, for remove().
HOOKS = ("fbc_leader_block_hook", "fbc_block_hook", "mag_cache_leader_block_hook", "mag_cache_block_hook",
         "taylorseer_cache")


def install(pipe, config: Any) -> None:
    """The cache `config` (one of APPLY's) on `pipe.transformer`, its passes named by `pipe.guider`."""
    TransformerBlockRegistry.register(CosmosTransformerBlock, TransformerBlockMetadata(return_hidden_states_index=0))
    APPLY[type(config)](pipe.transformer, config)
    pipe.transformer.studio_step_cache = config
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
    pipe.transformer.studio_step_cache = None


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
        registry._set_context(f"pass{self._count_prepared}")

    def cleanup_models(self, denoiser) -> None:
        super().cleanup_models(denoiser)
        if getattr(denoiser, "studio_step_cache", None) is not None:
            HookRegistry.check_if_exists_or_initialize(denoiser)._set_context(None)
