"""Anima LoRAs: scan and classify files by their header, map their keys onto the loaded model, and
merge them into the weights the way ComfyUI does (fp32 delta on the GPU, one cast back).

Merged rather than peft adapters: nothing per step, compile-friendly, and the text encoder is
handled by the same code. Originals are backed up to CPU the first time a weight is touched and
every write starts from the backup, so switching sets never accumulates rounding.
"""

import json
import re
import struct
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

# diffusers 0.40.0 `_convert_non_diffusers_anima_lora_to_diffusers`: original Anima (Cosmos)
# module names -> diffusers names, applied in this order. Reversed here to derive every
# original name from the model's own modules, the way ComfyUI builds its key map.
RENAME = {
    "blocks.": "transformer_blocks.",
    "adaln_modulation_self_attn.1": "norm1.linear_1",
    "adaln_modulation_self_attn.2": "norm1.linear_2",
    "adaln_modulation_cross_attn.1": "norm2.linear_1",
    "adaln_modulation_cross_attn.2": "norm2.linear_2",
    "adaln_modulation_mlp.1": "norm3.linear_1",
    "adaln_modulation_mlp.2": "norm3.linear_2",
    "self_attn.q_proj": "attn1.to_q",
    "self_attn.k_proj": "attn1.to_k",
    "self_attn.v_proj": "attn1.to_v",
    "self_attn.output_proj": "attn1.to_out.0",
    "cross_attn.q_proj": "attn2.to_q",
    "cross_attn.k_proj": "attn2.to_k",
    "cross_attn.v_proj": "attn2.to_v",
    "cross_attn.output_proj": "attn2.to_out.0",
    "mlp.layer1": "ff.net.0.proj",
    "mlp.layer2": "ff.net.2",
    "final_layer.adaln_modulation.1": "norm_out.linear_1",
    "final_layer.adaln_modulation.2": "norm_out.linear_2",
    "final_layer.linear": "proj_out",
    "t_embedder.1": "time_embed.t_embedder",
    "t_embedding_norm": "time_embed.norm",
    "x_embedder.proj.1": "patch_embed.proj",
}

KOHYA = re.compile(r"^lora_(?:unet_blocks|te_layers)_(\d+)_")
ANIMA_DOTTED = re.compile(
    r"^diffusion_model\.blocks\.(\d+)\.(?:(?:self|cross)_attn\.(?:q|k|v|output)_proj|mlp\.layer[12]|adaln_modulation)"
)
WAN = re.compile(r"^diffusion_model\.blocks\.(\d+)\.(?:(?:self|cross)_attn\.[qkvo]\.|ffn\.\d)")
BLOCK = re.compile(r"^(lora_unet_blocks_|diffusion_model\.blocks\.)(\d+)([._])")
UNSUPPORTED = {"hada_": "LoHa", "lokr_": "LoKr", "dora_scale": "DoRA"}
# Suffix -> role. `lora_A`/`lora_B` is the peft / ComfyUI spelling of down/up.
PARTS = {
    ".lora_down.weight": "down",
    ".lora_up.weight": "up",
    ".lora_A.weight": "down",
    ".lora_B.weight": "up",
    ".alpha": "alpha",
}
CONVERT_CMD = "python tools/convert_anima29b.py"


class LoraError(Exception):
    pass


def read_header(path: Path) -> tuple[dict, dict]:
    """(tensor entries, metadata) from a safetensors header, without touching the tensors."""
    with open(path, "rb") as f:
        (n,) = struct.unpack("<Q", f.read(8))
        header = json.loads(f.read(n))
    return header, header.pop("__metadata__", None) or {}


@dataclass
class LoraFile:
    name: str
    family: str  # anima | wan | other
    blocks: int | None = None
    rank: int | None = None
    alpha: float | None = None
    has_te: bool = False
    top_tags: list[str] = field(default_factory=list)
    size: int = 0
    mtime: float = 0.0
    reason: str | None = None  # why it cannot be selected; None means selectable

    @property
    def selectable(self) -> bool:
        return self.reason is None


