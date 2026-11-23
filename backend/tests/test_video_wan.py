"""Phase 8: quantized linear, Wan loading, RAM residency, the i2v steps, Wan LoRAs, frame hold,
the recipe layer and the video prompt. All on synthetic tensors, files and fake pipelines."""

import io
import itertools
import json
import re
import threading
import time
from unittest.mock import Mock

import numpy as np
import pytest
import torch
import torch.nn.functional as F
from conftest import deadline, wait_for
from video_footage import FOOTAGE, rgb_frames
from fastapi.testclient import TestClient
from PIL import Image
from pydantic import BaseModel
from safetensors.torch import save_file
from test_expand import completion, server  # noqa: F401 - the fake HTTP server fixture

from studio import storage
from studio.api.app import create_app
from studio.engine import lora, quant, wan
from studio.engine.llm import Expander, ExpandError
from studio.engine.registry import Group, ModelRegistry
from studio.engine.sampling import KSampler
from studio.pipelines import i2v_wan22 as i2v
from studio.pipelines import video_retime as vr
from studio.pipelines.base import ArtifactRef, Cancelled, Output, RunContext, registry
from studio.recipes.base import check_step
from studio.settings import Settings

FP8 = torch.float8_e4m3fn


def fp8_layer(out_f=6, in_f=10, seed=0):
    g = torch.Generator().manual_seed(seed)
    w = (torch.randn(out_f, in_f, generator=g) * 2).to(FP8)
    return w, 0.0123, torch.randn(out_f, generator=g)


# --- quantized linear ------------------------------------------------------------------------------


def test_quant_linear_equals_dequantized_reference():
    w, scale, b = fp8_layer()
    q = quant.QuantLinear(10, 6)
    q.weight.data, q.bias.data, q.scale = w, b, scale
    x = torch.randn(3, 10).to(torch.bfloat16)
    ref = F.linear(x, (w.float() * scale).to(torch.bfloat16), b.to(torch.bfloat16))
    assert torch.equal(q(x), ref)


def test_unknown_quant_format_is_refused_by_name():
    tag = lambda fmt: torch.tensor(list(json.dumps({"format": fmt}).encode()), dtype=torch.uint8)
    assert quant.layer_format({"a.comfy_quant": tag("float8_e4m3fn")}, "a.") == "float8_e4m3fn"
    assert quant.layer_format({"a.scale_weight": torch.tensor(1.0)}, "a.") == "float8_e4m3fn"
    assert quant.layer_format({"b.weight": torch.zeros(1)}, "a.") is None
    with pytest.raises(quant.QuantError, match="'nvfp4'"):
        quant.layer_format({"a.comfy_quant": tag("nvfp4")}, "a.")


# --- loading -----------------------------------------------------------------------------------------

def test_partial_gpu_transfer_restores_original_storage(monkeypatch):
    module = torch.nn.Linear(3, 2)
    original = [p.data_ptr() for p in module.parameters()]
    stream = Mock()

    def transfer(tensor, device, *, non_blocking):
        assert device == "cuda" and non_blocking
        if tensor.data_ptr() == original[1]:
            assert module.weight.data_ptr() != original[0]
            raise torch.OutOfMemoryError("transfer failed")
        return tensor.clone()

    monkeypatch.setattr(torch.Tensor, "to", transfer)
    monkeypatch.setattr(torch.cuda, "current_stream", lambda: stream)
    monkeypatch.setattr(torch.cuda, "empty_cache", lambda: None)
    with pytest.raises(torch.OutOfMemoryError, match="transfer failed"), wan.on_gpu(module):
        pytest.fail("A partially transferred module reached inference")
    assert [p.data_ptr() for p in module.parameters()] == original
    stream.synchronize.assert_called_once_with()


TINY = dict(num_layers=2, num_attention_heads=2, attention_head_dim=8, in_channels=36, out_channels=16,
            text_dim=16, freq_dim=16, ffn_dim=32, cross_attn_norm=True)  # fmt: skip
TO_COMFY = [  # diffusers -> original names, the inverse of convert_wan_transformer_to_diffusers
    ("condition_embedder.time_embedder.linear_1", "time_embedding.0"),
    ("condition_embedder.time_embedder.linear_2", "time_embedding.2"),
    ("condition_embedder.text_embedder.linear_1", "text_embedding.0"),
    ("condition_embedder.text_embedder.linear_2", "text_embedding.2"),
    ("condition_embedder.time_proj", "time_projection.1"),
    ("attn1", "self_attn"), ("attn2", "cross_attn"),
    (".to_out.0.", ".o."), (".to_q.", ".q."), (".to_k.", ".k."), (".to_v.", ".v."),
    ("ffn.net.0.proj", "ffn.0"), ("ffn.net.2", "ffn.2"), ("proj_out", "head.head"),
    (".norm2.", ".norm3."),
]  # fmt: skip


