"""comic.render: one panel's art, t2i.anima (or t2i.moss) run as a step per candidate, committed to its episode.

Each image is saved as its step's artifact under this outer job, which is what keeps it out of the
gallery and ties it to the episode (`episode_id` in the job's request). The recipe returns no
outputs of its own. With the episode's expansion on (phase 8) it expands the prompt once, as t2i
would, finalises the result in the panel's colour mode again (monochrome filters the expansion's
tags too) and sends t2i the final prompt with no `expand`. comic.import is not a pipeline: it
names the job an imported file is stored under (api/comic.py), so imports never pass through the
gallery's uploads.

Candidates (phase 13): the candidates still to render, one after another at batch 1, each from its
own seed and recorded as soon as it is saved. A group of more than one needs the scorer's files
before anything runs, then scores every rendered candidate on the CPU (`score`: scoring.score_images
or a replacement) once the last is rendered, the raw images before any later pass; Anima stays
where it is and nothing else runs on the card meanwhile. A scorer failure leaves them unscored.

Face detail and continuation (phase 14): once one candidate is kept (service.select), it alone is
face-detailed by a detail.face step, which saves nothing when it finds no face (the raw image is
then used); a keep run renders and scores nothing and only details the user's choice. A panel that
continues from an earlier one renders its candidates by i2i from that panel's image, cut to its
own render size first by a comic.crop step when the sizes differ.

MOSS 3: an episode on MOSS renders its candidates by t2i.moss (Base, CharRef from the panel's
Picture 1), scored and selected as above, with no continuation and no face detail (service.ANIMA_ONLY).

comic.beats: the script's first call (phase 5), a JSON-only job. It runs in the queue so a local
model never shares the GPU with Anima, stores its result through ctx.with_store and saves nothing.
comic.pages, the second call (phase 6), and comic.panels, the third (phase 7), are the same job
with another prompt and document.

comic.layout (phase 11) asks each named page's layout Choice of hosted Jev, or of local Mica (phase
12), and stores the answers. comic.compare (phase 12) asks the frozen corpus of both.

comic.pose_samples (phase 15) renders the pose benchmark's images, a t2i.anima step each, and
lands each on its sample as soon as it is saved. comic.pose_bench measures candidate pose
extractors on the frozen benchmark, on the CPU, one after another, storing each one's run as it
ends.

comic.pose_capture (phase 16) extracts a pose from an episode's image for the pose library to
preview; a render's pose map is drawn at submit (poses.draw) and reaches t2i and i2i as a control.

comic.colour (phase 17) matches a scene's panels to its reference, a comic.colour_match step each on
the CPU, from each panel's art, never from an earlier match.

comic.unify (phase 18) redraws panels by a light i2i.anima step each, from each panel's current
colour match or art, never from an earlier pass.

comic.upscale (phase 21) enlarges panels by an upscale.seedvr2 step each, one at a time, from what
each panel's page shows after colour and unify (never the lettered page), never from an earlier upscale.

comic.bubbles (phase 19) detects the faces and bodies of the panels whose shown image has no
detection yet, then places the run's pages' balloons (studio.comic.bubbles). It saves nothing.

comic.page_render (MOSS 4) draws a whole page by one t2i.moss step from its JSON layout, started from
the page's frames (comic.page_scaffold), upscales it by upscale.seedvr2 and cuts its frames by
comic.page_cut.
"""

import contextlib
import hashlib
import io
import logging
import time
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from PIL import Image, ImageDraw
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PrivateAttr,
    ValidationInfo,
    model_validator,
)

from studio.comic import (
    bubbles,
    choice,
    colour,
    identity,
    lettering,
    mica,
    pose_benchmark,
    prompts,
    scoring,
    script,
    service,
    staging,
)
from studio.comic.models import (
    MAX_CANDIDATES,
    MAX_INDEX,
    MAX_PAGES,
    MAX_PANELS,
    ColourMode,
    Frac,
)
from studio.engine import tags
from studio.engine import comic_dependencies
from studio.engine.detect import FaceDetector
from studio.engine.llm import ExpandError
from studio.engine.timing import reset_peak
from studio.pipelines import anima_base, upscale_seedvr2
from studio.pipelines.anima_base import Expand
from studio.pipelines.base import ArtifactRef, Cancelled, Output, RunContext
from studio.recipes.base import check_step
from studio.settings import Provider, Settings

log = logging.getLogger(__name__)

# The candidates' share of a render job's progress when the kept one is face-detailed after them
# (30 steps each against the detail's 20 on about one face).
DETAIL_SHARE = 0.85


class ToRender(BaseModel):
    model_config = ConfigDict(extra="forbid")

    index: int = Field(ge=0, lt=MAX_INDEX)
    seed: int = Field(ge=0, lt=2**32)
    strength: float | None = None  # plan 24: an identity retry's SnapRef strength


class Continuation(BaseModel):
    """Phase 14: the earlier panel's image a continuing panel is drawn from (service.source)."""

    model_config = ConfigDict(extra="forbid")

    panel_id: str
    source: int  # the source panel's kept image, detailed when it was
    crop: dict | None  # comic.crop's size and focus when the source is not the panel's render size (+ box, placed once made)
    crop_artifact_id: int | None = None  # that crop, when a carried group was drawn from one already
    strength: float = Field(ge=0.2, le=0.8)


class ComicRenderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    episode_id: str
    panel_id: str
    run_id: str
    input_hash: str
    image: dict  # the renderer's t2i request, checked and stored with the base seed; its prompt final unless expanding
    renderer: Literal["anima", "moss"] = "anima"  # MOSS 3: t2i.moss, no continuation and no detail
    expand: Expand | None = None  # the episode's expansion with the panel's idea; the image's prompt is locked
    colour_mode: ColourMode = "colour"  # what the expanded prompt is finalised in
    hint: str | None = None  # phase 19.5: the render hint the expanded prompt ends with (staging.hint)
    count: int = Field(1, ge=1, le=MAX_CANDIDATES)  # the group's candidates; more than one are scored
    candidates: list[ToRender] = Field(max_length=MAX_INDEX)  # those still to render, in order
    continuation: Continuation | None = None  # phase 14: i2i from an earlier panel instead of t2i
    detail: dict | None = None  # phase 14: detail.face without source and seed ({prompt: None}: the render's); None: off
    keep: int | None = Field(None, ge=0, lt=MAX_INDEX)  # phase 14: kept by the user; nothing rendered or scored
    identity: list[str] | None = None  # plan 24: each lead's sheet tags, for the identity check; None: none

    @model_validator(mode="after")
    def _step(self, info: ValidationInfo):
        lookup = (info.context or {}).get("episodes")
        ep = lookup(self.episode_id) if lookup else None
        if self.renderer == "moss" or (ep is not None and service.moss(service.settings(ep))):
            comic_dependencies.require(info.context)
        self.image = check_step(info, service.PIPELINE[self.renderer], {**self.image, "batch": 1})
        if self.renderer == "moss" and (self.continuation is not None or self.detail is not None):
            raise ValueError("a MOSS render has no continuation and no face detail: both are Anima's")
        if (c := self.continuation) is not None:
            drawn = c.crop_artifact_id or (None if c.crop else c.source)
            if drawn is None:
                check_step(info, "comic.crop", {"source": c.source, **c.crop})
            name, request = service.candidate_step(self.image, c.model_dump(), drawn, self.image["seed"])
            check_step(info, name, request, ("source",) if drawn is None else ())
        if self.detail is not None:
            prompt = self.detail.get("prompt")
            checked = check_step(info, "detail.face", {**self.detail, "prompt": prompt or self.image["prompt"]}, ("source",))
            self.detail = {**checked, "prompt": prompt}
        return self


class ComicCropRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: int
    size: tuple[int, int]  # what it is scaled to: the continuing panel's render size
    focus: tuple[Frac, Frac] | None = None  # the user's point to centre on (fractions of the source); None: its faces
    # Where it was cut (x0, y0, x1, y1 in the source's pixels) and how it was chosen (service.crop_box):
    # set on the output's params so they reproduce it; given, the box is used as it is.
    box: tuple[int, int, int, int] | None = None
    placed: Literal["focus", "faces", "centre"] | None = None
    _source: ArtifactRef = PrivateAttr()

    @model_validator(mode="after")
    def _inside(self, info: ValidationInfo):
        self._source = anima_base.artifact(info, self.source, "image", "source")
        if self.box is not None:
            x0, y0, x1, y1 = self.box
            if not (0 <= x0 < x1 <= self._source.width and 0 <= y0 < y1 <= self._source.height):
                raise ValueError(f"the crop box {list(self.box)} is not inside the {self._source.width} × {self._source.height} source")
        if not all(anima_base.MIN_SIDE <= s <= anima_base.MAX_SIDE for s in self.size):
            raise ValueError(f"a crop is scaled to {anima_base.MIN_SIDE}–{anima_base.MAX_SIDE} px a side")
        return self


class ComicCrop:
    """comic.crop (phase 14): a continuation's source cut to the continuing panel's shape and scaled
    to its render size, so i2i neither stretches it nor takes the source's own ratio. The cut is
    placed by service.crop_box: on the user's focus, else around the faces the detector finds (the
    face detail's detector, already on the GPU worker), else centred. A step of comic.render, saved
    as an episode asset whose parent is the source; its params hold the box it chose."""

    name = "comic.crop"
    Request = ComicCropRequest

    def __init__(self, detector: FaceDetector | None = None):
        self.detector = detector

    def run(self, req: ComicCropRequest, ctx: RunContext) -> list[Output]:
        if not req._source.path.is_file():
            raise FileNotFoundError(f"source #{req.source} was removed after the job was queued")
        with Image.open(req._source.path) as im:
            src = im.convert("RGB")
        box, placed = (req.box, req.placed) if req.box is not None else \
            service.crop_box(src.size, req.size, self._faces(src) if req.focus is None else (), req.focus)
        out = src.crop(box).resize(req.size, Image.Resampling.LANCZOS)
        params = {**req.model_dump(mode="json"), "box": list(box), "placed": placed}
        return [Output(image=out, seed=None, params=params, parents=[req.source])]

    def _faces(self, image: Image.Image) -> list:
        """The source's faces, largest first; none when this server has no face detector fetched
        (the crop is then centred and says so: `placed` "centre")."""
        if self.detector is None:
            return []
        try:
            return self.detector.boxes(image)
        except FileNotFoundError:
            return []


class ComicColourMatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: int  # the panel's art: its kept image, never an earlier match
    reference: int  # the scene reference's art
    strength: float = Field(gt=0, le=1)  # 0 is no step: the panel is left as rendered (service.colour_plan)
    _source: ArtifactRef = PrivateAttr()
    _reference: ArtifactRef = PrivateAttr()

    @model_validator(mode="after")
    def _images(self, info: ValidationInfo):
        self._source = anima_base.artifact(info, self.source, "image", "source")
        self._reference = anima_base.artifact(info, self.reference, "image", "reference")
        return self


class ComicColourMatch:
    """comic.colour_match (phase 17): one panel's art moved toward its scene reference's colour
    statistics (studio.comic.colour), on the CPU. A step of comic.colour, saved as an episode asset
    whose parents are the source and the reference; its params hold the transform and both files'
    sha256."""

    name = "comic.colour_match"
    Request = ComicColourMatchRequest

    def run(self, req: ComicColourMatchRequest, ctx: RunContext) -> list[Output]:
        data = {}
        for what, ref in (("source", req._source), ("reference", req._reference)):
            if not ref.path.is_file():
                raise FileNotFoundError(f"{what} #{getattr(req, what)} was removed after the job was queued")
            data[what] = ref.path.read_bytes()
        with Image.open(io.BytesIO(data["source"])) as src, Image.open(io.BytesIO(data["reference"])) as ref:
            out, transform = colour.match(src, ref, req.strength)
        transform |= {f"{k}_sha256": hashlib.sha256(v).hexdigest() for k, v in data.items()}
        params = {**req.model_dump(), "transform": transform}
        return [Output(image=out, seed=None, params=params, parents=[req.source, req.reference])]


class ColourItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    panel_id: str
    source: int
    reference: int
    strength: float


class ComicColourRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    episode_id: str
    run_id: str
    items: list[ColourItem] = Field(min_length=1, max_length=MAX_PAGES * MAX_PANELS)

    @model_validator(mode="after")
    def _steps(self, info: ValidationInfo):
        for it in self.items:
            check_step(info, "comic.colour_match", it.model_dump(exclude={"panel_id"}))
        return self


class ComicColour:
    """comic.colour (phase 17): a scene run's matches, one panel after another, each recorded on
    its scene as soon as it is saved (service.colour_matched)."""

    name = "comic.colour"
    Request = ComicColourRequest

    def run(self, req: ComicColourRequest, ctx: RunContext) -> list[Output]:
        n = len(req.items)
        for k, it in enumerate(req.items):
            [matched] = ctx.step("comic.colour_match", it.model_dump(exclude={"panel_id"}), (k / n, (k + 1) / n))
            ctx.with_store(lambda store, it=it, m=matched: service.colour_matched(store, req.episode_id, req.run_id, it.panel_id, m))
        ctx.with_store(lambda store: service.finish_colour(store, req.episode_id, req.run_id))
        return []


class UnifyItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    panel_id: str
    request: dict  # an i2i.anima request (service.unify_plan), checked and stored as i2i stores it


class ComicUnifyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    episode_id: str
    run_id: str
    items: list[UnifyItem] = Field(min_length=1, max_length=MAX_PAGES * MAX_PANELS)

    @model_validator(mode="after")
    def _steps(self, info: ValidationInfo):
        # Every source and LoRA checked before anything runs; one image, and no face detail of its
        # own: the art it redraws was detailed already.
        for it in self.items:
            it.request = check_step(info, "i2i.anima", {**it.request, "batch": 1, "detail_faces": None})
        return self


class ComicUnify:
    """comic.unify (phase 18): the unifying pass, an i2i.anima step per panel at low strength, one
    after another, each recorded as soon as it is saved (service.unified). A cancel keeps what was
    recorded; a rerun passes only the panels still missing."""

    name = "comic.unify"
    Request = ComicUnifyRequest

    def run(self, req: ComicUnifyRequest, ctx: RunContext) -> list[Output]:
        n = len(req.items)
        for k, it in enumerate(req.items):
            ctx.check_cancel()
            ctx.with_store(lambda store, it=it: service.unify_at(store, req.episode_id, req.run_id, it.panel_id))
            began = time.monotonic()
            ids = ctx.step("i2i.anima", it.request, (k / n, (k + 1) / n))
            took = time.monotonic() - began
            ctx.with_store(lambda store, it=it, ids=ids, took=took: service.unified(store, req.episode_id, req.run_id, it.panel_id, ids, took))
        ctx.with_store(lambda store: service.finish_unify(store, req.episode_id, req.run_id))
        return []


class UpscaleItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    panel_id: str
    request: dict  # an upscale.seedvr2 request (service.start_upscale), checked and stored as it stores it


class ComicUpscaleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    episode_id: str
    run_id: str
    items: list[UpscaleItem] = Field(min_length=1, max_length=MAX_PAGES * MAX_PANELS)

    @model_validator(mode="after")
    def _steps(self, info: ValidationInfo):
        # Every source checked before anything runs; an image at batch 1, colour kept to the source.
        for it in self.items:
            it.request = check_step(info, "upscale.seedvr2", {**it.request, "batch_size": 1})
        return self


class ComicUpscale:
    """comic.upscale (phase 21): a panel's art enlarged by an upscale.seedvr2 step, one panel after
    another (the pipeline offloads Anima first), each recorded as soon as it is saved
    (service.upscaled). A step that fails is recorded as the panel's failure before the job fails;
    a cancel keeps what was recorded, and a rerun upscales only the panels still missing."""

    name = "comic.upscale"
    Request = ComicUpscaleRequest

    def run(self, req: ComicUpscaleRequest, ctx: RunContext) -> list[Output]:
        n = len(req.items)
        for k, it in enumerate(req.items):
            ctx.check_cancel()
            ctx.with_store(lambda store, it=it: service.upscale_at(store, req.episode_id, req.run_id, it.panel_id))
            began = time.monotonic()
            try:
                ids = ctx.step("upscale.seedvr2", it.request, (k / n, (k + 1) / n))
            except Cancelled:
                raise
            except Exception as e:
                ctx.with_store(lambda store, it=it, e=e: service.upscale_failed(store, req.episode_id, req.run_id, it.panel_id, str(e)))
                raise
            took = time.monotonic() - began
            ctx.with_store(lambda store, it=it, ids=ids, took=took: service.upscaled(store, req.episode_id, req.run_id, it.panel_id, ids, took))
        ctx.with_store(lambda store: service.finish_upscale(store, req.episode_id, req.run_id))
        return []


class DetectItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    panel_id: str
    source: int  # the image the page shows for the panel


class ComicBubblesRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    episode_id: str
    run_id: str
    items: list[DetectItem] = Field(min_length=1, max_length=MAX_PAGES * MAX_PANELS)
    _sources: list[ArtifactRef] = PrivateAttr()

    @model_validator(mode="after")
    def _images(self, info: ValidationInfo):
        self._sources = [anima_base.artifact(info, it.source, "image", "source") for it in self.items]
        return self


class ComicBubbles:
    """comic.bubbles (phase 19): each named panel's shown image run through the face detector (the
    face detail's, on the GPU worker) and the body detector (RTMW's HumanArt person boxes, on the
    CPU), each face tagged for who it is (phase 19.5, staging.tag_faces: the tagger, wherever the
    registry lets it run), each detection recorded as soon as it is made (service.detected); then
    the run's pages are placed (service.finish_bubbles). A detector this server lacks, or one that
    fails, is recorded as such and flags the panel uncertain; a tagger that fails identifies no one.
    Nothing is saved."""

    name = "comic.bubbles"
    Request = ComicBubblesRequest

    def __init__(self, faces: FaceDetector | None = None, bodies=None, tagger=None):
        self.faces, self.bodies, self.tagger = faces, bodies, tagger

    def run(self, req: ComicBubblesRequest, ctx: RunContext) -> list[Output]:
        n = len(req.items)
        if self.tagger is not None:
            ctx.engine.lend_if_cheap()  # no group runs in this job: the tagger keeps the GPU for every face
        for k, (it, ref) in enumerate(zip(req.items, req._sources)):
            ctx.check_cancel()
            if not ref.path.is_file():
                raise FileNotFoundError(f"source #{it.source} was removed after the job was queued")
            with Image.open(ref.path) as im:
                image = im.convert("RGB")
            found = bubbles.detect(image, self.faces, self.bodies)
            staging.tag_faces(image, found, self.tagger)
            ctx.with_store(lambda store, it=it, f=found: service.detected(store, req.episode_id, req.run_id, it.panel_id, it.source, f))
            ctx.progress((k + 1) / n)
        ctx.with_store(lambda store: service.finish_bubbles(store, req.episode_id, req.run_id))
        ctx.check_cancel()  # cancelled during the last detection: finish_bubbles placed nothing, the job ends cancelled
        return []


class BalloonImageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    source: int
    geometry: dict
    inpaint: int | None = None
    mask: int | None = None
    _source: ArtifactRef = PrivateAttr()
    _inpaint: ArtifactRef | None = PrivateAttr(default=None)
    _mask: ArtifactRef | None = PrivateAttr(default=None)

    @model_validator(mode="after")
    def _images(self, info: ValidationInfo):
        self._source = anima_base.artifact(info, self.source, "image", "source")
        from studio.comic.models import BalloonGeometry
        self.geometry = BalloonGeometry.model_validate(self.geometry).model_dump()
        x0, y0, x1, y1 = self.geometry["roi"]
        if not (0 <= x0 < x1 <= self._source.width and 0 <= y0 < y1 <= self._source.height):
            raise ValueError("the ROI must stay inside the source image")
        if self.inpaint is not None:
            self._inpaint = anima_base.artifact(info, self.inpaint, "image", "inpaint")
            self._mask = anima_base.artifact(info, self.mask, "mask", "mask")
            if (self._mask.width, self._mask.height) != (self._source.width, self._source.height):
                raise ValueError("the composite mask must have the source dimensions")
        return self


