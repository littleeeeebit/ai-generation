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
from studio.comic import lettering, render, service
from studio.comic.models import DEFAULT_PAGES, MAX_PAGES, EpisodeSettings, Page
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
    settings: EpisodeSettings | None = None  # the lettering limits; the pages are checked against these


class EpisodeSummary(BaseModel):
    id: str
    title: str
    revision: int
    page_count: int
    updated_at: datetime


class PanelStage(BaseModel):
    status: str  # running | review | accepted | failed | cancelled | stale, as the saved panel reads it
    run_status: str  # the run's own: review or accepted where `status` says the panel changed since
    run_id: str
    job_id: int
    input_hash: str  # what the run rendered
    outputs: list[int]
    error: str | None
    image_hash: str | None  # what the panel's image was rendered from; None for an import
    image_stale: bool  # the saved panel no longer hashes as its image did
    cancelling: bool  # cancel asked; the job stops at its next step


class Attention(BaseModel):
    target: str  # a panel id
    message: str


class ExportEntry(BaseModel):
    id: str
    page_id: str
    format: str
    width: int
    height: int
    created_at: datetime
    stale: bool  # the page changed since


class EpisodeDoc(BaseModel):
    id: str
    title: str
    revision: int
    created_at: datetime
    updated_at: datetime
    settings: EpisodeSettings
    pages: list[dict[str, Any]]  # studio.comic.models.Page
    panels: dict[str, PanelStage]  # panel id -> its current render run
    attention: list[Attention]  # what reconciling found that the user should decide or know
    exports: list[ExportEntry]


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


class AcceptIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int
    run_id: str
    input_hash: str


class PreviewIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    page: dict[str, Any]  # a draft page; its panels' images are the stored ones


class Lettered(BaseModel):
    """How a bubble or an SFX of the preview is lettered, in page pixels. Bubble geometry is in
    its unrotated frame; `rotation` turns it about the centre of `box`."""

    id: str
    kind: Literal["bubble", "sfx"]
    box: tuple[float, float, float, float]  # x, y, w, h as drawn: a bubble may have grown to fit
    rotation: float
    interior: tuple[float, float, float, float] | None  # where a bubble's text may go
    line_boxes: list[tuple[float, float, float, float]]  # each line's 1 em box
    font_id: str
    font_px: float
    overflow: bool  # fits at no size down to lettering.MIN_PX: an export refuses the page
    grown: bool  # drawn larger than its stored box, within its panel, to fit


class PreviewOut(BaseModel):
    svg: str
    input_hashes: dict[str, str]  # panel id -> the draft panel's input hash, as service.input_hash
    objects: list[Lettered]  # every bubble and SFX that draws text
    font_manifest_hash: str  # the bundled fonts the SVG was lettered with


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
        """The episode with its ended runs reconciled against their jobs and saved images."""
        return service.view(store(request), service.reconcile(store(request), episode(request, id)))

    @r.patch("/{id}", response_model=EpisodeDoc)
    async def patch_episode(id: str, body: EpisodePatch, request: Request):
        ep = call(service.save, store(request), episode(request, id), body.expected_revision, body.pages, body.title,
                  body.settings)  # fmt: skip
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

    @r.post("/{id}/runs/{run_id}/cancel", response_model=EpisodeDoc, status_code=202)
    async def cancel_run(id: str, run_id: str, request: Request):
        """Idempotent: a run that already ended stays as it is. A running job stops at its next
        step, so the run may still read `running` in this response."""
        ep = call(service.cancel, store(request), request.app.state.queue.cancel, episode(request, id), run_id)
        return service.view(store(request), ep)

    @r.post("/{id}/stages/{stage}/accept", response_model=EpisodeDoc)
    async def accept_stage(id: str, stage: Literal["render"], body: AcceptIn, request: Request):
        ep = call(service.accept, store(request), episode(request, id), body.expected_revision, stage, body.run_id, body.input_hash)
        return service.view(store(request), ep)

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

    @r.post("/{id}/preview", response_model=PreviewOut)
    async def preview(id: str, body: PreviewIn, request: Request):
        """A draft page as the SVG a save and export would give, with each panel's input hash so
        the editor shows what an unsaved edit makes stale, and how each line and sound is lettered
        (the same layout the export draws); nothing is stored. Limits are checked on save, not here."""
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

        def make():
            layouts = lettering.page(draft)
            return render.page_svg(draft, read, layouts), layouts

        svg, layouts = await asyncio.to_thread(make)
        kinds = {str(b.id): "bubble" for b in draft.bubbles}
        return {
            "svg": svg,
            "input_hashes": {str(p.id): service.input_hash(p) for p in draft.panels},
            "objects": [
                {"id": k, "kind": kinds.get(k, "sfx"), "box": v.box, "rotation": v.rotation, "interior": v.interior,
                 "line_boxes": v.line_boxes, "font_id": v.font_id, "font_px": v.font_px, "overflow": v.overflow,
                 "grown": v.grown}
                for k, v in layouts.items()
            ],
            "font_manifest_hash": lettering.manifest_hash(),
        }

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
