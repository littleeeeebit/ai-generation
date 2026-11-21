"""Freefield's four-step Qwen-Image-Edit 2509 workflows with two ordered adapters."""

import math
from pathlib import Path

import torch
from PIL import Image, ImageOps
from safetensors import safe_open
from torch import nn

from studio.engine import quant, timing
from studio.engine.catalogue import ENTRIES
from studio.engine.comic_dependencies import valid
from studio.engine.h3 import offload_all
from studio.engine.qwen21 import attach_lora, configure_offload, simple_sigmas

NAME = "freefield-qwen2509"
DIT = "freefield-qwen_image_edit_2509_fp8_e4m3fn"
ENCODER = "freefield-qwen_2.5_vl_7b_fp8_scaled"
VAE = "freefield-qwen_image_vae"
LIGHTNING = "freefield-qwen-image-edit-2509-lightning-4steps-v1.0-bf16"
CONFIG = "qwen2509-configs"
BASE = (DIT, ENCODER, VAE, LIGHTNING, CONFIG)
PORTRAIT = [(672, 1568), (688, 1504), (720, 1456), (752, 1392), (800, 1328), (832, 1248), (880, 1184), (944, 1104)]
SIZES = [*PORTRAIT, (1024, 1024), *((h, w) for w, h in reversed(PORTRAIT))]


def paths(folder, names, verify=False):
    result = {}
    for name in names:
        entry = ENTRIES[name]
        for file in entry.files:
            path = Path(folder) / entry.dir / entry.saved(file)
            if not path.is_file() or not path.stat().st_size or (verify and entry.sha256 and not valid(path, entry.sha256)):
                raise ValueError(f"Missing or invalid {file}. Run python tools/fetch_models.py {name}")
        result[name] = path if len(entry.files) == 1 else Path(folder) / entry.dir
    return result


def stream_projections(block, path, weights):
    # Keep only the active block's FP8 weights in memory. Replacing a parameter retains its LoRA terms.
    forward = block.forward
    def streamed(*args, **kwargs):
        try:
            with safe_open(str(path), framework="pt", device="cpu", backend="pread") as source:
                for layer, key in weights:
                    layer.weight = nn.Parameter(source.get_tensor(key).to("cuda"), requires_grad=False)
            return forward(*args, **kwargs)
        finally:
            for layer, _ in weights:
                layer.weight = None
    block.forward = streamed


def load_fp8(model, path, encoder=False, stream_blocks=False):
    """Preserve original FP8 linear weights and scalar scales. Ampere computes in BF16."""
    with safe_open(str(path), framework="pt", device="cpu", backend="pread") as source:
        names = {}
        for key in source.keys():
            if key in {"scaled_fp8", "lm_head.weight"} or key.endswith((".scale_input", ".scale_weight")):
                continue
            name = key.removeprefix("model.diffusion_model.")
            if encoder:
                prefix = "model.visual." if key.startswith("visual.") else "model.language_model."
                name = prefix + key.split(".", 1)[1]
            names[name] = key
        state = {}
        streamed = {}
        deferred = set()
        for name, original in list(model.named_modules()):
            if not isinstance(original, nn.Linear):
                continue
            key = names[name + ".weight"]
            if source.get_slice(key).get_dtype() != "F8_E4M3":
                continue
            with torch.device("meta"):
                layer = quant.QuantLinear(original.in_features, original.out_features, original.bias is not None)
            model.set_submodule(name, layer)
            scale = key.removesuffix(".weight") + ".scale_weight"
            if scale in source.keys():
                layer.scale = float(source.get_tensor(scale).item())
            block = next((prefix + "." + name.removeprefix(prefix + ".").split(".")[0]
                          for prefix in ("transformer_blocks", "model.language_model.layers", "model.visual.blocks")
                          if name.startswith(prefix + ".")), None)
            if stream_blocks and block:
                if tuple(source.get_slice(key).get_shape()) != (layer.out_features, layer.in_features):
                    raise ValueError(f"Incompatible Qwen projection: {key}")
                layer.weight = None
                deferred.add(name + ".weight")
                streamed.setdefault(block, []).append((layer, key))
        for name, key in names.items():
            if name in deferred:
                continue
            tensor = source.get_tensor(key)
            parent = model.get_submodule(name.rpartition(".")[0])
            state[name] = tensor if isinstance(parent, quant.QuantLinear) and name.endswith(".weight") else tensor.to(torch.bfloat16)
        model.load_state_dict(state, strict=True, assign=True)
        for block, weights in streamed.items():
            stream_projections(model.get_submodule(block), path, weights)
    return model.eval().requires_grad_(False)


