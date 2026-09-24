"""t2i.anima: text to image on Anima-2.9B.

Sampling runs through studio.engine.sampling (ComfyUI-equivalent samplers and schedules) in
place of the shipped FlowMatchEulerDiscreteScheduler. Defaults follow the 2.9B model card
author's own pick: euler + sgm_uniform at the model's native shift 3.0.
"""

import secrets
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from studio.engine.registry import ANIMA
from studio.engine.sampling import SAMPLERS, SCHEDULERS, KSampler
from studio.pipelines.base import Output, RunContext

# Recommended negative from the base Anima model card; the 2.9B card defers to base Anima prompting.
NEGATIVE = (
    "worst quality, low quality, score_1, score_2, score_3, artist name, blurry, jpeg artifacts, "
    "chromatic aberration"
)


class T2IAnimaRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prompt: str = Field(min_length=1)
    negative_prompt: str = NEGATIVE
    width: int = Field(1024, ge=512, le=1536, multiple_of=16)
    height: int = Field(1024, ge=512, le=1536, multiple_of=16)
    steps: int = Field(30, ge=1, le=100)
    cfg: float = Field(4.5, ge=1.0, le=15.0, title="CFG")
    sampler: Literal[SAMPLERS] = "euler"
    scheduler: Literal[SCHEDULERS] = "sgm_uniform"
    shift: float = Field(3.0, ge=1.0, le=10.0)
    # Drawn at validation when absent, so the stored request always carries the seed that ran.
    seed: int = Field(default_factory=lambda: secrets.randbelow(2**32), ge=0, lt=2**32)
    batch: int = Field(1, ge=1, le=4)


class T2IAnima:
    name = "t2i.anima"
    Request = T2IAnimaRequest

    def run(self, req: T2IAnimaRequest, ctx: RunContext) -> list[Output]:
        import torch

        pipe = ctx.engine.get(ANIMA)
        pipe.guider.guidance_scale = req.cfg

        outputs = []
        for b in range(req.batch):
            seed = (req.seed + b) % 2**32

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
                prompt=req.prompt,
                negative_prompt=req.negative_prompt,
                width=req.width,
                height=req.height,
                num_inference_steps=req.steps,
                generator=torch.Generator("cpu").manual_seed(seed),
                output="images",
            )[0]
            params = req.model_copy(update={"seed": seed, "batch": 1}).model_dump()
            outputs.append(Output(image=image, seed=seed, params=params))
        return outputs
