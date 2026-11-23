"""MOSS-Image: the request, the Comfy-Org INT8 checkpoint against the vendored model, the encoder's
names and embedding rows, the catalogue and the registry family. Synthetic tensors and files on
the CPU; no GPU."""

import json
from types import SimpleNamespace

import pytest
import torch
from pydantic import ValidationError
from safetensors.torch import save_file
from test_video_h3 import convrot_int8

from studio.engine import catalogue, lora, moss, quant, timing
from studio.engine.h3 import _File
from studio.engine.pipeline_moss_image import MOSSImageTransformer
from studio.engine.registry import ANIMA, Group, ModelRegistry, default_registry
from studio.pipelines import cast
from studio.pipelines.t2i_moss import T2IMossRequest, size
from studio.settings import Settings

# --- the request ----------------------------------------------------------------------------------


def req(**kw) -> T2IMossRequest:
    return T2IMossRequest.model_validate({"prompt": "1girl, solo", **kw})


def test_defaults_are_the_model_cards():
    r = req()
    assert (r.steps, r.cfg, r.shift, r.uncond_skip_layer, r.negative_prompt) == (50, 3.0, 5.0, 22, "")
    assert (r.variant, r.ratios, r.megapixels) == ("base", ["1:1"], 1.0)
    assert req(variant="sft").variant == "sft" and req(uncond_skip_layer=None).uncond_skip_layer is None
    for bad in ({"variant": "turbo"}, {"uncond_skip_layer": 42}, {"loras": []}, {"sampler": "euler"}):
        with pytest.raises(ValidationError):
            req(**bad)


def test_sizes_are_multiples_of_16_within_a_quarter_to_two_megapixels():
    r = req(ratios=["13:19"], megapixels=832 * 1216 / 1024**2)
    assert size(r.ratios[0], r.megapixels) == (832, 1216)
    assert size("1:1", 2.0) == (1440, 1440) and req(megapixels=2.0)  # nearest is 1456², past 2 MP
    assert size("1:1", 0.25) == (512, 512) and size("1:1", 1.0) == (1024, 1024)
    for mp in (0.2, 2.25):
        with pytest.raises(ValidationError):
            req(megapixels=mp)
    with pytest.raises(ValidationError, match="21:4"):  # a side past 2048
        req(ratios=["1:1", "21:4"], megapixels=2.0)


def test_a_blank_prompt_needs_characters_whose_tags_join_it():
    with pytest.raises(ValidationError, match="blank"):
        req(prompt=" ")
    sheet = SimpleNamespace(id=1, name="Mia", tags="mia \\(idol\\), red eyes", loras={"anima": [{"name": "a"}]}, references=[])
    out = cast.apply({"prompt": "smile", "characters": [1]}, T2IMossRequest, [sheet])
    assert out["prompt"] == "smile, mia \\(idol\\), red eyes" and "loras" not in out
    assert T2IMossRequest.model_validate(out).cast[0].name == "Mia"


# --- the transformer: Comfy-Org's INT8 layout on the vendored model -------------------------------

CFG = {"dim": 256, "ffn_dim": 256, "num_heads": 2, "num_layers": 2, "text_dim": 64, "freq_dim": 256,
       "latent_channels": 16, "rope_base": 10000.0}  # fmt: skip
QUANT = json.dumps({"format": "int8_tensorwise", "convrot": True, "convrot_groupsize": 256}).encode()
HINT = b'{"attention": "comfy_kitchen_int8"}'


def _bytes(b: bytes) -> torch.Tensor:
    return torch.tensor(list(b), dtype=torch.uint8)


def checkpoint(path) -> MOSSImageTransformer:
    """A Comfy-Org-style file of a random tiny model at `path`, and that model with the file's
    dequantized weights: [q; k; v] fused into qkv, every block projection INT8 ConvRot."""
    torch.manual_seed(0)
    ref = MOSSImageTransformer(**CFG).to(torch.bfloat16)
    state = ref.state_dict()
    out = {}
    for k, v in state.items():
        if ".proj." in k and k.startswith("layers."):
            continue
        out[k] = v.float() if k == "rope.bands" else v
    for i, block in enumerate(ref.layers):
        p = block.proj
        weights = {"qkv": torch.cat([p["q"].weight, p["k"].weight, p["v"].weight]),
                   **{n: p[n].weight for n in ("o", "ffn_up_gate", "ffn_down")}}  # fmt: skip
        for name, w in weights.items():
            q, s = convrot_int8(w, 256)
            key = f"layers.{i}.proj.{name}"
            out |= {f"{key}.weight": q, f"{key}.weight_scale": s.float(), f"{key}.comfy_quant": _bytes(QUANT)}
            dequant = quant.rotate(q.float() * s, 256).to(torch.bfloat16)
            if name == "qkv":
                for part, rows in zip("qkv", dequant.chunk(3)):
                    p[part].weight.data = rows.clone()
            else:
                p[name].weight.data = dequant
        out[f"layers.{i}.comfy_attention.config"] = _bytes(HINT)
    save_file(out, str(path))
    return ref.eval()


