import importlib.util
import json
import struct
from pathlib import Path
from types import SimpleNamespace

import pytest
import torch
from conftest import FakePipeline, wait_for
from fastapi.testclient import TestClient
from PIL import Image
from pydantic import BaseModel, ValidationError
from safetensors.torch import save_file
from studio.api.app import create_app
from studio.engine import lora
from studio.engine.registry import ModelRegistry
from studio.pipelines.base import Output, registry
from studio.pipelines.t2i_anima import LoraRef, T2IAnimaRequest
from studio.settings import REPO_ROOT, Settings

spec = importlib.util.spec_from_file_location(
    "convert_anima29b", REPO_ROOT / "tools" / "convert_anima29b.py"
)
convert = importlib.util.module_from_spec(spec)
spec.loader.exec_module(convert)

BLOCK_MODULES = [
    "self_attn_q_proj",
    "self_attn_k_proj",
    "self_attn_v_proj",
    "self_attn_output_proj",
    "cross_attn_q_proj",
    "cross_attn_k_proj",
    "cross_attn_v_proj",
    "cross_attn_output_proj",
    "mlp_layer1",
    "mlp_layer2",
]
TE_MODULES = ["self_attn_q_proj", "mlp_down_proj"]
DIM, RANK = 8, 2


def kohya(blocks: int, te_layers: int = 2, extra: dict | None = None) -> dict:
    """A synthetic kohya Anima LoRA: every block module and some text-encoder modules."""
    sd = {}
    names = [f"lora_unet_blocks_{b}_{m}" for b in range(blocks) for m in BLOCK_MODULES]
    names += [f"lora_te_layers_{i}_{m}" for i in range(te_layers) for m in TE_MODULES]
    g = torch.Generator().manual_seed(0)
    for n in names:
        sd[f"{n}.lora_down.weight"] = torch.randn(RANK, DIM, generator=g)
        sd[f"{n}.lora_up.weight"] = torch.randn(DIM, RANK, generator=g)
        sd[f"{n}.alpha"] = torch.tensor(1.0)
    return {**sd, **(extra or {})}


def write(path: Path, sd: dict, meta: dict | None = None) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    save_file(sd, str(path), metadata=meta)
    return path


def header(sd: dict, meta: dict | None = None) -> tuple[dict, dict]:
    return {k: {"shape": list(v.shape)} for k, v in sd.items()}, meta or {}


# --- classification ------------------------------------------------------------------------


def test_classification_on_synthetic_headers():
    tags = json.dumps({"10": {"yuni": 5, "smile": 2}, "5": {"smile": 4}})
    base = lora.classify("a", *header(kohya(28), {"ss_tag_frequency": tags, "ss_network_alpha": "16"}))
    assert (base.family, base.blocks, base.rank, base.alpha, base.has_te, base.selectable) == (
        "anima", 28, RANK, 16.0, True, True
    )
    assert base.top_tags == ["smile", "yuni"]
    assert lora.classify("b", *header(kohya(40))).blocks == 40

    wan = {f"diffusion_model.blocks.{i}.self_attn.q.lora_A.weight": torch.zeros(1) for i in range(40)}
    wan |= {"diffusion_model.blocks.0.ffn.0.lora_B.weight": torch.zeros(1)}
    assert lora.classify("w", *header(wan)).family == "wan"

    loha = kohya(28, extra={"lora_unet_blocks_0_mlp_layer1.hada_w1_a": torch.zeros(1)})
    f = lora.classify("h", *header(loha))
    assert f.family == "anima" and "LoHa" in f.reason

    sdxl = {"lora_unet_input_blocks_4_1_proj_in.lora_down.weight": torch.zeros(1)}
    assert lora.classify("s", *header(sdxl)).family == "other"

    # 28 blocks numbered 1..28: the right count, but block 28 would index past the block map.
    shifted = {k.replace("blocks_0_", "blocks_28_"): v for k, v in kohya(28, te_layers=0).items()}
    f = lora.classify("n", *header(shifted))
    assert f.blocks == 28 and not f.selectable and "1–28" in f.reason


