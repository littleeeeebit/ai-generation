# Review research — F4, cycle 1

Draft research before the fix of review round 6 of PR #84, written 2026-11-15. It is not a verified fact or a shared rule: the review reads it with the fix.

## Problem

F4 concerns reviewable execution evidence and its applicability to the reviewed revision. A verifier definition does not establish that it ran, and an intact historical receipt does not establish that the current runtime inputs match its execution. The invariant is that reused evidence must remain inspectable, retain its original execution identity and scope, and be refused when relevant reviewed inputs differ. [C1, C2, C5]

Trigger: recurrence, rounds 1, 2, 3, 6.

- [P1] [P1] backend/tests/test_dialogue_local_verification.py:37 — retained evidence was not rebound to the reviewed HEAD / after the wiki-maintenance commit advanced HEAD / mandatory evidence remains stale

## Failed fixes

- Round 1 added a registered browser flow and described its emitted receipts, but the repository history says their contents were unavailable to the read-only reviewer. Executable verification instructions did not supply inspectable execution results. [C1]
- Round 2 committed three execution packets, supporting files and integrity checks. According to the tracked repair history, its automated input comparison resolved only the historical execution commit; a separate manual comparison with the reviewed head was absent from the gate. Historical consistency therefore could survive a later runtime change. [C1]
- The rejected research response cited conversation:F4-review-history, which cannot serve as a repository or web source. This replacement grounds the failure chronology in docs/verification/clothing-continuity.md; that document is a recorded account, not the original reviewer transcript. [C1, C7]

## Sources

### S1 — Comic clothing continuity — review rounds 1–3

- URL: docs/verification/clothing-continuity.md
- Retrieved: 2026-11-15
- Locator: Lines 410–483, especially Review round 2 and Review round 3
- Fragment: F4 recurred because the round-1 response named emitted receipts but did not make their contents available to the read-only reviewer. Adding a runnable flow was insufficient. [...] Re-analysis of F4 found that the round-2 integrity test resolved each input only at the historical execution commit. The separate manual comparison against the reviewed head was absent from the automated gate, so a later application change could reuse stale receipts. [...] They remain owner executions pending server certification, not an asserted replacement for the server's round command or final verification.
- Applicability: Supplies a repository-backed account of both failed repair mechanisms and preserves the owner/server distinction.
- Counterevidence: This is implementation documentation; the original reviewer messages and historical code versions were not independently inspected.
- Validation: Compare this account with the current shared assertion and execute the changed/missing-input denial properties.

### S2 — Retained execution evidence assertions and denial properties

- URL: backend/tests/test_dialogue_local_verification.py
- Retrieved: 2026-11-15
- Locator: Lines 22–58 and 164–206
- Fragment: for path, oid in manifest['runtime_inputs'].items():
    for revision in (manifest['head'], 'HEAD'):
        try:
            actual = local.git_output('rev-parse', '--verify', f'{revision}:{path}').decode('ascii').strip()
        except subprocess.CalledProcessError as exc:
            raise AssertionError(f'Retained evidence runtime input missing: {path}') from exc
        assert actual == oid, f'Retained evidence runtime input differs: {path}'
- Applicability: The current implementation checks both revisions. Its callers cover three retained flows; its properties advance actual disposable repository heads for changed, missing and documentation-only cases.
- Counterevidence: Reading test source establishes intended assertions, not their execution result or completeness of the declared input inventory.
- Validation: Execute the 14 denial cases, documentation-only control and three real-packet cases; mutation-test removal of the HEAD comparison.

### S3 — SLSA v1.2 — Source: Verifying source

- URL: https://slsa.dev/spec/v1.2/verifying-source
- Retrieved: 2026-11-15
- Locator: Step 2: Check Expectations; subject.digest row; Step 3 is explicitly optional
- Fragment: subject.digest from [Step 1] | To prevent an adversary from substituting a VSA from another revision.
- Applicability: Supports the general principle that verification must bind evidence to the revision under evaluation. Located through an actual web search and subsequently fetched.
- Counterevidence: The guidance concerns SLSA source VSAs and configured trust identities. These repository receipts are owner evidence, not VSAs; direct source-provenance inspection is optional at Source L3 and above.
- Validation: Check that an unchanged historical receipt cannot qualify evidence for a changed reviewed runtime.

### S4 — Pro Git — Git Internals: Git Objects

