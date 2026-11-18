import math
import numpy as np
import pytest
import torch
from PIL import Image
from safetensors.torch import save_file
from torch import nn

from studio.engine import qwen21, quant


def test_simple_schedule_matches_pinned_euler_grid_without_second_shift():
    from diffusers import FlowMatchEulerDiscreteScheduler

    grid = [math.exp(.69) / (math.exp(.69) + 1 / (i / 10000) - 1) for i in range(1, 10001)]
    expected = [grid[-(1 + int(i * len(grid) / 25))] for i in range(25)]
    scheduler = FlowMatchEulerDiscreteScheduler(shift=1, use_dynamic_shifting=False, shift_terminal=None)
    scheduler.set_timesteps(sigmas=qwen21.simple_sigmas(25))
    np.testing.assert_allclose(scheduler.sigmas[:-1].numpy(), expected, rtol=1e-6)
    assert scheduler.sigmas[-1] == 0


def test_fused_mlp_chunks_preserve_gate_order_and_tail():
    torch.manual_seed(7)
    model = qwen21.FusedMLP(8, 12)
    x = torch.randn(2, 513, 8)
    gate, up = model.gate_up(x).chunk(2, -1)
    torch.testing.assert_close(model(x), model.out(torch.nn.functional.silu(gate) * up))


def test_embedding_dequantizes_selected_rotated_rows():
    weight = torch.arange(40, dtype=torch.float32).reshape(10, 4) / 10
    encoded, scale = quant.quantize_weight(weight, 4)
    embedding = qwen21.QuantEmbedding(encoded, scale, 4)
    ids = torch.tensor([[9, 0, 9], [3, 5, 1]])
    expected = quant.rotate(encoded.float() * scale, 4).to(torch.bfloat16)[ids]
    torch.testing.assert_close(embedding(ids), expected)


def test_lora_validation_is_atomic_and_preserves_pinned_strength(tmp_path):
    model = nn.Module()
    model.layer = quant.QuantLinear(4, 6, False, quant.INT8)
    path = tmp_path / 'synthetic.safetensors'
    weights = {'diffusion_model.layer.lora_A.weight': torch.ones(2, 4),
               'diffusion_model.layer.lora_B.weight': torch.ones(6, 2)}
    save_file({**weights, 'unknown': torch.ones(1)}, path)
    with pytest.raises(ValueError, match='unsupported'):
        qwen21.attach_lora(model, path, .8)
    assert model.layer.loras == []
    save_file(weights, path)
    qwen21.attach_lora(model, path, .8)
    assert len(model.layer.loras) == 1 and model.layer.loras[0][2] == .8


def test_cancelled_native_call_releases_models_and_runtime_loras(monkeypatch, tmp_path):
    transformer = nn.Sequential(quant.QuantLinear(4, 4, False, quant.INT8))
    released = []
    class Pipe:
        def __call__(self, **kwargs):
            assert kwargs['true_cfg_scale'] == 1 and kwargs['use_kv_cache'] is False
            assert kwargs['width'] == 64 and kwargs['height'] == 96
            transformer[0].loras.append((torch.ones(1, 4), torch.ones(4, 1), .8))
            return kwargs['callback_on_step_end'](self, 0, 1, {})
    pipe = Pipe()
    pipe.transformer, pipe.text_encoder, pipe.vae = transformer, nn.Linear(1, 1), nn.Linear(1, 1)
    monkeypatch.setattr(qwen21, 'offload_all', released.append)
    def cancel():
        raise RuntimeError('cancelled')
    with pytest.raises(RuntimeError, match='cancelled'):
        qwen21.Models(pipe, tmp_path).run(Image.new('RGBA', (64, 96)), 'synthetic', 123, 25,
                                         False, False, lambda value: None, cancel)
    assert released == [pipe.transformer, pipe.text_encoder, pipe.vae]
    assert transformer[0].loras == []


def test_checkpoint_mapper_refuses_unused_or_misshaped_weights():
    model = nn.Linear(4, 6, bias=False)
    header = {'original': {'shape': [6, 4]}}
    assert qwen21.checked_names(model, header, {'weight': 'original'}) == {'weight': 'original'}
    with pytest.raises(ValueError, match='Unused'):
        qwen21.checked_names(model, {**header, 'extra': {'shape': [1]}}, {'weight': 'original'})
    with pytest.raises(ValueError, match='shape differs'):
        qwen21.checked_names(model, {'original': {'shape': [4, 6]}}, {'weight': 'original'})


def test_reference_zero_uses_upstream_alignment_and_preserves_rgba(monkeypatch, tmp_path):
    from types import SimpleNamespace

    assert qwen21.reference_size(1448, 1448) == (1440, 1440)
    assert qwen21.reference_size(2880, 1440) == (2880, 1440)
    source = Image.new('RGBA', (72, 104), (20, 40, 60, 100))
    class Pipe:
        transformer, text_encoder, vae = nn.Linear(1, 1), nn.Linear(1, 1), nn.Linear(1, 1)
        def __call__(self, **kwargs):
            assert (kwargs['width'], kwargs['height']) == (64, 96)
            assert kwargs['image'].mode == 'RGBA'
            assert np.array_equal(np.asarray(kwargs['image']), np.asarray(source.resize((64, 96), Image.Resampling.LANCZOS)))
            return SimpleNamespace(images=[kwargs['image']])
    monkeypatch.setattr(qwen21, 'offload_all', lambda model: None)
    result = qwen21.Models(Pipe(), tmp_path).run(source, 'synthetic', 123, 25, False, False, lambda p: None, lambda: None)
    assert result.size == (64, 96) and source.size == (72, 104)


def test_nonstreamed_weights_do_not_retain_other_layers_storage(tmp_path):
    from studio.engine.wan import fill

    path = tmp_path / 'independent.safetensors'
    weights = {f'{i}.weight': torch.arange(16).reshape(4, 4).float() + i for i in range(2)}
    save_file(weights, path)
    for contiguous in (True, False):
        model = nn.Sequential(nn.Linear(4, 4, bias=False, device='meta'), nn.Linear(4, 4, bias=False, device='meta'))
        arena = fill(model, path, {key: key for key in weights}, contiguous=contiguous)
        for key, value in model.state_dict().items():
            torch.testing.assert_close(value, weights[key].bfloat16())
        a, b = (layer.weight.untyped_storage() for layer in model)
        assert (a.data_ptr() == b.data_ptr()) is contiguous
        if not contiguous:
            assert arena is None
            assert a.nbytes() == b.nbytes() == 32
            old = model[0].weight.data_ptr()
            model[1].weight.data = model[1].weight.clone()
            assert model[0].weight.data_ptr() == old  # An unused layer retains only its own 32 bytes.


def test_cache_bound_counts_condition_latents_and_prompt_tokens():
    shapes = [[(1, 90, 90), (1, 90, 90)]]
    qwen21.check_cache_prefix(torch.empty(1, 2100, 1), shapes)  # 8175 prefix tokens
    with pytest.raises(ValueError, match='prefix bound'):
        qwen21.check_cache_prefix(torch.empty(1, 2200, 1), shapes)
    with pytest.raises(ValueError, match='prefix bound'):
        qwen21.check_cache_prefix(torch.empty(1, 4100, 1), [[(1, 90, 180), (1, 90, 180)]])
