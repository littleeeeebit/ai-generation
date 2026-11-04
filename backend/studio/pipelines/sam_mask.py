"""sam.mask: click points on an image -> one mask artifact (SAM 2.1). A job like any other, so
it runs in the GPU worker and never races a generation for VRAM."""

from PIL import Image
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PrivateAttr,
    ValidationInfo,
    model_validator,
)

from studio.engine.sam import Point, Sam
from studio.pipelines.anima_base import artifact
from studio.pipelines.base import ArtifactRef, Output, RunContext


class SamPoint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    x: float = Field(ge=0)
    y: float = Field(ge=0)
    positive: bool = True


class SamMaskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: int
    points: list[SamPoint] = Field(min_length=1, max_length=32)
    # A whole figure rather than the best-scored part: the largest candidate within this share
    # of the source that keeps every positive point and drops every negative one.
    whole: float | None = Field(default=None, gt=0, le=1)
    _source: ArtifactRef = PrivateAttr()

    @model_validator(mode="after")
    def _inside(self, info: ValidationInfo):
        self._source = src = artifact(info, self.source, "image", "source")
        for p in self.points:
            if p.x >= src.width or p.y >= src.height:
                raise ValueError(f"point ({p.x}, {p.y}) is outside the {src.width}×{src.height} source")
        return self


class SamMask:
    name = "sam.mask"
    Request = SamMaskRequest

    def __init__(self, sam: Sam):
        self.sam = sam

    def run(self, req: SamMaskRequest, ctx: RunContext) -> list[Output]:
        path = req._source.path
        if not path.is_file():
            raise FileNotFoundError(f"source #{req.source} was removed after the job was queued")
        with Image.open(path) as im:
            image = im.convert("RGB")
        points = [Point(p.x, p.y, p.positive) for p in req.points]
        mask = self.sam.mask(image, points, key=req.source, whole=req.whole)
        return [Output(image=mask, seed=None, params=req.model_dump(), parents=[req.source], kind="mask")]
