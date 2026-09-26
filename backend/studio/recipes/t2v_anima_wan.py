"""t2v.anima_wan: text to video as a chain, Anima's first frame animated by Wan (F5).

Anima draws the image (and details its faces when asked), Wan animates it, SeedVR2 doubles the
clip when `upscale` is on, and video.retime holds it when `hold` is set. Each result lands in the
gallery as soon as its step ends. Anima leaves RAM when Wan loads (the registry never keeps
two families), and SeedVR2 runs with nothing resident.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, model_validator

from studio.pipelines.base import Output, RunContext
from studio.recipes.base import check_step

UPSCALE = 2.0
# Share of the job per step, by typical duration (Anima ~30 s, Wan ~4 min at cfg_high 2, SeedVR2 ~2 min).
SPANS = {"image": (0.0, 0.1), "video": (0.1, 0.7), "upscale": (0.7, 0.97), "hold": (0.97, 1.0)}


class T2VRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    image: dict = Field(title="Image")  # a t2i.anima request; batch is 1
    video: dict = Field(default_factory=dict, title="Video")  # an i2v.wan22 request without source
    detail_faces: bool = Field(False, title="Detail faces")
    upscale: bool = Field(False, title="Upscale when done")  # upscale.seedvr2 at ×2 on the clip
    hold: Literal["none", "twos", "threes", "auto"] = Field("none", title="Hold")

    @model_validator(mode="after")
    def _steps(self, info: ValidationInfo):
        # A stored t2i request without `engine` means engine 1 (phase 1–3); a new one runs 2.
        image = {"engine": 2, **self.image, "batch": 1}
        if self.detail_faces:
            image["detail_faces"] = image.get("detail_faces") or {}
        self.image = check_step(info, "t2i.anima", image)
        # The clip is held (or not) as the recipe's last step, after the upscale.
        self.video = check_step(info, "i2v.wan22", {**self.video, "hold": "none"}, planned=("source",))
        return self


class T2VAnimaWan:
    name = "t2v.anima_wan"
    Request = T2VRequest

    def run(self, req: T2VRequest, ctx: RunContext) -> list[Output]:
        images = ctx.step("t2i.anima", req.image, SPANS["image"])
        # The face detail, when made, is the last image of the step.
        clip = ctx.step("i2v.wan22", {**req.video, "source": images[-1]}, SPANS["video"])[0]
        if req.upscale:
            clip = ctx.step("upscale.seedvr2", {"source": clip, "scale": UPSCALE}, SPANS["upscale"])[0]
        if req.hold != "none":
            ctx.step("video.retime", {"source": clip, "mode": req.hold}, SPANS["hold"])
        return []
