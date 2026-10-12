---
scope: project
severity: preference
triggers: []
domain: ''
title: "feat: comic phase 7 — page split to panel script"
pr: 27
merged: 2026-09-27
branch: "feat/comic-phase7-panels"
---

# feat: comic phase 7 — page split to panel script

What. Implements `docs/plans/comic/7-script-panels.md` under the contracts in `docs/plans/comic/0-overview.md`. Details and measurements are in the plan's Outcome section.

Why. Closed fields: `Shot` (close_up, bust, cowboy, full_body, wide) and `Angle` (eye_level, above, below, dutch), mapped to Danbooru tags in one dictionary (`prompts.SHOTS` / `ANGLES`). Page panels gain `shot`, `angle` and up to 3 `extras`; `resolve` joins camera, leads, extras, location, then the scene's light and time - Catalogs: `Extra {id, name, tags}` on `Script. …

Source. PR #27 · `feat/comic-phase7-panels`
