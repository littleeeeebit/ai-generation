"""HTTP + WebSocket API. Bound to 127.0.0.1 by the server; the guards below keep browser pages out."""

import asyncio
import json
import logging
import os
import shutil
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal

from fastapi import (
    BackgroundTasks,
    FastAPI,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
    WebSocket,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from studio import settings as settings_mod
from studio import storage
from studio.api.events import Hub
from studio.engine import attention, catalogue, lora
from studio.engine import tagger as tagger_mod
from studio.engine import tags as tags_mod
from studio.engine.llm import Expander
from studio.engine.registry import gpu_name
from studio.engine.tagger import Tagger
from studio.jobs.queue import JobQueue, load_still
from studio.jobs.store import Artifact, ArtifactTag, Job, LoraMeta, Store
from studio.pipelines.base import Output, Pipeline
from studio.settings import Settings

log = logging.getLogger(__name__)

# The exit code that asks the Tauri shell to start the backend again (POST /restart).
RESTART_EXIT = 75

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
    # Per model: loads from disk and moves back from system RAM since the backend started.
    loads: dict[str, int]
    moves: dict[str, int]
    tag_seconds: float | None  # the tagger's last call (the first one includes loading it)


class SettingInfo(BaseModel):
    name: str
    kind: str  # settings.Var.kind
    help: str
    default: str
    choices: list[str]
    editable: bool
    # Where the value the next start reads comes from. A variable in the real environment wins
    # over the file, so editing the file does nothing for it.
    source: Literal["environment", "file", "default"]
    value: str | None  # what the next start reads; None for the default, and always for a secret
    set: bool  # the next start reads a value (the only thing said about a secret)
    running: str | None  # what the running backend uses; never a secret's
    pending: bool  # the next start reads something else than the running backend: restart


class ModelFile(BaseModel):
    path: str
    present: bool
    size: int
    in_place: bool  # read from ComfyUI's folder (temporary)


class ModelInfo(BaseModel):
    name: str
    title: str
    family: str  # catalogue.FAMILIES
    pipelines: list[str]  # that cannot run without it
    files: list[ModelFile]
    present: bool
    size: int
    location: Literal["data", "comfyui", "ollama"]
    residency: Literal["gpu", "ram", "disk"] | None  # None: not held by the model registry
    resident: str | None  # the name POST /models/{name}/unload takes
    fetch: str | None  # the command that gets what is missing


class TagSuggestion(BaseModel):
    name: str
    type: int  # Gelbooru tag type
    count: int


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
    expert: Literal["high", "low"] | None  # Wan: the expert this file is for; None is both
    pair: str | None  # Wan: the name shared with its partner, the high/low token as "*"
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


class Uploaded(BaseModel):
    artifact: Artifact
    # The WD tagger's prompt for an image; None for a mask or when the tagger is not installed.
    suggested_prompt: str | None


def _tag_list(text: str) -> list[str]:
    """A search parameter's comma-separated tags, as they are stored."""
    return [t for t in map(tags_mod.normalise, text.split(",")) if t]


def create_app(
    settings: Settings,
    pipelines: dict[str, Pipeline],
    engine,
    expander: Expander | None = None,
    tagger: Tagger | None = None,
) -> FastAPI:
    expander = expander or Expander(settings)
    tagger = tagger or Tagger(settings.tagger_dir)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        store = Store(settings.db_path)
        queue = JobQueue(
            store, pipelines, engine, hub, settings.data_dir, settings.loras_dir, tagger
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
    # studio.server sets `shutdown` (stop serving) and exits with `exit_code` once it has stopped.
    app.state.shutdown, app.state.exit_code = None, 0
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

    async def tag(store: Store, art_id: int, image) -> list[tagger_mod.Tag]:
        """Run the tagger off the event loop and store what it found."""
        found_tags = await asyncio.to_thread(tagger.tag, image)
        store.set_tags(art_id, found_tags)
        return found_tags

    def idle(request: Request) -> None:
        """Refuse what would pull the ground from under a running job."""
        if request.app.state.queue.busy:
            raise HTTPException(409, "a job is running; wait for it or cancel it first")

    @app.get("/health", response_model=Health)
    async def health(request: Request):
        return {
            "ready": True,
            "gpu": request.app.state.gpu,
            "attention": attention.active,
            "model": engine.loaded,
            "loads": dict(engine.loads),
            "moves": dict(engine.moves),
            "tag_seconds": getattr(tagger, "last_seconds", None),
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

    @app.get("/jobs", response_model=list[Job])
    async def queue(request: Request):
        """The queue: the running job and those waiting, in the order they run."""
        return store(request).jobs("running", "queued")

    @app.get("/jobs/{id}", response_model=Job)
    async def get_job(id: int, request: Request):
        return found(store(request).get(Job, id), "job")

    @app.get("/jobs/{id}/artifacts", response_model=list[Artifact])
    async def job_artifacts(id: int, request: Request):
        """A finished job's results, for a client that missed their artifact.created events."""
        found(store(request).get(Job, id), "job")
        return store(request).job_artifacts(id)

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
        tags: str = Query("", description="comma-separated; every one must be present"),
        exclude: str = Query("", description="comma-separated; none may be present"),
        min_score: float = Query(0.35, ge=0, le=1),
    ):
        items = store(request).artifacts(cursor, limit, _tag_list(tags), _tag_list(exclude), min_score)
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
        return FileResponse(settings.data_dir / art.path)  # type from the suffix; ranges served

    @app.get("/artifacts/{id}/poster")
    async def artifact_poster(id: int, request: Request):
        """A still for tiles: a video's first frame (JPEG, 512 px long side), an image itself."""
        art = found(store(request).get(Artifact, id), "artifact")
        return FileResponse(storage.poster_path(settings.data_dir / art.path))

    @app.get("/artifacts/{id}/tags", response_model=list[ArtifactTag])
    async def artifact_tags(id: int, request: Request):
        """Stored tags; an image or video never tagged is tagged now."""
        art = found(store(request).get(Artifact, id), "artifact")
        rows = store(request).tags(id)
        if rows:
            return rows
        if art.kind not in ("image", "video"):
            raise HTTPException(422, f"artifact #{id} is a {art.kind}")
        if not tagger.available:
            raise HTTPException(503, "the WD tagger is not installed (tools/fetch_models.py)")
        image = await asyncio.to_thread(load_still, settings.data_dir / art.path)
        await tag(store(request), id, image)
        return store(request).tags(id)

    @app.post("/uploads", response_model=Uploaded)
    async def upload(
        request: Request,
        file: UploadFile,
        # control: a sketch drawn in the app, for the `any` control
        kind: Literal["image", "mask", "control", "video"] = Form("image"),
        parent: int | None = Form(None),  # a mask or sketch: the image it was drawn on
    ):
        if kind == "video":
            if parent is not None:
                raise HTTPException(422, "a video takes no parent")
            return await upload_video(request, file)
        data = await file.read(storage.UPLOAD_BYTES + 1)
        if len(data) > storage.UPLOAD_BYTES:
            raise HTTPException(422, f"file over {storage.UPLOAD_BYTES // 1024**2} MB")
        parents = []
        if parent is not None:
            p = store(request).get(Artifact, parent)
            if kind == "image" or p is None or p.kind != "image":
                raise HTTPException(422, "parent must name an image, and only for a mask or sketch")
            parents = [parent]
        try:
            image = await asyncio.to_thread(storage.read_upload, data, kind)
        except ValueError as e:
            raise HTTPException(422, str(e))
        params = {"filename": (file.filename or "")[:255], "kind": kind}
        if kind == "control":
            params["type"] = "sketch"
        out = Output(
            image=image,
            seed=None,
            params=params,
            parents=parents,
            kind=kind,
        )
        art = await request.app.state.queue.upload(out)
        prompt = None
        if kind == "image" and tagger.available:
            try:
                prompt = tagger_mod.to_prompt(await tag(store(request), art.id, image))
            except Exception:
                log.exception("tagging artifact %s failed", art.id)
        return {"artifact": art, "suggested_prompt": prompt}

    async def upload_video(request: Request, file: UploadFile) -> dict:
        """MP4, WebM or MOV up to VIDEO_BYTES, stored as the house MP4. Starlette has already
        spooled the body to a temporary file; it is copied into scratch for ffmpeg."""
        if file.content_type not in storage.VIDEO_TYPES:
            raise HTTPException(422, f"{file.content_type or 'unknown'} is not accepted; send MP4, WebM or MOV")
        if file.size is None or file.size > storage.VIDEO_BYTES:
            raise HTTPException(422, f"file over {storage.VIDEO_BYTES // 1024**3} GB")
        queue: JobQueue = request.app.state.queue
        queue.scratch.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=queue.scratch, ignore_cleanup_errors=True) as tmp:
            src, house = Path(tmp) / "upload", Path(tmp) / "house.mp4"

            def copy():
                with open(src, "wb") as f:
                    shutil.copyfileobj(file.file, f, 1 << 20)

            await asyncio.to_thread(copy)
            try:
                await asyncio.to_thread(storage.read_video_upload, src, house)
            except ValueError as e:
                raise HTTPException(422, str(e))
            params = {"filename": (file.filename or "")[:255], "kind": "video"}
            art = await queue.upload(Output(file=house, kind="video", seed=None, params=params))
        if tagger.available:  # its poster, for gallery search
            try:
                await tag(store(request), art.id, await asyncio.to_thread(load_still, settings.data_dir / art.path))
            except Exception:
                log.exception("tagging artifact %s failed", art.id)
        return {"artifact": art, "suggested_prompt": None}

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

    @app.get("/tags/suggest", response_model=list[TagSuggestion])
    async def suggest_tags(q: str = "", limit: int = Query(10, ge=1, le=50)):
        """Dictionary tags starting with `q`, most used first; empty without the dictionary."""
        rows = await asyncio.to_thread(tags_mod.suggest, settings.tags_path, q, limit)
        return [{"name": n, "type": t, "count": c} for n, t, c in rows]

    def setting_rows() -> list[dict]:
        file = settings_mod.read_env(settings.env_path)
        out = []
        for var in settings_mod.KNOWN.values():
            now = os.environ.get(var.name) or None
            env = var.name in settings.from_environment
            nxt = now if env else file.get(var.name)
            secret = var.kind == "secret"
            out.append({
                "name": var.name, "kind": var.kind, "help": var.help, "default": var.default,
                "choices": list(var.choices), "editable": var.editable,
                "source": "environment" if env else "file" if nxt is not None else "default",
                "value": None if secret else nxt,
                "set": nxt is not None,
                "running": None if secret else now,
                "pending": nxt != now,
            })
        return out

    @app.get("/settings", response_model=list[SettingInfo])
    async def get_settings():
        return setting_rows()

    @app.patch("/settings", response_model=list[SettingInfo])
    async def patch_settings(body: dict[str, Any]):
        """{name: value | null}: written to the env file, applied on restart. Every value is
        checked before any is written."""
        try:
            changes = {name: settings_mod.check(name, value) for name, value in body.items()}
        except ValueError as e:
            raise HTTPException(422, str(e))
        await asyncio.to_thread(settings_mod.write_env, settings.env_path, changes)
        log.info("settings file: %s changed", ", ".join(changes))  # names only, never a value
        return setting_rows()

    @app.post("/restart", status_code=202)
    async def restart(request: Request, background: BackgroundTasks):
        """Stop serving once this answer is out, and exit with RESTART_EXIT; the Tauri shell
        starts the backend again. Queued jobs wait for the new one."""
        idle(request)
        if request.app.state.shutdown is None:
            raise HTTPException(503, "this backend was not started by studio.server")
        request.app.state.exit_code = RESTART_EXIT
        background.add_task(request.app.state.shutdown)
        return {"exit_code": RESTART_EXIT}

    @app.get("/models", response_model=list[ModelInfo])
    async def list_models():
        local = await asyncio.to_thread(expander.status)
        return await asyncio.to_thread(catalogue.report, settings, engine.status(), local["local"]["models"])

    @app.post("/models/{name}/unload", response_model=dict[str, str])
    async def unload_model(name: str, request: Request):
        """Drop a model from VRAM and system RAM; the next job that needs it loads it again."""
        idle(request)
        try:
            # ponytail: on the event loop, so no job can start mid-drop; it blocks the loop ~1 s.
            engine.unload(name)
        except KeyError:
            raise HTTPException(404, f"no model {name!r} is held")
        return engine.status()

    @app.websocket("/events")
    async def events(ws: WebSocket):
        if ws.headers.get("origin") not in ORIGINS:
            await ws.close(code=1008)  # before accept(): the handshake is refused
            return
        await hub.serve(ws)

    return app
