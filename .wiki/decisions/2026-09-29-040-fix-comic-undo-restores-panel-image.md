---
scope: project
severity: preference
triggers: []
domain: ''
title: "fix: comic — a panel an undo brings back keeps its image"
pr: 40
merged: 2026-09-29
branch: "fix/comic-undo-restores-panel-image"
---

# fix: comic — a panel an undo brings back keeps its image

What. A panel deleted, saved, then brought back with Undo returned without its image, while its render still read `accepted`. This has been so since phase 2.

Why. A save takes a panel's server fields (`image_id`, `seed`, `render_size`) only from panels still on the stored pages, so a panel id that comes back counts as new and gets none. Its render record stays in the stage state, so the status still read `accepted`. The preview did the same, and only looked at the panel's own page. …

Source. PR #40 · `fix/comic-undo-restores-panel-image`
