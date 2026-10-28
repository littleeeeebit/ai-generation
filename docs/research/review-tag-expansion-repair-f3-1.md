# Review research — F3, cycle 1

Draft research before the fix of review round 2 of PR #49, written 2026-10-28. It is not a verified fact or a shared rule: the review reads it with the fix.

## Problem

The finding (reconstructed from the branch; the review text was not available to this turn) is that the numbers in docs/plans/studio/3-prompt-expansion.md, section 'Tag repair round', may not describe the code as shipped. That covers the '+ repair' rows and the 88.2 % char + series, 260/403 and 159/264 picks. The rule they break: a published result must come from the code as it stands after the last change, or say which version produced it. The plan says `score` 'reads only those files and the dictionary, so a change to engine/tags.py is re-scored without a call'. That holds for the no-repair rows. It does not hold for the repair rows. tools/eval_expand.py stores `offers`, computed by tags.offers() (the fixer plus Dictionary.candidates() as they were at record time), and the model's `picks` in runs/*.json. score_run() then passes those stored picks to tags.check() under the current fixer. It never recomputes the offers and never checks that they still match.

Trigger: repeat, rounds 1, 2.

- [P1] [P1] backend/studio/engine/llm.py:410 — Rejected DeepSeek answers still lose their billable usage

## Failed fixes

- e80013f (review round 1: face near misses, fixer ranking, billed usage of failed answers, empty runs) changed engine/tags.py: closeness() returns None for word-less faces, and the closeness tier ranks before post count. It also changed the eval (usage kept on a failed answer, '—' for runs with no valid answer) and edited the plan's prose instead of measuring again. The plan now says 'The no-repair rows already use the new fixer' and that two Gemini calls 'were recorded before a failed answer kept its usage … so the Gemini cost leaves them out'. This did not hold, for two reasons. The note admits the recordings predate the change instead of replacing them. And re-scoring alone cannot bring the repair rows up to date: the offers and picks they rest on are outputs of the old fixer and the old candidates(), frozen in the run files. Nothing records which tags.py produced them, and score() does not notice a mismatch. Each fix to tags.py therefore leaves the repair numbers describing an earlier pipeline, while the text claims they are current.

## Sources

### S1 — Ten Simple Rules for Reproducible Computational Research (Sandve, Nekrutenko, Taylor, Hovig, PLOS Comput Biol 2013)

- URL: https://pmc.ncbi.nlm.nih.gov/articles/PMC3812051/
- Retrieved: 2026-10-28
- Locator: Rule 1; Rule 5; Rule 9
- Fragment: Rule 1: 'Whenever a result may be of potential interest, keep track of how it was produced.' 'As a minimum, you should at least record sufficient details on programs, parameters, and manual procedures…' Rule 5: intermediate results stored 'When possible … in standardized formats', 'as long as the required storage space is not prohibitive'. Rule 9: 'statements are connected to underlying results already from the time the statements are initially formulated'; 'As a minimum, you should provide enough details along with your textual interpretations' so the underlying results 'or at least some related results' can be tracked down.
- Applicability: The run files are intermediate results (Rule 5) but carry no record of the tags.py version that produced their offers (Rule 1). The plan's table is a textual statement whose tie to its results breaks when tags.py changes (Rule 9).
- Counterevidence: The rules are written for bioinformatics analyses, and they ask for minimums ('as a minimum'), not for automatic staleness checks.
- Validation: After the fix, each run file names the tags.py and dictionary hash it was recorded under, and score refuses or flags a mismatch.

### S2 — Bazel — Remote Caching

- URL: https://bazel.build/remote/caching
- Retrieved: 2026-10-28
- Locator: 'action cache' definition; known issues on tools outside the workspace and modified inputs
- Fragment: 'The action cache, which is a map of action hashes to action result metadata.' 'Each action has inputs, output names, a command line, and environment variables.' 'Bazel currently does not track tools outside a workspace' (so users with different tools can share cache hits whose outputs differ). 'When an input file is modified during a build, Bazel might upload invalid results to the remote cache.' Exception: environment variables not whitelisted reduce hits but are not said to cause wrong ones.
- Applicability: row['offers'] and row['picks'] are cached outputs of tags.offers() and the repair call. tags.py is a 'tool' outside their key, so a changed tags.py gets a wrong cache hit at score time.
- Counterevidence: Bazel caches build actions, not evaluation records. An eval may deliberately freeze the LLM's answers (the expensive, nondeterministic part); only the deterministic parts derived from code need re-keying.
- Validation: score recomputes the deterministic part (offers) and compares it with the cached copy before using the picks.

### S3 — tools/eval_expand.py (record, score_run)

