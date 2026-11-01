---
scope: project
severity: preference
triggers: []
domain: ''
title: "When opening a comic episode, only the situation/characters, the 'run to the end' button, and the pages are visible, while the rest of the settings are folded into one place."
pr: 62
merged: 2026-10-31
branch: "comics-run-first-editor"
---

# When opening a comic episode, only the situation/characters, the 'run to the end' button, and the pages are visible, while the rest of the settings are folded into one place.

What. The episode screen has been reorganized into three parts. From the top, it shows the situation text and character chips, a single 'run to the end' button that displays the progress bar and exported file links, and the page images in order. 'Run to the end' is an execution method that runs all steps to the end without stopping, and this is now the default. - Location: `EpisodeEditor.tsx`, `RunPanel.tsx`'s `RunControl`, `runner. …

Why. On the comic screen, once you set one or two lines of the situation and the characters, the app sequentially creates the story flow, cut script, layout, images, and speech bubbles, and exports them to the comic page. Before this change, when opening an episode for the first time, the run/cancel buttons for each step and over a dozen sets of settings were all visible at once. First-time users could not tell where to click to produce a page among the buttons and settings separated by step. Since a page can be completed with just the default values of the steps, the settings have been moved to a collapsible section that is only opened for exceptions.

Source. PR #62 · `comics-run-first-editor`
