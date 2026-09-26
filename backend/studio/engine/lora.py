"""LoRAs: scan and classify files by their header, map their keys onto the loaded model, and
apply them.

Anima LoRAs are merged into the weights the way ComfyUI does (fp32 delta on the GPU, one cast
back): nothing per step, compile-friendly, and the text encoder is handled by the same code.
Originals are backed up to CPU the first time a weight is touched and every write starts from
the backup, so switching sets never accumulates rounding.

Wan LoRAs are not merged: the experts' weights are FP8, so merging would re-quantize (lossy, and
drifting with every switch) or need 27 GiB of backups. Each touched QuantLinear adds its terms
at run time instead (studio.engine.quant), two small matmuls per layer, switched instantly. A
Wan file targets the high-noise expert, the low-noise one, or both, by its name.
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
# Wan block modules in the original (ComfyUI) dotted spelling, kohya's underscored one, and
# diffusers' names. The kohya form differs from Anima's by what follows q/k/v/o: Anima says q_proj.
WAN = re.compile(
    r"^(?:diffusion_model\.blocks\.\d+\.(?:(?:self|cross)_attn\.[qkvo]\.|ffn\.\d)"
    r"|lora_unet_blocks_\d+_(?:(?:self|cross)_attn_[qkvo]\.|ffn_\d)"
    r"|transformer\.blocks\.\d+\.(?:attn[12]\.|ffn\.))"
)
BLOCK = re.compile(r"^(lora_unet_blocks_|diffusion_model\.blocks\.|transformer\.blocks\.)(\d+)([._])")
WAN_BLOCKS = 40
# Which expert a Wan file is for: `high` / `low` as a word, or an `_H` / `_L` suffix, in the file
# name (case-insensitive). The last occurrence counts.
EXPERT_WORD = re.compile(r"(?i)(?<![a-z])(high|low)(?=noise|[^a-z]|$)")
EXPERT_SUFFIX = re.compile(r"(?i)[_-]([hl])$")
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
    # Wan only: the expert it is for ("high" / "low", None: both), and the name it shares with
    # its partner (the high/low token replaced by "*"), None for a file meant for both.
    expert: str | None = None
    pair: str | None = None

    @property
    def selectable(self) -> bool:
        return self.reason is None


def classify(name: str, header: dict, meta: dict) -> LoraFile:
    keys = list(header)
    if any(WAN.match(k) for k in keys):
        return _classify_wan(name, header)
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


def _classify_wan(name: str, header: dict) -> LoraFile:
    keys = list(header)
    f = LoraFile(name, "wan", **dict(zip(("expert", "pair"), expert_of(name))))
    indices = {int(m.group(2)) for k in keys if (m := BLOCK.match(k))}
    f.blocks = len(indices)
    downs = [header[k]["shape"][0] for k in keys if PARTS.get(_suffix(k)) == "down"]
    f.rank = max(downs) if downs else None
    for marker, kind in UNSUPPORTED.items():
        if any(marker in k for k in keys):
            f.reason = f"{kind} is not supported"
            return f
    if not indices <= set(range(WAN_BLOCKS)):
        f.reason = f"transformer blocks {_span(indices)} (expected within 0–39 for Wan2.2 14B)"
    return f


def expert_of(name: str) -> tuple[str | None, str | None]:
    """(expert, pair name) from a Wan LoRA's file name: `x_high` and `x_low` pair as `x_*`."""
    folder, _, file = name.rpartition("/")
    stem = file.removesuffix(".safetensors")
    m = None
    for m in EXPERT_WORD.finditer(stem):
        pass
    if m is None:
        m = EXPERT_SUFFIX.search(stem)
    if m is None:
        return None, None
    expert = "high" if m.group(1).lower().startswith("h") else "low"
    pair = f"{stem[: m.start(1)]}*{stem[m.end(1) :]}.safetensors"
    return expert, f"{folder}/{pair}" if folder else pair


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
        if not info.selectable or info.family != "anima":
            raise LoraError(f"{p.name}: {info.reason or f'a {info.family} LoRA, not an Anima one'}")
        block_map = load_block_map(state.block_map_path) if info.blocks == 28 else None
        groups, unmatched = _groups(header)
        targets = {}
        for module, parts in groups.items():
            target = state.keys.get(remap(module, block_map))
            if target is None or not {"up", "down"} <= parts.keys():
                unmatched.extend(parts.values())
            else:
                targets[module] = target
        _refuse_unmatched(p.name, unmatched)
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


