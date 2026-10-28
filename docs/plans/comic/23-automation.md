# Phase 23 — Run to end, recovery and episode acceptance

Goal: complete an episode from situation to all selected exports with Run to end, while preserving review mode, selective reruns and recoverable progress.

Prerequisite: [Phase 22](22-exports.md). The [overview](0-overview.md) defines shared persistence, privacy and verification contracts.

## Decisions this phase rests on

Review gates after script/layout/render/bubbles; three script sub-gates; Run to end skips gates; all selected comic capabilities remain available; motion comic excluded.

## Verified facts (2026-09-27)

- The existing [queue](../../../backend/studio/jobs/queue.py) has one GPU worker and inline recipe steps; prior phases establish durable stage results and explicit dependencies.
- External provider availability, Mica adoption, anime pose recall and total episode duration are empirical. This final phase uses their recorded implementation reports rather than claiming them from model cards.

## Scope

In: Episode stage runner, preflight estimate, gate policy, retries/recovery/cancel, partial reruns, final acceptance and documentation of measured limits.

Out: New generic workflow engine, background schedules, cloud publication, motion, automatic resolution of creative review or user blind judgments.

## Repository changes

```text
backend/studio/comic/runner.py       finite stage sequence and resume
backend/studio/comic/service.py      transaction/checkpoint integration
backend/studio/recipes/comic.py      shared stage operations
backend/studio/api/comic.py          run-to-end and run status
frontend/src/comic/RunPanel.tsx      preflight, progress, gates and resume
frontend/src/Comics.tsx              complete episode workflow
backend/tests/test_comic_runner.py  end-to-end fake jobs
DESIGN.md                           final comic interaction notes
```

Paths below existing directories are additions unless described as changes. Reuse the preceding phase’s modules rather than introducing parallel services.

## Work items

### 1. Use a finite explicit sequence

Run beats → pages → panels → layout → render → colour → unify → optional upscale → bubble placement → optional balloon art → lettering → selected exports. Delegate to the same stage operations used by manual buttons; do not submit nested queue jobs from within the worker and wait on itself. Persist a checkpoint between stages/panels. Run to end advances successful review states automatically; normal mode pauses at all three script gates, layout, render and bubbles. Post work has visible progress and remains independently rerunnable.

### 2. Preflight before expensive work

Validate episode inputs, limits, selected provider access, required model manifests, Mica adoption/runtime status, scorer availability for N>1, font assets and export disk space. Show known page/panel/candidate counts, defaults (2 candidates, unify on, upscale off), estimated render/detail/post time range and unresolved manual flags. Before script exists, estimate from requested pages and a stated panel-count range, then update after panels. Never run a known-not-fit configuration. Do not read secrets into a report or silently switch providers.

### 3. Make resume and cancellation predictable

A run stores requested target stage, gate mode, starting revision, immutable stage hashes and child job IDs. On restart reconcile completed steps, mark in-flight uncertain calls interrupted, and let Resume submit only missing or stale work. Bound schema repair to the existing one retry and transient provider retries to two attempts; GPU failures stop with the concrete failed panel, no automatic repeated OOM. Cancel propagates to the active job and leaves completed artifacts attached. Edited input invalidates downstream work; continuing from an old run must recompute its target hash first.

### 4. Handle attention without hiding failures

Missing models, invalid scripts, collisions and text overflow stop at a repairable stage. Unknown offscreen speakers can retain a tail-less bubble with a nonblocking flag. A panel staged against its scene or unverified (phase 19.5) is a nonblocking notice listed in the review summary; Run to end never mirrors, re-renders or keeps it on its own. Generated-balloon failure may take its documented vector fallback. An unqualified pose extractor uses assisted/no-match behaviour; it does not pretend to be automatic. Run to end cannot perform the user’s Mica blind judgment; it uses the currently adopted provider or explicitly selected Jev/manual path. Provide stage-level Retry, Resume, Reopen review and Reset-to-previous-output actions.

### 5. Complete acceptance with bounded real work

Use a 4-page agent-authored episode with 2 panels/page and default two candidates, including two leads, an extra, two scenes, a valid continuation, matched pose, Korean emotions, SFX, borderless and bleed. Finish the default colour run and all exports through the UI. Use a smaller 1-page mono case to verify colour removal. Exercise optional generated balloons and upscale on one panel each. Validate 16-page schema/export/navigation with synthetic images rather than an unnecessary full 16-page GPU run. Record real time, peak resources, skips/failures and remaining user review dependencies.

