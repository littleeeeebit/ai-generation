import os
import threading
import time

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from pydantic import BaseModel
from studio.api.app import create_app
from studio.engine.registry import ModelRegistry
from studio.pipelines.base import Output, registry
from studio.settings import Settings

PATIENCE = float(os.environ.get("STUDIO_TEST_PATIENCE", "300"))  # seconds; see deadline()
DEV_ORIGIN = "http://localhost:5173"
WS = "ws://127.0.0.1/events"  # TestClient ignores base_url for WebSockets; the Host guard needs this


class FakeRequest(BaseModel):
    prompt: str
    steps: int = 2
    seed: int = 7


class FakePipeline:
    """Paints a tiny image. Clear `gate` to hold it at every step (for cancel-while-running)."""

    Request = FakeRequest

    def __init__(self, name: str = "fake"):
        self.name = name
        self.gate = threading.Event()
        self.gate.set()

    def run(self, req, ctx):
        for i in range(req.steps):
            self.gate.wait(10)
            ctx.progress((i + 1) / req.steps)
            ctx.check_cancel()
        return [
            Output(
                image=Image.new("RGB", (16, 16), (200, 10, 10)),
                seed=req.seed,
                params=req.model_dump(),
            )
        ]


@pytest.fixture(autouse=True)
def no_repo_env(tmp_path, monkeypatch):
    """settings.load() reads <REPO_ROOT>/.env; tests never read the real one (it holds keys)."""
    monkeypatch.setattr("studio.settings.REPO_ROOT", tmp_path / "repo")
    monkeypatch.delenv("STUDIO_ENV_FILE", raising=False)


@pytest.fixture
def fake():
    return FakePipeline()


@pytest.fixture
def settings(tmp_path):
    return Settings(data_dir=tmp_path / "data")


@pytest.fixture
def comic_moss_models(settings, monkeypatch):
    """Install synthetic catalogue files; production hashing and directory checks still run."""
    import hashlib
    from dataclasses import replace
    from studio.engine.catalogue import COMIC_MOSS, ENTRIES

    monkeypatch.setitem(ENTRIES, "moss-charref", replace(ENTRIES["moss-charref"], sha256=hashlib.sha256(b"charref").hexdigest()))
    for name in COMIC_MOSS:
        e = ENTRIES[name]
        for f in e.files:
            p = settings.models_dir / e.dir / e.saved(f)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b"charref" if name == "moss-charref" else b"model")


@pytest.fixture
def client(settings, fake):
    app = create_app(settings, registry(fake), ModelRegistry({}))
    with TestClient(app, base_url="http://127.0.0.1") as c:
        yield c


def deadline() -> float:
    """When a wait on background work gives up. Every such wait polls and returns the moment its
    condition holds, so the ceiling only decides how long a real hang takes to report; it must
    not be a test's normal duration, which a loaded machine stretches."""
    return time.monotonic() + PATIENCE


def wait_for(client, job_id, *statuses):
    end = deadline()
    while True:
        job = client.get(f"/jobs/{job_id}").json()
        if job["status"] in statuses:
            return job
        if time.monotonic() > end:  # checked after the read: the last status seen is current
            raise AssertionError(f"test timeout after {PATIENCE:g} s: job {job_id} never reached {statuses}; last {job}")
        time.sleep(0.02)