def classify(name: str, header: dict, meta: dict) -> LoraFile:
    keys = list(header)
    if any(WAN.match(k) for k in keys):
        return LoraFile(name, "wan", reason="Wan LoRA (video models arrive in phase 6)")
    if not any(KOHYA.match(k) or ANIMA_DOTTED.match(k) for k in keys):
        return LoraFile(name, "other", reason="not an Anima LoRA")
    f = LoraFile(name, "anima")
    indices = {int(m.group(2)) for k in keys if (m := BLOCK.match(k))}
    f.blocks = len(indices)
    f.has_te = any(k.startswith("lora_te_") for k in keys)
    downs = [header[k]["shape"][0] for k in keys if PARTS.get(_suffix(k)) == "down"]
    f.rank = max(downs) if downs else None
    if "ss_network_alpha" in meta:
        try:
            f.alpha = float(meta["ss_network_alpha"])
        except ValueError:
            pass
    f.top_tags = _top_tags(meta.get("ss_tag_frequency"))
    for marker, kind in UNSUPPORTED.items():
        if any(marker in k for k in keys):
            f.reason = f"{kind} is not supported"
            return f
    # The count alone is not enough: blocks 1..28 would pass and then index past the block map.
    if f.blocks not in (28, 40) or indices != set(range(f.blocks)):
        f.reason = f"transformer blocks {_span(indices)} (expected 0–27 for base Anima or 0–39 for 2.9B)"
    return f


def _span(indices: set[int]) -> str:
    return f"{min(indices)}–{max(indices)} ({len(indices)})" if indices else "none"


def _suffix(key: str) -> str:
    return next((s for s in PARTS if key.endswith(s)), "")


def _top_tags(raw: str | None, n: int = 20) -> list[str]:
    """Tags summed over datasets. Metadata is untrusted: any other shape means no tags."""
    try:
        datasets = json.loads(raw) if raw else {}
    except ValueError:
        return []
    if not isinstance(datasets, dict):
        return []
    total: Counter = Counter()
    for tags in datasets.values():
        if isinstance(tags, dict):
            total.update({t.strip(): c for t, c in tags.items() if t.strip() and isinstance(c, int)})
    return [t for t, _ in total.most_common(n)]


def inspect(path: Path, name: str) -> LoraFile:
    # One malformed file must not fail the whole listing (GET /loras) or a request with a 500.
    try:
        header, meta = read_header(path)
        f = classify(name, header, meta)
    except Exception as e:  # noqa: BLE001 - any malformed header means "cannot use this file"
        return LoraFile(name, "other", reason=f"unreadable header: {e!r}")
    st = path.stat()
    f.size, f.mtime = st.st_size, st.st_mtime
    return f


def scan(loras_dir: Path) -> list[LoraFile]:
    # ponytail: headers re-read on every GET /loras (25 files); cache by (path, mtime, size) if it measures slow.
    if not loras_dir.is_dir():
        return []
    return [
        inspect(p, p.relative_to(loras_dir).as_posix())
        for p in sorted(loras_dir.rglob("*.safetensors"))
    ]


def resolve(loras_dir: Path, name: str) -> Path:
    """The trust boundary for a LoRA name: relative, no `..`, a file inside loras_dir."""
    rel = PurePosixPath(name)
    if (
        not name
        or rel.is_absolute()
        or ".." in rel.parts
        or "\\" in name
        or ":" in name
        or rel.suffix != ".safetensors"
    ):
        raise ValueError(f"invalid LoRA name {name!r}")
    root = loras_dir.resolve()
    path = (root / rel).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise ValueError(f"LoRA {name!r} not found in {loras_dir}")
    return path


# --- key map -------------------------------------------------------------------------------


def original_name(diffusers_name: str) -> str:
    for old, new in reversed(RENAME.items()):
        diffusers_name = diffusers_name.replace(new, old)
    return diffusers_name


def key_map(transformer, text_encoder) -> dict[str, Any]:
    """LoRA module name (kohya and dotted spellings, in the model's own block numbering) -> Linear."""
    import torch

    out = {}
    for name, mod in transformer.named_modules():
        if isinstance(mod, torch.nn.Linear):
            orig = original_name(name)
            out[f"diffusion_model.{orig}"] = mod
            out[f"lora_unet_{orig.replace('.', '_')}"] = mod
    for name, mod in text_encoder.named_modules():
        if isinstance(mod, torch.nn.Linear):
            out[f"lora_te_{name.replace('.', '_')}"] = mod
    return out


def remap(module: str, block_map: list[int] | None) -> str:
    """Base block b -> block_map[b]; identity when block_map is None."""
    if block_map is None:
        return module
    m = BLOCK.match(module)
    if m is None:
        return module
    return f"{m.group(1)}{block_map[int(m.group(2))]}{m.group(3)}{module[m.end() :]}"


