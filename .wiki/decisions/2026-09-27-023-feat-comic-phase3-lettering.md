---
scope: project
severity: preference
triggers: []
domain: ''
title: "feat: comic phase 3 — Korean lettering, emotion shapes and SFX"
pr: 23
merged: 2026-09-27
branch: "feat/comic-phase3-lettering"
---

# feat: comic phase 3 — Korean lettering, emotion shapes and SFX

What. Implements `docs/plans/comic/3-lettering.md` under the contracts in `docs/plans/comic/0-overview.md`. Details and measurements are in the plan's Outcome section.

Why. Schema v3: a panel owns its `lines` (`emotion`, text counted in NFC code points); a bubble draws one line (`line_id`, `rotation`, `style_overrides.font_id`); an SFX has `font_id`, `font_px`, `fill`, `stroke`, `stroke_px`, `behind_bubbles`. Episode `settings` (40 characters, 3 lines per panel; 1–200 and 1–8) are checked on save. …

Source. PR #23 · `feat/comic-phase3-lettering`
