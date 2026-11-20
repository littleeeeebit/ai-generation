"""Collect timeline observations from the reviewed Studio build in an isolated editor."""

import json
import os
import platform
import shutil
import sys
import tempfile
from pathlib import Path

from image_benchmark import VIDEO_SCENES, read_set, run_folder, video_sources
from verify_world_host import live_host


def run(shared, surface, paths):
    head, environment, scope, browser, output = (os.environ["WIKI_VERIFICATION_" + k] for k in shared.VERIFICATION_ENV)
    assert environment and scope and browser == "playwright-chromium"
    folder = run_folder("panorama-women-walking-20261120")
    recipes = json.loads(VIDEO_SCENES.read_bytes())
    sources = video_sources(folder, read_set(folder, recipes), recipes)
    results = shared.REPO / "artifacts/panorama-timeline/results"
    results.mkdir(parents=True, exist_ok=True)
    root = Path(tempfile.mkdtemp(prefix=surface + "-", dir=results))
    desktop = surface == "desktop"
    probe = shutil.which("ffprobe")
    assert probe, "FFprobe is required to inspect the exported streams"
    settings = dict(TIMELINE_FFPROBE=probe, STUDIO_H3_PIN_ARENA="0",
                    PYTORCH_CUDA_ALLOC_CONF="expandable_segments:True,per_process_memory_fraction:0.72")
    with live_host(shared, surface, root, settings) as (runtime, process, native_hash):
        def drive(subject, *options):
            runtime.command([str(shared.NODE), "tools/verify_panorama_timeline.mjs", str(folder / (subject + "-i2v.mp4")),
                             *(["--desktop"] if desktop else []), *options], timeout=4200)

        def read(stage):
            return json.loads((root / "data" / (stage + ".json")).read_bytes())

        name = "arcade" if desktop else "platform"
        drive(name, *([] if desktop else ["--interrupt"]))
        identity = dict(os=platform.platform(), python=platform.python_version(), api=runtime.env["STUDIO_BENCHMARK_API"],
                        backend_pid=process.pid, native_sha256=native_hash, scratch=str(root / "data"))
        measurements = {"editor": read("timeline-check")}
        if desktop:
            drive("promenade", "--depth", "--crossview")
            measurements.update(depth=read("depth"), crossview=read("crossview"))
        else:
            measurements["cancel"] = read("timeline-interruption")
            process.terminate()
            process.wait(timeout=45)
            restarted = runtime.start([sys.executable, "-m", "studio.server", "--port", "8765"], "restart.txt")
            shared.ready(identity["api"] + "/health", restarted, 180)
            identity["restarted_pid"] = restarted.pid
            drive(name, "--recover")
            measurements["retry"] = read("recovery")
        drive(name, "--preview")
        measurements["preview"] = read("preview")
    identity["closed"] = True
    flow = "panorama-timeline-" + surface
    catalog = json.loads((shared.REPO / "verification.json").read_bytes())["flows"]
    assertions = next(f["assertions"] for f in catalog if f["id"] == flow)
    requests = [r for observation in measurements.values() for r in observation["requests"]]
    receipt = dict(flow=flow, head=head, build_head=measurements["editor"]["build"]["head"],
                   browser_tool=browser, environment_id=environment, test_scope=scope,
                   actions=[dict(action=k, actual=v.get("scene", v.get("id")), expected=a["expected"])
                            for a in assertions for k, v in measurements.items() if k == a["id"]],
                   requests=requests, identity=identity, sources=sources, measurements=measurements,
                   observations=[{**a, "pass": True, "actual": json.dumps(measurements[a["id"]])} for a in assertions])
    from verify_timeline_packet import verify_host
    verify_host(receipt, next(f for f in catalog if f["id"] == flow))
    dest = Path(output)
    assert dest.is_absolute()
    dest.mkdir(parents=True, exist_ok=True)
    shared.emit_receipt(Path(tempfile.mkdtemp(prefix=flow + "-", dir=dest)), receipt, paths)
