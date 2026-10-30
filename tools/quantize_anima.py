"""Write Anima 2.9B's INT8 ConvRot transformer from the converted bf16 one (speed plan 3).

    python tools/quantize_anima.py [--force]

Reads <anima-2.9b>/transformer/diffusion_pytorch_model.safetensors and writes
<anima-2.9b>/anima-2.9b-int8-convrot.safetensors: each block linear the registry names
(INT8_LINEARS) as per-row INT8 with ConvRot group 256, in Comfy-Org's layout (`weight` I8,
`weight_scale` F32 (out, 1), `comfy_quant` JSON); every other tensor as it is. Diffusers names, so
STUDIO_ANIMA_INT8 loads it over the folder's config. STUDIO_DATA_DIR as for the backend.
"""

import argparse
import json
import os
from pathlib import Path

import torch
from safetensors import safe_open
from safetensors.torch import save_file

from studio import settings as settings_mod
from studio.engine import quant
from studio.engine.registry import ANIMA_FOLDER, ANIMA_INT8, CONVROT, INT8_LINEARS

SOURCE = "transformer/diffusion_pytorch_model.safetensors"
CONFIG = json.dumps({"format": quant.INT8, "convrot": True, "convrot_groupsize": CONVROT}).encode()


def quantize(folder: Path, force: bool = False) -> Path:
    src, dst = folder / SOURCE, folder / ANIMA_INT8
    if not src.is_file():
        raise SystemExit(f"{src} not found; run `python tools/convert_anima29b.py` first")
    if dst.exists() and not force:
        raise SystemExit(f"{dst} exists; --force rewrites it")
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    out, n = {}, 0
    with safe_open(src, framework="pt", device="cpu") as f:
        for key in f.keys():
            t = f.get_tensor(key)
            module = key.removesuffix(".weight")
            if key.endswith(".weight") and INT8_LINEARS.match(module):
                q, s = quant.quantize_weight(t.to(dev), CONVROT)
                out[key], out[f"{module}.weight_scale"] = q.cpu(), s.cpu()
                out[f"{module}.comfy_quant"] = torch.tensor(list(CONFIG), dtype=torch.uint8)
                n += 1
            else:
                out[key] = t
    if not n:
        raise SystemExit(f"{src}: no block linear matched; is it the converted Anima 2.9B transformer?")
    tmp = dst.with_name(dst.name + ".tmp")
    save_file(out, tmp, metadata={"source": SOURCE, "int8_layers": str(n)})
    os.replace(tmp, dst)
    print(f"{n} linears in INT8 ConvRot {CONVROT}: {dst} ({dst.stat().st_size / 1024**3:.2f} GiB)")
    return dst


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true", help="rewrite an existing file")
    args = ap.parse_args()
    quantize(settings_mod.load().models_dir / ANIMA_FOLDER, args.force)


if __name__ == "__main__":
    main()
