"""upscale.seedvr2: an image or a video made larger and sharper by SeedVR2 3B FP8 (F4).

SeedVR2 runs as its own CLI in a child process, with this interpreter. Anima waits in system RAM
meanwhile and the next Anima job moves it back without a reload. A video keeps its sound: the
CLI writes frames only, and the source's audio is copied into the result.
"""

import collections
import os
import re
import secrets
import subprocess
import sys
import threading
from pathlib import Path
from typing import Literal

import psutil
from PIL import Image
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PrivateAttr,
    ValidationInfo,
    field_validator,
    model_validator,
)

from studio import storage
from studio.engine import timing
from studio.pipelines import anima_base as base
from studio.pipelines.base import ArtifactRef, Cancelled, Output, RunContext

DIT = "seedvr2_ema_3b_fp8_e4m3fn.safetensors"
VAE = "ema_vae_fp16.safetensors"  # the CLI's DEFAULT_VAE
# A video streams through in chunks of this many frames, each encoded, upscaled, decoded and
# written before the next is read, instead of every phase running over the whole video with all
# its latents held (a queue, not one big batch: user, 2026-09-26).
CHUNK_FRAMES = 25
# Per chunk (logged "Chunk i/n"), the CLI's four phases, each logged as "<Phase> batch i/n"; each
# is a quarter of the chunk.
PHASES = ("Encoding", "Upscaling", "Decoding", "Post-processing")
BATCH = re.compile(rf"\b({'|'.join(PHASES)}) batch (\d+)/(\d+)")
CHUNK = re.compile(r"\bChunk (\d+)/(\d+)")
TAIL = 20  # lines of the CLI's output in a failed job's error
TILES = [
    "--vae_encode_tiled", "--vae_encode_tile_size", "512", "--vae_encode_tile_overlap", "64",
    "--vae_decode_tiled", "--vae_decode_tile_size", "512", "--vae_decode_tile_overlap", "64",
]  # fmt: skip


class UpscaleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: int = Field(title="Source")  # an image or a video
    scale: float = Field(2.0, ge=1.5, le=4.0, title="Scale")  # of the short side
    max_resolution: int = Field(3840, ge=256, le=8192, title="Max resolution")  # any side
    seed: int = Field(default_factory=lambda: secrets.randbelow(2**32), ge=0, lt=2**32)
    # Video only: frames per batch (more: steadier and faster, more VRAM), and frames blended
    # between batches.
    batch_size: int = Field(5, ge=1, le=97, title="Batch size")
    temporal_overlap: int = Field(2, ge=0, le=16, title="Temporal overlap")
    color_correction: Literal["lab", "wavelet", "wavelet_adaptive", "hsv", "adain", "none"] = "lab"
    _source: ArtifactRef = PrivateAttr()

    @field_validator("batch_size")
    @classmethod
    def _four_n_plus_one(cls, v: int) -> int:
        if v % 4 != 1:
            raise ValueError("batch_size must be 4n + 1 (1, 5, 9, 13, …)")
        return v

    @model_validator(mode="after")
    def _source_exists(self, info: ValidationInfo):
        self._source = base.artifact(info, self.source, ("image", "video"), "source")
        return self


