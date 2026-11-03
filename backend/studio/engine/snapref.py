"""SnapRef on Anima: one reference picture keeps a character the same (comic plan 24).

A port of the SnapRef ComfyUI node (github.com/0ppxnhximxr/snapref, Apache-2.0 code; the weights
are CircleStone Labs Non-Commercial v1.2) onto the diffusers transformer. The mechanism, as the node:

- The reference is VAE-encoded, shrunk (never enlarged) to `megapixels`, sides floored to 16.
- It runs once through every block as a clean image (timestep 0) with the `ref` LoRA stream on, the
  file's mode embedding added to the normalised timestep embedding, and the empty caption as its
  context. Its RoPE positions sit at frame `ref_t` (10), centred on the target's latent grid. Each
  block's self-attention records its K/V after the QK norm and RoPE.
- Every target forward runs the `tgt` LoRA stream (self-attention q/k/v/out); a forward that reads
  the reference prepends the recorded K/V to its own. `strength` is a log bias on the reference
  keys (0 = as trained), merged by log-sum-exp so no mask is built. By default only the
  conditional pass reads it, so CFG pushes toward the reference.
- Ref guidance: both CFG passes read it, plus one extra unconditional pass without it; in x0
  space guided += (rg − 1)(uncond_ref − uncond_noref), then APG drops the update's component
  along the conditional prediction.

The file is trained on base Anima v1.0 (28 blocks). On 2.9B its modules go through the block map
LoRAs use (lora.load_block_map); the 12 inserted blocks get no LoRA but still record and read K/V,
as upstream's deploy/remap_anima29.py does. Installed at model load after the LLLites (their
linears are wrapped again) and before the step cache and compile, as lllite is.
"""

import contextlib
import hashlib
import json
import logging
import math
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

import torch
import torch.nn.functional as F
from diffusers.models.transformers.transformer_cosmos import (
    CosmosAttnProcessor2_0,
    CosmosTransformerBlock,
)
from torch import nn

from studio.engine import lora, quant, timing

log = logging.getLogger(__name__)

FORMAT = "anima_ref_kv/1"
STREAMS = ("ref", "tgt")
MAX_REFS = 2  # two leads of a panel, stitched side by side into one picture
# What sampling holds beyond the weights and the K/V cache at ~1 MP (measured in plan 24's VRAM check).
WORKING_GIB = 2.5
FALLBACK_MP = 0.5


class SnapRefError(Exception):
    pass


# --- the file ---------------------------------------------------------------------------------


def read_sums(path: Path) -> dict[str, str]:
    """A SHA256SUMS file (`<sha>  *./<path>` or `<sha>  <path>` lines) -> {path: sha}."""
    out = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        sha, name = line.split(maxsplit=1)
        out[name.lstrip("*").removeprefix("./")] = sha.lower()
    return out


_verified: dict[tuple, bool] = {}


def verify(path: Path) -> None:
    """The weights match the SHA256SUMS beside them (the pinned repository's); hashed once per
    (path, size, mtime)."""
    st = path.stat()
    key = (str(path), st.st_size, st.st_mtime_ns)
    if _verified.get(key):
        return
    sums_path = path.parent / "SHA256SUMS"
    if not sums_path.is_file():
        raise SnapRefError(f"{sums_path} is missing; run `python tools/fetch_models.py {path.parent.name}`")
    want = read_sums(sums_path).get(path.name)
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 22), b""):
            h.update(chunk)
    if want != h.hexdigest():
        raise SnapRefError(f"{path.name} does not match SHA256SUMS; run `python tools/fetch_models.py {path.parent.name}`")
    _verified[key] = True


@dataclass
class Weights:
    meta: dict
    ref_t: int
    modes: list[str]
    mode_embed: torch.Tensor | None  # [len(modes), hidden]
    # stream -> target original name in the model's numbering -> (down, up, scale)
    terms: dict[str, dict[str, tuple[torch.Tensor, torch.Tensor, float]]]


