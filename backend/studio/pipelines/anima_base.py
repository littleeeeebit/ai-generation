"""What every Anima pipeline shares: the request fields, and the run steps around sampling.

Sampling runs through studio.engine.sampling (ComfyUI-equivalent samplers and schedules) in
place of the shipped FlowMatchEulerDiscreteScheduler. Defaults follow the 2.9B model card
author's own pick: euler + sgm_uniform at the model's native shift 3.0.
"""

import contextlib
import logging
import math
import re
import secrets
from pathlib import Path
from typing import Annotated, Any, Literal

from PIL import Image
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PrivateAttr,
    StringConstraints,
    ValidationInfo,
    model_validator,
)

from studio.engine import lllite, lora, tags, timing
from studio.engine.llm import Expander, ExpandError, Variant, has_hangul
from studio.engine.registry import ANIMA
from studio.engine.sampling import SAMPLERS, SCHEDULERS, KSampler
from studio.pipelines.base import ArtifactRef, RunContext
from studio.pipelines.cast import CastMember, WithCharacters, sheet_tags
from studio.settings import MODELS, Provider

log = logging.getLogger(__name__)

# Recommended negative from the base Anima model card; the 2.9B card defers to base Anima prompting.
NEGATIVE = (
    "worst quality, low quality, score_1, score_2, score_3, artist name, blurry, jpeg artifacts, "
    "chromatic aberration"
)
MIN_SIDE, MAX_SIDE = 256, 2048
# The fraction of the steps CFG runs on; the rest run the conditional forward alone. The default is
# the speed quality gate's (docs/plans/speed/2-cfg-tail.md).
CFG_END = 0.6


def round16(x: float) -> int:
    return round(x / 16) * 16


class LoraRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    strength_model: float = Field(1.0, ge=-4.0, le=4.0)
    strength_te: float = Field(1.0, ge=-4.0, le=4.0, title="TE strength")
    _path: Path = PrivateAttr()

    @model_validator(mode="after")
    def _resolve(self, info: ValidationInfo):
        # The directory comes from the app's Settings through the validation context, never from
        # settings.load(): that would ignore an injected data dir. No context -> fail closed.
        loras_dir = (info.context or {}).get("loras_dir")
        if loras_dir is None:
            raise ValueError("LoRAs cannot be validated without loras_dir in the context")
        path = lora.resolve(loras_dir, self.name)
        found = lora.inspect(path, self.name)
        if not found.selectable:
            raise ValueError(f"LoRA {self.name!r}: {found.reason}")
        if found.family != "anima":
            raise ValueError(f"LoRA {self.name!r}: {found.family.capitalize()} LoRA라 Anima에 쓸 수 없음")
        self._path = path
        return self


def artifact(info: ValidationInfo, id: int, kind: str | tuple[str, ...], field: str) -> ArtifactRef:
    """The trust boundary for an artifact id in a request: it exists and is of this kind (one of
    these kinds). The lookup comes from the app's Store through the validation context; no
    context -> fail closed."""
    lookup = (info.context or {}).get("artifacts")
    if lookup is None:
        raise ValueError("artifacts cannot be validated without artifacts in the context")
    ref = lookup(id)
    if ref is None:
        raise ValueError(f"{field}: artifact #{id} not found")
    kinds = (kind,) if isinstance(kind, str) else kind
    if ref.kind not in kinds:
        raise ValueError(f"{field}: artifact #{id} is a {ref.kind}, not a {' or '.join(kinds)}")
    return ref


