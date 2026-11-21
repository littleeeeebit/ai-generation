"""Z-Image Turbo with Freefield's INT8 transformer, mixed FP8 encoder and RES sampler."""

import json

import numpy as np
import torch
from PIL import Image
from safetensors import safe_open
from safetensors.torch import load_file
from torch import nn

from studio.engine import quant, timing, wan
from studio.engine.h3 import offload_all
from studio.engine.lora import read_header
from studio.engine.qwen21 import configure_offload
from studio.engine.qwen2509 import paths
from studio.engine.sampling import KSampler

NAME = "freefield-z-image"
DIT, TEXT, VAE, CONFIG = FILES = (
    "freefield-z_image_turbo_int8_convrot", "freefield-qwen_3_4b_fp8_mixed", "freefield-ae", "z-image-configs",
)


def transformer(model, path):
    from diffusers.loaders.single_file_utils import convert_z_image_transformer_checkpoint_to_diffusers

    fused = []
    for attn in model.modules():
        if not all(hasattr(attn, name) for name in ("to_q", "to_k", "to_v")):
            continue
        projection = attn.to_q
        attn.qkv = nn.Linear(projection.in_features, 3 * projection.out_features, bias=False, device="meta")
        del attn.to_q, attn.to_k, attn.to_v
        fused.append(attn)
    names = {}
    for key in read_header(path)[0]:
        stem, _, suffix = key.rpartition(".")
        canonical = stem + ".weight" if key.endswith(quant.QUANT_SUFFIXES) else key
        if ".attention.qkv." in key:
            dest = key
        else:
            converted = convert_z_image_transformer_checkpoint_to_diffusers({canonical: torch.empty(1, device="meta")})
            if not converted and canonical == "norm_final.weight":
                continue
            dest, = converted
            if key.endswith(quant.QUANT_SUFFIXES):
                dest = dest.removesuffix("weight") + suffix
        names[dest] = key
    wan.fill(model, path, names, contiguous=False)
    # Diffusers calls three projections. Each view keeps its original quantized rows and row scales.
    for attn in fused:
        original = attn.qkv
        width = original.out_features // 3
        for index, name in enumerate(("to_q", "to_k", "to_v")):
            with torch.device("meta"):
                projection = quant.QuantLinear(original.in_features, width, False, original.format, original.convrot)
            projection.weight = nn.Parameter(original.weight.narrow(0, index * width, width), requires_grad=False)
            projection.scale = original.scale.narrow(0, index * width, width) if original.scale.numel() > 1 else original.scale
            setattr(attn, name, projection)
        del attn.qkv
    model._group_offload_block_modules = ["layers", "noise_refiner", "context_refiner"]
    return model


def load_text(model, path):
    from comfy_kitchen import dequantize_nvfp4

    names = {k.removeprefix("model."): k for k in read_header(path)[0] if k != "lm_head.weight"}
    decoded = {}
    # The mixed checkpoint stores twelve attention projections as NVFP4. Unpack them on CPU for Ampere.
    with safe_open(str(path), framework="pt", device="cpu", backend="pread") as f:
        for key in list(names):
            if not key.endswith(".weight_scale_2"):
                continue
            prefix = key.removesuffix("weight_scale_2")
            config = json.loads(bytes(f.get_tensor(names.pop(prefix + "comfy_quant")).tolist()))
            if config != {"format": "nvfp4"}:
                raise ValueError(f"Unexpected Z-Image packed projection {prefix}: {config}")
            decoded[prefix + "weight"] = dequantize_nvfp4(
                f.get_tensor(names.pop(prefix + "weight")), f.get_tensor(names.pop(key)),
                f.get_tensor(names.pop(prefix + "weight_scale")), torch.bfloat16,
            )
    wan.fill(model, path, names, contiguous=False, decoded=decoded)


class Models:
    def __init__(self, folder):
        from accelerate import init_empty_weights
        from diffusers import AutoencoderKL, ZImageTransformer2DModel
        from diffusers.loaders.single_file_utils import convert_ldm_vae_checkpoint
        from transformers import AutoTokenizer, Qwen3Config, Qwen3Model

        files = paths(folder, FILES, verify=True)
        config = files[CONFIG]
        with init_empty_weights():
            dit = ZImageTransformer2DModel.from_config(ZImageTransformer2DModel.load_config(config / "transformer"))
            text_config = Qwen3Config.from_pretrained(config / "text_encoder", local_files_only=True)
            text_config._attn_implementation = "sdpa"
            text = Qwen3Model(text_config)
            vae = AutoencoderKL.from_config(AutoencoderKL.load_config(config / "vae"))
        transformer(dit, files[DIT])
        load_text(text, files[TEXT])
        stream = dict(offload_type="block_level", num_blocks_per_group=1, use_stream=True, low_cpu_mem_usage=True)
        self.dit = configure_offload(dit, **stream)
        self.text = configure_offload(text, **stream)
        self.tokenizer = AutoTokenizer.from_pretrained(config / "tokenizer", local_files_only=True)
        state = convert_ldm_vae_checkpoint(load_file(str(files[VAE])), vae.config)
        vae.load_state_dict(state, assign=True, strict=True)
        vae.enable_tiling()
        self.vae = vae.eval().requires_grad_(False).to(torch.bfloat16)

    def to(self, device):
        return self

    @torch.inference_mode()
    def draw(self, req, ctx):
        prompt = f"<|im_start|>user\n{req.prompt}<|im_end|>\n<|im_start|>assistant\n"
        ids = self.tokenizer(prompt, add_special_tokens=False, return_tensors="pt").input_ids.cuda()
        try:
            with timing.phase("text encode"):
                encoded = self.text(ids, output_hidden_states=True, use_cache=False).hidden_states[-2]
        finally:
            offload_all(self.text)
        noise = torch.Generator().manual_seed(req.seed)
        latent = torch.randn((1, 16, req.height // 8, req.width // 8), generator=noise).cuda()
        solver = KSampler("res_multistep", "simple", 3., noise)
        solver.set_timesteps(req.steps)
        try:
            for i, sigma in enumerate(solver.sigmas[:-1]):
                ctx.check_cancel()
                time = latent.new_tensor([1. - float(sigma)])
                with timing.sampling_step():
                    velocity = self.dit([latent[0].to(torch.bfloat16).unsqueeze(1)], time, [encoded[0]], return_dict=False)[0][0]
                latent = solver.step(-velocity.squeeze(1)[None], time, latent)[0]
                ctx.progress((i + 1) / (req.steps + 1))
        finally:
            offload_all(self.dit)
        ctx.check_cancel()
        with timing.phase("vae decode"), wan.on_gpu(self.vae):
            decoded = self.vae.decode(latent.to(torch.bfloat16) / self.vae.config.scaling_factor
                                      + self.vae.config.shift_factor).sample
            pixels = decoded[0].permute(1, 2, 0).float().add_(1).mul_(127.5).clamp_(0, 255).round().byte()
            return Image.fromarray(np.asarray(pixels.cpu()))
