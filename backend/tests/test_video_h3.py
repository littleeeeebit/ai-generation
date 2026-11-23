"""Phase 9: INT8 ConvRot, H3 loading and its name map, seconds and canvas sizing, H3 LoRAs, audio in
the video writer, quoted dialogue through translation, and the *.h3 pipelines on fakes. All on
synthetic tensors and files, except two checks that read tensor names (never tensors) of the
public H3 releases in models/diffusion_models/minimax-h3 and skip when they are absent."""

import contextlib
import io
import json
import subprocess
from pathlib import Path

import imageio_ffmpeg
import numpy as np
import pytest
import torch
from fastapi.testclient import TestClient
from video_footage import rgb_frames, waveform
from PIL import Image
from safetensors.torch import save_file
from test_expand import completion, server  # noqa: F401 - the fake HTTP server fixture

from studio import storage
from studio.api.app import create_app
from studio.engine import h3, lora, quant
from studio.engine.llm import Expander, ExpandError
from studio.engine.registry import ModelRegistry
from studio.pipelines import h3 as pipes
from studio.pipelines.base import ArtifactRef, Cancelled, RunContext, registry
from studio.settings import Settings

REAL = Path(__file__).resolve().parents[2] / "models" / "diffusion_models" / "minimax-h3"

# --- INT8 ConvRot ---------------------------------------------------------------------------------


def convrot_int8(w: torch.Tensor, group: int) -> tuple[torch.Tensor, torch.Tensor]:
    """What the checkpoint holds: q = round(W H / s), s = row absmax / 127 of W H."""
    wr = quant.rotate(w.float(), group)
    s = wr.abs().amax(dim=1, keepdim=True) / 127
    return (wr / s).round().clamp(-128, 127).to(torch.int8), s


def int8_layer(w: torch.Tensor, group: int = 16) -> quant.QuantLinear:
    q, s = convrot_int8(w, group)
    layer = quant.QuantLinear(w.shape[1], w.shape[0], False, quant.INT8, group)
    layer.weight.data, layer.scale = q, s
    return layer


def test_hadamard_is_symmetric_and_orthogonal():
    h = quant.hadamard(64)
    assert torch.equal(h, h.T) and torch.allclose(h @ h, torch.eye(64), atol=1e-6)
    with pytest.raises(quant.QuantError, match="power of 4"):
        quant.hadamard(32)


def test_convrot_dequantizes_within_int8_error_and_int8_matmul_matches():
    torch.manual_seed(0)
    w = torch.randn(48, 64).to(torch.bfloat16).float()
    layer = int8_layer(w)
    deq = layer.dequant(torch.float32)
    assert (deq - w).norm() / w.norm() < 0.01  # INT8 per row: ~0.5 % on Gaussian weights
    x = torch.randn(40, 64).to(torch.bfloat16)
    default = quant.INT8_MATMUL
    try:
        quant.INT8_MATMUL = False
        ref = layer(x).float()
        quant.INT8_MATMUL = True
        fast = layer(x).float()
        small = layer(x[:3]).float()  # below the 17 rows cuBLASLt takes: padded
    finally:
        quant.INT8_MATMUL = default
    assert (fast - ref).norm() / ref.norm() < 0.02
    assert torch.allclose(small, fast[:3])


def test_swiglu_input_equals_the_activated_input():
    torch.manual_seed(0)
    layer = int8_layer(torch.randn(24, 64))
    x = torch.randn(10, 128).to(torch.bfloat16)
    gate, up = x.chunk(2, dim=-1)
    assert torch.equal(layer(x, input_act="swiglu"), layer(torch.nn.functional.silu(gate) * up))


@pytest.mark.skipif(quant.ck is None or not torch.cuda.is_available(), reason="comfy-kitchen on a GPU")
def test_kitchen_int8_is_as_close_to_the_exact_product_as_the_eager_path(monkeypatch):
    torch.manual_seed(0)
    layer = int8_layer(torch.randn(512, 1024), 256).cuda()
    x = torch.randn(300, 2048, device="cuda").to(torch.bfloat16)
    gate, up = x.float().chunk(2, dim=-1)
    exact = (torch.nn.functional.silu(gate) * up) @ layer.dequant(torch.float32).T
    kitchen = layer(x, input_act="swiglu").float()
    monkeypatch.setattr(quant, "ck", None)
    eager = layer(x, input_act="swiglu").float()
    err = lambda y: ((y - exact).norm() / exact.norm()).item()  # noqa: E731
    assert err(kitchen) < 1.2 * err(eager) + 1e-3 and err(eager) < 0.02


