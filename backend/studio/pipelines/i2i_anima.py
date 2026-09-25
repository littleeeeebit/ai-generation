"""i2i.anima: redraw a whole image at a chosen strength, as ComfyUI's KSampler with denoise < 1.

The source's latents are noised to the first sigma of the truncated schedule and sampled from
there on the text-to-image path; diffusers' own img2img steps slice a different schedule.
"""

from PIL import Image
from pydantic import Field

from studio.pipelines import anima_base as base
from studio.pipelines.base import Output, RunContext


class I2IAnimaRequest(base.SourceRequest):
    strength: float = Field(0.6, ge=0.05, le=1.0, title="Strength")  # ComfyUI's denoise


def source_image(req: base.SourceRequest, size: tuple[int, int]) -> Image.Image:
    """The source at the working size (Lanczos); a source gone since validation fails the job."""
    path = req._source.path
    if not path.is_file():
        raise FileNotFoundError(f"source #{req.source} was removed after the job was queued")
    with Image.open(path) as im:
        im = im.convert("RGB")
        return im if im.size == size else im.resize(size, Image.Resampling.LANCZOS)


def params(req: base.AnimaRequest, seed: int, prompt: str, origin) -> dict:
    """The assembled prompt and no expand: copying these back reproduces the image without
    calling an LLM."""
    update = {"seed": seed, "batch": 1, "prompt": prompt, "expand": None, "origin": origin}
    return req.model_copy(update=update).model_dump()


class I2IAnima(base.AnimaPipeline):
    name = "i2i.anima"
    Request = I2IAnimaRequest

    def run(self, req: I2IAnimaRequest, ctx: RunContext) -> list[Output]:
        import torch

        prompts, origins = self.expand(req, ctx)
        width, height = req.size()
        source = source_image(req, (width, height))
        pipe = self.model(req, ctx)
        latents = base.encode(pipe, source)

        outputs = []
        for b in range(req.batch):
            seed = (req.seed + b) % 2**32
            ks = self.sampler(req, seed, b, ctx, denoise=req.strength)
            pipe.scheduler = ks
            image = pipe(
                prompt=prompts[b],
                negative_prompt=req.negative_prompt,
                width=width,
                height=height,
                num_inference_steps=req.steps,
                latents=ks.start(latents, base.noise(seed, latents), req.steps),
                generator=torch.Generator("cpu").manual_seed(seed),
                engine=req.engine,
                output="images",
            )[0]
            p = params(req, seed, prompts[b], origins[b])
            outputs.append(Output(image=image, seed=seed, params=p, parents=[req.source]))
        return outputs