## Request, response and stored shapes

```text
POST /comics/{id}/run-to-end
 {expected_revision,request_id,mode:"review"|"to_end",
  target:"export",formats:["png","layered","pdf","cbz"]}
→ {run_id,status,current_stage,estimate}
POST /comics/{id}/runs/{run_id}/resume {expected_revision}
POST /comics/{id}/runs/{run_id}/cancel
Run {id,mode,target,formats,stage_runs:[],status,attention:[],estimate,actual_metrics}
```

Keep one active orchestration run per episode; duplicate request UUIDs return the original run. Manual edits remain permitted with normal invalidation/conflict handling.

## Checks

### Automated

Drive fake transports/pipelines through the whole finite sequence, checking review pauses versus to_end, default options, disabled optional stages, NONE fallback, score skip, mono skip, stale edits, restart, cancellation and one-step failure/resume. Assert no duplicated GPU work for current hashes and no deadlock from nested queue submissions. Test 1/4/16-page exports with synthetic assets.

### Live in the app

Use the scratch app and agent-authored data under the overview’s verification contract. Click New → situation/cast/locations → Run in review mode; inspect and edit every gate. Complete the 4-page case, then use Run to end on the bounded second case and observe automatic advancement. Cancel after a saved panel, restart the scratch backend and Resume, verifying completed candidates are reused. Edit a final line and re-export with zero GPU jobs. Download/reopen outputs and compare page order, fonts and selected art.

## Exit criteria

Implementing phases 1–23 yields the complete selected comic workflow, manually or automatically, with durable edits, all output formats and measured resource limits. Document genuine outstanding external checks without labelling them passed; only aesthetic criteria remain in the intentionally deferred 13.1 follow-up.

## Risks

The final default path combines many expensive steps; estimate from measured per-stage timings rather than the old one-hour claim. The runner must reuse tested stages to avoid a second implementation. Runtime/provider/user-review blockers must remain explicit and must not be disguised as successful automation.

## Outcome (2026-10-28)

Implemented in `backend/studio/comic/runner.py`, with routes and models in `api/comic.py`, the runner's lifespan in `api/app.py`, `export.begin` in `export.py` and `registry.has`. In the editor it is `RunPanel.tsx`, a third episode view beside Pages and Script.

- Finite sequence (work item 1): `STAGES` is beats → pages → panels → layout → render → colour → unify → upscale → bubbles → balloon_art → lettering → export.
  - Every stage starts through the same service call its button makes (`start_script`, `start_layout`, `start_render`, `start_colour`, `start_unify`, `start_upscale`, `start_bubbles`, `start_balloon_art`) and the same export path (`export.begin`), so it is checked, planned and recorded exactly as a manual run.
  - The runner is an asyncio task on the event loop, not a queue job. Each stage job is submitted as a top-level job, the runner polls its row, then reconciles the episode. Nothing waits inside the GPU worker for the worker, so no nested submission can deadlock.
  - Each pass asks what is left (`script_todo`, `layout_todo`, `render_todo` and the stage views), never what a job did. Current outputs are skipped, a resume submits only missing or stale work, and an edit made meanwhile is picked up on the next pass.
  - Checkpoints: the run record lives in the episode's stage state (`orchestrations`, `orchestration`). It is written with `store.update` after every stage and every job, and recording never moves the revision a client edits against.
- Gates: `review` pauses at beats, page split, panels, layouts, renders and balloons. Continue accepts what is in review there as it stands, edited or not. `to_end` accepts each successful review state itself. Neither makes a creative choice the stages do not already make.
  - A layout comes from the adopted provider or the one named in the request. Mica is not adopted, so runs use Jev and the preflight says so.
  - A page with nothing to ask (one panel, or NONE) takes the layout generated from its intent, with a notice.
