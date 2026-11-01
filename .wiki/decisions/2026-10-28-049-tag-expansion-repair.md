---
scope: project
severity: preference
triggers: []
domain: ''
title: "In image idea expansion, tags not in the dictionary are rewritten through a second AI call."
pr: 49
merged: 2026-10-28
branch: "tag-expansion-repair"
---

# In image idea expansion, tags not in the dictionary are rewritten through a second AI call.

What. I put 25 ideas into the repository to be able to measure expansion quality again. It contains named characters and work titles, two characters, Korean ideas, and four exposure levels. Once an actual AI response is recorded, it is re-scored using only the dictionary without GPU or additional calls. Scoring items include the ratio of responses that fit the format, the result ratio by tag (correct as is, spelling corrected, rewritten, discarded), character and work title accuracy, and time and cost per call. - Location: `tools/eval_expand/ideas. …

Why. When 'expand' is turned on in the image generation window and an idea is written in one line, an external AI expands that idea into a list of tags that the animation drawing model can understand. These tags are compared against the tag dictionary of a public image board. The dictionary contains tags actually used on the board and the number of posts with those tags, and tags not in the dictionary are corrected for spelling or discarded. Even the best AI wrote about 15-29% of tags as words not in the dictionary, so even character names were discarded. Corrections that only looked at spelling were replacing them with words that had different meanings.

Source. PR #49 · `tag-expansion-repair`
