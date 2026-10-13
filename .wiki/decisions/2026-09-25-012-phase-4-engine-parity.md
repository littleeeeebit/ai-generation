---
scope: project
severity: contract
triggers: ["대화\\s*(모델|프롬프트|응답|생성)", "응답\\s*(정책|수리|스키마)", "페르소나", "말투", "gemini", "openai"]
domain: dialogue
title: "feat: phase 4 — engine parity and prompt weighting"
pr: 12
merged: 2026-09-25
branch: "phase-4-engine-parity"
---

# feat: phase 4 — engine parity and prompt weighting

What. Phase 4 of `docs/plans/4-engine-parity.md`: our Anima engine now samples as ComfyUI does, stage by stage, and `(tag:1.2)` means what it means in ComfyUI.

Why. `engine` field — absent (every stored phase 1–3 request) runs the shipped diffusers path bit for bit; new requests get `2`, the ComfyUI-matching path. Stored params carry the engine that ran. - Engine 2 (`engine/parity.py`, `engine/prompt. …

Source. PR #12 · `phase-4-engine-parity`
