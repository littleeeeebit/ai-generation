# Review research — F4, cycle 1

Draft research before the fix of review round 2 of PR #68, written 2026-11-02. It is not a verified fact or a shared rule: the review reads it with the fix.

## Problem

Plan 24 adds per-candidate fields (identity, strength, status 'dropped') and retry candidates with indices 8..15 to a panel's candidate group. The PR base (962d721) must still read and edit the episode, but its PanelCandidate forbids unknown fields, knows fewer statuses and bounds the index below 8. The rule being broken: what plan 24 wrote has to survive a round trip through the PR-base reader. That covers the base's reads, its page saves, and also its writes to the candidate group itself (keep, resume, re-render). After that round trip the current version must still see every check, drop and retry candidate, and must never auto-select a dropped candidate.

Trigger: repeat, rounds 1, 2.

- [P1] [P1] backend/studio/comic/service.py:1134 — Rollback recovery still encounters hidden retry candidates

## Failed fixes

- 962d721..2be9f99 (first plan 24 commits): identity, strength and the 'dropped' status sat on PanelCandidate inside run['candidates']. A PR-base reader validates that group with extra='forbid' and a status Literal without 'dropped', and its index bound is below 8, so a checked or retried group cannot be read there.
- 3aed624: service.put_group strips HELD=('identity','strength') from the base group, stores a dropped candidate as 'rendered'/'scored', and moves the held fields plus whole candidates with index >= 8 into a side key run['identity'] that service.group_of merges back by index on read. That fixes the base read and the base page PATCH, which is all test_a_checked_group_reads_and_edits_on_the_pr_base_and_keeps_its_checks covers (start_reader 'read' and 'edit', where 'edit' only changes a line of text). It does not hold when the base rewrites the group. The side key belongs to one run dict and is keyed only by candidate index. The base's keep with face detail on (detail_faces defaults to True) and its resume go through start_render, which creates a new run and stores only group.model_dump() as 'candidates'. In the current code that is service.py:1308-1314, where plan 24 added put_group so the carried group keeps its checks. The base never copies run['identity'], so the new run loses every check, every drop and the retry candidates 8..15, a kept retry candidate included. Dropped candidates come back as plain 'rendered', so a later automatic choice can pick one. The base also stores selected_index (for example 15) that points at an item its own list does not hold.

## Sources

### S1 — Designing Data Intensive Applications by Martin Kleppmann (Chapter 4) — notes

- URL: https://ngozinwogwugwu.github.io/programming/ddia-encoding-and-evolution
- Retrieved: 2026-11-02
- Locator: sections 'Rolling Upgrade', 'Schema Evolution', 'Dataflow through Databases', 'Asynchronous Message Passing'
- Fragment: "Old code that reads new data" (forward compatibility). "to handle forward capability, just ignore unrecognized field tags". "if an old program reads new data, it needs to make sure not to inadvertantly leave out data it's not aware of". "to handle cases of forward compatibility, make sure to perserve unknown fields". Condition: ignoring unknown data is enough only for reads. The page does not spell out an older version overwriting a newer record on write-back; the 'leave out data' sentence is the closest it comes.
- Applicability: The PR base is the old program. Its keep/resume paths read the group and write a new run, and that write leaves out run['identity'], which it does not know about.
- Counterevidence: These are secondary notes, not the book text. The book's remedy (old code keeps unknown fields) is not available here because the base is frozen, so the fix has to come from where the new version stores the data.
- Validation: The extended PR-base test (base keep with detail on, then base resume, then current read) shows the identity data surviving the base's write-back only after the storage change.

### S2 — Pydantic configuration: extra (search result summary, incl. aws/sagemaker-python-sdk PR #5849)

- URL: https://github.com/aws/sagemaker-python-sdk/pull/5849
- Retrieved: 2026-11-02
- Locator: PR title 'fix(jumpstart): ignore unknown fields in HubContentDocument to handle hub schema additions'
- Fragment: Per the search summary: the hub added new metadata fields and a model without an explicit config made Pydantic reject them; the fix set extra="ignore" so the model tolerates future schema additions. Pydantic's docs: forbid makes unexpected input fail with a ValidationError, and the default is 'ignore'. Exception: 'ignore' drops the extra values, so it lets old code read new data but does not keep that data through a write.
- Applicability: The PR base's Doc models use extra='forbid' (models.py:113-114 in the current tree, same base class), so plan 24's fields must not appear where the base validates.
- Counterevidence: Only the search summary was read; the PR page itself was not fetched.
- Validation: The existing PR-base read in the test passes only while base_items carry no HELD keys and no 'dropped' status; the extended test keeps that assertion.

### S3 — service.put_group / group_of

