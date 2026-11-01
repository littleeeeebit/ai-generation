---
scope: project
severity: preference
triggers: []
domain: ''
title: "Idea expansion translates Korean first, and writes tags for each character in a specified order."
pr: 59
merged: 2026-10-31
branch: "expand-structured-order"
---

# Idea expansion translates Korean first, and writes tags for each character in a specified order.

What. For Korean ideas, regardless of which expansion model is chosen, the translation model specified in the settings translates them into English first, and the expansion model reads that English. Translation translates sentences as they are and does not convert them into a list of tags. If translation is blocked, the external expansion model reads the original Korean text as is, and this computer's model leaves a reason and fails. - Location: `anima_base.py`'s `english`, `llm.py`'s `TRANSLATE`, `llm. …

Why. When you write a one-line idea in the image window, the language model expands it into a list of tags and a short description that the image model can read; this is idea expansion. You can select character cards (bundles of tags such as name, hair color, eye color, and outfit) saved by the user as chips and include them together. Tags were mixed in the order the model wrote them, so one character's clothes could be attached next to another character, and this was more common with smaller models. The method of attaching card tags as they are could not draw other outfits for that character.

Source. PR #59 · `expand-structured-order`
