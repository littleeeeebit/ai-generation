"""Phase 5: uploads, sources in requests, i2i / inpaint sampling, the LLLite port, the tagger."""

import io
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import torch
from conftest import FakePipeline, wait_for
from fastapi.testclient import TestClient
from PIL import Image
from pydantic import ValidationError
from safetensors.torch import save_file
from studio.api.app import create_app
from studio.engine import lllite, lora, parity
from studio.engine.registry import ANIMA, ModelRegistry
from studio.engine.sampling import SAMPLERS, Inpaint, KSampler, schedule
from studio.engine.tagger import Tag, pick, to_prompt
from studio.engine.tags import CHARACTER, COPYRIGHT, GENERAL, METADATA, RATING, STYLE
from studio.pipelines.base import ArtifactRef, registry
from studio.pipelines.i2i_anima import I2IAnima, I2IAnimaRequest
from studio.pipelines.inpaint_anima import InpaintAnima, InpaintAnimaRequest, composite
from studio.pipelines.t2i_anima import T2IAnimaRequest
from studio.storage import read_meta

HERE = Path(__file__).parent
REF = json.loads((HERE / "comfy_reference.json").read_text())
SHIFT, STEPS = 3.0, 10


def encoded(im: Image.Image, fmt: str = "PNG", **kw) -> bytes:
    buf = io.BytesIO()
    im.save(buf, format=fmt, **kw)
    return buf.getvalue()


def upload(client, data: bytes, kind: str = "image", name: str = "x.png", **form):
    return client.post("/uploads", files={"file": (name, data)}, data={"kind": kind, **form})


# --- the shared request base ---------------------------------------------------------------


def test_t2i_schema_is_unchanged_by_the_base():
    want = (HERE / "t2i_anima_schema.json").read_text()
    assert json.dumps(T2IAnimaRequest.model_json_schema(), indent=1) + "\n" == want


# --- uploads ---------------------------------------------------------------------------------


@pytest.mark.parametrize("fmt", ["PNG", "WEBP"])
def test_upload_becomes_a_gallery_artifact(client, settings, fmt):
    r = upload(client, encoded(Image.new("RGB", (80, 64), (10, 200, 30)), fmt), name="a.bin")
    assert r.status_code == 200, r.text
    art, prompt = r.json()["artifact"], r.json()["suggested_prompt"]
    assert (art["pipeline"], art["kind"], art["width"], art["height"]) == ("upload", "image", 80, 64)
    assert prompt is None  # no tagger installed in the test data dir
    assert read_meta(settings.data_dir / art["path"]) == {
        "pipeline": "upload",
        "request": {"filename": "a.bin", "kind": "image"},
    }
    assert [a["id"] for a in client.get("/artifacts").json()["items"]] == [art["id"]]
    assert client.get(f"/jobs/{art['job_id']}").json()["status"] == "done"


def test_freefield_uploads_keep_source_alpha_and_soft_red_mask(client):
    image = Image.new("RGBA", (64, 64), (63, 210, 100, 17))
    image.putpixel((1, 0), (234, 0, 50, 0))
    source = upload(client, encoded(image), kind="rgba").json()["artifact"]
    mask = upload(client, encoded(image), kind="red-mask", parent=str(source["id"])).json()["artifact"]
    assert source["kind"] == "image" and mask["kind"] == "mask"
    for item, expected in [(source, image), (mask, image.getchannel("R"))]:
        with Image.open(io.BytesIO(client.get(f"/artifacts/{item['id']}/file").content)) as saved:
            assert saved.mode == expected.mode and saved.tobytes() == expected.tobytes()


def test_jpeg_exif_rotation_is_applied(client):
    exif = Image.Exif()
    exif[0x0112] = 6  # rotate 90° clockwise to display
    r = upload(client, encoded(Image.new("RGB", (80, 64)), "JPEG", exif=exif))
    assert (r.json()["artifact"]["width"], r.json()["artifact"]["height"]) == (64, 80)


