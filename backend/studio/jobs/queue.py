"""One GPU worker running jobs in submission order. GPU work runs in a thread; the loop stays free."""

import asyncio
import contextlib
import json
import logging
import threading
from pathlib import Path

from studio import storage
from studio.api.events import Hub
from studio.jobs.store import Artifact, Job, Store, now
from studio.pipelines.base import Cancelled, Pipeline, RunContext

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
        # names against this directory only.
        self.context = {"loras_dir": loras_dir}
        self._pending: asyncio.Queue[int] = asyncio.Queue()
        self._running: dict[int, threading.Event] = {}
        self._task: asyncio.Task | None = None

    async def start(self) -> None:
        self.store.fail_interrupted()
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
        ctx = RunContext(
            engine=self.engine,
            progress=lambda p: loop.call_soon_threadsafe(self._progress, id, p),
        )
        self._running[id] = ctx.cancel
        try:
            pipeline = self.pipelines[job.pipeline]
            req = pipeline.Request.model_validate_json(
                job.request_json, context=self.context
            )
            for out in await asyncio.to_thread(pipeline.run, req, ctx):
                await self._save(job, out)
            self._set(id, status="done", progress=1.0)
        except Cancelled:
            self._set(id, status="cancelled")
        except Exception as e:
            log.exception("job %s failed", id)
            self._set(id, status="failed", error=repr(e))
        finally:
            del self._running[id]

    async def _save(self, job: Job, out) -> None:
        meta = {"pipeline": job.pipeline, "request": out.params}
        data = await asyncio.to_thread(storage.encode_png, out.image, meta)
        row = Artifact(
            job_id=job.id,
            pipeline=job.pipeline,
            request_json=json.dumps(out.params),
            seed=out.seed,
            width=out.image.width,
            height=out.image.height,
        )
        art = self.store.add_artifact(
            row, lambda id: storage.write_png(self.data_dir, id, data)
        )
        self.hub.publish("artifact.created", id=art.id, job_id=job.id)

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
            "job.updated", id=job.id, status=job.status, progress=job.progress
        )
