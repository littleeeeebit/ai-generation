import os
import subprocess
import sys
import threading
import urllib.request

import pytest
import studio.storage
from conftest import DEV_ORIGIN, WS, FakePipeline, wait_for
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from studio import settings as settings_mod
from studio.api.app import create_app
from studio.engine.registry import ModelRegistry
from studio.jobs.queue import JobQueue
from studio.jobs.store import Job, Store
from studio.pipelines.base import registry
from studio.storage import read_meta


def test_registry_exposes_every_schema_and_404s_unknown(settings):
    app = create_app(
        settings, registry(FakePipeline("a"), FakePipeline("b")), ModelRegistry({})
    )
    with TestClient(app, base_url="http://127.0.0.1") as c:
        listed = {p["name"]: p["schema"] for p in c.get("/pipelines").json()}
        assert set(listed) == {"a", "b"}
        assert "prompt" in listed["a"]["properties"]
        assert (
            c.post("/jobs", json={"pipeline": "nope", "request": {}}).status_code == 404
        )
        assert (
            c.post("/jobs", json={"pipeline": "a", "request": {"steps": 1}}).status_code
            == 422
        )


def test_job_runs_to_done(client):
    job = client.post(
        "/jobs", json={"pipeline": "fake", "request": {"prompt": "x"}}
    ).json()
    assert job["status"] == "queued"
    done = wait_for(client, job["id"], "done", "failed")
    assert done["status"] == "done" and done["progress"] == 1.0 and done["finished_at"]


def test_cancel_while_queued(client, fake):
    fake.gate.clear()
    first = client.post(
        "/jobs", json={"pipeline": "fake", "request": {"prompt": "a"}}
    ).json()
    second = client.post(
        "/jobs", json={"pipeline": "fake", "request": {"prompt": "b"}}
    ).json()
    wait_for(client, first["id"], "running")
    assert client.delete(f"/jobs/{second['id']}").json()["status"] == "cancelled"
    fake.gate.set()
    assert wait_for(client, first["id"], "done")["status"] == "done"
    assert client.get(f"/jobs/{second['id']}").json()["status"] == "cancelled"
    assert all(
        a["job_id"] != second["id"] for a in client.get("/artifacts").json()["items"]
    )


def test_cancel_while_running(client, fake):
    fake.gate.clear()
    job = client.post(
        "/jobs", json={"pipeline": "fake", "request": {"prompt": "a", "steps": 5}}
    ).json()
    wait_for(client, job["id"], "running")
    client.delete(f"/jobs/{job['id']}")
    fake.gate.set()
    assert wait_for(client, job["id"], "cancelled", "done")["status"] == "cancelled"
    assert client.get("/artifacts").json()["items"] == []
    assert (
        client.delete(f"/jobs/{job['id']}").status_code == 200
    )  # cancelling twice is harmless


def test_inference_and_tagging_share_one_worker_until_shutdown(settings, monkeypatch):
    threads = []
    started = threading.Event()

    class Pipeline(FakePipeline):
        def run(self, req, ctx):
            threads.append(threading.current_thread())
            if req.prompt == "hold":
                started.set()
                assert ctx.cancel.wait(30)
                ctx.check_cancel()
            return super().run(req, ctx)

    monkeypatch.setattr(JobQueue, "_tag_saved", lambda *args: threads.append(threading.current_thread()))
    app = create_app(settings, registry(Pipeline()), ModelRegistry({}))
    with TestClient(app, base_url="http://127.0.0.1") as client:
        def submit(prompt):
            return client.post("/jobs", json={"pipeline": "fake", "request": {"prompt": prompt}}).json()["id"]

        first = submit("finish")
        assert wait_for(client, first, "done", "failed")["status"] == "done"
        running = submit("hold")
        assert started.wait(30)
        queued = submit("later")

    assert len(threads) == 4 and len(set(threads)) == 1 and not threads[0].is_alive()
    store = Store(settings.db_path)
    try:
        assert store.get(Job, running).status == "cancelled"
        assert store.get(Job, queued).status == "queued"
    finally:
        store.close()


def test_restart_marks_running_as_failed(settings, fake):
    store = Store(settings.db_path)
    stuck = store.add(
        Job(pipeline="fake", request_json='{"prompt": "x"}', status="running")
    )
    store.close()
    with TestClient(
        create_app(settings, registry(fake), ModelRegistry({})),
        base_url="http://127.0.0.1",
    ) as c:
        job = c.get(f"/jobs/{stuck.id}").json()
    assert (job["status"], job["error"]) == ("failed", "interrupted")


