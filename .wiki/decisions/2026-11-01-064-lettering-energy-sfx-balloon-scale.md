---
scope: project
severity: preference
triggers: []
domain: ''
title: "The size, position, and tilt of sound effects and speech bubbles follow the script and panel shape."
pr: 64
merged: 2026-11-01
branch: "lettering-energy-sfx-balloon-scale"
---

# The size, position, and tilt of sound effects and speech bubbles follow the script and panel shape.

What. For each sound effect in the script, I had the size (small, medium, large) and the character making the sound (or the action of the panel itself) written down. The language model creating the script also fills in these two fields, and if a character not in the panel is written, it does not accept the script. - Position: `script.py` of `DraftSfx`, `script.py` of `build_panels`, `models.py` of `Sfx` - The font size follows the panel width. A panel that is one-fifth the width of the page is the standard, and if the width is four times larger, the text becomes twice as large. ...

Why. The comic screen automatically receives dialogue and sound effects (sound characters written large over the drawing, such as 'bang' or 'whoosh') for each panel from the script and places them over the drawing. Speech bubbles are placed in the position with the lowest value (placement score), which is the sum of penalties such as how much they cover the face and body and how far they are from the speaking character. Until now, sound effects did not use this score and were printed in a fixed position within the panel at the same size. Sound effects were printed like the same stamp on every page, so the intensity of the sound was not revealed. Even if speech bubbles moved away from the character, the penalty was small, so they often went to an empty corner of the panel rather than next to the character.

Source. PR #64 · `lettering-energy-sfx-balloon-scale`
