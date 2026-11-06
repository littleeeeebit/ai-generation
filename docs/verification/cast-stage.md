# Cast stage verification

## Looks calibration checkpoint

The episode-style prerequisite is merged in #70 (`cabb250`). No cast slot or looks field has
been implemented at this checkpoint. The proposed looks tags require the person's judgment
before wiring them into slots; the task's other completion conditions remain pending.

Run `node tools/cast_looks_grid.mjs` from the repository root with the normal scratch backend on
8765 and Vite on 5173. It drives the visible browser's existing image form, fills the prompt,
ratio, seed and CFG end, clicks Generate six times, and reads each completed job and image.
Assertions check the submitted seed, prompt, batch, empty LoRAs and disabled expansion. No paid
provider is called. `node --check tools/cast_looks_grid.mjs` also passes. The initial grid below
was produced by the tool at `67a0125`; the current tool reproduces the revised comparison.

The run on 2026-11-02 used `artifacts/cast-stage/data`, with model directory junctions excluding
LoRAs. That folder is empty. The backend uses `STUDIO_COMPILE=0`; every render is sequential.
Outputs under `artifacts/cast-stage/results/` are intentionally outside Git:

- `looks-grid.png`: two rows by three columns, with all prompt tags and settings written in.
- `looks.html`: the same source grid with embedded original images.
- `looks.json`: exact prompts, seeds, job/artifact IDs, dimensions and timing records.
- `{male,female}-{plain,ordinary,attractive}.png`: the six original app outputs.

All six outputs are 832 × 1248 (2:3, 1 MP), Anima engine 2, 30 steps, CFG 4.5, CFG end 1,
seed 20261102. No LoRA, face detail, reference or expansion is applied.

Shared tags: `solo, adult, portrait, upper body, front view, looking at viewer, standing,
neutral expression, white background, simple background, black hair, short hair, brown eyes,
white shirt`. Male adds `1boy, male focus, mature male`; female adds `1girl, mature female`.

| Proposed level | Additional tags | Male artifact | Female artifact |
| --- | --- | --- | --- |
| plain | `small eyes, thick eyebrows, flat nose, round face` | 2 | 5 |
| ordinary | `average face` | 3 | 6 |
| attractive | `beautiful, detailed eyes, symmetrical face` | 4 | 7 |

Visual inspection: the columns differ, but apparent age and shading also change, especially in
the female row. This does not establish a reliable attractiveness control or the person's
approval. Human confirmation is pending. One preliminary render (artifact 1) used the same
male/plain prompt; the first runner polled for `succeeded` rather than the queue's `done` status.
The runner was corrected and the complete six-image run above then passed its assertions.

The grid establishes only the looks comparison on Anima. It does not establish cast persistence,
candidate editing, MOSS behavior, character creation, or run-to-end acceptance.

## Revised comparison and settled redraw limit

The person requested revised tags and selected a cumulative limit of four appearance redraws
per slot, counted across candidate picks. That limit is a requirement for the implementation;
the revised looks tags still require a separate visual judgment.

The revised tool completed six more renders through the same running scratch app. The outputs
are in `artifacts/cast-stage/results/looks-v2/`, with the same filenames as the first comparison.
The source HTML embeds the six original images and writes the exact prompt tags beside them.

The common prompt is `anime screencap, cel shading, flat color, solo, young adult, age 25,
portrait, upper body, front view, looking at viewer, standing, neutral expression, white
background, simple background, black hair, short hair, brown eyes, white shirt`.
Male adds `1boy, male focus`; female adds `1girl`. The previous mature tags are removed.

| Proposed level | Additional tags | Male artifact | Female artifact |
| --- | --- | --- | --- |
| plain | `small eyes, thick eyebrows` | 8 | 11 |
| ordinary | none | 9 | 12 |
| attractive | `bishounen` (male), `bishoujo` (female) | 10 | 13 |

