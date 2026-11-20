import json
from pathlib import Path

import numpy as np
import pytest
import torch
from PIL import Image
from pydantic import ValidationError
from studio.pipelines import freefield
from studio.pipelines.base import ArtifactRef, Cancelled, RunContext
from studio.engine.catalogue import ENTRIES, FREEFIELD_SHARED, FREEFIELD_USES
from studio.settings import REPO_ROOT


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


def test_depth_requires_the_pinned_weights_even_with_a_valid_source(tmp_path):
    ref = ArtifactRef("image", tmp_path / "source.png", 128, 128)
    Image.new("RGB", (128, 128)).save(ref.path)
    context = {"artifacts": {1: ref}.get, "models_dir": tmp_path}
    with pytest.raises(ValidationError, match="moge2-vitl"):
        freefield.DepthRequest.model_validate({"image": 1}, context=context)
    with pytest.raises(ValidationError, match="identity"):
        freefield.DepthRequest.model_validate({"image": 1, "model_sha256": "old"}, context=context)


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
