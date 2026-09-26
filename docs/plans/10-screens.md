# Phase 10 — settings, models, and gallery tag search

Goal: everything that today lives in `.env` or in a terminal can be seen and changed in the app.
A settings screen holds the API keys (written to `.env`, never shown back), the optimisation
switches, the model folder and the defaults. A models screen shows every model the program knows,
where its files are, whether they are present, and what is loaded where right now. And every image
and video is tagged by the WD tagger as it is made, so the gallery can be searched by tag.

This phase adds two screens, a settings module that writes `.env`, a model catalogue, tagging in
the queue, and a search parameter on `GET /artifacts`. No new pipeline.

Decisions this phase rests on (decision log in `0-overview.md`, 2026-09-25):

| Decision | Chosen |
| --- | --- |
| Settings screen keys | Typed in the app, written to `.env`; the screen shows only "set" |
| Missing model files | Fetched by `tools/fetch_models.py`, not by the app; the models screen shows the command |
| WD tagger | Tags every image for gallery search (phase 5 made the table) |
| Model file location | In place from ComfyUI for now; the models screen makes the eventual move visible |

Privacy boundary: `.env` is closed to the agent, and no check may write it either: overwriting a
real key would destroy a value the agent may not read back. The file the backend reads and writes
is `Settings.env_path`, and every test and the live check point it at a temp file. The live check
sets a dummy key the agent typed for the check, and reads back only "set: true".

## Verified facts (2026-09-25)

| Item | Fact | Effect |
| --- | --- | --- |
| Settings today | `studio.settings.load()` reads `<repo>/.env` with `override=False`, then environment variables: `STUDIO_DATA_DIR`, `STUDIO_VAE_TILING`, `STUDIO_COMPILE`, `STUDIO_GEMINI_MODEL`, `STUDIO_LOCAL_MODEL`, `STUDIO_LOCAL_LLM_URL`; `GEMINI_API_KEY` is read by `engine/llm.py`. Phases 5–9 add `STUDIO_COMFY_MODELS`, `CIVITAI_TOKEN`, `STUDIO_RAM_BUDGET_GB` | One list of known variables, each with a type and a validator |
| Settings lifetime | `Settings` is a frozen dataclass built once per process; the Tauri shell spawns the backend (phase 1) | Changes apply on restart. The shell learns to respawn the backend when it exits with a chosen code |
| `.env.example` | Names only, no values; open to the agent | The known-variable list is checked against it by a test |
| Tag table | `artifact_tag(artifact_id, tag, category, score)` from phase 5 | Search is a join; no new table |

## Scope

In:

- Settings screen and `GET /settings`, `PATCH /settings`, `POST /restart`
- `.env` writer: known keys only, atomic, other lines and comments preserved, secrets write-only
- Model catalogue and the models screen: files, presence, sizes, location, residency, unload
- Tagging inside the queue for every new image and video (poster frame), on the GPU
- A backfill job for Artifacts made before this phase
- `GET /artifacts?tags=…&exclude=…` and a search bar with tag autocomplete

Out:

- Downloading models from the app (the tool does it)
- Moving models out of the ComfyUI folders: that is a later change once ComfyUI is retired; this
  screen only shows which files are still read in place
- Free-text search over prompts

## Repository changes

```
backend/studio/
  settings.py              KNOWN: name, type, secret, restart-needed, validator; write_env()
  engine/catalogue.py      new: model specs (name, files, pipelines, fetch entry), presence, sizes
  engine/registry.py       status(): per group GPU / RAM / disk; unload(name)
  engine/tagger.py         GPU placement inside the worker
  jobs/queue.py            tag after save
  jobs/store.py            artifacts(tags, exclude)
  pipelines/tag_backfill.py new: tags.backfill
  api/app.py               /settings, /restart, /models, /models/{name}/unload, search params
frontend/src/
  Settings.tsx, Models.tsx new screens
  Gallery.tsx              search bar, tag chips on tiles in the drawer
src-tauri/src/             respawn the backend on exit code 75
.env.example               every known variable
```

## Work items

### 1. Settings and `.env`

`KNOWN` lists every variable the backend reads: name, type (secret, bool, int, float, str, path,
choice), whether a change needs a restart (all do today), and a validator. Secrets:
`GEMINI_API_KEY`, `CIVITAI_TOKEN`.

- `GET /settings`: each variable's current effective value and source (`.env`, environment,
  default). Secrets return only `{"set": bool}`.
- `PATCH /settings {name: value | null}`: trust boundary. Unknown names → 422. Values validated by
  type; any value with a newline, `=`, a quote or a NUL → 422. `null` removes the line. Paths must
  be absolute and exist. `STUDIO_DATA_DIR` is shown but not editable here: changing it moves
  every file the program owns, which is a manual step.