- URL: tools/eval_expand.py
- Retrieved: 2026-10-28
- Locator: lines 12-13 (docstring), 84-93 (record stores offers/picks), 122-140 (score_run)
- Fragment: Docstring: '`score` reads only those files and the dictionary, so it reruns offline whenever the tag module changes.' record: `row["offers"] = tags.offers(d, [...])`, `picks, usage = ex.repair(it["idea"], row["offers"], ...)`. score_run: `c = tags.check(d, written, row["picks"] if repair else None)`; no call to tags.offers in score.
- Applicability: This is the cache without a key: offers and picks are frozen, and the current fixer runs over them.
- Counterevidence: If tags.offers() output is unchanged since recording, the frozen data is still exact.
- Validation: The experiment's comparison of fresh and stored offers.

### S4 — backend/studio/engine/tags.py (candidates, closeness, check, offers)

- URL: backend/studio/engine/tags.py
- Retrieved: 2026-10-28
- Locator: lines 51-57, 106-139, 156-205
- Fragment: check(): `elif (repairs or {}).get(name) in d.types: name = repairs[name]` applies any pick that is a dictionary name, with no test against the offer. closeness(): `if not wa or not wb: … return None` (faces never fixed). offers(): `for tag in check(d, tags).repairable(): … if … (c := d.candidates(name, k)): out[name] = c`.
- Applicability: Shows that the repairable set and the offers depend on closeness() and candidates(), which round 1 changed, and that score cannot reject a pick the current offer would not contain.
- Counterevidence: The ranking change alters which fix wins, not whether one exists, so the repairable set may be unchanged.
- Validation: The experiment's items (1)-(4).

### S5 — docs/plans/studio/3-prompt-expansion.md — Tag repair round

- URL: docs/plans/studio/3-prompt-expansion.md
- Retrieved: 2026-10-28
- Locator: lines 647-650, 672-700
- Fragment: '`score` reads only those files and the dictionary, so a change to `engine/tags.py` is re-scored without a call or a GPU.' 'The no-repair rows already use the new fixer (the shipped one wrote the wrong fixes above).' 'The no-repair rows moved between recordings (DeepSeek 64.7–82.4 %, the fixer changing in between too)'. 'Those two calls were recorded before a failed answer kept its usage (`Expander.last_usage`, review round 1), so the Gemini cost leaves them out'.
- Applicability: These are the textual statements whose basis is in question. The round-1 fix added qualifications here instead of re-measuring.
- Counterevidence: The text does say the repair-row char + series was stable across three recordings, which suggests it is robust.
- Validation: After the fix, the table is regenerated by score after the last tags.py change, and the text no longer needs version caveats.

## Claims

- C1 (source; S1): A result should carry a record of the programs and versions that produced it, and a text quoting it should stay tied to that result.
- C2 (source; S2): A cached output whose key leaves out a tool it depends on can be reused after that tool changes, giving a wrong hit.
- C3 (interpretation; S3, S4): The eval's repair rows reuse offers and picks computed by the tags.py of record time, and score never recomputes or compares them, so a later tags.py change can leave those rows stale without notice.
- C4 (interpretation; S4, S5): Round 1 changed closeness() and the ranking in tags.py, then qualified the plan's numbers in prose instead of checking that the repair rows still match the current code.
- C5 (interpretation; S1, S2, S5): The fix that holds is to make score recompute and compare the offers, fingerprint the run files by tags.py and dictionary, and regenerate the table after the last change, re-recording only if the comparison shows a difference.

## Core theory

Reproducible computational research asks that every result keep track of how it was produced (programs, parameters, versions), and that textual statements stay connected to the results underneath them (Sandve et al., Rules 1, 5 and 9). Build caches make the same point mechanically. A cached result is valid only for the exact inputs and tools in its key. Bazel's docs warn that tools outside the key ('Bazel currently does not track tools outside a workspace') give wrong cache hits: different outputs under the same hash. The eval's run files are such a cache, and tags.py is an untracked tool for the repair half.

## Applicability

tools/eval_expand.py:84-93 stores row['offers'] = tags.offers(...) and row['picks'] at record time. tools/eval_expand.py:129 scores with tags.check(d, written, row['picks'] if repair else None) under the current tags.py, and nothing in score_run compares row['offers'] with a fresh tags.offers(). engine/tags.py:156-194 (check) applies any pick that names a dictionary tag, whether or not the pick was in the offer. engine/tags.py:51-57 (candidates) and 106-139 (closeness, _word_tier) are what round 1 changed. The plan's table at 3-prompt-expansion.md:672-693 and its sentence at 649-650 ('re-scored without a call') are the textual statements tied to these results.

## Hypothesis

