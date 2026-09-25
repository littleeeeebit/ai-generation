"""One GPU worker running jobs in submission order. GPU work runs in a thread; the loop stays free."""

import asyncio
import contextlib
import json
import logging
import shutil
import tempfile
import threading
from pathlib import Path

from studio import storage
from studio.api.events import Hub
from studio.jobs.store import Artifact, Job, Store, now
from studio.pipelines.base import ArtifactRef, Cancelled, Output, Pipeline, RunContext

log = logging.getLogger(__name__)

TERMINAL = ("done", "failed", "cancelled")


class JobQueue:
    def __init__(
        self,
        store: Store,
        pipelines: dict[str, Pipeline],
        engine,
        hub: Hub,
        data_dir: Path,
        loras_dir: Path,
    ):
        self.store, self.pipelines, self.engine, self.hub, self.data_dir = (
            store,
            pipelines,
            engine,
            hub,
            data_dir,
        )
        # Validation context for both validations (submit and worker): requests resolve LoRA
        # names against this directory only, and artifact ids against this store. The worker's
        # validation is what fails a job whose source went away while it was queued.
        self.context = {"loras_dir": loras_dir, "artifacts": self._artifact}
        # Per-job (and per-upload) folders for intermediate files, inside data_dir so a finished
        # video moves to outputs/ by a rename.
        self.scratch = data_dir / "scratch"
        self._pending: asyncio.Queue[int] = asyncio.Queue()
        self._running: dict[int, threading.Event] = {}
        self._task: asyncio.Task | None = None

    async def start(self) -> None:
        self.store.fail_interrupted()
        shutil.rmtree(self.scratch, ignore_errors=True)  # what a crashed run left behind
        for job in self.store.jobs("queued"):
            self._pending.put_nowait(job.id)
        self._task = asyncio.create_task(self._work())

    async def stop(self) -> None:
        # The GPU thread cannot be killed; the flag stops it at its next step. A job still running
        # here is marked failed ("interrupted") on the next start.
        for flag in self._running.values():
            flag.set()
        self._task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await self._task

    def submit(self, pipeline: str, request: dict) -> Job:
        """Raises KeyError for an unknown pipeline, pydantic.ValidationError for a bad request."""
        req = self.pipelines[pipeline].Request.model_validate(
            request, context=self.context
        )
        job = self.store.add(Job(pipeline=pipeline, request_json=req.model_dump_json()))
        self._pending.put_nowait(job.id)
        self._publish(job)
        return job

    def cancel(self, id: int) -> Job | None:
        job = self.store.get(Job, id)
        if job is not None and job.status == "queued":
            job = self._set(id, status="cancelled")
        elif job is not None and job.status == "running":
            self._running[id].set()
        return job

    async def _work(self) -> None:
        while True:
            await self._run(await self._pending.get())

    async def _run(self, id: int) -> None:
        job = self.store.get(Job, id)
        if job.status != "queued":  # cancelled while waiting
            return
        job = self._set(id, status="running")
        loop = asyncio.get_running_loop()
        self.scratch.mkdir(parents=True, exist_ok=True)
        ctx = RunContext(
            engine=self.engine,
            progress=lambda p: loop.call_soon_threadsafe(self._progress, id, p),
            scratch=Path(tempfile.mkdtemp(prefix=f"job{id}-", dir=self.scratch)),
        )
        self._running[id] = ctx.cancel
        try:
            pipeline = self.pipelines[job.pipeline]
            req = pipeline.Request.model_validate_json(
                job.request_json, context=self.context
            )
            saved: list[Artifact] = []
            for out in await asyncio.to_thread(pipeline.run, req, ctx):
                if out.derived_from is not None:
                    out.parents = [saved[out.derived_from].id, *out.parents]
                saved.append(await self._save(job, out))
            self._set(id, status="done", progress=1.0)
        except Cancelled:
            self._set(id, status="cancelled")
        except Exception as e:
            log.exception("job %s failed", id)
            self._set(id, status="failed", error=repr(e))
        finally:
            del self._running[id]
            shutil.rmtree(ctx.scratch, ignore_errors=True)

    async def upload(self, out: Output) -> Artifact:
        """A file from outside, stored as a finished job's artifact (Artifact.job_id is not
        nullable) so it reaches the gallery through the same events as a generated image."""
        job = self.store.add(
            Job(pipeline="upload", request_json=json.dumps(out.params), status="running")
        )
        try:
            art = await self._save(job, out)
        except Exception as e:
            self._set(job.id, status="failed", error=repr(e))
            raise
        self._set(job.id, status="done", progress=1.0)
        return art

    def _artifact(self, id: int) -> ArtifactRef | None:
        art = self.store.get(Artifact, id)
        path = None if art is None else self.data_dir / art.path
        if path is None or not path.is_file():
            return None
        return ArtifactRef(art.kind, path, art.width, art.height)

    async def _save(self, job: Job, out: Output) -> Artifact:
        meta = {"pipeline": job.pipeline, "request": out.params}
        params = out.params
        if out.file is None:
            data = await asyncio.to_thread(storage.encode_png, out.image, meta)
            size = out.image.size
            write = lambda id: storage.write_png(self.data_dir, id, data)
        else:
            mp4, poster = await asyncio.to_thread(storage.finish_video, out.file, meta)
            v = await asyncio.to_thread(storage.probe, mp4)
            size = v["size"]
            # Not request fields: what the file turned out to be, for the gallery.
            params = {**params, "video": {"fps": v["fps"], "duration": v["duration"], "audio": "audio_codec" in v}}
            write = lambda id: storage.place_video(self.data_dir, id, mp4, poster)
        row = Artifact(
            job_id=job.id,
            kind=out.kind,
            parent_ids=json.dumps(out.parents),
            pipeline=job.pipeline,
            request_json=json.dumps(params),
            seed=out.seed,
            width=size[0],
            height=size[1],
        )
        art = self.store.add_artifact(row, write)
        self.hub.publish("artifact.created", id=art.id, job_id=job.id)
        return art

    def _progress(self, id: int, progress: float) -> None:
        if id in self._running:  # drop callbacks that land after the job finished
            self._publish(self.store.update(Job, id, progress=progress))

    def _set(self, id: int, **values) -> Job:
        if values.get("status") in TERMINAL:
            values["finished_at"] = now()
        job = self.store.update(Job, id, **values)
        self._publish(job)
        return job

    def _publish(self, job: Job) -> None:
        self.hub.publish(
            "job.updated", id=job.id, pipeline=job.pipeline, status=job.status, progress=job.progress
        )
