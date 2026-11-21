"""Freefield's one-step SeedVR2 upscale with its original quantized DiT and tiled FP16 codec."""

import sys
from functools import partial
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F
import yaml
from PIL import Image
from safetensors import safe_open

from studio.engine import timing, wan
from studio.engine.catalogue import CODE
from studio.engine.h3 import offload_all
from studio.engine.lora import read_header
from studio.engine.qwen21 import configure_offload
from studio.engine.qwen2509 import paths

NAME = "freefield-upscale"
DIT, VAE = FILES = ("freefield-seedvr2_3b_int8_convrot", "freefield-seedvr2_ema_vae_fp16")


def code_path(folder):
    code = Path(folder).parent / "vendor" / "seedvr2"
    if not CODE["seedvr2-code"].installed(code):
        raise ValueError("Missing pinned SeedVR2 architecture. Run python tools/fetch_models.py seedvr2-code")
    return code


def architecture(code):
    from accelerate import init_empty_weights

    # Import only the standalone model package. Its optional UI and CLI have separate entry points.
    sys.path.insert(0, str(code))
    try:
        from src.models.dit_3b.nadit import NaDiT
        from src.models.video_vae_v3.modules.attn_video_vae import VideoAutoencoderKLWrapper
    finally:
        sys.path.remove(str(code))
    config = yaml.safe_load((code / "configs_3b/main.yaml").read_bytes())["dit"]["model"]
    del config["__object__"]
    n = config["num_layers"]
    config.update(txt_dim=config["vid_dim"], emb_dim=config["vid_dim"] * 6, block_type=["mmdit_sr"] * n,
                  window=[(4, 3, 3)] * n, window_method=["720pwin_by_size_bysize", "720pswin_by_size_bysize"] * (n // 2))
    vae_config = yaml.safe_load((code / "src/models/video_vae_v3/s8_c16_t4_inflation_sd3.yaml").read_bytes())
    with init_empty_weights():
        return NaDiT(**config), VideoAutoencoderKLWrapper(freeze_encoder=True, **vae_config)


def rotate_heads(forward, vid_q, vid_k, vid_shape, txt_q, txt_k, txt_shape, cache):
    # A single full-size FP32 rotary temporary at 4096² costs 630 MiB. Heads rotate independently.
    per_head = max(vid_q.shape[0], txt_q.shape[0]) * vid_q.shape[2]
    group = max(1, (64 * 1024**2) // (4 * per_head))
    heads = vid_q.shape[1]
    if group >= heads:
        return forward(vid_q, vid_k, vid_shape, txt_q, txt_k, txt_shape, cache)
    outputs = tuple(torch.empty_like(x) for x in (vid_q, vid_k, txt_q, txt_k))
    for start in range(0, heads, group):
        part = slice(start, start + group)
        rotated = forward(vid_q[:, part], vid_k[:, part], vid_shape, txt_q[:, part], txt_k[:, part], txt_shape, cache)
        for dest, values in zip(outputs, rotated):
            dest[:, part].copy_(values)
    return outputs


class Models:
    def __init__(self, folder):
        files = paths(folder, FILES, verify=True)
        dit, vae = architecture(code_path(folder))
        names = {k: k for k in read_header(files[DIT])[0] if k not in ("positive_conditioning", "negative_conditioning")}
        wan.fill(dit, files[DIT], names, contiguous=False)
        for block in dit.blocks:
            rope = block.attn.rope
            rope.forward = partial(rotate_heads, rope.forward)
        with safe_open(str(files[DIT]), framework="pt", device="cpu", backend="pread") as f:
            self.text = f.get_tensor("positive_conditioning").to(torch.bfloat16)
        with safe_open(str(files[VAE]), framework="pt", device="cpu", backend="pread") as f:
            vae.load_state_dict({k: f.get_tensor(k) for k in f.keys()}, assign=True, strict=True)
        vae.debug = None  # The standalone loader supplies this optional logger to tiled encode and decode.
        self.vae = vae.eval().requires_grad_(False).to(torch.float16)
        self.dit = configure_offload(dit, offload_type="block_level", num_blocks_per_group=1,
                                     use_stream=True, low_cpu_mem_usage=True)

    def to(self, device):
        return self

    @torch.inference_mode()
    def upscale(self, image, req, ctx):
        width, height = image.width * req.scale, image.height * req.scale
        rgb = image.convert("RGB").resize((width, height), Image.Resampling.LANCZOS)
        pixels = torch.from_numpy(np.array(rgb)).permute(2, 0, 1)[None].cuda().to(torch.float16) / 255
        pixels = F.pad(pixels, (0, -width % 16, 0, -height % 16))
        tiles = dict(tiled=True, tile_size=(512, 512), tile_overlap=(128, 128))
        with timing.phase("vae encode"), wan.on_gpu(self.vae):
            encoded = self.vae.encode(pixels * 2 - 1, **tiles)[0] * .9152
        ctx.progress(.25)
        ctx.check_cancel()
        noise = torch.randn(encoded.shape, generator=torch.Generator().manual_seed(req.seed)).cuda()
        h, w = encoded.shape[-2:]
        inputs = torch.cat((noise, encoded, torch.ones_like(encoded[:, :1])), 1)
        vid = inputs.permute(0, 2, 3, 1).reshape(-1, 33).to(torch.bfloat16)
        text = self.text.cuda()
        try:
            with timing.sampling_step():
                delta = self.dit(vid, text, torch.tensor([[1, h, w]], device=vid.device),
                                 torch.tensor([[text.shape[0]]], device=vid.device), vid.new_tensor([1000.])).vid_sample
        finally:
            offload_all(self.dit)
        ctx.progress(.75)
        ctx.check_cancel()
        latent = noise - delta.reshape(1, h, w, 16).permute(0, 3, 1, 2).float()
        with timing.phase("vae decode"), wan.on_gpu(self.vae):
            decoded = self.vae.decode((latent / .9152).to(torch.float16), **tiles)[0]
            pixels = decoded[0, :, :height, :width].permute(1, 2, 0).float().add_(1).mul_(127.5).clamp_(0, 255)
            output = Image.fromarray(pixels.round().byte().cpu().numpy())
        output.putalpha(image.getchannel("A").resize((width, height), Image.Resampling.LANCZOS))
        return output
