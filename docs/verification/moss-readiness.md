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

The acceptance ran `node tools/moss_readiness_check.mjs moss` and
`node tools/moss_readiness_check.mjs moss_page` with the corresponding scratch backend on
8765 and Vite on 5173. The tool drove visible Chromium, stored reports under
`artifacts/moss-readiness/results/{moss,moss_page}/`, and called no paid script/layout
provider. The manual scene/layout fixture and all generated outputs stay outside Git.

The tool was removed on 2026-11-06. It picked a renderer in the episode settings, a switch
that #72 retired with the MOSS-only renderers. It also navigated the 세부 설정 fold, which the
two-tier settings column replaced. Its recorded results stand as evidence for that time; it
cannot be rerun against the current editor.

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
bytes. The person then explicitly required the agent to verify readiness refresh and
required sheet saves instead of handing that check to them. The revised acceptance is
an agent-operated check of an agent-created episode in the real normal desktop/backend,
with the same privacy exclusions and all other completion conditions preserved.
No private gallery, episode, logs, secrets or user LoRA metadata were inspected.
Scratch success alone did not complete the task.

The native accessibility helper's pipe was unavailable after its documented retry/reset.
The normal app was relaunched with its WebView's local CDP debugging connection; its
successful backend is on port 49123, instance `b751d87f-2de9-477e-9618-b7d653529ff8`, with the
same resolved model directory and verified CharRef. This is the real Tauri window and
normal backend, not a separate browser over a scratch installation.

`frontend/tests/normal-moss.html` mounts the production episode editor for only the new
agent-owned UUID. Global private catalogues are disabled in that verification view;
its fetch guard permits that episode, its generated jobs/artifacts, new sheet creation
and nonsecret readiness/configuration only. It returns no fake successful response.
`tools/normal_moss_check.mjs` operates the native WebView through CDP and asserts the
Tauri runtime, backend instance and model destination before operating the editor.

The first cold normal-app candidate stalled before model loading. A code-stack-only
attachment (without locals) located the worker in SciPy's OpenBLAS DLL initialization.
An isolated windowless subprocess reproduced the hang with the desktop's active stdin
reader; the same import without that reader, or with SciPy initialized before it, finished.
The server now initializes `scipy.linalg` before starting its Windows lifetime-pipe
reader. It retains EOF shutdown and changes no sampling/model code. The interrupted
agent-owned job 35 was recovered as failed on restart; no user work was inspected.

`conda run --no-capture-output -n ai-generation python -m pytest backend/tests/test_server_stdin.py -q`
passed: **1 passed in 23.01 s** after the final test cleanup. The test starts an actual
windowless subprocess, imports MOSS on a worker while the lifetime reader is active, then
closes stdin and verifies shutdown. Its non-Windows skip remains valid because the
reproduced DLL/pipe interaction is Windows-specific.

The normal desktop check then passed through actual editor clicks. It created one male
and one female slot in episode `630beb35-eaee-4605-88e4-4d3e914fb114`, named explicitly as
agent verification. It rechecked the real destination, generated a MOSS candidate in
each renderer mode, selected each candidate and clicked Save sheet. After saving the
first, only the second slot remained blocked; after the second, no slot blocker or
missing-lead blocker remained. Reopening the editor retained both sheet bindings and
references, and preflight returned an empty blocking list. No paid provider was invoked.

Jobs 36 and 37 took 140.09 and 92.355 seconds, with 6.00 and 6.01 GiB peak allocated VRAM.
The two agent-generated 832 × 1248 portraits were inspected: a silver-haired man in a
white shirt and a brown-haired woman with purple eyes in a dark hoodie, both on white.
The new sheets are 1 and 2, referencing only those generated artifacts 34 and 35.
`normal-desktop-report.json` records no page errors and no blocked/out-of-scope requests;
its final result is `PASS: normal native app readiness refresh and two durable sheet saves verified by agent`.
The screenshot, portraits, request receipt and diagnostic fixtures remain outside Git
under `artifacts/moss-readiness/results/`. The normal store retains the clearly named
agent episode/sheets and the verified CharRef installation; existing user records were
not removed or migrated.

After the check, the session's desktop process 67832, backend 76916 and Vite 73996 were
stopped after command-line verification. No listener remains on 5173, 8765, 49123 or
the temporary WebView debugging port 9222. Normal `main.tsx` is unchanged; the debug
argument applied only to this session's desktop process.

The final cleanup audit also retained `test_server_stdin.py` and the assert-based
normal-app browser check: they cover the reproduced desktop cold-start regression and
the required real normal-backend persistence flow, respectively. No test was removed.
`npm run lint` passed again with the same six existing warnings, and
`node --check tools/normal_moss_check.mjs` passed. The earlier build evidence applies
to the unchanged production frontend; the verification view ran successfully in Vite.
