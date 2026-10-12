---
scope: project
severity: preference
triggers: []
domain: ''
title: "feat: comic phase 10 — layout filtering, fallback and geometry"
pr: 30
merged: 2026-09-27
branch: "feat/comic-phase10-layout-geometry"
---

# feat: comic phase 10 — layout filtering, fallback and geometry

What. Implements `docs/plans/comic/10-layout-geometry.md` under the contracts in `docs/plans/comic/0-overview.md`. Details and measurements are in the plan's Outcome section.

Why. Shortlist: `layouts.intent` reads a page's panel count, shots, written lines and emphasis; the library is filtered to that count read right to left and ranked by shot fit, text room, emphasis and structure. Structure has three parts: tier lines straight across the page, the frames' order equal to the order the geometry reads (so blockage against the story counts), and one lead panel. …

Source. PR #30 · `feat/comic-phase10-layout-geometry`
