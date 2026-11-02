---
scope: project
severity: preference
triggers: []
domain: ''
title: "Draw the comic protagonist based on the reference image so that they appear as the same person in every panel."
pr: 68
merged: 2026-11-02
branch: "anima-identity-snapref-reference"
---

# Draw the comic protagonist based on the reference image so that they appear as the same person in every panel.

What. Added a 'Create reference image' button to the character sheet. Draw a full-body line drawing on a white background using the sheet's tags, and set that image as the first reference image for the sheet. Even if the window is obscured, the button returns immediately once the drawing is finished. - Location: `backend/studio/recipes/character.py` of `CharacterReference`, `frontend/src/Characters. …

Why. For comic panels, write a script with a single line of situation and the selected character sheet, and draw several images (candidates) for each panel to choose the best one. Since the base image model (Anima) has only read text tags until now, the same protagonist would often have different clothing colors or outfits in each panel. With only text tags, clothing colors or props not in the tags would change between panels, making the same protagonist look like a different person. This is prevented by using a single sheet image without training separately for each character.

Source. PR #68 · `anima-identity-snapref-reference`
