"""Convert Civitai Anima-2.9B into one self-contained diffusers folder: <data_dir>/models/diffusion_models/anima-2.9b.

The official circlestone-labs/Anima-Base-v1.0-Diffusers supplies text_encoder, vae, tokenizers and
scheduler; only transformer and text_conditioner come from the 2.9B checkpoint.

    python tools/convert_anima29b.py [--checkpoint PATH] [--force]

CIVITAI_TOKEN is sent as a bearer header when set. STUDIO_DATA_DIR as for the backend.
"""

import argparse
import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

from studio import settings as settings_mod
from studio.engine.registry import ANIMA_BASE_FOLDER, ANIMA_FOLDER, BLOCK_MAP

BASE_REPO = "circlestone-labs/Anima-Base-v1.0-Diffusers"
URL = "https://civitai.com/api/download/models/3224434?fileId=3106672"
CKPT_NAME = "anima29B_v10_bf16.safetensors"
SIZE = 5_843_204_206
SHA256 = "0b3020d1b906155f7eb30667622723e87160632c8c7a5f1c93bdce685f2a346d"
VENDOR = Path(__file__).resolve().parent / "vendor"  # diffusers v0.40.0 scripts/
# Blocks 2.9B added (verified in docs/plans/studio/0-overview.md); the other 28 are base Anima's, in order.
INSERTED = {2, 5, 8, 11, 14, 17, 21, 24, 27, 30, 33, 36}


def check_header(path: Path) -> None:
    """Refuse anything that is not the 40-block, 6-adapter-block 2.9B layout."""
    with open(path, "rb") as f:
        (n,) = struct.unpack("<Q", f.read(8))
        keys = json.loads(f.read(n)).keys()

    def count(prefix: str) -> int:
        return len(
            {
                m.group(1)
                for k in keys
                if (m := re.match(re.escape(prefix) + r"(\d+)\.", k))
            }
        )

    blocks, adapter = count("net.blocks."), count("net.llm_adapter.blocks.")
    if (blocks, adapter) != (40, 6):
        raise SystemExit(
            f"{path}: expected 40 net.blocks and 6 net.llm_adapter.blocks, found {blocks} and {adapter}"
        )


def download(dest: Path) -> None:
    req = urllib.request.Request(URL, headers={"User-Agent": "studio-convert"})
    if token := os.environ.get("CIVITAI_TOKEN"):
        req.add_header("Authorization", f"Bearer {token}")
    part = dest.with_suffix(".part")
    print(f"downloading {URL} -> {dest}")
    with urllib.request.urlopen(req) as r, open(part, "wb") as f:
        shutil.copyfileobj(r, f, 16 << 20)
    part.replace(dest)


def verify_checkpoint(path: Path) -> None:
    if path.stat().st_size != SIZE:
        raise SystemExit(f"{path}: size {path.stat().st_size}, expected {SIZE}")
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(16 << 20):
            h.update(chunk)
    if h.hexdigest() != SHA256:
        raise SystemExit(f"{path}: sha256 {h.hexdigest()}, expected {SHA256}")
    check_header(path)


def convert(ckpt: Path, base: Path, out: Path) -> None:
    import torch
    from diffusers import ModularPipeline
    from safetensors.torch import load_file

    sys.path.insert(0, str(VENDOR))
    import convert_anima_to_diffusers as anima
    import convert_cosmos_to_diffusers as cosmos

    # The name must contain "Cosmos-2.0": convert_transformer picks its key-rename tables by that
    # substring. The Cosmos 2.0 remap already drops the extra pos_embedder.* buffers.
    name = "Cosmos-2.0-Anima-2.9B"
    cosmos.TRANSFORMER_CONFIGS[name] = {
        **cosmos.TRANSFORMER_CONFIGS["Cosmos-2.0-Diffusion-2B-Text2Image"],
        "num_layers": 40,
    }

    transformer_sd, conditioner_sd = anima.split_anima_transformer_checkpoint(
        load_file(ckpt, device="cpu")
    )
    with contextlib.redirect_stdout(io.StringIO()):  # it prints one line per key
        transformer = cosmos.convert_transformer(
            name, state_dict=transformer_sd, weights_only=True
        )
    transformer = transformer.to(torch.bfloat16)
    conditioner = anima.convert_text_conditioner(conditioner_sd).to(torch.bfloat16)

    pipe = ModularPipeline.from_pretrained(str(base))
    # The base index points every component at the hub; load them from the local snapshot instead.
    others = ["text_encoder", "tokenizer", "t5_tokenizer", "vae", "scheduler"]
    pipe.load_components(
        others, dtype=torch.bfloat16, pretrained_model_name_or_path=str(base)
    )
    pipe.update_components(transformer=transformer, text_conditioner=conditioner)
    # overwrite_modular_index: without it, components keep pointing wherever they were loaded
    # from. save_pretrained writes save_directory verbatim into every entry, hence absolute.
    pipe.save_pretrained(str(out), overwrite_modular_index=True)


