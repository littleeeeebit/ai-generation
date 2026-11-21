"""Freefield's Krea 2 style presets and image-conditioned style adapter."""

import math
from contextlib import contextmanager
from types import MethodType

import numpy as np
import torch
import torch.nn.functional as F
from PIL import Image
from safetensors import safe_open
from torch import nn

from studio.engine import quant, qwen2509, timing, wan
from studio.engine.h3 import offload_all
from studio.engine.lora import read_header
from studio.engine.qwen21 import configure_offload, simple_sigmas

NAME = "freefield-krea2"
DIT = "freefield-krea2_turbo_int8_convrot"
TEXT = "freefield-qwen3vl_4b_fp8_scaled"
FILES = (DIT, TEXT, qwen2509.VAE, "flux3-config", "flux3-tokenizer", "krea2-vae-config")
DESCRIBE = "Describe the image by detailing the color, shape, size, texture, quantity, text, spatial relationships of the objects and background:"
EDIT = ("Describe the key features of the input image (color, shape, size, texture, objects, background), "
        "then explain how the user's text instruction should alter or modify the image. Generate a new image "
        "that meets the user's requirements while maintaining consistency with the original input where appropriate.")


def renamed(key):
    from diffusers.loaders.single_file_utils import convert_krea2_transformer_checkpoint_to_diffusers

    name, = convert_krea2_transformer_checkpoint_to_diffusers({key: torch.empty(6, device="meta")})
    return name


def split_time_block(self, hidden, times, rope, split):
    # Target and text tokens use the sampling time. The clean reference always uses time zero.
    params = (times.unflatten(-1, (6, -1)) + self.scale_shift_table).unbind(-2)

    def modulate(x, scale, shift=None):
        for section, factor, i in ((slice(None, split), scale[:1], 0), (slice(split, None), scale[1:], 1)):
            if shift is None:
                x[:, section].mul_(factor)
            else:
                x[:, section].mul_(1 + factor).add_(shift[i:i + 1])
        return x

    attention = self.attn(modulate(self.norm1(hidden), *params[:2]), image_rotary_emb=rope)
    hidden = hidden + modulate(attention, params[2])
    update = self.ff(modulate(self.norm2(hidden), *params[3:5]))
    return hidden + modulate(update, params[5])


def transformer(path):
    from accelerate import init_empty_weights
    from diffusers import Krea2Transformer2DModel

    with init_empty_weights():
        model = Krea2Transformer2DModel()
    names = {renamed(k): k for k in read_header(path)[0]}
    for block in model.transformer_blocks:
        block.scale_shift_table = nn.Parameter(block.scale_shift_table.flatten(), requires_grad=False)
    wan.fill(model, path, names, contiguous=False)
    for block in model.transformer_blocks:
        block.scale_shift_table = nn.Parameter(block.scale_shift_table.view(6, -1), requires_grad=False)
        block.forward = MethodType(split_time_block, block)
    model.forward = MethodType(velocity, model)
    return configure_offload(model, offload_type="block_level", num_blocks_per_group=1,
                             use_stream=True, low_cpu_mem_usage=True)


@contextmanager
def adapter(model, path, strength):
    handles = []
    try:
        with safe_open(str(path), framework="pt", device="cpu", backend="pread") as source:
            keys = set(source.keys())
            used = set()
            for key in sorted(k for k in keys if k.endswith(".lora_A.weight")):
                prefix = key.removesuffix(".lora_A.weight")
                name = (renamed(prefix.removeprefix("diffusion_model.") + ".weight").removesuffix(".weight")
                        if prefix.startswith("diffusion_model.") else prefix.removeprefix("transformer."))
                layer = model.get_submodule(name)
                up_key, alpha_key = prefix + ".lora_B.weight", prefix + ".alpha"
                a, b = source.get_tensor(key), source.get_tensor(up_key)
                if a.shape[1] != layer.in_features or b.shape != (layer.out_features, a.shape[0]):
                    raise ValueError(f"Invalid Krea style adapter shape at {name}")
                scale = strength
                if alpha_key in keys:
                    scale *= source.get_tensor(alpha_key).item() / a.shape[0]
                    used.add(alpha_key)
                def add_term(module, args, result, down=a, up=b, weight=scale):
                    x = args[0]
                    return result + F.linear(F.linear(x, down.to(x)), up.to(x)) * weight
                handles.append(layer.register_forward_hook(add_term))
                used.update((key, up_key))
            if used != keys or not used:
                raise ValueError(f"Unsupported Krea adapter keys: {sorted(keys - used)[:5]}")
        yield
    finally:
        for handle in handles:
            handle.remove()


