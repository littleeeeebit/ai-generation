import contextlib
from types import SimpleNamespace

import pytest
import torch
from diffusers.guiders import ClassifierFreeGuidance
from diffusers.hooks import MagCacheConfig
from diffusers.models.transformers.transformer_cosmos import CosmosTransformerBlock
from studio import settings as settings_mod
from studio.engine import step_cache

DIM = 16


class FakeTransformer(torch.nn.Module):
    """Anima's shape where the cache sees it: real Cosmos blocks in `transformer_blocks`, called
    positionally as CosmosTransformer3DModel calls them."""

    def __init__(self, blocks: int = 4):
        super().__init__()
        torch.manual_seed(0)
        self.transformer_blocks = torch.nn.ModuleList(
            CosmosTransformerBlock(2, DIM // 2, DIM, adaln_lora_dim=4) for _ in range(blocks)
        )
        for w in self.parameters():  # AdaLN-zero gates start at 0: every block would add nothing
            torch.nn.init.normal_(w, std=0.3)
        self.computed = [0] * blocks  # per block: forwards that ran its attention
        for i, b in enumerate(self.transformer_blocks):
            b.attn1.register_forward_hook(lambda *_, i=i: self.computed.__setitem__(i, self.computed[i] + 1))

    def forward(self, x):
        context, emb = torch.ones(1, 3, DIM), torch.ones(1, DIM)  # a zero timestep embedding shuts every gate
        for b in self.transformer_blocks:
            x = b(x, context, emb)
        return x


def pipe():
    p = SimpleNamespace(transformer=FakeTransformer(), guider=ClassifierFreeGuidance(guidance_scale=4.5))
    step_cache.install(p, 0.06)
    return p


def run(p, steps: int, n: int, passes: int = 1, cached: bool = True) -> list[bool]:
    """The first `n` steps of a `steps`-step run of Anima's loop, a forward per guider pass, each
    prepared and cleaned up as the loop does; per forward, whether the head block computed."""
    computed = []
    with step_cache.active(p, steps) if cached else contextlib.nullcontext():
        for i in range(n):
            p.guider.set_state(step=i, num_inference_steps=steps, timestep=torch.tensor(1.0))
            for _ in range(passes):
                before = p.transformer.computed[0]
                p.guider.prepare_models(p.transformer)
                with torch.no_grad():
                    p.transformer(torch.randn(1, 8, DIM))
                p.guider.cleanup_models(p.transformer)
                computed.append(p.transformer.computed[0] > before)
    return computed


C, S = True, False


def test_while_active_steps_after_the_first_fifth_skip_up_to_three_in_a_row():
    p = pipe()
    # 20 steps: the first 4 (retention 0.2) compute, then three skip and one computes, and so on
    assert run(p, 20, 12) == [C, C, C, C, S, S, S, C, S, S, S, C]
    assert p.transformer.computed == [6, 6, 6, 6]  # a skipped step runs no block at all


def test_installed_but_not_active_every_step_computes():
    p = pipe()
    assert run(p, 20, 12, cached=False) == [C] * 12
    run(p, 20, 6)
    assert p.transformer.studio_step_cache.threshold == step_cache.IDLE  # active() ends idle again


def test_each_guider_pass_keeps_its_own_cache():
    p = pipe()
    # Each pass counts its own steps. One shared state would count both passes as steps, leave
    # the retention steps after step 1, and skip in another rhythm.
    assert run(p, 20, 8, passes=2) == [x for x in [C, C, C, C, S, S, S, C] for _ in range(2)]


def test_step_0_starts_a_new_image_from_an_empty_cache():
    p = pipe()
    run(p, 20, 6)
    assert run(p, 20, 4) == [C] * 4  # a new image: its retention steps compute again


def test_compile_blocks_runs_every_computed_block_through_its_compiled_forward(monkeypatch):
    p = pipe()
    calls = []

    def compile(fn):  # stands in for torch.compile: counts what runs through the compiled function
        return lambda *a, **k: (calls.append(fn), fn(*a, **k))[1]

    monkeypatch.setattr(step_cache.torch, "compile", compile)
    step_cache.compile_blocks(p)
    assert run(p, 20, 8) == [C, C, C, C, S, S, S, C]
    assert len(calls) == 4 * 5  # every block of the 5 computed steps; the hooks' own logic unchanged


def test_the_cache_runs_only_on_the_trajectory_it_was_calibrated_on():
    assert step_cache.eligible("euler", "sgm_uniform", 3.0, 30, 1.0)
    assert not step_cache.eligible("euler", "sgm_uniform", 3.0, 10, 1.0)  # Turbo's steps
    assert not step_cache.eligible("euler", "sgm_uniform", 3.0, 30, 0.6)  # a redraw from a source
    assert not step_cache.eligible("er_sde", "sgm_uniform", 3.0, 30, 1.0)


def test_active_leaves_a_cache_the_bench_applied_as_configured():
    p = SimpleNamespace(transformer=FakeTransformer(), guider=ClassifierFreeGuidance(guidance_scale=4.5))
    config = MagCacheConfig(threshold=0.12, num_inference_steps=30, mag_ratios=[1.0] * 30)
    step_cache.apply(p, config)
    with step_cache.active(p, 20):
        assert (config.threshold, config.num_inference_steps, config.mag_ratios.tolist()) == (0.12, 30, [1.0] * 30)
    step_cache.remove(p)
    step_cache.install(p, 0.06)  # the shipped cache, on the same transformer afterwards
    with step_cache.active(p, 20):
        assert p.transformer.studio_step_cache.threshold == 0.06


def test_remove_takes_every_hook_off():
    p = pipe()
    step_cache.remove(p)
    assert run(p, 20, 8) == [C] * 8


@pytest.mark.parametrize(("value", "ok"), [("0", True), ("0.08", True), ("1", False), ("-0.1", False), ("x", False)])
def test_the_threshold_setting_takes_0_to_below_1(value, ok):
    if ok:
        assert settings_mod.check("STUDIO_STEP_CACHE", value) == value
    else:
        with pytest.raises(ValueError, match="0\\(끔\\) 이상 1 미만"):
            settings_mod.check("STUDIO_STEP_CACHE", value)