def test_the_int8_file_runs_as_the_vendored_model(tmp_path, monkeypatch):
    """The fused projections split as [q; k; v] and the patched block keep the original's math:
    dequantized (no activation quantization) it matches the vendored model on the same weights."""
    monkeypatch.setattr(quant, "INT8_MATMUL", False)
    ref = checkpoint(tmp_path / "moss.safetensors")
    model = moss.load_transformer(tmp_path / "moss.safetensors", CFG)
    assert isinstance(model.layers[0].proj["qkv"], quant.QuantLinear) and "q" not in model.layers[0].proj
    torch.manual_seed(1)
    x, ctx = torch.randn(1, 16, 4, 6), torch.randn(1, 5, 64, dtype=torch.bfloat16)
    with torch.no_grad():
        for skip in ([], [1]):
            want = ref(x, torch.tensor(700.0), ctx, return_dict=False, skip_layers=skip)[0].float()
            got = model(x, torch.tensor(700.0), ctx, return_dict=False, skip_layers=skip)[0].float()
            assert (got - want).abs().max() <= 0.02 * want.abs().max()


class ZeroTransformer(torch.nn.Module):
    """Predicts zeros; `seen` holds the context of every forward."""

    def __init__(self):
        super().__init__()
        self.w = torch.nn.Parameter(torch.zeros(()))
        self.seen = []

    def forward(self, x, t, ctx, return_dict=False, **kw):
        self.seen.append(ctx)
        return (torch.zeros_like(x),)


