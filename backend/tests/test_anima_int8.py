"""Speed plan 3: Anima's block linears in INT8 ConvRot, and LoRAs on them as runtime terms."""

import importlib.util
import json
from types import SimpleNamespace

import pytest
import torch
from diffusers import CosmosTransformer3DModel
from safetensors import safe_open
from studio import settings as settings_mod
from studio.engine import catalogue, lllite, lora, quant, registry
from studio.engine.registry import ANIMA_FOLDER, ANIMA_INT8, INT8_LINEARS, load_int8_transformer
from studio.settings import REPO_ROOT, Settings
from test_lora import BASE_ON_29B, DIM, kohya, patch, toy_pipe, write

spec = importlib.util.spec_from_file_location("quantize_anima", REPO_ROOT / "tools" / "quantize_anima.py")
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)

# Anima 2.9B's layout at hidden 256: one block, every linear's input a multiple of ConvRot's 256.
TINY = dict(in_channels=16, out_channels=16, num_attention_heads=2, attention_head_dim=128, num_layers=1,
            mlp_ratio=4.0, text_embed_dim=256, adaln_lora_dim=256, max_size=(128, 240, 240), patch_size=(1, 2, 2),
            rope_scale=(1.0, 4.0, 4.0), concat_padding_mask=True, extra_pos_embed_type=None)


def tiny_folder(tmp_path):
    torch.manual_seed(0)
    model = CosmosTransformer3DModel(**TINY).to(torch.bfloat16)
    folder = tmp_path / ANIMA_FOLDER
    model.save_pretrained(folder / "transformer")
    return folder, model.eval()


def forward(model, g_seed=1):
    g = torch.Generator().manual_seed(g_seed)
    x = torch.randn(1, 16, 1, 32, 32, generator=g).to(torch.bfloat16)
    text = torch.randn(1, 24, 256, generator=g).to(torch.bfloat16)
    with torch.no_grad():
        return model(x, torch.tensor([0.5]), text, padding_mask=torch.zeros(1, 1, 32, 32, dtype=torch.bfloat16),
                     return_dict=False)[0].float()  # fmt: skip


def test_the_tool_writes_int8_block_linears_and_the_loader_reproduces_the_model(tmp_path):
    folder, model = tiny_folder(tmp_path)
    path = tool.quantize(folder)
    assert path == folder / ANIMA_INT8
    with safe_open(path, framework="pt") as f, safe_open(folder / tool.SOURCE, framework="pt") as src:
        keys, source = set(f.keys()), {k: src.get_tensor(k) for k in src.keys()}
        quantized = {k.removesuffix(".comfy_quant") for k in keys if k.endswith(".comfy_quant")}
        # The eight of each block, cross-attention k and v left out.
        assert quantized == {f"transformer_blocks.0.{n}" for n in (
            "attn1.to_q", "attn1.to_k", "attn1.to_v", "attn1.to_out.0", "attn2.to_q", "attn2.to_out.0",
            "ff.net.0.proj", "ff.net.2")}  # fmt: skip
        for m in quantized:
            assert json.loads(bytes(f.get_tensor(f"{m}.comfy_quant").tolist())) == {
                "format": "int8_tensorwise", "convrot": True, "convrot_groupsize": 256}
            q, s = f.get_tensor(f"{m}.weight"), f.get_tensor(f"{m}.weight_scale")
            w = source[f"{m}.weight"].float()
            assert q.dtype == torch.int8 and s.dtype == torch.float32 and s.shape == (w.shape[0], 1)
            assert ((quant.rotate(q.float() * s, 256) - w).norm() / w.norm()) < 0.01
        rest = keys - {f"{m}.{p}" for m in quantized for p in ("weight", "weight_scale", "comfy_quant")}
        assert rest == source.keys() - {f"{m}.weight" for m in quantized}
        assert all(torch.equal(f.get_tensor(k), source[k]) for k in rest)

    loaded = load_int8_transformer(folder)
    names = {n for n, m in loaded.named_modules() if isinstance(m, quant.QuantLinear)}
    assert names == {n for n, _ in model.named_modules() if INT8_LINEARS.match(n)} and len(names) == 8
    ref, got = forward(model), forward(loaded)
    assert (got - ref).norm() / ref.norm() < 0.03  # ~1 % per layer, through one block

    with pytest.raises(SystemExit, match="--force"):
        tool.quantize(folder)


def int8_pipe(tmp_path):
    """toy_pipe with the block linears INT8_LINEARS names as QuantLinear of the same weights."""
    pipe = toy_pipe(tmp_path, block_map=BASE_ON_29B)
    for name, mod in list(pipe.transformer.named_modules()):
        if INT8_LINEARS.match(name):
            q = quant.QuantLinear(DIM, DIM, False, quant.INT8, 4)
            q.weight.data, q.scale = quant.quantize_weight(mod.weight, 4)
            parent, _, child = name.rpartition(".")
            setattr(pipe.transformer.get_submodule(parent), child, q)
    return pipe


