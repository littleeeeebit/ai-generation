"""Phase 7: video artifacts, video uploads, upscale.seedvr2 against a fake CLI, registry counters."""

import io
import json
import sys
import time
from pathlib import Path

import psutil
import pytest
from conftest import DEV_ORIGIN, PATIENCE, WS, FakePipeline, deadline, wait_for
from fastapi.testclient import TestClient
from PIL import Image
from studio import storage
from studio.api.app import create_app
from studio.engine.registry import ModelRegistry
from studio.pipelines.base import Output, registry
from studio.pipelines.upscale_seedvr2 import DIT, VAE, UpscaleSeedVR2

HERE = Path(__file__).parent


def clip(path: Path, seconds: float = 2, size: str = "320x240", vcodec: str = "libx264", acodec: str | None = "aac") -> Path:
    """A synthetic clip: ffmpeg's testsrc2, with a sine tone unless acodec is None."""
    audio = ["-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}", "-c:a", acodec] if acodec else []
    storage.ffmpeg("-y", "-f", "lavfi", "-i", f"testsrc2=size={size}:rate=16:duration={seconds}", *audio,
                   "-c:v", vcodec, "-pix_fmt", "yuv420p", "-shortest", path)  # fmt: skip
    return path


def video_md5(path: Path) -> str:
    """The video stream's packets, untouched: equal before and after a remux, not a re-encode."""
    return storage.ffmpeg("-i", path, "-map", "0:v", "-c", "copy", "-f", "md5", "-").strip()


@pytest.fixture
def weights(tmp_path):
    d = tmp_path / "seedvr2"
    d.mkdir()
    for f in (DIT, VAE):
        (d / f).write_bytes(b"")
    return d


@pytest.fixture
def upscaler(weights):
    return UpscaleSeedVR2([sys.executable, str(HERE / "fake_seedvr2.py")], weights, sage=False)


@pytest.fixture
def app_client(settings, upscaler):
    app = create_app(settings, registry(FakePipeline(), upscaler), ModelRegistry({}))
    with TestClient(app, base_url="http://127.0.0.1") as c:
        yield c


def upload_video(client, path: Path, name: str = "clip.mp4", content_type: str = "video/mp4"):
    return client.post("/uploads", files={"file": (name, path.read_bytes(), content_type)}, data={"kind": "video"})


def upload_image(client, size=(96, 64)) -> dict:
    buf = io.BytesIO()
    Image.new("RGB", size, (30, 120, 200)).save(buf, format="PNG")
    r = client.post("/uploads", files={"file": ("a.png", buf.getvalue(), "image/png")}, data={"kind": "image"})
    assert r.status_code == 200, r.text
    return r.json()["artifact"]


def upscale(client, **request) -> dict:
    r = client.post("/jobs", json={"pipeline": "upscale.seedvr2", "request": request})
    assert r.status_code == 200, r.text
    return r.json()


# --- storage ---------------------------------------------------------------------------------


def test_video_metadata_round_trips(tmp_path):
    src = clip(tmp_path / "a.mp4")
    meta = {"pipeline": "x", "request": {"prompt": 'a=b; #c \\ "é"\n', "seed": 7}}
    meta["request"]["geometry"] = ["a" * 64] * 512
    out, poster = storage.finish_video(src, meta)
    assert storage.read_meta(out) == meta
    assert storage.probe(out)["audio_codec"] == "aac"
    with Image.open(poster) as im:
        assert im.format == "JPEG" and max(im.size) == storage.POSTER_SIDE


def test_output_carries_exactly_one_of_image_and_file(tmp_path):
    with pytest.raises(ValueError):
        Output(seed=None, params={})
    with pytest.raises(ValueError):
        Output(seed=None, params={}, image=Image.new("RGB", (8, 8)), file=tmp_path / "x.mp4")


# --- uploads ---------------------------------------------------------------------------------


