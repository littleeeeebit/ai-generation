"""GPU measurements for phase 9: MiniMax H3 through the *.h3 pipelines.

python tools/smoke_h3.py --out <dir> --only block        quant path: dequantize vs INT8 matmul on block 0
python tools/smoke_h3.py --out <dir>                     one T2VA clip at the defaults, with its timeline
python tools/smoke_h3.py --out <dir> --mode i2va         I2VA from an Anima first frame (this tool's prompt)
python tools/smoke_h3.py --out <dir> --chunk 8192        the same with another feed-forward chunk
python tools/smoke_h3.py --out <dir> --mp 1.03           768p class, for the record

Each clip prints its timeline (encoder, every step, video decode, audio decode), the card's peak
memory (nvidia-smi, sampled every 200 ms), PyTorch's peak allocation and the process's peak RAM.
Prompts are this tool's own. Clips land in <dir>.
"""

import argparse
import shutil
import time
from pathlib import Path

import psutil
from smoke_i2v import RamPeak, storage_size
from smoke_upscale import Peak

from studio import settings as settings_mod
from studio import storage
from studio.engine import h3, quant
from studio.engine.registry import default_registry
from studio.pipelines import h3 as pipelines
from studio.pipelines.base import ArtifactRef, RunContext
from studio.pipelines.t2i_anima import T2IAnima

IMAGE = (
    "masterpiece, best quality, highres, year 2025, safe, 1girl, solo, cowboy shot, short hair, "
    "brown hair, green eyes, yellow raincoat, pier, harbor, dusk, seagulls, ocean"
)
PROMPT = (
    "A young woman in a yellow raincoat stands on a wooden pier at dusk while gulls circle over "
    'the harbor. She turns to the camera, smiles and says, "The last boat leaves at nine." Waves '
    "slap against the posts and a ship's horn sounds in the distance. The camera slowly pushes in."
)


def block(path: Path, rows: int) -> None:
    """Block 0's four INT8 linears, loaded alone: each path's time on `rows` random tokens, and
    the INT8 path's error against dequantize."""
    import torch
    from safetensors import safe_open

    with safe_open(str(path), framework="pt", device="cpu") as f:
        for name in ("attn.qkv_proj", "attn.out_proj", "mlp.fc1", "mlp.fc2"):
            p = f"blocks.0.{name}."
            small = {p + s: f.get_tensor(p + s) for s in ("comfy_quant", "weight_scale")}
            w = f.get_tensor(p + "weight")
            layer = quant.QuantLinear(w.shape[1], w.shape[0], False, quant.layer_format(small, p), quant.convrot_group(small, p))
            layer.weight.data = w.cuda()
            layer.scale = quant.layer_scale(small, p).cuda()
            x = torch.randn(1, rows, w.shape[1], device="cuda", dtype=torch.bfloat16)
            out = {}
            for mm in (False, True):
                quant.INT8_MATMUL = mm
                layer(x)
                torch.cuda.synchronize()
                t = time.perf_counter()
                for _ in range(3):
                    y = layer(x)
                torch.cuda.synchronize()
                out[mm] = (y.float(), (time.perf_counter() - t) / 3)
            err = float((out[True][0] - out[False][0]).norm() / out[False][0].norm())
            print(f"{name:14} {tuple(w.shape)}: dequant {out[False][1] * 1000:.0f} ms, int8 {out[True][1] * 1000:.0f} ms, "
                  f"int8 rel err {err:.4f}", flush=True)
            del layer, x, y, out
            torch.cuda.empty_cache()


