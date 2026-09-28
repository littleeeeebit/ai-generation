"""Local Mica (phase 12): sky7350/Mica-v0.1-4B at Q5_K_M, asked the layout question word for word
as Jev is (studio.comic.choice), in a hidden helper process of its own.

Mica serves TypeSafe's /v1/systemone wire format, so the helper (studio.comic.mica_server, Mica's
own server behind a per-launch token) is asked through the same TypeSafe client as Jev, pointed at
http://127.0.0.1:<STUDIO_MICA_PORT>. The helper is this environment's Python loading llama.cpp
b11010's CUDA 12.4 DLLs from <data_dir>/vendor: torch here ships CUDA 13 DLLs under other names,
so nothing collides, and nothing in the environment is replaced.

Pins: the code at CODE_COMMIT, the weight files at WEIGHT_REVISION and the runtime archives, each
with its sha256; tools/fetch_mica.py fetches and checks them and writes a manifest beside them.
`runtime_hash` covers every pin, so a comparison names exactly what ran.

GPU: the helper runs alone. The caller moves Anima to system RAM and has Ollama unload
(ctx.engine.offload, before_gpu) first; Helper refuses to start when the estimate (weights,
KV and recurrent state at CONTEXT, compute buffers, the helper's CUDA context) and HEADROOM_MIB
do not fit what the card has free, and on close kills the helper's process tree and waits until
the card's used memory is back near where it was before (`released`).
"""

import contextlib
import hashlib
import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Self

import httpx2
from typesafe_sdk import RetryPolicy, TypeSafeClient

from studio.comic import choice
from studio.pipelines.base import Cancelled
from studio.pipelines.upscale_seedvr2 import kill_tree
from studio.settings import Settings

CODE_REPO = "akivet/Mica-v0.1-4B"
CODE_COMMIT = "24e8cea06113e6d553e538c0c0c76dfdb8b78e5e"  # 2026-09-26, "Tetris demo: animated previews"
CODE_FILES = {  # what the helper runs, and the licence; nothing else of the repository is kept
    "mica/__init__.py": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "mica/calibration.py": "0c1a753df2c519c78760f83491cef26e617a7dae8d2bb4506e88752a2bb1d9c5",
    "mica/codebook.py": "9b87e060dbe5183eed31ab0c2eef97520df60f91a6d8596cc9822d470294560f",
    "mica/codebook_255.json": "9fa505527fb37fffa4b43ad4ef6d73a92f8f80455c98384734cb540cd16907f4",
    "mica/direct_backend.py": "91cdc4373632478061c8261abeb1b572c0c5a79903985ecdcc135f5ee61abae1",
    "mica/native.py": "92b1303bddaab3f56fc4956d2ca3f65c2576f0e871f636ee19df9421aed5d2c8",
    "mica/typesafe_server.py": "a8a32ce443d64ffebd6bb28fb6ebde35c335d1a5e80432ffe213b0ff7c0f30e9",
    "calibration.json": "7880dc3344665abc2e41639b6a7d5cf442460857283934edc9a1ce64af6a0a9a",  # the server's, temperature 1.124
    "LICENSE": "cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30",  # Apache-2.0
    "NOTICE": "ce0b725c0171063827818bb5c914f7884e20eb2f105c7cd06bcc1e567edca30f",
}
WEIGHT_REPO = "sky7350/Mica-v0.1-4B"
WEIGHT_REVISION = "ca36594cc2067c7252704f9f304cc10ef11c7c5c"
QUANT = "Q5_K_M"
GGUF = f"mica-v0.1-4b-{QUANT}.gguf"
WEIGHT_FILES = {  # the GGUF and what Mica's prompt is rendered with (transformers' AutoTokenizer)
    GGUF: "7fbd1be2293ba158157bbbdcdc4ea57569bd9ed53901ed1766f81264d9da8292",  # 3,512,029,568 bytes
    "tokenizer.json": "87a7830d63fcf43bf241c3c5242e96e62dd3fdc29224ca26fed8ea333db72de4",
    "tokenizer_config.json": "83febe739ecefd99f984f546dfdc10149cedf293b9ee0291b99894341188b613",
    "chat_template.jinja": "a4aee8afcf2e0711942cf848899be66016f8d14a889ff9ede07bca099c28f715",
    "config.json": "a9e9564540d0ab364e5aa08eb2a63d3f9ca3ba3216734c4c14f0ea629328378b",
}
RUNTIME_TAG = "b11010"  # the llama.cpp build Mica's ctypes structs are written against
RUNTIME_ZIPS = {  # GitHub release assets, sha256 as the release lists them; MIT, and NVIDIA's CUDA runtime
    f"llama-{RUNTIME_TAG}-bin-win-cuda-12.4-x64.zip": "f66167619958a9c94a3ff43f0f847a83399716f40d70c2c7c9ed097d0a11c280",
    "cudart-llama-bin-win-cuda-12.4-x64.zip": "8c79a9b226de4b3cacfd1f83d24f962d0773be79f1e7b75c6af4ded7e32ae1d6",
}
MANIFEST = "manifest.json"  # written by tools/fetch_mica.py once a part is fetched and checked

