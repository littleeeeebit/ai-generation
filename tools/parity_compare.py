"""Compare our Anima engine with ComfyUI, stage by stage, on identical inputs.

python tools/parity_compare.py COMFY_DUMP.safetensors [--sage]

COMFY_DUMP comes from tools/parity_comfy.py. Each stage is fed the ComfyUI side's own inputs, so
a difference upstream never shows up downstream. One line per stage: shapes, max and mean abs
difference, and pass or fail against the phase 4 bars. `engine 1` lines are the phase 1–3 path.
"""

import argparse
import contextlib
import dataclasses
import json

import numpy as np
import torch
from safetensors import safe_open
from studio import settings as settings_mod
from studio.engine import prompt
from studio.engine.registry import load_anima

BAR_TEXT = 1e-2  # stages 2–4, bf16
BAR_FORWARD = 2e-2  # stage 6, mean abs
BAR_LATENT = 1e-5
BAR_PIXEL = 1.0  # stage 8, mean abs in 0..255


def line(stage: str, ours: torch.Tensor, theirs: torch.Tensor, bar: float | None, mean_bar=False):
    shape = f"{tuple(ours.shape)} vs {tuple(theirs.shape)}"
    if ours.shape != theirs.shape:
        print(f"{stage:<34} {shape}  FAIL (shape)")
        return
    d = (ours.float() - theirs.float()).abs()
    mx, mean = d.max().item(), d.mean().item()
    verdict = "" if bar is None else ("PASS" if (mean if mean_bar else mx) <= bar else "FAIL")
    print(f"{stage:<34} {shape}  max {mx:.3g}  mean {mean:.3g}  {verdict}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("dump")
    ap.add_argument("--sage", action="store_true", help="stage 6 on SageAttention instead of SDPA")
    args = ap.parse_args()

    with safe_open(args.dump, "pt") as f:
        info = json.loads(f.metadata()["info"])
        c = {k: f.get_tensor(k) for k in f.keys()}
    print({k: v for k, v in info.items() if k != "prompts"})

    settings = dataclasses.replace(settings_mod.load(), compile=False, vae_tiling=False)
    pipe = load_anima(settings)
    pipe.transformer.set_attention_backend("sage" if args.sage else "native")
    dev = pipe._execution_device

    print("-- 1. tokens")
    for name, text in info["prompts"].items():
        t = prompt.tokenize(pipe.tokenizer, pipe.t5_tokenizer, text)
        ok = [
            t.qwen == c[f"{name}.qwen_ids"].tolist(),
            t.t5 == c[f"{name}.t5_ids"].tolist(),
            np.allclose(t.weights, c[f"{name}.t5_weights"].numpy()),
        ]
        print(f"{name:<10} qwen {ok[0]}  t5 {ok[1]}  weights {ok[2]}  {'PASS' if all(ok) else 'FAIL'}")
        if name in ("plain", "negative", "empty"):  # engine 1: diffusers' own tokenisation
            q = pipe.tokenizer(text)["input_ids"] or [0]
            t5 = pipe.t5_tokenizer(text)["input_ids"]
            print(f"{'':<10} engine 1: qwen {q == c[f'{name}.qwen_ids'].tolist()}  t5 {t5 == c[f'{name}.t5_ids'].tolist()}")

    print("-- 2. Qwen3 hidden states (ComfyUI ids)")
    with torch.no_grad():
        for label in ("bf16 (engine 1)", "fp32 (engine 2)"):
            with prompt.fp32(pipe.text_encoder) if "fp32" in label else contextlib.nullcontext():
                for name in info["prompts"]:
                    ids = c[f"{name}.qwen_ids"].unsqueeze(0).to(dev)
                    h = pipe.text_encoder(input_ids=ids).last_hidden_state
                    theirs = c[f"{name}.qwen_hidden"]
                    rel = ((h.cpu().float() - theirs).abs().max() / theirs.abs().max()).item()
                    line(f"{name} {label} (rel {rel:.1e})", h.cpu(), theirs, BAR_TEXT)

    print("-- 3/4. conditioning (ComfyUI hidden states, ids, weights)")
    with torch.no_grad():
        for name in info["prompts"]:
            hidden = c[f"{name}.qwen_hidden"].unsqueeze(0) if c[f"{name}.qwen_hidden"].ndim == 2 else c[f"{name}.qwen_hidden"]
            hidden = hidden.to(dev, pipe.text_conditioner.dtype)
            ids = c[f"{name}.t5_ids"].unsqueeze(0).to(dev)
            w = c[f"{name}.t5_weights"].unsqueeze(0).to(dev)
            ours = prompt.condition(pipe.text_conditioner, hidden, ids, w)
            line(f"{name} engine 2", ours.cpu(), c[f"{name}.cond"], BAR_TEXT)
            # Engine 1: natural length and diffusers' masks; an empty prompt's hidden state is zeroed.
            n = ids.shape[1]
            e1 = pipe.text_conditioner(
                source_hidden_states=hidden if name != "empty" else torch.zeros_like(hidden),
                target_input_ids=ids,
                target_attention_mask=torch.ones_like(ids),
                source_attention_mask=torch.ones(hidden.shape[:2], device=dev, dtype=torch.long)
                * (0 if name == "empty" else 1),
            )
            line(f"{name} engine 1", e1.cpu(), c[f"{name}.cond"], None)
            # End to end: our tokens, our text encoder, our adapter.
            line(f"{name} engine 2, text in", prompt.encode(pipe, info["prompts"][name]).cpu(), c[f"{name}.cond"], None)

    print("-- 5. noise")
    from diffusers.utils.torch_utils import randn_tensor

    size = info["size"]
    ours = randn_tensor(
        (1, 16, 1, size // 8, size // 8),
        generator=torch.Generator("cpu").manual_seed(info["seed"]),
        dtype=torch.float32,
    )
    print(f"{'noise':<34} bitwise equal: {torch.equal(ours, c['noise'])}")

    print(f"-- 6. one transformer forward ({'sage' if args.sage else 'SDPA'})")
    x = c["forward.x"].to(dev)
    dtype = pipe.transformer.dtype
    pad = torch.zeros(1, 1, size, size, device=dev, dtype=dtype)
    with torch.no_grad():
        for i, sigma in enumerate(info["sigmas"]):
            t = torch.tensor([sigma * 1000], device=dev)  # what the sampler hands the loop
            # Engine 1: diffusers' loop casts t to bf16 before dividing; engine 2 keeps fp32.
            for label, ts in (("fp32 t", t / 1000), ("bf16 t", t.to(dtype) / 1000)):
                for name in ("plain", "negative"):
                    v = pipe.transformer(
                        hidden_states=x.to(dtype),
                        timestep=ts,
                        encoder_hidden_states=c[f"{name}.cond"].to(dev, dtype),
                        padding_mask=pad,
                        return_dict=False,
                    )[0].float()
                    theirs = c[f"forward.{i}.{name}.denoised"]
                    line(f"sigma {sigma} {label} {name}", (x - sigma * v).cpu(), theirs, BAR_FORWARD, mean_bar=True)

    print("-- 7. latent normalisation")
    cfg = pipe.vae.config
    mean = torch.tensor(cfg.latents_mean).view(1, 16, 1, 1, 1)
    std = 1.0 / torch.tensor(cfg.latents_std).view(1, 16, 1, 1, 1)
    line("process_out", c["latent.z"] / std + mean, c["latent.out"], BAR_LATENT)

    print("-- 8. VAE decode (ComfyUI's raw latent)")
    z = c["latent.out"].to(dev, pipe.vae.dtype)
    theirs = c["vae.pixels"] * 255
    for tiled in (False, True):
        pipe.vae.enable_tiling() if tiled else pipe.vae.disable_tiling()
        with torch.no_grad():
            img = pipe.vae.decode(z, return_dict=False)[0][:, :, 0]
        ours = ((img[0].float().permute(1, 2, 0) / 2 + 0.5).clamp(0, 1) * 255).cpu()
        line(f"pixels {'tiled' if tiled else 'untiled'}", ours, theirs, None if tiled else BAR_PIXEL, mean_bar=True)


if __name__ == "__main__":
    main()
