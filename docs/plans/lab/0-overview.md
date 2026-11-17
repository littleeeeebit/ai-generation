# Lab 0 — an autonomous optimization lab for the RTX 3080 10 GB

Goal: a researched, reproducible experiment system that evaluates optimization candidates on this
machine without supervision, before the user picks production settings. It records the upstream
work it measures against (Panorama Stickers, Freefield) at immutable revisions, inventories what
those upstreams do, keeps a primary-source register of the candidate techniques, and runs frozen
trials through the studio app one at a time, recovering from failures by itself.

Out of this plan: paid compute or paid evaluation services; running ComfyUI or reading private user
assets (the user's LoRAs are not linked into the lab's data dir); replacing upstream models or
changing a workflow's inputs without recording it; choosing production defaults (the user decides
after reading the results).

Decisions this plan rests on (spec `build-autonomous-10gb-optimization-lab`, 2026-11-17):

| Decision | Chosen | Rejected |
| --- | --- | --- |
| How trials run | A local autonomous programme: the lab starts the backend, submits, watches, inspects, retries and moves on | Human approval or manual operation between experiments |
| Acceptance | 10 GB and upstream workflow fidelity are requirements | Larger-GPU requirements, replacement models, silently reduced workloads |
| Engine | The studio's own backend and queue, with its timing recorder, the speed gate's submit-and-poll pattern and the contact sheet | A second generation engine |

## What is recorded where

| File | What | Made by |
| --- | --- | --- |
| `docs/lab/lock.json` | Upstream commits and tarball sha256, every model the upstreams reference with its Hugging Face commit and LFS sha256, ComfyUI and custom-node commits, the studio's own pinned fetch entries, the env's package versions; `unresolved` lists what could not be pinned | `tools/lab_upstream.py lock` |
| `docs/lab/inventory.json` | Every Panorama Stickers node, capability and example workflow and every Freefield app, each with its implementation task and an observable acceptance case; the model-free smoke entries apart | `tools/lab_upstream.py inventory` |
| `docs/lab/research.json` | The research register: one entry per technique | by hand, from primary sources |
| `docs/lab/sources.json` | Each register URL fetched, with its status and the quoted-text checks | `tools/lab.py sources` |
| `docs/lab/manifest.json`, `manifest.lock.json` | The frozen programme: workloads, cases, the baseline; the lock adds the sha256 of every model file the workloads load, the package versions and the hash of each trial | by hand; `tools/lab.py freeze` |
| `docs/lab/results/<run>.json` | A run's statuses with denominators, per-trial metrics, comparisons, consolidated blockers, the processes it started and stopped, and the inputs it pinned (lock, source revision, host receipt) | `tools/lab.py report` |
| `docs/lab/results/<run>-browser/` | The browser reload checks' screenshots and step logs | `tools/lab.py report` |
| `docs/lab/results/<run>-tests.txt` | The focused tests at the run's commit, with the revision and environment they ran on | by hand, after the run |
| `artifacts/lab/` (not committed) | The upstream trees, the scratch data dir, each run's `results.jsonl`, `state.json`, backend logs, outputs, browser screenshots and contact sheet | `tools/lab.py run` |

## Upstreams (resolved 2026-11-17)

| Upstream | Commit | Licence | Notes |
| --- | --- | --- | --- |
| `nomadoor/ComfyUI-Panorama-Stickers` | `6db991a7ef077170ce51a2f32e29737678285183` | MIT | v2.1.1; 6 nodes, 6 example workflows. Requires ComfyUI `>=0.35.0`: a range, recorded as unresolved |
| `neuregex/freefield` | `f0c2358a46c7008ff8503d4324b6cc8bc7657e75` | MIT | 120 apps; pins ComfyUI `e3bee7ffcb7d` (0.42.0), ComfyUI-LTXVideo `44c8a36b7c31`, ComfyUI-CrossViewWarp `fbb1e93c7193` |
| `neuregex/ComfyUI-freefield` | `56c2f6bb435510d1bb36b6c6218488052d974381` | MIT | The same apps as a ComfyUI tab; its catalogue is an older Freefield commit |

"Freefield" matched several GitHub repositories; `neuregex/freefield` is the original (1.5 k stars,
the others are recent copies), and its README names the ComfyUI node. Every one of the 121 model
references resolved to a Hugging Face commit with the file present and its LFS sha256 recorded.
The repositories' `main` moves, so the commit recorded is the one `main` pointed at on the day; the
LFS sha256 is the content identity. The only unresolved item is Panorama's ComfyUI version range.

## Inventory

- Panorama Stickers: 6 nodes (Panorama Studio, Stickers, Cutout, Preview (legacy), Preview, Seam
  Prep), 16 capabilities read from the README and the node schemas, 6 example workflows. 13
  capabilities and all 6 nodes are model-free: they are the Panorama smoke entries.
- Freefield: 40 workflow apps, 5 IC-LoRA apps, 72 template apps, 1 draft (`moss-image`), and the
  2 model-free smoke apps (`smoke`, `smoke-invert`), listed apart.
- 42 implementation tasks. The studio already covers part of three: `impl-h3-official` (H3 runs, but
  on the DaSiWa Hybrid, euler only, 5–14 s), `impl-moss-upstream` (the same SFT INT8 transformer, a
  different encoder file and sampler), `impl-seedvr2-int8` (3B FP8 through the CLI). The rest are
  new. The acceptance case of a Freefield app is its own `test` inputs with the output types its
  manifest declares; of a Panorama item, an observable geometric or contract check.
- Ampere notes are attached where a weight format matters: Panorama's H3 workflow names an NVFP4
  encoder (Blackwell only), and FP8 files run here only as weight-only storage.

## Research register

24 entries; 42 source URLs, all fetched on 2026-11-17 (`sources.json`: 0 failing). Status:
`implemented` (in the shipped baseline), `candidate` (primary source for the mechanism, applies to a
studio model, not built), `hypothesis` (no primary evidence that it applies here).