def test_events_arrive_in_order_and_png_round_trips(client, settings):
    with client.websocket_connect(WS, headers={"origin": DEV_ORIGIN}) as ws:
        job = client.post(
            "/jobs",
            json={"pipeline": "fake", "request": {"prompt": "a cat", "seed": 42}},
        ).json()
        events = []
        while not (events and events[-1].get("status") == "done"):
            events.append(ws.receive_json())
    statuses = [e["status"] for e in events if e["type"] == "job.updated"]
    assert statuses[0] == "queued" and statuses[-1] == "done"
    assert statuses.index("running") < statuses.index("done")
    created = [e for e in events if e["type"] == "artifact.created"]
    assert len(created) == 1 and created[0]["job_id"] == job["id"]
    assert (
        events.index(created[0]) < len(events) - 1
    )  # the artifact lands before the job reports done

    art = client.get(f"/artifacts/{created[0]['id']}").json()
    path = settings.data_dir / art["path"]
    assert path.is_file()
    assert read_meta(path) == {
        "pipeline": "fake",
        "request": {"prompt": "a cat", "steps": 2, "seed": 42},
    }
    assert client.get(f"/artifacts/{art['id']}/file").content == path.read_bytes()


def test_artifact_paging_newest_first(client):
    for i in range(3):
        wait_for(
            client,
            client.post(
                "/jobs", json={"pipeline": "fake", "request": {"prompt": str(i)}}
            ).json()["id"],
            "done",
        )
    page = client.get("/artifacts?limit=2").json()
    assert [a["request_json"] for a in page["items"]] == [
        '{"prompt": "2", "steps": 2, "seed": 7}',
        '{"prompt": "1", "steps": 2, "seed": 7}',
    ]
    rest = client.get(f"/artifacts?limit=2&cursor={page['next_cursor']}").json()
    assert len(rest["items"]) == 1 and rest["next_cursor"] is None


def test_paths_derive_from_data_dir_not_cwd(tmp_path, monkeypatch, fake):
    data, cwd = tmp_path / "data", tmp_path / "elsewhere"
    cwd.mkdir()
    monkeypatch.setenv("STUDIO_DATA_DIR", str(data))
    monkeypatch.chdir(cwd)
    app = create_app(settings_mod.load(), registry(fake), ModelRegistry({}))
    with TestClient(app, base_url="http://127.0.0.1") as c:
        wait_for(
            c,
            c.post(
                "/jobs", json={"pipeline": "fake", "request": {"prompt": "x"}}
            ).json()["id"],
            "done",
        )
    assert (data / "studio.db").is_file()
    assert len(list((data / "outputs").rglob("*.png"))) == 1
    assert list(cwd.iterdir()) == []


def test_relative_data_dir_is_rejected(monkeypatch):
    monkeypatch.setenv("STUDIO_DATA_DIR", "data")
    with pytest.raises(SystemExit, match="absolute"):
        settings_mod.load()


def test_browser_guards(client):
    with (
        pytest.raises(WebSocketDisconnect),
        client.websocket_connect(WS, headers={"origin": "http://evil.example"}),
    ):
        pass
    with client.websocket_connect(WS, headers={"origin": DEV_ORIGIN}):
        pass
    assert client.get("/health", headers={"host": "evil.example"}).status_code == 400


def test_server_announces_ready_only_when_listening(tmp_path):
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    env = {**os.environ, "STUDIO_DATA_DIR": str(tmp_path / "data"), "STUDIO_ENV_FILE": str(tmp_path / ".env")}
    proc = subprocess.Popen(
        [sys.executable, "-m", "studio.server", "--exit-on-stdin-eof"],
        cwd=cwd,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    try:
        line = proc.stdout.readline()
        assert line.startswith("STUDIO_READY port="), line
        port = int(line.strip().split("=")[1])
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=5) as r:
            assert r.status == 200
        proc.stdin.close()  # the launcher going away must take the backend with it
        assert proc.wait(timeout=15) is not None
    finally:
        proc.kill()


def test_failed_image_write_leaves_no_artifact(client, monkeypatch):
    def boom(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr("studio.storage.write_png", boom)
    job = client.post(
        "/jobs", json={"pipeline": "fake", "request": {"prompt": "x"}}
    ).json()
    assert wait_for(client, job["id"], "failed", "done")["status"] == "failed"
    assert client.get("/artifacts").json()["items"] == []


def test_orphan_file_from_a_rolled_back_row_does_not_block_later_jobs(
    client, monkeypatch
):
    # The file lands but the commit never happens (crash or error in between); SQLite then
    # hands the same artifact id to the next insert.
    real = studio.storage.write_png

    def write_then_fail(*a, **k):
        real(*a, **k)
        raise OSError("crashed before commit")

    monkeypatch.setattr("studio.storage.write_png", write_then_fail)
    job = client.post(
        "/jobs", json={"pipeline": "fake", "request": {"prompt": "x"}}
    ).json()
    assert wait_for(client, job["id"], "failed", "done")["status"] == "failed"
    monkeypatch.setattr("studio.storage.write_png", real)
    for _ in range(2):
        job = client.post(
            "/jobs", json={"pipeline": "fake", "request": {"prompt": "y"}}
        ).json()
        assert wait_for(client, job["id"], "failed", "done")["status"] == "done"
    assert len(client.get("/artifacts").json()["items"]) == 2
