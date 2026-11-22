import hashlib
import json
import threading
import time
from pathlib import Path

import numpy as np
import pytest
import torch
from PIL import Image
from pydantic import ValidationError
from conftest import PATIENCE, deadline
from studio.pipelines import freefield
from studio.pipelines.base import ArtifactRef, Cancelled, RunContext
from studio.engine.catalogue import ENTRIES, FREEFIELD_SHARED, FREEFIELD_USES
from studio.settings import REPO_ROOT


def test_flux_encoder_reads_block_weights_on_demand_and_releases_on_failure(tmp_path, monkeypatch):
    from safetensors.torch import save_file
    from studio.engine import quant, wan

    monkeypatch.setattr(quant, "INT8_MATMUL", False)
    weight = torch.tensor([[3, -2], [1, 4]], dtype=torch.int8)
    scale = torch.tensor([[0.5], [0.25]])
    prefix = "layers.0.0."
    state = {prefix + "weight": weight, prefix + "weight_scale": scale,
             prefix + "comfy_quant": torch.tensor(list(b'{"format":"int8_tensorwise"}'), dtype=torch.uint8)}
    path = tmp_path / "encoder.safetensors"
    save_file(state, path)
    with torch.device("meta"):
        model = torch.nn.Module()
        model.layers = torch.nn.ModuleList([torch.nn.Sequential(torch.nn.Linear(2, 2, bias=False))])
    wan.fill(model, path, {key: key for key in state}, contiguous=False, stream_blocks="layers")
    block = model.layers[0]
    assert block[0].weight is None
    with pytest.raises(RuntimeError):
        block(torch.ones(1, 3))
    assert block[0].weight is None
    x = torch.tensor([[1., -2.]])
    assert torch.equal(block(x), x @ (weight * scale).T)
    assert block[0].weight is None


def test_catalogue_download_cancel_retry_and_publication(client, settings, monkeypatch):
    from dataclasses import replace
    from studio.engine import comic_dependencies as deps

    name = "freefield-birefnet"
    body = b"verified public checkpoint"
    entry = replace(ENTRIES[name], sha256=hashlib.sha256(body).hexdigest())
    monkeypatch.setitem(ENTRIES, name, entry)
    dest = settings.models_dir / entry.dir / entry.saved(entry.files[0])
    started, resume = threading.Event(), threading.Event()
    calls = []

    def fetch(repo, filename, *, revision, local_dir, **kwargs):
        assert (repo, revision) == (entry.repo, entry.revision)
        calls.append(filename)
        target = local_dir / filename
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(body)
        with kwargs["tqdm_class"](total=len(body), disable=True) as progress:
            progress.update(2)
            progress.update(3)
        started.set()
        assert resume.wait(PATIENCE)
        return target

    def wait_for(status):
        end = deadline()
        while time.monotonic() < end:
            transfer = client.get("/models/downloads").json()[name]
            if transfer["status"] == status:
                return transfer
            time.sleep(.02)
        pytest.fail(f"download did not reach {status}")

    monkeypatch.setattr(deps, "hf_hub_download", fetch)
    route = f"/models/{name}/download"
    assert client.post("/models/unlisted/download").status_code == 404
    assert client.post(route).json()["status"] == "downloading"
    try:
        assert started.wait(PATIENCE)
        partial = client.get("/models/downloads").json()[name]
        assert (partial["downloaded"], partial["total"]) == (5, len(body))
        assert client.post(route).is_success
        assert client.delete(route).json()["status"] == "cancelling"
    finally:
        resume.set()
    wait_for("cancelled")
    assert not dest.exists() and len(calls) == 1
    assert client.post(route).is_success
    assert wait_for("ready")["downloaded"] == len(body)
    assert dest.read_bytes() == body and len(calls) == 2

    from studio.engine import catalogue
    dest.write_bytes(b"invalid checkpoint")
    report = {r["name"]: r for r in catalogue.report(settings, {}, [])}
    assert not report[name]["files"][0]["present"]


