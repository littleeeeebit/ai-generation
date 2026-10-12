---
scope: project
severity: preference
triggers: []
domain: ''
title: "feat: comic phase 14 — face detail and previous-panel continuity"
pr: 34
merged: 2026-09-28
branch: "feat/comic-phase14-continuity"
---

# feat: comic phase 14 — face detail and previous-panel continuity

What. Implements `docs/plans/comic/14-continuity.md` under the contracts in `docs/plans/comic/0-overview.md`. Details and measurements are in the plan's Outcome section.

Why. Result: after scoring, the kept candidate alone is face-detailed; a panel with no face finishes as `no_faces` and keeps its raw image. A panel may continue from an earlier panel of the same scene, shot and angle. Its candidates are then drawn by `i2i.anima` from that panel's kept image, through a comic-owned crop placed around the source's faces when the shapes differ. …

Source. PR #34 · `feat/comic-phase14-continuity`
