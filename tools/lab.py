"""The optimization lab: frozen trials of optimization candidates, run one at a time through the app.

python tools/lab.py freeze                    # hash docs/lab/manifest.json into docs/lab/manifest.lock.json
python tools/lab.py run [--run ID] [--only CASE,...]   # sequential trials; the same ID resumes
python tools/lab.py report --run ID           # artifacts/lab/runs/<ID>/results report and contact sheet
python tools/lab.py sources                   # checks every research-register URL -> docs/lab/sources.json

It is not a generation engine. Each trial is a POST /jobs to the studio backend this tool starts on a
scratch data dir (artifacts/lab/data, models linked in without the user's LoRAs) with the trial's own
settings; the job's timings come from engine.timing, the grid from tools/contact_sheet.py. A trial is
one case of the manifest at one repeat; its ID carries the hash of everything that decides its output
(pipeline, request, settings, output contract, the sha256 of every model file it loads, the package
versions). `run` refuses a manifest that changed after `freeze` and models or packages that differ
from the frozen identity; a run pins its manifest, lock and source revision under inputs/ when it
starts, refuses a resume with other ones, and `report` reads them from there. Repeats of one case
share a backend (the first after a restart is cold, the next warm); between cases the backend goes
back to the baseline settings and is checked there. The run stops only processes it started,
recorded by pid and creation time.

Per attempt the tool records the job's phases, total, steps and PyTorch peaks (allocated, reserved,
post-job residency), and samples once a second: NVML device memory and utilisation, the backend
process tree's RSS and disk reads, system RAM available, and Windows' per-process GPU dedicated and
shared usage. Watchdog: an attempt is alive while its progress moves, the GPU works or the backend
reads from disk; `stall_s` without any of them, or `max_s` in all, cancels it and, if the cancel does
not land, restarts the backend. Failures are classified (oom, dependency, stall, crash, transport,
contract, error) and retried up to the case's `attempts`; an attempt that settled its trial is never
run again on resume. Every attempt and every trial's final status
(passed, failed, timed-out, incompatible, unexecuted) is appended to
artifacts/lab/runs/<ID>/results.jsonl; `state.json` names the attempt in flight, so a killed run
resumes by reattaching to that job.
"""

import argparse
import contextlib
import hashlib
import importlib.util
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs" / "lab"
MANIFEST, LOCK = DOCS / "manifest.json", DOCS / "manifest.lock.json"
LAB = ROOT / "artifacts" / "lab"
DATA, RUNS = LAB / "data", LAB / "runs"
PORT, VITE_PORT = 10765, 5173  # off the studio's usual 8765, so a run never meets another session's server
API = f"http://127.0.0.1:{PORT}"
TERMINAL = ("done", "failed", "cancelled")
FINAL = ("passed", "failed", "timed-out", "incompatible", "unexecuted")
# The settings a trial may change; anything else a case names is refused at freeze.
CONTROLLED = ("STUDIO_SAGE", "STUDIO_COMPILE", "STUDIO_STEP_CACHE", "STUDIO_ANIMA_INT8", "STUDIO_VAE_TILING",
              "STUDIO_LOCAL_LLM_URL")