class SnapRef(BaseModel):
    """Comic plan 24: the character picture(s), through the selected SnapRef adapter (engine.snapref).
    Two pictures are stitched side by side, left to right as listed: two people, each drawn from
    their half, the prompt saying who stands where."""

    model_config = ConfigDict(extra="forbid")

    images: list[int] = Field(min_length=1, max_length=2, title="Pictures")
    strength: float = Field(0.0, ge=-3.0, le=3.0)  # attention to the reference, log scale; 0 = as trained
    mode: Literal["cs", "char"] = "cs"  # cs: character and style; char: character only
    megapixels: float = Field(1.0, ge=0.25, le=1.0, title="Megapixels")  # trained at <= 1 MP
    guidance: float | None = Field(None, ge=1.0, le=15.0)  # ref guidance (one extra pass a step); None: off
    in_uncond: bool = False  # the negative pass reads it too: weaker, closer to the prompt
    version: Literal["v1a", "v2a-pre2"] | None = None
    _images: list[ArtifactRef] = PrivateAttr()
    _adapter: Path | None = PrivateAttr(default=None)

    @model_validator(mode="after")
    def _pictures(self, info: ValidationInfo):
        self._images = [artifact(info, i, "image", "snapref") for i in self.images]
        if self.version is not None:
            models = (info.context or {}).get("models_dir")
            if models is None:
                raise ValueError("an explicit SnapRef version needs models_dir")
            self._adapter = Path(models) / "controlnet" / f"snapref-{self.version}" / f"snapref_{self.version.replace('-', '_')}.safetensors"
            if not self._adapter.is_file():
                raise ValueError(f"SnapRef {self.version} is missing at {self._adapter}")
        return self

    def apply(self, pipe, size):
        """Select a pinned adapter for this request without changing the backend's default."""
        from studio.engine import snapref

        path = self._adapter or pipe.studio_snapref.path
        if (self._adapter is None and not snapref.available(pipe)) or (self._adapter is not None and not path.is_file()):
            raise FileNotFoundError(f"{path} not found; run `python tools/fetch_models.py {path.parent.name}`")
        if self._adapter is None:
            return snapref.apply(pipe, self.reference(), size)
        return snapref.apply(pipe, self.reference(), size, path=self._adapter)

    def reference(self):
        """The engine's Reference, its pictures read now; one removed since validation fails the job."""
        from studio.engine import snapref

        pictures = []
        for ref in self._images:
            if not ref.path.is_file():
                raise FileNotFoundError(f"reference {ref.path.name} was removed after the job was queued")
            with Image.open(ref.path) as im:
                pictures.append(im.convert("RGB"))
        image = pictures[0] if len(pictures) == 1 else snapref.stitch(pictures)
        return snapref.Reference(image, self.strength, self.mode, self.megapixels, self.guidance, self.in_uncond)


# Pose defaults higher: its card calls it "noticeably weaker" than the others.
CONTROL_STRENGTH = {"pose": 1.5, "depth": 1.0, "any": 1.0}


class Control(BaseModel):
    """One composition control: the type's LLLite weight, steered by a control map."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["pose", "depth", "any"]
    map: int = Field(title="Map")
    # Absent: the type's default, filled in so the stored request says what ran.
    strength: float = Field(ge=0.0, le=2.0)
    start: float = Field(0.0, ge=0.0, le=1.0)  # percent of the schedule, as ComfyUI's node
    end: float = Field(1.0, ge=0.0, le=1.0)
    _map: ArtifactRef = PrivateAttr()

    @model_validator(mode="before")
    @classmethod
    def _default_strength(cls, data: Any) -> Any:
        if isinstance(data, dict) and data.get("strength") is None and data.get("type") in CONTROL_STRENGTH:
            data = {**data, "strength": CONTROL_STRENGTH[data["type"]]}
        return data

    @model_validator(mode="after")
    def _map_and_window(self, info: ValidationInfo):
        if self.start > self.end:
            raise ValueError(f"start {self.start} is after end {self.end}")
        self._map = artifact(info, self.map, "control", "map")
        return self


class Expand(BaseModel):
    """Expand the idea with an LLM before sampling, one variant per image."""

    model_config = ConfigDict(extra="forbid")

    idea: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
    provider: Provider = "gemini"  # the bar sends deepseek by default for images, gemini for video
    model: str | None = None  # None: the provider's default in Settings, resolved at run time

    @model_validator(mode="after")
    def _known_model(self):
        allowed = MODELS[self.provider]
        if self.model not in (None, *allowed):
            raise ValueError(f"{self.provider} model must be one of {', '.join(allowed)}")
        return self


class Origin(BaseModel):
    """What an expanded image's prompt came from. Written by the pipeline; ignored on input."""

    idea: str
    idea_en: str | None = None  # the English the expander read, when a translation ran
    kind: Literal["instruction", "description"] | None = None  # None: expanded before the kind existed
    provider: str
    model: str
    variant: int
    locked: str  # the prompt as typed, before expansion
    fixed: list[tuple[str, str]] = []
    repaired: list[tuple[str, str]] = []  # unknown tags the repair call matched to the dictionary
    dropped: list[tuple[str, str]] = []
    rare: list[tuple[str, int]] = []  # kept tags with under tags.FLOOR posts, and their posts
    # The kept general and character tags, normalised: what the tagger's adherence is read against
    requested: list[str] = []


