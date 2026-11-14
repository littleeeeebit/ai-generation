# Review research — F2, cycle 2

Draft research before the fix of review round 7 of PR #82, written 2026-11-14. It is not a verified fact or a shared rule: the review reads it with the fix.

## Problem

F2 breaks receipt attribution: the recorded HEAD must identify the reviewed application inputs actually exercised, subject to the contract's declared checkout conversions and trusted installed dependencies. At tools/verify_dialogue_local.py:92, a clean Git diff is treated as proof that tracked worktree contents match HEAD. With assume-unchanged set, Git can compare the committed tree with the index while omitting the changed worktree contents. The later untracked inventory cannot detect this because the file remains tracked. Repeating the same gate before receipt emission preserves the blind spot. [C1, C4, C5, C6]

Trigger: recurrence, rounds 3, 4, 5, 6, 7.

- [P1] [P1] tools/verify_dialogue_local.py:92 — the tracked-file gate trusts Git’s assume-unchanged state / when a tracked runtime file is marked assume-unchanged and then edited / the receipt can certify bytes that differ from the reviewed head

## Failed fixes

- After round 3, the repair expanded the frontend-only comparison to all tracked files outside .wiki/, added module-origin checks and guarded receipt emission. This addressed ordinary modified, staged and deleted tracked files, but untracked dependency shadows remained outside its inventory. [C2]
- After round 4, the repair inventoried ordinary and ignored untracked runtime files and isolated bytecode caches. Its checking libraries were nevertheless imported before validation. Tests created inert additions after loading the verifier, so they missed startup-time replacement of subprocess itself. [C2]
- After round 5, the repair used Python -I for the registered runner and backend child, refused nonisolated entry early and loaded the artwork helper by explicit path. That repaired the Python bootstrap boundary, but inherited Node startup settings crossed a separate process boundary. [C2]
- After round 6, the repair constructed child environments from named settings, selected absolute tool paths and constrained Git configuration and conversion behavior. Current code and behavioral Node tests support that repair's intended scope. It did not change the tracked-content measurement: Git still reads the caller's index and honors assume-unchanged. Controlling which Git executable runs and its environment does not make its index-based cleanliness result an independent content measurement. [C3, C5, C6]
- Round 7 has no correction yet. The tracked-change tests vary ordinary edits, staging and deletion, but do not vary index flags. Thus the broad assertion that every tracked runtime input matches HEAD was tested under a narrower condition: normal index behavior. [C7]

## Sources

### S1 — Current registered dialogue verifier

- URL: tools/verify_dialogue_local.py
- Retrieved: 2026-11-14
- Locator: Lines 3–43, 88–106, 120–128, 168–191, 214–266
- Fragment: "# Wiki indexes are unrelated local metadata; every other tracked input must match HEAD." The actual comparison passes "diff", "--no-ext-diff", "--no-textconv", "--quiet", head and excludes .wiki/. The separate inventory uses "ls-files", "--others" under backend, tools, frontend and assets, with named dependency/generated-output exclusions. emit_receipt calls assert_reviewed_tree before writing either output.
- Applicability: Identifies the measurement, its scope, its lifecycle callers and the downstream execution it authorizes.
- Counterevidence: The verifier already checks HEAD, import origins, untracked inputs and multiple lifecycle boundaries; it also constrains startup and child environments.
- Validation: Replace or supplement the tracked-content authority in this shared owner and verify refusal at startup and both receipt outputs.

### S2 — Recorded dialogue-verification repairs

- URL: docs/verification/dialogue-action-roles.md
- Retrieved: 2026-11-14
- Locator: Review rounds 3–6, lines 1129–1332
- Fragment: "Comparing tracked files with a commit cannot establish that all local import candidates belong to it"; "Its fixture files contain inert text and are never imported"; "No later inventory can repair an already replaced measurement mechanism." Round 6 records: "Only named platform settings and five host verification fields are inherited" and explains that isolated Git settings initially rejected a clean CRLF fixture until newline conversion was explicit.
- Applicability: Supports the repair chronology and distinguishes the fixed startup boundaries from the remaining Git measurement assumption.
- Counterevidence: These are implementation records and reported results, not experiments repeated during this research.
- Validation: Retain prior denial properties and the newline regression while adding index-state experiments.

