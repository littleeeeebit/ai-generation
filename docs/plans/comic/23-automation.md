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
