---
scope: project
severity: preference
triggers: []
domain: ''
title: "docs: overview decision list, phase 1 plan, pinned requirements"
pr: 2
merged: 2026-09-24
branch: "docs/plan-overview-phase1"
---

# docs: overview decision list, phase 1 plan, pinned requirements

What. `docs/plans/0-overview.md`: the whole program as a decision list — backend (B1–B7), features (F1–F6), comics (C1–C9), frontend (U1–U5), environment, phase ordering. …

Why. Anima-2.9B = Anima 2B with 12 interleaved blocks (copies of the preceding block, then trained) at positions 2, 5, 8, 11, 14, 17, 21, 24, 27, 30, 33, 36; the other 28 blocks are byte-identical to base. Base LoRA/LLLite work through a block remap. - diffusers 0.40.0 ships Anima t2i + img2img; its Comfy-format LoRA `.alpha` handling is still broken (PR #14165 open). …

Source. PR #2 · `docs/plan-overview-phase1`
