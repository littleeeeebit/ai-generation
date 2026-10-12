---
scope: project
severity: preference
triggers: []
domain: ''
title: "feat: comic phase 18 — default low-strength unifying pass"
pr: 39
merged: 2026-09-29
branch: "feat/comic-phase18-unifying-pass"
---

# feat: comic phase 18 — default low-strength unifying pass

What. Implements `docs/plans/comic/18-unifying-pass.md` under the contracts in `docs/plans/comic/0-overview.md`. Details and measurements are in the plan's Outcome section.

Why. The unifying pass is on by default. Each scene panel is redrawn once by `i2i.anima` at strength 0.25 from what the page showed before the pass. Both images are kept, and the page shows the pass only while it is current, the pass is on and the panel is not set to Use original. - Source and prompt: the panel's current colour match, else its art; never an earlier pass. …

Source. PR #39 · `feat/comic-phase18-unifying-pass`
