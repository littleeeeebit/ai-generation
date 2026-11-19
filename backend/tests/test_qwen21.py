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


@pytest.mark.parametrize("fail_at", ["encode", "sample", None])
def test_only_the_active_qwen_phase_owns_its_weights(monkeypatch, tmp_path, fail_at):
    import weakref
    from types import SimpleNamespace

    released = []
    weights = {}
    class Pipe:
        vae = nn.Linear(1, 1)
        text_encoder = transformer = None
        def encode_prompt(self):
            assert self.text_encoder is weights["encoder"]() and self.transformer is None
            if fail_at == "encode":
                raise RuntimeError("encode")
            return "embeddings"
        def __call__(self, **kwargs):
            assert self.vae.whole_reference
            assert kwargs['true_cfg_scale'] == 1 and kwargs['use_kv_cache'] is False
            assert kwargs['width'] == 64 and kwargs['height'] == 96
            assert self.encode_prompt() == "embeddings"
            assert self.text_encoder is None and self.transformer is weights["transformer"]()
            kwargs['callback_on_step_end'](self, 0, 1, {})
            return SimpleNamespace(images=[kwargs['image']])
    pipe = Pipe()
    def new_encoder(folder):
        module = nn.Linear(1, 1)
        weights["encoder"] = weakref.ref(module)
        return module
    def new_transformer(folder, outpaint, anyangle, strength):
        assert weights["encoder"]() is None and outpaint and not anyangle
        module = nn.Linear(1, 1)
        weights["transformer"] = weakref.ref(module)
        return module
    monkeypatch.setattr(qwen21, 'encoder', new_encoder)
    monkeypatch.setattr(qwen21, 'load_transformer', new_transformer)
    def offload(model):
        released.append("vae" if model is pipe.vae else next(k for k, ref in weights.items() if ref() is model))
    monkeypatch.setattr(qwen21, 'offload_all', offload)
    def cancel():
        if fail_at == "sample" and pipe.transformer is not None:
            raise RuntimeError("sample")
    models = qwen21.Models(pipe, tmp_path)
    def run():
        return models.run(Image.new('RGBA', (64, 96)), 'synthetic', 123, 25, False, True, lambda value: None, cancel)
    if fail_at:
        with pytest.raises(RuntimeError, match=fail_at):
            run()
    else:
        assert run().size == (64, 96)
    expected = {"encode": ["encoder", "vae"], "sample": ["transformer", "vae"], None: ["vae"]}
    assert released == expected[fail_at]
    assert not pipe.vae.whole_reference
    assert pipe.encode_prompt == Pipe.encode_prompt.__get__(pipe)
    assert all(ref() is None for ref in weights.values())


@torch.inference_mode()
def test_outpaint_encodes_one_spatial_field_and_keeps_tiled_decoding(monkeypatch):
    from studio.engine.qwen21_vae import PanoramaVAE

    vae = PanoramaVAE(base_dim=8, decoder_base_dim=8, z_dim=4, dim_mult=[1, 1],
                      num_res_blocks=1, temperal_downsample=[False]).eval()
    pixels = torch.randn(1, 4, 1, 32, 64)
    vae.disable_tiling()
    expected = vae._encode(pixels)
    vae.bound_reference_normalization()
    vae.enable_tiling(tile_sample_min_height=16, tile_sample_min_width=16)
    vae.whole_reference = True
    assert torch.equal(vae._encode(pixels), expected)
    assert vae.use_tiling
    vae.whole_reference = False
    called = []
    monkeypatch.setattr(vae, "tiled_encode", lambda x: called.append(x) or expected)
    assert vae._encode(pixels) is expected and called[0] is pixels


def test_reference_normalization_bands_preserve_pixel_values():
    from diffusers.models.autoencoders.autoencoder_kl_qwenimage21 import QwenImage21RMS_norm
    from studio.engine.qwen21_vae import normalize_reference_rows

    values = torch.randn(1, 96, 1, 265, 256, dtype=torch.bfloat16)
    norm = QwenImage21RMS_norm(96, images=False).to(torch.bfloat16).eval()
    heights = []
    with torch.inference_mode():
        def measure(band):
            heights.append(band.shape[-2])
            return norm(band)
        result = normalize_reference_rows(measure, values)
        assert torch.equal(result, norm(values))
    assert heights == [64, 64, 64, 64, 9]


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
        def encode_prompt(self):
            raise AssertionError("geometry check does not encode")
        def __call__(self, **kwargs):
            assert not self.vae.whole_reference
            assert (kwargs['width'], kwargs['height']) == (64, 96)
            assert kwargs['image'].mode == 'RGBA'
            assert np.array_equal(np.asarray(kwargs['image']), np.asarray(source.resize((64, 96), Image.Resampling.LANCZOS)))
            return SimpleNamespace(images=[kwargs['image']])
    monkeypatch.setattr(qwen21, 'offload_all', lambda model: None)
    result = qwen21.Models(Pipe(), tmp_path).run(source, 'synthetic', 123, 25, False, False, lambda p: None, lambda: None)
    assert result.size == (64, 96) and source.size == (72, 104)

    def check_reshoot(pipe, images, *args):
        assert pipe.vae.whole_reference
        assert [im.size for im in images] == [(96, 64), (64, 96)]
        return images[-1]

    monkeypatch.setattr(qwen21, "reshoot", check_reshoot)
    model = qwen21.Models(Pipe(), tmp_path)
    model.run(source, "angle", 1234, 25, False, False, lambda p: None, lambda: None,
              reference=Image.new("RGBA", (96, 64)))
    assert not model.pipe.vae.whole_reference


def test_nonstreamed_weights_do_not_retain_other_layers_storage(tmp_path):
    from studio.engine.wan import fill

    path = tmp_path / 'independent.safetensors'
    weights = {f'{i}.weight': (torch.arange(16).reshape(4, 4) + i).to(dtype)
               for i, dtype in enumerate((torch.bfloat16, torch.float32))}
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