class UpscaleSeedVR2:
    name = "upscale.seedvr2"
    Request = UpscaleRequest

    def __init__(self, command: list[str], weights_dir: Path, sage: bool):
        """`command`: the CLI up to its arguments (seedvr2_cli with the code dir, or a fake)."""
        self.command, self.weights_dir, self.sage = command, weights_dir, sage

    def run(self, req: UpscaleRequest, ctx: RunContext) -> list[Output]:
        src = req._source
        if not src.path.is_file():
            raise FileNotFoundError(f"source #{req.source} is gone")
        if why := missing(self.weights_dir):
            raise FileNotFoundError(f"SeedVR2 {why}")
        # A subprocess cannot share Anima's VRAM; the gate refuses while a local LLM holds it. A
        # clip (Wan's, most often) runs with nothing resident at all (user, 2026-09-26): Wan's
        # 34 GiB and Anima leave RAM and VRAM first, and load again when next asked for.
        video = src.kind == "video"
        if video:
            ctx.engine.clear()
        else:
            ctx.engine.offload()
        if ctx.engine.before_gpu:
            ctx.engine.before_gpu()

        out = ctx.scratch / ("upscaled.mp4" if video else "upscaled.png")
        args = [
            str(src.path),
            "--output", str(out),
            "--output_format", "mp4" if video else "png",
            "--model_dir", str(self.weights_dir),
            "--dit_model", DIT,
            "--resolution", str(round(min(src.width, src.height) * req.scale)),
            "--max_resolution", str(req.max_resolution),
            "--seed", str(req.seed),
            "--color_correction", req.color_correction,
            "--attention_mode", "sageattn_2" if self.sage else "sdpa",
            # 10 GB: with the DiT left on the GPU and 1024 px tiles, decoding a 5-frame batch at
            # 1664×960 filled the card and took 15–38 s; the DiT in system RAM while the VAE runs
            # and 512 px tiles make it 5.8 s, steady (phase 7).
            "--dit_offload_device", "cpu",
            *TILES,
        ]  # fmt: skip
        if video:
            args += [
                "--batch_size", str(req.batch_size),
                "--temporal_overlap", str(req.temporal_overlap),
                "--chunk_size", str(CHUNK_FRAMES),
                # kept between chunks (the DiT in system RAM), not reloaded from disk per chunk
                "--cache_dit", "--cache_vae",
            ]  # fmt: skip
        with timing.phase("upscale"):  # its own process: its encode, steps and decode are one phase here
            run_cli([*self.command, *args], ctx)

        params = req.model_dump()
        if not video:
            with Image.open(out) as im:
                image = im.convert("RGB")
            return [Output(image=image, seed=req.seed, params=params, parents=[req.source])]
        house = ctx.scratch / "house.mp4"
        storage.encode_video(out, house, audio_from=src.path)
        return [Output(file=house, kind="video", seed=req.seed, params=params, parents=[req.source])]


def run_cli(cmd: list[str], ctx: RunContext) -> None:
    """Run the CLI to its end, reporting its batch lines as progress. Cancel kills its process
    tree and raises Cancelled; a non-zero exit raises with the tail of its output."""
    proc = subprocess.Popen(
        cmd,
        cwd=ctx.scratch,  # anything it writes relative to cwd stays in the job's folder
        env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"},
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,  # one pipe: a traceback lands in the tail, and nothing deadlocks
        text=True,
        encoding="utf-8",
        errors="replace",
    )

    def watch():  # the reader below blocks on output, so cancel is watched here
        while proc.poll() is None:
            if ctx.cancel.wait(0.2):
                kill_tree(proc.pid)
                return

    watcher = threading.Thread(target=watch, daemon=True)
    watcher.start()
    tail: collections.deque[str] = collections.deque(maxlen=TAIL)
    chunk, chunks = 0, 1  # an image, or a video shorter than a chunk, logs no Chunk line
    for line in proc.stdout:  # universal newlines: tqdm's \r updates arrive as lines too
        line = line.rstrip()
        if line:
            tail.append(line)
        if m := CHUNK.search(line):
            chunk, chunks = int(m[1]) - 1, int(m[2])
        elif m := BATCH.search(line):
            within = (PHASES.index(m[1]) + int(m[2]) / int(m[3])) / len(PHASES)
            ctx.progress((chunk + within) / chunks)
    code = proc.wait()
    watcher.join()
    if ctx.cancel.is_set():
        raise Cancelled
    if code != 0:
        raise RuntimeError(f"SeedVR2 exited with code {code}:\n" + "\n".join(tail))


def kill_tree(pid: int) -> None:
    """Children first, so none is re-parented and left holding VRAM."""
    try:
        parent = psutil.Process(pid)
        procs = [*parent.children(recursive=True), parent]
    except psutil.NoSuchProcess:
        return
    for p in procs:
        try:
            p.kill()
        except psutil.NoSuchProcess:
            pass
    psutil.wait_procs(procs, timeout=10)


def missing(weights_dir: Path) -> str | None:
    """Why an upscale cannot run, checked before anything is queued or loaded (run's own check), or None."""
    gone = [f for f in (DIT, VAE) if not (weights_dir / f).is_file()]
    return f"its weights are missing in {weights_dir}: {', '.join(gone)}" if gone else None


def cli_command(code_dir: Path) -> list[str]:
    return [sys.executable, "-m", "studio.pipelines.seedvr2_cli", str(code_dir)]
