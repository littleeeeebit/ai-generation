---
scope: project
severity: preference
triggers: []
domain: ''
title: "feat: comic phase 19 — automatic balloon placement and speaker anchors"
pr: 41
merged: 2026-09-29
branch: "feat/comic-phase19-bubbles"
---

# feat: comic phase 19 — automatic balloon placement and speaker anchors

What. Implements `docs/plans/comic/19-bubble-placement.md` under the contracts in `docs/plans/comic/0-overview.md`. Details and measurements are in the plan's Outcome section. It also adds the plan for phase 19.5, speaker staging (`docs/plans/comic/19. …

Why. Place balloons detects faces and bodies once per shown image, then places every unlocked balloon of the page on the CPU in about 0.2 s, with no model call. Balloons stay off faces and read right to left, then down. A tail is drawn only toward an anchor: proposed while the art shows one face for one speaker, otherwise placed by the user. Locked balloons stay put. …

Source. PR #41 · `feat/comic-phase19-bubbles`
