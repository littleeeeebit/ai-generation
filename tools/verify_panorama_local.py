"""Isolated local API and editor acceptance for the registered browser and native flows."""

import hashlib
import io
import json
import os
import platform
import re
import socket
import sqlite3
import sys
import tempfile
import time
from contextlib import closing
from pathlib import Path
from urllib.parse import urlsplit

import psutil
import httpx
from PIL import Image


SAMPLES = "assets/panorama/samples"


def verify_sample(original, generation, sample):
    with Image.open(io.BytesIO(original)) as image:
        metadata = json.loads(image.text["studio"])
        pixels = hashlib.sha256(image.convert("RGBA").tobytes()).hexdigest()
        assert image.size == (generation["width"], generation["height"])
    request = generation["request"]
    if not (metadata == {"pipeline": "t2i.moss", "request": request} and generation["pipeline"] == "t2i.moss"
            and request["prompt"]
            and request["init"] is None and request["reference"] is None and generation["parents"] == []
            and generation["finished_at"] and generation["job"] and generation["artifact"]
            and sample["sha256"] == generation["sha256"] == hashlib.sha256(original).hexdigest()
            and pixels == sample["uploaded_rgba_sha256"] and sample["background"] in sample["capture_parents"]):
        raise ValueError("The panorama capture must use the original text-to-image job's pixels")


def verify_stage(stage, head, bundle, environment, desktop):
    if (stage["head"], stage["bundle"], stage["environment"], stage["desktop"]) != (head, bundle, environment, desktop):
        raise ValueError("Editor evidence differs from the requested build, environment or host")
    if stage["errors"] or not stage["actions"] or not stage["requests"]:
        raise ValueError("Incomplete editor observations")


def check_rejections(root, stage):
    data = root / "data"
    def snapshot(db):
        return (db.execute("select id from artifacts order by id").fetchall(),
                db.execute("select id from jobs order by id").fetchall(),
                sorted(p.relative_to(data).as_posix() for p in (data / "outputs").rglob("*") if p.is_file()))

    endpoint = "/panoramas/" + stage["scene"]
    db = sqlite3.connect((data / "studio.db").as_uri() + "?mode=ro", uri=True)
    try:
        with httpx.Client(base_url=stage["host"], trust_env=False, timeout=90) as api:
            revision = api.get(endpoint).json()["revision"]
            before = snapshot(db)
            for mode in ("seam", "outpaint"):
                for use_mask in (False, True):
                    r = api.post(endpoint + "/generate", json=dict(revision=revision, mode=mode, use_mask=use_mask,
                                                                   prompt="Continue the coastal station"))
                    assert r.status_code == 422 and "Missing pinned Qwen models" in r.text
                    stage["requests"].append(dict(method="POST", url=endpoint + "/generate", status=r.status_code))
                    assert snapshot(db) == before
    finally:
        db.close()
    return f"Four 422 responses; the same {len(before[0])} artifact rows, {len(before[1])} jobs and {len(before[2])} output files after each request"


def verify_edit(edit, stage):
    capture, job, result, sticker = (edit[key] for key in ("capture", "job", "artifact", "sticker"))
    params = json.loads(job["request_json"])
    posts = {r["url"] for r in edit["requests"] if r["method"] == "POST" and r["status"] == 200}
    required = {f"/panoramas/{stage['scene']}/{op}" for op in ("capture", "generate", "reinsert", "export")}
    if not (all(edit[key] == stage[key] for key in ("head", "desktop", "bundle", "environment", "host", "scene"))
            and required <= posts
            and not edit["errors"] and job["status"] == "done" and job["pipeline"] == "panorama.edit"
            and edit.get("stored_tags", 0) > 0
            and params["mode"] == "capture" and params["scene_id"] == capture["scene_id"] == stage["scene"]
            and params["source"] == capture["image"] and params["capture_id"] == capture["id"]
            and job["timings"]["steps"] == params["steps"] == 25
            and result["job_id"] == job["id"] and result["id"] != capture["image"]
            and capture["image"] in json.loads(result["parent_ids"])
            and sticker["asset"] == result["id"] and sticker["capture"] == capture["id"]
            and sticker["camera"] == json.loads(capture["camera"]) and sticker["camera"]["yaw"] != edit["editor_yaw"]
            and edit["source_sha256"] != edit["result_sha256"] and re.fullmatch("[a-f0-9]{64}", edit["export_sha256"])):
        raise ValueError("The native job, generated artifact and saved return geometry must form one observed edit")


