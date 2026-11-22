"""Measure production Studio checkouts with one fresh three-scene image benchmark."""
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from types import SimpleNamespace
from urllib.request import urlopen

import psutil

import image_benchmark
import verify_dialogue_local as shared
from verify_world_host import live_host


BASELINE = "31cc8d40fdb07ea71bed3fa486ce8f80829bdf3f"
ENTRIES = ("chameleon-still", "angles", "brick-toy", "depth-map", "styles", "remove-bg",
           "upscale", "z-image", "create-image", "moss-image", "figure-3d")
CASES = {"create-image": "create-image-caption", "styles": "styles-enhancement-toggle", "z-image": "z-image-4-steps"}
INPUTS = ("backend/studio", "backend/pyproject.toml", "frontend", "requirements.txt", "docs/lab/inventory.json",
          "docs/lab/freefield.manifest.json", "docs/lab/freefield.manifest.lock.json")
ALLOCATOR = "expandable_segments:True,per_process_memory_fraction:0.58"
WORKING_SET_BYTES = 18 * 2**30
DRIVER = ("tools/measure_freefield_memory.py", "tools/verify_freefield.mjs", "tools/verify_world_host.py",
          "tools/verify_dialogue_local.py", "tools/image_benchmark.py", "tools/lab.py", "tools/generate_benchmark_scenes.mjs")


def git(repo, *args):
    return subprocess.check_output(["git", "--no-replace-objects", *args], cwd=repo)


def implementation(repo, head):
    return hashlib.sha256(git(repo, "ls-tree", "-z", head, "--", *INPUTS)).hexdigest()


def checkout(repo):
    head = git(repo, "rev-parse", "HEAD").decode().strip()
    assert not git(repo, "status", "--porcelain", "--untracked-files=all", "--", *INPUTS), "Dirty measured runtime"
    return head, implementation(repo, head)


def write(path, data):
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def working_set_limit(pid, *, install=False):
    """Set or read the Windows hard maximum for this scratch backend alone."""
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    size = ctypes.c_size_t
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.SetProcessWorkingSetSizeEx.argtypes = [wintypes.HANDLE, size, size, wintypes.DWORD]
    kernel.GetProcessWorkingSetSizeEx.argtypes = [wintypes.HANDLE, ctypes.POINTER(size),
                                                  ctypes.POINTER(size), ctypes.POINTER(wintypes.DWORD)]
    handle = kernel.OpenProcess(0x0100 | 0x0400, False, pid)  # PROCESS_SET_QUOTA | PROCESS_QUERY_INFORMATION
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        hard_max = 4  # QUOTA_LIMITS_HARDWS_MAX_ENABLE
        if install and not kernel.SetProcessWorkingSetSizeEx(handle, 1 << 20, WORKING_SET_BYTES, hard_max):
            raise ctypes.WinError(ctypes.get_last_error())
        minimum, maximum, flags = size(), size(), wintypes.DWORD()
        if not kernel.GetProcessWorkingSetSizeEx(handle, ctypes.byref(minimum), ctypes.byref(maximum), ctypes.byref(flags)):
            raise ctypes.WinError(ctypes.get_last_error())
        assert flags.value & hard_max and maximum.value == WORKING_SET_BYTES
        return maximum.value
    finally:
        kernel.CloseHandle(handle)


def run_job(entry):
    def registry():
        with urlopen(os.environ["STUDIO_BENCHMARK_API"] + "/health", timeout=30) as response:
            health = json.load(response)
        return {key: health[key] for key in ("model", "loads", "moves")}

    started = time.time_ns()
    initial = registry()
    subprocess.run([str(shared.NODE), "tools/verify_freefield.mjs", entry], check=True)
    dest = Path(os.environ["STUDIO_BENCHMARK_OUTPUT"])
    receipt = json.loads((dest / "receipt.json").read_bytes())
    identity = json.loads(os.environ["FREEFIELD_MEASURED_PROCESS"])
    assert receipt["instance"] == identity["instance"]
    final = registry()
    write(dest / "window.json", dict(identity=identity, start=started, end=time.time_ns(), job=receipt["job"],
                                     initial=initial, final=final))


def sample(process, identity, destination, ready, stop):
    from psutil import _psutil_windows
    from psutil._pswindows import pinfo_map

    # Read working set and private bytes from the Windows process table. Buffer the
    # trace so a filesystem stall cannot interrupt sampling during a model change.
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(["head", "instance", "pid", "time_ns", "rss", "private", "available", "commit_available"])
    while True:
        last = stop.is_set()
        memory = _psutil_windows.proc_info(process.pid)
        _, available, _, commit = _psutil_windows.virtual_mem()
        writer.writerow([identity["head"], identity["instance"], process.pid, time.time_ns(),
                         memory[pinfo_map["wset"]], memory[pinfo_map["mem_private"]], available, commit])
        if min(available, commit) < 10 * 2**30:
            process.terminate()
            raise RuntimeError("Windows headroom fell below 10 GiB")
        ready.set()
        if last:
            break
        stop.wait(.1)
    body = stream.getvalue().encode("utf-8")
    with destination.open("xb") as file:
        file.write(body)
    return hashlib.sha256(body).hexdigest()


