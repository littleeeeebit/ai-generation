# Review research — F2, cycle 1

Draft research before the fix of review round 8 of PR #60, written 2026-10-31. It is not a verified fact or a shared rule: the review reads it with the fix.

## Problem

The merge gate runs the full backend suite. A test that waits for a job, run or export fails when that work takes longer than its fixed wall-clock ceiling, which happens when the machine is loaded. The invariant: a test should fail only when the behaviour is wrong (the job never reaches the state, or reaches the wrong one), never because the machine was slower on that run. The reviewer's exact wording is not stored in the repository; this reading comes from the branch history. After 'Refresh wiki and architecture before merge' (c732fa3), the next two commits are 'Comic choice test waits longer for its job under load' (b6f6441) and 'Comic runner test waits longer for a run to settle under load' (e065092).

Trigger: backstop, rounds 8.

- [P1] [P1] backend/tests/test_comic_runner.py:180 — The new timeout repair lacks current-head focused verification

## Failed fixes

- b6f6441 raised one call: test_comic_choice.asked now waits timeout=60 instead of conftest.wait_for's default 10 ('a retried run under a loaded full suite'). That fixed only the test that failed on that run. Every other wait_for call (about 135 across 26 test files, most on the default 10 s) keeps its old ceiling.
- e065092 raised the runner tests' own settle() helper to timeout=300 ('the 16-page run to export takes about 95 s alone on this machine, longer under the full suite'). Again one helper. conftest.wait_for (10 s), test_comic.wait_export (30 s), test_comic.wait_for_asset (500 x 0.02 s, about 10 s), the deadline at test_comic.py:328 (10 s) and about 76 other literal deadlines and timeouts are unchanged. Each fix moved the one ceiling the last failure showed. The next loaded run hits whichever ceiling is now closest to its test's real duration, so the finding returns under another test's name.

## Sources

### S1 — Eradicating Non-Determinism in Tests (Martin Fowler)

- URL: https://martinfowler.com/articles/nonDeterminism.html
- Retrieved: 2026-10-31
- Locator: section 'Asynchronous Behavior' and its footnotes 8 and 9
- Fragment: "The second option is to poll on the answer." "you can set the pollingInterval to a pretty small value" "This means you can set the waitLimit very high, which minimizes the chance of hitting it" "The time values, in particular the waitLimit, should never be literal values." "Make sure you use a clear exception class that indicates this is a test timeout that's failing." Footnote: "you'll still need a timeout in case you never get a reply ... Fortunately you can set that timeout to be pretty high, which minimizes the chances of that biting you." Footnote: "You may want to consider aborting the whole test suite if you reach the wait limit." Also: "however long you sleep, sometimes it won't be enough."
- Applicability: conftest.wait_for and the other helpers already poll every 0.02 s; what breaks Fowler's advice is the literal, low wait limit repeated at each call site.
- Counterevidence: Fowler writes about asynchronous tests in general, not this suite. A high limit still needs the suite-abort caveat so a real hang doesn't stall the loop.
- Validation: With one high PATIENCE constant in place, the loaded-machine run passes, and the idle run's per-test durations are unchanged.

### S2 — An Empirical Analysis of Flaky Tests (Luo, Hariri, Eloussi, Marinov, FSE 2014)

- URL: https://huang.isis.vanderbilt.edu/cs8395/paper/flakytest.pdf
- Retrieved: 2026-10-31
- Locator: findings on Async Wait (F.4, I.4, F.8), via search-result summary; the PDF text could not be parsed
- Fragment: Async Wait is one of the top three flaky-test categories. About a third of Async Wait flaky tests use simple time delays to enforce ordering, and many of them can be made to fail just by changing those delay values. Most are fixed with waitFor-style condition waits (54%). The paper also says developers need to investigate root causes rather than apply one generic fix.
- Applicability: The failing waits are Async Wait cases: a test thread waiting for a background job thread. Each round's fix changed only the delay value.
- Counterevidence: Read through a search summary, not the paper itself. The study covers open-source Java projects, not this Python suite. The paper's warning against one generic fix also cuts against a blanket ceiling raise if some failure is really a hang.
- Validation: A loaded run at the old ceilings fails on several default-10 s waits, showing the delay value alone decides pass or fail.