def load_block_map(path: Path) -> list[int]:
    if not path.is_file():
        raise LoraError(
            f"{path} is missing, so base (28-block) LoRAs cannot be placed on 2.9B; run `{CONVERT_CMD}`"
        )
    return json.loads(path.read_text(encoding="utf-8"))


# --- merge ---------------------------------------------------------------------------------


@dataclass
class LoraState:
    block_map_path: Path
    backups: dict = field(default_factory=dict)  # Parameter -> original weight on CPU
    applied: tuple = ()
    keys: dict | None = None  # key_map, built on first use


def attach(pipe, block_map_path: Path) -> None:
    """Called once by the model loader; the state lives and dies with the loaded pipeline."""
    pipe.studio_lora = LoraState(block_map_path)


@dataclass
class Patch:
    path: Path
    name: str
    strength_model: float
    strength_te: float


def apply(pipe, patches: list[Patch]) -> None:
    """Make the pipeline's weights equal base + exactly these LoRAs."""
    state: LoraState = pipe.studio_lora
    want = tuple(
        (str(p.path), p.strength_model, p.strength_te, p.path.stat().st_mtime_ns)
        for p in patches
    )
    if want == state.applied:
        return
    try:
        if state.keys is None:
            state.keys = key_map(pipe.transformer, pipe.text_encoder)
        plan = _plan(patches, state)
        _write(plan, state)
        state.applied = want
    except BaseException:
        restore(state)
        raise


def restore(state: LoraState) -> None:
    for param, orig in state.backups.items():
        param.data.copy_(orig)
    state.applied = ()


def _plan(patches: list[Patch], state: LoraState) -> dict:
    """Parameter -> [(up, down, scale)], every LoRA read and checked before any weight changes."""
    from safetensors import safe_open

    plan: dict = {}
    for p in patches:
        header, _ = read_header(p.path)
        info = classify(p.name, header, {})
        if not info.selectable:
            raise LoraError(f"{p.name}: {info.reason}")
        block_map = load_block_map(state.block_map_path) if info.blocks == 28 else None
        groups: dict[str, dict[str, str]] = {}
        unmatched = []
        for key in header:
            part = PARTS.get(_suffix(key))
            if part is None:
                unmatched.append(key)
                continue
            groups.setdefault(key[: -len(_suffix(key))], {})[part] = key
        targets = {}
        for module, parts in groups.items():
            target = state.keys.get(remap(module, block_map))
            if target is None or not {"up", "down"} <= parts.keys():
                unmatched.extend(parts.values())
            else:
                targets[module] = target
        if unmatched:
            shown = ", ".join(sorted(unmatched)[:5])
            raise LoraError(
                f"{p.name}: {len(unmatched)} keys match no module ({shown}{', …' if len(unmatched) > 5 else ''})"
            )
        # Read to CPU; each pair moves to the GPU only while its weight is written.
        with safe_open(p.path, framework="pt", device="cpu") as f:
            for module, target in targets.items():
                parts = groups[module]
                down, up = f.get_tensor(parts["down"]), f.get_tensor(parts["up"])
                rank = down.shape[0]
                alpha = f.get_tensor(parts["alpha"]).item() if "alpha" in parts else rank
                strength = p.strength_te if module.startswith("lora_te_") else p.strength_model
                plan.setdefault(target.weight, []).append((up, down, strength * (alpha / rank)))
    return plan


def _write(plan: dict, state: LoraState) -> None:
    """ComfyUI's calculate_weight with intermediate_dtype=float32: base in fp32, add each LoRA's
    strength * alpha/rank * (up @ down), cast once. Weights no longer patched go back to base."""
    import torch

    for param in [*plan, *(p for p in state.backups if p not in plan)]:
        if param not in plan:
            param.data.copy_(state.backups[param])
            continue
        weight = (state.backups.get(param, param.data)).to(param.device, torch.float32, copy=True)
        for up, down, scale in plan[param]:
            up, down = (t.to(param.device, torch.float32) for t in (up, down))
            weight += (up @ down).reshape(weight.shape) * scale
        if param not in state.backups:
            state.backups[param] = param.detach().to("cpu", copy=True)
        param.data.copy_(weight.to(param.dtype))
