"""Freefield's FLUX.3 Klein flow map, original INT8 projections and packed FLUX.2 VAE."""

import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import torch
from PIL import Image
from safetensors import safe_open
from torch import nn

from studio.engine import moss, quant, timing, wan
from studio.engine.catalogue import ENTRIES
from studio.engine.comic_dependencies import valid
from studio.engine.lora import read_header
from studio.engine.qwen21 import QuantEmbedding, configure_offload, simple_sigmas
from studio.engine.sampling import Inpaint, KSampler

NAME = "flux3-klein"
DIT = "freefield-flux3-image-klein-int8-convrot"
TEXT = "freefield-qwen3vl_4b_int8_convrot"
VAE = "freefield-flux2-vae"
FILES = (DIT, TEXT, VAE, "flux3-config", "flux3-tokenizer")


def paths(models: Path, *, verify: bool):
    result = {}
    for name in FILES:
        entry = ENTRIES[name]
        path = models / entry.dir / entry.saved(entry.files[0])
        if not path.is_file() or not path.stat().st_size or (verify and not valid(path, entry.sha256)):
            raise ValueError(f"Missing or invalid {path.name}. Run python tools/fetch_models.py {name}")
        result[name] = path
    return result


def transformer(path):
    from diffusers import Flux3Transformer2DModel
    from diffusers.loaders.single_file_utils import convert_flux3_transformer_checkpoint_to_diffusers as convert
    from diffusers.models.transformers.transformer_flux3 import Flux3Attention

    with torch.device("meta"):
        model = Flux3Transformer2DModel(flow_map=True)
        for attn in [m for m in model.modules() if isinstance(m, Flux3Attention)]:
            size = attn.to_q.in_features
            attn.to_qkv = nn.Linear(size, 3 * size, bias=False)
            del attn.to_q, attn.to_k, attn.to_v
            attn.fused_projections = True
    names = {}
    for key in read_header(path)[0]:
        if key.endswith("comfy_attention.config"):
            continue
        prefix, _, suffix = key.rpartition(".")
        canonical = prefix + ".weight" if key.endswith(quant.QUANT_SUFFIXES) else key
        # Diffusers also swaps the two output modulation rows. Apply that transform after loading.
        dest = next(iter(convert({canonical: torch.empty(2, device="meta")})))
        if dest.endswith(".qkv.weight"):
            dest = dest.removesuffix(".qkv.weight") + ".attn.to_qkv.weight"
        if key.endswith(quant.QUANT_SUFFIXES):
            dest = dest.removesuffix("weight") + suffix
        names[dest] = key
    wan.fill(model, path, names, contiguous=False)
    with torch.no_grad():
        shift, scale = model.norm_out.linear.weight.chunk(2)
        model.norm_out.linear.weight.copy_(torch.cat((scale, shift)))
    model._group_offload_block_modules = ["mode_blocks"]
    return configure_offload(model, offload_type="block_level", num_blocks_per_group=1,
                             use_stream=True, low_cpu_mem_usage=True)


def text_encoder(files):
    from accelerate import init_empty_weights
    from transformers import Qwen3VLConfig, Qwen3VLTextModel

    config = Qwen3VLConfig.from_json_file(str(files["flux3-config"])).text_config
    config._attn_implementation = "sdpa"
    with init_empty_weights():
        model = Qwen3VLTextModel(config)
    model.embed_tokens = nn.Identity()
    path = files[TEXT]
    header = read_header(path)[0]
    names, other = moss.encoder_names(header)
    if other:
        raise ValueError(f"Unknown FLUX encoder tensors: {other[:5]}")
    wan.fill(model, path, {k: v for k, v in names.items() if not k.startswith("embed_tokens.")},
             contiguous=False, stream_blocks="layers")
    with safe_open(str(path), framework="pt", device="cpu", backend="pread") as f:
        prefix = moss.TEXT + "embed_tokens."
        meta = {k: f.get_tensor(k) for k in header if k.startswith(prefix) and k.endswith(quant.QUANT_SUFFIXES)}
        weight = f.get_tensor(prefix + "weight")
        if quant.layer_format(meta, prefix) != quant.INT8 or weight.shape != (config.vocab_size, config.hidden_size):
            raise ValueError("Incompatible FLUX text embedding")
        model.embed_tokens = QuantEmbedding(weight, quant.layer_scale(meta, prefix), quant.convrot_group(meta, prefix))
    return configure_offload(model, offload_type="block_level", num_blocks_per_group=1,
                             use_stream=True, low_cpu_mem_usage=True)


