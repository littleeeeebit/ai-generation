"""detail.face: redraw each face of an image enlarged, as Impact Pack's FaceDetailer does, and
the same step run inside t2i and i2i after each image (`detail_faces`).

Per face: the detector's box grown by `crop_factor` is cut out, enlarged to about 1 MP, its
face (an ellipse around the box) repainted through the inpaint path at a low denoise, then
shrunk back and pasted through a feathered ellipse. A 120 px face becomes ~1000 px to draw.
"""

import math
from pathlib import Path

from PIL import Image, ImageDraw
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PrivateAttr,
    ValidationInfo,
    model_validator,
)
from pydantic.json_schema import SkipJsonSchema

from studio.engine import tagger as tagger_mod
from studio.engine import timing
from studio.engine.detect import MIN_CONFIDENCE, Box, FaceDetector
from studio.pipelines import anima_base as base
from studio.pipelines.base import ArtifactRef, Output, RunContext
from studio.pipelines.inpaint_anima import composite, repaint

WORK_PIXELS = 1024**2
GROW = 16  # px at the working size: the ellipse reaches past the box to chin and hairline
FEATHER = 12  # px at the working size; the paste back scales it down with the crop
MIN_CROP = 16  # px


class FaceKnobs(BaseModel):
    strength: float = Field(0.4, ge=0.05, le=1.0, title="Strength")  # denoise
    crop_factor: float = Field(2.5, ge=1.0, le=8.0, title="Crop factor")
    max_faces: int = Field(4, ge=1, le=16, title="Max faces")
    face_prompt: str = Field("", max_length=1000, title="Face prompt")  # appended to the prompt


class FaceDetail(FaceKnobs):
    """t2i / i2i `detail_faces`: each image's faces redrawn into a second image."""

    model_config = ConfigDict(extra="forbid")

    steps: int = Field(20, ge=1, le=100)
    # Written by the pipeline: the faces found and redrawn (0: no second image). Ignored on input.
    faces: int | None = None


# --- geometry ------------------------------------------------------------------------------------


def crop_region(box: Box, factor: float, size: tuple[int, int]) -> tuple[int, int, int, int]:
    """The box grown by `factor` around its centre, moved to lie inside the image and cut to it
    only where larger, as Impact Pack's make_crop_region."""
    W, H = size
    x0, y0, x1, y1 = box
    cw = min(max((x1 - x0) * factor, MIN_CROP), W)
    ch = min(max((y1 - y0) * factor, MIN_CROP), H)
    left = min(max((x0 + x1 - cw) / 2, 0), W - cw)
    top = min(max((y0 + y1 - ch) / 2, 0), H - ch)
    return round(left), round(top), round(left + cw), round(top + ch)


def work_size(w: int, h: int) -> tuple[int, int]:
    """A crop's sampling size: enlarged to about 1 MP (never shrunk), sides a multiple of 16
    within the sampler's 256–2048."""
    k = max(1.0, math.sqrt(WORK_PIXELS / (w * h)))
    return tuple(min(max(base.round16(s * k), base.MIN_SIDE), base.MAX_SIDE) for s in (w, h))


def ellipse(size: tuple[int, int], box: Box, grow: float) -> Image.Image:
    """An L mask: the ellipse inscribed in the box grown by `grow` px on each side."""
    m = Image.new("L", size, 0)
    x0, y0, x1, y1 = box
    ImageDraw.Draw(m).ellipse((x0 - grow, y0 - grow, x1 + grow, y1 + grow), fill=255)
    return m


def paste(image: Image.Image, patch: Image.Image, region, alpha: Image.Image, feather: int) -> Image.Image:
    """`patch` into `region` of the image through `alpha` (region-sized); every pixel where alpha
    is 0 keeps its value bit for bit (the feather stays inside the alpha)."""
    out = image.copy()
    out.paste(composite(patch, image.crop(region), alpha, feather), region[:2])
    return out


# --- the step ------------------------------------------------------------------------------------


class FaceDetailer:
    """The detector and the inpainting weight the step needs; one instance, shared by the
    pipelines that detail, and used only from the GPU worker."""

    def __init__(self, detector: FaceDetector, lllite_path: Path | None):
        self.detector, self.lllite_path = detector, lllite_path

    def boxes(self, image: Image.Image, max_faces: int) -> list[Box]:
        return self.detector.boxes(image)[:max_faces]

    def redraw(
        self,
        owner: base.AnimaPipeline,
        pipe,
        req: base.AnimaRequest,
        ctx: RunContext,
        image: Image.Image,
        boxes: list[Box],
        prompt: str,
        seed: int,
        knobs: FaceKnobs,
        steps: int,
        span: tuple[float, float],
    ) -> Image.Image:
        """Each face repainted in turn, on the image as the previous face left it."""
        text = f"{prompt}, {knobs.face_prompt.strip()}" if knobs.face_prompt.strip() else prompt
        W, H = image.size
        lo, hi = span
        for i, box in enumerate(boxes):
            region = crop_region(box, knobs.crop_factor, image.size)
            rw, rh = region[2] - region[0], region[3] - region[1]
            size = work_size(rw, rh)
            sx, sy = size[0] / rw, size[1] / rh
            local = (
                (box[0] - region[0]) * sx,
                (box[1] - region[1]) * sy,
                (box[2] - region[0]) * sx,
                (box[3] - region[1]) * sy,
            )
            mask_image = ellipse(size, local, GROW)
            redrawn = repaint(
                owner,
                pipe,
                req,
                ctx,
                source=image.crop(region).resize(size, Image.Resampling.LANCZOS),
                mask=(base.to_tensor(mask_image) >= 0.5).float(),
                prompt=text,
                seed=seed,
                steps=steps,
                strength=knobs.strength,
                lllite_path=self.lllite_path,
                lllite_strength=1.0,
                feather=FEATHER,
                span=(lo + (hi - lo) * i / len(boxes), lo + (hi - lo) * (i + 1) / len(boxes)),
                controls=owner.controls(req, size, (region[0] / W, region[1] / H, region[2] / W, region[3] / H)),
            )
            alpha = mask_image.resize((rw, rh), Image.Resampling.NEAREST)
            back = redrawn.resize((rw, rh), Image.Resampling.LANCZOS)
            image = paste(image, back, region, alpha, round(FEATHER / sx))
        return image


