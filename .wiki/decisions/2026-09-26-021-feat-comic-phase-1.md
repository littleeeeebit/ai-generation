---
scope: project
severity: preference
triggers: []
domain: ''
title: "feat: comic phase 1 — manual episode to PNG"
pr: 21
merged: 2026-09-26
branch: "feat/comic-phase-1"
---

# feat: comic phase 1 — manual episode to PNG

What. Implements `docs/plans/comic/1-manual-episode.md` under the contracts in `docs/plans/comic/0-overview.md`. Details are in the plan's Outcome section.

Why. Episodes: an `episode` table (UUID id, JSON pages, stage state) and `/comics` CRUD. 1–16 pages, default 4, each a fixed inset panel, one bubble and one SFX. Every write is a conditional `revision` update; a stale revision is 409 - `comic.render`: `t2i.anima` through `ctx.step` (engine 2, 1 MP, 30 steps, batch 1), child request checked by `check_step` at submit. …

Source. PR #21 · `feat/comic-phase-1`
