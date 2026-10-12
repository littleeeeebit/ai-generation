---
scope: project
severity: preference
triggers: []
domain: ''
title: "feat: phase 10 — settings, models, and gallery tag search"
pr: 18
merged: 2026-09-26
branch: "feat/phase10-screens"
---

# feat: phase 10 — settings, models, and gallery tag search

What. Implements `docs/plans/10-screens.md`. Details are in its Outcome section.

Why. Settings screen: every variable in `.env.example` (`settings.KNOWN`), written to the env file by `write_env` (named lines only, comments kept, atomic replace). `settings.check` is the trust boundary; secrets are write-only and come back only as "set" - `STUDIO_ENV_FILE` (real environment only) names the file the backend reads and writes; tests and the live run point it at scratch files, so the rea …

Source. PR #18 · `feat/phase10-screens`
