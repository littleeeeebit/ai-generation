"""The pipeline contract. A pipeline validates its own request and turns it into images."""

import threading
from collections.abc import Callable
from dataclasses import dataclass, field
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


class Pipeline(Protocol):
    name: str
    Request: type[BaseModel]

    def run(self, req: BaseModel, ctx: RunContext) -> list[Output]: ...


def registry(*pipelines: Pipeline) -> dict[str, Pipeline]:
    by_name = {p.name: p for p in pipelines}
    if len(by_name) != len(pipelines):
        raise ValueError("duplicate pipeline name")
    return by_name
