---
scope: project
severity: preference
triggers: []
domain: ''
title: "chore: stop tracking docs/.env"
pr: 8
merged: 2026-09-25
branch: "chore/untrack-docs-env"
---

# chore: stop tracking docs/.env

What. An empty (0-byte) `docs/.env` was committed by accident in #7. Keys live in the repo-root `.env`, which `.gitignore` ignores.

Why. This removes the file from the index only. 🤖 Generated with [Claude Code](https://claude.com/claude-code)

Source. PR #8 · `chore/untrack-docs-env`
