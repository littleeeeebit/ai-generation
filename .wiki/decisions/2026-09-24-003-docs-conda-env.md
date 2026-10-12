---
scope: project
severity: preference
triggers: []
domain: ''
title: "docs: the environment is the conda env ai-generation"
pr: 3
merged: 2026-09-24
branch: "docs/conda-env"
---

# docs: the environment is the conda env ai-generation

What. `requirements.txt` header and the overview's install commands now describe the conda env that was actually created: `conda create -n ai-generation python=3.12`, activate, upgrade pip/setuptools/wheel, `pip install -r requirements. …

Why. The env installs from `requirements.txt` with pip (exit 0, `pip check` clean). - Running the env's `python.exe` directly with no `conda activate` (`CONDA_PREFIX` unset) from outside the repo: `torch.cuda.is_available()` is True on the RTX 3080 and a `sageattn` call returns finite output — so the Tauri launch does not need activation. 🤖 Generated with [Claude Code](https://claude.com/claude-code)

Source. PR #3 · `docs/conda-env`
