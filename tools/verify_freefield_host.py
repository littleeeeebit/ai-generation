"""Run the Freefield form inventory and a model-backed gallery round trip in an isolated browser."""
import hashlib
import json
import os
import platform
import subprocess
import sys
import tempfile
from pathlib import Path

if __name__ == "__main__" and not sys.flags.isolated:
    raise SystemExit("Use python -I tools/verify_freefield_host.py")

sys.path.insert(0, str(Path(__file__).resolve().parent))
import verify_dialogue_local as shared
from verify_world_host import live_host


def main():
    repo = shared.REPO
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()
    mount = Path(os.environ.get("WIKI_VERIFICATION_ARTIFACTS", repo / "artifacts/review"))
    paths = (*shared.PANORAMA_INPUTS, "docs/lab")
    os.environ.setdefault("WIKI_VERIFICATION_HEAD", head)
    os.environ.setdefault("WIKI_VERIFICATION_ENVIRONMENT", platform.node() + "-isolated")
    os.environ.setdefault("WIKI_VERIFICATION_SCOPE", "Freefield catalogue and generated image")
    os.environ.setdefault("WIKI_VERIFICATION_BROWSER", "playwright-chromium")
    os.environ["WIKI_VERIFICATION_ARTIFACTS"] = str(mount)
    assert os.environ["WIKI_VERIFICATION_HEAD"] == head
    shared.assert_reviewed_tree(head, paths)
    scratch = repo / "artifacts/freefield/results"
    scratch.mkdir(exist_ok=True, parents=True)
    root = Path(tempfile.mkdtemp(prefix="browser-", dir=scratch))
    output = root / "observed"
    output.mkdir()
    with live_host(shared, "browser", root, {"PYTORCH_CUDA_ALLOC_CONF":
                   "expandable_segments:True,per_process_memory_fraction:0.58"}) as (runtime, process, _):
        runtime.env.update(STUDIO_BENCHMARK_DATA=str(root / "data"), STUDIO_BENCHMARK_OUTPUT=str(output),
                           STUDIO_BENCHMARK_PYTHON=sys.executable)
        runtime.command([str(shared.NODE), "tools/verify_freefield_catalogue.mjs"], timeout=600)
        forms = json.loads((output / "forms.json").read_bytes())
        from psutil import _psutil_windows
        series = []
        images = []
        for number in range(1, 4):
            trial = output / f"run-{number}"
            trial.mkdir()
            runtime.env["STUDIO_BENCHMARK_OUTPUT"] = str(trial)
            runtime.command([str(shared.NODE), "tools/verify_freefield.mjs", "z-image"], timeout=3600)
            observed = json.loads((trial / "receipt.json").read_bytes())
            assert observed["instance"] == forms["instance"]
            image = trial / "output.png"
            with image.open("rb") as f:
                assert hashlib.file_digest(f, "sha256").hexdigest() == observed["sha256"]
            images.append(image)
            memory = process.memory_info()
            _, physical, _, commit = _psutil_windows.virtual_mem()
            series.append(dict(receipt=observed, rss_gib=round(memory.rss / 2**30, 4),
                               private_gib=round(memory.private / 2**30, 4),
                               available_gib=round(physical / 2**30, 4), commit_available_gib=round(commit / 2**30, 4)))
        job = series[0]["receipt"]
        gpu = subprocess.check_output(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"],
                                      text=True).strip()
        receipt = dict(head=head, forms=forms, job=job, repeats=series, environment=os.environ["WIKI_VERIFICATION_ENVIRONMENT"],
                       platform=platform.platform(), python=platform.python_version(), gpu=gpu,
                       api=runtime.env["STUDIO_BENCHMARK_API"], backend_pid=process.pid)
    shared.assert_reviewed_tree(head, paths)
    dest = mount / "results/freefield" / head
    dest.mkdir(parents=True, exist_ok=True)
    for filename, image in zip(("output.png", "output-2.png", "output-3.png"), images, strict=True):
        (dest / filename).write_bytes(image.read_bytes())
    (dest / "browser.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    print(f"{head}: {gpu}, Chromium {forms['browser']}, bundle {forms['bundle']}, "
          f"{len(forms['seen'])} forms, {len(forms['stages'])} image stages, "
          f"Z-Image job {job['job']}, gallery PNG {job['sha256']}")


if __name__ == "__main__":
    main()