class ComicBalloonCrop:
    name = "comic.balloon_crop"
    Request = BalloonImageRequest

    def run(self, req: BalloonImageRequest, ctx: RunContext) -> list[Output]:
        with Image.open(req._source.path) as im:
            image = im.convert("RGB")
        g = req.geometry
        rect, size = bubbles.balloon_crop(image.size, g["roi"])
        mask = bubbles.balloon_mask(image.size, g["roi"], g["protected"], g["frame"])
        return [Output(image=image.crop(rect).resize(size, Image.Resampling.LANCZOS), seed=None,
                       params={"rect": rect, "size": size}, parents=[req.source]),
                Output(image=mask.crop(rect).resize(size, Image.Resampling.NEAREST), kind="mask", seed=None,
                       params={"rect": rect}, parents=[req.source]),
                Output(image=mask, kind="mask", seed=None, params=g, parents=[req.source])]


class ComicBalloonComposite:
    name = "comic.balloon_composite"
    Request = BalloonImageRequest

    def run(self, req: BalloonImageRequest, ctx: RunContext) -> list[Output]:
        with Image.open(req._source.path) as im:
            source = im.convert("RGB")
        rect, _ = bubbles.balloon_crop(source.size, req.geometry["roi"])
        with Image.open(req._inpaint.path) as im:
            patch = im.convert("RGB").resize((rect[2] - rect[0], rect[3] - rect[1]), Image.Resampling.LANCZOS)
        with Image.open(req._mask.path) as im:
            mask = im.convert("L")
        painted = source.copy()
        painted.paste(patch, rect[:2])
        return [Output(image=Image.composite(painted, source, mask), seed=None, params=req.model_dump(),
                       parents=[req.source, req.inpaint, req.mask])]


class BalloonItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    bubble_id: str
    source: int
    geometry: dict
    prompt: str
    seed: int
    hash: str
    detect: bool = False


class ComicBalloonArtRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    episode_id: str
    run_id: str
    items: list[BalloonItem] = Field(min_length=1, max_length=MAX_PAGES * MAX_PANELS * 8)

    @model_validator(mode="after")
    def _sources(self, info: ValidationInfo):
        for it in self.items:
            BalloonImageRequest.model_validate({"source": it.source, "geometry": it.geometry}, context=info.context)
        return self


class ComicBalloonArt:
    name = "comic.balloon_art"
    Request = ComicBalloonArtRequest

    def __init__(self, data_dir: Path, faces=None, bodies=None):
        self.data_dir, self.faces, self.bodies = data_dir, faces, bodies

    def run(self, req: ComicBalloonArtRequest, ctx: RunContext) -> list[Output]:
        import torch

        from studio.jobs.store import Artifact

        for k, it in enumerate(req.items):
            ctx.check_cancel()
            if it.detect:
                path = ctx.with_store(lambda store, it=it: self.data_dir / store.get(Artifact, it.source).path)
                with Image.open(path) as im:
                    found = bubbles.detect(im.convert("RGB"), self.faces, self.bodies)
                    size = im.size
                for kind in ("faces", "bodies"):
                    for d in found[kind]:
                        x0, y0, x1, y1 = d["box"]
                        it.geometry["protected"].append((x0 * size[0], y0 * size[1], x1 * size[0], y1 * size[1]))
            image_req = {"source": it.source, "geometry": it.geometry}
            crop_id, crop_mask, mask_id = ctx.step("comic.balloon_crop", image_req)
            ctx.engine.offload()  # release competing small models before the masked GPU pass
            reset_peak()  # this pass's own peak; the job's is kept
            start = time.monotonic()
            ids = ctx.step("inpaint.anima", {"source": crop_id, "mask": crop_mask, "prompt": it.prompt,
                           "negative_prompt": bubbles.BALLOON_NEGATIVE, "strength": .55, "batch": 1,
                           "seed": it.seed, "steps": 30, "grow": 0, "feather": 0, "characters": []},
                           (k / len(req.items), (k + 1) / len(req.items)))
            seconds = time.monotonic() - start
            peak = torch.cuda.max_memory_allocated() / 1024**2 if torch.cuda.is_available() else None
            [art_id] = ctx.step("comic.balloon_composite", {**image_req, "inpaint": ids[0], "mask": mask_id})
            paths = ctx.with_store(lambda store, art_id=art_id, mask_id=mask_id:
                                   [self.data_dir / store.get(Artifact, id).path for id in (art_id, mask_id)])
            with Image.open(paths[0]) as im, Image.open(paths[1]) as mask:
                polygon, confidence, reason = bubbles.detect_interior(im, it.geometry["roi"], it.geometry["protected"], mask)
                rect, size = bubbles.balloon_crop(im.size, it.geometry["roi"])
            ax, ay, sx, sy = it.geometry["mapping"]
            polygon = [((ax + x * sx) / lettering.W, (ay + y * sy) / lettering.H) for x, y in polygon]
            if any(not (0 <= x <= 1 and 0 <= y <= 1) for x, y in polygon):
                polygon, confidence, reason = [], 0, "the detected interior lies outside the page"
            result = {"source_id": it.source, "mask_id": mask_id, "art_id": art_id, "size": im.size, "roi": it.geometry["roi"],
                      "protected": it.geometry["protected"],
                      "crop": {"rect": rect, "scale": (size[0] / (rect[2] - rect[0]), size[1] / (rect[3] - rect[1])),
                               "crop_id": crop_id, "inpaint_id": ids[0]},
                      "interior_polygon": polygon, "confidence": confidence, "seed": it.seed,
                      "detection": "accepted" if polygon else "fallback_vector", "reason": reason,
                      "hash": it.hash, "prompt": it.prompt, "seconds": seconds, "peak_mib": peak}
            ctx.check_cancel()
            ctx.with_store(lambda store, it=it, result=result: service.balloon_painted(store, req.episode_id, req.run_id, it.bubble_id, result))
        ctx.with_store(lambda store: service.finish_balloon_art(store, req.episode_id, req.run_id))
        ctx.check_cancel()
        return []


# --- MOSS 4: a page at once


class ComicPageRenderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    episode_id: str
    run_id: str  # the page run (service.start_page_render)
    image: dict  # the t2i.moss request: the page's compiled layout at its canvas, checked and stored as t2i.moss stores it
    cuts: dict[str, tuple[int, int, int, int]] = Field(min_length=1, max_length=MAX_PANELS)  # panel id -> its box in the image at `scaled`
    frames: list[list[tuple[float, float]]] = Field(min_length=1, max_length=MAX_PANELS)  # each panel's polygon, canvas px: the scaffold
    scaled: tuple[int, int]  # the canvas at 1/s: what the page image is resized to before it is cut
    upscale: dict  # upscale.seedvr2's request without its source

    @model_validator(mode="after")
    def _step(self, info: ValidationInfo):
        comic_dependencies.require(info.context)
        self.image = check_step(info, "t2i.moss", {**self.image, "batch": 1})
        return self


class ComicPageScaffoldRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    size: tuple[int, int]
    frames: list[list[tuple[float, float]]] = Field(min_length=1, max_length=MAX_PANELS)


class ComicPageScaffold:
    """comic.page_scaffold (MOSS 4): the page's frames as t2i.moss's init: white gutters, each panel
    filled mid-grey inside a black outline. From noise MOSS draws a grid of its own; started from this,
    its panels fall on the layout's."""

    name = "comic.page_scaffold"
    Request = ComicPageScaffoldRequest
    FILL, LINE = (150, 150, 150), 6

    def run(self, req: ComicPageScaffoldRequest, ctx: RunContext) -> list[Output]:
        image = Image.new("RGB", tuple(req.size), "white")
        draw = ImageDraw.Draw(image)
        for poly in req.frames:
            draw.polygon([tuple(p) for p in poly], fill=self.FILL, outline="black", width=self.LINE)
        return [Output(image=image, seed=None, params=req.model_dump(), parents=[])]


class ComicPageCutRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: int
    size: tuple[int, int]
    boxes: list[tuple[int, int, int, int]] = Field(min_length=1, max_length=MAX_PANELS)
    _source: ArtifactRef = PrivateAttr()

    @model_validator(mode="after")
    def _inside(self, info: ValidationInfo):
        self._source = anima_base.artifact(info, self.source, "image", "source")
        for x0, y0, x1, y1 in self.boxes:
            if not (0 <= x0 < x1 <= self.size[0] and 0 <= y0 < y1 <= self.size[1]):
                raise ValueError(f"the cut {[x0, y0, x1, y1]} is not inside the {self.size[0]} × {self.size[1]} page")
        return self


class ComicPageCut:
    """comic.page_cut (MOSS 4): the page image resized to `size` (the canvas at 1/s, whatever size
    SeedVR2 rounded to) and each box cut out of it, one image each, in order; parent the page image."""

    name = "comic.page_cut"
    Request = ComicPageCutRequest

    def run(self, req: ComicPageCutRequest, ctx: RunContext) -> list[Output]:
        if not req._source.path.is_file():
            raise FileNotFoundError(f"source #{req.source} was removed after the job was queued")
        with Image.open(req._source.path) as im:
            page = im.convert("RGB")
        if page.size != tuple(req.size):
            page = page.resize(req.size, Image.Resampling.LANCZOS)
        return [Output(image=page.crop(box), seed=None, params={"box": list(box), "size": list(req.size)}, parents=[req.source])
                for box in req.boxes]


class ComicPageRender:
    """comic.page_render (MOSS 4): one page drawn by t2i.moss from its layout, started from the
    page's frames (comic.page_scaffold), brought to 2400 px tall by upscale.seedvr2 (resized instead,
    and said so, without SeedVR2's weights), cut into its frames by comic.page_cut. Each panel then
    takes its cut (service.page_rendered); its balloons are placed on it by the bubble stage."""

    name = "comic.page_render"
    Request = ComicPageRenderRequest

    def __init__(self, seedvr2_weights: Path | None = None):
        self.weights = seedvr2_weights

    def run(self, req: ComicPageRenderRequest, ctx: RunContext) -> list[Output]:
        start = time.monotonic()
        timing = {"render": 0.0, "upscale": 0.0}
        try:
            w, h = (int(v) for v in req.image["ratios"][0].split(":"))
            [scaffold] = ctx.step("comic.page_scaffold", {"size": [w, h], "frames": req.frames}, (0.0, 0.0))
            cuts, made = self._draw(req, ctx, {**req.image, "init": scaffold}, timing)
        except Cancelled:
            raise
        except Exception as e:
            why = str(e) or type(e).__name__
            ctx.with_store(lambda store: service.page_failed(store, req.episode_id, req.run_id, why))
            raise
        made["timing"] = {k: round(v, 2) for k, v in timing.items()} | {"total": round(time.monotonic() - start, 2)}
        ctx.with_store(lambda store: service.page_rendered(store, req.episode_id, req.run_id, cuts, made))
        ctx.progress(1.0)
        return []

    def _draw(self, req: ComicPageRenderRequest, ctx: RunContext, image: dict, timing: dict):
        began = time.monotonic()
        [raw] = ctx.step("t2i.moss", image, (0.0, 0.8))
        timing["render"] += time.monotonic() - began
        why = upscale_seedvr2.missing(self.weights) if self.weights is not None else "this server has no SeedVR2 weights folder"
        source, up, notice = raw, None, None
        if why is None:
            began = time.monotonic()
            [up] = ctx.step("upscale.seedvr2", {**req.upscale, "source": raw, "batch_size": 1}, (0.8, 0.95))
            timing["upscale"] += time.monotonic() - began
            source = up
        else:
            notice = f"SeedVR2 cannot run ({why}): the page was resized to {req.scaled[0]} × {req.scaled[1]} instead"
        ids = ctx.step("comic.page_cut", {"source": source, "size": list(req.scaled), "boxes": [list(b) for b in req.cuts.values()]},
                       (0.95, 1.0))  # fmt: skip
        return dict(zip(req.cuts, ids, strict=True)), {"raw": raw, "upscaled": up, "notice": notice}