def block_hashes(keys, get) -> dict[int, str]:
    """Block index -> sha256 over every `transformer_blocks.{i}.*` tensor (bf16 bytes), in key
    order. `get(key)` returns one tensor, so a file is read one tensor at a time."""
    import torch

    hashes: dict = {}
    for key in sorted(keys):
        m = re.match(r"transformer_blocks\.(\d+)\.", key)
        if m is None:
            continue
        t = get(key).to(torch.bfloat16).contiguous().view(torch.uint8)
        h = hashes.setdefault(int(m.group(1)), hashlib.sha256())
        h.update(key.split(".", 2)[2].encode())
        h.update(t.numpy().tobytes())
    return {i: h.hexdigest() for i, h in hashes.items()}


def match_blocks(base: dict[int, str], new: dict[int, str]) -> list[int]:
    """Position of each base block in 2.9B. Fails unless every one matches exactly once, in
    order, on exactly the positions the overview verified (all but INSERTED)."""
    where = {h: i for i, h in new.items()}
    found = [where.get(base[b]) for b in sorted(base)]
    expected = [i for i in range(len(new)) if i not in INSERTED]
    if found != expected:
        raise SystemExit(
            f"base blocks landed on {found}, expected {expected}: not the verified 2.9B checkpoint"
        )
    return found


def write_block_map(base: Path, out: Path) -> None:
    from safetensors import safe_open

    def hashes(folder: Path) -> dict[int, str]:
        [file] = (folder / "transformer").glob("*.safetensors")
        with safe_open(file, framework="pt") as f:
            return block_hashes(f.keys(), f.get_tensor)

    block_map = match_blocks(hashes(base), hashes(out))
    (out / BLOCK_MAP).write_text(json.dumps(block_map), encoding="utf-8")
    print(f"wrote {out / BLOCK_MAP}")


VERIFY = """
import json, sys, torch
from pathlib import Path
from diffusers import ModularPipeline
from studio.engine.registry import check_modular_index
out = Path(sys.argv[1])
check_modular_index(out)
index = json.loads((out / "modular_model_index.json").read_text(encoding="utf-8"))
entries = {k: v[2]["pretrained_model_name_or_path"] for k, v in index.items() if isinstance(v, list)}
assert entries and all(Path(p) == out for p in entries.values()), entries
pipe = ModularPipeline.from_pretrained(str(out))
pipe.load_components(dtype=torch.bfloat16)
assert pipe.transformer.config.num_layers == 40, pipe.transformer.config.num_layers
print("verified", sorted(entries))
"""


def verify_output(out: Path) -> None:
    """Reload offline from a different cwd: nothing may resolve against the repo or the hub."""
    with tempfile.TemporaryDirectory() as cwd:
        env = {**os.environ, "HF_HUB_OFFLINE": "1"}
        subprocess.run(
            [sys.executable, "-c", VERIFY, str(out)], cwd=cwd, env=env, check=True
        )


def main() -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument(
        "--checkpoint", type=Path, help="an already downloaded bf16 checkpoint"
    )
    ap.add_argument(
        "--force", action="store_true", help="replace an existing converted folder"
    )
    args = ap.parse_args()

    models = settings_mod.load().models_dir
    out = models / ANIMA_FOLDER
    base = models / ANIMA_BASE_FOLDER
    if out.exists() and not args.force:
        if (out / BLOCK_MAP).exists():
            raise SystemExit(f"{out} exists; pass --force to replace it")
        # A phase 1 conversion: only the block map is missing, no re-conversion needed.
        write_block_map(base, out)
        return
    if out.exists():
        shutil.rmtree(out)
    models.mkdir(parents=True, exist_ok=True)

    from huggingface_hub import snapshot_download

    snapshot_download(BASE_REPO, local_dir=str(base))

    ckpt = args.checkpoint.resolve() if args.checkpoint else models / "diffusion_models" / CKPT_NAME
    if not ckpt.exists():
        download(ckpt)
    verify_checkpoint(ckpt)

    convert(ckpt, base, out)
    verify_output(out)
    write_block_map(base, out)
    print(f"done: {out}")


if __name__ == "__main__":
    main()
