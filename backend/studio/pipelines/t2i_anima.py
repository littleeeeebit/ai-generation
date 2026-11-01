"""t2i.anima: text to image on Anima-2.9B."""

import math
import random
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, StringConstraints, model_validator

from studio.pipelines import detail_face
from studio.pipelines.anima_base import (  # noqa: F401 - LoraRef, NEGATIVE: re-exported
    MAX_SIDE,
    MIN_SIDE,
    NEGATIVE,
    AnimaPipeline,
    AnimaRequest,
    LoraRef,
    SnapRef,
    round16,
)
from studio.pipelines.base import Output, RunContext

RATIO = r"^[1-9]\d{0,3}:[1-9]\d{0,3}$"


def size(ratio: str, megapixels: float) -> tuple[int, int]:
    """(width, height) with the given aspect and about `megapixels` * 1024² pixels, sides a multiple of 16."""
    w, h = map(int, ratio.split(":"))
    pixels = megapixels * 1024**2
    return round16(math.sqrt(pixels * w / h)), round16(math.sqrt(pixels * h / w))


class _LegacySize(BaseModel):
    """Phase 1's width/height fields, kept only to read old requests."""

    width: int = Field(1024, ge=512, le=1536, multiple_of=16)
    height: int = Field(1024, ge=512, le=1536, multiple_of=16)


class T2IAnimaRequest(AnimaRequest):
    # One ratio is fixed; several are a pool, drawn per image from a shuffle bag.
    # Plain defaults (pydantic copies them per instance), so the schema shows them to the frontend.
    ratios: list[Annotated[str, StringConstraints(pattern=RATIO)]] = Field(
        ["1:1"], min_length=1, max_length=16
    )
    megapixels: float = Field(1.0, ge=0.25, le=2.25, title="Megapixels")
    # 1: the phase 1–3 path, prompt text taken literally. 2: ComfyUI's conditioning, timestep
    # and weight syntax (studio.engine.parity). A request without the key is 1 (_legacy_engine).
    engine: Literal[1, 2] = 2
    detail_faces: detail_face.FaceDetail | None = Field(None, title="Detail faces")
    snapref: SnapRef | None = Field(None, title="SnapRef")  # comic plan 24: draw the character from a picture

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
    def _sizes_in_bounds(self):
        # Every ratio of the pool, at submit: a bad one fails here, not halfway through a batch.
        for r in self.ratios:
            w, h = size(r, self.megapixels)
            if not (MIN_SIDE <= w <= MAX_SIDE and MIN_SIDE <= h <= MAX_SIDE):
                raise ValueError(
                    f"ratio {r} at {self.megapixels} MP gives {w}×{h}; each side must be {MIN_SIDE}–{MAX_SIDE}"
                )
        return self


class RatioBag:
    """A pool of ratios drawn per image from a shuffle bag (t2i.anima, t2i.moss)."""

    def __init__(self):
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


class T2IAnima(AnimaPipeline, RatioBag):
    name = "t2i.anima"
    Request = T2IAnimaRequest

    def __init__(self, *a, detailer: detail_face.FaceDetailer | None = None, **kw):
        AnimaPipeline.__init__(self, *a, **kw)
        RatioBag.__init__(self)
        self.detailer = detailer

    def run(self, req: T2IAnimaRequest, ctx: RunContext) -> list[Output]:
        prompts, origins = self.expand(req, ctx)
        pipe = self.model(req, ctx)

        outputs = []
        for b in range(req.batch):
            seed = (req.seed + b) % 2**32
            ratio = self.draw(req.ratios)
            gen, detail = detail_face.spans(req, b)
            image = self.sample(
                pipe, req, ctx, prompt=prompts[b], seed=seed, size=size(ratio, req.megapixels), span=gen,
                reference=req.snapref,
            )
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
            refs = req.snapref.images if req.snapref else []
            out = Output(image=image, seed=seed, params=params, parents=[c.map for c in req.controls] + refs)
            outputs += detail_face.after(self, self.detailer, pipe, req, ctx, out, prompts[b], detail, len(outputs))
        return outputs
