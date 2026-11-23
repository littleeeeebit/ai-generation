"""Quantized linear layers in ComfyUI's layouts, and runtime LoRA terms on them.

Two storage formats, both computed in the activation dtype:
- FP8 with one scale per tensor (Wan, umT5). Ampere has no FP8 math, so every forward dequantizes
  W = weight · scale and runs F.linear. The scale is kept as a Python float so the multiply runs
  in float32 and rounds once.
- INT8 with one float32 scale per row, optionally ConvRot-rotated (MiniMax H3 and its Qwen3-VL
  encoder, MOSS, Anima's block linears with STUDIO_ANIMA_INT8): the file holds q = round(W H / s), H a normalised regular Hadamard applied per group
  of `convrot` input features. Two ways to run it, picked by INT8_MATMUL: dequantize
  (W = (q · s) Hᵀ per call, then F.linear), or rotate the input the same way, quantize it per row
  and multiply in INT8 (torch._int_mm), which Ampere has tensor cores for.

Two spellings of the FP8 layout reach this module:
- `<layer>.comfy_quant` (JSON bytes, `{"format": "float8_e4m3fn"}`) with `<layer>.weight_scale`:
  the DaSiWa Wan experts; INT8 comes in the same spelling;
- `<layer>.scale_weight` beside a top-level `scaled_fp8` marker: ComfyUI's older scaled-FP8 files
  (umT5).
Eager FP8 dequantization was measured against nothing faster on this card: comfy-kitchen's FP8
path needs FP8 matmuls (sm_89+), and compile cannot fuse more than the cast (phase 8 Outcome).
"""

import json

import torch
import torch.nn.functional as F
from torch import nn

try:  # comfy-kitchen (Apache-2.0): ComfyUI's fused INT8 ConvRot kernels; the eager path otherwise
    import comfy_kitchen as ck
except ImportError:
    ck = None

FP8, INT8 = "float8_e4m3fn", "int8_tensorwise"
FORMATS = {FP8: torch.float8_e4m3fn, INT8: torch.int8}
# The per-layer keys that describe quantization rather than hold weights.
QUANT_SUFFIXES = (".comfy_quant", ".weight_scale", ".scale_weight")
# INT8 layers: False dequantizes per call, True runs the INT8 matmul. On: H3 steps 16.8 → 12.7 s,
# the clip the same to the eye, though each layer is ~1 % off (user choice, phase 9 Outcome).
INT8_MATMUL = True
# Rows handled at once where float32 intermediates would otherwise span a whole layer.
ROWS = 4096


class QuantError(ValueError):
    pass


def _config(tensors, prefix: str) -> dict | None:
    if f"{prefix}comfy_quant" in tensors:
        return json.loads(bytes(tensors[f"{prefix}comfy_quant"].tolist()).decode())
    if f"{prefix}scale_weight" in tensors:
        return {"format": FP8}  # the only dtype ComfyUI's scaled_fp8 files carry
    if f"{prefix}weight_scale" in tensors:
        raise QuantError(f"{prefix.rstrip('.')}: a weight_scale without its comfy_quant format")
    return None


def layer_format(tensors, prefix: str) -> str | None:
    """The quantization format of the layer at `prefix` (ending in '.'), None when it is stored
    plain. `tensors` maps names to tensors (anything with the file's keys). Refuses a format this
    module does not implement, by name."""
    config = _config(tensors, prefix)
    if config is None:
        return None
    fmt = config.get("format")
    if fmt not in FORMATS:
        raise QuantError(f"{prefix.rstrip('.')}: quantization format {fmt!r} is not implemented (known: {', '.join(FORMATS)})")
    return fmt


def convrot_group(tensors, prefix: str) -> int:
    """The ConvRot group size of a quantized layer, 0 when it is not rotated."""
    config = _config(tensors, prefix) or {}
    return int(config.get("convrot_groupsize", 256)) if config.get("convrot") else 0


def layer_scale(tensors, prefix: str) -> float | torch.Tensor:
    """FP8: one float. INT8: a float32 (rows, 1) tensor; a single scale comes as (1, 1)."""
    key = f"{prefix}weight_scale" if f"{prefix}weight_scale" in tensors else f"{prefix}scale_weight"
    if layer_format(tensors, prefix) == INT8:
        # A copy: safetensors' tensor may view the file's mapping, and one view kept alive holds
        # the whole mapping (19.5 GiB for H3) resident.
        return tensors[key].to(torch.float32, copy=True).reshape(-1, 1)
    return float(tensors[key].float().item())


_HADAMARD: dict = {}