### S3 — Checkout and startup boundary tests

- URL: backend/tests/test_dialogue_local_verification.py
- Retrieved: 2026-11-14
- Locator: Lines 71–158, 193–224, 236–284
- Fragment: The tracked-input table parameterizes "working-tree", "staged", "deleted" over seven paths. The fixture commits ordinary files to a temporary repository. Separate tests cover ignored/untracked additions, generated-output exceptions, wiki metadata, newline settings, changed HEAD and fresh-process Python startup. No test sets assume-unchanged or skip-worktree.
- Applicability: Explains why ordinary tracked-change coverage passed without testing the reported lower-boundary condition.
- Counterevidence: The tests cover real, distinct attribution failures and should remain.
- Validation: Extend the temporary-repository properties to vary index flags and independently exercise startup and final emission.

### S4 — Behavioral child-environment tests

- URL: backend/tests/test_dialogue_runtime_environment.py
- Retrieved: 2026-11-14
- Locator: Lines 27–99
- Fragment: The Node tests parameterize both "command" and "start", "require" and "import", and marker/exit behavior. A positive control establishes that the external helper executes under inherited settings; production launch checks require the reviewed entry, absent undeclared inputs and no helper marker. Other tests check absolute tool paths and fixture overrides.
- Applicability: Supports preserving the round-6 environment repair rather than attributing round 7 to unresolved NODE_OPTIONS propagation.
- Counterevidence: These tests do not establish worktree equality or Git index integrity.
- Validation: Keep these behavioral cases passing alongside the new content-boundary checks.

### S5 — Registered dialogue verification contract

- URL: docs/verification/dialogue-local-contract.md
- Retrieved: 2026-11-14
- Locator: Lines 7–17, 27–48, 61–87
- Fragment: "The trusted boundary includes these installed tools, frontend packages, Playwright Chromium, the conda environment and declared OS/user-directory settings." It "does not defend against a compromised installation or concurrent host/filesystem modification." The tracked-input promise includes staged changes and deletions, excludes .wiki/, and requires a failed check to produce no passing receipt.
- Applicability: Defines the intended invariant, operational exceptions and limits against which candidate repairs should be judged.
- Counterevidence: The broad tracked-content promise is a requirement; its presence does not prove the current implementation enforces it.
- Validation: Align the implemented content check and documented checkout policy; retain installed-dependency and concurrency limits.

### S6 — F2 cycle-1 research and recorded outcome

- URL: docs/research/review-preserve-dialogue-action-roles-f2-1.md
- Retrieved: 2026-11-14
- Locator: Hypothesis, Counterevidence, Alternatives, Result and Unresolved limits
- Fragment: "The recurring cause is an incomplete execution-input model." Its counterevidence states that literal execution solely from tracked files is outside the installed-dependency design. The Result records a contaminated pre-fix Node run and later environment checks, while retaining draft status and server-owned final acceptance.
- Applicability: Provides the earlier hypothesis and prevents repeating the already implemented environment-policy recommendation as if it solved index measurement.
- Counterevidence: Its concrete hypothesis concerned inherited Node initialization; that does not independently explain or verify round 7.
- Validation: Keep the environment controls and test the newly identified Git measurement assumption separately.

### S7 — Git update-index documentation

- URL: https://git-scm.com/docs/git-update-index
- Retrieved: 2026-11-14
- Locator: --assume-unchanged; --really-refresh; Using assume unchanged; Skip-worktree bit; Notes
- Fragment: "When the \"assume unchanged\" bit is on, the user promises not to change the file". The later qualification permits detecting a change without stat: "it is free to record the changes". The promise enables omitted checking; it does not guarantee concealment in every operation. really-refresh concerns unconditional stat checking despite assume-unchanged.
- Applicability: Explains the unsupported assumption behind interpreting a clean diff as fresh content equality.
- Counterevidence: Some operations can still detect changes; skip-worktree has a different purpose and command support varies.
- Validation: Use exact-command positive controls on installed Git, then demonstrate that changed contents cannot pass the repaired gate.

