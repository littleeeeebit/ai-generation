---
scope: project
severity: preference
triggers: []
domain: ''
title: "feat: phase 2 — aspect ratios and LoRA"
pr: 6
merged: 2026-09-24
branch: "phase2-ratios-lora"
---

# feat: phase 2 — aspect ratios and LoRA

What. Phase 2 of `docs/plans/2-ratios-lora.md`: pick one aspect ratio or a pool drawn per image, set a pixel budget, and stack Anima LoRAs with separate model and text-encoder strengths.

Why. Ratios — `ratios` (1–16 `W:H`) + `megapixels` (0.25–2.25) replace `width`/`height`; sides round to 16, every ratio of a pool is checked at submit. Shuffle bag per pool, per image; each image stores its drawn ratio. Phase 1 requests convert exactly (`sqrt(w·h · w/h) = w`). - LoRA engine — `studio/engine/lora. …

Source. PR #6 · `phase2-ratios-lora`