def autoencoder(path):
    from diffusers import AutoencoderKLFlux2
    from diffusers.loaders.single_file_utils import convert_ldm_vae_checkpoint
    from safetensors.torch import load_file

    with torch.device("meta"):
        vae = AutoencoderKLFlux2()
    weights = load_file(str(path))
    for component, conv in (("encoder", "quant_conv"), ("decoder", "post_quant_conv")):
        for key in ("weight", "bias"):
            weights[f"{conv}.{key}"] = weights.pop(f"{component}.{conv}.{key}")
    state = convert_ldm_vae_checkpoint(weights, vae.config)
    state.update({k: v for k, v in weights.items() if k.startswith("bn.")})
    vae.load_state_dict(state, assign=True, strict=True)
    vae.enable_tiling()
    return vae.eval().requires_grad_(False).to(torch.bfloat16)


def encode_prompt(model, tokenizer, prompt):
    text = prompt if prompt.startswith("<|im_start|>") else f"<|im_start|>user\n{prompt}<|im_end|>\n<|im_start|>assistant\n"
    ids = tokenizer.encode(text, add_special_tokens=False).ids
    padding = -len(ids) % 80
    tokens = torch.tensor([ids + [151643] * padding], device="cuda")
    mask = torch.arange(tokens.shape[1], device="cuda")[None, :] < len(ids)
    positions = (mask.long().cumsum(-1) - 1).masked_fill(~mask, 1)
    try:
        output = model(input_ids=tokens, attention_mask=mask.long(), position_ids=positions[None].expand(4, -1, -1),
                       use_cache=False, output_hidden_states=True)
    finally:
        from studio.engine.h3 import offload_all
        offload_all(model)
    return torch.cat([output.hidden_states[i] for i in range(4, 33, 4)], dim=-1)