def _own_fields_first(schema: dict, cls: type[BaseModel]) -> None:
    """A pipeline's own fields go right after the prompts, where the form draws its knobs first
    (t2i: ratios and megapixels, as before the base existed)."""
    props = schema.get("properties", {})
    own = [k for k in cls.model_fields if k not in AnimaRequest.model_fields and k in props]
    head = [k for k in ("prompt", "negative_prompt") if k in props]
    order = [*head, *own, *(k for k in props if k not in head and k not in own)]
    schema["properties"] = {k: props[k] for k in order}


class AnimaRequest(WithCharacters):
    model_config = ConfigDict(extra="forbid", json_schema_extra=_own_fields_first)
    family = "anima"

    # The locked tags. May be blank (or absent: the bar sends no blank strings) only with expand,
    # or with characters, whose tags join them at run time.
    prompt: str = ""
    negative_prompt: str = NEGATIVE
    loras: list[LoraRef] = Field([], max_length=8, title="LoRAs")
    controls: list[Control] = Field([], max_length=3, title="Controls")
    steps: int = Field(30, ge=1, le=100)
    cfg: float = Field(4.5, ge=1.0, le=15.0, title="CFG")
    # A request without the key ran CFG on every step (_legacy_cfg_end).
    cfg_end: float = Field(CFG_END, ge=0.5, le=1.0, title="CFG end")
    sampler: Literal[SAMPLERS] = "euler"
    scheduler: Literal[SCHEDULERS] = "sgm_uniform"
    shift: float = Field(3.0, ge=1.0, le=10.0)
    # Drawn at validation when absent, so the stored request always carries the seed that ran.
    seed: int = Field(default_factory=lambda: secrets.randbelow(2**32), ge=0, lt=2**32)
    batch: int = Field(1, ge=1, le=4)
    expand: Expand | None = None
    origin: Origin | None = None
    # ComfyUI's conditioning, timestep and weight syntax (studio.engine.parity). Only t2i also
    # runs engine 1, for requests stored before phase 4.
    engine: Literal[2] = 2

    @model_validator(mode="before")
    @classmethod
    def _legacy_cfg_end(cls, data: Any) -> Any:
        """No request stored before speed plan 2 carries `cfg_end`, and each must reproduce its
        image; the frontend sends every schema field, so a new request gets the default."""
        if isinstance(data, dict) and "cfg_end" not in data:
            data = {**data, "cfg_end": 1.0}
        return data

    @model_validator(mode="after")
    def _prompt_or_expand(self):
        if not self.prompt.strip() and self.expand is None and not self.characters:
            raise ValueError("prompt must not be blank unless expand is set or a character has tags")
        return self


class SourceRequest(AnimaRequest):
    """A request that redraws an image: the source and the working size derived from it."""

    source: int = Field(title="Source")
    megapixels: float | None = Field(None, ge=0.25, le=2.25, title="Megapixels")
    _source: ArtifactRef = PrivateAttr()

    @model_validator(mode="after")
    def _source_exists(self, info: ValidationInfo):
        self._source = artifact(info, self.source, "image", "source")
        return self

    def size(self) -> tuple[int, int]:
        """The source's size, scaled to `megapixels` when given, rounded to 16 within 256–2048."""
        w, h = self._source.width, self._source.height
        if self.megapixels is not None:
            k = math.sqrt(self.megapixels * 1024**2 / (w * h))
            w, h = w * k, h * k
        return tuple(min(max(round16(s), MIN_SIDE), MAX_SIDE) for s in (w, h))


# A caption's sentences, and the end of its first clause.
SENTENCE = re.compile(r"(?<=[.!?])\s+")
CLAUSE = re.compile(r"[.!?;:,]|\s[-–—]\s")


def caption(v: Variant) -> str:
    """An instruction ("draw her in a random outfit") describes no scene: at most its first
    clause. A description: its first three sentences."""
    text = v.caption.strip()
    if v.kind == "instruction":
        head = CLAUSE.split(text, maxsplit=1)[0].strip()
        return f"{head}." if head else ""
    return " ".join(SENTENCE.split(text)[:3])


