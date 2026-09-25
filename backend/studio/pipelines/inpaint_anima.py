"""inpaint.anima: repaint the masked area of an image through Anima's LLLite inpainting weight.

As the model card advises, img2img with a mask: sampling starts from the source's latents under
ComfyUI's latent noise mask, with the LLLite given the source (masked area zeroed) and the mask.
The decoded result is then composited over the source, so pixels outside the mask never change.
"""

from pathlib import Path

from PIL import Image, ImageChops, ImageFilter
from pydantic import Field, PrivateAttr, ValidationInfo, model_validator

from studio.engine import lllite
from studio.engine.sampling import Inpaint
from studio.pipelines import anima_base as base
from studio.pipelines.base import ArtifactRef, Output, RunContext
from studio.pipelines.i2i_anima import params, source_image


class InpaintAnimaRequest(base.SourceRequest):
    mask: int = Field(title="Mask")
    strength: float = Field(1.0, ge=0.05, le=1.0, title="Strength")  # ComfyUI's denoise
    lllite_strength: float = Field(1.0, ge=0.0, le=2.0, title="LLLite strength")
    grow: int = Field(8, ge=0, le=64, title="Grow")  # px
    feather: int = Field(12, ge=0, le=64, title="Feather")  # px
    _mask: ArtifactRef = PrivateAttr()

    @model_validator(mode="after")
    def _mask_fits(self, info: ValidationInfo):
        self._mask = base.artifact(info, self.mask, "mask", "mask")
        src, m = self._source, self._mask
        if (m.width, m.height) != (src.width, src.height):
            raise ValueError(
                f"mask #{self.mask} is {m.width}×{m.height}, source #{self.source} {src.width}×{src.height}"
            )
        return self


def composite(result: Image.Image, source: Image.Image, mask: Image.Image, feather: int) -> Image.Image:
    """Result inside the mask, source outside. The edge is a Gaussian falloff kept inside the
    mask, so every pixel outside it is the source's, bit for bit."""
    alpha = mask
    if feather:
        alpha = ImageChops.multiply(mask.filter(ImageFilter.GaussianBlur(feather / 2)), mask)
    return Image.composite(result, source, alpha)


def load_mask(req: InpaintAnimaRequest, size: tuple[int, int]):
    """The mask at the working size (nearest), binary, grown by `grow` px: (1, 1, H, W) float."""
    import torch.nn.functional as F

    path = req._mask.path
    if not path.is_file():
        raise FileNotFoundError(f"mask #{req.mask} was removed after the job was queued")
    with Image.open(path) as im:
        im = im.convert("L").resize(size, Image.Resampling.NEAREST)
    m = (base.to_tensor(im) >= 0.5).float()
    g = req.grow
    return F.max_pool2d(m, 2 * g + 1, stride=1, padding=g) if g else m


class InpaintAnima(base.AnimaPipeline):
    name = "inpaint.anima"
    Request = InpaintAnimaRequest

    def __init__(self, *a, lllite_path: Path | None = None, **kw):
        super().__init__(*a, **kw)
        self.lllite_path = lllite_path

    def run(self, req: InpaintAnimaRequest, ctx: RunContext) -> list[Output]:
        import torch
        import torch.nn.functional as F

        if self.lllite_path is None or not self.lllite_path.is_file():
            raise FileNotFoundError(f"LLLite inpainting weight not found at {self.lllite_path}")
        prompts, origins = self.expand(req, ctx)
        width, height = req.size()
        source = source_image(req, (width, height))
        mask = load_mask(req, (width, height))
        mask_image = Image.fromarray((mask[0, 0].numpy() * 255).astype("uint8"))
        pipe = self.model(req, ctx)
        latents = base.encode(pipe, source)
        # ComfyUI's prepare_mask: bilinear down to the latent grid, so the edge is soft there.
        latent_mask = F.interpolate(mask, size=latents.shape[-2:], mode="bilinear")[:, :, None]
        latent_mask = latent_mask.to(latents.device)

        control = lllite.Control(self.lllite_path, base.to_tensor(source), mask, req.lllite_strength)
        lllite.apply(pipe, [control], req.shift)
        outputs = []
        try:
            for b in range(req.batch):
                seed = (req.seed + b) % 2**32
                n = base.noise(seed, latents)
                ks = self.sampler(
                    req, seed, b, ctx, denoise=req.strength, inpaint=Inpaint(latents, n, latent_mask)
                )
                pipe.scheduler = ks
                image = pipe(
                    prompt=prompts[b],
                    negative_prompt=req.negative_prompt,
                    width=width,
                    height=height,
                    num_inference_steps=req.steps,
                    latents=ks.start(latents, n, req.steps),
                    generator=torch.Generator("cpu").manual_seed(seed),
                    engine=req.engine,
                    output="images",
                )[0]
                outputs.append(
                    Output(
                        image=composite(image, source, mask_image, req.feather),
                        seed=seed,
                        params=params(req, seed, prompts[b], origins[b]),
                        parents=[req.source, req.mask],
                    )
                )
        finally:
            lllite.clear(pipe)
        return outputs