def measure(repo, role, run):
    from concurrent.futures import ThreadPoolExecutor
    folder, scenes = image_benchmark.prepare(run)
    driver = git(shared.REPO, "rev-parse", "HEAD").decode().strip()
    git(shared.REPO, "diff", "--exit-code", driver, "--", *DRIVER)
    head, tree = checkout(repo)
    assert role in ("before", "after") and (role == "before") == (head == BASELINE)
    os.environ["WIKI_VERIFICATION_HEAD"] = head
    root = Path(tempfile.mkdtemp(prefix=role + "-", dir=folder))
    host = SimpleNamespace(REPO=repo, NODE=shared.NODE, Runtime=shared.Runtime, ready=shared.ready)
    # Use a fresh bytecode cache for each backend. Vite builds the measured checkout's frontend.
    with live_host(host, "browser", root, {"PYTORCH_CUDA_ALLOC_CONF": ALLOCATOR,
                   "PYTHONPYCACHEPREFIX": str(root / "pycache")}) as (runtime, process, _):
        api = runtime.env["STUDIO_BENCHMARK_API"]
        # This first identity lookup can hash installed checkpoints in a fresh scratch store.
        with urlopen(api + "/comic-dependencies", timeout=600) as response:
            instance = json.load(response)["instance_id"]
        actual = Path(process.environ()["PYTHONPATH"]).resolve()
        assert actual == repo / "backend" and checkout(actual.parent) == (head, tree)
        assert process.cmdline()[1:] == ["-m", "studio.server", "--port", "8765"]
        limit = working_set_limit(process.pid, install=True)
        identity = dict(head=head, implementation=tree, pid=process.pid, created=process.create_time(), instance=instance)
        folder_out = folder / role
        folder_out.mkdir()
        gpu = subprocess.check_output(["nvidia-smi", "--query-gpu=name,memory.total,driver_version",
                                       "--format=csv,noheader"], text=True).strip()
        measured_host = dict(identity=identity, run=run, bundle=runtime.env["PANORAMA_BUNDLE"],
              platform=platform.platform(), python=platform.python_version(), gpu=gpu, allocator=ALLOCATOR,
              host=platform.node(), driver_head=driver, entries=ENTRIES, working_set_limit=limit)
        env = dict(runtime.env, FREEFIELD_MEASURED_PROCESS=json.dumps(identity), STUDIO_BENCHMARK_DATA=str(root / "data"))
        ready, stop = threading.Event(), threading.Event()
        with ThreadPoolExecutor(1) as pool:
            sampler = pool.submit(sample, process, identity, folder_out / "samples.csv", ready, stop)
            try:
                if not ready.wait(timeout=30):
                    raise RuntimeError("Collector did not start before the first job")
                for entry in ENTRIES:
                    case = role + "-" + entry
                    command = [sys.executable, str(Path(__file__).resolve()), "--job", entry]
                    if not image_benchmark.apply_all(folder, scenes, command, case,
                            studio_env=dict(env, STUDIO_FREEFIELD_CASE=CASES.get(entry, entry + "-default"))):
                        raise RuntimeError(f"Incomplete browser benchmark: {case}")
                    if sampler.done():
                        sampler.result()
            finally:
                stop.set()
                trace_digest = sampler.result()
        assert process.is_running() and checkout(repo) == (head, tree)
        assert working_set_limit(process.pid) == limit
        git(shared.REPO, "diff", "--exit-code", driver, "--", *DRIVER)
        write(folder_out / "host.json", dict(measured_host, samples_sha256=trace_digest))
    print(f"{role}: {head}, {len(ENTRIES)*3} jobs on {instance}", flush=True)


def pack(run, destination):
    folder, scenes = image_benchmark.prepare(run)
    with zipfile.ZipFile(destination, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=1) as archive:
        names = ["scenes.json", "jobs.json", "sources.json"]
        names.extend(s[stage]["file"] for s in scenes for stage in ("moss", "anima"))
        for role in ("before", "after"):
            host = (folder / role / "host.json").read_bytes()
            trace = (folder / role / "samples.csv").read_bytes()
            assert hashlib.sha256(trace).hexdigest() == json.loads(host)["samples_sha256"], "Collector bytes changed since measurement"
            archive.writestr(role + "/host.json", host)
            archive.writestr(role + "/samples.csv", trace)
            for entry in ENTRIES:
                for scene in scenes:
                    prefix = f"{role}-{entry}/{scene['name']}/"
                    names.extend(prefix + name for name in ("window.json", "receipt.json", "output.png"))
        for name in names:
            archive.write(folder / name, name)


if __name__ == "__main__":
    if sys.argv[1] == "--job":
        run_job(sys.argv[2])
    elif sys.argv[1] == "--pack":
        pack(*sys.argv[2:])
    else:
        role, repo, run = sys.argv[1:]
        measure(Path(repo).resolve(), role, run)