@pytest.mark.parametrize(
    "data",
    [
        b"just some text",
        encoded(Image.new("L", (5000, 5000))),
        encoded(Image.new("RGB", (32, 64))),
        encoded(Image.new("RGB", (64, 64)), "GIF"),
        b"\0" * (60 * 1024**2),
    ],
    ids=["text", "5000²", "too small", "gif", "60 MB"],
)
def test_bad_uploads_are_422(client, data):
    assert upload(client, data).status_code == 422
    assert client.get("/artifacts").json()["items"] == []


def test_masks_are_binarised_hidden_and_served(client, settings):
    src = upload(client, encoded(Image.new("RGB", (64, 64)))).json()["artifact"]
    ramp = Image.frombytes("L", (256, 1), bytes(range(256))).resize((256, 64))
    r = upload(client, encoded(ramp), kind="mask", parent=str(src["id"]))
    mask = r.json()["artifact"]
    assert (mask["kind"], json.loads(mask["parent_ids"])) == ("mask", [src["id"]])
    assert r.json()["suggested_prompt"] is None
    with Image.open(settings.data_dir / mask["path"]) as im:
        assert im.mode == "L" and set(im.tobytes()) == {0, 255}
        assert (im.getpixel((127, 0)), im.getpixel((128, 0))) == (0, 255)
    assert [a["id"] for a in client.get("/artifacts").json()["items"]] == [src["id"]]
    assert client.get(f"/artifacts/{mask['id']}/file").status_code == 200
    # A parent must be an image, and only a mask names one.
    assert upload(client, encoded(ramp), kind="mask", parent=str(mask["id"])).status_code == 422
    assert upload(client, encoded(ramp), kind="image", parent=str(src["id"])).status_code == 422


def test_a_jobs_artifacts_masks_included_can_be_read_back(client):
    """For a client whose artifact.created event was lost (SAM results are masks, which the
    gallery listing leaves out)."""
    src = upload(client, encoded(Image.new("RGB", (64, 64)))).json()["artifact"]
    mask = upload(client, encoded(Image.new("L", (64, 64))), kind="mask", parent=str(src["id"])).json()["artifact"]
    got = client.get(f"/jobs/{mask['job_id']}/artifacts").json()
    assert [(a["id"], a["kind"]) for a in got] == [(mask["id"], "mask")]
    assert client.get("/jobs/999/artifacts").status_code == 404


class FakeTagger:
    available = True

    def vocabulary(self):
        return frozenset()

    def tag(self, image):
        return [Tag("rating:g", RATING, 0.9), Tag("1girl", GENERAL, 0.99), Tag("vocaloid", COPYRIGHT, 0.6),
                Tag("bkub", STYLE, 0.7), Tag("smile", GENERAL, 0.5)]


def test_upload_fills_the_prompt_and_stores_tags(settings, fake):
    app = create_app(settings, registry(fake), ModelRegistry({}), tagger=FakeTagger())
    with TestClient(app, base_url="http://127.0.0.1") as c:
        r = upload(c, encoded(Image.new("RGB", (64, 64)))).json()
        assert r["suggested_prompt"] == "safe, 1girl, vocaloid, smile"
        tags = c.get(f"/artifacts/{r['artifact']['id']}/tags").json()
        assert [(t["tag"], t["category"]) for t in tags] == [
            ("rating:g", RATING), ("bkub", STYLE), ("vocaloid", COPYRIGHT), ("1girl", GENERAL), ("smile", GENERAL)]


