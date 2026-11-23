"""MiniMax H3 from the DaSiWa Hybrid v2 INT8 checkpoint, with the official VAEs and configs and
Comfy-Org's INT8 Qwen3-VL-32B encoder cut at layer 50.

The transformer is diffusers' MiniMaxH3Transformer3DModel with four changes for this checkpoint:
- names: the ComfyUI layout (`blocks.i.attn.qkv_proj`, `mlp.fc1`, `final_layer.*`) maps onto the
  diffusers one by the table in RENAME, checked both ways against the model's own keys;
- curve form: the checkpoint is "curve-form pruned". A table `adaln_t_table` [1025, 8] replaces the
  time embedder, and every AdaLN projection reads an 8-wide point on that curve, with no SiLU, in
  float32 (ComfyUI's comfy/ldm/minimax/model.py, `use_adaln_curves`);
- the feed-forward is ComfyUI's order, `fc1` = [gate; up] and silu(gate)·up, where diffusers'
  SwiGLU reads [up; gate]; it runs over token chunks, so the 28 672-wide intermediate stays small;
- attention projects q, k, v over token chunks into preallocated tensors; the attention itself runs
  whole through the selected backend (sage).

The INT8 ConvRot linears are studio.engine.quant QuantLinears. The pinned path keeps the
transformer in a host arena. The unpinned path reads each block's INT8 projections during its
forward. Both use diffusers' group offloading.

The encoder is never resident: for each job a meta-device Qwen3VLModel is built with 50 decoder
layers and no final norm, and each layer (and the vision tower) is read from the checkpoint onto
the GPU just before it runs and freed after. Its output is the hidden state after layer 50, what
H3 conditions on.
"""

import json
import logging
import math
import os
import time
from dataclasses import dataclass
from pathlib import Path
from types import MethodType
from typing import Any

import torch
import torch.nn.functional as F
from torch import nn

from studio.engine import quant
from studio.engine.lora import LoraState
from studio.engine.wan import fill, on_gpu

log = logging.getLogger(__name__)

H3 = "minimax-h3"
# What the group holds in system RAM: the INT8 transformer (19.6 GiB), the video VAE in fp16
# (4.9 GiB) and the audio VAE in float32 (0.6 GiB). LoRA backups are counted on top by the registry.
H3_RAM_GB = 25.0

CHECKPOINT = "DasiwaMinimaxH3_dasiwaHybridV2_int8.safetensors"
TURBO = "minimax_h3_fl2va_bf16_turbo_multistep_fro099_r48_pruned.safetensors"
ENCODER = "text_encoders/qwen3vl_32b_minimax_h3_int8_convrot.safetensors"

# diffusers' MiniMaxH3ModularPipeline constants.
FPS = 24
AUDIO_CHANNELS = 2
VIDEO_TAG, TEXT_TAG, AUDIO_TAG = 0, 1, 2
MODALITIES = 3  # the AdaLN table holds one row per (timestep, tag)
PIXEL_MEAN, PIXEL_STD = (0.485, 0.456, 0.406), (0.229, 0.224, 0.225)
ENCODE_SEED = 42  # the VAE posterior of a condition is sampled under its own seed
COND_T = 0.999  # conditioning rows sit at this timestep for the whole run
ENCODER_LAYER = 50
CANVAS_MULTIPLE = 32
CANVAS_MAX_PIXELS = 768 * 1344  # the pipeline config's canvas_max_pixels
# Tokens per chunk for the attention projections. Each chunk's qkv output, q/k norms and float32
# rotary temporaries peak together: 16 384 held ~2.2 GiB of them at 0.4 MP × 5 s, the largest
# share of the sampling peak (memory snapshot, phase 9); 4 096 holds a quarter, at no cost with
# the INT8 matmul, which has no per-call dequantization to amortize.
CHUNK = 4096

# Checkpoint (ComfyUI) spelling <-> diffusers spelling, as substrings of "." + key + ".". Each pair
# is unambiguous both ways, so the same table names a model key after the file and back.
RENAME = (
    (".token_refiner.blocks.", ".token_refiner.refiner_blocks."),
    (".blocks.", ".transformer_blocks."),
    (".attn.qkv_proj.", ".attn.to_qkv."),
    (".attn.out_proj.", ".attn.to_out.0."),
    (".attn.q_norm.", ".attn.norm_q."),
    (".attn.k_norm.", ".attn.norm_k."),
    (".mlp.fc1.", ".ff.net.0.proj."),
    (".mlp.fc2.", ".ff.net.2."),
    (".video_patch_proj.", ".proj_in."),
    (".audio_patch_proj.", ".audio_proj_in."),
    (".condition_proj.", ".context_embedder."),
    (".final_layer.norm.", ".norm_out.norm."),
    (".final_layer.adaln_proj.linear.", ".norm_out.linear."),
    (".final_layer.video_out.", ".proj_out."),
    (".final_layer.audio_out.", ".audio_proj_out."),
    (".adaln_t_table.", ".time_embedder.table."),
)
COMPUTED = ("rope.inv_freq",)  # in the file, computed by the model; checked, not loaded
KEEP_FP32 = ("proj_in", "audio_proj_in", "proj_out", "audio_proj_out", "time_embedder", "adaln_proj", "norm_out")


class H3LoadError(RuntimeError):
    pass


def to_model(file_key: str) -> str:
    key = f".{file_key}."
    for old, new in RENAME:
        key = key.replace(old, new)
    return key[1:-1]


def to_file(model_key: str) -> str:
    key = f".{model_key}."
    for old, new in reversed(RENAME):
        key = key.replace(new, old)
    return key[1:-1]


