---
scope: project
severity: contract
triggers: ["대화\\s*(모델|프롬프트|응답|생성)", "응답\\s*(정책|수리|스키마)", "페르소나", "말투", "gemini", "openai"]
domain: dialogue
title: "feat: phase 3 — LLM prompt expansion"
pr: 9
merged: 2026-09-25
branch: "phase3-prompt-expansion"
---

# feat: phase 3 — LLM prompt expansion

What. Phase 3 of `docs/plans/3-prompt-expansion.md`: turn on Expand, write an idea in any language next to the locked tags, and every image of the batch gets its own LLM-written variant — Danbooru tags checked against a Gelbooru dictionary plus a caption, in Anima's …

Why. Request — `expand {idea, provider, model}` and `origin {idea, idea_en, provider, model, variant, locked, fixed, dropped}` on `t2i.anima`; `prompt` may be blank only with `expand`. - LLM adapter (`engine/llm.py`) — Gemini through the OpenAI-compatible endpoint; Ollama through native `/api/chat` (`format` = schema, `think: false`, `keep_alive: 0`). …

Source. PR #9 · `phase3-prompt-expansion`