def test_tagger_thresholds_and_prompt_order():
    """Each category over the model card's threshold; the best rating alone; the prompt is rating,
    counts, characters, copyright, general, with style and meta stored but left out."""
    rows = [("rating:g", RATING, 0.1), ("rating:s", RATING, 0.7), ("rating:q", RATING, 0.5), ("rating:e", RATING, 0.0),
            ("1girl", GENERAL, 0.99), ("smile", GENERAL, 0.5), ("long_hair", GENERAL, 0.9), ("solo", GENERAL, 0.98),
            ("no_humans", GENERAL, 0.4), ("low", GENERAL, 0.16), ("hatsune_miku", CHARACTER, 0.95),
            ("rem_(re:zero)", CHARACTER, 0.3), ("other_char", CHARACTER, 0.26), ("vocaloid", COPYRIGHT, 0.25),
            ("re:zero_kara_hajimeru_isekai_seikatsu", COPYRIGHT, 0.9), ("bkub", STYLE, 0.16), ("ebifurya", STYLE, 0.14),
            ("highres", METADATA, 0.9), ("lowres", METADATA, 0.1)]  # fmt: skip
    found = pick(*map(list, zip(*rows)))
    assert {(t.name, t.category) for t in found} >= {("bkub", STYLE), ("highres", METADATA), ("vocaloid", COPYRIGHT)}
    assert not {t.name for t in found} & {"rating:g", "rating:q", "rating:e", "low", "other_char", "ebifurya", "lowres"}
    assert to_prompt(found) == (
        "sensitive, 1girl, no humans, hatsune miku, rem \\(re:zero\\), re:zero kara hajimeru isekai seikatsu, vocaloid, "
        "solo, long hair, smile"
    )
    assert [to_prompt([Tag(r, RATING, 1.0)]) for r in ("rating:g", "rating:s", "rating:q", "rating:e")] == [
        "safe", "sensitive", "nsfw", "explicit"]


def test_tagger_builds_the_vendored_model_from_safetensors(tmp_path):
    """A PixAI-shaped model in miniature, saved as its config.json and model.safetensors: the
    Tagger builds it with the vendored code (no remote code), every output in its category."""
    from studio.engine import pixai_model
    from studio.engine.tagger import Tagger

    split = [["general", 2], ["character", 1], ["copyright", 1], ["style", 1], ["meta", 1], ["rating", 4]]
    names = ["1girl", "smile", "hatsune_miku", "vocaloid", "bkub", "highres", "rating:s", "rating:g", "rating:q", "rating:e"]
    cfg = {"num_classes": len(names), "img_size": 56, "patch_size": 14, "embed_dim": 32, "depth": 2, "num_heads": 2,
           "mlp_ratio": 2.0, "window_size": 2, "global_att_blocks": [1], "rel_pos_blocks": [], "use_rope": True,
           "use_interp_rope": True, "pretrain_img_size": 28, "retain_cls_token": False, "ln_pre": True,
           "bias_patch_embed": False, "tags": names, "tags_split": split, "architectures": ["ViTDetCls"]}  # fmt: skip
    torch.manual_seed(0)
    model = pixai_model.ViTDetCls(pixai_model.ViTDetClsConfig(**cfg))
    torch.nn.init.constant_(model.head.bias, 4.0)  # every score near 1: each category's tags kept
    (tmp_path / "config.json").write_text(json.dumps(cfg))
    save_file(model.state_dict(), tmp_path / "model.safetensors")
    t = Tagger(tmp_path)
    found = t.tag(Image.new("RGBA", (80, 40), (200, 30, 30, 128)))
    assert t.residency() == "ram" and t.last_seconds is not None
    assert {(x.name, x.category) for x in found} == {
        ("1girl", GENERAL), ("smile", GENERAL), ("hatsune_miku", CHARACTER), ("vocaloid", COPYRIGHT), ("bkub", STYLE),
        ("highres", METADATA), (found[0].name, RATING)}  # fmt: skip
    assert found[0].name.startswith("rating:") and sum(x.category == RATING for x in found) == 1


# --- sources in requests ---------------------------------------------------------------------


def refs(tmp_path) -> dict:
    p = tmp_path / "a.png"
    p.touch()
    return {
        1: ArtifactRef("image", p, 1000, 600),
        2: ArtifactRef("mask", p, 1000, 600),
        3: ArtifactRef("mask", p, 64, 64),
    }


def validate(model, tmp_path, **kw):
    ctx = {"loras_dir": None, "artifacts": refs(tmp_path).get}
    return model.model_validate({"prompt": "x", **kw}, context=ctx)


