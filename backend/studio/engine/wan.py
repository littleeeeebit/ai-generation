"""Wan2.2 I2V A14B from ComfyUI-format files: the two DaSiWa experts and umT5-XXL (both scaled
FP8), and the Wan2.1 VAE.

The FP8 weights stay FP8 in system RAM. An expert runs block by block through diffusers group
offloading: block i+1 is copied on a side stream while block i computes, and nothing of it stays
on the GPU after a forward. Only the running expert's RAM is pinned (page-locked, so those copies
run asynchronously at full speed), and it is released when a job ends (`WanModels.release`).
umT5 and the VAE move onto the GPU only while they run (`on_gpu`). So between jobs this group
holds no VRAM and no pinned RAM, and the registry's move to the GPU is a no-op for it.

The tokenizer is umT5's own SentencePiece model, stored inside the text-encoder file
(`spiece_model`), as ComfyUI reads it.
"""

import logging
import time
from collections.abc import Iterable
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from types import MethodType
from typing import Any

from studio.engine import quant
from studio.engine.lora import read_header

log = logging.getLogger(__name__)

WAN = "wan22-i2v"
# What the group holds in system RAM: two FP8 experts (27.1 GiB), umT5 (6.3 GiB), the VAE in
# bf16 (0.25 GiB), measured from the loaded tensors (phase 8 Outcome).
WAN_RAM_GB = 34.0

# Wan-AI/Wan2.2-I2V-A14B-Diffusers transformer/config.json (and transformer_2: the same shape).
I2V_A14B = {
    "patch_size": (1, 2, 2),
    "num_attention_heads": 40,
    "attention_head_dim": 128,
    "in_channels": 36,
    "out_channels": 16,
    "text_dim": 4096,
    "freq_dim": 256,
    "ffn_dim": 13824,
    "num_layers": 40,
    "cross_attn_norm": True,
    "qk_norm": "rms_norm_across_heads",
    "eps": 1e-6,
    "image_dim": None,
    "added_kv_proj_dim": None,
    "rope_max_seq_len": 1024,
    "pos_embed_seq_len": None,
}
# ComfyUI's comfy/text_encoders/umt5_config_xxl.json, as transformers' UMT5Config.
UMT5_XXL = {
    "vocab_size": 256384,
    "d_model": 4096,
    "d_kv": 64,
    "d_ff": 10240,
    "num_layers": 24,
    "num_heads": 64,
    "relative_attention_num_buckets": 32,
    "relative_attention_max_distance": 128,
    "feed_forward_proj": "gated-gelu",
    "dense_act_fn": "gelu_pytorch_tanh",
    "is_gated_act": True,
    "layer_norm_epsilon": 1e-6,
    "tie_word_embeddings": False,
    "pad_token_id": 0,
    "eos_token_id": 1,
}
TEXT_LEN = 512  # tokens; ComfyUI and diffusers both pad the context to this with zeros
EOS = 1
# Keys in the umT5 file that are not tensors of the model.
UMT5_EXTRA = ("scaled_fp8", "spiece_model")


class WanLoadError(RuntimeError):
    pass


def _listed(what: str, keys: Iterable[str]) -> str:
    keys = sorted(keys)
    return f"{len(keys)} {what} ({', '.join(keys[:8])}{', …' if len(keys) > 8 else ''})"


