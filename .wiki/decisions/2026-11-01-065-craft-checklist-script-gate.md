---
scope: project
severity: preference
triggers: []
domain: ''
title: "The cut script is checked against comic writing rules, and a writing checklist is displayed for each page."
pr: 65
merged: 2026-11-01
branch: "craft-checklist-script-gate"
---

# The cut script is checked against comic writing rules, and a writing checklist is displayed for each page.

What. The cut script is rejected if it violates four writing rules. These are: when the same camera distance and angle appear in three consecutive cuts within one page; when the first cut of a scene is not a long shot or full shot showing the location; when the most emphasized cut on a page with three or more cuts is not at least 0.3 higher than the median value, meaning there is no protagonist cut; and when two close-up cuts with dialogue appear consecutively. The reason for rejection includes the rule name and the location of the cut to be fixed. - Location: `script.py`'s `craft_errors`, `script. …

Why. In comic screen production, when the situation and characters are written, the language model sequentially writes the story flow, page breaks, and cut script (camera distance and angle, emphasis level, dialogue, and sound effects for each cut), then determines the panel layout for the page before drawing. Until now, the cut script was only checked for format, and no one checked if it read naturally as a comic. If only the format was correct, monotonous pages with consecutive identical compositions or all cuts of the same size proceeded to the drawing stage. Only rules that can be judged from the script and corrected by the model are rejected, while items that the model cannot change are only shown as notifications.

Source. PR #65 · `craft-checklist-script-gate`