def native_backend(owner, shared):
    native = psutil.Process(owner.pid)
    deadline = time.monotonic() + 150
    while time.monotonic() < deadline and owner.poll() is None:
        for child in native.children():
            if child.name().lower() != "python.exe" or "studio.server" not in child.cmdline():
                continue
            for connection in child.net_connections("tcp"):
                if connection.status == "LISTEN" and connection.laddr.ip == "127.0.0.1":
                    shared.ready(f"http://127.0.0.1:{connection.laddr.port}/health", owner, 30)
                    return child
        time.sleep(.25)
    raise RuntimeError("The native application's Python child did not open its API")


def run(shared, surface):
    repo = shared.REPO
    desktop = surface == "desktop"
    head, environment, scope, browser_tool, output = (os.environ["WIKI_VERIFICATION_" + k] for k in shared.VERIFICATION_ENV)
    assert head == shared.git_output("rev-parse", "HEAD").decode().strip()
    assert browser_tool == "playwright-chromium" and environment and scope
    parent = Path(output)
    assert parent.is_absolute() and not parent.resolve().is_relative_to(repo)
    parent.mkdir(parents=True, exist_ok=True)
    root = Path(tempfile.mkdtemp(prefix=f"panorama-{surface}-", dir=parent))
    runtime = shared.Runtime(root)
    env = runtime.env
    (root / "provider.env").touch()
    (root / "data/models").mkdir(parents=True)
    env.update(PANORAMA_RESULTS=str(root), PYTHONPATH=str(repo / "backend"), PYTHONPYCACHEPREFIX=str(root / "pycache"),
               VITE_API_URL="http://127.0.0.1:8765", PYTHONUTF8="1")
    node = str(shared.NODE)
    frontend = repo / "frontend"
    native_digest = None
    try:
        for port in ([5173, 9223] if desktop else [5173, 8765]):
            with socket.socket() as probe:
                probe.bind(("127.0.0.1", port))
        runtime.command([sys.executable, "-c", "from panorama_fixture import create; from pathlib import Path; "
                         "import sys; create(Path(sys.argv[1]))", str(root / "fixtures")], repo / "tools")
        dist = root / "dist"
        runtime.command([node, "node_modules/vite/bin/vite.js", "build", "--outDir", str(dist)], frontend)
        index = dist / "index.html"
        html = index.read_text(encoding="utf-8")
        script = re.search(r'<script\b[^>]*\bsrc="(/assets/[^"]+\.js)"', html)[1]
        bundle = hashlib.sha256((dist / script[1:]).read_bytes()).hexdigest()
        env["PANORAMA_BUNDLE"] = bundle
        index.write_text(html.replace("</head>", f'<meta name="verification-head" content="{head}"></head>'), encoding="utf-8")
        vite = runtime.start([node, "node_modules/vite/bin/vite.js", "preview", "--outDir", str(dist),
                              "--host", "localhost", "--port", "5173", "--strictPort"], "web.txt", frontend)
        shared.ready("http://localhost:5173", vite, 45)
        if desktop:
            cargo = Path.home() / ".cargo/bin/cargo.exe"
            env["PATH"] += os.pathsep + str(cargo.parent)
            runtime.command([str(cargo), "build", "--locked", "--offline", "--manifest-path",
                             str(frontend / "src-tauri/Cargo.toml")])
            exe = frontend / "src-tauri/target/debug/studio.exe"
            native_digest = hashlib.sha256(exe.read_bytes()).hexdigest()
            env.update(WEBVIEW2_USER_DATA_FOLDER=str(root / "webview"), APPDATA=str(root / "appdata"),
                       WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS="--remote-debugging-port=9223")
            owner = runtime.start([str(exe)], "native.txt")
            shared.ready("http://127.0.0.1:9223/json/version", owner, 120)
            api_process = native_backend(owner, shared)
        else:
            owner = runtime.start([sys.executable, "-m", "studio.server", "--port", "8765"], "api.txt")
            shared.ready("http://127.0.0.1:8765/health", owner, 120)
            schema = root / "schema.d.ts"
            runtime.command([node, "node_modules/openapi-typescript/bin/cli.js", "http://127.0.0.1:8765/openapi.json",
                             "-o", str(schema)], frontend)
            assert schema.read_text(encoding="utf-8") == (frontend / "src/api/schema.d.ts").read_text(encoding="utf-8")
        runtime.command([node, "tools/verify_panorama.mjs", *(["--desktop"] if desktop else [])])
        stage = json.loads((root / "editor.json").read_text(encoding="utf-8"))
        verify_stage(stage, head, bundle, environment, desktop)
        url = urlsplit(stage["host"])
        assert url.hostname == "127.0.0.1"
        listener, = [c.pid for c in psutil.net_connections("tcp") if c.status == "LISTEN" and c.laddr.port == url.port]
        child = psutil.Process(listener)
        assert child.pid == owner.pid or (desktop and owner.pid in [p.pid for p in child.parents()])
        if desktop:
            assert child == api_process
        assert Path(child.exe()).resolve() == Path(sys.executable).resolve()
        assert child.environ()["STUDIO_DATA_DIR"] == str(root / "data")
        assert (root / "data/studio.db").is_file()
        rejected = check_rejections(root, stage)
        from studio.engine.catalogue import ENTRIES
        for name in ("qwen21-transformer", "qwen21-encoder", "qwen21-vae", "qwen21-configs", "pixai-tagger-v1.0"):
            if name == "pixai-tagger-v1.0":
                endpoint = f"/panoramas/{stage['scene']}"
                with httpx.Client(base_url=stage["host"], trust_env=False, timeout=120) as api:
                    revision = api.get(endpoint).json()["revision"]
                    refusal = api.post(endpoint + "/generate", json=dict(revision=revision, capture=stage["capture"]["id"],
                                                                         prompt="Warm coastal station"))
                    assert refusal.status_code == 422 and name in refusal.text
                    model, = (m for m in api.get("/models").json() if m["name"] == name)
                    assert not model["present"] and model["fetch"] and "panorama.edit" in model["pipelines"]
                    rejected += f"; missing {name} returned 422 with recovery in Models"
                    stage["requests"].append(dict(method="POST", url=endpoint + "/generate", status=422))
            entry = ENTRIES[name]
            for filename in entry.files:
                relative = Path(entry.dir) / entry.saved(filename)
                target = root / "data/models" / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.hardlink_to(repo / "models" / relative)
        runtime.command([node, "tools/verify_panorama_edit.mjs", *(["--desktop"] if desktop else [])], timeout=1800)
        edit = json.loads((root / "native-edit.json").read_text(encoding="utf-8"))
        with closing(sqlite3.connect((root / "data/studio.db").as_uri() + "?mode=ro", uri=True)) as db:
            edit["stored_tags"], = db.execute("SELECT COUNT(*) FROM artifact_tag WHERE artifact_id=?",
                                              (edit["artifact"]["id"],)).fetchone()
        verify_edit(edit, stage)
        sample = edit["sample"]
        with httpx.Client(base_url=stage["host"], trust_env=False) as api:
            uploaded = api.get(f"/artifacts/{sample['background']}/file")
            uploaded.raise_for_status()
            with Image.open(io.BytesIO(uploaded.content)) as image:
                sample["uploaded_rgba_sha256"] = hashlib.sha256(image.convert("RGBA").tobytes()).hexdigest()
        generation = json.loads((repo / SAMPLES / "generation.json").read_bytes())
        verify_sample((repo / SAMPLES / "coastal-station.png").read_bytes(), generation, sample)
        (root / "native-edit.json").write_text(json.dumps(edit, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        stage["requests"].extend(edit["requests"])
        stage["actions"].extend(edit["actions"])
    finally:
        runtime.close()
    assert all(p.poll() is not None for p in runtime.processes)
    if desktop:
        api_process.wait(timeout=30)
    flow_id = "panorama-still-" + surface
    flow = next(f for f in json.loads((repo / "verification.json").read_text())["flows"] if f["id"] == flow_id)
    actuals = {"geometry": f"Reloaded capture at 179° yaw and 20° roll, moved to 50°, verified returned camera, mask strokes, PNG export and seam masks; {stage['widths']}",
               "generation": f"MOSS text-to-image job {generation['job']} at {generation['finished_at']} UTC, seed {generation['request']['seed']}, PNG {sample['sha256']} imported as background {sample['background']}. Capture {edit['capture']['image']} edited by native job {edit['job']['id']} in {edit['job']['timings']['total']}s; generated asset {edit['artifact']['id']} returned at saved camera; export SHA256 {edit['export_sha256']}",
               "rejections": rejected,
               "ownership": "Create, select and legacy import each kept their chosen scene and history after all three older GET responses arrived",
               "identity": f"{surface} {stage['browser']}, {platform.platform()}, Python {platform.python_version()}, API port {url.port}, PID {listener}, build {head}, JS SHA256 {bundle}, native SHA256 {native_digest}",
               "cleanup": "Isolated synthetic store, blank settings file and owned servers closed"}
    actuals["generation"] += f"; {edit['stored_tags']} tags stored for the generated artifact"
    receipt = dict(flow=flow_id, head=head, build_head=stage["head"], environment_id=environment,
                   test_scope=scope, browser_tool=browser_tool, observations=[
                       {**a, "pass": True, "actual": actuals[a["id"]]} for a in flow["assertions"]],
                   actions=[dict(action=" / ".join(stage["actions"]), expected="Saved camera round trip and latest scene", actual=actuals["geometry"])],
                   requests=stage["requests"])
    shared.emit_receipt(root, receipt, shared.PANORAMA_INPUTS)