def after(
    owner: base.AnimaPipeline,
    detailer: FaceDetailer | None,
    pipe,
    req,
    ctx: RunContext,
    out: Output,
    prompt: str,
    span: tuple[float, float],
    index: int,
) -> list[Output]:
    """`out` (the `index`-th output of the run), and with `detail_faces` set its face detail as
    a second output made from it. Both carry the same request, with the faces found written in:
    copying either reproduces the pair."""
    d: FaceDetail | None = req.detail_faces
    if d is None:
        return [out]
    if detailer is None:
        raise RuntimeError("face detailing is not configured in this server")
    with timing.phase("detailer"):
        boxes = detailer.boxes(out.image, d.max_faces)
        out.params = {**out.params, "detail_faces": {**out.params["detail_faces"], "faces": len(boxes)}}
        if not boxes:
            return [out]
        image = detailer.redraw(owner, pipe, req, ctx, out.image, boxes, prompt, out.seed, d, d.steps, span)
    return [out, Output(image=image, seed=out.seed, params=out.params, derived_from=index)]


def spans(req, b: int) -> tuple[tuple[float, float], tuple[float, float]]:
    """Image b's share of the job's progress, split between sampling and its face detail by
    steps (one face assumed)."""
    lo, hi = b / req.batch, (b + 1) / req.batch
    d = req.detail_faces
    if d is None:
        return (lo, hi), (hi, hi)
    mid = lo + (hi - lo) * req.steps / (req.steps + d.steps)
    return (lo, mid), (mid, hi)


# --- the follow-up action ------------------------------------------------------------------------


class DetailFaceRequest(base.AnimaRequest, FaceKnobs):
    """The client copies the source's own settings (prompt, LoRAs, sampler, seed) from its
    stored request; a blank prompt is the tagger's for the source (an upload has none)."""

    source: int = Field(title="Source")
    steps: int = Field(20, ge=1, le=100)
    # A recipe's (the comic's kept candidate, phase 14): no face found saves nothing instead of
    # failing the job. Not a form field.
    none_ok: SkipJsonSchema[bool] = False
    _source: ArtifactRef = PrivateAttr()

    @model_validator(mode="after")
    def _prompt_or_expand(self):
        return self  # replaces the base rule: blank is filled by the tagger at run time

    @model_validator(mode="after")
    def _source_exists(self, info: ValidationInfo):
        self._source = base.artifact(info, self.source, "image", "source")
        return self


class DetailFace(base.AnimaPipeline):
    name = "detail.face"
    Request = DetailFaceRequest

    def __init__(self, *a, detailer: FaceDetailer | None = None, tagger=None, **kw):
        super().__init__(*a, **kw)
        self.detailer, self.tagger = detailer, tagger

    def run(self, req: DetailFaceRequest, ctx: RunContext) -> list[Output]:
        if self.detailer is None:
            raise RuntimeError("face detailing is not configured in this server")
        image = base.source_image(req)
        # Before any model moves: an image without a face costs a detection, nothing more.
        boxes = self.detailer.boxes(image, req.max_faces)
        if not boxes and req.none_ok:
            return []
        if not boxes:
            raise ValueError(f"no face found in #{req.source} at confidence {MIN_CONFIDENCE} or more")
        if not req.prompt.strip() and req.expand is None:
            if self.tagger is None:
                raise RuntimeError("a blank prompt needs the tagger, which this server lacks")
            ctx.engine.lend_if_cheap()  # before self.model(): Anima comes back on its get()
            req = req.model_copy(update={"prompt": tagger_mod.to_prompt(self.tagger.tag(image))})
        prompts, origins = self.expand(req, ctx)
        pipe = self.model(req, ctx)
        outputs = []
        for b in range(req.batch):
            seed = (req.seed + b) % 2**32
            detailed = self.detailer.redraw(
                self, pipe, req, ctx, image, boxes, prompts[b], seed, req, req.steps,
                (b / req.batch, (b + 1) / req.batch),
            )  # fmt: skip
            outputs.append(
                Output(
                    image=detailed,
                    seed=seed,
                    params=base.params(req, seed, prompts[b], origins[b]),
                    parents=[req.source, *(c.map for c in req.controls)],
                )
            )
        return outputs
