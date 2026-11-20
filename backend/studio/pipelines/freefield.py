"""Still-image jobs from neuregex/freefield at the lab's pinned revision."""

from pathlib import Path
from typing import Literal

import numpy as np
import torch
from PIL import Image, ImageOps
from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, ValidationInfo, model_validator

from studio.engine import moge3
from studio.engine.catalogue import CODE, ENTRIES
from studio.pipelines.anima_base import artifact
from studio.pipelines.base import ArtifactRef, Output


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    upstream: Literal["f0c2358a46c7008ff8503d4324b6cc8bc7657e75"] = "f0c2358a46c7008ff8503d4324b6cc8bc7657e75"


class SolidColorRequest(Request):
    width: int = Field(default=256, ge=64, le=1024, multiple_of=64)
    height: int = Field(default=256, ge=64, le=1024, multiple_of=64)
    color: int = Field(default=2781079, ge=0, le=0xffffff)


class SolidColor:
    name = "freefield.smoke"
    Request = SolidColorRequest

    def run(self, req, ctx):
        ctx.check_cancel()
        image = Image.new("RGB", (req.width, req.height), f"#{req.color:06x}")
        return [Output(image=image, seed=None, params=req.model_dump())]


class ImageRequest(Request):
    image: int = Field(gt=0)
    _source: ArtifactRef = PrivateAttr()

    @model_validator(mode="after")
    def check_image(self, info: ValidationInfo):
        self._source = artifact(info, self.image, "image", "image")
        if not self._source.path.is_file():
            raise ValueError(f"Source image #{self.image} is missing")
        if self._source.path.stat().st_size > 20 * 1024**2:
            raise ValueError("Freefield source images must fit in 20 MB")
        return self

    def rgb(self):
        with Image.open(self._source.path) as im:
            return ImageOps.exif_transpose(im).convert("RGB")


class Invert:
    name = "freefield.smoke-invert"
    Request = ImageRequest

    def run(self, req, ctx):
        ctx.check_cancel()
        return [Output(image=ImageOps.invert(req.rgb()), seed=None, params=req.model_dump(), parents=[req.image])]


class DepthRequest(ImageRequest):
    map: Literal["depth_colored", "depth", "normal_opengl", "normal_directx"] = "depth_colored"
    detail: int = Field(default=6, ge=0, le=9)
    model_sha256: str = ENTRIES["moge2-vitl"].sha256
    model_code: str = CODE["moge3-code"].commit

    @model_validator(mode="after")
    def dependencies(self, info: ValidationInfo):
        if self.model_sha256 != ENTRIES["moge2-vitl"].sha256 or self.model_code != CODE["moge3-code"].commit:
            raise ValueError("Saved MoGe model identity differs from the installed workflow")
        moge3.check(Path(info.context["models_dir"]), "moge2-vitl")
        return self


def render_map(geometry, mode):
    if mode.startswith("normal_"):
        normal = geometry["normal"].float().cpu().numpy()
        signs = (1, -1 if mode == "normal_opengl" else 1, -1)
        pixels = normal * signs * 0.5 + 0.5
    else:
        depth = geometry["depth"].float().cpu().numpy()
        valid = np.isfinite(depth) & (depth > 0)
        if not valid.any():
            raise ValueError("MoGe 2 found no valid depth")
        disparity = 1 / np.maximum(depth[valid], 1e-6)
        lo, hi = np.quantile(disparity, [0.001, 0.999])
        grey = np.zeros_like(depth)
        grey[valid] = np.clip((disparity - lo) / max(hi - lo, 1e-6), 0, 1)
        if mode == "depth":
            pixels = np.repeat(grey[..., None], 3, axis=-1)
        else:
            # Mikhailov's Turbo polynomial, evaluated on percentile-clipped inverse depth.
            coefficients = [
                [0.13572138, 4.61539260, -42.66032258, 132.13108234, -152.94239396, 59.28637943],
                [0.09140261, 2.19418839, 4.84296658, -14.18503333, 4.27729857, 2.82956604],
                [0.10667330, 12.64194608, -60.58204836, 110.36276771, -89.90310912, 27.34824973],
            ]
            pixels = np.stack([np.polynomial.polynomial.polyval(grey, c) for c in coefficients], axis=-1)
    return Image.fromarray((pixels.clip(0, 1) * 255).astype(np.uint8))


class DepthMap:
    name = "freefield.depth-map"
    Request = DepthRequest

    @torch.inference_mode()
    def run(self, req, ctx):
        ctx.check_cancel()
        image = req.rgb()
        if image.width > 2048:
            image.thumbnail((2048, 2048), Image.Resampling.LANCZOS)
        model = ctx.engine.get("moge2-vitl")
        ctx.progress(0.2)
        ctx.check_cancel()
        rgb = torch.from_numpy(np.array(image)).permute(2, 0, 1).to("cuda", dtype=torch.float32) / 255
        geometry = model.infer(rgb, resolution_level=req.detail, force_projection=True, apply_mask=True)
        ctx.check_cancel()
        ctx.progress(0.9)
        result = render_map(geometry, req.map)
        return [Output(image=result, seed=None, parents=[req.image], params=req.model_dump())]
