"""Pinned Panorama Qwen-Image 2.1 weights through native Diffusers, without ComfyUI.

The pinned workflow uses Euler, simple sigmas at shift 0.69, CFG 1, full denoising,
reference resolution 0, and (outpainting only) the panorama LoRA at strength 0.8.
"""

import gc
import json
import math
import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import torch
from torch import nn

from studio.engine import quant, timing
from studio.engine.catalogue import ENTRIES
from studio.engine.comic_dependencies import valid
from studio.engine.h3 import offload_all
from studio.engine.lora import read_header
from studio.engine.wan import fill

NAME = "qwen-image-2.1"
FOLDER = "diffusion_models/qwen-image-2.1"
REQUIRED = ("qwen21-transformer", "qwen21-encoder", "qwen21-vae", "qwen21-configs")
LORA = "qwen21-panorama-lora"
ANYANGLE = "qwen21-anyangle"


def missing(models: Path, outpaint=False, anyangle=False) -> list[str]:
    adapters = (ANYANGLE,) if anyangle else (LORA,) if outpaint else ()
    return [name for name in (*REQUIRED, *adapters)
            if not all(valid(models / ENTRIES[name].dir / ENTRIES[name].saved(f), ENTRIES[name].sha256)
                       if ENTRIES[name].sha256 else (models / ENTRIES[name].dir / ENTRIES[name].saved(f)).is_file()
                       for f in ENTRIES[name].files)]


def file(folder, name):
    entry = ENTRIES[name]
    return folder / entry.saved(entry.files[0])


def reference_size(width: int, height: int) -> tuple[int, int]:
    """The pinned TextEncodeQwenImage21 resolution=0 alignment, before both encoders."""
    return tuple(max(32, round(n / 32) * 32) for n in (width, height))


