---
scope: project
severity: contract
triggers: ["대화\\s*(모델|프롬프트|응답|생성)", "응답\\s*(정책|수리|스키마)", "페르소나", "말투", "gemini", "openai"]
domain: dialogue
title: "feat: comic phase 8 — monochrome prompt resolution"
pr: 28
merged: 2026-09-27
branch: "feat/comic-phase8-monochrome"
---

# feat: comic phase 8 — monochrome prompt resolution

What. Implements `docs/plans/comic/8-monochrome.md` under the contracts in `docs/plans/comic/0-overview.md`. Details and measurements are in the plan's Outcome section.

Why. Dictionary: `comic/colour_words.json`, version 1, 70 words and 10 phrases. A tag leaf names a colour when one of its NFKC-casefolded letter runs is a word, or a phrase's runs follow in order: `blue hair`, `light blue eyes`, `two-tone hair`, `redhead` go whole; `bored`, `shredded`, `greyhound` stay - Resolver: `prompts.finalise(positive, mode, purpose)`. Colour returns the prompt unchanged. …

Source. PR #28 · `feat/comic-phase8-monochrome`
