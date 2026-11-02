# MOSS comic dependency recovery

Both comic renderers use the same required model list, `catalogue.COMIC_MOSS`: MOSS Base,
encoder, VAE, configs and CharRef. The comic dependency report, cast generation and redraw,
run preflight and resume, and both rendering request models use that definition. Request
validation runs before queue insertion and again at execution. Standalone reference-free
`t2i.moss` keeps its existing contract; Anima retains its existing checks.

`GET /comic-dependencies` reports a backend instance UUID, the resolved model directory,
each dependency's destination and readiness, and installation progress. It reads no episode,
gallery, secrets or user LoRA metadata. CharRef is checked against the catalogue's SHA256;
the other required files must exist and be nonempty in this backend's model directory.

`POST /comic-dependencies/charref/install` accepts only the current instance UUID. Extra
fields are refused: there is no URL, destination or command argument. Installation uses
the pinned catalogue entry and Hugging Face's resumable download facility, staging under
`models/.downloads/moss-charref`. Only a verified file replaces the final CharRef file.
Valid existing files are retained. Repeated requests share the backend's active task;
failure allows an explicit retry. Selecting a renderer does not start a download.

The editor places recovery above the cast. Both renderers remain selectable. Missing or
unknown readiness disables new candidate work, redraws, render resumption and Run to end,
while existing candidates, sheet saving and document editing remain available. Unsaved
cast blockers name each slot and distinguish selection from saving. Sheet binding remains
the existing atomic character/episode write.

Requests capture the episode and API client. A newer request retires older responses,
and a changed client or backend URL prevents adoption. The installation request also names
the backend instance. Failed readiness or preflight refreshes fail closed. A successful
installation or manual recheck refreshes preflight without an episode edit and invalidates
the existing models query.

## Isolated browser acceptance

Run `node tools/moss_readiness_check.mjs moss` and
`node tools/moss_readiness_check.mjs moss_page` with the corresponding scratch backend on
8765 and Vite on 5173. The tool drives visible Chromium, stores reports under
`artifacts/moss-readiness/results/{moss,moss_page}/`, and calls no paid script/layout
provider. The manual scene/layout fixture and all generated outputs stay outside Git.

The first backend uses `artifacts/moss-readiness/data`; the second uses `data-page`.
Only model directories are joined to the repository's models, excluding LoRAs. Each
scratch LoRA directory starts empty, so a CharRef installed in the other directory does
not satisfy readiness. Both backend UUIDs and resolved destinations are recorded in the
reports. These isolated stores contain only agent-authored material.

Each flow creates one female slot and one candidate, selects and saves it, reloads the
episode, renders one manual silent establishing panel, accepts it and exports PNG, PDF
and CBZ through the app. This establishes recovery, persistence and actual MOSS GPU
execution. It does not claim a multi-page story run, paid-provider acceptance, lettering
quality or a new identity/quality calibration.

Installation failure is induced with an agent-owned file at the scratch `.downloads`
directory, then retried after that fixture is removed. After a real portrait finishes,
its scratch CharRef is moved into the results directory to simulate external removal.
Recheck blocks generation, a direct generate request returns 422 with no new queued job,
and the existing candidate can still be selected and saved. Preflight clears the saved
slot's blocker while retaining the missing dependency. Reinstallation retains the sheet.

The MOSS flow passed. Its panel job took 143.31 seconds and reported 6.22 GiB peak
allocated VRAM. The portrait and panel were inspected: blonde braid, brown eyes and red
hoodie persist, and the panel shows the key and park. The 1702 × 2400 exported PNG was
inspected. The PDF contains one page with the expected aspect and one embedded page image,
which was extracted and inspected. The CBZ's `0001.png` exactly matches the exported PNG
and includes `ComicInfo.xml`. PDF page rendering through Poppler was unavailable; the
embedded page image and PDF page geometry were checked instead.

The page-mode flow also passed. Its successful page job took 165.365 seconds, 45 sampling
steps, and reported 6.41 GiB peak allocated VRAM. Both jobs' stored requests were checked
in their agent-owned scratch stores: MOSS Base with the saved slot's artifact 1 as the
reference. The silver hair, purple eyes and hoodie remain visible in the page result;
it adds unrequested letter-like marks and does not clearly show the key. This task does
not change that existing model-quality behavior. The exported page and embedded PDF
image were inspected; PDF geometry and PNG/CBZ equality passed for this mode too.

The first page render
finished MOSS sampling but failed at optional SeedVR2: the scratch model junction exposed
weights while its scratch `vendor/seedvr2` was absent. The normal repository vendor code
exists. The scratch upscale junction was replaced with an empty scratch directory to
exercise the already documented resize fallback; no production or user model was removed.
The next attempt rerenders with real MOSS. SeedVR2 execution is outside this acceptance.

Earlier tool iterations needed a development reload and corrected panel-selection steps.
They are recorded as interrupted attempts in the report; `--resume` reuses only already
completed agent work. No fake rendering response is used for live acceptance.

