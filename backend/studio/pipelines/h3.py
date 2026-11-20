"""*.h3: MiniMax H3 clips with sound, in four modes on one request base.

- i2va.h3: from a first frame (diffusers' fl2va workflow with the image only)
- fl2va.h3: between a first and a last frame
- t2va.h3: from text, on a ratio
- ref2va.h3: from 1–9 reference images, in order, on a ratio

Defaults are the DaSiWa card's turbo settings: euler (diffusers' MiniMaxH3Scheduler, as shipped),
4 steps, video shift 8, audio shift 4, the turbo LoRA at 1.0, ≈ 0.4 MP, 5 s at 24 fps. The
checkpoint is guidance-distilled: one forward per step, no negative prompt.
"""

import logging
import math
import os
import secrets
from collections.abc import Iterator
from pathlib import Path
from typing import Annotated, ClassVar

from PIL import Image, ImageOps
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PrivateAttr,
    StringConstraints,
    ValidationInfo,
    model_validator,
)

from studio import storage
from studio.engine import lora, timing
from studio.engine import tagger as tagger_mod
from studio.engine.h3 import CANVAS_MAX_PIXELS as MAX_PIXELS
from studio.engine.h3 import CANVAS_MULTIPLE as MULTIPLE
from studio.engine.h3 import FPS, H3
from studio.engine.llm import Expander, ExpandError, has_hangul
from studio.pipelines import anima_base as base
from studio.pipelines.base import ArtifactRef, Cancelled, Output, RunContext
from studio.pipelines.cast import WithCharacters
from studio.pipelines.i2v_wan22 import VideoOrigin, _stored_prompt
from studio.pipelines.t2i_anima import RATIO

log = logging.getLogger(__name__)

MAX_ASPECT = 4.0  # the ratios the checkpoint was trained over: 1:4 to 4:1
MAX_REFERENCES = 9
# The largest latent_size this 10 GB card samples (phase 9): 2.78 (0.4 MP × 14 s) reserved 6.9 GiB
# and 2.58 (1.03 MP × 5 s) 6.9 GiB; 4.17 (0.6 MP × 14 s) needed 8.8 GiB and the driver spilled it
# into system RAM at 3× the step time, no-fallback setting or not. The video decode is tiled, so
# its peak (6.5 GiB) does not grow with the size.
MAX_LATENT = 3.0
# Share of the job's progress per stage.
SPANS = {"encode": (0.0, 0.08), "sample": (0.08, 0.85), "decode": (0.85, 0.98), "audio": (0.98, 1.0)}


def frames(seconds: int) -> int:
    """Frames at 24 fps, snapped up to the next 17n + 5 the video VAE takes (5 s → 124)."""
    n = seconds * FPS
    while n % 17 != 5:
        n += 1
    return n


def latent_size(megapixels: float, frames: int, references: int = 0) -> float:
    """The sequence sampling holds, relative to 0.4 MP × 5 s (124 frames, 31 latent frames); a
    reference is one more latent frame at most the clip's area. The frontend's h3Size mirrors it."""
    return megapixels / 0.4 * (frames / 4 + references) / 31


def canvas(aw: float, ah: float, megapixels: float) -> tuple[int, int]:
    """(w, h) of ratio aw:ah at about `megapixels`, sides multiples of 32, at most the model's
    canvas_max_pixels."""
    ratio = aw / ah
    if not 1 / MAX_ASPECT <= ratio <= MAX_ASPECT:
        raise ValueError(f"ratio {aw}:{ah} is outside 1:4 – 4:1")
    area = min(megapixels * 1e6, MAX_PIXELS)
    w, h = (max(MULTIPLE, round(s / MULTIPLE) * MULTIPLE) for s in (math.sqrt(area * ratio), math.sqrt(area / ratio)))
    while w * h > MAX_PIXELS:  # rounding up may pass the cap: shave the longer side
        if w >= h:
            w -= MULTIPLE
        else:
            h -= MULTIPLE
    return w, h


def ref_size(w: int, h: int, area: int) -> tuple[int, int]:
    """A reference image's size: scaled down only, to at most the clip's pixel area, sides
    rounded to 32 (ComfyUI's "match" option). diffusers' 2048 short edge would put ~7 k rows per
    reference into the sequence."""
    k = min(1.0, math.sqrt(area / (w * h)))
    return tuple(max(MULTIPLE, round(s * k / MULTIPLE) * MULTIPLE) for s in (w, h))