Every job completed at 832 × 1248, seed 20261102, 1 MP, 30 steps, CFG 4.5, CFG end 1.
The first render took 31.027 s including model loading; the remaining five took 16.415–16.864 s.
Peak allocated VRAM was 6.01–6.05 GiB. A readback assertion over jobs 8–13 verified that every
request field except the prompt was identical, including disabled expansion, empty LoRAs,
no face detail and no reference. Result: `PASS: six completed jobs have identical settings,
with only their prompt tags changed`.

Visual inspection: the style is more consistent, but ordinary and attractive remain nearly
identical, especially for the female pair. This is insufficient to claim three reliable looks
levels. The person has not confirmed this revised tag set. Cast implementation and its
acceptance checks remain pending; no repository gate or final verification has been run.

The person subsequently selected `Remove looks`. No looks field ships. The four-redraw limit
remains in scope, and the production cast implementation follows this decision.

## Implementation and focused checks

The production feature is `comic/cast_stage.py`, the `/comics/{id}/cast` routes and
`comic/CastPanel.tsx`. Slots live in episode stage metadata, with stable UUIDs; no table or
column migration is needed. Existing episodes without that metadata retain their selected
character sheets. Cast metadata writes validate the complete stored shape and use episode
revisions. General episode saves preserve and validate it. Candidates and redraw history are
server-owned; clients cannot attach arbitrary artifacts through a document save.

The cast routes create/update/remove slots, queue each candidate through the existing t2i
pipeline, pick, redraw and bind a created character sheet. The renderer switch and both style
strengths are tested against real request models, with synthetic LoRA files. Both MOSS modes
use `t2i.moss` Base for portraits, without a reference or Anima LoRAs. The joined appearance
groups are capped at the character sheet's 2000-character limit before GPU submission.

Focused commands, from the repository root unless noted:

| Command | Result |
| --- | --- |
| `conda run --no-capture-output -n ai-generation python -m pytest backend/tests/test_comic_cast.py -q` | 11 passed in 16.35 s after the final cleanup pass |
| `conda run --no-capture-output -n ai-generation python -m pytest backend/tests/test_comic.py backend/tests/test_comic_script.py backend/tests/test_comic_runner.py -q` | 113 passed in 585.14 s |
| `node --test src/comic/cast.test.ts src/comic/doc.test.ts` in `frontend/` | 44 passed, 0 failed |
| `node --test tests/cast.test.mjs` in `frontend/` | 4 passed, 0 failed |
| `npm run gen:api` in `frontend/` | regenerated from the final normal backend on 8765 |
| `npm run build` in `frontend/` | passed; existing Vite configuration and large-chunk warnings |
| `npm run lint` in `frontend/` | exit 0; six existing warnings outside changed files |
| `node --check tools/cast_looks_grid.mjs` and `node --check tools/cast_stage_check.mjs` | passed |

The 113-case run exercises the existing no-lead gate, script acceptance and runner behavior.
It is reused after the later cast-only joined-tag bound and frontend lifecycle fixes: those
do not change the existing paths. The cast suite and frontend checks ran again after those
changes. The browser regression cases cover the candidate-count/name-save race, editing a
duplicate name and saving with one click, all four redraws and re-tags, sheet creation and
removal, retirement during an appearance read, completed-redraw recovery under Strict Mode,
and further name typing while a prior save is pending. Generate and Save persist the displayed
metadata before doing dependent work, rather than relying on a successful blur request.

The final cleanup audit retained all current regression cases. No obsolete path, duplicate
test, superseded intermediate test, skip or xfail needed removal. The weak status-only generic
save assertion was folded into an assertion that the saved cast remains identical; temporary
debug output was removed. No repository-wide pytest command or final verification was run.
There is no `verification.toml` or hosted workflow in this checkout; the server owns the
repository gate and final verification.

## Running app evidence

The normal backend and Vite run on 8765 and 5173 with the same absolute scratch data directory
used for calibration. The agent authored every prompt and generated every inspected image.
The scratch LoRA directory remains empty. No user gallery, LoRA metadata or secrets were read.