@pytest.mark.parametrize("raw", ["[]", '{"1": ["a"]}', '{"1": {"a": "3"}}', "not json"])
def test_malformed_tag_metadata_means_no_tags(raw):
    f = lora.classify("a", *header(kohya(28), {"ss_tag_frequency": raw}))
    assert f.selectable and f.top_tags == []


# --- key map, remap, block map ---------------------------------------------------------------


class Block(torch.nn.Module):
    def __init__(self):
        super().__init__()
        lin = lambda: torch.nn.Linear(DIM, DIM, bias=False)  # noqa: E731
        self.attn1 = torch.nn.Module()
        self.attn2 = torch.nn.Module()
        for a in (self.attn1, self.attn2):
            a.to_q, a.to_k, a.to_v = lin(), lin(), lin()
            a.to_out = torch.nn.ModuleList([lin()])
        self.ff = torch.nn.Module()
        self.ff.net = torch.nn.ModuleList([torch.nn.Module(), torch.nn.Identity(), lin()])
        self.ff.net[0].proj = lin()


def toy_pipe(tmp_path: Path, blocks: int = 40, block_map: list[int] | None = None):
    torch.manual_seed(1)
    transformer = torch.nn.Module()
    transformer.transformer_blocks = torch.nn.ModuleList(Block() for _ in range(blocks))
    te = torch.nn.Module()
    te.layers = torch.nn.ModuleList()
    for _ in range(2):
        layer = torch.nn.Module()
        layer.self_attn, layer.mlp = torch.nn.Module(), torch.nn.Module()
        layer.self_attn.q_proj = torch.nn.Linear(DIM, DIM, bias=False)
        layer.mlp.down_proj = torch.nn.Linear(DIM, DIM, bias=False)
        te.layers.append(layer)
    for p in [*transformer.parameters(), *te.parameters()]:
        p.requires_grad_(False)
        p.data = p.data.to(torch.bfloat16)
    pipe = SimpleNamespace(transformer=transformer, text_encoder=te)
    bm = tmp_path / "block_map.json"
    if block_map is not None:
        bm.write_text(json.dumps(block_map))
    lora.attach(pipe, bm)
    return pipe


BASE_ON_29B = [i for i in range(40) if i not in convert.INSERTED]


def weights(pipe) -> dict[str, torch.Tensor]:
    return {
        n: p.detach().clone()
        for m in (pipe.transformer, pipe.text_encoder)
        for n, p in m.named_parameters()
    }


def patch(path: Path, sm=1.0, st=1.0) -> lora.Patch:
    return lora.Patch(path, path.name, sm, st)


def test_every_kohya_key_maps_and_28_blocks_land_on_the_block_map(tmp_path):
    pipe = toy_pipe(tmp_path, block_map=BASE_ON_29B)
    keys = lora.key_map(pipe.transformer, pipe.text_encoder)
    for module in {k.rsplit(".", 2)[0] for k in kohya(40)}:
        assert module in keys, module
    assert lora.remap("lora_unet_blocks_2_mlp_layer1", BASE_ON_29B) == "lora_unet_blocks_3_mlp_layer1"
    assert lora.remap("lora_te_layers_2_mlp_down_proj", BASE_ON_29B) == "lora_te_layers_2_mlp_down_proj"

    before = weights(pipe)
    lora.apply(pipe, [patch(write(tmp_path / "base.safetensors", kohya(28)))])
    after = weights(pipe)
    changed = {int(n.split(".")[1]) for n in after if n.startswith("transformer_blocks.") and not torch.equal(after[n], before[n])}
    assert changed == set(BASE_ON_29B)  # inserted blocks get no delta


