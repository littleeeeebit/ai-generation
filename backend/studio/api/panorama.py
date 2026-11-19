"""Managed still scenes and immutable camera captures; no filesystem paths in requests."""

import asyncio
import io
import json
import math
import uuid
import zipfile
from contextlib import ExitStack
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException, Request, UploadFile
from fastapi.responses import Response
from PIL import Image, ImageOps
from pydantic import Field, ValidationError

from studio import panorama as pano, panorama_world as world, storage
from studio.panorama_media import SceneFrames, sources
from studio.panorama_timeline import at_frame
from studio.panorama_legacy import Import, import_scene
from studio.jobs.store import Artifact, Job, PanoramaCapture, PanoramaScene, PanoramaWorldState, now
from studio.pipelines.panorama_edit import EditRequest, check_workload
from studio.pipelines.base import ArtifactRef, Output
from studio.settings import Settings


class Save(pano.Model):
    revision: int = Field(ge=0)
    scene: pano.Scene


class Saved(pano.Model):
    id: str
    revision: int
    scene: pano.Scene


class Reinsert(pano.Model):
    revision: int = Field(ge=1)
    capture: str
    asset: int = Field(gt=0)


class Seam(pano.SeamSettings):
    revision: int = Field(ge=1)


class Generate(pano.Model):
    revision: int = Field(ge=1)
    capture: str | None = None
    prompt: str = Field(min_length=1, max_length=4000)
    seed: int = Field(123, ge=0, le=2**63 - 1)
    steps: int = Field(25, ge=1, le=100)
    cache: bool = False
    mode: Literal["capture", "outpaint", "seam", "anyangle"] = "capture"
    reference: int | None = Field(None, gt=0)
    adapter_strength: float = Field(1, ge=0, le=2)
    use_mask: bool = False


