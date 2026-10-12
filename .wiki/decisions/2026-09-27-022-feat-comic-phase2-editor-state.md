---
scope: project
severity: preference
triggers: []
domain: ''
title: "feat: comic phase 2 — page editing and durable stage state"
pr: 22
merged: 2026-09-27
branch: "feat/comic-phase2-editor-state"
---

# feat: comic phase 2 — page editing and durable stage state

What. Implements `docs/plans/comic/2-editor-state.md` under the contracts in `docs/plans/comic/0-overview.md`. Details and measurements are in the plan's Outcome section.

Why. Schema v2: panels with stable ids, `order` and a four-corner `polygon` (rectangle until phase 10), `crop` (cover/contain, focal point); bubble `tail`. 1–8 panels per page, 1–16 pages; add, move and delete pages; add panels as an equal-row grid read right to left. Everything clamped to the page. …

Source. PR #22 · `feat/comic-phase2-editor-state`