def to_comfy(key: str) -> str:
    if key == "scale_shift_table":
        return "head.modulation"
    for a, b in TO_COMFY:
        key = key.replace(a, b)
    return "model.diffusion_model." + key.replace("scale_shift_table", "modulation")


def tiny_checkpoint(tmp_path, drop=None, extra=None):
    """A 2-block Wan-shaped checkpoint in ComfyUI layout: block linears FP8 with comfy_quant."""
    from diffusers import WanTransformer3DModel

    torch.manual_seed(0)
    ref = WanTransformer3DModel(**TINY)
    tag = torch.tensor(list(b'{"format": "float8_e4m3fn"}'), dtype=torch.uint8)
    sd = {}
    for k, v in ref.state_dict().items():
        name = to_comfy(k)
        if k.startswith("blocks.") and k.endswith(".weight") and v.ndim == 2:
            sd[name] = (v / 0.01).to(FP8)
            sd[name.removesuffix("weight") + "weight_scale"] = torch.tensor(0.01)
            sd[name.removesuffix("weight") + "comfy_quant"] = tag.clone()
        else:
            sd[name] = v.to(torch.float16).clone()
    if drop:
        del sd[drop]
    sd |= extra or {}
    path = tmp_path / "tiny.safetensors"
    save_file(sd, str(path))
    return path


def load_tiny(path):
    from accelerate import init_empty_weights
    from diffusers import WanTransformer3DModel
    from diffusers.loaders.single_file_utils import convert_wan_transformer_to_diffusers

    header, _ = lora.read_header(path)
    with init_empty_weights():
        model = WanTransformer3DModel(**TINY)
    names = convert_wan_transformer_to_diffusers({k: k for k in header})
    wan.fill(model, path, names, keep_fp32=tuple(WanTransformer3DModel._keep_in_fp32_modules))
    return model


def test_loader_converts_comfy_keys_and_quantizes_block_linears(tmp_path):
    model = load_tiny(tiny_checkpoint(tmp_path))
    q = model.blocks[1].attn2.to_k
    assert isinstance(q, quant.QuantLinear) and q.weight.dtype == FP8 and q.scale == pytest.approx(0.01)
    assert isinstance(model.blocks[0].ffn.net[2], quant.QuantLinear)
    assert type(model.proj_out) is torch.nn.Linear and model.proj_out.weight.dtype == torch.bfloat16
    assert model.blocks[0].scale_shift_table.dtype == torch.float32  # kept in fp32, as diffusers does
    x = torch.randn(1, 36, 2, 4, 4, dtype=torch.bfloat16)
    ctx = torch.randn(1, 5, 16, dtype=torch.bfloat16)
    with torch.no_grad():
        out = model(hidden_states=x, timestep=torch.tensor([500.0]), encoder_hidden_states=ctx, return_dict=False)[0]
    assert out.shape == (1, 16, 2, 4, 4) and torch.isfinite(out).all()


def test_loader_lists_missing_and_left_over_keys(tmp_path):
    missing = tiny_checkpoint(tmp_path, drop="model.diffusion_model.blocks.1.norm3.bias")
    with pytest.raises(wan.WanLoadError, match=r"1 keys missing \(blocks\.1\.norm2\.bias\)"):
        load_tiny(missing)
    extra = tiny_checkpoint(tmp_path, extra={"model.diffusion_model.img_emb.proj.0.weight": torch.zeros(4)})
    with pytest.raises(wan.WanLoadError, match=r"1 keys left over \(condition_embedder\.image_embedder"):
        load_tiny(extra)


# --- registry residency ------------------------------------------------------------------------------


class FakeModel:
    def __init__(self, log, name):
        self.log, self.name = log, name

    def to(self, device):
        self.log.append((self.name, device))
        return self


