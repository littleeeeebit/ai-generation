"""t2i.moss: text to image on MOSS-Image Base or SFT (INT8 ConvRot).

Defaults are the model card's: flow-matching Euler, 50 steps, CFG 3, shift 5, the negative branch
skipping block 22 (zero-based), an empty negative prompt. Two forwards per step. The prompt is read
as written (a caption or a tag sequence); there is no weight syntax, so a character sheet's
escaped parentheses are unescaped.
"""

import math
import secrets
from typing import Annotated, Literal

from pydantic import ConfigDict, Field, StringConstraints, model_validator

from studio.engine import moss
from studio.engine.prompt import unescape
from studio.pipelines.anima_base import MAX_SIDE, MIN_SIDE
from studio.pipelines.base import Output, RunContext
from studio.pipelines.cast import WithCharacters
from studio.pipelines import t2i_anima
from studio.pipelines.t2i_anima import RATIO, RatioBag

MIN_MP, MAX_MP = 0.25, 2.0
# Share of the job's progress per stage.
SPANS = {"encode": (0.0, 0.1), "sample": (0.1, 0.97)}


def size(ratio: str, megapixels: float) -> tuple[int, int]:
    """t2i.anima's size, its sides rounded down (up) instead when the nearest multiple of 16 would
    pass 2 MP (fall under 0.25 MP): 1:1 at 2 MP is 1440², not 1456²."""
    w, h = t2i_anima.size(ratio, megapixels)
    if not MIN_MP <= w * h / 1024**2 <= MAX_MP:
        rw, rh = map(int, ratio.split(":"))
        px = megapixels * 1024**2
        snap = math.floor if w * h / 1024**2 > MAX_MP else math.ceil
        w, h = (snap(math.sqrt(px * a / b) / 16) * 16 for a, b in ((rw, rh), (rh, rw)))
    return w, h


class T2IMossRequest(WithCharacters):
    model_config = ConfigDict(extra="forbid")
    family = "moss"

    # May be blank only with characters, whose tags join it at run time.
    prompt: str = ""
    negative_prompt: str = ""
    variant: Literal["base", "sft"] = "base"
    ratios: list[Annotated[str, StringConstraints(pattern=RATIO)]] = Field(["1:1"], min_length=1, max_length=16)
    megapixels: float = Field(1.0, ge=MIN_MP, le=MAX_MP, title="Megapixels")
    steps: int = Field(50, ge=1, le=100)
    cfg: float = Field(3.0, ge=1.0, le=15.0, title="CFG")
    shift: float = Field(5.0, ge=1.0, le=10.0)
    # The negative branch's skipped block (0–41); null runs it whole.
    uncond_skip_layer: int | None = Field(22, ge=0, le=41, title="Skip layer")
    seed: int = Field(default_factory=lambda: secrets.randbelow(2**32), ge=0, lt=2**32)
    batch: int = Field(1, ge=1, le=4)

    @model_validator(mode="after")
    def _prompt_and_sizes(self):
        if not self.prompt.strip() and not self.characters:
            raise ValueError("prompt must not be blank unless a character has tags")
        for r in self.ratios:
            w, h = size(r, self.megapixels)
            if not (MIN_SIDE <= w <= MAX_SIDE and MIN_SIDE <= h <= MAX_SIDE and MIN_MP <= w * h / 1024**2 <= MAX_MP):
                raise ValueError(
                    f"ratio {r} at {self.megapixels} MP gives {w}×{h}; each side must be "
                    f"{MIN_SIDE}–{MAX_SIDE} and the image {MIN_MP}–{MAX_MP} MP"
                )
        return self


class T2IMoss(RatioBag):
    name = "t2i.moss"
    Request = T2IMossRequest

    def run(self, req: T2IMossRequest, ctx: RunContext) -> list[Output]:
        group, _ = moss.VARIANTS[req.variant]
        models = ctx.engine.get(group)
        prompt = unescape(req.prompt)
        lo, hi = SPANS["encode"]
        positive = moss.embeds(models, prompt)
        ctx.progress((lo + hi) / 2)
        negative = moss.embeds(models, req.negative_prompt) if req.cfg != 1.0 else None
        ctx.check_cancel()
        lo, hi = SPANS["sample"]
        outputs = []
        for b in range(req.batch):
            seed = (req.seed + b) % 2**32
            ratio = self.draw(req.ratios)
            first, last = lo + (hi - lo) * b / req.batch, lo + (hi - lo) * (b + 1) / req.batch

            def on_step(i: int, n: int) -> None:
                ctx.progress(first + (last - first) * i / n)
                ctx.check_cancel()

            latents = moss.sample(models.transformer, positive, negative, size(ratio, req.megapixels), req.steps,
                                  req.cfg, req.shift, req.uncond_skip_layer, seed, on_step)  # fmt: skip
            image = moss.decode(models.vae, latents)
            params = req.model_copy(update={"seed": seed, "batch": 1, "ratios": [ratio], "prompt": prompt}).model_dump()
            outputs.append(Output(image=image, seed=seed, params=params))
        return outputs
