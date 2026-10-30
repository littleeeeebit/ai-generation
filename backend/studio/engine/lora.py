"""LoRAs: scan and classify files by their header, map their keys onto the loaded model, and
apply them.

Anima LoRAs are merged into the weights the way ComfyUI does (fp32 delta on the GPU, one cast
back): nothing per step, compile-friendly, and the text encoder is handled by the same code.
Originals are backed up to CPU the first time a weight is touched and every write starts from
the backup, so switching sets never accumulates rounding. With STUDIO_ANIMA_INT8 the
transformer's INT8 block linears take runtime terms instead (a merge would round the LoRA away);
everything else still merges.

Wan LoRAs are not merged: the experts' weights are FP8, so merging would re-quantize (lossy, and
drifting with every switch) or need 27 GiB of backups. Each touched QuantLinear adds its terms
at run time instead (studio.engine.quant), two small matmuls per layer, switched instantly. A
Wan file targets the high-noise expert, the low-noise one, or both, by its name.

H3 LoRAs do both: low-rank terms on the INT8 block linears run at run time, as Wan's; the BF16
token-refiner linears and the float32 AdaLN projections take their terms, and full deltas
(`diff` / `diff_b`), merged, with backups, as Anima's.
"""

import json
import re
import struct
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from studio.engine import timing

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
# MiniMax H3 modules in the ComfyUI dotted spelling (with or without `diffusion_model.`) and
# kohya's underscored one: the block linears, the AdaLN projections, the token refiner, the final layer.
H3 = re.compile(
    r"^(?:(?:diffusion_model\.)?(?:blocks\.\d+\.(?:attn\.(?:qkv|out)_proj|mlp\.fc[12]|adaln_proj\.linear)\."
    r"|token_refiner\.blocks\.\d+\.|final_layer\.)"
    r"|lora_unet_(?:blocks_\d+_(?:attn_(?:qkv|out)_proj|mlp_fc[12]|adaln_proj_linear)|token_refiner_|final_layer_))"
)
H3_BLOCK = re.compile(r"^(?:(?:diffusion_model\.)?blocks\.(\d+)\.|lora_unet_blocks_(\d+)_)")
H3_BLOCKS = 50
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
    ".diff": "diff",  # a full weight delta
    ".diff_b": "diff_b",  # a full bias delta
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
    family: str  # anima | wan | h3 | other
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
    if any(H3.match(k) for k in keys):  # before Anima: its kohya pattern matches H3 block keys too
        return _classify_h3(name, header)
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


def _classify_h3(name: str, header: dict) -> LoraFile:
    keys = list(header)
    f = LoraFile(name, "h3")
    indices = {int(m.group(1) or m.group(2)) for k in keys if (m := H3_BLOCK.match(k))}
    f.blocks = len(indices)
    downs = [header[k]["shape"][0] for k in keys if PARTS.get(_suffix(k)) == "down"]
    f.rank = max(downs) if downs else None
    f.has_te = any(k.startswith("lora_te") for k in keys)
    for marker, kind in UNSUPPORTED.items():
        if any(marker in k for k in keys):
            f.reason = f"{kind} is not supported"
            return f
    if f.has_te:
        f.reason = "text-encoder keys (lora_te_*): H3's encoder takes no LoRA"
    elif not indices <= set(range(H3_BLOCKS)):
        f.reason = f"transformer blocks {_span(indices)} (expected within 0–49 for MiniMax H3)"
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


