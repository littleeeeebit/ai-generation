---
scope: project
severity: preference
triggers: []
domain: ''
title: "feat: phase 9 — MiniMax H3 video with sound, four modes"
pr: 17
merged: 2026-09-26
branch: "feat/phase-9-video-h3"
---

# feat: phase 9 — MiniMax H3 video with sound, four modes

What. Implements `docs/plans/9-video-h3.md`. Details and every number are in its Outcome section; the VRAM research is in `.wiki/h3-low-vram.md`.

Why. `engine/h3.py`: DaSiWa Hybrid v2 (INT8 ConvRot) in one pinned Arena with block-level group offloading; the Qwen3-VL encoder streamed layer by layer with plain reads; fp16 video VAE, audio VAE with `weight_norm` folded at load - Low VRAM, taken from ComfyUI, comfy-kitchen, KJNodes and Wan2GP: an in-place block forward, comfy-kitchen `int8_linear` with SwiGLU fused into fc2 (user choice), 4096-row F …

Source. PR #17 · `feat/phase-9-video-h3`
