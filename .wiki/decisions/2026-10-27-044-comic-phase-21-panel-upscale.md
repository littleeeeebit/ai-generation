---
scope: project
severity: preference
triggers: []
domain: ''
title: "You can select comic panel images one by one to upscale them with SeedVR2 (default is off)."
pr: 44
merged: 2026-10-27
branch: "comic-phase-21-panel-upscale"
---

# You can select comic panel images one by one to upscale them with SeedVR2 (default is off).

What. After color matching and consistency correction are finished, a step to upscale panel images is inserted before determining speech bubble positions. SeedVR2, an image upscaling model, is used for upscaling. The magnification is determined by comparing the number of pixels the panel occupies on the page with the number of pixels in the image. If the image is already large enough, it is skipped. Otherwise, it is upscaled between 1.5x and 4x, ensuring the long side does not exceed 2400 pixels, and any remaining ratio is recorded. …

Why. The comic episode editor generates images for each panel, matches colors between panels, and then exports a 1702×2400 pixel page with speech bubbles and text added. The generated images are about 1 million pixels, so they became blurry when stretched to fit large panels. This solves the problem of small generated images becoming blurry when stretched in large panels. Since the entire page is not upscaled, the text does not become distorted and the page size remains unchanged.

Source. PR #44 · `comic-phase-21-panel-upscale`