### S3 — FlakeSync: Automatically Repairing Async Flaky Tests (Rahman and Shi, 2024)

- URL: https://par.nsf.gov/servlets/purl/10519572
- Retrieved: 2026-10-31
- Locator: introduction, via search-result summary (direct fetch refused the connection)
- Fragment: Developers commonly insert or increase wait times to fix async flaky tests, but such repairs are unreliable, and a test can still fail on slower machines even after a wait is added.
- Applicability: This describes exactly b6f6441 and e065092: each raised one wait, and the finding came back on a slower run.
- Counterevidence: Search summary only; FlakeSync's own repair targets a different setting (Java, inserted synchronisation points).
- Validation: Two loaded runs pass in a row with the shared ceiling, where they failed with per-test raises.

### S4 — backend/tests/conftest.py wait_for

- URL: backend/tests/conftest.py
- Retrieved: 2026-10-31
- Locator: lines 71-78
- Fragment: def wait_for(client, job_id, *statuses, timeout=10): deadline = time.monotonic() + timeout; while time.monotonic() < deadline: job = client.get(f"/jobs/{job_id}").json(); if job["status"] in statuses: return job; time.sleep(0.02); raise AssertionError(f"job {job_id} never reached {statuses}; last {job}")
- Applicability: The one helper behind about 135 waits. It already polls on a condition; only its 10 s literal default is low. It also raises without one last read after the deadline.
- Counterevidence: none
- Validation: The default becomes the shared constant; grep finds no remaining per-call timeout= on job waits.

### S5 — backend/tests/test_comic_runner.py settle

- URL: backend/tests/test_comic_runner.py
- Retrieved: 2026-10-31
- Locator: lines 180-189; line 110
- Fragment: def settle(w, ep, timeout=300): """The episode once its run is no longer running. The 16-page run to export takes about 95 s alone on this machine, longer under the full suite.""" ... raise AssertionError(f"the run never settled: ..."). Line 110: monkeypatch.setattr(runner, "POLL", 0.02).
- Applicability: A second copy of the wait pattern with its own literal, raised by e065092. It shows test durations stretch under the suite's load even with the runner's poll interval already shortened.
- Counterevidence: A 95 s faked run is slow in its own right; part of the fix may belong in making it cheaper.
- Validation: settle takes the shared constant; --durations shows its margin.

### S6 — backend/tests/test_comic_choice.py asked and Jev gate

- URL: backend/tests/test_comic_choice.py
- Retrieved: 2026-10-31
- Locator: line 86; lines 40-48
- Fragment: wait_for(client, r.json()["job_id"], "done", "failed", "cancelled", timeout=60)  # a retried run under a loaded full suite. Jev.handle: if len(self.calls) > self.free: self.gate.wait(10)
- Applicability: The per-call override b6f6441 added. The fake's hold gate uses a literal 10 s too, so under load it can release before the test sets it.
- Counterevidence: No observed case of the gate releasing early.
- Validation: Gate waits take the shared patience and fail the test if it expires.

### S7 — backend/studio/comic/choice.py retry settings

- URL: backend/studio/comic/choice.py
- Retrieved: 2026-10-31
- Locator: lines 68-69, 188
- Fragment: TIMEOUT = 20.0  # seconds per HTTP attempt; RETRY_SECONDS = 45.0; retry = RetryPolicy(max_retries=2, timeout=RETRY_SECONDS)
- Applicability: The retried-run tests (ReadTimeout and ConnectError three times) go through the SDK's retry, with real backoff sleeps between attempts. That adds wall time a 10 s ceiling did not allow for on a loaded machine.
- Counterevidence: The backoff is about 1.5 s in total at the SDK defaults, so it narrows the margin but cannot explain a 10 s overrun alone.
- Validation: --durations for test_transient_errors_retry_a_bounded_number_of_times shows its idle time against the ceiling.

