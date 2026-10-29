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
chat-templated prompt, what MOSS conditions on. The file's vision tower, lm_head and MTP head are
unused by text prompts.
"""

import json
import logging
import time
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from types import MethodType
from typing import Any

import torch
from torch import nn

from studio.engine import quant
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
TEXT = "model.language_model."
UNUSED = ("model.visual.", "lm_head.", "mtp.")  # in the encoder file, unread for a text prompt
MAX_TOKENS = 4096  # the pipeline's max_sequence_length
EMBEDS = 8  # prompts whose encodings are kept (the empty negative is one)


class MossLoadError(RuntimeError):
    pass


# --- the transformer ----------------------------------------------------------------------------


def _block_forward(self, x, rope, modulation):
    """The vendored block's math on the fused projections. The original casts to its q weight's
    dtype, int8 here; the stream is bf16 throughout already."""
    from studio.engine.pipeline_moss_image import _attention, _situ

    shift_a, scale_a, gate_a, shift_f, scale_f, gate_f = modulation.unbind(1)
    y = self.norm1(x) * (1 + scale_a[:, None]) + shift_a[:, None]
    q, k, v = self.proj["qkv"](y).chunk(3, -1)
    q = self.q_norm(q.unflatten(-1, (self.heads, -1))).flatten(2)
    k = self.k_norm(k.unflatten(-1, (self.heads, -1))).flatten(2)
    x = x + self.proj["o"](_attention(q, k, v, rope, self.heads)) * gate_a[:, None]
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


def token_ids(tokenizer, prompt: str) -> list[int]:
    """The prompt as MOSSImagePipeline.encode_prompt tokenizes it: one user turn, chat-templated."""
    text = tokenizer.apply_chat_template(
        [{"role": "user", "content": prompt}], tokenize=False, add_generation_prompt=True, enable_thinking=True
    )
    return tokenizer(text, truncation=True, max_length=MAX_TOKENS)["input_ids"]


def encode(folder: Path, ids: list[int]) -> torch.Tensor:
    """(n, 4096) bf16 on the GPU: Qwen3.5-9B's last hidden state for one tokenized prompt, streamed
    from the INT8 file layer by layer."""
    from accelerate import init_empty_weights
    from transformers import AutoConfig, Qwen3_5TextModel

    path = folder / ENCODER
    if not path.is_file():
        raise FileNotFoundError(f"MOSS text encoder missing: {path} ({FETCH})")
    start = time.monotonic()
    config = AutoConfig.from_pretrained(folder / "text_encoder").text_config
    config._attn_implementation = "sdpa"
    with init_empty_weights():
        model = Qwen3_5TextModel(config)
    for param in model.parameters():  # still meta: the dtype each layer's weights arrive in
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
        with torch.no_grad():
            h = model(input_ids=torch.tensor([ids], device="cuda"), use_cache=False).last_hidden_state[0]
    del model
    torch.cuda.empty_cache()
    log.info("moss encoder: %d tokens in %.1f s", len(ids), time.monotonic() - start)
    return h.to(torch.bfloat16)


# ponytail: one LRU for the process, shared by Base and SFT (one encoder); keyed by the prompt text.
_embeds: OrderedDict[str, torch.Tensor] = OrderedDict()


def embeds(models: "MossModels", prompt: str) -> torch.Tensor:
    """The prompt's encoding on the GPU, encoded once and kept for the next jobs (on the CPU)."""
    if prompt not in _embeds:
        _embeds[prompt] = encode(models.folder, token_ids(models.tokenizer, prompt)).cpu()
        while len(_embeds) > EMBEDS:
            _embeds.popitem(last=False)
    _embeds.move_to_end(prompt)
    return _embeds[prompt].to("cuda")


# --- sampling and decoding ----------------------------------------------------------------------


def sample(transformer, positive, negative, size, steps: int, cfg: float, shift: float,
           skip: int | None, seed: int, on_step=None) -> torch.Tensor:  # fmt: skip
    """MOSSImagePipeline.__call__'s loop for one image: float32 noise from a CPU generator, CFG
    with the negative branch skipping block `skip`, fp32 Euler updates; at CFG 1 no negative
    branch and `negative` may be None. Runs where the transformer is. Returns the latents."""
    from studio.engine.pipeline_moss_image import MOSSImageScheduler

    w, h = size
    device = next(transformer.parameters()).device
    scheduler = MOSSImageScheduler(shift=shift)
    scheduler.set_timesteps(steps, device=device)
    gen = torch.Generator("cpu").manual_seed(seed)
    latents = torch.randn((1, LATENT_CHANNELS, h // PATCH, w // PATCH), generator=gen, dtype=torch.float32).to(device)
    pos, neg = positive[None], (negative[None] if cfg != 1.0 else None)
    skip_kwargs = {"skip_layers": [skip]} if skip is not None else {}
    n = len(scheduler.timesteps)
    start = time.monotonic()
    for i, t in enumerate(scheduler.timesteps):
        with torch.no_grad():
            prediction = transformer(latents, t, pos, return_dict=False)[0].float()
            if cfg != 1.0:
                uncond = transformer(latents, t, neg, return_dict=False, **skip_kwargs)[0].float()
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
    start = time.monotonic()
    config = json.loads((folder / "transformer/config.json").read_text(encoding="utf-8"))
    models = MossModels(load_transformer(checkpoint, config), load_vae(folder, vae_tiling),
                        AutoTokenizer.from_pretrained(folder / "tokenizer"), folder).to("cuda")  # fmt: skip
    log.info("moss %s loaded in %.0f s", variant, time.monotonic() - start)
    return models