`node tools/cast_stage_check.mjs` created episode `b0d2624a-bee7-4f3e-b007-ddabc7d70958` through
the visible browser, entered one male and one female slot, set names, and selected the episode
style `watercolor, soft pastel colors`. It requested two candidates for the male slot and one
for the female slot, clicked Generate, waited for the real queue and selected each first image.
It changed the male outfit group to `red jacket, white shirt`, clicked the same-seed redraw,
waited for re-tagging, and saved both slots through `POST /characters` and cast binding.

An earlier rehearsal stopped at an incorrect exact-name selector when reopening the episode
(the existing list button also names the date). That selector was corrected. After the final
metadata-buffer repair and cleanup audit, the complete command above ran again on a new episode,
including fresh GPU candidates, redraw, re-tag, sheet creation, reload, measurements and run start.
The earlier rehearsal is retained under `artifacts/cast-stage/results/live-before-final/`.

The final run through the browser:

1. Reopened both saved slots from the episode list. Their selected candidates, groups, redraw
   count and sheet IDs persisted; sheets 5 and 6 use the chosen pictures as reference 1.
2. Measured the editor at 1440 px and 400 px. Document widths equal viewport widths. Cast
   widths are 768 px and 353 px, with matching scroll widths; cards have 12 px padding.
   Inputs use 14 px text and 20 px line height. The narrow name field is at least 162 px wide,
   and its full value is available as a title. Muted labels against cards measure 6.94:1.
3. Entered the English agent-authored café situation, selected the local script provider,
   and clicked Run to end. The request carried both saved sheet IDs in slot order and the
   server returned `running`; no NO_LEAD stop occurred.
4. Clicked Cancel at local beats work, before any hosted layout call. The final status is
   `cancelled`, with no attention errors and later stages still pending. No paid call was made.

Final command output: `PASS: b0d2624a-bee7-4f3e-b007-ddabc7d70958; two persisted slots, three
candidates, one same-seed redraw and re-tag, two sheets, local run started then cancelled`.
No browser page errors occurred. The acceptance asks that the run starts; this is not a claim
that this scratch episode completed its script, pages or exports.

The original male portrait is artifact 22, the adjusted portrait 24, both seed 1258995434.
Artifacts 23 and 25 are the other two candidates. The cold render took 37.243 s; the remaining
three took 13.611–14.077 s, with a 6.07 GiB peak allocated VRAM. Visual inspection of the labelled contact sheet confirms that
the black jacket became red and the watercolor style remains; the face and eye interpretation
can still vary under a tag redraw. The final tagger output, not the requested tags alone,
is what the sheet stores.

Artifacts remain outside Git under `artifacts/cast-stage/results/live/`: `report.json`,
`before.png`, `after.png`, `width-1440.png`, `width-400.png` and `adjustment-grid.png`.
The contact sheet was produced with `conda run --no-capture-output -n ai-generation python
tools/contact_sheet.py '22,24' --out artifacts/cast-stage/results/live/adjustment-grid.png`.
Real GPU evidence is Anima; MOSS request construction and reference binding are covered by
the synthetic backend cases. The check's backend and Vite listeners are stopped by verified
process IDs after evidence capture. Repository-wide verification remains pending with the server.

## Review round 1 repairs

F1. Sheet creation and slot binding now commit in one database transaction through
`POST /characters` with a `cast_slot` origin. A retry for an already saved slot returns the
existing sheet without another insert or revision change. A conflicting episode revision,
duplicate name or failed write cannot leave a new unbound sheet. The editor drops late UI
results after navigation, while the server owns completion of the durable operation.
The separate binding route and session-storage recovery path were removed.

The caller audit found one cast save flow with these two dependent writes. The ordinary
Characters editor also creates sheets, but does not bind them to episodes and keeps its
existing behavior. The cast helper, API, browser fixture, generated API types and original
live-check script now use the single-request operation.

