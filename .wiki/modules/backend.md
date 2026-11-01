---
scope: project
severity: preference
triggers: []
slots: []
sources: []
links: []
---

# backend/ — the Python `studio` package: HTTP API, one GPU job queue, pipelines, recipes and the engine

## What it is for

Everything that runs a model or keeps state: a FastAPI server on 127.0.0.1 that accepts jobs,
runs them one at a time on the GPU through pipelines and recipes, stores artifacts and their
index, and owns the comic episode documents. The package is `backend/studio/`; tests are
`backend/tests/`. The package is installed editable with `--no-deps`
(`backend/pyproject.toml:9`, `backend/studio/settings.py:19`); the dependencies are pinned in the
root `requirements.txt`.

## Entry points

- `python -m studio.server [--port N] [--exit-on-stdin-eof]`: `backend/studio/server.py:88-91`.
  It builds every pipeline and recipe with their shared models (`backend/studio/server.py:98-155`),
  binds 127.0.0.1 (`backend/studio/server.py:68-69`), prints `STUDIO_READY port=<n>` once
  listening (`backend/studio/server.py:77`) and exits with `app.state.exit_code`
  (`backend/studio/server.py:157`).
- `create_app(settings, pipelines, engine, ...)`: `backend/studio/api/app.py:284`. Its lifespan
  opens the store, starts the queue and recovers interrupted comic work
  (`backend/studio/api/app.py:295-312`). Routes start at `backend/studio/api/app.py:345`; the comic
  routers are mounted at `backend/studio/api/app.py:322` from `backend/studio/api/comic.py:1335`.
- A job is a pipeline name plus a request: `POST /jobs` (`backend/studio/api/app.py:366`), queued
  by `JobQueue.submit` (`backend/studio/jobs/queue.py:105`). The list of pipelines and their
  request schemas is `GET /pipelines` (`backend/studio/api/app.py:357-360`).

## Inside

| Part | Role | Anchor |
| --- | --- | --- |
| `pipelines/` | One task each; contract `name`, `Request` (Pydantic), `run(req, ctx)` returning outputs | `backend/studio/pipelines/base.py:73-77` |
| `recipes/` | Chains of pipelines as one job via `ctx.step(name, request)`; all comic stages | `backend/studio/recipes/base.py:1-7`, `backend/studio/pipelines/base.py:35` |
| `jobs/queue.py` | One GPU worker in submission order; GPU work in a thread | `backend/studio/jobs/queue.py:45`, `:147` |
| `jobs/store.py` | SQLite index (SQLModel) over jobs, artifacts, sheets | `backend/studio/jobs/store.py:229-240` |
| `storage.py` | Artifact files; a PNG or MP4 carries its own parameters | `backend/studio/storage.py:1-8` |
| `engine/` | Model groups and RAM budget, samplers, LoRA, LLM expansion, MOSS, Wan, H3, quantisation | `backend/studio/engine/registry.py:48-53`, `backend/studio/engine/llm.py:252` |
| `comic/` | Episode document, service, script, layout, lettering, render, export, run-to-end | `backend/studio/comic/service.py:1-5`, `backend/studio/comic/runner.py:69` |
| `settings.py` | Data directory and every known environment variable | `backend/studio/settings.py:198-230`, `:261` |

## Dependencies

- Inbound: the frontend over HTTP and `/events` (see `frontend`); the Tauri shell spawns the
  server (`frontend/src-tauri/src/lib.rs:121`); most `tools/` scripts import `studio` directly
  (see `tools`); `assets/comic/` is read from the checkout (see `assets`).
- Outbound: model files under `<data_dir>/models` described by `backend/studio/engine/catalogue.py`;
  Gemini, DeepSeek and Ollama for expansion and comic scripts (`backend/studio/engine/llm.py:1-6`,
  defaults at `backend/studio/settings.py:76-80`); TypeSafe and the Mica helper process for layout
  Choice (`backend/studio/comic/mica_server.py`).

## Tests

`pytest.ini` points at `backend/tests` with `pythonpath = backend`. `backend/tests/conftest.py:66-68`
builds the app with a fake pipeline and an empty `ModelRegistry`, so most of the suite runs without
a GPU; GPU-only cases skip themselves (`backend/tests/test_video_h3.py:84`, `:173`). An autouse
fixture points `REPO_ROOT` at a temp dir so the real `.env` with keys is never read
(`backend/tests/conftest.py:49-53`). Several tests load `tools/` scripts by file path
(`backend/tests/test_fetch_models.py:9-10`, `backend/tests/test_convert.py:11-12`).

## What trips a newcomer

- The store is touched only from the event-loop thread; the GPU thread reports through
  `call_soon_threadsafe` (`backend/studio/jobs/store.py:3-4`, `backend/studio/jobs/queue.py:136`).
  Comic service operations follow the same rule (`backend/studio/comic/service.py:1-2`).
- There are no migrations: `create_all` makes missing tables, and new columns are added by hand in
  `Store.__init__` (`backend/studio/jobs/store.py:235-240`). A new column on an existing table needs
  a line there.
- A new pipeline or recipe exists only once it is constructed in `server.py`'s `registry(...)` call
  (`backend/studio/server.py:110-151`); the tests' app registers only fakes.
- Comic recipe outputs never reach the gallery: each image is saved under the outer job tied to its
  episode (`backend/studio/recipes/comic.py:1-5`).
- Episode writes carry the revision the client read; a stale one raises `Conflict`
  (`backend/studio/comic/service.py:4-5`, `:277`, `:496`).
- Some routes refuse while a job runs, with a Korean 409 message (`backend/studio/api/app.py:340-343`);
  backend error texts stay as written (Korean or English).
- Only one model group sits on the GPU; others wait in system RAM within `STUDIO_RAM_BUDGET_GB`
  (`backend/studio/engine/registry.py:1-7`, `:53`), and every GPU fetch passes the expander's
  `free_gpu` gate (`backend/studio/server.py:152`, `backend/studio/engine/llm.py:557`), which refuses
  while another Ollama model holds VRAM.
- `PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True` is set before the first CUDA allocation
  (`backend/studio/server.py:96`); scripts that import the engine without `server.py` do not get it.
- Settings changes apply only after a restart: `POST /restart` exits with 75
  (`backend/studio/api/app.py:71`, `:646-655`) and the Tauri shell starts the server again.
- Files are large: `backend/studio/comic/service.py` is about 4 000 lines and
  `backend/studio/api/comic.py` about 2 200; search by function name rather than reading top down.
- Never run ComfyUI to check parity; tests pin ComfyUI's values from committed JSON
  (`backend/tests/comfy_reference.json`). See `privacy-boundary`.
