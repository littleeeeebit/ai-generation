"""t2v.anima_h3: text to video with sound as a chain, Anima's first frame animated by H3 I2VA.

The same chain as t2v.anima_wan with H3 in Wan's place: Anima draws the image (and details its
faces when asked), H3 animates it with its sound, SeedVR2 doubles the clip when `upscale` is on,
and video.retime holds it when `hold` is set; both keep the sound. Anima leaves RAM when H3 loads.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, model_validator

from studio.pipelines.base import Output, RunContext
from studio.recipes.base import check_step
from studio.recipes.t2v_anima_wan import SPANS, UPSCALE


class T2VAH3Request(BaseModel):
    model_config = ConfigDict(extra="forbid")

    image: dict = Field(title="Image")  # a t2i.anima request; batch is 1
    video: dict = Field(default_factory=dict, title="Video")  # an i2va.h3 request without source
    detail_faces: bool = Field(False, title="Detail faces")
    upscale: bool = Field(False, title="Upscale when done")  # upscale.seedvr2 at ×2 on the clip
    hold: Literal["none", "twos", "threes", "auto"] = Field("none", title="Hold")

    @model_validator(mode="after")
    def _steps(self, info: ValidationInfo):
        image = {"engine": 2, **self.image, "batch": 1}
        if self.detail_faces:
            image["detail_faces"] = image.get("detail_faces") or {}
        self.image = check_step(info, "t2i.anima", image)
        self.video = check_step(info, "i2va.h3", self.video, planned=("source",))
        return self


class T2VAnimaH3:
    name = "t2v.anima_h3"
    Request = T2VAH3Request

    def run(self, req: T2VAH3Request, ctx: RunContext) -> list[Output]:
        images = ctx.step("t2i.anima", req.image, SPANS["image"])
        clip = ctx.step("i2va.h3", {**req.video, "source": images[-1]}, SPANS["video"])[0]
        if req.upscale:
            clip = ctx.step("upscale.seedvr2", {"source": clip, "scale": UPSCALE}, SPANS["upscale"])[0]
        if req.hold != "none":
            ctx.step("video.retime", {"source": clip, "mode": req.hold}, SPANS["hold"])
        return []
