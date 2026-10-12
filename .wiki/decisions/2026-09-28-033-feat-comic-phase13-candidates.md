---
scope: project
severity: preference
triggers: []
domain: ''
title: "feat: comic phase 13 — panel candidates and provisional scoring"
pr: 33
merged: 2026-09-28
branch: "feat/comic-phase13-candidates"
---

# feat: comic phase 13 — panel candidates and provisional scoring

What. Implements `docs/plans/comic/13-candidates.md` under the contracts in `docs/plans/comic/0-overview.md`. Details and measurements are in the plan's Outcome section.

Why. Result: panels render 1–8 candidates (default 2). More than one is scored on the CPU by the pinned provisional scorer, and the highest score is kept. The user can keep any other, and an interrupted group resumes only its missing candidates. - Scorer pin and fetch (`tools/fetch_comic_scorer.py`): `cafeai/cafe_aesthetic@48a3437` (AGPL-3.0). …

Source. PR #33 · `feat/comic-phase13-candidates`