def test_residency_drops_least_recently_used_and_gates_every_gpu_move():
    log, gates = [], []
    groups = {n: Group(lambda n=n: log.append(("load", n)) or FakeModel(log, n), gb) for n, gb in (("a", 4), ("b", 4), ("c", 4))}
    reg = ModelRegistry(groups, before_gpu=lambda: gates.append(1), ram_budget_gb=9, available_gb=lambda: 100)
    reg.get("a")
    reg.get("b")  # a goes to RAM, not away
    assert log[-2:] == [("a", "cpu"), ("load", "b")]
    reg.get("a")  # back from RAM: a move, not a load
    assert log[-2:] == [("b", "cpu"), ("a", "cuda")] and reg.loads["a"] == 1 and reg.moves["a"] == 1
    reg.get("c")  # 12 GiB > 9: b is the least recently used, and is dropped (moved off first)
    assert log[-3:] == [("a", "cpu"), ("b", "cpu"), ("load", "c")]
    assert set(reg._models) == {"a", "c"}
    reg.get("b")
    assert log[-1] == ("load", "b") and reg.loads["b"] == 2 and set(reg._models) == {"c", "b"}
    assert len(gates) == 5  # every get that put something on the GPU


def test_residency_respects_free_ram_and_counts_lora_backups():
    groups = {"a": Group(lambda: FakeModel([], "a"), 4), "b": Group(lambda: FakeModel([], "b"), 4)}
    reg = ModelRegistry(groups, ram_budget_gb=100, available_gb=lambda: 3)
    reg.get("a")
    reg.get("b")  # 4 GiB needed, 3 free: a is dropped although the budget has room
    assert set(reg._models) == {"b"}

    reg = ModelRegistry(groups, ram_budget_gb=100)
    model = reg.get("a")
    model.studio_lora = type("S", (), {"backups": {1: torch.zeros(256, 1024, 1024, dtype=torch.uint8)}})()
    assert reg.resident_gb("a") == pytest.approx(4.25)


def test_another_family_is_dropped_before_anything_moves():
    log = []
    groups = {n: Group(lambda n=n: FakeModel(log, n), 4, fam) for n, fam in (("a", "anima"), ("a2", "anima"), ("w", "wan"))}
    reg = ModelRegistry(groups, ram_budget_gb=100, available_gb=lambda: 100)
    reg.get("a")
    reg.get("a2")  # same family: a waits in RAM
    assert set(reg._models) == {"a", "a2"}
    reg.get("w")  # both Anima groups leave RAM before Wan loads
    assert set(reg._models) == {"w"} and reg.loaded == "w"
    reg.get("a")
    assert set(reg._models) == {"a"} and reg.loads["a"] == 2


# --- pinned RAM between jobs ----------------------------------------------------------------------------


class FakeArena:
    def __init__(self, pinned):
        self.pinned = pinned

    def unpin(self):
        self.pinned = False


def fake_wan(high_pinned=False, low_pinned=True):
    expert = lambda p: type("E", (), {"studio_arena": FakeArena(p)})()
    return wan.WanModels(expert(high_pinned), expert(low_pinned), None, None, None)


def test_moving_wan_off_the_gpu_unpins_both_experts():
    models = fake_wan(True, True)
    assert models.to("cuda") is models and models.high.studio_arena.pinned  # a no-op onto the GPU
    models.to("cpu")
    assert not models.high.studio_arena.pinned and not models.low.studio_arena.pinned


def test_a_clip_releases_the_pinned_expert_even_when_it_fails(tmp_path, monkeypatch):
    first = tmp_path / "first.png"
    Image.new("RGB", (64, 36)).save(first)
    models = fake_wan()
    engine = type("Engine", (), {"get": lambda self, name: models})()
    req = i2v.I2VRequest.model_validate({"source": 1, "prompt": "she turns"}, context={"artifacts": lambda id: ArtifactRef("image", first, 64, 36)})

    def stop(*a):
        raise Cancelled()

    monkeypatch.setattr(i2v.I2VWan22, "_sample", stop)
    with pytest.raises(Cancelled):
        list(i2v.I2VWan22().run(req, RunContext(engine=engine, progress=lambda p: None, scratch=tmp_path)))
    assert not models.low.studio_arena.pinned


def test_the_raw_clip_comes_out_before_the_hold_runs(tmp_path, monkeypatch):
    first = tmp_path / "first.png"
    Image.new("RGB", (64, 36)).save(first)
    models = fake_wan()
    engine = type("Engine", (), {"get": lambda self, name: models})()
    req = i2v.I2VRequest.model_validate({"source": 1, "prompt": "she turns", "hold": "twos"}, context={"artifacts": lambda id: ArtifactRef("image", first, 64, 36)})
    monkeypatch.setattr(i2v.I2VWan22, "_sample", lambda *args: rgb_frames(count=17))

    def fail(*a):
        raise RuntimeError("retime broke")

    monkeypatch.setattr(i2v.video_retime, "retime", fail)
    run = i2v.I2VWan22().run(req, RunContext(engine=engine, progress=lambda p: None, scratch=tmp_path))
    raw = next(run)
    assert raw.file.is_file() and raw.params["hold"] == "none"
    with pytest.raises(RuntimeError, match="retime"):
        next(run)


