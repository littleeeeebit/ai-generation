"""HTTP + WebSocket API. Bound to 127.0.0.1 by the server; the guards below keep browser pages out."""

import asyncio
import json
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Query, Request, WebSocket
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from studio.api.events import Hub
from studio.engine import attention, lora
from studio.engine.llm import Expander
from studio.engine.registry import gpu_name
from studio.jobs.queue import JobQueue
from studio.jobs.store import Artifact, Job, LoraMeta, Store
from studio.pipelines.base import Pipeline
from studio.settings import Settings

# The Tauri webview (Windows) and the Vite dev server. Shared by CORS (HTTP) and the /events
# handshake check, because Starlette's CORS middleware passes WebSocket scopes through untouched.
ORIGINS = ["http://tauri.localhost", "http://localhost:5173", "http://127.0.0.1:5173"]
# A DNS-rebinding page is same-origin with its own hostname, so CORS never fires; Host gives it away.
HOSTS = ["127.0.0.1", "localhost"]


class JobIn(BaseModel):
    pipeline: str
    request: dict


class Health(BaseModel):
    ready: bool
    gpu: str | None
    attention: str | None
    model: str | None


class PipelineInfo(BaseModel):
    name: str
    schema_: dict = Field(alias="schema")


class ArtifactPage(BaseModel):
    items: list[Artifact]
    next_cursor: int | None


class LoraInfo(BaseModel):
    name: str
    family: str
    blocks: int | None
    rank: int | None
    alpha: float | None
    has_te: bool
    top_tags: list[str]
    size: int
    mtime: float
    selectable: bool
    reason: str | None
    favourite: bool
    trigger_words: list[str]
    preview_artifact_id: int | None  # pinned by the user
    preview_id: int | None  # pinned, else the newest artifact that used this LoRA


class LoraPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    favourite: bool | None = None
    trigger_words: list[str] | None = None
    preview_artifact_id: int | None = None  # null unpins


class LlmProvider(BaseModel):
    ready: bool
    default_model: str
    models: list[str]  # gemini: the ids it accepts; local: installed in Ollama
    reason: str | None  # why it is not ready


class LlmInfo(BaseModel):
    gemini: LlmProvider
    local: LlmProvider


def create_app(
    settings: Settings,
    pipelines: dict[str, Pipeline],
    engine,
    expander: Expander | None = None,
) -> FastAPI:
    expander = expander or Expander(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        store = Store(settings.db_path)
        queue = JobQueue(
            store, pipelines, engine, hub, settings.data_dir, settings.loras_dir
        )
        app.state.gpu = await asyncio.to_thread(gpu_name)
        await queue.start()
        app.state.store, app.state.queue = store, queue
        try:
            yield
        finally:
            await queue.stop()
            store.close()

    hub = Hub()
    app = FastAPI(title="studio", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware, allow_origins=ORIGINS, allow_methods=["*"], allow_headers=["*"]
    )
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=HOSTS)

    def store(request: Request) -> Store:
        return request.app.state.store

    def found(row, what: str):
        if row is None:
            raise HTTPException(404, f"{what} not found")
        return row

    @app.get("/health", response_model=Health)
    async def health(request: Request):
        return {
            "ready": True,
            "gpu": request.app.state.gpu,
            "attention": attention.active,
            "model": engine.loaded,
        }

    @app.get(
        "/pipelines", response_model=list[PipelineInfo], response_model_by_alias=True
    )
    async def list_pipelines():
        return [
            {"name": p.name, "schema": p.Request.model_json_schema()}
            for p in pipelines.values()
        ]

    @app.post("/jobs", response_model=Job)
    async def submit(body: JobIn, request: Request):
        if body.pipeline not in pipelines:
            raise HTTPException(404, f"unknown pipeline {body.pipeline!r}")
        try:
            return request.app.state.queue.submit(body.pipeline, body.request)
        except ValidationError as e:
            raise HTTPException(422, json.loads(e.json(include_url=False)))

    @app.get("/jobs/{id}", response_model=Job)
    async def get_job(id: int, request: Request):
        return found(store(request).get(Job, id), "job")

    @app.delete("/jobs/{id}", response_model=Job)
    async def cancel_job(id: int, request: Request):
        job = found(request.app.state.queue.cancel(id), "job")
        if job.status not in ("queued", "running", "cancelled"):
            raise HTTPException(409, f"job is already {job.status}")
        return job

    @app.get("/artifacts", response_model=ArtifactPage)
    async def list_artifacts(
        request: Request,
        cursor: int | None = None,
        limit: int = Query(50, ge=1, le=200),
    ):
        items = store(request).artifacts(cursor, limit)
        return {
            "items": items,
            "next_cursor": items[-1].id if len(items) == limit else None,
        }

    @app.get("/artifacts/{id}", response_model=Artifact)
    async def get_artifact(id: int, request: Request):
        return found(store(request).get(Artifact, id), "artifact")

    @app.get("/artifacts/{id}/file")
    async def artifact_file(id: int, request: Request):
        art = found(store(request).get(Artifact, id), "artifact")
        return FileResponse(settings.data_dir / art.path, media_type="image/png")

    @app.get("/loras", response_model=list[LoraInfo])
    async def list_loras(request: Request):
        files = await asyncio.to_thread(lora.scan, settings.loras_dir)
        metas, newest = store(request).lora_metas(), store(request).newest_artifact_per_lora()
        out = []
        for f in files:
            meta = metas.get(f.name) or LoraMeta(name=f.name)
            out.append(
                {
                    **vars(f),
                    "selectable": f.selectable,
                    "favourite": meta.favourite,
                    "trigger_words": meta.trigger_words,
                    "preview_artifact_id": meta.preview_artifact_id,
                    "preview_id": meta.preview_artifact_id or newest.get(f.name),
                }
            )
        return out

    @app.patch("/loras/{name:path}", response_model=LoraMeta)
    async def patch_lora(name: str, body: LoraPatch, request: Request):
        try:
            lora.resolve(settings.loras_dir, name)
        except ValueError as e:
            raise HTTPException(422, str(e))
        values = {
            k: v
            for k, v in body.model_dump(exclude_unset=True).items()
            if v is not None or k == "preview_artifact_id"
        }
        if values.get("preview_artifact_id") is not None:
            found(store(request).get(Artifact, values["preview_artifact_id"]), "artifact")
        return store(request).patch_lora_meta(name, **values)

    @app.get("/llm", response_model=LlmInfo)
    async def llm_status():
        return await asyncio.to_thread(expander.status)

    @app.websocket("/events")
    async def events(ws: WebSocket):
        if ws.headers.get("origin") not in ORIGINS:
            await ws.close(code=1008)  # before accept(): the handshake is refused
            return
        await hub.serve(ws)

    return app