@pytest.mark.parametrize("name", ["qwen2509-configs", "z-image-configs", "krea2-vae-config", "moss-configs"])
def test_each_bundle_member_must_match_before_load_readiness_and_repair(name, client, settings, monkeypatch):
    from dataclasses import replace
    from studio.engine import comic_dependencies as deps
    from studio.engine.llm import Expander

    monkeypatch.setattr(Expander, "status", lambda self: {"local": {"models": []}})
    installed = ENTRIES[name]
    lock = json.loads((REPO_ROOT / "docs/lab/freefield.manifest.lock.json").read_bytes())
    bodies = {f: json.dumps({"member": f}).encode() for f in installed.files}
    for f in bodies:
        assert "sha256:" + installed.expected_hash(f) == lock["identity"]["models"][installed.dir + "/" + f]
    entry = replace(installed, file_hashes={f: hashlib.sha256(body).hexdigest() for f, body in bodies.items()})
    monkeypatch.setitem(ENTRIES, name, entry)
    folder = settings.models_dir / entry.dir
    for f, body in bodies.items():
        (folder / f).parent.mkdir(parents=True, exist_ok=True)
        (folder / f).write_bytes(body)
    calls = []
    def fetch(repo, filename, *, local_dir, revision, **kwargs):
        assert (repo, revision) == (entry.repo, entry.revision)
        calls.append(filename)
        dest = local_dir / filename
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(response)
        return dest
    monkeypatch.setattr(deps, "hf_hub_download", fetch)
    def row():
        return next(r for r in client.get("/models").json() if r["name"] == name)
    for i, (filename, body) in enumerate(bodies.items()):
        target = folder / filename
        changed = body.replace(b"member", b"Member")
        target.write_bytes(changed)
        state = row()
        assert not state["present"] and not state["files"][i]["present"]
        for verify in (False, True):
            with pytest.raises(ValueError, match="Missing or invalid"):
                freefield.qwen2509.paths(settings.models_dir, [name], verify=verify)
        response = body.replace(b"member", b"MEMBER")
        with pytest.raises(ValueError, match="Invalid pinned file"):
            deps.ModelDownload(settings.models_dir, name)._download()
        assert target.read_bytes() == changed
        response = body
        deps.ModelDownload(settings.models_dir, name)._download()
        assert calls == [filename, filename]
        calls.clear()
        assert row()["present"]
        assert name in freefield.qwen2509.paths(settings.models_dir, [name], verify=True)
    target.write_bytes(b"")
    assert not row()["present"]
    with pytest.raises(ValueError, match="Missing or invalid"):
        freefield.qwen2509.paths(settings.models_dir, [name])


def test_standalone_moss_loader_and_comic_readiness_check_the_config_pins(settings, comic_moss_models):
    from studio.engine import comic_dependencies, moss

    entry = ENTRIES["moss-configs"]
    folder = settings.models_dir / entry.dir
    for name in entry.files:
        member = folder / name
        original = member.read_bytes()
        member.write_bytes(original.upper())
        state = next(row for row in comic_dependencies.dependencies(settings.models_dir) if row["name"] == "moss-configs")
        assert not state["ready"]
        with pytest.raises(ValueError, match="Invalid pinned MOSS configuration"):
            moss.load(folder, "base")
        member.write_bytes(original)