class Models:
    def __init__(self, pipe, folder):
        self.pipe = pipe
        self.folder = folder

    def to(self, device):
        return self

    @torch.inference_mode()
    def edit(self, source, prompt, adapter, strength, steps, seed, ctx):
        pipe = self.pipe
        width, height = min(SIZES, key=lambda s: abs(source.width / source.height - s[0] / s[1]))
        source = ImageOps.fit(source, (width, height), method=Image.Resampling.LANCZOS)
        modules = [(m, len(m.loras)) for m in pipe.transformer.modules() if isinstance(m, quant.QuantLinear)]
        def step(pipe, index, timestep, values):
            ctx.check_cancel()
            ctx.progress((index + 1) / (steps + 1))
            return values
        try:
            ctx.check_cancel()
            attach_lora(pipe.transformer, paths(self.folder, [adapter], verify=True)[adapter], strength)
            return pipe(image=source, prompt=prompt, true_cfg_scale=1.0, width=width, height=height,
                        num_inference_steps=steps, sigmas=simple_sigmas(steps, math.log(3)).tolist(),
                        generator=torch.Generator().manual_seed(seed), callback_on_step_end=step).images[0]
        finally:
            for module, length in modules:
                del module.loras[length:]
            for module in (pipe.transformer, pipe.text_encoder, pipe.vae):
                offload_all(module)
            torch.cuda.empty_cache()


def load_vae(config, path):
    from accelerate import init_empty_weights
    from diffusers import AutoencoderKLQwenImage
    from diffusers.loaders.single_file_utils import convert_wan_vae_to_diffusers

    with init_empty_weights():
        vae = AutoencoderKLQwenImage.from_config(AutoencoderKLQwenImage.load_config(config / "vae"))
    with safe_open(str(path), framework="pt", device="cpu", backend="pread") as source:
        state = convert_wan_vae_to_diffusers({key: source.get_tensor(key) for key in source.keys()})
        vae.load_state_dict(state, strict=True, assign=True)
    vae.enable_tiling()
    return vae


def load(folder):
    from accelerate import init_empty_weights
    from diffusers import FlowMatchEulerDiscreteScheduler, QwenImageEditPlusPipeline, QwenImageTransformer2DModel
    from transformers import Qwen2_5_VLConfig, Qwen2_5_VLForConditionalGeneration, Qwen2VLProcessor

    files = paths(folder, BASE, verify=True)
    config = files[CONFIG]
    with init_empty_weights():
        dit = QwenImageTransformer2DModel.from_config(QwenImageTransformer2DModel.load_config(config / "transformer"))
        encoder_config = Qwen2_5_VLConfig.from_pretrained(config / "text_encoder", local_files_only=True)
        encoder_config._attn_implementation = "sdpa"
        encoder = Qwen2_5_VLForConditionalGeneration(encoder_config)
        encoder.lm_head = nn.Identity()
    load_fp8(dit, files[DIT], stream_blocks=True)
    load_fp8(encoder, files[ENCODER], encoder=True, stream_blocks=True)
    attach_lora(dit, files[LIGHTNING], 1)
    vae = load_vae(config, files[VAE])
    # Group offload restores its saved forward when it retires the first-pass prefetch hook.
    dit.forward = timing.sampling_step()(dit.forward)
    encoder.forward = timing.phase("text encode")(encoder.forward)
    vae.encode = timing.phase("vae encode")(vae.encode)
    vae.decode = timing.phase("vae decode")(vae.decode)
    processor = Qwen2VLProcessor.from_pretrained(config / "processor", local_files_only=True)
    scheduler = FlowMatchEulerDiscreteScheduler(shift=1, use_dynamic_shifting=False, shift_terminal=None)
    pipe = QwenImageEditPlusPipeline(
        scheduler=scheduler, vae=configure_offload(vae), tokenizer=processor.tokenizer, processor=processor,
        text_encoder=configure_offload(encoder),
        transformer=configure_offload(dit, offload_type="block_level", num_blocks_per_group=1, use_stream=True, low_cpu_mem_usage=True),
    )
    return Models(pipe, folder)
