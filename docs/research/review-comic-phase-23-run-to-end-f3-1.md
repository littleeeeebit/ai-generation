# Review research — F3, cycle 1

Draft research before the fix of review round 2 of PR #46, written 2026-10-28. It is not a verified fact or a shared rule: the review reads it with the fix.

## Problem

Once the beats exist, every later stage of an episode run must use the situation input the current beats were written from: same page count, provider and model. The run also keeps its own copy of the input, made at Start (run["input"]). runner._input prefers that copy when it builds the page-split and panel-script inputs. So after the beats are regenerated with a different input (for example 'Generate again' at the beats gate with four pages), Continue or Resume generates a one-page split with the old provider and model. Meanwhile the preflight and the Script editor show the new four-page input.

Trigger: repeat, rounds 1, 2.

- [P1] [P1] backend/studio/comic/runner.py:907 — Resume uses obsolete situation input after beats are regenerated

## Failed fixes

- 53a10ab (round 1): preflight() gained a blocking check (runner.py:289-292). When a Start request supplies an input and beats exist, _same_input compares it with _script_input(ep, None), the latest beats run's input, and the Start is refused if they differ. Tested only on Start (test_a_changed_situation_is_refused_once_beats_exist). It did not hold because it is a one-time check at the entry, while the input is used later in _input (runner.py:905-916), which still reads run["input"] first. Runner.resume (runner.py:469-494) re-runs neither preflight() nor _same_input. Any beats regeneration after Start (at the gate, during a pause, after an interruption) therefore makes the run's copy differ from the input the beats were written from, and nothing reconciles the two.

## Sources

### S1 — CWE-367: Time-of-check Time-of-use (TOCTOU) Race Condition

- URL: https://cwe.mitre.org/data/definitions/367.html
- Retrieved: 2026-10-28
- Locator: Description; Potential Mitigations (Implementation)
- Fragment: "The product checks the state of a resource before using that resource, but the resource's state can change between the check and the use in a way that invalidates the results of the check." Mitigation: "The most basic advice for TOCTOU vulnerabilities is to not perform a check before the use." It "does not resolve the underlying issue of the execution of a function on a resource" and only helps "limit the false sense of security given by the check." Where operations cannot be atomic: "try to limit the amount of time (CPU cycles) between the check and use of the resource", which "will not fix the problem". "Recheck the resource after the use call to verify that the action was taken appropriately." "Ensure that locking occurs before the check, as opposed to afterwards", so that "the resource, as checked, is the same as it is when in use."
- Applicability: The check is the Start preflight's _same_input (runner.py:289); the use is Runner._input at each pages/panels pass (runner.py:905-916), possibly after a gate pause. The beats input in between changes through service.start_script.
- Counterevidence: CWE-367 is about security races between processes. Here the 'race' is a user action during a pause, with no attacker. The pattern (a check made earlier than the use, invalidated in between) applies, the security framing does not. Its mitigations are about narrowing or removing the check-use gap, not about duplicated stored data.
- Validation: With the fix, _input reads the beats input when each stage needs it, so no Start-time check is involved. The experiment's gate regeneration then shows the split built from the regenerated input.

### S2 — You Probably Don't Need Derived State (React blog, 2018-06-07)

- URL: https://legacy.reactjs.org/blog/2018/06/07/you-probably-dont-need-derived-state.html
- Retrieved: 2026-10-28
- Locator: sections on anti-patterns and 'What about memoization' / preferred solutions
- Fragment: "it is a bad idea to unconditionally copy props to state"; "Doing so will cause state updates to be lost." "pick a single component that owns it as the source of truth, and avoid duplicating it in other components." "The most common mistake with derived state is mixing these two" (controlled and uncontrolled). Exceptions: "In real world applications, components often contain a mix of controlled and uncontrolled behaviors. This is okay!" as long as "each value has a clear source of truth"; a copy may be reset when a specific source value (e.g. an ID) changes, using a key.
- Applicability: run["input"] is a copy of the episode's beats input made at Start (runner.py:410). When the beats are regenerated the copy is not updated (the 'lost update'), and _input prefers it. The fix gives the beats run behind the current beats document sole ownership of page_count/provider/model once beats exist. The run's copy keeps only an 'uncontrolled' role: the seed for generating beats when there are none.
- Counterevidence: The post is about React component state, not persisted job records. A run record may legitimately keep its request as an audit copy. The principle only argues against *reading* that copy as the live value.
- Validation: After the fix, grep for reads of run["input"] in runner.py: only the beats-generation path may remain. The experiment shows the split following the regenerated beats.

### S3 — backend/studio/comic/runner.py (preflight, Runner.resume, Runner._input)

