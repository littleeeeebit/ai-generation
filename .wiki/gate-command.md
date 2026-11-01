---
scope: project
severity: contract
triggers: ["(?i)pytest|테스트|test|게이트|gate|conda|venv|\\.venv|uv |파이썬|python|interpreter|인터프리터|requirements|pip "]
slots: []
sources: [.wiki/adapter.toml#L5, commit:0ddd0cd]
links: ["live-check-launch"]
---

# Python runs in the conda env `ai-generation`; the gate is pytest from the repo root in it

Rule. Every Python command for this repository runs in the conda env `ai-generation` (Python
3.12): `conda run --no-capture-output -n ai-generation python ...`, or after `conda activate
ai-generation`. Never create a `.venv` or use `uv`, and never run the system or base Anaconda
Python against the code. The gate is `python -m pytest` at the repository root in that env
(`.wiki/adapter.toml:5`); `pytest.ini` points it at `backend/tests` with `pythonpath = backend`.
While working, run only the affected test files (`python -m pytest backend/tests/test_x.py`);
the whole suite is the server's round. The env's interpreter is
`C:\Users\dasdk\anaconda3\envs\ai-generation\python.exe`, at the env root, not under `Scripts/`.
Frontend checks are separate: `npm test`, `npm run lint`, `npm run build` in `frontend/`.

Why. The plans first described a `uv venv .venv` and a `<venv>/Scripts/python.exe` launch path;
the environment that was actually built is the conda env, and commit `0ddd0cd` (#3) corrected the
plans after verifying that the env's `python.exe` spawned without `conda activate` keeps CUDA and
SageAttention working. The pins in `requirements.txt` (torch cu130, SageAttention,
triton-windows) exist only for Python 3.12 there (`requirements.txt:1-9`). The Tauri shell
hard-codes that interpreter (`frontend/src-tauri/src/lib.rs:19`).

What goes wrong. Another interpreter lacks the CUDA wheels or `studio` itself (installed editable
into the env, `backend/studio/settings.py:19`): imports fail, or tests pass against a different
torch than the app runs. A `Scripts/python.exe` path does not exist in a conda env, so the
desktop app cannot start its backend.
