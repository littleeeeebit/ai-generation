# Clothing review execution packet

These files retain actual implementation-owner executions on the local Windows host at
`d7ebf2f74246be39b4cb0767ca24a5462ad4e0a4`. They were emitted for the optimization-lab task in
review round 7, after two changes to the `tools` tree: the backend port of the lab and of these
registered flows moved from 8765 to 10765 (another session's server held 8765), and the lab's
browser check gained `tools/lab_api.mjs`. They are retained in Git with text line endings
normalized to LF and binary files copied byte-for-byte. They are not server-certified results.
No current-head claim is inferred from a verifier definition or from this explanatory text.

| Executed flow | Receipt and observations | Supporting result |
| --- | --- | --- |
| Wardrobe preview, save and export | [Emitted receipt](comic-clothing-editor/receipt.json), [browser actions and HTTP results](comic-clothing-editor/browser-clothing.json) | [Editor screenshot](comic-clothing-editor/clothing-editor.png), [downloaded PNG](comic-clothing-editor/wardrobe.png), [version-2 layered archive](comic-clothing-editor/wardrobe-layered.zip) |
| Requested page boundaries | [Emitted receipt](comic-boundary-editor/receipt.json), [browser actions and HTTP results](comic-boundary-editor/browser-boundaries.json) | [Pixel measurements](comic-boundary-editor/measurements.json), [synthetic engine calls](comic-boundary-editor/engine-calls.json), screenshots and exported PNG/SVG for all three routes in that directory |
| Dialogue generation, acceptance and export | [Emitted receipt](comic-dialogue-editor/receipt.json), browser records for [generation](comic-dialogue-editor/browser-generate.json), [acceptance](comic-dialogue-editor/browser-accept.json) and [export](comic-dialogue-editor/browser-export.json) | [Reopened episode](comic-dialogue-editor/episode-reopened.json), [export readback](comic-dialogue-editor/export-readback.json), [lettered PNG](comic-dialogue-editor/dialogue-lettered.png) and screenshots in that directory |

The three receipts contain 18 passing observations (5 wardrobe, 7 boundary, 6 dialogue) and 309
HTTP request records, all against the flow's own backend at `http://127.0.0.1:10765`. Frontend
build and backend checkout identities match the recorded execution head. The environment is
`windows-local-ai-generation-py312`, Python 3.12.14, with Playwright Chromium 149.0.7827.55. The
wardrobe export is 1702 by 2400 pixels with SHA-256
`3ad97c8955e9884b9ba0e763ba4e86b30204387f49f4534c109a07087632de14`, the same bytes as the
previous packets' exports.
All stores, character records, images and provider replies are synthetic agent-owned fixtures.
The wardrobe flow refuses providers and generation; the other flows substitute deterministic
engine/provider fixtures while exercising the production API, queue, editor and CPU export.
The boundary and dialogue receipts record their owned servers stopped. No credentials,
environment files, model weights or private records are included, and no paid call was made.

[The manifest](manifest.json) hashes every retained supporting file and identifies the
unchanged runtime input trees. The property test
`test_committed_clothing_evidence_preserves_emitted_results_and_runtime_inputs` checks one
row per flow against the registered assertions and Git runtime objects at both the recorded
commit and reviewed `HEAD`. The same assertion refuses later commits with changed or missing
runtime inputs. A later change to application inputs requires fresh evidence and a packet
update rather than relabelling these results. The test finds this packet through
[`../CURRENT`](../CURRENT), so naming a fresh packet is a document change.

Reuse at a later commit is shown only by a recorded check in [`head-checks/`](head-checks/), named
by the commit it ran at. Each record holds that commit, the seven runtime-input object ids read from
it, a zero count of uncommitted runtime-input changes, the pytest process's exit code, the
environment and the per-case JUnit outcomes of the three packet-integrity cases, the three
provider/destination guard cases and all six wardrobe inheritance cases, beside the plain pytest
output (`<commit>.txt`). The test `test_committed_head_checks_validate_the_packet_at_their_heads`
refuses a record whose commit is not in `HEAD`'s history, whose ids differ from this manifest or
from Git at that commit, whose exit code is missing or not zero, or which skipped or failed any of
those twelve exact case ids. The text of this README, and a later commit without a record,
establish nothing.

[Focused offline output](offline.txt), [JUnit cases](offline.xml) and
[execution identity](offline.json) retain the rerun at the same application head:
three provider/destination guard cases and six preview/save inheritance cases passed.
Completion reports distinguish fresh packet-integrity checks
from runtime executions reused under the current-head input comparison.

The accepted real-model drawings, four paid calls totalling USD 0.015259, two baseline
exports, failed third baseline checkpoint and explicit clothing acceptance remain the
original owner report at `f5f6bc4`, as recorded in [the clothing evidence](../../../clothing-continuity.md).
These synthetic execution packets do not establish new model quality or a new user acceptance.

Runs at this head that are not retained: the first boundary run stopped because the flow's own
backend did not answer `/pipelines` within its 180 s start-up limit (its log was empty; the host was
at about 62 % CPU from other work, and a fresh isolated bytecode compile alone has taken 147 s
here). The dialogue run after it is void: while it ran, the implementation owner's cleanup removed
files from its working directory. Both flows were then run again at the same head, one after the
other, and passed; those are the receipts retained here. The wardrobe receipt comes from the first
run.

This packet supersedes the `0f70af0` packet as the current-head evidence; [the `66b57e4`
packet](../66b57e4/README.md) stays as the record of the clothing review.
