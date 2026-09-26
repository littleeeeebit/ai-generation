"""Quantized linear layers in ComfyUI's layouts, and runtime LoRA terms on them.

Stored FP8 (half the RAM and the transfer of bf16), computed in the activation dtype: Ampere has
no FP8 math, so every forward dequantizes W = weight · scale and runs F.linear. The scale is one
float32 per tensor, kept as a Python float so the multiply runs in float32 and rounds once.

Two spellings of the same layout reach this module:
- `<layer>.comfy_quant` (JSON bytes, `{"format": "float8_e4m3fn"}`) with `<layer>.weight_scale`:
  the DaSiWa Wan experts;
- `<layer>.scale_weight` beside a top-level `scaled_fp8` marker: ComfyUI's older scaled-FP8 files
  (umT5).
Eager dequantization was measured against nothing faster on this card: comfy-kitchen's FP8 path
needs FP8 matmuls (sm_89+), and compile cannot fuse more than the cast (phase 8 Outcome).
"""

import json

import torch
import torch.nn.functional as F
from torch import nn

FORMATS = {"float8_e4m3fn": torch.float8_e4m3fn}
# The per-layer keys that describe quantization rather than hold weights.
QUANT_SUFFIXES = (".comfy_quant", ".weight_scale", ".scale_weight")


class QuantError(ValueError):
    pass


def layer_format(tensors, prefix: str) -> str | None:
    """The quantization format of the layer at `prefix` (ending in '.'), None when it is stored
    plain. `tensors` maps names to tensors (anything with the file's keys). Refuses a format this
    module does not implement, by name."""
    if f"{prefix}comfy_quant" in tensors:
        raw = tensors[f"{prefix}comfy_quant"]
        fmt = json.loads(bytes(raw.tolist()).decode()).get("format")
    elif f"{prefix}scale_weight" in tensors:
        fmt = "float8_e4m3fn"  # the only dtype ComfyUI's scaled_fp8 files carry
    elif f"{prefix}weight_scale" in tensors:
        raise QuantError(f"{prefix.rstrip('.')}: a weight_scale without its comfy_quant format")
    else:
        return None
    if fmt not in FORMATS:
        raise QuantError(f"{prefix.rstrip('.')}: quantization format {fmt!r} is not implemented (known: {', '.join(FORMATS)})")
    return fmt


def layer_scale(tensors, prefix: str) -> float:
    key = f"{prefix}weight_scale" if f"{prefix}weight_scale" in tensors else f"{prefix}scale_weight"
    return float(tensors[key].float().item())


class QuantLinear(nn.Module):
    """A Linear whose weight is FP8 with one scale. `loras` holds runtime LoRA terms (down A,
    up B, scale): y += scale · (x Aᵀ) Bᵀ, per layer, so the FP8 weights never change."""

    def __init__(self, in_features: int, out_features: int, bias: bool = True, fmt: str = "float8_e4m3fn"):
        super().__init__()
        self.in_features, self.out_features, self.format = in_features, out_features, fmt
        self.weight = nn.Parameter(torch.empty(out_features, in_features, dtype=FORMATS[fmt]), requires_grad=False)
        self.bias = nn.Parameter(torch.empty(out_features), requires_grad=False) if bias else None
        self.scale = 1.0
        # ponytail: LoRA factors live on the CPU and move per forward (~0.5 MB per layer); keep them on the GPU if that ever shows in a profile.
        self.loras: list[tuple[torch.Tensor, torch.Tensor, float]] = []

    def dequant(self, dtype: torch.dtype) -> torch.Tensor:
        return self.weight.to(dtype).mul_(self.scale)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        bias = None if self.bias is None else self.bias.to(x.dtype)
        y = F.linear(x, self.dequant(x.dtype), bias)
        for a, b, s in self.loras:
            a, b = a.to(x.device, x.dtype, non_blocking=True), b.to(x.device, x.dtype, non_blocking=True)
            y = y + (x @ a.T) @ b.T * s
        return y

    def extra_repr(self) -> str:
        return f"in_features={self.in_features}, out_features={self.out_features}, format={self.format}"


def quantize(model: nn.Module, is_quantized) -> list[str]:
    """Replace each nn.Linear whose `<name>.` prefix `is_quantized` with a QuantLinear of the same
    shape (on the meta device while the model is empty). Returns the replaced names."""
    replaced = []
    for name, mod in list(model.named_modules()):
        if isinstance(mod, nn.Linear) and is_quantized(f"{name}."):
            parent, _, child = name.rpartition(".")
            with torch.device("meta"):
                q = QuantLinear(mod.in_features, mod.out_features, mod.bias is not None)
            setattr(model.get_submodule(parent) if parent else model, child, q)
            replaced.append(name)
    return replaced