def blocks(d: tags.Dictionary, v: Variant, sheets: list[tuple[list[str], list[str]]]) -> list[list[str]]:
    """The variant's tags in Anima's order: the count tags, each subject's block (character,
    series, appearance, clothing, expression and pose), then composition, setting and lighting.
    A sheet's identity tags (`sheets`: identity, the rest per character) lead its subject's
    character, series and appearance; a sheet goes to the subject naming its character, else to
    the first one no sheet has claimed, else to a block of its own. Its clothing, pose and setting
    appear only where the model kept them."""
    def norm(t: str) -> str:
        return tags.normalise(t.replace("\\", ""))

    subjects = [[list(slot) for slot in s.slots()] for s in v.subjects]
    claimed: set[int] = set()
    for who, _ in sheets:
        names = {norm(t) for t in who if d.types.get(norm(t)) == tags.CHARACTER}
        i = next((i for i, s in enumerate(v.subjects) if i not in claimed and s.character and norm(s.character) in names),
                 next((i for i in range(len(subjects)) if i not in claimed), None))
        if i is None:
            subjects.append([[], [], [], [], []])
            i = len(subjects) - 1
        claimed.add(i)
        kinds = [d.types.get(norm(t)) for t in who]
        slot = subjects[i]
        slot[0][:0] = [t for t, k in zip(who, kinds) if k == tags.CHARACTER]
        slot[1][:0] = [t for t, k in zip(who, kinds) if k == tags.COPYRIGHT]
        slot[2][:0] = [t for t, k in zip(who, kinds) if k not in (tags.CHARACTER, tags.COPYRIGHT)]
    return [tags.counts([s.count for s in v.subjects]), *([t for slot in s for t in slot] for s in subjects),
            [*v.composition, *v.setting, *v.lighting]]


def expand(expander: Expander | None, tags_path: Path | None, locked: str, e: Expand, n: int, escape: bool,
           ctx: RunContext, cast: list[CastMember] = ()) -> tuple[list[str], list[Origin]]:
    """`n` prompts expanded from `e`'s idea after the `locked` tags, each with its origin; `escape`:
    engine 2's weight syntax; `cast`: the selected characters, whose sheets the expander reads as
    context. Also the comic render's (phase 8), which filters the result again."""
    if expander is None or tags_path is None:
        raise ExpandError("prompt expansion is not configured in this server")
    d = tags.load(tags_path)  # before any LLM call: a missing dictionary costs nothing
    model = e.model or expander.default_model(e.provider)
    idea_en = english(expander, e.idea, e.provider)
    sheets = [sheet_tags(m.tags, lambda t: d.types.get(tags.normalise(t.replace("\\", "")))) for m in cast]
    own = [t for who, wear in sheets for t in who + wear]
    if e.provider == "local":
        ctx.engine.offload()
    # ponytail: expansion blocks the GPU worker (~2–5 s via API); overlap it with the previous job's sampling if the wait shows.
    variants = expander.expand(locked, idea_en or e.idea, n, e.provider, model,
                               [(m.name, who, wear) for m, (who, wear) in zip(cast, sheets)])
    ctx.check_cancel()
    mine = {tags.normalise(t.replace("\\", "")) for t in own}
    written = [t for v in variants for t in v.tags() if tags.normalise(t) not in mine]
    repairs, offers = {}, tags.offers(d, written)
    try:  # the image no longer depends on it: a failed repair call only drops the unknown tags
        if offers:
            repairs, _ = expander.repair(idea_en or e.idea, offers, e.provider, model)
    except ExpandError as err:
        log.warning("tag repair skipped: %s", err)
    ctx.check_cancel()
    prompts, origins = [], []
    for i, v in enumerate(variants):
        prompt, c = tags.assemble(d, locked, v.rating, blocks(d, v, sheets), caption(v), escape=escape,
                                  repairs=repairs, own=own)
        prompts.append(prompt)
        origins.append(
            Origin(idea=e.idea, idea_en=idea_en, kind=v.kind, provider=e.provider, model=model, variant=i,
                   locked=locked, fixed=c.fixed, repaired=c.repaired, dropped=c.dropped, rare=c.rare,
                   requested=list(dict.fromkeys(tags.normalise(t) for k in (tags.GENERAL, tags.CHARACTER)
                                                for t in c.by_type.get(k, []))))
        )
    return prompts, origins