# --- i2v steps ------------------------------------------------------------------------------------------


def test_expert_switch_at_the_boundary():
    served = []

    def expert(name):
        def call(hidden_states, timestep, encoder_hidden_states, return_dict):
            served.append((name, float(timestep)))
            return (torch.zeros_like(hidden_states[:, :2]),)

        return call

    ks = KSampler("euler", "linear_quadratic", 5.0, torch.Generator().manual_seed(0))
    x = torch.randn(1, 2, 1, 2, 2)
    i2v.denoise(expert("high"), expert("low"), ks, x, torch.zeros(1, 1, 1, 2, 2), None, None, 4, 0.9, 1.0, 1.0)
    ts = [float(t) for t in ks.timesteps]
    assert [t for _, t in served] == ts  # each timestep exactly once, in order
    assert [n for n, _ in served] == ["high" if t >= 900 else "low" for t in ts] == ["high", "high", "high", "low"]


def test_cfg_high_doubles_only_the_high_steps():
    calls = []
    fake = lambda name: lambda **kw: calls.append(name) or (torch.zeros_like(kw["hidden_states"][:, :2]),)
    ks = KSampler("euler", "linear_quadratic", 5.0, torch.Generator().manual_seed(0))
    i2v.denoise(fake("high"), fake("low"), ks, torch.randn(1, 2, 1, 2, 2), torch.zeros(1, 1, 1, 2, 2), 1, 2, 4, 0.9, 1.0, 2.0)
    assert calls == ["high"] * 6 + ["low"]


def test_motion_amplitude_keeps_the_mean_change():
    g = torch.Generator().manual_seed(0)
    cond = torch.cat([torch.ones(1, 4, 6, 3, 5), torch.randn(1, 16, 6, 3, 5, generator=g) * 0.5], dim=1)  # inside the clamp
    same = i2v.amplify(cond.clone(), 1.0, False)
    assert torch.equal(same, cond)
    for amp in (1.15, 2.0):
        out = i2v.amplify(cond.clone(), amp, has_last=True)
        diff = lambda c: c[:, 4:, 1:] - c[:, 4:, :1]
        assert torch.allclose(diff(out).mean(dim=(1, 3, 4)), diff(cond).mean(dim=(1, 3, 4)), atol=1e-5)
        assert diff(out)[:, :, :-1].std() > diff(cond)[:, :, :-1].std()
        assert torch.equal(out[:, :, 0], cond[:, :, 0]) and torch.equal(out[:, :, -1], cond[:, :, -1])
        assert torch.equal(out[:, :4], cond[:, :4])  # the mask is not latents


def test_mask_marks_the_given_frames():
    m = i2v.mask(81, 2, 2, has_last=False)
    assert m.shape == (1, 4, 21, 2, 2)
    assert m[:, :, 0].all() and not m[:, :, 1:].any()
    last = i2v.mask(81, 2, 2, has_last=True)[0, :, -1, 0, 0].tolist()
    assert last == [0, 0, 0, 1]  # pixel frame 80 is the fourth of the last latent's four


def image_ref(w, h):
    return ArtifactRef("image", __file__, w, h)


def i2v_request(**kw):
    ctx = {"artifacts": lambda id: image_ref(1920, 1080), "loras_dir": None}
    return i2v.I2VRequest.model_validate({"source": 1, "prompt": "she turns", **kw}, context=ctx)


def test_i2v_request_bounds_and_size():
    r = i2v_request()
    assert (r.frames, r.fps, r.steps, r.cfg, r.shift, r.scheduler) == (81, 16, 4, 1.0, 5.0, "linear_quadratic")
    assert r.size() == (848, 480)
    for bad in ({"frames": 80}, {"megapixels": 1.0}, {"prompt": " "}):
        with pytest.raises(ValueError):
            i2v_request(**bad)
    sized = lambda w, h, mp=0.4: i2v.I2VRequest.model_validate(
        {"source": 1, "prompt": "she turns", "megapixels": mp}, context={"artifacts": lambda id: image_ref(w, h)}
    ).size()
    assert sized(300, 3600, 0.83) == (176, 2048)  # the long side bounds the scale; 1:12 holds (±16 px)
    assert sized(100, 1600) == (128, 2048)  # 16:1 exactly, both bounds met
    with pytest.raises(ValueError, match="16:1"):
        sized(64, 4096)
    assert i2v_request(prompt="", expand={"idea": "a spin"}).expand.idea == "a spin"