- URL: backend/studio/comic/runner.py
- Retrieved: 2026-10-28
- Locator: lines 255-292 (_script_input, _same_input, preflight check), 406-418 (_new), 469-494 (resume), 884-916 (_script, _input)
- Fragment: _input: `beats = _script_input(ep, run["input"])` — `_script_input` returns `given` when it is not None, "else the latest beats run's". resume docstring: "resume a stopped, cancelled or interrupted one from the document as it is now: every stage is planned again, so only missing or stale work is submitted". resume() calls neither preflight() nor _same_input.
- Applicability: Shows that the frozen copy wins in _input and that Resume has no reconciliation. The docstring states the intended behaviour (the document as it is now), which the copy contradicts.
- Counterevidence: none given
- Validation: The experiment's first case fails before the change and passes after it.

### S4 — backend/studio/comic/service.py (start_script, complete_script)

- URL: backend/studio/comic/service.py
- Retrieved: 2026-10-28
- Locator: lines 2537-2549 and 2562-2572
- Fragment: start_script stores the run with `"input": inp.model_dump()` and sets `st["script"][stage] = {**_stage(st, stage), "run_id": run_id}` when the job is submitted. complete_script replaces the document only when the run is still the stage's run_id, its snapshot hash matches, and the document base is unchanged; otherwise the run goes 'stale'.
- Applicability: The stage's run_id moves to a new beats run when it is submitted, not when it succeeds. 'The input the current beats were written from' therefore has to be the run whose result hash equals the current beats doc hash (as script_todo does at runner.py:114), not just the latest run_id.
- Counterevidence: If regenerations rarely fail, the simpler 'latest beats run' would usually be right. The failing case is still reachable.
- Validation: The experiment's second case (failed regeneration keeps page_count 1).

### S5 — frontend/src/comic/ScriptEditor.tsx and RunPanel.tsx

- URL: frontend/src/comic/ScriptEditor.tsx
- Retrieved: 2026-10-28
- Locator: ScriptEditor.tsx:422-425, 646-648; RunPanel.tsx:54
- Fragment: Pages form default: `page_count: s.beats_run?.input.page_count ?? episode.pages.length, provider: s.beats_run?.input.provider ?? 'gemini', model: s.beats_run?.input.model ?? null`. RunPanel: `const input = beatsDraft ?? episode.script.beats_run?.input ?? null`.
- Applicability: The manual Script path and the Run view already treat the episode's beats run input as the owner of page_count/provider/model. Only the runner reads its own copy, so the fix aligns the runner with the rest of the app.
- Counterevidence: These are defaults for a form the user can override, not enforcement.
- Validation: After the fix, the Run view's preflight counts and the generated split agree in the gate-regeneration scenario.

## Claims

- C1 (source; S1): A check whose result can be invalidated between check and use does not protect the use; the basic remedy is to act on the state at use time rather than rely on an earlier check.
- C2 (interpretation; S1, S3): The round-1 fix is such an earlier check: _same_input runs only in the Start preflight, while _input uses the frozen run["input"] at every later stage and Resume re-checks nothing, so a beats regeneration after Start invalidates it.
- C3 (source; S2): Copying a value into a second store and reading the copy as the live value loses updates; each value should have one owner.
- C4 (interpretation; S3, S5, S2): Once beats exist, the input their current document was written from should be the only source of page_count/provider/model for the split and panel script. Runner._input is the single place to enforce this, covering Start, Resume, Continue and interrupted runs, and it matches resume's 'from the document as it is now' and the Script editor's defaults.
- C5 (interpretation; S4): The beats stage's run_id points at the newest submitted beats run, even if it failed or is still running, so the source input must be the run whose result is the current beats document, not merely the latest run.

## Core theory

Time-of-check/time-of-use (CWE-367): the product checks a resource's state before using it, the state changes between check and use, and the check's result no longer holds. MITRE's first mitigation is to not perform a check before the use, i.e. to act on the resource as it is at the time of use. Second, the single-source-of-truth principle (React team, 'You Probably Don't Need Derived State'): each value should have one owner, and copying it elsewhere loses updates. 'it is a bad idea to unconditionally copy props to state'; the post allows overriding a copy only when the source changes, as long as each value has a clear source of truth.

## Applicability

The check happens in preflight() at Start (runner.py:289). The use happens in Runner._input (runner.py:905-916), called from Runner._script (runner.py:891) for every pages/panels pass, possibly after a pause at the beats gate. The state in between is st['script']['beats'].run_id and that run's input, which service.start_script rewrites on every beats generation (service.py:2540-2547). The run's copy, run["input"], set in _new (runner.py:410), is a second store of the same value and is never updated. The rest of the app already treats the episode's beats run as the owner: preflight with no input (_script_input(ep, None)), RunPanel.tsx:54, and ScriptEditor.tsx:422-425, whose manual pages form takes page_count, provider and model from beats_run.input. Only the runner reads its own copy. The fix belongs in _input (one function, every route goes through it). Make run["input"] the fallback used only when beats are still empty (stage == 'beats', or no beats run).