- The file: `Settings.env_path`, from the environment variable `STUDIO_ENV_FILE` (absolute path;
  only the real environment can set it, never `.env` itself), default `<repo>/.env`. `load()` reads
  it and `write_env` writes it; nothing else names `<repo>/.env`. The Tauri respawn passes the same
  environment, so a respawned backend keeps the same file.
- `write_env`: read `Settings.env_path` if present, replace or append only the named lines, keep every
  other line and comment in place, write to a temp file in the same folder, `os.replace`. The API
  never returns a secret's value, and no log line contains one.
- A variable set in the real environment wins over `.env` (as today); the screen says so next to
  it, since a `.env` edit would not take effect.
- `POST /restart`: the backend exits with code 75 after answering. The Tauri shell respawns on 75
  (any other exit still stops, as phase 1). Under a browser dev session the screen says to restart
  the command.

### 2. Model catalogue and the models screen

`engine/catalogue.py` holds one spec per model the program uses, built from the phases' settings:
Anima-2.9B (converted), base Anima (for the block map), LLLite weights, SAM 2.1, WD tagger, depth,
DWPose, face detector, SeedVR2, the Wan experts + umT5 + VAE, H3 transformer + turbo LoRA + encoder +
VAEs, and the local LLMs through Ollama's `/api/tags`. Each spec: files with expected location,
which pipelines need it, the `fetch_models.py` entry (if any), and whether the location is an
in-place ComfyUI path.

`GET /models` returns per spec: present/missing per file, size on disk, location kind (`data dir`
or `ComfyUI, temporary`), residency now (GPU / RAM / disk, from `registry.status()`), and the
fetch command when something is missing. `POST /models/{name}/unload` drops the group from VRAM and
RAM (refused while a job runs).

The screen lists the models by pipeline family (image, control, video, upscale, LLM), with a
status dot, sizes, the location badge, "copy fetch command", and "Unload". A pipeline whose model is
missing is disabled in the bar with a link here.

### 3. Tags for every image