def test_frames_and_megapixels_are_422_at_the_api(settings):
    app = create_app(settings, registry(i2v.I2VWan22()), ModelRegistry({}))
    with TestClient(app, base_url="http://127.0.0.1") as c:
        buf = io.BytesIO()
        Image.new("RGB", (160, 90)).save(buf, format="PNG")
        src = c.post("/uploads", files={"file": ("a.png", buf.getvalue(), "image/png")}, data={"kind": "image"}).json()["artifact"]["id"]
        post = lambda **kw: c.post("/jobs", json={"pipeline": "i2v.wan22", "request": {"source": src, "prompt": "x", **kw}})
        assert post(frames=80).status_code == 422
        assert post(megapixels=1.0).status_code == 422


# --- Wan LoRAs ------------------------------------------------------------------------------------------


def wan_lora(path, rank=2, dim=8, blocks=1):
    sd = {}
    for b in range(blocks):
        for m in ("self_attn.q", "ffn.0"):
            n = f"diffusion_model.blocks.{b}.{m}"
            sd[f"{n}.lora_down.weight"] = torch.randn(rank, dim)
            sd[f"{n}.lora_up.weight"] = torch.randn(dim if m != "ffn.0" else 12, rank)
            sd[f"{n}.alpha"] = torch.tensor(1.0)
    path.parent.mkdir(parents=True, exist_ok=True)
    save_file(sd, str(path))
    return path


def test_expert_and_pair_from_the_file_name():
    assert lora.expert_of("x_high.safetensors") == ("high", "x_*.safetensors")
    assert lora.expert_of("x_low.safetensors") == ("low", "x_*.safetensors")
    assert lora.expert_of("y_HIGH_v2.safetensors") == ("high", "y_*_v2.safetensors")
    assert lora.expert_of("y_LOW_v2.safetensors") == ("low", "y_*_v2.safetensors")
    assert lora.expert_of("d/z_H.safetensors") == ("high", "d/z_*.safetensors")
    assert lora.expert_of("w_HighNoise.safetensors") == ("high", "w_*Noise.safetensors")
    assert lora.expert_of("z.safetensors") == (None, None)
    assert lora.expert_of("highlight.safetensors") == (None, None)


def test_wan_lora_refs_pair_and_one_sided(tmp_path):
    d = tmp_path / "loras"
    for n in ("x_high", "x_low", "y_HIGH_v2", "y_LOW_v2", "z", "solo_low"):
        wan_lora(d / f"{n}.safetensors")
    ref = lambda name: i2v.WanLoraRef.model_validate({"name": name}, context={"loras_dir": d})
    assert {k: p.name for k, p in ref("x_low.safetensors")._files.items()} == {"low": "x_low.safetensors", "high": "x_high.safetensors"}
    assert {k: p.name for k, p in ref("y_HIGH_v2.safetensors")._files.items()} == {"high": "y_HIGH_v2.safetensors", "low": "y_LOW_v2.safetensors"}
    assert {k: p.name for k, p in ref("z.safetensors")._files.items()} == {"high": "z.safetensors", "low": "z.safetensors"}
    assert {k: p.name for k, p in ref("solo_low.safetensors")._files.items()} == {"low": "solo_low.safetensors"}
    files = {f.name: f for f in lora.scan(d)}
    assert files["x_high.safetensors"].pair == files["x_low.safetensors"].pair == "x_*.safetensors"
    assert files["z.safetensors"].selectable and files["z.safetensors"].family == "wan"


class ToyExpert(torch.nn.Module):
    def __init__(self):
        super().__init__()
        self.blocks = torch.nn.ModuleList([torch.nn.Module()])
        self.blocks[0].attn1 = torch.nn.Module()
        self.blocks[0].attn1.to_q = quant.QuantLinear(8, 8)
        self.blocks[0].ffn = torch.nn.Module()
        self.blocks[0].ffn.net = torch.nn.ModuleList([torch.nn.Module()])
        self.blocks[0].ffn.net[0].proj = quant.QuantLinear(8, 12)
        g = torch.Generator().manual_seed(1)
        for q in (self.blocks[0].attn1.to_q, self.blocks[0].ffn.net[0].proj):
            q.weight.data = torch.randn(q.out_features, 8, generator=g).to(FP8)
            q.bias.data = torch.zeros(q.out_features)
            q.scale = 0.5