def test_convrot_group_must_divide_the_input_dim():
    with pytest.raises(quant.QuantError, match="does not divide"):
        quant.QuantLinear(40, 8, fmt=quant.INT8, convrot=16)


# --- loading: a synthetic 2-block checkpoint in the DaSiWa layout ----------------------------------

TINY = dict(num_attention_heads=2, attention_head_dim=16, hidden_size=32, num_layers=2, num_refiner_layers=2,
            ffn_dim=16, in_channels=24, audio_in_channels=32, patch_size=[1, 2, 2], text_dim=16, freq_dim=16,
            time_embed_hidden_dim=32, time_embed_dim=32, rope_freq_dim=2, rope_theta=10000.0)  # fmt: skip
GROUP = 16
TAG = torch.tensor(
    list(json.dumps({"format": "int8_tensorwise", "orig_dtype": "torch.bfloat16", "convrot": True,
                     "convrot_groupsize": GROUP, "per_row": True}).encode()), dtype=torch.uint8,
)  # fmt: skip


def h3_checkpoint(tmp_path: Path, drop: str | None = None) -> Path:
    """The key layout of DasiwaMinimaxH3_dasiwaHybridV2_int8, written out by hand at tiny sizes:
    INT8 ConvRot block linears, BF16 refiner, a curve table, F16 AdaLN biases."""
    g = torch.Generator().manual_seed(0)
    r = lambda *s, dt=torch.bfloat16: (torch.randn(*s, generator=g) * 0.1).to(dt)
    D, inner, ffn, hd = 32, 32, 16, 16
    sd = {
        "adaln_t_table": r(1025, 8, dt=torch.float32),
        "rope.inv_freq": 1.0 / (10000.0 ** (torch.arange(0, 4, 2, dtype=torch.float32) / 4)),
        "video_patch_proj.weight": r(D, 96), "video_patch_proj.bias": r(D, dt=torch.float32),
        "audio_patch_proj.weight": r(D, 32), "audio_patch_proj.bias": r(D, dt=torch.float32),
        "condition_proj.weight": r(D, 16), "condition_proj.bias": r(D),
        "token_refiner.final_norm.weight": r(D) + 1,
        "final_layer.norm.weight": r(D) + 1,
        "final_layer.adaln_proj.linear.weight": r(2 * D, 8), "final_layer.adaln_proj.linear.bias": r(2 * D, dt=torch.float16),
        "final_layer.video_out.weight": r(96, D), "final_layer.video_out.bias": r(96, dt=torch.float32),
        "final_layer.audio_out.weight": r(32, D), "final_layer.audio_out.bias": r(32, dt=torch.float32),
    }  # fmt: skip
    linears = {"attn.qkv_proj": (3 * inner, D), "attn.out_proj": (D, inner), "mlp.fc1": (2 * ffn, D), "mlp.fc2": (D, ffn)}
    for i in range(2):
        for prefix in (f"blocks.{i}.", f"token_refiner.blocks.{i}."):
            for n in ("norm1", "norm2"):
                sd[f"{prefix}{n}.weight"] = r(D) + 1
            for n in ("attn.q_norm", "attn.k_norm"):
                sd[f"{prefix}{n}.weight"] = r(hd) + 1
            for name, shape in linears.items():
                w = r(*shape)
                if prefix.startswith("blocks"):
                    q, s = convrot_int8(w.float(), GROUP)
                    sd |= {f"{prefix}{name}.weight": q, f"{prefix}{name}.weight_scale": s, f"{prefix}{name}.comfy_quant": TAG.clone()}
                else:
                    sd[f"{prefix}{name}.weight"] = w
        sd[f"blocks.{i}.adaln_proj.linear.weight"] = r(18 * D, 8)
        sd[f"blocks.{i}.adaln_proj.linear.bias"] = r(18 * D, dt=torch.float16)
    if drop:
        del sd[drop]
    path = tmp_path / "tiny_h3.safetensors"
    save_file(sd, str(path))
    return path


def tiny_forward(model, text=5, frames=124, size=(64, 64)):
    (pos, tags, vi, ai, ti), _ = h3.layout([h3.TEXT_TAG] * text, [], (), frames, size)
    uniq, idx = torch.tensor([0.25, 0.5]), (torch.arange(pos.shape[0]) % 2)
    with torch.no_grad():
        return model(
            hidden_states=torch.randn(1, vi.numel(), 96), audio_hidden_states=torch.randn(1, ai.numel(), 32),
            encoder_hidden_states=torch.randn(1, text, 16, dtype=torch.bfloat16), timestep=uniq,
            timestep_indices=idx, token_tags=tags, position_ids=pos, video_indices=vi, audio_indices=ai,
            text_indices=ti, return_dict=False,
        )  # fmt: skip