- URL: https://git-scm.com/book/en/v2/Git-Internals-Git-Objects
- Retrieved: 2026-11-15
- Locator: Git Objects; Tree Objects
- Fragment: Git is a content-addressable filesystem.
- Applicability: Explains why file/blob and directory/tree identities can compare declared repository inputs independently of a changed commit identifier. Located through an actual web search and subsequently fetched.
- Counterevidence: Repository object equality does not describe installed packages, external services or every runtime input outside the compared objects.
- Validation: A committed change or removal within each declared input group must prevent reuse; a documentation-only commit outside them should remain eligible.

### S5 — Clothing execution packet manifest

- URL: docs/verification/evidence/clothing/66b57e4/manifest.json
- Retrieved: 2026-11-15
- Locator: head, runtime_inputs, packets and certification
- Fragment: "certification": "Executed owner receipts; independent server certification is not claimed"
- Applicability: Declares the historical execution head, seven compared runtime groups and hashes for retained packet files.
- Counterevidence: The manifest is a declaration checked by repository tests; its presence alone does not establish provenance authenticity or that every hash currently matches.
- Validation: Run the shared packet assertions against the recorded commit and reviewed HEAD and validate supporting-file digests.

### S6 — Clothing review execution packet — ownership and scope

- URL: docs/verification/evidence/clothing/66b57e4/README.md
- Retrieved: 2026-11-15
- Locator: Lines 3–7, 20–32 and 41–44
- Fragment: They are not server-certified results. No current-head claim is inferred from a verifier definition or from this explanatory text. [...] These synthetic execution packets do not establish new model quality or a new user acceptance.
- Applicability: Separates retained runtime execution, conditional reuse and prior real-model acceptance.
- Counterevidence: This packet description cannot independently certify the executions it describes.
- Validation: Keep original execution identities and ownership visible when reporting successful current-head reuse checks.

### S7 — Comic clothing continuity — final focused verification report

- URL: docs/verification/clothing-continuity.md
- Retrieved: 2026-11-15
- Locator: Lines 506–508
- Fragment: After the final test cleanup, the focused cancellation cases, legacy staging hash, outfit unit file, twelve stored-generation hash cases and three retained-evidence checks passed: `31 passed in 127.22s (0:02:07)`. The server's full suite and chained debt check were not rerun.
- Applicability: Provides historical reported counterevidence against assuming that the current repair has never been exercised.
- Counterevidence: This session did not execute or independently certify that run; the report explicitly excludes a full-suite rerun.
- Validation: Obtain the server-owned result for the focused evidence properties and required final checks.

## Claims

- C1 (source; S1): The tracked history attributes F4's recurrence first to inaccessible emitted receipts, then to a historical-only automated input comparison.
- C2 (source; S2): The inspected current test code compares declared runtime inputs at both manifest.head and HEAD, invokes that comparison for three packets, and defines changed/missing denial cases plus a documentation-only control.
- C3 (interpretation; S3): SLSA source verification checks revision identity and expected claims; this supplies a subject-binding analogy rather than certification of these local receipts.
- C4 (interpretation; S4): Git object identities support comparing declared repository contents across commits, but cannot establish equality of undeclared runtime conditions.
- C5 (source; S2, S5, S6): The retained packet declares seven runtime input groups and historical owner executions; its documented scope excludes independent server certification and new model-quality acceptance.
- C6 (source; S7): The repository reports a later focused 31-test pass including three retained-evidence checks, while explicitly excluding a full-suite and chained-debt rerun.
- C7 (interpretation; S1, S2, S3, S4, S5, S6, S7): The best-supported recovery is to verify the existing availability, integrity and reviewed-input binding mechanism before editing again. The proposed checks distinguish stale-evidence refusal from allowed documentation-only reuse; read-only inspection cannot establish their execution result or final approval.

## Core theory

Verification must associate evidence with the subject being evaluated. SLSA describes checking revision identity and expected claims; its VSA guidance supplies an analogy here, rather than a certification requirement for this project. Git's content-addressed objects support comparing declared files and directory trees across different commits. Neither principle makes an owner-written receipt independently certified. [C3, C4, C5] References: [SLSA verification](https://slsa.dev/spec/v1.2/verifying-source), [Git objects](https://git-scm.com/book/en/v2/Git-Internals-Git-Objects).

## Applicability