def test_pinned_code_download_preserves_previous_checkout_on_failure_and_repair(settings, monkeypatch):
    import io
    import zipfile
    from studio.engine import catalogue, comic_dependencies as deps

    name = "moge3-code"
    code = catalogue.CODE[name]
    dest = settings.data_dir / "vendor" / code.dir
    dest.mkdir(parents=True)
    (dest / catalogue.STAMP).write_bytes(b"wrong revision")
    (dest / "local.txt").write_bytes(b"local changes")
    expected = f"{code.repo.split('/')[-1]}-{code.commit}"
    roots = iter(["wrong", expected])

    def archive(url, timeout):
        assert url == f"https://codeload.github.com/{code.repo}/zip/{code.commit}"
        response = io.BytesIO()
        with zipfile.ZipFile(response, "w") as zf:
            zf.writestr(next(roots) + "/moge/model/v2.py", b"# pinned source")
        response.headers = {"Content-Length": str(response.tell())}
        response.seek(0)
        return response

    def row():
        return next(r for r in catalogue.report(settings, {}, []) if r["name"] == name)

    monkeypatch.setattr(deps.urllib.request, "urlopen", archive)
    download = deps.ModelDownload(settings.models_dir, name)
    assert row()["downloadable"] and not row()["present"]
    with pytest.raises(ValueError, match="Invalid pinned file"):
        download._download()
    assert (dest / "local.txt").read_bytes() == b"local changes"
    download._download()
    assert row()["present"] and (dest / "moge/model/v2.py").is_file()
    assert (next(dest.parent.glob(".moge3-previous-*")) / "local.txt").read_bytes() == b"local changes"
    download._download()  # The verified revision is reusable with the network offline.


def test_every_catalogue_image_model_maps_to_its_locked_bytes():
    inventory = json.loads((REPO_ROOT / "docs/lab/inventory.json").read_bytes())
    lock = json.loads((REPO_ROOT / "docs/lab/lock.json").read_bytes())
    apps = {a["id"]: a for a in inventory["freefield"]["apps"] if a["owner"] == "image"}
    pinned = {(app.removeprefix("freefield:"), m["file"]): m["lfs_sha256"]
              for m in lock["models"] for app in m["used_by"] if app.startswith("freefield:")}
    for app, row in apps.items():
        for model in row["models"]:
            stem = Path(model["file"]).stem.lower()
            name = FREEFIELD_SHARED.get(stem, f"freefield-{stem}")
            assert ENTRIES[name].sha256 == pinned[app, model["file"]]
    assert "freefield.styles" not in FREEFIELD_USES["freefield-krea2_darkbrush"]
    assert "freefield.styles" in FREEFIELD_USES["freefield-krea2_turbo_int8_convrot"]


def test_z_image_mixed_encoder_unpacks_nvfp4_and_loads_plain_weights(tmp_path):
    from safetensors.torch import save_file
    from torch import nn

    with torch.device("meta"):
        model = nn.ModuleDict({"packed": nn.Linear(64, 128, bias=False), "plain": nn.Linear(2, 1, bias=False)})
    path = tmp_path / "mixed.safetensors"
    save_file({
        "model.packed.comfy_quant": torch.tensor(list(b'{"format":"nvfp4"}'), dtype=torch.uint8),
        "model.packed.weight": torch.full((128, 32), 0x21, dtype=torch.uint8),
        "model.packed.weight_scale": torch.ones(128, 4).to(torch.float8_e4m3fn),
        "model.packed.weight_scale_2": torch.tensor(2.),
        "model.plain.weight": torch.tensor([[3., 4.]]),
    }, str(path))
    freefield.freefield_z.load_text(model, path)
    expected = torch.tensor([2., 1.], dtype=torch.bfloat16).repeat(128, 32)
    assert torch.equal(model["packed"].weight, expected)
    assert model["plain"].weight.tolist() == [[3., 4.]]


def test_face_detector_skips_a_collapsed_proposal_before_selecting_the_target():
    points = torch.zeros(2, 16)
    points[1, 2:4] = 64
    result = freefield.freefield_face.first_detection([(1, torch.tensor([2., 1.]), points)], 128)
    assert torch.allclose(result[:2], torch.tensor([[.25, .25], [.75, .75]]))