def _listed(what: str, keys) -> str:
    keys = sorted(keys)
    return f"{len(keys)} {what} ({', '.join(keys[:8])}{', …' if len(keys) > 8 else ''})"


# --- the transformer ----------------------------------------------------------------------------


class CurveTime(nn.Module):
    """The curve-form time embedding: a point on the table's piecewise-linear curve per timestep."""

    def __init__(self, rows: int, dim: int):
        super().__init__()
        self.register_buffer("table", torch.empty(rows, dim, dtype=torch.float32))

    def forward(self, t: torch.Tensor) -> torch.Tensor:
        n = self.table.shape[0]
        pos = t.float().clamp(0.0, 1.0) * (n - 1)
        i0 = pos.floor().long().clamp(max=n - 2)  # t = 1 stays on the last interval
        return torch.lerp(self.table[i0], self.table[i0 + 1], (pos - i0).unsqueeze(1))


def _weight(layer, dtype):
    """A QuantLinear's weight dequantized once for a run over chunks; None for anything else."""
    if isinstance(layer, quant.QuantLinear) and not (layer.format == quant.INT8 and quant.INT8_MATMUL):
        return layer.dequant(dtype)
    return None


def _linear(layer, x, weight):
    return layer(x) if weight is None else layer(x, weight)


def _chunked(layer, x: torch.Tensor, out_features: int) -> torch.Tensor:
    out = x.new_empty(*x.shape[:-1], out_features)
    w = _weight(layer, x.dtype)
    for i in range(0, x.shape[1], CHUNK):
        out[:, i : i + CHUNK] = _linear(layer, x[:, i : i + CHUNK], w)
    return out


