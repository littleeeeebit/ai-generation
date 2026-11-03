"""t2i.moss: text to image on MOSS-Image Base or SFT (INT8 ConvRot).

Defaults are the model card's: flow-matching Euler, 50 steps, CFG 3, shift 5, the negative branch
skipping block 22 (zero-based), an empty negative prompt. Two forwards per step. The prompt is read
as written (a caption or a tag sequence); there is no weight syntax, so a character sheet's
escaped parentheses are unescaped.

A reference picture (Base only: an image artifact, or a character's first reference) draws its
character through the CharRef v2 LoRA (docs/plans/moss/2-charref.md): the LoRA is applied, the
prompt gets the card's prefix once, and both branches see the picture (the negative is the empty
prompt with it, as in the card's workflow).

An init picture (an image artifact, resized to the image) starts the loop part-way down the
schedule: only the last `strength` of the steps run, from the init noised to that step's sigma.
At shift 5 the sigmas stay high (0.95 at strength 0.8), so an init steers the big shapes, such as
a comic page's frames (docs/plans/moss/4-page-layout.md), and leaves the drawing to the model.
"""

import math
import secrets
from pathlib import Path
from typing import Annotated, Literal

from PIL import Image
from pydantic import ConfigDict, Field, PrivateAttr, StringConstraints, ValidationInfo, model_validator

from studio.engine import lora, moss
from studio.engine.catalogue import ENTRIES
from studio.engine.prompt import unescape
from studio.pipelines.anima_base import MAX_SIDE, MIN_SIDE, artifact
from studio.pipelines.base import ArtifactRef, Output, RunContext
from studio.pipelines.cast import WithCharacters
from studio.pipelines import t2i_anima
from studio.pipelines.t2i_anima import RATIO, RatioBag

MIN_MP, MAX_MP = 0.25, 2.0
# Share of the job's progress per stage.
SPANS = {"encode": (0.0, 0.1), "sample": (0.1, 0.97)}
# The CharRef v2 LoRA under <data_dir>/models/loras (catalogue entry moss-charref), and the prefix
# its card's prompts start with.
CHARREF = ENTRIES["moss-charref"].files[0]
CHARREF_FETCH = "python tools/fetch_models.py moss-charref"
PREFIX = "Same character and art style as Picture 1."


def with_prefix(prompt: str) -> str:
    """The prompt led by PREFIX once: a copied prompt that has it already keeps one."""
    return prompt if prompt.startswith(PREFIX) else f"{PREFIX} {prompt}".rstrip()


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
    # Base only: the character in this image is drawn (CharRef v2 at this strength).
    reference: int | None = Field(None, title="Reference")
    reference_strength: float = Field(1.0, ge=0.0, le=2.0, title="Reference strength")
    # The image starts from this picture, the last `strength` of the steps run (1: from noise).
    init: int | None = Field(None, title="Init image")
    strength: float = Field(1.0, gt=0.0, le=1.0, title="Strength")
    _reference: ArtifactRef | None = PrivateAttr(None)
    _init: ArtifactRef | None = PrivateAttr(None)
    _charref: Path | None = PrivateAttr(None)

    @model_validator(mode="after")
    def _init_picture(self, info: ValidationInfo):
        if self.init is not None:
            self._init = artifact(info, self.init, "image", "init")
        return self

    def init_picture(self) -> Image.Image:
        """The init picture, RGB; one removed since validation fails the job."""
        if not self._init.path.is_file():
            raise FileNotFoundError(f"init #{self.init} was removed after the job was queued")
        with Image.open(self._init.path) as im:
            return im.convert("RGB")

    @model_validator(mode="after")
    def _reference_picture(self, info: ValidationInfo):
        if self.reference is None:
            return self
        if self.variant != "base":
            raise ValueError("reference: the CharRef LoRA is trained on MOSS Base, not SFT")
        self._reference = artifact(info, self.reference, "image", "reference")
        if min(self._reference.width, self._reference.height) < 32:
            raise ValueError(f"reference: #{self.reference} is {self._reference.width}×{self._reference.height}; "
                             "the vision tower needs sides of at least 32 px, and a reference is never enlarged")
        loras_dir = (info.context or {}).get("loras_dir")
        if loras_dir is None:
            raise ValueError("a reference cannot be validated without loras_dir in the context")
        self._charref = Path(loras_dir) / CHARREF
        if not self._charref.is_file():
            raise ValueError(f"reference: the CharRef LoRA is missing ({self._charref}); {CHARREF_FETCH}")
        return self

    def picture(self) -> Image.Image:
        """The reference, RGB; one removed since validation fails the job."""
        if not self._reference.path.is_file():
            raise FileNotFoundError(f"reference #{self.reference} was removed after the job was queued")
        with Image.open(self._reference.path) as im:
            return im.convert("RGB")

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
        picture = req.picture() if req.reference is not None else None
        models = ctx.engine.get(group)
        charref = [lora.MossPatch(req._charref, CHARREF, req.reference_strength)] if picture is not None else []
        lora.moss_apply(models.transformer, charref)
        prompt = unescape(req.prompt)
        if picture is not None:
            prompt = with_prefix(prompt)
        lo, hi = SPANS["encode"]
        positive = moss.embeds(models, prompt, picture)
        ctx.progress((lo + hi) / 2)
        negative = moss.embeds(models, req.negative_prompt, picture) if req.cfg != 1.0 else None
        reference = moss.reference_latents(models.vae, picture) if picture is not None else None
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

            wh = size(ratio, req.megapixels)
            init = moss.init_latents(models.vae, req.init_picture(), wh) if req.init is not None else None
            latents = moss.sample(models.transformer, positive, negative, wh, req.steps, req.cfg, req.shift,
                                  req.uncond_skip_layer, seed, on_step, reference, init, req.strength)  # fmt: skip
            image = moss.decode(models.vae, latents)
            params = req.model_copy(update={"seed": seed, "batch": 1, "ratios": [ratio], "prompt": prompt}).model_dump()
            parents = [id for id in (req.reference, req.init) if id is not None]
            outputs.append(Output(image=image, seed=seed, params=params, parents=parents))
        return outputs
