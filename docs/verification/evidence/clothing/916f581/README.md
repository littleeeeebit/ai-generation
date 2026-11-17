# Clothing review execution packet

These files retain actual implementation-owner executions on the local Windows host at
`916f581d2f22e1efad65aaf3a636628a3b47c40d`. They were emitted for the optimization-lab task in
review round 8, after a change to the `tools` tree: the lab's attempt children (browser check,
`typeperf`, `ffmpeg` probe and contact sheet) now run in a Windows job object that ends with the
runner, and a resumed run settles any it finds before starting. They are retained in Git with
text line endings normalized to LF and binary files copied byte-for-byte. They are not
server-certified results. No current-head claim is inferred from a verifier definition or from
this explanatory text.

| Executed flow | Receipt and observations | Supporting result |
| --- | --- | --- |
| Wardrobe preview, save and export | [Emitted receipt](comic-clothing-editor/receipt.json), [browser actions and HTTP results](comic-clothing-editor/browser-clothing.json) | [Editor screenshot](comic-clothing-editor/clothing-editor.png), [downloaded PNG](comic-clothing-editor/wardrobe.png), [version-2 layered archive](comic-clothing-editor/wardrobe-layered.zip) |
| Requested page boundaries | [Emitted receipt](comic-boundary-editor/receipt.json), [browser actions and HTTP results](comic-boundary-editor/browser-boundaries.json) | [Pixel measurements](comic-boundary-editor/measurements.json), [synthetic engine calls](comic-boundary-editor/engine-calls.json), screenshots and exported PNG/SVG for all three routes in that directory |
| Dialogue generation, acceptance and export | [Emitted receipt](comic-dialogue-editor/receipt.json), browser records for [generation](comic-dialogue-editor/browser-generate.json), [acceptance](comic-dialogue-editor/browser-accept.json) and [export](comic-dialogue-editor/browser-export.json) | [Reopened episode](comic-dialogue-editor/episode-reopened.json), [export readback](comic-dialogue-editor/export-readback.json), [lettered PNG](comic-dialogue-editor/dialogue-lettered.png) and screenshots in that directory |

The three receipts contain 18 passing observations (5 wardrobe, 7 boundary, 6 dialogue) and 321
HTTP request records (37, 191 and 93), all against each flow's own backend on port 10765. The
frontend build and backend checkout identities match the recorded execution head. The
environment is `windows-local-ai-generation-py312`, Python 3.12.14, with Playwright Chromium
149.0.7827.55. The wardrobe export is 1702 by 2400 pixels with SHA-256
`3ad97c8955e9884b9ba0e763ba4e86b30204387f49f4534c109a07087632de14`, the same bytes as the
previous packets' exports.

All stores, character records, images and provider replies are synthetic agent-owned fixtures.
The wardrobe flow refuses providers and generation. The other flows substitute deterministic
engine and provider fixtures while exercising the production API, queue, editor and CPU export.
The boundary and dialogue receipts record their owned servers stopped. No credentials,
environment files, model weights or private records are included, and no paid call was made.

[The manifest](manifest.json) hashes every retained supporting file and identifies the
unchanged runtime input trees. The property test
`test_committed_clothing_evidence_preserves_emitted_results_and_runtime_inputs` checks one row
per flow against the registered assertions and Git runtime objects at both the recorded commit
and the reviewed `HEAD`. The same assertion refuses later commits with changed or missing
runtime inputs. A later change to application inputs requires fresh evidence and a packet
update rather than relabelling these results. The test finds this packet through
[`../CURRENT`](../CURRENT), so naming a fresh packet is a document change.

Reuse at a later commit is shown only by a recorded check in [`head-checks/`](head-checks/),
named by the commit it ran at. Each record holds:

- that commit;
- the seven runtime-input object ids read from it;
- a zero count of uncommitted runtime-input changes;
- the pytest process's exit code;
- the environment;
- the per-case JUnit outcomes of the three packet-integrity cases, the three
  provider/destination guard cases and all six wardrobe inheritance cases.

The plain pytest output sits beside it (`<commit>.txt`). The test
`test_committed_head_checks_validate_the_packet_at_their_heads` refuses a record when:

- its commit is not in `HEAD`'s history;
- its ids differ from this manifest or from Git at that commit;
- its exit code is missing or not zero;
- it skipped or failed any of those twelve exact case ids.

The text of this README, and a later commit without a record, establish nothing.

[Focused offline output](offline.txt), [JUnit cases](offline.xml) and
[execution identity](offline.json) retain the rerun at the same application head: three
provider/destination guard cases and six preview/save inheritance cases passed. Completion
reports distinguish fresh packet-integrity checks from runtime executions reused under the
current-head input comparison.

The accepted real-model drawings, four paid calls totalling USD 0.015259, two baseline
exports, failed third baseline checkpoint and explicit clothing acceptance remain the
original owner report at `f5f6bc4`, as recorded in [the clothing evidence](../../../clothing-continuity.md).
These synthetic execution packets do not establish new model quality or a new user acceptance.

One run at this head is not retained. The first attempt at all three flows stopped before
starting any server. Each flow's checkout check found an uncommitted change: the implementation
owner had edited a plan document after the flows were started. That edit was set aside and the
three flows were run again, one after the other. All three passed, and those are the receipts
retained here.

This packet supersedes the `d7ebf2f` packet as the current-head evidence. [The `66b57e4`
packet](../66b57e4/README.md) stays as the record of the clothing review.