def router(settings: Settings):
    routes = APIRouter(prefix="/panoramas", tags=["panorama"])

    def store(request):
        return request.app.state.store

    def found(request, id):
        row = store(request).get(PanoramaScene, id)
        if row is None:
            raise HTTPException(404, "Panorama not found")
        return row

    def resolve(request, scene, visited=()):
        if scene.upstream is None:
            return scene
        source = scene.upstream
        if source.id in visited or len(visited) >= 16:
            raise HTTPException(422, "Scene inputs must be acyclic and at most 16 levels deep")
        parent = found(request, source.id)
        upstream = resolve(request, read_scene(request, parent, source.id), (*visited, source.id))
        snapshot = upstream.model_dump(exclude={"upstream"})
        snapshot["upstream"] = None
        local = scene.model_dump(exclude={"upstream"})
        merged = pano.inherit(source.snapshot, local, snapshot)
        # Output framing belongs to this editor; the input contributes scene objects.
        for key in ("title", "camera", "width", "seam"):
            merged[key] = local[key]
        merged["upstream"] = {"id": source.id, "revision": parent.revision, "snapshot": snapshot}
        try:
            return pano.Scene.model_validate(merged)
        except ValidationError as error:
            raise HTTPException(422, json.loads(error.json(include_url=False))) from None

    def read_scene(request, row, id):
        return store(request).read_panorama(row, id)

    def read_capture(request, capture):
        fields = store(request).panorama_fields("capture:" + capture.id, capture.revision)
        camera = json.loads(capture.camera)
        pano.restore_camera(camera, fields)
        return capture.model_copy(update={"camera": pano.Camera.model_validate(camera).model_dump_json()})

    def saved(request, row):
        return Saved(id=row.id, revision=row.revision,
                     scene=resolve(request, read_scene(request, row, row.id), (row.id,)))

    def artifact(request, id, *, media=False):
        row = store(request).get(Artifact, id)
        if row is None or row.kind not in ({"image", "video", "mask"} if media else {"image", "mask"}):
            raise HTTPException(422, f"Image artifact {id} is unavailable")
        path = (settings.data_dir / row.path).resolve()
        if not path.is_relative_to(settings.data_dir.resolve() / "outputs") or not path.is_file():
            raise HTTPException(422, f"Image artifact {id} is missing")
        return row, path

    def validate_assets(request, scene):
        try:
            paths = [world.asset_path(settings.data_dir, name) for name in {obj.geometry for obj in scene.world if obj.geometry}]
            if sum(path.stat().st_size for path in paths) > 4 * world.LIMIT:
                raise ValueError("Scene geometry exceeds 512 MiB")
            for name in {name for obj in scene.world for name in obj.depth_frames}:
                world.asset_path(settings.data_dir, name)
        except ValueError as error:
            raise HTTPException(422, str(error)) from None
        pixels = 0
        for id in scene.assets():
            row, _ = artifact(request, id, media=True)
            pixels += row.width * row.height
            if row.kind == "mask" or (scene.legacy and id in scene.legacy.layers.values() and row.kind != "image"):
                raise HTTPException(422, "Scene sources require images or videos, and painting layers require images")
            if id == scene.background and scene.legacy is None and row.width * 180 != row.height * scene.coverage:
                raise HTTPException(422, "A 360° background must be 2:1; a 180° background must be square")
        if pixels > 67_108_864:
            raise HTTPException(422, "Scene sources exceed 64 megapixels")

    def current(request, id, revision):
        row = found(request, id)
        if row.revision != revision:
            raise HTTPException(409, "Scene changed; reopen it before writing")
        scene = resolve(request, read_scene(request, row, row.id), (row.id,))
        validate_assets(request, scene)
        return row, scene

    async def draw(request, scene, camera=None, *, preview=False):
        def work():
            assets = sources(store(request), settings.data_dir, scene)
            with SceneFrames(scene, settings.data_dir, assets) as renderer:
                return renderer.render(scene.timeline.frame, camera is not None, preview)
        try:
            return await asyncio.to_thread(work)
        except ValueError as error:
            raise HTTPException(422, str(error)) from None

    async def save_image(request, image, params, parents=(), kind="image"):
        row, _ = await request.app.state.queue.upload(Output(image=image, seed=None, params=params,
                                                             parents=list(parents), kind=kind), pipeline="panorama", tag=False)
        return row

    @routes.get("", response_model=list[Saved])
    def listing(request: Request):
        # A broken input must not hide the source scene needed to repair it.
        return [Saved(id=row.id, revision=row.revision, scene=read_scene(request, row, row.id))
                for row in store(request).panoramas()]

    @routes.post("", response_model=Saved)
    def create(body: pano.Scene, request: Request):
        body = resolve(request, body)
        validate_assets(request, body)
        return saved(request, store(request).save_panorama(uuid.uuid4().hex, 0, body))

    @routes.post("/assets", response_model=Artifact)
    async def upload(request: Request, file: UploadFile):
        data = await file.read(storage.UPLOAD_BYTES + 1)
        if len(data) > storage.UPLOAD_BYTES:
            raise HTTPException(422, "Image exceeds the upload limit")

        def decode():
            with Image.open(io.BytesIO(data)) as image:
                if image.format not in storage.UPLOAD_FORMATS or not all(16 <= n <= 8192 for n in image.size):
                    raise ValueError("Use PNG, JPEG or WebP with sides between 16 and 8192 pixels")
                if image.width * image.height > 33_554_432:
                    raise ValueError("Image exceeds 32 megapixels")
                return ImageOps.exif_transpose(image).convert("RGBA")

        try:
            image = await asyncio.to_thread(decode)
        except (OSError, ValueError, Image.DecompressionBombError) as e:
            raise HTTPException(422, str(e)) from None
        return await save_image(request, image, {"filename": (file.filename or "")[:255]})

    @routes.post("/world-assets")
    async def upload_geometry(file: UploadFile):
        data = await file.read(world.LIMIT + 1)
        try:
            if len(data) > world.LIMIT:
                raise ValueError("World asset exceeds 128 MiB")
            return await asyncio.to_thread(world.import_geometry, settings.data_dir, Path(file.filename or "").suffix.lower(), data)
        except (ValueError, OSError, EOFError, zipfile.BadZipFile) as error:
            raise HTTPException(422, str(error)) from None

    @routes.post("/import", response_model=Saved)
    def import_legacy(body: Import, request: Request):
        try:
            sizes = {}
            for id in set(body.bindings.values()):
                row, _ = artifact(request, id, media=body.state.get("version") == 2)
                sizes[id] = (row.width, row.height)
            scene = import_scene(body, sizes)
            if body.state.get("version") == 2:
                videos = []
                for asset in dict.fromkeys([scene.background, *sorted(scene.assets())]):
                    if asset:
                        row, _ = artifact(request, asset, media=True)
                        if row.kind == "video":
                            meta = json.loads(row.request_json)
                            rate = meta.get("source_fps") or meta["video"]["fps"]
                            count = meta.get("source_frames") or round(rate * meta["video"]["duration"])
                            videos.append((rate, count))
                timing = body.state.get("timeline") or {}
                if videos and not timing.get("fps"):
                    scene.timeline.fps = videos[0][0]
                if not timing.get("length"):
                    ends = [math.ceil(count * scene.timeline.fps / rate - 1e-7) for rate, count in videos]
                    ends.extend(len(obj.depth_frames) + 1 for obj in scene.world)
                    scene.timeline.length = max([scene.timeline.length, *ends])
        except (ValueError, TypeError, KeyError, AttributeError) as error:
            raise HTTPException(422, str(error)) from None
        return create(scene, request)

    @routes.get("/{id}", response_model=Saved)
    def get(id: str, request: Request):
        return saved(request, found(request, id))

    @routes.post("/{id}/fork", response_model=Saved)
    def fork(id: str, revision: int, request: Request):
        row, scene = current(request, id, revision)
        snapshot = scene.model_dump(exclude={"upstream"})
        scene.upstream = pano.SceneInput(id=id, revision=row.revision, snapshot=snapshot)
        scene.title = scene.title[:95] + " 복제"
        return create(scene, request)

    @routes.put("/{id}", response_model=Saved)
    def save(id: str, body: Save, request: Request):
        found(request, id)
        body.scene = resolve(request, body.scene, (id,))
        validate_assets(request, body.scene)
        if body.revision == 0:
            raise HTTPException(422, "A saved scene requires its current revision")
        row = store(request).save_panorama(id, body.revision, body.scene)
        if row is None:
            raise HTTPException(409, "Scene changed; reopen it before writing")
        return saved(request, row)

    @routes.get("/{id}/history", response_model=list[Saved])
    def history(id: str, request: Request):
        found(request, id)
        return [Saved(id=id, revision=row.revision, scene=read_scene(request, row, id))
                for row in store(request).panorama_history(id)]

    @routes.get("/{id}/captures", response_model=list[PanoramaCapture])
    def captures(id: str, request: Request):
        found(request, id)
        return [read_capture(request, row) for row in store(request).panorama_captures(id)]

    @routes.post("/{id}/preview")
    async def preview(id: str, body: Save, request: Request, frame: bool = True, mask: bool = False):
        found(request, id)
        body.scene = resolve(request, body.scene, (id,))
        validate_assets(request, body.scene)
        images = await draw(request, body.scene, body.scene.camera if frame else None, preview=True)
        data = await asyncio.to_thread(storage.encode_png, images[int(mask)], {})
        return Response(data, media_type="image/png")

    @routes.post("/{id}/capture", response_model=PanoramaCapture)
    async def capture(id: str, revision: int, request: Request):
        _, scene = current(request, id, revision)
        image, mask = await draw(request, scene, scene.camera)
        capture_id = uuid.uuid4().hex
        params = {"scene": id, "revision": revision, "capture": capture_id, "camera": at_frame(scene, scene.timeline.frame).camera.model_dump(),
                  "resolved_scene": scene.model_dump()}
        return await asyncio.to_thread(store_batch, request.app.state.queue, asyncio.get_running_loop(),
                                       [image, mask], params, scene.assets())

    @routes.post("/{id}/reinsert", response_model=Saved)
    def reinsert(id: str, body: Reinsert, request: Request):
        _, scene = current(request, id, body.revision)
        capture = store(request).get(PanoramaCapture, body.capture)
        if capture is None or capture.scene_id != id:
            raise HTTPException(422, "Capture does not belong to this scene")
        row, _ = artifact(request, body.asset)
        camera = pano.Camera.model_validate_json(read_capture(request, capture).camera)
        from studio.engine.qwen21 import reference_size
        params = json.loads(row.request_json)
        aligned_return = (row.pipeline == "panorama.edit" and params.get("capture_id") == capture.id
                          and params.get("source") == capture.image
                          and (row.width, row.height) == reference_size(camera.width, camera.height))
        if row.kind != "image" or (row.width * camera.height != row.height * camera.width and not aligned_return):
            raise HTTPException(422, "Returned image must preserve the captured aspect ratio")
        orders = [s.order for s in scene.stickers]
        if scene.legacy:
            orders += [int(item.get('z_index', 0)) for key in ('groups', 'raster_objects') for item in scene.legacy.painting.get(key, [])]
        scene.stickers.append(pano.Sticker(id=uuid.uuid4().hex, asset=body.asset, camera=camera, capture=capture.id,
                                           order=max(orders, default=0) + 1))
        return save(id, Save(revision=body.revision, scene=pano.Scene.model_validate(scene.model_dump())), request)

    @routes.post("/{id}/export", response_model=Artifact)
    async def export(id: str, revision: int, request: Request, mask: bool = False):
        _, scene = current(request, id, revision)
        images = await draw(request, scene)
        return await save_image(request, images[int(mask)], {"scene": id, "revision": revision, "resolved_scene": scene.model_dump()},
                                scene.assets(), "mask" if mask else "image")

    @routes.post("/{id}/video", response_model=Job)
    def video(id: str, revision: int, request: Request):
        _, scene = current(request, id, revision)
        try:
            return request.app.state.queue.submit("panorama.video", {"scene_id": id, "revision": revision, "scene": scene.model_dump()})
        except ValueError as error:
            raise HTTPException(422, str(error)) from None

    @routes.post("/{id}/seam", response_model=list[Artifact])
    async def seam(id: str, body: Seam, request: Request):
        _, scene = current(request, id, body.revision)
        if scene.coverage != 360 or body.width > scene.width:
            raise HTTPException(422, "Seam preparation requires a 360° panorama and a band within its width")
        image, _ = await draw(request, scene)
        prepared, mask, blurred, shift = await asyncio.to_thread(pano.seam_prepare, image, body.width, body.offset, body.blur)
        params = {"scene": id, "revision": body.revision, "seam_shift": shift}
        return await asyncio.to_thread(store_batch, request.app.state.queue, asyncio.get_running_loop(),
                                       [prepared, mask, blurred], params, scene.assets())

    @routes.get("/{id}/edits", response_model=list[Job])
    def edits(id: str, request: Request):
        found(request, id)
        return store(request).panorama_jobs(id)

    def store_batch(queue, loop, inputs, params, parents, payload=None, mask_index=None):
        pngs = [storage.encode_png(image, {"pipeline": "panorama", "request": params}) for image in inputs]
        capture_id = params.get("capture")
        job = None
        with ExitStack() as cleanup, queue.store.transaction() as session:
            rows = []
            for index, image in enumerate(inputs):
                owner = Job(pipeline="panorama", request_json=json.dumps(params), status="done",
                            progress=1, finished_at=now())
                session.add(owner)
                session.flush()
                row = Artifact(job_id=owner.id, kind="mask" if index else "image", pipeline="panorama",
                               parent_ids=json.dumps([rows[0].id] if capture_id and index else sorted(parents)),
                               request_json=owner.request_json,
                               width=image.width, height=image.height)
                session.add(row)
                session.flush()
                rows.append(row)
            result = rows
            if capture_id:
                camera = pano.Camera.model_validate(params["camera"]).model_dump(mode="json")
                fields = pano.split_camera(camera)
                if fields:
                    session.add(PanoramaWorldState(owner="capture:" + capture_id, revision=params["revision"],
                                                   fields=json.dumps(fields)))
                result = PanoramaCapture(id=capture_id, scene_id=params["scene"], revision=params["revision"],
                                         camera=json.dumps(camera), image=rows[0].id, mask=rows[1].id)
                session.add(result)
            elif payload is not None:
                refs = {r.id: ArtifactRef(r.kind, settings.outputs_dir, r.width, r.height) for r in rows}
                edit = EditRequest.model_validate(dict(payload, source=rows[0].id,
                    mask=rows[mask_index].id if mask_index is not None else None),
                    context={**queue.context, "artifacts": refs.get})
                job = Job(pipeline="panorama.edit", request_json=edit.model_dump_json())
                session.add(job)
                result = job
            for row, encoded in zip(rows, pngs, strict=True):
                row.path = storage.write_png(settings.data_dir, row.id, encoded)
                cleanup.callback((settings.data_dir / row.path).unlink, missing_ok=True)
            session.commit()
            cleanup.pop_all()
        def publish():
            for row in rows:
                queue.hub.publish("artifact.created", id=row.id, job_id=row.job_id)
                queue.hub.publish("job.updated", id=row.job_id, pipeline=row.pipeline, status="done", progress=1)
            if job is not None:
                queue.enqueue(job)

        # A client disconnect after commit must still wake the worker.
        loop.call_soon_threadsafe(publish)
        if capture_id:
            return result.model_copy(update={"camera": json.dumps(params["camera"])})
        return result

    @routes.post("/{id}/generate", response_model=Job)
    async def generate(id: str, body: Generate, request: Request):
        _, scene = current(request, id, body.revision)
        queue = request.app.state.queue
        from_capture = body.mode in ("capture", "anyangle")
        payload = dict(prompt=body.prompt, seed=body.seed, steps=body.steps, mode=body.mode, cache=body.cache,
                       reference=body.reference, adapter_strength=body.adapter_strength,
                       scene_id=id, scene_revision=body.revision, capture_id=body.capture if from_capture else None)
        if from_capture:
            capture = store(request).get(PanoramaCapture, body.capture) if body.capture else None
            if capture is None or capture.scene_id != id:
                raise HTTPException(422, "Select a capture from this scene")
            payload.update(source=capture.image, mask=capture.mask if body.use_mask else None)
        try:
            if from_capture:
                edit = await asyncio.to_thread(EditRequest.model_validate, payload, context=queue.context)
                return queue.submit_validated("panorama.edit", edit)
            if scene.coverage != 360:
                raise ValueError("Panorama seam repair and outpainting require a 360° panorama")
            # Hash cold model files before rendering or acquiring SQLite's writer lock.
            await asyncio.to_thread(check_workload, body.prompt, scene.width, scene.height, body.mode, body.cache,
                                    queue.context)
            image, mask = await draw(request, scene)
            params = {"scene": id, "revision": body.revision}
            if body.mode == "seam":
                image, hard, soft, shift = await asyncio.to_thread(pano.seam_prepare, image, **scene.seam.model_dump())
                params["seam_shift"] = payload["seam_shift"] = shift
                inputs, mask_index = [image, hard, soft], 2
            else:
                params["resolved_scene"] = scene.model_dump()
                inputs, mask_index = ([image, mask], 1) if body.use_mask else ([image], None)
            return await asyncio.to_thread(store_batch, queue, asyncio.get_running_loop(), inputs, params,
                                           scene.assets(), payload, mask_index)
        except ValidationError as e:
            raise HTTPException(422, json.loads(e.json(include_url=False))) from None
        except ValueError as e:
            raise HTTPException(422, str(e)) from None

    return routes
