---
scope: project
severity: preference
triggers: []
domain: ''
title: "feat: phase 11 — character sheets"
pr: 19
merged: 2026-09-26
branch: "feat/phase11-characters"
---

# feat: phase 11 — character sheets

What. Implements `docs/plans/11-characters.md`. Details are in its Outcome section.

Why. Character sheets: a `character` table and `/characters` CRUD — name (unique, 409), tags, LoRAs per family (`anima`, `wan`, `h3`, validated like requests), up to 9 ordered image references (a mask or a 10th is 422). A removed LoRA file or deleted reference shows as a warning; the sheet still loads - `characters` on requests: at most 3, on every Anima request, `i2v.wan22` and every `*. …

Source. PR #19 · `feat/phase11-characters`
