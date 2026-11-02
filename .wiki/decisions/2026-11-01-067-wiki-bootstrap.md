---
scope: project
severity: preference
triggers: []
domain: ''
title: "Filled the first wiki of this repository that the coding agent reads (no changes in app behavior)."
pr: 67
merged: 2026-11-01
branch: "wiki-bootstrap"
---

# Filled the first wiki of this repository that the coding agent reads (no changes in app behavior).

What. Summarized the entire repository structure in one sheet. It contains what the app does, the responsibilities of each top-level folder, how the screen, server, and shell communicate with each other, and how to install, run, and test. - Location: `.wiki/project.md` - Wrote one sheet each for the four parts: server, screen, tool scripts, and included comic materials. Each sheet covers what it does, entry points, dependencies, and points where newcomers are likely to stumble, and attaches files and line numbers as evidence for each claim. - Location: `. …

Why. This repository is a studio app for one person to create pictures, videos, and Korean comics on their PC. The coding agent working in this repository automatically receives and reads wiki documents according to the user's utterance. Until now, there were only a few rules, and there were no documents for the repository's structure and working procedures. Every time the agent worked, there was a risk of repeating the mistake of re-reading the same structure and leaving behind processes that increment keys or hold ports. By leaving behind facts once verified along with evidence, we reduce that repetition.

Source. PR #67 · `wiki-bootstrap`