def fill(
    model,
    path: Path,
    names: dict[str, str],
    *,
    keep_fp32: tuple[str, ...] = (),
    dtype=None,
    contiguous: bool = True,
    open_checkpoint=None,
    decoded: dict | None = None,
    stream_blocks: str | None = None,
) -> "Arena | None":
    """Fill an empty (meta) model from a safetensors file. `names`: model key -> file key.

    `decoded` supplies model keys unpacked by the caller from another storage format.
    `stream_blocks` names a block list whose INT8 projections are read only during its blocks' forwards.
    Every nn.Linear in `names` that the file stores quantized becomes a QuantLinear first. Plain tensors are cast
    to `dtype` (bf16), or float32 when a name component is in `keep_fp32`. A key the model lacks,
    or a model key the file lacks, fails the load with the list. Returns the Arena that holds the
    model's tensors. Non-streamed offloading uses independent allocations so replacing one
    tensor does not retain the entire original buffer."""
    import torch
    from safetensors import safe_open

    dtype = dtype or torch.bfloat16
    decoded = decoded or {}
    checkpoint = (open_checkpoint(path) if open_checkpoint else
                  safe_open(str(path), framework="pt", device="cpu", backend="mmap" if contiguous else "pread"))
    with checkpoint as f:
        small = {k: f.get_tensor(names[k]) for k in names if k.endswith(quant.QUANT_SUFFIXES)}
        quantized = {k.rsplit(".", 1)[0] + "." for k in small}
        # layer_format refuses a format quant does not implement
        formats = {p: (quant.layer_format(small, p), quant.convrot_group(small, p)) for p in quantized}
        replaced = quant.quantize(model, formats)
        missing_layers = quantized - {f"{n}." for n in replaced}
        if missing_layers:
            raise WanLoadError(f"{path.name}: {_listed('quantized layers match no Linear', missing_layers)}")

        want = set(model.state_dict()).difference(decoded)
        have = {k for k in names if not k.endswith(quant.QUANT_SUFFIXES)}
        if want != have:
            parts = [_listed("keys missing", want - have)] if want - have else []
            parts += [_listed("keys left over", have - want)] if have - want else []
            raise WanLoadError(f"{path.name}: " + "; ".join(parts))

        if stream_blocks:
            for index, block in enumerate(model.get_submodule(stream_blocks)):
                weights = []
                for name, layer in block.named_modules():
                    if not isinstance(layer, quant.QuantLinear) or layer.format != quant.INT8:
                        continue
                    key = f"{stream_blocks}.{index}.{name}.weight"
                    source = f.get_slice(names[key])
                    if source.get_dtype() != "I8" or tuple(source.get_shape()) != layer.weight.shape:
                        raise WanLoadError(f"{path.name}: incompatible INT8 projection {names[key]}")
                    have.remove(key)
                    layer.weight = None
                    weights.append((layer, names[key]))
                if weights:
                    quant.stream_projections(block, path, weights, open_checkpoint or quant.open_projections)

        targets = {}  # file key -> dtype in RAM; a tied weight is one file key under two model keys
        for key in have:
            if key.rsplit(".", 1)[0] + "." in quantized and key.endswith(".weight"):
                targets[names[key]] = quant.FORMATS[formats[key[: -len("weight")]][0]]
            elif any(part in keep_fp32 for part in key.split(".")):
                targets[names[key]] = torch.float32
            else:
                targets[names[key]] = dtype
        shapes = {k: f.get_slice(k).get_shape() for k in targets}
        arena = Arena({k: (shapes[k], d) for k, d in targets.items()}) if contiguous else None
        read = {}
        for k, target in targets.items():
            t = f.get_tensor(k)
            if target in quant.FORMATS.values() and t.dtype != target:
                raise WanLoadError(f"{path.name}: {k} is {t.dtype}, its comfy_quant says {target}")
            # A positional read already owns just this tensor's bytes.
            read[k] = arena.take(k).copy_(t) if arena else t.to(target)
    model.load_state_dict(decoded | {key: read[names[key]] for key in have}, strict=True, assign=True)
    for name in replaced:
        model.get_submodule(name).scale = quant.layer_scale(small, f"{name}.")
    return arena