def test_sources_are_checked(tmp_path):
    with pytest.raises(ValidationError, match="#9 not found"):
        validate(I2IAnimaRequest, tmp_path, source=9)
    with pytest.raises(ValidationError, match="is a mask, not a image"):
        validate(I2IAnimaRequest, tmp_path, source=2)
    with pytest.raises(ValidationError, match="without artifacts in the context"):
        I2IAnimaRequest.model_validate({"prompt": "x", "source": 1}, context={"loras_dir": None})
    with pytest.raises(ValidationError, match="is a image, not a mask"):
        validate(InpaintAnimaRequest, tmp_path, source=1, mask=1)
    with pytest.raises(ValidationError, match="64×64"):
        validate(InpaintAnimaRequest, tmp_path, source=1, mask=3)
    with pytest.raises(ValidationError):  # engine 1 is t2i's alone
        validate(I2IAnimaRequest, tmp_path, source=1, engine=1)
    assert validate(InpaintAnimaRequest, tmp_path, source=1, mask=2).engine == 2


def test_working_size(tmp_path):
    assert validate(I2IAnimaRequest, tmp_path, source=1).size() == (992, 608)  # 62.5 rounds to even
    w, h = validate(I2IAnimaRequest, tmp_path, source=1, megapixels=1.0).size()
    assert (w % 16, h % 16) == (0, 0) and abs(w * h / 1024**2 - 1) < 0.02


# --- sampling from a source --------------------------------------------------------------------


def toy_denoiser(x, sigma):  # identical to tools/comfy_reference.py
    return 0.5 * torch.tanh(x) * (1 - sigma) + 0.1


@pytest.mark.parametrize("key", sorted(REF["denoise"]))
def test_denoise_schedule_matches_comfyui(key):
    name, d = key.split("@")
    assert schedule(name, STEPS, SHIFT, float(d)).tolist() == pytest.approx(REF["denoise"][key], abs=1e-5)


@pytest.mark.parametrize("name", SAMPLERS)
def test_latent_noise_mask_matches_comfyui(name):
    g = torch.Generator().manual_seed(0)
    latent = torch.randn(1, 4, 2, 2, generator=g, dtype=torch.float64)
    first = torch.randn(1, 4, 2, 2, generator=g, dtype=torch.float64)
    mask = torch.tensor([[1.0, 0.0], [0.5, 0.0]], dtype=torch.float64).view(1, 1, 2, 2)
    ks = KSampler(name, "normal", SHIFT, g, denoise=0.6, inpaint=Inpaint(latent, first, mask))
    ks._noise = lambda like: torch.randn(like.shape, generator=g, dtype=torch.float64)
    ks.set_timesteps(sigmas=[0.0] * STEPS)
    x = ks.start(latent, first, STEPS)
    for i, _ in enumerate(ks.timesteps):  # the loop: model input, velocity at it, step
        sigma = float(ks.sigmas[i])
        x_in = ks.model_input(x)
        x = ks.step((x_in - toy_denoiser(x_in, sigma)) / sigma, None, x)[0].double()
    assert x.flatten().tolist() == pytest.approx(REF["inpaint"][name], abs=1e-4)


def test_encode_builds_no_autograd_graph():
    """The VAE's parameters require grad; latents carrying the encoder's graph held 18 GiB."""
    from studio.pipelines import anima_base

    conv = torch.nn.Conv2d(3, 16, 8, stride=8)  # requires_grad, as a loaded diffusers model

    class Vae(torch.nn.Module):
        config = SimpleNamespace(z_dim=16, latents_mean=[0.0] * 16, latents_std=[1.0] * 16)
        device, dtype = torch.device("cpu"), torch.float32

        def encode(self, x):
            return SimpleNamespace(latent_dist=SimpleNamespace(mode=lambda: conv(x[:, :, 0])[:, :, None]))

    latents = anima_base.encode(SimpleNamespace(vae=Vae()), Image.new("RGB", (32, 16)))
    assert latents.shape == (1, 16, 1, 2, 4) and not latents.requires_grad


