---
scope: project
severity: preference
triggers: []
domain: ''
title: "feat: comic phase 12 — local Mica and the adoption comparison"
pr: 32
merged: 2026-09-28
branch: "feat/comic-phase12-mica"
---

# feat: comic phase 12 — local Mica and the adoption comparison

What. Implements `docs/plans/comic/12-mica-comparison.md` under the contracts in `docs/plans/comic/0-overview.md`. Details and measurements are in the plan's Outcome section.

Why. Result: Mica is not adopted. On the frozen 200-page corpus Jev and Mica agree on 54 (27%); adoption needs 170 (85%). Jev stays the default; Mica stays selectable per request. - Pins and fetch (`tools/fetch_mica.py`): Mica code `akivet/Mica-v0.1-4B@24e8cea`, Q5_K_M weights `sky7350/Mica-v0.1-4B@ca36594` with tokenizer files, llama.cpp b11010 CUDA 12. …

Source. PR #32 · `feat/comic-phase12-mica`
