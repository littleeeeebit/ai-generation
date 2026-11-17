# Review research — F9, cycle 1

Draft research before the fix of review round 7 of PR #86, written 2026-11-17. It is not a verified fact or a shared rule: the review reads it with the fix.

## Problem

F9: the review requires inspectable API, browser, native-host (Windows/GPU) and focused offline receipts tied to the reviewed head, or to a source tree verified equivalent to it, including representative cold/warm performance. The invariant: every runtime claim in the lab plan's Outcome must rest on an execution whose recorded code identity equals the code at the reviewed HEAD. At 2e4ae1b the plan's primary record is gpu8 at 2f4f468, the resume runs are at 962df79 and d569d0a, and the runner and timing code changed after all of them, so no lab runtime receipt matches HEAD.

Trigger: recurrence, rounds 1, 5, 6, 7.

- [P1] [P1] docs/plans/lab/0-overview.md:194 — the required lab runtime evidence belongs to earlier implementations / when reviewing head `2e4ae1b` / API, browser, desktop and representative performance behavior remain unverified

## Failed fixes

- Round 1 fix (9f7b072..a8601eb): added the source/host/lock receipts, then ran gpu8 at 2f4f468 with browser screenshots and a 101-test receipt. It held only until the next code commit. The fixes for review rounds 2 and 3 (962df79 resume and checkpoints, d569d0a warmth job count, 4795558 journal reconciliation and warmth-matched timing references) changed tools/lab.py and the backend tree after gpu8, yet the plan still names gpu8 'the record'.
- gpu9/gpu10 (962df79, d569d0a) re-ran live, but gpu10 ran only --only h3-baseline. The last runner change (4795558) was never run live: it has only regenerated reports (reported_by 4795558) and the offline receipt tests-4795558.txt (148 passed). That is unit tests plus an offline report rewrite, not API/browser/GPU execution at that code.
- Round 5 fix (c3997764): added head-checks/ records so the ededfb7 clothing packet can be reused at later heads. It addressed the clothing evidence only. Nothing equivalent exists for the lab reports.
- Round 6 fix (4a4ae37, d1e7f8c): made the clothing head-check require every parametrized variant and recorded a check at 4a4ae37. Again clothing only. At round 7 the reviewer returned to the lab evidence, which had no current-head execution and no reuse gate. Each round fixed the evidence set that round happened to name, while the finding's scope (API, browser, native host, performance) covers the lab too.

## Sources

### S1 — SLSA Provenance v1.0

- URL: https://slsa.dev/spec/v1.0/provenance
- Retrieved: 2026-11-17
- Locator: Build model / BuildDefinition: resolvedDependencies
- Fragment: Provenance is "an attestation that a particular build platform produced a set of software artifacts through execution of the buildDefinition." resolvedDependencies: "Unordered collection of artifacts needed at build time. Completeness is best effort, at least through SLSA Build L3." Externally controlled parameters "MUST be included in the provenance and MUST be verified downstream." "Consumers SHOULD have an expectation of what 'good' looks like." (The page is marked Retired; v1.2 is current.)
- Applicability: A lab report is provenance for one execution over specific code trees. It supports HEAD only when its recorded trees match HEAD's, which a test can check.
- Counterevidence: SLSA concerns build artifacts, not test or performance runs. Dependency completeness is best effort, and the page is a retired version.
- Validation: A test that compares report.source.code to HEAD's trees and refuses on mismatch.

### S2 — Lab 0 plan — Outcome

- URL: docs/plans/lab/0-overview.md
- Retrieved: 2026-11-17
- Locator: lines 192-212, 239-258
- Fragment: The record is run 20261117-gpu8 ... Source: commit 2f4f468 ... gpu10, --only h3-baseline at commit d569d0a ... The other 30 trials are not yet run, by --only.
- Applicability: The plan's claimed record predates three runner commits; the newest live run covers one case.
- Counterevidence: It also records gpu9/gpu10 as resume evidence, which partly covers later code.
- Validation: The Outcome names a run whose source trees equal HEAD's.

### S3 — gpu10 report source and reported_by

- URL: docs/lab/results/20261117-gpu10.json
- Retrieved: 2026-11-17
- Locator: lines 382-394, 495-507
- Fragment: source.head d569d0a, backend aaf529a, tools 2e27389; reported_by.head 4795558, backend 4e09491, tools 44c1b7b; dirty [] in both.
- Applicability: Shows the code that wrote the reports differs from the code that ran them: the measured runner is not the reporting runner.
- Counterevidence: The backend difference may be tests only; not checked.
- Validation: git rev-parse comparison in the experiment.

### S4 — Focused tests at 4795558

- URL: docs/lab/results/tests-4795558.txt
- Retrieved: 2026-11-17
- Locator: header lines 1-13; '148 passed'
- Fragment: Focused tests at the code that wrote the regenerated gpu8, gpu9 and gpu10 reports (their reported_by). HEAD 4795558 ... 148 passed in 43.42s
- Applicability: The only evidence for 4795558's runner is offline unit tests; no live API/browser/GPU run.
- Counterevidence: Unit tests do cover resume, warmth and checkpoint logic with fakes.
- Validation: A live focused run at the frozen runtime code.