def reference_pixels(image):
    # ReferenceMultiLatent resizes to one megapixel, then the VAE center-crops to its spatial stride.
    scale = math.sqrt(1024**2 / (image.width * image.height))
    width, height = max(1, round(image.width * scale)), max(1, round(image.height * scale))
    if min(width, height) < 16:
        raise ValueError("Reference aspect ratio leaves less than one latent patch")
    image = image.resize((width, height), Image.Resampling.LANCZOS)
    x, y = width % 16 // 2, height % 16 // 2
    image = image.crop((x, y, x + width // 16 * 16, y + height // 16 * 16))
    return torch.from_numpy(np.array(image)).permute(2, 0, 1)[None].float().div_(255)


def megapixel_canvas(image):
    scale = math.sqrt(1024**2 / (image.width * image.height))
    size = tuple(round(side * scale / 16) * 16 for side in image.size)
    if min(size) < 16:
        raise ValueError("Source aspect ratio leaves less than one latent patch")
    return image.resize(size, Image.Resampling.LANCZOS)


def masked_canvas(pictures, edit, direction=None):
    from scipy.ndimage import correlate1d, generate_binary_structure, grey_dilation

    image = megapixel_canvas(pictures[0])
    size = image.size
    if "grow" in edit:
        red = torch.from_numpy(np.array(pictures[1].getchannel("R"))).float().div_(255)
        # ImageScale samples the brush at pixel centers without antialiasing before GrowMask.
        red = torch.nn.functional.interpolate(red[None, None], size=size[::-1], mode="bilinear",
                                              align_corners=False)[0, 0].numpy()
        for _ in range(edit["grow"]):
            red = grey_dilation(red, footprint=generate_binary_structure(2, 1))
        return image, torch.from_numpy(red)

    left, top, right, bottom = edit["padding"][direction]
    width, height = size
    padded = (width + left + right, height + top + bottom)
    stretched = np.array(image.resize(padded, Image.Resampling.BILINEAR), dtype=np.float32)
    radius, sigma = edit["blur"]
    # The pinned blur samples its Gaussian on [-1, 1] irrespective of the pixel radius.
    kernel = np.exp(-np.linspace(-1, 1, 2 * radius + 1)**2 / (2 * sigma**2))
    kernel /= kernel.sum()
    blurred = correlate1d(correlate1d(stretched, kernel, axis=0, mode="mirror"), kernel, axis=1, mode="mirror")
    canvas = Image.fromarray(blurred.round().astype(np.uint8))
    canvas.paste(image, (left, top))
    mask = np.ones(padded[::-1], dtype=np.float32)
    inner = mask[top:top + height, left:left + width]
    inner.fill(0)
    feather = edit["feather"]
    if 0 < 2 * feather < min(width, height):
        y, x = np.ogrid[:height, :width]
        distance = np.minimum(np.minimum(y if top else height, height - y if bottom else height),
                              np.minimum(x if left else width, width - x if right else width))
        inner[:] = np.maximum(0, 1 - distance / feather)**2
    return canvas, torch.from_numpy(mask)


@dataclass
class Models:
    dit: nn.Module
    encoder: nn.Module
    vae: nn.Module
    tokenizer: object

    def to(self, device):
        # Each phase lends its module the GPU in a scoped on_gpu block.
        return self

    @torch.inference_mode()
    def edit(self, prompt, pictures, steps, seed, ctx, output_size=None, sampler="euler", canvas=None, mask=None):
        from diffusers.modular_pipelines.flux3.before_denoise import _prepare_image_ids

        ctx.check_cancel()
        with timing.phase("text encode"):
            text = encode_prompt(self.encoder, self.tokenizer, prompt)
        txt_ids = torch.zeros((text.shape[1], 4), device="cuda")
        txt_ids[:, 3] = torch.arange(text.shape[1], device="cuda")
        refs, positions = [], []
        if pictures:
            with timing.phase("vae encode"), wan.on_gpu(self.vae):
                if canvas is not None:
                    rgb = torch.from_numpy(np.array(canvas)).permute(2, 0, 1)[None].float().div_(255)
                    source = moss._encode(self.vae, rgb)
                    output_size = canvas.size
                for i, picture in enumerate(pictures):
                    ctx.check_cancel()
                    latent = moss._encode(self.vae, reference_pixels(picture))
                    h, w = latent.shape[-2:]
                    refs.append(latent.flatten(2).transpose(1, 2).to(torch.bfloat16))
                    positions.append(_prepare_image_ids(h, w, .5, -1 - i))
                    if i == 0 and output_size is None:
                        output_size = (w * 16, h * 16)
        w, h = (side // 16 for side in output_size)
        image_ids = _prepare_image_ids(h, w, .5).to("cuda")
        ref_ids = torch.cat(positions).to("cuda") if positions else None
        ref_tokens = torch.cat(refs, dim=1) if refs else None
        noise = torch.randn((1, 128, h, w), generator=torch.Generator().manual_seed(seed))
        x = noise.flatten(2).transpose(1, 2).to("cuda")
        sigmas = [*simple_sigmas(steps, shift=1.93586), 0.]
        solver = None
        if sampler == "er_sde" or mask is not None:
            inpaint = None
            if mask is not None:
                weights = torch.nn.functional.interpolate(mask[None, None], size=(h, w), mode="bilinear", align_corners=False)
                inpaint = Inpaint(source, noise.to(source), weights.to(source))
            solver = KSampler(sampler, "simple", math.exp(1.93586), torch.Generator(device="cuda").manual_seed(seed),
                              inpaint=inpaint)
            solver.set_schedule(torch.tensor(sigmas, dtype=torch.float64))
            sigmas = solver.sigmas.tolist()
        try:
            for i, (sigma, target) in enumerate(zip(sigmas, sigmas[1:])):
                ctx.check_cancel()
                model_input = x
                if mask is not None:
                    grid = x.transpose(1, 2).reshape(1, 128, h, w)
                    model_input = solver.model_input(grid).flatten(2).transpose(1, 2)
                with timing.sampling_step():
                    velocity = self.dit(model_input.to(torch.bfloat16), text, timestep=x.new_tensor([sigma]),
                                        img_ids=image_ids, txt_ids=txt_ids, image_cond_hidden_states=ref_tokens,
                                        image_cond_ids=ref_ids, target_timestep=x.new_tensor([target]), return_dict=False)[0]
                if solver is None:
                    x = x + float(target - sigma) * velocity.float()
                else:
                    grid = x.transpose(1, 2).reshape(1, 128, h, w)
                    prediction = velocity.transpose(1, 2).reshape_as(grid)
                    x = solver.step(prediction, sigma, grid)[0].flatten(2).transpose(1, 2)
                ctx.progress((i + 1) / (steps + 1))
        finally:
            from studio.engine.h3 import offload_all
            offload_all(self.dit)
        ctx.check_cancel()
        with timing.phase("vae decode"), wan.on_gpu(self.vae):
            return moss.decode(self.vae, x.transpose(1, 2).reshape(1, 128, h, w))


def load(models):
    from tokenizers import Tokenizer

    files = paths(models, verify=True)
    return Models(transformer(files[DIT]), text_encoder(files), autoencoder(files[VAE]),
                  Tokenizer.from_file(str(files["flux3-tokenizer"])))