## Claims

- C1 (source; S1): With a condition poll at a small interval, the wait limit should be high and not a literal value, and a timeout should say clearly that it is a test timeout.
- C2 (source; S2, S3): Async-wait flakiness is common. Changing delay values can flip such tests, and raising a wait is a common but unreliable repair that can still fail on a slower machine.
- C3 (source; S4, S5, S6, S7): The suite's job, run and export waits poll on a condition but each carries its own literal ceiling (10 s by default, 30, 60, 300). The two failed fixes each raised one of them.
- C4 (interpretation; S1, S4): The finding recurs because load stretches every test at once and the fixes raised only the ceiling that last failed. One shared, high, overridable patience value used by every wait helper, with a final status read, removes the whole class. It changes no passing test's duration because the waits return as soon as the condition holds.
- C5 (interpretation; S6, S1): The fakes' hold gates with literal 10 s timeouts are the same defect in reverse: under load they can release work before the test intends, so they should take the same patience and fail loudly when it runs out.

## Core theory

Fowler: poll on the answer with a small polling interval, so the wait limit can be set very high, which minimizes the chance of hitting it; the time values, especially the wait limit, should never be literal values; use a clear exception that says a test timeout is failing; you still need a timeout in case no reply ever comes. Luo et al.: Async Wait is one of the top three flaky-test causes, many such tests can be made to fail just by changing delay values, and most are fixed with waitFor-style condition waits. FlakeSync: inserting or increasing waits is common but unreliable, and a test can still fail on a slower machine.

## Applicability

backend/tests/conftest.py:71 wait_for(..., timeout=10) is the shared helper behind about 135 calls. It already polls a condition every 0.02 s, so only its ceiling is wrong: a literal 10 s close to real durations. backend/tests/test_comic_runner.py:180 settle(timeout=300), backend/tests/test_comic.py:149 wait_export(timeout=30), test_comic.py:328 (monotonic() + 10) and test_comic.py:692 wait_for_asset (500 x 0.02) are separate copies of the same pattern, each with its own literal. test_comic_choice.py:86 overrides with timeout=60. The fix point is the one place these waits share: a conftest constant (e.g. PATIENCE, high, overridable by an environment variable), used as the default in wait_for and as the ceiling in settle, wait_export, wait_for_asset and the ad-hoc deadline loops. The per-call timeout= overrides then go. Each helper reads the status once more after the deadline and names the timeout in its error. The fakes' hold gates (e.g. Jev.gate.wait(10) at test_comic_choice.py:48, HeldFaces.gate.wait(10) and T2I.held.wait(10) in test_comic_runner.py) are the mirror case: under load they can release before the test meant them to. They should take the same patience and fail loudly if it runs out, rather than proceeding silently.

## Hypothesis

The suite has no single notion of 'how long to wait before calling a job stuck'. Ceilings are literal numbers scattered over about 200 call sites, each set close to that test's normal duration (10 s by default). When the machine is loaded, every duration stretches at once, and the tests with the smallest margin fail. Raising the one that failed leaves the rest, so the defect cannot converge round by round. The waits already poll on a condition, which is right, so a large ceiling costs nothing when the test passes. The fix is one shared, high, overridable patience value (in conftest) that every job, run and export wait takes its ceiling from, plus one final status read before declaring a timeout.

## Counterevidence

- The waiting could be a real hang (a lost wakeup, a job that never leaves queued) that only shows under load. Then a higher ceiling only delays the same failure. Against this: both earlier failures passed once their ceilings were raised, which fits slowness, not a hang. But the failure messages ('last {job}', 'never settled: {run}') were not read here.
- A very high ceiling makes a genuinely stuck test take minutes to report, which slows the review loop. Fowler's footnote suggests aborting the whole suite if the wait limit is reached.
- Some tests may be slow for reasons worth fixing on their own (the faked 16-page run takes about 95 s even with runner.POLL patched to 0.02 at test_comic_runner.py:110). A shared ceiling hides that cost instead of removing it.
- The Luo et al. and FlakeSync points come from search-result summaries, not full text: the Luo PDF fetched as binary that could not be parsed here, and the FlakeSync page refused the connection.