def _groups(header: dict) -> tuple[dict[str, dict[str, str]], list[str]]:
    """Module -> {down, up, alpha: key}, and the keys that are none of those."""
    groups: dict[str, dict[str, str]] = {}
    unmatched = []
    for key in header:
        part = PARTS.get(_suffix(key))
        if part is None:
            unmatched.append(key)
            continue
        groups.setdefault(key[: -len(_suffix(key))], {})[part] = key
    return groups, unmatched


def _refuse_unmatched(name: str, unmatched: list[str]) -> None:
    if unmatched:
        shown = ", ".join(sorted(unmatched)[:5])
        raise LoraError(f"{name}: {len(unmatched)} keys match no module ({shown}{', …' if len(unmatched) > 5 else ''})")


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


# --- Wan: runtime terms on the experts' QuantLinears -----------------------------------------

# diffusers name -> original (ComfyUI) spelling, for the block linears; applied in this order.
WAN_RENAME = (
    ("attn1.to_out.0", "self_attn.o"),
    ("attn2.to_out.0", "cross_attn.o"),
    ("attn1.to_", "self_attn."),
    ("attn2.to_", "cross_attn."),
    ("ffn.net.0.proj", "ffn.0"),
    ("ffn.net.2", "ffn.2"),
)


def wan_key_map(expert) -> dict[str, Any]:
    """LoRA module name (ComfyUI dotted, kohya, diffusers spellings) -> the expert's QuantLinear."""
    from studio.engine.quant import QuantLinear

    out = {}
    for name, mod in expert.named_modules():
        if isinstance(mod, QuantLinear):
            orig = name
            for new, old in WAN_RENAME:
                orig = orig.replace(new, old)
            for key in (f"diffusion_model.{orig}", f"lora_unet_{orig.replace('.', '_')}", f"transformer.{name}"):
                out[key] = mod
    return out


@dataclass
class WanPatch:
    """One LoRA file on one expert."""

    path: Path
    name: str
    strength: float


def wan_apply(expert, patches: list[WanPatch]) -> None:
    """Make the expert's runtime LoRA terms exactly these. Every file is read and checked before
    any layer changes, so a refused LoRA leaves the previous set in place."""
    import torch
    from safetensors import safe_open

    want = tuple((str(p.path), p.strength, p.path.stat().st_mtime_ns) for p in patches)
    if getattr(expert, "studio_loras", ()) == want:
        return
    if getattr(expert, "studio_lora_keys", None) is None:
        expert.studio_lora_keys = wan_key_map(expert)
    keys = expert.studio_lora_keys
    terms: dict[int, list] = {}
    for p in patches:
        header, _ = read_header(p.path)
        info = classify(p.name, header, {})
        if not info.selectable or info.family != "wan":
            raise LoraError(f"{p.name}: {info.reason or f'a {info.family} LoRA, not a Wan one'}")
        groups, unmatched = _groups(header)
        targets = {}
        for module, parts in groups.items():
            if module in keys and {"up", "down"} <= parts.keys():
                targets[module] = keys[module]
            else:
                unmatched.extend(parts.values())
        _refuse_unmatched(p.name, unmatched)
        with safe_open(p.path, framework="pt", device="cpu") as f:
            for module, target in targets.items():
                parts = groups[module]
                down, up = f.get_tensor(parts["down"]), f.get_tensor(parts["up"])
                rank = down.shape[0]
                if down.shape != (rank, target.in_features) or up.shape != (target.out_features, rank):
                    raise LoraError(
                        f"{p.name}: {module} is {tuple(up.shape)} × {tuple(down.shape)}, the layer "
                        f"is {target.out_features} × {target.in_features} (a LoRA for another Wan model?)"
                    )
                alpha = f.get_tensor(parts["alpha"]).item() if "alpha" in parts else rank
                terms.setdefault(id(target), []).append(
                    (down.to(torch.bfloat16), up.to(torch.bfloat16), p.strength * alpha / rank)
                )
    for mod in {id(m): m for m in keys.values()}.values():
        mod.loras = terms.get(id(mod), [])
    expert.studio_loras = want