class ComicRender:
    name = "comic.render"
    Request = ComicRenderRequest

    def __init__(self, expander=None, tags_path: Path | None = None, settings: Settings | None = None,
                 score: Callable[[list[Path], dict], list] = scoring.score_images, tagger=None):
        self.expander, self.tags_path, self.settings, self.score = expander, tags_path, settings, score
        self.tagger = tagger  # plan 24: the identity check; None or not installed: no check

    def run(self, req: ComicRenderRequest, ctx: RunContext) -> list[Output]:
        start = time.monotonic()
        # More than one candidate is scored: the scorer's files are checked before any GPU work.
        model = self._scorer(req, ctx) if req.count > 1 and req.keep is None else None
        image, cont = req.image, req.continuation and req.continuation.model_dump()
        # A continuation is drawn from its source, or from the source cut to the panel's size.
        drawn = cont and (cont["crop_artifact_id"] or (None if cont["crop"] else cont["source"]))
        if cont and drawn is None and req.candidates:
            [drawn] = ctx.step("comic.crop", {"source": cont["source"], **cont["crop"]}, (0.0, 0.0))
            hashes = {c.index: service._hash(service.candidate_step(image, cont, drawn, c.seed)[1]) for c in req.candidates}
            ctx.with_store(lambda store: service.record_crop(store, req.episode_id, req.run_id, drawn, hashes))
        if req.expand is not None and req.candidates:
            [expanded], [origin] = anima_base.expand(self.expander, self.tags_path, image["prompt"], req.expand, 1, True, ctx)
            fin = prompts.finalise(expanded, req.colour_mode, "render", req.hint)  # locked tags that balanced, escaped tags; the hint last
            gone = {tags.normalise(t.replace("\\", "")) for t in fin.removed}  # not asked of the render either
            origin.requested = [t for t in origin.requested if t not in gone]
            image = {**image, "prompt": fin.positive}
            if req.renderer == "anima":  # the tag record an Anima image keeps; t2i.moss takes no origin
                image["origin"] = origin.model_dump()
            hashes = {c.index: service._hash(service.candidate_step(image, cont, drawn, c.seed, service.PIPELINE[req.renderer])[1])
                      for c in req.candidates}  # fmt: skip
            ctx.with_store(lambda store: service.record_expansion(store, req.episode_id, req.run_id, fin.positive, fin.removed, hashes))
        # The run and its planned steps were stored at submit (service.start_render); a job that
        # ends between a step's save and its record is recovered from them.
        share = DETAIL_SHARE if req.detail is not None else 1.0  # of the job's progress; the detail has the rest
        pipeline = service.PIPELINE[req.renderer]

        def render(todo: list[ToRender], span: tuple[float, float]) -> float:
            rendered, n, (lo, hi) = 0.0, len(todo), span
            for k, c in enumerate(todo):
                began = time.monotonic()
                try:
                    ids = ctx.step(*service.candidate_step(service.strengthened(image, c.strength), cont, drawn, c.seed, pipeline),
                                   (lo + (hi - lo) * k / n, lo + (hi - lo) * (k + 1) / n))  # fmt: skip
                except Cancelled:
                    raise
                except Exception as e:
                    why = str(e) or type(e).__name__
                    ctx.with_store(lambda store, c=c, why=why: service.candidate_failed(store, req.episode_id, req.run_id, c.index, why))
                    raise
                took = time.monotonic() - began
                rendered += took
                ctx.with_store(lambda store, c=c, ids=ids, took=took: service.candidate_rendered(store, req.episode_id, req.run_id, c.index, ids, took))
            return rendered

        timing = {"render": round(render(req.candidates, (0.0, share)), 2)}
        pool = self._identity(req, ctx, image, cont, drawn, render, timing, share)
        scores = error = None
        if pool is not None and len(pool) < 2:
            model = None  # one left: nothing to score between
            if not pool:
                error = "no candidate agreed with the leads' identity tags; keep one by hand"
        if model is not None:
            ctx.check_cancel()
            ctx.with_store(lambda store: service.record_phase(store, req.episode_id, req.run_id, "scoring"))
            files = ctx.with_store(lambda store: service.candidate_files(store, req.episode_id, req.run_id))
            if pool is not None:  # the identity check dropped the rest before scoring
                files = {i: f for i, f in files.items() if i in pool}
            began = time.monotonic()
            try:
                got = self.score([self.settings.data_dir / f for f in files.values()], model)
                scores = {i: s.model_dump() for i, s in zip(files, got, strict=True)}
            except scoring.ScoreError as e:
                error = str(e)
            timing["score"] = round(time.monotonic() - began, 2)
            ctx.check_cancel()
        picked = ctx.with_store(lambda store: service.select(store, req.episode_id, req.run_id, scores, error))
        # Only the kept candidate pays for a face detail; a panel without a face keeps its raw image.
        detail = None
        if picked is not None and req.detail is not None:
            ctx.with_store(lambda store: service.record_phase(store, req.episode_id, req.run_id, "detailing"))
            began = time.monotonic()
            request = {**req.detail, "prompt": req.detail["prompt"] or image["prompt"], "source": picked["raw"], "seed": picked["seed"]}
            ids = ctx.step("detail.face", request, (share, 1.0))
            timing["detail"] = round(time.monotonic() - began, 2)
            detail = {"status": "done" if ids else "no_faces", "artifact_id": ids[0] if ids else None, "seconds": timing["detail"]}
        timing["total"] = round(time.monotonic() - start, 2)
        ctx.with_store(lambda store: service.complete(store, req.episode_id, req.run_id, detail, timing))
        return []

    def _identity(self, req: ComicRenderRequest, ctx: RunContext, image: dict, cont, drawn, render, timing: dict,
                  share: float) -> set[int] | None:
        """Plan 24: every rendered candidate tagged and checked against its leads' identity tags; those
        under the threshold dropped. With none agreeing, a render drawing from references runs once more
        at strength + RETRY_STRENGTH, once a group (service.plan_retry); with none agreeing still, all are
        dropped and none is selected: the user keeps one by hand. Returns the indices left for scoring,
        or None when nothing was checked (no leads, no tagger, a keep run)."""
        if req.keep is not None or not req.identity or self.tagger is None or not self.tagger.available or self.tags_path is None:
            return None
        want = identity.tags_of(req.identity, image["prompt"], tags.load(self.tags_path), req.colour_mode == "monochrome")
        if not want:
            return None
        ctx.check_cancel()
        ctx.with_store(lambda store: service.record_phase(store, req.episode_id, req.run_id, "identity"))
        began, vocabulary, checked = time.monotonic(), self.tagger.vocabulary(), {}

        def check() -> None:
            # Between renders: the tagger on the GPU (1 s an image) rather than the CPU (13-17 s in
            # plan 24's live run); Anima comes back on the next render's or detail's get().
            ctx.engine.lend_if_cheap()
            files = ctx.with_store(lambda store: service.candidate_files(store, req.episode_id, req.run_id))
            for i, f in files.items():
                if i not in checked:
                    with Image.open(self.settings.data_dir / f) as im:
                        found = {t.name for t in self.tagger.tag(im.convert("RGB"))}
                    checked[i] = identity.check(want, found, vocabulary)

        check()
        if not any(identity.agrees(v) for v in checked.values()) and image.get("snapref"):
            strength = image["snapref"].get("strength", 0.0) + identity.RETRY_STRENGTH
            retry = ctx.with_store(lambda store: service.plan_retry(store, req.episode_id, req.run_id, image, cont, drawn,
                                                                     service.PIPELINE[req.renderer], strength))  # fmt: skip
            timing["identity"] = round(time.monotonic() - began, 2)
            ctx.with_store(lambda store: service.record_phase(store, req.episode_id, req.run_id, "rendering"))
            timing["render"] = round(timing["render"] + render([ToRender.model_validate(c) for c in retry], (share, share)), 2)
            began = time.monotonic()
            check()
        pool = {i for i, v in checked.items() if identity.agrees(v)}
        timing["identity"] = round(timing.get("identity", 0.0) + time.monotonic() - began, 2)
        ctx.with_store(lambda store: service.record_identity(store, req.episode_id, req.run_id, checked, sorted(set(checked) - pool)))
        return pool

    def _scorer(self, req: ComicRenderRequest, ctx: RunContext) -> dict:
        """The scorer's manifest (scoring.manifest); without it the run fails before any render."""
        try:
            if self.settings is None:
                raise scoring.ScoreError("this server has no data dir to find the scorer in")
            return scoring.manifest(self.settings)
        except scoring.ScoreError as e:
            error = str(e)
            ctx.with_store(lambda store: service.fail_run(store, req.episode_id, req.run_id, error))
            raise


class ComicBeatsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    episode_id: str
    run_id: str
    input_hash: str
    provider: Provider
    model: str | None  # checked against the allowlist at submit (script.BeatsInput)
    snapshot: dict  # script.snapshot: all the prompt is made from


class ComicBeats:
    name = "comic.beats"
    Request = ComicBeatsRequest
    stage = "beats"

    def __init__(self, expander):
        self.expander = expander

    def generate(self, req, model: str, ctx: RunContext):
        return script.generate_beats(self.expander, req.snapshot, req.provider, model, ctx.check_cancel)

    def meta(self, req) -> dict:
        return {}

    def run(self, req: ComicBeatsRequest, ctx: RunContext) -> list[Output]:
        model = req.model or self.expander.default_model(req.provider)
        local = req.provider == "local"
        try:
            if local:
                ctx.engine.offload()  # Anima waits in system RAM while the local model has the GPU
            doc, usage = self.generate(req, model, ctx)
        except ExpandError as e:
            # A transport failure or a refused answer: the run keeps the reason, the stored beats
            # stay; the user retries. Never another provider.
            error = str(e)
            ctx.with_store(lambda store: service.fail_run(store, req.episode_id, req.run_id, error))
            raise
        finally:
            if local:
                try:
                    self.expander.free_gpu()
                except ExpandError as e:
                    # The beats stand; the run says the GPU is still held, and the next GPU job
                    # asks again (ModelRegistry's before_gpu) and fails with the same reason.
                    log.warning("comic.beats: %s", e)
                    warning = str(e)
                    ctx.with_store(lambda store: service.warn_run(store, req.episode_id, req.run_id, warning))
        ctx.check_cancel()
        meta = {"provider": req.provider, "model": model, "calls": usage, **self.meta(req)}
        ctx.with_store(lambda store: service.complete_script(store, self.stage, req.episode_id, req.run_id, doc, meta))
        return []


class ComicPagesRequest(ComicBeatsRequest):
    page_ids: list[str]  # the episode's pages when it was queued: split page i keeps page i's id


class ComicPages(ComicBeats):
    """comic.pages: the script's second call (phase 6), accepted beats to a page split; run and
    stored exactly as comic.beats is."""

    name = "comic.pages"
    Request = ComicPagesRequest
    stage = "pages"

    def generate(self, req: ComicPagesRequest, model: str, ctx: RunContext):
        return script.generate_split(self.expander, req.snapshot, req.page_ids, req.provider, model, ctx.check_cancel)


class ComicPanelsRequest(ComicBeatsRequest):
    layout: list[dict]  # service.layout when it was queued: script panels keep those ids
    scene_ids: list[str]  # the episode's scenes then: script scene i keeps scene i's id
    context: int  # num_ctx for a local call (Settings.local_context)
    budget: dict  # script.budget: the worst case checked at submit, kept for measurement


class ComicPanels(ComicBeats):
    """comic.panels: the script's third call (phase 7), the accepted split to the whole episode's
    panel script in one answer (one repair); run and stored exactly as comic.beats is."""

    name = "comic.panels"
    Request = ComicPanelsRequest
    stage = "panels"

    def generate(self, req: ComicPanelsRequest, model: str, ctx: RunContext):
        return script.generate_panels(self.expander, req.snapshot, req.layout, req.scene_ids, req.provider, model,
                                      ctx.check_cancel, req.context if req.provider == "local" else None)  # fmt: skip

    def meta(self, req: ComicPanelsRequest) -> dict:
        return {"budget": req.budget}


class ComicLayoutRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    episode_id: str
    run_id: str
    questions: dict[str, dict]  # page id -> choice.question, built at submit (service.layout_questions)
    provider: Literal["jev", "mica"] = "jev"


class Chooser:
    """Where a layout job's questions go: `connect(provider, ctx, metrics)` is a context manager
    giving a TypeSafe client. Jev: the hosted API. Mica (phase 12): the GPU is cleared first
    (Anima to system RAM, Ollama unloaded), the helper started, and on the way out killed and the
    card seen released; `metrics` gets the helper's (mica.Helper.metrics) whatever happened."""

    def __init__(self, transport=None, settings: Settings | None = None, helper=None):
        self.transport, self.settings = transport, settings  # tests: an httpx2.MockTransport for Jev
        self.helper = helper or (lambda cancel: mica.Helper(self.settings, cancel))  # tests: a stub helper

    @contextlib.contextmanager
    def connect(self, provider: str, ctx: RunContext, metrics: dict):
        if provider == "jev":
            with choice.connect(self.transport) as client:
                yield client
            return
        ctx.engine.offload()
        if ctx.engine.before_gpu:
            ctx.engine.before_gpu()
        helper = self.helper(ctx.cancel)
        try:
            with helper, helper.client() as client:
                yield client
        finally:
            metrics |= helper.metrics


def _ask(client, q: dict, provider: str) -> dict:
    try:
        return choice.ask(client, q, provider)
    except choice.ChoiceError as e:
        return {"error": str(e)}