def test_runtime_wan_lora_equals_a_merged_reference(tmp_path):
    path = wan_lora(tmp_path / "x.safetensors")
    expert = ToyExpert()
    lora.wan_apply(expert, [lora.WanPatch(path, "x.safetensors", 0.8)])
    q = expert.blocks[0].attn1.to_q
    from safetensors.torch import load_file

    sd = load_file(str(path))
    down, up = sd["diffusion_model.blocks.0.self_attn.q.lora_down.weight"], sd["diffusion_model.blocks.0.self_attn.q.lora_up.weight"]
    merged = q.weight.float() * q.scale + 0.8 * (1.0 / 2) * (up @ down)
    x = torch.randn(4, 8)
    assert torch.allclose(q(x.bfloat16()).float(), x @ merged.T, atol=0.05, rtol=0.02)
    lora.wan_apply(expert, [])
    assert q.loras == [] and expert.blocks[0].ffn.net[0].proj.loras == []

    bad = wan_lora(tmp_path / "big.safetensors", dim=16)
    with pytest.raises(lora.LoraError, match="another Wan model"):
        lora.wan_apply(expert, [lora.WanPatch(bad, "big.safetensors", 1.0)])


def test_anima_refuses_a_wan_lora(tmp_path):
    from pydantic import ValidationError

    from studio.pipelines.t2i_anima import T2IAnimaRequest

    wan_lora(tmp_path / "loras" / "w.safetensors")
    with pytest.raises(ValidationError, match="Wan LoRA라 Anima에 쓸 수 없음"):
        T2IAnimaRequest.model_validate({"prompt": "x", "loras": [{"name": "w.safetensors"}]}, context={"loras_dir": tmp_path / "loras"})


# --- video.retime ---------------------------------------------------------------------------------------


