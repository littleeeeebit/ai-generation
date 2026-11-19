"""Phase 10: the settings file writer and API, restart, the model catalogue, tagging in the queue,
the backfill, and gallery search. Synthetic data only; the real .env is never read or written."""

import io
import json
import os
import subprocess
import sys
import threading
import urllib.request
import weakref

import pytest
from conftest import PATIENCE, FakeRequest, wait_for
from fastapi.testclient import TestClient
from PIL import Image
from studio import settings as settings_mod
from studio.api.app import create_app
from studio.engine import catalogue, tags
from studio.engine.registry import Group, ModelRegistry
from studio.engine.tagger import Tag
from studio.jobs.store import Artifact, Job, Store
from studio.pipelines.base import Cancelled, Output, registry
from studio.pipelines.tag_backfill import TagBackfill
from studio.settings import Settings, write_env

ENV = "# keys\r\nGEMINI_API_KEY=old\r\n\r\nSOMETHING_ELSE=keep # a comment\r\nexport STUDIO_COMPILE=0\r\nGEMINI_API_KEY=dup\r\n"


# --- write_env


def test_write_env_changes_only_the_named_lines(tmp_path):
    env = tmp_path / ".env"
    env.write_bytes(ENV.encode())
    write_env(env, {"GEMINI_API_KEY": "new", "STUDIO_COMPILE": None, "STUDIO_SAGE": "1"})
    assert env.read_bytes().decode() == (
        "# keys\r\nGEMINI_API_KEY=new\r\n\r\nSOMETHING_ELSE=keep # a comment\r\nSTUDIO_SAGE=1\r\n"
    )
    assert [p.name for p in tmp_path.iterdir()] == [".env"]  # no temporary file left


def test_write_env_creates_the_file(tmp_path):
    write_env(tmp_path / ".env", {"STUDIO_SAGE": "0"})
    assert (tmp_path / ".env").read_text() == "STUDIO_SAGE=0\n"