- URL: backend/studio/comic/service.py
- Retrieved: 2026-11-02
- Locator: lines 1112-1149
- Fragment: put_group: base items keep only the base fields; a dropped candidate is stored as 'scored' or 'rendered'; run["identity"] = {"items": held, "extra": extra}, where held is keyed by str(c.index) and extra holds candidates with c.index >= MAX_CANDIDATES. group_of merges ext['items'][str(index)] over each base item and appends ext['extra']. The docstring itself notes the limit: 'a kept retry candidate past its bound reads as none kept'.
- Applicability: The overlay belongs to the run dict and is keyed by index, not by the rendered image, so a base copy of the group into a new run carries none of it.
- Counterevidence: Within the current version every path calls put_group/group_of (start_render line 1314, record_identity, plan_retry), so the loss only appears when the base writes.
- Validation: After the change, group_of finds held data by raw_artifact_id from the stage state, and a unit check shows that a run copied without run['identity'] still merges its checks.

### S4 — service.keep and start_render carrying a group into a new run

- URL: backend/studio/comic/service.py
- Retrieved: 2026-11-02
- Locator: lines 1844-1885 (keep) and 1308-1314 (new run dict + put_group)
- Fragment: keep: 'if detailing(es) and not current: start_render(..., keep=index)', so a manual keep with face detail on creates a new run. start_render: st['runs'][run_id] = {...} followed by put_group(st['runs'][run_id], group), commented 'a carried group keeps its identity checks and retry'. EpisodeSettings.detail_faces defaults to True (models.py:207).
- Applicability: The base has the same keep-then-new-run path without the put_group overlay, so its default manual keep rebuilds the run from the 8 base items alone.
- Counterevidence: The base code was not read directly; this is inferred from the current code minus plan 24's lines.
- Validation: The base keep in the extended test either shows the overlay lost before the change and kept after it, or shows the base copies the whole run, which refutes this path.

### S5 — PR-base round-trip test

- URL: backend/tests/test_comic_identity.py
- Retrieved: 2026-11-02
- Locator: test_a_checked_group_reads_and_edits_on_the_pr_base_and_keeps_its_checks, lines 219-234; start_reader in backend/tests/test_comic_rollback.py lines 36-89
- Fragment: for edit in (False, True): result = start_reader(pr_base, settings, ep['id'], edit=edit). start_reader's 'edit' only sets panel line text to '네.' and PATCHes the pages; it never calls the keep route, a resume or a re-render.
- Applicability: That is why 3aed624 passed its own check and the review still refused: the base's group-writing paths are untested.
- Counterevidence: The test does prove that the base read and the page PATCH preserve the group, so part of the fix holds.
- Validation: The extended test adds a base keep (POST /{id}/panels/{panel_id}/keep, api/comic.py:1505) and a base resume, both followed by a current read.

### S6 — Comic plan 24, work item 4 (storage)

- URL: docs/plans/comic/24-identity.md
- Retrieved: 2026-11-02
- Locator: 'Storage stays readable by the PR base (962d721)...'
- Fragment: service.put_group keeps the base fields in the run's candidates (a dropped candidate stored as rendered or scored, indices from 8 on left out) and holds identity, strength, dropped and the retry candidates past 8 under the run's identity key; service.group_of merges them on every read. Checks: 'the PR-base reader reading and editing an episode with a 16-candidate checked group'.
- Applicability: This is the promise the review holds the branch to. Putting the data 'under the run's identity key' is the design choice that does not survive the base rebuilding a run.
- Counterevidence: The plan does not say which base edits must be covered; a narrow reading is page edits only.
- Validation: The plan's storage paragraph and its check list are updated to name the stage-state, artifact-keyed storage and the base keep/resume round trip, matching the extended test.

## Claims

- C1 (source; S1): Ignoring unknown fields is enough for an old version to read new data. An old version that reads and writes the data back must not leave out what it does not know, otherwise that data is lost.
- C2 (source; S2): Pydantic's extra='forbid' makes a model reject unknown fields with a ValidationError, so newer fields must not appear where an older strict model validates.
- C3 (interpretation; S3, S4): When the PR base keeps a candidate with face detail on, or resumes a group, it rebuilds the run from the base-visible group only. That drops run['identity']: the checks, the drops, and retry candidates 8..15.
- C4 (interpretation; S1, S6): Because the base is frozen, the extension has to be stored where the base's group rewrites never replace it, keyed by something a copy keeps (raw_artifact_id), as the repository already does for sound and upscale fields.
- C5 (interpretation; S3, S5): 3aed624 passed its own check because the PR-base test only reads the episode and PATCHes page text; it never exercises the base's keep, resume or re-render.

## Core theory

Forward compatibility means old code reading data that new code wrote. Ignoring unknown fields is enough for a read. When old code reads new data and writes it back, it has to keep what it does not understand, otherwise the newer fields are lost. Strict validators that reject unknown fields (pydantic extra='forbid') make old code fail on newer data, so projects hold the newer data where the old code neither validates it nor rewrites it.

## Applicability

The base cannot be changed, so it cannot be taught to keep run['identity']. The extension therefore has to live somewhere the base's group rewrites never replace, and it has to be keyed by something that stays the same when the base copies a group into a new run. The repository already does this for fields the base forbids: sound fields in stage-state 'sfx' (service._sfx_storage, PAGE_SFX_HELD/SCRIPT_SFX_HELD) and upscaling in stage-state 'upscale_settings', both checked by test_comic_rollback. Applied here: hold identity/strength/dropped in the stage state, keyed by each candidate's raw_artifact_id. That id is unique per rendered image and survives a base copy, and a mismatch shows the entry is stale. Hold the retry candidates (index >= 8) per panel and base_seed rather than per run. When a retry candidate is selected, store selected_index=None in the base group and keep the real selection in the held data. group_of would merge by artifact id instead of by run and index.

