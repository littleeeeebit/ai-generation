"""GPU smoke for t2i.anima: one 1024x1024 image at a fixed seed; prints s/step and peak VRAM.

python tools/smoke_t2i.py [--steps 30] [--out smoke.png]
python tools/smoke_t2i.py --ratios 1:1,2:3,16:9,1:1     compile cost and s/step per shape change
python tools/smoke_t2i.py --loras A.safetensors,B.safetensors
    apply time (first / switch / unchanged), backup RAM, s/step with and without, and whether a
    strength-only change reaches the compiled graph. Run with TORCH_LOGS=recompiles to see recompiles.
"""

import argparse
import time
from pathlib import Path

import numpy as np
import psutil
import torch
from studio import settings as settings_mod
from studio.engine import attention, lora, timing
from studio.engine.registry import ANIMA, default_registry
from studio.pipelines.base import RunContext
from studio.pipelines.t2i_anima import T2IAnima

PROMPT = (
    "masterpiece, best quality, highres, absurdres, year 2025, safe, 1girl, solo, upper body, smile, "
    "looking at viewer, long hair, silver hair, blue eyes, hooded coat, cherry blossoms, outdoors, blue sky"
)


def run(pipeline, engine, req, show=False):
    """(image, total seconds, first step seconds, median steady s/step). `show`: print the phase
    timings a job of the app would store (engine.timing)."""
    ticks: list[float] = []
    ctx = RunContext(engine=engine, progress=lambda p: ticks.append(time.perf_counter()))
    rec = timing.Recorder()
    t0 = time.perf_counter()
    [out] = timing.run(rec, pipeline.run, req, ctx)
    total = time.perf_counter() - t0
    if show:
        t = rec.summary(total, torch.cuda.max_memory_allocated() / 2**30)
        for name, s in t["phases"].items():
            extra = f" ({t['steps']} x {s / t['steps']:.3f} s/step)" if name == "sampling" and t["steps"] else ""
            print(f"  {name}: {s:.2f}s{extra}")
        print(f"  other: {t['other']:.2f}s  total: {t['total']:.2f}s  peak VRAM: {t['peak_vram_gib']:.2f} GiB")
    return out.image, total, ticks[0] - t0, float(np.median(np.diff(ticks)))


def pixels(image) -> np.ndarray:
    return np.asarray(image, dtype=np.float32)


def rss_gib() -> float:
    return psutil.Process().memory_info().rss / 2**30


def shapes(pipeline, engine, req, ratios: str) -> None:
    for r in ratios.split(","):
        image, total, first, step = run(pipeline, engine, req(ratios=[r]))
        w, h = image.size
        print(f"{r:>6} {w}x{h} total={total:.1f}s first_step={first:.1f}s s/step={step:.3f}")


def loras(pipeline, engine, req, loras_dir: Path, names: str, out: Path) -> None:
    a, b = names.split(",")[:2]
    pipe = engine.get(ANIMA)
    # Compile and warm at this size without LoRAs first, so the numbers below are the merge's.
    _, _, _, plain = run(pipeline, engine, req())
    rss0 = rss_gib()
    for label, name in [("first", a), ("switch", b), ("unchanged", b)]:
        torch.cuda.synchronize()
        t0 = time.perf_counter()
        lora.apply(pipe, [lora.Patch(loras_dir / name, name, 1.0, 1.0)])
        torch.cuda.synchronize()
        print(f"apply {label}: {time.perf_counter() - t0:.2f}s")
    print(f"backups: {len(pipe.studio_lora.backups)} weights, process RSS +{rss_gib() - rss0:.2f} GiB")
    img1, _, _, with_lora = run(pipeline, engine, req(loras=[{"name": a}]))
    img2, _, _, _ = run(pipeline, engine, req(loras=[{"name": a, "strength_model": 0.5}]))
    diff = float(np.abs(pixels(img1) - pixels(img2)).mean())
    print(f"s/step without={plain:.3f} with={with_lora:.3f}")
    print(f"strength 1.0 vs 0.5, same seed: mean abs pixel diff {diff:.2f} (0 means frozen weights)")
    img1.save(out)
    assert diff > 0.5, "the compiled graph did not see the new weights"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--steps", type=int, default=30)
    ap.add_argument("--sampler", default="euler")
    ap.add_argument("--scheduler", default="sgm_uniform")
    ap.add_argument("--engine", type=int, default=2, choices=(1, 2))
    ap.add_argument("--out", type=Path, default=Path("smoke_t2i.png"))
    ap.add_argument("--ratios", help="comma-separated W:H, run in this order")
    ap.add_argument("--loras", help="two comma-separated names under loras_dir")
    args = ap.parse_args()

    settings = settings_mod.load()
    engine = default_registry(settings)
    t0 = time.perf_counter()
    engine.get(ANIMA)
    load_s = time.perf_counter() - t0

    pipeline = T2IAnima()
    base = dict(
        prompt=PROMPT,
        seed=1234,
        steps=args.steps,
        sampler=args.sampler,
        scheduler=args.scheduler,
        engine=args.engine,
    )

    def req(**kw):
        return pipeline.Request.model_validate(
            {**base, **kw}, context={"loras_dir": settings.loras_dir}
        )

    if args.ratios:
        return shapes(pipeline, engine, req, args.ratios)
    if args.loras:
        return loras(pipeline, engine, req, settings.loras_dir, args.loras, args.out)

    # Warm-up run: torch.compile and kernel autotuning happen here, not in the numbers.
    t0 = time.perf_counter()
    run(pipeline, engine, req(steps=2))
    print(f"warm-up (compile) {time.perf_counter() - t0:.1f}s")

    torch.cuda.reset_peak_memory_stats()
    image, total_s, _, step = run(pipeline, engine, req(), show=True)
    std = float(pixels(image).std())
    assert image.size == (1024, 1024), image.size
    assert std > 20, f"image looks blank (pixel std {std:.1f})"
    image.save(args.out)
    print(f"engine={args.engine} sampler={args.sampler} scheduler={args.scheduler} steps={args.steps}")
    print(f"attention={attention.active} load={load_s:.1f}s total={total_s:.1f}s")
    print(f"s/step (median)={step:.3f} pixel_std={std:.1f}")
    print(
        f"peak_vram={torch.cuda.max_memory_allocated() / 2**30:.2f} GiB allocated, "
        f"{torch.cuda.max_memory_reserved() / 2**30:.2f} GiB reserved"
    )
    print(f"saved {args.out.resolve()}")


if __name__ == "__main__":
    main()
