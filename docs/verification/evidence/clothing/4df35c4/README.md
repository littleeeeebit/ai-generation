# Clothing review execution packet

These files retain actual implementation-owner executions on the local Windows host at
`4df35c40b939ecb7dcc832340433ce9af616d0df`. They were emitted for the assembled-style task, whose
frame-style, inner-border and review cut changes (F1, then `bb5dd4f` in review round 2) altered `backend/studio`, and are retained in Git with text line endings normalized to LF and binary files
copied byte-for-byte. They are not server-certified results.
No current-head claim is inferred from a verifier definition or from this explanatory text.

| Executed flow | Receipt and observations | Supporting result |
| --- | --- | --- |
| Wardrobe preview, save and export | [Emitted receipt](comic-clothing-editor/receipt.json), [browser actions and HTTP results](comic-clothing-editor/browser-clothing.json) | [Editor screenshot](comic-clothing-editor/clothing-editor.png), [downloaded PNG](comic-clothing-editor/wardrobe.png), [version-2 layered archive](comic-clothing-editor/wardrobe-layered.zip) |
| Requested page boundaries | [Emitted receipt](comic-boundary-editor/receipt.json), [browser actions and HTTP results](comic-boundary-editor/browser-boundaries.json) | [Pixel measurements](comic-boundary-editor/measurements.json), [synthetic engine calls](comic-boundary-editor/engine-calls.json), screenshots and exported PNG/SVG for all three routes in that directory |
| Dialogue generation, acceptance and export | [Emitted receipt](comic-dialogue-editor/receipt.json), browser records for [generation](comic-dialogue-editor/browser-generate.json), [acceptance](comic-dialogue-editor/browser-accept.json) and [export](comic-dialogue-editor/browser-export.json) | [Reopened episode](comic-dialogue-editor/episode-reopened.json), [export readback](comic-dialogue-editor/export-readback.json), [lettered PNG](comic-dialogue-editor/dialogue-lettered.png) and screenshots in that directory |

The three receipts contain 18 passing observations and 318 HTTP response records. Frontend
build and backend checkout identities match the recorded execution head. The environment
is `windows-local-ai-generation-py312`, Python 3.12.14, with Playwright Chromium
149.0.7827.55. The wardrobe export is 1702 by 2400 pixels with SHA-256
`3ad97c8955e9884b9ba0e763ba4e86b30204387f49f4534c109a07087632de14`.
All stores, character records, images and provider replies are synthetic agent-owned fixtures.
The wardrobe flow refuses providers and generation; the other flows substitute deterministic
engine/provider fixtures while exercising the production API, queue, editor and CPU export.
The receipts record both owned servers stopped. No credentials, environment files, model
weights or private records are included.

[The manifest](manifest.json) hashes every retained supporting file and identifies the
unchanged runtime input trees. The property test
`test_committed_clothing_evidence_preserves_emitted_results_and_runtime_inputs` checks one
row per flow against the registered assertions and Git runtime objects at both the recorded
commit and reviewed `HEAD`. The same assertion refuses later commits with changed or missing
runtime inputs. A later change to application inputs requires fresh evidence and a packet
update rather than relabelling these results.

[Focused offline output](offline.txt), [JUnit cases](offline.xml) and
[execution identity](offline.json) retain the rerun at the same application head:
three provider/destination guard cases and six preview/save inheritance cases passed.
Completion reports distinguish fresh packet-integrity checks
from runtime executions reused under the current-head input comparison.

The accepted real-model drawings, four paid calls totalling USD 0.015259, two baseline
exports, failed third baseline checkpoint and explicit clothing acceptance remain the
original owner report at `f5f6bc4`, as recorded in [the clothing evidence](../../../clothing-continuity.md).
These synthetic execution packets do not establish new model quality or a new user acceptance.

The first wardrobe run at this head stopped after 90 seconds waiting for the editor's
correction prompt while the backend had not yet answered its comic dependency check; the same
command rerun at the same head passed and is the receipt retained here. The boundary and
dialogue receipts come from the first run.

This packet supersedes the `6e8eabf` packet as the current-head evidence; [the `66b57e4`
packet](../66b57e4/README.md) stays as the record of the clothing review.
