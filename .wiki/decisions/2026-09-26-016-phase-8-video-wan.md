---
scope: project
severity: contract
triggers: ["화면", "vision", "프레임", "스크린", "캡처", "공유"]
domain: vision
title: "feat: phase 8 — Wan2.2 image to video, frame hold and the text-to-video recipe"
pr: 16
merged: 2026-09-26
branch: "phase-8-video-wan"
---

# feat: phase 8 — Wan2.2 image to video, frame hold and the text-to-video recipe

What. Implements `docs/plans/8-video-wan.md`. Details and every number are in its Outcome section.

Why. `engine/quant.py`: `QuantLinear` for ComfyUI's scaled-FP8 layouts; FP8 in RAM, dequantized per forward (Ampere has no FP8 matmul); runtime LoRA terms on it - `engine/wan.py`: DaSiWa Wan2.2 I2V A14B High/Low, umT5-XXL with its embedded SentencePiece tokenizer, the Wan2. …

Source. PR #16 · `phase-8-video-wan`
