---
scope: project
severity: contract
triggers: ["대화\\s*(모델|프롬프트|응답|생성)", "응답\\s*(정책|수리|스키마)", "페르소나", "말투", "gemini", "openai"]
domain: dialogue
title: "docs: phase 3 plan — LLM prompt expansion, and the privacy boundary rule"
pr: 7
merged: 2026-09-25
branch: "docs/phase3-prompt-expansion"
---

# docs: phase 3 plan — LLM prompt expansion, and the privacy boundary rule

What. `docs/plans/3-prompt-expansion.md` — phase 3 plan (document only, no implementation). - Flow: automatic expansion inside the generate job, one variant per image in the batch. …

Why. `repo_lint` on this repo: no findings. - The injection matches `.wiki/privacy-boundary` on an arbitrary utterance. `gelbooru.com` and `danbooru.donmai.us` reset the connection from this network (2026-09-25). The dictionary tool plans for `HTTPS_PROXY` and `--from-csv`. 🤖 Generated with [Claude Code](https://claude.com/claude-code)

Source. PR #7 · `docs/phase3-prompt-expansion`
