"""GPU measurements for phase 7: SeedVR2 3B FP8 through upscale.seedvr2, and the Anima round trip.

python tools/smoke_upscale.py --out <dir>                     all of it
python tools/smoke_upscale.py --out <dir> --only image|video|roundtrip

image:     a t2i 1024² (this tool's prompt) upscaled ×2 to 2048², with sage and with SDPA
video:     ffmpeg's testsrc2, 5 s, 16 fps, 832×480, with a tone, upscaled ×2 at batch 5 and 9
roundtrip: t2i -> upscale -> t2i; Anima's load and move counters across it

Each run prints wall time and peak GPU memory (nvidia-smi, sampled every 200 ms, the whole card
minus what was used before the run). Results land in <dir> for the user to look at.
"""

import argparse
import shutil
import subprocess
import threading
import time
from pathlib import Path

from studio import settings as settings_mod
from studio import storage
from studio.engine.registry import ANIMA, default_registry
from studio.pipelines.base import ArtifactRef, RunContext
from studio.pipelines.t2i_anima import T2IAnima
from studio.pipelines.upscale_seedvr2 import UpscaleRequest, UpscaleSeedVR2, cli_command

PROMPT = (
    "masterpiece, best quality, highres, year 2025, safe, 1girl, solo, upper body, smile, "
    "looking at viewer, long hair, silver hair, blue eyes, hooded coat, cherry blossoms, outdoors, blue sky"
)


def gpu_used_mib() -> int:
    out = subprocess.run(
        ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
        capture_output=True, text=True, check=True,
    )  # fmt: skip
    return int(out.stdout.split()[0])


class Peak:
    """Samples the card's used memory while the block runs."""

    def __enter__(self):
        self.base = gpu_used_mib()
        self.peak = self.base
        self._stop = threading.Event()

        def sample():
            while not self._stop.wait(0.2):
                self.peak = max(self.peak, gpu_used_mib())

        self._t = threading.Thread(target=sample, daemon=True)
        self._t.start()
        self.start = time.perf_counter()
        return self

    def __exit__(self, *exc):
        self.seconds = time.perf_counter() - self.start
        self._stop.set()
        self._t.join()

    def __str__(self):
        return f"{self.seconds:6.1f} s, peak +{(self.peak - self.base) / 1024:.2f} GiB (card {self.peak / 1024:.2f} GiB)"


def upscale(up: UpscaleSeedVR2, engine, src: ArtifactRef, out: Path, label: str, **req) -> Path:
    scratch = out / f"scratch-{label}"
    shutil.rmtree(scratch, ignore_errors=True)
    scratch.mkdir(parents=True)
    r = UpscaleRequest.model_validate({"source": 1, **req}, context={"artifacts": lambda _: src})
    ctx = RunContext(engine=engine, progress=lambda p: None, scratch=scratch)
    engine.offload()  # as run() does first, so the baseline is the card without Anima
    with Peak() as peak:
        [o] = up.run(r, ctx)
    if o.file is not None:
        dst = out / f"{label}.mp4"
        shutil.move(o.file, dst)
        m = storage.probe(dst)
        size, extra = m["size"], f", audio {m.get('audio_codec')}"
    else:
        dst = out / f"{label}.png"
        o.image.save(dst)
        size, extra = o.image.size, ""
    shutil.rmtree(scratch, ignore_errors=True)
    print(f"{label:28} {size[0]}×{size[1]}{extra}: {peak}", flush=True)
    return dst


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--only", choices=["image", "video", "roundtrip"])
    args = ap.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    settings = settings_mod.load()
    engine = default_registry(settings)
    t2i = T2IAnima(expander=None, tags_path=settings.tags_path, control_weights=settings.control_weights)

    def generate(name: str) -> ArtifactRef:
        req = t2i.Request.model_validate({"prompt": PROMPT, "seed": 7, "steps": 30}, context={"loras_dir": settings.loras_dir})
        with Peak() as peak:
            [o] = t2i.run(req, RunContext(engine=engine, progress=lambda p: None))
        path = out / f"{name}.png"
        o.image.save(path)
        print(f"{name:28} {o.image.width}×{o.image.height}: {peak}", flush=True)
        return ArtifactRef("image", path, o.image.width, o.image.height)

    def counters() -> str:
        return f"loads {engine.loads[ANIMA]}, moves {engine.moves[ANIMA]}"

    code = cli_command(settings.seedvr2_code_dir)
    sage = UpscaleSeedVR2(code, settings.seedvr2_weights_dir, sage=True)
    sdpa = UpscaleSeedVR2(code, settings.seedvr2_weights_dir, sage=False)

    if args.only in (None, "image", "roundtrip"):
        src = generate("t2i")
        if args.only in (None, "roundtrip"):
            print(f"after t2i: {counters()}")
        upscale(sage, engine, src, out, "image-x2-sage")
        if args.only in (None, "roundtrip"):
            print(f"after upscale: {counters()}")
            generate("t2i-again")
            print(f"after second t2i: {counters()}")
        if args.only in (None, "image"):
            upscale(sdpa, engine, src, out, "image-x2-sdpa")
    if args.only in (None, "video"):
        engine.offload()
        clip = out / "testsrc2.mp4"
        storage.ffmpeg("-y", "-f", "lavfi", "-i", "testsrc2=size=832x480:rate=16:duration=5",
                       "-f", "lavfi", "-i", "sine=frequency=440:duration=5",
                       "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", clip)  # fmt: skip
        src = ArtifactRef("video", clip, 832, 480)
        for batch in (5, 9):
            upscale(sage, engine, src, out, f"video-x2-batch{batch}", batch_size=batch)


if __name__ == "__main__":
    main()
