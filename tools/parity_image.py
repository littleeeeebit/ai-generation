"""The image-level ComfyUI pair: same prompt, seed and settings, mean absolute pixel difference.

python tools/parity_image.py OUT_DIR [--engine 2] [--attention native|sage] [--lora NAME] [--seeds 1234,1,2]
python tools/parity_image.py OUT_DIR --int8 [--lora NAME --strength 0.8] [--seeds ...]

`--int8` compares ours with ours instead (speed plan 3): the bf16 transformer, LoRAs merged,
against STUDIO_ANIMA_INT8's, LoRAs as runtime terms, one after the other in this process. ComfyUI
is not contacted.

One seed says little: 30 steps amplify bf16-level differences, so torch.compile alone moves one
image by ~13 mean abs pixel. Judge the mean over several seeds.

ComfyUI must be running (http://127.0.0.1:8188). The workflow is built here, not read from the
user's files, and its image comes back through a SaveImageWebsocket node, so nothing lands in
ComfyUI's output folder. ComfyUI is then told to free the GPU, and ours runs with the production
settings (STUDIO_COMPILE / STUDIO_VAE_TILING apply). Both images go to OUT_DIR for the user to
look at; ComfyUI's are reused on the next run with the same LoRA and seed (`--refresh` redoes
them; ComfyUI repeats itself bit for bit).
"""

import argparse
import hashlib
import json
import urllib.request
import uuid
from pathlib import Path

import numpy as np
from PIL import Image
from websockets.sync.client import connect

COMFY = "127.0.0.1:8188"
# Agent-written (tools/smoke_t2i.py, phase 2's pair); the negative is the pipeline default.
PROMPT = (
    "masterpiece, best quality, highres, absurdres, year 2025, safe, 1girl, solo, upper body, smile, "
    "looking at viewer, long hair, silver hair, blue eyes, hooded coat, cherry blossoms, outdoors, blue sky"
)
SEED, STEPS, CFG, SHIFT, SIZE = 1234, 30, 4.5, 3.0, 1024


def workflow(negative: str, lora: str | None, seed: int) -> dict:
    model, clip = ["1", 0], ["2", 0]
    w = {
        "1": {"class_type": "UNETLoader", "inputs": {"unet_name": "anima29B_v10.safetensors", "weight_dtype": "default"}},
        "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": "qwen_3_06b_base.safetensors", "type": "stable_diffusion"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": "qwen_image_vae.safetensors"}},
    }
    if lora:
        w["10"] = {
            "class_type": "LoraLoader",
            "inputs": {"model": model, "clip": clip, "lora_name": lora, "strength_model": 1.0, "strength_clip": 1.0},
        }
        model, clip = ["10", 0], ["10", 1]
    w |= {
        "4": {"class_type": "ModelSamplingAuraFlow", "inputs": {"model": model, "shift": SHIFT}},
        "5": {"class_type": "CLIPTextEncode", "inputs": {"text": PROMPT, "clip": clip}},
        "6": {"class_type": "CLIPTextEncode", "inputs": {"text": negative, "clip": clip}},
        "7": {"class_type": "EmptyLatentImage", "inputs": {"width": SIZE, "height": SIZE, "batch_size": 1}},
        "8": {
            "class_type": "KSampler",
            "inputs": {
                "model": ["4", 0], "seed": seed, "steps": STEPS, "cfg": CFG, "sampler_name": "euler",
                "scheduler": "sgm_uniform", "positive": ["5", 0], "negative": ["6", 0],
                "latent_image": ["7", 0], "denoise": 1.0,
            },
        },
        "9": {"class_type": "VAEDecode", "inputs": {"samples": ["8", 0], "vae": ["3", 0]}},
        "11": {"class_type": "SaveImageWebsocket", "inputs": {"images": ["9", 0]}},
    }
    return w


