import sqlite3

from conftest import FakeRequest, wait_for
from fastapi.testclient import TestClient
from PIL import Image
from studio.api.app import create_app
from studio.engine import timing
from studio.engine.registry import ModelRegistry
from studio.jobs.store import Store
from studio.pipelines.base import Output, registry


def test_a_phase_counts_once_at_the_outermost_level_and_steps_only_in_sampling(monkeypatch):
    clock = iter(range(100))
    monkeypatch.setattr(timing.time, "perf_counter", lambda: next(clock))
    rec = timing.Recorder()

    def job():
        with timing.phase("text encode"):  # clock 0 -> 1
            pass
        with timing.phase("sampling"):  # 2 -> 3: inner phases read no clock
            for _ in range(3):
                timing.step()
            with timing.phase("model move"):  # nested: not recorded
                pass
        with timing.phase("detailer"):  # 4 -> 5
            with timing.phase("sampling"):
                timing.step()  # a face's own steps are detailer time, not the image's
            with timing.phase("VAE decode"):
                pass
        with timing.phase("text encode"):  # 6 -> 7: summed with the first
            pass

    timing.run(rec, job)
    assert rec.phases == {"text encode": 2, "sampling": 1, "detailer": 1}
    assert rec.steps == 3
    s = rec.summary(total=6.5, peak_vram_gib=7.123)
    assert s == {"phases": {"text encode": 2, "sampling": 1, "detailer": 1}, "steps": 3, "total": 6.5,
                 "other": 2.5, "peak_vram_gib": 7.12}
    memory = {"peak_reserved_gib": 8.456, "resident_allocated_gib": 6.001, "resident_reserved_gib": 6.5}
    assert rec.summary(6.5, 7.123, memory)["memory"] == {"peak_reserved_gib": 8.46, "resident_allocated_gib": 6.0,
                                                         "resident_reserved_gib": 6.5}


def test_outside_a_job_nothing_is_recorded_and_an_idle_block_is_left_out():
    with timing.phase("sampling"):
        timing.step()  # no recorder: a no-op, not an error
    rec = timing.Recorder(phases={"VAE encode": 0.001, "sampling": 2.0})
    assert rec.summary(2.0, None)["phases"] == {"sampling": 2.0}


class FakeCuda:  # torch.cuda's peak counters and residency
    alloc, reserved = 0, 0

    def is_available(self):
        return True

    def max_memory_allocated(self):
        return self.alloc

    def max_memory_reserved(self):
        return self.reserved

    def reset_peak_memory_stats(self):
        self.alloc = self.reserved = 0

    def memory_allocated(self):
        return 2 * 2**30

    def memory_reserved(self):
        return 10 * 2**30


def fake_cuda(monkeypatch) -> FakeCuda:
    cuda = FakeCuda()
    monkeypatch.setitem(timing.sys.modules, "torch", type("Torch", (), {"cuda": cuda}))
    return cuda


def test_the_job_peak_survives_a_pipeline_resetting_the_counters_per_phase(monkeypatch):
    cuda = fake_cuda(monkeypatch)

    def job():  # as H3's per-phase memory log does
        cuda.alloc, cuda.reserved = 7, 8  # sampling
        timing.reset_peak()
        cuda.alloc, cuda.reserved = 3, 9  # decode: a lower allocation peak, a higher reserve
        return timing.job_peaks()

    assert timing.run(timing.Recorder(), job) == (7, 9)


def test_the_job_peak_is_read_after_its_tagging(monkeypatch):
    # Tagging is GPU work of the job too: a tagger that reserves more than generation did raises the
    # job's reserve peak, which is then never under what stays resident after the job.
    from studio.jobs.queue import JobQueue

    cuda = fake_cuda(monkeypatch)
    q = object.__new__(JobQueue)
    q._measuring, q._peak, q._peak_reserved = True, None, None

    def tag(loop, arts):  # a peak counter only rises
        cuda.alloc, cuda.reserved = max(cuda.alloc, 5 * 2**30), max(cuda.reserved, 10 * 2**30)

    q._tag_saved = tag

    def generate_then_tag():
        cuda.alloc, cuda.reserved = 6 * 2**30, 7 * 2**30
        q._tag_and_measure(None, [])

    timing.run(timing.Recorder(), generate_then_tag)
    assert (q._peak, q._peak_reserved) == (6, 10)
    assert q._memory()["peak_reserved_gib"] >= q._memory()["resident_reserved_gib"]


class TimedPipeline:
    name = "timed"
    Request = FakeRequest

    def run(self, req, ctx):
        with timing.phase("sampling"):
            for _ in range(req.steps):
                timing.step()
        return [Output(image=Image.new("RGB", (16, 16)), seed=req.seed, params=req.model_dump())]


def test_a_finished_job_carries_its_timings(settings):
    app = create_app(settings, registry(TimedPipeline()), ModelRegistry({}))
    with TestClient(app, base_url="http://127.0.0.1") as c:
        job = c.post("/jobs", json={"pipeline": "timed", "request": {"prompt": "x", "steps": 4}}).json()
        assert job["timings"] is None  # written when it ends
        t = wait_for(c, job["id"], "done", "failed")["timings"]
    assert t["steps"] == 4 and set(t["phases"]) <= {"sampling"} and t["total"] >= t["other"] >= 0
    import torch

    # The reserve peak and the post-job residency come with CUDA and are absent without it.
    if torch.cuda.is_available():
        assert set(t["memory"]) == {"peak_reserved_gib", "resident_allocated_gib", "resident_reserved_gib"}
        assert t["memory"]["peak_reserved_gib"] >= t["peak_vram_gib"]
    else:
        assert "memory" not in t


def test_an_old_database_gains_the_timings_column(tmp_path):
    db = tmp_path / "studio.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE jobs (id INTEGER PRIMARY KEY, pipeline TEXT NOT NULL, request_json TEXT NOT NULL,"
                " status TEXT NOT NULL, progress FLOAT NOT NULL, error TEXT, created_at DATETIME NOT NULL,"
                " finished_at DATETIME)")
    con.commit()
    con.close()
    Store(db).close()
    assert "timings" in {r[1] for r in sqlite3.connect(db).execute("PRAGMA table_info(jobs)")}