### S8 — Git v2.52.0 diff implementation

- URL: https://raw.githubusercontent.com/git/git/v2.52.0/diff-lib.c
- Retrieved: 2026-11-14
- Locator: do_oneway_diff(), lines 426–428; get_stat_data(), lines 289–321
- Fragment: "cached = o->index_only || (idx && ((idx->ce_flags & CE_VALID) || ce_skip_worktree(idx)));". Worktree examination in get_stat_data is conditional on the comparison not being cached.
- Applicability: Shows the specific tree/index/worktree mechanism behind the finding and identifies skip-worktree as a sibling case to test.
- Counterevidence: This is a versioned upstream implementation, not a measurement of the installed Git binary.
- Validation: Confirm the exact installed invocation with a committed fixture whose index flags and worktree contents are controlled independently.

### S9 — Git ls-files documentation

- URL: https://git-scm.com/docs/git-ls-files
- Retrieved: 2026-11-14
- Locator: -t status tags; -v; -z output
- Fragment: "use lowercase letters for files that are marked as assume unchanged"; "S" denotes skip-worktree. With -z, filenames are verbatim and records terminate with NUL.
- Applicability: Provides a read-only way to reject unsupported index flags without clearing them or importing runtime files.
- Counterevidence: Flag inventory reports metadata; it does not prove equality of current file contents.
- Validation: Test S and lowercase tags, combined flags, scoped exclusions and filenames containing spaces or non-ASCII characters.

### S10 — Git ls-tree documentation

- URL: https://git-scm.com/docs/git-ls-tree
- Retrieved: 2026-11-14
- Locator: Description; -r; -z; --full-tree; Output Format
- Fragment: "Lists the contents of a given tree object"; "Recurse into sub-trees." Paths ordinarily depend on the current directory; --full-tree removes that limitation. NUL output preserves filenames.
- Applicability: Supplies an expected manifest from the requested commit rather than the mutable index.
- Counterevidence: Listing committed entries alone does not inspect current filesystem contents or untracked additions.
- Validation: Compare every in-scope expected entry with a fresh filesystem read and retain separate unexpected-input checks.

### S11 — Git hash-object documentation

- URL: https://git-scm.com/docs/git-hash-object
- Retrieved: 2026-11-14
- Locator: --no-filters; --path
- Fragment: For explicit --no-filters: "Hash the contents as is, ignoring any input filter that would have been chosen by the attributes mechanism, including the end-of-line conversion." Path-aware hashing can instead transform input.
- Applicability: Distinguishes raw content measurement from Git-normalized identity and explains why a naive hashing replacement needs a checkout policy.
- Counterevidence: A raw worktree hash can legitimately differ from the committed blob after CRLF checkout conversion.
- Validation: Demonstrate correct treatment of supported text conversions and exact binary/pinned content without executing ambient filters.

### S12 — Git attributes documentation

- URL: https://git-scm.com/docs/gitattributes
- Retrieved: 2026-11-14
- Locator: Attribute precedence; text; filter
- Fragment: "$GIT_DIR/info/attributes file (which has the highest precedence)"; "Unsetting the text attribute on a path tells Git not to attempt any end-of-line conversion upon checkin or checkout." Text conversion otherwise depends on attributes, configuration and platform; clean/smudge drivers can transform content.
- Applicability: Requires a stronger verifier to distinguish approved checkout conversions from mutable local attribute/filter policy.
- Counterevidence: No local attribute/filter exploit was reproduced here. Text conversion is legitimate in this repository and cannot simply be banned globally.
- Validation: Preserve legitimate CRLF text, compare -text assets exactly and refuse unsupported transformation policy.

### S13 — Pinned asset checkout attributes

- URL: .gitattributes
- Retrieved: 2026-11-14
- Locator: Lines 1–8
- Fragment: "assets/comic/fonts/* -text", "assets/comic/layouts/* -text", "assets/comic/choice/* -text", "assets/comic/pose/* -text". The accompanying comments identify hash pins and prohibit line-ending conversion.
- Applicability: Establishes concrete repository exceptions to any general text-normalization strategy.
- Counterevidence: These rules cover named asset groups; they do not define the entire repository's text conversion policy.
- Validation: Ensure byte changes in these paths are rejected without normalization or asset rewriting.