def test_the_turbo_loras_adapter_keys_patch_the_text_conditioner(tmp_path):
    pipe = toy_pipe(tmp_path, block_map=BASE_ON_29B)
    pipe.text_conditioner = torch.nn.Module()
    pipe.text_conditioner.blocks = torch.nn.ModuleList([torch.nn.Module()])
    pipe.text_conditioner.blocks[0].mlp = torch.nn.Sequential(torch.nn.Linear(DIM, DIM, bias=False))
    w = pipe.text_conditioner.blocks[0].mlp[0].weight
    w.requires_grad_(False)
    before = w.detach().clone()
    # The official Turbo LoRA's spelling: dotted `diffusion_model.` keys, peft's lora_A/lora_B.
    g = torch.Generator().manual_seed(2)
    adapter = {"diffusion_model.llm_adapter.blocks.0.mlp.0.lora_A.weight": torch.randn(RANK, DIM, generator=g),
               "diffusion_model.llm_adapter.blocks.0.mlp.0.lora_B.weight": torch.randn(DIM, RANK, generator=g)}
    lora.apply(pipe, [patch(write(tmp_path / "turbo.safetensors", kohya(28, extra=adapter)))])
    assert not torch.equal(w, before)


def test_unknown_key_refuses_the_whole_lora(tmp_path):
    pipe = toy_pipe(tmp_path)
    bad = kohya(40, extra={"lora_unet_blocks_0_nonsense.lora_down.weight": torch.zeros(RANK, DIM),
                           "lora_unet_blocks_0_nonsense.lora_up.weight": torch.zeros(DIM, RANK)})
    before = weights(pipe)
    with pytest.raises(lora.LoraError, match="lora_unet_blocks_0_nonsense"):
        lora.apply(pipe, [patch(write(tmp_path / "bad.safetensors", bad))])
    assert all(torch.equal(before[n], w) for n, w in weights(pipe).items())


def test_missing_block_map_refuses_base_loras_only(tmp_path):
    pipe = toy_pipe(tmp_path)  # no block_map.json
    with pytest.raises(lora.LoraError, match="convert_anima29b"):
        lora.apply(pipe, [patch(write(tmp_path / "base.safetensors", kohya(28)))])
    lora.apply(pipe, [patch(write(tmp_path / "native.safetensors", kohya(40)))])


def test_block_hashing_finds_the_inserted_positions():
    g = torch.Generator().manual_seed(0)
    base = {f"transformer_blocks.{b}.w": torch.randn(4, generator=g) for b in range(28)}
    new, j = {}, 0
    for i in range(40):
        if i in convert.INSERTED:
            new[f"transformer_blocks.{i}.w"] = torch.randn(4, generator=g)
        else:
            new[f"transformer_blocks.{i}.w"] = base[f"transformer_blocks.{j}.w"]
            j += 1
    hb = convert.block_hashes(base.keys(), base.__getitem__)
    hn = convert.block_hashes(new.keys(), new.__getitem__)
    assert convert.match_blocks(hb, hn) == BASE_ON_29B
    new["transformer_blocks.0.w"] = torch.randn(4, generator=g)
    with pytest.raises(SystemExit, match="not the verified"):
        convert.match_blocks(hb, convert.block_hashes(new.keys(), new.__getitem__))


# --- merge -----------------------------------------------------------------------------------


def one(module: str, w: float, up: float = 0.01) -> dict:
    return {
        f"{module}.lora_down.weight": torch.full((RANK, DIM), w),
        f"{module}.lora_up.weight": torch.full((DIM, RANK), up),
        f"{module}.alpha": torch.tensor(float(RANK)),
    }


def write40(path: Path, sd: dict) -> Path:
    """Pad to 40 blocks (a partial file is refused) with zero deltas on mlp_layer2."""
    for b in range(40):
        sd = one(f"lora_unet_blocks_{b}_mlp_layer2", 0.0, up=0.0) | sd
    return write(path, sd)


