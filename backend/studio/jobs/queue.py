"""One GPU worker running jobs in submission order. GPU work runs in a thread; the loop stays free."""

import asyncio
import contextlib
import contextvars
import json
import logging
import shutil
import sys
import tempfile
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from studio import storage
from studio.api.events import Hub
from studio.engine import timing
from studio.jobs.store import Artifact, Character, Episode, Job, Store, now
from studio.pipelines import cast
from studio.pipelines.base import ArtifactRef, Cancelled, Output, Pipeline, RunContext

log = logging.getLogger(__name__)

TERMINAL = ("done", "failed", "cancelled")


def load_still(path: Path):
    """What the tagger reads for a stored artifact: an image, or a video's poster."""
    from PIL import Image

    with Image.open(storage.poster_path(path)) as im:
        return im.convert("RGB")


def _free(e: BaseException) -> None:
    """A cancelled or failed job's traceback keeps its finished frames, and with them whatever
    they held on the GPU, until the garbage collector reaches the futures around it: after a
    cancelled H3 clip the card stayed 4 GB fuller (phase 9). The locals go (the traceback still
    prints) and the freed blocks go back to the driver."""
    traceback.clear_frames(e.__traceback__)
    if "torch" in sys.modules:
        sys.modules["torch"].cuda.empty_cache()


