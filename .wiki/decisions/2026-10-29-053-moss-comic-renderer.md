---
scope: project
severity: preference
triggers: []
domain: ''
title: "You can draw comic episodes with MOSS, and the first character is drawn by looking at one reference image."
pr: 53
merged: 2026-10-29
branch: "moss-comic-renderer"
---

# You can draw comic episodes with MOSS, and the first character is drawn by looking at one reference image.

What. Added an item to the episode settings to select a model to draw panels. The selectable models are Anima and 'MOSS + reference image', and the default is Anima. Click one of the two in the image settings on the episode edit screen. Older episodes without this item are read as Anima. - Location: `models.py`'s `EpisodeSettings`, `service.py`'s `_settings_storage`, `EpisodeEditor.tsx`, `doc. …

Why. The comic feature starts from a single line of situation and automatically proceeds to script, page division, panel layout, panel drawing, speech bubbles and text, and exports to PNG, PDF, or CBZ. Until now, panel drawings were always drawn by the Anima model. Since Anima draws characters only by tags (a list of words like hair color, clothes), the face of the same person could change slightly when the panel changes. To compare with actual episodes whether the problem of the same person's appearance wavering in each panel can be reduced with a reference image, it was necessary to be able to change the model on an episode-by-episode basis. Since running the Anima-only step on MOSS panels would change the drawing back to the Anima art style, making the comparison meaningless, it was set to be skipped.

Source. PR #53 · `moss-comic-renderer`