def hadamard(size: int, device=None) -> torch.Tensor:
    """The normalised regular Hadamard ConvRot uses: Kronecker powers of the 4×4 regular matrix,
    / √size (comfy-kitchen `_build_hadamard`, Apache-2.0). Symmetric and orthogonal: H·H = I."""
    key = (size, str(device))
    if key not in _HADAMARD:
        if size < 4 or size & (size - 1) or (size.bit_length() - 1) % 2:
            raise QuantError(f"a ConvRot group must be a power of 4, got {size}")
        h4 = torch.tensor([[1, 1, 1, -1], [1, 1, -1, 1], [1, -1, 1, 1], [-1, 1, 1, 1]], dtype=torch.float32)
        h = h4
        while h.shape[0] < size:
            h = torch.kron(h, h4)
        _HADAMARD[key] = (h / size**0.5).to(device)
    return _HADAMARD[key]


def rotate(x: torch.Tensor, group: int) -> torch.Tensor:
    """x · H per group of `group` features along the last dimension, in x's dtype."""
    shape = x.shape
    return (x.reshape(-1, shape[-1] // group, group) @ hadamard(group, x.device).to(x.dtype)).reshape(shape)


def kitchen_problem() -> str | None:
    """Why kitchen's CUDA INT8 kernel cannot run here, None when it can. Without it QuantLinear
    silently takes the eager path, several times slower."""
    if ck is None:
        return "comfy-kitchen is not installed (`python -m pip install -r requirements.txt`)"
    cuda = ck.list_backends().get("cuda") or {}
    if not cuda.get("available") or "int8_linear" not in cuda.get("capabilities", ()):
        return f"comfy-kitchen's CUDA backend cannot run int8_linear ({cuda.get('unavailable_reason') or 'no CUDA backend'})"
    return None


@torch.library.custom_op("studio::int8_linear", mutates_args=())
def int8_linear(x: torch.Tensor, weight: torch.Tensor, scale: torch.Tensor, bias: torch.Tensor | None,
                convrot: int, input_act: str | None) -> torch.Tensor:
    """kitchen's fused INT8 linear as one opaque op. kitchen dispatches through a Python registry
    that logs, which torch.compile cannot trace: called directly, every layer breaks the graph."""
    return ck.int8_linear(x, weight, scale, bias, x.dtype, convrot=bool(convrot), convrot_groupsize=convrot or 256,
                          input_act=input_act)  # fmt: skip


@int8_linear.register_fake
def _(x, weight, scale, bias, convrot, input_act):
    return x.new_empty((*x.shape[:-1], weight.shape[0]))


def quantize_weight(w: torch.Tensor, group: int) -> tuple[torch.Tensor, torch.Tensor]:
    """What a ConvRot INT8 file holds for a weight (out, in): q = round(W H / s), s = each row's
    absmax of W H / 127, float32 (out, 1). `group` 0: no rotation."""
    wr = rotate(w.float(), group) if group else w.float()
    s = (wr.abs().amax(dim=1, keepdim=True) / 127).clamp(min=1e-12)
    return (wr / s).round_().clamp_(-128, 127).to(torch.int8), s


class QuantLinear(nn.Module):
    """A Linear whose weight is FP8 or INT8 with its scale. `loras` holds runtime LoRA terms
    (down A, up B, scale): y += scale · (x Aᵀ) Bᵀ, per layer, so the stored weights never change."""

    def __init__(self, in_features: int, out_features: int, bias: bool = True, fmt: str = FP8, convrot: int = 0):
        super().__init__()
        if convrot and in_features % convrot:
            raise QuantError(f"ConvRot group {convrot} does not divide {in_features} input features")
        self.in_features, self.out_features, self.format, self.convrot = in_features, out_features, fmt, convrot
        self.weight = nn.Parameter(torch.empty(out_features, in_features, dtype=FORMATS[fmt]), requires_grad=False)
        self.bias = nn.Parameter(torch.empty(out_features), requires_grad=False) if bias else None
        if fmt == INT8:
            # A buffer, so it moves with the weight (group offloading, .to); not a state_dict key.
            self.register_buffer("scale", torch.ones(out_features, 1), persistent=False)
        else:
            self.scale = 1.0
        # ponytail: Wan's and H3's LoRA factors live on the CPU and move per forward (~0.5 MB per layer); MOSS and Anima keep theirs on the GPU.
        self.loras: list[tuple[torch.Tensor, torch.Tensor, float]] = []

    def dequant(self, dtype: torch.dtype) -> torch.Tensor:
        if self.format != INT8:
            return self.weight.to(dtype).mul_(self.scale)
        out = torch.empty(self.weight.shape, dtype=dtype, device=self.weight.device)
        per_row = self.scale.shape[0] > 1
        for i in range(0, self.out_features, ROWS):  # float32 a chunk at a time, not a layer
            w = self.weight[i : i + ROWS].float() * (self.scale[i : i + ROWS] if per_row else self.scale)
            out[i : i + ROWS] = rotate(w, self.convrot) if self.convrot else w
        return out

    def forward(self, x: torch.Tensor, weight: torch.Tensor | None = None, input_act: str | None = None) -> torch.Tensor:
        """`weight`: this layer's `dequant(x.dtype)`, when the caller runs it over chunks of
        tokens and dequantizes once. `input_act="swiglu"`: x is [gate | up] and the layer reads
        silu(gate) · up, which kitchen folds into its quantizer, so the activated half-width
        tensor is never written out."""
        bias = None if self.bias is None else self.bias.to(x.dtype)
        if input_act is not None and not (self._kitchen(x) and not self.loras):
            gate, up = x.chunk(2, dim=-1)
            x, input_act = F.silu(gate).mul_(up), None
        if weight is not None:
            y = F.linear(x, weight, bias)
        elif self._kitchen(x):
            y = int8_linear(x, self.weight, self.scale, bias, self.convrot, input_act)
        elif self.format == INT8 and INT8_MATMUL:
            y = self._int8_linear(x, bias)
        else:
            y = F.linear(x, self.dequant(x.dtype), bias)
        for a, b, s in self.loras:
            a, b = a.to(x.device, x.dtype, non_blocking=True), b.to(x.device, x.dtype, non_blocking=True)
            # In place: `y + (x Aᵀ) Bᵀ · s` held three more outputs' worth (~0.5 GiB each for an
            # H3 clip), which pushed a 5 s H3 clip with a LoRA past the 10 GB card.
            y.view(-1, self.out_features).addmm_(x.reshape(-1, self.in_features) @ a.T, b.T, alpha=s)
        return y

    def _kitchen(self, x: torch.Tensor) -> bool:
        """kitchen's CUDA INT8 path: same math as `_int8_linear` (per-row activation scale, ConvRot
        group 256), fused, so none of its float32 chunk copies exist."""
        return ck is not None and INT8_MATMUL and self.format == INT8 and x.is_cuda and self.convrot in (0, 256)

    def _int8_linear(self, x: torch.Tensor, bias: torch.Tensor | None) -> torch.Tensor:
        """(x H) quantized per row, times qᵀ in INT8, rescaled by both scales: W = (q · s) Hᵀ, so
        x Wᵀ = (x H)(q · s)ᵀ. The INT32 product is rescaled a chunk of rows at a time."""
        x2 = x.reshape(-1, self.in_features)
        out = torch.empty(x2.shape[0], self.out_features, dtype=x.dtype, device=x.device)
        qt, s = self.weight.t(), self.scale.view(1, -1)
        for i in range(0, x2.shape[0], ROWS):
            xs = rotate(x2[i : i + ROWS], self.convrot) if self.convrot else x2[i : i + ROWS]
            xscale = (xs.abs().amax(dim=-1, keepdim=True).float() / 127.0).clamp(min=1e-30)
            xq = (xs.float() / xscale).round_().clamp_(-128, 127).to(torch.int8)
            n = xq.shape[0]
            if n <= 16:  # cuBLASLt's INT8 GEMM takes more than 16 rows
                xq = torch.cat([xq, xq.new_zeros(17 - n, xq.shape[1])])
            out[i : i + n] = torch._int_mm(xq, qt)[:n].float().mul_(xscale).mul_(s)
        if bias is not None:
            out += bias
        return out.reshape(*x.shape[:-1], self.out_features)

    def extra_repr(self) -> str:
        rot = f", convrot={self.convrot}" if self.convrot else ""
        return f"in_features={self.in_features}, out_features={self.out_features}, format={self.format}{rot}"


def open_projections(path):
    from safetensors import safe_open

    return safe_open(str(path), framework="pt", device="cpu", backend="pread")


def stream_projections(block, path, weights, open_checkpoint=open_projections):
    """Read only the active block's original projections and retain its scales and adapters."""
    forward = block.forward

    def streamed(*args, **kwargs):
        try:
            with open_checkpoint(path) as source:
                for layer, key in weights:
                    device = layer.scale.device if layer.format == INT8 else "cuda"
                    layer.weight = nn.Parameter(source.get_tensor(key).to(device), requires_grad=False)
            return forward(*args, **kwargs)
        finally:
            for layer, _ in weights:
                layer.weight = None

    block.forward = streamed


def quantize(model: nn.Module, formats: dict[str, tuple[str, int]]) -> list[str]:
    """Replace each nn.Linear whose `<name>.` prefix is in `formats` (prefix -> (format, ConvRot
    group)) with a QuantLinear of the same shape (on the meta device while the model is empty).
    Returns the replaced names."""
    replaced = []
    for name, mod in list(model.named_modules()):
        if isinstance(mod, nn.Linear) and f"{name}." in formats:
            fmt, group = formats[f"{name}."]
            parent, _, child = name.rpartition(".")
            with torch.device("meta"):
                q = QuantLinear(mod.in_features, mod.out_features, mod.bias is not None, fmt, group)
            setattr(model.get_submodule(parent) if parent else model, child, q)
            replaced.append(name)
    return replaced
