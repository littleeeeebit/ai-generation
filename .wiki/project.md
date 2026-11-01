---
scope: project
severity: preference
triggers: []
slots: []
sources: []
links: []
---

# Project structure — a local, single-user image, video and comic studio on its own diffusers engine

## What it is for

A personal desktop studio for one creator on one Windows PC (RTX 3080 10 GB, 64 GB RAM).
It turns tag prompts (plus an optional idea expanded by an LLM) into images with Anima-2.9B or
MOSS-Image, edits them (i2i, inpainting, pose/depth control, face detailer, SAM masks), upscales
them with SeedVR2, animates them with Wan2.2 or MiniMax H3, and builds whole Korean comic
episodes from a one-line situation and chosen character sheets. Inference runs in its own engine
on diffusers, not ComfyUI (decision B1 in `docs/plans/studio/0-overview.md`). The UI is Korean;
code, docs and plans are English. There is no README; the entry documents are `DESIGN.md` (screen
design, tokens, layouts) and the plan overviews under `docs/plans/`.

## Top-level layout

| Path | What it holds |
| --- | --- |
| `backend/` | The Python package `studio` (`backend/pyproject.toml`, installed with `--no-deps`) and its tests in `backend/tests/` |
| `frontend/` | React 19 + Vite + Tailwind 4 + shadcn/ui app (`frontend/src/`), wrapped in a Tauri 2 shell (`frontend/src-tauri/`) |
| `tools/` | One-off scripts: model fetch and conversion (`fetch_models.py`, `convert_anima29b.py`, `quantize_anima.py`), tag dictionary fetch (`fetch_gelbooru_tags.py`, with `split_proxy.py`), comic data imports (`fetch_comic_layouts.py`, `build_choice_corpus.py`, `fetch_mica.py`), smoke runs (`smoke_*.py`), parity and speed benchmarks (`parity_*.py`, `speed_gate.py`, `step_cache_bench.py`), the expansion eval (`eval_expand.py`, `tools/eval_expand/`) |
| `assets/comic/` | Shipped comic data: OFL Korean fonts, the MangaZero-derived layout library, the Choice and pose corpora |
| `docs/plans/` | Phase plans by programme: `studio/` (phases 1–11), `comic/` (phases 1–23), `moss/`, `speed/`; each overview carries a decision log |
| `docs/knowledge/manga-craft.md` | The craft spec that layout, balloon and reading-order code is judged against |
| `docs/research/` | Review research notes |
| `DESIGN.md` | Design tokens (YAML front matter) and per-screen layout rules |
| `requirements.txt` | Pinned Python dependencies (CUDA 13.0 torch wheels, Python 3.12) |
| `pytest.ini` | Test root `backend/tests`, `pythonpath = backend` |
| `.env.example` | Every environment variable the backend reads, documented |
| `.wiki/` | This wiki: rule pages, `decisions/` (one record per merged PR), `adapter.toml` |

Ignored, machine-local: `models/`, `outputs/`, `studio.db` (all under `STUDIO_DATA_DIR`, the repo
root when unset), `vendor/`, `artifacts/` (scratch output of live checks and reviews), `.env`.

## Backend (`backend/studio/`)

- `server.py` — entry point `python -m studio.server [--port N]`. Binds a socket (port 0 picks a
  free one), prints `STUDIO_READY port=<n>` on stdout once listening, logs to stderr. Exit code 75
  means "restart me" (after `POST /restart`). It also registers every pipeline and recipe.
- `api/app.py` — FastAPI app (`create_app`): jobs, artifacts, uploads, LoRAs, characters, LLM
  info, tag suggestions, settings, restart, models, and the `/events` WebSocket
  (`api/events.py`). Bound to 127.0.0.1 with origin and host allowlists. `api/comic.py` adds
  `/comics`, `/locations`, `/comic-layouts`, `/comic-choice-comparisons`,
  `/comic-pose-benchmarks`, `/comic-poses`.
- `jobs/queue.py` — one GPU worker running jobs in submission order in a thread; `jobs/store.py`
  — the SQLite index over jobs and artifacts (event-loop thread only).
- `storage.py` — artifact files: each PNG or MP4 carries its own generation parameters; the DB is
  only an index. Video goes through the ffmpeg that imageio-ffmpeg bundles.
- `settings.py` — the one data directory every path derives from, and the known env variables the
  settings screen edits in `.env`.
- `pipelines/` — one class per task (`t2i_anima`, `t2i_moss`, `i2i_anima`, `inpaint_anima`,
  `detail_face`, `control_extract`, `sam_mask`, `upscale_seedvr2`, `i2v_wan22`, `h3`,
  `video_retime`, `tag_backfill`), each validating its own Pydantic request
  (contract in `pipelines/base.py`).