def test_smoke_color_and_invert_keep_size_rgb_and_source_id(tmp_path):
    ctx = RunContext(engine=None, progress=lambda _: None)
    req = freefield.SolidColorRequest(width=128, height=64, color=0x12A7EA)
    [solid] = freefield.SolidColor().run(req, ctx)
    assert solid.image.size == (128, 64) and solid.image.getcolors() == [(128 * 64, (18, 167, 234))]
    path = tmp_path / "source.png"
    solid.image.save(path)
    ref = ArtifactRef("image", path, 128, 64)
    req = freefield.ImageRequest.model_validate({"image": 7}, context={"artifacts": {7: ref}.get})
    [inverted] = freefield.Invert().run(req, ctx)
    assert inverted.image.size == solid.image.size and inverted.image.getpixel((0, 0)) == (237, 88, 21)
    assert inverted.parents == [7] and inverted.params == req.model_dump()
    ctx.cancel.set()
    with pytest.raises(Cancelled):
        freefield.Invert().run(req, ctx)


@pytest.mark.parametrize(("request_type", "model"), [
    (freefield.DepthRequest, "moge2-vitl"),
    (freefield.MatteRequest, "freefield-birefnet"),
])
def test_image_workflows_require_the_pinned_weights_even_with_a_valid_source(tmp_path, request_type, model):
    ref = ArtifactRef("image", tmp_path / "source.png", 128, 128)
    Image.new("RGB", (128, 128)).save(ref.path)
    context = {"artifacts": {1: ref}.get, "models_dir": tmp_path}
    with pytest.raises(ValidationError, match=model):
        request_type.model_validate({"image": 1}, context=context)
    with pytest.raises(ValidationError, match="identity"):
        request_type.model_validate({"image": 1, "model_sha256": "old"}, context=context)


def test_matte_decoder_packs_source_patches_column_first():
    from studio.engine.birefnet import Decoder

    decoder = torch.nn.Module()
    decoder.ipt_blk3 = torch.nn.Identity()
    rgb = torch.arange(72).reshape(1, 3, 4, 6)
    features = torch.ones(1, 1, 2, 3)
    patches = [rgb[:, :, y:y + 2, x:x + 3] for x in (0, 3) for y in (0, 2)]
    assert torch.equal(Decoder.inject(decoder, 3, rgb, features), torch.cat([features, *patches], dim=1))


