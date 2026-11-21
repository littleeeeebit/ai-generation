"""HTTP + WebSocket API. Bound to 127.0.0.1 by the server; the guards below keep browser pages out."""

import asyncio
import json
import logging
import os
import shutil
import tempfile
import uuid
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any, Literal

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
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    ValidationInfo,
    model_validator,
)
from sqlalchemy.exc import IntegrityError

from studio import settings as settings_mod
from studio import storage
from studio.api import comic as comic_api
from studio.api import panorama as panorama_api
from studio.api.events import Hub
from studio.comic import export as comic_export
from studio.comic import runner as comic_runner
from studio.comic import service as comic_service
from studio.comic import cast_stage
from studio.engine import attention, catalogue, lora
from studio.engine import comic_dependencies
from studio.engine import tagger as tagger_mod
from studio.engine import tags as tags_mod
from studio.engine.llm import Expander
from studio.engine.registry import gpu_name
from studio.engine.tagger import Tagger
from studio.jobs.queue import JobQueue, load_still
from studio.jobs.store import (
    Artifact,
    ArtifactTag,
    Character,
    Episode,
    Job,
    LoraMeta,
    Store,
    now,
)
from studio.pipelines import cast
from studio.pipelines.anima_base import AnimaRequest, LoraRef, artifact
from studio.pipelines.base import Output, Pipeline
from studio.pipelines.h3 import H3LoraRef, H3Request, Ref2VARequest
from studio.pipelines.i2v_wan22 import I2VRequest, WanLoraRef
from studio.recipes import character as character_recipe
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


class ModelInfo(BaseModel):
    name: str
    title: str
    family: str  # catalogue.FAMILIES
    pipelines: list[str]  # that cannot run without it
    files: list[ModelFile]
    present: bool
    size: int
    location: Literal["data", "ollama"]
    residency: Literal["gpu", "ram", "disk"] | None  # None: not held by the model registry
    resident: str | None  # the name POST /models/{name}/unload takes
    fetch: str | None  # the command that gets what is missing
    downloadable: bool = False


class ComicDependency(BaseModel):
    name: str
    ready: bool
    destination: str
    installable: bool


class ComicInstallation(BaseModel):
    status: Literal["idle", "downloading", "validating", "ready", "failed"]
    downloaded: int
    total: int | None
    error: str | None


class ModelDownloadState(ComicInstallation):
    status: Literal["idle", "downloading", "validating", "cancelling", "cancelled", "ready", "failed"]


class ComicDependencies(BaseModel):
    instance_id: str
    models_directory: str
    ready: bool
    dependencies: list[ComicDependency]
    installation: ComicInstallation


class ComicInstallIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    instance_id: str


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
    models: list[str]  # gemini, deepseek: the ids it accepts; local: installed in Ollama
    reason: str | None  # why it is not ready
    translates_with: str | None = None  # local: the hosted provider a Korean idea is sent to first


class LlmInfo(BaseModel):
    gemini: LlmProvider
    deepseek: LlmProvider
    local: LlmProvider


class Uploaded(BaseModel):
    artifact: Artifact
    # The tagger's prompt for an image; None for a mask or when the tagger is not installed.
    suggested_prompt: str | None


class CharacterLoras(BaseModel):
    """A sheet's LoRAs per family, under the same rules and caps as a request's."""

    model_config = ConfigDict(extra="forbid")

    anima: list[LoraRef] = Field([], max_length=cast.max_length(AnimaRequest, "loras"))
    wan: list[WanLoraRef] = Field([], max_length=cast.max_length(I2VRequest, "loras"))
    h3: list[H3LoraRef] = Field([], max_length=cast.max_length(H3Request, "loras"))


Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class CharacterPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Name | None = None
    tags: str | None = Field(None, max_length=2000)
    loras: CharacterLoras | None = None
    references: list[int] | None = Field(None, max_length=cast.max_length(Ref2VARequest, "references"))
    note: str | None = Field(None, max_length=2000)

    @model_validator(mode="after")
    def _references(self, info: ValidationInfo):
        for i, id in enumerate(self.references or ()):
            try:
                artifact(info, id, "image", f"references[{i}]")
            except ValueError:
                if (info.context or {}).get("artifacts") is None:
                    raise  # no lookup: fail closed, as every request does
                raise ValueError(f"참고 그림 {i + 1}: 그림 #{id}이 없거나 그림이 아님") from None
        return self