| Technique | Status | Studio | Lab case |
| --- | --- | --- | --- |
| Offloading granularity | implemented | H3, Wan block-level | `h3-baseline` |
| Bounded prefetch, pinned memory | implemented | H3, Wan (`use_stream`, pinned Arena) | `h3-baseline` |
| Lazy or sharded loading | implemented | H3 encoder streamed per job | `h3-baseline` |
| CPU text encoder | candidate | — | `anima-cpu-encoder` (unexecuted: not built) |
| Exact attention tiling | candidate | SDPA fallback | `h3-exact-attention`, the fidelity references |
| SageAttention | implemented | default on | every baseline |
| Head chunking | candidate | — | `h3-head-chunking` (unexecuted) |
| Projection chunking | implemented | H3 `CHUNK` | `h3-baseline` |
| Feed-forward chunking | implemented | H3 | `h3-baseline` |
| Buffer reuse, in-place, expandable segments | implemented | server, H3 | every baseline |
| Fused kernels (kitchen INT8 + SwiGLU) | implemented | Anima INT8, H3 | `anima-baseline`, `h3-baseline` |
| Spatial and temporal VAE tiling | implemented | Anima, H3 | `anima-vae-untiled` |
| ConvRot | implemented | Anima, H3, MOSS INT8 | the baselines |
| Weight-only quantization | implemented | Wan FP8, SeedVR2 FP8 | not in a lab workload |
| SVDQuant | hypothesis | — | `anima-svdquant` (unexecuted: no weights, no package) |
| Mixed precision | implemented | throughout | every case |
| FirstBlockCache | candidate | installable, not selectable | `anima-first-block-cache` (unexecuted) |
| MagCache | implemented | Anima 0.06 | `anima-baseline` |
| TeaCache | candidate | — | `anima-teacache` (unexecuted) |
| TaylorSeer | candidate | — | `anima-taylorseer-lite` (unexecuted) |
| DBCache | candidate | — | `anima-dbcache` (unexecuted) |
| Spectrum | hypothesis | — | `h3-spectrum` (unexecuted; no paper located) |
| Sparse attention | hypothesis | — | `h3-sparse-attention` (unexecuted) |
| Regional compilation | implemented | Anima blocks under the step cache | `anima-baseline` |
| CFG tail | implemented | Anima `cfg_end` 0.6 | `anima-baseline` |

## How a trial runs