F2. The shared active-work check reads each job's current state rather than the slot's last
saved status. Deletion uses that check without changing the episode revision. Three other
call sites use the same check: candidate generation, candidate picking and sheet saving;
the generation call also serves redraws. The two cancellation loops still use the recorded
job IDs to cancel removed slots; they do not block deletion or save completion.

The new regressions were run before the fixes. The sheet-creation API test failed, the
navigation browser test reopened an unfinished slot, and 16 terminal/missing-job deletion
cases returned 409. Eight cases with genuinely queued/running jobs already passed.
An initial reconcile-before-delete approach was discarded after the existing removal test
showed that a refused deletion changed the revision. The final read-only check preserves it.

The focused backend check covers atomic save and retry, revision and write-failure rollback,
duplicate-name correction, and a 24-case property table: candidate/redraw, stored queued/running,
and current queued/running/done/failed/cancelled/missing job. Only currently active work blocks
deletion, and refusal leaves the stored episode unchanged.

The test cleanup audit covers `backend/tests/test_comic_cast.py`, `test_characters.py`,
the deletion cases in `test_comic.py`, `frontend/src/comic/cast.test.ts`,
`frontend/tests/cast.test.mjs` and `comics.test.mjs`. The old separate-binding assertion was
replaced with atomic creation checks for mismatched name, tags and reference. The duplicate
ordinary character-name assertion was removed from the slot-order test; the stronger cast
duplicate-name recovery case and ordinary character API tests retain that coverage. No
obsolete skip or xfail remains in these tests.

`node tools/cast_repair_check.mjs` used the real scratch backend on 8765 and Vite on 5173.
It reused this session's generated portrait and seeded only new agent-owned repair episodes;
there were no new GPU renders or provider calls. It held a real save response after the
server committed, clicked back to the list, released the response, reopened the episode and
saw sheet 8 bound to its slot. It then seeded another episode with a stored running candidate
whose actual job was done, clicked Delete in the list and confirmed it. Deletion returned
204 and the card disappeared, with zero episode-open requests before deletion. Both screenshots
were inspected; no browser page errors occurred.

The save episode is `da3f3eeb-2ccc-4d7b-8de7-5336c6c45842`; the deleted fixture was
`dc7776f6-d68d-4f82-9763-feb9ab1ca1a7`. The report and screenshots are under
`artifacts/cast-stage/results/review-1/`, outside Git. Earlier attempts stopped at a browser
locator ambiguity and a Windows conda restriction on multiline command arguments. The check
now scopes the Back button to the editor and writes its synthetic fixture helper to a scratch
file before running it in the conda environment.

Frontend checks after the cleanup: two cast helper cases and six browser cases passed.
`npm run gen:api`, `npm run build` and `npm run lint` passed; lint reported the same six
unrelated warnings in existing components. No repository-wide gate or final verification
was repeated during the repair; those remain server-owned.

The combined backend command was `conda run --no-capture-output -n ai-generation python -m pytest
backend/tests/test_comic_cast.py backend/tests/test_characters.py backend/tests/test_comic.py
-k 'test_comic_cast or test_characters or delete' -q --tb=short`: 66 passed, 40 deselected
in 84.82 seconds. Frontend commands were `node --test src/comic/cast.test.ts` (2 passed)
and `node --test tests/cast.test.mjs tests/comics.test.mjs` (6 passed).

A final edge-case audit added `test_sheet_save_waits_for_completed_redraw_adoption_and_retagging`.
It first failed because a finished job with a still-pending redraw record allowed saving the
previous picture. Saving now also requires redraw results to be adopted and re-tagged; current
job state alone is sufficient only for deciding whether GPU work is active. The regression
checks refusal before adoption, refusal before re-tagging, and successful saving of the new
picture afterward. This protects the same final-picture rule while the shared work check
uses live job state. The subsequent focused run and scratch browser check cover this final code.
`conda run --no-capture-output -n ai-generation python -m pytest backend/tests/test_comic_cast.py
-q --tb=short` passed all 40 cases in 40.34 seconds. The scratch browser check passed again
after that final guard, with the IDs recorded above. One attempted focused rerun never reached
pytest because simultaneous conda activation collided on a temporary file; launching it after
backend activation completed resolved that transport failure.

