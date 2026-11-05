"""Managed crop/mask/composite steps used by the comic hybrid recipe."""

import numpy as np
from PIL import Image, ImageChops, ImageDraw
from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, ValidationInfo, model_validator

from studio.comic import hybrid
from studio.pipelines.anima_base import artifact
from studio.pipelines.base import ArtifactRef, Output


class CropRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: int
    box: tuple[int, int, int, int]
    resize: bool = True
    # Instead of resizing: the crop scaled uniformly into the centre of this size, its margins
    # repeating its edges (hybrid.pad), for a drawing that cover() cuts back to the crop's shape.
    canvas: tuple[int, int] | None = None
    _source: ArtifactRef = PrivateAttr()

    @model_validator(mode="after")
    def _check(self, info: ValidationInfo):
        self._source = ref = artifact(info, self.source, "image", "source")
        a, b, c, d = self.box
        if not 0 <= a < c <= ref.width or not 0 <= b < d <= ref.height:
            raise ValueError("the hybrid crop is outside its managed source image")
        if self.canvas is not None and (self.resize or min(self.canvas) <= 0):
            raise ValueError("a padded hybrid crop needs a positive canvas and no resize")
        return self


class HybridCrop:
    name = "comic.hybrid_crop"
    Request = CropRequest

    def run(self, req, ctx):
        with Image.open(req._source.path) as src:
            image = src.convert("RGB").crop(req.box)
        if req.resize:
            image = image.resize(hybrid.working_size(req.box), Image.Resampling.LANCZOS)
        elif req.canvas is not None:
            image = hybrid.pad(image, req.canvas)
        return [Output(image=image, seed=None, params=req.model_dump(), parents=[req.source])]


class MaskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: int
    polygons: list[list[tuple[float, float]]] = Field(max_length=64)
    _source: ArtifactRef = PrivateAttr()

    @model_validator(mode="after")
    def _check(self, info: ValidationInfo):
        self._source = ref = artifact(info, self.source, "image", "source")
        for polygon in self.polygons:
            if not 3 <= len(polygon) <= 4096:
                raise ValueError("a hybrid mask polygon needs 3–4096 points")
            if any(not 0 <= x < ref.width or not 0 <= y < ref.height for x, y in polygon):
                raise ValueError("the hybrid mask is outside its managed source image")
        return self


class HybridMask:
    name = "comic.hybrid_mask"
    Request = MaskRequest

    def run(self, req, ctx):
        mask = Image.new("L", (req._source.width, req._source.height));draw = ImageDraw.Draw(mask)
        for polygon in req.polygons:
            draw.polygon(polygon, fill=255)
        return [Output(image=mask, seed=None, params=req.model_dump(), parents=[req.source], kind="mask")]


class Piece(BaseModel):
    model_config = ConfigDict(extra="forbid")
    before: int
    corrected: int
    mask: int
    box: tuple[int, int, int, int]


class CompositeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: int
    pieces: list[Piece] = Field(max_length=64)
    _source: ArtifactRef = PrivateAttr()
    _pieces: list[tuple[ArtifactRef, ArtifactRef, ArtifactRef]] = PrivateAttr()

    @model_validator(mode="after")
    def _check(self, info: ValidationInfo):
        self._source = src = artifact(info, self.source, "image", "source")
        self._pieces = []
        for p in self.pieces:
            before = artifact(info, p.before, "image", "before")
            corrected = artifact(info, p.corrected, "image", "corrected")
            mask = artifact(info, p.mask, "mask", "mask")
            if len({(ref.width, ref.height) for ref in (before, corrected, mask)}) != 1:
                raise ValueError("hybrid source/correction/mask dimensions differ")
            a, b, c, d = p.box
            if not 0 <= a < c <= src.width or not 0 <= b < d <= src.height:
                raise ValueError("a hybrid composite piece lies outside the page")
            self._pieces.append((before, corrected, mask))
        return self


def _read(ref, mode):
    with Image.open(ref.path) as im:
        return im.convert(mode)


class HybridComposite:
    name = "comic.hybrid_composite"
    Request = CompositeRequest

    def run(self, req, ctx):
        original = _read(req._source, "RGB");page = original.copy();union = Image.new("L", page.size)
        parents = [req.source]
        for piece, (before, corrected, mask) in zip(req.pieces, req._pieces, strict=True):
            ctx.check_cancel()
            a, b, m = _read(before, "RGB"), _read(corrected, "RGB"), _read(mask, "L")
            off = np.asarray(m) == 0
            if not np.array_equal(np.asarray(a)[off], np.asarray(b)[off]):
                raise hybrid.Review("inpainting changed pixels outside its mask; the correction was not committed")
            page = hybrid.paste(page, b, m, piece.box)
            x0, y0, x1, y1 = piece.box
            field = Image.new("L", page.size);field.paste(m.resize((x1 - x0, y1 - y0), Image.Resampling.NEAREST), (x0, y0))
            union = ImageChops.lighter(union, field)
            parents.extend((piece.corrected, piece.mask))
        off = np.asarray(union) == 0
        if not np.array_equal(np.asarray(original)[off], np.asarray(page)[off]):
            raise hybrid.Review("the page composite changed pixels outside its masks")
        return [Output(image=page, seed=None, params={**req.model_dump(), "outside_masks_changed_pixels": 0}, parents=parents)]