def size(aspect, megapixels):
    a, b = map(int, aspect.split()[0].split(":"))
    scale = math.sqrt(megapixels * 1024**2 / (a * b))
    return round(a * scale / 8) * 8, round(b * scale / 8) * 8


def packed(z, index):
    h, w = z.shape[-2:]
    z = F.pad(z, (0, w % 2, 0, h % 2), mode="circular")
    h, w = z.shape[-2] // 2, z.shape[-1] // 2
    y, x = torch.meshgrid(torch.arange(h, device=z.device), torch.arange(w, device=z.device), indexing="ij")
    coords = torch.stack([torch.full_like(x, index), y, x], -1).float().reshape(-1, 3)
    tokens = z.reshape(1, 16, h, 2, w, 2).permute(0, 2, 4, 1, 3, 5).reshape(1, h * w, 64)
    return tokens, coords, h, w


def velocity(model, noise, sigma, text, reference):
    tokens, pos, h, w = packed(noise, 0)
    n = tokens.shape[1]
    if reference:
        ref, ref_pos = reference
        tokens, pos = torch.cat((tokens, ref), 1), torch.cat((pos, ref_pos))
    text = model.txt_in(model.text_fusion(text))
    rope = model.rotary_emb(torch.cat((pos.new_zeros(text.shape[1], 3), pos)))
    hidden = torch.cat((text, model.img_in(tokens.to(torch.bfloat16))), dim=1)
    t = model.time_embed(noise.new_tensor([sigma, 0.]), dtype=hidden.dtype)
    mods = model.time_mod_proj(F.gelu(t, approximate="tanh"))
    for block in model.transformer_blocks:
        hidden = block(hidden, mods, rope, text.shape[1] + n)
    delta = model.final_layer(hidden[:, text.shape[1]:text.shape[1] + n], t[:1])
    delta = delta.view(1, h, w, 16, 2, 2).permute(0, 3, 1, 4, 2, 5).reshape(1, 16, h * 2, w * 2)
    return delta[:, :, :noise.shape[2], :noise.shape[3]].float()