class CharacterCastSlot(comic_api.CastRevision):
    episode_id: uuid.UUID
    slot_id: uuid.UUID


class CharacterIn(CharacterPatch):
    name: Name
    cast_slot: CharacterCastSlot | None = None


SHEET_FIELDS = {"name": "이름", "tags": "태그", "note": "메모", "references": "참고 그림", "loras": "LoRA"}


def sheet_error(err: dict) -> str:
    """One validation error of a character sheet, as the editor says it."""
    loc = err["loc"]
    field = SHEET_FIELDS.get(loc[0], str(loc[0])) if loc else ""
    if loc[:1] == ("loras",) and len(loc) > 1:  # the family's slot, as the card's warnings name it
        field = f"{ {'anima': 'Anima', 'wan': 'Wan', 'h3': 'H3'}.get(loc[1], loc[1]) } 칸"
    ctx, kind = err.get("ctx") or {}, err["type"]
    if kind == "string_too_long":
        msg = f"{ctx['max_length']}자까지만 받음"
    elif kind == "too_long":
        msg = f"{ctx['max_length']}개까지만 받음"
    elif kind == "string_too_short":
        msg = "비어 있으면 안 됨"
    elif kind == "greater_than_equal":
        msg = f"{ctx['ge']} 이상이어야 함"
    elif kind == "less_than_equal":
        msg = f"{ctx['le']} 이하여야 함"
    elif kind == "value_error":  # our validators' own messages, already Korean
        msg = err["msg"].removeprefix("Value error, ")
    else:
        msg = "값이 올바르지 않음"
    return f"{field}: {msg}" if field else msg


class CharacterInfo(BaseModel):
    id: int
    name: str
    tags: str
    loras: dict[str, list[dict]]
    references: list[int]
    note: str
    created_at: datetime
    updated_at: datetime
    # What no longer validates since it was saved (a LoRA file removed, a reference deleted): the
    # sheet still loads, and a job that uses it fails naming the missing piece.
    warnings: list[str]