def test_write_env_crash_before_replace_keeps_the_old_file(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_bytes(ENV.encode())

    def crash(*a):
        raise OSError("power cut")

    monkeypatch.setattr(os, "replace", crash)
    with pytest.raises(OSError):
        write_env(env, {"GEMINI_API_KEY": "new"})
    assert env.read_bytes() == ENV.encode()
    assert [p.name for p in tmp_path.iterdir()] == [".env"]


def test_overlapping_writes_keep_both_changes(tmp_path, monkeypatch):
    """Two PATCHes at once (two settings changed in quick succession): each one reads the file,
    and both reach the temporary file before either replaces it unless writes are serialised."""
    env = tmp_path / ".env"
    env.write_text("SOMETHING_ELSE=keep\n")
    meet, mkstemp = threading.Barrier(2), settings_mod.tempfile.mkstemp

    def slow_mkstemp(**kw):
        try:
            meet.wait(0.5)  # both writers here at once, when nothing keeps them apart
        except threading.BrokenBarrierError:
            pass
        return mkstemp(**kw)

    monkeypatch.setattr(settings_mod.tempfile, "mkstemp", slow_mkstemp)
    writers = [threading.Thread(target=write_env, args=(env, {n: "1"})) for n in ("STUDIO_SAGE", "STUDIO_COMPILE")]
    for w in writers:
        w.start()
    for w in writers:
        w.join()
    assert settings_mod.read_env(env) == {"SOMETHING_ELSE": "keep", "STUDIO_SAGE": "1", "STUDIO_COMPILE": "1"}


# --- /settings


@pytest.fixture
def clean_env(monkeypatch):
    """Every KNOWN variable absent from the real environment for the test, restored after
    (anything load_dotenv sets meanwhile goes too)."""
    for name in settings_mod.KNOWN:
        monkeypatch.setenv(name, "")
        monkeypatch.delenv(name)


def test_settings_patch_refuses_what_it_must(tmp_path, clean_env, fake):
    s = Settings(data_dir=tmp_path / "data", env_path=tmp_path / ".env")
    with TestClient(create_app(s, registry(fake), ModelRegistry({})), base_url="http://127.0.0.1") as c:
        for body in (
            {"NOT_A_SETTING": "1"},
            {"CIVITAI_TOKEN": "a\nSTUDIO_SAGE=0"},
            {"CIVITAI_TOKEN": "a=b"},
            {"CIVITAI_TOKEN": 'a"b'},
            {"CIVITAI_TOKEN": "a\0b"},
            {"STUDIO_H3_MEMTRACE": "relative/trace.pickle"},
            {"STUDIO_H3_MEMTRACE": str(tmp_path / "missing" / "trace.pickle")},
            {"STUDIO_DATA_DIR": str(tmp_path)},
            {"STUDIO_SAGE": "yes"},
            {"STUDIO_RAM_BUDGET_GB": "-1"},
            {"STUDIO_LOCAL_MODEL": "llama3"},
            {"STUDIO_LOCAL_LLM_URL": "ftp://x"},
            {"GEMINI_API_KEY": "key #comment"},
            # one bad value stops the good one beside it
            {"STUDIO_SAGE": False, "GELBOORU_USER_ID": "12a"},
        ):
            assert c.patch("/settings", json=body).status_code == 422, body
        assert c.patch("/settings", json={"STUDIO_SAGE": "yes"}).json()["detail"] == "STUDIO_SAGE: 켜기나 끄기만 받음"
        assert not (tmp_path / ".env").exists()
        trace = tmp_path / "trace.pickle"
        ok = c.patch("/settings", json={"STUDIO_SAGE": False, "STUDIO_H3_MEMTRACE": str(trace)})
        assert ok.status_code == 200
        assert (tmp_path / ".env").read_text() == f"STUDIO_SAGE=0\nSTUDIO_H3_MEMTRACE={trace}\n"
        rows = {r["name"]: r for r in ok.json()}
        assert rows["STUDIO_SAGE"] | {"source": "file", "value": "0", "running": None, "pending": True} == rows["STUDIO_SAGE"]
        assert rows["STUDIO_DATA_DIR"]["editable"] is False
        # The screen shows each help as served, so every one is Korean.
        assert [n for n, r in rows.items() if not any("가" <= ch <= "힣" for ch in r["help"])] == []


def test_secret_round_trip_never_returns_the_value(tmp_path, clean_env, fake, monkeypatch):
    token = "dummy-token-written-by-the-test"
    monkeypatch.setenv("STUDIO_ENV_FILE", str(tmp_path / "studio.env"))
    monkeypatch.setenv("STUDIO_DATA_DIR", str(tmp_path / "data"))

    def app():
        return TestClient(create_app(settings_mod.load(), registry(fake), ModelRegistry({})), base_url="http://127.0.0.1")

    with app() as c:
        r = c.patch("/settings", json={"CIVITAI_TOKEN": token})
        row = next(x for x in r.json() if x["name"] == "CIVITAI_TOKEN")
        assert row | {"set": True, "pending": True, "value": None, "running": None} == row  # on restart
        assert token not in r.text
    with app() as c:  # the restart: load() reads the file again
        r = c.get("/settings")
        row = next(x for x in r.json() if x["name"] == "CIVITAI_TOKEN")
        assert row | {"set": True, "pending": False, "value": None, "running": None, "source": "file"} == row
        assert token not in r.text
        assert c.patch("/settings", json={"CIVITAI_TOKEN": None}).status_code == 200
    assert "CIVITAI_TOKEN" not in (tmp_path / "studio.env").read_text()


def test_the_real_environment_wins_and_is_shown(tmp_path, clean_env, fake, monkeypatch):
    monkeypatch.setenv("STUDIO_ENV_FILE", str(tmp_path / "studio.env"))
    monkeypatch.setenv("STUDIO_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("STUDIO_RAM_BUDGET_GB", "40")
    (tmp_path / "studio.env").write_text("STUDIO_RAM_BUDGET_GB=30\n")
    s = settings_mod.load()
    assert s.ram_budget_gb == 40
    with TestClient(create_app(s, registry(fake), ModelRegistry({})), base_url="http://127.0.0.1") as c:
        row = next(x for x in c.get("/settings").json() if x["name"] == "STUDIO_RAM_BUDGET_GB")
    assert row | {"source": "environment", "value": "40", "running": "40", "pending": False} == row


def test_snapref_preview_is_explicit_and_uses_its_own_pinned_files(tmp_path, clean_env, fake, monkeypatch):
    monkeypatch.setenv("STUDIO_ENV_FILE", str(tmp_path / "scratch.env"))
    monkeypatch.setenv("STUDIO_DATA_DIR", str(tmp_path))
    assert settings_mod.load().snapref_path == tmp_path / "models/controlnet/snapref-v1a/snapref_v1a.safetensors"
    monkeypatch.setenv("STUDIO_SNAPREF_VERSION", "v2a-pre2")
    s = settings_mod.load()
    assert s.snapref_path == tmp_path / "models/controlnet/snapref-v2a-pre2/snapref_v2a_pre2.safetensors"
    entry = catalogue.ENTRIES["snapref-v2a-pre2"]
    assert s.snapref_path.parent == s.models_dir / entry.dir
    assert entry.sums == "SHA256SUMS" and s.snapref_path.name in entry.files
    with TestClient(create_app(s, registry(fake), ModelRegistry({})), base_url="http://127.0.0.1") as c:
        row = next(x for x in c.get("/settings").json() if x["name"] == "STUDIO_SNAPREF_VERSION")
        assert row["running"] == "v2a-pre2" and row["pending"] is False
        assert c.patch("/settings", json={"STUDIO_SNAPREF_VERSION": "other"}).status_code == 422
    monkeypatch.setenv("STUDIO_SNAPREF_VERSION", "../../other")
    with pytest.raises(ValueError, match="STUDIO_SNAPREF_VERSION"):
        settings_mod.load().snapref_path


def test_a_blank_environment_variable_does_not_hide_the_file(tmp_path, clean_env, fake, monkeypatch):
    """Blank reads as unset everywhere else; python-dotenv would still let it block the file's
    value, and the screen would show that value as the one in force."""
    monkeypatch.setenv("STUDIO_ENV_FILE", str(tmp_path / "studio.env"))
    monkeypatch.setenv("STUDIO_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("STUDIO_COMPILE", "")
    (tmp_path / "studio.env").write_text("STUDIO_COMPILE=0\n")
    s = settings_mod.load()
    assert s.compile is False
    with TestClient(create_app(s, registry(fake), ModelRegistry({})), base_url="http://127.0.0.1") as c:
        row = next(x for x in c.get("/settings").json() if x["name"] == "STUDIO_COMPILE")
    assert row | {"source": "file", "value": "0", "running": "0", "pending": False} == row


def test_env_file_setting_leaves_the_repository_env_untouched(tmp_path, clean_env, fake, monkeypatch):
    repo = tmp_path / "repo"  # conftest points REPO_ROOT here
    repo.mkdir()
    sentinel = repo / ".env"
    sentinel.write_bytes(b"STUDIO_SAGE=1\n")
    before = sentinel.stat().st_mtime_ns
    monkeypatch.setenv("STUDIO_ENV_FILE", str(tmp_path / "scratch.env"))
    monkeypatch.setenv("STUDIO_DATA_DIR", str(tmp_path / "data"))
    s = settings_mod.load()
    assert s.env_path == tmp_path / "scratch.env" and os.environ.get("STUDIO_SAGE") is None
    with TestClient(create_app(s, registry(fake), ModelRegistry({})), base_url="http://127.0.0.1") as c:
        assert c.patch("/settings", json={"STUDIO_SAGE": False}).status_code == 200
    assert (tmp_path / "scratch.env").read_text() == "STUDIO_SAGE=0\n"
    assert sentinel.read_bytes() == b"STUDIO_SAGE=1\n" and sentinel.stat().st_mtime_ns == before


def test_env_file_must_be_absolute(monkeypatch):
    monkeypatch.setenv("STUDIO_ENV_FILE", "studio.env")
    with pytest.raises(SystemExit, match="absolute"):
        settings_mod.load()


def test_restart_answers_then_exits_75(tmp_path):
    env = {**os.environ, "STUDIO_DATA_DIR": str(tmp_path / "data"), "STUDIO_ENV_FILE": str(tmp_path / ".env")}
    proc = subprocess.Popen(
        [sys.executable, "-m", "studio.server"],
        cwd=tmp_path, env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
    )
    try:
        port = int(proc.stdout.readline().strip().split("=")[1])
        req = urllib.request.Request(f"http://127.0.0.1:{port}/restart", method="POST")
        with urllib.request.urlopen(req, timeout=5) as r:
            assert r.status == 202 and json.load(r) == {"exit_code": 75}
        assert proc.wait(timeout=30) == 75
    finally:
        proc.kill()


def test_restart_needs_the_server(client):
    assert client.post("/restart").status_code == 503  # TestClient: no studio.server around it


# --- catalogue and /models


def test_catalogue_presence_fetch_and_location(tmp_path):
    s = Settings(data_dir=tmp_path / "data")
    for f in catalogue.ENTRIES["sam2.1-hiera-large"].files:
        (s.sam_dir / f).parent.mkdir(parents=True, exist_ok=True)
        (s.sam_dir / f).write_bytes(b"x" * 10)
    s.wan_high_path.parent.mkdir(parents=True)
    s.wan_high_path.write_bytes(b"x" * 5)
    by = {m["name"]: m for m in catalogue.report(s, {"wan22-i2v": "ram"}, installed=[settings_mod.LOCAL_MODELS[1]])}
    sam = by["sam2.1-hiera-large"]
    assert sam["present"] and sam["fetch"] is None and sam["size"] == 40 and sam["location"] == "data"
    tagger = by["pixai-tagger-v1.0"]
    assert not tagger["present"] and tagger["fetch"] == "python tools/fetch_models.py pixai-tagger-v1.0"
    assert "panorama.edit" in tagger["pipelines"]
    assert tagger["title"] == "PixAI Tagger v1.0" and tagger["resident"] == "pixai-tagger" and tagger["residency"] is None
    wan = by["wan22-i2v"]
    assert [f["present"] for f in wan["files"]] == [True, False, False, False]
    assert not wan["present"] and wan["location"] == "data" and wan["residency"] == "ram"
    assert wan["fetch"] == "python tools/fetch_models.py wan22-high wan22-low wan22-umt5 wan21-vae"
    # Every file a setting reads is where the fetch tool puts it.
    assert by["seedvr2"]["files"][0]["path"] == str(s.seedvr2_weights_dir / "seedvr2_ema_3b_fp8_e4m3fn.safetensors")
    assert by["lllite-inpainting"]["files"][0]["path"] == str(s.lllite_inpaint_path)
    control = {e: catalogue.ENTRIES[f"lllite-{e}"] for e in ("pose", "depth", "any")}
    assert {k: s.models_dir / e.dir / e.files[0] for k, e in control.items()} == s.control_weights
    for name, where in (("wan22-umt5", s.umt5_path), ("wan21-vae", s.wan_vae_path), ("face-yolo", s.face_detector_path),
                        ("sam2.1-hiera-large", s.sam_dir), ("pixai-tagger-v1.0", s.tagger_dir),
                        ("dwpose", s.dwpose_dir), ("depth-anything-v2", s.depth_dir), ("h3-vae", s.h3_dir)):
        e = catalogue.ENTRIES[name]
        assert where in (s.models_dir / e.dir / e.saved(e.files[0]), s.models_dir / e.dir), name
    for name, where in (("wan22-high", s.wan_high_path), ("wan22-low", s.wan_low_path)):
        c = catalogue.CIVITAI[name]
        assert s.models_dir / c.dir / c.file == where
    assert by["seedvr2-code"]["fetch"] == "python tools/fetch_models.py seedvr2-code"
    llms = [by[m] for m in settings_mod.LOCAL_MODELS]
    assert [m["present"] for m in llms] == [False, True, False]
    assert llms[0]["fetch"] == f"ollama pull {settings_mod.LOCAL_MODELS[0]}"
    assert {m["family"] for m in by.values()} <= set(catalogue.FAMILIES)


class FakeModel:
    def to(self, device):
        return self


class FakeSmall:
    def __init__(self):
        self.where = "gpu"

    def residency(self):
        return self.where

    def release(self):
        self.where = "ram"

    def unload(self):
        self.where = "disk"


def test_registry_status_unload_and_smalls():
    small = FakeSmall()
    reg = ModelRegistry({"a": FakeModel, "b": FakeModel}, smalls={"small": small}, available_gb=lambda: 64)
    assert small.gpu_ok == reg.small_on_gpu
    reg.get("a")
    assert small.where == "ram"  # a group taking the GPU sends the small ones off it first
    reg.get("b")
    assert reg.status() == {"a": "ram", "b": "gpu", "small": "ram"}
    reg.unload("b")
    reg.unload("small")
    assert reg.status() == {"a": "ram", "b": "disk", "small": "disk"}
    with pytest.raises(KeyError):
        reg.unload("nope")


def test_small_models_use_the_gpu_only_when_lent_it(monkeypatch):
    """Never beside a group (PixAI does not fit beside Anima on 10 GB), nor while a video group
    loads; lent for a backfill, or inside a job when what holds the GPU moves cheaply (Anima),
    never a video group, and the CPU when another process holds the GPU."""
    import torch

    monkeypatch.setattr(torch.cuda, "is_available", lambda: True)
    seen = []

    def load_video():
        seen.append(reg.small_on_gpu())  # an upload tagged while the video group loads
        return FakeModel()

    reg = ModelRegistry(
        {"a": Group(FakeModel, family="anima"), "v": Group(load_video, family="wan")},
        smalls={"small": FakeSmall()},
        available_gb=lambda: 64,
    )
    assert not reg.small_on_gpu()  # nothing known about the GPU yet
    reg.get("a")
    assert not reg.small_on_gpu()
    reg.lend_if_cheap()
    assert reg.small_on_gpu() and reg.status()["a"] == "ram"
    reg.get("a")  # Anima back: the small ones leave
    assert not reg.small_on_gpu()
    reg.get("v")
    assert seen == [False] and not reg.small_on_gpu()
    reg.lend_if_cheap()
    assert not reg.small_on_gpu() and reg.status()["v"] == "gpu", "a video group is not moved for a tag"
    gate = []
    reg.before_gpu = lambda: gate.append(1)
    reg.lend_to_smalls()
    assert reg.small_on_gpu() and gate == [1] and reg.status()["v"] == "ram"
    reg.get("a")

    def held():
        raise RuntimeError("a local LLM holds the GPU")

    reg.before_gpu = held
    reg.lend_if_cheap()
    assert not reg.small_on_gpu() and reg.status()["a"] == "ram"


def test_unload_is_refused_while_a_job_runs(client, fake):
    fake.gate.clear()
    job = client.post("/jobs", json={"pipeline": "fake", "request": {"prompt": "x"}}).json()
    wait_for(client, job["id"], "running")
    assert client.post("/models/anything/unload").status_code == 409
    fake.gate.set()
    wait_for(client, job["id"], "done")
    assert client.post("/models/anything/unload").status_code == 404


# --- tagging and search


class FakeTagger:
    available = True

    def __init__(self, fail=False):
        self.fail, self.calls = fail, 0
        self.reached, self.gate = threading.Event(), threading.Event()
        self.gate.set()
        self.hold_at = None

    def vocabulary(self):
        return frozenset()

    def tag(self, image):
        self.calls += 1
        if self.calls == self.hold_at:
            self.reached.set()
            self.gate.wait(10)
        if self.fail:
            raise RuntimeError("tagger broke")
        return [Tag("rating:g", tags.RATING, 0.9), Tag("1girl", 0, 0.95), Tag("smile", 0, 0.4)]


def run_jobs(c, n):
    for i in range(n):
        wait_for(c, c.post("/jobs", json={"pipeline": "fake", "request": {"prompt": str(i)}}).json()["id"], "done")
    return [a["id"] for a in c.get("/artifacts").json()["items"]]


def test_the_queue_tags_each_image_after_saving(settings, fake):
    with TestClient(create_app(settings, registry(fake), ModelRegistry({}), tagger=FakeTagger()), base_url="http://127.0.0.1") as c:
        [art] = run_jobs(c, 1)
        rows = c.app.state.store.tags(art)  # not GET .../tags: that would tag on demand
        assert {r.tag for r in rows} == {"rating:g", "1girl", "smile"}


def test_each_panorama_edit_releases_the_tagger_before_generation(settings, fake):
    events = []

    class Tagger(FakeTagger):
        def unload(self):
            events.append("unload")

        def tag(self, image):
            events.append("tag")
            return super().tag(image)

    class Edit:
        name = "panorama.edit"
        Request = FakeRequest

        def run(self, req, ctx):
            events.append("edit")
            return fake.run(req, ctx)

    app = create_app(settings, registry(fake, Edit()), ModelRegistry({}), tagger=Tagger())
    with TestClient(app, base_url="http://127.0.0.1") as client:
        for name in ("fake", "panorama.edit", "panorama.edit"):
            job = client.post("/jobs", json={"pipeline": name, "request": {"prompt": "station"}}).json()
            wait_for(client, job["id"], "done")
    assert events == ["tag", "unload", "edit", "tag", "unload", "edit", "tag"]


def test_tags_are_stored_before_the_job_is_reported_done(settings, fake):
    """The gallery refetches a tag search on the job's terminal event: artifact.created comes
    before the tagger runs, so that one alone would miss the new rows."""
    app = create_app(settings, registry(fake), ModelRegistry({}), tagger=FakeTagger())
    with TestClient(app, base_url="http://127.0.0.1") as c:
        seen = []
        hub = app.state.queue.hub
        publish = hub.publish

        def spy(type, **data):
            if type == "job.updated" and data["status"] == "done":
                seen.append([len(app.state.store.tags(a.id)) for a in app.state.store.artifacts(None, 10)])
            publish(type, **data)

        hub.publish = spy
        run_jobs(c, 1)
        png = io.BytesIO()
        Image.new("RGB", (64, 64), "white").save(png, "PNG")
        r = c.post("/uploads", files={"file": ("x.png", png.getvalue(), "image/png")}, data={"kind": "image"})
        assert r.status_code == 200 and r.json()["suggested_prompt"]
    assert seen == [[3], [3, 3]]  # every open window refetches on done, not only the uploader


class DuplicateTagger(FakeTagger):
    def tag(self, image):
        return [Tag("smile", 0, 0.9), Tag("smile", 0, 0.8)]  # the store refuses the second row


@pytest.mark.parametrize("failure", ["unavailable", "inference", "empty", "storage"])
def test_panorama_edit_requires_stored_tags_for_completion(settings, fake, monkeypatch, failure):
    class Tagger(FakeTagger):
        def unload(self):
            self.available = failure != "unavailable"

        def tag(self, image):
            if failure == "empty":
                return []
            if failure == "storage":
                return DuplicateTagger().tag(image)
            return super().tag(image)

    monkeypatch.setattr(fake, "name", "panorama.edit")
    app = create_app(settings, registry(fake), ModelRegistry({}), tagger=Tagger(fail=failure == "inference"))
    with TestClient(app, base_url="http://127.0.0.1") as client:
        job = client.post("/jobs", json={"pipeline": fake.name, "request": {"prompt": "station"}}).json()
        result = wait_for(client, job["id"], "failed", "done")
        assert result["status"] == "failed" and result["error"]
        art, = app.state.store.artifacts(None, 10)
        assert not app.state.store.tags(art.id)


def test_a_tag_storing_failure_keeps_the_job_and_the_upload(settings, fake):
    with TestClient(create_app(settings, registry(fake), ModelRegistry({}), tagger=DuplicateTagger()), base_url="http://127.0.0.1") as c:
        assert len(run_jobs(c, 1)) == 1  # run_jobs waited for "done"
        png = io.BytesIO()
        Image.new("RGB", (64, 64), "white").save(png, "PNG")
        r = c.post("/uploads", files={"file": ("x.png", png.getvalue(), "image/png")}, data={"kind": "image"})
        assert r.status_code == 200
        assert c.get(f"/jobs/{r.json()['artifact']['job_id']}").json()["status"] == "done"


def test_a_tagger_failure_keeps_the_job_and_the_artifact(settings, fake):
    with TestClient(create_app(settings, registry(fake), ModelRegistry({}), tagger=FakeTagger(fail=True)), base_url="http://127.0.0.1") as c:
        assert len(run_jobs(c, 1)) == 1  # run_jobs waited for "done"


class Expanded:
    """An expanded image: its origin names the tags the expansion asked for."""

    name = "expanded"
    Request = FakeRequest

    def run(self, req, ctx):
        origin = {"idea": "x", "requested": ["1girl", "red_scarf", "cinematic_composition", "smile", "1girl"]}
        yield Output(image=Image.new("RGB", (16, 16)), seed=1, params={**req.model_dump(), "origin": origin})


def test_an_expanded_images_adherence_is_read_from_the_tags_the_queue_stored(settings, fake):
    class Tagger(FakeTagger):
        def vocabulary(self):
            return frozenset({"1girl", "smile", "red_scarf"})

    tagger = Tagger()
    with TestClient(create_app(settings, registry(Expanded(), fake), ModelRegistry({}), tagger=tagger), base_url="http://127.0.0.1") as c:
        for pipeline in ("expanded", "fake"):
            wait_for(c, c.post("/jobs", json={"pipeline": pipeline, "request": {"prompt": "x"}}).json()["id"], "done")
        expanded, plain = sorted(c.get("/artifacts").json()["items"], key=lambda a: a["pipeline"])
        assert tagger.calls == 2, "no second tagger call"
        # Found / in vocabulary (2 / 3), the tag PixAI cannot output counted apart, a repeat once
        assert expanded["adherence"] == {"found": ["1girl", "smile"], "missed": ["red_scarf"], "outside": ["cinematic_composition"]}
        assert plain["adherence"] is None  # nothing was requested of it


def test_an_image_tagged_on_demand_announces_its_stored_adherence(settings):
    """The queue could not tag it (the tagger was missing); the drawer's tag request tags it with
    no job to end, so the event is what refreshes the open drawer."""
    class Tagger(FakeTagger):
        available = False

        def vocabulary(self):
            return frozenset({"1girl", "smile"})

    tagger = Tagger()
    app = create_app(settings, registry(Expanded()), ModelRegistry({}), tagger=tagger)
    with TestClient(app, base_url="http://127.0.0.1") as c:
        wait_for(c, c.post("/jobs", json={"pipeline": "expanded", "request": {"prompt": "x"}}).json()["id"], "done")
        [art] = c.get("/artifacts").json()["items"]
        assert art["adherence"] is None and tagger.calls == 0
        seen, publish = [], app.state.queue.hub.publish

        def spy(type, **data):
            if type == "artifact.tagged":
                seen.append((data["id"], c.app.state.store.get(Artifact, data["id"]).adherence))
            publish(type, **data)

        app.state.queue.hub.publish = spy
        tagger.available = True
        assert len(c.get(f"/artifacts/{art['id']}/tags").json()) == 3
        assert seen == [(art["id"], {"found": ["1girl", "smile"], "missed": [], "outside": ["red_scarf", "cinematic_composition"]})]


def test_an_older_database_gains_the_adherence_column(tmp_path):
    import sqlite3

    db = tmp_path / "studio.db"
    Store(db).close()
    con = sqlite3.connect(db)
    con.execute("ALTER TABLE artifacts DROP COLUMN adherence")
    con.execute("INSERT INTO artifacts (job_id, kind, path, parent_ids, pipeline, request_json, width, height, created_at) "
                "VALUES (1, 'image', 'a.png', '[]', 'fake', '{}', 8, 8, '2026-01-01')")
    con.commit()
    con.close()
    store = Store(db)
    assert store.get(Artifact, 1).adherence is None
    store.close()


def test_the_tagger_vocabulary_comes_from_its_config_alone(tmp_path):
    from studio.engine.tagger import Tagger

    (tmp_path / "config.json").write_text(json.dumps({"tags": ["1girl", "hatsune_miku"]}))
    assert Tagger(tmp_path).vocabulary() == frozenset(), "not installed: no weights"
    (tmp_path / "model.safetensors").write_bytes(b"")
    assert Tagger(tmp_path).vocabulary() == {"1girl", "hatsune_miku"}


class Held:
    pass


class SavesThenStops:
    """Yields an image, then stops mid-step while its frame holds something (a sampler's tensors)."""

    name = "stops"
    Request = FakeRequest

    def __init__(self, error):
        self.error, self.held = error, None

    def run(self, req, ctx):
        yield Output(image=Image.new("RGB", (16, 16), "white"), seed=1, params=req.model_dump())
        held = Held()
        self.held = weakref.ref(held)
        raise self.error


@pytest.mark.parametrize("error, status", [(Cancelled(), "cancelled"), (RuntimeError("sampler broke"), "failed")])
def test_a_stopped_jobs_frames_are_freed_before_what_it_saved_is_tagged(settings, error, status):
    pipe = SavesThenStops(error)

    class Tagger(FakeTagger):
        alive = []

        def tag(self, image):
            self.alive.append(pipe.held() is not None)
            return super().tag(image)

    tagger = Tagger()
    with TestClient(create_app(settings, registry(pipe), ModelRegistry({}), tagger=tagger), base_url="http://127.0.0.1") as c:
        job = c.post("/jobs", json={"pipeline": "stops", "request": {"prompt": "x"}}).json()
        assert wait_for(c, job["id"], "cancelled", "failed", "done")["status"] == status
        [art] = c.get("/artifacts").json()["items"]
        assert tagger.alive == [False], "the tagger ran while the stopped step's frame still held its memory"
        assert len(c.app.state.store.tags(art["id"])) == 3


def test_backfill_tags_only_the_untagged_and_cancel_keeps_rows(settings, fake):
    with TestClient(create_app(settings, registry(fake), ModelRegistry({})), base_url="http://127.0.0.1") as c:
        ids = sorted(run_jobs(c, 4))  # no tagger installed: none tagged
    store = Store(settings.db_path)
    store.set_tags(ids[1], [Tag("general", 9, 0.9)])  # tagged earlier: left alone
    store.close()
    tagger = FakeTagger()
    tagger.hold_at = 2
    app = create_app(settings, registry(fake, TagBackfill(tagger, settings.data_dir)), ModelRegistry({}), tagger=tagger)
    with TestClient(app, base_url="http://127.0.0.1") as c:
        tagger.gate.clear()
        job = c.post("/jobs", json={"pipeline": "tags.backfill", "request": {}}).json()
        assert tagger.reached.wait(PATIENCE)
        c.delete(f"/jobs/{job['id']}")
        tagger.gate.set()
        assert wait_for(c, job["id"], "cancelled", "done")["status"] == "cancelled"
    # The store, not GET /artifacts/{id}/tags, which would tag on demand.
    store = Store(settings.db_path)
    assert [len(store.tags(i)) for i in ids] == [3, 1, 3, 0]  # oldest first; the second kept its row
    store.close()
    tagger.hold_at = None
    with TestClient(app, base_url="http://127.0.0.1") as c:
        job = c.post("/jobs", json={"pipeline": "tags.backfill", "request": {}}).json()
        assert wait_for(c, job["id"], "done", "failed")["status"] == "done"
    store = Store(settings.db_path)
    assert [len(store.tags(i)) for i in ids] == [3, 1, 3, 3]
    store.close()


def test_retag_replaces_every_tagged_artifacts_rows_and_cancel_keeps_what_was_done(settings, fake):
    with TestClient(create_app(settings, registry(fake), ModelRegistry({})), base_url="http://127.0.0.1") as c:
        ids = sorted(run_jobs(c, 3))  # no tagger installed: none tagged
    old = [Tag("general", 9, 0.9), Tag("smile", 0, 0.7)]  # an earlier tagger's rows and numbering
    store = Store(settings.db_path)
    for i in ids[:2]:
        store.set_tags(i, old)
    # A comic's render is tagged by the queue, though the plain backfill never takes it.
    job = store.add(Job(pipeline="comic.render", request_json="{}", status="done"))
    path = store.get(Artifact, ids[0]).path
    comic = store.add_artifact(Artifact(job_id=job.id, pipeline="comic.render", request_json="{}", width=8, height=8),
                               lambda _: path).id  # fmt: skip
    store.set_tags(comic, old)
    store.close()
    tagger = FakeTagger()
    tagger.hold_at = 2
    app = create_app(settings, registry(fake, TagBackfill(tagger, settings.data_dir)), ModelRegistry({}), tagger=tagger)

    def names():
        store = Store(settings.db_path)
        try:
            return [{t.tag for t in store.tags(i)} for i in [*ids, comic]]
        finally:
            store.close()

    new = {"rating:g", "1girl", "smile"}
    with TestClient(app, base_url="http://127.0.0.1") as c:
        tagger.gate.clear()
        job = c.post("/jobs", json={"pipeline": "tags.backfill", "request": {"retag": True}}).json()
        assert tagger.reached.wait(PATIENCE)
        c.delete(f"/jobs/{job['id']}")
        tagger.gate.set()
        assert wait_for(c, job["id"], "cancelled", "done")["status"] == "cancelled"
        assert names() == [new, new, set(), {"general", "smile"}], "oldest first; the rest keep theirs"
        tagger.hold_at = None
        job = c.post("/jobs", json={"pipeline": "tags.backfill", "request": {"retag": True}}).json()
        assert wait_for(c, job["id"], "done", "failed")["status"] == "done"
    assert names() == [new] * 4


def test_a_retag_that_cannot_tag_one_image_keeps_its_rows_and_fails_naming_it(settings, fake):
    with TestClient(create_app(settings, registry(fake), ModelRegistry({})), base_url="http://127.0.0.1") as c:
        ids = sorted(run_jobs(c, 2))
    store = Store(settings.db_path)
    for i in ids:
        store.set_tags(i, [Tag("general", 9, 0.9)])  # an earlier tagger's rows
    store.close()

    class Breaks(FakeTagger):
        def tag(self, image):
            self.calls += 1
            if self.calls == 1:
                raise OSError("unreadable image")
            return [Tag("rating:g", tags.RATING, 0.9), Tag("1girl", 0, 0.95)]

    tagger = Breaks()
    app = create_app(settings, registry(fake, TagBackfill(tagger, settings.data_dir)), ModelRegistry({}), tagger=tagger)
    with TestClient(app, base_url="http://127.0.0.1") as c:
        job = c.post("/jobs", json={"pipeline": "tags.backfill", "request": {"retag": True}}).json()
        end = wait_for(c, job["id"], "done", "failed")
    assert end["status"] == "failed", "an incomplete re-tag never reads as done"
    assert f"2개 중 1개는 태그를 달지 못해 전의 태그를 그대로 둠: #{ids[0]}" in end["error"]
    store = Store(settings.db_path)
    assert [{t.tag for t in store.tags(i)} for i in ids] == [{"general"}, {"rating:g", "1girl"}]
    store.close()


def test_search_and_exclude_with_scores_and_paging(settings):
    store = Store(settings.db_path)
    ids = []
    for i in range(6):
        ids.append(store.add_artifact(Artifact(job_id=1, pipeline="p", request_json="{}", width=8, height=8), lambda id: f"{id}.png").id)
    for i in ids:
        found = [Tag("1girl", 0, 0.9)]
        if i % 2:
            found.append(Tag("smile", 0, 0.8 if i < 4 else 0.3))
        if i == ids[-1]:
            found.append(Tag("hat", 0, 0.9))
        store.set_tags(i, found)
    got = lambda **kw: [a.id for a in store.artifacts(None, 50, **kw)]
    assert got(tags=["1girl"]) == ids[::-1]
    assert got(tags=["1girl", "smile"]) == [i for i in ids[::-1] if i % 2]
    assert got(tags=["1girl", "smile"], min_score=0.35) == [i for i in ids[::-1] if i % 2 and i < 4]
    assert got(tags=["1girl"], exclude=["smile"]) == [i for i in ids[::-1] if not i % 2]
    assert got(exclude=["hat"]) == ids[-2::-1]
    first = store.artifacts(None, 2, ["1girl"])
    rest = store.artifacts(first[-1].id, 50, ["1girl"])
    assert [a.id for a in first + rest] == ids[::-1]
    store.close()


def test_search_parameters_are_normalised(client):
    [art] = run_jobs(client, 1)
    store = client.app.state.store
    store.set_tags(art, [Tag("long_hair", 0, 0.9)])
    assert [a["id"] for a in client.get("/artifacts?tags=Long Hair").json()["items"]] == [art]
    assert client.get("/artifacts?tags=long_hair&exclude=long hair").json()["items"] == []


def test_suggest_by_post_count(tmp_path):
    path = tmp_path / "gelbooru.csv"
    path.write_text("name,type,count\nlong_hair,0,500\nlong_sleeves,0,900\nold_tag,6,9999\nlollipop,0,10\n")
    assert [r[0] for r in tags.suggest(path, "Lo")] == ["long_sleeves", "long_hair", "lollipop"]
    assert [r[0] for r in tags.suggest(path, "long h")] == ["long_hair"]
    assert tags.suggest(path, "") == [] and tags.suggest(tmp_path / "missing.csv", "lo") == []