class Models:
    def __init__(self, folder):
        from accelerate import init_empty_weights
        from transformers import PreTrainedTokenizerFast, Qwen2VLImageProcessor, Qwen3VLConfig, Qwen3VLForConditionalGeneration

        self.folder = folder
        files = qwen2509.paths(folder, FILES, verify=True)
        self.dit = transformer(files[DIT])
        self.vae = qwen2509.load_vae(files["krea2-vae-config"].parent.parent, files[qwen2509.VAE]).to(torch.bfloat16)
        self.vae.eval().requires_grad_(False)
        config = Qwen3VLConfig.from_json_file(str(files["flux3-config"]))
        config._attn_implementation = "sdpa"
        with init_empty_weights():
            self.text = Qwen3VLForConditionalGeneration(config)
        names = {k if k.startswith("model.visual.") else k.replace("model.", "model.language_model.", 1): k
                 for k in read_header(files[TEXT])[0]}
        names["lm_head.weight"] = "model.embed_tokens.weight"
        wan.fill(self.text, files[TEXT], names, contiguous=False)
        configure_offload(self.text.model.language_model, offload_type="block_level", num_blocks_per_group=1,
                          use_stream=True, low_cpu_mem_usage=True)
        configure_offload(self.text.model.visual)
        self.tokenizer = PreTrainedTokenizerFast(tokenizer_file=str(files["flux3-tokenizer"]))
        self.processor = Qwen2VLImageProcessor(patch_size=16, temporal_patch_size=2, merge_size=2, resample=Image.Resampling.BILINEAR,
                                              image_mean=[.5] * 3, image_std=[.5] * 3)

    def to(self, device):
        return self

    def tokens(self, content, system):
        return self.tokenizer(f"<|im_start|>system\n{system}<|im_end|>\n<|im_start|>user\n"
                              + content + "<|im_end|>\n<|im_start|>assistant\n",
                              add_special_tokens=False, return_tensors="pt").input_ids.cuda()

    @timing.phase("prompt expansion")
    def caption(self, prompt, writing, ctx):
        from transformers import StoppingCriteria

        class Cancel(StoppingCriteria):
            def __call__(self, *args, **kwargs):
                ctx.check_cancel()
                return False

        ids = self.tokens(writing["instruction"] + prompt, DESCRIBE)
        with torch.random.fork_rng(devices=[ids.device]), wan.on_gpu(self.text.lm_head):
            torch.manual_seed(writing["seed"])
            generated = self.text.generate(input_ids=ids, attention_mask=torch.ones_like(ids), do_sample=True,
                max_new_tokens=writing["max_length"], temperature=writing["temperature"], top_k=writing["top_k"],
                top_p=writing["top_p"], min_p=writing["min_p"], repetition_penalty=writing["repetition_penalty"],
                stopping_criteria=[Cancel()], eos_token_id=151645, pad_token_id=151643)
        caption = self.tokenizer.decode(generated[0, ids.shape[1]:], skip_special_tokens=True).strip()
        if not caption:
            raise ValueError("Krea prompt enhancement returned empty text")
        return caption

    @timing.phase("text encode")
    def encode(self, prompt, image):
        args = {}
        if image is not None:
            scale = math.sqrt(384**2 / (image.width * image.height))
            small = image.resize(tuple(max(1, round(v * scale)) for v in image.size), Image.Resampling.BOX)
            data = self.processor(images=small, return_tensors="pt").to("cuda")
            count = int(data.image_grid_thw.prod().item()) // 4
            prompt = "Picture 1: <|vision_start|>" + "<|image_pad|>" * count + "<|vision_end|>" + prompt
            args.update(pixel_values=data.pixel_values, image_grid_thw=data.image_grid_thw)
        ids = self.tokens(prompt, EDIT if image else DESCRIBE)
        args["mm_token_type_ids"] = (ids == 151655).int()
        # Qwen3-VL looks up tokens before calling the block-offloaded language model.
        with wan.on_gpu(self.text.get_input_embeddings()):
            states = self.text.model(input_ids=ids, attention_mask=torch.ones_like(ids), use_cache=False,
                                     output_hidden_states=True, **args).hidden_states
        user = (ids[0] == 151644).nonzero()[1].item() + 3
        return torch.stack([states[i][:, user:] for i in range(2, 36, 3)], dim=2)

    @torch.inference_mode()
    def draw(self, req, image, ctx):
        edit = req.workflow["reference_edit"]
        prompt = req.prompt
        try:
            if req.enhance:
                prompt = self.caption(prompt, edit["enhancement"], ctx)
            if image is None:
                prompt += ", " + req.style
            text = self.encode(prompt, image)
        finally:
            offload_all(self.text)
        width, height = size(req.aspect, req.megapixels)
        noise = torch.randn((1, 16, height // 8, width // 8), generator=torch.Generator().manual_seed(req.seed)).cuda()
        mean = noise.new_tensor(self.vae.config.latents_mean).view(1, 16, 1, 1)
        std = noise.new_tensor(self.vae.config.latents_std).view_as(mean)
        ref = None
        shift = 1.15
        if image:
            scale = math.sqrt(1024**2 / (image.width * image.height))
            target = tuple(max(8, round(v * scale / 8) * 8) for v in image.size)
            rgb = torch.from_numpy(np.array(image.resize(target, Image.Resampling.BOX))).cuda().permute(2, 0, 1)
            with timing.phase("vae encode"), wan.on_gpu(self.vae):
                latents = self.vae.encode((rgb[None, :, None].to(torch.bfloat16) / 127.5 - 1)).latent_dist.mode()
            ref = packed((latents[:, :, 0].float() - mean) / std, 1)[:2]
            shift = .5 + (width * height / 256 - 256) * (.65 / 3840)
        sigmas = [*simple_sigmas(req.steps, shift), 0.]
        key = edit["style_adapter"] if image else edit["styles"][req.style]
        path = qwen2509.paths(self.folder, [key], verify=True)[key]
        model = self.dit
        try:
            with adapter(model, path, getattr(req, "strength", 1.)):
                for i, (sigma, nxt) in enumerate(zip(sigmas, sigmas[1:])):
                    ctx.check_cancel()
                    with timing.sampling_step():
                        noise += (float(nxt) - float(sigma)) * model(noise, float(sigma), text, ref)
                    ctx.progress((i + 1) / (req.steps + 1))
        finally:
            offload_all(model)
        ctx.check_cancel()
        with timing.phase("vae decode"), wan.on_gpu(self.vae):
            pixels = self.vae.decode((noise * std + mean).to(torch.bfloat16).unsqueeze(2)).sample[0, :, 0]
            return Image.fromarray(pixels.permute(1, 2, 0).float().add_(1).mul_(127.5).clamp_(0, 255).round().byte().cpu().numpy())
