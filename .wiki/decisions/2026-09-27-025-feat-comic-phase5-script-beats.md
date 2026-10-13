---
scope: project
severity: preference
triggers: []
domain: ''
title: "feat: comic phase 5 — situation to story beats"
pr: 25
merged: 2026-09-27
branch: "feat/comic-phase5-script-beats"
---

# feat: comic phase 5 — situation to story beats

What. Implements `docs/plans/comic/5-script-beats.md` under the contracts in `docs/plans/comic/0-overview.md`. Details and measurements are in the plan's Outcome section.

Why. Typed transport: `Expander.generate_structured(messages, provider, model, schema)` returns the parsed answer and its usage (`provider, model, seconds, tokens`). Expansion and video prompts call it with unchanged behaviour. Nothing in it translates, so Korean situations and beats pass untouched - `comic/script. …

Source. PR #25 · `feat/comic-phase5-script-beats`