def test_twos_at_24_fps_hold_each_drawing_twice(tmp_path):
    src = tmp_path / "source.mp4"
    storage.ffmpeg("-i", FOOTAGE, "-t", "2", "-vf", "fps=16,scale=128:72", "-c:a", "aac", src)
    out = tmp_path / "held.mp4"
    vr.retime(src, out, "twos", 24, None, RunContext(engine=None, progress=lambda p: None))
    original = rgb_frames(src).astype(np.float32)
    shown = rgb_frames(out)
    assert len(original) == 32 and len(shown) == 48
    for i, frame in enumerate(shown):
        distances = np.abs(original - frame).mean(axis=(1, 2, 3))
        assert distances.argmin() == min(round((i // 2 * 2) / 24 * 16), 31)
    m, s = storage.probe(out), storage.probe(src)
    assert abs(m["duration"] - s["duration"]) <= 1 / 16 + 1e-6
    assert m["audio_codec"] == "aac"


def test_auto_holds_on_twos_and_threes_with_no_single_frame():
    moves = [0.0] * 5 + [9.0] * 3 + [0.0] * 20 + [9.0] * 12 + [0.0, 9.0, 0.0] * 5
    shown = vr.schedule(len(moves), 16, 24, "auto", moves, threshold=1.0)
    assert len(shown) == round(len(moves) / 16 * 24) and shown == sorted(shown)
    runs = [len(list(g)) for _, g in itertools.groupby(shown)]
    assert set(runs) <= {2, 3, 4} and 2 in runs and 3 in runs
    for mode in ("twos", "threes"):  # a lone remainder frame joins the drawing before it
        assert 1 not in [len(list(g)) for _, g in itertools.groupby(vr.schedule(31, 16, 24, mode))]


def test_short_segments_fold_into_their_longer_neighbour():
    assert vr._merge_short([[3, 10], [2, 2], [3, 1], [2, 8]]) == [[3, 10], [2, 11]]  # 1 joins the 8, then the twos meet
    runs = vr._merge_short([[2, 1], [3, 1]] * 20)
    assert all(length >= vr.MIN_SEGMENT for _, length in runs)
    assert all(a[0] != b[0] for a, b in itertools.pairwise(runs))


def test_auto_threshold_defaults_to_the_70th_percentile():
    moves = vr.motion(FOOTAGE)
    assert len(moves) == 124 and moves[0] == moves[1]
    assert max(moves) > min(moves) > 0
    assert vr.schedule(124, 24, 24, "auto", moves) == vr.schedule(
        124, 24, 24, "auto", moves, float(np.percentile(moves, 70))
    )


# --- recipe layer ---------------------------------------------------------------------------------------


class StepReq(BaseModel):
    source: int | None = None
    label: str


class Step:
    """A fake pipeline: one image per run, parents from `source`; `gate` holds it."""

    Request = StepReq

    def __init__(self, name, cancel_after=False):
        self.name, self.gate, self.cancel_after, self.runs = name, threading.Event(), cancel_after, 0
        self.gate.set()

    def run(self, req, ctx):
        self.runs += 1
        if self.cancel_after:  # the cancel lands while this step finishes
            ctx.cancel.set()
            return [Output(image=Image.new("RGB", (8, 8)), seed=None, params=req.model_dump())]
        self.gate.wait(10)
        ctx.check_cancel()
        return [Output(image=Image.new("RGB", (8, 8)), seed=None, params=req.model_dump(),
                       parents=[req.source] if req.source else [])]  # fmt: skip


class ChainReq(BaseModel):
    n: int = 3


class Chain:
    name = "recipe.chain"
    Request = ChainReq

    def run(self, req, ctx):
        prev = None
        for i in range(req.n):
            [prev] = ctx.step(f"step{i}", {"source": prev, "label": f"s{i}"}, (i / req.n, (i + 1) / req.n))
        return []


def test_recipe_saves_steps_in_order_and_chains_parents(settings):
    steps = [Step(f"step{i}") for i in range(3)]
    app = create_app(settings, registry(Chain(), *steps), ModelRegistry({}))
    with TestClient(app, base_url="http://127.0.0.1") as c:
        job = c.post("/jobs", json={"pipeline": "recipe.chain", "request": {}}).json()
        assert wait_for(c, job["id"], "done", "failed")["status"] == "done"
        arts = c.get(f"/jobs/{job['id']}/artifacts").json()
        assert [a["pipeline"] for a in arts] == ["step0", "step1", "step2"]
        assert [json.loads(a["parent_ids"]) for a in arts] == [[], [arts[0]["id"]], [arts[1]["id"]]]
        assert {a["job_id"] for a in arts} == {job["id"]}
        assert storage.read_meta(settings.data_dir / arts[1]["path"])["pipeline"] == "step1"


def test_cancel_in_step_two_keeps_step_one(settings):
    steps = [Step(f"step{i}") for i in range(3)]
    steps[1].gate.clear()
    app = create_app(settings, registry(Chain(), *steps), ModelRegistry({}))
    with TestClient(app, base_url="http://127.0.0.1") as c:
        job = c.post("/jobs", json={"pipeline": "recipe.chain", "request": {}}).json()
        end = deadline()
        while not c.get(f"/jobs/{job['id']}/artifacts").json() and time.monotonic() < end:
            threading.Event().wait(0.02)
        c.delete(f"/jobs/{job['id']}")
        steps[1].gate.set()
        assert wait_for(c, job["id"], "cancelled", "failed", "done")["status"] == "cancelled"
        assert [a["pipeline"] for a in c.get(f"/jobs/{job['id']}/artifacts").json()] == ["step0"]


def test_a_cancel_between_steps_never_starts_the_next(settings):
    steps = [Step("step0", cancel_after=True), Step("step1"), Step("step2")]
    app = create_app(settings, registry(Chain(), *steps), ModelRegistry({}))
    with TestClient(app, base_url="http://127.0.0.1") as c:
        job = c.post("/jobs", json={"pipeline": "recipe.chain", "request": {}}).json()
        assert wait_for(c, job["id"], "cancelled", "failed", "done")["status"] == "cancelled"
        assert [a["pipeline"] for a in c.get(f"/jobs/{job['id']}/artifacts").json()] == ["step0"]
    assert steps[1].runs == 0


class YieldThenFail:
    name = "yield.fail"
    Request = StepReq

    def run(self, req, ctx):
        yield Output(image=Image.new("RGB", (8, 8)), seed=None, params=req.model_dump())
        raise RuntimeError("the second half broke")


def test_what_a_job_yielded_is_kept_when_it_fails_later(settings):
    app = create_app(settings, registry(YieldThenFail()), ModelRegistry({}))
    with TestClient(app, base_url="http://127.0.0.1") as c:
        job = c.post("/jobs", json={"pipeline": "yield.fail", "request": {"label": "x"}}).json()
        assert wait_for(c, job["id"], "failed", "done")["status"] == "failed"
        assert len(c.get(f"/jobs/{job['id']}/artifacts").json()) == 1


def test_step_requests_are_checked_at_submit_with_planned_sources():
    class Info:
        context = {"pipelines": {"i2v.wan22": i2v.I2VWan22()}, "artifacts": lambda id: None, "loras_dir": None}

    video = check_step(Info, "i2v.wan22", {"prompt": "a spin", "frames": 41}, planned=("source",))
    assert "source" not in video and video["frames"] == 41 and isinstance(video["seed"], int)
    with pytest.raises(ValueError, match="4n"):
        check_step(Info, "i2v.wan22", {"prompt": "a spin", "frames": 40}, planned=("source",))
    with pytest.raises(ValueError, match="t2i.anima"):
        check_step(Info, "t2i.anima", {"prompt": "x"})


# --- video prompt ----------------------------------------------------------------------------------------


@pytest.fixture
def key(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "sk-test")


def test_video_prompt_schema_and_retry(tmp_path, server, key):  # noqa: F811
    answers = iter(["{not json", json.dumps({"prompt": " She spins quickly. "})])
    gemini = server(lambda path, body: (200, completion(next(answers))))
    ex = Expander(Settings(tmp_path), gemini_url=gemini.url + "/")
    assert ex.video_prompt("wan", "1girl, umbrella", "rain", "a spin", "gemini", "m") == "She spins quickly."
    assert len(gemini.calls) == 2
    body = gemini.calls[0][1]
    assert body["response_format"]["json_schema"]["schema"]["required"] == ["prompt"]
    assert "Source image prompt: 1girl, umbrella" in body["messages"][1]["content"]
    assert "pace" in body["messages"][0]["content"]
    bad = server(lambda path, body: (200, completion(json.dumps({"prompt": ""}))))
    with pytest.raises(ExpandError, match="did not return a video prompt"):
        Expander(Settings(tmp_path), gemini_url=bad.url + "/").video_prompt("wan", None, None, "x", "gemini", "m")


class FakeEngine:
    def __init__(self, log):
        self.log = log

    def offload(self):
        self.log.append("offload")

    def lend_if_cheap(self):
        self.log.append("lend")


def test_wan_and_h3_prompt_writers_read_the_source_tags_on_a_lent_gpu(tmp_path, server, key):  # noqa: F811
    from studio.engine.tagger import Tag
    from studio.engine.tags import COPYRIGHT, GENERAL, RATING, STYLE
    from studio.pipelines import h3

    class Tagger:
        available = True

        def tag(self, image):
            return [Tag("rating:g", RATING, 0.9), Tag("1girl", GENERAL, 0.9), Tag("vocaloid", COPYRIGHT, 0.5),
                    Tag("bkub", STYLE, 0.5)]

    gemini = server(lambda path, body: (200, completion(json.dumps({"prompt": "She waves."}))))
    ex = Expander(Settings(tmp_path), gemini_url=gemini.url + "/")
    ex.default_model = lambda provider: "m"
    image = tmp_path / "a.png"
    Image.new("RGB", (32, 32)).save(image)
    context = {"artifacts": lambda id: ArtifactRef("image", image, 32, 32), "loras_dir": None}
    expand = {"idea": "a wave", "provider": "gemini", "model": None}
    log = []
    ctx = RunContext(engine=FakeEngine(log), progress=lambda _: None)
    wan = i2v.I2VRequest.model_validate({"source": 1, "expand": expand}, context=context)
    assert i2v.I2VWan22(ex, Tagger()).motion_prompt(wan, ctx, Image.open(image))[0] == "She waves."
    i2va = h3.I2VARequest.model_validate({"source": 1, "expand": expand}, context=context)
    assert h3.I2VAH3(ex, Tagger()).write_prompt(i2va, ctx, [Image.open(image)])[0] == "She waves."
    assert log == ["lend", "lend"]
    for _, body in gemini.calls:
        assert "Source image tags: safe, 1girl, vocaloid\n" in body["messages"][1]["content"]


def test_korean_idea_is_translated_on_the_local_path(tmp_path, server, key):  # noqa: F811
    gemini = server(lambda path, body: (200, completion("a quick spin")))
    ollama = server(lambda path, body: (200, {"message": {"content": json.dumps({"prompt": "She spins quickly."})}}))
    ex = Expander(Settings(tmp_path, local_llm_url=ollama.url), gemini_url=gemini.url + "/")
    image = tmp_path / "a.png"
    Image.new("RGB", (32, 32)).save(image)
    req = i2v.I2VRequest.model_validate(
        {"source": 1, "expand": {"idea": "빠르게 한 바퀴", "provider": "local", "model": None}},
        context={"artifacts": lambda id: ArtifactRef("image", image, 32, 32)},
    )
    log = []
    p = i2v.I2VWan22(ex)
    p.expander.default_model = lambda provider: "local-m"
    prompt, origin = p.motion_prompt(req, RunContext(engine=FakeEngine(log), progress=lambda _: None), Image.open(image))
    assert prompt == "She spins quickly." and log == ["offload"]
    assert (origin.idea, origin.idea_en, origin.provider, origin.model) == ("빠르게 한 바퀴", "a quick spin", "local", "local-m")
    [(_, body)] = ollama.calls
    assert re.search(r"Idea: a quick spin$", body["messages"][1]["content"])