## Per-gender baseline prompt

Each episode holds `male_baseline` and `female_baseline` in `EpisodeSettings` (at most 500
characters each). Both default to `models.REFERENCE`, `solo, full body, standing, looking at
viewer, white background, simple background`, the constant the cast stage used before. Like the
style fields they are kept in the episode's stage metadata, and only when they differ from that
default, so an episode saved before this change and the older reader both load unchanged.
`cast_stage.image_request` joins style tags, the gender tag, that gender's baseline, then the
appearance tags. Only candidates and same-seed redraws read it; panel renders, face correction
and the hybrid page path do not. The negative prompt remains the model default.

The cast header shows 남 기본 프롬프트 and 여 기본 프롬프트 under the count row. They edit
the episode draft and are saved by the same pre-generation save as the style tags; both are
disabled while the beats are accepted or a run is active. A save conflict names either field.

Focused checks:

| Command | Result |
| --- | --- |
| `conda run --no-capture-output -n ai-generation python -m pytest backend/tests/test_comic_cast.py -q` | 43 passed in 73.58 s |
| `conda run --no-capture-output -n ai-generation python -m pytest backend/tests/test_comic.py -q -k line_limits` | 1 passed (complete settings shape with both defaults) |
| `conda run --no-capture-output -n ai-generation python -m pytest backend/tests/test_comic_style.py backend/tests/test_comic_export.py backend/tests/test_comic_rollback.py -q` | style 16 passed with the settings-shape run; export and rollback 30 passed in 340.09 s |
| `node --test src/comic/doc.test.ts src/comic/cast.test.ts` in `frontend/` | 45 passed, 0 failed |
| `node --test tests/cast.test.mjs` in `frontend/` | 5 passed, 0 failed |
| `npm run gen:api`, `npm run build`, `npm run lint` in `frontend/` | regenerated from the scratch backend; build passed; lint exit 0 with six existing warnings outside changed files |

`test_each_genders_baseline_reaches_its_candidates_and_redraws_and_old_episodes_default` checks
that a fresh episode stores nothing and reads both defaults, that 501 characters are refused,
and that the male baseline `faceless male, solo, full body, standing, white background` begins
the male candidate's and same-seed redraw's submitted prompts after `1boy, male focus`, while
the female slot's prompt carries the default instead.

Running app: `node tools/cast_baseline_check.mjs` with the normal backend on 8765
(`STUDIO_COMPILE=0`, scratch data `artifacts/cast-baseline-prompt/data`, model junctions, the
CharRef file hard-linked into its otherwise empty LoRA folder) and Vite on 5173. The visible
Chromium window is maximized with no emulated viewport (1920 px on this screen). It creates an
episode, sets one male slot, types the male baseline, presses 후보 뽑기, then picks the
candidate, edits the hair tags and presses 같은 시드로 다시 그리기. For both finished images it
compares the stored job prompt with the 프롬프트 row of the gallery drawer's request list. Result
for episode `1219be99-683d-4772-b6a4-b790ee5375a3`: `PASS: candidate and same-seed redraw prompts
carry the edited male baseline, shown in the drawer`, no page errors. The header inputs measure
768 × 32 px at 14 px text. The drawer shows the request under its settings list; its 만든 재료
section lists parent images only, and a text-to-image candidate has none.
`cast-baseline-prompt/header.png`, `candidate-drawer.png`, `redraw-drawer.png` and
`report.json` in this folder are that run's outputs. The baseline changes the prompt; whether
`faceless male` changes the picture is the model's response, and both portraits still drew a face.