def test_a_runtime_term_adds_what_the_merge_adds(tmp_path):
    merged, ran = toy_pipe(tmp_path, block_map=BASE_ON_29B), int8_pipe(tmp_path)
    base = {n: p.detach().clone() for n, p in merged.transformer.named_parameters()}
    q = ran.transformer.get_submodule("transformer_blocks.3.attn1.to_q")  # base block 2 on the block map
    x = torch.randn(20, DIM).to(torch.bfloat16)
    y0, q0 = q(x).float(), q.weight.detach().clone()
    te = "layers.0.self_attn.q_proj.weight"
    te0 = dict(ran.text_encoder.named_parameters())[te].detach().clone()

    f = write(tmp_path / "base.safetensors", kohya(28))  # 28 blocks: remapped onto 2.9B
    lora.apply(merged, [patch(f, sm=0.8, st=1.0)])
    lora.apply(ran, [patch(f, sm=0.8, st=1.0)])
    delta = merged.transformer.get_submodule("transformer_blocks.3.attn1.to_q").weight.float() - base[
        "transformer_blocks.3.attn1.to_q.weight"].float()  # fmt: skip
    assert torch.equal(q.weight, q0) and len(q.loras) == 1
    assert torch.allclose(q(x).float() - y0, x.float() @ delta.T, rtol=0.02, atol=0.02)
    # Linears merge as before: cross-attention k and the text encoder, bitwise as the bf16 pipeline.
    for m, n in ((ran.transformer, "transformer_blocks.3.attn2.to_k.weight"), (ran.text_encoder, te)):
        other = merged.transformer if m is ran.transformer else merged.text_encoder
        assert torch.equal(dict(m.named_parameters())[n], dict(other.named_parameters())[n])
    assert not torch.equal(dict(ran.text_encoder.named_parameters())[te], te0)
    inserted = ran.transformer.get_submodule("transformer_blocks.2.attn1.to_q")
    assert inserted.loras == []  # a block 2.9B added gets no term

    bad = kohya(40) | {"lora_unet_blocks_0_mlp_layer1.lora_up.weight": torch.ones(DIM + 1, 2)}
    with pytest.raises(lora.LoraError, match="mlp_layer1"):
        lora.apply(ran, [patch(write(tmp_path / "bad.safetensors", bad))])
    assert q.loras == [] and torch.equal(dict(ran.text_encoder.named_parameters())[te], te0)

    lora.apply(ran, [patch(f, sm=0.8, st=1.0)])
    lora.apply(ran, [])
    assert q.loras == [] and torch.equal(q(x).float(), y0)


def test_lllite_corrects_the_input_of_an_int8_target(tmp_path):
    pipe = int8_pipe(tmp_path)
    lllite.install(pipe, tmp_path / "block_map.json")
    q = pipe.transformer.get_submodule("transformer_blocks.0.attn1.to_q")
    assert type(q) is lllite.LLLiteQuantLinear and pipe.studio_lllite.linears["blocks.0.self_attn.q_proj"] is q
    x = torch.randn(20, DIM).to(torch.bfloat16)
    q.lllite = [(lambda x, cond, strength: torch.full_like(x, strength), None, 0.5)]
    assert torch.equal(q(x), quant.QuantLinear.forward(q, x + 0.5))


@pytest.mark.parametrize("kitchen, reason", [
    (None, "comfy-kitchen is not installed"),
    (SimpleNamespace(list_backends=lambda: {"cuda": {"available": False, "unavailable_reason": "no _C"}}), "no _C"),
])  # fmt: skip
def test_int8_without_kitchens_cuda_kernel_refuses_to_load(tmp_path, monkeypatch, kitchen, reason):
    monkeypatch.setattr(quant, "ck", kitchen)
    with pytest.raises(RuntimeError, match=f"STUDIO_ANIMA_INT8 is on, but .*{reason}.*STUDIO_ANIMA_INT8=0"):
        registry.load_anima(Settings(data_dir=tmp_path, anima_int8=True))
    # Off, the check does not apply: the load gets as far as the missing model folder.
    with pytest.raises(RuntimeError, match="modular_model_index"):
        registry.load_anima(Settings(data_dir=tmp_path, anima_int8=False))


def test_the_setting_and_the_catalogue_entry(tmp_path, monkeypatch):
    monkeypatch.setenv("STUDIO_ENV_FILE", str(tmp_path / ".env"))
    monkeypatch.setenv("STUDIO_DATA_DIR", str(tmp_path))
    assert settings_mod.load().anima_int8 is Settings.anima_int8
    monkeypatch.setenv("STUDIO_ANIMA_INT8", "1")
    on = settings_mod.load()
    monkeypatch.setenv("STUDIO_ANIMA_INT8", "0")
    off = settings_mod.load()
    assert on.anima_int8 and not off.anima_int8
    entry = {s: next(e for e in catalogue.specs(s) if e.name == "anima-2.9b-int8") for s in (on, off)}
    assert entry[on].files == (tmp_path / "models" / ANIMA_FOLDER / ANIMA_INT8,)
    assert entry[on].pipelines == catalogue.ANIMA_PIPES and entry[off].pipelines == ()
