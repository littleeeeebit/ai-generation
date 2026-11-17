# Review research — F11, cycle 1

Draft research before the fix of review round 10 of PR #86, written 2026-11-18. It is not a verified fact or a shared rule: the review reads it with the fix.

## Problem

F11: a lab run must survive the runner being killed at any point, and a resumed run must reach the verdict and attempt count an uninterrupted run would have recorded from the same facts (R8). At d4320c0 the round-9 branch at tools/lab.py:1160 treats every TERMINAL status of a reattached browser-trial job with no completed browser.json as an interruption, `failed` and `cancelled` included. The backend's real failure (e.g. OutOfMemoryError → oom) is never classified. trial() excludes interrupted rows from `rows` (line 1203) and `continue`s at line 1236 without counting them, so the trial submits a new job past its `attempts` limit, and repeated restarts at that point loop with no bound.

Trigger: recurrence, rounds 2, 3, 9, 10.

- [P1] [P1] tools/lab.py:1160 — terminal job failures are discarded during browser recovery / when a reattached browser trial has no completed check and the backend reports `failed` or `cancelled` / retries exceed their bound and the structured result omits the real failure

## Failed fixes

- Round 2 (a8601eb → e01af65): made state.json writes atomic (write_atomic) and journal tails repairable (read_journal/repair_journal). That stopped torn files, but the checkpoint could still be valid and stale: a backend journaled after the last save_state() was lost. The fix covered unreadable files, not files behind the journal.
- Round 3 (→ 4795558 and later): reconcile() lets the journal decide which backend/vite the run owns at load. It covered process ownership only, and attempt-level evidence produced between checkpoint saves stayed unpersisted.
- Round 9 (→ 8d9ec4b/d4320c0): added completed_check() to read back a browser.json that finished before the attempt row. It also added the 'interrupted' branch at line 1160, keyed on `job.get('status') in TERMINAL`. That condition is broader than when browser evidence matters (line 1183 consults it only after status == 'done'), so a failed/cancelled job became an interruption. The interrupted row was made uncounted with no separate bound. The parametrized test (backend/tests/test_lab.py:1073) lists five cases but only job states done and running, so this is untested.
- Common pattern: every fix covered the one kill point and job state the reviewer named. None checked the general rule (resumed verdict == uninterrupted verdict for the same facts; every submitted job is bounded), so each patch left or created a neighbouring case.

## Sources

### S1 — Temporal Docs — Retry Policies

- URL: https://docs.temporal.io/encyclopedia/retry-policies
- Retrieved: 2026-11-18
- Locator: Maximum Attempts; Non-Retryable Errors
- Fragment: Maximum Attempts: "Specifies the maximum number of execution attempts that can be made in the presence of failures." A value of 1 means "a single execution attempt and no retries." "If this limit is exceeded, the execution fails without retrying again." Non-Retryable Errors "specify errors that shouldn't be retried"; "Errors are matched against the `type` field" of the Application Failure. (The page does not state whether timeouts count toward attempts, nor how the original error is reported after retries run out.)
- Applicability: tools/lab.py:1222 budget and 1236 `continue`: every submitted job is an execution attempt; classification by failure type (classify at 1174) applies whether or not the runner watched.
- Counterevidence: Temporal's attempts are scheduled by a server that persists each attempt before it runs; the lab learns about an attempt only from its own checkpoint, so 'counting every execution' needs the job id saved before observe, which line 1157 already does.
- Validation: A one-attempt trial never submits a second job across any number of restarts; a failed unwatched job is recorded with its classified reason.

### S2 — tools/lab.py — attempt() and trial()

