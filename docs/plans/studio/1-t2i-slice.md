# Phase 1 — the t2i vertical slice

Goal: in the Tauri app, type a prompt, press generate, watch progress, and see the Anima-2.9B
image land in the gallery. Every layer of `0-overview.md` exists at the end of this phase, each in
its thinnest working form. Later phases widen layers; they do not add new ones.

Decisions this phase rests on (see the decision log in `0-overview.md`): B1 own engine on
diffusers, U1 Tauri sidecar, U3 gallery-centred, phase ordering = vertical slice.

## Scope

In:

- Model preparation for Anima-2.9B (conversion to diffusers layout)
- Engine core: model registry with one resident model, attention backend selection
- Pipeline contract, registry, and one pipeline: `t2i.anima`
- Job queue (one GPU worker) with SQLite persistence
- REST + WebSocket API
- Artifact storage with embedded generation parameters
- Frontend: generate bar, gallery grid, job progress, detail drawer
- Tauri shell that launches and stops the backend as a sidecar
- `DESIGN.md` (design-pass step 1) before any screen is built

Out (phase that owns it):

- Random aspect ratios, LoRA, 2.9B block remap for adapters → phase 2
- LLM prompt expansion → phase 3
- i2i, inpainting, LLLite port → phase 4
- SeedVR2 → phase 5
- Wan, group offload, GGUF, block swap → phase 6
- Comic recipe, Jev, and the comic editor → phase 7
- Latent previews during sampling, caching → after measurement, any phase (`torch.compile` was
  measured and landed in this phase; see "Outcome")

A single resident model needs no offload: Anima-2.9B bf16 (5.6GB) + Qwen3-0.6B text encoder
(~1.2GB) + VAE fits in 10GB. Offload arrives with the first model that does not fit (Wan).

## Repository layout after this phase

```
backend/
  pyproject.toml   declares the `studio` package; installed editable (see below)
  studio/
    engine/        registry.py (models), attention.py (backend select)
    pipelines/     base.py (contract + registry), t2i_anima.py
    jobs/          queue.py (worker), store.py (SQLite: jobs, artifacts)
    api/           app.py (FastAPI), events.py (WebSocket hub)
    settings.py    the one absolute data directory; every path derives from it
    storage.py     artifact paths + PNG metadata
    server.py      entry point: bind socket, start uvicorn, print READY once it listens
  tests/
frontend/
  src/             React app (Vite + TS + Tailwind + shadcn/ui)
  src-tauri/       Tauri v2 shell, sidecar launch
tools/
  convert_anima29b.py
  smoke_t2i.py
models/            (gitignored) converted weights
outputs/           (gitignored) artifacts
DESIGN.md
```

`studio` is importable from any working directory because `backend/` is installed editable into
the `ai-generation` conda env once, after `requirements.txt`:
`python -m pip install -e backend --no-deps`. Every entry point
relies on this one step instead of its own `cwd` or `PYTHONPATH`: the Tauri launch, the browser
development command, `python -m pytest` from the repo root, and `tools/smoke_t2i.py`.

The same reasoning applies to data. Because the working directory is now arbitrary (the Tauri
launch inherits whatever the desktop gives it), no path is relative. `studio.settings` holds one
absolute `data_dir` (env `STUDIO_DATA_DIR`, default: the repo root resolved from the package's own
location), and everything derives from it: `models/`, `outputs/`, the SQLite file, and the
converter's output. Tools take the same setting. A relative `STUDIO_DATA_DIR` is rejected at
startup with an error, in every entry point: resolving it would use each process's own cwd, so
the converter and the Tauri-launched backend could land in different directories.

## Work items

### 1. Model preparation

The official `circlestone-labs/Anima-Base-v1.0-Diffusers` supplies `text_encoder`, `vae`,
`tokenizer`, `t5_tokenizer` and `scheduler`. Only `transformer` and `text_conditioner` come from
the 2.9B checkpoint, because those are what it changed.

`tools/convert_anima29b.py`:

All paths below are under `<data_dir>` and passed to diffusers as absolute paths.

1. Download the official diffusers repo with `huggingface_hub.snapshot_download` into
   `<data_dir>/models/anima-base-diffusers/`.
2. Download the 2.9B bf16 file from Civitai (`/api/download/models/3224434?fileId=3106672`);
   send `CIVITAI_TOKEN` as a bearer header when set. Verify size and the safetensors header
   (40 `net.blocks`, 6 `net.llm_adapter.blocks`).