After `JobQueue._save` stores an image (or a video's poster), the worker runs the tagger on the GPU
and writes `artifact_tag` rows. The tagger (≈ 0.6 GB fp16) is a small resident beside whichever
model is loaded; it is dropped first when a group needs the VRAM. Measured cost per image goes in
the Outcome; the bar is ≤ 0.3 s.

`tags.backfill` (a job, started from the settings screen once) walks Artifacts with no tag rows,
oldest first, in batches of 32, with progress and cancel. It runs inside the program; the agent
never looks at the images or the resulting tags.

### 4. Search

`GET /artifacts?tags=a,b&exclude=c&min_score=0.35` keeps the paging (`cursor`, `limit`) and adds:
every tag in `tags` present with score ≥ `min_score`, no tag in `exclude`. Tags are matched in their
normalised form (`tags.normalise`). One SQL query with `EXISTS` / `NOT EXISTS` over `artifact_tag`,
indexed on `(tag, artifact_id)`.

Gallery: a search bar above the grid; typing suggests tags from the Gelbooru dictionary (phase 3),
ranked by post count; chips for included and excluded (`-tag`) tags; the drawer lists an image's
tags with scores, each clickable to search.

## Checks

Automated (no GPU):

- `write_env` on a temp `.env` with comments, blank lines and unknown lines: only the named line
  changes; removing a key removes its line; the write is atomic (a crash between temp write and
  replace leaves the old file).
- `PATCH /settings`: unknown name, newline, `=`, relative path → 422; a secret round trip returns
  `{"set": true}` and never the value; `STUDIO_DATA_DIR` → 422.
- `KNOWN` equals the names in `.env.example`.
- With `STUDIO_ENV_FILE` pointing at a temp file, a `PATCH` changes that file and leaves a sentinel
  `<repo>/.env` stand-in (a temp repo root) untouched: same bytes, same mtime.
- `/restart` answers, then the process exits with 75 (a subprocess test).
- Catalogue: synthetic data dir with some files present → presence and the fetch command right;
  in-place paths flagged.
- Search: synthetic tag rows → AND over `tags`, `exclude` removes, `min_score` filters, paging
  stable.
- Tagging in the queue with a fake tagger: rows written after save; a tagger failure does not fail
  the job (logged, the Artifact kept).
- Backfill with a fake tagger: only untagged Artifacts, cancel keeps rows written so far.

Live: start the app with `STUDIO_ENV_FILE` set to a new file in the scratch directory (the real
`.env` is neither read nor written). Set a dummy Civitai token (the agent's own string) in the
settings screen, restart from the screen, see "set" come back; switch compile off and on; open the models screen and unload Anima;
generate two images from agent-written prompts and find one by a tag the prompt contains.

## Exit criteria

- All automated checks green.
- Tagging cost per image recorded.
- The live run done in the Tauri app, including the respawn.

## Risks

| Risk | Signal | Fallback |
| --- | --- | --- |
| Respawn loops when the backend fails at start | Repeated spawns | Respawn only on 75, and at most once per 10 s |
| Tagger VRAM squeezes H3 or Wan | OOM during a video job | Tag on CPU while a video group is loaded; GPU otherwise |
| Search slow over many Artifacts | > 200 ms per page | Index is in place; add a covering index on `(tag, score, artifact_id)` |

## Outcome

Done 2026-09-26. 294 backend tests (19 new in `test_screens.py`), 19 frontend tests, `tsc -b` and
`cargo check` clean.

### What was built, and where it differs from the plan

- `settings.KNOWN` holds every name in `.env.example`, the tool variables included
  (`HTTPS_PROXY`, `GELBOORU_*`), because the check "KNOWN equals `.env.example`" asks for it.
  Secrets: `GEMINI_API_KEY`, `CIVITAI_TOKEN`, `GELBOORU_API_KEY` and `HTTPS_PROXY` (a proxy
  URL can carry a password). There is no per-variable restart flag: every change needs one.
- `settings.check` is the trust boundary. Beyond the plan's list (newline, `=`, quotes, NUL,
  relative or missing paths), a value must read back through python-dotenv exactly as written,
  which also refuses `#` after a space and edge whitespace.
- `GET /settings` rows: `value` is what the next start reads, `running` what the backend uses
  now, `pending` when they differ, `source` environment, file or default. A secret gives only
  `set`. `GEMINI_MODELS` and `LOCAL_MODELS` moved into `settings.py` so the screen offers the
  same lists the requests accept.
- `POST /restart` is refused while a job runs (409). `studio.server` exits with
  `app.state.exit_code`. The shell respawns on 75; only `POST /restart` exits with it, so there
  is no loop to guard against (a 10 s guard refused a quick second restart; review round 2).
  `backend_url` takes `after`, a start generation, so the page reloads onto the new
  backend and never onto the dying one.
- The fetch table (`ENTRIES`, `CODE`) moved from `tools/fetch_models.py` to
  `engine/catalogue.py`, so the screen's command and the tool cannot drift apart. The catalogue
  also lists the Gelbooru dictionary, and the three local LLMs through Ollama's `/api/tags`.
- The tagger is the registry's one small model. It keeps fp32 weights in RAM and runs an fp16
  copy on the GPU beside Anima. It runs on the CPU while Wan or H3 is on the GPU, and leaves
  the GPU first whenever a group is fetched or `offload()` runs.
- `GET /tags/suggest` feeds the search autocomplete (not in the plan's list). The search index
  is `ix_artifact_tag_search (tag, artifact_id)`, created with `IF NOT EXISTS` because
  `create_all` adds no index to a table that already exists.

### Measured

| Item | Value |
| --- | --- |
| Tagging per image, GPU beside Anima, warm | 0.14 s (bar ≤ 0.3 s) |
| Anima unloaded from the models screen | card at 1.7 GB afterwards, tagger still resident |

### Live run

Scratch data dir `artifacts/live10`: every model folder except `loras` is a junction, and
`STUDIO_ENV_FILE` points at `artifacts/live10/studio.env`. The real `.env` was neither read nor
written. Results grid: `artifacts/live10-sheet.png`.

In Chrome (Vite + backend on 8765):

- Settings: typed a dummy Civitai token of my own and saw "Restart to apply" and "set · type to
  replace". Switched compile off, then on. The restart went through `/restart` (exit 75) and a
  relaunch. Afterwards the token read `set: true, pending: false` and compile ran off.
- Generated #1 "1girl, red hair, witch hat, holding broom, night sky, full moon" and #2 "no
  humans, scenery, lighthouse, ocean, sunset, clouds".
- Models: every entry present. Anima and the tagger showed "on GPU"; Unload took Anima to "not
  loaded".
- Search: typing `witch` offered `witch hat` first by post count, and picking it left #1 only.
  `-1girl` left #2 only. Clicking "full moon" in #1's drawer closed the drawer and searched for
  it.
- Backfill: after the scratch tag rows were deleted, "Tag untagged" retagged both images, and
  `lighthouse` found #2.

In the Tauri app (`tauri dev`, driven through the window's accessibility tree):

- Set compile off, then pressed "Restart backend". The old backend exited, the shell started a
  new one on a new port, and the page reloaded onto it: "The backend runs with these settings",
  compile Off, token still set.
- A second restart landed back on Settings, since the view is now kept across the reload.
- Closing the window stopped the backend.

### Open

- A disabled mode for a missing model was not seen live: every model is present on this machine.
  It is covered only by the type check.
- Search speed over a large gallery is not measured; the scratch gallery holds two images.
- `POST /models/{name}/unload` runs on the event loop so no job can start mid-drop. That blocks
  the loop for about a second.
