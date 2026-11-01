---
scope: project
severity: preference
triggers: []
slots: []
sources: []
links: []
---

# tools/ — one-off scripts: fetch, convert, import, smoke, benchmark, parity

## What it is for

Command-line scripts run by hand in the `ai-generation` conda env, outside the app: getting models
and data onto the machine, converting and quantising checkpoints, importing comic data into
`assets/`, measuring speed and quality, and smoke-testing pipelines on the GPU. None of them is
imported by the backend at run time.

## Groups and entry points

Each script's usage line is in its module docstring.

| Group | Scripts | What they do |
| --- | --- | --- |
| Model fetch | `fetch_models.py`, `fetch_comic_scorer.py`, `fetch_mica.py`, `fetch_pose_candidates.py` | Download pinned revisions into `<data_dir>/models`, checking each sha256 against tables in the backend (`tools/fetch_models.py:30-31` reads `studio.engine.catalogue`; `tools/fetch_mica.py:32` reads `studio.comic.mica`) |
| Conversion | `convert_anima29b.py`, `quantize_anima.py`, `vendor/` | Civitai Anima-2.9B into a diffusers folder using diffusers v0.40.0's scripts (`tools/convert_anima29b.py:34`), then the INT8 ConvRot transformer (`tools/quantize_anima.py:3`) that `STUDIO_ANIMA_INT8` needs |
| Data import | `fetch_gelbooru_tags.py`, `split_proxy.py`, `fetch_comic_layouts.py`, `build_choice_corpus.py` | The Gelbooru tag dictionary (`tools/fetch_gelbooru_tags.py:1-2`), with an SNI-splitting proxy for this network (`tools/split_proxy.py:1-2`, loaded at `tools/fetch_gelbooru_tags.py:176`); writers of `assets/comic/layouts/` and `assets/comic/choice/` (`tools/fetch_comic_layouts.py:10`, `tools/build_choice_corpus.py:3`) |
| GPU smoke | `smoke_t2i.py`, `smoke_edit.py`, `smoke_control.py`, `smoke_upscale.py`, `smoke_i2v.py`, `smoke_h3.py` | Build models through `default_registry` in-process and time one pipeline (`tools/smoke_t2i.py:17-19`) |
| Through the running app | `speed_gate.py`, `charref_benchmark.py`, `staging_benchmark.py` | Post jobs to a backend on `--api` (default `http://127.0.0.1:8765`, `tools/speed_gate.py:158`, `tools/charref_benchmark.py:204`) on a scratch data dir |
| Offline evals | `eval_expand.py` (+ `eval_expand/`), `step_cache_bench.py`, `contact_sheet.py` | Tag-expansion scoring against the dictionary without a GPU (`tools/eval_expand.py:1-2`); step-cache candidates; one grid image of results (`tools/contact_sheet.py:1-4`) |
| ComfyUI parity | `comfy_reference.py`, `parity_comfy.py`, `parity_image.py`, `parity_compare.py`, `parity_lllite.py` | Dump or compare ComfyUI's tensors and images against the engine |

## Dependencies

- Most scripts import `studio` (the editable backend package) and resolve paths through
  `studio.settings` (for example `tools/fetch_models.py:30`), so they honour `STUDIO_DATA_DIR` and
  `.env` exactly as the backend does.
- Tokens come from `.env`: `CIVITAI_TOKEN`, `GELBOORU_API_KEY` and `GELBOORU_USER_ID`, `HTTPS_PROXY`
  (`.env.example`).
- Inbound: `backend/tests/` loads several scripts by file path and tests them without network:
  `backend/tests/test_fetch_models.py:9-10`, `backend/tests/test_fetch_tags.py:9-10`,
  `backend/tests/test_split_proxy.py:10`, `backend/tests/test_convert.py:11-12`, plus
  `backend/tests/test_eval_expand.py`. The models screen's fetch command is the same table
  `fetch_models.py` uses (`backend/studio/engine/catalogue.py:4-6`).

## What trips a newcomer

- The ComfyUI parity scripts are closed. `tools/comfy_reference.py:4-6` and
  `tools/parity_comfy.py:3-5` run under ComfyUI's embedded interpreter, and `tools/parity_image.py:32`
  talks to a ComfyUI server on 8188. Running ComfyUI in any form is forbidden by the user's mandate,
  so these are read, never run, and a check that needs them is handed to the user (see
  `privacy-boundary`). `parity_compare.py` and `parity_lllite.py` only consume dumps.
- Pins live in the backend, not in the scripts: a new model revision or corpus means editing the
  backend table (`catalogue.py`, `choice.CORPORA`, `pose_benchmark.PROMPTS`) as well, and a rebuilt
  corpus changes its committed hash (see `assets`).
- The smoke scripts load models into this process; nothing else may hold the GPU, including a
  running backend. Prefer checks through the app (`speed_gate.py` and the benchmarks) for anything
  a user can reach.
- Some scripts import their siblings by inserting `tools/` on `sys.path`
  (`tools/speed_gate.py:30`, `tools/fetch_gelbooru_tags.py:176`); run them from the repo root as
  `python tools/<name>.py`.
- Outputs of measurements go under `artifacts/` (ignored), never into the repository.
- `tools/vendor/` is third-party code copied from diffusers; leave it as upstream wrote it.
