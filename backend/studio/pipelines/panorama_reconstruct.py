"""Reconstruct one managed photograph into an immutable metric World surface."""

import io
from contextlib import ExitStack
from pathlib import Path

import numpy as np
import torch
from PIL import Image
from pydantic import Field, PrivateAttr, ValidationInfo, model_validator

from studio.engine import moge3
from studio.panorama import Model
from studio.panorama_media import VideoReader
from studio.panorama_world import store_asset
from studio.pipelines.anima_base import artifact
from studio.pipelines.base import ArtifactRef, Output


class ReconstructRequest(Model):
    source: int = Field(gt=0)
    scene_id: str = Field(min_length=1, max_length=64)
    resolution_level: int = Field(9, ge=0, le=9)
    fov_x: float = Field(0, ge=0, lt=179)
    refine_steps: int = Field(3, ge=0, le=10)
    force_projection: bool = True
    apply_mask: bool = True
    _source: ArtifactRef = PrivateAttr()
    _root: Path = PrivateAttr()

    @model_validator(mode="after")
    def inputs(self, info: ValidationInfo):
        self._source = artifact(info, self.source, ("image", "video"), "source")
        if self._source.width * self._source.height > 4_194_304:
            raise ValueError("MoGe World inputs are limited to 4 megapixels")
        models = Path(info.context["models_dir"])
        moge3.check(models)
        self._root = models.parent
        return self


class PanoramaReconstruct:
    name = "panorama.reconstruct"
    Request = ReconstructRequest

    @torch.inference_mode()
    def run(self, req, ctx):
        ctx.check_cancel()
        model = ctx.engine.get(moge3.NAME)
        with ExitStack() as stack:
            if req._source.kind == "image":
                with Image.open(req._source.path) as image:
                    rgb = np.array(image.convert("RGB"))
                asset, hfov, valid = self.surface(model, rgb, req, ctx)
                sequence = {}
            else:
                from studio.storage import probe
                reader = VideoReader(req._source.path, stack)
                duration = probe(req._source.path)["duration"]
                item, names, times = reader.following, [], []
                while item is not None:
                    ctx.check_cancel()
                    timestamp, image = item
                    grid, angle, count = self.surface(model, np.asarray(image), req, ctx)
                    if not names:
                        rgb, hfov, valid = np.asarray(image), angle, count
                    names.append(grid)
                    times.append(timestamp)
                    if len(names) > 10_001:
                        raise ValueError("Depth sequence exceeds 10001 frames")
                    ctx.progress(min(.99, timestamp / duration))
                    item = reader.read()
                asset = names[0]
                sequence = {"depth_frames": names[1:], "depth_times": times, "depth_fps": reader.rate}
        return [Output(image=Image.fromarray(rgb), parents=[req.source], seed=None,
                       params={**req.model_dump(), "geometry": asset, "hfov": hfov, "valid_pixels": valid, **sequence})]

    @staticmethod
    def surface(model, rgb, req, ctx):
        ctx.check_cancel()
        source = (
            torch.from_numpy(rgb).permute(2, 0, 1).to("cuda", dtype=torch.float32) / 255
        )
        with torch.autocast("cuda", dtype=torch.float16):
            geometry = model.infer(
                source,
                resolution_level=req.resolution_level,
                fov_x=req.fov_x or None,
                refine_steps=req.refine_steps,
                apply_mask=req.apply_mask,
                force_projection=req.force_projection,
            )
        ctx.check_cancel()
        points = geometry["points"].float().cpu().numpy()
        valid = np.isfinite(points).all(-1) & (points[..., 2] > 0)
        if req.apply_mask:
            valid &= geometry["mask"].cpu().numpy()
        k = geometry["intrinsics"].float().cpu().numpy()
        hfov = float(np.degrees(2 * np.arctan(0.5 / k[0, 0])))
        buffer = io.BytesIO()
        np.savez(buffer, points=points, intrinsics=k, mask=valid, image=rgb)
        asset = store_asset(req._root, ".npz", buffer.getvalue())
        return asset, hfov, int(valid.sum())
