---
scope: project
severity: preference
triggers: []
domain: ''
title: "feat: comic phase 6 — beats to page split"
pr: 26
merged: 2026-09-27
branch: "feat/comic-phase6-pages"
---

# feat: comic phase 6 — beats to page split

What. Implements `docs/plans/comic/6-script-pages.md` under the contracts in `docs/plans/comic/0-overview.md`. Details and measurements are in the plan's Outcome section.

Why. Split schema: `SplitPage {id, index, side, beat_ids, continued_beat_ids, summary, target_panel_count 1–8, emphasis_hint, turn_hook}` and `PageSplit` on `Script.page_split`. Side derives from the index (page 1 is left, read right to left); a turn hook only on a left page before the last - `comic/script.py`: `generate` is now the shared one-repair runner for beats and the split. …

Source. PR #26 · `feat/comic-phase6-pages`
