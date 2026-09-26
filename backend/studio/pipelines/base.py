"""The pipeline contract. A pipeline validates its own request and turns it into images or videos."""

import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from PIL import Image
from pydantic import BaseModel


class Cancelled(Exception):
    pass


@dataclass
class RunContext:
    engine: Any  # studio.engine.registry.ModelRegistry
    progress: Callable[[float], None]  # 0..1, called from the GPU thread
    cancel: threading.Event = field(default_factory=threading.Event)
    # The job's own folder for intermediate files; the queue removes it once the job's outputs
    # are saved. None outside the queue.
    scratch: Path | None = None
    # Set by the queue: runs another pipeline inline (studio.recipes). None outside the queue.
    run_step: Callable[[str, dict, tuple[float, float]], list[int]] | None = None
    # Set by the queue: with_store(fn) runs fn(store) on the event loop, the only thread that
    # touches the store, and returns its result. For a job that reads or writes rows (tags).
    with_store: Callable[[Callable[[Any], Any]], Any] | None = None

    def check_cancel(self) -> None:
        if self.cancel.is_set():
            raise Cancelled

    def step(self, pipeline: str, request: dict, span: tuple[float, float] = (0.0, 1.0)) -> list[int]:
        """Validate `request` against the named pipeline, run it in this job, save its outputs
        at once (they reach the gallery while the recipe goes on) and return their artifact
        ids. `span` is the step's share of this job's progress."""
        if self.run_step is None:
            raise RuntimeError("recipe steps run only inside the job queue")
        return self.run_step(pipeline, request, span)


@dataclass(kw_only=True)
class Output:
    seed: int | None
    params: dict  # the request that reproduces exactly this one output
    # Exactly one of the two: an image to encode as PNG, or an already-encoded house MP4 the
    # pipeline wrote in its scratch folder (the queue embeds the parameters and moves it).
    image: Image.Image | None = None
    file: Path | None = None
    parents: list[int] = field(default_factory=list)  # artifacts it was made from
    kind: str = "image"  # or "mask", "control", "video"
    # An earlier output of the same run it was made from (a face detail of the image before it):
    # that output's artifact id, known only once saved, goes first in `parents`.
    derived_from: int | None = None

    def __post_init__(self):
        if (self.image is None) == (self.file is None):
            raise ValueError("an Output carries exactly one of image and file")


@dataclass(frozen=True)
class ArtifactRef:
    """An artifact a request names, as the validation context's `artifacts` lookup returns it."""

    kind: str
    path: Path  # absolute
    width: int
    height: int


class Pipeline(Protocol):
    name: str
    Request: type[BaseModel]

    def run(self, req: BaseModel, ctx: RunContext) -> list[Output]: ...


def registry(*pipelines: Pipeline) -> dict[str, Pipeline]:
    by_name = {p.name: p for p in pipelines}
    if len(by_name) != len(pipelines):
        raise ValueError("duplicate pipeline name")
    return by_name
