---
scope: project
severity: preference
triggers: []
domain: ''
title: "feat: comic phase 16 — pose library, and models off ComfyUI"
pr: 37
merged: 2026-09-29
branch: "feat/comic-phase16-pose-library"
---

# feat: comic phase 16 — pose library, and models off ComfyUI

What. Implements `docs/plans/comic/16-pose-library.md` under the contracts in `docs/plans/comic/0-overview.md`, and moves every model off ComfyUI into `models/`, one folder per kind. Two commits, one per topic. …

Why. Result: a rendered panel's image becomes a library pose through Save pose, and a render takes a pose from the library through Auto, Pinned or Off. - Capture: RTMW (phase 15's pick, assisted) reads the panel's image. The pose editor always opens on the points with the suggested tags (shot, action tags, head count). The corrected points and confirmed tags are saved as a revisioned `PoseEntry`. …

Source. PR #37 · `feat/comic-phase16-pose-library`