def test_h264_upload_is_remuxed(app_client, settings, tmp_path):
    src = clip(tmp_path / "a.mp4")
    r = upload_video(app_client, src)
    assert r.status_code == 200, r.text
    art = r.json()["artifact"]
    assert (art["kind"], art["width"], art["height"]) == ("video", 320, 240)
    assert json.loads(art["request_json"])["video"] == {"fps": 16.0, "duration": 2.0, "audio": True}
    path = settings.data_dir / art["path"]
    assert video_md5(path) == video_md5(src)
    assert storage.read_meta(path) == {"pipeline": "upload", "request": {
        "filename": "clip.mp4", "kind": "video", "source_frames": 32, "source_fps": 16.0}}
    assert app_client.get(f"/artifacts/{art['id']}/file").headers["content-type"] == "video/mp4"
    assert app_client.get(f"/artifacts/{art['id']}/poster").headers["content-type"] == "image/jpeg"
    assert [a["id"] for a in app_client.get("/artifacts").json()["items"]] == [art["id"]]
    assert not any((settings.data_dir / "scratch").iterdir())


def test_vp9_upload_is_reencoded(app_client, settings, tmp_path):
    src = clip(tmp_path / "a.webm", vcodec="libvpx-vp9", acodec="libopus")
    r = upload_video(app_client, src, "a.webm", "video/webm")
    assert r.status_code == 200, r.text
    meta = storage.probe(settings.data_dir / r.json()["artifact"]["path"])
    assert (meta["codec"], meta["audio_codec"]) == ("h264", "aac")


def test_bad_video_uploads_are_refused(app_client, tmp_path):
    long = clip(tmp_path / "long.mp4", seconds=70, size="64x64", acodec=None)
    r = upload_video(app_client, long)
    assert r.status_code == 422 and "60 s" in r.json()["detail"]
    text = tmp_path / "notes.mp4"
    text.write_text("just some text")
    assert upload_video(app_client, text).status_code == 422
    assert upload_video(app_client, clip(tmp_path / "b.mp4"), "b.gif", "image/gif").status_code == 422
    assert app_client.get("/artifacts").json()["items"] == []


# --- upscale.seedvr2 -------------------------------------------------------------------------


def upscale_watched(client, **request) -> tuple[dict, list[float]]:
    """Run an upscale to its end over the event socket: the job and its running progress."""
    with client.websocket_connect(WS, headers={"origin": DEV_ORIGIN}) as ws:
        job = upscale(client, **request)
        events = []
        while not (events and events[-1].get("status") in ("done", "failed")):
            events.append(ws.receive_json())
    assert events[-1]["status"] == "done", client.get(f"/jobs/{job['id']}").json()
    assert all(e["pipeline"] == "upscale.seedvr2" for e in events if e["type"] == "job.updated")
    return job, [e["progress"] for e in events if e.get("status") == "running"]


def test_image_upscale_reports_progress(app_client):
    src = upload_image(app_client)
    job, progress = upscale_watched(app_client, source=src["id"], scale=2)
    assert any(0 < p < 1 for p in progress) and progress == sorted(progress)
    [art] = app_client.get(f"/jobs/{job['id']}/artifacts").json()
    assert (art["kind"], art["width"], art["height"]) == ("image", 192, 128)
    assert json.loads(art["parent_ids"]) == [src["id"]]
    assert json.loads(art["request_json"])["scale"] == 2


def test_video_upscale_keeps_the_sound(app_client, settings, tmp_path):
    src = upload_video(app_client, clip(tmp_path / "a.mp4")).json()["artifact"]
    job, progress = upscale_watched(app_client, source=src["id"], batch_size=9)
    # streamed in two chunks: progress runs through both once, never back
    assert progress == sorted(progress) and any(0 < p <= 0.5 for p in progress) and any(0.5 < p < 1 for p in progress)
    [art] = app_client.get(f"/jobs/{job['id']}/artifacts").json()
    assert (art["kind"], art["width"], art["height"]) == ("video", 640, 480)
    path = settings.data_dir / art["path"]
    meta = storage.probe(path)
    assert (meta["codec"], meta["audio_codec"]) == ("h264", "aac")
    assert storage.read_meta(path)["request"]["batch_size"] == 9
    assert storage.poster_path(path).is_file()