def plan(keys: list[str], blocks: int, block_map: list[int] | None) -> dict[str, tuple[str, str]]:
    """lora_down key -> (stream, target original name in the model's numbering)."""
    out = {}
    for k in keys:
        if not k.endswith(".lora_down"):
            continue
        prefix, stream, rest = k[: -len(".lora_down")].split(".", 2)
        if prefix != "anima_ref_kv" or stream not in STREAMS or not rest.startswith("blocks."):
            raise SnapRefError(f"unexpected key {k}")
        _, b, target = rest.split(".", 2)
        b = int(b)
        if block_map is not None:
            b = block_map[b]
        if b >= blocks:
            raise SnapRefError(f"{k}: block {b} beyond the model's {blocks}")
        out[k] = (stream, f"blocks.{b}.{target}")
    return out


def load(path: Path, blocks: int, block_map_path: Path) -> Weights:
    from safetensors import safe_open

    verify(path)
    header, meta = lora.read_header(path)
    info = json.loads(meta.get("anima_ref_kv") or meta.get("snapref") or "{}")
    if info.get("format") != FORMAT:
        raise SnapRefError(f"{path.name} is not an {FORMAT} adapter")
    n = 1 + max(int(k.split(".")[3]) for k in header if k.endswith(".lora_down"))
    block_map = None if n == blocks else lora.load_block_map(block_map_path)
    if block_map is not None and n != len(block_map):
        raise SnapRefError(f"{path.name} covers {n} blocks; the block map places {len(block_map)}")
    terms: dict = {s: {} for s in STREAMS}
    with safe_open(path, framework="pt", device="cpu") as f:
        for k, (stream, target) in plan(list(header), blocks, block_map).items():
            root = k[: -len("lora_down")]
            down, up = f.get_tensor(root + "lora_down"), f.get_tensor(root + "lora_up")
            alpha = float(f.get_tensor(root + "alpha"))
            terms[stream][target] = (down.to(torch.bfloat16), up.to(torch.bfloat16), alpha / down.shape[0])
        embed = f.get_tensor("anima_ref_kv.mode_embed") if "anima_ref_kv.mode_embed" in header else None
    return Weights(info, int(info.get("ref_t", 10)), list(info.get("modes", ["cs"])), embed, terms)


# --- the attachment ---------------------------------------------------------------------------


class _Termed:
    """A linear with SnapRef's LoRA terms of the active stream added to its output; empty, it is
    the layer. The input is the layer's own (an LLLite correction, inside, does not reach it), as
    the node's forward hook sees it."""

    snapref: list

    def forward(self, x, *args, **kwargs):
        y = super().forward(x, *args, **kwargs)
        for down, up, scale in self.snapref:
            y = y + F.linear(F.linear(x, down), up) * scale
        return y


_classes: dict[type, type] = {}


def _termed(cls: type) -> type:
    if cls not in _classes:
        _classes[cls] = type(f"SnapRef{cls.__name__}", (_Termed, cls), {})
    return _classes[cls]


TERMED = (nn.Linear, quant.QuantLinear)


@dataclass
class _Read:
    """What a forward's self-attention does with the reference: nothing (None), record its K/V, or
    read them. One object for the model's life, shared by every processor, so a compiled graph
    guards on `mode` alone."""

    mode: str | None = None  # None | "record" | "read"
    record: list | None = None
    cache: list | None = None  # per block (k, v), [1, H, S_ref, D]
    bias: float = 0.0


