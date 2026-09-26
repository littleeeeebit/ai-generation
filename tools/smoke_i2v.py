"""GPU measurements for phase 8: Wan2.2 I2V (DaSiWa High + Low) through i2v.wan22.

python tools/smoke_i2v.py --out <dir>                    one clip, timed
python tools/smoke_i2v.py --out <dir> --only ab          the motion A/B (amplitude × cfg_high)
python tools/smoke_i2v.py --out <dir> --only hold        each hold mode on the first clip

The first frame is an Anima t2i image of this tool's own prompt, at 16:9; the motion prompt is
this tool's too. Each run prints wall time, seconds per step per expert, the card's peak memory
(nvidia-smi, sampled every 200 ms) and the process's peak RAM. Clips land in <dir>.
"""

import argparse
import shutil
import threading
import time
from collections import defaultdict
from pathlib import Path

import psutil
from smoke_upscale import Peak

from studio import settings as settings_mod
from studio import storage
from studio.engine.registry import default_registry
from studio.engine.wan import WAN
from studio.pipelines.base import ArtifactRef, RunContext
from studio.pipelines.i2v_wan22 import I2VWan22
from studio.pipelines.t2i_anima import T2IAnima
from studio.pipelines.video_retime import retime

IMAGE = (
    "masterpiece, best quality, highres, year 2025, safe, 1girl, solo, cowboy shot, long hair, "
    "silver hair, blue eyes, hooded coat, holding umbrella, city street, rain, night, neon lights"
)
MOTION = (
    "The girl quickly spins her umbrella and turns toward the camera, her long silver hair "
    "whipping around her shoulders as raindrops scatter. The camera slowly pushes in. Brisk, "
    "lively motion."
)


class RamPeak(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True)
        self.proc, self.peak, self.done = psutil.Process(), 0, threading.Event()

    def run(self):
        while not self.done.wait(0.5):
            self.peak = max(self.peak, self.proc.memory_info().rss)


def step_timer(models) -> dict:
    """Seconds of each expert forward, keyed by expert."""
    import torch

    times: dict[str, list[float]] = defaultdict(list)
    for name, expert in (("high", models.high), ("low", models.low)):
        def pre(module, args, name=name):
            torch.cuda.synchronize()
            module.studio_t0 = time.perf_counter()

        def post(module, args, out, name=name):
            torch.cuda.synchronize()
            times[name].append(time.perf_counter() - module.studio_t0)

        expert.register_forward_pre_hook(pre)
        expert.register_forward_hook(post)
    return times


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--only", choices=["run", "ab", "hold"], default="run")
    ap.add_argument("--frames", type=int, default=81)
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    settings = settings_mod.load()
    engine = default_registry(settings)
    ram = RamPeak()
    ram.start()

    first = out / "first.png"
    if not first.is_file():
        t2i = T2IAnima(expander=None, tags_path=settings.tags_path, control_weights=settings.control_weights)
        req = t2i.Request.model_validate(
            {"prompt": IMAGE, "seed": args.seed, "ratios": ["16:9"], "megapixels": 1.0},
            context={"loras_dir": settings.loras_dir},
        )
        with Peak() as peak:
            [o] = t2i.run(req, RunContext(engine=engine, progress=lambda p: None))
        o.image.save(first)
        print(f"first frame {o.image.width}×{o.image.height}: {peak}", flush=True)
    w, h = storage_size(first)
    src = ArtifactRef("image", first, w, h)
    i2v = I2VWan22()

    times: dict = {}

    def clip(label: str, **req) -> Path:
        if not times:  # Wan loads on the first clip, so a hold of an existing clip needs none
            t = time.perf_counter()
            engine.get(WAN)
            print(f"wan load {time.perf_counter() - t:.0f} s, RSS {psutil.Process().memory_info().rss / 1024**3:.1f} GiB, "
                  f"free RAM {psutil.virtual_memory().available / 1024**3:.1f} GiB", flush=True)
            times.update(timer=step_timer(engine.get(WAN)))
        steps = times["timer"]
        dst = out / f"{label}.mp4"
        scratch = out / f"scratch-{label}"
        shutil.rmtree(scratch, ignore_errors=True)
        scratch.mkdir()
        r = i2v.Request.model_validate({"source": 1, "prompt": MOTION, "seed": args.seed, "frames": args.frames, **req},
                                       context={"artifacts": lambda _: src, "loras_dir": settings.loras_dir})
        steps.clear()
        ram.peak = 0
        with Peak() as peak:
            [o] = i2v.run(r, RunContext(engine=engine, progress=lambda p: None, scratch=scratch))
        shutil.move(o.file, dst)
        shutil.rmtree(scratch, ignore_errors=True)
        per = ", ".join(f"{k} {sum(v) / len(v):.1f} s × {len(v)}" for k, v in steps.items())
        m = storage.probe(dst)
        print(f"{label:24} {m['size'][0]}×{m['size'][1]} {m['duration']:.2f} s: {peak}; steps: {per}; "
              f"peak RSS {ram.peak / 1024**3:.1f} GiB", flush=True)
        return dst

    if args.only == "run":
        clip("i2v")
    elif args.only == "ab":
        for amp in (1.0, 1.15, 1.3):
            for cfg_high in (1.0, 2.0):
                clip(f"amp{amp}-cfghigh{cfg_high}", motion_amplitude=amp, cfg_high=cfg_high)
    else:
        raw = out / "i2v.mp4"
        if not raw.is_file():
            raw = clip("i2v")
        ctx = RunContext(engine=engine, progress=lambda p: None)
        for mode in ("twos", "threes", "auto"):
            t = time.perf_counter()
            retime(raw, out / f"hold-{mode}.mp4", mode, 24, None, ctx)
            print(f"hold {mode}: {time.perf_counter() - t:.1f} s", flush=True)
    ram.done.set()


def storage_size(path: Path) -> tuple[int, int]:
    from PIL import Image

    with Image.open(path) as im:
        return im.size


if __name__ == "__main__":
    main()
