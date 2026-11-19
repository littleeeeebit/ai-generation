"""Native, queue-owned Qwen editing of a saved Panorama capture or ERP."""

from pathlib import Path
from typing import Literal

from PIL import Image
from pydantic import Field, PrivateAttr, ValidationInfo, model_validator

from studio.engine import qwen21
from studio.panorama import Model
from studio.pipelines.anima_base import artifact
from studio.pipelines.base import ArtifactRef, Output


def check_workload(prompt, w, h, mode, cache, context):
    if not prompt.strip():
        raise ValueError("Describe the edit")
    if min(w, h) < 64:
        raise ValueError("Native Qwen editing requires sides of at least 64 pixels")
    rw, rh = qwen21.reference_size(w, h)
    if mode == "seam" and (rw, rh) != (w, h):
        raise ValueError("Seam repair requires aligned dimensions to preserve the saved pixel offset")
    if max(w * h, rw * rh) > 4_194_304:
        raise ValueError("This Qwen implementation is bounded to 4 megapixels; the requested workload remains unverified")
    if cache and rw * rh > 2_097_152:
        raise ValueError("Condition caching is bounded to 2 megapixels on 10 GB; disable the cache for this workload")
    models = context.get("models_dir")
    if models is None:
        raise ValueError("Model directory is unavailable")
    if missing := qwen21.missing(Path(models), mode == "outpaint", mode == "anyangle"):
        raise ValueError("Missing pinned Qwen models: " + ", ".join(missing) + "; open Models to recover")
    tagger_available = context.get("tagger_available")
    if tagger_available is None or not tagger_available():
        raise ValueError("Missing panorama output tagger: pixai-tagger-v1.0; open Models to recover")


class EditRequest(Model):
    source: int = Field(gt=0)
    mask: int | None = Field(None, gt=0)
    prompt: str = Field(min_length=1, max_length=4000)
    seed: int = Field(123, ge=0, le=2**63 - 1)
    steps: int = Field(25, ge=1, le=100)
    mode: Literal["capture", "outpaint", "seam", "anyangle"] = "capture"
    reference: int | None = Field(None, gt=0)
    adapter_strength: float = Field(1, ge=0, le=2)
    cache: bool = False
    scene_id: str = Field(min_length=1, max_length=64)
    capture_id: str | None = Field(None, max_length=64)
    scene_revision: int = Field(ge=1)
    seam_shift: int = 0
    _source: ArtifactRef | None = PrivateAttr(None)
    _mask: ArtifactRef | None = PrivateAttr(None)
    _reference: ArtifactRef | None = PrivateAttr(None)

    @model_validator(mode="after")
    def inputs(self, info: ValidationInfo):
        self._source = artifact(info, self.source, "image", "source")
        w, h = self._source.width, self._source.height
        if self.mode == "anyangle":
            if self.reference is None:
                raise ValueError("AnyAngle requires the original reference image")
            self._reference = artifact(info, self.reference, "image", "reference")
            if self._reference.width * self._reference.height > 4_194_304:
                raise ValueError("AnyAngle reference exceeds 4 megapixels")
        elif self.reference is not None:
            raise ValueError("An additional reference requires AnyAngle mode")
        if self.mask is not None:
            self._mask = artifact(info, self.mask, "mask", "mask")
            if (self._mask.width, self._mask.height) != (w, h):
                raise ValueError("Mask dimensions differ from the captured image")
        check_workload(self.prompt, w, h, self.mode, self.cache, info.context or {})
        return self


class PanoramaEdit:
    name = "panorama.edit"
    Request = EditRequest

    def run(self, req, ctx):
        ctx.check_cancel()
        with Image.open(req._source.path) as image:
            source = image.convert("RGBA")
        model = ctx.engine.get(qwen21.NAME)
        extra = {}
        if req._reference:
            with Image.open(req._reference.path) as ref:
                extra = {"reference": ref.convert("RGBA"), "strength": req.adapter_strength}
        result = model.run(source, req.prompt, req.seed, req.steps, req.cache, req.mode == "outpaint", ctx.progress, ctx.check_cancel, **extra)
        ctx.check_cancel()
        if result.size != qwen21.reference_size(*source.size):
            raise ValueError("Generated size differs from the recorded reference alignment; the result was not reinserted")
        result = result.convert("RGBA")
        parents = [req.source]
        if req.reference is not None:
            parents.append(req.reference)
        if req._mask:
            with Image.open(req._mask.path) as mask:
                result = Image.composite(result, source.resize(result.size, Image.Resampling.LANCZOS),
                                         mask.convert("L").resize(result.size, Image.Resampling.BILINEAR))
            parents.append(req.mask)
        if req.mode == "seam":
            import numpy as np
            result = Image.fromarray(np.roll(np.asarray(result), -req.seam_shift, axis=1))
        params = {**req.model_dump(), "input_size": list(source.size), "reference_size": list(result.size),
                  "reference_resampling": "lanczos" if source.size != result.size else "none"}
        return [Output(image=result, seed=req.seed, params=params, parents=parents)]
