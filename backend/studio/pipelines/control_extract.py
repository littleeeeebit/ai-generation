"""control.extract: an image -> one control map artifact (pose, depth or greyscale). With
`keypoints`, a pose is only redrawn: the pose editor's save."""

from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PrivateAttr,
    ValidationInfo,
    model_validator,
)

from studio.engine import preprocess
from studio.pipelines.anima_base import artifact, source_image
from studio.pipelines.base import ArtifactRef, Output, RunContext

# x, y as fractions of the image (a dragged point may leave it), and the detector's confidence:
# a SimCC maximum, which goes past 1 (1.14 seen) and is -1 or below for a point never found.
Point = tuple[
    Annotated[float, Field(ge=-1.0, le=2.0)],
    Annotated[float, Field(ge=-1.0, le=2.0)],
    Annotated[float, Field(allow_inf_nan=False)],
]


class Person(BaseModel):
    """One person in OpenPose order (preprocess.py): 18 body points, 68 face points or none,
    two hands of 21 points [left, right] or none."""

    model_config = ConfigDict(extra="forbid")

    body: list[Point] = Field(min_length=18, max_length=18)
    face: list[Point] = Field([], max_length=68)
    hands: list[Annotated[list[Point], Field(min_length=21, max_length=21)]] = Field([], max_length=2)

    @model_validator(mode="after")
    def _whole(self):
        if len(self.face) not in (0, 68) or len(self.hands) not in (0, 2):
            raise ValueError("a face has 68 points and hands come as a pair, or they are left out")
        return self


class ControlExtractRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: int
    type: Literal["pose", "depth", "grey"]
    # RTMW is what the comic phase 15 benchmark selected for anime (assisted: correct what it
    # misses); DWPose is the phase 6 extractor. Read only for a pose without keypoints.
    extractor: Literal["rtmw", "dwpose"] = "rtmw"
    detect_hands: bool = True
    detect_face: bool = True
    keypoints: list[Person] | None = Field(None, max_length=16)  # pose only: redraw these
    _source: ArtifactRef = PrivateAttr()

    @model_validator(mode="after")
    def _source_and_keypoints(self, info: ValidationInfo):
        self._source = artifact(info, self.source, "image", "source")
        if self.keypoints is not None and self.type != "pose":
            raise ValueError("keypoints are a pose's; depth and grey take none")
        return self


class ControlExtract:
    name = "control.extract"
    Request = ControlExtractRequest

    def __init__(self, dwpose: preprocess.DWPose, depth: preprocess.Depth, rtmw: preprocess.Rtmw):
        self.depth = depth
        self.poses = {"dwpose": dwpose, "rtmw": rtmw}

    def run(self, req: ControlExtractRequest, ctx: RunContext) -> list[Output]:
        image = source_image(req)
        params = req.model_dump()
        if req.type == "grey":
            control = preprocess.grey(image)
        elif req.type == "depth":
            control = self.depth(image)
        else:
            people = params["keypoints"]
            if people is None:
                people = self.poses[req.extractor](image)
                for p in people:
                    p["hands"] = p["hands"] if req.detect_hands else []
                    p["face"] = p["face"] if req.detect_face else []
            # The points are stored with the map, so the editor can move them and redraw.
            params["keypoints"] = people
            control = preprocess.draw_pose(people, image.size)
        return [Output(image=control, seed=None, params=params, parents=[req.source], kind="control")]
