---
scope: project
severity: preference
triggers: []
domain: ''
title: "The time for one image is reduced from 35 seconds to 19 seconds, and to 11 seconds with the new turbo mode, showing the time taken step by step."
pr: 54
merged: 2026-10-29
branch: "speed-profile-step-cache-fewstep"
---

# The time for one image is reduced from 35 seconds to 19 seconds, and to 11 seconds with the new turbo mode, showing the time taken step by step.

What. It records the time taken for each task step by step and displays it in the detail panel when opening an image in the gallery. The steps are model loading/moving, merging additional weights, prompt interpretation, sampling (number of steps × seconds per step), image restoration, face retouching, and tagging. It also shows the remaining time and the peak graphics memory. Steps occurring within other steps are not counted twice. - Location: `timing.py` of `phase`, `queue.py` of `_drain_peak`, `Gallery. …

Why. The studio's image window receives tags or sentences to draw anime images. The image starts from noise and is refined by repeating the same calculation 30 times (sampling), and this step accounts for most of the time per image. Three-quarters of the time per image is sampling, but it was not visible where the time was spent. Since the two methods of reducing calculations change the image, they were set to be enabled by default only when passing quality checks.

Source. PR #54 · `speed-profile-step-cache-fewstep`