def post(path: str, body: dict) -> bytes:
    req = urllib.request.Request(
        f"http://{COMFY}{path}", json.dumps(body).encode(), {"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req) as r:
        return r.read()


def comfy_image(negative: str, lora: str | None, seed: int, dest: Path) -> None:
    client = uuid.uuid4().hex
    with connect(f"ws://{COMFY}/ws?clientId={client}", max_size=None) as ws:
        body = {"prompt": workflow(negative, lora, seed), "client_id": client}
        prompt_id = json.loads(post("/prompt", body))["prompt_id"]
        node, png = None, None
        while True:
            msg = ws.recv()
            if isinstance(msg, str):
                m = json.loads(msg)
                if m["type"] == "execution_error" and m["data"]["prompt_id"] == prompt_id:
                    raise RuntimeError(f"ComfyUI failed in node {m['data'].get('node_id')}: {m['data'].get('exception_message')}")
                if m["type"] == "executing" and m["data"]["prompt_id"] == prompt_id:
                    node = m["data"]["node"]
                    if node is None:
                        break
            elif node == "11":
                png = msg[8:]  # 8-byte event header, then the PNG
    if png is None:
        raise RuntimeError("no image came back over the websocket")
    dest.write_bytes(png)


def ours_images(engine: int, attention: str, lora: str | None, dests: dict[int, Path], strength: float = 1.0,
                int8: bool | None = None) -> None:
    """`int8`: STUDIO_ANIMA_INT8 for this run, None as the environment says. Every model is
    dropped afterwards, so a second call has the GPU."""
    import dataclasses

    from studio import settings as settings_mod
    from studio.engine import attention as attention_mod
    from studio.engine.registry import ANIMA, default_registry
    from studio.pipelines.base import RunContext
    from studio.pipelines.t2i_anima import NEGATIVE, T2IAnima

    settings = settings_mod.load()
    if int8 is not None:
        settings = dataclasses.replace(settings, anima_int8=int8)
    engine_reg = default_registry(settings)
    pipe = engine_reg.get(ANIMA)
    if attention == "native":  # before the first forward, so a compiled graph traces native
        pipe.transformer.set_attention_backend("native")
    elif attention_mod.active != "sage":
        raise SystemExit("SageAttention is not available here")
    pipeline = T2IAnima()
    for seed, dest in dests.items():
        req = pipeline.Request.model_validate(
            {
                "prompt": PROMPT, "negative_prompt": NEGATIVE, "seed": seed, "steps": STEPS, "cfg": CFG,
                "sampler": "euler", "scheduler": "sgm_uniform", "shift": SHIFT, "ratios": ["1:1"],
                "megapixels": SIZE**2 / 1024**2, "engine": engine,
                "loras": [{"name": lora, "strength_model": strength}] if lora else [],
            },
            context={"loras_dir": settings.loras_dir},
        )
        [out] = pipeline.run(req, RunContext(engine=engine_reg, progress=lambda p: None))
        out.image.save(dest)
    engine_reg.clear()


def lora_tag(name: str) -> str:
    """File-name tag for a LoRA: its stem to read, plus a hash of the whole relative name, so a
    cached ComfyUI image is never reused for another LoRA (`sub/x` and `x` included)."""
    return f"-lora-{Path(name).stem}-{hashlib.sha1(name.encode()).hexdigest()[:8]}"


def main() -> None:
    from studio.pipelines.t2i_anima import NEGATIVE

    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=Path)
    ap.add_argument("--engine", type=int, default=2, choices=(1, 2))
    ap.add_argument("--attention", default="native", choices=("native", "sage"))
    ap.add_argument("--lora", help="a file name in both LoRA folders (40-block only: see phase 2)")
    ap.add_argument("--seeds", default=str(SEED), help="comma-separated; one pair per seed")
    ap.add_argument("--refresh", action="store_true", help="regenerate the ComfyUI images")
    ap.add_argument("--int8", action="store_true", help="ours bf16 against ours INT8; no ComfyUI")
    ap.add_argument("--strength", type=float, default=1.0, help="the LoRA's model strength (with --int8)")
    args = ap.parse_args()

    args.out.mkdir(parents=True, exist_ok=True)
    tag = lora_tag(args.lora) if args.lora else ""
    seeds = [int(s) for s in args.seeds.split(",")]
    if args.int8:
        tag += f"-s{args.strength:g}" if args.lora else ""
        theirs = {s: args.out / f"ours-e{args.engine}-{args.attention}-bf16{tag}-{s}.png" for s in seeds}
        ours = {s: args.out / f"ours-e{args.engine}-{args.attention}-int8{tag}-{s}.png" for s in seeds}
        ours_images(args.engine, args.attention, args.lora, theirs, args.strength, int8=False)
        ours_images(args.engine, args.attention, args.lora, ours, args.strength, int8=True)
    else:
        if args.strength != 1.0:
            raise SystemExit("--strength is for --int8: the ComfyUI side runs the LoRA at 1")
        theirs = {s: args.out / f"comfy{tag}-{s}.png" for s in seeds}
        missing = [s for s in seeds if args.refresh or not theirs[s].is_file()]
        for s in missing:
            comfy_image(NEGATIVE, args.lora, s, theirs[s])
        if missing:
            post("/free", {"unload_models": True, "free_memory": True})
        ours = {s: args.out / f"ours-e{args.engine}-{args.attention}{tag}-{s}.png" for s in seeds}
        ours_images(args.engine, args.attention, args.lora, ours)
    diffs = []
    for s in seeds:
        a = np.asarray(Image.open(theirs[s]).convert("RGB"), dtype=np.float32)
        b = np.asarray(Image.open(ours[s]).convert("RGB"), dtype=np.float32)
        diffs.append(float(np.abs(a - b).mean()))
    label = f"engine {args.engine} {args.attention}{' lora' if args.lora else ''}"
    if args.int8:
        label = f"int8 vs bf16, {label}{f' at {args.strength:g}' if args.lora else ''}"
    print(f"{label}: " + ", ".join(f"seed {s} {d:.2f}" for s, d in zip(seeds, diffs)))
    print(f"{label}: mean abs pixel diff over {len(seeds)} seeds {np.mean(diffs):.2f}")
    print(f"images in {args.out}")


if __name__ == "__main__":
    main()