3. Import diffusers' `scripts/convert_cosmos_to_diffusers.py` and `convert_anima_to_diffusers.py`
   from the pinned 0.40.0 tag (vendored under `tools/vendor/`, not fetched at runtime).
   Register `TRANSFORMER_CONFIGS["Cosmos-2.0-Anima-2.9B"]` = the `Cosmos-2.0-Diffusion-2B-Text2Image`
   config with `num_layers` = 40. The name must contain `Cosmos-2.0`: `convert_transformer`
   picks its key-rename tables by that substring and hits `assert False` otherwise. Split the
   checkpoint with `split_anima_transformer_checkpoint`, run
   `convert_transformer("Cosmos-2.0-Anima-2.9B", ...)` and `convert_text_conditioner`. The
   Cosmos 2.0 key remap already drops the extra `pos_embedder.*` buffers.
4. Build the pipeline and save it as one self-contained folder:
   `ModularPipeline.from_pretrained(<data_dir>/models/anima-base-diffusers)`,
   `load_components(dtype=torch.bfloat16)`,
   `update_components(transformer=<converted>, text_conditioner=<converted>)`, then
   `save_pretrained(<data_dir>/models/anima-2.9b-diffusers, overwrite_modular_index=True)`.
   Copying component folders is not enough: `modular_model_index.json` carries each component's
   `pretrained_model_name_or_path`, and without `overwrite_modular_index=True` components loaded
   from the hub keep pointing at the hub. `save_pretrained` writes `save_directory` verbatim into
   every entry, which is why it must be absolute.
5. Verify from a different working directory than the repo root: with `HF_HUB_OFFLINE=1`, reload
   the saved folder and assert every component entry in its `modular_model_index.json` equals that
   absolute folder and the transformer config has `num_layers` = 40.
6. Refuse to overwrite an existing output unless `--force`.

Loading at runtime: `ModularPipeline.from_pretrained(<data_dir>/models/anima-2.9b-diffusers)`,
`load_components(dtype=torch.bfloat16)`, `.to("cuda")`. Before loading, the engine checks that the
index entries equal the folder being loaded; if the data directory was moved, it fails with an
error naming the fix (`tools/convert_anima29b.py --force`) instead of silently reaching for the
old location or the hub.

### 2. Engine core

- `ModelRegistry`: name → loader function; holds at most one loaded pipeline in phase 1;
  `get(name)` loads on first use and evicts the previous model. The VRAM budget table and LRU of
  B1 are phase 6 work; the `get` signature must not change when they arrive.
- Attention: try `set_attention_backend("sage")` (SageAttention 2), fall back to the native
  backend and log which one is active. Exposed in `GET /health`.
- VAE tiling: one setting. Planned off by default; measurement put it on (see "Outcome").

### 3. Pipeline contract and `t2i.anima`

```python
class Pipeline(Protocol):
    name: str
    Request: type[BaseModel]
    def run(self, req, ctx: RunContext) -> list[Artifact]: ...
```

`RunContext` carries the engine, a progress callback, and a cancel flag checked between steps.

`T2IAnimaRequest` fields: `prompt`, `negative_prompt` (default = the model card's recommended
negative), `width`, `height` (multiples of 16, 512–1536), `steps` (default 30), `cfg` (default 4.5),
`seed` (optional; drawn and recorded when absent), `batch` (1–4). Validation lives here and only
here; the frontend renders the schema.