def key_map(transformer, text_encoder, text_conditioner=None) -> dict[str, Any]:
    """LoRA module name (kohya and dotted spellings, in the model's own block numbering) -> Linear.
    The text conditioner is the original model's `llm_adapter` under the same names (diffusers'
    `_convert_non_diffusers_anima_lora_to_diffusers`); the official Turbo LoRA patches it."""
    import torch

    from studio.engine.quant import QuantLinear

    out = {}
    for name, mod in transformer.named_modules():
        if isinstance(mod, (torch.nn.Linear, QuantLinear)):  # QuantLinear: STUDIO_ANIMA_INT8's block linears
            orig = original_name(name)
            out[f"diffusion_model.{orig}"] = mod
            out[f"lora_unet_{orig.replace('.', '_')}"] = mod
    for name, mod in text_conditioner.named_modules() if text_conditioner is not None else ():
        if isinstance(mod, torch.nn.Linear):
            out[f"diffusion_model.llm_adapter.{name}"] = mod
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
    block_map_path: Path | None  # Anima only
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
    with timing.phase("LoRA merge"):
        try:
            if state.keys is None:
                state.keys = key_map(pipe.transformer, pipe.text_encoder, getattr(pipe, "text_conditioner", None))
            plan, terms = _plan(patches, state)
            _write(plan, state)
            _set_terms(state, terms)
            state.applied = want
        except BaseException:
            restore(state)
            raise


def restore(state: LoraState) -> None:
    for param, orig in state.backups.items():
        param.data.copy_(orig)
    _set_terms(state, {})
    state.applied = ()


def _set_terms(state: LoraState, terms: dict) -> None:
    """Each QuantLinear's runtime term: one per layer, every LoRA's factors stacked, downs as rows
    and ups as columns. The ups carry strength · alpha / rank, so a strength change is not a new
    constant for torch.compile to guard on."""
    import torch

    from studio.engine.quant import QuantLinear

    for mod in {id(m): m for m in (state.keys or {}).values() if isinstance(m, QuantLinear)}.values():
        got = terms.get(id(mod))
        if not got:
            mod.loras = []
            continue
        dev = mod.weight.device
        down = torch.cat([d.float() for d, _, _ in got]).to(dev, torch.bfloat16)
        up = torch.cat([u.float() * s for _, u, s in got], dim=1).to(dev, torch.bfloat16)
        mod.loras = [(down, up, 1.0)]