class H3LoraRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    strength: float = Field(1.0, ge=-4.0, le=4.0)
    _path: Path = PrivateAttr()

    @model_validator(mode="after")
    def _resolve(self, info: ValidationInfo):
        loras_dir = (info.context or {}).get("loras_dir")
        if loras_dir is None:
            raise ValueError("LoRAs cannot be validated without loras_dir in the context")
        path = lora.resolve(loras_dir, self.name)
        found = lora.inspect(path, self.name)
        if not found.selectable:
            raise ValueError(f"LoRA {self.name!r}: {found.reason}")
        if found.family != "h3":
            raise ValueError(f"LoRA {self.name!r}: {found.family.capitalize()} LoRA라 H3에 쓸 수 없음")
        self._path = path
        return self


class H3Request(WithCharacters):
    family = "h3"

    # What happens, what is heard, and the dialogue in double quotes. Blank only with expand (or
    # characters, whose tags are then the prompt); with both, the typed text comes first.
    prompt: str = ""
    megapixels: float = Field(0.4, ge=0.2, le=1.03, title="Megapixels")
    seconds: int = Field(5, ge=5, le=14, title="Seconds")
    steps: int = Field(4, ge=1, le=40)
    turbo: bool = Field(True, title="Turbo")  # the turbo multistep LoRA, from models/diffusion_models/minimax-h3
    turbo_strength: float = Field(1.0, ge=0.0, le=2.0, title="Turbo strength")
    video_shift: float = Field(8.0, ge=1.0, le=20.0, title="Video shift")
    audio_shift: float = Field(4.0, ge=1.0, le=20.0, title="Audio shift")
    loras: list[H3LoraRef] = Field([], max_length=4, title="LoRAs")
    mute: bool = Field(False, title="Mute")  # no audio decode; the file has no audio stream
    expand: base.Expand | None = None
    origin: VideoOrigin | None = None
    seed: int = Field(default_factory=lambda: secrets.randbelow(2**32), ge=0, lt=2**32)

    @model_validator(mode="after")
    def _prompt(self):
        if not self.prompt.strip() and self.expand is None and not self.characters:
            raise ValueError("prompt must not be blank unless expand is set or a character has tags")
        return self

    @model_validator(mode="after")
    def _fits(self):
        k = latent_size(self.megapixels, self.frames, len(getattr(self, "references", ())))
        if k > MAX_LATENT:
            raise ValueError(
                f"{self.megapixels} MP × {self.seconds} s is {k:.1f}× the 0.4 MP × 5 s clip; the 10 GB card "
                f"fits up to {MAX_LATENT:.1f}×: lower the megapixels or the seconds"
            )
        return self

    @property
    def frames(self) -> int:
        return frames(self.seconds)

    # Per mode: the canvas, the input images at their sizes, the keyframe anchors (None: the
    # images are references), and the artifacts the clip is made from.
    def size(self) -> tuple[int, int]:
        raise NotImplementedError

    def images(self, size: tuple[int, int]) -> list[Image.Image]:
        return []

    anchors: ClassVar[tuple[str, ...] | None] = ()

    def parents(self) -> list[int]:
        return []


def _open(ref: ArtifactRef, id: int) -> Image.Image:
    if not ref.path.is_file():
        raise FileNotFoundError(f"image #{id} was removed after the job was queued")
    with Image.open(ref.path) as im:
        return im.convert("RGB")