def timeline() -> dict:
    """Wraps the engine's stages to record their seconds."""
    import torch

    marks: dict[str, list[float]] = {}

    def timed(label, fn):
        def run(*a, **k):
            torch.cuda.synchronize()
            t = time.perf_counter()
            try:
                return fn(*a, **k)
            finally:
                torch.cuda.synchronize()
                marks.setdefault(label, []).append(time.perf_counter() - t)

        return run

    h3.encode = timed("encoder", h3.encode)
    h3.encode_image = timed("vae encode", h3.encode_image)
    h3.decode_video = timed("video decode", h3.decode_video)
    h3.decode_audio = timed("audio decode", h3.decode_audio)
    return marks


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--only", choices=["run", "block"], default="run")
    ap.add_argument("--mode", choices=["t2va", "i2va"], default="t2va")
    ap.add_argument("--mp", type=float, default=0.4)
    ap.add_argument("--seconds", type=int, default=5)
    ap.add_argument("--steps", type=int, default=4)
    ap.add_argument("--no-turbo", action="store_true")
    ap.add_argument("--mute", action="store_true")
    ap.add_argument("--chunk", type=int, default=h3.CHUNK)
    ap.add_argument("--int8mm", action="store_true")
    ap.add_argument("--rows", type=int, default=16384)
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    settings = settings_mod.load()
    folder = settings.models_dir / "minimax-h3"
    if args.only == "block":
        block(folder / h3.CHECKPOINT, args.rows)
        return

    import torch

    h3.CHUNK, quant.INT8_MATMUL = args.chunk, args.int8mm
    engine = default_registry(settings)
    ram = RamPeak()
    ram.start()
    request = {"prompt": PROMPT, "seed": args.seed, "megapixels": args.mp, "seconds": args.seconds,
               "steps": args.steps, "turbo": not args.no_turbo, "mute": args.mute}  # fmt: skip
    context = {"loras_dir": settings.loras_dir}
    if args.mode == "i2va":
        first = out / "first.png"
        if not first.is_file():
            t2i = T2IAnima(expander=None, tags_path=settings.tags_path, control_weights=settings.control_weights)
            req = t2i.Request.model_validate({"prompt": IMAGE, "seed": args.seed, "ratios": ["16:9"], "megapixels": 1.0},
                                             context=context)  # fmt: skip
            [o] = t2i.run(req, RunContext(engine=engine, progress=lambda p: None))
            o.image.save(first)
        src = ArtifactRef("image", first, *storage_size(first))
        pipeline, request = pipelines.I2VAH3(), {**request, "source": 1}
        context["artifacts"] = lambda _: src
    else:
        pipeline = pipelines.T2VAH3()

    t = time.perf_counter()
    models = engine.get(h3.H3)
    print(f"h3 load {time.perf_counter() - t:.0f} s, RSS {psutil.Process().memory_info().rss / 1024**3:.1f} GiB, "
          f"free RAM {psutil.virtual_memory().available / 1024**3:.1f} GiB", flush=True)
    marks = timeline()
    steps: list[float] = []

    def pre(module, args):
        torch.cuda.synchronize()
        module.studio_t0 = time.perf_counter()

    def post(module, args, output):
        torch.cuda.synchronize()
        steps.append(time.perf_counter() - module.studio_t0)

    models.transformer.register_forward_pre_hook(pre)
    models.transformer.register_forward_hook(post)

    label = f"{args.mode}-{args.mp}mp-{args.seconds}s-{args.steps}st{'-turbo' if not args.no_turbo else ''}-c{args.chunk}{'-int8' if args.int8mm else ''}"
    scratch = out / f"scratch-{label}"
    shutil.rmtree(scratch, ignore_errors=True)
    scratch.mkdir()
    req = pipeline.Request.model_validate(request, context=context)
    torch.cuda.reset_peak_memory_stats()
    ram.peak = 0
    t = time.perf_counter()
    with Peak() as peak:
        [o] = pipeline.run(req, RunContext(engine=engine, progress=lambda p: None, scratch=scratch))
    wall = time.perf_counter() - t
    dst = out / f"{label}.mp4"
    shutil.move(o.file, dst)
    shutil.rmtree(scratch, ignore_errors=True)
    m = storage.probe(dst)
    w, h = req.size()
    print(f"{label}: {w}×{h}, {req.frames} frames, {m['duration']:.2f} s, audio {m.get('audio_codec')}; wall {wall:.0f} s", flush=True)
    for k, v in marks.items():
        print(f"  {k:13} {' + '.join(f'{x:.1f}' for x in v)} s", flush=True)
    print(f"  steps         {' / '.join(f'{x:.1f}' for x in steps)} s", flush=True)
    print(f"  VRAM: {peak}; torch peak {torch.cuda.max_memory_allocated() / 1024**3:.2f} GiB; "
          f"peak RSS {ram.peak / 1024**3:.1f} GiB", flush=True)
    ram.done.set()


if __name__ == "__main__":
    main()