class Processor(CosmosAttnProcessor2_0):
    """attn1's processor: as shipped while `read` is None; otherwise records or prepends."""

    def __init__(self, index: int, read: _Read):
        super().__init__()
        self.index, self.read = index, read

    def __call__(self, attn, hidden_states, encoder_hidden_states=None, attention_mask=None, image_rotary_emb=None):
        if self.read.mode is None:
            return super().__call__(attn, hidden_states, encoder_hidden_states, attention_mask, image_rotary_emb)
        return self._with_reference(attn, hidden_states, image_rotary_emb)

    @torch.compiler.disable  # the cache's shape changes with every reference: no graph to trace
    def _with_reference(self, attn, x, rope):
        from diffusers.models.attention_dispatch import dispatch_attention_fn
        from diffusers.models.embeddings import apply_rotary_emb

        q, k, v = (proj(x).unflatten(2, (attn.heads, -1)).transpose(1, 2) for proj in (attn.to_q, attn.to_k, attn.to_v))
        q, k = attn.norm_q(q), attn.norm_k(k)
        if rope is not None:
            q = apply_rotary_emb(q, rope, use_real=True, use_real_unbind_dim=-2)
            k = apply_rotary_emb(k, rope, use_real=True, use_real_unbind_dim=-2)
        r = self.read
        if r.mode == "record":
            r.record[self.index] = (k, v)
        elif r.bias == 0.0:
            kr, vr = (t.expand(k.shape[0], -1, -1, -1).to(k.dtype) for t in r.cache[self.index])
            k, v = torch.cat([kr, k], dim=2), torch.cat([vr, v], dim=2)
        else:
            kr, vr = (t.expand(k.shape[0], -1, -1, -1).to(k.dtype) for t in r.cache[self.index])
            out = biased_attention(q, k, v, kr, vr, r.bias)
            return attn.to_out[1](attn.to_out[0](out.transpose(1, 2).flatten(2, 3)))
        out = dispatch_attention_fn(q.transpose(1, 2), k.transpose(1, 2), v.transpose(1, 2), dropout_p=0.0, is_causal=False)
        return attn.to_out[1](attn.to_out[0](out.flatten(2, 3).type_as(q)))


def _lse_attention(q, k, v):
    """Attention with its log-sum-exp; [B, H, S, D] -> out (fp32), lse [B, H, S, 1]. The fused
    kernel on CUDA half types; the plain softmax elsewhere (CPU tests)."""
    if q.is_cuda and q.dtype in (torch.float16, torch.bfloat16):
        out, lse = torch.ops.aten._scaled_dot_product_efficient_attention(q, k, v, None, True, 0.0, False)[:2]
        return out.float(), lse.float()[..., : q.shape[2], None]
    s = (q.float() @ k.float().transpose(-1, -2)) / math.sqrt(q.shape[-1])
    lse = torch.logsumexp(s, dim=-1, keepdim=True)
    return torch.exp(s - lse) @ v.float(), lse


def biased_attention(q, k, v, kr, vr, bias: float):
    """softmax over [K_ref + bias; K] without a mask: the two groups attended apart, merged by
    their log-sum-exp. [B, H, S, D] in; [B, H, S, D] out in q's dtype."""
    out_r, lse_r = _lse_attention(q, kr, vr)
    out_t, lse_t = _lse_attention(q, k, v)
    lse_r = lse_r + bias
    m = torch.maximum(lse_r, lse_t)
    wr, wt = torch.exp(lse_r - m), torch.exp(lse_t - m)
    return ((wr * out_r + wt * out_t) / (wr + wt)).to(q.dtype)