Sampler (changed during the phase at the user's request): `studio.engine.sampling.KSampler`
replaces the shipped `FlowMatchEulerDiscreteScheduler`. It ports ComfyUI's flow-model math for
`euler`, `euler_ancestral`, `dpmpp_2m`, `res_multistep`, `er_sde` and the `simple`, `normal`,
`sgm_uniform`, `karras`, `beta`, `beta57`, `linear_quadratic` schedules, with `shift` as a
request field. Request fields `sampler`, `scheduler`, `shift` (defaults euler, sgm_uniform, 3.0).
`dpmpp_2m_sde` is not ported: ComfyUI drives it with a Brownian-tree noise sampler (torchsde).

### 4. Jobs

- SQLite via SQLModel: `jobs(id, pipeline, request_json, status, progress, error, created_at, finished_at)`,
  `artifacts(id, job_id, kind, path, parent_ids, pipeline, request_json, seed, width, height, created_at)`.
- One asyncio worker runs jobs in order; GPU work runs in a thread so the event loop stays free.
- Status: `queued → running → done | failed | cancelled`. On startup, any `running` row becomes
  `failed` with error "interrupted".
- Cancel: queued → removed; running → flag set, checked at the next step callback.

### 5. API

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/health` | Ready flag, GPU name, attention backend, loaded model |
| `GET` | `/pipelines` | Names and JSON schemas of every `Request` |
| `POST` | `/jobs` | `{pipeline, request}` → job id; 422 on schema failure |
| `GET` | `/jobs/{id}` | Job state |
| `DELETE` | `/jobs/{id}` | Cancel |
| `GET` | `/artifacts?cursor=&limit=` | Newest first, cursor paging |
| `GET` | `/artifacts/{id}` | Metadata |
| `GET` | `/artifacts/{id}/file` | The image |
| `WS` | `/events` | `job.updated {id, status, progress}`, `artifact.created {id, job_id}` |

Bind to `127.0.0.1` only. That stops other machines, not other web pages: any page open in a
browser on this machine can reach a localhost port. The API has no auth, so three guards. The
first two share one origin allowlist (the Tauri origin and the Vite dev origin); the third uses
a host allowlist:

- HTTP: `CORSMiddleware` with that allowlist. It covers HTTP only — Starlette passes WebSocket
  scopes through untouched.
- WebSocket: `/events` checks the handshake's `Origin` header against the same allowlist and
  closes the socket before `accept()` otherwise.
- Host: `TrustedHostMiddleware` allowing only `127.0.0.1` and `localhost`. A DNS-rebinding page is
  same-origin with its own hostname, so CORS never fires; its `Host` header is what gives it away.

### 6. Storage

`outputs/YYYY-MM-DD/<artifact_id>-<8 hex>.png` (the suffix because SQLite reuses a rolled-back
row's id; review round 2), with the pipeline name and request JSON in a PNG `tEXt`
chunk, so an image alone is enough to reproduce it. The DB is an index over the files.

### 7. Frontend

Before building: write `DESIGN.md` (tokens and reasons) per the `design-pass` skill, then follow
its order — layout, measured alignment, type hierarchy, colour chosen by the user, whitespace.

- Generate bar (bottom): prompt, negative prompt (collapsed), size presets (a handful of fixed
  sizes until phase 2), steps, CFG, seed, batch, generate button. Fields come from
  `GET /pipelines` schema, not hard-coded.
- Gallery: CSS grid of artifacts, newest first, infinite scroll by cursor. Virtualisation waits
  until it is measured to be needed.
- Job chip: queued/running jobs with progress; cancel.
- Detail drawer: the image, its parameters, "copy parameters to generate bar".
- API types generated with `openapi-typescript` from `/openapi.json`; calls through `openapi-fetch`.
- Async ownership (U5): the generate bar applies only results for job ids it created; other
  `artifact.created` events only prepend to the gallery.

### 8. Tauri launches the backend

"Sidecar" here means the U1 decision — the app starts and stops the backend — not Tauri's
`Command.sidecar` API. That API only runs binaries declared in `bundle.externalBin` with a
target-triple suffix, which an existing conda env's `python.exe` is not. Registering a real
`externalBin` sidecar belongs to the deferred bundling work.

- Spawn from Rust in the Tauri `setup` hook with `std::process::Command`: program
  the `ai-generation` conda env's `python.exe`, args `-m studio.server`, stdout and stdin piped,
  no console window (`CREATE_NO_WINDOW`). Rust-side spawning needs no shell plugin and no webview
  capability; the webview never gets permission to spawn processes. The interpreter path comes
  from a settings file (default `C:\Users\dasdk\anaconda3\envs\ai-generation\python.exe`). In a
  conda env `python.exe` sits at the env root, not under `Scripts/` as in a venv. Spawning the
  interpreter directly skips `conda activate`, so the backend must not depend on variables that
  activation sets; CUDA comes from the torch wheel, not from the env's activation scripts.
  `studio` imports because of the editable install, whatever the working directory.
- `studio.server` creates one socket bound to `127.0.0.1:0` and hands that same socket to
  uvicorn (`Server.serve(sockets=[sock])`), so the announced port is the listening port. It
  starts the server as a task, waits until `server.started` is true (uvicorn sets it after the
  lifespan startup and after the listener exists), and only then prints one line
  `STUDIO_READY port=<n>` to stdout. Tauri reads it and hands the base URL to the webview.
  Timeout 60s → error screen with the backend's stderr. The model is not loaded at startup; the
  first job loads it, so READY is fast.
- On window close, kill the backend process. Phase 1 has no grandchild processes; phase 5
  (SeedVR2 subprocess) must switch to killing the process tree.
- Development without Tauri: `python -m studio.server --port 8765` (any directory, after the
  editable install) and `npm run dev`; the UI reads the URL from `VITE_API_URL`.

## Checks

Automated (no GPU, run by `python -m pytest`, the adapter's `gate_cmd`):

- Pipeline registry: registering two pipelines exposes both schemas; unknown name → 404.
- Job queue with a fake pipeline: status transitions, cancel while queued, cancel while running,
  restart marks `running` as `failed`.
- API contract with the fake pipeline: submit → events arrive in order → artifact file exists and
  its PNG chunk round-trips the request.
- Conversion guard: a synthetic safetensors header with 39 blocks is refused.
- Startup: launch `python -m studio.server` from a temporary directory (not the repo root) with a
  fake pipeline; when `STUDIO_READY port=<n>` appears, an immediate `GET /health` on that port
  succeeds on the first try.
- Paths: with `STUDIO_DATA_DIR` pointing at a temp dir and the process cwd elsewhere, jobs write
  artifacts and the SQLite file under the data dir only.
- Browser guards: a `/events` handshake with a foreign `Origin` is refused; one with the Vite dev
  origin is accepted; an HTTP request with `Host: evil.example` gets 400.

GPU smoke (`tools/smoke_t2i.py`, run by hand): converted model loads; one 1024×1024 image at a fixed
seed; output is 1024×1024, not blank (pixel std above a threshold); prints seconds per step and
peak VRAM. Record the numbers in the PR.

Live (the adapter's `live_cmd`): launch the Tauri app, submit three jobs, cancel the second while
it is running, let the other two finish. Restart the app and confirm the gallery shows exactly the
two finished images, and `GET /jobs/<second id>` returns `cancelled` with no artifact.

## Exit criteria

- All automated checks green.
- Smoke script numbers recorded: seconds per step and peak VRAM at 1024², bf16, SageAttention on.
- Live run done as described, with a screenshot in the PR.

## Risks

| Risk | Signal | Fallback |
| --- | --- | --- |
| diffusers Anima pipeline assumes 28 layers somewhere | Load error or garbage output at `num_layers` = 40 | Compare against the base 28-layer model with the same seed; patch the assumption locally |
| Civitai download needs auth | 401/403 | `CIVITAI_TOKEN` env var; manual download path flag |
| SageAttention wheel fails on this driver | Import or kernel error | Native attention; recorded in `/health` |
| Output quality below ComfyUI due to sampler gap | Visual comparison | Accept for phase 1; sampler work is a named later task |
| Sidecar leaves Python running after a crash | Process remains after the window closes | Backend exits when its stdin closes (Tauri holds the pipe) |

## Outcome (2026-09-24)

Checks:

- Automated: `python -m pytest`, 26 passed. Adds sampler/schedule parity against values produced
  by ComfyUI's own code (`tools/comfy_reference.py` → `backend/tests/comfy_reference.json`).
- Smoke (`tools/smoke_t2i.py`, 1024², 30 steps, bf16, sage, compiled): 0.89 s/step, 27.9 s end
  to end, peak VRAM 7.15 GiB allocated / 7.28 GiB reserved. Same for euler + sgm_uniform and
  er_sde + normal. Reference on this card: the user's ComfyUI runs the same weights at 1.04 s/it.
- Live, in the Tauri app: three jobs submitted through the UI, the second cancelled from its
  chip at 27%. After a restart the gallery showed exactly the two new images plus the two older
  ones, and `GET /jobs/5` returned `cancelled` with no artifact. Closing the window stopped the
  backend; force-killing `studio.exe` also stopped it (stdin EOF).

Deviations and why:

| Planned | Done | Why |
| --- | --- | --- |
| VAE tiling off by default | On (`STUDIO_VAE_TILING=0` turns it off) | A full 1024² decode peaks at 11 GiB and spills past the 10 GB card: 17 s. Tiled: 7.1 GiB, 1.4 s, no visible seams |
| `torch.compile` after measurement, any phase | On in phase 1 (`STUDIO_COMPILE=0` turns it off) | Measured: transformer forward 0.60 s → 0.46 s. First compile per shape ~2 min, ~15 s once Inductor's disk cache is warm |
| Sampler gap accepted | ComfyUI-equivalent samplers in the engine | User request |
| — | Sage is set on the transformer *last* | `set_attention_backend` also sets diffusers' global default. The Cosmos processors follow only the global; the Anima text conditioner (attn_mask, which sage rejects) honours its own. Pinning the conditioner after the transformer had silently put the transformer back on native attention |
| — | TypeScript pinned to 5.9 | `openapi-typescript` 7.13 (latest) peers on TypeScript 5 |