### S14 — Git cat-file documentation

- URL: https://git-scm.com/docs/git-cat-file
- Retrieved: 2026-11-14
- Locator: Synopsis; Description; object and type options
- Fragment: "Output the contents or other properties such as size, type or delta information of one or more objects." The command separately offers filtering and text-conversion modes.
- Applicability: Allows committed blob contents to be retrieved by object identity without asking the worktree/index cleanliness machinery to judge equality.
- Counterevidence: Object retrieval alone does not measure current files; transformed output modes would introduce additional policy.
- Validation: Use raw blob retrieval and compare against fresh filesystem reads under the declared conversion rules.

## Claims

- C1 (source; S1, S5): The registered contract requires tracked application inputs outside .wiki/ to match the requested commit at guarded lifecycle boundaries, with no passing receipt after failure.
- C2 (interpretation; S2, S3): Rounds 3–5 successively repaired ordinary tracked changes, untracked runtime additions and Python bootstrap substitution; each repair initially left the next demonstrated input boundary untested.
- C3 (interpretation; S1, S2, S4, S6): The round-6 environment repair has concrete implementation and behavioral-test coverage, but does not establish tracked-content identity independently of the Git index.
- C4 (source; S7): Git documents assume-unchanged as permission to rely on a user's promise, while allowing some operations to detect changes anyway; really-refresh is documented in terms of stat checking.
- C5 (source; S8): Git v2.52.0's tree comparison selects cached behavior for CE_VALID or skip-worktree entries, bypassing the normal worktree examination path.
- C6 (interpretation; S1, S5, S7, S8): The current verifier promotes an index-dependent cleanliness result into a stronger runtime-attribution claim. HEAD checks, selected import origins, untracked inventory and repeated use of the same predicate do not supply the missing tracked-content measurement.
- C7 (source; S3, S4): Existing tests exercise ordinary tracked edits, staging, deletion and separate startup boundaries, but do not set assume-unchanged or skip-worktree.
- C8 (interpretation; S1, S3, S7, S8, S9): A conservative read-only flag gate can reject the demonstrated index-shortcut family before execution and receipt emission, provided both assume-unchanged and skip-worktree are handled. Its guarantee is narrower than fresh content equality.
- C9 (interpretation; S1, S5, S8, S10, S11, S14): A stronger repair should derive expected entries from the requested commit and compare freshly read filesystem contents with committed blobs independently of index shortcuts, while preserving staged-change and unexpected-input requirements.
- C10 (interpretation; S2, S5, S11, S12, S13): Independent content verification needs an explicit conversion policy: legitimate Windows text conversions must remain supported, pinned -text assets require exact comparison, and ambient attributes or filters must not silently define equality.
- C11 (source; S5, S6): The declared verification boundary trusts installed tooling and dependencies and excludes compromised installations and concurrent host/filesystem modification; it does not promise execution exclusively from tracked files.
- C12 (interpretation; S1, S2, S3, S5, S7, S8): The decisive validation must vary index metadata independently of HEAD and current contents, exercise the actual gate and receipt paths, preserve prior regressions and finish with a new server-owned current-commit runtime check. These experiments remain proposed, not executed in this research.

## Core theory