def test_merge_switch_and_empty_set_are_bitwise(tmp_path):
    x = "lora_unet_blocks_0_self_attn_q_proj"
    y = "lora_unet_blocks_1_self_attn_q_proj"
    a = write40(tmp_path / "a.safetensors", one(x, 1.0) | one(y, 1.0))
    b = write40(tmp_path / "b.safetensors", one(y, -2.0))
    pipe = toy_pipe(tmp_path)
    w0 = weights(pipe)
    lora.apply(pipe, [patch(a, sm=0.5)])
    q = "transformer_blocks.0.attn1.to_q.weight"
    expect = (w0[q].float() + 0.5 * torch.full((DIM, DIM), 0.01 * RANK)).to(torch.bfloat16)
    assert torch.equal(weights(pipe)[q], expect)

    lora.apply(pipe, [patch(b)])
    fresh = toy_pipe(tmp_path / "fresh")
    lora.apply(fresh, [patch(b)])
    assert all(torch.equal(w, weights(fresh)[n]) for n, w in weights(pipe).items())

    lora.apply(pipe, [])
    assert all(torch.equal(w0[n], w) for n, w in weights(pipe).items())


def test_failed_switch_rolls_everything_back(tmp_path):
    x = "lora_unet_blocks_0_self_attn_q_proj"
    y = "lora_unet_blocks_1_self_attn_q_proj"
    z = "lora_unet_blocks_2_self_attn_q_proj"
    a = write40(tmp_path / "a.safetensors", one(x, 1.0) | one(y, 1.0))
    # z's up has the wrong shape: the merge fails when it reaches z, after y is written.
    bad_z = {f"{z}.lora_down.weight": torch.ones(RANK, DIM), f"{z}.lora_up.weight": torch.ones(DIM + 1, RANK)}
    b = write40(tmp_path / "b.safetensors", one(y, 3.0) | bad_z)
    pipe = toy_pipe(tmp_path)
    w0 = weights(pipe)
    lora.apply(pipe, [patch(a)])
    with pytest.raises(RuntimeError):
        lora.apply(pipe, [patch(b)])
    assert all(torch.equal(w0[n], w) for n, w in weights(pipe).items())
    lora.apply(pipe, [patch(a)])  # merged in full, not "unchanged, skipped"
    assert not torch.equal(weights(pipe)["transformer_blocks.0.attn1.to_q.weight"], w0["transformer_blocks.0.attn1.to_q.weight"])


def test_te_and_model_strengths_are_separate(tmp_path):
    te, unet = "lora_te_layers_0_self_attn_q_proj", "lora_unet_blocks_0_self_attn_q_proj"
    f = write40(tmp_path / "f.safetensors", one(te, 1.0) | one(unet, 1.0))
    pipe = toy_pipe(tmp_path)
    w0 = weights(pipe)
    lora.apply(pipe, [patch(f, sm=0.0, st=1.0)])
    w = weights(pipe)
    assert torch.equal(w["transformer_blocks.0.attn1.to_q.weight"], w0["transformer_blocks.0.attn1.to_q.weight"])
    assert not torch.equal(w["layers.0.self_attn.q_proj.weight"], w0["layers.0.self_attn.q_proj.weight"])


# --- request validation, API -----------------------------------------------------------------


def test_name_guard_and_missing_context(tmp_path):
    d = tmp_path / "loras"
    write(d / "sub" / "ok.safetensors", kohya(40))
    ctx = {"loras_dir": d}
    assert LoraRef.model_validate({"name": "sub/ok.safetensors"}, context=ctx)._path.is_file()
    for bad in ["../x.safetensors", str(d / "sub" / "ok.safetensors"), "sub\\ok.safetensors", "nope.safetensors"]:
        with pytest.raises(ValidationError):
            LoraRef.model_validate({"name": bad}, context=ctx)
    with pytest.raises(ValidationError, match="loras_dir"):
        LoraRef.model_validate({"name": "sub/ok.safetensors"})


class LoraReq(BaseModel):
    prompt: str
    loras: list[LoraRef] = []


class LoraFake(FakePipeline):
    Request = LoraReq

    def run(self, req, ctx):
        assert all(r._path.is_file() for r in req.loras)  # validated again in the worker
        return [Output(image=Image.new("RGB", (8, 8)), seed=None, params=req.model_dump())]


