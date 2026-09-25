"""i2i.anima: redraw a whole image at a chosen strength, as ComfyUI's KSampler with denoise < 1.

The source's latents are noised to the first sigma of the truncated schedule and sampled from
there on the text-to-image path; diffusers' own img2img steps slice a different schedule.
"""

from pydantic import Field

from studio.pipelines import anima_base as base
from studio.pipelines import detail_face
from studio.pipelines.base import Output, RunContext


class I2IAnimaRequest(base.SourceRequest):
    strength: float = Field(0.6, ge=0.05, le=1.0, title="Strength")  # ComfyUI's denoise
    detail_faces: detail_face.FaceDetail | None = Field(None, title="Detail faces")


class I2IAnima(base.AnimaPipeline):
    name = "i2i.anima"
    Request = I2IAnimaRequest

    def __init__(self, *a, detailer: detail_face.FaceDetailer | None = None, **kw):
        super().__init__(*a, **kw)
        self.detailer = detailer

    def run(self, req: I2IAnimaRequest, ctx: RunContext) -> list[Output]:
        prompts, origins = self.expand(req, ctx)
        size = req.size()
        source = base.source_image(req, size)
        pipe = self.model(req, ctx)
        latents = base.encode(pipe, source)

        outputs = []
        for b in range(req.batch):
            seed = (req.seed + b) % 2**32
            gen, detail = detail_face.spans(req, b)
            image = self.sample(
                pipe, req, ctx, prompt=prompts[b], seed=seed, size=size, span=gen,
                latents=latents, denoise=req.strength,
            )  # fmt: skip
            out = Output(
                image=image,
                seed=seed,
                params=base.params(req, seed, prompts[b], origins[b]),
                parents=[req.source, *(c.map for c in req.controls)],
            )
            outputs += detail_face.after(self, self.detailer, pipe, req, ctx, out, prompts[b], detail, len(outputs))
        return outputs