def rope_at(rope, t: torch.Tensor, h: torch.Tensor, w: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
    """diffusers' CosmosRotaryPosEmbed (cos, sin) at explicit per-token positions."""

    def freqs(dim: int, factor: float) -> torch.Tensor:
        r = torch.arange(0, dim, 2, device=t.device, dtype=torch.float32)[: dim // 2] / dim
        return 1.0 / ((10000.0 * factor) ** r)

    emb_t = torch.outer(t.float(), freqs(rope.dim_t, rope.t_ntk_factor))
    emb_h = torch.outer(h.float(), freqs(rope.dim_h, rope.h_ntk_factor))
    emb_w = torch.outer(w.float(), freqs(rope.dim_w, rope.w_ntk_factor))
    f = torch.cat([emb_t, emb_h, emb_w] * 2, dim=-1)
    return torch.cos(f), torch.sin(f)


@dataclass
class Reference:
    """One job's reference: a picture (two leads already stitched), as the node's inputs."""

    image: object  # PIL RGB
    strength: float = 0.0  # log bias on the reference keys
    mode: str = "cs"  # cs: character and style; char: character only
    megapixels: float = 1.0
    guidance: float | None = None  # ref guidance's rg; None = off
    in_uncond: bool = False


@dataclass
class _Active:
    ref: Reference
    cache: list
    tokens: int


@dataclass
class State:
    path: Path
    block_map_path: Path
    linears: dict[str, _Termed]  # target original name -> wrapped linear
    read: _Read
    weights: Weights | None = None
    tgt: dict = field(default_factory=dict)  # the target stream's terms on the GPU, kept: one graph per file
    active: _Active | None = None
    _key: tuple | None = field(default=None, repr=False)


def install(pipe, path: Path, block_map_path: Path) -> None:
    """Called once by the model loader, after lllite.install and before the step cache and compile.
    Every block's attn1 gets a Processor and every linear a file could target is wrapped once, so
    the module structure a compiled graph traced over never changes; inert until `apply`."""
    linears = {}
    for name, mod in pipe.transformer.named_modules():
        if isinstance(mod, TERMED) and name.startswith("transformer_blocks."):
            orig = lora.original_name(name)
            mod.__class__ = _termed(type(mod))  # same parameters and names; LoRAs and LLLites still find it
            mod.snapref = []
            linears[orig] = mod
    read = _Read()
    for i, block in enumerate(pipe.transformer.transformer_blocks):
        block.attn1.set_processor(Processor(i, read))
    pipe.studio_snapref = State(path, block_map_path, linears, read)


def available(pipe) -> bool:
    state = getattr(pipe, "studio_snapref", None)
    return state is not None and state.path.is_file()


def _weights(state: State, blocks: int) -> Weights:
    st = state.path.stat()
    key = (str(state.path), st.st_mtime_ns)
    if state._key != key:
        w = load(state.path, blocks, state.block_map_path)
        missing = (w.terms["ref"].keys() | w.terms["tgt"].keys()) - state.linears.keys()
        if missing:
            raise SnapRefError(f"{state.path.name}: no transformer linear for {sorted(missing)[:3]}")
        state.weights, state._key, state.tgt = w, key, {}
    return state.weights


def _set_stream(state: State, stream: str | None, device=None, dtype=None) -> None:
    """The linears' terms, in the model's device and dtype: the `ref` stream moved there for one
    encode, the `tgt` stream's copies kept for the file's life; None switches them off."""
    def placed(terms: dict) -> dict:
        return {n: (d.to(device, dtype), u.to(device, dtype), s) for n, (d, u, s) in terms.items()}

    if stream == "tgt" and not state.tgt:
        state.tgt = placed(state.weights.terms["tgt"])
    terms = {"tgt": state.tgt, None: {}}.get(stream)
    if terms is None:
        terms = placed(state.weights.terms[stream])
    for name, linear in state.linears.items():
        t = terms.get(name)
        linear.snapref = [] if t is None else [t]


def _set_read(state: State, mode: str | None, record: list | None = None, cache: list | None = None,
              bias: float = 0.0) -> None:
    r = state.read
    r.mode, r.record, r.cache, r.bias = mode, record, cache, bias


def shrink(image, megapixels: float):
    """Shrunk (never enlarged) to `megapixels`, aspect kept, sides floored to 16, Lanczos."""
    from PIL import Image

    w, h = image.size
    s = min(1.0, math.sqrt(megapixels * 1024 * 1024 / (w * h)))
    size = max(16, int(w * s) // 16 * 16), max(16, int(h * s) // 16 * 16)
    return image if size == image.size else image.resize(size, Image.Resampling.LANCZOS)


def stitch(images: list):
    """Side by side at the first picture's height (Lanczos), left to right in list order."""
    from PIL import Image

    h = images[0].height
    parts = [im if im.height == h else im.resize((max(1, round(im.width * h / im.height)), h), Image.Resampling.LANCZOS)
             for im in images]  # fmt: skip
    out = Image.new("RGB", (sum(p.width for p in parts), h), "white")
    x = 0
    for p in parts:
        out.paste(p.convert("RGB"), (x, 0))
        x += p.width
    return out


def kv_bytes(transformer, tokens: int) -> int:
    """The K/V cache of a reference of `tokens` latent patches: every block, K and V, bf16."""
    c = transformer.config
    return len(transformer.transformer_blocks) * 2 * tokens * c.num_attention_heads * c.attention_head_dim * 2


def tokens_at(image, megapixels: float) -> int:
    w, h = shrink(image, megapixels).size
    return (h // 16) * (w // 16)


def fits(transformer, tokens: int) -> bool:
    """Whether the cache and sampling's working set fit in what the card has left."""
    if not torch.cuda.is_available():
        return True
    free, _ = torch.cuda.mem_get_info()
    free += torch.cuda.memory_reserved() - torch.cuda.memory_allocated()
    return kv_bytes(transformer, tokens) + WORKING_GIB * 1024**3 <= free


@torch.no_grad()
def encode(pipe, w: Weights, latent: torch.Tensor, context: torch.Tensor, target_hw: tuple[int, int], mode: str) -> list:
    """Each block's (k, v) of the reference stream; latent [1, C, 1, h, w] normalised, context the
    empty caption's conditioning. Runs the blocks' own forwards: no step-cache hook, no compiled graph."""
    tr = pipe.transformer
    state: State = pipe.studio_snapref
    dtype, dev = tr.dtype, latent.device
    x = latent.to(dtype)
    if tr.config.concat_padding_mask:
        x = torch.cat([x, torch.zeros_like(x[:, :1])], dim=1)
    _, _, _, hl, wl = latent.shape
    _, p_h, p_w = tr.config.patch_size
    hp, wp = hl // p_h, wl // p_w
    h0 = round((target_hw[0] // p_h) / 2 - hp / 2)
    w0 = round((target_hw[1] // p_w) / 2 - wp / 2)
    hh, ww = torch.meshgrid(torch.arange(hp, device=dev) + h0, torch.arange(wp, device=dev) + w0, indexing="ij")
    rope = rope_at(tr.rope, torch.full_like(hh, w.ref_t).flatten(), hh.flatten(), ww.flatten())
    hidden = tr.patch_embed(x).flatten(1, 3)
    temb, embedded = tr.time_embed(hidden, torch.zeros(1, device=dev))
    if w.mode_embed is not None and mode in w.modes:
        embedded = embedded + w.mode_embed[w.modes.index(mode)].to(embedded)[None]
    if tr.config.use_crossattn_projection:
        context = tr.crossattn_proj(context)
    record = [None] * len(tr.transformer_blocks)
    _set_read(state, "record", record=record)
    _set_stream(state, "ref", dev, dtype)
    try:
        # As MiniTrainDIT: an fp32 residual stream under fp16 compute (fp16 overflows to NaN K/V);
        # bf16 keeps its own, as the node does.
        h = hidden.float() if hidden.dtype == torch.float16 else hidden
        for block in tr.transformer_blocks:
            h = CosmosTransformerBlock.forward(block, h, context, embedded, temb, rope, None, None)
    finally:
        _set_read(state, None)
        _set_stream(state, None)
    return record


def apply(pipe, ref: Reference, size: tuple[int, int], *, path: Path | None = None) -> Reference:
    """Apply one request's pinned adapter, restoring the configured path even on failure."""
    state: State = pipe.studio_snapref
    configured = state.path
    try:
        if path is not None:
            state.path = path
        return _apply(pipe, ref, size)
    finally:
        state.path = configured


def _apply(pipe, ref: Reference, size: tuple[int, int]) -> Reference:
    """Load (once per file), encode the reference for a target of `size` pixels, and switch the
    target stream on. Returns the reference as it ran: at FALLBACK_MP, with a timing note, when
    the cache at the asked size would not fit on the card."""
    from studio.engine import prompt
    from studio.pipelines.anima_base import encode as vae_encode

    state: State = pipe.studio_snapref
    tr = pipe.transformer
    clear(pipe)
    w = _weights(state, len(tr.transformer_blocks))
    timing.note(f"SnapRef: {state.path.name}, mode {ref.mode}, strength {ref.strength:g}")
    if ref.mode not in w.modes:
        raise SnapRefError(f"mode {ref.mode!r}; the file has {w.modes}")
    if ref.megapixels > FALLBACK_MP and not fits(tr, tokens_at(ref.image, ref.megapixels)):
        timing.note(f"참고 그림 {ref.megapixels:g} MP의 K/V가 VRAM에 맞지 않아 {FALLBACK_MP:g} MP로 낮춤")
        ref = Reference(**{**ref.__dict__, "megapixels": FALLBACK_MP})
    with timing.phase("reference encode"):
        latent = vae_encode(pipe, shrink(ref.image.convert("RGB"), ref.megapixels)).to(tr.device)
        context = prompt.encode(pipe, "")
        cache = encode(pipe, w, latent, context, (size[1] // 8, size[0] // 8), ref.mode)
    state.active = _Active(ref, cache, cache[0][0].shape[2])
    _set_stream(state, "tgt", tr.device, tr.dtype)
    return ref


def clear(pipe) -> None:
    state: State | None = getattr(pipe, "studio_snapref", None)
    if state is None:
        return
    _set_read(state, None)
    if state.weights is not None:
        _set_stream(state, None)
    state.active = None


@contextlib.contextmanager
def _reading(state: State, on: bool) -> Iterator[None]:
    a = state.active
    if on:
        _set_read(state, "read", cache=a.cache, bias=a.ref.strength)
    try:
        yield
    finally:
        _set_read(state, None)


def apg(guided: torch.Tensor, pos: torch.Tensor) -> torch.Tensor:
    """APG: the update's component parallel to the conditional prediction dropped (x0 space)."""
    dims = tuple(range(1, pos.ndim))
    update = (guided - pos).double()
    unit = F.normalize(pos.double().flatten(1), dim=1).view_as(pos)
    return pos + (update - (update * unit).sum(dim=dims, keepdim=True) * unit).to(pos.dtype)


def denoise(fields: dict, components, block_state, i: int, t) -> tuple:
    """AnimaLoopDenoiser's step with the reference read per pass, and ref guidance's extra pass."""
    state: State = components.studio_snapref
    ref, g, tr = state.active.ref, components.guider, components.transformer
    g.set_state(step=i, num_inference_steps=block_state.num_inference_steps, timestep=t)
    batches = g.prepare_inputs_from_block_state(block_state, fields)

    def forward(batch, on: bool):
        g.prepare_models(tr)  # names the step cache's pass, as the shipped loop
        try:
            with _reading(state, on):
                return tr(hidden_states=block_state.latent_model_input, timestep=block_state.timestep,
                          padding_mask=block_state.padding_mask, return_dict=False,
                          **{k: getattr(batch, k).to(block_state.dtype) for k in fields})[0]  # fmt: skip
        finally:
            g.cleanup_models(tr)

    guided = ref.guidance is not None
    for n, batch in enumerate(batches):
        batch.noise_pred = forward(batch, n == 0 or ref.in_uncond or guided)
    out = g(batches)[0]
    if guided:
        base = forward(batches[-1], False)  # uncond (cond under no CFG) without the reference
        sigma = float(components.scheduler.sigmas[i])
        x = block_state.latents.float()
        x0 = lambda v: x - sigma * v.float()  # flow: x0 = x - sigma * v
        mixed = x0(out) + (ref.guidance - 1.0) * (x0(batches[-1].noise_pred) - x0(base))
        out = ((x - apg(mixed, x0(batches[0].noise_pred))) / sigma).to(out.dtype)
    block_state.noise_pred = out
    return components, block_state


def active(pipe) -> bool:
    state = getattr(pipe, "studio_snapref", None)
    return state is not None and state.active is not None


def guided(pipe) -> bool:
    return active(pipe) and pipe.studio_snapref.active.ref.guidance is not None