def english(expander: Expander, idea: str, provider: str) -> str | None:
    """A Korean idea in English, for every provider: the expander's slots hold up better on it.
    None for an English idea, and for a hosted expander when the translation fails (a silent
    block of an explicit idea): it reads Korean, so it expands the idea as written. The local
    model does not, so its job fails with the reason."""
    if not has_hangul(idea):
        return None
    try:
        return expander.translate(idea)
    except ExpandError:
        if provider == "local":
            raise
        # Not the error itself: a lost quoted line names part of the idea, which logs never carry
        log.warning("translation failed; %s reads the idea as written", provider)
        return None


class AnimaPipeline:
    """The run steps every Anima pipeline takes around its own sampling."""

    def __init__(
        self,
        expander: Expander | None = None,
        tags_path: Path | None = None,
        control_weights: dict[str, Path] | None = None,  # control type -> LLLite file
    ):
        self.expander, self.tags_path = expander, tags_path
        self.control_weights = control_weights or {}

    def expand(self, req: AnimaRequest, ctx: RunContext) -> tuple[list[str], list[Origin | None]]:
        """One prompt (and origin) per image. Runs before Anima is fetched: a local model gets the
        GPU while Anima waits in system RAM, and the get() in model() moves Anima back."""
        if req.expand is None:
            return [req.prompt] * req.batch, [req.origin] * req.batch
        return expand(self.expander, self.tags_path, req.prompt, req.expand, req.batch, req.engine == 2, ctx, req.cast)

    def model(self, req: AnimaRequest, ctx: RunContext):
        """Anima on the GPU with this request's CFG, the step it ends at, and LoRAs."""
        # Moves Anima back to the GPU after a local expansion, merged LoRAs and all.
        pipe = ctx.engine.get(ANIMA)
        pipe.guider.guidance_scale = req.cfg
        # diffusers' own CFG stop: from step int(cfg_end * steps) on, one conditional forward a step.
        pipe.guider._stop = req.cfg_end
        for ref in req.loras:
            if not ref._path.is_file():
                raise lora.LoraError(f"LoRA {ref.name!r} was removed after the job was queued")
        lora.apply(
            pipe,
            [lora.Patch(r._path, r.name, r.strength_model, r.strength_te) for r in req.loras],
        )
        return pipe

    def controls(
        self,
        req: AnimaRequest,
        size: tuple[int, int],
        region: tuple[float, float, float, float] = (0.0, 0.0, 1.0, 1.0),
    ) -> list[lllite.Control]:
        """The request's controls for sampling at `size`. Each map is cut to `region` (fractions
        of the image: a face detail's crop) and resized as kohya's node does: bicubic, clamped."""
        import torch.nn.functional as F

        out = []
        for c in req.controls:
            weight = self.control_weights.get(c.type)
            if weight is None or not weight.is_file():
                raise FileNotFoundError(
                    f"{c.type} control weight not found at {weight}; "
                    f"run `python tools/fetch_models.py lllite-{c.type}`"
                )
            if not c._map.path.is_file():
                raise FileNotFoundError(f"control map #{c.map} was removed after the job was queued")
            with Image.open(c._map.path) as im:
                im = im.convert("RGB")
            x0, y0, x1, y1 = region
            im = im.crop((round(x0 * im.width), round(y0 * im.height), round(x1 * im.width), round(y1 * im.height)))
            t = to_tensor(im)
            if im.size != size:
                t = F.interpolate(t, size=(size[1], size[0]), mode="bicubic", align_corners=False).clamp(0, 1)
            out.append(lllite.Control(weight, t, None, c.strength, c.start, c.end))
        return out

    def sampler(
        self, req: AnimaRequest, seed: int, span: tuple[float, float], ctx: RunContext, **kw
    ) -> KSampler:
        """A sampler whose steps report progress across `span` of the job. Modular pipelines have
        no step callback; the sampler's step is the progress and cancel hook, once per step."""
        import torch

        lo, hi = span

        def on_step(i: int, n: int) -> None:
            ctx.progress(lo + (hi - lo) * i / n)
            ctx.check_cancel()

        return KSampler(
            req.sampler,
            req.scheduler,
            req.shift,
            torch.Generator("cpu").manual_seed(seed),
            on_step,
            **kw,
        )

    def sample(
        self,
        pipe,
        req: AnimaRequest,
        ctx: RunContext,
        *,
        prompt: str,
        seed: int,
        size: tuple[int, int],
        span: tuple[float, float],
        latents=None,  # a source's, for i2i: sampling starts from it noised to `denoise`
        denoise: float = 1.0,
        reference: SnapRef | None = None,  # plan 24
    ):
        """One image on the text-to-image path, with the request's controls and reference on while
        it runs. Ref guidance needs every step's CFG and its own extra pass, so it runs with no step
        cache and no CFG tail; the job's timings say so."""
        import torch

        from studio.engine import snapref, step_cache  # diffusers' hooks: loaded with the model, not at import

        ks = self.sampler(req, seed, span, ctx, denoise=denoise)
        pipe.scheduler = ks
        start = {} if latents is None else {"latents": ks.start(latents, noise(seed, latents), req.steps)}
        controls = self.controls(req, size)
        if controls:
            lllite.apply(pipe, controls, req.shift)
        # The step cache skips only on the trajectory it was calibrated on (engine.step_cache).
        cached = step_cache.eligible(req.sampler, req.scheduler, req.shift, req.steps, denoise)
        stop = pipe.guider._stop if reference is not None else None
        try:
            if reference is not None:
                reference.apply(pipe, size)
                if reference.guidance is not None:
                    if cached:
                        timing.note("참고 유도: 스텝 캐시 끔")
                    if stop < 1.0:
                        timing.note(f"참고 유도: CFG를 모든 스텝에 씀 (cfg_end {stop:g} 끔)")
                    cached, pipe.guider._stop = False, 1.0
            with step_cache.active(pipe, req.steps) if cached else contextlib.nullcontext():
                return pipe(
                    prompt=prompt,
                    negative_prompt=req.negative_prompt,
                    width=size[0],
                    height=size[1],
                    num_inference_steps=req.steps,
                    generator=torch.Generator("cpu").manual_seed(seed),
                    engine=req.engine,
                    output="images",
                    **start,
                )[0]
        finally:
            if controls:
                lllite.clear(pipe)
            if reference is not None:
                snapref.clear(pipe)
                pipe.guider._stop = stop


