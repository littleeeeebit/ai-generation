"""Execute the registered World flow on an isolated Studio and retain its measured inputs."""

import hashlib
import json
import os
import platform
import re
import socket
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

import psutil

from image_benchmark import SCENES, prepare, run_folder
from lab import scratch_models
from verify_panorama_local import native_backend


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


@contextmanager
def live_host(shared, surface, root, extra_env=None):
    repo = shared.REPO
    desktop = surface == "desktop"
    head = os.environ["WIKI_VERIFICATION_HEAD"]
    runtime = shared.Runtime(root)
    env = runtime.env
    env.update(extra_env or {})
    (root / "provider.env").touch()
    data = root / "data"
    data.mkdir()
    models = scratch_models()
    assert not (models / "loras").exists()
    for name in ("models", "vendor"):
        subprocess.run(["cmd", "/c", "mklink", "/J", str(data / name), str(models.parent / name)],
                       check=True, capture_output=True)
    env.update(PYTHONPATH=str(repo / "backend"), PYTHONUTF8="1", VITE_API_URL="http://127.0.0.1:8765")
    frontend = repo / "frontend"
    node = str(shared.NODE)
    native_sha = None
    api_process = None
    try:
        for port in (5173, 9223 if desktop else 8765):
            with socket.socket() as probe:
                probe.bind(("127.0.0.1", port))
        dist = root / "dist"
        vite = [node, "node_modules/vite/bin/vite.js"]
        runtime.command([*vite, "build", "--outDir", str(dist)], frontend)
        index = dist / "index.html"
        html = index.read_text(encoding="utf-8")
        script = re.search(r'<script\b[^>]*\bsrc="(/assets/[^"]+\.js)"', html)[1]
        env["PANORAMA_BUNDLE"] = digest(dist / script[1:])
        index.write_text(html.replace("</head>", f'<meta name="verification-head" content="{head}"></head>'), encoding="utf-8")
        server = runtime.start([*vite, "preview", "--outDir", str(dist), "--host", "localhost",
                                "--port", "5173", "--strictPort"], "web.txt", frontend)
        shared.ready("http://localhost:5173", server, 45)
        if desktop:
            cargo = Path.home() / ".cargo/bin/cargo.exe"
            env["PATH"] += os.pathsep + str(cargo.parent)
            runtime.command([str(cargo), "build", "--offline", "--locked", "--manifest-path",
                             str(frontend / "src-tauri/Cargo.toml")], timeout=600)
            exe = frontend / "src-tauri/target/debug/studio.exe"
            native_sha = digest(exe)
            env.update(APPDATA=str(root / "appdata"), WEBVIEW2_USER_DATA_FOLDER=str(root / "webview"),
                       WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS="--remote-debugging-port=9223")
            owner = runtime.start([str(exe)], "native.txt")
            shared.ready("http://127.0.0.1:9223/json/version", owner, 180)
            api_process = native_backend(owner, shared)
        else:
            owner = runtime.start([sys.executable, "-m", "studio.server", "--port", "8765"], "api.txt")
            shared.ready(env["VITE_API_URL"] + "/health", owner, 180)
            api_process = psutil.Process(owner.pid)
        port, = [c.laddr.port for c in api_process.net_connections("tcp") if c.status == "LISTEN"]
        assert Path(api_process.exe()).resolve() == Path(sys.executable).resolve()
        assert Path(api_process.environ()["STUDIO_DATA_DIR"]).resolve() == data
        env["STUDIO_BENCHMARK_API"] = f"http://127.0.0.1:{port}"
        yield runtime, api_process, native_sha
    finally:
        runtime.close()
        if desktop and api_process and api_process.is_running():
            api_process.terminate()
            api_process.wait(timeout=30)
    assert all(p.poll() is not None for p in runtime.processes)