## Alternatives

- Raise the next failing test's timeout again. Rejected: it is the third repeat of the one-instance fix, and about 200 literal ceilings remain.
- Run the gate's suite with fewer tests at once or on an idle machine. It removes the load, but the reviewer's environment is not under this repository's control, and the tests would still be fragile.
- Make the slow tests cheaper (smaller synthetic art, fewer pages in the 16-page export). It shrinks one test's duration but not the class; it fits as a follow-up.
- A per-test pytest-timeout plugin. It adds a dependency and is still one global wall-clock limit, so it does not replace the shared patience value.

## Experiment

First read the failure line the review reports: if the last status shows the job queued or stuck, this is a hang, not slowness, and the hypothesis is refuted for that test. Then run the full suite with pytest --durations=0 on an idle machine. List every wait whose test duration is above half its ceiling; the hypothesis predicts the next failures come from that list. Then make the machine slow on purpose (pin the pytest process to one core, or run a second copy of the suite at the same time). At the current ceilings, failures should spread across several default-10 s waits, not only the two already raised. With the shared PATIENCE constant applied to every helper and deadline loop, the same loaded run should pass, with no test's pass-time changed when idle. Running it twice under load, both green, confirms it.

## Result

Partly supported; observed 2026-10-31, the fix is the commit that carries this page.

- Failure lines read first: neither was a hang. The choice job (`test_transient_errors_retry_a_bounded_number_of_times[sent2-3-could not be reached]`, gate at d0c1aff) was `running` at progress 1.0 with its answer stored; the runner's run (`test_run_to_end_goes_from_the_situation_through_every_export[16]`, gate at b6f6441) was `running` with every stage up to colour done in order.
- The 16-page case is slow in its own right, not only under load: idle and alone at 2799380 it took 99.20 s against the 300 s ceiling (passed, with its export and reuse assertions), 93.7 s earlier, and failed twice alone at the old 90 s ceiling.
- Loaded run at the old ceilings (pytest pinned to one CPU core; test_comic, _choice, _bubbles, _post, _pose, _continuity, _export, _colour): 247 passed in 621 s. The prediction that failures spread across default-10 s waits did not hold at this load; no test came near a 10 s wait. The whole suite was not run with --durations=0 or twice under load: the task's rules forbid running the whole directory directly, so the experiment covered the comics files that hold most of the waits.
- Fix: one `PATIENCE` (300 s, `STUDIO_TEST_PATIENCE` overrides it) and `deadline()` in conftest. `wait_for` lost its `timeout` argument and reads the status once more before raising a named test timeout. 21 per-call `timeout=` overrides went; `settle`, `wait_export`, `wait_for_asset`, eight ad-hoc deadline loops, the upscale test's `psutil.wait_procs` and 18 asserted event waits take the shared value. The fakes' unasserted hold gates (`gate.wait(10)` with no assert) keep 10 s: that is how a held fake lets go when a test cancels or never releases it, and no early release was observed.
- After the fix, idle, the 13 changed files: the first run caught 25 failures, all `TypeError` from nine more `wait_for(..., timeout=)` calls an earlier grep missed (calls with nested parentheses). Removed; an AST walk over backend/tests then found no wait call passing `timeout=`. Re-run of those five files (test_comic_bubbles, _export, _mica, _pose, _post): 154 passed in 472.52 s. The other eight files passed in the first run, including test_comic_runner's 16-page case (85.15 s) and all five choice retry cases.

Not shown: that the shared ceiling is what stops the next full-suite failure. The two failures this branch met were one 99 s test over a 90 s ceiling and one stall of more than 10 s inside a 26-minute suite; one-core load reproduced neither.

## Unresolved limits

The reviewer's own finding text, and which test failed on the last refused round, were not found in the repository or the app's data; the problem statement is inferred from commit messages and test comments. It was not measured how loaded the review machine is, or how close each test runs to its ceiling. Whether any hold gate has actually released early under load is unverified.
