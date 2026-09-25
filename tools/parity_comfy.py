"""Dump ComfyUI's Anima tensors, stage by stage, for tools/parity_compare.py.

Run with ComfyUI's own interpreter; nothing else may hold the GPU:

    C:\\ComfyUI_windows_portable\\python_embeded\\python.exe tools/parity_comfy.py C:\\ComfyUI_windows_portable\\ComfyUI OUT.safetensors

Loads three model files by name and reads nothing else of the ComfyUI folder: no workflow, no
history, no output. Every prompt is written here for the comparison (privacy boundary).
"""

import json
import sys
from pathlib import Path

import torch

COMFY = Path(sys.argv[1])
sys.path.insert(0, str(COMFY))
import comfy.latent_formats  # noqa: E402
import comfy.model_management as mm  # noqa: E402
import comfy.sample  # noqa: E402
import comfy.sd  # noqa: E402
import comfy.utils  # noqa: E402
from safetensors.torch import save_file  # noqa: E402

# Written into the dump's metadata, so tools/parity_compare.py reads the same inputs.
PROMPTS = {
    "plain": "masterpiece, best quality, 1girl, solo, long hair, silver hair, blue eyes, "
    "school uniform, cherry blossoms, outdoors",
    "caption": "masterpiece, best quality, 1girl, solo, long hair, silver hair, blue eyes, "
    "school uniform, cherry blossoms, outdoors. A girl stands under blooming cherry trees on a "
    "sunny spring afternoon, smiling at the viewer.",
    "weighted": "(masterpiece:1.3), 1girl, ((smile)), (blue eyes:0.8), a sign that says "
    "\\(hello\\), (flower:x), rem (re:zero",
    "negative": "worst quality, low quality, score_1, score_2, score_3, artist name, blurry, "
    "jpeg artifacts, chromatic aberration",
    "empty": "",
}
SEED, SIZE = 1234, 1024
# 0.5 is exact in bf16; 0.9431 is not, so a timestep rounded on the way in shows up.
SIGMAS = (0.5, 0.9431)
DECODE_SIZE = 512  # full decode on both sides fits a 10 GB card at this size


def main() -> None:
    out: dict[str, torch.Tensor] = {}
    info: dict = {"prompts": PROMPTS, "seed": SEED, "size": SIZE, "sigmas": SIGMAS, "decode_size": DECODE_SIZE}
    dev = mm.get_torch_device()
    models = COMFY / "models"

    clip = comfy.sd.load_clip([str(models / "text_encoders" / "qwen_3_06b_base.safetensors")])
    info["te_dtype"] = str(next(clip.cond_stage_model.parameters()).dtype)
    encoded = {}
    for name, text in PROMPTS.items():
        tokens = clip.tokenize(text)
        out[f"{name}.qwen_ids"] = torch.tensor([t for t, _ in tokens["qwen3_06b"][0]])
        out[f"{name}.t5_ids"] = torch.tensor([t for t, _ in tokens["t5xxl"][0]])
        out[f"{name}.t5_weights"] = torch.tensor([w for _, w in tokens["t5xxl"][0]])
        d = clip.encode_from_tokens(tokens, return_dict=True)
        out[f"{name}.qwen_hidden"] = d["cond"].float().cpu().contiguous()
        encoded[name] = d
    del clip
    mm.unload_all_models()
    mm.soft_empty_cache()

    patcher = comfy.sd.load_diffusion_model(str(models / "diffusion_models" / "anima29B_v10.safetensors"))
    mm.load_models_gpu([patcher])
    model = patcher.model
    dtype = model.get_dtype_inference()
    info["dit_dtype"] = str(dtype)
    with torch.inference_mode():
        for name, d in encoded.items():
            # model_base.Anima.extra_conds, as the sampler calls it.
            cond = model.diffusion_model.preprocess_text_embeds(
                d["cond"].to(dev, dtype),
                d["t5xxl_ids"].unsqueeze(0).to(dev),
                t5xxl_weights=d["t5xxl_weights"].unsqueeze(0).unsqueeze(-1).to(dev, dtype),
            )
            out[f"{name}.cond"] = cond.float().cpu().contiguous()

        # KSampler: an empty 4-channel latent, widened to 16 channels and 5-D, then seeded noise.
        empty = torch.zeros(1, 4, SIZE // 8, SIZE // 8)
        latent = comfy.sample.fix_empty_latent_channels(patcher, empty)
        out["noise"] = comfy.sample.prepare_noise(latent, SEED).contiguous()

        g = torch.Generator().manual_seed(0)
        x = torch.randn(1, 16, 1, SIZE // 8, SIZE // 8, generator=g)
        out["forward.x"] = x
        for i, sigma in enumerate(SIGMAS):
            for name in ("plain", "negative"):
                denoised = model.apply_model(
                    x.to(dev), torch.tensor([sigma], device=dev), c_crossattn=out[f"{name}.cond"].to(dev)
                )
                out[f"forward.{i}.{name}.denoised"] = denoised.float().cpu().contiguous()
    del patcher, model
    mm.unload_all_models()
    mm.soft_empty_cache()

    lf = comfy.latent_formats.Wan21()
    g = torch.Generator().manual_seed(1)
    z = torch.randn(1, 16, 1, DECODE_SIZE // 8, DECODE_SIZE // 8, generator=g)
    out["latent.z"] = z
    out["latent.out"] = lf.process_out(z).contiguous()
    vae = comfy.sd.VAE(sd=comfy.utils.load_torch_file(str(models / "vae" / "qwen_image_vae.safetensors")))
    info["vae_dtype"] = str(vae.vae_dtype)
    pixels = vae.decode(out["latent.out"])  # [B, (T,) H, W, C] in 0..1
    out["vae.pixels"] = pixels.reshape(-1, DECODE_SIZE, DECODE_SIZE, 3)[0].float().cpu().contiguous()

    info["attention"] = "pytorch" if mm.pytorch_attention_enabled() else "other"
    save_file(out, sys.argv[2], metadata={"info": json.dumps(info)})
    print({k: v for k, v in info.items() if k != "prompts"})
    print(f"wrote {len(out)} tensors to {sys.argv[2]}")


if __name__ == "__main__":
    main()