def source_image(req: SourceRequest, size: tuple[int, int] | None = None) -> Image.Image:
    """The source, at `size` (Lanczos) when given; a source gone since validation fails the job."""
    path = req._source.path
    if not path.is_file():
        raise FileNotFoundError(f"source #{req.source} was removed after the job was queued")
    with Image.open(path) as im:
        im = im.convert("RGB")
        return im if size is None or im.size == size else im.resize(size, Image.Resampling.LANCZOS)


def params(req: AnimaRequest, seed: int, prompt: str, origin) -> dict:
    """The assembled prompt and no expand: copying these back reproduces the image without
    calling an LLM."""
    update = {"seed": seed, "batch": 1, "prompt": prompt, "expand": None, "origin": origin}
    return req.model_copy(update=update).model_dump()


# --- images in and out of latent space --------------------------------------------------------


def to_tensor(image) -> Any:
    """PIL RGB or L -> (1, C, H, W) float32 in [0, 1]."""
    import numpy as np
    import torch

    a = torch.from_numpy(np.asarray(image, dtype=np.float32) / 255.0)
    return (a[None] if a.ndim == 2 else a.permute(2, 0, 1))[None]


def encode(pipe, image) -> Any:
    """PIL RGB -> normalised latents (1, 16, 1, H/8, W/8), float32: the VAE's mean, as ComfyUI's
    VAEEncode, then diffusers' latents mean/std, which phase 4 matched to ComfyUI's.

    Under no_grad: the VAE's parameters require grad, so without it the latents carry the
    encoder's autograd graph (18 GiB at 1024², measured), kept alive by the sampler afterwards."""
    import torch
    from diffusers.modular_pipelines.anima.encoders import encode_vae_image

    with torch.no_grad(), timing.phase("VAE encode"):
        return encode_vae_image(
            to_tensor(image) * 2 - 1,
            pipe.vae,
            None,
            pipe.vae.device,
            pipe.vae.dtype,
            pipe.vae.config.z_dim,
        ).float()


def noise(seed: int, like) -> Any:
    """The initial noise as t2i draws it and ComfyUI's prepare_noise: CPU float32, seeded."""
    import torch

    return torch.randn(
        like.shape, generator=torch.Generator("cpu").manual_seed(seed), dtype=torch.float32
    ).to(like.device)
