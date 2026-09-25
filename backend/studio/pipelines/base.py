"""The pipeline contract. A pipeline validates its own request and turns it into images."""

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

    def check_cancel(self) -> None:
        if self.cancel.is_set():
            raise Cancelled


@dataclass
class Output:
    image: Image.Image
    seed: int | None
    params: dict  # the request that reproduces exactly this one image
    parents: list[int] = field(default_factory=list)  # artifacts it was made from
    kind: str = "image"  # or "mask", "control"
    # An earlier output of the same run it was made from (a face detail of the image before it):
    # that output's artifact id, known only once saved, goes first in `parents`.
    derived_from: int | None = None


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
