"""/comics: episodes, their render runs, imports, preview SVGs and PNG exports (studio.comic)."""

import asyncio
import json
import shutil
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from studio import storage
from studio.comic import render, service
from studio.comic.models import DEFAULT_PAGES, MAX_PAGES, Page
from studio.jobs.store import Artifact, Episode, Store
from studio.pipelines.base import Output
from studio.settings import Settings

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class EpisodeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Title
    page_count: int = Field(DEFAULT_PAGES, ge=1, le=MAX_PAGES)


class EpisodePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int
    pages: list[dict[str, Any]]
    title: Title | None = None


class EpisodeSummary(BaseModel):
    id: str
    title: str
    revision: int
    page_count: int
    updated_at: datetime


class PanelStage(BaseModel):
    status: str  # pending | running | review | accepted | failed | cancelled | stale
    run_id: str
    job_id: int
    input_hash: str
    outputs: list[int]
    error: str | None


class EpisodeDoc(BaseModel):
    id: str
    title: str
    revision: int
    created_at: datetime
    updated_at: datetime
    pages: list[dict[str, Any]]  # studio.comic.models.Page
    panels: dict[str, PanelStage]  # panel id -> its render stage


class RunIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int
    request_id: str = Field(min_length=1, max_length=64)  # a client UUID: a repeat returns the same run
    stage: Literal["render"]
    panel_ids: list[str] = Field(min_length=1, max_length=1)  # one panel per run in phase 1


class RunOut(BaseModel):
    run_id: str
    job_id: int
    revision: int


class PreviewIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    page: dict[str, Any]  # a draft page; its panels' images are the stored ones


class ExportIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int
    format: Literal["png"]
    page_ids: list[str] = Field(min_length=1, max_length=MAX_PAGES)


class ExportOut(BaseModel):
    id: str
    page_id: str
    format: str
    width: int
    height: int


def _422(e: ValidationError) -> HTTPException:
    return HTTPException(422, json.loads(e.json(include_url=False)))