At 1440 and 400 px, the recovery panel measured 768 and 353 px wide, with document widths
equal to the viewport and no horizontal overflow. It uses the existing neutral palette,
12 px padding, 8 px gaps and 14/20 px body type. No new palette was introduced.

The pre-run budget was one serialized portrait and one comic render per backend,
148,697,656 bytes per CharRef install, existing 1 MP portrait/panel and 1.4 MP page
settings, on a 10 GiB RTX 3080. The card used 1440 MiB before work and the data disk had
about 137 GiB free. No other model download or GPU workload was started.

## Focused checks and cleanup

The new dependency suite covers both modes, wrong-directory and partial files, failed
and invalid completed downloads, progress without a terminal, retries, duplicate clicks,
instance/argument validation, both direct rendering APIs, saved and unsaved slots, and
reference-free MOSS. Existing cast, MOSS, Anima, style and runner checks are retained.

The test cleanup audit kept all behavior/regression tests. Redundant CharRef setup in
the MOSS fixtures and two runner cases was folded into `comic_moss_models`; there were
no obsolete tests, duplicate assertions to delete, or expired skips/xfails.

Commands run from the repository root in the existing conda environment, unless noted:

| Command | Result |
| --- | --- |
| `conda run --no-capture-output -n ai-generation python -m pytest backend/tests/test_comic_dependencies.py backend/tests/test_comic_cast.py backend/tests/test_comic_moss.py backend/tests/test_comic_moss_page.py backend/tests/test_screens.py backend/tests/test_fetch_models.py backend/tests/test_moss.py -q` | 108 passed in 160.82 s |
| `conda run --no-capture-output -n ai-generation python -m pytest backend/tests/test_comic_dependencies.py backend/tests/test_comic_cast.py backend/tests/test_comic_moss.py backend/tests/test_comic_moss_page.py -q` | 64 passed in 142.92 s after adding the final stored-renderer direct-API guard |
| `conda run --no-capture-output -n ai-generation python -m pytest backend/tests/test_comic_runner.py -q` | 28 passed in 643.27 s, before removing redundant test setup |
| `conda run --no-capture-output -n ai-generation python -m pytest backend/tests/test_comic_moss.py backend/tests/test_comic_moss_page.py backend/tests/test_comic_runner.py::test_a_moss_run_renders_every_panel_on_moss_and_reports_the_anima_only_steps_skipped backend/tests/test_comic_runner.py::test_a_moss_page_run_draws_each_page_at_once_and_runs_to_every_export -q` | 14 passed in 78.31 s after cleanup |
| `conda run --no-capture-output -n ai-generation python -m pytest backend/tests/test_comic_runner.py::test_resume_refuses_removed_moss_dependencies_without_advancing_the_run -q` | 2 passed in 3.19 s after adding both resume regressions |
| `conda run --no-capture-output -n ai-generation python -m pytest backend/tests/test_comic_dependencies.py backend/tests/test_comic_style.py backend/tests/test_moss_charref.py -q` | 36 passed in 78.50 s; later progress regression included in the 108-case run |
| `npm run gen:api` in `frontend/` | Regenerated committed API schema against scratch backend 8765 |
| `npm run build` and `npm run lint` in `frontend/` | Passed; existing Vite warnings and six existing lint warnings outside changed files |
| `node --test tests/dependencies.test.mjs tests/cast.test.mjs` in `frontend/` | 10 passed, 0 failed |
| `node --test src/comic/cast.test.ts src/comic/doc.test.ts` in `frontend/` | 44 passed, 0 failed |
| `node --check tools/moss_readiness_check.mjs` and `git diff --check` | Passed |

No `verification.toml` or `verification.json` exists in this checkout. The repository-wide
gate and final verification remain server-owned and have not been run by this session.

## Normal app checkpoint

At session start no normal app backend was running. The desktop app was then started
with current code through `npm run tauri -- dev --no-watch --config C:/Users/dasdk/PycharmProjects/ai-generation/artifacts/moss-readiness/results/normal-dev.json`
in `frontend/`; the local config only reuses the already running Vite server. The backend
process is the existing `ai-generation` environment's Python. Its nonsecret dependency
endpoint on port 20854 reports instance `29008ec7-26be-4c99-892c-fb6ae697f86f` and resolves
the model directory to `C:\Users\dasdk\PycharmProjects\ai-generation\models`. Only
CharRef was missing, at `models/loras/moss_image_charref_v2.safetensors`.

Installation was requested through that backend's constrained CharRef API, with its
instance UUID. It completed with `ready: true`, status `ready`, and 148,697,656 verified
bytes. The person's normal-app readiness refresh and required sheet-save confirmation
remain pending. No private gallery, episode, logs, secrets or user LoRA metadata were
inspected. Both scratch backends have been stopped; the normal desktop app and Vite remain
available for the person. Scratch success alone does not complete the task.