## Hypothesis

The situation input is stored in two places: the orchestration's run["input"], frozen at Start, and the beats run behind the current beats document. Downstream input is built from the frozen copy, while the round-1 fix only checked that the two copies were equal at Start. The cause is the duplicated input plus a check made earlier than the use, not a missing guard on one route. Make runner._input build the pages/panels input (page_count, provider, model) from the input the current beats document was written from. Use run["input"] only to generate beats when none exist. Every path (Start, Resume, Continue, interrupted runs, regeneration while the run is running) then follows the episode's beats without any per-route check.

## Counterevidence

- The 'latest beats run' (_script_input(ep, None)) is not exactly 'the run the current beats were written from'. start_script sets st['script']['beats'].run_id when the job is submitted (service.py:2547), so a failed, cancelled, stale or still-running regeneration points run_id at an input that did not produce the shown beats. Reading the latest run naively would turn a four-page request that failed into a four-page split of one-page beats. The source run has to be chosen by result hash, as script_todo already does for pages/panels at runner.py:114.
- Beats written or edited by hand have no generating run. Their 'written-from' input is then the last generation's, or none. Falling back to run["input"] there is a judgement call, not something a source settles.
- One could argue that a run should keep executing exactly the request the user started, so the frozen copy is intended. But Runner.resume's docstring says it works 'from the document as it is now', and the beats gate exists so the user can change the beats before Continue. That supports following the document.

## Alternatives

- Refuse on Resume or Continue when not _same_input(run['input'], current beats input): closes the bug with a small diff, but it refuses the gate workflow itself (regenerate at the gate, then Continue) and leaves the duplicated copy in place for the next path that reads it. Keep it only as a fallback if reconciling turns out to be ambiguous (hand-written beats).
- On Resume, overwrite run['input'] with the current beats input: also reconciles, but it repairs one entry point and misses a regeneration while the run is running between _script passes. The copy remains a second store to keep in sync.
- Run the full preflight() in resume(): useful separately (Resume also skips the key, pipeline and disk checks), but preflight() is called without an input on Resume, so it cannot detect the divergence. It is a different gap, not this cause.

## Experiment

Add a backend test next to test_a_changed_situation_is_refused_once_beats_exist. (1) Episode with page_count 1; start(mode='review'); settle at the beats gate. (2) POST the beats generation with page_count 4 and another provider/model (queued answer for four pages); wait until beats_status is review. (3) Resume (Continue). Assert that the stored pages run's input has page_count 4 and the new provider/model, and that the generated split has 4 pages. Before the fix this fails with page_count 1. Second case: the regeneration at step 2 fails. The beats document stays the one-page version, and the pages run must keep page_count 1. This separates 'latest beats run' from 'run that wrote the current beats'. Third case: a plain Start/Resume with no regeneration still produces the original input, so there is no regression.

## Result

Observed (draft, not verified beyond these tests), in the round 2 fix commit "fix: comic phase 23 — review round 2: …", which also carries this page. The experiment is `backend/tests/test_comic_runner.py::test_the_split_follows_the_input_the_current_beats_were_written_from`, parametrized as `written` and `failed`. On the round-1 runner (a HEAD worktree at cfcf3a7 with the new test), `[written]` failed: the run stopped instead of pausing at the page split. Gemini was asked with the run's original model, `gemini-3.5-flash-lite`, not the regeneration's `gemini-3.1-flash-lite`, and the split was refused: "gave no valid page split after one repair". `[failed]` passed there too, because the old copy matches the unchanged beats. With the fix, `_script_input` reads, once beats exist, the input of the beats run whose result is the current beats (`_written_from`; for beats edited by hand, the newest run that wrote any). Start's preflight compares a given input with that same input. Both cases pass: the split run's input has 4 pages and the new model, and the split has 4 pages. After a failed regeneration it keeps 1 page and the original model. The plain review run (`test_review_mode_pauses_at_each_gate_and_continue_takes_the_edit`) and the whole file still pass (25 passed). The limits named below (a regeneration still running when Continue is pressed, hand-written beats with no generating run) were not exercised.

## Unresolved limits

The beats a run continues from may be regenerated while the run is paused and the regeneration is still running. Continue would accept the shown beats, and complete_script could replace them afterwards (service.py:2563-2572), making the pages stale. That interaction is not settled here. Which input counts for beats edited by hand is a policy choice. Neither source covers this domain directly: they give the general principles (use-time state, one owner), and their application here is my reading. Resume also skips the other preflight checks (keys, pipelines, disk); that may deserve its own finding.
