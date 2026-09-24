"""GPU smoke for t2i.anima: one 1024x1024 image at a fixed seed; prints s/step and peak VRAM.

python tools/smoke_t2i.py [--steps 30] [--out smoke.png]
"""

import argparse
import time
from pathlib import Path

import numpy as np
import torch
from studio import settings as settings_mod
from studio.engine import attention
from studio.engine.registry import ANIMA, default_registry
from studio.pipelines.base import RunContext
from studio.pipelines.t2i_anima import T2IAnima

PROMPT = (
    "masterpiece, best quality, highres, absurdres, year 2025, safe, 1girl, solo, upper body, smile, "
    "looking at viewer, long hair, silver hair, blue eyes, hooded coat, cherry blossoms, outdoors, blue sky"
)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--steps", type=int, default=30)
    ap.add_argument("--sampler", default="euler")
    ap.add_argument("--scheduler", default="sgm_uniform")
    ap.add_argument("--out", type=Path, default=Path("smoke_t2i.png"))
    args = ap.parse_args()

    engine = default_registry(settings_mod.load())
    t0 = time.perf_counter()
    engine.get(ANIMA)
    load_s = time.perf_counter() - t0

    pipeline = T2IAnima()
    req = pipeline.Request(
        prompt=PROMPT,
        seed=1234,
        steps=args.steps,
        sampler=args.sampler,
        scheduler=args.scheduler,
    )
    # Warm-up run: torch.compile and kernel autotuning happen here, not in the numbers.
    t0 = time.perf_counter()
    warm = req.model_copy(update={"steps": 2})
    pipeline.run(warm, RunContext(engine=engine, progress=lambda p: None))
    print(f"warm-up (compile) {time.perf_counter() - t0:.1f}s")

    ticks: list[float] = []
    ctx = RunContext(
        engine=engine, progress=lambda p: ticks.append(time.perf_counter())
    )
    torch.cuda.reset_peak_memory_stats()
    t0 = time.perf_counter()
    [out] = pipeline.run(req, ctx)
    total_s = time.perf_counter() - t0

    std = float(np.asarray(out.image, dtype=np.float32).std())
    assert out.image.size == (1024, 1024), out.image.size
    assert std > 20, f"image looks blank (pixel std {std:.1f})"
    assert len(ticks) == args.steps, len(ticks)
    out.image.save(args.out)
    steady = np.diff(ticks)
    print(f"sampler={args.sampler} scheduler={args.scheduler} steps={args.steps}")
    print(f"attention={attention.active} load={load_s:.1f}s total={total_s:.1f}s")
    print(
        f"s/step={steady.mean():.3f} (median {np.median(steady):.3f}) pixel_std={std:.1f}"
    )
    print(
        f"peak_vram={torch.cuda.max_memory_allocated() / 2**30:.2f} GiB allocated, "
        f"{torch.cuda.max_memory_reserved() / 2**30:.2f} GiB reserved"
    )
    print(f"saved {args.out.resolve()}")


if __name__ == "__main__":
    main()
