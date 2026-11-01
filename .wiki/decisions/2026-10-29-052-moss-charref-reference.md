---
scope: project
severity: preference
triggers: []
domain: ''
title: "MOSS Base draws the same character by looking at one reference image."
pr: 52
merged: 2026-10-29
branch: "moss-charref-reference"
---

# MOSS Base draws the same character by looking at one reference image.

What. The image generation model also receives a reference image as input. The compressed fragments of the reference image are attached to a separate location after the text description and treated as a noise-free image. The result is read only from the newly drawn image part. The calculation for the reference side is performed once per sheet and reused at each step. This calculation result is about 2GB, so it is kept in system memory and moved to graphics memory layer by layer. If there is no reference, the same calculation as before is performed. - Location: `backend/studio/engine/moss. …

Why. In the image window, you can create images using MOSS Base and MOSS SFT engines in addition to Anima. The character sheet contains the character's tags and reference image, and if you attach the character chip below the image window, those tags are added to the image description. With this change, MOSS Base receives not only tags but also one image to draw the same character. It uses an additional weight file (CharRef v2) trained to look at and copy the image. When drawing the same character in multiple scenes, details such as clothes or accessories varied from scene to scene with only tags. Making it follow the reference image makes the character less inconsistent.

Source. PR #52 · `moss-charref-reference`