@pytest.fixture
def tiny(tmp_path):
    return h3.load_transformer(h3_checkpoint(tmp_path), TINY, offload=False)


@pytest.mark.skipif(not torch.cuda.is_available(), reason="group offloading onto a GPU")
@pytest.mark.parametrize("pin_arena", ["0", "1"])
def test_a_forward_stopped_mid_way_leaves_nothing_on_the_gpu(tmp_path, monkeypatch, pin_arena):
    monkeypatch.setenv("STUDIO_H3_PIN_ARENA", pin_arena)
    model = h3.load_transformer(h3_checkpoint(tmp_path), TINY)

    def stop(*_):
        raise Cancelled

    hook = model.transformer_blocks[1].register_forward_pre_hook(stop)
    with pytest.raises(Cancelled):
        tiny_forward(model)
    hook.remove()
    assert any(p.is_cuda for p in model.parameters())  # what diffusers leaves behind
    h3.offload_all(model)
    assert not any(t.is_cuda for t in (*model.parameters(), *model.buffers()))
    if pin_arena == "0":
        assert all(block.attn.to_qkv.weight is None for block in model.transformer_blocks)


def test_loader_maps_every_key_once_and_runs(tiny):
    blk = tiny.transformer_blocks[1]
    assert isinstance(blk.attn.to_qkv, quant.QuantLinear) and blk.attn.to_qkv.convrot == GROUP
    assert blk.attn.to_qkv.weight.dtype == torch.int8 and blk.attn.to_qkv.scale.shape == (96, 1)
    assert isinstance(blk.ff.net[2], quant.QuantLinear) and not hasattr(blk.attn, "to_q")
    ref = tiny.token_refiner.refiner_blocks[0]
    assert type(ref.attn.to_qkv) is torch.nn.Linear and ref.attn.to_qkv.weight.dtype == torch.bfloat16
    assert blk.adaln_proj.linear.weight.dtype == torch.float32 and tiny.norm_out.linear.bias.dtype == torch.float32
    assert tiny.norm_out.norm.weight.dtype == torch.bfloat16 and tiny.time_embedder.table.shape == (1025, 8)
    assert tiny.proj_out.weight.dtype == torch.float32
    video, audio = tiny_forward(tiny)
    assert video.shape == (1, 37 * 4, 96) and audio.shape == (1, 207 * 2, 32)
    assert torch.isfinite(video).all() and torch.isfinite(audio).all()


def test_unpinned_h3_defers_projection_reads_and_matches_resident_outputs(tmp_path, monkeypatch):
    import diffusers.hooks
    import safetensors

    path = h3_checkpoint(tmp_path)
    monkeypatch.setenv("STUDIO_H3_PIN_ARENA", "0")
    resident = h3.load_transformer(path, TINY, offload=False)
    monkeypatch.setattr(diffusers.hooks, "apply_group_offloading", lambda *args, **kwargs: None)
    reads = []

    def mapped(*args, **kwargs):
        pytest.fail("Opening the full transformer mapping reserves its file size on Windows")

    read = h3._File.get

    def observe(source, key, *args):
        reads.append(key)
        return read(source, key, *args)

    monkeypatch.setattr(safetensors, "safe_open", mapped)
    monkeypatch.setattr(h3._File, "get", observe)
    streamed = h3.load_transformer(path, TINY)
    projections = {h3.to_file(name + ".weight") for name, layer in resident.named_modules()
                   if name.startswith("transformer_blocks.") and isinstance(layer, quant.QuantLinear)}
    assert projections and projections.isdisjoint(reads)
    reads.clear()
    torch.manual_seed(42)
    expected = tiny_forward(resident)
    torch.manual_seed(42)
    actual = tiny_forward(streamed)
    assert sorted(reads) == sorted(projections)
    for before, after in zip(expected, actual, strict=True):
        assert torch.equal(before, after)