def _ff_forward(self, x: torch.Tensor) -> torch.Tensor:
    """fc2(silu(gate) · up) with fc1 = [gate; up] (ComfyUI's order), written back into x (every
    caller passes a fresh normed tensor). Chunks of rows sized so fc1's 2×ffn-wide output is one
    hidden-size buffer (Wan2GP's rule), and the SwiGLU rides in fc2's INT8 quantizer when kitchen
    is there."""
    fc1, fc2 = self.net[0].proj, self.net[2]
    w1, w2 = _weight(fc1, x.dtype), _weight(fc2, x.dtype)
    rows = x.view(-1, x.shape[-1])
    step = max(1024, rows.shape[0] * rows.shape[1] // fc1.out_features)
    for i in range(0, rows.shape[0], step):
        h = _linear(fc1, rows[i : i + step], w1)
        fused = isinstance(fc2, quant.QuantLinear) and w2 is None
        rows[i : i + step] = fc2(h, input_act="swiglu") if fused else _linear(fc2, _swiglu(h), w2)
        del h
    return x


def _swiglu(h: torch.Tensor) -> torch.Tensor:
    gate, up = h.chunk(2, dim=-1)
    return F.silu(gate).mul_(up)


def _runs(index: torch.Tensor) -> list[tuple[int, int, int]]:
    """The packed sequence as runs of rows sharing one table row: [(start, stop, row)]. The
    layout keeps each modality and noise level contiguous, so there are only a handful."""
    cuts = (torch.nonzero(index[1:] != index[:-1]).flatten() + 1).tolist()
    bounds = [0, *cuts, index.numel()]
    return list(zip(bounds[:-1], bounds[1:], index[bounds[:-1]].tolist()))


def _plan_runs(runs: dict):
    """A forward pre-hook filling `runs` once per forward, for every block and norm_out: the
    AdaLN rows (diffusers' `timestep_indices · 3 + token_tags`) and the timestep rows."""

    def hook(module, args, kwargs):
        t = kwargs["timestep_indices"]
        runs["adaln"], runs["time"] = _runs(t * MODALITIES + kwargs["token_tags"]), _runs(t)

    return hook


def _block_forward(self, hidden_states, temb, adaln_indices, rotary_emb, attention_mask=None):
    """diffusers' block with ComfyUI's memory layout: the AdaLN modulation and both gated
    residuals in place per run of rows (no full-size `index_select` copies of scale, shift and
    gate), and the normed input handed to attention in a list so it dies right after the qkv
    projection. Same math as diffusers'."""
    shift_msa, scale_msa, gate_msa, shift_mlp, scale_mlp, gate_mlp = self.adaln_proj(temb)
    segments = self.studio_runs["adaln"]
    x = hidden_states[0]
    h = [_modulate(self.norm1(hidden_states), shift_msa, scale_msa, segments)]
    out = self.attn.processor(self.attn, h, rotary_emb, attention_mask)
    _gate_add(x, out[0], gate_msa, segments)
    del out
    h = _modulate(self.norm2(hidden_states), shift_mlp, scale_mlp, segments)
    _gate_add(x, self.ff(h)[0], gate_mlp, segments)
    return hidden_states


def _modulate(h, shift, scale, segments):
    rows = h[0]
    for a, b, r in segments:
        rows[a:b].mul_(1.0 + scale[r]).add_(shift[r])
    return h


def _gate_add(x, out, gate, segments):
    for a, b, r in segments:
        x[a:b].addcmul_(out[a:b], gate[r])


def _adaln_forward(self, temb: torch.Tensor):
    """The block modulation from a curve point: float32, no SiLU, cast to the stream's bf16."""
    x = self.linear(temb.float()).view(-1, 6 * self.hidden_size)
    return x.to(torch.bfloat16).chunk(6, dim=-1)


def _norm_out_forward(self, hidden_states, temb, timestep_indices):
    """float32 like diffusers', written run by run into one buffer, without float32 copies of
    scale and shift for every row."""
    shift, scale = self.linear(temb.float()).chunk(2, dim=-1)
    out = hidden_states.new_empty(hidden_states.shape, dtype=torch.float32)
    for a, b, r in self.studio_runs["time"]:
        out[:, a:b] = self.norm(hidden_states[:, a:b]).float().mul_(1.0 + scale[r]).add_(shift[r])
    return out


def _processor_class():
    from diffusers.models.attention_dispatch import dispatch_attention_fn
    from diffusers.models.transformers.transformer_minimax_h3 import MiniMaxH3AttnProcessor, _apply_rotary_emb

    class ChunkedProcessor(MiniMaxH3AttnProcessor):
        """The stock processor with the projections, norms and rotary run over token chunks. A
        block passes its normed input in a one-item list, emptied here, so the input is freed
        once q, k and v exist (Wan2GP's hand-off)."""

        def __call__(self, attn, hidden_states, rotary_emb=None, attention_mask=None):
            if isinstance(hidden_states, list):
                hidden_states = hidden_states.pop()
            b, s, dim = hidden_states.shape
            dtype = hidden_states.dtype
            heads, d = attn.heads, attn.head_dim
            q, k, v = (hidden_states.new_empty(b, s, heads, d) for _ in range(3))
            w = _weight(attn.to_qkv, hidden_states.dtype)
            for i in range(0, s, CHUNK):
                sl = slice(i, i + CHUNK)
                qc, kc, vc = _linear(attn.to_qkv, hidden_states[:, sl], w).unflatten(-1, (3, heads, d)).unbind(2)
                qc, kc = attn.norm_q(qc), attn.norm_k(kc)
                if rotary_emb is not None:
                    cos, sin = rotary_emb[0][sl], rotary_emb[1][sl]
                    qc, kc = _apply_rotary_emb(qc, cos, sin), _apply_rotary_emb(kc, cos, sin)
                q[:, sl], k[:, sl], v[:, sl] = qc, kc, vc
            del w, hidden_states, qc, kc, vc
            if s > 40000:
                # Each head attends independently. Reuse Q for the result to bound the attention workspace.
                for start in range(0, heads, 7):
                    part = slice(start, start + 7)
                    q[:, :, part] = dispatch_attention_fn(
                        q[:, :, part].contiguous(), k[:, :, part].contiguous(), v[:, :, part].contiguous(),
                        attn_mask=attention_mask, dropout_p=0.0, is_causal=False,
                        backend=self._attention_backend, parallel_config=self._parallel_config,
                    )
                del k, v
                return _chunked(attn.to_out[0], q.flatten(2, 3), dim)
            out = dispatch_attention_fn(
                q, k, v, attn_mask=attention_mask, dropout_p=0.0, is_causal=False,
                backend=self._attention_backend, parallel_config=self._parallel_config,
            )  # fmt: skip
            del q, k, v
            return _chunked(attn.to_out[0], out.flatten(2, 3).to(dtype), dim)

    return ChunkedProcessor


def build_transformer(config: dict, curve: tuple[int, int]):
    """The empty (meta) model for this checkpoint: fused qkv, the curve time table of `curve`
    (rows, width), and the patched forwards."""
    from accelerate import init_empty_weights
    from diffusers import MiniMaxH3Transformer3DModel
    from diffusers.models.attention import FeedForward

    config = {k: v for k, v in config.items() if not k.startswith("_")}
    config["patch_size"] = tuple(config["patch_size"])
    config["time_embed_dim"] = curve[1]  # every AdaLN projection reads the curve point
    with init_empty_weights():  # parameters on meta; the rope's computed buffer stays real
        model = MiniMaxH3Transformer3DModel(**config)
    processor = _processor_class()
    with torch.device("meta"):
        model.time_proj = nn.Identity()
        model.time_embedder = CurveTime(*curve)
        for mod in model.modules():
            if hasattr(mod, "to_q") and hasattr(mod, "fused_projections"):
                mod.to_qkv = nn.Linear(mod.to_q.in_features, 3 * mod.inner_dim, bias=False)
                del mod.to_q, mod.to_k, mod.to_v
                mod.fused_projections = True
                mod.set_processor(processor())
            elif isinstance(mod, FeedForward):
                mod.forward = MethodType(_ff_forward, mod)
    runs: dict = {}
    model.register_forward_pre_hook(_plan_runs(runs), with_kwargs=True)
    # The float32 patch projections hand back the stream's bf16 at once: diffusers casts them when
    # packing anyway, but its forward keeps the float32 result alive to the end (312 MiB at 5 s).
    for proj in (model.proj_in, model.audio_proj_in):
        proj.register_forward_hook(lambda module, args, out: out.to(torch.bfloat16))
    for block in model.transformer_blocks:
        block.adaln_proj.forward = MethodType(_adaln_forward, block.adaln_proj)
        block.forward = MethodType(_block_forward, block)
        block.studio_runs = runs
    model.norm_out.forward = MethodType(_norm_out_forward, model.norm_out)
    model.norm_out.studio_runs = runs
    return model


def transformer_names(header: dict, model) -> dict[str, str]:
    """Model key -> file key for every tensor of the checkpoint. Every model key must be in the
    file and every file key must be used, once; otherwise the load fails with the lists, in the
    file's spelling."""
    have = {k for k in header if not k.endswith(quant.QUANT_SUFFIXES) and k not in COMPUTED}
    want = {to_file(k) for k in model.state_dict()}
    if want != have:
        parts = [_listed("keys missing from the checkpoint", want - have)] if want - have else []
        parts += [_listed("checkpoint keys match nothing", have - want)] if have - want else []
        raise H3LoadError("; ".join(parts))
    return {to_model(k): k for k in header if k not in COMPUTED}


def load_transformer(path: Path, config: dict, *, offload: bool = True):
    with _File(path) as source:
        header = source.header
        stored_rope = source.get("rope.inv_freq") if "rope.inv_freq" in header else None
    if "adaln_t_table" not in header:
        raise H3LoadError(f"{path.name}: no adaln_t_table; only the curve-form (pruned) checkpoint is supported")
    model = build_transformer(config, tuple(header["adaln_t_table"]["shape"]))
    names = transformer_names(header, model)
    pin_arena = os.environ.get("STUDIO_H3_PIN_ARENA", "1") != "0"
    # A writable checkpoint mapping reserves its full size against Windows commit.
    model.studio_arena = fill(
        model, path, names, keep_fp32=KEEP_FP32, contiguous=pin_arena, open_checkpoint=_File,
        stream_blocks="transformer_blocks" if offload and not pin_arena else None,
    )
    model.norm_out.norm.to(torch.bfloat16)  # BF16 in the file; KEEP_FP32 names only its linear
    if stored_rope is not None and not torch.allclose(stored_rope.float(), model.rope.inv_freq, rtol=1e-6, atol=0):
        raise H3LoadError(f"{path.name}: rope.inv_freq differs from the config's rope_theta")
    model.eval().requires_grad_(False)
    if offload:
        from diffusers.hooks import apply_group_offloading

        # The refiner's two blocks (1.5 GiB) stream too rather than sit on the GPU through the
        # whole forward. Offloaded on its own: diffusers' `block_modules` nests two lazy
        # prefetch hooks that both register a `layer_execution_tracker` and fail.
        refiner = model.token_refiner
        del model.token_refiner
        for module in (model, refiner):
            apply_group_offloading(
                module,
                onload_device=torch.device("cuda"),
                offload_device=torch.device("cpu"),
                offload_type="block_level",
                num_blocks_per_group=1,
                use_stream=True,
                low_cpu_mem_usage=True,
            )
        model.token_refiner = refiner
        if pin_arena:
            model.register_forward_pre_hook(lambda module, args: module.studio_arena.pin())
    return model


# --- checkpoint reads ---------------------------------------------------------------------------


DTYPES = {
    "BF16": torch.bfloat16, "F16": torch.float16, "F32": torch.float32, "F64": torch.float64,
    "I8": torch.int8, "I16": torch.int16, "I32": torch.int32, "I64": torch.int64,
    "U8": torch.uint8, "U16": torch.uint16, "U32": torch.uint32, "U64": torch.uint64, "BOOL": torch.bool,
    "F8_E4M3": torch.float8_e4m3fn, "F8_E5M2": torch.float8_e5m2,
}


class _TensorSlice:
    def __init__(self, entry):
        self.entry = entry

    def get_dtype(self):
        return self.entry["dtype"]

    def get_shape(self):
        return self.entry["shape"]


class _File:
    """A safetensors file read with plain reads. safe_open maps the whole file copy-on-write,
    which Windows charges to the commit limit in full: the encoder's 25 GiB beside the resident
    transformer's 25 went past the machine's 87 and the read died with an access violation."""

    def __init__(self, path: Path):
        self.file = open(path, "rb")
        try:
            size = os.fstat(self.file.fileno()).st_size
            n = int.from_bytes(self.file.read(8), "little")
            if not 0 < n <= min(size - 8, 100_000_000):
                raise H3LoadError(f"Invalid safetensors header length in {path}")
            self.header = json.loads(self.file.read(n))
            self.header.pop("__metadata__", None)
            self.base = 8 + n
            end = 0
            for entry in sorted(self.header.values(), key=lambda item: item["data_offsets"]):
                start, stop = entry["data_offsets"]
                shape = entry["shape"]
                dtype = DTYPES[entry["dtype"]]
                if (type(start) is not int or type(stop) is not int or
                        any(type(d) is not int or d < 0 for d in shape) or start != end or
                        stop - start != math.prod(shape) * dtype.itemsize):
                    raise H3LoadError(f"Invalid tensor layout in {path}")
                end = stop
            if self.base + end != size:
                raise H3LoadError(f"Invalid safetensors data length in {path}")
        except BaseException:
            self.file.close()
            raise

    def get_slice(self, key):
        return _TensorSlice(self.header[key])

    def get_tensor(self, key):
        return self.get(key)

    def get(self, key: str, rows: slice | None = None) -> torch.Tensor:
        entry = self.header[key]
        shape, (start, end) = list(entry["shape"]), entry["data_offsets"]
        if rows is not None:
            width = (end - start) // shape[0]
            start, end, shape[0] = start + rows.start * width, start + rows.stop * width, rows.stop - rows.start
        t = torch.empty(end - start, dtype=torch.uint8)
        self.file.seek(self.base + start)
        if self.file.readinto(t.numpy()) != t.numel():
            raise OSError(f"Short read for {key} in {self.file.name}")
        return t.view(DTYPES[entry["dtype"]]).reshape(shape)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.file.close()


# --- the encoder --------------------------------------------------------------------------------


class _Rows(nn.Module):
    """An embedding read row by row from the file: only the prompt's tokens are ever loaded."""

    def __init__(self, f: _File, key: str):
        super().__init__()
        self.f, self.key = f, key

    def forward(self, ids: torch.Tensor) -> torch.Tensor:
        uniq = ids.unique()
        rows = torch.cat([self.f.get(self.key, slice(i, i + 1)) for i in uniq.tolist()]).to(ids.device, torch.bfloat16)
        return rows[torch.searchsorted(uniq, ids)]


def _encoder_names(header: dict) -> tuple[dict[str, str], list[str]]:
    """Model key (Qwen3VLModel) -> file key, and the file keys that are none of the model's."""
    names, other = {}, []
    for k in header:
        if k.startswith("model.layers."):
            names["language_model.layers." + k[len("model.layers.") :]] = k
        elif k.startswith("visual."):
            names[k] = k
        elif k != "model.embed_tokens.weight":
            other.append(k)
    return names, other


def encode(folder: Path, processor, token_ids: list[int], vision: dict | None = None) -> torch.Tensor:
    """(1, n, 5120) bf16 on the GPU: Qwen3-VL's hidden state after decoder layer 50 for one
    tokenized presentation, streamed from the INT8 file layer by layer."""
    from accelerate import init_empty_weights
    from transformers import Qwen3VLConfig, Qwen3VLModel

    path = folder / ENCODER
    if not path.is_file():
        raise FileNotFoundError(f"H3 text encoder missing: {path} (python tools/fetch_models.py h3-encoder-int8)")
    start = time.monotonic()
    config = Qwen3VLConfig.from_pretrained(folder / "text_encoder")
    config.text_config.num_hidden_layers = ENCODER_LAYER
    for c in (config, config.text_config, config.vision_config):
        c._attn_implementation = "sdpa"
    with init_empty_weights():
        model = Qwen3VLModel(config)
    for param in model.parameters():  # still meta; the dtype the forward casts pixels to. Not
        param.data = param.data.to(torch.bfloat16)  # .to(): that would round the rotary buffers too
    model.language_model.norm = nn.Identity()  # hidden_states[50] is before the final norm
    with _File(path) as f:
        names, other = _encoder_names(f.header)
        small = {k: f.get(v) for k, v in names.items() if k.endswith(quant.QUANT_SUFFIXES)}
        prefixes = {k.rsplit(".", 1)[0] + "." for k in small}
        quant.quantize(model, {p: (quant.layer_format(small, p), quant.convrot_group(small, p)) for p in prefixes})
        want = set(model.state_dict()) - {"language_model.embed_tokens.weight"}
        have = {k for k in names if not k.endswith(quant.QUANT_SUFFIXES)}
        if want != have or other:
            parts = [_listed("keys missing", want - have)] if want - have else []
            parts += [_listed("keys left over", (have - want) | set(other))] if have - want or other else []
            raise H3LoadError(f"{path.name}: " + "; ".join(parts))
        model.language_model.embed_tokens = _Rows(f, "model.embed_tokens.weight")
        model.language_model.rotary_emb.to("cuda")

        def onload(mod, *_):
            prefix = mod.studio_prefix
            state = {}
            for k in (k for k in names if k.startswith(prefix) and not k.endswith(quant.QUANT_SUFFIXES)):
                t = f.get(names[k])
                state[k[len(prefix) :]] = t.to("cuda", t.dtype if t.dtype == torch.int8 else torch.bfloat16)
            mod.load_state_dict(state, strict=True, assign=True)
            for name, sub in mod.named_modules():
                if isinstance(sub, quant.QuantLinear):
                    sub.scale = quant.layer_scale(small, f"{prefix}{name}.").to("cuda")
            mod.to("cuda")  # the computed buffers (the vision rotary)

        def offload(mod, *_):
            mod.to_empty(device="meta")

        for prefix, mod in [("visual.", model.visual)] + [
            (f"language_model.layers.{i}.", layer) for i, layer in enumerate(model.language_model.layers)
        ]:
            mod.studio_prefix = prefix
            mod.register_forward_pre_hook(onload)
            mod.register_forward_hook(offload)

        ids = torch.tensor([token_ids], device="cuda")
        types = torch.tensor(processor.create_mm_token_type_ids([token_ids]), device="cuda")
        kwargs = {k: v.to("cuda", torch.bfloat16 if k.startswith("pixel_") else None) for k, v in (vision or {}).items()}
        with torch.no_grad():
            h = model(
                input_ids=ids, attention_mask=torch.ones_like(ids), mm_token_type_ids=types, use_cache=False, **kwargs
            ).last_hidden_state
    del model
    torch.cuda.empty_cache()
    log.info("h3 encoder: %d tokens in %.1f s", len(token_ids), time.monotonic() - start)
    return h.to(torch.bfloat16)


def presentation(tokenizer, processor, prompt: str, images: list) -> tuple[list[int], list[int], dict]:
    """(token ids, modality tags, vision inputs): a "<Picture i>: " label and a vision block per
    image (keyframes or references, in order), then the prompt verbatim, as diffusers builds it."""
    from diffusers.modular_pipelines.minimax_h3.encoders import MiniMaxH3Ref2VATextEncoderStep
    from diffusers.modular_pipelines.minimax_h3.references import MiniMaxH3ImageReference

    vision, counts = {}, []
    if images:
        feats = processor.image_processor(images=images, return_tensors="pt")
        vision = {"pixel_values": feats["pixel_values"], "image_grid_thw": feats["image_grid_thw"]}
        merge = processor.image_processor.merge_size**2
        counts = [int(g.prod()) // merge for g in feats["image_grid_thw"]]
    refs = [MiniMaxH3ImageReference(image=im) for im in images]
    ids, tags = MiniMaxH3Ref2VATextEncoderStep._build_presentation(
        tokenizer, prompt, refs, counts, [], [], text_tag=TEXT_TAG, video_tag=VIDEO_TAG
    )
    return ids, tags, vision


# --- conditioning, sampling, decoding -----------------------------------------------------------


def encode_image(vae, image) -> torch.Tensor:
    """(1, 24, 1, h, w) float32 on the CPU: one keyframe or reference, as diffusers'
    encode_vae_condition. The VAE must be on the GPU."""
    import numpy as np
    from diffusers.modular_pipelines.minimax_h3.encoders import encode_vae_condition

    pixels = torch.from_numpy(np.array(image)).to("cuda").permute(2, 0, 1)[None, :, None]
    with torch.no_grad(), torch.autocast("cuda", dtype=torch.float16):
        return encode_vae_condition(vae, pixels, PIXEL_MEAN, PIXEL_STD, ENCODE_SEED)


def latent_frames(frames: int) -> int:
    from diffusers.modular_pipelines.minimax_h3.modular_pipeline import video_latent_num_frames

    return video_latent_num_frames(frames, 17, 5)


def audio_latents(frames: int) -> int:
    from diffusers.modular_pipelines.minimax_h3.modular_pipeline import audio_latent_num_frames

    return audio_latent_num_frames(frames)


def layout(text_tags: list[int], conds: list[torch.Tensor], anchors: tuple[str, ...] | None, frames: int, size):
    """The packed sequence: position_ids, token_tags, video/audio/text indices, and the number of
    leading conditioning video rows. `anchors` ("first", "last") for keyframes; None: `conds` are
    Ref2VA image references, in order."""
    from diffusers.modular_pipelines.minimax_h3.before_denoise import (
        MiniMaxH3PrepareLayoutStep,
        MiniMaxH3Ref2VAPrepareLayoutStep,
    )
    from diffusers.modular_pipelines.minimax_h3.references import MiniMaxH3ImageReference

    w, h = size
    tags = torch.tensor(text_tags, dtype=torch.long)
    geometry = (latent_frames(frames), h // 16, w // 16, audio_latents(frames), (1, 2, 2), AUDIO_CHANNELS, AUDIO_TAG, VIDEO_TAG)
    if anchors is None:
        refs = [MiniMaxH3ImageReference(image=None) for _ in conds]
        out = MiniMaxH3Ref2VAPrepareLayoutStep.build_ref2va_packed_sequence(tags, refs, conds, [], *geometry)
    else:
        out = MiniMaxH3PrepareLayoutStep.build_packed_sequence(tags, *geometry, keyframe_anchors=anchors)
    return out[:5], out[5]


def _patchify(latents: torch.Tensor) -> torch.Tensor:
    from diffusers.modular_pipelines.minimax_h3.before_denoise import patchify_video_latents

    return patchify_video_latents(latents, (1, 2, 2))


def guided_layout(text_tags, reference, visual, soundtrack, guide, frames, size):
    """Place the guide at target frame zero, followed by the reference AV block and the target."""
    from diffusers.modular_pipelines.minimax_h3.before_denoise import MiniMaxH3Ref2VAPrepareLayoutStep

    w, h = size
    pos, tags, vi, ai, ti, ncv, nca = MiniMaxH3Ref2VAPrepareLayoutStep.build_ref2va_packed_sequence(
        torch.tensor(text_tags), [reference], [visual], [soundtrack] if soundtrack is not None else [],
        latent_frames(frames), h // 16, w // 16, audio_latents(frames), (1, 2, 2), AUDIO_CHANNELS, AUDIO_TAG, VIDEO_TAG,
    )
    if guide.shape[-2:] != (h // 16, w // 16) or guide.shape[2] > latent_frames(frames):
        raise ValueError("The camera guide must fit the target grid and duration")
    count = guide.shape[2] * (h // 32) * (w // 32)
    start = len(text_tags)
    guide_pos = pos[vi[ncv:ncv + count]]
    pos = torch.cat((pos[:start], guide_pos, pos[start:]))
    tags = torch.cat((tags[:start], tags.new_full((count,), VIDEO_TAG), tags[start:]))
    vi = torch.cat((torch.arange(start, start + count), vi + count))
    return (pos, tags, vi, ai + count, ti), ncv + count, nca


def sample(
    transformer, embeds, text_tags, conds, anchors, frames: int, size, steps: int,
    video_shift: float, audio_shift: float, seed: int, on_step=None, *, reference=None, soundtrack=None,
):  # fmt: skip
    """The denoise loop: one forward per step (the checkpoint is guidance-distilled). Returns the
    generated video rows and audio rows (float32, GPU). Noise is drawn from one CPU generator in
    diffusers' order: each condition, then the video, then the audio."""
    from diffusers import MiniMaxH3Scheduler
    from diffusers.modular_pipelines.minimax_h3.before_denoise import MiniMaxH3SetTimestepsStep

    w, h = size
    nca = 0
    if reference is None:
        packed, ncv = layout(text_tags, conds, anchors, frames, size)
    else:
        guide, visual = conds
        packed, ncv, nca = guided_layout(text_tags, reference, visual, soundtrack, guide, frames, size)
    position_ids, token_tags, video_idx, audio_idx, text_idx = packed
    gen = torch.Generator("cpu").manual_seed(seed)
    scheduler, audio_scheduler = MiniMaxH3Scheduler(shift=video_shift), MiniMaxH3Scheduler(shift=audio_shift)
    cond_rows = []
    for c in conds:
        noise = torch.randn(c.shape, generator=gen, dtype=torch.float32)
        cond_rows.append(_patchify(scheduler.scale_noise(c, COND_T, noise)))
    video = torch.randn((1, 24, latent_frames(frames), h // 16, w // 16), generator=gen, dtype=torch.float32)
    audio = torch.randn((audio_latents(frames) * AUDIO_CHANNELS, 32), generator=gen, dtype=torch.float32).cuda()
    if nca:
        audio = torch.cat((soundtrack.to(audio), audio))
    latents = torch.cat([*cond_rows, _patchify(video)]).cuda()
    if latents.shape[0] - video_idx.numel():
        raise RuntimeError(f"the layout holds {video_idx.numel()} video rows, the latents {latents.shape[0]}")

    # diffusers' set_timesteps(n) counts grid points, the terminal 0 included: n - 1 forwards.
    scheduler.set_timesteps(steps + 1, device="cuda")
    audio_scheduler.set_timesteps(steps + 1, device="cuda")
    layout_kwargs = {
        "token_tags": token_tags.cuda(), "position_ids": position_ids.cuda(),
        "video_indices": video_idx.cuda(), "audio_indices": audio_idx.cuda(), "text_indices": text_idx.cuda(),
    }  # fmt: skip
    n = len(scheduler.timesteps)
    for i, (t, ta) in enumerate(zip(scheduler.timesteps, audio_scheduler.timesteps)):
        uniq, idx = MiniMaxH3SetTimestepsStep.build_row_timesteps(
            video_idx, audio_idx, ncv, nca, text_idx.numel(), float(t), float(ta), max(float(t), COND_T), 1.0
        )
        with torch.no_grad():
            v, a = transformer(
                hidden_states=latents[None], audio_hidden_states=audio[None], encoder_hidden_states=embeds,
                timestep=uniq.cuda(), timestep_indices=idx.cuda(), return_dict=False, **layout_kwargs,
            )  # fmt: skip
        latents[ncv:] = scheduler.step(v[0, ncv:].float(), t, latents[ncv:], return_dict=False)[0]
        audio[nca:] = audio_scheduler.step(a[0, nca:].float(), ta, audio[nca:], return_dict=False)[0]
        del v, a
        if on_step is not None:
            on_step(i + 1, n)
    return latents[ncv:], audio[nca:]


def unpatchify(rows: torch.Tensor, frames: int, size) -> torch.Tensor:
    """Video rows -> (1, 24, T, h, w) latents: frame-major, then row-major, as diffusers."""
    w, h = size
    t, lh, lw = latent_frames(frames), h // 16, w // 16
    x = rows.reshape(1, t, lh // 2, lw // 2, 24, 1, 2, 2).permute(0, 4, 1, 5, 2, 6, 3, 7)
    return x.reshape(1, 24, t, lh, lw).contiguous()


def decode_tiles(vae, t: int, lh: int, lw: int) -> int:
    """How many decoder calls vae.decode makes for (t, lh, lw) latents: chunks × tiles."""
    ratio = vae.spatial_compression_ratio
    ny = len(vae._split_tiles(lh * ratio, vae.tile_sample_min_height, vae.tile_sample_min_overlap_height)[0])
    nx = len(vae._split_tiles(lw * ratio, vae.tile_sample_min_width, vae.tile_sample_min_overlap_width)[0])
    chunk, drop = vae.tokens_chunk_size, vae.config.token_drop
    tokens = t + drop
    chunks = (tokens + (-tokens) % chunk) // chunk - int(drop > 0)
    return chunks * ny * nx


def decode_video(vae, rows: torch.Tensor, frames: int, size, on_tile=None):
    """(F, H, W, 3) uint8 frames. `on_tile(done, total)` runs before each decoder call (a tile of
    a temporal chunk) and may raise to cancel."""
    latents = unpatchify(rows, frames, size)
    shape = (1, -1, 1, 1, 1)
    latents = latents * torch.tensor(vae.config.latents_std, device=latents.device).view(shape)
    latents = latents + torch.tensor(vae.config.latents_mean, device=latents.device).view(shape)
    total, calls = decode_tiles(vae, *latents.shape[2:]), [0]

    def hook(module, args):
        calls[0] += 1
        if on_tile is not None:
            on_tile(calls[0], total)

    handle = vae.decoder.register_forward_pre_hook(hook)
    try:
        with torch.no_grad(), on_gpu(vae.decoder), on_gpu(vae.post_quant_conv), torch.autocast("cuda", dtype=torch.float16):
            video = vae.decode(latents, return_dict=False)[0][0]
            del latents
            mean = torch.tensor(PIXEL_MEAN, device=video.device).view(-1, 1, 1, 1)
            std = torch.tensor(PIXEL_STD, device=video.device).view(-1, 1, 1, 1)
            out = torch.empty((video.shape[1], *video.shape[2:], 3), dtype=torch.uint8)
            # A few frames at a time: whole-clip float32 copies were ~1.6 GiB each at 14 s.
            for i in range(0, video.shape[1], 16):
                f = video[:, i : i + 16].float().mul_(std).add_(mean).clamp_(0, 1).mul_(255).round_()
                out[i : i + 16] = f.to(torch.uint8).permute(1, 2, 3, 0).cpu()
            return out.numpy()
    finally:
        handle.remove()


def decode_audio(audio_vae, rows: torch.Tensor, frames: int) -> torch.Tensor:
    """(2, samples) float32 on the CPU at the audio VAE's rate (32 kHz)."""
    a = rows.reshape(AUDIO_CHANNELS, audio_latents(frames), rows.shape[-1]).permute(0, 2, 1)
    shape = (1, -1, 1)
    a = a * torch.tensor(audio_vae.config.latents_std, device=a.device).view(shape)
    a = a + torch.tensor(audio_vae.config.latents_mean, device=a.device).view(shape)
    with torch.no_grad(), on_gpu(audio_vae):
        wave = audio_vae.decode(a.float(), return_dict=False)[0]
    return wave.float()[:, 0].cpu()


# --- the group ----------------------------------------------------------------------------------


@dataclass
class H3Models:
    transformer: Any  # MiniMaxH3Transformer3DModel, group-offloaded
    vae: Any  # AutoencoderKLMiniMaxH3, mixed fp16/fp32, on the CPU between uses
    audio_vae: Any  # AutoencoderKLMiniMaxH3Audio, float32
    tokenizer: Any
    processor: Any
    folder: Path
    studio_lora: LoraState  # merges and their backups; the registry counts the backups

    @property
    def rate(self) -> int:
        return self.audio_vae.config.sampling_rate

    def to(self, device) -> "H3Models":
        """Nothing of this group stays on the GPU between jobs; a move off it releases the pin."""
        if str(device) == "cpu":
            self.release()
        return self

    def release(self) -> None:
        offload_all(self.transformer)
        if self.transformer.studio_arena is not None:
            self.transformer.studio_arena.unpin()


def offload_all(model) -> None:
    """Every block group back in RAM. diffusers offloads a group when its forward returns, so a
    forward stopped by a cancel or an error left the running block and the prefetched one on the
    GPU: the next job started with 1.08 GiB already allocated (phase 9)."""
    from diffusers.hooks.group_offloading import _GROUP_OFFLOADING

    for m in model.modules():
        registry = getattr(m, "_diffusers_hook", None)
        hook = registry.get_hook(_GROUP_OFFLOADING) if registry is not None else None
        if hook is not None:
            group = hook.group
            group.offload_()
            # With a stream, offload_ restores the modules' parameters but not their buffers
            # (QuantLinear's scales, ~11 MB over the 50 blocks).
            for b in (b for module in group.modules for b in module.buffers()):
                b.data = group.cpu_param_dict.get(b, b.data)


def load_video_vae(folder: Path):
    from accelerate import init_empty_weights
    from diffusers import AutoencoderKLMiniMaxH3

    index = folder / "diffusion_pytorch_model.safetensors.index.json"
    if not index.is_file():
        return AutoencoderKLMiniMaxH3.from_pretrained(folder, torch_dtype=torch.float16)
    weight_map = json.loads(index.read_bytes())["weight_map"]
    with init_empty_weights(include_buffers=False):
        vae = AutoencoderKLMiniMaxH3.from_config(AutoencoderKLMiniMaxH3.load_config(folder))
    state = {}
    for shard in sorted(set(weight_map.values())):
        if Path(shard).name != shard or not shard.endswith(".safetensors"):
            raise H3LoadError(f"Invalid video VAE shard name: {shard}")
        with _File(folder / shard) as source:
            keys = {k for k, name in weight_map.items() if name == shard}
            if set(source.header) != keys:
                raise H3LoadError(f"Video VAE shard {shard} disagrees with its index")
            for key in keys:
                tensor = source.get(key)
                if tensor.is_floating_point():
                    keep_fp32 = any(part in vae._keep_in_fp32_modules for part in key.split("."))
                    tensor = tensor.to(torch.float32 if keep_fp32 else torch.float16)
                state[key] = tensor
    vae.load_state_dict(state, strict=True, assign=True)
    return vae


def load(folder: Path, *, sage: bool = True) -> H3Models:
    from diffusers import AutoencoderKLMiniMaxH3Audio
    from transformers import AutoTokenizer, Qwen3VLProcessor

    from studio.engine import attention

    need = [folder / CHECKPOINT, folder / "transformer/config.json", folder / "vae/config.json",
            folder / "audio_vae/config.json", folder / "processor/preprocessor_config.json"]  # fmt: skip
    missing = [str(p) for p in need if not p.is_file()]
    if missing:
        raise FileNotFoundError(
            f"H3 model files missing: {', '.join(missing)} "
            "(python tools/fetch_models.py h3-configs h3-vae h3-audio-vae h3-encoder-int8)"
        )
    start = time.monotonic()
    config = json.loads((folder / "transformer/config.json").read_text(encoding="utf-8"))
    transformer = load_transformer(folder / CHECKPOINT, config)
    attention.select(transformer, sage=sage)
    vae = load_video_vae(folder / "vae").eval().requires_grad_(False)
    audio_vae = AutoencoderKLMiniMaxH3Audio.from_pretrained(folder / "audio_vae").eval().requires_grad_(False)
    # weight_norm's pre-hook sets each conv's `weight` as a plain attribute computed on the GPU, which
    # on_gpu cannot move back: 0.26 GiB stayed on the card after every job. Folded once, it is a parameter.
    for m in audio_vae.modules():
        if hasattr(m, "weight_g"):
            torch.nn.utils.remove_weight_norm(m)
    models = H3Models(
        transformer, vae, audio_vae,
        AutoTokenizer.from_pretrained(folder / "tokenizer"), Qwen3VLProcessor.from_pretrained(folder / "processor"),
        folder, LoraState(None),
    )  # fmt: skip
    from studio.engine.wan import ram_bytes

    log.info(
        "h3 loaded in %.0f s: %.1f GiB in system RAM",
        time.monotonic() - start,
        ram_bytes(transformer, vae, audio_vae) / 1024**3,
    )
    return models
