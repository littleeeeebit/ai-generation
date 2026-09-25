"""t2i.anima: text to image on Anima-2.9B.

Sampling runs through studio.engine.sampling (ComfyUI-equivalent samplers and schedules) in
place of the shipped FlowMatchEulerDiscreteScheduler. Defaults follow the 2.9B model card
author's own pick: euler + sgm_uniform at the model's native shift 3.0.
"""

import math
import random
import secrets
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PrivateAttr,
    StringConstraints,
    ValidationInfo,
    model_validator,
)

from studio.engine import lora, tags
from studio.engine.llm import (
    GEMINI_MODELS,
    LOCAL_MODELS,
    Expander,
    ExpandError,
    has_hangul,
)
from studio.engine.registry import ANIMA
from studio.engine.sampling import SAMPLERS, SCHEDULERS, KSampler
from studio.pipelines.base import Output, RunContext

# Recommended negative from the base Anima model card; the 2.9B card defers to base Anima prompting.
NEGATIVE = (
    "worst quality, low quality, score_1, score_2, score_3, artist name, blurry, jpeg artifacts, "
    "chromatic aberration"
)


RATIO = r"^[1-9]\d{0,3}:[1-9]\d{0,3}$"
MIN_SIDE, MAX_SIDE = 256, 2048


def size(ratio: str, megapixels: float) -> tuple[int, int]:
    """(width, height) with the given aspect and about `megapixels` * 1024² pixels, sides a multiple of 16."""
    w, h = map(int, ratio.split(":"))
    pixels = megapixels * 1024**2
    return _round16(math.sqrt(pixels * w / h)), _round16(math.sqrt(pixels * h / w))


def _round16(x: float) -> int:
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
        self._path = path
        return self


class _LegacySize(BaseModel):
    """Phase 1's width/height fields, kept only to read old requests."""

    width: int = Field(1024, ge=512, le=1536, multiple_of=16)
    height: int = Field(1024, ge=512, le=1536, multiple_of=16)


class Expand(BaseModel):
    """Expand the idea with an LLM before sampling, one variant per image."""

    model_config = ConfigDict(extra="forbid")

    idea: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
    provider: Literal["gemini", "local"] = "gemini"
    model: str | None = None  # None: the provider's default in Settings, resolved at run time

    @model_validator(mode="after")
    def _known_model(self):
        allowed = GEMINI_MODELS if self.provider == "gemini" else LOCAL_MODELS
        if self.model not in (None, *allowed):
            raise ValueError(f"{self.provider} model must be one of {', '.join(allowed)}")
        return self


class Origin(BaseModel):
    """What an expanded image's prompt came from. Written by the pipeline; ignored on input."""

    idea: str
    idea_en: str | None = None  # the English the local model read, when a translation ran
    provider: str
    model: str
    variant: int
    locked: str  # the prompt as typed, before expansion
    fixed: list[tuple[str, str]] = []
    dropped: list[tuple[str, str]] = []


class T2IAnimaRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # The locked tags. May be blank (or absent: the bar sends no blank strings) only with expand.
    prompt: str = ""
    negative_prompt: str = NEGATIVE
    # One ratio is fixed; several are a pool, drawn per image from a shuffle bag.
    # Plain defaults (pydantic copies them per instance), so the schema shows them to the frontend.
    ratios: list[Annotated[str, StringConstraints(pattern=RATIO)]] = Field(
        ["1:1"], min_length=1, max_length=16
    )
    megapixels: float = Field(1.0, ge=0.25, le=2.25, title="Megapixels")
    loras: list[LoraRef] = Field([], max_length=8, title="LoRAs")
    steps: int = Field(30, ge=1, le=100)
    cfg: float = Field(4.5, ge=1.0, le=15.0, title="CFG")
    sampler: Literal[SAMPLERS] = "euler"
    scheduler: Literal[SCHEDULERS] = "sgm_uniform"
    shift: float = Field(3.0, ge=1.0, le=10.0)
    # Drawn at validation when absent, so the stored request always carries the seed that ran.
    seed: int = Field(default_factory=lambda: secrets.randbelow(2**32), ge=0, lt=2**32)
    batch: int = Field(1, ge=1, le=4)
    expand: Expand | None = None
    origin: Origin | None = None
    # 1: the phase 1–3 path, prompt text taken literally. 2: ComfyUI's conditioning, timestep
    # and weight syntax (studio.engine.parity). A request without the key is 1 (_legacy_engine).
    engine: Literal[1, 2] = 2

    @model_validator(mode="before")
    @classmethod
    def _legacy_engine(cls, data: Any) -> Any:
        """No stored phase 1–3 request carries `engine`, and each must reproduce its image; the
        frontend sends every schema field, so a new request gets the default."""
        if isinstance(data, dict) and "engine" not in data:
            data = {**data, "engine": 1}
        return data

    @model_validator(mode="before")
    @classmethod
    def _legacy_size(cls, data: Any) -> Any:
        """Phase 1 requests carry width/height. They fill only what the input lacks, so a ratio or
        budget chosen after copying wins; the size comes back exact (sqrt(w·h · w/h) = w)."""
        if not isinstance(data, dict) or not ({"width", "height"} & data.keys()):
            return data
        data = dict(data)
        # Phase 1's own field rules, so a malformed pair is a 422 as it was then. Its
        # ValidationError is a ValueError, which pydantic reports as this model's error.
        legacy = _LegacySize.model_validate(
            {k: data.pop(k) for k in ("width", "height") if k in data}
        )
        w, h = legacy.width, legacy.height
        data.setdefault("ratios", [f"{w}:{h}"])
        data.setdefault("megapixels", w * h / 1024**2)
        return data

    @model_validator(mode="after")
    def _prompt_or_expand(self):
        if not self.prompt.strip() and self.expand is None:
            raise ValueError("prompt must not be blank unless expand is set")
        return self

    @model_validator(mode="after")
    def _sizes_in_bounds(self):
        # Every ratio of the pool, at submit: a bad one fails here, not halfway through a batch.
        for r in self.ratios:
            w, h = size(r, self.megapixels)
            if not (MIN_SIDE <= w <= MAX_SIDE and MIN_SIDE <= h <= MAX_SIDE):
                raise ValueError(
                    f"ratio {r} at {self.megapixels} MP gives {w}×{h}; each side must be {MIN_SIDE}–{MAX_SIDE}"
                )
        return self