def test_loop_gives_the_model_the_masked_input():
    from diffusers.modular_pipelines.modular_pipeline import BlockState

    latent, first = torch.ones(1, 1, 1, 1, 2), torch.zeros(1, 1, 1, 1, 2)
    mask = torch.tensor([1.0, 0.0]).view(1, 1, 1, 1, 2)
    ks = KSampler("euler", "simple", SHIFT, torch.Generator(), inpaint=Inpaint(latent, first, mask))
    ks.set_timesteps(num_inference_steps=4)
    ks._i = 2
    components = SimpleNamespace(scheduler=ks)
    bs = BlockState(latents=torch.full((1, 1, 1, 1, 2), 5.0), dtype=torch.float32, engine=2)
    _, bs = parity.LoopBeforeDenoiser()(components, bs, 2, torch.tensor(500.0))
    sigma = float(ks.sigmas[2])
    assert bs.latent_model_input.flatten().tolist() == pytest.approx([5.0, 1 - sigma])


# --- the inpaint composite ----------------------------------------------------------------------


@pytest.mark.parametrize("feather", [0, 12])
def test_composite_keeps_every_pixel_outside_the_mask(feather):
    g = torch.Generator().manual_seed(1)
    source = Image.frombytes("RGB", (64, 48), torch.randint(0, 256, (64 * 48 * 3,), generator=g,
                                                            dtype=torch.uint8).numpy().tobytes())
    result = Image.new("RGB", (64, 48), (255, 0, 255))
    mask = Image.new("L", (64, 48), 0)
    mask.paste(255, (16, 8, 48, 40))
    out = composite(result, source, mask, feather)
    for xy in [(0, 0), (15, 20), (48, 20), (63, 47), (30, 7), (30, 40)]:
        assert out.getpixel(xy) == source.getpixel(xy)
    if feather == 0:
        assert out.getpixel((16, 8)) == out.getpixel((47, 39)) == (255, 0, 255)
    assert out.getpixel((32, 24)) != source.getpixel((32, 24))


# --- LLLite ---------------------------------------------------------------------------------------

D = 8  # toy model width


def toy_transformer(blocks: int = 40):
    """The diffusers module names LLLite targets, around tiny Linears."""
    torch.manual_seed(0)
    t = torch.nn.Module()
    t.transformer_blocks = torch.nn.ModuleList()
    for _ in range(blocks):
        b = torch.nn.Module()
        b.attn1, b.attn2, b.ff = torch.nn.Module(), torch.nn.Module(), torch.nn.Module()
        b.attn1.to_q, b.attn1.to_k, b.attn1.to_v = (torch.nn.Linear(D, D) for _ in range(3))
        b.attn2.to_q = torch.nn.Linear(D, D)
        b.ff.net = torch.nn.ModuleList([torch.nn.Module()])
        b.ff.net[0].proj = torch.nn.Linear(D, 2 * D)
        t.transformer_blocks.append(b)
    t.device = torch.device("cpu")
    return SimpleNamespace(transformer=t)


META = {
    "lllite.version": "2",
    "lllite.cond_in_channels": "4",
    "lllite.inpaint_masked_input": "true",
    "lllite.cond_dim": "8",
    "lllite.cond_emb_dim": "4",
    "lllite.mlp_dim": "4",
    "lllite.cond_resblocks": "1",
}
BLOCK_MAP = [round(i * 39 / 27) for i in range(28)]


def write_lllite(tmp_path, blocks=28, targets=("self_attn_q_proj", "mlp_layer1")) -> Path:
    torch.manual_seed(1)
    a = lllite.arch(META)
    sd = {f"lllite_conditioning1.{k}": torch.randn_like(v) * 0.1
          for k, v in lllite._Conditioning1(a).state_dict().items()}
    for b in range(blocks):
        for t in targets:
            for k, v in lllite.Module(D, a.cond_emb_dim, a.mlp_dim).state_dict().items():
                sd[f"lllite_dit_blocks_{b}_{t}.{k}"] = torch.randn_like(v)
    path = tmp_path / "lllite.safetensors"
    save_file(sd, path, metadata=META)
    (tmp_path / "block_map.json").write_text(json.dumps(BLOCK_MAP))
    return path