### S5 — Registered comic wardrobe verification

- URL: docs/verification/clothing-local-contract.md
- Retrieved: 2026-11-17
- Locator: Retained execution results; 'Reuse at a later commit also needs an inspectable machine result'
- Fragment: The shared assertion refuses reuse when any recorded input differs or is missing at HEAD. A future runtime change therefore requires fresh evidence ... Committing an emitted receipt would itself create another head.
- Applicability: The rounds 5-6 fixes built this gate for clothing only; the lab has no counterpart, and the same 'receipt creates another head' trap applies.
- Counterevidence: Its pattern of comparing runtime-input ids at HEAD is reusable for the lab once a matching run exists.
- Validation: The lab test mirrors its tree comparison.

### S6 — tools/lab.py source()

- URL: tools/lab.py
- Retrieved: 2026-11-17
- Locator: lines 740-747
- Fragment: CODE = ("backend", "tools", "frontend/src", ...) ... "The revision a run measures: HEAD, the tree of each code path (equal trees are equal code, whatever the commit), and any uncommitted change under them."
- Applicability: Whole backend and tools trees include tests and clothing verifiers, so unrelated commits change the lab identity; docs/lab/results is outside CODE, so results commits do not.
- Counterevidence: none given
- Validation: Tree equality test at HEAD.

### S7 — Branch reflog

- URL: .git/logs/refs/heads/build-autonomous-10gb-optimization-lab
- Retrieved: 2026-11-17
- Locator: entries 16-29
- Fragment: 2f4f468 Record the GPU in the lab run's host receipt; 962df79 Keep lab resumes on one source...; d569d0a Checkpoint the lab backend's job count...; 4795558 Reconcile the lab checkpoint with its journal; compare times only at matching warmth; ... c3997764 Require a recorded current-head check before reusing the clothing packet; 4a4ae37 Require every parametrized variant in a clothing head check
- Applicability: Shows the order: the runner kept changing after gpu8, and every fix after round 5 targeted clothing only.
- Counterevidence: Commit messages do not prove which paths changed.
- Validation: git diff --stat d569d0a..HEAD -- tools backend.

## Claims

- C1 (source; S1): A run's record is evidence only for the inputs it records; consumers must compare those inputs with what they verify.
- C2 (source; S2, S3): The plan's primary lab record (gpu8) and the resume runs were measured on code older than the reviewed head.
- C3 (interpretation; S3, S4, S7): The final runner code at 4795558 has never been executed live; only offline tests and report regeneration ran on it.
- C4 (interpretation; S5, S7): The rounds 5-6 fixes hardened only the clothing reuse gate, leaving the lab evidence without a current-head check, so F9 returned on the lab at round 7.
- C5 (interpretation; S6): Because the lab's code identity covers the whole backend and tools trees but not docs/lab/results, a focused run at frozen code followed by results-only commits stays bound to HEAD, while any later test or verifier edit invalidates it.

## Core theory

Provenance or attestation describes one execution of one specific set of resolved inputs. A record is evidence for an artifact only when its recorded inputs match what is being verified, and consumers must check those recorded inputs against their expectation instead of trusting a label. The lab's own source() follows this: equal trees are equal code, whatever the commit. The converse follows: unequal trees are different code, so the earlier run says nothing about them.

## Applicability