class T2IAnima:
    name = "t2i.anima"
    Request = T2IAnimaRequest

    def __init__(self, expander: Expander | None = None, tags_path: Path | None = None):
        self.expander, self.tags_path = expander, tags_path
        # ponytail: bags live in process memory and reset on restart; persist them if that is ever noticed.
        # One GPU worker, so no lock. Unseeded: the drawn ratio is recorded, not re-derived.
        self._bags: dict[tuple[str, ...], list[str]] = {}
        self._rng = random.Random()

    def draw(self, ratios: list[str]) -> str:
        if len(ratios) == 1:
            return ratios[0]
        bag = self._bags.setdefault(tuple(sorted(ratios)), [])
        if not bag:
            bag.extend(sorted(ratios))
            self._rng.shuffle(bag)
        return bag.pop()

    def expand(
        self, req: T2IAnimaRequest, ctx: RunContext
    ) -> tuple[list[str], list[Origin | None]]:
        """One prompt (and origin) per image. Runs before Anima is fetched: a local model gets the
        GPU while Anima waits in system RAM, and the get() in run() moves Anima back."""
        e = req.expand
        if e is None:
            return [req.prompt] * req.batch, [req.origin] * req.batch
        if self.expander is None or self.tags_path is None:
            raise ExpandError("prompt expansion is not configured in this server")
        d = tags.load(self.tags_path)  # before any LLM call: a missing dictionary costs nothing
        model = e.model or self.expander.default_model(e.provider)
        local = e.provider == "local"
        idea_en = self.expander.translate(e.idea) if local and has_hangul(e.idea) else None
        if local:
            ctx.engine.offload()
        # ponytail: expansion blocks the GPU worker (~2–5 s via API); overlap it with the previous job's sampling if the wait shows.
        variants = self.expander.expand(req.prompt, idea_en or e.idea, req.batch, e.provider, model)
        ctx.check_cancel()
        prompts, origins = [], []
        for i, v in enumerate(variants):
            prompt, checked = tags.assemble(
                d,
                req.prompt,
                v.rating,
                v.characters + v.series + v.general,
                v.caption,
                escape=req.engine == 2,
            )
            prompts.append(prompt)
            origins.append(
                Origin(
                    idea=e.idea,
                    idea_en=idea_en,
                    provider=e.provider,
                    model=model,
                    variant=i,
                    locked=req.prompt,
                    fixed=checked.fixed,
                    dropped=checked.dropped,
                )
            )
        return prompts, origins

    def run(self, req: T2IAnimaRequest, ctx: RunContext) -> list[Output]:
        import torch

        prompts, origins = self.expand(req, ctx)
        # Moves Anima back to the GPU after a local expansion, merged LoRAs and all.
        pipe = ctx.engine.get(ANIMA)
        pipe.guider.guidance_scale = req.cfg
        for ref in req.loras:
            if not ref._path.is_file():
                raise lora.LoraError(f"LoRA {ref.name!r} was removed after the job was queued")
        lora.apply(
            pipe,
            [lora.Patch(r._path, r.name, r.strength_model, r.strength_te) for r in req.loras],
        )

        outputs = []
        for b in range(req.batch):
            seed = (req.seed + b) % 2**32
            ratio = self.draw(req.ratios)
            width, height = size(ratio, req.megapixels)

            # Modular pipelines have no step callback; the sampler's step is the progress and
            # cancel hook, once per denoising step.
            def on_step(i: int, n: int, b: int = b) -> None:
                ctx.progress((b + i / n) / req.batch)
                ctx.check_cancel()

            pipe.scheduler = KSampler(
                req.sampler,
                req.scheduler,
                req.shift,
                torch.Generator("cpu").manual_seed(seed),
                on_step,
            )
            image = pipe(
                prompt=prompts[b],
                negative_prompt=req.negative_prompt,
                width=width,
                height=height,
                num_inference_steps=req.steps,
                generator=torch.Generator("cpu").manual_seed(seed),
                engine=req.engine,
                output="images",
            )[0]
            # The assembled prompt and no expand: copying these back reproduces the image
            # without calling an LLM.
            params = req.model_copy(
                update={
                    "seed": seed,
                    "batch": 1,
                    "ratios": [ratio],
                    "prompt": prompts[b],
                    "expand": None,
                    "origin": origins[b],
                }
            ).model_dump()
            outputs.append(Output(image=image, seed=seed, params=params))
        return outputs