The manifest declares seven input groups: backend/studio, backend/tests/fixtures, frontend, tools, assets, requirements.txt and verification.json. assert_retained_runtime_inputs now resolves each at manifest.head and HEAD and refuses missing or unequal objects. All three packet checks invoke that assertion. The packet checks also inspect receipt/build identity, registered observations, HTTP statuses and supporting-file hashes. This directly addresses the documented historical-only gap while permitting documentation-only commits to reuse explicitly historical evidence. [C2, C5]

## Hypothesis

The recurring failure came from treating evidence availability, historical integrity and current applicability as interchangeable. The effective repair is retained execution output plus an enforced comparison of every declared runtime input at both the execution commit and reviewed HEAD. That comparison and denial properties already exist in the inspected code; another implementation edit should depend on the server's verification result. [C2, C5, C7]

## Counterevidence

- The current source already contains the two-revision comparison and tests for changed and missing inputs. This argues against describing the historical-only defect as still present. [C2]
- The tracked record reports a later focused run with 31 passing tests, including retained-evidence checks. This is historical reported evidence; no test was executed during this research session. [C6, C7]
- The retained packet contains actual owner receipts with execution/build identities and scoped observations. It is stronger evidence than a verifier definition, although it does not independently establish authenticity, current environment equivalence or model quality. [C5]

## Alternatives

- Require a fresh browser execution after every commit. This supplies a new execution identity but also invalidates evidence after documentation-only changes. The existing declared-input comparison offers a narrower reuse policy; fresh execution remains necessary when those inputs change. [C2, C5]
- Accept supporting-file hashes alone. Those establish consistency with the manifest but do not connect historical execution inputs to the reviewed revision. [C2, C3, C4]
- Rerun paid model generation to resolve F4. The retained synthetic flows address preview, persistence, export and related contracts; they explicitly do not establish new clothing-quality acceptance. Model generation should follow a relevant rendering change or acceptance requirement, rather than substitute for evidence applicability checks. [C5]
- Require signed SLSA attestations. The external guidance supports reasoning about subject binding, but these local owner receipts are not SLSA VSAs. Adding that infrastructure is not established as necessary by the inspected finding history. [C3, C5, C7]

## Experiment

Have the server run test_retained_evidence_denies_a_later_head_with_changed_runtime_inputs, test_retained_evidence_accepts_a_later_documentation_only_head and all three cases of test_committed_clothing_evidence_preserves_emitted_results_and_runtime_inputs in backend/tests/test_dialogue_local_verification.py. The denial table should refuse all 14 changed/missing cases across the seven input groups; the documentation-only control should accept reuse. In a disposable mutation check, removing the HEAD comparison should make those 14 denial cases fail, reproducing the earlier weakness. A real packet failure should be investigated before refreshing evidence or changing the gate. These are proposed checks, not executions performed here. [C2, C7]

## Result

Implementation-owner observations at `5c9063884d69eac59773e2c6a310d0c576d11a62`, not independent server certification: `test_retained_evidence_denies_a_later_head_with_changed_runtime_inputs`, `test_retained_evidence_accepts_a_later_documentation_only_head` and all three cases of `test_committed_clothing_evidence_preserves_emitted_results_and_runtime_inputs` passed together: `18 passed in 101.71s (0:01:41)`. The 14 changed/missing cases refused reuse, the later documentation-only control accepted it, and the three actual packets matched their retained hashes and all seven runtime inputs at HEAD. A disposable pytest-process mutation removed only the HEAD entry from the shared assertion's revision tuple; all 14 denial cases then failed with `DID NOT RAISE` (`14 failed in 53.26s`), with zero unrelated failures. The experiment checked that the tracked test-file digest and Git HEAD remained unchanged. No implementation edit or receipt refresh was indicated by these observations. This page remains a draft; the completion report separately records the real-packet check after the result-document commit advances HEAD.

## Unresolved limits

The original research session read tracked source, contracts, packet metadata and repair history, and searched and fetched the cited web sources. It did not execute the proposed checks. The Result section now adds separately identified implementation-owner experiments, not a server verification result or independent approval. No fresh browser execution, paid call or model generation was performed. The chronology still rests on the repository's account. Object equality covers only the declared inputs; it does not prove equality of installed dependencies, operating environment or external services. Independent certification and the final review disposition remain outside this draft. [C1, C2, C4, C5, C7]
