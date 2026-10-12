---
scope: project
severity: preference
triggers: []
domain: ''
title: "chore: attach the shared wiki hooks and rules"
pr: 1
merged: 2026-09-24
branch: "chore/wiki-hooks"
---

# chore: attach the shared wiki hooks and rules

What. Add `.wiki/adapter.toml` so the user-level wiki hook dispatcher serves this project (gate: `python -m pytest`, scratch: `artifacts/`) - Pin the wiki revision in `.wiki/wiki-revision` (`3b9ef2e`) - Ignore machine-local installer output (`.claude/`, `. …

Why. `setup_agents.py --global --check --project <this repo>` exits 0; the SessionStart trial injects into this project 🤖 Generated with [Claude Code](https://claude.com/claude-code)

Source. PR #1 · `chore/wiki-hooks`
