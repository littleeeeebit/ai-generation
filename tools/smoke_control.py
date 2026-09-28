"""GPU smoke for phase 6: control maps, generation under controls, and the face detailer, on
images this tool makes.

python tools/smoke_control.py --out <dir>

Engine 2 throughout. It prints extraction times, s/step with 0, 1 and 3 controls, and the
detailer's time per face; the images land in <dir> for the user to look at. The prompts are this
tool's own.
"""

import argparse
import json
import time
from pathlib import Path

import numpy as np
import torch
from PIL import Image
from studio import settings as settings_mod
from studio.engine.detect import FaceDetector
from studio.engine.preprocess import Depth, DWPose, Rtmw
from studio.engine.registry import ANIMA, default_registry
from studio.pipelines.base import ArtifactRef, RunContext
from studio.pipelines.control_extract import ControlExtract
from studio.pipelines.detail_face import DetailFace, FaceDetailer
from studio.pipelines.t2i_anima import T2IAnima

SOURCE = (
    "masterpiece, best quality, highres, safe, 1girl, solo, full body, standing, arms up, "
    "smile, looking at viewer, long hair, silver hair, blue eyes, white dress, simple background, "
    "white background"
)
CONTROLLED = (
    "masterpiece, best quality, highres, safe, 1boy, solo, full body, black hair, school uniform, "
    "outdoors, city street, day"
)
WIDE = (
    "masterpiece, best quality, highres, safe, 3girls, multiple girls, wide shot, full body, "
    "standing, looking at viewer, facing viewer, smile, park, trees, day"
)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--steps", type=int, default=30)
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    settings = settings_mod.load()
    engine = default_registry(settings)
    engine.get(ANIMA)
    refs: dict[int, ArtifactRef] = {}
    ctx = {"loras_dir": settings.loras_dir, "artifacts": refs.get}

    def keep(out, name: str) -> int:
        """Save an output as the next artifact id, so later requests can name it."""
        path = args.out / f"{name}.png"
        out.image.save(path)
        (args.out / f"{name}.json").write_text(json.dumps(out.params, default=str))
        id = len(refs) + 1
        refs[id] = ArtifactRef(out.kind, path, out.image.width, out.image.height)
        return id

    def run(pipeline, label: str, **kw):
        """(outputs, median steady s/step, seconds)."""
        ticks: list[float] = []
        rc = RunContext(engine=engine, progress=lambda p: ticks.append(time.perf_counter()))
        req = pipeline.Request.model_validate(kw, context=ctx)
        t0 = time.perf_counter()
        outs = pipeline.run(req, rc)
        took = time.perf_counter() - t0
        step = float(np.median(np.diff(ticks))) if len(ticks) > 2 else float("nan")
        print(f"{label:34} {took:6.1f}s  s/step={step:.3f}", flush=True)
        return outs, step, took

    detailer = FaceDetailer(FaceDetector(settings.face_detector_path), settings.lllite_inpaint_path)
    anima = {"control_weights": settings.control_weights}
    t2i = T2IAnima(**anima, detailer=detailer)
    detail = DetailFace(**anima, detailer=detailer)
    extract = ControlExtract(DWPose(settings.dwpose_dir), Depth(settings.depth_dir), Rtmw(settings.rtmw_dir))
    base = {"seed": 1234, "steps": args.steps, "engine": 2}

    [src], _, _ = run(t2i, "t2i source (warm-up)", **base, prompt=SOURCE, ratios=["3:4"])
    source = keep(src, "source")
    maps = {}
    for label, kw in [
        ("extract pose (first: sessions)", {"type": "pose"}),
        ("extract pose", {"type": "pose"}),
        ("extract depth", {"type": "depth"}),
        ("extract grey", {"type": "grey"}),
    ]:
        [m], _, _ = run(extract, label, source=source, **kw)
        maps[kw["type"]] = keep(m, f"map-{kw['type']}")
    people = json.loads((args.out / "map-pose.json").read_text())["keypoints"]
    print(f"pose: {len(people)} people, {sum(p[2] >= 0.3 for p in people[0]['body'])}/18 body points seen")

    gen = {**base, "prompt": CONTROLLED, "ratios": ["3:4"], "seed": 99}
    [plain], s0, _ = run(t2i, "t2i, no control", **gen)
    keep(plain, "plain")
    for t, m in [("pose", "pose"), ("depth", "depth"), ("any", "grey")]:
        [o], _, _ = run(t2i, f"t2i, {t} (compile)", **gen, controls=[{"type": t, "map": maps[m]}])
        [o], s1, _ = run(t2i, f"t2i, {t}", **gen, controls=[{"type": t, "map": maps[m]}])
        keep(o, f"control-{t}")
    three = [{"type": "pose", "map": maps["pose"]}, {"type": "depth", "map": maps["depth"]},
             {"type": "any", "map": maps["grey"]}]  # fmt: skip
    run(t2i, "t2i, 3 controls (compile)", **gen, controls=three)
    [o], s3, _ = run(t2i, "t2i, 3 controls", **gen, controls=three)
    keep(o, "control-3")
    print(f"s/step: none {s0:.3f}, one {s1:.3f} (+{s1 / s0 - 1:.0%}), three {s3:.3f} (+{s3 / s0 - 1:.0%})")
    # Seen before: the cached weights and graph come back, so this should not compile again.
    run(t2i, "t2i, pose again (after others)", **gen, controls=[{"type": "pose", "map": maps["pose"]}])

    torch.cuda.reset_peak_memory_stats()
    wide = {**base, "prompt": WIDE, "ratios": ["16:9"], "seed": 7}
    outs, _, took = run(t2i, "t2i wide + detail_faces", **wide, detail_faces={})
    faces = outs[0].params["detail_faces"]["faces"]
    print(f"faces found {faces}; {len(outs)} images; peak VRAM {torch.cuda.max_memory_allocated() / 2**30:.2f} GiB")
    original = keep(outs[0], "wide")
    if len(outs) > 1:
        keep(outs[1], "wide-detailed")
    if not faces:
        print("no face to detail; detail.face skipped")
        return
    [o], _, took = run(detail, "detail.face on the wide image", **base, prompt=WIDE, source=original)
    keep(o, "wide-detail-action")
    print(f"detail.face: {took / faces:.1f}s per face, {args.steps} steps")
    with Image.open(args.out / "wide.png") as a, Image.open(args.out / "wide-detail-action.png") as b:
        diff = np.abs(np.asarray(a, np.int16) - np.asarray(b, np.int16)).max(-1)
    print(f"detail changed {np.count_nonzero(diff):,} of {diff.size:,} pixels")


if __name__ == "__main__":
    main()
