---
scope: project
severity: preference
triggers: []
domain: ''
title: "You can select a 'MOSS page' renderer that draws the entire comic episode page at once using MOSS."
pr: 66
merged: 2026-11-01
branch: "moss-page-layout-renderer"
---

# You can select a 'MOSS page' renderer that draws the entire comic episode page at once using MOSS.

What. Added a third 'MOSS page' option to the renderer selection. If selected, it draws once per page. The first reference image of a character placed on the page is used as the standard for that character. Other renderers and default values remain the same. - Location: `frontend/src/comic/EpisodeEditor.tsx`'s `RENDERER_LABEL`, `backend/studio/comic/models. …

Why. The comic screen receives the situation and characters to generate the script, panel layout, panel illustrations, and speech bubbles from start to finish. Until now, panel illustrations were drawn separately for each panel. There were two renderers: Anima, the default illustration model, and the MOSS illustration model, which draws characters based on a single reference image. Drawing separately for each panel caused character faces and colors to vary between panels even within the same page, and it took tens of minutes per page. Drawing the page at once allows one page to be read as a single image, and in this measurement, it took about 7 and a half minutes for two pages.

Source. PR #66 · `moss-page-layout-renderer`