CONTEXT = 4096  # tokens: the question, Mica's template and its one-token answer
LOAD_TIMEOUT = 180.0  # seconds from launch to a healthy helper
ASK_TIMEOUT = 30.0  # seconds per question
HEADROOM_MIB = 1024  # free on the card beyond the estimate, or the helper is not started
RELEASE_SLACK_MIB = 256  # used memory this close to the pre-launch level counts as released
RELEASE_TIMEOUT = 15.0
SAMPLE_SECONDS = 0.5
MiB = 1 << 20
# The estimate's parts beyond the file (config.json at WEIGHT_REVISION): 8 of 32 layers are full
# attention with 4 KV heads of 256 (f16 K and V), 24 are Gated DeltaNet with a 32 x 128 x 128 f32
# state and a 3-step conv over 2*16*128 + 32*128 channels. COMPUTE_MIB and CUDA_CONTEXT_MIB are
# rounded-up allowances for the ubatch-512 compute buffers and the helper's own CUDA context.
COMPUTE_MIB = 1024
CUDA_CONTEXT_MIB = 512
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def weights_dir(settings: Settings) -> Path:
    return settings.models_dir / "llm" / "mica-v0.1-4b"


def code_dir(settings: Settings) -> Path:
    return settings.data_dir / "vendor" / "mica-v0.1-4b"


def runtime_dir(settings: Settings) -> Path:
    return settings.data_dir / "vendor" / f"llama-{RUNTIME_TAG}-cuda12.4"


def digest(v) -> str:
    return hashlib.sha256(json.dumps(v, sort_keys=True).encode()).hexdigest()


def runtime_hash() -> str:
    """Every pin at once: code, weights, quantisation, runtime and the helper's settings."""
    return digest({"code": [CODE_COMMIT, CODE_FILES], "weights": [WEIGHT_REVISION, WEIGHT_FILES], "runtime": RUNTIME_ZIPS,
                   "context": CONTEXT})  # fmt: skip


def missing(settings: Settings) -> str | None:
    """Why the helper cannot start from what is on disk, or None: each part's manifest must name
    this module's pins (tools/fetch_mica.py writes it after checking every hash)."""
    parts = {"code": (code_dir(settings), CODE_FILES), "weights": (weights_dir(settings), WEIGHT_FILES),
             "runtime": (runtime_dir(settings), RUNTIME_ZIPS)}  # fmt: skip
    for name, (d, pins) in parts.items():
        try:
            held = json.loads((d / MANIFEST).read_text(encoding="utf-8")).get("pins")
        except (OSError, ValueError):
            held = None
        if held != pins:
            return f"Mica's {name} is not fetched at the pinned version: run python tools/fetch_mica.py"
    return None


def estimate_mib(gguf_bytes: int, context: int = CONTEXT) -> int:
    """VRAM the helper takes, from the file and the context (see the constants above)."""
    kv = 8 * 2 * 4 * 256 * context * 2
    recurrent = 24 * (32 * 128 * 128 + (2 * 16 * 128 + 32 * 128) * 3) * 4
    return round((gguf_bytes + kv + recurrent) / MiB) + COMPUTE_MIB + CUDA_CONTEXT_MIB


def gpu_memory() -> tuple[int, int] | None:
    """(used, total) MiB of card 0 as the driver reports it, every process included; None
    without nvidia-smi."""
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used,memory.total", "--format=csv,noheader,nounits", "-i", "0"],
                             capture_output=True, text=True, timeout=10, creationflags=NO_WINDOW, check=True).stdout  # fmt: skip
        used, total = (int(v) for v in out.strip().split(","))
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    return used, total


def port_free(port: int) -> bool:
    with socket.socket() as s:
        try:
            s.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def command(settings: Settings) -> list[str]:
    w = weights_dir(settings)
    return [sys.executable, "-m", "studio.comic.mica_server", "--code", str(code_dir(settings)),
            "--gguf", str(w / GGUF), "--hf", str(w), "--runtime", str(runtime_dir(settings)),
            "--n-ctx", str(CONTEXT), "--name", choice.MICA_MODEL]  # fmt: skip