def _plan(patches: list[Patch], state: LoraState) -> tuple[dict, dict]:
    """(Parameter -> [(up, down, scale)] to merge, id(QuantLinear) -> [(down, up, scale)] to run),
    every LoRA read and checked before any weight changes."""
    from safetensors import safe_open

    from studio.engine.quant import QuantLinear

    plan: dict = {}
    terms: dict = {}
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
                if not isinstance(target, QuantLinear):
                    plan.setdefault(target.weight, []).append((up, down, strength * (alpha / rank)))
                    continue
                if down.shape != (rank, target.in_features) or up.shape != (target.out_features, rank):
                    raise LoraError(f"{p.name}: {module} is {tuple(up.shape)} × {tuple(down.shape)}, "
                                    f"the layer is {target.out_features} × {target.in_features}")  # fmt: skip
                terms.setdefault(id(target), []).append((down, up, strength * (alpha / rank)))
    return plan, terms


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
    strength * alpha/rank * (up @ down), cast once. Weights no longer patched go back to base.
    An entry with no `down` is a full delta, added as is. Weights kept on the CPU (H3's streamed
    blocks) are computed on the GPU and copied back."""
    import torch

    for param in [*plan, *(p for p in state.backups if p not in plan)]:
        if param not in plan:
            param.data.copy_(state.backups[param])
            continue
        dev = torch.device("cuda") if param.device.type == "cpu" and torch.cuda.is_available() else param.device
        weight = (state.backups.get(param, param.data)).to(dev, torch.float32, copy=True)
        for up, down, scale in plan[param]:
            if down is None:
                weight += up.to(dev, torch.float32).reshape(weight.shape) * scale
                continue
            up, down = (t.to(dev, torch.float32) for t in (up, down))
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


# --- H3: runtime terms on the INT8 blocks, merges elsewhere ------------------------------------


def h3_key_map(transformer) -> dict[str, Any]:
    """LoRA module name (ComfyUI dotted with and without `diffusion_model.`, kohya) -> Linear."""
    import torch

    from studio.engine import h3
    from studio.engine.quant import QuantLinear

    out = {}
    for name, mod in transformer.named_modules():
        if isinstance(mod, (torch.nn.Linear, QuantLinear)):
            orig = h3.to_file(name)
            for key in (f"diffusion_model.{orig}", orig, f"lora_unet_{orig.replace('.', '_')}"):
                out[key] = mod
    return out


@dataclass
class H3Patch:
    path: Path
    name: str
    strength: float


def h3_targets(name: str, header: dict, keys: dict) -> dict[str, Any]:
    """Module -> its layer, for every module the file touches; refuses the file, naming the keys,
    when anything is not an H3 layer, or neither a low-rank pair nor a full delta."""
    info = classify(name, header, {})
    if not info.selectable or info.family != "h3":
        raise LoraError(f"{name}: {info.reason or f'a {info.family} LoRA, not an H3 one'}")
    groups, unmatched = _groups(header)
    targets = {}
    for module, parts in groups.items():
        target = keys.get(module)
        if target is None or not ({"up", "down"} <= parts.keys() or parts.keys() & {"diff", "diff_b"}):
            unmatched.extend(parts.values())
        else:
            targets[module] = target
    _refuse_unmatched(name, unmatched)
    return targets


def h3_apply(transformer, state: LoraState, patches: list[H3Patch]) -> None:
    """Make the transformer equal base + exactly these LoRAs: runtime terms on its QuantLinears,
    merges (from backups) on everything else. Every file is read and checked first; a failure
    leaves no LoRA applied."""
    import torch
    from safetensors import safe_open

    from studio.engine.quant import QuantLinear

    want = tuple((str(p.path), p.strength, p.path.stat().st_mtime_ns) for p in patches)
    if want == state.applied:
        return
    if state.keys is None:
        state.keys = h3_key_map(transformer)
    quantized = {id(m): m for m in state.keys.values() if isinstance(m, QuantLinear)}
    try:
        terms: dict[int, list] = {}
        plan: dict = {}
        for p in patches:
            header, _ = read_header(p.path)
            groups, _ = _groups(header)
            with safe_open(p.path, framework="pt", device="cpu") as f:
                for module, target in h3_targets(p.name, header, state.keys).items():
                    parts = groups[module]
                    out_f, in_f = target.out_features, target.in_features
                    if "down" in parts:
                        down, up = f.get_tensor(parts["down"]), f.get_tensor(parts["up"])
                        rank = down.shape[0]
                        if down.shape != (rank, in_f) or up.shape != (out_f, rank):
                            raise LoraError(
                                f"{p.name}: {module} is {tuple(up.shape)} × {tuple(down.shape)}, "
                                f"the layer is {out_f} × {in_f}"
                            )
                        alpha = f.get_tensor(parts["alpha"]).item() if "alpha" in parts else rank
                        scale = p.strength * alpha / rank
                        if id(target) in quantized:
                            terms.setdefault(id(target), []).append(
                                (down.to(torch.bfloat16), up.to(torch.bfloat16), scale)
                            )
                        else:
                            plan.setdefault(target.weight, []).append((up, down, scale))
                    for part, param in (("diff", target.weight), ("diff_b", target.bias)):
                        if part not in parts:
                            continue
                        if id(target) in quantized:
                            raise LoraError(f"{p.name}: {module} is INT8; a full delta cannot be merged into it")
                        delta = f.get_tensor(parts[part])
                        if param is None or tuple(delta.shape) != tuple(param.shape):
                            raise LoraError(f"{p.name}: {module}.{part} is {tuple(delta.shape)}, not the layer's shape")
                        plan.setdefault(param, []).append((delta, None, p.strength))
        _write(plan, state)
        for mod in quantized.values():
            mod.loras = terms.get(id(mod), [])
        state.applied = want
    except BaseException:
        restore(state)
        for mod in quantized.values():
            mod.loras = []
        raise


# --- MOSS: runtime terms on the INT8 block projections -----------------------------------------


def moss_key_map(transformer) -> dict[str, Any]:
    """LoRA module name (ComfyUI's `diffusion_model.` spelling, as ai-toolkit saves MOSS LoRAs)
    -> the transformer's QuantLinear. q, k and v name their rows of the fused `proj.qkv`."""
    from studio.engine.quant import QuantLinear

    out = {}
    for name, mod in transformer.named_modules():
        if isinstance(mod, QuantLinear):
            out[f"diffusion_model.{name}"] = mod
            if name.endswith(".proj.qkv"):
                for part in "qkv":
                    out[f"diffusion_model.{name[:-3]}{part}"] = mod
    return out


@dataclass
class MossPatch:
    path: Path
    name: str
    strength: float


def moss_targets(name: str, header: dict, keys: dict) -> tuple[dict, dict]:
    """(module -> its parts, for the unfused layers; `...proj` -> {q, k, v: parts}, for the fused
    qkv). Refuses the file, naming the keys, when any key reaches no layer as a low-rank pair (a
    full `diff` / `diff_b` delta included: an INT8 layer cannot take one), or a fused layer gets
    fewer than all three of q, k and v."""
    groups, unmatched = _groups(header)
    targets, fused = {}, {}
    for module, parts in groups.items():
        extra = [key for role, key in parts.items() if role not in ("up", "down", "alpha")]
        if extra:
            unmatched.extend(extra)
        elif module not in keys or not {"up", "down"} <= parts.keys():
            unmatched.extend(parts.values())
        elif module.endswith((".proj.q", ".proj.k", ".proj.v")):
            fused.setdefault(module[:-2], {})[module[-1]] = parts
        else:
            targets[module] = parts
    for got in fused.values():
        if set(got) != set("qkv"):
            unmatched.extend(v for parts in got.values() for v in parts.values())
    _refuse_unmatched(name, unmatched)
    return targets, {base: got for base, got in fused.items() if set(got) == set("qkv")}


@timing.phase("LoRA merge")
def moss_apply(transformer, patches: list[MossPatch]) -> None:
    """Make the transformer's runtime LoRA terms exactly these (none: the stock model). A LoRA's
    q, k and v pairs become one term on the fused qkv, exactly: downs stacked, ups block-diagonal
    with each one's alpha / rank in it. Every key must reach a layer, or the file is refused,
    naming the keys, before any layer changes. The factors stay on the layer's device."""
    import torch
    from safetensors import safe_open

    want = tuple((str(p.path), p.strength, p.path.stat().st_mtime_ns) for p in patches)
    if getattr(transformer, "studio_loras", ()) == want:
        return
    if getattr(transformer, "studio_lora_keys", None) is None:
        transformer.studio_lora_keys = moss_key_map(transformer)
    keys = transformer.studio_lora_keys
    terms: dict[int, list] = {}
    for p in patches:
        header, _ = read_header(p.path)
        targets, fused = moss_targets(p.name, header, keys)
        with safe_open(p.path, framework="pt", device="cpu") as f:

            def pair(module, parts, out_f, in_f):
                down, up = f.get_tensor(parts["down"]).float(), f.get_tensor(parts["up"]).float()
                rank = down.shape[0]
                if down.shape != (rank, in_f) or up.shape != (out_f, rank):
                    raise LoraError(f"{p.name}: {module} is {tuple(up.shape)} × {tuple(down.shape)}, the layer is {out_f} × {in_f}")
                alpha = f.get_tensor(parts["alpha"]).item() if "alpha" in parts else rank
                return down, up * (alpha / rank)

            for module, parts in targets.items():
                target = keys[module]
                down, up = pair(module, parts, target.out_features, target.in_features)
                terms.setdefault(id(target), []).append((down, up, p.strength))
            for base, got in fused.items():
                target = keys[f"{base}.qkv"]
                downs, ups = zip(*(pair(f"{base}.{n}", got[n], target.out_features // 3, target.in_features) for n in "qkv"))
                terms.setdefault(id(target), []).append((torch.cat(downs), torch.block_diag(*ups), p.strength))
    for mod in {id(m): m for m in keys.values()}.values():
        dev = mod.weight.device
        mod.loras = [(a.to(dev, torch.bfloat16), b.to(dev, torch.bfloat16), s) for a, b, s in terms.get(id(mod), [])]
    transformer.studio_loras = want