def run(shared, surface, paths):
    repo = shared.REPO
    desktop = surface == "desktop"
    head, environment, scope, browser, output = (os.environ["WIKI_VERIFICATION_" + k] for k in shared.VERIFICATION_ENV)
    assert browser == "playwright-chromium" and environment and scope
    run_id = os.environ.get("STUDIO_WORLD_COHORT", "world-" + head[:12])
    recipes = Path(os.environ.get("STUDIO_WORLD_SCENES", SCENES)).resolve()
    folder, sources = prepare(run_id, recipes)
    assert folder == run_folder(run_id)
    case = surface + "-upstream"
    results = repo / "artifacts/panorama-world/results"
    results.mkdir(parents=True, exist_ok=True)
    root = Path(tempfile.mkdtemp(prefix=surface + "-", dir=results))
    data = root / "data"
    with live_host(shared, surface, root) as (runtime, api_process, native_sha):
        env = runtime.env
        api = env["STUDIO_BENCHMARK_API"]
        port = int(api.rsplit(":", 1)[1])
        runtime.command([sys.executable, "tools/image_benchmark.py", "--run", run_id, "--scenes", str(recipes), "--case", case,
                         "--side", "512", "--api", api, "--data", str(data), "--",
                         str(shared.NODE), "tools/verify_panorama_world.mjs", *(["--desktop"] if desktop else [])], timeout=10800)
        runtime.command([sys.executable, "tools/panorama_world_results.py", run_id, case])
        runtime.command([sys.executable, "tools/compare_panorama_world.py", run_id, case, "--data", str(data)], timeout=600)
    def read(name):
        return json.loads((folder / case / name).read_bytes())
    scenes = []
    for source in sources:
        name = source["name"]
        r = read(name + "/receipt.json")
        assert r["build"]["head"] == head and r["build"]["bundle"] == env["PANORAMA_BUNDLE"]
        assert r["reopened"] and r["host"] == api and r["unsupported"] and "Missing World asset" in r["missing"]["detail"]
        scenes.append(dict(name=name, scene=r["scene"], build=r["build"], actions=r["actions"], requests=r["requests"],
                           reconstructed=r["panorama.reconstruct"], completed=r["panorama.edit"],
                           unsupported=r["unsupported"], missing=r["missing"], reopened=r["reopened"],
                           hashes={k: digest(folder / case / name / (k + ".png"))
                                   for k in ("input", "before", "yaw-preview", "yaw-image", "image", "mask", "completed", "reopened")}))
    actuals = {"reconstruction": [s["reconstructed"]["params"] for s in scenes],
               "reshoot": read("pixels.json"), "camera": read("upstream-comparison.json"),
               "reopen": [[s["scene"], s["reopened"], s["unsupported"], s["missing"]] for s in scenes],
               "identity": dict(os=platform.platform(), python=sys.version, backend_pid=api_process.pid, port=port,
                                build=scenes[0]["build"], native_sha256=native_sha, scratch=str(data), closed=True)}
    flow = "panorama-world-" + surface
    assertions = next(f["assertions"] for f in json.loads((repo / "verification.json").read_bytes())["flows"] if f["id"] == flow)
    receipt = dict(head=head, build_head=head, flow=flow, environment_id=environment, test_scope=scope,
                   browser_tool=browser, run=run_id, sources=sources, scenes=scenes,
                   measurements=actuals, exhibits={k: digest(folder / case / (k + ".jpg"))
                                                   for k in ("comparison", "upstream-comparison")},
                   observations=[{**a, "actual": json.dumps(actuals[a["id"]], ensure_ascii=False), "pass": True}
                                 for a in assertions],
                   requests=[dict(method="POST", url=url, status=status) for s in scenes for url, status in s["requests"]],
                   actions=[dict(action=str(s["actions"]), actual=s["scene"], expected="Reopened with four World objects") for s in scenes])
    out = Path(output)
    assert out.is_absolute()
    out.mkdir(parents=True, exist_ok=True)
    packet = Path(tempfile.mkdtemp(prefix=flow + "-", dir=out))
    shared.emit_receipt(packet, receipt, paths)