@pytest.mark.parametrize("offsets,shape,data_size", [
    ([1, 5], [4], 5), ([0, 3], [4], 3), ([0, 4], [4], 3), ([0, 4], [4], 5),
])
def test_plain_checkpoint_requires_contiguous_complete_tensor_data(tmp_path, offsets, shape, data_size):
    path = tmp_path / "weights.safetensors"
    header = json.dumps({"weight": {"dtype": "U8", "shape": shape, "data_offsets": offsets}}).encode()
    path.write_bytes(len(header).to_bytes(8, "little") + header + bytes(data_size))
    with pytest.raises(h3.H3LoadError, match="layout|length"):
        with h3._File(path):
            pytest.fail("Invalid checkpoint accepted")


def test_sharded_video_vae_matches_diffusers_precision_and_rejects_incomplete_index(tmp_path):
    from diffusers import AutoencoderKLMiniMaxH3

    original = AutoencoderKLMiniMaxH3(
        block_out_channels=(8,), spatial_downsample_factors=(1,), temporal_downsample_factors=(1,),
        norm_num_groups=4, decoder_num_layers=1, decoder_num_attention_heads=1, decoder_attention_head_dim=16,
    )
    original.save_pretrained(tmp_path, max_shard_size="8KB")
    expected = AutoencoderKLMiniMaxH3.from_pretrained(tmp_path, torch_dtype=torch.float16)
    actual = h3.load_video_vae(tmp_path)
    for values in ("named_parameters", "named_buffers"):
        reference = dict(getattr(expected, values)())
        observed = dict(getattr(actual, values)())
        assert observed.keys() == reference.keys()
        for key, value in reference.items():
            torch.testing.assert_close(observed[key], value, rtol=0, atol=0)

    index = tmp_path / "diffusion_pytorch_model.safetensors.index.json"
    manifest = json.loads(index.read_bytes())
    del manifest["weight_map"]["quant_conv.bias"]
    index.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises((RuntimeError, h3.H3LoadError), match="index|quant_conv.bias"):
        h3.load_video_vae(tmp_path)


def test_in_place_blocks_compute_diffusers_math(tiny):
    """The run-by-run in-place blocks and norm_out (the phase 9 memory fix) against diffusers'
    own block forward and the index_select norm_out they replaced."""
    torch.manual_seed(1)
    ours = tiny_forward(tiny)

    def index_select_norm_out(self, hidden_states, temb, timestep_indices):
        shift, scale = self.linear(temb.float()).chunk(2, dim=-1)
        h = self.norm(hidden_states)
        return h * (1.0 + scale.index_select(0, timestep_indices)) + shift.index_select(0, timestep_indices)

    for block in tiny.transformer_blocks:
        del block.forward  # back to MiniMaxH3TransformerBlock.forward
    tiny.norm_out.forward = index_select_norm_out.__get__(tiny.norm_out)
    torch.manual_seed(1)
    ref = tiny_forward(tiny)
    for a, b in zip(ours, ref):
        assert ((a.float() - b.float()).norm() / b.float().norm()).item() < 0.01  # bf16 rounding order


def test_loader_names_a_missing_key_in_the_file_spelling(tmp_path):
    path = h3_checkpoint(tmp_path, drop="blocks.1.attn.qkv_proj.weight")
    with pytest.raises(h3.H3LoadError, match=r"missing from the checkpoint \(blocks\.1\.attn\.qkv_proj\.weight\)"):
        h3.load_transformer(path, TINY, offload=False)


def test_the_name_map_is_its_own_inverse():
    for key in ("blocks.3.attn.qkv_proj.weight", "token_refiner.blocks.1.mlp.fc1.weight", "adaln_t_table",
                "final_layer.adaln_proj.linear.bias", "final_layer.video_out.weight", "video_patch_proj.bias"):  # fmt: skip
        assert h3.to_file(h3.to_model(key)) == key
    assert h3.to_model("blocks.3.mlp.fc1.weight") == "transformer_blocks.3.ff.net.0.proj.weight"
    assert h3.to_model("token_refiner.blocks.1.attn.out_proj.weight") == "token_refiner.refiner_blocks.1.attn.to_out.0.weight"


def test_the_curve_time_embedding_interpolates_and_clamps():
    c = h3.CurveTime(5, 2)
    c.table = torch.arange(10, dtype=torch.float32).view(5, 2)
    out = c(torch.tensor([0.0, 0.125, 1.0, 1.5]))
    assert torch.allclose(out, torch.tensor([[0.0, 1.0], [1.0, 2.0], [8.0, 9.0], [8.0, 9.0]]))


@pytest.fixture(scope="module")
def real_model():
    if not (REAL / h3.CHECKPOINT).is_file():
        pytest.skip("the H3 checkpoint is not in models/diffusion_models/minimax-h3")
    header, _ = lora.read_header(REAL / h3.CHECKPOINT)
    config = json.loads((REAL / "transformer/config.json").read_text(encoding="utf-8"))
    return header, h3.build_transformer(config, tuple(header["adaln_t_table"]["shape"]))