def check_cache_prefix(encoder_hidden_states, img_shapes):
    # Each condition-image slot expands to four latents; 8192 tokens hold 4 GiB of BF16 K/V.
    prefix = encoder_hidden_states.shape[1] + sum(math.prod(s) * 3 // 4 for s in img_shapes[0][:-1])
    if encoder_hidden_states.shape[0] != 1 or prefix > 8192:
        raise ValueError("Condition cache exceeds the 4 GiB prefix bound on 10 GB; disable the cache")


def simple_sigmas(steps: int, shift: float = .69) -> np.ndarray:
    t = (10000 - np.floor(np.arange(steps) * (10000 / steps))) / 10000
    return (math.exp(shift) / (math.exp(shift) + 1 / t - 1)).astype(np.float32)


class FusedMLP(nn.Module):
    def __init__(self, width: int, hidden: int):
        super().__init__()
        self.gate_up = nn.Linear(width, hidden * 2, bias=False)
        self.out = nn.Linear(hidden, width, bias=False)

    def forward(self, x):
        result = torch.empty_like(x)
        for start in range(0, x.shape[1], 256):
            gate, up = self.gate_up(x[:, start:start + 256]).chunk(2, dim=-1)
            result[:, start:start + 256] = self.out(torch.nn.functional.silu(gate) * up)
        return result


def transformer_model(config):
    from accelerate import init_empty_weights
    from diffusers import QwenImage21Transformer2DModel

    with init_empty_weights():
        model = QwenImage21Transformer2DModel.from_config(config)
        for block in model.transformer_blocks:
            old = block.img_mlp
            block.img_mlp = FusedMLP(old.gate_layer.in_features, old.gate_layer.out_features)
    return model


def vae_names(header: dict) -> dict[str, str]:
    from diffusers.loaders.single_file_utils import convert_wan_vae_to_diffusers

    names = {}
    for key in header:
        if key == "__metadata__":
            continue
        match = re.match(r"(encoder\.down|decoder\.up)samples\.(\d+)\.(?:down|up)samples\.(\d+)\.(.*)", key)
        if match:
            side, block, layer, tail = match.groups()
            is_up = side.startswith("decoder")
            if int(layer) == (3 if is_up else 2):
                prefix = f"{side}_blocks.{block}.{'up' if is_up else 'down'}sampler."
            else:
                prefix = f"{side}_blocks.{block}.resnets.{layer}."
            tail = tail.replace("shortcut.", "conv_shortcut.")
            for old, new in (("residual.0.", "norm1."), ("residual.2.", "conv1."),
                             ("residual.3.", "norm2."), ("residual.6.", "conv2.")):
                tail = tail.replace(old, new)
            names[prefix + tail] = key
        else:
            names.update(convert_wan_vae_to_diffusers({key: key}))
    return names


def checked_names(model, header, names, squeeze_time=False):
    state = model.state_dict()
    wanted = set(state)
    supplied = {key for key in names if not key.endswith(quant.QUANT_SUFFIXES)}
    if wanted != supplied:
        raise ValueError(f"Qwen checkpoint layout differs: missing {sorted(wanted - supplied)[:8]}, extra {sorted(supplied - wanted)[:8]}")
    unused = set(header) - set(names.values()) - {"__metadata__", ".comfy_attention.config"}
    if unused:
        raise ValueError(f"Unused Qwen checkpoint keys: {sorted(unused)[:8]}")
    for key in wanted:
        shape = header[names[key]]["shape"]
        if squeeze_time and len(shape) == 5 and shape[2] == 1:
            shape = shape[:2] + shape[3:]
        if list(state[key].shape) != shape:
            raise ValueError(f"Qwen checkpoint shape differs: {key}")
    return names


class QuantEmbedding(nn.Module):
    """Dequantize only the token rows, retaining the pinned encoder's embedding weights."""
    def __init__(self, weight, scale, group):
        super().__init__()
        self.weight = nn.Parameter(weight, requires_grad=False)
        self.register_buffer("scale", scale, persistent=False)
        self.group = group

    def forward(self, ids):
        values = self.weight[ids].float() * self.scale[ids]
        return (quant.rotate(values, self.group) if self.group else values).to(torch.bfloat16)


def encoder(folder):
    from accelerate import init_empty_weights
    from safetensors import safe_open
    from transformers import Qwen3VLConfig, Qwen3VLForConditionalGeneration

    config = Qwen3VLConfig.from_pretrained(folder / "text_encoder", local_files_only=True)
    config._attn_implementation = config.text_config._attn_implementation = config.vision_config._attn_implementation = "sdpa"
    with init_empty_weights():
        model = Qwen3VLForConditionalGeneration(config)
    # Only hidden states condition diffusion; vocabulary logits are not used.
    model.lm_head = nn.Identity()
    embed = model.model.language_model.embed_tokens
    model.model.language_model.embed_tokens = nn.Identity()
    path = file(folder, "qwen21-encoder")
    header, _ = read_header(path)
    ignored = {key for key in header if key.startswith(("lm_head.", "model.embed_tokens."))}
    names = {}
    for key in header:
        if key in ignored or key == "__metadata__":
            continue
        name = key.replace("model.layers.", "model.language_model.layers.").replace("model.norm.", "model.language_model.norm.")
        names[name] = key
    checked_names(model, {k: v for k, v in header.items() if k not in ignored}, names)
    fill(model, path, names, contiguous=False)
    with safe_open(str(path), framework="pt", device="cpu", backend="pread") as source:
        prefix = "model.embed_tokens."
        tensors = {prefix + suffix: source.get_tensor(prefix + suffix) for suffix in ("comfy_quant", "weight_scale")}
        if quant.layer_format(tensors, prefix) != quant.INT8:
            raise ValueError("Qwen embedding must use the pinned INT8 format")
        weight = source.get_tensor(prefix + "weight")
        if tuple(weight.shape) != (embed.num_embeddings, embed.embedding_dim):
            raise ValueError("Qwen embedding shape differs from the config")
        model.model.language_model.embed_tokens = QuantEmbedding(weight, quant.layer_scale(tensors, prefix), quant.convrot_group(tensors, prefix))
    return configure_offload(model)


def attach_lora(transformer, path: Path, strength: float):
    from safetensors.torch import load_file

    weights = load_file(str(path))
    used = set()
    terms = []
    for key in weights:
        suffix = next((s for s in (".lora_A.weight", ".lora_A.default.weight", ".lora_down.weight") if key.endswith(s)), None)
        if suffix is None:
            continue
        prefix = key[:-len(suffix)]
        name = prefix.removeprefix("diffusion_model.").removeprefix("model.diffusion_model.")
        module = transformer.get_submodule(name)
        if not isinstance(module, quant.QuantLinear):
            raise ValueError(f"Qwen LoRA target is not a quantized linear: {name}")
        up_key, alpha_key = prefix + suffix.replace("lora_A", "lora_B").replace("lora_down", "lora_up"), prefix + ".alpha"
        down, up = weights[key], weights[up_key]
        rank = down.shape[0]
        if down.shape[1] != module.in_features or up.shape != (module.out_features, rank):
            raise ValueError(f"Panorama LoRA shape differs: {name}")
        scale = strength * (float(weights[alpha_key]) / rank if alpha_key in weights else 1)
        terms.append((module, (down, up, scale)))
        used.update((key, up_key))
        if alpha_key in weights:
            used.add(alpha_key)
    if used != set(weights) or not terms:
        raise ValueError(f"Panorama LoRA layout is unsupported: {sorted(set(weights) - used)[:8]}")
    for module, term in terms:
        module.loras.append(term)


@torch.inference_mode()
def reshoot(pipe, images, prompt, seed, steps, cache, progress, cancel):
    """Resolution zero preserves each reference's own aligned dimensions in both encoders."""
    from diffusers.models.transformers.transformer_qwenimage21 import QwenImage21KVCache
    from PIL import Image

    images = [im.resize(reference_size(*im.size), Image.Resampling.LANCZOS) for im in images]
    width, height = images[-1].size
    device = torch.device("cuda")
    text, text_mask, image_mask = pipe.encode_prompt(image=images, prompt=prompt, device=device, num_images_per_prompt=1)
    pixels = [pipe.image_processor.preprocess(im, height=im.height, width=im.width).unsqueeze(2) for im in images]
    generator = torch.Generator(device="cpu").manual_seed(seed)
    latents, references = pipe.prepare_latents(pixels, 1, pipe.transformer.config.in_channels, height, width,
                                              text.dtype, device, generator)
    stride = pipe.vae_scale_factor
    shapes = [[(1, im.height // stride, im.width // stride) for im in [*images, images[-1]]]]
    image_mask = torch.cat([image_mask, image_mask.new_ones((1, latents.shape[1] // 4))], dim=1)
    state = QwenImage21KVCache(len(pipe.transformer.transformer_blocks)) if cache else None
    pipe.scheduler.set_timesteps(sigmas=simple_sigmas(steps).tolist(), device=device)
    pipe.scheduler.set_begin_index(0)
    for index, t in enumerate(pipe.scheduler.timesteps):
        cancel()
        prediction = pipe.transformer(hidden_states=torch.cat([references, latents], 1), timestep=t.expand(1).to(latents) / 1000,
                                      encoder_hidden_states=text, encoder_hidden_states_mask=text_mask, img_shapes=shapes,
                                      img_mask=image_mask, attention_kwargs={}, kv_cache=state,
                                      kv_cache_mode=("extract" if index == 0 else "cached") if cache else None, return_dict=False)[0]
        latents = pipe.scheduler.step(prediction[:, -latents.size(1):], t, latents, return_dict=False)[0].to(latents.dtype)
        progress((index + 1) / steps)
    cancel()
    latents = pipe._unpack_latents(latents, height, width, stride).to(pipe.vae.dtype)
    mean = latents.new_tensor(pipe.vae.config.latents_mean).view(1, -1, 1, 1, 1)
    std = latents.new_tensor(pipe.vae.config.latents_std).view(1, -1, 1, 1, 1)
    decoded = pipe.vae.decode(latents * std + mean, return_dict=False)[0][:, :, 0]
    return pipe.image_processor.postprocess(decoded, output_type="pil")[0]


@dataclass
class Models:
    pipe: object
    folder: Path

    def to(self, device):
        if str(device) == "cpu":
            self.release()
        return self

    def release(self):
        offload_all(self.pipe.vae)

    def run(self, image, prompt, seed, steps, cache, outpaint, progress, cancel, reference=None, strength=1.0):
        from PIL import Image

        size = reference_size(*image.size)
        if image.size != size:
            image = image.resize(size, Image.Resampling.LANCZOS)
        encode_prompt = self.pipe.encode_prompt

        def encode_then_load(*args, **kwargs):
            # Let Diffusers prepare the reference image and token masks before the handoff.
            cancel()
            with timing.phase("model load"):
                self.pipe.text_encoder = encoder(self.folder)
            try:
                with timing.phase("text encode"):
                    embeddings = encode_prompt(*args, **kwargs)
            except BaseException:
                # The traceback can keep a partially onloaded module alive after detaching it.
                offload_all(self.pipe.text_encoder)
                raise
            finally:
                self.pipe.text_encoder = None
                gc.collect()  # Diffusers offload hooks reference their own modules.
            cancel()
            with timing.phase("model load"):
                self.pipe.transformer = load_transformer(self.folder, outpaint, reference is not None, strength)
            return embeddings

        def step(pipe, index, timestep, values):
            cancel()
            progress((index + 1) / steps)
            return values

        self.pipe.encode_prompt = encode_then_load
        self.pipe.vae.whole_reference = outpaint or reference is not None
        try:
            if reference is not None:
                return reshoot(self.pipe, [reference, image], prompt, seed, steps, cache, progress, cancel)
            return self.pipe(prompt=prompt, image=image, width=image.width, height=image.height,
                             output_resolution=math.sqrt(image.width * image.height), true_cfg_scale=1,
                             num_inference_steps=steps, sigmas=simple_sigmas(steps).tolist(), use_kv_cache=cache,
                             generator=torch.Generator(device="cpu").manual_seed(seed), callback_on_step_end=step).images[0]
        except BaseException:
            if self.pipe.transformer is not None:
                offload_all(self.pipe.transformer)
            raise
        finally:
            self.pipe.vae.whole_reference = False
            self.pipe.encode_prompt = encode_prompt
            self.pipe.transformer = None
            gc.collect()
            self.release()
            torch.cuda.empty_cache()


def configure_offload(model, *, use_stream=False, **options):
    from diffusers.hooks import apply_group_offloading

    model.eval().requires_grad_(False)
    apply_group_offloading(model, onload_device=torch.device("cuda"), use_stream=use_stream,
                           **(options or {"offload_type": "leaf_level"}))
    return model


def load_transformer(folder, outpaint, anyangle=False, strength=1.0):
    transformer = transformer_model(json.loads((folder / "transformer/config.json").read_text(encoding="utf-8")))
    path = file(folder, "qwen21-transformer")
    header, _ = read_header(path)
    names = {key: key for key in header if key not in {"__metadata__", ".comfy_attention.config"}}
    fill(transformer, path, checked_names(transformer, header, names), contiguous=False)
    if outpaint:
        attach_lora(transformer, file(folder, LORA), .8)
    elif anyangle:
        attach_lora(transformer, file(folder, ANYANGLE), strength)
    # Keep a block resident across the MLP's token chunks.
    configure_offload(transformer, offload_type="block_level", num_blocks_per_group=1)
    forward = transformer.forward

    @timing.phase("sampling")
    def sample(*args, **kwargs):
        if kwargs.get("kv_cache_mode") == "extract":
            check_cache_prefix(kwargs["encoder_hidden_states"], kwargs["img_shapes"])
        timing.step()
        return forward(*args, **kwargs)

    transformer.forward = sample
    return transformer


def load(folder: Path):
    from accelerate import init_empty_weights
    from diffusers import FlowMatchEulerDiscreteScheduler, QwenImage21Pipeline
    from transformers import Qwen3VLProcessor
    from studio.engine.qwen21_vae import PanoramaVAE

    with init_empty_weights():
        vae = PanoramaVAE.from_config(PanoramaVAE.load_config(folder / "vae"))
    vae.bound_reference_normalization()
    path = file(folder, "qwen21-vae")
    header, _ = read_header(path)
    names = checked_names(vae, header, vae_names(header), squeeze_time=True)
    from safetensors import safe_open
    with safe_open(str(path), framework="pt", device="cpu", backend="pread") as source:
        state = {}
        for name, key in names.items():
            tensor = source.get_tensor(key)
            state[name] = (tensor.squeeze(2) if tensor.ndim == 5 else tensor).to(torch.bfloat16)
        vae.load_state_dict(state, strict=True, assign=True)
    vae.enable_tiling()
    # Pass the upstream simple grid unchanged; Diffusers must not shift it a second time.
    scheduler = FlowMatchEulerDiscreteScheduler(shift=1, use_dynamic_shifting=False, shift_terminal=None)
    pipe = QwenImage21Pipeline(scheduler=scheduler, vae=configure_offload(vae), text_encoder=None,
                              processor=Qwen3VLProcessor.from_pretrained(folder / "processor", local_files_only=True),
                              transformer=None)
    vae.encode = timing.phase("vae encode")(vae.encode)
    vae.decode = timing.phase("vae decode")(vae.decode)
    return Models(pipe, folder)