def test_metadata_is_read():
    a = lllite.arch(META)
    assert (a.cond_in_channels, a.inpaint_masked_input, a.cond_dim, a.cond_emb_dim) == (4, True, 8, 4)
    assert (a.mlp_dim, a.cond_resblocks, a.use_aspp) == (4, 1, False)
    assert lllite.arch({}) == lllite.Arch()


def test_28_block_weights_land_on_the_block_map(tmp_path):
    path = write_lllite(tmp_path)
    header, meta = lora.read_header(path)
    _, targets = lllite.plan(list(header), meta, tmp_path / "block_map.json")
    assert targets["lllite_dit_blocks_27_self_attn_q_proj"] == f"blocks.{BLOCK_MAP[27]}.self_attn.q_proj"
    assert targets["lllite_dit_blocks_3_mlp_layer1"] == f"blocks.{BLOCK_MAP[3]}.mlp.layer1"
    _, same = lllite.plan(["lllite_dit_blocks_39_mlp_layer1.up.weight",
                           *(f"lllite_dit_blocks_{b}_mlp_layer1.up.weight" for b in range(39))], {}, Path("none"))
    assert same["lllite_dit_blocks_39_mlp_layer1"] == "blocks.39.mlp.layer1"


@pytest.mark.parametrize(
    "keys, meta, match",
    [
        (["lllite_modules.0.down.weight"], {}, "v1"),
        (["lllite_dit_blocks_0_mlp_layer1.up.weight"], {"lllite.version": "1"}, "version 1"),
        ([f"lllite_dit_blocks_{b}_mlp_layer1.up.weight" for b in range(30)], {}, "30 transformer blocks"),
        ([f"lllite_dit_blocks_{b}_mlp_layer1.up.weight" for b in range(1, 29)], {}, "28 transformer blocks"),
        (["lllite_dit_blocks_0_ffn.up.weight"], {}, "match no LLLite target"),
    ],
)
def test_bad_layouts_are_refused(keys, meta, match):
    with pytest.raises(lllite.LLLiteError, match=match):
        lllite.plan(keys, meta, Path("none"))


def test_mask_conversion():
    a = lllite.arch(META)
    rgb = torch.ones(1, 3, 16, 32)
    mask = torch.zeros(1, 1, 16, 32)
    mask[..., :16] = 0.7  # binarised at 0.5
    with pytest.raises(lllite.LLLiteError, match="needs a mask"):
        lllite.cond_image(rgb, None, a)
    x = lllite.cond_image(rgb, mask, a)
    assert x.shape == (1, 4, 16, 32)
    assert (x[:, :3, :, :16] == 0).all() and (x[:, :3, :, 16:] == 1).all()
    assert (x[:, 3, :, :16] == 1).all() and (x[:, 3, :, 16:] == -1).all()


def test_wrappers_are_identities_when_off_and_follow_the_sigma_window(tmp_path):
    pipe = toy_transformer()
    q = pipe.transformer.transformer_blocks[BLOCK_MAP[5]].attn1.to_q
    x = torch.randn(1, 4, D)  # a 32×32 conditioning image is 2×2 = 4 tokens
    with torch.no_grad():
        before = q(x)
        lllite.install(pipe, tmp_path / "block_map.json")
        assert type(q) is lllite.LLLiteLinear and torch.equal(q(x), before)
        # LoRA merges still find the wrapped Linears under their original names.
        keys = lora.key_map(pipe.transformer, torch.nn.Module())
        assert keys["diffusion_model.blocks.0.self_attn.q_proj"] is pipe.transformer.transformer_blocks[0].attn1.to_q

        control = lllite.Control(write_lllite(tmp_path), torch.rand(1, 3, 32, 32),
                                 torch.ones(1, 1, 32, 32), strength=1.0, start=0.0, end=0.5)
        lllite.apply(pipe, [control], SHIFT)
        sigmas = schedule("sgm_uniform", STEPS, SHIFT)[:-1].tolist()
        on = []
        for s in sigmas:
            lllite.at_sigma(pipe.studio_lllite, s)
            on.append(not torch.equal(q(x), before))
        assert on == [s >= lllite.percent_to_sigma(0.5, SHIFT) for s in sigmas]
        assert True in on and False in on
        # A block the 28-block weight does not cover gets no module.
        uncovered = pipe.transformer.transformer_blocks[2].attn1.to_q
        assert 2 not in BLOCK_MAP and uncovered.lllite == []
        lllite.clear(pipe)
        assert torch.equal(q(x), before)


