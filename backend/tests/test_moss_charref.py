"""MOSS plan 2, CharRef: the reference's cached K/V against a joint pass, the stock path kept
bitwise without a reference, the LoRA's keys (the real file's header) and runtime terms, the
picture's inputs, the request and the catalogue. Synthetic tensors on the CPU; no GPU."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import torch
import torch.nn.functional as F
from PIL import Image
from pydantic import ValidationError
from safetensors.torch import save_file
from test_moss import CFG, checkpoint

from studio.engine import catalogue, lora, moss, quant
from studio.engine.pipeline_moss_image import _rotate, _situ
from studio.pipelines import cast
from studio.pipelines.base import ArtifactRef
from studio.pipelines.t2i_moss import CHARREF, PREFIX, T2IMossRequest, with_prefix
from studio.settings import Settings

HEADER = Path(__file__).with_name("charref_v2_header.json")


@pytest.fixture
def model(tmp_path, monkeypatch):
    """The tiny Comfy-Org-style model, dequantized per call (no activation quantization)."""
    monkeypatch.setattr(quant, "INT8_MATMUL", False)
    checkpoint(tmp_path / "moss.safetensors")
    return moss.load_transformer(tmp_path / "moss.safetensors", CFG)


def joint(model, x, t, ctx, ref, skip=()):
    """The reference as ai-toolkit trains it (isolate_refs): its tokens after the text in one
    sequence, modulated at t = 0, attending only to themselves; the target and text attend to all."""
    _, _, h, w = x.shape
    _, _, rh, rw = ref.shape
    mod, head = moss._modulation(model, t, x.device)
    mod0, _ = moss._modulation(model, 0.0, x.device)
    video = moss._embed(model, x)
    rope = model.rope(h, w, ctx.shape[1], x.device).to(video.dtype)
    text = model.text_embedder(ctx, rope[:, h * w :])
    rope = torch.cat((rope, moss.reference_rope(model, rh, rw, ctx.shape[1], x.device).to(video.dtype)), 1)
    s = (h * w) + ctx.shape[1]
    seq = torch.cat((video, text, moss._embed(model, ref)), 1)
    n = seq.shape[1]
    is_ref = torch.arange(n) >= s
    allowed = ~is_ref[:, None] | is_ref[None, :]
    m, r = mod.unbind(1), mod0.unbind(1)

    def affine(y, i, j):
        return torch.cat((y[:, :s] * (1 + m[i][:, None]) + m[j][:, None], y[:, s:] * (1 + r[i][:, None]) + r[j][:, None]), 1)

    def gate(y, i):
        return torch.cat((y[:, :s] * m[i][:, None], y[:, s:] * r[i][:, None]), 1)

    for i, b in enumerate(model.layers):
        if i in skip:
            continue
        q, k, v = b.proj["qkv"](affine(b.norm1(seq), 1, 0)).chunk(3, -1)
        shape = (1, n, b.heads, -1)
        q = _rotate(b.q_norm(q.reshape(shape)), rope).transpose(1, 2)
        k = _rotate(b.k_norm(k.reshape(shape)), rope).transpose(1, 2)
        v = v.reshape(shape).transpose(1, 2)
        a = F.scaled_dot_product_attention(q.to(v.dtype), k.to(v.dtype), v, attn_mask=allowed).transpose(1, 2).flatten(2)
        seq = seq + gate(b.proj["o"](a), 2)
        hidden, g = b.proj["ffn_up_gate"](affine(b.norm2(seq), 4, 3)).chunk(2, -1)
        seq = seq + gate(b.proj["ffn_down"](_situ(hidden, g)), 5)
    y = model.final_norm_video(seq[:, : h * w]) * (1 + head[:, 1, None]) + head[:, 0, None]
    return model.final_linear_video(y).transpose(1, 2).reshape(1, -1, h, w)


def test_the_cached_reference_is_the_joint_isolated_pass(model):
    """K/V from one pass over the reference alone at t = 0, appended to every block's keys, give
    the joint sequence's prediction over the target, on both branches (the negative skips a block
    and has its own text length, so its own frame coordinate)."""
    torch.manual_seed(2)
    x, ref = torch.randn(1, 16, 4, 6), torch.randn(1, 16, 6, 4)
    with torch.no_grad():
        for ctx, skip in ((torch.randn(1, 5, 64, dtype=torch.bfloat16), frozenset()),
                          (torch.randn(1, 3, 64, dtype=torch.bfloat16), frozenset({1}))):  # fmt: skip
            kv = moss.reference_kv(model, ref, ctx.shape[1], skip)
            assert set(kv) == {0, 1} - skip and kv[0][0].shape == (1, 2, 24, 128)
            got = moss.forward(model, x, torch.tensor(700.0), ctx, kv, skip).float()
            want = joint(model, x, torch.tensor(700.0), ctx, ref, skip).float()
            assert got.shape == x.shape and (got - want).abs().max() <= 0.02 * want.abs().max()
            # the reference changes the prediction: it is attended to, not dropped
            plain = model(x, torch.tensor(700.0), ctx, return_dict=False, skip_layers=list(skip))[0].float()
            assert not torch.equal(got, plain)


def test_without_a_reference_the_stock_path_is_bitwise(model, tmp_path, monkeypatch):
    """No cached K/V is the vendored forward exactly; a job without a reference after one with
    CharRef samples exactly as before it (the LoRA's terms are gone)."""
    monkeypatch.setattr(moss, "LATENT_CHANNELS", CFG["latent_channels"])
    torch.manual_seed(3)
    x, ctx = torch.randn(1, 16, 4, 6), torch.randn(1, 5, 64, dtype=torch.bfloat16)
    with torch.no_grad():
        stock = model(x, torch.tensor(700.0), ctx, return_dict=False)[0]
        assert torch.equal(moss.forward(model, x, torch.tensor(700.0), ctx, {0: None, 1: None}), stock)
    pos, neg = ctx[0], torch.randn(2, 64, dtype=torch.bfloat16)
    before = moss.sample(model, pos, neg, (96, 64), 3, 3.0, 5.0, 1, 7)
    lora.moss_apply(model, [lora.MossPatch(tiny_lora(tmp_path), "tiny", 1.0)])
    assert model.layers[0].proj["qkv"].loras
    lora.moss_apply(model, [])
    assert not any(m.loras for m in model.modules() if isinstance(m, quant.QuantLinear))
    assert torch.equal(moss.sample(model, pos, neg, (96, 64), 3, 3.0, 5.0, 1, 7), before)


def tiny_lora(tmp_path, alpha: float | None = None) -> Path:
    """A LoRA for the tiny model in CharRef's layout: q, k and v apart (their own downs), o."""
    torch.manual_seed(4)
    out = {}
    for i in range(2):
        for part, (o, n) in {"q": (256, 256), "k": (256, 256), "v": (256, 256), "o": (256, 256)}.items():
            key = f"diffusion_model.layers.{i}.proj.{part}"
            out[f"{key}.lora_A.weight"] = torch.randn(2, n, dtype=torch.bfloat16)
            out[f"{key}.lora_B.weight"] = torch.randn(o, 2, dtype=torch.bfloat16)
    if alpha is not None:
        out["diffusion_model.layers.1.proj.k.alpha"] = torch.tensor(alpha)
    save_file(out, str(tmp_path / "tiny.safetensors"))
    return tmp_path / "tiny.safetensors"


def test_runtime_terms_are_the_merged_lora(model, tmp_path):
    """q, k and v land on their rows of the fused qkv, each scaled by its alpha / rank and the
    strength, and o on its layer: the layer's output is that of base + the merged delta."""
    from safetensors.torch import load_file

    path = tiny_lora(tmp_path, alpha=4.0)  # block 1's k: alpha 4, rank 2
    lora.moss_apply(model, [lora.MossPatch(path, "tiny", 0.5)])
    f = load_file(str(path))
    x = torch.randn(3, 256, dtype=torch.bfloat16)
    for i in range(2):
        def delta(part, scale=1.0):
            k = f"diffusion_model.layers.{i}.proj.{part}"
            return f[f"{k}.lora_B.weight"].float() @ f[f"{k}.lora_A.weight"].float() * scale

        for name, d in (("qkv", torch.cat([delta("q"), delta("k", 2.0 if i == 1 else 1.0), delta("v")])), ("o", delta("o"))):
            layer = model.layers[i].proj[name]
            want = x.float() @ (layer.dequant(torch.float32) + 0.5 * d).T
            got = layer(x).float()
            assert (got - want).abs().max() <= 0.02 * want.abs().max()
    # A full delta beside a pair is refused by name before any layer changes.
    applied = [list(model.layers[i].proj[n].loras) for i in range(2) for n in ("qkv", "o")]
    bad = tmp_path / "bad"
    bad.mkdir()
    with_diff = load_file(str(tiny_lora(bad))) | {"diffusion_model.layers.0.proj.o.diff": torch.zeros(256, 256)}
    save_file(with_diff, str(bad / "tiny.safetensors"))
    with pytest.raises(lora.LoraError, match=r"1 keys match no module \(diffusion_model.layers.0.proj.o.diff\)"):
        lora.moss_apply(model, [lora.MossPatch(bad / "tiny.safetensors", "bad", 1.0)])
    assert [list(model.layers[i].proj[n].loras) for i in range(2) for n in ("qkv", "o")] == applied


def full_keys() -> dict:
    """The full-size model's LoRA key map on the meta device: 42 blocks, INT8 projections."""
    config = {**CFG, "dim": 3072, "ffn_dim": 8192, "num_heads": 24, "num_layers": 42, "text_dim": 4096, "latent_channels": 128}
    model = moss.build_transformer(config)
    names = (f"layers.{i}.proj.{n}." for i in range(42) for n in ("qkv", "o", "ffn_up_gate", "ffn_down"))
    quant.quantize(model, {n: (quant.INT8, 256) for n in names})
    return lora.moss_key_map(model)


def test_the_real_charref_header_matches_every_key_and_refuses_strays():
    header = json.loads(HEADER.read_text())
    keys = full_keys()
    targets, fused = lora.moss_targets(CHARREF, header, keys)
    assert len(targets) == 42 * 3 and len(fused) == 42  # o, ffn_up_gate, ffn_down; q/k/v onto qkv
    assert keys["diffusion_model.layers.41.proj.ffn_up_gate"].out_features == header[
        "diffusion_model.layers.41.proj.ffn_up_gate.lora_B.weight"]["shape"][0]
    stray = header | {"diffusion_model.layers.0.proj.qkv_x.lora_A.weight": {}, "diffusion_model.text_embedder.proj.lora_A.weight": {}}
    with pytest.raises(lora.LoraError, match=r"2 keys match no module \(diffusion_model.layers.0.proj.qkv_x.lora_A.weight, diffusion_model.text_embedder"):
        lora.moss_targets(CHARREF, stray, keys)
    for role in ("diff", "diff_b"):  # recognised, but an INT8 layer cannot take a full delta
        with pytest.raises(lora.LoraError, match=rf"1 keys match no module \(diffusion_model.layers.0.proj.o.{role}\)"):
            lora.moss_targets(CHARREF, header | {f"diffusion_model.layers.0.proj.o.{role}": {}}, keys)
    no_k = {k: v for k, v in header.items() if ".layers.3.proj.k." not in k}
    with pytest.raises(lora.LoraError, match=r"4 keys .*layers.3.proj.q.lora_A.weight"):
        lora.moss_targets(CHARREF, no_k, keys)


def test_the_picture_reaches_the_vision_tower_at_384_squared_with_its_placeholders():
    pixels, grid = moss.vision_input(Image.new("RGB", (832, 1216), "white"))
    # 832×1216 -> 318×464 (147 456 px budget) -> the processor's multiples of 32: 320×448.
    assert grid.tolist() == [[1, 28, 20]] and moss.image_tokens(grid) == 140 and pixels.shape == (28 * 20, 3 * 2 * 16 * 16)
    small = moss.vision_input(Image.new("RGB", (256, 320), "white"))[1]
    assert small.tolist() == [[1, 20, 16]]  # never upscaled: 256×320 is under the budget
    # Qwen's own minimum (256²) would enlarge 64×64 to 256×256: the processed size stays 64×64.
    assert moss.vision_input(Image.new("RGB", (64, 64)))[1].tolist() == [[1, 4, 4]]
    # 600×400 -> 470×314; rounding to 32 gives 480×320 = 153 600 px, over budget: the long side
    # gives way, 448×320 = 143 360 px.
    assert moss.vision_input(Image.new("RGB", (600, 400)))[1].tolist() == [[1, 20, 28]]
    with pytest.raises(ValueError, match="at least 32 px"):
        moss.vision_input(Image.new("RGB", (31, 400)))

    class Tok:
        def apply_chat_template(self, messages, **kw):
            self.content, self.kw = messages[0]["content"], kw
            return f"<user>{self.content}</user>"

        def __call__(self, text, truncation, max_length):
            self.truncation = truncation
            return {"input_ids": [len(text)]}

    tok = Tok()
    moss.token_ids(tok, "1girl, smile", 3)
    assert tok.content == "Picture 1: <|vision_start|><|image_pad|><|image_pad|><|image_pad|><|vision_end|>1girl, smile"
    assert tok.kw["enable_thinking"] and not tok.truncation
    moss.token_ids(tok, "1girl, smile")
    assert tok.content == "1girl, smile" and tok.truncation


def test_reference_latents_invert_decode_at_most_one_megapixel():
    """Downscaled only, to 1 MP with sides of 16, then the posterior mean packed and normalised
    exactly as decode unpacks and denormalises it."""
    seen = []
    torch.manual_seed(5)

    class Vae(torch.nn.Module):
        dtype = torch.float32
        config = SimpleNamespace(batch_norm_eps=1e-4)

        def __init__(self):
            super().__init__()
            self.w = torch.nn.Parameter(torch.zeros(()))
            self.bn = SimpleNamespace(running_mean=torch.randn(128), running_var=torch.rand(128) + 0.5)

        def encode(self, x):
            seen.append(tuple(x.shape))
            self.z = torch.randn(1, 32, x.shape[2] // 8, x.shape[3] // 8)
            return SimpleNamespace(latent_dist=SimpleNamespace(mode=lambda: self.z))

    vae = Vae()
    r = moss.reference_latents(vae, Image.new("RGB", (2000, 1500)))
    assert seen[-1] == (1, 3, 880, 1184) and r.shape == (1, 128, 55, 74)
    bn, eps = vae.bn, 1e-4
    z = r * (bn.running_var + eps).sqrt().view(1, -1, 1, 1) + bn.running_mean.view(1, -1, 1, 1)
    z = z.reshape(1, 32, 2, 2, 55, 74).permute(0, 1, 4, 2, 5, 3).reshape(1, 32, 110, 148)  # decode's unpacking
    torch.testing.assert_close(z, vae.z)
    moss.reference_latents(vae, Image.new("RGB", (520, 700)))
    assert seen[-1] == (1, 3, 688, 512)  # under 1 MP: kept, 700 snapped to 16 downward, never enlarged


# --- the request ----------------------------------------------------------------------------------


def context(tmp_path, charref=True, kind="image"):
    pic = tmp_path / "ref.png"
    Image.new("RGB", (64, 96)).save(pic)
    if charref:
        (tmp_path / CHARREF).write_bytes(b"x")
    arts = {5: ArtifactRef(kind, pic, 64, 96)}
    return {"artifacts": arts.get, "loras_dir": tmp_path}


def test_a_reference_is_a_base_image_with_charref_present(tmp_path):
    ctx = context(tmp_path)
    r = T2IMossRequest.model_validate({"prompt": "smile", "reference": 5}, context=ctx)
    assert r.reference_strength == 1.0 and r.picture().size == (64, 96)
    with pytest.raises(ValidationError, match="trained on MOSS Base"):
        T2IMossRequest.model_validate({"prompt": "smile", "reference": 5, "variant": "sft"}, context=ctx)
    with pytest.raises(ValidationError, match="artifact #6 not found"):
        T2IMossRequest.model_validate({"prompt": "smile", "reference": 6}, context=ctx)
    bare = tmp_path / "bare"
    bare.mkdir()
    with pytest.raises(ValidationError, match="fetch_models.py moss-charref"):
        T2IMossRequest.model_validate({"prompt": "smile", "reference": 5}, context=context(bare, charref=False))
    tiny = context(tmp_path) | {"artifacts": {5: ArtifactRef("image", tmp_path / "ref.png", 31, 96)}.get}
    with pytest.raises(ValidationError, match=r"#5 is 31×96; the vision tower needs sides of at least 32 px"):
        T2IMossRequest.model_validate({"prompt": "smile", "reference": 5}, context=tiny)
    with pytest.raises(ValidationError, match="is a mask"):
        T2IMossRequest.model_validate({"prompt": "smile", "reference": 5}, context=context(tmp_path, kind="mask"))
    assert T2IMossRequest.model_validate({"prompt": "smile"}).reference is None  # no context needed without one


def test_a_character_brings_its_first_reference_to_base_only():
    mia = SimpleNamespace(id=1, name="Mia", tags="red eyes", loras={}, references=[])
    aoi = SimpleNamespace(id=2, name="Aoi", tags="", loras={}, references=[7, 8])
    assert cast.apply({"prompt": "smile"}, T2IMossRequest, [mia, aoi])["reference"] == 7
    assert "reference" not in cast.apply({"prompt": "smile", "variant": "sft"}, T2IMossRequest, [aoi])
    assert cast.apply({"prompt": "smile", "reference": 3}, T2IMossRequest, [aoi])["reference"] == 3
    assert "reference" not in cast.apply({"prompt": "smile"}, T2IMossRequest, [mia])


def test_the_prefix_leads_the_prompt_once():
    assert with_prefix("1girl, smile") == f"{PREFIX} 1girl, smile"
    assert with_prefix(with_prefix("1girl, smile")) == f"{PREFIX} 1girl, smile" and with_prefix("") == PREFIX


def test_the_catalogue_lists_charref_under_loras(tmp_path):
    s = Settings(data_dir=tmp_path)
    by = {m["name"]: m for m in catalogue.report(s, {}, installed=None)}
    c = by["moss-charref"]
    assert c["files"][0]["path"] == str(s.loras_dir / CHARREF) and c["pipelines"] == []
    assert c["fetch"] == "python tools/fetch_models.py moss-charref" and c["family"] == "image"
