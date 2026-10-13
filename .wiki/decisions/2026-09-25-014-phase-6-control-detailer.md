---
scope: project
severity: preference
triggers: []
domain: ''
title: "feat: phase 6 — composition control and the face detailer"
pr: 14
merged: 2026-09-25
branch: "phase-6-control-detailer"
---

# feat: phase 6 — composition control and the face detailer

What. Implements `docs/plans/6-control-detailer.md`. Details and every number are in its Outcome section.

Why. `controls` on every Anima request (t2i, i2i, inpaint): up to 3 LLLite controls — pose, depth, `any-test-like-v2` (lines, sketch or grey) — with strength and a start/end window, on the phase 5 LLLite port - `control.extract`: DWPose (CPU, onnxruntime; drawn in controlnet_aux's style), Depth Anything V2 Large, grey; a `keypoints` request redraws an edited pose - `detail. …

Source. PR #14 · `phase-6-control-detailer`