- Preflight (work item 2): `POST /comics/{id}/run-to-end/preflight` changes nothing.
  - It blocks on: no situation to run from, or one outside the beats input's limits; `GEMINI_API_KEY` unset when the script stages ask Gemini; a layout provider (adopted or named) that cannot answer, such as Jev without its key or Mica not ready; Anima not converted; a stage pipeline the server does not run (script, layout, render, face detail, colour, unify, bubbles, balloon art); the scorer missing for more than one candidate; SeedVR2 weights missing while upscaling is on; a missing font asset or font manifest; and export disk space below twice the estimate.
  - It shows page, panel, candidate and to-render counts, the defaults (2 candidates, detail, scene colours and unify on, upscale off), colour mode, script provider and an estimate range by stage, plus every notice.
  - Before the panel script a page counts as 3–6 panels. The estimate uses measured priors until the episode has its own timings.
  - It reports a key's absence by name and never its value. It never falls back to another provider.
- API: `POST /comics/{id}/run-to-end`, `/runs/{run_id}/resume` and `/runs/{run_id}/cancel` take and return the plan's shapes.
  - Additions: `input`, the beats form's situation, cast and locations, so New → situation → Run is one action; and `layout_provider`, to name Jev or manual explicitly.
  - Two more routes: `/runs/{run_id}/stages/{stage}/reopen` and `/reset`.
  - One run per episode is active (running or paused); another start gives 409. A repeated `request_id` returns its run.
- Recovery (work item 3):
  - Startup marks a run cut off by a restart `interrupted`; `service.recover` reconciles its child runs.
  - Resume recomputes from the document, so stale work is redone and current work is not.
  - Retries: the runner retries nothing itself. A refused script answer keeps the script module's one schema repair, and a transient provider error gets the Gemini and Jev clients' own two retries (`max_retries=2`).
  - A failed render stops the run at its panel ("Page 2, panel 1: …"); only an explicit Retry or Resume renders it again.
  - Cancel sets the queue's cancel flag on the job the run waits on. Finished stages, candidates and exports stay attached.
- Attention (work item 4): failures stop at the stage that repairs them, with the page or panel named.
  - Notices that do not stop a run are listed under "To look at": a tail-less balloon, a detection that may have missed someone, staging checks, a pose with no library match, and a generated balloon drawn as vector.
  - Each stage row has Retry (stopped, cancelled or interrupted), Reopen review (gates), Reset to previous (script versions, the frames this run's layouts replaced, each panel's previous render) and ↗ to the view where the stage is edited.

### Decisions made while implementing

- The runner is an event-loop task submitting top-level jobs, not a step inline in the GPU worker. Inline steps would have had to call the stage services from inside the worker, a second implementation of their checks and records. Submitting from the loop reuses them and still cannot deadlock.
- `service.py`, `recipes/comic.py` and `Comics.tsx` needed no change. The service operations were already the shared stage operations, and the episode workflow lives in `EpisodeEditor.tsx`.
- A layout picked by hand at the layout gate stays manual. Continue applies Jev's frames only to pages with no layout yet. It accepts a page already on Jev's layout with its frames as edited, and leaves a page on another layout alone. Found in the live check: before this, Continue overwrote a hand pick.
- An accepted layout whose question went stale through a text edit, with the panel count unchanged, is kept rather than asked again. A line edit must not cost a layout call.
- Reset after Reopen restores the earliest frames the run replaced, not the frames of the reopen.
- The Run view keys its preflight on the episode revision, formats and situation. Found in the live check: it had posted a preflight on every 1.5 s poll of a running run.
- An upscale stage with nothing to do says why ("1 panel already as sharp as drawn"), and the balloon-art estimate counts only art still to draw. Both found in the live check.

### Live check in the app

- Setup:
  - backend on 8765 with `artifacts/phase23/data`, `STUDIO_COMPILE=0` and model links excluding LoRAs; Vite on 5173; headless Chrome driven over CDP with DOM events only;
  - agent-authored leads 하나 and 미나 and the location 비 오는 카페;
  - GPU, backend RSS and system RAM sampled every second.