The eval caches part of the pipeline's output (the offers, and the picks made from them) without a key for the code that produced it. Later changes to tags.py make that cache stale without any signal. The repair rows can then be wrong in three ways. (a) A tag the current fixer leaves repairable but the old fixer had fixed has no stored pick, so it counts as unknown. (b) A pick from an old offer that the current candidates() would not make is still applied, because score never checks picks against the current offer, although Expander.repair in the app ignores a pick outside the offer. (c) A tag the current fixer now fixes silently stops using its pick. The doc patch in round 1 described this gap instead of closing it. The fix: make `score` recompute tags.offers() for every row and compare it with the stored offers. On any difference it should refuse, or print the repair row as stale and name the tags. Only then is the table regenerated, after the last change to tags.py, and the run files carry a fingerprint (a hash of engine/tags.py and the dictionary file) that score checks.

## Counterevidence

- The round-1 ranking change (tier before posts) changes which fix wins, not whether a tag is fixed. So the set of repairable tags, and the offers, may be unchanged for these runs. Face tags have no words and get no candidates, so they never enter an offer. If a fresh tags.offers() equals the stored offers on every row, the repair rows are current and the finding has another cause.
- The plan says the runs were re-recorded ('all three recordings made after the repair round existed'), so the stored offers may already come from a late version of tags.py.
- The finding the review actually raised may be a different one from the round-1 list (for example the Gemini cost excluding the two failed calls, or 'empty runs'). This turn reconstructed the finding without the review text.

## Alternatives

- Re-record both providers with real calls after the last tags.py change, then paste the new table. That makes the numbers current once, but the next tags.py change reopens the gap, and it costs API calls that a recompute-and-compare check would show are unneeded when the offers are unchanged. Do it only if the comparison shows a difference.
- Drop the '+ repair' rows from offline scoring and keep only the no-repair rows re-scorable. That is honest, but it loses the measurement that justifies the repair call.
- Edit the doc again to qualify the numbers. That is what round 1 did, and it did not hold.

## Experiment

For each run file and each row with variants: take written = every characters + series + general tag of every variant, compute fresh = tags.offers(d, written), and compare it with row['offers']. Report (1) keys only in fresh, (2) keys only in stored, (3) keys whose candidate lists differ, and (4) picks whose value is not in fresh[key]. If all four are empty for both runs, the repair rows already describe the current code and the hypothesis is refuted for this finding. If any is non-empty, score the rows with picks restricted to fresh offers, as Expander.repair would. That shows how far the table moves, and the eval needs the staleness check plus a re-record of the affected rows.

## Result

Observed 2026-10-28, draft, not a verified finding. The review text was available this time: F3 round 2 is the DeepSeek usage lost on `content_filter` and `insufficient_system_resource` answers, reproduced through `tools/eval_expand.timed` (usage `None`, charge 0.0 for both) and fixed by logging before the finish-reason checks. The same early exit was in `Expander.translate` and was fixed the same way. The experiment, run on the committed runs before re-recording: (1) keys only in fresh 0, (2) keys only in stored 0, (4) picks outside the fresh offer 0, for both runs; (3) lists that differ: 0 for Gemini, 1 for DeepSeek (`ko-multi-tanjiro-nezuko`, `snowy_mountain`, whose pick was null). The difference was not stale code. `Dictionary.candidates` broke ties in set order, which follows the process's string hash seed: under `PYTHONHASHSEED=2` it swapped `snowy_owl` and `mountain_climbing`. So the hypothesis is refuted for the code changes (no offer moved with round 1's fixer changes). Its mechanism still held in a form it did not name: an offer that varies between processes. Fix: a name tie-break in `candidates`, plus `stale_offers` in `tools/eval_expand.py`, which `score` runs on every row; a difference marks the repair row stale and names the tag on stderr. The fingerprint was not added: the per-row offer comparison already catches any change that matters to the repair rows. Both runs were then recorded again on the final code. `score` finds no stale offer and prints the same table under seeds 1 and 2; the plan's table is that output. Tests: `test_a_refused_deepseek_answer_is_still_charged` (both finish reasons), `test_a_stale_offer_marks_the_repair_row`, the tie case in `test_fixer_prefers_the_most_used_near_match_repairs_apply_after_it_and_rare_tags_are_flagged`, and the blocked-translation usage assertion in `test_gemini_block_and_errors_never_carry_the_key`. Commit: the one after `c14297e` on `tag-expansion-repair` (review round 2).

## Unresolved limits

The review's wording for this finding was not available, so the identification is inferred from the branch, the round-1 commit message and the plan text. The comparison above has not been run (no shell in this turn), so whether the stored offers actually differ from the current ones is unknown. The sources give general principles about provenance and cache keys. Applying them to this eval is my reading.