def test_the_real_checkpoint_names_map_onto_the_model(real_model):
    header, model = real_model
    assert len(h3.transformer_names(header, model)) == len(header) - 1  # all but rope.inv_freq


# --- frames and canvas --------------------------------------------------------------------------------


def test_seconds_snap_up_to_17n_plus_5():
    assert (pipes.frames(5), pipes.frames(14)) == (124, 345)
    assert all(pipes.frames(s) % 17 == 5 and pipes.frames(s) / 24 <= 15 for s in range(5, 15))


def test_canvas_sides_are_multiples_of_32_within_the_cap():
    assert pipes.canvas(16, 9, 0.4) == (832, 480)
    for ratio in ((16, 9), (9, 16), (1, 1), (4, 3), (21, 9), (1, 4), (4, 1)):
        for mp in (0.2, 0.4, 1.03):
            w, h = pipes.canvas(*ratio, mp)
            assert w % 32 == 0 and h % 32 == 0 and w * h <= h3.CANVAS_MAX_PIXELS
    with pytest.raises(ValueError, match="1:4"):
        pipes.canvas(5, 1, 0.4)
    assert pipes.ref_size(2048, 1024, 832 * 480) == (896, 448)  # scaled down to the clip's area
    assert pipes.ref_size(300, 200, 832 * 480) == (288, 192)  # never up


def api(settings, *pipelines):
    return TestClient(create_app(settings, registry(*pipelines), ModelRegistry({})), base_url="http://127.0.0.1")


def upload(c, size=(160, 90), color=(0, 0, 0)) -> int:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return c.post("/uploads", files={"file": ("a.png", buf.getvalue(), "image/png")}, data={"kind": "image"}).json()["artifact"]["id"]


def test_seconds_and_references_are_422_at_the_api(settings):
    with api(settings, pipes.T2VAH3(), pipes.Ref2VAH3()) as c:
        post = lambda name, **kw: c.post("/jobs", json={"pipeline": name, "request": {"prompt": "x", **kw}})
        assert post("t2va.h3", seconds=4).status_code == 422
        assert post("t2va.h3", seconds=15).status_code == 422
        assert post("t2va.h3", ratio="5:1").status_code == 422
        src = upload(c)
        assert post("ref2va.h3", references=[src] * 10).status_code == 422
        assert post("ref2va.h3", references=[]).status_code == 422
        # The measured fit: 0.4 MP × 14 s samples, 0.6 MP × 14 s spilled; references add rows.
        assert post("t2va.h3", seconds=14, megapixels=0.4).status_code == 200
        big = post("t2va.h3", seconds=14, megapixels=0.6)
        assert big.status_code == 422 and "10 GB card fits up to 3.0×" in big.text
        assert post("ref2va.h3", seconds=14, references=[src] * 9).status_code == 422
        assert post("ref2va.h3", seconds=12, references=[src] * 9).status_code == 200


# --- H3 LoRAs ---------------------------------------------------------------------------------------------