1. `freeze` hashes the manifest. A trial's ID is `<case>-<hash12>-r<repeat>`, the hash covering the
   pipeline, the full request (prompt, seed, size, duration, steps, sampler, guidance, LoRAs), the
   settings and the output contract, and the identity `freeze` writes into the lock: the sha256 of
   every model file the workload loads (the whole model folder, so checkpoints, LoRAs, encoders, VAEs
   and configs, plus the tagger every job runs; hidden download caches left out) and the versions of
   Python and the packages that compute (`PACKAGES` in `tools/lab.py`). `run` refuses a manifest
   that changed after `freeze`, and models or packages that hash differently from the lock.
   A run copies its manifest, lock and a receipt (start time, `HEAD`, the git tree of `backend`,
   `tools` and `frontend/src`, the OS, CPU, RAM, GPU name, driver, memory and compute capability)
   into `runs/<id>/inputs/` when it starts. Uncommitted changes under those paths (and the
   frontend's `index.html`, `vite.config.ts`, `package.json`, `package-lock.json`) are refused at
   the start and at every resume. A resume with another manifest, lock or code trees is
   refused, and `report` reads the pinned copies, never today's manifest.
2. Precheck, before any GPU work: compute capability, Python packages, model files and a declared
   missing implementation. A blocked case is recorded `unexecuted` or `incompatible` with every
   blocker, and the run moves on.
3. Setup: the backend runs from the env's interpreter on `artifacts/lab/data` with a task-owned empty
   env file and only the controlled settings (`STUDIO_SAGE`, `STUDIO_COMPILE`, `STUDIO_STEP_CACHE`,
   `STUDIO_ANIMA_INT8`, `STUDIO_VAE_TILING`, `STUDIO_LOCAL_LLM_URL`) changed, plus
   `PYTORCH_CUDA_ALLOC_CONF` for the OOM fault case, which caps the allocator so the job raises a real
   CUDA OOM (this card's driver spills to system memory instead). A port held by another
   process stops the run (10765) or blocks the browser trials (5173) instead of being taken over.
   The backend port is off the studio's usual 8765 so that a run never meets another session's
   server there; Vite gets the backend's URL through `VITE_API_URL`.
   The run records each process it starts, the backend, npm and the node that listens, by pid and
   creation time, and stops only a process that still matches that record. Repeats of one case
   share one backend: the first after a (re)start is the cold measurement, the next one warm. After
   the last repeat of a case with other settings the backend restarts at the baseline and
   `/settings` must report the baseline before the next case.
4. Observation, once a second: the job's status and progress, NVML device memory, the backend
   tree's RSS, CPU time and disk reads, available RAM, and Windows' per-process GPU dedicated and
   shared usage (`typeperf`). The watchdog keeps an attempt alive while progress moves, the backend
   uses CPU or reads from disk; `stall_s` without any of them or `max_s` in all cancels the job, and
   a cancel that has not landed in 30 s restarts the backend. A backend that does not answer is
   a crash only when its process has ended; one that is alive but slow to answer (H3 leaves the
   host under 1 GiB of free RAM, and in run gpu6 that held a reply back for 40 s) is judged by the
   same watchdog, on its CPU time and disk reads.
5. Inspection: the outputs are downloaded and held to the contract (count, kind, size, fps, frame
   count, audio stream, not uniform). Retries up to `attempts`, counting every submitted job
   (step 6), with a fresh backend after an OOM,
   a stall, a crash or a transport failure (a reset connection, a download cut short); a response
   or output that does not decode is an `error` attempt. A request the backend refuses (422) is
   `incompatible` and not retried. None of these stops the next trial.
6. Every attempt and the trial's final status go to `results.jsonl`; `state.json` names the job in
   flight, so a killed run resumes by reattaching to it. It reattaches while the backend it
   started is alive, unless that backend answers that it has no such job; a slow or missing
   reply is no answer, and the watchdog judges the job from there. Nor does a slow reply restart
   a backend: the run keeps its own backend while the settings match. An attempt already recorded
   is never observed again, and one that settled its trial (a pass, or a failure no retry helps)
   finalises the trial on resume without submitting anything. `state.json`, the hash cache, the
   lock and the pinned inputs are written whole or not at all (temporary file, then replace), so a
   killed runner leaves the previous file. A journal line cut short is set aside to
   `results.jsonl.partial` before the next append. Every process start and stop is journaled
   before the checkpoint is saved, so on every load the journal decides which backend and Vite
   processes the run owns. A backend the checkpoint missed (the runner killed between the two)
   is still the run's to stop, and the next trial replaces it, since its settings are unknown. A
   checkpoint that cannot be read (left by an older lab) is rebuilt from the journal alone.
   An attempt's own children (the browser check, with node and its Chrome, `typeperf`, the
   `ffmpeg` probe and the contact sheet) run in a Windows job object that kills everything in it
   when its last handle closes. That happens when the runner exits or is killed, so none of them
   outlives a killed runner. Each starts suspended and joins the job before it runs. The browser
   check and the sampler are journaled from start to stop. On load, a resumed run first stops and
   journals any the earlier runner left unstopped (`by: "resume"`), and only then starts
   anything. A browser check writes into a directory no other check has written to: an earlier
   check's files are moved to `<trial>.set-aside-<n>` and kept, and the result names them.
   A check writes `browser.json` only when it ends, ok or not; one killed with the runner never
   does. So a reattached attempt first reads back a check that completed for its job before the
   runner stopped (`recovered: true`) and runs none again. Only a finished (`done`) reattached
   job loses anything by going unwatched. If it has no completed check, it can no longer show a
   reload, so the attempt is journaled as `interrupted` rather than as a `browser` failure. A
   reattached job that failed or was cancelled is judged from its own error, as when watched
   (`oom`, `cancelled`, and so on). The watchdog saves its stall or timeout verdict to
   `state.json` before it sends the cancel. A runner stopped from there on leaves that verdict
   for the resume, which sends the cancel again; the `cancelled` its own cancel produced is not
   recorded.
   Every submitted job is one of the trial's `attempts`, an interrupted one included, so no
   number of restarts takes a trial past its budget. `interrupted` is retried while attempts
   remain. The trial's verdict is the last attempt the lab saw end, or `unexecuted
   (interrupted)` when it saw none. A trial with one attempt whose finished job's check was lost
   therefore ends `unexecuted` instead of running again.
   A reattached attempt's sampler starts mid-job. Its device and process peaks, RAM minimum and
   disk growth are therefore `null`, and a spill verdict of `none` from those samples becomes
   `unknown`. The job's own record (phases, total, PyTorch's peaks) still covers the whole job.

Statuses: `passed`, `failed`, `timed-out`, `incompatible`, `unexecuted`, and `not yet run` for a
planned trial with no record. Each count is reported over the number of planned trials. A metric
that was not measured, or a comparison whose reference did not run, stays `null`. A
candidate's output is compared with the last passed repeat of the reference (`reference`).
Its times, phase ratios and reserve delta are compared only with a repeat of the same known
warmth (`timing_reference`: cold with cold, warm with warm). Without one, or when either side's
warmth is unknown (a reattached attempt), they stay `null`.

## Metrics, units and limits

| Metric | Unit | Source | Limit |
| --- | --- | --- | --- |
| Phases, total, steps | s | the job's `engine.timing` record | CUDA-synchronised at phase edges only; `other` is time in no phase |
| Cold or warm | label | `/health` load and move counters around the job, and whether it is the backend's first job | `cold-load` includes compile when the shape is new |
| Peak allocated, peak reserved | GiB | `torch.cuda.max_memory_*` over the job (`timings.memory`), kept across H3's per-phase resets by `timing.reset_peak` | PyTorch's caching allocator only: the CUDA context and other processes are not in it |
| Post-job residency | GiB | `torch.cuda.memory_allocated/reserved` after the job and its tagging | the registry keeps the last model on the GPU on purpose |
| Device memory | GiB | NVML used, sampled 1 Hz | device-wide: the desktop's ~1.6 GiB is in it |
| CPU RAM | GiB | backend tree RSS (peak) and system available (minimum), 1 Hz | Windows' standby list is not counted as used |
| Disk | GiB | growth of the scratch data dir (outputs, database, scratch) per attempt | model files are linked, not counted |
| Spill | `suspected` / `none` / `unknown` | a reserve within 0.25 GiB of the card, the device sampled full (within 0.05 GiB), or, without explicit offload, the process's shared GPU usage more than 0.1 GiB above the 0.08 GiB every normal job shows | 1 Hz sampling misses sub-second peaks, so the reserve peak is not compared with Windows' dedicated count (that misfired in run gpu2); with explicit offload pinned host memory counts as shared, so there only the first two apply. A suspected spill fails the trial |
| Output difference | mean abs pixel, 0–255 | the candidate's file against the baseline's and the fidelity reference's (8 frames for video) | `null` when sizes or frame counts differ or a reference did not run |

## Running it

```text
python tools/lab_upstream.py lock        # network; rewrites docs/lab/lock.json
python tools/lab_upstream.py inventory
python tools/lab.py sources              # network
python tools/lab.py freeze
python tools/lab.py run --run <id>       # the same id resumes
python tools/lab.py report --run <id>
```

The run needs ports 10765 and 5173 free; it starts and stops its own backend and Vite, and stops
only processes it started.

## Outcome

### Measured revision record (review round 10): gpu24 to gpu27

Review round 10 found that a reattached browser trial whose job had failed or been cancelled,
with no completed check, was journaled as interrupted. Its error was never classified, and the
uncounted row let the trial submit jobs past its attempt budget, with no bound across restarts.
The fix judges such a job from its own error and counts every submitted job against
`attempts`. It also saves the watchdog's verdict before the cancel (lifecycle step 6). Four runs
measure that code, at `67cc350`. They are historical evidence after the Panorama integration
changes the engine and lab. Their committed reports and focused-test receipt remain bound to
the original code trees; they do not establish results for the newer checkout.

- `20261118-gpu24` ran the focused set, 18:08–18:20 UTC (2026-11-17).
- `20261118-gpu25` killed the runner during r0's browser check (job 210 at 8 %), 18:20–18:27.
- `20261118-gpu26` killed it after r0's check journaled its stop and before r0's attempt row
  (job 212 `done`), 18:27–18:34.
- `20261118-gpu27` ran `fault-stalled-service` and killed the runner once `state.json` held the
  watchdog's `ending: stall`, before any attempt row (job 214 stalled at 0 %), 18:34–18:36.
  The kill script polled `state.json` every 0.1 s.

All four reports carry `source` and `reported_by` at `67cc350`, with no uncommitted change under
the code paths. The focused tests at the same code are `20261118-gpu24-tests.json`: 225 passed,
exit code 0, with the 9 run-evidence tests deselected. The expectations were committed in
`28554b5`, before any of these runs.

| Expectation, written before the run | Observed |
| --- | --- |
| gpu24 statuses as before | Passed 4, failed 2, timed-out 1, not yet run 25. Each fault took two attempts with the same reason |
| Cold below warm, no spill, sampling within 1.5× and reserve within 0.25 GiB of gpu8 | Anima 34.8 s cold, 10.9 s warm, sampling 0.85× and 0.98×. H3 245.7 s cold, 133.4 s warm, sampling 1.01× and 1.02×. Reserve 6.04/6.12 and 5.82/5.84 GiB. Spill `none` on all four |
| gpu25: the killed check ends with the runner, and the resume settles it | Node and 7 Chrome processes, none alive 5 s after the kill. The check and sampler were journaled stopped by the resume. The killed check's files were set aside, r0 passed and r1 is job 211 |
| gpu26: the completed check is kept | r0 passed on one attempt, `recovered: true`, job 212. r1 is job 213 |
| gpu27: the saved stall is the verdict, within the budget | Attempt 1, job 214: `stall`, `reattached`, with the note that the runner stopped while cancelling it. The backend reported it `failed` after the cancel. Without the saved verdict the resume would have classified that failure from the job's error; the row does not keep the error text, so which reason that would have been was not observed. Attempt 2, job 215: `stall`. The trial is `timed-out` (`stall`) with attempts `["stall", "stall"]`, the same as gpu24's uninterrupted fault. Two jobs were submitted for a two-attempt budget |
| Every process a run started is recorded stopped | 23 of 23, 9 of 9, 8 of 8, 5 of 5 |

`test_the_runner_killed_while_cancelling_a_stalled_job_kept_the_stall_and_its_budget` holds the
gpu27 row. The offline properties are:

- `test_a_resumed_browser_trial_reaches_the_verdict_an_uninterrupted_run_would_within_its_budget`
  covers job state {done, failed, cancelled, running} × leftover evidence {none, passing,
  failing, another job's} × budget {1, 2}: 32 forms.
- `test_restarts_never_take_a_trial_past_its_attempt_budget` covers repeated restarts: 6 forms.
- `test_a_runner_stopped_while_cancelling_a_stalled_job_leaves_the_stall_as_the_verdict` covers
  stall and timeout, with the job cancelled or still running: 6 forms.

24 of these 44 forms failed on the round-9 code, among them the finding's (failed, no check,
budget 1). The draft research page `docs/research/review-build-autonomous-10gb-optimization-lab-f11-1.md`
records the experiment.

### Round-9 record: gpu21, gpu22 and gpu23 (history)

Review round 9 found that a runner stopped after its browser check completed, and before the
attempt row, lost the check's result. The reattached job had ended, no check ran again, and the
trial failed as `browser`. The resume now reads the completed check back, and leaves what a
reattached sampler saw from mid-job unknown (lifecycle step 6). Three runs measured that code,
at `438741f`; the round-10 change superseded them, and they are kept as written.

- `20261118-gpu21` ran the focused set, 17:13–17:25 UTC (2026-11-17).
- `20261118-gpu22` killed the runner while r0's browser check ran (job 196 at 8 %), as gpu20
  did, 17:25–17:32 UTC.
- `20261118-gpu23` killed it at the round-9 boundary, 17:32–17:39 UTC. The kill script read
  the journal every 0.2 s. It killed the runner once r0's check had journaled its stop (exit
  code 0) and before any r0 attempt row. Job 198 was `done`, and the check's `browser.json`
  and three screenshots were on disk (`20261118-gpu23-kill.json`). The same run ID was then
  resumed.

All three reports carry `source` and `reported_by` at `438741f`, with no uncommitted change under
the code paths. The host is the same as in round 7. The focused tests at the same code are
`20261118-gpu21-tests.json`: 187 passed, exit code 0, with the 7 run-evidence tests deselected.
The expectations were committed in `8d9ec4b`, before any of these runs.

| Expectation, written before the run | Observed |
| --- | --- |
| gpu21 statuses as before | Passed 4, failed 2, timed-out 1, not yet run 25. Each fault took two attempts with the same reason |
| Cold below warm, no spill, sampling within 1.5× and reserve within 0.25 GiB of gpu8 | Anima 33.6 s cold, 10.4 s warm, sampling 0.84× and 0.99×, reserve 6.04 and 6.12 GiB. H3 259.4 s cold, 132.3 s warm, sampling 1.02× and 1.03×, reserve 5.82 and 5.84 GiB. Spill `none` on all four |
| gpu22: the killed check ends with the runner, the resume settles it and writes the only receipt | Node and 8 Chrome processes, none alive 5 s after the kill. The resume journaled the check and sampler stopped (`was_running: false`), then ran its own check. Two screenshots are set aside as `r0.set-aside-1`, and r0's receipt parses |
| gpu23: the completed check is kept, none runs again, the job is not resubmitted | r0 passed on one attempt with `recovered: true`, browser ok, job 198. r0 has one browser-check start/stop pair, the killed runner's. r1 is job 199 |
| A reattached attempt's mid-job samples stay unknown | gpu22 and gpu23 r0: spill `unknown`, RAM minimum and disk growth `null`. Phases and reserve peak 5.82 GiB come from the job's record |
| Every process a run started is recorded stopped | gpu21: 23 of 23. gpu22: 9 of 9. gpu23: 8 of 8, with nothing left to settle |

`test_the_runner_killed_after_its_browser_check_completed_kept_that_check` holds the gpu23
rows. Its offline property,
`test_a_resumed_browser_trial_is_decided_only_by_evidence_that_survived_the_restart`, runs the
real trial, attempt and observe code against a scripted backend in five forms:

- a passing check left on disk: kept, nothing re-run or resubmitted;
- a failing check left on disk: kept as `browser`;
- no check, job ended: interrupted, then a fresh job;
- another job's check, job ended: interrupted, then a fresh job;
- no check, job still running: a new check on the reattached job.

All five failed before the fix; in the first form the trial came out `failed (browser)`.
`test_a_reattached_attempt_leaves_what_it_sampled_from_the_middle_of_the_job_unknown` holds
the sampled metrics.

### Round-8 record: gpu19 and gpu20 (history)

Review round 8 found that a killed runner left its browser check (node and Chrome) and
`typeperf` running, unjournaled, and that the resumed run started a second check on the same
receipt (gpu16, corrected below). The attempt children are now contained and journaled, and a
resume settles them (lifecycle step 6). Two runs measured that code, at `d220a04`; the round-9
change superseded them. They are kept as written.

- `20261118-gpu19` ran the same focused set as gpu15, 16:29–16:41 UTC (2026-11-17).
- `20261118-gpu20` ran `--only h3-baseline`, 16:41–16:48 UTC. The kill script waited until r0's
  browser check was journaled as started and had written a file, then killed the runner with
  job 184 at 8 %. It recorded the check's process tree before the kill and what was still
  alive 5 s after it (`20261118-gpu20-kill.json`; the script is the implementation owner's,
  outside the lab's code). The same run ID was then resumed.

Both reports carry `source` and `reported_by` at `d220a04`, with no uncommitted change under the
code paths. The host is the same as in round 7. The focused tests at the same code are
`20261118-gpu19-tests.json`: 181 passed, exit code 0. The 5 run-evidence tests are deselected
there, because they read these reports. The expectations were committed in `916f581` and
`5f89f22`, before either run.

| Expectation, written before the run | Observed |
| --- | --- |
| gpu19 statuses as in gpu15 | As expected: passed 4, failed 2, timed-out 1, not yet run 25. Each fault took two attempts with the same reason |
| Cold below warm, no spill, sampling within 1.5× and reserve within 0.25 GiB of gpu8 | Anima 42.0 s cold, 10.8 s warm, sampling 0.97× and 0.99×, reserve 6.04 and 6.12 GiB. H3 262.9 s cold, 134.9 s warm, sampling 1.03× both, reserve 5.82 GiB. Spill `none` on all four |
| Each browser check is journaled from start to stop and writes one receipt | gpu19: two checks, each with exit code 0 and a receipt that parses, for its own job (176, 177). Ten sampler start/stop pairs |
| The killed runner's check ends with it | gpu20: node and 8 Chrome processes in the check's tree before the kill, none alive 5 s after it |
| The resume settles it before starting anything, and writes the only receipt | gpu20's resume journaled the killed check and sampler stopped (`by: "resume"`, `was_running: false`), then started its own. The killed check's two screenshots are kept as `r0.set-aside-1`. r0's receipt parses and names job 184 |
| Resume reattaches, one attempt each | r0 job 184, `unknown (reattached)`, passed. r1 job 185, `warm-resident`, sampling 1.00× gpu8, passed |
| Every process a run started is recorded stopped | gpu19: 23 of 23. gpu20: 9 of 9, now including the browser checks and samplers |

`test_the_killed_runners_browser_check_ended_with_it_and_the_resume_wrote_the_only_receipt`
holds the last three rows. The offline properties beside it:

- A contained child and the process it starts end when a runner is killed; a plain child, the
  control, survives.
- A resume settles a journaled browser check or sampler whether it is still running, already
  ended or already stopped.
- An earlier check's files are set aside, with none, an empty directory, one or two earlier
  checks.
- A resumed check over a gpu16-style torn receipt leaves one valid receipt and a start/stop
  pair.

Runs on the way here, kept as history: `20261118-gpu17` and `gpu18` at `4a36370` met the same
expectations. The killed-runner test then failed on its own comparison: it counted every
planned trial, including those not yet run, instead of the trials that ran a browser check.
Fixing it, and moving the run names out of `backend/tests`, changed the code those runs
measured, so gpu19 and gpu20 were run on the fixed code.

### Round-7 record: gpu15 and gpu16 (history)

Review round 7 found that no lab run had measured the code under review: gpu8 ran at `2f4f468`,
the resume runs at `962df79` and `d569d0a`, and the runner changed after each of them. Two focused
runs measured commit `8f801d2`. The round-8 change to the runner superseded them.

- `20261117-gpu15` ran `anima-baseline`, `h3-baseline` (with the browser reload), and the
  stalled-service, missing-service and OOM faults, 15:14–15:30 UTC.
- `20261117-gpu16` ran `--only h3-baseline`. The runner was killed with job 160 at 27 %, and the
  same run ID was resumed.

Both reports carry `source` and `reported_by` at `8f801d2`, with no uncommitted change under the
code paths. The host receipt reads Windows 11 10.0.26200, 63.8 GiB RAM, NVIDIA GeForce RTX 3080,
10.0 GiB, compute capability 8.6, driver 610.88. The focused tests at the same code are
`docs/lab/results/20261117-gpu15-tests.json`: 169 passed, exit code 0, every case listed.
`backend/tests/test_lab.py` holds the checks below:

- `test_historical_runs_remain_bound_to_their_measured_revision` compares each report's recorded
  code trees with its immutable measured revision and requires the test receipt's exit code 0.
  It no longer presents those historical measurements as evidence for later feature changes.
  The current-code provenance property tables beside it still
  refuse a run after a change to any code path, an uncommitted or unrecorded change, a missing code
  path, and a test receipt with a missing or non-zero exit code.
- `test_the_focused_run_shows_what_was_expected_before_it_ran` and
  `test_the_resumed_run_reattached_its_job_without_resubmitting` hold the expectations, which were
  committed in `471625a`, before any of these runs.

| Expectation, written before the run | Observed (gpu15, gpu16) |
| --- | --- |
| Statuses: both baselines pass both repeats; stalled service times out (stall), missing service fails (dependency), OOM fails (oom); every other trial `not yet run` | As expected: passed 4, failed 2, timed-out 1, not yet run 25 (gpu15). Each fault took two attempts with the same reason, and the baseline was restored after it |
| r0 `cold-load`, r1 `warm-*`, and warm total below cold total | Anima 42.3 s cold, 10.8 s warm-from-ram. H3 324.0 s cold, 133.1 s warm-resident |
| No spill on either baseline repeat | `none` on all four. H3's 19.7 GiB shared usage is its pinned offload arena, as in gpu8 |
| The H3 browser reload succeeds | Both repeats ok, with no missed API reads (gpu15). gpu16's r0 did not show this: two checks ran (see the correction below) |
| Before/after against gpu8, same case, repeat and warmth: sampling within 1.5×, reserve peak within 0.25 GiB, same steps | Anima sampling 11.2 / 6.4 s against 11.3 / 6.1 (0.99×, 1.05×), reserve 6.04 / 6.12 GiB, unchanged. H3 sampling 42.9 / 40.9 s against 40.6 / 39.5 (1.06×, 1.04×), reserve 5.82 / 5.82 against 5.82 / 5.84, 4 steps |
| Resume: r0 reattached, not resubmitted; r1 the next job; one attempt each | gpu16 r0 is job 160, `unknown (reattached)`, passed, browser ok. r1 is job 161, `warm-resident`, 138.2 s, sampling 40.1 s (1.02× gpu8), passed. No interrupted attempt is recorded |
| Every process a run started is recorded stopped | gpu15: 11 of 11. gpu16: 3 of 3; Vite and the backend outlived the killed runner and were stopped by the resumed one. The journal had no browser-check or `typeperf` rows, so "every process" covered only those three |

Correction (review round 8). The table first said that gpu16's r0 browser check "ran across the
kill and reattached". It did not. The killed runner's check (node and Chrome) kept running
unowned and saw job 160 at 8 % and then 27 %. The resumed runner started a second check, which
saw 47 %, and its result is the one the report embeds. Both checks wrote
`20261117-gpu16-browser/h3-baseline-058778ce4af1-r0/browser.json`. The committed file holds the
first check's steps and does not parse: an extra `}` follows the JSON at line 34. It stays as
committed, as the record of the defect. gpu15's process count has the same gap, since it had
no browser-check rows. gpu19 and gpu20 above measure the fix.

Not asserted, but observed: H3's cold total was 324.0 s here against 292.5 s in gpu8, almost all
of it model load (175.3 s against 144.4 s). Load reads 40+ GB from disk and varies with the OS
file cache and other work on the host. Free RAM fell to 0.26 GiB under H3's cold load, the same
edge as gpu8's 0.30. Post-job residency was 0.98 GiB after Anima and 0.02 GiB after H3. Disk
growth was 0.7–2.8 MB per job.

The round-7 runs that led here are kept in `docs/lab/results`:

- `gpu11` at `678c61c` failed `h3-baseline` r0 on its browser check although the job finished.
  One `fetch` from the check's job poll was rejected while H3 held the host at 0.14 GiB of free
  RAM. The lab's own job poll already treats an unanswered request from a live backend as no
  answer; the browser check now does the same through `tools/lab_api.mjs`, retrying a rejected
  read for up to the 120 s stall window and recording each miss in `api_misses`.
- `gpu13` and `gpu14` at `64afe3d` met every expectation above. The run tests could not read
  them, though: a `not yet run` row carries only its trial id, so their lookup failed. Fixing it
  changed the backend tree those runs measured, so gpu15 and gpu16 were run on the fixed code.
- Every run since round 7 uses backend port 10765. Another session's server held 8765, and the
  lab refuses a port it did not open.

### Full programme (gpu8)

The full-programme record is run `20261117-gpu8` (`docs/lab/results/20261117-gpu8.json`): the whole frozen
programme, 32 trials, in one unattended run, 07:45–08:34 UTC. It measured earlier code
(`2f4f468`), so it stands as the programme's history. The current-code runs above repeat its
baselines, faults, browser reload and resume. It is bound to what it measured:

- Source: commit `2f4f468`, with no uncommitted change under `backend`, `tools` or `frontend/src`
  (the report's `source`).
- Inputs: the manifest and lock the run pinned (`lock`), including the sha256 of every model file
  and the package versions.
- Host (`host`): Windows 11 10.0.26200, 63.8 GiB RAM, NVIDIA GeForce RTX 3080, 10.0 GiB,
  compute capability 8.6, driver 610.88, Python 3.12.14, torch 2.14.0+cu130.
- Browser: each reload check's screenshots (before, after the reload, done) and step log, in
  `docs/lab/results/20261117-gpu8-browser/`.
- Processes: every backend and Vite process the run started or stopped, with pid and creation
  time (`processes`: 17 backend boots, each stopped by the run).
- Tests: the focused tests at the same commit (`docs/lab/results/20261117-gpu8-tests.txt`,
  101 passed).

The desktop evidence is the native host itself: NVML device memory, Windows' per-process GPU
dedicated and shared counters (`typeperf`), the backend tree's RSS and disk reads, and a
visible Chrome window driven over CDP.

Runs `gpu1`–`gpu5` predate the pinned inputs: their reports stand as written but are not tied
to a source revision. Each one changed the lab:

- `gpu1` was the first programme. Every H3 trial failed because the pinned INT8 text encoder
  was absent. That led to workload-level file requirements, so a missing file now blocks a
  trial in precheck. The runner was killed mid-H3 job and resumed; it reattached to the job
  in flight.
- `gpu2` was stopped after four trials. Comparing PyTorch's exact reserve peak with Windows'
  1 Hz dedicated count flagged normal jobs as spills.
- `gpu3`: the browser reload passed, a real OOM was forced, and the stall and missing-service
  faults ran. The untiled VAE passed under the then 0.5 GiB shared threshold although its
  decode ran 40× slower. The spill rule now counts any shared usage above the normal floor.
- `gpu4` was stopped after the H3 baseline. H3 reported no sampling or decode phases and a
  0.01 GiB peak. The studio fix is in `engine/timing.py` and `pipelines/h3.py`: H3 now marks
  its phases, and per-phase peak resets keep the job's peak.
- `gpu5` was the first whole programme on one code version (24 trials, one repeat for most
  cases). Review then found that its trial IDs left out the model contents, that it had no
  warm repeat outside Anima, and that it had no reference for MOSS. Those led to the identity
  hash, the pinned inputs, two repeats per measured case and the explicit fidelity cases.
- `gpu6` was stopped by hand after 13 trials. Under H3, free RAM fell to 0.88 GiB, the backend
  took 40 s to answer, and the lab read the timed-out `/health` as a crash, killing a job that
  was finishing. A crash is now an ended process.
- `gpu7` ran all 32 trials, but its host receipt held an `UnboundLocalError` instead of the GPU.
  Its numbers agree with gpu8's except where noted below.

### Resume across a killed runner (gpu9, gpu10)

Review round 2 found that a resume could run on edited code, give up a live job, or fail on a
checkpoint torn by the kill. After those fixes, two more runs killed the runner mid-job and
resumed with the same run ID:

- `20261117-gpu9`, the whole programme at commit `962df79` (clean code trees, same host as
  gpu8), 08:51–09:47 UTC. The runner was killed with H3 job 112 (`h3-baseline` r0) at 46 %,
  and the backend and Vite were left running. The resumed runner reattached to job 112 (attempt
  1 passed, browser reload ok). It recorded no interrupted attempt, and job IDs 106–125 run
  without a gap, so nothing was submitted twice. All 19 processes it started are recorded
  stopped. Statuses: passed 12, failed 4, timed-out 1, incompatible 1, unexecuted 14, not yet
  run 0. This time `anima-fidelity` passed both repeats (shared usage 0.08 GiB), where gpu8
  saw a spill: the edge case above, again. One defect showed: after the resume the kept H3
  backend's next job was labelled `cold-process`, because the count of jobs since boot was
  not checkpointed.
- `20261117-gpu10`, `--only h3-baseline` at commit `d569d0a`, which checkpoints that count.
  The runner was killed with job 126 at 27 %. On resume it reattached to 126 (passed) and
  labelled the next job, 127, `warm-resident` (136.7 s). Vite was reused, and every process it
  started is recorded stopped. The other 30 trials are `not yet run`, by `--only`.

### Statuses (gpu8, denominator 32)

| Status | Count | Trials |
| --- | --- | --- |
| passed | 10 | anima-baseline ×2, h3-baseline ×2, h3-fidelity ×2, h3-exact-attention ×2, moss-baseline ×2 |
| failed | 6 | anima-fidelity ×2 (spill, not expected), anima-vae-untiled ×2 (spill, expected), fault-missing-service (dependency ×2, expected), fault-oom (oom ×2, expected) |
| timed-out | 1 | fault-stalled-service (stall ×2, expected) |
| incompatible | 1 | panorama-pika-h3-fidelity (NVFP4 encoder: compute capability 10.0) |
| unexecuted | 14 | anima-fidelity-exact, h3-fidelity-exact and moss-fidelity (implementation); the cache candidates, CPU encoder, SVDQuant, H3 head chunking, Spectrum and sparse attention; the two Freefield fidelity references |
| not yet run | 0 | |

### Measurements (gpu8), cold then warm in the same backend

| Trial | Warmth | Total s | Main phases, s | Peak alloc / reserved GiB | Device peak GiB | Process dedicated / shared GiB | Backend RSS GiB | Free RAM min GiB | Spill |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| anima-baseline r0 | cold-load | 36.2 | load 19.6, sampling 11.3, decode 1.3, tagging 3.1 | 6.01 / 6.04 | 7.11 | 5.29 / 0.08 | 8.6 | 31.1 | none |
| anima-baseline r1 | warm-from-ram | 10.5 | sampling 6.1, decode 1.1, tagging 2.0 | 6.07 / 6.12 | 7.87 | 5.31 / 0.08 | 9.8 | 29.9 | none |
| anima-fidelity r0 | cold-load | 76.2 | load 21.0, sampling 48.7, decode 1.2, tagging 4.1 | 8.20 / 8.23 | 9.64 | 8.16 / 0.20 | 11.0 | 27.6 | suspected |
| anima-fidelity r1 | warm-from-ram | 43.9 | move 1.2, sampling 36.7, decode 1.1, tagging 3.4 | 8.21 / 8.25 | 9.74 | 8.30 / 0.28 | 17.8 | 20.8 | suspected |
| anima-vae-untiled r0 | cold-load | 35.1 | load 12.9, sampling 9.0, decode 2.8, tagging 9.4 | 8.82 / 9.23 | 9.92 | 9.29 / 0.28 | 8.8 | 29.3 | suspected |
| anima-vae-untiled r1 | warm-from-ram | 11.2 | sampling 6.4, decode 0.9, tagging 2.4 | 8.80 / 9.05 | 9.91 | 9.15 / 0.25 | 9.7 | 28.4 | suspected |
| h3-baseline r0 | cold-load | 292.5 | load 144.4, LoRA 7.0, text encode 57.1, sampling 40.6 (4 steps), video decode 19.9, tagging 20.0 | 5.51 / 5.82 | 7.17 | 5.81 / 19.69 | 39.6 | 0.30 | none |
| h3-baseline r1 | warm-resident | 133.1 | text encode 56.1, sampling 39.5, video decode 22.4, tagging 12.3 | 5.52 / 5.84 | 7.19 | 5.82 / 19.69 | 32.1 | 7.33 | none |
| h3-fidelity r0 | cold-load | 589.5 | load 136.4, text encode 66.5, sampling 289.7 (20 steps), video decode 24.2, tagging 60.5 | 5.51 / 5.82 | 7.18 | 6.14 / 19.69 | 39.5 | 1.13 | none |
| h3-fidelity r1 | warm-resident | 385.4 | text encode 57.6, sampling 283.5, video decode 22.8, tagging 18.5 | 5.52 / 5.82 | 7.27 | 5.84 / 19.69 | 30.1 | 7.89 | none |
| h3-exact-attention r0 | cold-load | 367.8 | load 165.4, LoRA 8.3, text encode 61.1, sampling 64.6 (4 steps), video decode 22.0, tagging 42.5 | 5.51 / 5.84 | 7.48 | 5.83 / 19.69 | 40.0 | 0.33 | none |
| h3-exact-attention r1 | warm-resident | 177.6 | text encode 57.7, sampling 64.2, video decode 22.5, tagging 28.9 | 5.51 / 5.84 | 7.75 | 5.83 / 19.69 | 32.0 | 6.39 | none |
| moss-baseline r0 | cold-load | 194.6 | load 67.7, text encode 20.3, sampling 83.1 (50 steps), decode 2.4, tagging 18.6 | 6.00 / 6.16 | 8.02 | 6.41 / 0.08 | 10.9 | 28.3 | none |
| moss-baseline r1 | warm-from-ram | 98.7 | move 3.4, sampling 82.3, tagging 7.3 | 6.01 / 6.16 | 7.98 | 6.42 / 0.08 | 14.6 | 23.0 | none |

The reserve peak now includes tagging, which runs after generation. Post-job residency is
0.93–0.98 GiB allocated after Anima and MOSS (the registry keeps the last model) and
0.01–0.02 GiB after H3 (its pinned arena is released). H3's 19.7 GiB of shared GPU usage is its
explicit offload's pinned host memory, not a spill. Scratch-disk growth is 0.7–2.7 MB per job,
the output and database rows only.

What the comparisons say:

- Warm against cold, same settings, same backend: Anima's shipped path takes 36.2 s cold and
  10.5 s warm. H3 takes 292.5 s cold and 133.1 s warm; its text encode stays at 56 s warm,
  because the encoder is offloaded and comes back from RAM every job. MOSS takes 194.6 s cold
  and 98.7 s warm.
- Spatial VAE tiling costs no fidelity: untiled against tiled differs by 0.19 mean absolute
  pixel. Untiled decode reserves 2.9–3.2 GiB more and fills the card (9.9 GiB device peak),
  and Windows spilled it in both repeats. The same warm decode took 0.9 s here and 153.5 s in
  gpu7, so how badly the spill hurts varies from run to run.
- SageAttention against exact SDPA on H3: sampling is 1.59× faster cold (40.6 s against 64.6 s)
  and 1.63× faster warm (39.5 s against 64.2 s), at the same 4 steps. The clip differs by
  14.7 mean absolute pixel over 8 frames; against the H3 fidelity reference it differs by
  18.9.
- The H3 fidelity reference (turbo off, 20 steps, SDPA) samples in 284–290 s against the
  shipped 40 s, and fits the card (7.3 GiB device peak, no spill).
- The Anima fidelity reference (bf16, no step cache, SDPA, CFG on every step, tiling kept)
  samples in 48.7 s cold and 36.7 s warm, against 11.3 s and 6.1 s for the shipped path. It
  sits on the 10 GB edge: device peak 9.6–9.7 GiB. Windows' shared usage reached 0.20 and
  0.28 GiB here (suspected spill, both repeats) but stayed at 0.14 GiB in gpu7 (both
  passed). A spilled fidelity run is no reference, so gpu8's Anima candidates have
  `vs_fidelity: null`.
- Cold totals vary run to run with the OS file cache and torch.compile's cache: the Anima
  baseline's cold total was 46.8 s in gpu1, 322.9 s in gpu5, 166.6 s in gpu7 and 36.2 s in
  gpu8. Compare candidates by phase, cold with cold and warm with warm. The report pairs them
  and leaves times `null` without a matching repeat. Review round 3 found that gpu9's report,
  written by the older rule, held cold `h3-exact-attention` r0 to a warm baseline (time ratio
  2.536). The committed gpu8, gpu9 and gpu10 reports are regenerated by the current rule;
  `reported_by` names the code that wrote them.

### Recovery demonstrated without intervention

| Fault | Where | What happened |
| --- | --- | --- |
| OOM | `fault-oom`, gpu3, gpu5, gpu7, gpu8 | Allocator capped at 2 GiB: a real CUDA OOM (gpu8: 15.1 s and 11.7 s), a fresh backend for the second attempt, then the baseline restored and checked through `/settings` before the next case |
| Stalled job | `fault-stalled-service` | The expansion service accepted the connection and never answered. The job sat at 0 % until the 45 s watchdog cancelled it (gpu8: after 86.8 s and 79.8 s), twice, and the run moved on |
| Failed dependency | `fault-missing-service`, and gpu1's absent encoder | The job failed on the dependency (connection refused), was retried once and recorded; independent trials continued |
| Browser reload | `anima-fidelity` ×2 and `h3-baseline` ×2 (gpu8; screenshots in `results/20261117-gpu8-browser/`) | Chrome over CDP reloaded the app mid-job; the job chip came back from the server's queue (H3: #92 at 8 % before and after), and the result appeared in the gallery with no page errors |
| Runner killed | gpu1, gpu9 (job 112 at 46 %), gpu10 (job 126 at 27 %); during a browser check gpu20, gpu22; after it, before the attempt row, gpu23 | The resumed run reattached to the job in `state.json` instead of submitting it again; job IDs stay consecutive, and the kept backend and Vite are reused. A check the killed runner ran ends with it and is settled; a check that completed is kept |
| Slow backend | gpu6 (before the fix), gpu7 and gpu8 (after) | A backend that answers late under memory pressure is now waited for: gpu7 and gpu8 finished every H3 trial on the first attempt |
| Spill | `anima-vae-untiled` ×2, `anima-fidelity` ×2 (gpu8) | Recorded as a failed trial with its numbers kept; a spilled repeat is never a comparison reference |

### Consolidated blockers (for the user's decision; none was asked during the run)

- Hardware:
  - The NVIDIA "Prefer No Sysmem Fallback" policy is not in effect for
    `envs\ai-generation\python.exe`: over-full jobs spill silently rather than OOM. It is a
    per-program setting only the user can make.
  - Panorama's PIKA → H3 workflow names an NVFP4 encoder, which needs Blackwell.
  - H3 brings 64 GB of RAM down to 0.3 GiB free when it loads cold.
  - The Anima fidelity reference sits on the 10 GB edge: some runs spill, some do not.
  - Exact references (every approximation off) need more than 10 GB without an offloaded or
    CPU path: Anima's untiled decode; H3's and MOSS's weights, which exist here only as INT8.
- Missing implementations (each has its inventory or register task):
  - a setting that selects FirstBlockCache or TaylorSeer over MagCache;
  - TeaCache coefficients for Anima;
  - a CPU placement of Anima's encoder;
  - H3 head-group attention;
  - Spectrum (WanGP licence, and turbo leaves no step to forecast);
  - a sparse-attention kernel;
  - MOSS's er_sde sampler and window;
  - the official H3 checkpoint path;
  - Panorama Studio, MoGe 3 and CrossViewWarp;
  - the exact fidelity references: `impl-anima-exact-decode-10gb`, `impl-h3-bf16-reference`,
    `impl-moss-bf16-reference` (the bf16 MOSS and H3 weights are not here either).
- Missing packages or files:
  - `cache_dit` and `nunchaku`, and SVDQuant weights for Anima (none published);
  - `spas_sage_attn`;
  - MOSS's `qwen3.5_9b_w4a8_gptq` encoder;
  - the official `minimax_h3_fl2va_pruned_int8_convrot` checkpoint.
- Reproducibility: Panorama Stickers states ComfyUI `>=0.35.0`, a range with no pinned
  revision (`lock.json` `unresolved`).

### Limits

- The upstream workflows' fidelity references are frozen, but none can run here until those
  implementation tasks land. The fidelity references that ran are the studio's own workloads
  with their approximations off, except the ones they `retain` in the manifest: Anima keeps
  VAE tiling; H3 keeps INT8 weights and tiled decode. The exact ones are frozen and blocked.
- Two repeats per measured configuration, one cold and one warm: the numbers are
  observations, not distributions.
- The device peak and the per-process GPU counters are 1 Hz samples. The spill verdict is
  "suspected", from the rules above, not a driver report.
- The H3 encoder was fetched for the lab: the catalogue's pinned file, sha256 checked against
  `lock.json`.