- URL: tools/lab.py
- Retrieved: 2026-11-18
- Locator: lines 1160-1164, 1173-1175, 1183-1184, 1203, 1222, 1236-1237
- Fragment: 1160: `if case.get("browser") == "reload" and reattach is not None and not seen["browser"] and job.get("status") in TERMINAL:` → returns `{"interrupted": True, ...}`. 1173: `if job.get("status") != "done": row["reason"] = "cancelled" if ... else classify(job.get("error"))`. 1183: browser reason only after the done path. 1203: `rows = [r for r in done if not r.get("interrupted")]`. 1222: `while len(rows) < attempts ...`. 1236: `if row.get("interrupted"): continue`. TERMINAL = ("done", "failed", "cancelled") at line 57.
- Applicability: Shows that browser evidence matters only for 'done', that the interrupted branch overrides failed/cancelled classification, and that interrupted rows are outside the budget.
- Counterevidence: Line 1217 also writes uncounted interrupted rows for non-reattachable jobs, a sibling not in this finding's repro.
- Validation: After the fix, line 1160 tests == 'done' and interrupted rows count toward the budget.

### S3 — backend/tests/test_lab.py — resumed browser trial parametrization

- URL: backend/tests/test_lab.py
- Retrieved: 2026-11-18
- Locator: lines 1073-1146, test_a_resumed_browser_trial_is_decided_only_by_evidence_that_survived_the_restart
- Fragment: Cases: (passing check, done), (failing check, done), (no check, done), (another job's check, done), (no check, running). Case attempts default (2); repeats=1. Comment: "No check completed ... and the job ended unwatched: a reload can no longer be seen on it, so the trial runs again on a fresh job."
- Applicability: No case covers job_then failed or cancelled, or attempts=1, so the round-9 condition was never checked against them.
- Counterevidence: The stub http() turns a job 'done' once a check starts, so new cases need their own stub for terminal failure states.
- Validation: New cases for failed/cancelled × evidence fail at d4320c0 and pass after the fix.

### S4 — Lab 0 plan — lifecycle step 6

- URL: docs/plans/lab/0-overview.md
- Retrieved: 2026-11-18
- Locator: lines 143-170
- Fragment: "A reattached job that ended while no runner watched it, with no completed check, can no longer show a reload. That attempt is journaled as interrupted and the trial runs again on a fresh job; it is not a `browser` failure." Also: "Retries up to `attempts`" (line 139).
- Applicability: The plan's 'ended' has no qualifier, and the code copied that breadth. The plan has to say 'finished (done)' and state that interrupted attempts count toward `attempts`.
- Counterevidence: The plan intends a no-check 'done' job to re-run, which stays valid after the fix when budget remains.
- Validation: Plan text and test parametrization updated together.

## Claims

- C1 (source; S1): An attempt limit bounds executions, including the first; a failure whose type is non-retryable or that exhausts the limit ends without another execution.
- C2 (source; S2, S4): The round-9 interrupted branch fires for every terminal status, but in the uninterrupted path browser evidence affects the verdict only when the job is done; failed and cancelled are classified from the job's error.
- C3 (interpretation; S2, S3): The fixes failed because each one covered the reviewer's named kill point and job state, and the tests list only those cases (done and running), so the neighbouring terminal states were never checked.
- C4 (interpretation; S1, S2): Interrupted attempts should count toward `attempts`, since each one is a submitted job; when the budget runs out on interrupted rows alone the trial should finish with a non-retryable reason rather than submit again.
- C5 (interpretation; S2, S4): Narrowing line 1160 to status 'done' fixes the finding's 'failed' repro; a runner killed inside its own cancel() still turns a retryable stall/timeout into a non-retryable 'cancelled', and line 1217 has the same uncounted-interruption shape.

## Core theory

In Temporal's retry model, Maximum Attempts 'specifies the maximum number of execution attempts that can be made in the presence of failures'; a value of 1 means 'a single execution attempt and no retries', and 'if this limit is exceeded, the execution fails without retrying again.' Non-retryable errors are matched by failure type and not retried. The limit covers executions, not just executions that ended cleanly, and a failure's type decides retryability whoever observed it. The page does not say whether timeouts count toward attempts.

## Applicability

A lab attempt is an execution, a backend job submitted with POST /jobs. An attempt ended by runner loss is still an execution that used one of the trial's attempts, so it belongs in the budget at tools/lab.py:1222 (`while len(rows) < attempts`). The type of a job that failed while unobserved is still in GET /jobs/<id> ('error'), and classify() at line 1174 maps it exactly as it would have attended. Only a 'done' job loses anything from being unwatched (the reload check, line 1183), so only 'done' should become interrupted. Places: tools/lab.py:1160 (condition), 1199-1245 (budget counting and the empty-rows finish), backend/tests/test_lab.py:1073 (parametrization), docs/plans/lab/0-overview.md:167-170 (lifecycle text that now says 'ended' without qualification).

## Hypothesis

The resume path rules on attempts without a single invariant. Line 1160 replaces the normal verdict whenever the job is terminal and no check survived. The uninterrupted path uses browser evidence only for status 'done', so failed/cancelled must fall through to the classification at lines 1173-1175. Separately, interrupted attempts are outside the `attempts` budget, so nothing bounds how many jobs a trial submits across restarts. Fix: (1) narrow line 1160 to `job.get('status') == 'done'`; (2) count every submitted job (interrupted ones included) toward `attempts`, and when the budget runs out on interrupted rows alone, finish the trial with a non-retryable reason (e.g. 'interrupted', status unexecuted). This also avoids the IndexError trial() would hit at `rows[-1]` with an empty `rows`; (3) a test over the full product of job state {done, failed, cancelled, running} × leftover evidence {none, passing, failing, another job's} with attempts=1 and attempts=2.

## Counterevidence

- A 'cancelled' status seen on resume may come from the runner's own cancel() (observe → stall/timeout → DELETE) when the runner was killed between the DELETE and the attempt row. An uninterrupted run would have recorded the retryable 'stall'/'timeout', but falling through gives the non-retryable 'cancelled'. Narrowing to 'done' fixes the finding's 'failed' case and only moves the 'cancelled' case. Fully matching the uninterrupted verdict needs the verdict saved to state.json (current.ending) before the DELETE.
- Counting interrupted attempts toward `attempts` changes the existing case ('no check', 'done', …, submitted 1) only when attempts == 1. The test uses the default attempts=2, so it still holds. A one-attempt browser trial with an unwatched 'done' job would then end unexecuted instead of re-running, a behaviour change the plan has to state.
- The line-1217 path (backend gone, job not reattachable) also writes an uncounted interrupted row. If the backend crashed from OOM while the runner was stopped, that real crash is also recorded as an interruption. It is the same class of bug outside this finding's repro, and fixing only 1160 may draw the same finding there in a later round.

## Alternatives

- Keep the TERMINAL branch but classify first and only mark interrupted when the classified reason is None: same result as narrowing to 'done' with more code, so not first.
- A separate cap on interrupted attempts (e.g. max 2 per trial) instead of counting them against `attempts`: bounds the loop but adds a second limit with no matching rule in the plan. Temporal's model counts every execution, so one budget is simpler.
- Persist every verdict before any side effect (a 'pending' attempt row written to the journal, finalised later): the most general fix and it would also cover the cancel and line-1217 cases, but it changes the journal format that reports, the gpu runs and stale() read. It is better as a follow-up if the review raises the cancel boundary.

## Experiment

In backend/tests/test_lab.py, extend the parametrization at line 1073 (or add a sibling) with job_then in {failed with error "OutOfMemoryError('CUDA out of memory')", cancelled} × left in {no check, another job's check}, with case attempts=1. Expect: no POST /jobs (posts == []), no interrupted row, one counted row for job 41 with reason 'oom' (failed) or 'cancelled', final status 'failed', attempts 1. Against d4320c0 these must fail (a POST and an interrupted row appear), which confirms the cause. Add a loop test: attempts=1, job 41 'done' with no check, then a resumed job 42 that is also 'done' with no check on the next restart (simulate two restarts). Expect a single submission and a final non-retryable 'interrupted' finish, not a third job. Run the existing suite to confirm the five current cases still pass.

## Result

Observed in the round-10 fix (draft; not verified by review). The fix is the commit that adds
this text, on top of `ac890fd`:

- The experiment, widened to the full product the hypothesis named, is
  `test_a_resumed_browser_trial_reaches_the_verdict_an_uninterrupted_run_would_within_its_budget`.
  It covers job state at the resume {done, failed with an OOM error, cancelled, running} ×
  leftover evidence {none, passing, failing, another job's} × budget {1, 2}: 32 forms, running
  the real trial(), attempt() and observe() code against a scripted backend.
  - Against `d4320c0`'s `tools/lab.py`, 12 forms failed: failed, cancelled or done × no check or
    another job's check, at both budgets. The finding's form (failed, no check, budget 1) was
    journaled as interrupted and submitted a second job. The other 20 forms passed on both
    versions, because kept evidence and running jobs were already handled. The hypothesis held.
  - With the fix, all 32 pass. A failed job records `oom` and a cancelled one `cancelled`, with
    no interrupted row and no new job at budget 1. Only a finished job whose check was lost is
    interrupted.
- The loop experiment is `test_restarts_never_take_a_trial_past_its_attempt_budget`: an earlier
  attempt (interrupted or `oom`), then a second restart on job 42, which is either finished with
  its check lost or has a gone backend; budgets 2 and 3. All 6 forms failed at `d4320c0` and
  pass now. At budget 2, no third job is submitted, and the trial ends `unexecuted
  (interrupted)`, or `failed (oom)` when an observed attempt exists.
- Counterevidence 1, the cancel boundary, was fixed rather than left open. The watchdog's
  verdict is saved to `state.json` before the DELETE, and a resume records that verdict and
  sends the cancel again. `test_a_runner_stopped_while_cancelling_a_stalled_job_leaves_the_stall_as_the_verdict`
  covers stall and timeout, with the job cancelled or still running: all 6 forms failed at
  `d4320c0` and pass now. The observe stall test now reads the checkpoint on disk at the
  moment of the cancel and finds `ending: stall` there.
- Counterevidence 3, line 1217 (the job cannot be reattached), now writes a counted
  `interrupted` row; the `backend gone` forms above hold it. `retryable("interrupted")` lets a
  remaining attempt run, and `final_status("interrupted")` is `unexecuted`.
- Superseded: `test_a_resumed_run_counts_finished_attempts_and_notes_the_interrupted_one`
  asserted the unbounded behaviour (a budget-2 trial with an `oom` and an interrupted attempt
  submitting a third job) and was removed. `test_resume_keeps_the_saved_job_of_a_live_backend_unless_the_backend_denies_it[404-False]`
  now expects the fresh job to be attempt 2.
- `backend/tests/test_lab.py` at the fix: 175 passed. The 9 failures are the run-evidence tests,
  which read the gpu24–gpu27 reports that only the live reruns on this code produce.
- Live, at `67cc350` (the fix `28554b5` plus evidence commits), on the RTX 3080:
  - gpu24 to gpu26 repeated the focused set, the kill during a browser check and the kill after
    it, as expected.
  - gpu27 killed the runner once `state.json` held `ending: stall` for job 214, before any
    attempt row. The resume recorded attempt 1 as `stall` (`reattached`), although the backend
    then reported the job `failed`; the row does not keep that error. It ran attempt 2
    (`stall`) and ended `timed-out`, with two jobs for a two-attempt budget.
  - With every report present, `backend/tests/test_lab.py` passes in full (184), including
    `test_the_runner_killed_while_cancelling_a_stalled_job_kept_the_stall_and_its_budget`.
- Not reproduced live: a reattached browser trial whose job failed. No case in the frozen
  manifest fails a browser-checked job, so the finding's own form is held only by the offline
  table above.

## Unresolved limits

No shell, so neither the failing nor the fixed tests were run. Whether the backend itself ever marks jobs 'cancelled' without the runner (e.g. on shutdown) was not checked; that changes how often the cancel case occurs. Whether the reviewer accepts the cancel boundary staying open (counterevidence 1) or wants the verdict persisted before DELETE is unknown. Temporal's retry page does not say whether timeouts count toward Maximum Attempts, so the analogy rests on its definition of attempts as executions.