# Read by the process, not a studio setting: a case may cap the allocator to force a real OOM
# (this card's Windows driver spills to system memory instead of raising one). The server's own
# default is expandable_segments:True, so a case setting it keeps that.
PROCESS = ("PYTORCH_CUDA_ALLOC_CONF", "STUDIO_H3_PIN_ARENA")
GIB = 2**30
SHARED_FLOOR_GIB = 0.08  # Windows' shared GPU usage of a backend that never spilled, on this machine


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def canon(x) -> bytes:
    return json.dumps(x, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def digest(x) -> str:
    return hashlib.sha256(canon(x)).hexdigest()


def write_atomic(path: Path, text: str) -> None:
    """Replaces `path` whole or not at all: a runner killed while writing leaves the previous file."""
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def read_journal(path: Path) -> list[dict]:
    """A JSONL journal's complete records. Each record is one append ending in a newline, so only
    the text after the last newline can be cut short (the runner killed mid-append): it counts
    when it parses whole and is left out when it does not. A damaged line before it is an error."""
    if not path.is_file():
        return []
    *lines, tail = path.read_text(encoding="utf-8").split("\n")
    out = [json.loads(line) for line in lines if line.strip()]
    if tail.strip():
        try:
            out.append(json.loads(tail))
        except json.JSONDecodeError:
            pass
    return out


def repair_journal(path: Path) -> None:
    """Ends the journal on a newline before anything is appended to it: a complete last record
    whose newline was lost gets it, a cut-short one moves to `<name>.partial`."""
    if not path.is_file():
        return
    raw = path.read_bytes()
    cut = raw.rfind(b"\n") + 1
    tail = raw[cut:]
    if not tail.strip():
        return
    try:
        json.loads(tail)
        with path.open("ab") as f:
            f.write(b"\n")
    except ValueError:
        with path.with_name(path.name + ".partial").open("ab") as f:
            f.write(tail + b"\n")
        with path.open("r+b") as f:
            f.truncate(cut)


# ---- manifest ------------------------------------------------------------------------------------

def load_manifest(path: Path = MANIFEST) -> dict:
    m = json.loads(path.read_text(encoding="utf-8"))
    ids = [c["id"] for c in m["cases"]]
    if len(ids) != len(set(ids)):
        raise SystemExit("case ids repeat")
    for c in m["cases"]:
        if c["workload"] not in m["workloads"]:
            raise SystemExit(f"{c['id']}: unknown workload {c['workload']}")
        if bad := set(c.get("env", {})) - set(CONTROLLED + PROCESS):
            raise SystemExit(f"{c['id']}: settings outside the lab's control: {sorted(bad)}")
    return m


def config(m: dict, case: dict) -> dict:
    """Everything that decides a trial's output; its hash names the trial."""
    w = m["workloads"][case["workload"]]
    return {"pipeline": w["pipeline"], "request": {**w["request"], **case.get("request", {})},
            "env": {**m["baseline_env"], **case.get("env", {})}, "contract": {**w["contract"], **case.get("contract", {})},
            **({"panorama": w["panorama"]} if "panorama" in w else {}),
            **({"image_fixture": w["image_fixture"]} if "image_fixture" in w else {}),
            **({"reference_fixtures": w["reference_fixtures"]} if "reference_fixtures" in w else {})}


def trials(m: dict, ident: dict | None = None) -> list[dict]:
    """Every planned trial. With the frozen `ident` (identity()), a trial's hash also covers the
    content of the model files it loads and the package versions, so a file replaced at the same
    path, or another torch, makes another trial."""
    out = []
    for case in m["cases"]:
        cfg = config(m, case)
        key = cfg if ident is None else {**cfg, "packages": ident["packages"],
                                         "models": {f: ident["models"].get(f) for f in model_files(m, case)}}
        h = digest(key)[:12]
        out += [{"id": f"{case['id']}-{h}-r{r}", "case": case, "config": cfg, "hash": h, "repeat": r}
                for r in range(case.get("repeats", 1))]
    return out


# The packages whose versions decide what a trial computes.
PACKAGES = ("torch", "diffusers", "transformers", "accelerate", "safetensors", "comfy-kitchen", "sageattention",
            "numpy", "pillow", "av")


def packages() -> dict[str, str | None]:
    import importlib.metadata

    out: dict[str, str | None] = {"python": sys.version.split()[0]}
    for name in PACKAGES:
        try:
            out[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            out[name] = None
    return out


def model_files(m: dict, case: dict) -> list[str]:
    return requirements(m, case)["requires"].get("files", [])


def file_sha256(path: Path, cache: dict | None = None) -> str:
    """Hash the file in bounded memory, optionally caching model identities across trials."""
    if cache is not None:
        st = path.stat()
        key, stamp = str(path.resolve()), [st.st_size, st.st_mtime_ns]
        if (hit := cache.get(key)) and hit["stamp"] == stamp:
            return hit["sha256"]
    with path.open("rb") as f:
        result = hashlib.file_digest(f, "sha256").hexdigest()
    if cache is not None:
        cache[key] = {"stamp": stamp, "sha256": result}
    return result


def model_identity(models_dir: Path, rel: str, cache: dict) -> str | None:
    """A required model's content identity: a file's sha256, or for a directory the digest of every
    file's relative name and sha256 (hidden download caches left out); None when absent."""
    p = models_dir / rel
    if p.is_file():
        return "sha256:" + file_sha256(p, cache)
    if p.is_dir():
        files = sorted(f for f in p.rglob("*") if f.is_file()
                       and not any(part.startswith(".") for part in f.relative_to(p).parts))
        return "tree:" + digest({f.relative_to(p).as_posix(): file_sha256(f, cache) for f in files})
    return None


HASH_CACHE = LAB / "hash-cache.json"


def identity(m: dict, models_dir: Path, cache_path: Path = HASH_CACHE) -> dict:
    """What the programme runs on beside its manifest: the content of every model file a trial
    loads, and the package versions."""
    cache = json.loads(cache_path.read_text()) if cache_path.is_file() else {}
    files = sorted({f for c in m["cases"] for f in model_files(m, c)})
    out = {"models": {f: model_identity(models_dir, f, cache) for f in files}, "packages": packages()}
    if any(w["pipeline"] in ("panorama.render", "panorama.reconstruct") for w in m["workloads"].values()):
        import importlib.metadata
        for package in ("trimesh", "embreex", "plyfile", "flex-gemm", "utils3d_moge"):
            out["packages"][package] = importlib.metadata.version(package)
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    write_atomic(cache_path, json.dumps(cache, indent=1))
    return out


def freeze(m: dict, lock: Path = LOCK, models_dir: Path = ROOT / "models", cache_path: Path = HASH_CACHE) -> dict:
    for workload in m["workloads"].values():
        if "image_fixture" in workload:
            fixture_bytes(workload["image_fixture"][1])
        for fixture in workload.get("reference_fixtures", {}).values():
            fixture_bytes(fixture)
        assets = workload.get("panorama", {}).get("assets", {})
        for fixture in assets.values():
            if "path" in fixture:
                fixture_bytes(fixture)
            elif fixture.get("generated") not in ("image", "video") and fixture.get("reconstruct") not in assets:
                raise ValueError("Expected generated media, reconstruction or a pinned fixture")
    ident = identity(m, models_dir, cache_path)
    data = {"manifest_sha256": digest(m), "frozen_at": now(), "identity": ident,
            "trials": {t["id"]: t["hash"] for t in trials(m, ident)}}
    write_atomic(lock, json.dumps(data, indent=1) + "\n")
    return data


def check_frozen(m: dict, lock: Path = LOCK) -> dict:
    """The lock, when it was frozen from this manifest."""
    if not lock.is_file():
        raise SystemExit("not frozen: run `python tools/lab.py freeze` before any comparison")
    data = json.loads(lock.read_text(encoding="utf-8"))
    if data["manifest_sha256"] != digest(m):
        raise SystemExit("docs/lab/manifest.json changed after it was frozen; freeze again and start a new run")
    return data


def check_identity(m: dict, frozen: dict, models_dir: Path, cache_path: Path = HASH_CACHE) -> list[str]:
    """How the models and packages here differ from the frozen identity; empty when they match."""
    now_ = identity(m, models_dir, cache_path)
    was = frozen.get("identity") or {"models": {}, "packages": {}}
    out = [f"model {f}: frozen {was['models'].get(f)}, now {v}" for f, v in now_["models"].items()
           if was["models"].get(f) != v]
    out += [f"package {p}: frozen {was['packages'].get(p)}, now {v}" for p, v in now_["packages"].items()
            if was["packages"].get(p) != v]
    return out


# ---- classification ------------------------------------------------------------------------------

def classify(error: str | None) -> str:
    e = error or ""
    if re.search(r"OutOfMemoryError|out of memory|CUBLAS_STATUS_ALLOC_FAILED", e, re.I):
        return "oom"
    if re.search(r"ExpandError|Ollama|URLError|Connection(Refused|Reset)|ModuleNotFoundError|FileNotFoundError|"
                 r"No such file|not installed|timed out", e):
        return "dependency"
    return "error"


def final_status(reason: str | None) -> str:
    """An attempt's reason -> the trial status it ends in when no attempt passes."""
    return {None: "passed", "stall": "timed-out", "timeout": "timed-out", "hardware": "incompatible",
            "implementation": "unexecuted", "access": "unexecuted", "licensing": "unexecuted",
            "blocked-dependency": "unexecuted", "interrupted": "unexecuted"}.get(reason, "failed")


def retryable(reason: str | None) -> bool:
    """`interrupted`: the run stopped and the attempt's outcome cannot be seen, so another may run."""
    return reason in ("oom", "dependency", "stall", "timeout", "crash", "error", "transport", "interrupted")


def settled(row: dict) -> bool:
    """An attempt after which the trial takes no further attempt: it passed or cannot be helped by one."""
    return row.get("reason") is None or not retryable(row.get("reason"))


def requirements(m: dict, case: dict) -> dict:
    """The workload's requirements (its model files) with the case's added; not part of the trial
    hash, since they decide whether a trial can run, not what it outputs."""
    w, c = m["workloads"][case["workload"]].get("requires", {}), case.get("requires", {})
    merged = {**w, **c}
    for k in ("files", "modules"):
        merged[k] = list(dict.fromkeys(w.get(k, []) + c.get(k, [])))
    return {"requires": merged}


def precheck(case: dict, models_dir: Path, cc: tuple[int, int] | None) -> list[tuple[str, str]]:
    """Every (reason, detail) that keeps a case from running here, found before any GPU work; the
    first is the one its status follows (hardware, then packages, files, then implementation)."""
    req, out = case.get("requires", {}), []
    if req.get("missing_inputs"):
        out.append(("blocked-dependency", "Missing benchmark inputs: " + ", ".join(req["missing_inputs"])))
    if (need := req.get("compute_capability")) and cc is not None and cc < tuple(need):
        out.append(("hardware", f"needs compute capability {need[0]}.{need[1]}, this GPU is {cc[0]}.{cc[1]}"))
    if missing := [mod for mod in req.get("modules", []) if importlib.util.find_spec(mod) is None]:
        out.append(("blocked-dependency", f"python packages absent: {', '.join(missing)}"))
    if missing := [f for f in req.get("files", []) if not (models_dir / f).exists()]:
        out.append(("access" if req.get("gated") else "blocked-dependency",
                    f"model files absent under models/: {', '.join(missing)}"))
    if (task := req.get("implementation")) is not None:
        out.append(("implementation", f"needs {task}: {req.get('why', 'not implemented in the studio')}"))
    return out


# ---- watchdog ------------------------------------------------------------------------------------

class Watchdog:
    """Alive while the job's progress moves, the backend process works (CPU time: it launches every
    GPU kernel, compiles and streams) or reads from disk. Device-wide GPU utilisation is not a
    signal: another program on the card would keep a stalled job alive."""

    def __init__(self, stall_s: float, max_s: float, t0: float):
        self.stall_s, self.max_s, self.t0 = stall_s, max_s, t0
        self.last_alive, self.last_t, self.progress, self.io, self.cpu = t0, t0, None, None, None

    def see(self, t: float, progress: float, cpu_s: float | None, io_read: int | None,
            available_ram_gib: float | None = None) -> str | None:
        if available_ram_gib is not None and available_ram_gib < 8:
            return "memory-pressure"
        moved = progress != self.progress
        reading = io_read is not None and self.io is not None and io_read - self.io > 1 << 20
        working = cpu_s is not None and self.cpu is not None and cpu_s - self.cpu > 0.05 * max(t - self.last_t, 1e-3)
        if moved or reading or working:
            self.last_alive = t
        self.progress, self.io, self.cpu, self.last_t = progress, io_read, cpu_s, t
        if t - self.t0 > self.max_s:
            return "timeout"
        if t - self.last_alive > self.stall_s:
            return "stall"
        return None


# ---- sampling ------------------------------------------------------------------------------------

class Sampler:
    """Device and host readings while an attempt runs; None where a reading is unavailable."""

    def __init__(self, pid: int):
        import psutil

        self.psutil, self.proc = psutil, psutil.Process(pid)
        self.nvml = None
        try:
            import pynvml

            pynvml.nvmlInit()
            self.nvml, self.dev = pynvml, pynvml.nvmlDeviceGetHandleByIndex(0)
        except Exception:
            pass
        self.peak: dict[str, float] = {}
        self.min_avail: float | None = None
        self.counters: dict[str, float] = {}
        self._typeperf, self.child = None, None
        self._start_counters(pid)

    def _start_counters(self, pid: int) -> None:
        if os.name != "nt" or shutil.which("typeperf") is None:
            return
        paths = [f"\\GPU Process Memory(pid_{pid}_*)\\{c}" for c in ("Dedicated Usage", "Shared Usage")]
        # Contained: it ends with the runner, so a killed run leaves no sampler behind.
        self._typeperf = CHILDREN.popen(["typeperf", *paths, "-si", "1", "-sc", "10800"], stdout=subprocess.PIPE,
                                        stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace")
        self.child = ident(self._typeperf.pid)
        threading.Thread(target=self._read_counters, daemon=True).start()

    def _read_counters(self) -> None:
        header = None
        for line in self._typeperf.stdout:
            if not line.startswith('"'):  # typeperf's leading blank line and closing messages
                continue
            cells = [c.strip('"') for c in line.strip().split('","')]
            if cells[0].startswith("(PDH-CSV"):
                header = cells
                continue
            if header is None:
                continue
            for name, cell in zip(header[1:], cells[1:]):
                kind = "shared" if "Shared Usage" in name else "dedicated"
                try:
                    self.counters[kind] = max(self.counters.get(kind, 0.0), float(cell) / GIB)
                except ValueError:
                    pass

    def _tree(self):
        try:
            return [self.proc, *self.proc.children(recursive=True)]
        except self.psutil.Error:
            return []

    def sample(self) -> dict:
        s: dict = {}
        procs = self._tree()
        try:
            s["rss_gib"] = sum(p.memory_info().rss for p in procs) / GIB
            s["io_read"] = sum(p.io_counters().read_bytes for p in procs)
            s["cpu_s"] = sum(sum(p.cpu_times()[:2]) for p in procs)
        except self.psutil.Error:
            pass
        avail = self.psutil.virtual_memory().available / GIB
        s["available_ram_gib"] = avail
        self.min_avail = avail if self.min_avail is None else min(self.min_avail, avail)
        if self.nvml:
            mem = self.nvml.nvmlDeviceGetMemoryInfo(self.dev)
            s["device_used_gib"], s["device_total_gib"] = mem.used / GIB, mem.total / GIB
            s["util"] = float(self.nvml.nvmlDeviceGetUtilizationRates(self.dev).gpu)
        for k in ("rss_gib", "device_used_gib", "util"):
            if k in s:
                self.peak[k] = max(self.peak.get(k, 0.0), s[k])
        return s

    def close(self) -> dict:
        if self._typeperf:
            self._typeperf.kill()
            self._typeperf.wait()
        total = None
        if self.nvml:
            total = self.nvml.nvmlDeviceGetMemoryInfo(self.dev).total / GIB
        return {"device_peak_used_gib": self.peak.get("device_used_gib"), "device_total_gib": total,
                "gpu_util_peak": self.peak.get("util"), "backend_rss_peak_gib": self.peak.get("rss_gib"),
                "system_ram_available_min_gib": self.min_avail,
                "process_dedicated_peak_gib": self.counters.get("dedicated"),
                "process_shared_peak_gib": self.counters.get("shared")}


def spill(memory: dict | None, host: dict, explicit_offload: bool) -> str:
    """Whether Windows' system-memory fallback held GPU allocations: "suspected", "none" or "unknown".
    Evidence on any workload: a reserve past the card or the whole device full (other programs' VRAM
    included: the desktop holds ~1.6 GiB here). On a workload without explicit offload, also the
    process's shared GPU usage above the 0.08 GiB every normal job shows here: run 20261117-gpu3's
    untiled VAE decode held 0.28 GiB shared and ran 40x slower with the device sampled at 9.7 GiB.
    With explicit offload, pinned host memory counts as shared too, so shared usage is no evidence.
    PyTorch's exact reserve peak is not compared with Windows' dedicated count: that is sampled at
    1 Hz and misses sub-second peaks (run 20261117-gpu2: 6.12 GiB reserved, 5.31 GiB dedicated, on
    a normal job)."""
    total = host.get("device_total_gib")
    reserved = (memory or {}).get("peak_reserved_gib")
    if total is None or reserved is None:
        return "unknown"
    if reserved > total - 0.25 or (host.get("device_peak_used_gib") or 0) >= total - 0.05:
        return "suspected"
    shared = host.get("process_shared_peak_gib")
    if not explicit_offload and shared is not None and shared > SHARED_FLOOR_GIB + 0.1:
        return "suspected"
    return "none"


def warmth(before: dict | None, after: dict | None, fresh: bool) -> str:
    if before is None or after is None:
        return "unknown"
    loads = any(after["loads"].get(k, 0) > before["loads"].get(k, 0) for k in after["loads"])
    moves = any(after["moves"].get(k, 0) > before["moves"].get(k, 0) for k in after["moves"])
    return "cold-load" if loads else "warm-from-ram" if moves else ("cold-process" if fresh else "warm-resident")


def tree_bytes(path: Path, skip: str = "models") -> int:
    total = 0
    for p in path.iterdir() if path.is_dir() else []:
        if p.name == skip:
            continue
        if p.is_file():
            total += p.stat().st_size
        elif p.is_dir():
            total += sum(f.stat().st_size for f in p.rglob("*") if f.is_file())
    return total


# ---- output inspection ---------------------------------------------------------------------------

def probe_video(path: Path) -> dict:
    import imageio_ffmpeg

    gen = imageio_ffmpeg.read_frames(str(path))
    meta = next(gen)
    gen.close()
    frames, _ = imageio_ffmpeg.count_frames_and_secs(str(path))
    err = CHILDREN.run([imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-i", str(path)], timeout=120,
                       text=True, encoding="utf-8", errors="replace").stderr
    return {"fps": meta["fps"], "size": tuple(meta["size"]), "frames": frames, "audio": "Audio:" in err}


def video_frames(path: Path, n: int = 8):
    import imageio_ffmpeg
    import numpy as np

    count, _ = imageio_ffmpeg.count_frames_and_secs(str(path))
    want = {round(i * (count - 1) / max(n - 1, 1)) for i in range(n)}
    gen = imageio_ffmpeg.read_frames(str(path))
    w, h = next(gen)["size"]
    out = [np.frombuffer(f, np.uint8).reshape(h, w, 3) for i, f in enumerate(gen) if i in want]
    gen.close()
    return out


def green_fill_problem(image, source: Path | None, minimum: float) -> str | None:
    """Check only the opaque key color that the frozen scene asked Qwen to replace."""
    import numpy as np
    from PIL import Image

    if source is None:
        return "missing outpaint reference"
    with Image.open(source) as ref:
        if ref.size != image.size:
            return "outpaint reference size differs"
        green = np.all(np.asarray(ref.convert("RGBA")) == (0, 255, 0, 255), axis=2)
    if not green.any():
        return "reference has no opaque green fill area"
    output = np.asarray(image.convert("RGBA"))[green]
    opaque = output[:, 3] >= 245
    # A nearly transparent edit over the green scene can tint its export by a few levels.
    changed = (output[:, 0] > 5) | (output[:, 1] < 250) | (output[:, 2] > 5)
    filled = (opaque & changed).mean()
    if filled < minimum:
        return f"{filled:.2%} of green area filled, minimum {minimum:.0%}"
    return None


def painted_image_problem(image, source, mask, grow):
    import numpy as np
    import torch
    from PIL import Image, ImageOps
    from scipy.ndimage import binary_dilation

    if source is None or mask is None:
        return "missing inpaint source or brush mask"
    with Image.open(source) as original, Image.open(mask) as brush:
        rgb = ImageOps.exif_transpose(original).convert("RGB")
        scale = (1024**2 / (rgb.width * rgb.height)) ** .5
        size = tuple(round(side * scale / 16) * 16 for side in rgb.size)
        if image.size != size:
            return f"expected {size} for the scaled inpaint source"
        source_rgb = np.asarray(rgb.resize(size, Image.Resampling.LANCZOS))
        red = ImageOps.exif_transpose(brush).convert("RGB").getchannel("R")
        values = torch.from_numpy(np.array(red)).float()[None, None]
        selected = torch.nn.functional.interpolate(values, size=size[::-1], mode="bilinear",
                                                   align_corners=False)[0, 0].numpy() > 0
    if grow:
        selected = binary_dilation(selected, iterations=grow)
    changed = np.any(np.asarray(image.convert("RGB")) != source_rgb, axis=2)
    if outside := np.count_nonzero(changed & ~selected):
        return f"protected pixels changed outside the grown brush mask: {outside}"
    if not np.any(changed & selected):
        return "the requested edit changed no pixels inside the brush mask"
    return None


def inspect(kind: str, paths: list[Path], contract: dict, source: Path | None = None,
            mask: Path | None = None) -> list[str]:
    """What breaks the workload's output contract; empty when it holds."""
    import numpy as np
    from PIL import Image, ImageStat

    problems = []
    images_seen = set()
    if len(paths) != contract.get("count", 1):
        problems.append(f"{len(paths)} outputs, contract {contract.get('count', 1)}")
    for p in paths:
        if kind != contract["kind"]:
            problems.append(f"{p.name}: kind {kind}, contract {contract['kind']}")
            continue
        if kind == "image":
            with Image.open(p) as im:
                size = im.size
                color = im.convert("RGBA" if "foreground_alpha_from" in contract else "RGB")
                deviation = max(ImageStat.Stat(color).stddev)
                if contract.get("distinct_images"):
                    pixels = (size, hashlib.sha256(im.convert("RGBA").tobytes()).digest())
                    if pixels in images_seen:
                        problems.append(f"{p.name}: repeats another output image")
                    images_seen.add(pixels)
                if "foreground_alpha_from" in contract:
                    alpha = im.getchannel("A").getextrema() if im.mode == "RGBA" else None
                    if im.format != "PNG" or alpha is None or not alpha[0] < 128 <= alpha[1]:
                        problems.append(f"{p.name}: expected an RGBA PNG with a foreground matte")
                    if source is None:
                        problems.append(f"{p.name}: missing source image for foreground matte")
                    else:
                        with Image.open(source) as original:
                            if size != original.size or not np.array_equal(np.asarray(color)[:, :, :3], np.asarray(original.convert("RGB"))):
                                problems.append(f"{p.name}: source dimensions or RGB pixels changed")
                if "min_green_fill" in contract:
                    if problem := green_fill_problem(im, source, contract["min_green_fill"]):
                        problems.append(f"{p.name}: {problem}")
                if "painted_source" in contract:
                    if problem := painted_image_problem(im, source, mask, contract["grow_px"]):
                        problems.append(f"{p.name}: {problem}")
                if "scaled_alpha_from" in contract:
                    if source is None:
                        problems.append(f"{p.name}: missing upscale source")
                    else:
                        with Image.open(source) as original:
                            expected = tuple(n * contract["scale"] for n in original.size)
                            if size != expected:
                                problems.append(f"{p.name}: expected {expected} at {contract['scale']}x")
                            else:
                                alpha = original.convert("RGBA").getchannel("A").resize(expected, Image.Resampling.LANCZOS)
                                if im.mode != "RGBA" or im.getchannel("A").tobytes() != alpha.tobytes():
                                    problems.append(f"{p.name}: source alpha changed during upscale")
                if contract.get("continuous_wrap") and im.width > 1:
                    matte = Image.new("RGBA", size, (128, 128, 128, 255))
                    matte.alpha_composite(im.convert("RGBA"))
                    rgb = np.asarray(matte.convert("RGB"), dtype=np.int16)
                    wrap = np.abs(rgb[:, -1] - rgb[:, 0]).mean()
                    interior = np.abs(np.diff(rgb, axis=1)).mean(axis=(0, 2))
                    offset = 0
                    # A repair can move the discontinuity one column to either side of the join.
                    if len(interior) >= 3:
                        offset, wrap = max(((0, wrap), (-1, interior[-1]), (1, interior[0])), key=lambda pair: pair[1])
                        interior = interior[1:-1]
                    strongest = interior.max()
                    if wrap > strongest + 1:
                        location = f" at offset {offset:+d} px" if offset else ""
                        problems.append(f"{p.name}: wrap jump {wrap:.2f}/255{location} exceeds strongest interior jump {strongest:.2f}/255 by more than one level")
        else:
            v = probe_video(p)
            size = v["size"]
            if "fps" in contract and abs(v["fps"] - contract["fps"]) > 0.01:
                problems.append(f"{p.name}: {v['fps']} fps, contract {contract['fps']}")
            if "frames" in contract and v["frames"] != contract["frames"]:
                problems.append(f"{p.name}: {v['frames']} frames, contract {contract['frames']}")
            if "audio" in contract and v["audio"] != contract["audio"]:
                problems.append(f"{p.name}: audio {v['audio']}, contract {contract['audio']}")
            if contract.get("continuous_wrap") or "hold_from" in contract:
                import imageio_ffmpeg
                with contextlib.closing(imageio_ffmpeg.read_frames(str(p))) as reader:
                    width, height = next(reader)["size"]
                    held = None
                    for i, data in enumerate(reader):
                        rgb = np.frombuffer(data, np.uint8).reshape(height, width, 3).astype(np.int16)
                        if contract.get("continuous_wrap"):
                            jump = np.abs(rgb[:, -1] - rgb[:, 0]).mean()
                            if jump > np.abs(np.diff(rgb, axis=1)).mean(axis=(0, 2)).max() + 1:
                                problems.append(f"{p.name}: visible wrap on frame {i}")
                                break
                        if i == contract.get("hold_from"):
                            held = rgb
                        elif held is not None and np.abs(rgb - held).mean() > 1:
                            problems.append(f"{p.name}: held pose changed on frame {i}")
                            break
            deviation = float(np.stack(video_frames(p, 4)).std())
        if "size" in contract and list(size) != contract["size"]:
            problems.append(f"{p.name}: {size[0]}x{size[1]}, contract {contract['size'][0]}x{contract['size'][1]}")
        if "aspect" in contract and abs(size[0] / size[1] - contract["aspect"]) > 0.02 * contract["aspect"]:
            problems.append(f"{p.name}: aspect {size[0] / size[1]:.3f}, contract {contract['aspect']:.3f}")
        if "megapixels" in contract and abs(size[0] * size[1] / 1024**2 / contract["megapixels"] - 1) > 0.15:
            problems.append(f"{p.name}: {size[0] * size[1] / 1024**2:.2f} MP, contract {contract['megapixels']}")
        if deviation <= 2.0:
            problems.append(f"{p.name}: uniform output (std {deviation:.2f})")
    return problems


def difference(a: Path, b: Path) -> float | None:
    """Mean absolute pixel difference (0-255) of two outputs of the same contract; None when they
    cannot be compared (different sizes or frame counts)."""
    import numpy as np
    from PIL import Image

    if a.suffix != b.suffix:
        return None
    if a.suffix == ".png":
        with Image.open(a) as x, Image.open(b) as y:
            if x.size != y.size:
                return None
            return float(np.abs(np.asarray(x.convert("RGB"), np.float32) - np.asarray(y.convert("RGB"), np.float32)).mean())
    fa, fb = video_frames(a), video_frames(b)
    if len(fa) != len(fb) or fa[0].shape != fb[0].shape:
        return None
    return float(np.mean([np.abs(x.astype(np.float32) - y.astype(np.float32)).mean() for x, y in zip(fa, fb)]))


# ---- processes -----------------------------------------------------------------------------------

def http(path: str, body: dict | None = None, method: str | None = None, timeout: float = 30):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(API + path, data=data, method=method, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
    return raw if path.endswith("/file") else json.loads(raw)


def fixture_bytes(fixture: dict) -> bytes:
    path = (ROOT / fixture["path"]).resolve()
    roots = (ROOT / "artifacts/panorama/fixtures", ROOT / "assets/panorama/world-fixtures")
    if not any(path.is_relative_to(root.resolve()) for root in roots):
        raise ValueError("Expected pinned fixtures under a benchmark fixture directory")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != fixture["sha256"]:
        raise ValueError(f"Panorama fixture changed: {fixture['path']}")
    return data


def upload_fixture(fixture: dict):
    data = fixture_bytes(fixture)
    boundary = "studio-panorama-lab"
    suffix = Path(fixture["path"]).suffix.lower()
    geometry = fixture.get("kind") == "geometry"
    video = fixture.get("kind") == "video"
    fields = f'--{boundary}\r\nContent-Disposition: form-data; name="kind"\r\n\r\nvideo\r\n' if video else ""
    media_type = "video/mp4" if video else "application/octet-stream"
    body = (fields + f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="source{suffix}"\r\n'
            f'Content-Type: {media_type}\r\n\r\n').encode() + data + f"\r\n--{boundary}--\r\n".encode()
    path = "/uploads" if video else "/panoramas/world-assets" if geometry else "/panoramas/assets"
    req = urllib.request.Request(API + path, data=body,
                                 headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    with urllib.request.urlopen(req, timeout=60) as response:
        result = json.loads(response.read())
        return result["artifact"]["id"] if video else result["geometry" if geometry else "id"]


def submit_panorama(cfg: dict) -> dict:
    """Bind content-addressed inputs to this scratch backend's asset IDs."""
    spec = cfg["panorama"]
    assets = {name: upload_fixture(fixture) for name, fixture in spec["assets"].items() if "reconstruct" not in fixture}
    for name, fixture in spec["assets"].items():
        if "reconstruct" not in fixture:
            continue
        parent = http("/panoramas", {"title": "Benchmark depth input"})
        job = http("/jobs", {"pipeline": "panorama.reconstruct", "request": {
            "scene_id": parent["id"], "source": assets[fixture["reconstruct"]], "resolution_level": fixture["resolution_level"]}})
        deadline = time.monotonic() + 600
        while job["status"] not in TERMINAL:
            if time.monotonic() > deadline:
                http("/jobs/"+str(job["id"]), method="DELETE")
                raise RuntimeError("World input reconstruction timed out")
            time.sleep(1)
            job = http("/jobs/"+str(job["id"]))
        if job["status"] != "done":
            raise RuntimeError(f"World input reconstruction {job['status']}: {job.get('error')}")
        output, = http(f"/jobs/{job['id']}/artifacts")
        assets[name] = json.loads(output["request_json"])["geometry"]
    scene = json.loads(json.dumps(spec["scene"]))
    if scene.get("background"):
        scene["background"] = assets[scene["background"]]
    for sticker in scene.get("stickers", []):
        sticker["asset"] = assets[sticker["asset"]]
    for obj in scene.get("world", []):
        field = "geometry" if "geometry" in obj else "image"
        obj[field] = assets[obj[field]]
    saved = http("/panoramas", scene)
    base = f"/panoramas/{saved['id']}"
    payload = {**cfg["request"], "revision": saved["revision"]}
    if cfg["pipeline"] == "panorama.video":
        return http("/jobs", {"pipeline": cfg["pipeline"], "request": {
            **payload, "scene_id": saved["id"], "scene": saved["scene"]}})
    if cfg["pipeline"] == "panorama.reconstruct":
        return http("/jobs", {"pipeline": cfg["pipeline"], "request": {
            **cfg["request"], "scene_id": saved["id"], "source": assets[cfg["request"]["source"]]}})
    if cfg["pipeline"] == "panorama.render":
        from concurrent.futures import ThreadPoolExecutor
        sampler = Sampler(listener(PORT).pid)
        try:
            with ThreadPoolExecutor(1) as executor:
                start = time.monotonic()
                shot = executor.submit(http, f"{base}/capture?revision={saved['revision']}", {}, timeout=120)
                while not shot.done():
                    sampler.sample()
                    time.sleep(.1)
                capture = shot.result()
            seconds = time.monotonic() - start
        finally:
            readings = sampler.close()
        job = http(f"/jobs/{http('/artifacts/' + str(capture['image']))['job_id']}")
        job["render_measurement"] = {"host": readings, "seconds": round(seconds, 3), "capture": capture["id"]}
        return job
    if payload.get("reference"):
        payload["reference"] = assets[payload["reference"]]
    if payload.get("mode", "capture") in ("capture", "anyangle"):
        payload["capture"] = http(f"{base}/capture?revision={saved['revision']}", {}, timeout=120)["id"]
    return http(base + "/generate", payload, timeout=600)  # Cold SHA256 checks read the complete pinned weights.


def listener(port: int):
    import psutil

    for c in psutil.net_connections("tcp"):
        if c.laddr and c.laddr.port == port and c.status == psutil.CONN_LISTEN and c.pid:
            try:
                return psutil.Process(c.pid)
            except psutil.Error:
                return None
    return None


def ident(pid: int) -> dict | None:
    """A process as this run records it: its pid and creation time, so that a pid Windows hands to
    another program later is never taken for it."""
    import psutil

    try:
        return {"pid": pid, "created": psutil.Process(pid).create_time()}
    except psutil.Error:
        return None


def owned(proc: dict | None):
    """The live process `proc` (ident()) names; None when it has ended or its pid is another's now."""
    import psutil

    if not proc:
        return None
    try:
        p = psutil.Process(proc["pid"])
        return p if abs(p.create_time() - proc["created"]) < 0.01 else None
    except psutil.Error:
        return None


def kill_tree(pid: int) -> None:
    import psutil

    try:
        root = psutil.Process(pid)
    except psutil.Error:
        return
    procs = root.children(recursive=True) + [root]
    for p in procs:  # children first, as SeedVR2's cancel does
        try:
            p.kill()
        except psutil.Error:
            pass
    psutil.wait_procs(procs, timeout=30)


def set_aside(out: Path) -> str | None:
    """Moves an earlier check's files out of `out` (to `<name>.set-aside-<n>`, kept as its record);
    returns the new name, or None when there was nothing."""
    if not out.exists() or not any(out.iterdir()):
        if out.exists():
            out.rmdir()
        return None
    n = 1
    while (dst := out.with_name(f"{out.name}.set-aside-{n}")).exists():
        n += 1
    os.replace(out, dst)
    return dst.name


class Contained:
    """Children that end with the runner: a Windows job object that kills every process in it when
    its last handle closes, which happens when the runner exits or is killed. Each child starts
    suspended and joins the job before it runs, so nothing it starts (Chrome under the browser check)
    can leave first. The backend and Vite are not in it: a resumed run reattaches to them."""

    def __init__(self):
        self.job = None
        if os.name != "nt":  # ponytail: the lab measures a Windows host; elsewhere children are plain
            return
        import ctypes
        from ctypes import wintypes

        class Basic(ctypes.Structure):
            _fields_ = [("user_time", ctypes.c_int64), ("job_time", ctypes.c_int64), ("flags", wintypes.DWORD),
                        ("min_ws", ctypes.c_size_t), ("max_ws", ctypes.c_size_t), ("processes", wintypes.DWORD),
                        ("affinity", ctypes.c_size_t), ("priority", wintypes.DWORD), ("scheduling", wintypes.DWORD)]

        class Extended(ctypes.Structure):
            _fields_ = [("basic", Basic), ("io", ctypes.c_uint64 * 6), ("process_memory", ctypes.c_size_t),
                        ("job_memory", ctypes.c_size_t), ("peak_process", ctypes.c_size_t), ("peak_job", ctypes.c_size_t)]

        k, self.nt = ctypes.WinDLL("kernel32", use_last_error=True), ctypes.WinDLL("ntdll")
        k.CreateJobObjectW.restype = wintypes.HANDLE
        k.CreateJobObjectW.argtypes = (wintypes.LPVOID, wintypes.LPCWSTR)
        k.SetInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD)
        k.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
        self.nt.NtResumeProcess.argtypes = (wintypes.HANDLE,)
        info = Extended()
        info.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        job = k.CreateJobObjectW(None, None)
        if not job or not k.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
            raise OSError(ctypes.get_last_error(), "job object")
        self.job, self.k = job, k

    def popen(self, args: list[str], **kw) -> subprocess.Popen:
        if self.job is None:
            return subprocess.Popen(args, **kw)
        p = subprocess.Popen(args, creationflags=kw.pop("creationflags", 0) | 0x4, **kw)  # CREATE_SUSPENDED
        if not self.k.AssignProcessToJobObject(self.job, int(p._handle)):
            p.kill()
            raise OSError("could not contain " + args[0])
        self.nt.NtResumeProcess(int(p._handle))
        return p

    def run(self, args: list[str], timeout: float, **kw) -> subprocess.CompletedProcess:
        """subprocess.run inside the job; on timeout the child and everything it started are killed."""
        p = self.popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **kw)
        try:
            out, err = p.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            kill_tree(p.pid)
            out, err = p.communicate()
        return subprocess.CompletedProcess(args, p.returncode, out, err)


CHILDREN = Contained()


class Hole:
    """Task-owned stand-ins for a dependency: a port that accepts and never answers (a stalled
    service) and a port nothing listens on (a missing one)."""

    def __init__(self):
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(16)
        self.held: list[socket.socket] = []
        threading.Thread(target=self._accept, daemon=True).start()
        probe = socket.socket()
        probe.bind(("127.0.0.1", 0))
        self.closed = probe.getsockname()[1]
        probe.close()

    def _accept(self) -> None:
        while True:
            try:
                self.held.append(self.sock.accept()[0])
            except OSError:
                return

    def fill(self, value: str) -> str:
        return value.replace("{stalled}", f"http://127.0.0.1:{self.sock.getsockname()[1]}").replace(
            "{closed}", f"http://127.0.0.1:{self.closed}")


class Backend:
    """The studio backend this run started, on the scratch data dir, with one trial's settings."""

    def __init__(self, run: Path, state: dict, note=lambda row: None):
        self.run, self.state, self.note = run, state, note
        self.proc: dict | None = state.get("server")  # ident() of the process this run started
        self.env: dict | None = state.get("server_env")
        self.boots = state.get("boots", 0)
        # Checkpointed with the process: a resumed run keeps a backend that already ran jobs, and its
        # next job is warm, not the first of a fresh process.
        self.jobs_since_boot = state.get("jobs_since_boot", 0) if self.proc else 0

    @property
    def pid(self) -> int | None:
        return self.proc["pid"] if self.proc else None

    def alive(self) -> bool:
        """Ours and answering: the process listening on the port is the one this run started."""
        if (own := owned(self.proc)) is None or (p := listener(PORT)) is None or p.pid != own.pid:
            return False
        try:
            return http("/health", timeout=5)["ready"]
        except (urllib.error.URLError, OSError):
            return False

    def stop(self) -> None:
        """Ends the backend this run started; a recorded pid now held by another program is left."""
        if self.proc is not None:
            own = owned(self.proc)
            if own is not None:
                kill_tree(own.pid)
            self.note({"type": "process", "event": "stop", "role": "backend", **self.proc, "was_running": own is not None})
        self.proc = self.env = None

    def start(self, env: dict, hole: Hole) -> None:
        self.stop()
        if (p := listener(PORT)) is not None:
            raise RuntimeError(f"port {PORT} is held by pid {p.pid} ({p.name()}), not by this run")
        self.boots += 1
        full = {k: v for k, v in os.environ.items() if k not in CONTROLLED + PROCESS}
        full.update(STUDIO_DATA_DIR=str(DATA), STUDIO_ENV_FILE=str(LAB / "lab.env"), PYTHONUNBUFFERED="1")
        full.update({k: hole.fill(v) for k, v in env.items()})
        log = open(self.run / f"backend-{self.boots}.log", "w", encoding="utf-8")
        proc = subprocess.Popen([sys.executable, "-m", "studio.server", "--port", str(PORT)], cwd=ROOT, env=full,
                                stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
        self.proc, self.env, self.jobs_since_boot = ident(proc.pid), dict(env), 0
        if self.proc is not None:
            self.note({"type": "process", "event": "start", "role": "backend", **self.proc, "boot": self.boots,
                       "settings": sorted(env)})
        t0 = time.time()
        while not self.alive():
            if proc.poll() is not None or time.time() - t0 > 300:
                tail = (self.run / f"backend-{self.boots}.log").read_text(encoding="utf-8", errors="replace")[-1500:]
                self.stop()
                raise RuntimeError(f"backend did not start: {tail}")
            time.sleep(1)

    def serving(self) -> bool:
        """Ours and holding the port, answering in time or not: a backend busy with a job under
        memory pressure (H3) can take 40 s to reply, and that is no reason to kill it."""
        return (own := owned(self.proc)) is not None and (p := listener(PORT)) is not None and p.pid == own.pid

    def ensure(self, env: dict, hole: Hole) -> None:
        """A backend with `env`: the running one when it is ours with those settings (start() saw it
        ready), else a fresh one. One that holds the port but never answers fails the request sent
        to it as a transport error, and the attempt's retry starts a fresh one."""
        if self.env != env or not self.serving():
            self.start(env, hole)

    def running_settings(self) -> dict:
        return {r["name"]: r["running"] for r in http("/settings", timeout=120) if r["name"] in CONTROLLED}


def scratch_models() -> Path:
    """artifacts/lab/data/models: a junction per model kind of the repository's models/, without
    loras/ (the user's LoRAs stay out of the lab)."""
    models = DATA / "models"
    models.mkdir(parents=True, exist_ok=True)
    (LAB / "lab.env").touch()
    for kind in (ROOT / "models").iterdir():
        link = models / kind.name
        if kind.is_dir() and kind.name not in ("loras", ".downloads") and not link.exists():
            subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(kind)], check=True, capture_output=True)
    vendor = DATA / "vendor"
    vendor.mkdir(parents=True, exist_ok=True)
    for name in ("moge3", "seedvr2"):
        source, link = ROOT / "vendor" / name, vendor / name
        if source.is_dir() and not link.exists():
            subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(source)], check=True, capture_output=True)
    return models


def restore_after(todo: list[dict], i: int, baseline_env: dict) -> bool:
    """Whether the baseline is restored after todo[i]: when it ran other settings and the next trial
    is another case. Repeats of one case share a backend, so the second is measured warm."""
    t = todo[i]
    nxt = todo[i + 1] if i + 1 < len(todo) else None
    return t["config"]["env"] != baseline_env and (nxt is None or nxt["case"]["id"] != t["case"]["id"])


def git(*args: str) -> str:
    # Trailing newline only: `status --porcelain` lines start with a space that is part of the format.
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout.rstrip("\n")


# What decides a trial's result beside models and packages: the backend and the lab, and for the
# browser checks the app with its build config and locked dependencies.
CODE = ("backend", "tools", "frontend/src", "frontend/index.html", "frontend/vite.config.ts", "frontend/package.json",
        "frontend/package-lock.json")


def source() -> dict:
    """The revision a run measures: HEAD, the tree of each code path (equal trees are equal code,
    whatever the commit), and any uncommitted change under them."""
    dirty = [line[3:] for line in git("status", "--porcelain", "--", *CODE).splitlines()]
    return {"head": git("rev-parse", "HEAD"), "code": {p: git("rev-parse", f"HEAD:{p}") for p in CODE},
            "dirty": dirty}


def host_receipt() -> dict:
    """The machine a run measured on."""
    import platform

    import psutil

    out = {"os": platform.platform(), "cpu": platform.processor(), "ram_gib": round(psutil.virtual_memory().total / GIB, 1),
           "packages": packages()}
    try:
        import pynvml

        pynvml.nvmlInit()
        h = pynvml.nvmlDeviceGetHandleByIndex(0)
        name, driver = pynvml.nvmlDeviceGetName(h), pynvml.nvmlSystemGetDriverVersion()
        out["gpu"] = {"name": name.decode() if isinstance(name, bytes) else name,
                      "driver": driver.decode() if isinstance(driver, bytes) else driver,
                      "memory_gib": round(pynvml.nvmlDeviceGetMemoryInfo(h).total / GIB, 2),
                      "compute_capability": list(pynvml.nvmlDeviceGetCudaComputeCapability(h))}
    except Exception as e:  # recorded, not fatal: the run's own readings say what was measurable
        out["gpu"] = {"error": repr(e)[:200]}
    return out


def compute_capability() -> tuple[int, int] | None:
    try:
        import pynvml

        pynvml.nvmlInit()
        return tuple(pynvml.nvmlDeviceGetCudaComputeCapability(pynvml.nvmlDeviceGetHandleByIndex(0)))
    except Exception:
        return None


# ---- the run -------------------------------------------------------------------------------------

def recover_state(rows: list[dict]) -> dict:
    """What the journal says the run owns: the processes it started and has not stopped (each
    start and stop is journaled), so cleanup still finds them, and no attempt in flight."""
    live: dict[tuple, dict] = {}
    for r in rows:
        if r.get("type") == "process":
            key = (r["role"], r["pid"], r["created"])
            if r["event"] == "start":
                live[key] = r
            else:
                live.pop(key, None)
    backends = [r for (role, *_), r in live.items() if role == "backend"]
    return {"server": {"pid": backends[-1]["pid"], "created": backends[-1]["created"]} if backends else None,
            "server_env": None,  # unknown: the next trial starts its own backend after stopping this one
            "boots": max([r.get("boot") or 0 for r in rows if r.get("type") == "process"], default=0),
            "vite": [{"pid": r["pid"], "created": r["created"]} for (role, *_), r in live.items() if role == "vite"],
            "children": [r for (role, *_), r in live.items() if role in CHILD_ROLES]}


# Processes an attempt starts beside the backend: contained (they end with the runner), journaled,
# and settled by a resumed run before it starts anything, so no check runs twice.
CHILD_ROLES = ("browser-check", "sampler")


def reconcile(state: dict, rows: list[dict]) -> dict:
    """The checkpoint brought in line with the journal, which is appended before the checkpoint is
    saved: a runner killed between the two leaves a valid checkpoint that misses a process it
    started (or names one it stopped). The journal decides which backend and vite processes the
    run owns; a backend the checkpoint did not know runs with unknown settings, so the next trial
    stops it and starts its own."""
    if not any(r.get("type") == "process" for r in rows):
        return state  # a journal from before processes were journaled: the checkpoint stands
    live = recover_state(rows)
    out = dict(state)
    if live["server"] != state.get("server"):
        out.update(server=live["server"], server_env=None, jobs_since_boot=0)
    stopped = {(r["role"], r["pid"], r["created"]) for r in rows if r.get("type") == "process" and r["event"] == "stop"}
    vite = [v for v in state.get("vite") or [] if ("vite", v["pid"], v["created"]) not in stopped]
    out["vite"] = vite + [v for v in live["vite"] if v not in vite]
    out["boots"] = max(state.get("boots", 0), live["boots"])
    return out


class Run:
    def __init__(self, run_id: str, m: dict, only: set[str] | None, lock_path: Path = LOCK):
        self.id, self.m, self.only = run_id, m, only
        self.lock_path = lock_path
        self.dir = RUNS / run_id
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / "outputs").mkdir(exist_ok=True)
        self.results = self.dir / "results.jsonl"
        self._journal = threading.Lock()
        self.state_path = self.dir / "state.json"
        repair_journal(self.results)
        self.state = self.load_state()
        self.backend = Backend(self.dir, self.state, self.record)
        self.hole = Hole()
        self.vite: list[dict] = self.state.get("vite") or []  # ident() of the npm shell and its vite
        self.vite_error: str | None = None
        self.frozen: dict = {}

    def load_state(self) -> dict:
        """The checkpoint, reconciled with the journal. Written atomically, so a kill leaves the
        previous one; that one can still lag the journal, which reconcile() settles. One that
        cannot be read (written by an older lab) is set aside and rebuilt from the journal."""
        state = {}
        if self.state_path.is_file():
            try:
                state = json.loads(self.state_path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, UnicodeDecodeError):
                os.replace(self.state_path, self.state_path.with_name("state.json.unreadable"))
        return reconcile(state, read_journal(self.results))

    def save_state(self, **kw) -> None:
        self.state.update(kw, server=self.backend.proc, server_env=self.backend.env, boots=self.backend.boots,
                          jobs_since_boot=self.backend.jobs_since_boot, vite=self.vite)
        write_atomic(self.state_path, json.dumps(self.state, indent=1))

    def record(self, row: dict) -> None:
        with self._journal, self.results.open("a", encoding="utf-8") as f:  # the browser check writes from its thread
            f.write(json.dumps({"at": now(), **row}, ensure_ascii=False) + "\n")

    def settle_children(self) -> None:
        """Ends the attempt children an earlier runner journaled and did not stop (the job object
        normally ended them with it), and journals each stop, before this run starts anything."""
        for c in recover_state(self.rows())["children"]:
            if (o := owned(c)) is not None:
                kill_tree(o.pid)
            self.record({"type": "process", "event": "stop", "role": c["role"], "pid": c["pid"], "created": c["created"],
                         "trial": c.get("trial"), "was_running": o is not None, "by": "resume"})

    def start_child(self, role: str, child: dict | None, **extra) -> None:
        if child:
            self.record({"type": "process", "event": "start", "role": role, **child, **extra})

    def stop_child(self, role: str, child: dict | None, **extra) -> None:
        if child:
            self.record({"type": "process", "event": "stop", "role": role, **child, **extra})

    def rows(self) -> list[dict]:
        return read_journal(self.results)

    def baseline(self) -> None:
        """Back to the shipped settings, checked against what the backend says it runs with."""
        env = self.m["baseline_env"]
        self.backend.ensure(env, self.hole)
        got = self.backend.running_settings()
        want = {k: self.hole.fill(env[k]) if k in env else None for k in CONTROLLED}
        if got != want:
            raise RuntimeError(f"baseline not restored: running {got}, expected {want}")
        self.save_state()

    def ensure_vite(self) -> None:
        """The Vite dev server for the browser checks, started by this run. A port held by any
        process this run did not start is refused, never adopted: stop_all() would end it."""
        if (p := listener(VITE_PORT)) is not None:
            if any((o := owned(v)) is not None and o.pid == p.pid for v in self.vite):
                return
            raise RuntimeError(f"port {VITE_PORT} is held by pid {p.pid} ({p.name()}), not by this run")
        npm = shutil.which("npm.cmd") or shutil.which("npm")
        proc = subprocess.Popen([npm, "--prefix", "frontend", "run", "dev"], cwd=ROOT,  # strictPort: vite.config
                                env={**os.environ, "VITE_API_URL": API},
                                stdin=subprocess.DEVNULL, stdout=open(self.dir / "vite.log", "w"), stderr=subprocess.STDOUT)
        self.vite = [v for v in [ident(proc.pid)] if v]
        self.save_state()  # recorded before anything can orphan it
        for v in self.vite:
            self.record({"type": "process", "event": "start", "role": "vite", **v})
        for _ in range(60):
            if (p := listener(VITE_PORT)) is not None:
                ours = {c.pid for v in self.vite if (o := owned(v)) for c in o.children(recursive=True)}
                if p.pid not in ours:
                    raise RuntimeError(f"port {VITE_PORT} was taken by pid {p.pid} ({p.name()}) while vite started")
                if (v := ident(p.pid)) is not None:  # the node.exe that listens outlives its npm shell
                    self.vite.append(v)
                    self.record({"type": "process", "event": "start", "role": "vite", **v})
                self.save_state()
                return
            time.sleep(1)
        raise RuntimeError(f"vite did not start on {VITE_PORT}")

    def stop_all(self) -> None:
        """Ends what this run started, and nothing else: the backend and vite it recorded, each
        checked by pid and creation time."""
        self.backend.stop()
        for v in reversed(self.vite):
            if (o := owned(v)) is not None:
                kill_tree(o.pid)
            self.record({"type": "process", "event": "stop", "role": "vite", **v, "was_running": o is not None})
        self.vite = []
        self.save_state(current=None)

    def browser_reload(self, job: int, trial: str) -> dict:
        """One browser check, contained and journaled; it writes into a directory no other check has
        written to, so a check settled with a killed runner never mixes into this one's receipt."""
        out = self.dir / "browser" / trial
        aside = set_aside(out)
        out.mkdir(parents=True)
        p = CHILDREN.popen(["node", str(ROOT / "tools" / "lab_browser.mjs"), str(job), str(out)], cwd=ROOT,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
        child = ident(p.pid)
        self.start_child("browser-check", child, trial=trial, job=job)
        try:
            stdout, stderr = p.communicate(timeout=900)
        except subprocess.TimeoutExpired:
            kill_tree(p.pid)
            stdout, stderr = p.communicate()
        self.stop_child("browser-check", child, trial=trial, job=job, exit_code=p.returncode)
        try:
            result = json.loads(stdout.strip().splitlines()[-1])
        except (IndexError, json.JSONDecodeError):
            result = {"ok": False, "error": (stderr or stdout)[-500:]}
        return {**result, "set_aside": aside} if aside else result

    def completed_check(self, job: int, trial: str) -> dict | None:
        """The result of a browser check that completed for this job before the runner stopped: it
        writes browser.json only when it ends (ok or not), and a check killed with the runner never
        does. One verifier writes each directory (browser_reload), so the file is that check's."""
        try:
            result = json.loads((self.dir / "browser" / trial / "browser.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return {**result, "recovered": True} if isinstance(result, dict) and result.get("job") == job else None

    def observe(self, job_id: int, case: dict, trial: str, t0: float, reattached: bool = False) -> dict:
        w = self.m["workloads"][case["workload"]]
        dog = Watchdog(case.get("stall_s", w.get("stall_s", 120)), case.get("max_s", w.get("max_s", 1800)), t0)
        sampler = Sampler(self.backend.pid)
        self.start_child("sampler", sampler.child, trial=trial)
        browser, browser_thread, end, job = None, None, None, None
        if case.get("browser") == "reload" and reattached:
            browser = self.completed_check(job_id, trial)  # a check that ended before the runner did is not run again
        try:
            while True:
                try:
                    job = http(f"/jobs/{job_id}")
                except (urllib.error.URLError, OSError):
                    if owned(self.backend.proc) is None:
                        end = "crash"  # the process this run started is gone
                        break
                    # Alive but not answering in time (H3 leaves the host < 1 GiB of free RAM and
                    # starves the event loop): the watchdog judges it by its CPU time and disk reads.
                    s = sampler.sample()
                    if verdict := dog.see(time.time(), dog.progress, s.get("cpu_s"), s.get("io_read"), s.get("available_ram_gib")):
                        end = verdict
                        break
                    time.sleep(1)
                    continue
                s = sampler.sample()
                verdict = dog.see(time.time(), job["progress"], s.get("cpu_s"), s.get("io_read"), s.get("available_ram_gib"))
                if verdict == "memory-pressure":
                    end = verdict
                    break
                if job["status"] in TERMINAL:
                    break
                if case.get("browser") == "reload" and browser is None and job["status"] == "running" and job["progress"] > 0:
                    holder: dict = {}
                    browser_thread = threading.Thread(target=lambda: holder.update(self.browser_reload(job_id, trial)))
                    browser_thread.start()
                    browser = holder
                if verdict:
                    end = verdict
                    break
                time.sleep(1)
            if end == "memory-pressure":
                self.save_state(current={**(self.state.get("current") or {}), "ending": end})
                self.backend.stop()  # Release owned weights immediately; a step-bound cancel can take minutes.
            elif end in ("stall", "timeout"):
                # Saved before the DELETE: a runner stopped from here on leaves a `cancelled` job,
                # and the resume must record this verdict, not that one (attempt()).
                self.save_state(current={**(self.state.get("current") or {}), "ending": end, "stalled_at": dog.progress})
                self.cancel(job_id)
                job = self.safe_job(job_id) or job
        finally:
            host = sampler.close()
            self.stop_child("sampler", sampler.child, trial=trial)
        if browser_thread is not None:
            browser_thread.join(timeout=900)
        return {"job": job, "end": end, "host": host, "browser": browser,
                "stalled_at": None if end not in ("stall", "timeout") else dog.progress}

    def job_known(self, job_id: int) -> bool:
        """Whether the backend this run started may still hold the job: False only when it answers
        that it has none. A reply that does not come in time is no answer, and observe() and its
        watchdog judge the job from there."""
        try:
            http(f"/jobs/{job_id}")
        except urllib.error.HTTPError as e:
            return e.code != 404
        except (urllib.error.URLError, OSError):
            pass
        return True

    def safe_job(self, job_id: int) -> dict | None:
        try:
            return http(f"/jobs/{job_id}")
        except (urllib.error.URLError, OSError):
            return None

    def cancel(self, job_id: int) -> None:
        """DELETE the job; if it has not ended within 30 s, restart the backend."""
        try:
            http(f"/jobs/{job_id}", method="DELETE")
        except (urllib.error.URLError, OSError):
            pass
        for _ in range(30):
            if owned(self.backend.proc) is None:
                return
            j = self.safe_job(job_id)  # None: not answering, which is not ended
            if j is not None and j["status"] in TERMINAL:
                return
            time.sleep(1)
        self.backend.stop()

    def outputs(self, job_id: int) -> tuple[str | None, list[Path], list[int]]:
        arts = http(f"/jobs/{job_id}/artifacts")
        paths, ids, kind = [], [], None
        for a in arts:
            if a["kind"] not in ("image", "video"):
                continue
            kind = a["kind"]
            ext = ".png" if kind == "image" else ".mp4"
            p = self.dir / "outputs" / f"{a['id']}{ext}"
            if not p.is_file():
                p.write_bytes(http(f"/artifacts/{a['id']}/file"))
            paths.append(p)
            ids.append(a["id"])
        return kind, paths, ids

    def attempt(self, t: dict, n: int, reattach: int | None) -> dict:
        case, cfg = t["case"], t["config"]
        if reattach is None:
            self.backend.ensure(cfg["env"], self.hole)
        fresh = self.backend.jobs_since_boot == 0
        health0 = self.safe_health()
        disk0 = tree_bytes(DATA)
        t0 = time.time()
        if reattach is None:
            try:
                request = dict(cfg["request"])
                if "image_fixture" in cfg:
                    field, fixture = cfg["image_fixture"]
                    from image_benchmark import bind_image
                    request = json.loads(json.dumps(request))
                    bind_image(request, field, upload_fixture(fixture))
                    for field, reference in cfg.get("reference_fixtures", {}).items():
                        bind_image(request, field, upload_fixture(reference))
                job = submit_panorama(cfg) if "panorama" in cfg else http(
                    "/jobs", {"pipeline": cfg["pipeline"], "request": request}, timeout=600)
            except urllib.error.HTTPError as e:
                detail = e.read().decode(errors="replace")[:600]
                return {"reason": "incompatible-request", "error": f"HTTP {e.code}: {detail}"}
            except RuntimeError as e:
                return {"reason": "input-preparation", "error": str(e)}
            self.backend.jobs_since_boot += 1
            job_id = job["id"]
        else:
            job_id = reattach
        # A verdict the earlier runner saved before cancelling this job (observe) is the attempt's:
        # the job's `cancelled` is that runner's own doing, not the app's.
        was = (self.state.get("current") or {}) if reattach is not None else {}
        ending = {k: was[k] for k in ("ending", "stalled_at") if k in was}
        self.save_state(current={"trial": t["id"], "attempt": n, "job": job_id, **ending})
        if ending:
            self.cancel(job_id)  # the earlier runner may have stopped before its cancel landed
            job = self.safe_job(job_id) or {}
            return {"job": job_id, "status": job.get("status"), "reason": ending["ending"],
                    "stalled_at_progress": ending.get("stalled_at"), "reattached": True,
                    "note": "the runner stopped while cancelling this job; the verdict it saved before the cancel"}
        render_measurement = job.get("render_measurement") if reattach is None else None
        seen = self.observe(job_id, case, t["id"], t0, reattach is not None)
        job = seen["job"] or {}
        if case.get("browser") == "reload" and reattach is not None and not seen["browser"] and job.get("status") == "done":
            # The job finished while no runner watched it and no check completed: a reload can no
            # longer be observed on it. Only a finished job loses anything unwatched; a failed or
            # cancelled one is judged from its own error below, as when watched. It used an attempt.
            return {"job": job_id, "interrupted": True, "reason": "interrupted", "status": "done",
                    "note": "the job finished while the runner was stopped, before its browser check completed"}
        row = {"job": job_id, "seconds": round(time.time() - t0, 1), "status": job.get("status"),
               "error": (job.get("error") or "")[:800] or None, "timings": job.get("timings"), "host": seen["host"],
               "warmth": warmth(health0, self.safe_health(), fresh), "browser": seen["browser"],
               "disk_delta_gib": round((tree_bytes(DATA) - disk0) / GIB, 4), "reattached": reattach is not None}
        if render_measurement:
            row["render_measurement"] = render_measurement
            row["host"] = render_measurement["host"]
        if seen["end"] is not None:
            row["reason"] = seen["end"]
            row["stalled_at_progress"] = seen["stalled_at"]
            return row
        if job.get("status") != "done":
            row["reason"] = "cancelled" if job.get("status") == "cancelled" else classify(job.get("error"))
            return row
        kind, paths, ids = self.outputs(job_id)
        row["artifacts"], row["files"] = ids, [str(p.relative_to(self.dir)) for p in paths]
        contract = cfg["contract"]
        reference_field = (contract.get("foreground_alpha_from") or contract.get("scaled_alpha_from") or contract.get("painted_source")
                           or ("source" if "min_green_fill" in contract else None))
        inputs = {}
        for name, field in (("reference", reference_field), ("mask", contract.get("paint_mask"))):
            if field:
                source_id = int(json.loads(job["request_json"])[field])
                path = self.dir / "outputs" / f"{name}-{source_id}.png"
                path.write_bytes(http(f"/artifacts/{source_id}/file"))
                inputs[name] = path
                row[name] = str(path.relative_to(self.dir))
        if problems := inspect(kind, paths, contract, inputs.get("reference"), inputs.get("mask")):
            row["reason"], row["contract"] = "contract", problems
        else:
            row["reason"] = None
        b = seen["browser"]
        if case.get("browser") == "reload" and not (b and b.get("ok")):
            row["reason"] = "browser"
        explicit = self.m["workloads"][case["workload"]].get("explicit_offload", False)
        row["spill"] = spill((row["timings"] or {}).get("memory"), row["host"], explicit)
        if reattach is not None and row["spill"] == "none":
            row["spill"] = "unknown"  # the host was sampled from the reattach on: a spill before it went unseen
        if row["reason"] is None and row["spill"] == "suspected":
            row["reason"] = "spill"  # it finished by borrowing system RAM: it does not fit the 10 GB card
        return row

    def safe_health(self) -> dict | None:
        try:
            return http("/health", timeout=10)
        except (urllib.error.URLError, OSError):
            return None

    def trial(self, t: dict) -> None:
        case = t["case"]
        attempts = case.get("attempts", 2)
        # Every job the trial submitted is one of its attempts, an interrupted one included: no
        # number of restarts takes a trial past its budget.
        rows = [r for r in self.rows() if r.get("type") == "attempt" and r["trial"] == t["id"]]
        cur = self.state.get("current") or {}
        if cur.get("trial") == t["id"] and cur.get("job") in {r.get("job") for r in rows}:
            cur = {}  # the run stopped after recording this job's attempt: it is not observed twice
        reattach = cur.get("job") if cur.get("trial") == t["id"] and owned(self.backend.proc) is not None else None
        if reattach is not None and not self.job_known(reattach):
            reattach = None
        if not rows and not reattach and (blocks := precheck(requirements(self.m, case), DATA / "models",
                                                             compute_capability())):
            self.finish(t, final_status(blocks[0][0]), blocks[0][0], " | ".join(f"{r}: {d}" for r, d in blocks), [])
            return
        if case.get("browser") and self.vite_error and not rows:
            self.finish(t, "unexecuted", "blocked-dependency", f"browser check: {self.vite_error}", [])
            return
        if cur.get("trial") == t["id"] and reattach is None and cur.get("job") is not None:
            row = {"type": "attempt", "trial": t["id"], "attempt": cur["attempt"], "interrupted": True, "reason": "interrupted",
                   "job": cur["job"], "note": "the run stopped during this attempt and its job could not be reattached"}
            self.record(row)
            rows.append(row)
        # A recorded attempt that settled the trial (a pass, or a failure no retry helps) is final
        # even when the run stopped before writing the trial's row: resuming never runs it again.
        while len(rows) < attempts and not (rows and settled(rows[-1])):
            n = len(rows) + 1
            try:
                row = self.attempt(t, n, reattach)
            except RuntimeError as e:  # the backend could not start with these settings
                row = {"reason": "crash", "error": str(e)[:800]}
            except OSError as e:  # a reset connection, a download cut short, an unreadable output file
                row = {"reason": "transport", "error": repr(e)[:800]}
            except ValueError as e:  # a response or output that does not decode
                row = {"reason": "error", "error": repr(e)[:800]}
            reattach = None
            row = {"type": "attempt", "trial": t["id"], "attempt": n, **row}
            self.record(row)
            self.save_state(current=None)
            rows.append(row)
            if not settled(row) and row["reason"] in ("oom", "stall", "timeout", "crash", "transport"):
                self.backend.stop()  # a fresh process and allocator before the retry
        # The verdict is the last attempt the lab saw end; with none seen, the trial was interrupted.
        last = next((r for r in reversed(rows) if r.get("reason") != "interrupted"), rows[-1])
        status = final_status(last["reason"])
        if last["reason"] == "incompatible-request":
            status = "incompatible"
        self.finish(t, status, last["reason"], last.get("error") or "; ".join(last.get("contract", [])) or last.get("note"), rows)

    def finish(self, t: dict, status: str, reason: str | None, detail: str | None, rows: list[dict]) -> None:
        case = t["case"]
        self.record({"type": "trial", "trial": t["id"], "case": case["id"], "role": case["role"],
                     "workload": case["workload"], "candidate": case.get("candidate"), "repeat": t["repeat"],
                     "hash": t["hash"], "status": status, "reason": reason, "detail": detail,
                     "expect": case.get("expect"), "attempts": len(rows),
                     "attempt_reasons": [r.get("reason") for r in rows]})
        print(f"{t['id']}: {status}" + (f" ({reason}; {(detail or '')[:160]})" if reason else ""), flush=True)

    def pin_inputs(self, lock: dict) -> None:
        """The run's own copy of what it runs: the manifest, the lock and the source revision, written
        when it starts. A resume with another programme or other code is refused, so a run's trials
        and its report always belong to one frozen programme. Uncommitted code is refused at the
        start and at every resume alike: the code trees name what runs only when nothing is
        changed on top of them."""
        inputs, src = self.dir / "inputs", source()
        if src["dirty"]:
            raise SystemExit(f"uncommitted code changes {src['dirty'][:5]}: commit them, so the run is bound to a revision")
        if (inputs / "manifest.lock.json").is_file():
            was = json.loads((inputs / "manifest.lock.json").read_text(encoding="utf-8"))
            if was["manifest_sha256"] != lock["manifest_sha256"] or was["trials"] != lock["trials"]:
                raise SystemExit(f"run {self.id} was started from another frozen programme; start a new run id")
            if (old := json.loads((inputs / "receipt.json").read_text(encoding="utf-8"))["source"])["code"] != src["code"]:
                raise SystemExit(f"run {self.id} was started at {old['head']}; the code changed since: start a new run id")
            return
        inputs.mkdir(parents=True, exist_ok=True)
        write_atomic(inputs / "manifest.json", json.dumps(self.m, indent=1, ensure_ascii=False) + "\n")
        write_atomic(inputs / "receipt.json", json.dumps({"started": now(), "source": src, "host": host_receipt()}, indent=1))
        write_atomic(inputs / "manifest.lock.json", json.dumps(lock, indent=1) + "\n")  # last: it marks the inputs pinned

    def go(self) -> None:
        lock = check_frozen(self.m, self.lock_path)
        self.pin_inputs(lock)
        if changed := check_identity(self.m, lock, ROOT / "models"):
            raise SystemExit("the models or packages differ from the frozen identity; freeze again and start a "
                             "new run:\n  " + "\n  ".join(changed))
        scratch_models()
        self.settle_children()
        finished = {r["trial"] for r in self.rows() if r.get("type") == "trial"}
        todo = [t for t in trials(self.m, lock["identity"])
                if t["id"] not in finished and (not self.only or t["case"]["id"] in self.only)]
        if any(t["case"].get("browser") for t in todo):
            try:
                self.ensure_vite()
            except RuntimeError as e:  # the browser trials are blocked; the others still run
                self.vite_error = str(e)
        self.save_state(manifest_sha256=lock["manifest_sha256"], started=self.state.get("started", now()))
        try:
            if any(r.get("reason") == "memory-pressure" for r in self.rows()):
                return
            for i, t in enumerate(todo):
                self.trial(t)  # independent: a blocked or failed trial never stops the next
                if any(r.get("reason") == "memory-pressure" for r in self.rows()):
                    return  # Host exhaustion stops this programme, including on a later resume.
                if restore_after(todo, i, self.m["baseline_env"]):
                    self.baseline()
            self.baseline()
            self.sheet()
        finally:
            self.stop_all()

    def sheet(self) -> None:
        ids = [a for r in self.rows() if r.get("type") == "attempt" and r.get("reason") is None for a in r.get("artifacts", [])]
        if ids:
            r = CHILDREN.run([sys.executable, str(ROOT / "tools" / "contact_sheet.py"), ",".join(map(str, ids)),
                              "--out", str(self.dir / "sheet.png"), "--api", API], timeout=600, cwd=ROOT,
                             text=True, encoding="utf-8", errors="replace")
            print(r.stdout, end="")


# ---- report --------------------------------------------------------------------------------------

def summarise(rows: list[dict], m: dict, diff=None, ident: dict | None = None) -> dict:
    """Statuses with their denominator, per-trial metrics (null where unmeasured) and comparisons
    against the baseline and the fidelity reference of the same workload (null without one).
    `diff(files_a, files_b)` gives the mean absolute pixel difference, None when not comparable;
    `ident` is the frozen identity the run's trial ids were made with."""
    final = {r["trial"]: r for r in rows if r.get("type") == "trial"}
    attempts = [r for r in rows if r.get("type") == "attempt" and not r.get("interrupted")]
    planned = [t["id"] for t in trials(m, ident)]
    counts = {s: sum(1 for t in planned if final.get(t, {}).get("status") == s) for s in FINAL}
    counts["not yet run"] = sum(1 for t in planned if t not in final)
    # A spilled attempt finished its job, so its numbers are real (and are the finding); its trial
    # still failed.
    passing = {r["trial"]: r for r in attempts if r.get("reason") in (None, "spill")}

    def metrics(trial: str) -> dict:
        a = passing.get(trial)
        if a is None:
            return {}
        t, host = a.get("timings") or {}, a.get("host") or {}
        if a.get("reattached"):
            host = {}  # sampled from the reattach on: its peaks, minimum and disk growth miss the job's start
        mem = t.get("memory") or {}
        return {"total_s": (a.get("render_measurement") or {}).get("seconds", t.get("total")), "phases_s": t.get("phases"), "steps": t.get("steps"),
                "peak_allocated_gib": t.get("peak_vram_gib"), "peak_reserved_gib": mem.get("peak_reserved_gib"),
                "resident_after_gib": mem.get("resident_allocated_gib"), "device_peak_used_gib": host.get("device_peak_used_gib"),
                "backend_rss_peak_gib": host.get("backend_rss_peak_gib"), "ram_available_min_gib": host.get("system_ram_available_min_gib"),
                # A reattached attempt's counters start mid-job: its warmth is not known.
                "disk_delta_gib": None if a.get("reattached") else a.get("disk_delta_gib"), "spill": a.get("spill"),
                "warmth": "unknown (reattached)" if a.get("reattached") else a.get("warmth"),
                "process_dedicated_peak_gib": host.get("process_dedicated_peak_gib"),
                "process_shared_peak_gib": host.get("process_shared_peak_gib"),
                "job": a.get("job"), "artifacts": a.get("artifacts"), "files": a.get("files"),
                **({"reference": a["reference"]} if a.get("reference") else {}),
                **({"mask": a["mask"]} if a.get("mask") else {}),
                **({"browser": a["browser"]} if a.get("browser") else {})}

    table = []
    for tid in planned:
        f = final.get(tid)
        table.append({"trial": tid, **({k: f[k] for k in ("case", "role", "workload", "candidate", "status", "reason",
                                                           "detail", "expect", "attempts", "attempt_reasons")} if f else {"status": "not yet run"}),
                      **({"expected_fault_seen": f["expect"] in f["attempt_reasons"]} if f and f.get("expect") else {}),
                      "metrics": metrics(tid) or None})

    def references(workload: str, role: str, warmth: str | None) -> tuple[dict | None, dict | None]:
        """(output reference, timing reference). Any passed repeat shows what the output should
        be; times and memory compare only with a repeat measured under the same known warmth
        (cold with cold, warm with warm), and without one they stay unknown."""
        cands = [x for x in table if x.get("workload") == workload and x.get("role") == role and x["metrics"]
                 and x["status"] == "passed"]  # a spilled repeat has numbers, but is no reference
        known = warmth is not None and not warmth.startswith("unknown")
        same = [x for x in cands if known and x["metrics"].get("warmth") == warmth]
        return (cands or [None])[-1], (same or [None])[-1]

    comparisons = []
    for x in table:
        if x.get("role") != "candidate":
            continue
        row = {"trial": x["trial"], "candidate": x.get("candidate"), "status": x["status"]}
        for role in ("baseline", "fidelity"):
            ref, timed = references(x["workload"], role, (x["metrics"] or {}).get("warmth"))
            if ref is None or not x["metrics"]:
                row[f"vs_{role}"] = None
                continue
            m, t = x["metrics"], (timed or {}).get("metrics")
            row[f"vs_{role}"] = {
                "reference": ref["trial"],
                "timing_reference": timed["trial"] if timed else None,
                "warmth": m.get("warmth"),
                "time_ratio": ratio(m["total_s"], t["total_s"]) if t else None,
                # Per phase too: a cold load (disk and file-cache bound) can swamp the total.
                "phase_ratios": {k: ratio(v, (t["phases_s"] or {}).get(k)) for k, v in (m["phases_s"] or {}).items()}
                                if t else None,
                "peak_reserved_delta_gib": delta(m["peak_reserved_gib"], t["peak_reserved_gib"]) if t else None,
                "mean_abs_pixel": diff(m["files"], ref["metrics"]["files"]) if diff else None}
        comparisons.append(row)
    blockers: dict[str, list] = {}
    for x in table:
        if x["status"] in ("unexecuted", "incompatible") or (x["status"] in ("failed", "timed-out") and not x.get("expected_fault_seen")):
            blockers.setdefault(x.get("reason") or "unknown", []).append({"case": x.get("case"), "detail": x.get("detail")})
    processes = [{k: r.get(k) for k in ("at", "event", "role", "pid", "created", "was_running", "boot", "trial", "by", "exit_code")}
                 for r in rows if r.get("type") == "process"]
    return {"denominator": len(planned), "counts": counts, "trials": table, "comparisons": comparisons,
            "blockers": blockers, "processes": processes}


def browser_evidence(src: Path, dst: Path) -> list[str]:
    """The browser checks' screenshots, as committable JPEGs 960 px wide, and their step logs."""
    from PIL import Image

    out = []
    for d in sorted(p for p in src.iterdir() if p.is_dir()) if src.is_dir() else []:
        (dst / d.name).mkdir(parents=True, exist_ok=True)
        for f in sorted(d.iterdir()):
            if f.suffix == ".png":
                im = Image.open(f).convert("RGB")
                im.thumbnail((960, 960))
                im.save(target := dst / d.name / (f.stem + ".jpg"), quality=80)
            elif f.suffix == ".json":
                shutil.copyfile(f, target := dst / d.name / f.name)
            else:
                continue
            out.append(target.relative_to(dst.parent).as_posix())
    return out


def ratio(a, b):
    return None if a is None or not b else round(a / b, 3)


def delta(a, b):
    return None if a is None or b is None else round(a - b, 2)


def report(run_id: str, results_dir: Path | None = None) -> dict:
    """The run's report, from the inputs the run pinned when it started (not today's manifest)."""
    run = RUNS / run_id
    inputs = run / "inputs"
    if not (inputs / "manifest.lock.json").is_file():
        raise SystemExit(f"run {run_id} has no pinned inputs (it predates them); its committed report stands as written")
    m = load_manifest(inputs / "manifest.json")
    lock = json.loads((inputs / "manifest.lock.json").read_text(encoding="utf-8"))
    receipt = json.loads((inputs / "receipt.json").read_text(encoding="utf-8"))
    rows = read_journal(run / "results.jsonl")
    def diff(a: list[str] | None, b: list[str] | None) -> float | None:
        if not a or not b or len(a) != len(b):
            return None
        d = [difference(run / x, run / y) for x, y in zip(a, b)]
        return None if None in d else round(sum(d) / len(d), 2)

    out = summarise(rows, m, diff, lock.get("identity"))
    out.update(run=run_id, manifest_sha256=lock["manifest_sha256"], started=receipt["started"],
               source=receipt["source"], host=receipt["host"], lock=lock,
               reported_by=source())  # the code that summarised it, which can be newer than the run's
    results_dir = results_dir or DOCS / "results"
    results_dir.mkdir(parents=True, exist_ok=True)
    out["browser_evidence"] = browser_evidence(run / "browser", results_dir / f"{run_id}-browser")
    (results_dir / f"{run_id}.json").write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    c = out["counts"]
    print(f"{run_id}: {out['denominator']} trials — " + ", ".join(f"{k} {v}" for k, v in c.items()))
    return out


# ---- sources -------------------------------------------------------------------------------------

def raw_url(url: str) -> str:
    m = re.match(r"https://github\.com/([^/]+/[^/]+)/blob/([0-9a-f]{40})/(.+)", url)
    return f"https://raw.githubusercontent.com/{m[1]}/{m[2]}/{m[3]}" if m else url


def sources() -> dict:
    reg = json.loads((DOCS / "research.json").read_text(encoding="utf-8"))
    rows = []
    for c in reg["candidates"]:
        for s in c["sources"]:
            row = {"candidate": c["id"], "url": s["url"], "kind": s["kind"]}
            try:
                req = urllib.request.Request(raw_url(s["url"]), headers={"User-Agent": "studio-lab"})
                with urllib.request.urlopen(req, timeout=60) as r:
                    body = r.read()
                    row["status"] = r.status
                if "contains" in s:
                    row["contains"] = s["contains"].encode() in body
            except urllib.error.HTTPError as e:
                row["status"] = e.code
            except (urllib.error.URLError, OSError) as e:
                row["status"], row["error"] = None, str(e)[:200]
            rows.append(row)
            time.sleep(0.5)
    out = {"checked_on": now()[:10], "sources": rows,
           "failing": [r for r in rows if r["status"] != 200 or r.get("contains") is False]}
    (DOCS / "sources.json").write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    print(f"{len(rows)} sources, {len(out['failing'])} failing")
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", type=Path, default=MANIFEST)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("freeze")
    inspect_cmd = sub.add_parser("inspect", help="Check saved outputs against a manifest case")
    inspect_cmd.add_argument("--case", required=True)
    inspect_cmd.add_argument("--source", type=Path)
    inspect_cmd.add_argument("--mask", type=Path)
    inspect_cmd.add_argument("outputs", nargs="+", type=Path)
    r = sub.add_parser("run")
    r.add_argument("--run", default=datetime.now().strftime("%Y%m%d-%H%M%S"))
    r.add_argument("--only", help="comma-separated case ids")
    r.add_argument("--scenes", type=Path, help="Three subject-specific image generation recipes")
    p = sub.add_parser("report")
    p.add_argument("--run", required=True)
    sub.add_parser("sources")
    args = ap.parse_args()
    lock_path = args.manifest.with_suffix(".lock.json")
    if args.cmd == "freeze":
        lock = freeze(load_manifest(args.manifest), lock=lock_path)
        print(f"frozen: {len(lock['trials'])} trials, manifest {lock['manifest_sha256'][:12]}")
    elif args.cmd == "inspect":
        manifest = load_manifest(args.manifest)
        case = next((c for c in manifest["cases"] if c["id"] == args.case), None)
        if case is None:
            ap.error(f"Unknown case {args.case!r}")
        contract = config(manifest, case)["contract"]
        if problems := inspect(contract["kind"], args.outputs, contract, args.source, args.mask):
            raise SystemExit("\n".join(problems))
        print(f"{args.case}: {len(args.outputs)} outputs passed")
    elif args.cmd == "run":
        print(f"run {args.run}", flush=True)
        from image_benchmark import expand_lab, prepare, lab_inputs, run_folder, SCENES
        m = load_manifest(args.manifest)
        only = set(args.only.split(",")) if args.only else None
        run_folder(args.run)
        if lab_inputs(m):
            template = check_frozen(m, lock_path)
            if differences := check_identity(m, template, ROOT / "models"):
                raise SystemExit("Frozen inputs changed: " + ", ".join(differences))
            panorama_video = any(asset.get("generated") == "video" for w in m["workloads"].values()
                                 for asset in w.get("panorama", {}).get("assets", {}).values())
            video_stage = any(m["workloads"][c["workload"]].get("video_input") for c in m["cases"]
                              if not only or c["id"] in only)
            walking = DOCS / "video-character-scenes.json"
            recipes = args.scenes or (walking if panorama_video or video_stage else SCENES)
            # A still-only scene set can run every image case; expand_lab records its missing clip per stage.
            video = panorama_video or (video_stage and json.loads(recipes.read_bytes()) == json.loads(walking.read_bytes()))
            folder, rows = prepare(args.run, recipes, video=video)
            m = expand_lab(m, folder, rows)
            lock_path = folder / f"lab-{template['manifest_sha256'][:12]}.lock.json"
            if not lock_path.exists():
                freeze(m, lock=lock_path)
            if only:
                only = {c["id"] for c in m["cases"] if c["template_case"] in only}
                if not only:
                    raise SystemExit("No matching image benchmark cases")
        Run(args.run, m, only, lock_path).go()
        report(args.run, RUNS / args.run / "results")
    elif args.cmd == "report":
        report(args.run, RUNS / args.run / "results")
    else:
        sources()


if __name__ == "__main__":
    main()
