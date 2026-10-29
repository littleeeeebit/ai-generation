"""Which diffusers step cache to ship on Anima (speed plan 1): each candidate at its settings on the
loaded pipeline (an engine knob the app does not expose), against the uncached render of the same
prompts and seeds.

python tools/step_cache_bench.py fbc:0.05 fbc:0.08 fbc:0.12 mag:0.06 mag:0.12 taylor:2 taylor:3

fbc:<threshold> FirstBlockCache; mag:<threshold> MagCache, its ratios calibrated first on this
model, sampler and step count; taylor:<interval> TaylorSeer in lite mode (the default mode keeps
~5 GiB of factors at 1 MP and does not fit beside Anima on 10 GB). Prints per configuration the
median s/step and the mean absolute pixel difference from the uncached images (0–255), and writes
artifacts/speed/bench/<config>/<n>.png and grid.png (a row per prompt, a column per configuration).
"""

import argparse
import contextlib
import dataclasses
import io
import re
import statistics
import time
from pathlib import Path

import numpy as np
import torch
from diffusers.hooks import FirstBlockCacheConfig, MagCacheConfig, TaylorSeerCacheConfig
from PIL import Image
from speed_gate import PREFIX, PROMPTS
from studio import settings as settings_mod
from studio.engine import step_cache, timing
from studio.engine.registry import ANIMA, default_registry
from studio.pipelines.base import RunContext
from studio.pipelines.t2i_anima import T2IAnima

OUT = Path(__file__).resolve().parents[1] / "artifacts" / "speed" / "bench"
CASES = [(0, 101), (2, 101), (4, 202), (5, 202)]  # one figure, two figures, motion, scenery
STEPS = 30


def render(pipeline, engine, settings, prompt: str, seed: int, steps: int = STEPS):
    """(image, s/step) through t2i.anima as the app runs it."""
    req = pipeline.Request.model_validate(
        {"prompt": PREFIX + prompt, "seed": seed, "steps": steps}, context={"loras_dir": settings.loras_dir}
    )
    rec = timing.Recorder()
    [out] = timing.run(rec, pipeline.run, req, RunContext(engine=engine, progress=lambda p: None))
    return out.image, rec.phases["sampling"] / rec.steps


def calibrate(pipe, pipeline, engine, settings) -> list[float]:
    """The conditional pass's magnitude ratios over one uncached 30-step render."""
    step_cache.apply(pipe, MagCacheConfig(calibrate=True, num_inference_steps=STEPS))
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        render(pipeline, engine, settings, PROMPTS[0], 101)
    step_cache.remove(pipe)
    first = re.findall(r"\[([0-9eE.,\s+-]+)\]", printed.getvalue())[0]  # pass1 completes first
    return [float(x) for x in first.split(",")]


def config(spec: str, ratios: list[float] | None):
    kind, value = spec.split(":")
    if kind == "fbc":
        return FirstBlockCacheConfig(threshold=float(value))
    if kind == "mag":
        return MagCacheConfig(threshold=float(value), num_inference_steps=STEPS, mag_ratios=ratios)
    if kind == "taylor":
        return TaylorSeerCacheConfig(cache_interval=int(value), use_lite_mode=True)
    raise SystemExit(f"unknown cache {spec!r}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("configs", nargs="+")
    args = ap.parse_args()
    # Without the shipped cache: the reference renders uncached, and only the candidate applied below
    # is on the transformer.
    settings = dataclasses.replace(settings_mod.load(), step_cache=0.0)
    engine = default_registry(settings)
    pipe = engine.get(ANIMA)
    pipeline = T2IAnima()
    render(pipeline, engine, settings, PROMPTS[0], 1, steps=2)  # compile outside the numbers

    columns = {"none": []}
    speed = {}
    base = []
    for p, seed in CASES:
        image, s = render(pipeline, engine, settings, PROMPTS[p], seed)
        base.append(np.asarray(image, dtype=np.float32))
        columns["none"].append(image)
        speed.setdefault("none", []).append(s)
    ratios = calibrate(pipe, pipeline, engine, settings) if any(c.startswith("mag:") for c in args.configs) else None
    if ratios:
        print("mag ratios:", [round(r, 4) for r in ratios])
    diffs = {"none": [0.0] * len(CASES)}

    def done(spec: str) -> None:
        """The configuration's line and images, as soon as it has run: a later failure keeps them."""
        folder = OUT / spec.replace(":", "-")
        folder.mkdir(parents=True, exist_ok=True)
        for i, im in enumerate(columns[spec]):
            im.save(folder / f"{i}.png")
        s = statistics.median(speed[spec])
        print(f"{spec:<12}{s:>8.3f}{statistics.median(speed['none']) / s:>9.2f}x{statistics.mean(diffs[spec]):>12.2f}"
              f"  {', '.join(f'{d:.1f}' for d in diffs[spec])}", flush=True)

    print(f"{'config':<12}{'s/step':>8}{'speed-up':>10}{'pixel diff':>12}  per image")
    done("none")
    for spec in args.configs:
        step_cache.apply(pipe, config(spec, ratios))
        if settings.compile:  # as the app compiles its cache: each hooked block where its hook calls it
            step_cache.compile_blocks(pipe)
        t0 = time.perf_counter()
        render(pipeline, engine, settings, PROMPTS[0], 1, steps=2)
        print(f"{spec}: warm-up {time.perf_counter() - t0:.1f}s", flush=True)
        for (p, seed), ref in zip(CASES, base):
            image, s = render(pipeline, engine, settings, PROMPTS[p], seed)
            columns.setdefault(spec, []).append(image)
            speed.setdefault(spec, []).append(s)
            diffs.setdefault(spec, []).append(float(np.abs(np.asarray(image, dtype=np.float32) - ref).mean()))
        step_cache.remove(pipe)
        done(spec)

    cell = 384
    grid = Image.new("RGB", (cell * len(columns), cell * len(CASES)))
    for c, images in enumerate(columns.values()):
        for r, im in enumerate(images):
            grid.paste(im.resize((cell, cell), Image.Resampling.LANCZOS), (c * cell, r * cell))
    grid.save(OUT / "grid.png")
    print("columns:", ", ".join(columns), "->", OUT / "grid.png")


if __name__ == "__main__":
    main()