class Appearance(BaseModel):
    tags: str  # the image's character and appearance tags, as a prompt (pipelines.cast.appearance)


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
    installer = comic_dependencies.Installer(settings.models_dir)
    downloads: dict[str, comic_dependencies.ModelDownload] = {}

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        store = Store(settings.db_path)
        queue = JobQueue(
            store, pipelines, engine, hub, settings.data_dir, settings.loras_dir, tagger
        )
        queue.context['anima_int8'] = settings.anima_int8
        app.state.gpu = await asyncio.to_thread(gpu_name)
        await queue.start()
        comic_service.recover(store)  # after the queue marked what the last process lost
        comic_export.recover(store, settings.data_dir)  # an export the last process was writing failed
        runner = comic_runner.Runner(store, queue, settings)
        runner.recover()  # an episode run the last process was driving reads interrupted
        app.state.store, app.state.queue, app.state.runner = store, queue, runner
        try:
            yield
        finally:
            for transfer in downloads.values():
                transfer.cancel()
            await asyncio.gather(*(d.task for d in downloads.values() if d.task is not None))
            if installer.task is not None:
                await installer.task
            await runner.stop()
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
    app.include_router(comic_api.router(settings))
    app.include_router(panorama_api.router(settings))

    def store(request: Request) -> Store:
        return request.app.state.store

    def found(row, what: str):
        if row is None:
            raise HTTPException(404, f"{what} not found")
        return row

    async def tag(store: Store, art_id: int, image) -> list[tagger_mod.Tag]:
        """Run the tagger off the event loop and store what it found. No job ends after it, so
        the event tells an open drawer and a tag search that the tags (and adherence) are in."""
        found_tags = await asyncio.to_thread(tagger.tag, image)
        store.set_tags(art_id, found_tags, tagger.vocabulary())
        hub.publish("artifact.tagged", id=art_id)
        return found_tags

    def idle(request: Request) -> None:
        """Refuse what would pull the ground from under a running job."""
        if request.app.state.queue.busy:
            raise HTTPException(409, "작업이 도는 중: 끝나길 기다리거나 먼저 취소한다")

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
            raise HTTPException(503, f"the tagger is not installed; run `{tagger_mod.FETCH}`")
        image = await asyncio.to_thread(load_still, settings.data_dir / art.path)
        await tag(store(request), id, image)
        return store(request).tags(id)

    @app.get("/artifacts/{id}/appearance", response_model=Appearance)
    async def artifact_appearance(id: int, request: Request):
        """The tags a character sheet made from this image starts with."""
        rows = await artifact_tags(id, request)
        found = [tagger_mod.Tag(r.tag, r.category, r.score) for r in rows]
        scored = []
        if cast.uncoloured(found, tagger.vocabulary()):  # the picture again, for the garment's colour
            art = store(request).get(Artifact, id)
            scored = await asyncio.to_thread(tagger.scores, load_still(settings.data_dir / art.path))
        return {"tags": cast.appearance(found, scored)}

    @app.post("/uploads", response_model=Uploaded)
    async def upload(
        request: Request,
        file: UploadFile,
        # control: a sketch drawn in the app, for the `any` control
        kind: Literal["image", "mask", "control", "video", "rgba", "red-mask"] = Form("image"),
        parent: int | None = Form(None),  # a mask or sketch: the image it was drawn on
    ):
        if kind == "video":
            if parent is not None:
                raise HTTPException(422, "a video takes no parent")
            return await upload_video(request, file)
        data = await file.read(storage.UPLOAD_BYTES + 1)
        if len(data) > storage.UPLOAD_BYTES:
            raise HTTPException(422, f"file over {storage.UPLOAD_BYTES // 1024**2} MB")
        artifact_kind = {"rgba": "image", "red-mask": "mask"}.get(kind, kind)
        parents = []
        if parent is not None:
            p = store(request).get(Artifact, parent)
            if artifact_kind == "image" or p is None or p.kind != "image":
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
            kind=artifact_kind,
        )
        art, found_tags = await request.app.state.queue.upload(out)
        prompt = tagger_mod.to_prompt(found_tags) if artifact_kind == "image" and found_tags is not None else None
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
                media = await asyncio.to_thread(storage.read_video_upload, src, house)
            except ValueError as e:
                raise HTTPException(422, str(e))
            params = {"filename": (file.filename or "")[:255], "kind": "video",
                      "source_frames": media["frames"], "source_fps": media["fps"]}
            art, _ = await queue.upload(Output(file=house, kind="video", seed=None, params=params))  # poster tagged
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

    def character_info(row: Character, context: dict) -> dict:
        warnings = []
        for family, label, Ref in (("anima", "Anima", LoraRef), ("wan", "Wan", WanLoraRef), ("h3", "H3", H3LoraRef)):
            for ref in row.loras.get(family, []):
                try:
                    Ref.model_validate(ref, context=context)
                except ValidationError as e:
                    msg = e.errors()[0]["msg"].removeprefix("Value error, ")
                    warnings.append(f"{label} 칸 — {msg}")
        for id in row.references:
            if context["artifacts"](id) is None:
                warnings.append(f"참고 그림 #{id}이 지워짐")
        return {**row.model_dump(), "warnings": warnings}

    def character_values(body: dict, Model: type[CharacterPatch], request: Request) -> dict:
        """The given fields of a sheet, validated as a request's LoRAs and artifacts are."""
        try:
            checked = Model.model_validate(body, context=request.app.state.queue.context)
        except ValidationError as e:
            # The character editor shows this text as it comes.
            raise HTTPException(422, " · ".join(sheet_error(err) for err in e.errors()))
        # Defaults filled inside a LoRA ref, so the sheet says what a job will run.
        return {k: v for k, v in checked.model_dump().items() if k in checked.model_fields_set and v is not None}

    def save_character(write) -> Character:
        try:
            return write()
        except IntegrityError:
            raise HTTPException(409, "같은 이름의 캐릭터가 이미 있음")

    @app.get("/characters", response_model=list[CharacterInfo])
    async def list_characters(request: Request):
        context, rows = request.app.state.queue.context, store(request).characters()
        return await asyncio.to_thread(lambda: [character_info(r, context) for r in rows])

    @app.post("/characters", response_model=CharacterInfo, status_code=201)
    async def create_character(body: dict[str, Any], request: Request):
        values = character_values(body, CharacterIn, request)
        origin = values.pop("cast_slot", None)
        if origin is None:
            row = save_character(lambda: store(request).add(Character(**values)))
        else:
            ep = store(request).get(Episode, str(origin["episode_id"]))
            if ep is None:
                raise HTTPException(404, "에피소드가 없습니다.")
            try:
                row = save_character(lambda: cast_stage.create_sheet(store(request), ep, origin["expected_revision"],
                                                                     str(origin["slot_id"]), values))
            except comic_service.Conflict as e:
                raise HTTPException(409, str(e))
            except comic_service.Invalid as e:
                raise HTTPException(422, str(e))
        return character_info(row, request.app.state.queue.context)

    @app.patch("/characters/{id}", response_model=CharacterInfo)
    async def patch_character(id: int, body: dict[str, Any], request: Request):
        if store(request).get(Character, id) is None:
            raise HTTPException(404, "이미 지워진 캐릭터")
        values = character_values(body, CharacterPatch, request)
        row = save_character(lambda: store(request).update(Character, id, **values, updated_at=now()))
        return character_info(row, request.app.state.queue.context)

    @app.post("/characters/{id}/reference", response_model=Job, status_code=202)
    async def render_reference(id: int, request: Request):
        """Comic plan 24: the sheet's reference picture drawn on Anima (character.reference); the
        job puts it first among the sheet's references when it is done."""
        row = store(request).get(Character, id)
        if row is None:
            raise HTTPException(404, "이미 지워진 캐릭터")
        if not row.tags.strip():
            raise HTTPException(422, "태그가 있어야 참고 그림을 그릴 수 있음")
        if "character.reference" not in pipelines:
            raise HTTPException(404, "unknown pipeline 'character.reference'")
        try:
            return request.app.state.queue.submit("character.reference", {"character_id": id, "image": character_recipe.image_request(row)})
        except ValidationError as e:
            raise HTTPException(422, json.loads(e.json(include_url=False)))

    @app.delete("/characters/{id}", status_code=204)
    async def delete_character(id: int, request: Request):
        """The sheet only: the artifacts it names, and every result made with it, stay."""
        if not store(request).delete(Character, id):
            raise HTTPException(404, "이미 지워진 캐릭터")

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
            raise HTTPException(503, "studio.server로 시작한 백엔드가 아니라 스스로 다시 시작할 수 없음")
        request.app.state.exit_code = RESTART_EXIT
        background.add_task(request.app.state.shutdown)
        return {"exit_code": RESTART_EXIT}

    def dependency_report():
        installation = installer.state()
        deps = comic_dependencies.hybrid_dependencies(settings.models_dir, anima_int8=settings.anima_int8)
        return {"instance_id": installer.instance_id, "models_directory": str(settings.models_dir.resolve()),
                "ready": all(d["ready"] for d in deps), "dependencies": deps, "installation": installation}

    @app.get("/comic-dependencies", response_model=ComicDependencies)
    async def comic_readiness():
        return await asyncio.to_thread(dependency_report)

    @app.post("/comic-dependencies/charref/install", response_model=ComicDependencies)
    async def install_charref(body: ComicInstallIn):
        if body.instance_id != installer.instance_id:
            raise HTTPException(409, "The backend changed. Recheck dependencies before installing.")
        installer.start()
        return await asyncio.to_thread(dependency_report)

    @app.get("/models", response_model=list[ModelInfo])
    async def list_models():
        local = await asyncio.to_thread(expander.status)
        return await asyncio.to_thread(catalogue.report, settings, engine.status(), local["local"]["models"])

    def freefield_download(name: str):
        if name not in catalogue.FREEFIELD_DOWNLOADS:
            raise HTTPException(404, "Unknown Freefield model")
        if name not in downloads:
            downloads[name] = comic_dependencies.ModelDownload(settings.models_dir, name)
        return downloads[name]

    @app.post("/models/{name}/download", response_model=ModelDownloadState)
    async def start_model_download(name: str):
        return freefield_download(name).start()

    @app.get("/models/downloads", response_model=dict[str, ModelDownloadState])
    async def model_downloads():
        return {name: d.state() for name, d in downloads.items()}

    @app.delete("/models/{name}/download", response_model=ModelDownloadState)
    async def cancel_model_download(name: str):
        return freefield_download(name).cancel()

    @app.post("/models/{name}/unload", response_model=dict[str, str])
    async def unload_model(name: str, request: Request):
        """Drop a model from VRAM and system RAM; the next job that needs it loads it again."""
        idle(request)
        try:
            # ponytail: on the event loop, so no job can start mid-drop; it blocks the loop ~1 s.
            engine.unload(name)
        except KeyError:
            raise HTTPException(404, f"올라가 있지 않은 모델: {name!r}")
        return engine.status()

    @app.websocket("/events")
    async def events(ws: WebSocket):
        if ws.headers.get("origin") not in ORIGINS:
            await ws.close(code=1008)  # before accept(): the handshake is refused
            return
        await hub.serve(ws)

    return app