def test_cancel_kills_the_cli_and_its_child(app_client, monkeypatch, tmp_path):
    pids = tmp_path / "pids"
    monkeypatch.setenv("FAKE_SEEDVR2", "hang")
    monkeypatch.setenv("FAKE_SEEDVR2_PIDS", str(pids))
    job = upscale(app_client, source=upload_image(app_client)["id"])
    end = deadline()
    while not pids.is_file() or not pids.read_text():
        assert time.monotonic() < end, "the fake CLI never started"
        time.sleep(0.05)
    procs = [psutil.Process(int(p)) for p in pids.read_text().split()]
    app_client.delete(f"/jobs/{job['id']}")
    assert wait_for(app_client, job["id"], "cancelled", "failed")["status"] == "cancelled"
    _, alive = psutil.wait_procs(procs, timeout=PATIENCE)
    assert not alive


def test_queue_lists_running_and_waiting_jobs_in_order(app_client, monkeypatch, tmp_path):
    pids = tmp_path / "pids"
    monkeypatch.setenv("FAKE_SEEDVR2", "hang")
    monkeypatch.setenv("FAKE_SEEDVR2_PIDS", str(pids))
    src = upload_image(app_client)["id"]
    first, second = upscale(app_client, source=src), upscale(app_client, source=src)
    wait_for(app_client, first["id"], "running")
    queue = app_client.get("/jobs").json()
    assert [(j["id"], j["status"], j["pipeline"]) for j in queue] == [
        (first["id"], "running", "upscale.seedvr2"),
        (second["id"], "queued", "upscale.seedvr2"),
    ]
    app_client.delete(f"/jobs/{second['id']}")
    app_client.delete(f"/jobs/{first['id']}")
    wait_for(app_client, first["id"], "cancelled")
    assert app_client.get("/jobs").json() == []


def test_cli_failure_carries_its_output_tail(app_client, monkeypatch):
    monkeypatch.setenv("FAKE_SEEDVR2", "fail")
    job = upscale(app_client, source=upload_image(app_client)["id"])
    failed = wait_for(app_client, job["id"], "failed", "done")
    assert failed["status"] == "failed"
    assert "code 3" in failed["error"] and "line 29" in failed["error"] and "line 9" not in failed["error"]


def test_upscale_requests_are_validated(app_client):
    src = upload_image(app_client)["id"]
    for bad in ({"batch_size": 6}, {"scale": 5}, {"source": 999}):
        r = app_client.post("/jobs", json={"pipeline": "upscale.seedvr2", "request": {"source": src, **bad}})
        assert r.status_code == 422, bad


def test_a_clip_upscales_with_nothing_resident_an_image_with_models_in_ram(settings, upscaler, tmp_path):
    moved = []

    class Resident:
        def to(self, device):
            moved.append(device)
            return self

    reg = ModelRegistry({"wan": Resident, "anima": Resident})
    reg.get("anima")
    reg.get("wan")
    app = create_app(settings, registry(FakePipeline(), upscaler), reg)
    with TestClient(app, base_url="http://127.0.0.1") as c:
        upscale_watched(c, source=upload_image(c)["id"], scale=2)  # asserts the job is done
        assert set(reg._models) == {"anima", "wan"}  # offloaded, kept
        src = upload_video(c, clip(tmp_path / "a.mp4")).json()["artifact"]
        upscale_watched(c, source=src["id"], batch_size=9)
        assert reg._models == {} and reg.loaded is None
    assert moved[-2:] == ["cpu", "cpu"]  # each moved off (Wan: unpinned) before it was freed


# --- registry counters -----------------------------------------------------------------------


class Model:
    def to(self, device):
        return self


def test_registry_counts_loads_and_moves(client):
    reg = ModelRegistry({"m": Model})
    reg.get("m")
    reg.offload()
    reg.get("m")  # moved back, not reloaded
    reg.get("m")  # resident: neither
    assert (reg.loads["m"], reg.moves["m"]) == (1, 1)
    health = client.get("/health").json()
    assert (health["loads"], health["moves"]) == ({}, {})
