from types import SimpleNamespace

import pytest
import torch
from diffusers.guiders import ClassifierFreeGuidance
from diffusers.hooks import FirstBlockCacheConfig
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


def pipe(threshold: float):
    p = SimpleNamespace(transformer=FakeTransformer(), guider=ClassifierFreeGuidance(guidance_scale=4.5))
    step_cache.install(p, FirstBlockCacheConfig(threshold=threshold))
    return p


def step(p, i: int, inputs: list[torch.Tensor]) -> list[torch.Tensor]:
    """One step of Anima's loop: a forward per guider pass, each prepared and cleaned up."""
    p.guider.set_state(step=i, num_inference_steps=30, timestep=torch.tensor(1.0))
    out = []
    for x in inputs:
        p.guider.prepare_models(p.transformer)
        with torch.no_grad():
            out.append(p.transformer(x))
        p.guider.cleanup_models(p.transformer)
    return out


def test_a_step_that_barely_changes_runs_only_the_head_block_and_reuses_the_rest():
    p = pipe(threshold=0.5)
    x = torch.randn(1, 8, DIM)
    [full] = step(p, 0, [x])
    assert p.transformer.computed == [1, 1, 1, 1]
    [cached] = step(p, 1, [x + 1e-3])
    assert p.transformer.computed == [2, 1, 1, 1]  # the head ran; blocks 1–3 were skipped
    # The head's new output plus what blocks 1–3 added at step 0
    assert torch.allclose(cached, full, atol=0.05) and not torch.equal(cached, full)


def test_a_step_that_changes_past_the_threshold_runs_every_block():
    p = pipe(threshold=0.01)
    x = torch.randn(1, 8, DIM)
    step(p, 0, [x])
    step(p, 1, [torch.randn(1, 8, DIM)])
    assert p.transformer.computed == [2, 2, 2, 2]


def test_each_guider_pass_keeps_its_own_cache():
    p = pipe(threshold=0.5)
    cond, uncond = torch.randn(1, 8, DIM), torch.randn(1, 8, DIM)
    step(p, 0, [cond, uncond])
    # Each pass compares with its own last step: both barely changed, so both skip. One shared
    # state would compare cond with uncond and run every block.
    step(p, 1, [cond + 1e-3, uncond + 1e-3])
    assert p.transformer.computed == [4, 2, 2, 2]


def test_step_0_starts_a_new_image_from_an_empty_cache():
    p = pipe(threshold=0.5)
    x = torch.randn(1, 8, DIM)
    step(p, 0, [x])
    step(p, 0, [x])  # the same input again, but a new image: nothing is reused
    assert p.transformer.computed == [2, 2, 2, 2]


def test_remove_takes_every_hook_off():
    p = pipe(threshold=0.5)
    x = torch.randn(1, 8, DIM)
    step(p, 0, [x])
    step_cache.remove(p)
    step(p, 1, [x])
    assert p.transformer.computed == [2, 2, 2, 2]


@pytest.mark.parametrize(("value", "ok"), [("0", True), ("0.08", True), ("1", False), ("-0.1", False), ("x", False)])
def test_the_threshold_setting_takes_0_to_below_1(value, ok):
    if ok:
        assert settings_mod.check("STUDIO_STEP_CACHE", value) == value
    else:
        with pytest.raises(ValueError, match="from 0"):
            settings_mod.check("STUDIO_STEP_CACHE", value)