def h3_lora(path: Path, entries: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    save_file({k: v.contiguous() for k, v in entries.items()}, str(path))
    return path


def lowrank(module: str, rank: int, out_f: int, in_f: int, seed=0) -> dict:
    g = torch.Generator().manual_seed(seed)
    return {
        f"{module}.lora_A.weight": torch.randn(rank, in_f, generator=g) * 0.02,
        f"{module}.lora_B.weight": torch.randn(out_f, rank, generator=g) * 0.02,
        f"{module}.alpha": torch.tensor(float(rank)),
    }


@pytest.mark.parametrize("rank", [1, 512])
def test_runtime_terms_equal_a_merged_reference(tiny, tmp_path, rank):
    m = "diffusion_model.blocks.0.attn.qkv_proj"
    path = h3_lora(tmp_path / "x.safetensors", lowrank(m, rank, 96, 32))
    state = lora.LoraState(None)
    lora.h3_apply(tiny, state, [lora.H3Patch(path, "x.safetensors", 0.7)])
    q = tiny.transformer_blocks[0].attn.to_qkv
    a, b = _ab(path, m)
    merged = q.dequant(torch.float32) + 0.7 * (b @ a)
    x = torch.randn(6, 32).to(torch.bfloat16)
    assert torch.allclose(q(x).float(), x.float() @ merged.T, atol=0.02, rtol=0.02)
    lora.h3_apply(tiny, state, [])
    assert q.loras == []


def _ab(path, m):
    from safetensors.torch import load_file

    sd = load_file(str(path))
    return sd[f"{m}.lora_A.weight"], sd[f"{m}.lora_B.weight"]


def test_full_deltas_merge_and_restore_bitwise(tiny, tmp_path):
    g = torch.Generator().manual_seed(3)
    adaln, final = tiny.transformer_blocks[0].adaln_proj.linear, tiny.norm_out.linear
    refiner = tiny.token_refiner.refiner_blocks[1].attn.to_qkv
    before = {p: p.detach().clone() for p in (adaln.weight, adaln.bias, final.weight, final.bias, refiner.weight)}
    entries = {
        "diffusion_model.blocks.0.adaln_proj.linear.diff": torch.randn(adaln.weight.shape, generator=g),
        "diffusion_model.blocks.0.adaln_proj.linear.diff_b": torch.randn(adaln.bias.shape, generator=g),
        "diffusion_model.final_layer.adaln_proj.linear.diff": torch.randn(final.weight.shape, generator=g),
        "diffusion_model.final_layer.adaln_proj.linear.diff_b": torch.randn(final.bias.shape, generator=g),
        **lowrank("diffusion_model.token_refiner.blocks.1.attn.qkv_proj", 4, 96, 32),
    }
    path = h3_lora(tmp_path / "d.safetensors", entries)
    state = lora.LoraState(None)
    lora.h3_apply(tiny, state, [lora.H3Patch(path, "d.safetensors", 1.0)])
    diff = entries["diffusion_model.blocks.0.adaln_proj.linear.diff"]
    assert torch.equal(adaln.weight, before[adaln.weight] + diff)  # float32 weights: exact
    assert not torch.equal(refiner.weight, before[refiner.weight])
    assert set(state.backups) == set(before)
    lora.h3_apply(tiny, state, [])
    for p, w0 in before.items():
        assert torch.equal(p, w0)


def test_an_unknown_module_or_a_text_encoder_key_refuses_the_file(tiny, tmp_path):
    state = lora.LoraState(None)
    ok = lowrank("diffusion_model.blocks.0.attn.qkv_proj", 2, 96, 32)
    unknown = h3_lora(tmp_path / "u.safetensors", ok | lowrank("diffusion_model.blocks.0.attn.mystery_proj", 2, 8, 8))
    with pytest.raises(lora.LoraError, match="mystery_proj"):
        lora.h3_apply(tiny, state, [lora.H3Patch(unknown, "u.safetensors", 1.0)])
    te = h3_lora(tmp_path / "te.safetensors", ok | {"lora_te_layers_0_mlp_fc1.lora_down.weight": torch.zeros(2, 8)})
    info = lora.inspect(te, "te.safetensors")
    assert info.family == "h3" and not info.selectable and "텍스트 인코더" in info.reason
    with pytest.raises(lora.LoraError, match="텍스트 인코더"):
        lora.h3_apply(tiny, state, [lora.H3Patch(te, "te.safetensors", 1.0)])
    assert state.applied == () and tiny.transformer_blocks[0].attn.to_qkv.loras == []


def test_h3_block_keys_are_not_mistaken_for_anima():
    assert lora.classify("k", {"lora_unet_blocks_0_attn_qkv_proj.lora_down.weight": {"shape": [2, 8]}}, {}).family == "h3"
    assert lora.classify("a", {"lora_unet_blocks_0_self_attn_q_proj.lora_down.weight": {"shape": [2, 8]}}, {}).family == "anima"


def test_the_real_turbo_lora_maps_with_nothing_left_over(real_model):
    path = REAL / h3.TURBO
    if not path.is_file():
        pytest.skip("the turbo LoRA is not in models/diffusion_models/minimax-h3")
    header, _ = lora.read_header(path)  # tensor names and shapes; a public release, not models/loras
    _, model = real_model
    targets = lora.h3_targets("turbo", header, lora.h3_key_map(model))
    assert "diffusion_model.token_refiner.blocks.1.mlp.fc2" in targets
    assert "diffusion_model.final_layer.adaln_proj.linear" in targets
    assert "diffusion_model.blocks.49.adaln_proj.linear" in targets
    assert lora.classify("turbo", header, {}).family == "h3"


# --- audio in the video writer ------------------------------------------------------------------------------


def audio_line(path: Path) -> str:
    r = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-i", str(path)], capture_output=True, text=True)
    return next((ln for ln in r.stderr.splitlines() if "Audio:" in ln), "")


def test_write_video_with_a_waveform_and_muted(tmp_path):
    frames = rgb_frames(count=24)
    wave = waveform()[:, :32000]
    storage.write_video(frames, tmp_path / "a.mp4", 24, wave, 32000)
    line = audio_line(tmp_path / "a.mp4")
    assert "aac" in line and "32000 Hz" in line and "stereo" in line
    storage.write_video(frames, tmp_path / "m.mp4", 24)
    assert audio_line(tmp_path / "m.mp4") == "" and storage.probe(tmp_path / "m.mp4")["fps"] == 24
    assert not (tmp_path / "a.wav").exists()


# --- dialogue through the translation ------------------------------------------------------------------------


@pytest.fixture
def key(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "sk-test")


def test_translation_keeps_quoted_lines_verbatim(tmp_path, server, key):  # noqa: F811
    gemini = server(lambda path, body: (200, completion("She whispers [[Q1]] and laughs, then [[Q2]].")))
    ex = Expander(Settings(tmp_path), gemini_url=gemini.url + "/")
    idea = '그녀가 "잘 자요" 라고 속삭이며 웃고, “내일 봐” 라고 한다'
    assert ex.translate(idea) == 'She whispers "잘 자요" and laughs, then “내일 봐”.'
    body = gemini.calls[0][1]
    assert "잘 자요" not in body["messages"][1]["content"] and "[[Q1]]" in body["messages"][1]["content"]
    assert "[[Q1]]" in body["messages"][0]["content"]  # told to keep them
    lost = server(lambda path, body: (200, completion("She whispers and laughs.")))
    with pytest.raises(ExpandError, match="quoted line"):
        Expander(Settings(tmp_path), gemini_url=lost.url + "/").translate(idea)


def test_h3_prompt_style_and_references(tmp_path, server, key):  # noqa: F811
    gemini = server(lambda path, body: (200, completion(json.dumps({"prompt": 'The first reference says "hi".'}))))
    ex = Expander(Settings(tmp_path), gemini_url=gemini.url + "/")
    assert ex.video_prompt("h3", None, None, "a greeting", "gemini", "m", references=2) == 'The first reference says "hi".'
    system, user = (m["content"] for m in gemini.calls[0][1]["messages"])
    assert "the first reference" in system and "double quotes" in system
    assert "References: 2 images, in order" in user
    ex.video_prompt("h3", None, None, "a greeting", "gemini", "m", subject="aoi \\(x\\), blue hair")
    assert "Characters (tags): aoi \\(x\\), blue hair\n" in gemini.calls[1][1]["messages"][1]["content"]


# --- the pipelines, on fakes ------------------------------------------------------------------------------------


class FakeH3:
    def __init__(self, folder):
        self.folder, self.rate, self.released = folder, 32000, 0
        self.tokenizer = self.processor = self.vae = self.audio_vae = None
        self.transformer = torch.nn.Module()
        self.transformer.transformer_blocks = torch.nn.ModuleList([torch.nn.Identity()])  # the real model's name
        self.studio_lora = lora.LoraState(None)

    def release(self):
        self.released += 1


class FakeEngine:
    def __init__(self, models):
        self.models = models

    def get(self, name):
        assert name == h3.H3
        return self.models

    def offload(self):
        pass


@pytest.fixture
def fake_h3(monkeypatch, tmp_path):
    calls: dict = {}
    monkeypatch.setattr(lora, "h3_apply", lambda t, s, patches: calls.setdefault("patches", patches))

    def presentation(tok, proc, prompt, images):
        calls["images"] = images
        return [1, 2], [1, 1], {}

    def sample(t, embeds, tags, conds, anchors, frames, size, *a):
        calls.update(anchors=anchors, frames=frames, size=size, conds=len(conds))
        for _ in range(2):  # two block forwards in one step: the per-block cancel check runs here
            t.transformer_blocks[0](torch.zeros(1))
        a[-1](1, 1)  # on_step
        return torch.zeros(1), torch.zeros(1)

    monkeypatch.setattr(h3, "presentation", presentation)
    monkeypatch.setattr(h3, "encode", lambda *a: torch.zeros(1, 2, 16))
    monkeypatch.setattr(h3, "encode_image", lambda vae, im: torch.zeros(1))
    monkeypatch.setattr(h3, "sample", sample)
    monkeypatch.setattr(h3, "decode_video", lambda *args: rgb_frames())
    monkeypatch.setattr(h3, "decode_audio", lambda *args: torch.from_numpy(waveform()))
    monkeypatch.setattr("studio.engine.wan.on_gpu", lambda m: contextlib.nullcontext(m))
    models = FakeH3(tmp_path)
    return calls, RunContext(engine=FakeEngine(models), progress=lambda p: None, scratch=tmp_path), models


def image_ref(tmp_path, name, size, color):
    path = tmp_path / f"{name}.png"
    Image.new("RGB", size, color).save(path)
    return ArtifactRef("image", path, *size)


def test_ref2va_keeps_the_reference_order_into_the_pipeline(fake_h3, tmp_path):
    calls, ctx, models = fake_h3
    refs = {1: image_ref(tmp_path, "r", (320, 320), (255, 0, 0)), 2: image_ref(tmp_path, "g", (2000, 1000), (0, 255, 0)),
            3: image_ref(tmp_path, "b", (100, 200), (0, 0, 255))}  # fmt: skip
    req = pipes.Ref2VARequest.model_validate({"prompt": "x", "references": [3, 1, 2], "ratio": "16:9"},
                                             context={"artifacts": refs.get})  # fmt: skip
    [out] = pipes.Ref2VAH3().run(req, ctx)
    colors = [im.getpixel((0, 0)) for im in calls["images"]]
    assert colors == [(0, 0, 255), (255, 0, 0), (0, 255, 0)]
    assert [im.size for im in calls["images"]] == [(96, 192), (320, 320), (896, 448)]
    assert calls["anchors"] is None and calls["conds"] == 3 and calls["frames"] == 124 and calls["size"] == (832, 480)
    assert out.parents == [3, 1, 2] and out.kind == "video" and models.released == 1
    assert "aac" in audio_line(out.file) and out.params["references"] == [3, 1, 2]
    assert [p.name for p in calls["patches"]] == ["turbo"]


def test_i2va_fl2va_t2va_inputs_and_mute(fake_h3, tmp_path):
    calls, ctx, _ = fake_h3
    arts = {1: image_ref(tmp_path, "first", (1280, 720), (10, 10, 10)), 2: image_ref(tmp_path, "last", (720, 720), (20, 20, 20))}
    context = {"artifacts": arts.get}
    [i2va] = pipes.I2VAH3().run(pipes.I2VARequest.model_validate({"prompt": "x", "source": 1, "turbo": False}, context=context), ctx)
    assert calls["anchors"] == ("first",) and [im.size for im in calls["images"]] == [(832, 480)] and calls["patches"] == []
    assert i2va.parents == [1]
    fl = pipes.FL2VARequest.model_validate({"prompt": "x", "source": 1, "last": 2, "mute": True, "seconds": 7}, context=context)
    [fl2va] = pipes.FL2VAH3().run(fl, ctx)
    assert calls["anchors"] == ("first", "last") and [im.size for im in calls["images"]] == [(832, 480)] * 2
    assert fl2va.parents == [1, 2] and audio_line(fl2va.file) == "" and calls["frames"] == 175
    [t2va] = pipes.T2VAH3().run(pipes.T2VARequest.model_validate({"prompt": "x", "ratio": "9:16"}), ctx)
    assert calls["images"] == [] and calls["anchors"] == () and calls["size"] == (480, 832) and t2va.parents == []


def test_cancel_stops_a_step_inside_its_blocks(fake_h3, monkeypatch):
    calls, ctx, models = fake_h3
    block = models.transformer.transformer_blocks[0]
    ran = []
    monkeypatch.setattr(block, "forward", lambda x: ran.append(1) or ctx.cancel.set() or x)  # Cancel pressed mid-step
    req = pipes.T2VARequest.model_validate({"prompt": "x"})
    with pytest.raises(Cancelled):
        list(pipes.T2VAH3().run(req, ctx))
    assert ran == [1] and models.released == 1  # the next block never ran, the step never ended
    assert not block._forward_pre_hooks  # removed, so the next job starts clean


def test_the_h3_recipe_checks_its_video_step_at_submit():
    from studio.recipes.base import check_step

    class Info:
        context = {"pipelines": {"i2va.h3": pipes.I2VAH3()}, "artifacts": lambda id: None, "loras_dir": None}

    video = check_step(Info, "i2va.h3", {"prompt": "a spin", "seconds": 8}, planned=("source",))
    assert "source" not in video and video["seconds"] == 8 and isinstance(video["seed"], int)
    with pytest.raises(ValueError, match="seconds"):
        check_step(Info, "i2va.h3", {"prompt": "a spin", "seconds": 15}, planned=("source",))
