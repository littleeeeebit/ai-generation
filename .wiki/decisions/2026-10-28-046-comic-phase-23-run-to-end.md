---
scope: project
severity: preference
triggers: []
domain: ''
title: "Execute a comic episode from a single line of situation to all export files at once."
pr: 46
merged: 2026-10-28
branch: "comic-phase-23-run-to-end"
---

# Execute a comic episode from a single line of situation to all export files at once.

What. A new 'Run' view has been added to the episode screen. Once started, it executes from beginning to end in the same way the step buttons did, saving progress at the end of each step and panel. Drawing tasks are added to the work queue one by one as usual, waiting for completion. Therefore, tasks do not stop while waiting for themselves. - Location: `backend/studio/comic/runner.py` of `Runner`, `frontend/src/comic/RunPanel. …

Why. The comic editor creates a plot, page breaks, panel scripts, panel layouts, panel drawings, and speech bubbles in order based on the situation and characters written by the user, and exports them as PNG, PDF, comic book archive (CBZ), or layer bundles. Until now, the user had to press a button for each of these steps. For a 4-page episode, drawing alone takes over 40 minutes, and a person had to watch and press buttons at every step during that time. If the app turned off or was canceled, there was no way to know how far it had progressed.

Source. PR #46 · `comic-phase-23-run-to-end`
