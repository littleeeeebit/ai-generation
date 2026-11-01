---
scope: project
severity: preference
triggers: []
domain: ''
title: "In the image window, images are created using MOSS Base and MOSS SFT in addition to Anima."
pr: 51
merged: 2026-10-29
branch: "moss-image-engine"
---

# In the image window, images are created using MOSS Base and MOSS SFT in addition to Anima.

What. In the text input mode, three models are provided for selection: Anima, MOSS Base, and MOSS SFT. Base and SFT use the same generation path, differing only in the version classification value within the request. When switching the model between Anima and MOSS, the prompt, seed, number of images, character, and aspect ratio are preserved, while other settings such as the number of steps are reset to the default values of the changed model. - Location: `frontend/src/api.ts` of `ENGINES`, `frontend/src/request. …

Why. In the studio's image window, entering text (tags or sentences) creates an image. Until now, the only available image model was Anima, an anime image model. MOSS-Image is another publicly available image model, which comes in two versions: a base version (Base) and a version (SFT) that draws text and screen layouts more cleanly through additional training. With only Anima, which is tailored to anime tags, it was difficult to cleanly create images where text or screen layout is important. Therefore, we have made it possible to select other models suitable for this card in the same window.

Source. PR #51 · `moss-image-engine`