def test_settings_injection_reaches_both_validations(tmp_path, monkeypatch):
    injected = Settings(data_dir=tmp_path / "injected")
    write(injected.loras_dir / "mine.safetensors", kohya(40))
    default = tmp_path / "default"
    write(Settings(data_dir=default).loras_dir / "theirs.safetensors", kohya(40))
    monkeypatch.setenv("STUDIO_DATA_DIR", str(default))
    app = create_app(injected, registry(LoraFake()), ModelRegistry({}))
    with TestClient(app, base_url="http://127.0.0.1") as c:
        post = lambda n: c.post("/jobs", json={"pipeline": "fake", "request": {"prompt": "x", "loras": [{"name": n}]}})  # noqa: E731
        job = post("mine.safetensors").json()
        assert wait_for(c, job["id"], "done", "failed")["status"] == "done"
        assert post("theirs.safetensors").status_code == 422
        assert post("../injected/models/loras/mine.safetensors").status_code == 422


def test_t2i_request_refuses_unselectable_loras(tmp_path):
    d = tmp_path / "loras"
    write(d / "wan.safetensors", {"diffusion_model.blocks.0.self_attn.q.lora_A.weight": torch.zeros(1)})
    with pytest.raises(ValidationError, match="Wan"):
        T2IAnimaRequest.model_validate({"prompt": "x", "loras": [{"name": "wan.safetensors"}]}, context={"loras_dir": d})


def test_loras_endpoint_meta_and_preview_fallback(settings):
    d = settings.loras_dir
    write(d / "a.safetensors", kohya(28), {"ss_tag_frequency": json.dumps({"1": {"yuni": 3}})})
    write(d / "wan.safetensors", {"diffusion_model.blocks.0.self_attn.q.lora_A.weight": torch.zeros(1)})
    bad = json.dumps({"lora_unet_blocks_0_mlp_layer1.lora_down.weight": 1}).encode()  # entry is not a tensor
    (d / "broken.safetensors").write_bytes(struct.pack("<Q", len(bad)) + bad)
    app = create_app(settings, registry(LoraFake()), ModelRegistry({}))
    with TestClient(app, base_url="http://127.0.0.1") as c:
        r = c.get("/loras")
        assert r.status_code == 200  # one bad file does not hide the others
        listed = {f["name"]: f for f in r.json()}
        assert "unreadable" in listed["broken.safetensors"]["reason"]
        assert listed["a.safetensors"]["selectable"] and listed["a.safetensors"]["top_tags"] == ["yuni"]
        assert listed["wan.safetensors"]["selectable"] and listed["wan.safetensors"]["family"] == "wan"
        assert listed["wan.safetensors"]["expert"] is None and listed["wan.safetensors"]["pair"] is None
        assert listed["a.safetensors"]["preview_id"] is None

        ids = []
        for loras in ([{"name": "a.safetensors"}], [], [{"name": "a.safetensors", "strength_te": 0.5}], []):
            job = c.post("/jobs", json={"pipeline": "fake", "request": {"prompt": "x", "loras": loras}}).json()
            wait_for(c, job["id"], "done")
            ids.append(c.get("/artifacts?limit=1").json()["items"][0]["id"])
        assert {f["name"]: f for f in c.get("/loras").json()}["a.safetensors"]["preview_id"] == ids[2]

        r = c.patch("/loras/a.safetensors", json={"favourite": True, "trigger_words": ["yuni"], "preview_artifact_id": ids[0]})
        assert r.status_code == 200
        a = {f["name"]: f for f in c.get("/loras").json()}["a.safetensors"]
        assert (a["favourite"], a["trigger_words"], a["preview_id"]) == (True, ["yuni"], ids[0])
        c.patch("/loras/a.safetensors", json={"preview_artifact_id": None})
        a = {f["name"]: f for f in c.get("/loras").json()}["a.safetensors"]
        assert (a["favourite"], a["preview_id"]) == (True, ids[2])

        assert c.patch("/loras/../x.safetensors", json={"favourite": True}).status_code in (404, 422)
        assert c.patch("/loras/..%2Fx.safetensors", json={"favourite": True}).status_code == 422
        assert c.patch("/loras/missing.safetensors", json={"favourite": True}).status_code == 422
        assert c.patch("/loras/a.safetensors", json={"preview_artifact_id": 999}).status_code == 404