class Arena:
    """One buffer in system RAM for all of a model's tensors, page-locked on demand.

    Pinned, a block copies to the GPU at 8.8 GiB/s instead of 4.4, and asynchronously. But only
    the running expert is pinned: all 35 GiB pinned at once filled the 64 GB machine and slowed
    every copy to 2.9 GiB/s. cudaHostRegister on one buffer takes 0.1 s for 14.5 GiB, where
    pinning tensor by tensor ran at 0.3 GiB/s (phase 8 Outcome)."""

    ALIGN = 64

    def __init__(self, layout: dict):  # name -> (shape, dtype)
        import math

        import torch

        self.layout, self.offsets, total = layout, {}, 0
        for name, (shape, dtype) in layout.items():
            self.offsets[name] = total
            total += -(-math.prod(shape) * dtype.itemsize // self.ALIGN) * self.ALIGN
        self.buffer = torch.empty(total, dtype=torch.uint8)
        self.pinned = False

    def take(self, name: str):
        import math

        shape, dtype = self.layout[name]
        start = self.offsets[name]
        return self.buffer[start : start + math.prod(shape) * dtype.itemsize].view(dtype).view(shape)

    def pin(self) -> None:
        import torch

        if self.pinned:
            return
        cr = torch.cuda.cudart()
        err = cr.cudaHostRegister(self.buffer.data_ptr(), self.buffer.numel(), 0)
        if err != cr.cudaError.success:
            raise RuntimeError(f"cannot page-lock {self.buffer.numel() / 1024**3:.1f} GiB of system RAM ({err})")
        self.pinned = True

    def unpin(self) -> None:
        import torch

        if self.pinned:
            torch.cuda.synchronize()  # no copy may still read from it
            torch.cuda.cudart().cudaHostUnregister(self.buffer.data_ptr())
            self.pinned = False

    def __del__(self):
        # Freed while page-locked, the range stayed registered with CUDA, and the next buffer
        # allocated there lost its GPU-to-host copies: a merged LoRA weight never landed (phase 9,
        # a test that dropped a pinned model).
        try:
            self.unpin()
        except Exception:  # interpreter shutdown: torch may already be gone
            pass


def load_expert(path: Path, *, offload: bool = True):
    """One DaSiWa expert as a WanTransformer3DModel, block-offloaded to the GPU, its RAM pinned
    (`studio_arena`) until the other expert runs."""
    import torch
    from accelerate import init_empty_weights
    from diffusers import WanTransformer3DModel
    from diffusers.loaders.single_file_utils import convert_wan_transformer_to_diffusers

    header, _ = read_header(path)
    names = convert_wan_transformer_to_diffusers({k: k for k in header})  # model key -> file key
    with init_empty_weights():  # parameters on meta; the rope's computed buffers stay real
        model = WanTransformer3DModel(**I2V_A14B)
    model.studio_arena = fill(model, path, names, keep_fp32=tuple(WanTransformer3DModel._keep_in_fp32_modules))
    model.eval().requires_grad_(False)
    if offload:
        from diffusers.hooks import apply_group_offloading

        # Pinned before: group offloading keeps a pinned copy of every tensor, and pin_memory()
        # of an already pinned tensor is the tensor itself.
        model.studio_arena.pin()
        apply_group_offloading(
            model,
            onload_device=torch.device("cuda"),
            offload_device=torch.device("cpu"),
            offload_type="block_level",
            num_blocks_per_group=1,
            use_stream=True,
        )
    return model


def load_umt5(path: Path):
    """(UMT5EncoderModel, SentencePieceProcessor) from ComfyUI's scaled-FP8 umT5 file."""
    import sentencepiece
    from accelerate import init_empty_weights
    from safetensors import safe_open
    from transformers import UMT5Config, UMT5EncoderModel
    from transformers.models.umt5.modeling_umt5 import UMT5DenseGatedActDense

    header, _ = read_header(path)
    if "spiece_model" not in header:
        raise WanLoadError(f"{path.name} carries no spiece_model (the tokenizer)")
    with init_empty_weights():
        model = UMT5EncoderModel(UMT5Config(**UMT5_XXL))
    model.encoder.embed_tokens = model.shared  # one embedding, stored once as `shared.weight`
    names = {k: k for k in header if k not in UMT5_EXTRA}
    names["encoder.embed_tokens.weight"] = "shared.weight"
    fill(model, path, names)
    model.eval().requires_grad_(False)
    for m in model.modules():
        if isinstance(m, UMT5DenseGatedActDense):
            # transformers casts the input of `wo` to wo.weight's dtype, which is FP8 here.
            m.forward = MethodType(_gated_ff, m)
    with safe_open(str(path), framework="pt", device="cpu") as f:
        proto = f.get_tensor("spiece_model").numpy().tobytes()
    tokenizer = sentencepiece.SentencePieceProcessor(model_proto=proto)
    return model, tokenizer


def _gated_ff(self, h):
    return self.wo(self.dropout(self.act(self.wi_0(h)) * self.wi_1(h)))


def load_vae(path: Path):
    """The Wan2.1 VAE in bf16, on the CPU; `on_gpu` moves it for encode and decode."""
    import torch
    from diffusers import AutoencoderKLWan
    from diffusers.loaders.single_file_utils import convert_wan_vae_to_diffusers
    from safetensors.torch import load_file

    vae = AutoencoderKLWan()  # the class defaults are the Wan2.1 VAE
    state = convert_wan_vae_to_diffusers(load_file(str(path)))
    missing, unexpected = vae.load_state_dict(state, strict=False)
    if missing or unexpected:
        raise WanLoadError(
            f"{path.name}: "
            + "; ".join(p for p in (missing and _listed("keys missing", missing), unexpected and _listed("keys left over", unexpected)) if p)
        )
    vae.enable_tiling()  # 81 frames at 848×480 untiled would not fit beside anything
    return vae.to(torch.bfloat16).eval().requires_grad_(False)


@contextmanager
def on_gpu(module):
    """`module` on the GPU for the block, then back on its own CPU tensors: the RAM copies are
    kept, so going back costs no copy. The freed VRAM is returned to the driver: left in
    PyTorch's cache (6.5 GiB after umT5), the next expert's allocations did not fit beside it and
    Windows spilled them into shared system memory, turning a 27 s forward into minutes. The cache
    is emptied on the way in too: H3's video VAE (4.9 GiB) arriving beside the 7 GiB a 14 s clip's
    sampling left reserved ran the card out of memory (phase 9)."""
    import torch

    torch.cuda.empty_cache()
    tensors = list({id(t): t for t in (*module.parameters(), *module.buffers())}.values())
    cpu = [t.data for t in tensors]
    try:
        for t in tensors:
            t.data = t.data.to("cuda", non_blocking=True)
        yield module
    finally:
        try:
            torch.cuda.current_stream().synchronize()
        finally:
            for t, d in zip(tensors, cpu):
                t.data = d
            torch.cuda.empty_cache()


@dataclass
class WanModels:
    high: Any  # WanTransformer3DModel, the high-noise expert
    low: Any
    text_encoder: Any
    tokenizer: Any
    vae: Any

    def to(self, device) -> "WanModels":
        """No weights of this group stay on the GPU between jobs (see the module docstring), so
        only a move off it does anything: the pinned expert is released."""
        if str(device) == "cpu":
            self.release()
        return self

    def release(self) -> None:
        """Unpin both experts, so no RAM stays page-locked (Windows: "shared GPU memory") between
        jobs; the next forward pins its expert again, in ~0.1 s."""
        for expert in (self.high, self.low):
            expert.studio_arena.unpin()

    def encode_text(self, prompt: str):
        """(1, 512, 4096) bf16 on the GPU: umT5's last hidden state, zeroed past the prompt's
        tokens, as ComfyUI's UMT5XXlModel (end token, attention mask, zero_out_masked)."""
        import torch

        ids = self.tokenizer.encode(prompt)[: TEXT_LEN - 1] + [EOS]
        n = len(ids)
        tokens = torch.zeros(1, TEXT_LEN, dtype=torch.long)
        tokens[0, :n] = torch.tensor(ids)
        mask = (torch.arange(TEXT_LEN) < n).long()[None]
        with torch.no_grad(), on_gpu(self.text_encoder) as te:
            h = te(input_ids=tokens.cuda(), attention_mask=mask.cuda()).last_hidden_state
        h[:, n:] = 0
        return h.to(torch.bfloat16)


def ram_bytes(*modules) -> int:
    seen: dict[int, Any] = {}
    for m in modules:
        for t in (*m.parameters(), *m.buffers()):
            seen[id(t)] = t
    return sum(t.numel() * t.element_size() for t in seen.values())


def load(high: Path, low: Path, umt5: Path, vae: Path, *, sage: bool = True) -> WanModels:
    from studio.engine import attention

    missing = [p for p in (high, low, umt5, vae) if not p.is_file()]
    if missing:
        raise FileNotFoundError(f"Wan model files missing: {', '.join(map(str, missing))}")
    start = time.monotonic()
    experts = []
    for p in (high, low):
        experts.append(load_expert(p))
        experts[-1].studio_arena.unpin()  # pinned again by the hook below when it runs
        experts[-1].register_forward_pre_hook(_pin_only(experts[-1], experts))
    te, tokenizer = load_umt5(umt5)
    models = WanModels(*experts, te, tokenizer, load_vae(vae))
    attention.select(models.high, sage=sage)
    models.low.set_attention_backend(attention.active)
    log.info(
        "wan loaded in %.0f s: %.1f GiB in system RAM",
        time.monotonic() - start,
        ram_bytes(models.high, models.low, te, models.vae) / 1024**3,
    )
    return models


def _pin_only(expert, experts):
    def hook(module, args):
        for other in experts:
            if other is not expert:
                other.studio_arena.unpin()
        expert.studio_arena.pin()

    return hook
