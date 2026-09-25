"""GPU smoke for phase 5: i2i, inpaint (LLLite), SAM and the tagger on an image this tool makes.

python tools/smoke_edit.py --out <dir>          the sequence below; images land in <dir>
python tools/smoke_edit.py --out <dir> --no-wrappers    t2i only, LLLite wrappers never installed

Sequence at 1024², engine 2: t2i (compile warm-up) -> inpaint -> t2i -> inpaint -> i2i 0.5. After
each step it prints s/step and how many graphs torch.compile has built so far; once a shape and
an LLLite state have been compiled, the count must stop growing. The prompt is this tool's own;
the images are for the user to look at, the tool prints numbers only.
"""

import argparse
import time
from pathlib import Path

import numpy as np
import torch
from PIL import Image, ImageFilter
from studio import settings as settings_mod
from studio.engine import lllite, sam, tagger
from studio.engine.registry import ANIMA, default_registry
from studio.pipelines.base import ArtifactRef, RunContext
from studio.pipelines.i2i_anima import I2IAnima
from studio.pipelines.inpaint_anima import InpaintAnima
from studio.pipelines.t2i_anima import T2IAnima
from torch._dynamo.utils import counters

PROMPT = (
    "masterpiece, best quality, highres, year 2025, safe, 1girl, solo, upper body, smile, "
    "looking at viewer, long hair, silver hair, blue eyes, hooded coat, cherry blossoms, outdoors, blue sky"
)
REPAINT = "masterpiece, best quality, safe, 1girl, solo, upper body, red scarf, winter coat, snow"


def graphs() -> int:
    return counters["stats"]["unique_graphs"]


def run(pipeline, engine, req):
    """(image, median steady s/step)."""
    ticks: list[float] = []
    ctx = RunContext(engine=engine, progress=lambda p: ticks.append(time.perf_counter()))
    [out] = pipeline.run(req, ctx)
    return out.image, float(np.median(np.diff(ticks)))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--steps", type=int, default=30)
    ap.add_argument("--no-wrappers", action="store_true")
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    settings = settings_mod.load()
    if args.no_wrappers:
        lllite.install = lambda pipe, path: None
    engine = default_registry(settings)
    engine.get(ANIMA)
    src, msk = args.out / "source.png", args.out / "mask.png"
    refs = {
        1: ArtifactRef("image", src, 1024, 1024),
        2: ArtifactRef("mask", msk, 1024, 1024),
    }
    ctx = {"loras_dir": settings.loras_dir, "artifacts": refs.get}
    # engine 2 said outright: t2i reads a request without it as a stored phase 1–3 one (engine 1).
    base = {"seed": 1234, "steps": args.steps, "engine": 2}

    def req(p, **kw):
        return p.Request.model_validate({**base, **kw}, context=ctx)

    t2i, i2i = T2IAnima(), I2IAnima()
    inpaint = InpaintAnima(lllite_path=settings.lllite_inpaint_path)
    seen = graphs()

    def report(label, step):
        nonlocal seen
        print(f"{label:24} s/step={step:.3f} graphs={graphs()} (+{graphs() - seen})", flush=True)
        seen = graphs()

    t0 = time.perf_counter()
    image, step = run(t2i, engine, req(t2i, prompt=PROMPT))
    report(f"t2i (warm-up {time.perf_counter() - t0:.0f}s)", step)
    image.save(src)
    mask = Image.new("L", (1024, 1024), 0)
    mask.paste(255, (320, 560, 704, 1024))  # a rectangle over the lower middle
    mask.save(msk)
    if args.no_wrappers:
        _, step = run(t2i, engine, req(t2i, prompt=PROMPT))
        return report("t2i", step)

    torch.cuda.reset_peak_memory_stats()
    t0 = time.perf_counter()
    image, step = run(inpaint, engine, req(inpaint, prompt=REPAINT, source=1, mask=2))
    report(f"inpaint ({time.perf_counter() - t0:.0f}s)", step)
    image.save(args.out / "inpaint-1.png")
    diff = np.abs(np.asarray(image, np.int16) - np.asarray(Image.open(src), np.int16))
    grown = np.asarray(mask.filter(ImageFilter.MaxFilter(17)))  # the default grow, 8 px
    print(f"outside the grown mask: max abs pixel diff {diff[grown == 0].max()} (must be 0)")
    print(f"peak VRAM {torch.cuda.max_memory_allocated() / 2**30:.2f} GiB allocated")

    _, step = run(t2i, engine, req(t2i, prompt=PROMPT))
    report("t2i", step)
    image, step = run(inpaint, engine, req(inpaint, prompt=REPAINT, source=1, mask=2, seed=77))
    report("inpaint", step)
    image.save(args.out / "inpaint-2.png")
    image, step = run(inpaint, engine, req(inpaint, prompt=REPAINT, source=1, mask=2, lllite_strength=0))
    report("inpaint, LLLite 0", step)
    image.save(args.out / "inpaint-lllite0.png")
    image, step = run(i2i, engine, req(i2i, prompt=PROMPT, source=1, strength=0.5))
    report("i2i 0.5", step)
    image.save(args.out / "i2i-0.5.png")

    s = sam.Sam(settings.sam_dir)
    with Image.open(src) as im:
        source = im.convert("RGB")
    for label in ("first", "cached"):
        t0 = time.perf_counter()
        m = s.mask(source, [sam.Point(512, 400, True)], key=1)
        coverage = float(np.asarray(m).mean() / 255)
        print(f"sam {label}: {time.perf_counter() - t0:.2f}s, mask covers {coverage:.1%}")
    m.save(args.out / "sam.png")
    print(f"peak VRAM with SAM {torch.cuda.max_memory_allocated() / 2**30:.2f} GiB allocated")

    t = tagger.Tagger(settings.tagger_dir)
    for label in ("first", "again"):
        t0 = time.perf_counter()
        found = t.tag(source)
        print(f"tagger {label}: {time.perf_counter() - t0:.2f}s, {len(found)} tags")


if __name__ == "__main__":
    main()
