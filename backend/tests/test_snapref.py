"""SnapRef on a tiny real Cosmos transformer (comic plan 24), on the CPU."""

import hashlib
import json
from types import SimpleNamespace

import pytest
import torch
import torch.nn.functional as F
from diffusers.guiders import ClassifierFreeGuidance
from diffusers.models.transformers.transformer_cosmos import CosmosTransformer3DModel
from PIL import Image
from safetensors.torch import save_file

from studio.engine import snapref, timing

HEADS, HEAD_DIM, CTX = 2, 12, 8
HIDDEN = HEADS * HEAD_DIM
BASE_BLOCKS, BLOCKS, BLOCK_MAP = 2, 3, [0, 2]  # a "base" file placed on a deeper model, as 28 on 2.9B's 40
SHAPES = {  # target -> (in, out)
    "self_attn.q_proj": (HIDDEN, HIDDEN), "self_attn.k_proj": (HIDDEN, HIDDEN), "self_attn.v_proj": (HIDDEN, HIDDEN),
    "self_attn.output_proj": (HIDDEN, HIDDEN), "mlp.layer1": (HIDDEN, 2 * HIDDEN), "mlp.layer2": (2 * HIDDEN, HIDDEN),
    "cross_attn.q_proj": (HIDDEN, HIDDEN), "cross_attn.output_proj": (HIDDEN, HIDDEN),
}  # fmt: skip
TGT = [t for t in SHAPES if t.startswith("self_attn.")]


def transformer() -> CosmosTransformer3DModel:
    torch.manual_seed(0)
    tr = CosmosTransformer3DModel(in_channels=4, out_channels=4, num_attention_heads=HEADS, attention_head_dim=HEAD_DIM,
                                  num_layers=BLOCKS, mlp_ratio=2.0, text_embed_dim=CTX, adaln_lora_dim=4,
                                  max_size=(4, 32, 32), rope_scale=(1.0, 4.0, 4.0), extra_pos_embed_type=None)  # fmt: skip
    for w in tr.parameters():  # AdaLN-zero gates start at 0: every block would add nothing
        torch.nn.init.normal_(w, std=0.3)
    return tr.eval()


def write_file(folder, tamper: bool = False):
    g = torch.Generator().manual_seed(1)
    sd = {}
    for stream, targets in (("ref", list(SHAPES)), ("tgt", TGT)):
        for b in range(BASE_BLOCKS):
            for t in targets:
                i, o = SHAPES[t]
                root = f"anima_ref_kv.{stream}.blocks.{b}.{t}."
                sd[root + "lora_down"] = (torch.randn(4, i, generator=g) * 0.3).to(torch.bfloat16)
                sd[root + "lora_up"] = (torch.randn(o, 4, generator=g) * 0.3).to(torch.bfloat16)
                sd[root + "alpha"] = torch.tensor(4.0)
    sd["anima_ref_kv.mode_embed"] = torch.randn(2, HIDDEN, generator=g)
    meta = {"format": "anima_ref_kv/1", "ref_t": 10, "modes": ["cs", "char"]}
    path = folder / "snapref_v1a.safetensors"
    save_file(sd, str(path), metadata={"anima_ref_kv": json.dumps(meta)})
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    (folder / "SHA256SUMS").write_text(f"{'0' * 64 if tamper else sha} *./snapref_v1a.safetensors\n0f91  *./NOTICE.txt\n")
    (folder / "block_map.json").write_text(json.dumps(BLOCK_MAP))
    return path


