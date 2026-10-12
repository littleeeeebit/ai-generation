---
scope: project
severity: preference
triggers: []
domain: ''
title: "feat: phase 5 — uploads, i2i and inpainting"
pr: 13
merged: 2026-09-25
branch: "phase-5-image-editing"
---

# feat: phase 5 — uploads, i2i and inpainting

What. Implements `docs/plans/5-image-editing.md`. Details and every number are in its Outcome section.

Why. `i2i.anima`: ComfyUI's denoise (truncated schedule, flow noise scaling at the first sigma) - `inpaint.anima`: Anima's LLLite inpainting weight (port of kohya's v2 network, 28-block remap, sigma window, inert Linear subclasses installed at load), ComfyUI's latent noise mask, and a composite that leaves every pixel outside the grown mask unchanged - `sam.mask`: SAM 2. …

Source. PR #13 · `phase-5-image-editing`
