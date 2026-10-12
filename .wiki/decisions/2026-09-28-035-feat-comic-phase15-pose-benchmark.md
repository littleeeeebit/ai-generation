---
scope: project
severity: preference
triggers: []
domain: ''
title: "feat: comic phase 15 — pose benchmark, and RTMW as the pose extractor"
pr: 35
merged: 2026-09-28
branch: "feat/comic-phase15-pose-benchmark"
---

# feat: comic phase 15 — pose benchmark, and RTMW as the pose extractor

What. Implements `docs/plans/comic/15-pose-benchmark.md` under the contracts in `docs/plans/comic/0-overview.md`. Details and measurements are in the plan's Outcome section.

Why. Result: the report (`487ffd61`, rule 2) selects RTMW-l with rtmlib's HumanArt YOLOX-m, in assisted mode. It reaches 66.2% usable-pose recall on the frozen 100 test images (92 of 139 persons), against DWPose at 53.2% and ViTPose-B at 56.8%. That is under the 70% bar for automatic use. The selection now drives the studio's own `control. …

Source. PR #35 · `feat/comic-phase15-pose-benchmark`
