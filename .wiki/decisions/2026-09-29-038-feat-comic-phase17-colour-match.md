---
scope: project
severity: preference
triggers: []
domain: ''
title: "feat: comic phase 17 — scene colour matching"
pr: 38
merged: 2026-09-29
branch: "feat/comic-phase17-colour-match"
---

# feat: comic phase 17 — scene colour matching

What. Implements `docs/plans/comic/17-colour-match.md` under the contracts in `docs/plans/comic/0-overview.md`. Details and measurements are in the plan's Outcome section.

Why. A scene's panels can be moved toward one reference panel's colours on the CPU, about a second per panel. The match is its own comic artifact, drawn on the page and exported only while it is current, and one toggle away from the art it came from. - Reference: the user's pick, else the first accepted panel in reading order, else the only colour panel with art. The settings live in `EpisodeSettings. …

Source. PR #38 · `feat/comic-phase17-colour-match`