def test_cfg_1_samples_without_a_negative():
    """The pipeline passes no negative at CFG 1: one forward per step, the positive's."""
    positive, t = torch.randn(3, 8), ZeroTransformer()
    latents = moss.sample(t, positive, None, (32, 32), 4, 1.0, 5.0, 22, 0)
    assert latents.shape == (1, moss.LATENT_CHANNELS, 32 // moss.PATCH, 32 // moss.PATCH)
    assert len(t.seen) == 4 and all(c is not None and c.shape == (1, 3, 8) for c in t.seen)


def test_a_moss_jobs_sampling_is_timed_with_its_steps():
    rec = timing.Recorder()
    timing.run(rec, moss.sample, ZeroTransformer(), torch.randn(3, 8), torch.randn(3, 8), (32, 32), 4, 3.0, 5.0, 22, 0)
    assert rec.steps == 4 and set(rec.phases) == {"sampling"}  # two forwards a step, one step each
    # the job's other MOSS phases are the same marker on the engine's functions
    assert all(f.__wrapped__ for f in (moss.embeds, moss.reference_latents, moss.init_latents, moss.decode, lora.moss_apply))


def test_an_init_runs_the_last_strength_of_the_schedule_from_the_init_noised_to_that_sigma():
    """With a zero velocity the Euler steps leave the latents alone: what comes back is the start."""
    from studio.engine.pipeline_moss_image import MOSSImageScheduler

    t, init = ZeroTransformer(), torch.full((1, moss.LATENT_CHANNELS, 2, 2), 3.0)
    out = moss.sample(t, torch.randn(3, 8), None, (32, 32), 10, 1.0, 5.0, 22, 0, init=init, strength=0.6)
    assert len(t.seen) == 6
    s = MOSSImageScheduler(shift=5.0)
    s.set_timesteps(10)
    sigma = float(s.sigmas[len(s.timesteps) - 6])
    noise = torch.randn(out.shape, generator=torch.Generator("cpu").manual_seed(0))
    assert 0.8 < sigma < 1 and torch.allclose(out, sigma * noise + (1 - sigma) * init)


def test_the_key_map_names_missing_and_leftover_keys(tmp_path):
    model = moss.build_transformer(CFG)
    checkpoint(tmp_path / "moss.safetensors")
    header = {k: v for k, v in _File(tmp_path / "moss.safetensors").header.items()}
    names = moss.transformer_names(header, model)
    assert "layers.0.comfy_attention.config" not in names and names["layers.1.proj.qkv.weight"] == "layers.1.proj.qkv.weight"
    broken = {k: v for k, v in header.items() if k != "layers.1.proj.o.weight"} | {"layers.1.proj.q.weight": {}}
    with pytest.raises(moss.MossLoadError) as e:
        moss.transformer_names(broken, model)
    assert "missing from the checkpoint (layers.1.proj.o.weight)" in str(e.value)
    assert "match nothing (layers.1.proj.q.weight)" in str(e.value)


# --- the encoder ----------------------------------------------------------------------------------


def test_encoder_names_take_the_language_model_and_refuse_the_unknown():
    names, other = moss.encoder_names({
        "model.language_model.layers.0.mlp.up_proj.weight": {}, "model.language_model.norm.weight": {},
        "model.visual.blocks.0.attn.qkv.weight": {}, "lm_head.weight": {}, "mtp.fc.weight": {}, "model.extra.weight": {},
    })  # fmt: skip
    assert names == {"layers.0.mlp.up_proj.weight": "model.language_model.layers.0.mlp.up_proj.weight",
                     "norm.weight": "model.language_model.norm.weight"}  # fmt: skip
    assert other == ["model.extra.weight"]


def test_embedding_rows_dequantize_as_the_layer_would(tmp_path):
    w = torch.randn(10, 256)
    q, s = convrot_int8(w, 256)
    save_file({"e.weight": q}, str(tmp_path / "e.safetensors"))
    layer = quant.QuantLinear(256, 10, bias=False, fmt=quant.INT8, convrot=256)
    layer.weight.data, layer.scale = q, s
    with _File(tmp_path / "e.safetensors") as f:
        rows = moss._Rows(f, "e.weight", s, 256)(torch.tensor([3, 1, 3]))
    torch.testing.assert_close(rows, layer.dequant(torch.bfloat16)[[3, 1, 3]])  # bf16 tolerance


# --- catalogue and registry -----------------------------------------------------------------------


def test_the_catalogue_lists_moss_with_presence_and_its_fetch_command(tmp_path, monkeypatch):
    import hashlib
    from dataclasses import replace

    s = Settings(data_dir=tmp_path)
    vae = s.moss_dir / moss.VAE
    vae.parent.mkdir(parents=True)
    vae.write_bytes(b"x" * 3)
    monkeypatch.setitem(catalogue.ENTRIES, "moss-vae", replace(
        catalogue.ENTRIES["moss-vae"], sha256=hashlib.sha256(vae.read_bytes()).hexdigest()))
    by = {m["name"]: m for m in catalogue.report(s, {moss.MOSS_SFT: "gpu"}, installed=None)}
    assert by["moss-vae"]["present"] and by["moss-vae"]["fetch"] is None and by["moss-vae"]["files"][0]["path"] == str(vae)
    base = by["moss-base-int8"]
    assert not base["present"] and base["fetch"] == "python tools/fetch_models.py moss-base-int8"
    assert base["files"][0]["path"] == str(s.moss_dir / moss.VARIANTS["base"][1]) and base["resident"] == moss.MOSS_BASE
    assert by["moss-sft-int8"]["residency"] == "gpu"
    assert by["moss-encoder-int8"]["files"][0]["path"] == str(s.moss_dir / moss.ENCODER)
    configs = {f["path"] for f in by["moss-configs"]["files"]}
    assert {str(s.moss_dir / c) for c in moss.CONFIGS} <= configs
    assert all(by[n]["pipelines"] == ["t2i.moss"] for n in ("moss-base-int8", "moss-encoder-int8"))
    assert by["moss-sft-int8"]["pipelines"] == ["t2i.moss", "freefield.moss-image"]
    # Every file plain t2i needs; CharRef only with a reference (test_moss_charref).
    assert moss.FETCH.split()[2:] == [n for n in catalogue.ENTRIES if n.startswith("moss-") and n != "moss-charref"]


class Fake:
    def to(self, device):
        return self


def test_moss_never_waits_beside_another_family():
    groups = default_registry(Settings(data_dir=__import__("pathlib").Path("/x")))._groups
    assert {groups[moss.MOSS_BASE].family, groups[moss.MOSS_SFT].family} == {"moss"}
    r = ModelRegistry({ANIMA: Group(Fake, 7, "anima"), moss.MOSS_BASE: Group(Fake, 5.3, "moss"),
                       moss.MOSS_SFT: Group(Fake, 5.3, "moss")}, available_gb=lambda: 64)  # fmt: skip
    r.get(ANIMA)
    r.get(moss.MOSS_BASE)
    assert r.status()[ANIMA] == "disk"
    r.get(moss.MOSS_SFT)
    assert r.status() == {ANIMA: "disk", moss.MOSS_BASE: "ram", moss.MOSS_SFT: "gpu"}
    r.get(ANIMA)
    assert r.status() == {ANIMA: "gpu", moss.MOSS_BASE: "disk", moss.MOSS_SFT: "disk"}