- Case 1, 4 pages in review mode, "비 오는 날의 재회": New → situation, two leads and the location in the Script view → Run with review. At each gate the agent inspected and edited:
  - beats: one beat rewritten (the yellow umbrella);
  - page split: every page set to 2 panels;
  - panels: a barista extra added, panel 2 continuing from panel 1 (shot set to match), a line made a whisper;
  - layouts: Jev answered L02, L01 and NONE (generated layout); page 4 hand-picked and kept manual after Continue;
  - renders: page 4 panel 2 made borderless with bleed right and bottom, which staled its render; candidate 2 kept on page 3 panel 1, which re-detailed it; a pose saved from page 4 panel 1 (the extractor's third person, a background figure, removed by hand), so the stale panel re-rendered with a matched pose;
  - balloons: the whisper balloon moved by hand and locked.

  The run finished with all four exports.
- Case 2, the bounded second case, "작은 우산": 1 page, monochrome, unify off, 2 candidates, Run to end.
  - Gemini wrote 4 panels where the situation asked for two.
  - Cancelled once panel 1's candidates were saved (job 28 cancelled 11 s in). Restarted the backend: the run read `cancelled` at render.
  - Resume (preflight "3 to render") rendered panels 2–4 only (jobs 29–31) and reused panel 1's job 26. It finished on its own, with colour left as drawn and unify skipped.
- Optional stages:
  - Generated balloon art on one line in each case (jobs 33 and 36). Both fell back to vector: the line did not fit the interior at the minimum size, and no closed light interior was found because the box sat half above the panel. Each was flagged and exported as vector.
  - Upscale: on case 2's panel 1 it was correctly not run (render already as sharp as drawn). On case 1's page 4 panel 2 it ran (job 34, 43.7 s, 1376 × 768 → 1992 × 1176).
  - That Run to end submitted only upscale, re-detection and balloon art, then re-exported. Pages 1–3 came out byte-identical, and page 4 changed only inside the upscaled panel.
- Zero-GPU edit: case 2's last line edited to "고마워, 미나야. 내일 돌려줄게." and saved, then Run to end. It took 8.3 s, submitted no job (highest job id stayed 36) and exported all four formats again.
- Reopen review on Balloons paused the run there, and Continue finished it with no job. Reset to previous on Renders answered "no panel has an earlier render to go back to".
- Downloads, through the app's links into a scratch folder, reopened:
  - PDF: 4 and 1 pages, `/R2L`, labels 1..N, the title; every page has the same pixels as its PNG.
  - CBZ: `0001.png`… with `Manga=YesAndRightToLeft` and `ko`; same pixels as the PNGs.
  - Layered: every page's SVG loads Black Han Sans, Gowun Dodum and Noto Sans KR from `../fonts/`, with their OFL texts. Pages draw the kept candidate (page 3 panel 1, image 26), the matched-pose re-render (page 4 panel 2, image 31) and the upscaled asset (1992 × 1176).
  - Page order 1–4 reads right to left. The mono page has no pixel with any channel spread.

![Case 1 pages right to left, case 2's mono page, and the Run view after the upscale and balloon-art run](assets/phase23/run-to-end.png)

| Run | Real time | Active (run's own clock) | Jobs |
| --- | --- | --- | --- |
| Case 1, review mode | 08:14:38 → 09:21:34 (gates held by the agent's edits) | 2548 s: renders 2113 s, unify 370 s, exports 35 s, script and layouts 14 s | 9 renders (2 candidates + face detail, 1 min 52 s–6 min 5 s each), 1 re-detail, colour, unify, bubbles |
| Case 2, Run to end, cancel, restart, Resume | 09:26:19 → 09:40:46 | 810 s: renders 789 s | 5 renders (one cancelled), bubbles |
| Case 2, balloon art | 31.7 s | 31.7 s | balloon art |
| Case 1, upscale + balloon art | 135.7 s | 135.7 s | upscale, bubbles, balloon art |
| Case 2, line edit | 8.3 s | 8.3 s | none |

The preflight estimated 43 min 35 s–105 min 21 s for case 1 (actual 42 min 28 s active) and 6 min 11 s–23 min 12 s for case 2 (13 min 30 s).

Peaks over the whole session, sampled each second:
- GPU, whole card including the desktop: 10,032 MiB (baseline 1,056 MiB). No job ran out of memory.
- Backend RSS: 6,433 MiB through case 1's renders, then 11,719 MiB once SeedVR2 had loaded.
- System RAM used, the whole machine including other applications: 60,710 MiB.

### Skips, failures and what stays with the user

- Skips, by design: colour for monochrome panels, unify when off, upscale when the render already covers its drawn size, and balloon art with no generated balloon.
- Failures seen:
  - both generated balloons fell back to vector, as phase 20 measured (0 of 4 there);
  - the pose library was empty until one pose was saved, so 7 of 8 case 1 panels and 3 of 4 case 2 panels rendered without a pose (notices);
  - the extractor saw a background figure as a third person;
  - many balloons are tail-less because detection gave the speaker no anchor, or two faces looked like the same lead (notices).
  - None stopped a run.
- User review dependencies that automation does not resolve:
  - the creative gates themselves;
  - Mica's blind comparison (phase 12), which is not done, so layouts come from Jev;
  - checking every saved pose's joints (assisted extraction);
  - placing speaker anchors for tail-less balloons;
  - drawing a generated balloon's interior by hand when its art falls back;
  - the panel count Gemini chooses in Run to end: the page-split gate is where review mode sets it.

### Outstanding external checks (not passed)

- A real 16-page GPU run was not made. The 16-page schema, export and navigation check uses synthetic images, as scoped. At the measured 2–6 min per panel, 16 pages of 4 panels would take about 2–6 h.
- Mica adoption and the user's blind judgment (phase 12).
- A CBZ reader honouring `Manga=YesAndRightToLeft` (none is installed; checked in the file only), and a PDF viewer honouring `/R2L` in two-page view (Chrome does not).
- Phase 13.1 aesthetic criteria, intentionally deferred.

### Review round 1 (2026-10-28)

- An edit landing after its stage had passed (a panel prompt changed while balloons were placed) was exported stale as a done run, and an edit landing between formats left them of different revisions. The run now sweeps the stages again until one sweep that began at the episode's current revision writes every export and the revision is still the same afterward. Each sweep finds only the stale work. The exports are written once in common flows, and the run stops after six sweeps if the episode keeps changing. A balloon whose artwork failed is not sent again by a later sweep.
- A balloon covering a face or another balloon, or text overflowing, was only a flag. Both now stop the run at the balloons, and export refuses them too. Speaker uncertainty and an unknown speaker stay nonblocking flags.
- A situation, leads or locations differing from the ones the existing beats were written from was silently ignored. Preflight now refuses it and names the two repairs.
- Reopen and Reset of an earlier run could take over an episode while another run was running or paused. They now wait for that run like Start and Resume, and Reopen makes the reopened run the episode's run.
- A layout the runner generated (no Choice, or NONE) skipped the layout gate in review mode and had nothing to reset to. It now pauses at the gate, with its earlier frames kept for Reset.

### Review round 2 (2026-10-28)

- Beats generated again at the gate with another page count or model were followed by the beats but not by the run: Continue split them with the input the run was started with. Every script stage now reads the input that the current beats were written from, when it needs it: the beats run whose result is the current beats, not a later regeneration that failed. Start's check compares a given input with the same one.
- Balloon artwork dropped as stale because its balloon moved meanwhile was never drawn again by the run, which then exported a vector balloon still set to Generated. Attempts are now kept per balloon and input hash. A moved balloon is drawn again where it is, and one that failed at its current input stays a nonblocking "drawn as vector" notice in every later sweep.

### Automated checks

`backend/tests/test_comic_runner.py` has 25 tests. They drive fake Gemini, Jev, T2I, I2I, detail, scorer and detection pipelines through the real queue and service:

- the whole sequence for 1, 4 and 16 pages (the 16-page case bounded: 1 candidate, unify off), checking export order, PDF pages, CBZ names and layered pages; that the submitting thread is never a queue worker; and that a second run makes no job and reuses the exports;
- review pauses at every gate, with an edit taken at the beats gate; a hand-picked layout staying manual;
- preflight defaults, counts and refusals, with no secret in the report and Mica named, not switched;
- one run per episode, a repeated request, and cancel reaching the layout job;
- the mono score and colour skips, optional stages off, NONE taking the generated layout;
- a failed render stopping at its panel, then Resume rendering only it;
- a provider failure stopping within the clients' retries, then Resume;
- cancel after a saved candidate, then Resume reusing it;
- a restart marking the run interrupted, then Resume submitting only what is missing;
- an edit rerunning only what it staled, and a line edit re-exporting with no job;
- Reopen pausing at its gate, and Reset putting the layout back (422 where a stage keeps nothing);
- an edit while balloons are placed rendering again before the export, and an edit while exporting exporting every format again from one revision;
- a balloon collision stopping the run at the balloons until it is moved;
- a changed situation refused once beats exist;
- Reopen and Reset of an earlier run waiting for the active one;
- a generated layout pausing at the layout gate, then resetting;
- the split following beats generated again at the gate (four pages, another model), and keeping the run's input when that regeneration failed;
- a balloon moved while its artwork is drawn, drawn again where it is.
