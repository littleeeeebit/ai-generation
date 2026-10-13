---
scope: project
severity: preference
triggers: []
domain: ''
title: "feat: comic phase 9 — MangaZero layout library"
pr: 29
merged: 2026-09-27
branch: "feat/comic-phase9-mangazero"
---

# feat: comic phase 9 — MangaZero layout library

What. Implements `docs/plans/comic/9-mangazero.md` under the contracts in `docs/plans/comic/0-overview.md`. Details and measurements are in the plan's Outcome section.

Why. Pin: `tools/fetch_comic_layouts.py` fetches `jianzongwu/MangaZero` `annotations.json` at revision `f76afc5` (411,925,023 bytes). It checks size, sha256 and the card's MIT licence against the Hub API, streams to a `.part` file and renames it. No image URL is fetched; captions, characters and dialogue are never kept - Import: `comic/layouts. …

Source. PR #29 · `feat/comic-phase9-mangazero`