class JobQueue:
    def __init__(
        self,
        store: Store,
        pipelines: dict[str, Pipeline],
        engine,
        hub: Hub,
        data_dir: Path,
        loras_dir: Path,
        tagger=None,  # engine.tagger.Tagger: tags each image and video poster once saved
    ):
        self.tagger = tagger
        self._saved: dict[int, list[Artifact]] = {}  # per running job: what it saved, to tag at its end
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
        # `pipelines`: a recipe validates its steps' requests against the pipelines they name.
        # `characters`: whether a sheet exists (its content is read only when the job runs).
        self.context = {
            "models_dir": data_dir / "models",
            "tagger_available": lambda: self.tagger is not None and self.tagger.available,
            "loras_dir": loras_dir,
            "artifacts": self._artifact,
            "pipelines": pipelines,
            "characters": lambda id: store.get(Character, id),
            "episodes": lambda id: store.get(Episode, id),
        }
        # Per-job (and per-upload) folders for intermediate files, inside data_dir so a finished
        # video moves to outputs/ by a rename.
        self.scratch = data_dir / "scratch"
        self._pending: asyncio.Queue[int] = asyncio.Queue()
        self._running: dict[int, threading.Event] = {}
        self._task: asyncio.Task | None = None
        self._peak: float | None = None  # the running job's peak VRAM in GiB (_tag_and_measure)
        self._peak_reserved: float | None = None  # and the caching allocator's peak reserve
        self._measuring = False  # the running job reached its pipeline with CUDA: its peaks are read

    async def start(self) -> None:
        self._stopping = False
        self.store.fail_interrupted()
        shutil.rmtree(self.scratch, ignore_errors=True)  # what a crashed run left behind
        for job in self.store.jobs("queued"):
            self._pending.put_nowait(job.id)
        self._task = asyncio.create_task(self._work())

    async def stop(self) -> None:
        self._stopping = True
        if self._running:
            for flag in self._running.values():
                flag.set()
        else:
            self._task.cancel()  # Wake an idle worker waiting for the next job.
        with contextlib.suppress(asyncio.CancelledError):
            await self._task

    @property
    def busy(self) -> bool:
        """A job is running (the GPU thread is in it)."""
        return bool(self._running)

    def submit(self, pipeline: str, request: dict) -> Job:
        """Raises KeyError for an unknown pipeline, pydantic.ValidationError for a bad request."""
        req = self.pipelines[pipeline].Request.model_validate(
            request, context=self.context
        )
        return self.submit_validated(pipeline, req)

    def submit_validated(self, pipeline, req):
        return self.enqueue(self.store.add(Job(pipeline=pipeline, request_json=req.model_dump_json())))

    def enqueue(self, job: Job) -> Job:
        """Schedule a job after its inputs and job row have committed."""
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
        # Inference retains native allocations per thread even when the model is shared.
        worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="studio-gpu")
        try:
            while not self._stopping:
                await self._run(await self._pending.get(), worker)
        finally:
            await asyncio.to_thread(worker.shutdown)

    async def _run(self, id: int, worker: ThreadPoolExecutor) -> None:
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
        ctx.run_step = lambda name, request, span: self._step(job, loop, ctx, name, request, span)
        ctx.with_store = lambda fn: self._on_loop(loop, lambda: fn(self.store))
        self._running[id] = ctx.cancel
        rec, t0 = timing.Recorder(), time.perf_counter()

        def on_worker(fn, *args):
            return loop.run_in_executor(worker, contextvars.copy_context().run, timing.run, rec, fn, *args)

        self._peak = self._peak_reserved = None  # a job refused before its pipeline ran reports none
        self._measuring = False
        try:
            try:
                pipeline = self.pipelines[job.pipeline]
                req = self._validate(pipeline, json.loads(job.request_json))
                await on_worker(self._drain_peak, job, loop, pipeline, req, ctx)
                end = {"status": "done", "progress": 1.0}
            except Cancelled as e:
                _free(e)
                end = {"status": "cancelled"}
            except Exception as e:
                log.exception("job %s failed", id)
                _free(e)
                end = {"status": "failed", "error": repr(e)}
            # What was saved is tagged however the job ended, once a stopped job's frames have let
            # go of what they held on the GPU, and before the job is reported.
            arts = self._saved.pop(id, [])
            try:
                await on_worker(self._tag_and_measure, loop, arts)
            except Exception as e:
                log.exception("tagging what job %s saved failed", id)
                if end["status"] == "done" and any(a.pipeline == "panorama.edit" for a in arts):
                    end = {"status": "failed", "error": repr(e)}
            self._set(id, **end, timings=rec.summary(time.perf_counter() - t0, self._peak, self._memory()))
        finally:
            self._saved.pop(id, None)
            del self._running[id]
            shutil.rmtree(ctx.scratch, ignore_errors=True)

    def _drain_peak(self, job: Job, loop, pipeline, req, ctx: RunContext) -> None:
        """_drain, with the peak counters reset at the job's start; _tag_and_measure reads them."""
        torch = sys.modules.get("torch")
        self._measuring = torch is not None and torch.cuda.is_available()
        if self._measuring:
            torch.cuda.reset_peak_memory_stats()
        self._drain(job, loop, pipeline, req, ctx)

    def _tag_and_measure(self, loop, arts: list[Artifact]) -> None:
        """_tag_saved, then the job's peaks (allocated in `_peak`, reserved in `_peak_reserved`; None
        without CUDA or for a job refused before its pipeline ran), read after the tagging: that is
        the job's GPU work too. job_peaks() keeps what a per-phase reset (H3) cleared."""
        try:
            self._tag_saved(loop, arts)
        finally:
            if self._measuring:
                allocated, reserved = timing.job_peaks()
                self._peak, self._peak_reserved = allocated / 2**30, reserved / 2**30

    def _memory(self) -> dict[str, float] | None:
        """The job's reserve peak and what stays on the GPU after it, read after the job's last
        GPU work (its tagging); None without CUDA or for a job that never reached its pipeline."""
        torch = sys.modules.get("torch")
        if torch is None or not torch.cuda.is_available() or self._peak_reserved is None:
            return None
        return {"peak_reserved_gib": self._peak_reserved,
                "resident_allocated_gib": torch.cuda.memory_allocated() / 2**30,
                "resident_reserved_gib": torch.cuda.memory_reserved() / 2**30}

    def _step(self, job: Job, loop, ctx: RunContext, name: str, request: dict, span) -> list[int]:
        """A recipe step, called from the GPU thread: validated and saved on the event loop (the
        only thread that touches the store), run here. Cancel reaches it through the shared
        flag; what earlier steps saved stays."""
        ctx.check_cancel()  # a cancel during the step before never starts this one
        pipeline = self.pipelines[name]
        req = self._on_loop(loop, lambda: self._validate(pipeline, request))
        lo, hi = span
        sub = RunContext(
            engine=self.engine,
            progress=lambda p: ctx.progress(lo + (hi - lo) * p),
            cancel=ctx.cancel,
            scratch=Path(tempfile.mkdtemp(prefix=f"{name}-", dir=ctx.scratch)),
            run_step=ctx.run_step,
            with_store=ctx.with_store,
        )
        return self._drain(job, loop, pipeline, req, sub, name)

    def _validate(self, pipeline: Pipeline, request: dict):
        """The request the worker runs, on the event loop: its characters resolved from their
        sheets as they are now (pipelines.cast), then validated."""
        Request = pipeline.Request
        ids = request.get("characters") or []
        if ids and issubclass(Request, cast.WithCharacters):
            sheets = [self.store.get(Character, id) for id in ids]
            if None in sheets:
                gone = ids[sheets.index(None)]
                raise ValueError(f"character #{gone} was deleted after the job was queued")
            request = cast.apply(request, Request, sheets)
        return Request.model_validate(request, context=self.context)

    def _drain(self, job: Job, loop, pipeline, req, ctx: RunContext, name: str | None = None) -> list[int]:
        """Run a pipeline on the GPU thread and save each output as it comes: a pipeline that
        yields keeps what it already yielded when a later part fails or is cancelled."""
        # The previous output's tagger holds 1.81 GiB of RAM needed by the next Qwen edit.
        if pipeline.name == "panorama.edit" and self.tagger is not None:
            self.tagger.unload()
        saved: list[Artifact] = []
        for out in pipeline.run(req, ctx):
            if out.derived_from is not None:
                out.parents = [saved[out.derived_from].id, *out.parents]
            saved.append(asyncio.run_coroutine_threadsafe(self._save(job, out, name), loop).result())
            # Balloon crops and masks are intermediate comic layers; tagging them competes for VRAM.
            if job.pipeline not in ("comic.balloon_art", "comic.hybrid"):
                self._saved.setdefault(job.id, []).append(saved[-1])
        return [a.id for a in saved]

    def _tag_saved(self, loop, arts: list[Artifact]) -> None:
        """On the GPU thread, once the job's pipeline is done with its models: its images and
        video posters tagged, on the GPU lent for it when that is cheap (engine.lend_if_cheap;
        PixAI does not fit beside Anima on a 10 GB card), else on the CPU."""
        arts = [a for a in arts if a.kind in ("image", "video")]
        if not arts or self.tagger is None or not self.tagger.available:
            if any(a.pipeline == "panorama.edit" for a in arts):
                raise RuntimeError("Missing panorama output tagger: pixai-tagger-v1.0; open Models to recover")
            return
        with timing.phase("tagging"):
            self.engine.lend_if_cheap()
            for art in arts:
                found = self._find_tags(art, None)
                if art.pipeline == "panorama.edit" and not found:
                    raise RuntimeError("PixAI did not produce tags for the saved panorama edit")
                if found is not None:
                    self._on_loop(loop, lambda: self._store_tags(art, found))  # noqa: B023

    def _store_tags(self, art: Artifact, found: list) -> None:
        """Store tags on the event loop. Panorama edits require successful tagging."""
        try:
            self.store.set_tags(art.id, found, self.tagger.vocabulary())
        except Exception:
            if art.pipeline == "panorama.edit":
                raise
            log.exception("storing the tags of artifact %s failed", art.id)

    def _find_tags(self, art: Artifact, image) -> list | None:
        """Off the event loop, after the save and before the job is reported done (a tag search
        refetches then): the tagger's tags for an image or a video's poster. None when there is
        nothing to tag; a failure is logged, the artifact kept."""
        if self.tagger is None or not self.tagger.available or art.kind not in ("image", "video"):
            return None
        try:
            return self.tagger.tag(image if image is not None else load_still(self.data_dir / art.path))
        except Exception:
            if art.pipeline == "panorama.edit":
                raise
            log.exception("tagging artifact %s failed", art.id)
            return None

    @staticmethod
    def _on_loop(loop, fn):
        async def call():
            return fn()

        return asyncio.run_coroutine_threadsafe(call(), loop).result()

    async def upload(self, out: Output, pipeline: str = "upload", request: dict | None = None,
                     tag: bool = True) -> tuple[Artifact, list | None]:
        """A file from outside, stored as a finished job's artifact (Artifact.job_id is not
        nullable) so it reaches the gallery through the same events as a generated image, and
        tagged like one unless `tag` is off (comic.mirror: a copy of a tagged image). Also returns
        the tags (None: not tagged). `pipeline`, `request`: the job's, when it is not a plain upload
        (comic.import names its episode there)."""
        job = self.store.add(
            Job(pipeline=pipeline, request_json=json.dumps(request or out.params), status="running")
        )
        try:
            art = await self._save(job, out)
        except Exception as e:
            self._set(job.id, status="failed", error=repr(e))
            raise
        found = await asyncio.to_thread(self._find_tags, art, out.image) if tag else None
        if found is not None:
            self._store_tags(art, found)
        self._set(job.id, status="done", progress=1.0)
        return art, found

    def _artifact(self, id: int) -> ArtifactRef | None:
        art = self.store.get(Artifact, id)
        path = None if art is None else self.data_dir / art.path
        if path is None or not path.is_file():
            return None
        return ArtifactRef(art.kind, path, art.width, art.height)

    async def _save(self, job: Job, out: Output, pipeline: str | None = None) -> Artifact:
        """`pipeline`: the step's own for an output of a recipe step, so its parameters copy back
        into that pipeline."""
        pipeline = pipeline or job.pipeline
        meta = {"pipeline": pipeline, "request": out.params}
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
            pipeline=pipeline,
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
