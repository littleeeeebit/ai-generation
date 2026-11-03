"""Recipes: chains of pipelines run as one job.

A recipe has a pipeline's shape (`name`, `Request`, `run(req, ctx)`) and is registered beside
them. It never imports a pipeline: it names one in `ctx.step(name, request)`, which validates the
request against that pipeline, runs it inline in the same GPU job, saves its outputs at once and
returns their artifact ids. Each step's request names the previous step's ids, so `parents` chain
by themselves. A cancel stops the running step; what earlier steps saved stays.
"""

from collections.abc import Mapping
from pathlib import Path

from pydantic import BaseModel, ValidationInfo

from studio.pipelines.base import ArtifactRef

# Stands in for an artifact a later step will make, when a step's request is checked at submit.
PLANNED = -1


def check_step(info: ValidationInfo, pipeline: str, request: dict, planned: tuple[str, ...] | Mapping[str, str] = ()) -> dict:
    """`request` validated against the named pipeline at submit, with every field in `planned`
    (ids that earlier steps will produce) standing in with its declared kind, defaulting to image; returned as that pipeline
    stores it, defaults and a drawn seed filled in, the planned fields left out."""
    context = dict(info.context or {})
    pipelines = context.get("pipelines")
    if pipelines is None or pipeline not in pipelines:
        raise ValueError(f"the recipe needs pipeline {pipeline!r}, which this server does not run")
    lookup = context.get("artifacts")
    values = {key: PLANNED - i for i, key in enumerate(planned)}
    stubs = {id: ArtifactRef(planned[key] if isinstance(planned, Mapping) else "image", Path(), 1024, 1024)
             for key, id in values.items()}
    context["artifacts"] = lambda id: stubs[id] if id in stubs else (lookup(id) if lookup else None)
    req: BaseModel = pipelines[pipeline].Request.model_validate({**request, **values}, context=context)
    return req.model_dump(exclude=set(planned))