def test_reference_edits_bind_all_pinned_acceptance_prompts_and_ordered_parents(tmp_path, monkeypatch):
    from dataclasses import replace

    path = tmp_path / "source.png"
    Image.new("RGB", (32, 16)).save(path)
    models = tmp_path / "models"
    context = {"artifacts": {i: ArtifactRef("image", path, 32, 16) for i in (1, 2, 3)}.get,
               "models_dir": models}
    stamp = tmp_path / "vendor/seedvr2/.commit"
    stamp.parent.mkdir(parents=True)
    stamp.write_text(freefield.freefield_upscale.CODE["seedvr2-code"].commit, encoding="utf-8")
    pipelines = freefield.reference_edits()
    adapters = {p.Request.workflow["reference_edit"]["adapter"] for p in pipelines
                if "adapter" in p.Request.workflow["reference_edit"]}
    adapters.update(("freefield-krea2_vintagetarot", "freefield-krea2_style_reference"))
    for key in (*freefield.flux3.FILES, *freefield.qwen2509.BASE, *freefield.freefield_z.FILES,
                *freefield.freefield_krea.FILES, *freefield.freefield_upscale.FILES, *adapters, "moss-sft-int8",
                "moss-vae", "moss-configs", freefield.freefield_text.MOSS_WRITER, freefield.freefield_face.NAME):
        entry = ENTRIES[key]
        if entry.file_hashes:
            hashes = {f: hashlib.sha256(b"request validation fixture").hexdigest() for f in entry.files}
            monkeypatch.setitem(ENTRIES, key, replace(entry, file_hashes=hashes))
        for file in entry.files:
            target = models / entry.dir / entry.saved(file)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b"request validation fixture")
    prompts = {}
    for pipeline in pipelines:
        app = pipeline.Request.workflow
        if "acceptance" not in app:
            continue  # Mixed-media stages have their parent video's acceptance case.
        values = dict(app["acceptance"]["inputs"], seed=1)
        for i, field in enumerate(app["reference_edit"]["references"], 1):
            values[field] = i
        req = pipeline.Request.model_validate(values, context=context)
        if app["id"] == "inpaint":
            refs = {values["image"]: context["artifacts"](values["image"]), values["mask"]: ArtifactRef("mask", path, 32, 16)}
            painted = pipeline.Request.model_validate(values, context={**context, "artifacts": refs.get})
            assert [ref.kind for ref in painted._sources] == ["image", "mask"]
        prompts[app["id"]] = req.prompts()
        assert pipeline.Request.model_validate(req.model_dump(), context=context).prompts() == req.prompts()
        if app["id"] in ("styles", "create-image"):
            old = pipeline.Request.model_fields["model_sha256"].get_default()
            assert req.model_sha256.keys() < old.keys()
            restored = pipeline.Request.model_validate({**values, "model_sha256": old}, context=context)
            assert restored.model_sha256 == req.model_sha256
            with pytest.raises(ValidationError, match="Saved model identity"):
                pipeline.Request.model_validate({**values, "model_sha256": {}}, context=context)
        if app["id"] == "photodump":
            assert len(set(req.prompts())) == 4 and req.output_size() == [832, 1248]
        if app["id"] == "moodboard":
            assert [req.style1, req.style2, req.style3] == [1, 2, 3] and req.output_size() == (1248, 832)
    assert prompts.pop("inpaint") == ["a red scarf. Keep the rest of the image exactly the same."]
    assert prompts.pop("face-swap") == [
        "Give this person exactly the face of the person in image 1: the same eyes, nose, mouth, brows "
        "and face shape as image 1. Keep this photo's own hairline and hair; match its head angle, "
        "expression, lighting and skin tone."
    ]
    assert prompts.pop("z-image") == prompts.pop("create-image") == prompts.pop("moss-image") == ["a red bicycle against a white wall"]
    assert prompts.pop("styles") == ["a fox reading under a tree at dusk"]
    assert prompts.pop("upscale") == []
    assert prompts.pop("style-reference") == ["a lighthouse on a cliff during a storm, waves crashing"]
    close = "将镜头转为特写镜头 Turn the camera to a close-up."
    assert prompts.pop("shots") == prompts.pop("zooms") == [close]
    assert prompts.pop("angles") == ["将镜头向左旋转45度 Rotate the camera 45 degrees to the left."]
    assert prompts.pop("whats-next") == ["Next Scene: the camera pulls back to reveal the wider surroundings"]
    assert prompts.pop("relight") == [
        "重新照明,relight the image using golden hour sunlight through a low window, warm color temperature, long soft shadows."
    ]
    assert prompts.pop("expand-image") == [
        "The outer part of this photo is blurred: redraw it sharp, continuing the scene, its objects, light "
        "and perspective naturally out to all four edges, as if the camera had pulled back. The sharp center "
        "stays exactly the same; one continuous photo, no frame, no border, no text."
    ]
    # Generated independently with the pinned Freefield lab's resolve_values and apply.
    digest = hashlib.sha256(json.dumps(prompts, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    assert digest == "5671efc7c9a0263964f40ee2796cd94b1f4da018f8afc30197c5470ac1d2002d"


def test_flux_mask_geometry_and_directional_feather():
    image = Image.new("RGB", (1024, 1024), (130, 60, 20))
    brush = Image.new("RGB", image.size, (0, 255, 255))
    brush.putpixel((110, 200), (255, 0, 0))
    canvas, mask = freefield.flux3.masked_canvas([image, brush], {"grow": 8})
    assert canvas.size == image.size
    assert mask.sum() == 145 and mask[200, 118] == 1 and mask[201, 118] == 0
    brush = Image.new("RGB", (2048, 2048))
    brush.putpixel((3, 3), (255, 0, 0))
    _, mask = freefield.flux3.masked_canvas([image, brush], {"grow": 0})
    assert mask.sum() == mask[1, 1] == .25
    canvas, mask = freefield.flux3.masked_canvas(
        [image], {"padding": {"wide": [320, 0, 320, 0]}, "blur": [31, 10], "feather": 24}, "wide"
    )
    assert canvas.size == (1664, 1024) and canvas.getpixel((320, 0)) == image.getpixel((0, 0))
    assert mask[0, 319] == 1 and mask[0, 332] == .25 and mask[0, 344] == 0


def test_qwen_fp8_projection_uses_the_checkpoint_scale(tmp_path):
    from safetensors.torch import save_file
    from torch import nn

    path = tmp_path / "projection.safetensors"
    save_file({"model.diffusion_model.0.weight": torch.eye(4).to(torch.float8_e4m3fn),
               "model.diffusion_model.0.scale_weight": torch.tensor(3.)}, str(path))
    with torch.device("meta"):
        model = nn.Sequential(nn.Linear(4, 4, bias=False))
    freefield.qwen2509.load_fp8(model, path)
    x = torch.arange(4, dtype=torch.bfloat16)[None]
    assert model[0].weight.dtype == torch.float8_e4m3fn and torch.equal(model(x), 3 * x)


def test_krea_resolution_and_reference_coordinates_preserve_an_odd_latent_edge():
    from studio.engine import freefield_krea as krea

    assert krea.size("2:3 (Portrait Photo)", 1.) == (840, 1256)
    z = torch.arange(16 * 3 * 5).reshape(1, 16, 3, 5)
    tokens, coords, h, w = krea.packed(z, 1)
    assert [h, w] == [2, 3] and coords.tolist()[-1] == [1, 1, 2]
    restored = tokens.view(1, h, w, 16, 2, 2).permute(0, 3, 1, 4, 2, 5).reshape(1, 16, 4, 6)
    assert torch.equal(restored[:, :, :3, :5], z)


def test_native_still_stages_keep_the_video_graphs_fixed_seeds_and_selected_prompts():
    stages = {p.name: p.Request for p in freefield.reference_edits() if p.name.endswith("-still")}
    assert len(stages) == 9
    white = stages["freefield.bullet-time-white-still"]
    assert white.model_construct(image=1).seed == 563228241303057
    assert white.model_construct(image=1).steps == 16
    assert "seamless pure white studio background" in white.model_construct(image=1).prompts()[0]
    mixed = stages["freefield.mixed-media-still"]
    req = mixed.model_construct(clip=3, details="a woman on a platform")
    assert req.prompts()[0].endswith(". a woman on a platform")
    assert "Redraw this exact photo" in req.prompts()[0]


def test_depth_maps_preserve_near_far_order_and_normal_conventions():
    grid = {"depth": torch.tensor([[float("inf"), 10, 2, 1.0]]),
            "normal": torch.tensor([[[0.0, 1.0, -1.0]]])}
    grey = np.asarray(freefield.render_map(grid, "depth"))[0, :, 0]
    assert list(grey[:2]) == [0, 0] and 0 < grey[2] < grey[3] == 255
    assert freefield.render_map(grid, "normal_opengl").getpixel((0, 0)) == (127, 0, 255)
    assert freefield.render_map(grid, "normal_directx").getpixel((0, 0)) == (127, 255, 255)
    colored = freefield.render_map(grid, "depth_colored")
    assert colored.size == (4, 1) and colored.getpixel((0, 0)) == (34, 23, 27)
    assert colored.getpixel((3, 0)) != colored.getpixel((0, 0))
    with pytest.raises(ValueError, match="valid depth"):
        freefield.render_map({"depth": torch.zeros(1, 1)}, "depth")