Git's assume-unchanged mechanism relies on a user's promise about the file; it is not content attestation. Git may still notice a change in some operations, so the claim is that inspection can be omitted, not that the flag universally hides changes. The versioned Git implementation explicitly selects cached comparison for CE_VALID or skip-worktree entries. These documented and implemented conditions explain why independently checking HEAD identity, path origin and untracked names cannot establish tracked-content equality. See [git-update-index](https://git-scm.com/docs/git-update-index) and [Git's diff implementation](https://raw.githubusercontent.com/git/git/v2.52.0/diff-lib.c). [C4, C5, C6]

## Applicability

The affected owner is assert_reviewed_tree(), shared by runner startup, backend startup, post-build checks, helper loading and the receipt emitter. Its tracked gate should establish content identity independently of caller-controlled index shortcuts. The recommended direction is to enumerate expected paths and object identities from the requested commit, read current filesystem contents afresh and compare them with committed blobs under a narrowly defined checkout-conversion policy. Keep the existing staged-change rejection and untracked inventory, because they enforce additional contract requirements. Read-only rejection of assume-unchanged and skip-worktree entries is a useful immediate guard, but should not be described as a general fresh-content proof. Preserve the environment and Python repairs. [C6, C8, C9, C10]

## Hypothesis

The recurring cause is a mismatch between the strength of the attribution claim and the guarantees of its measurements. Cycle 1 correctly identified undeclared execution inputs and led to a useful environment repair. Cycle 2 exposes a separate assumption inside the measurement boundary: Git's mutable index is treated as authoritative evidence about current file contents. The verifier checks a cleanliness predicate whose semantics deliberately permit skipping worktree inspection. The hypothesis predicts that changing only index metadata can change acceptance without changing HEAD or the runtime bytes being evaluated. [C3, C4, C5, C6, C7]

## Counterevidence

- The previous fixes address distinct real defects. Current Python isolation, fresh caches, source inventories and constructed child environments should be retained; recurrence does not show those mechanisms stopped working. [C2, C3]
- The contract explicitly trusts installed Git, Node, frontend packages, Playwright, the conda environment and declared platform settings. Execution solely from tracked files is not its promised boundary. [C11]
- Git may still detect an assume-unchanged file in some operations. The installed Git version and exact registered invocation must be exercised rather than inferring universal behavior from the flag alone. [C4, C5, C12]
- The existing tests meaningfully cover normal tracked changes, untracked additions, Python startup and Node environment propagation. Their omission concerns index metadata, not an absence of all attribution testing. [C3, C7]
- This research did not reproduce round 7 or establish that a historical accepted receipt actually used changed tracked contents. The supplied review reproduction is supported by source inspection, but remains unexecuted here. [C6, C12]

## Alternatives

- Reject flagged entries before running diff: git ls-files -v -z exposes assume-unchanged through lowercase tags and skip-worktree through S/s. Parse NUL-delimited records and apply the same outside-.wiki/ scope. This is the smallest conservative repair for the demonstrated index-flag family and requires no mutation of the user's index. It rejects unchanged flagged files too; that must be an explicit unsupported-checkout policy. It remains narrower than independent content verification. [C8]
- Clear assume-unchanged automatically: this changes user metadata, addresses only one flag and leaves the verifier dependent on subsequent index-based measurements. Prefer refusal or independent content comparison. [C8, C9]
- Run update-index --really-refresh: its documented guarantee concerns stat refresh despite assume-unchanged. That is not a documented guarantee of independent byte comparison for every input, and it does not establish a complete policy for skip-worktree or conversions. Do not use it alone as attribution proof. [C4, C9]
- Replace diff with status, diff-files or diff-index: another index-based command does not by itself remove the identified trust assumption. Require an demonstrated content-reading guarantee rather than a command-name change. [C5, C9]
- Hash every worktree file without filters and compare directly with committed object IDs: this avoids index shortcuts but can reject legitimate Windows CRLF checkouts. Conversely, ordinary path-aware Git hashing can apply attributes and filters. Define supported transformations explicitly; never normalize pinned -text assets or arbitrary whitespace. [C9, C10]
- Execute an independently materialized commit snapshot: this could remove dependence on the current worktree, but requires remapping backend imports, frontend dependencies and source-origin checks. Direct content verification is the smaller first architectural change within the existing registered flow. [C6, C9, C11]
- Change build markers, browser timeouts or dialogue rules: none explains a clean tracked diff over changed runtime contents. The marker records a commit label after building; it cannot repair an incorrect source measurement. [C6]

## Experiment

Proposed checks only; none were run here. First use the existing disposable reviewed_repo fixture and installed supported Git executable. Commit a harmless backend/runtime.py, mark it assume-unchanged, then edit its contents. Record HEAD, the flag tag, the actual freshly read contents and the exact production diff command's exit code. The decisive negative control is changed contents plus a zero diff exit code plus current guard acceptance. Repeat with skip-worktree, both flags together, and flagged deletion; record actual behavior rather than assuming every variant is hidden. Exercise assert_reviewed_tree, run_flow, serve and emit_receipt. A refused startup must precede attempt resources or production imports; a refused emitter must create neither receipt.json nor a local-evidence block. Independently test a change introduced after a successful initial gate so final-boundary coverage cannot pass merely because startup already failed. For the recommended content comparison, keep HEAD and current bytes fixed while toggling flags: changed contents must always fail, and unchanged flagged contents may either pass after actual comparison or fail under an explicit conservative policy. Cover staged changes with a restored worktree, missing files, unsupported file types, paths containing spaces and non-ASCII characters, and mismatches with equal file length. Preserve clean Windows CRLF text acceptance, exact pinned-asset comparison, allowed .wiki metadata, ignored-source rejection and startup/environment regressions. Add a harmless local attributes/filter case to show that unexpected conversion policy is rejected rather than executed or silently trusted. Finally, after the fix is committed, have the server run affected tests and the complete registered API/browser flow against that exact commit. Any contaminated negative-control receipt remains invalid. [C8, C9, C10, C12]

## Result

Draft implementation observations, 2026-11-14, against pre-repair commit `f6f8e0c66da48117e7a058e76ffb3f06635ce587`: the installed executable reported `git version 2.41.0.windows.1`. The existing disposable fixture reproduced all six proposed edit/deletion controls for assume-unchanged, skip-worktree and combined flags. The observed tags were `h`, `S` and `s`; every exact production diff returned 0 despite freshly read changed contents or a missing file. The old shared guard accepted every case, and its unit emitter wrote an output in every case. These are invalid unit boundary controls, not API/browser receipts or acceptance evidence. The agent-owned record is `C:/Users/dasdk/AppData/Local/Temp/dialogue-index-inputs-20261114/experiment-result.json`.

The repair compares fresh regular-file bytes with raw committed blobs, separately compares staged entries, and inventories unexpected source names from the filesystem. `test_index_flags_do_not_hide_runtime_content_changes` covers all four guarded interfaces across eight flag/change cases. `test_a_late_hidden_edit_cannot_certify_an_initially_clean_run` independently covers four final-boundary cases. The affected-file run completed with `136 passed in 514.38s (0:08:34)`, including staged-but-restored content, same-size/time edits, spaces/Unicode, pinned bytes, unsupported types, conversion-policy refusal without filter execution, object replacements, unreadable inventory and prior startup/environment regressions. During cleanup, four intermediate unchanged-flag cases were folded into `test_content_verdict_is_independent_of_index_flag_changes`; its two stronger cases passed in 3.74 seconds, holding HEAD and bytes fixed while varying all four flag states. Two preliminary selected diagnostic sessions were interrupted after their case bodies stopped advancing; no completed pass verdict is claimed for either. Fix source commit `d6f292356d418034d1e98d3c224c14ca06872ecd` committed this draft with the implementation; its actual committed-checkout guard passed in 11.095 seconds. These are bounded implementation observations; this research remains a draft, and the post-commit registered flow and final verification remain server-owned and pending.

## Unresolved limits

The original draft was based on repository reads, the supplied review chronology and primary-source web research; the later implementation experiments are separated in Result. Historical repair results were not independently repeated for every old commit, and the earlier pr_diff read failure did not establish a complete historical diff audit. The installed Git version is now measured separately from the cited v2.52.0 source. Supported conversions are deliberately narrow: ordinary UTF-8 LF text may use CRLF on Windows; pinned assets remain exact and unexpected attribute/filter policy is refused. The baseline manifest contained 518 non-wiki blobs totaling about 64 MB, fitting a serialized batched read well below the machine's RAM limit. These checks do not eliminate concurrent modification between checking and use, attest installed dependencies, or establish current-commit browser/API acceptance before the server runs it. The research interpretation remains a draft. [C10, C11, C12]