tools/lab.py:740-747 records HEAD plus the git tree of backend, tools and frontend/* in each report's source. gpu8/gpu9/gpu10 recorded tools trees ea975c3, b89194b and 2e27389. The reports were written by 44c1b7b (4795558), and the reviewed HEAD descends from that via clothing-only commits. docs/lab/results is outside CODE, so committing results after a run does not change the code identity. A current-head lab receipt is therefore achievable: freeze the runtime code, run a focused live lab run, commit only results and docs after it, and add a test asserting report.source.code equals HEAD's trees for CODE with dirty == []. Fixing the plan (0-overview.md:192-212) to name that run as current-head evidence, with gpu8 kept as full-programme history, closes the round-7 reading.

## Hypothesis

The lab has no mechanism that ties its runtime receipts to HEAD, and its final runner code (tools tree 44c1b7b at 4795558, with backend 4e09491) has never executed live. Later commits that touch backend/ (tests) or tools/ (clothing verifiers) also change the lab's whole-tree code identity, because CODE hashes the whole backend and tools trees. So every evidence-producing fix was overtaken by a later code commit, and the clothing reuse gate never covered the lab.

## Counterevidence

- Without a shell I could not run git rev-parse on HEAD:tools and HEAD:backend. If clothing-fix commits changed nothing under tools/backend, HEAD's trees would equal 4795558's, and the gap would be 'never run live at 4795558' only, not 'changed again after'. The fix is the same either way.
- The reviewer also cites 'no registered execution catalog'. They may want a server-runnable lab flow in verification.json rather than any owner-run receipt. Round 1 said this gap is separate from the application-owned final gate, which suggests owner receipts are acceptable if inspectable.
- GPU outcomes vary run to run (anima-fidelity spilled in gpu8, passed in gpu9; untiled decode took 0.9 s here and 153.5 s in gpu7). A fresh focused run may disagree with gpu8, and expected-versus-observed assertions must tolerate that by phase and warmth, not by exact totals.

## Alternatives

- Extend the clothing-style head-check reuse gate to the lab reports: refused, because the runner's trees really differ from every measured run's, so no identity comparison can authorize reuse; a fresh run is needed first.
- Re-run the full 32-trial programme at HEAD: works but costs about 50 min of GPU per round. Round 7 explicitly says the full suite need not be rerun; a focused run (anima-baseline and h3-baseline cold+warm, one browser reload, one killed-runner resume) covers API, browser, native-host and performance.
- Narrow CODE to runtime paths (exclude backend/tests, tools/verify_*): reduces false invalidation from test-only commits. It is worth doing, but it changes what source means for gpu8-gpu10 and does not by itself supply a current-head execution.
- Register the lab focused run in verification.json so the server can execute it: addresses 'no registered execution catalog', but needs a GPU host on the server side; second step, not first.

## Experiment

1) git rev-parse HEAD:tools HEAD:backend HEAD:frontend/src and compare with gpu10.json source.code (aaf529a/2e27389) and reported_by (4e09491/44c1b7b). Expect tools to differ from 2e27389, which confirms the runner at HEAD never ran live. 2) With the runtime code frozen and a clean tree, run `python tools/lab.py run --run 20261117-gpu11 --only anima-baseline,h3-baseline`, kill the runner mid-H3 job once, resume with the same ID, then run `report`. Check that source.code equals HEAD's trees after the results commit, the browser receipts exist, the processes are recorded stopped, and the warm/cold phase numbers are compared against gpu8's same trial ids with stated expectations (e.g. warm total < cold total, no spill, job ids consecutive across the resume). 3) Add a test that loads the named current-head report and asserts its source.code equals git trees at HEAD for CODE, and that it fails after a dummy edit under tools/ in a disposable repo.

## Result

Observed in the round-7 fix (draft; not verified by review):

- Experiment 1: at `2e4ae1b`, `HEAD:tools` was `44c1b7b`, equal to 4795558's runner tree. It
  differed from every measured run: gpu8 `ea975c3`, gpu9 `b89194b`, gpu10 `2e27389`. `backend`
  differed from 4795558 (`4e09491`) only in the clothing test file. The hypothesis held: the final
  runner had never run live.
- Experiment 2: done in several steps.
  - gpu11 at `678c61c` exposed a defect in the lab's browser check: one rejected API read under
    0.14 GiB of free RAM failed the check. `tools/lab_api.mjs` fixed it; the test is
    `test_the_browser_check_reads_through_unanswered_requests_only_within_the_stall_window`.
  - gpu13 and gpu14 at `64afe3d` met the expectations, but the run tests' trial lookup failed on
    `not yet run` rows. Fixing it changed the backend tree.
  - gpu15 (focused) and gpu16 (killed with job 160 at 27 % and resumed) at `8f801d2` met every
    expectation in `backend/tests/test_lab.py`:
    - statuses as expected;
    - warm totals below cold;
    - no spill;
    - browser reload ok;
    - sampling 0.99–1.06× gpu8's, at the same warmth;
    - reserve peaks within 0.02 GiB;
    - r0 reattached and r1 the next job;
    - all started processes stopped.
- Experiment 3: `test_the_current_runs_measured_the_checked_out_code` compares each report's code
  trees with the checkout's. The tables refuse every one of the seven code paths after an edit in a
  disposable repository, a missing path, and an uncommitted or unrecorded change, and accept a later
  documents-only commit: `test_a_run_is_stale_after_any_code_path_changes`,
  `test_a_run_is_stale_when_its_record_cannot_vouch_for_the_code` and
  `test_a_run_stays_current_after_results_and_documents_are_committed`.
- Two corrections to the plan:
  - Moving the backend port (another session held 8765) and adding the API reader changed `tools`,
    which is also a runtime input of the clothing packet. That packet was rerun twice and is now
    `d7ebf2f`, named by `docs/verification/evidence/clothing/CURRENT`.
  - `stale()` was first added to `tools/lab.py` and moved into the test module, so a test helper
    would not change the measured runner.

## Unresolved limits

The tree identities at HEAD and whether the clothing commits touched tools/backend runtime files are unverified (no shell). Whether the reviewer accepts owner-run GPU receipts without server certification is unknown. GPU timings are nondeterministic, so before/after performance can be asserted only by phase and warmth class, not exact numbers. The SLSA page fetched is a retired v1.0 version.