def _cover(im: Image.Image, size: tuple[int, int]) -> Image.Image:
    """diffusers' follower keyframe: scaled to cover, centre-cropped with its own rounding."""
    w, h = size
    scale = max(w / im.width, h / im.height)
    rw, rh = max(w, round(im.width * scale)), max(h, round(im.height * scale))
    left, top = max(0, (rw - w) // 2), max(0, (rh - h) // 2)
    return im.resize((rw, rh), Image.Resampling.LANCZOS).crop((left, top, left + w, top + h))


class I2VARequest(H3Request):
    source: int = Field(title="First frame")
    _source: ArtifactRef = PrivateAttr()
    anchors: ClassVar[tuple[str, ...] | None] = ("first",)

    @model_validator(mode="after")
    def _inputs(self, info: ValidationInfo):
        self._source = base.artifact(info, self.source, "image", "source")
        self.size()  # the ratio must be one the model takes
        return self

    def size(self) -> tuple[int, int]:
        return canvas(self._source.width, self._source.height, self.megapixels)

    def images(self, size):
        # The first keyframe is stretched onto the canvas (its ratio is the canvas's, rounded).
        return [_open(self._source, self.source).resize(size, Image.Resampling.LANCZOS)]

    def parents(self) -> list[int]:
        return [self.source]


class FL2VARequest(I2VARequest):
    last: int = Field(title="Last frame")
    _last: ArtifactRef = PrivateAttr()
    anchors: ClassVar[tuple[str, ...] | None] = ("first", "last")

    @model_validator(mode="after")
    def _last_frame(self, info: ValidationInfo):
        self._last = base.artifact(info, self.last, "image", "last")
        return self

    def images(self, size):
        return [*super().images(size), _cover(_open(self._last, self.last), size)]

    def parents(self) -> list[int]:
        return [self.source, self.last]


class T2VARequest(H3Request):
    ratio: Annotated[str, StringConstraints(pattern=RATIO)] = Field("16:9", title="Ratio")

    @model_validator(mode="after")
    def _ratio(self):
        self.size()
        return self

    def size(self) -> tuple[int, int]:
        return canvas(*map(int, self.ratio.split(":")), self.megapixels)


class Ref2VARequest(T2VARequest):
    # In the order the prompt calls them: the first reference, the second, … Characters' come
    # first at run time; at least one from either.
    references: list[int] = Field([], max_length=MAX_REFERENCES, title="References")
    _refs: list[ArtifactRef] = PrivateAttr()
    anchors: ClassVar[tuple[str, ...] | None] = None

    @model_validator(mode="after")
    def _references(self, info: ValidationInfo):
        if not self.references and not self.characters:
            raise ValueError("references: give at least one, or a character with references")
        self._refs = [base.artifact(info, r, "image", f"references[{i}]") for i, r in enumerate(self.references)]
        for i, ref in enumerate(self._refs):
            if max(ref.width, ref.height) > MAX_ASPECT * min(ref.width, ref.height):
                raise ValueError(f"references[{i}]: {ref.width}×{ref.height} is outside 1:4 – 4:1")
        return self

    def images(self, size):
        area = size[0] * size[1]
        out = []
        for ref, id in zip(self._refs, self.references):
            im = _open(ref, id)
            target = ref_size(im.width, im.height, area)
            out.append(im if im.size == target else im.resize(target, Image.Resampling.LANCZOS))
        return out

    def parents(self) -> list[int]:
        return list(dict.fromkeys(self.references))  # an image given twice is one parent


class H3Base:
    Request = H3Request
    mode = ""  # the prompt writer's view: i2va, fl2va, t2va, ref2va

    def __init__(self, expander: Expander | None = None, tagger: tagger_mod.Tagger | None = None):
        self.expander, self.tagger = expander, tagger

    def write_prompt(self, req: H3Request, ctx: RunContext, images: list) -> tuple[str, VideoOrigin | None]:
        """The prompt that runs, and its origin; as i2v.wan22, in H3's style (sound and quoted
        dialogue kept verbatim). Runs before H3 is fetched."""
        e = req.expand
        if e is None:
            return req.prompt, req.origin
        if self.expander is None:
            raise ExpandError("prompt expansion is not configured in this server")
        model = e.model or self.expander.default_model(e.provider)
        local = e.provider == "local"
        idea_en = self.expander.translate(e.idea) if local and has_hangul(e.idea) else None
        first = images[0] if images and req.anchors else None  # a keyframe; references are not a frame
        tags = None
        if first is not None and self.tagger is not None and self.tagger.available:
            ctx.engine.lend_if_cheap()  # before H3's get(), which drops Anima anyway
            tags = tagger_mod.to_prompt(self.tagger.tag(first))
        source = _stored_prompt(req._source.path) if first is not None else None
        if local:
            ctx.engine.offload()
        refs = len(images) if req.anchors is None else 0
        written = self.expander.video_prompt(
            "h3", source, tags, idea_en or e.idea, e.provider, model, references=refs, subject=req.subject()
        )
        ctx.check_cancel()
        locked = req.prompt.strip()
        origin = VideoOrigin(idea=e.idea, idea_en=idea_en, provider=e.provider, model=model, locked=locked)
        return f"{locked} {written}".strip(), origin

    def run(self, req: H3Request, ctx: RunContext) -> Iterator[Output]:
        size = req.size()
        images = req.images(size)
        prompt, origin = self.write_prompt(req, ctx, images)
        models = ctx.engine.get(H3)
        _vram("start")
        try:
            video, audio = self._generate(req, ctx, models, prompt, images, size)
        finally:
            models.release()  # done, failed or cancelled: no RAM stays pinned until the next clip
            _vram("end")
        out = ctx.scratch / "h3.mp4"
        storage.write_video(video, out, FPS, audio, None if audio is None else models.rate)
        ctx.check_cancel()
        params = req.model_copy(update={"prompt": prompt, "expand": None, "origin": origin}).model_dump()
        yield Output(file=out, kind="video", seed=req.seed, params=params, parents=req.parents())

    def _generate(self, req: H3Request, ctx: RunContext, models, prompt: str, images: list, size):
        """LoRAs, the encoder, the conditioning latents, the loop and both decodes: (frames as
        uint8 (F, H, W, 3), a (2, samples) waveform or None when muted)."""
        from studio.engine import h3
        from studio.engine.wan import on_gpu

        progress = _spans(ctx)
        patches = [lora.H3Patch(models.folder / h3.TURBO, "turbo", req.turbo_strength)] if req.turbo else []
        for ref in req.loras:
            if not ref._path.is_file():
                raise lora.LoraError(f"LoRA {ref.name!r} was removed after the job was queued")
            patches.append(lora.H3Patch(ref._path, ref.name, ref.strength))
        with timing.phase("LoRA merge"):
            lora.h3_apply(models.transformer, models.studio_lora, patches)

        with timing.phase("text encode"):  # the encoder streams from disk per job
            ids, tags, vision = h3.presentation(models.tokenizer, models.processor, prompt, images)
            embeds = h3.encode(models.folder, models.processor, ids, vision)
        ctx.check_cancel()
        with timing.phase("VAE encode"), on_gpu(models.vae):
            conds = [h3.encode_image(models.vae, im) for im in images]
        progress("encode", 1.0)
        _vram("encoded")
        ctx.check_cancel()

        def on_step(i: int, n: int) -> None:
            timing.step()
            progress("sample", i / n)
            ctx.check_cancel()

        # Checked before every block too: a step that spills past the card's VRAM (14 s at 0.4 MP
        # took over 18 min for one) must still stop within a block of Cancel.
        hooks = [b.register_forward_pre_hook(lambda *_: ctx.check_cancel()) for b in models.transformer.transformer_blocks]
        try:
            with timing.phase("sampling"):
                rows, audio_rows = h3.sample(
                    models.transformer, embeds, tags, conds, req.anchors, req.frames, size, req.steps,
                    req.video_shift, req.audio_shift, req.seed, on_step,
                )  # fmt: skip
        finally:
            for h in hooks:
                h.remove()
        del embeds
        _vram("sampled")

        def on_tile(i: int, n: int) -> None:
            progress("decode", i / n)
            if ctx.cancel.is_set():
                raise Cancelled

        with timing.phase("VAE decode"):
            video = h3.decode_video(models.vae, rows, req.frames, size, on_tile)
        _vram("decoded")
        with timing.phase("audio decode"):
            audio = None if req.mute else h3.decode_audio(models.audio_vae, audio_rows, req.frames).numpy()
        progress("audio", 1.0)
        return video, audio


def _vram(when: str) -> None:
    """One log line per job phase: what torch holds on the card, and the peak since the previous
    line (the peak on "start" is whatever ran before the job). Spilling past the 10 GB card slows
    a step 40× (phase 9), so the phase that peaks is the one to shrink."""
    import torch

    if not torch.cuda.is_available():
        return
    gib = 1024**3
    log.info("h3 %s: allocated %.2f GiB, reserved %.2f GiB, peak %.2f GiB", when,
             torch.cuda.memory_allocated() / gib, torch.cuda.memory_reserved() / gib,
             torch.cuda.max_memory_allocated() / gib)  # fmt: skip
    timing.reset_peak()
    trace = os.environ.get("STUDIO_H3_MEMTRACE")  # diagnosis: the sampling phase's allocations
    if trace and when == "encoded":
        torch.cuda.memory._record_memory_history(max_entries=200_000)
    elif trace and when == "sampled":
        torch.cuda.memory._dump_snapshot(trace)
        torch.cuda.memory._record_memory_history(enabled=None)


def _spans(ctx: RunContext):
    def progress(stage: str, p: float) -> None:
        lo, hi = SPANS[stage]
        ctx.progress(lo + (hi - lo) * p)

    return progress


class I2VAH3(H3Base):
    name = "i2va.h3"
    Request = I2VARequest


class FL2VAH3(H3Base):
    name = "fl2va.h3"
    Request = FL2VARequest


class T2VAH3(H3Base):
    name = "t2va.h3"
    Request = T2VARequest


class Ref2VAH3(H3Base):
    name = "ref2va.h3"
    Request = Ref2VARequest