def test_a_4_channel_weight_without_a_mask_raises(tmp_path):
    pipe = toy_transformer()
    lllite.install(pipe, tmp_path / "block_map.json")
    control = lllite.Control(write_lllite(tmp_path), torch.rand(1, 3, 32, 32))
    with pytest.raises(lllite.LLLiteError, match="needs a mask"):
        lllite.apply(pipe, [control], SHIFT)


# --- the pipelines, end to end with a fake model ---------------------------------------------


class FakePipe:
    """Stands in for the loaded Anima pipeline: paints a flat colour at the asked size."""

    def __init__(self):
        self.guider = SimpleNamespace(guidance_scale=None)
        self.studio_lora = SimpleNamespace(applied=())
        self.calls = []

    def __call__(self, prompt, **kw):
        self.calls.append(kw)
        return [Image.new("RGB", (kw["width"], kw["height"]), (9, 9, 9))]


@pytest.fixture
def editing(settings, monkeypatch, tmp_path):
    pipe, applied = FakePipe(), []
    monkeypatch.setattr(
        "studio.pipelines.anima_base.encode",
        lambda p, im: torch.zeros(1, 16, 1, im.height // 8, im.width // 8),
    )
    monkeypatch.setattr(lllite, "apply", lambda p, controls, shift: applied.append(controls))
    monkeypatch.setattr(lllite, "clear", lambda p: applied.append("clear"))
    weight = tmp_path / "inpaint.safetensors"
    weight.touch()
    blocker = FakePipeline("hold")
    pipelines = registry(I2IAnima(), InpaintAnima(lllite_path=weight), blocker)
    app = create_app(settings, pipelines, ModelRegistry({ANIMA: lambda: pipe}))
    with TestClient(app, base_url="http://127.0.0.1") as c:
        yield SimpleNamespace(client=c, pipe=pipe, applied=applied, blocker=blocker, settings=settings)


def run(e, pipeline, **request):
    job = e.client.post("/jobs", json={"pipeline": pipeline, "request": {"prompt": "x", **request}})
    assert job.status_code == 200, job.text
    return wait_for(e.client, job.json()["id"], "done", "failed")


def test_lineage_and_the_composite(editing):
    e = editing
    src = upload(e.client, encoded(Image.new("RGB", (256, 256), (200, 100, 50)))).json()["artifact"]
    m = Image.new("L", (256, 256), 0)
    m.paste(255, (64, 64, 128, 128))
    mask = upload(e.client, encoded(m), kind="mask", parent=str(src["id"])).json()["artifact"]

    assert run(e, "i2i.anima", source=src["id"], strength=0.5)["status"] == "done"
    assert run(e, "inpaint.anima", source=src["id"], mask=mask["id"], grow=0, feather=0)["status"] == "done"
    inpainted, redrawn = e.client.get("/artifacts").json()["items"][:2]
    assert json.loads(redrawn["parent_ids"]) == [src["id"]]
    assert json.loads(inpainted["parent_ids"]) == [src["id"], mask["id"]]
    assert json.loads(inpainted["request_json"])["mask"] == mask["id"]

    with Image.open(e.settings.data_dir / inpainted["path"]) as im:
        assert im.getpixel((10, 10)) == (200, 100, 50) and im.getpixel((200, 200)) == (200, 100, 50)
        assert im.getpixel((64, 64)) == im.getpixel((127, 127)) == (9, 9, 9)
    [controls, cleared] = e.applied
    assert cleared == "clear" and controls[0].mask.shape == (1, 1, 256, 256)
    # i2i starts from the source noised to the first sigma of the truncated schedule.
    assert "latents" in e.pipe.calls[0] and e.pipe.calls[0]["width"] == 256


@pytest.mark.parametrize("failure", [None, "reference", "sampling", "missing"])
def test_inpainting_uses_its_reference_and_clears_it_before_the_next_job(editing, monkeypatch, tmp_path, failure):
    from studio.engine import snapref

    e = editing
    source = upload(e.client, encoded(Image.new("RGB", (256, 256), (200, 100, 50)))).json()["artifact"]
    reference = upload(e.client, encoded(Image.new("RGB", (256, 256), "red"))).json()["artifact"]
    ink = Image.new("L", (256, 256))
    ink.paste(255, (64, 64, 128, 128))
    mask = upload(e.client, encoded(ink), kind="mask", parent=str(source["id"])).json()["artifact"]
    e.pipe.studio_snapref = SimpleNamespace(path=tmp_path / "snapref-v1a/snapref_v1a.safetensors")
    e.pipe.reference_active = False
    seen = []

    def apply(pipe, ref, size):
        assert not e.applied  # the target's LLLite must not contaminate reference capture
        assert ref.image.getpixel((0, 0)) == (255, 0, 0) and size == (256, 256)
        pipe.reference_active = True
        if failure == "reference":
            raise RuntimeError("reference interrupted")

    def clear(pipe):
        pipe.reference_active = False

    original = FakePipe.__call__

    def sample(pipe, prompt, **kw):
        seen.append((pipe.reference_active, pipe.guider._stop))
        if pipe.reference_active and failure == "sampling":
            raise RuntimeError("sampling interrupted")
        return original(pipe, prompt, **kw)

    monkeypatch.setattr(snapref, "available", lambda pipe: failure != "missing")
    monkeypatch.setattr(snapref, "apply", apply)
    monkeypatch.setattr(snapref, "clear", clear)
    monkeypatch.setattr(FakePipe, "__call__", sample)
    request = dict(source=source["id"], mask=mask["id"], grow=0, feather=0, cfg_end=0.8)
    invalid = e.client.post("/jobs", json={"pipeline": "inpaint.anima", "request": {
        "prompt": "x", **request, "snapref": {"images": [mask["id"]]}}})
    assert invalid.status_code == 422
    job = run(e, "inpaint.anima", **request, snapref={"images": [reference["id"]], "guidance": 2})
    assert job["status"] == ("failed" if failure else "done"), job
    assert not e.pipe.reference_active and e.pipe.guider._stop == 0.8
    if failure == "missing":
        assert "snapref-v1a" in job["error"] and not e.applied
    if failure is None:
        [art] = e.client.get(f"/jobs/{job['id']}/artifacts").json()
        assert json.loads(art["parent_ids"]) == [source["id"], mask["id"], reference["id"]]
        with Image.open(e.settings.data_dir / art["path"]) as im:
            assert im.getpixel((0, 0)) == (200, 100, 50) and im.getpixel((80, 80)) == (9, 9, 9)
        assert seen == [(True, 1.0)]
    if failure in (None, "sampling"):
        assert e.applied[-1] == "clear"
    assert run(e, "inpaint.anima", **request)["status"] == "done"
    assert seen[-1] == (False, 0.8)


def test_unknown_source_is_422_and_a_source_removed_while_queued_fails_the_job(editing):
    e = editing
    bad = e.client.post("/jobs", json={"pipeline": "i2i.anima", "request": {"prompt": "x", "source": 99}})
    assert bad.status_code == 422
    src = upload(e.client, encoded(Image.new("RGB", (256, 256)))).json()["artifact"]
    e.blocker.gate.clear()
    hold = e.client.post("/jobs", json={"pipeline": "hold", "request": {"prompt": "a"}}).json()
    wait_for(e.client, hold["id"], "running")
    queued = e.client.post("/jobs", json={"pipeline": "i2i.anima", "request": {"prompt": "x", "source": src["id"]}})
    assert queued.status_code == 200
    (e.settings.data_dir / src["path"]).unlink()
    e.blocker.gate.set()
    job = wait_for(e.client, queued.json()["id"], "done", "failed")
    assert job["status"] == "failed" and f"#{src['id']} not found" in job["error"]