class Helper:
    """One helper process for one job's questions: started in __enter__ (budget, port, launch,
    health), asked through client(), killed in __exit__ whatever happened, after which `metrics`
    says how long it took to load, how much of the card it took at its peak and whether the card
    came back. Cancel is honoured while it loads; a question in flight answers within ASK_TIMEOUT."""

    def __init__(self, settings: Settings, cancel: threading.Event, *, cmd: list[str] | None = None,
                 gguf_bytes: int | None = None, gpu=gpu_memory, load_timeout: float = LOAD_TIMEOUT):  # fmt: skip
        self.port, self.cancel, self.gpu, self.load_timeout = settings.mica_port, cancel, gpu, load_timeout
        self.cmd = cmd or command(settings)
        self.settings, self.gguf_bytes = settings, gguf_bytes
        self.token = secrets.token_urlsafe(24)
        self.url = f"http://127.0.0.1:{self.port}"
        self.proc: subprocess.Popen | None = None
        self.metrics: dict = {}
        self._log = None
        self._stop = threading.Event()
        self._sampler: threading.Thread | None = None

    def __enter__(self) -> Self:
        if self.gguf_bytes is None:
            if (why := missing(self.settings)) is not None:
                raise choice.ChoiceError(why)
            self.gguf_bytes = (weights_dir(self.settings) / GGUF).stat().st_size
        need = estimate_mib(self.gguf_bytes)
        mem = self.gpu()
        self.metrics = {"estimate_mib": need, "headroom_mib": HEADROOM_MIB, "context": CONTEXT}
        if mem is None:  # an unmeasured card is never assumed to fit
            raise choice.ChoiceError("could not read the card's memory (nvidia-smi): Mica starts only after its budget is checked")
        used, total = mem
        self.metrics |= {"baseline_mib": used, "total_mib": total, "peak_mib": used}
        if need + HEADROOM_MIB > total - used:
            self.metrics["fits"] = False
            raise choice.ChoiceError(f"Mica does not fit: it needs about {need} MiB and {HEADROOM_MIB} MiB of headroom, "
                                     f"and the card has {total - used} MiB free")  # fmt: skip
        self.metrics["fits"] = True
        if not port_free(self.port):
            raise choice.ChoiceError(f"port {self.port} is in use by another program: free it or set STUDIO_MICA_PORT in Settings")
        self._log = tempfile.TemporaryFile()  # the helper's output, read back only when it fails to start
        start = time.monotonic()
        self.proc = subprocess.Popen(
            [*self.cmd, "--port", str(self.port), "--parent", str(os.getpid())],
            env={**os.environ, "MICA_TOKEN": self.token, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"},
            stdin=subprocess.DEVNULL, stdout=self._log, stderr=subprocess.STDOUT, creationflags=NO_WINDOW,
        )  # fmt: skip
        try:  # from here on the process exists: anything that fails must reap it
            sampler = threading.Thread(target=self._sample, daemon=True)
            sampler.start()
            self._sampler = sampler  # only a started thread is joined in close
            self._wait_healthy(start)
        except BaseException:
            self.close()
            raise
        self.metrics["load_seconds"] = round(time.monotonic() - start, 2)
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def _wait_healthy(self, start: float) -> None:
        headers = {"authorization": f"Bearer {self.token}"}
        while True:
            if self.cancel.is_set():
                raise Cancelled
            if self.proc.poll() is not None:
                raise choice.ChoiceError(f"Mica's helper exited with code {self.proc.returncode} while loading: {self.tail()}")
            try:
                r = httpx2.get(f"{self.url}/health", headers=headers, timeout=2)
                if r.status_code == 200:
                    return
                if r.status_code == 401:  # someone else's server took the port after the check
                    raise choice.ChoiceError(f"port {self.port} answers without Mica's token: another program holds it")
            except httpx2.TransportError:
                pass  # not listening yet
            if time.monotonic() - start > self.load_timeout:
                raise choice.ChoiceError(f"Mica's helper did not become ready within {self.load_timeout:.0f} s")
            time.sleep(0.25)

    def tail(self, limit: int = 600) -> str:
        if self._log is None:
            return ""
        self._log.seek(0)
        return self._log.read().decode("utf-8", "replace").replace("\r\n", "\n").strip()[-limit:]

    def _sample(self) -> None:
        while not self._stop.wait(SAMPLE_SECONDS):
            if (mem := self.gpu()) is not None:
                self.metrics["peak_mib"] = max(self.metrics.get("peak_mib", 0), mem[0])

    def client(self) -> TypeSafeClient:
        """The TypeSafe client Jev is asked through, at the helper; no retries: a local failure is
        shown, never asked again behind the user's back."""
        return TypeSafeClient(api_key=self.token, model=choice.MICA_MODEL, base_url=self.url,
                              retry=RetryPolicy(max_retries=0), timeout=ASK_TIMEOUT)  # fmt: skip

    def close(self) -> None:
        """Kill the helper's process tree, then wait for the card to come back (`released`)."""
        if self.proc is None:
            return
        proc, self.proc = self.proc, None
        kill_tree(proc.pid)
        with contextlib.suppress(subprocess.TimeoutExpired):
            proc.wait(10)
        self.metrics["exit_code"] = proc.returncode
        self._stop.set()
        if self._sampler is not None:
            self._sampler.join()
        base = self.metrics["baseline_mib"]  # a helper is only launched on a measured card
        deadline = time.monotonic() + RELEASE_TIMEOUT
        while (mem := self.gpu()) is not None:
            self.metrics["after_mib"] = mem[0]
            if mem[0] <= base + RELEASE_SLACK_MIB or time.monotonic() > deadline:
                break
            time.sleep(SAMPLE_SECONDS)
        after = self.metrics.get("after_mib")  # absent when the card could not be read after the kill
        self.metrics["released"] = after is not None and after <= base + RELEASE_SLACK_MIB
        if self._log is not None:
            self._log.close()
            self._log = None