class ComicLayout(Chooser):
    """comic.layout (phase 11): each page's layout question asked of Jev, or of local Mica (phase
    12), in turn, each answer (or why there is none) stored as it comes. It runs in the queue like
    the script's calls: Jev holds no GPU, Mica holds it alone for the run."""

    name = "comic.layout"
    Request = ComicLayoutRequest

    def run(self, req: ComicLayoutRequest, ctx: RunContext) -> list[Output]:
        runtime: dict = {}
        try:
            with self.connect(req.provider, ctx, runtime) as client:
                for i, (page_id, q) in enumerate(req.questions.items()):
                    ctx.check_cancel()
                    result = _ask(client, q, req.provider)
                    ctx.check_cancel()  # cancelled while the provider answered: the answer is dropped
                    ctx.with_store(lambda store, p=page_id, r=result: service.complete_layout(store, req.episode_id, req.run_id, p, r))
                    ctx.progress((i + 1) / len(req.questions))
        except choice.ChoiceError as e:  # no key, or Mica could not start: nothing was asked
            error = str(e)
            ctx.with_store(lambda store: service.fail_run(store, req.episode_id, req.run_id, error))
            raise
        finally:
            if runtime:
                ctx.with_store(lambda store: service.record_runtime(store, req.episode_id, req.run_id, runtime))
        if not ctx.with_store(lambda store: service.finish_layout(store, req.episode_id, req.run_id)):
            raise choice.ChoiceError(f"{choice.PROVIDERS[req.provider][0]} answered no page")
        return []


class ComicCompareRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    comparison_id: str
    corpus_id: str


class ComicCompare(Chooser):
    """comic.compare (phase 12): the frozen corpus asked of Jev, then of local Mica, item by item,
    each provider's answers stored once it has been through the corpus. A failed item is kept as
    its error; cancel, a crash or a helper that cannot start ends the comparison failed (or,
    when Mica does not fit, retained_jev) with what was measured."""

    name = "comic.compare"
    Request = ComicCompareRequest

    def run(self, req: ComicCompareRequest, ctx: RunContext) -> list[Output]:
        items = choice.corpus(req.corpus_id)["items"]
        runtime: dict = {}
        try:
            for k, provider in enumerate(("jev", "mica")):
                answers = {}
                with self.connect(provider, ctx, runtime) as client:
                    for i, it in enumerate(items):
                        ctx.check_cancel()
                        answers[it["id"]] = _ask(client, it["question"], provider)
                        ctx.progress((k + (i + 1) / len(items)) / 2)
                ctx.check_cancel()  # cancelled during the pass's last answer or its close: not saved, no next pass
                ctx.with_store(lambda store, p=provider, a=answers: choice.record_answers(store, req.comparison_id, p, a))

            def complete(store):
                # On the event loop, where DELETE /jobs/{id} sets the flag: a cancel accepted
                # before this write fails the comparison, one after it finds it finished.
                ctx.check_cancel()
                choice.end_comparison(store, req.comparison_id, runtime)

            ctx.with_store(complete)
        except BaseException as e:
            why = "cancelled" if isinstance(e, Cancelled) else str(e) or type(e).__name__
            ctx.with_store(lambda store: choice.end_comparison(store, req.comparison_id, runtime, why))
            raise
        return []


class PoseSampleItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sample_id: str
    prompt: str
    seed: int = Field(ge=0, lt=2**32)
    ratio: str


class ComicPoseSamplesRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    benchmark_id: str
    items: list[PoseSampleItem] = Field(min_length=1, max_length=200)


class ComicPoseSamples:
    """comic.pose_samples (phase 15): each benchmark sample a t2i.anima step at the 1 MP default,
    landed on its sample once saved. A cancel or a crash leaves the rest without an image; asking
    again renders only those."""

    name = "comic.pose_samples"
    Request = ComicPoseSamplesRequest

    def run(self, req: ComicPoseSamplesRequest, ctx: RunContext) -> list[Output]:
        n = len(req.items)
        for i, it in enumerate(req.items):
            ctx.check_cancel()
            # ponytail: an image saved just before a crash is not landed; its sample renders again.
            [aid] = ctx.step("t2i.anima", {"prompt": it.prompt, "seed": it.seed, "ratios": [it.ratio], "megapixels": 1.0},
                             (i / n, (i + 1) / n))  # fmt: skip
            ctx.with_store(lambda store, s=it.sample_id, a=aid: pose_benchmark.record_sample(store, req.benchmark_id, s, a))
        return []


class ComicPoseCaptureRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    episode_id: str
    source: int  # an image the episode's renders made (poses.source_of, checked at submit)
    extract: dict  # control.extract's request: the benchmark's extractor on the source

    @model_validator(mode="after")
    def _step(self, info: ValidationInfo):
        self.extract = check_step(info, "control.extract", self.extract)
        return self


class ComicPoseCapture:
    """comic.pose_capture (phase 16): the pose library's extraction preview, a control.extract step
    with the benchmark's extractor, under a comic job (an episode asset, out of the gallery). Nothing
    is saved to the library here: the user corrects the points and saves them (poses.capture)."""

    name = "comic.pose_capture"
    Request = ComicPoseCaptureRequest

    def run(self, req: ComicPoseCaptureRequest, ctx: RunContext) -> list[Output]:
        ctx.step("control.extract", req.extract)
        return []


class ComicPoseBenchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    benchmark_id: str
    runs: dict[str, str]  # candidate id -> its PoseRun id, measured in this order


class ComicPoseBench:
    """comic.pose_bench (phase 15): each named candidate measured on the frozen benchmark, on the
    CPU (pose_benchmark.measure), its run stored as it ends. A candidate that fails is stored
    failed and the next goes on; a cancel stores the current one and the rest cancelled."""

    name = "comic.pose_bench"
    Request = ComicPoseBenchRequest

    def __init__(self, settings: Settings, readers=None):
        self.settings = settings
        self.readers = readers or pose_benchmark.READERS

    def run(self, req: ComicPoseBenchRequest, ctx: RunContext) -> list[Output]:
        ctx.with_store(lambda store: pose_benchmark.open_runs(store, req.benchmark_id, req.runs))  # refused before measuring
        frozen = ctx.with_store(lambda store: pose_benchmark.frozen_set(store, req.benchmark_id, self.settings.data_dir))
        order = list(req.runs.items())
        on = {"corpus_hash": frozen["corpus_hash"], "annotations_version": frozen["annotations_version"],
              "rule_version": pose_benchmark.RULE_VERSION}  # fmt: skip
        for k, (cid, rid) in enumerate(order):
            def progress(f, k=k):
                ctx.progress((k + f) / len(order))

            try:
                summary, samples = pose_benchmark.measure(cid, self.settings, frozen, progress, ctx.check_cancel, self.readers)
            except Cancelled:
                for c, r in order[k:]:
                    s = {"candidate": c, "status": "cancelled", **on}
                    ctx.with_store(lambda store, r=r, s=s: pose_benchmark.record_run(store, req.benchmark_id, r, s, {}))
                raise
            except Exception as e:  # one candidate's failure is its run's result
                log.exception("pose benchmark: %s failed", cid)
                summary, samples = {"candidate": cid, "status": "failed", "error": f"{type(e).__name__}: {e}", **on}, {}
            ctx.with_store(lambda store, r=rid, s=summary, p=samples: pose_benchmark.record_run(store, req.benchmark_id, r, s, p))
        return []
