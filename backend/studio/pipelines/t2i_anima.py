"""t2i.anima: text to image on Anima-2.9B.

Sampler: the shipped FlowMatchEulerDiscreteScheduler (shift 3.0). The model card's favourite
ComfyUI samplers (er_sde, euler_a, dpmpp_2m_sde) have no diffusers equivalent; known gap.
"""

import secrets

from pydantic import BaseModel, ConfigDict, Field

from studio.engine.registry import ANIMA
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
    cfg: float = Field(4.5, ge=1.0, le=15.0)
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

        # Modular pipelines have no step callback; the scheduler steps exactly once per denoising
        # step, so an instance-level wrapper is the progress and cancel hook.
        scheduler = pipe.scheduler
        step, done, total = scheduler.step, 0, req.batch * req.steps

        def hooked(*args, **kwargs):
            nonlocal done
            out = step(*args, **kwargs)
            done += 1
            ctx.progress(done / total)
            ctx.check_cancel()
            return out

        scheduler.step = hooked
        try:
            outputs = []
            for i in range(req.batch):
                seed = (req.seed + i) % 2**32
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
        finally:
            del scheduler.step  # back to the class method