def router(settings: Settings) -> APIRouter:
    r = APIRouter(prefix="/comics", tags=["comics"])

    def store(request: Request) -> Store:
        return request.app.state.store

    def episode(request: Request, id: str) -> Episode:
        ep = store(request).get(Episode, id)
        if ep is None:
            raise HTTPException(404, "episode not found")
        return ep

    def call(fn, *a):
        try:
            return fn(*a)
        except service.Conflict as e:
            raise HTTPException(409, str(e))
        except service.Invalid as e:
            raise HTTPException(422, str(e))
        except ValidationError as e:
            raise _422(e)

    @r.get("", response_model=list[EpisodeSummary])
    async def list_episodes(request: Request):
        return [
            {**e.model_dump(), "page_count": len(json.loads(e.pages_json))} for e in store(request).episodes()
        ]

    @r.post("", response_model=EpisodeDoc, status_code=201)
    async def create_episode(body: EpisodeIn, request: Request):
        ep = service.create(store(request), body.title, body.page_count)
        return service.view(store(request), ep)

    @r.get("/{id}", response_model=EpisodeDoc)
    async def get_episode(id: str, request: Request):
        return service.view(store(request), episode(request, id))

    @r.patch("/{id}", response_model=EpisodeDoc)
    async def patch_episode(id: str, body: EpisodePatch, request: Request):
        ep = call(service.save, store(request), episode(request, id), body.expected_revision, body.pages, body.title)
        return service.view(store(request), ep)

    @r.delete("/{id}", status_code=204)
    async def delete_episode(id: str, request: Request):
        """The episode and its exports. The images its jobs made stay (hidden from the gallery;
        cleaning them up is not part of phase 1)."""
        episode(request, id)
        store(request).delete(Episode, id)
        shutil.rmtree(service.exports_dir(settings.data_dir, id), ignore_errors=True)

    @r.post("/{id}/runs", response_model=RunOut, status_code=202)
    async def start_run(id: str, body: RunIn, request: Request):
        submit = request.app.state.queue.submit
        return call(service.start_render, store(request), submit, episode(request, id), body.expected_revision,
                    body.request_id, body.panel_ids[0])  # fmt: skip

    @r.get("/{id}/assets", response_model=list[Artifact])
    async def episode_assets(id: str, request: Request):
        """Every image the episode's renders and imports made, the ones no panel uses included."""
        episode(request, id)
        return store(request).episode_artifacts(id)

    @r.post("/{id}/imports", response_model=EpisodeDoc)
    async def import_image(id: str, request: Request, file: UploadFile, panel_id: str = Form(), expected_revision: int = Form()):
        """An image file as a panel's art, stored under a comic.import job (never the gallery)."""
        ep = episode(request, id)
        if ep.revision != expected_revision:
            raise HTTPException(409, f"the episode changed since revision {expected_revision}; reload it")
        if service.panel(service.pages(ep), panel_id) is None:
            raise HTTPException(422, f"no panel {panel_id} in this episode")
        data = await file.read(storage.UPLOAD_BYTES + 1)
        if len(data) > storage.UPLOAD_BYTES:
            raise HTTPException(422, f"file over {storage.UPLOAD_BYTES // 1024**2} MB")
        try:
            image = await asyncio.to_thread(storage.read_upload, data, "image")
        except ValueError as e:
            raise HTTPException(422, str(e))
        params = {"filename": (file.filename or "")[:255], "kind": "image"}
        art, _ = await request.app.state.queue.upload(
            Output(image=image, seed=None, params=params),
            pipeline="comic.import",
            request={**params, "episode_id": id, "panel_id": panel_id},
        )
        ep = call(service.set_image, store(request), episode(request, id), expected_revision, panel_id, art.id)
        return service.view(store(request), ep)

    @r.get("/{id}/pages/{page_id}/svg")
    async def page_svg(id: str, page_id: str, request: Request):
        """The stored page as its canonical SVG."""
        page = call(service.page_of, episode(request, id), page_id)
        read = service.artifact_bytes(store(request), settings.data_dir, page)
        return Response(await asyncio.to_thread(render.page_svg, page, read), media_type="image/svg+xml")

    @r.post("/{id}/preview")
    async def preview(id: str, body: PreviewIn, request: Request):
        """A draft page (unsaved text) as the SVG a save and export would give; nothing is stored."""
        ep = episode(request, id)
        page = call(service.page_of, ep, str(body.page.get("id")))
        try:
            draft = Page.model_validate(body.page)
        except ValidationError as e:
            raise _422(e)
        stored = {str(p.id): p for p in page.panels}
        for p in draft.panels:
            kept = stored.get(str(p.id))
            p.image_id = kept.image_id if kept else None
        read = service.artifact_bytes(store(request), settings.data_dir, draft)
        return Response(await asyncio.to_thread(render.page_svg, draft, read), media_type="image/svg+xml")

    @r.post("/{id}/exports", response_model=list[ExportOut])
    async def export(id: str, body: ExportIn, request: Request):
        """Each page as a W × H PNG, written below the data directory; download by the ids."""
        ep = episode(request, id)
        if ep.revision != body.expected_revision:
            raise HTTPException(409, f"the episode changed since revision {body.expected_revision}; save or reload first")
        wanted = [call(service.page_of, ep, pid) for pid in body.page_ids]
        for page in wanted:
            if (why := service.unfinished(page)) is not None:
                raise HTTPException(422, why)
        read = service.artifact_bytes(store(request), settings.data_dir, *wanted)

        def make(page):
            return service.export_png(ep, page, render.page_png(render.page_svg(page, read)), settings.data_dir)

        entries = [await asyncio.to_thread(make, page) for page in wanted]
        if not service.record_exports(store(request), id, entries):  # deleted while rendering
            shutil.rmtree(service.exports_dir(settings.data_dir, id), ignore_errors=True)
            raise HTTPException(404, "episode not found")
        return entries

    @r.get("/{id}/exports/{export_id}")
    async def export_file(id: str, export_id: str, request: Request):
        entry = service.state(episode(request, id))["exports"].get(export_id)
        if entry is None:
            raise HTTPException(404, "export not found")
        ep = episode(request, id)
        page = next((p for p in service.pages(ep) if str(p.id) == entry["page_id"]), None)
        name = f"{ep.title}-p{page.index + 1 if page else 0}.png"
        return FileResponse(settings.data_dir / entry["path"], media_type="image/png", filename=name)

    return r
