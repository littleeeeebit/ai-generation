"""MOSS-Image Base and SFT from Comfy-Org's INT8 ConvRot files, with OpenMOSS's configs.

The transformer is the vendored MOSSImageTransformer (pipeline_moss_image.py) in Comfy-Org's
layout: each block's q, k and v projections are one `proj.qkv` with [q; k; v] rows (ComfyUI's
comfy/ldm/moss_image/model.py), and every block projection is an INT8 ConvRot QuantLinear. With
that fusion the file's names are the model's own, so the key map is the identity, checked key for
key: every model key must be in the file and every file key used, but for ComfyUI's attention
hint, which this engine does not read. The rest is bf16 as published. The whole transformer sits
on the GPU (5.0 GiB).

The encoder is Qwen3.5-9B's language model (32 layers and the final norm), never resident: for
each prompt a meta-device model is built and each layer read from the INT8 file onto the GPU just
before it runs and freed after (H3's encoder path). Its output is the last hidden state of the
chat-templated prompt, what MOSS conditions on. The file's lm_head and MTP head are never read;
its vision tower only for a prompt with a reference picture.

A reference picture (the CharRef LoRA, docs/plans/moss/2-charref.md) is the mechanism ai-toolkit's
MOSS edit mode trains (`edit: true`, `kv_cache: true`) and Ostris's ComfyUI node runs: the picture
goes into the prompt through the vision tower as "Picture 1:", and its VAE latents are tokens after
the text, on RoPE index r = 1 at the text length's frame, modulated at t = 0 and attending only to
each other. So their K/V do not depend on the step: one pass over the reference alone records them
per block, and every step's blocks attend to them as extra keys. The prediction covers only the
target's tokens.
"""

import json
import logging
import math
import time
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from types import MethodType
from typing import Any

import torch
import torch.nn.functional as F
from torch import nn

from studio.engine import quant, timing
from studio.engine.h3 import _File, _listed
from studio.engine.lora import read_header
from studio.engine.wan import fill

log = logging.getLogger(__name__)

MOSS_BASE, MOSS_SFT = "moss-image-base", "moss-image-sft"
# Request variant -> (registry group, transformer file under the folder).
VARIANTS = {
    "base": (MOSS_BASE, "diffusion_models/moss_image_base_int8_convrot.safetensors"),
    "sft": (MOSS_SFT, "diffusion_models/moss_image_sft_int8_convrot.safetensors"),
}
ENCODER = "text_encoders/qwen3.5_9b_int8_convrot.safetensors"
VAE = "vae/flux2-vae_small.safetensors"
CONFIGS = ("transformer/config.json", "text_encoder/config.json", "vae/config.json", "tokenizer/tokenizer.json")
FETCH = "python tools/fetch_models.py moss-base-int8 moss-sft-int8 moss-encoder-int8 moss-vae moss-configs"
# What a group holds in system RAM once offloaded: the INT8 transformer with its bf16 rest
# (5.0 GiB) and the VAE in float32 (0.25 GiB).
MOSS_RAM_GB = 5.3
LATENT_CHANNELS, PATCH = 128, 16

IGNORED = (".comfy_attention.config",)  # ComfyUI's attention-backend hint
TEXT, VISUAL = "model.language_model.", "model.visual."
UNUSED = (VISUAL, "lm_head.", "mtp.")  # in the encoder file, unread for a text prompt
MAX_TOKENS = 4096  # the pipeline's max_sequence_length
EMBEDS = 8  # prompts whose encodings are kept (the empty negative is one)
# A reference picture (ai-toolkit's moss_image edit defaults): the vision tower sees it downscaled
# (never up) to 384² pixels; its latents are at most 1 MP (downscaled only), sides snapped to 16.
VISION_PIXELS, REFERENCE_PIXELS = 384 * 384, 1024 * 1024
# Qwen/Qwen3.5-9B's preprocessor_config.json (MOSS ships none; ai-toolkit loads Qwen's):
# Qwen2VLImageProcessor, patch 16, temporal patch 2, merge 2, mean and std 0.5, at most 4096²
# pixels. Its minimum is lowered from 256² to 32²: vision_input hands it sides already multiples
# of 32 inside the budget, which it then keeps as they are, never enlarging a small picture.
PROCESSOR = {"size": {"longest_edge": 16777216, "shortest_edge": 32 * 32}, "patch_size": 16, "temporal_patch_size": 2,
             "merge_size": 2, "image_mean": [0.5] * 3, "image_std": [0.5] * 3}  # fmt: skip
