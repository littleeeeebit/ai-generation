---
scope: project
severity: preference
triggers: []
domain: ''
title: "Feature: Manga Step 20 — Generative Speech Bubble Drawing"
pr: 43
merged: 2026-10-13
branch: "comic-phase20-generated-bubbles"
---

# Feature: Manga Step 20 — Generative Speech Bubble Drawing

What. Generative mode can be selected for each speech bubble, with the default being vector mode. For each ROI, create an empty speech bubble drawing using the existing Anima inpainting path, find the closed internal area, and fit editable Korean SVG text. If detection or minimum font size fitting fails, display a vector speech bubble over the original. The editor supports manual specification of internal areas, retries, and toggling vector usage.

Why. (the PR body has no reason section; the grounds for this decision were not recorded)

Source. PR #43 · `comic-phase20-generated-bubbles`