## Hypothesis

The plan 24 extension is held in a side channel that belongs to one run (run['identity']) and is keyed only by candidate index. The PR base's read-modify-write paths rebuild a run from the base-visible group alone (keep with detail on, resume, carrying a group into a new run), and those paths drop the side channel. A base write that leaves the run in place can also leave the overlay unbound from the item it described. The fix keeps unknown data out of the base's way, but it does not survive the base writing that data back.

## Counterevidence

- I could not read the PR-base code (no shell, and git objects are packed). That its start_render copies only run['candidates'] into a new run is inferred from the current code, where plan 24 added put_group at service.py:1314. If the base copies the whole run dict, the loss does not happen on that path.
- Some may argue that after a rollback the base is expected to ignore identity, so losing the checks is acceptable. But plan 24 section 4 promises that storage 'stays readable by the PR base' and that group_of 'merges them on every read', and the test's name promises the group 'keeps its checks'.
- The reviewer's finding may instead target the retry or selection logic, which the same commit changed. The review text was not available in this turn.

## Alternatives

- Keep run['identity'] but have the current version rebuild it from the job request when it is missing. Rejected first: the identity results come from the tagger at run time and are not in the request, so they cannot be rebuilt.
- Drop the retry candidates past index 8 (retry at most 8 - count). Simpler for indices, but it breaks the plan's 'as many again' for count 5 and 8, and it does not save the checks or drops from a base rewrite.
- Accept the loss and document it. That contradicts plan 24 section 4 and the PR-base test's stated promise, so the review would likely refuse it again.

## Experiment

Extend test_a_checked_group_reads_and_edits_on_the_pr_base_and_keeps_its_checks. With a 16-candidate group (8 dropped, 8 retry, selected 15), have the PR-base reader (start_reader on the 962d721 checkout) POST /comics/{id}/panels/{pid}/keep for candidate 2 with detail on, let the detail run finish, then GET the episode with the current version. Separately, cancel a group mid-retry and resume it from the base. The hypothesis is confirmed if the current read is missing candidates 8..15 or the 'dropped' status and identity on 0..7, or if a later automatic choice picks a dropped candidate. It is refuted if both come back intact. After the artifact-keyed storage change, the same test must pass and must also assert that a held entry whose raw_artifact_id no longer matches is ignored.

## Result

Hypothesis confirmed, and the review's recovery case reproduced, by running the actual PR-base application. The 962d721 checkout was started as a subprocess on the test's data dir (`base_does` in backend/tests/test_comic_identity.py), with the base's own test fakes as pipelines, and did what the experiment names. Run against 3aed624's storage (source stashed, new tests kept), 5 of 6 new tests failed:

- test_the_pr_base_recovers_a_group_interrupted_in_its_retry: the base's GET crashed in its reconcile with `StopIteration` (an async generator raised it).
- test_a_group_the_pr_base_carries_into_a_new_run_keeps_its_checks_and_retry[keeps a candidate with face detail on]: after the base's keep, candidates 0..7 read back as `rendered` with no identity, not `dropped`. The base's keep run had rebuilt the group without run['identity'].
- the same test's [recovers and resumes an interrupted retry] form, and both forms of test_recovery_never_chooses_a_single_candidate_whose_identity_check_did_not_run (F5, the same round), also failed.
- test_this_version_recovers_a_group_interrupted_in_its_retry_with_what_the_job_saved passed on both storages.

The fix is the commit after cebd668, 'Hold plan 24's candidate extension in the stage state by image, out of the PR base's group and steps' (service._candidate_storage / _candidate_give). With it, all of these pass, along with test_a_checked_group_reads_and_edits_on_the_pr_base_and_keeps_its_checks and test_a_held_check_follows_its_image_and_is_ignored_once_the_image_differs.

The held data sits at the write and read boundary of the stage state, not in the run. Checks, strength and drops are keyed by raw_artifact_id. Retry candidates, their steps and a selection among them are held per run, and a run the base wrote takes them from its `resumed_from` run when the base seed matches. The base's stored group holds only its own count, steps and a selection among them.

One limit remains: after a rollback the base itself selects as it did before plan 24. A single candidate is chosen without a check, and a base resume scores dropped candidates too, because it cannot know about drops. The current version keeps its own rule.

## Unresolved limits

The review finding's exact wording was not available, so it is inferred from the commit that claimed to fix it and from the plan's storage promise. The PR-base behaviour of keep and resume is inferred, not read. I do not know whether the base's candidate view mishandles a selected_index past its own items (15 with items 0..7); the current code returns 'none kept' there via next(..., None), and the base probably does the same. The web sources are chapter notes on DDIA and search-result summaries, not the book itself.