PICTURE = "Picture 1: <|vision_start|>{}<|vision_end|>"


class MossLoadError(RuntimeError):
    pass


# --- the transformer ----------------------------------------------------------------------------


def _attention_kv(q, k, v, rope, heads, kv=None, capture=None):
    """The vendored `_attention`, with the reference's cached post-RoPE K/V appended as extra keys
    (`kv`), or this call's own post-RoPE K/V recorded (`capture`, a list)."""
    from studio.engine.pipeline_moss_image import _rotate

    shape = (*q.shape[:2], heads, q.shape[-1] // heads)
    q = _rotate(q.reshape(shape), rope).transpose(1, 2)
    k = _rotate(k.reshape(shape), rope).transpose(1, 2)
    v = v.reshape(shape).transpose(1, 2)
    if capture is not None:
        capture.append((k, v))
    if kv is not None:
        k, v = torch.cat((k, kv[0].to(k.dtype)), 2), torch.cat((v, kv[1].to(v.dtype)), 2)
    return F.scaled_dot_product_attention(q.to(v.dtype), k.to(v.dtype), v).transpose(1, 2).flatten(2)


def _block_forward(self, x, rope, modulation, kv=None, capture=None):
    """The vendored block's math on the fused projections. The original casts to its q weight's
    dtype, int8 here; the stream is bf16 throughout already. `kv`, `capture`: _attention_kv's."""
    from studio.engine.pipeline_moss_image import _attention, _situ

    shift_a, scale_a, gate_a, shift_f, scale_f, gate_f = modulation.unbind(1)
    y = self.norm1(x) * (1 + scale_a[:, None]) + shift_a[:, None]
    q, k, v = self.proj["qkv"](y).chunk(3, -1)
    q = self.q_norm(q.unflatten(-1, (self.heads, -1))).flatten(2)
    k = self.k_norm(k.unflatten(-1, (self.heads, -1))).flatten(2)
    if kv is None and capture is None:
        attended = _attention(q, k, v, rope, self.heads)
    else:
        attended = _attention_kv(q, k, v, rope, self.heads, kv, capture)
    x = x + self.proj["o"](attended) * gate_a[:, None]
    y = self.norm2(x) * (1 + scale_f[:, None]) + shift_f[:, None]
    hidden, gate = self.proj["ffn_up_gate"](y).chunk(2, -1)
    return x + self.proj["ffn_down"](_situ(hidden, gate)) * gate_f[:, None]


def build_transformer(config: dict):
    """The empty (meta) model in the file's layout: fused qkv and the patched block forward."""
    from accelerate import init_empty_weights

    from studio.engine.pipeline_moss_image import MOSSImageTransformer

    with init_empty_weights():  # parameters on meta; the rope's computed bands stay real
        model = MOSSImageTransformer(**{k: v for k, v in config.items() if not k.startswith("_")})
    for block in model.layers:
        dim = block.proj["q"].in_features
        with torch.device("meta"):
            block.proj["qkv"] = nn.Linear(dim, 3 * dim, bias=False)
        for name in ("q", "k", "v"):
            del block.proj[name]
        block.forward = MethodType(_block_forward, block)
    return model


def transformer_names(header: dict, model) -> dict[str, str]:
    """Model key -> file key for every tensor the load reads. Fails naming the model keys the file
    lacks and the file keys nothing uses."""
    have = {k for k in header if not k.endswith(quant.QUANT_SUFFIXES + IGNORED)}
    want = set(model.state_dict())
    if want != have:
        parts = [_listed("keys missing from the checkpoint", want - have)] if want - have else []
        parts += [_listed("checkpoint keys match nothing", have - want)] if have - want else []
        raise MossLoadError("; ".join(parts))
    return {k: k for k in header if not k.endswith(IGNORED)}


def load_transformer(path: Path, config: dict):
    header, _ = read_header(path)
    model = build_transformer(config)
    names = transformer_names(header, model)
    # The rope's bands are computed by the model; the file's copy is checked, not trusted.
    stored = None
    if "rope.bands" in header:
        with _File(path) as f:
            stored = f.get("rope.bands").clone()
    fill(model, path, names, keep_fp32=("rope",))
    if stored is not None and not torch.equal(stored, model.rope._default_bands(torch.device("cpu"))):
        raise MossLoadError(f"{path.name}: rope.bands differs from the config's rope_base")
    return model.eval().requires_grad_(False)


# --- the encoder --------------------------------------------------------------------------------


def encoder_names(header: dict) -> tuple[dict[str, str], list[str]]:
    """Qwen3_5TextModel key -> file key, and the file keys that are neither the language model's
    nor a known unused part."""
    names, other = {}, []
    for k in header:
        if k.startswith(TEXT):
            names[k[len(TEXT) :]] = k
        elif not k.startswith(UNUSED):
            other.append(k)
    return names, other


class _Rows(nn.Module):
    """The INT8 ConvRot embedding read row by row from the file: only the prompt's tokens are
    loaded, dequantized as QuantLinear does, W = (q · s) H per group."""

    def __init__(self, f: _File, key: str, scale: torch.Tensor, group: int):
        super().__init__()
        self.f, self.key, self.scale, self.group = f, key, scale, group

    def forward(self, ids: torch.Tensor) -> torch.Tensor:
        uniq = ids.unique()
        q = torch.cat([self.f.get(self.key, slice(i, i + 1)) for i in uniq.tolist()]).to(ids.device)
        w = q.float() * self.scale[uniq.cpu()].to(ids.device)
        rows = (quant.rotate(w, self.group) if self.group else w).to(torch.bfloat16)
        return rows[torch.searchsorted(uniq, ids)]


def token_ids(tokenizer, prompt: str, image_tokens: int = 0) -> list[int]:
    """The prompt as MOSSImagePipeline.encode_prompt tokenizes it: one user turn, chat-templated.
    With a reference picture of `image_tokens` merged patches, "Picture 1:" and its placeholders
    lead the turn (ai-toolkit's edit layout) and nothing is truncated, so they stay whole."""
    content = PICTURE.format("<|image_pad|>" * image_tokens) + prompt if image_tokens else prompt
    text = tokenizer.apply_chat_template(
        [{"role": "user", "content": content}], tokenize=False, add_generation_prompt=True, enable_thinking=True
    )
    return tokenizer(text, truncation=not image_tokens, max_length=MAX_TOKENS)["input_ids"]


def vision_input(image) -> tuple[torch.Tensor, torch.Tensor]:
    """(pixel_values, image_grid_thw) of a PIL picture for the vision tower, as ai-toolkit's
    _prep_vlm_images and _encode_with_images but held to its budget: scaled to fit VISION_PIXELS
    (bicubic, antialiased), each side rounded to a multiple of 32 no larger than the picture's,
    the longer side trimmed by 32 while the area is over budget, then Qwen's processor, which
    keeps that size. A side under 32 px is refused."""
    from torchvision.transforms.functional import to_tensor
    from transformers import Qwen2VLImageProcessor

    img = to_tensor(image.convert("RGB"))
    h, w = img.shape[1:]
    if min(h, w) < 32:
        raise ValueError(f"a {w}×{h} picture: the vision tower needs sides of at least 32 px")
    scale = min(1.0, math.sqrt(VISION_PIXELS / (h * w)))
    nh, nw = (max(32, min(round(s * scale / 32), s // 32) * 32) for s in (h, w))
    while nh * nw > VISION_PIXELS:  # rounded up past the budget, or a thin side held at 32
        if nh >= nw:
            nh -= 32
        else:
            nw -= 32
    if (nh, nw) != (h, w):
        img = F.interpolate(img[None], size=(nh, nw), mode="bicubic", antialias=True)[0].clamp(0, 1)
    out = Qwen2VLImageProcessor(**PROCESSOR)(images=[img], return_tensors="pt", do_rescale=False)
    grid = out["image_grid_thw"]
    if grid[0, 1:].tolist() != [nh // 16, nw // 16]:
        raise RuntimeError(f"the processor resized {nw}×{nh} to {int(grid[0, 2]) * 16}×{int(grid[0, 1]) * 16}")
    return out["pixel_values"], grid


def image_tokens(grid: torch.Tensor) -> int:
    return int(grid.prod()) // PROCESSOR["merge_size"] ** 2


def _load_visual(visual, f: _File, header: dict) -> None:
    """The vision tower whole onto the GPU (0.5 GiB): INT8 ConvRot projections (group 64) and its
    bf16 rest. Fails naming any key of either side the other lacks."""
    names = {k[len(VISUAL) :]: k for k in header if k.startswith(VISUAL)}
    small = {k: f.get(v) for k, v in names.items() if k.endswith(quant.QUANT_SUFFIXES)}
    prefixes = {k.rsplit(".", 1)[0] + "." for k in small}
    formats = {p: (quant.layer_format(small, p), quant.convrot_group(small, p)) for p in prefixes}
    replaced = {f"{n}." for n in quant.quantize(visual, formats)}
    want, have = set(visual.state_dict()), {k for k in names if not k.endswith(quant.QUANT_SUFFIXES)}
    if want != have or prefixes - replaced:
        parts = [_listed("vision keys missing", want - have)] if want - have else []
        parts += [_listed("vision keys left over", have - want)] if have - want else []
        parts += [_listed("quantized vision layers match no Linear", prefixes - replaced)] if prefixes - replaced else []
        raise MossLoadError(f"{ENCODER}: " + "; ".join(parts))
    state = {}
    for k in have:
        t = f.get(names[k])
        state[k] = t.to("cuda", t.dtype if t.dtype == torch.int8 else torch.bfloat16)
    visual.load_state_dict(state, strict=True, assign=True)
    for name, sub in visual.named_modules():
        if isinstance(sub, quant.QuantLinear):
            sub.scale = quant.layer_scale(small, f"{name}.").to("cuda")
    visual.to("cuda")  # the buffers init_empty_weights left on the CPU (rotary frequencies)


def encode(folder: Path, ids: list[int], pixels: tuple[torch.Tensor, torch.Tensor] | None = None) -> torch.Tensor:
    """(n, 4096) bf16 on the GPU: Qwen3.5-9B's last hidden state for one tokenized prompt, streamed
    from the INT8 file layer by layer. `pixels`: vision_input's, for a prompt whose ids hold the
    reference's placeholders; the model is then Qwen3_5Model, which puts the vision tower's
    output in their place and gives the text multimodal RoPE positions."""
    from accelerate import init_empty_weights
    from transformers import AutoConfig, Qwen3_5Model, Qwen3_5TextModel

    path = folder / ENCODER
    if not path.is_file():
        raise FileNotFoundError(f"MOSS text encoder missing: {path} ({FETCH})")
    start = time.monotonic()
    full = AutoConfig.from_pretrained(folder / "text_encoder")
    config = full.text_config
    for c in (full, config, full.vision_config):
        c._attn_implementation = "sdpa"
    with init_empty_weights():
        whole = Qwen3_5Model(full) if pixels is not None else None
        model = whole.language_model if whole is not None else Qwen3_5TextModel(config)
    for param in (whole or model).parameters():  # still meta: the dtype each layer's weights arrive in
        param.data = param.data.to(torch.bfloat16)
    with _File(path) as f:
        names, other = encoder_names(f.header)
        small = {k: f.get(v) for k, v in names.items() if k.endswith(quant.QUANT_SUFFIXES)}
        prefixes = {k.rsplit(".", 1)[0] + "." for k in small} - {"embed_tokens."}
        formats = {p: (quant.layer_format(small, p), quant.convrot_group(small, p)) for p in prefixes}
        replaced = {f"{n}." for n in quant.quantize(model, formats)}
        want = set(model.state_dict())
        have = {k for k in names if not k.endswith(quant.QUANT_SUFFIXES)}
        if want != have or other or prefixes - replaced:
            parts = [_listed("keys missing", want - have)] if want - have else []
            parts += [_listed("keys left over", (have - want) | set(other))] if have - want or other else []
            parts += [_listed("quantized layers match no Linear", prefixes - replaced)] if prefixes - replaced else []
            raise MossLoadError(f"{path.name}: " + "; ".join(parts))
        scale = quant.layer_scale(small, "embed_tokens.")
        model.embed_tokens = _Rows(f, names["embed_tokens.weight"], scale, quant.convrot_group(small, "embed_tokens."))
        model.norm.load_state_dict({"weight": f.get(names["norm.weight"]).to("cuda", torch.bfloat16)}, assign=True)
        model.rotary_emb.to("cuda")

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

        def offload(mod, *_):
            mod.to_empty(device="meta")

        for i, layer in enumerate(model.layers):
            layer.studio_prefix = f"layers.{i}."
            layer.register_forward_pre_hook(onload)
            layer.register_forward_hook(offload)
        input_ids = torch.tensor([ids], device="cuda")
        with torch.no_grad():
            if whole is None:
                h = model(input_ids=input_ids, use_cache=False).last_hidden_state[0]
            else:
                _load_visual(whole.visual, f, f.header)
                values, grid = pixels
                h = whole(input_ids=input_ids, pixel_values=values.to("cuda", torch.bfloat16), image_grid_thw=grid.to("cuda"),
                          mm_token_type_ids=(input_ids == full.image_token_id).int(), use_cache=False).last_hidden_state[0]  # fmt: skip
    del model, whole
    torch.cuda.empty_cache()
    log.info("moss encoder: %d tokens in %.1f s", len(ids), time.monotonic() - start)
    return h.to(torch.bfloat16)


# ponytail: one LRU for the process, shared by Base and SFT (one encoder); keyed by the prompt text
# and the reference's pixels.
_embeds: OrderedDict[tuple[str, bytes | None], torch.Tensor] = OrderedDict()


@timing.phase("text encode")
def embeds(models: "MossModels", prompt: str, picture=None) -> torch.Tensor:
    """The prompt's encoding on the GPU, encoded once and kept for the next jobs (on the CPU).
    `picture`: a reference (PIL), seen by the vision tower as Picture 1."""
    import hashlib

    key = (prompt, None if picture is None else hashlib.sha256(picture.convert("RGB").tobytes() + repr(picture.size).encode()).digest())
    if key not in _embeds:
        if picture is None:
            h = encode(models.folder, token_ids(models.tokenizer, prompt))
        else:
            pixels = vision_input(picture)
            h = encode(models.folder, token_ids(models.tokenizer, prompt, image_tokens(pixels[1])), pixels)
        _embeds[key] = h.cpu()
        while len(_embeds) > EMBEDS:
            _embeds.popitem(last=False)
    _embeds.move_to_end(key)
    return _embeds[key].to("cuda")


# --- sampling and decoding ----------------------------------------------------------------------


def _modulation(transformer, t, device) -> tuple[torch.Tensor, torch.Tensor]:
    """MOSSImageTransformer.forward's block (1, 6, dim) and head (1, 2, dim) modulations at `t`."""
    tf = transformer
    times = torch.as_tensor(t, device=device, dtype=torch.float32).reshape(-1)
    half = tf.config.freq_dim // 2
    freq = 10000 ** (-torch.arange(half, device=device, dtype=torch.float64) / half)
    phase = times.double()[:, None] * freq
    embedding = torch.cat((phase.cos(), phase.sin()), -1).float()
    time = tf.time_embedding(embedding.to(tf.time_embedding[0].weight.dtype)).float()
    mod = tf.shared_block_modulation(time.to(tf.shared_block_modulation.weight.dtype)).view(1, 6, -1)
    head = tf.video_head_modulation(time.to(tf.video_head_modulation.weight.dtype)).view(1, 2, -1)
    return mod, head


def _embed(transformer, latents: torch.Tensor) -> torch.Tensor:
    tokens = latents.flatten(2).transpose(1, 2)
    return transformer.video_embedder(tokens.to(transformer.video_embedder.weight.dtype).contiguous())


def reference_rope(transformer, height: int, width: int, text_length: int, device) -> torch.Tensor:
    """(1, h·w, head_dim) RoPE of a reference's latent grid: the vendored _RoPE's coordinates
    (r, f, h, w) with r = 1 (the axis the target and text leave at 0), the target's frame
    coordinate f = text length, and its own centred grid."""
    rope = transformer.rope
    h, w = torch.meshgrid(torch.arange(height, device=device), torch.arange(width, device=device), indexing="ij")
    coords = torch.stack((torch.ones_like(h), torch.full_like(h, text_length), h, w), -1).flatten(0, 1).float()
    coords[:, 2] -= (height - 1) / 2
    coords[:, 3] -= (width - 1) / 2
    phase = coords.unsqueeze(-1) * rope._default_bands(device)
    return torch.cat((phase.sin(), phase.cos()), -2).flatten(-2).unsqueeze(0)


def reference_kv(transformer, reference: torch.Tensor, text_length: int, skip: frozenset = frozenset()) -> dict:
    """Block index -> the reference's post-RoPE (K, V), from one pass over its tokens alone at
    t = 0 (they attend only to each other, so a joint pass gives the same). One branch's: the frame
    coordinate is its text length, and its skipped blocks record nothing. On a GPU the cache waits
    in pinned system RAM (2 GiB per branch for a 1 MP reference) and moves block by block."""
    device = reference.device
    _, _, height, width = reference.shape
    mod, _ = _modulation(transformer, 0.0, device)
    x = _embed(transformer, reference)
    rope = reference_rope(transformer, height, width, text_length, device).to(x.dtype)
    out = {}
    with torch.no_grad():
        for i, layer in enumerate(transformer.layers):
            if i in skip:
                continue
            got = []
            x = layer(x, rope, mod, capture=got)
            if device.type == "cuda":
                got[0] = tuple(torch.empty(t.shape, dtype=t.dtype, pin_memory=True).copy_(t) for t in got[0])
            out[i] = got[0]
    return out


class KvStream:
    """Cached K/V from pinned RAM onto the GPU, block by block, into two fixed buffers: the next
    block's copy runs on a side stream while this one computes, and a buffer is written again only
    once the blocks that read it are done. Two buffers whatever the CPU queues ahead (a fresh tensor
    per block let it queue a whole step's K/V and ran the card out of memory)."""

    def __init__(self, like: tuple[torch.Tensor, torch.Tensor], device):
        self.main, self.side = torch.cuda.current_stream(device), torch.cuda.Stream(device)
        self.buffers = [tuple(torch.empty(t.shape, dtype=t.dtype, device=device) for t in like) for _ in range(2)]
        self.free: list = [None, None]  # per buffer: the main-stream event after its last reader
        self.turn = 0

    def _fetch(self, pair):
        slot = self.turn
        self.turn ^= 1
        with torch.cuda.stream(self.side):
            if self.free[slot] is not None:
                self.side.wait_event(self.free[slot])
            for dst, src in zip(self.buffers[slot], pair):
                dst.copy_(src, non_blocking=True)
        return slot, self.side.record_event()

    def __call__(self, kv: dict, blocks: list[int]):
        """(block, its K/V on the GPU); iterate it to the end, so the last buffer is marked free."""
        pending = self._fetch(kv[blocks[0]]) if blocks else None
        for n, i in enumerate(blocks):
            slot, ready = pending
            self.main.wait_event(ready)
            if n + 1 < len(blocks):
                pending = self._fetch(kv[blocks[n + 1]])
            yield i, self.buffers[slot]
            self.free[slot] = self.main.record_event()  # the block that read it is queued


def forward(transformer, latents: torch.Tensor, t, context: torch.Tensor, kv: dict, skip: frozenset = frozenset(),
            stream: KvStream | None = None):  # fmt: skip
    """MOSSImageTransformer.forward for one image whose blocks also attend to a reference's cached
    K/V (`kv`, reference_kv's for this branch; through `stream` when they wait in pinned RAM): the
    sequence is the target and the text, the prediction covers the target alone."""
    _, _, height, width = latents.shape
    device = latents.device
    mod, head = _modulation(transformer, t, device)
    video = _embed(transformer, latents)
    rope = transformer.rope(height, width, context.shape[1], device).to(video.dtype)
    x = torch.cat((video, transformer.text_embedder(context, rope[:, height * width :])), 1)
    blocks = [i for i in range(len(transformer.layers)) if i not in skip]
    for i, cached in stream(kv, blocks) if stream is not None else ((i, kv[i]) for i in blocks):
        x = transformer.layers[i](x, rope, mod, kv=cached)
    x = transformer.final_norm_video(x[:, : height * width].to(transformer.final_norm_video.weight.dtype))
    x = x * (1 + head[:, 1, None]) + head[:, 0, None]
    x = transformer.final_linear_video(x.to(transformer.final_linear_video.weight.dtype))
    return x.transpose(1, 2).reshape(1, -1, height, width)


@timing.phase("sampling")
def sample(transformer, positive, negative, size, steps: int, cfg: float, shift: float,
           skip: int | None, seed: int, on_step=None, reference: torch.Tensor | None = None,
           init: torch.Tensor | None = None, strength: float = 1.0) -> torch.Tensor:  # fmt: skip
    """MOSSImagePipeline.__call__'s loop for one image: float32 noise from a CPU generator, CFG
    with the negative branch skipping block `skip`, fp32 Euler updates; at CFG 1 no negative
    branch and `negative` may be None. `reference`: a reference's latents (reference_latents),
    whose K/V each branch computes once for this image and reuses every step; without one the
    stock forward runs. `init` (init_latents of the image's size): the loop runs the last
    `strength` of the schedule from the init noised to that step's sigma (σ·noise + (1−σ)·init).
    Runs where the transformer is. Returns the latents."""
    from studio.engine.pipeline_moss_image import MOSSImageScheduler

    w, h = size
    device = next(transformer.parameters()).device
    scheduler = MOSSImageScheduler(shift=shift)
    scheduler.set_timesteps(steps, device=device)
    gen = torch.Generator("cpu").manual_seed(seed)
    latents = torch.randn((1, LATENT_CHANNELS, h // PATCH, w // PATCH), generator=gen, dtype=torch.float32).to(device)
    first = 0
    if init is not None:
        first = len(scheduler.timesteps) - max(1, round(len(scheduler.timesteps) * strength))
        sigma = float(scheduler.sigmas[first])
        latents = sigma * latents + (1 - sigma) * init.to(device, torch.float32)
        scheduler.set_begin_index(first)
    pos, neg = positive[None], (negative[None] if cfg != 1.0 else None)
    skip_kwargs = {"skip_layers": [skip]} if skip is not None else {}
    skipped = frozenset(skip_kwargs.get("skip_layers", ()))
    start = time.monotonic()
    if reference is not None:
        reference = reference.to(device)
        pos_kv = reference_kv(transformer, reference, pos.shape[1])
        neg_kv = reference_kv(transformer, reference, neg.shape[1], skipped) if neg is not None else None
        stream = KvStream(next(iter(pos_kv.values())), device) if device.type == "cuda" else None
        log.info("moss reference %dx%d: K/V of both branches in %.1f s", *reference.shape[-2:], time.monotonic() - start)
    n = len(scheduler.timesteps) - first
    for i, t in enumerate(scheduler.timesteps[first:]):
        timing.step()
        with torch.no_grad():
            if reference is None:
                prediction = transformer(latents, t, pos, return_dict=False)[0].float()
            else:
                prediction = forward(transformer, latents, t, pos, pos_kv, stream=stream).float()
            if cfg != 1.0:
                if reference is None:
                    uncond = transformer(latents, t, neg, return_dict=False, **skip_kwargs)[0].float()
                else:
                    uncond = forward(transformer, latents, t, neg, neg_kv, skipped, stream).float()
                prediction = uncond + cfg * (prediction - uncond)
        latents = scheduler.step(prediction, t, latents, return_dict=False)[0]
        del prediction
        if on_step is not None:
            on_step(i + 1, n)
    if device.type == "cuda":
        torch.cuda.synchronize()
    forwards = n * (2 if cfg != 1.0 else 1)
    took = time.monotonic() - start
    log.info("moss sampled %dx%d: %d forwards in %.1f s (%.3f s/forward)", w, h, forwards, took, took / forwards)
    return latents


@timing.phase("VAE decode")
def decode(vae, latents: torch.Tensor):
    """PIL RGB: the pipeline's batch-norm denormalisation and 2×2 unpatchify, then the VAE."""
    from diffusers.image_processor import VaeImageProcessor

    with torch.no_grad():
        z = latents.to(vae.dtype)
        bn, eps = vae.bn, vae.config.batch_norm_eps
        z = z * (bn.running_var + eps).sqrt().to(z).view(1, -1, 1, 1) + bn.running_mean.to(z).view(1, -1, 1, 1)
        b, c, h, w = z.shape
        z = z.reshape(b, c // 4, 2, 2, h, w).permute(0, 1, 4, 2, 5, 3).reshape(b, c // 4, 2 * h, 2 * w)
        image = vae.decode(z, return_dict=False)[0].clamp(-1, 1)
    return VaeImageProcessor(vae_scale_factor=16).postprocess(image, output_type="pil")[0]


@timing.phase("VAE encode")
def reference_latents(vae, picture) -> torch.Tensor:
    """(1, 128, h/16, w/16) latents of a reference (PIL), as ai-toolkit's _encode_ref_latents:
    downscaled (never up, bilinear) to REFERENCE_PIXELS, sides rounded to 16 (never past the picture's), encoded to the
    posterior mean, packed 2×2 as (c pi pj) and batch-norm normalised: the inverse of decode."""
    from torchvision.transforms.functional import to_tensor

    img = to_tensor(picture.convert("RGB"))[None]
    h, w = img.shape[2:]
    nh, nw = float(h), float(w)
    if h * w > REFERENCE_PIXELS:
        nh = math.sqrt(REFERENCE_PIXELS * h / w)
        nw = nh * w / h
    # ai-toolkit's rounding, but never past the picture's own side
    nh, nw = (max(PATCH, min(round(s / PATCH), o // PATCH) * PATCH) for s, o in ((nh, h), (nw, w)))
    if (nh, nw) != (h, w):
        img = F.interpolate(img, size=(nh, nw), mode="bilinear")
    return _encode(vae, img)


@timing.phase("VAE encode")
def init_latents(vae, picture, size: tuple[int, int]) -> torch.Tensor:
    """(1, 128, h/16, w/16) latents of an init picture (PIL) resized to the image's `size` (w, h), as reference_latents encodes."""
    from PIL import Image
    from torchvision.transforms.functional import to_tensor

    return _encode(vae, to_tensor(picture.convert("RGB").resize(size, Image.Resampling.LANCZOS))[None])


def _encode(vae, img: torch.Tensor) -> torch.Tensor:
    """Pixels (1, 3, h, w) in 0–1 to latents: the posterior mean, packed 2×2 as (c pi pj), batch-norm normalised."""
    device = next(vae.parameters()).device
    with torch.no_grad():
        z = vae.encode((img * 2 - 1).to(device, vae.dtype)).latent_dist.mode()
        b, c, zh, zw = z.shape
        z = z.reshape(b, c, zh // 2, 2, zw // 2, 2).permute(0, 1, 3, 5, 2, 4).reshape(b, c * 4, zh // 2, zw // 2)
        bn, eps = vae.bn, vae.config.batch_norm_eps
        z = (z - bn.running_mean.to(z).view(1, -1, 1, 1)) / (bn.running_var + eps).sqrt().to(z).view(1, -1, 1, 1)
    return z.float()


# --- the group ----------------------------------------------------------------------------------


@dataclass
class MossModels:
    transformer: Any  # MOSSImageTransformer, INT8 projections
    vae: Any  # AutoencoderKLFlux2, float32
    tokenizer: Any
    folder: Path

    def to(self, device) -> "MossModels":
        self.transformer.to(device)
        self.vae.to(device)
        for mod in self.transformer.modules():  # CharRef's runtime terms (lora.moss_apply) go along
            if getattr(mod, "loras", None):
                mod.loras = [(a.to(device), b.to(device), s) for a, b, s in mod.loras]
        return self


def load_vae(folder: Path, tiling: bool):
    from diffusers import AutoencoderKLFlux2
    from safetensors.torch import load_file

    vae = AutoencoderKLFlux2.from_config(AutoencoderKLFlux2.load_config(folder / "vae"))
    vae.load_state_dict(load_file(folder / VAE), strict=True)
    if tiling:
        # 512 px tiles: the default (1024) left a 1024² decode whole, 2.8 GiB on top of the resident
        # transformer's 5.3 (8.1 GiB allocated), which spilled past the card beside a 1.7 GB desktop.
        vae.enable_tiling()
        vae.tile_sample_min_size, vae.tile_latent_min_size = 512, 64
    return vae.eval().requires_grad_(False)


def load(folder: Path, variant: str, *, vae_tiling: bool = True) -> MossModels:
    from transformers import AutoTokenizer

    checkpoint = folder / VARIANTS[variant][1]
    missing = [str(p) for p in (checkpoint, folder / ENCODER, folder / VAE, *(folder / c for c in CONFIGS)) if not p.is_file()]
    if missing:
        raise FileNotFoundError(f"MOSS-Image files missing: {', '.join(missing)} ({FETCH})")
    from studio.engine.catalogue import ENTRIES
    from studio.engine.comic_dependencies import valid

    bundle = ENTRIES["moss-configs"]
    for name in bundle.files:
        if not valid(folder / name, bundle.expected_hash(name)):
            raise ValueError(f"Invalid pinned MOSS configuration: {name}")
    start = time.monotonic()
    config = json.loads((folder / "transformer/config.json").read_text(encoding="utf-8"))
    models = MossModels(load_transformer(checkpoint, config), load_vae(folder, vae_tiling),
                        AutoTokenizer.from_pretrained(folder / "tokenizer"), folder).to("cuda")  # fmt: skip
    log.info("moss %s loaded in %.0f s", variant, time.monotonic() - start)
    return models