- `recipes/` — chains of pipelines run as one job via `ctx.step(name, request)`
  (`recipes/base.py`): t2v recipes and every comic stage (`recipes/comic.py`).
- `engine/` — the model layer: `registry.py` (model groups, one on the GPU, the rest kept in RAM
  within a budget), `catalogue.py` (every model file, where it lives, how to fetch it),
  `sampling.py` (ComfyUI-equivalent samplers), `lora.py`, `prompt.py` (ComfyUI weighting syntax),
  `llm.py` (prompt expansion through Gemini, DeepSeek or a local Ollama model), `moss.py`, `wan.py`,
  `h3.py`, `quant.py` / `step_cache.py` (speed work), `tagger.py`, `detect.py`, `sam.py`,
  `preprocess.py`.
- `comic/` — the comic domain: `models.py` (episode document), `service.py` (episode operations,
  revisions, stage state), `script.py` (situation → beats → page split → panel script),
  `layouts.py` / `choice.py` / `mica.py` (layout library and layout choice by hosted Jev or local
  Mica; `mica_server.py` runs as a separate helper process), `staging.py`, `poses.py`, `scoring.py`,
  `colour.py`, `bubbles.py` (balloon placement), `lettering.py` (Korean fonts, wrapping, emotion
  shapes), `render.py` (canonical page SVG and PNG via resvg), `pagelayout.py` (whole page drawn
  once by MOSS), `export.py` (PNG, layered, PDF, CBZ), `runner.py` (the "run to end" sequence).

## Frontend (`frontend/src/`)

`App.tsx` hosts the gallery-centred main screen (`GenerateBar.tsx`, `Gallery.tsx`, the detail
drawer, `AnimatePanel.tsx`, `MaskEditor.tsx`, `PoseEditor.tsx`) and the secondary screens
(`Settings.tsx`, `Models.tsx`, `Loras.tsx`, `Characters.tsx`, `Comics.tsx`). `comic/` holds the
episode editor (`EpisodeEditor.tsx`, `PageCanvas.tsx` on react-konva, `ScriptEditor.tsx`,
`RunPanel.tsx`, `ExportPanel.tsx`, pickers). `api.ts` is the typed client (openapi-fetch) over
`api/schema.d.ts`, which is generated from the backend's OpenAPI with `npm run gen:api`. Pure
logic sits in small modules with `*.test.ts` beside them.

`src-tauri/src/lib.rs` is the shell: it spawns the conda env's `python.exe` running
`studio.server` (path overridable in `<app config dir>/backend.json`), waits for `STUDIO_READY`,
hands the URL to the webview, respawns on exit code 75 and stops the backend on exit.

## How the parts talk

Frontend and backend speak only HTTP and one WebSocket. In Tauri the URL comes from the shell; in
a browser during development the frontend uses `VITE_API_URL` or `http://127.0.0.1:8765`, and the
Vite dev server is fixed on port 5173 (on the backend's origin allowlist). A request posts a job
naming a pipeline or recipe; the queue runs it on the GPU thread; progress and job state go out
over `/events`; finished images and videos become artifacts read through `/artifacts/{id}/file`.
Comic stages are recipes whose outputs are tied to an episode instead of appearing in the gallery.
External services: Gemini and DeepSeek (expansion, translation, comic scripts), Ollama on
127.0.0.1:11434 (local LLM), TypeSafe (Jev layout choice), the local Mica helper.

## Build, run, test

- Environment: conda env `ai-generation` (Python 3.12), `pip install -r requirements.txt`, then
  the backend package with `--no-deps`. Models are fetched by `tools/fetch_models.py` into
  `<data_dir>/models/`; API keys go in `.env` or the settings screen.
- Run the backend alone: `python -m studio.server --port 8765` from `backend/` in that env.
  Frontend: `npm run dev` in `frontend/` (Vite on 5173), or `npm run tauri dev` for the desktop
  shell, which starts the backend itself. Production: `npm run tauri build`.
- Python tests: `python -m pytest` at the repo root in the env (the gate command in
  `.wiki/adapter.toml`); `backend/tests/conftest.py` builds the app with fake pipelines, so the
  suite needs no GPU. Frontend: `npm test` (node's test runner), `npm run lint` (oxlint),
  `npm run build` (tsc + vite).
- Live checks drive the running app in a browser (see `drive-the-frontend`); `tools/smoke_*.py`
  call pipelines directly. ComfyUI is never run (see `privacy-boundary`).