@pytest.fixture
def pipe(tmp_path, monkeypatch):
    path = write_file(tmp_path)
    p = SimpleNamespace(transformer=transformer(), guider=ClassifierFreeGuidance(guidance_scale=4.5))
    snapref.install(p, path, tmp_path / "block_map.json")
    # The VAE and the text encoder are the pipeline's own; here a latent and a caption stand in.
    monkeypatch.setattr("studio.pipelines.anima_base.encode", lambda pipe, im: torch.randn(1, 4, 1, im.height // 8, im.width // 8, generator=torch.Generator().manual_seed(2)))
    monkeypatch.setattr("studio.engine.prompt.encode", lambda pipe, text: torch.ones(1, 5, CTX))
    return p


def forward(p, seed: int = 3):
    g = torch.Generator().manual_seed(seed)
    with torch.no_grad():
        return p.transformer(hidden_states=torch.randn(1, 4, 1, 8, 8, generator=g), timestep=torch.tensor([0.5]),
                             encoder_hidden_states=torch.randn(1, 5, CTX, generator=g), padding_mask=torch.zeros(1, 1, 8, 8),
                             return_dict=False)[0]  # fmt: skip


def picture(w=64, h=96):
    return Image.new("RGB", (w, h), (200, 30, 30))


def test_read_sums_takes_both_spellings(tmp_path):
    p = tmp_path / "SHA256SUMS"
    p.write_text("ABC *./snapref_v1a.safetensors\ndef  LICENSE.md\n\n")
    assert snapref.read_sums(p) == {"snapref_v1a.safetensors": "abc", "LICENSE.md": "def"}


def test_a_file_that_does_not_match_its_sums_is_refused(tmp_path):
    path = write_file(tmp_path, tamper=True)
    with pytest.raises(snapref.SnapRefError, match="SHA256SUMS"):
        snapref.verify(path)


def test_the_base_file_goes_on_through_the_block_map(pipe):
    w = snapref._weights(pipe.studio_snapref, BLOCKS)
    assert {k.split(".")[1] for k in w.terms["ref"]} == {"0", "2"}  # block 1 is inserted: no LoRA
    assert len(w.terms["ref"]) == BASE_BLOCKS * len(SHAPES) and len(w.terms["tgt"]) == BASE_BLOCKS * len(TGT)
    assert w.ref_t == 10 and w.modes == ["cs", "char"] and w.mode_embed.shape == (2, HIDDEN)


def test_preview_metadata_key_and_filename_use_the_same_format(tmp_path):
    from safetensors import safe_open
    from safetensors.torch import save_file

    original = write_file(tmp_path)
    with safe_open(original, framework="pt") as f:
        tensors = {k: f.get_tensor(k) for k in f.keys()}
        info = json.loads(f.metadata()["anima_ref_kv"])
    info["version"] = "v2a-pre2"
    path = tmp_path / "snapref_v2a_pre2.safetensors"
    save_file(tensors, str(path), metadata={"snapref": json.dumps(info)})
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    (tmp_path / "SHA256SUMS").write_text(f"{sha} *./{path.name}\n", encoding="utf-8")
    weights = snapref.load(path, BLOCKS, tmp_path / "block_map.json")
    assert weights.meta["version"] == "v2a-pre2"
    assert weights.ref_t == 10 and weights.modes == ["cs", "char"]
    assert len(weights.terms["tgt"]) == BASE_BLOCKS * len(TGT)


def test_explicit_rope_positions_equal_the_model_grid():
    tr = transformer()
    cos, sin = tr.rope(torch.zeros(1, 5, 1, 4, 6))
    hh, ww = torch.meshgrid(torch.arange(2), torch.arange(3), indexing="ij")
    got = snapref.rope_at(tr.rope, torch.zeros(6), hh.flatten(), ww.flatten())
    assert torch.allclose(got[0], cos) and torch.allclose(got[1], sin)


def test_the_strength_bias_is_attention_over_biased_reference_keys():
    g = torch.Generator().manual_seed(4)
    q, k, v, kr, vr = (torch.randn(1, 2, n, 8, generator=g) for n in (5, 5, 5, 7, 7))
    for bias in (0.0, 1.0, -2.0):
        mask = torch.cat([torch.full((7,), bias), torch.zeros(5)]).expand(5, 12)
        want = F.scaled_dot_product_attention(q, torch.cat([kr, k], 2), torch.cat([vr, v], 2), attn_mask=mask)
        assert torch.allclose(snapref.biased_attention(q, k, v, kr, vr, bias), want, atol=1e-5)


def test_the_reference_is_recorded_once_and_read_by_the_target(pipe):
    plain = forward(pipe)
    snapref.apply(pipe, snapref.Reference(picture()), (64, 64))
    a = pipe.studio_snapref.active
    # every block, the inserted one too: [1, heads, 4x6 patches of a 32x48 latent, head dim]
    assert len(a.cache) == BLOCKS and all(k.shape == (1, HEADS, 24, HEAD_DIM) for k, _ in a.cache)
    tgt_only = forward(pipe)  # the target stream is on in every forward; nothing reads the reference
    assert not torch.allclose(tgt_only, plain)
    with snapref._reading(pipe.studio_snapref, True):
        read = forward(pipe)
    assert not torch.allclose(read, tgt_only)
    pipe.studio_snapref.active.ref.strength = -40.0  # a reference no key attends to: as if none were read
    with snapref._reading(pipe.studio_snapref, True):
        assert torch.allclose(forward(pipe), tgt_only, atol=1e-4)
    snapref.clear(pipe)
    assert torch.allclose(forward(pipe), plain)  # cleared: the model as installed


def test_the_mode_changes_the_recorded_reference(pipe):
    snapref.apply(pipe, snapref.Reference(picture(), mode="cs"), (64, 64))
    cs = pipe.studio_snapref.active.cache[0][0]
    snapref.apply(pipe, snapref.Reference(picture(), mode="char"), (64, 64))
    assert not torch.allclose(pipe.studio_snapref.active.cache[0][0], cs)


def test_request_adapter_path_is_restored_after_success_failure_and_default_followup(pipe, tmp_path, monkeypatch):
    configured = pipe.studio_snapref.path
    folder = tmp_path / "alternate";folder.mkdir()
    alternate = write_file(folder)
    snapref.apply(pipe, snapref.Reference(picture()), (64, 64), path=alternate)
    assert pipe.studio_snapref.path == configured
    assert pipe.studio_snapref._key[0] == str(alternate)
    snapref.clear(pipe)
    snapref.apply(pipe, snapref.Reference(picture()), (64, 64))
    assert pipe.studio_snapref.path == configured
    assert pipe.studio_snapref._key[0] == str(configured)
    snapref.clear(pipe)

    def fail(*args):
        assert pipe.studio_snapref.path == alternate
        raise RuntimeError("capture failed")

    monkeypatch.setattr(snapref, "_apply", fail)
    with pytest.raises(RuntimeError, match="capture failed"):
        snapref.apply(pipe, snapref.Reference(picture()), (64, 64), path=alternate)
    assert pipe.studio_snapref.path == configured


def test_a_cache_that_would_not_fit_drops_to_half_a_megapixel_with_a_note(pipe, monkeypatch):
    monkeypatch.setattr(snapref, "fits", lambda tr, tokens: False)
    rec = timing.Recorder()
    ran = timing.run(rec, snapref.apply, pipe, snapref.Reference(picture(1024, 1536)), (64, 64))
    assert ran.megapixels == snapref.FALLBACK_MP
    assert rec.notes == ["SnapRef: snapref_v1a.safetensors, mode cs, strength 0",
                         "참고 그림 1 MP의 K/V가 VRAM에 맞지 않아 0.5 MP로 낮춤"]
    assert rec.summary(1.0, None)["notes"] == rec.notes


def test_kv_bytes_counts_every_block_k_and_v():
    tr = transformer()
    assert snapref.kv_bytes(tr, 100) == BLOCKS * 2 * 100 * HIDDEN * 2


def test_stitch_puts_the_pictures_side_by_side_at_the_first_height():
    out = snapref.stitch([Image.new("RGB", (40, 60), "red"), Image.new("RGB", (20, 20), "blue")])
    assert out.size == (100, 60) and out.getpixel((10, 10)) == (255, 0, 0) and out.getpixel((90, 10)) == (0, 0, 255)


def test_shrink_never_enlarges_and_floors_sides_to_16():
    assert snapref.shrink(picture(100, 50), 1.0).size == (96, 48)  # small: floored to 16, never enlarged
    assert snapref.shrink(picture(2048, 2048), 1.0).size == (1024, 1024)
    assert snapref.shrink(picture(1000, 1500), 0.5).size == (576, 880)


@pytest.mark.parametrize(("ref", "want"), [
    (snapref.Reference(None), [True, False]),  # trained default: only the conditional pass reads it
    (snapref.Reference(None, in_uncond=True), [True, True]),
    (snapref.Reference(None, guidance=6.0), [True, True, False]),  # both, then the extra pass without it
])  # fmt: skip
def test_each_pass_reads_the_reference_as_set(pipe, monkeypatch, ref, want):
    reads, real = [], snapref._reading

    def spy(state, on):
        reads.append(on)
        return real(state, on)

    monkeypatch.setattr(snapref, "_reading", spy)
    st = pipe.studio_snapref
    st.weights = snapref._weights(st, BLOCKS)
    st.active = snapref._Active(ref, [(torch.zeros(1, HEADS, 1, HEAD_DIM),) * 2] * BLOCKS, 1)
    pipe.scheduler = SimpleNamespace(sigmas=torch.tensor([0.8, 0.0]))
    g = torch.Generator().manual_seed(5)
    bs = SimpleNamespace(num_inference_steps=1, latents=torch.randn(1, 4, 1, 8, 8, generator=g), dtype=torch.float32,
                         prompt_embeds=torch.randn(1, 5, CTX, generator=g), negative_prompt_embeds=torch.randn(1, 5, CTX, generator=g),
                         padding_mask=torch.zeros(1, 1, 8, 8))  # fmt: skip
    bs.latent_model_input, bs.timestep = bs.latents, torch.tensor([0.8])
    with torch.no_grad():
        snapref.denoise({"encoder_hidden_states": ("prompt_embeds", "negative_prompt_embeds")}, pipe, bs, 0, torch.tensor(800.0))
    assert reads == want and bs.noise_pred.shape == bs.latents.shape


def test_apg_drops_the_update_along_the_conditional_prediction():
    g = torch.Generator().manual_seed(6)
    pos, guided = torch.randn(2, 4, 3, generator=g), torch.randn(2, 4, 3, generator=g)
    out = snapref.apg(guided, pos)
    assert torch.allclose(((out - pos) * pos).sum(dim=(1, 2)), torch.zeros(2), atol=1e-5)
