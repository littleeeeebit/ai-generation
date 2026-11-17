# Registered comic wardrobe verification

`comic-clothing-editor` in `verification.json` runs the production API and editor from the
requested commit, with a freshly built frontend carrying that commit's marker. It reuses
`tools/verify_dialogue_local.py` for checkout validation, environment isolation, process
ownership and the inspectable `local-evidence` receipt. The browser actions are in
`tools/verify_comic_clothing.mjs`.

The fixture is an agent-authored character, a single imported synthetic colour image and a
one-page episode. It is data-contract evidence, not model-generated clothing-quality evidence.
It has no user records, credentials or models. Provider calls and generation jobs are refused
before execution. PNG and layered export use the production CPU writers without a queue job.

## Assertions

- Both preview request forms preserve an omitted stored wardrobe, accept a replacement and
  honour an explicit clear. Each of six cases compares actual preview prompts and input hashes
  against a saved and reopened document through the isolated HTTP API.
- The browser opens Comics, selects the imported panel, opens its actual character-correction
  prompt, edits lighting, saves and reopens. The scoped red jacket survives while the sheet's
  blue sweater remains unchanged.
- A current layered archive reports version 2, imports into the disposable store and retains
  its wardrobe. The editor's actual PNG download is 1702 by 2400 pixels. A screenshot, archive,
  downloaded PNG hash and API/action observations accompany the inline receipt.
- The requested commit, backend imports and built frontend agree, browser errors are absent,
  and both server processes exit under the runtime's existing cleanup.

The receipt includes the head, build identity, environment identifier, scope, browser tool,
HTTP observations and observed actions. The attempt directory supports those observations;
an ignored path by itself is not a passing receipt. `WIKI_VERIFICATION_*` identity values are
provided by the owner running the flow. The flow never claims that an implementation-owned
run is a server-certified result.

## Retained execution results

The [committed execution packet](evidence/clothing/d7ebf2f/README.md), named by
[`evidence/clothing/CURRENT`](evidence/clothing/CURRENT), contains the actual
emitted receipts for all three registered flows at `d7ebf2f` (rerun after the optimization-lab
change altered `backend/studio` and `tools`, last by moving the flow backend to port 10765 and
adding the lab browser check's API reader; the review-time [`66b57e4` packet](evidence/clothing/66b57e4/README.md)
is kept), their browser action/request
records, screenshots, synthetic exports and focused offline output. These are execution
results, separate from the verifier source. Each file has a SHA-256 entry in the packet
manifest. The owner and the absence of independent server certification are explicit.

The packet records Git object identities for the application, frontend, tools, fixture data,
assets, dependencies and flow registration. Its three-case property test checks those
identities at both the recorded commit and the reviewed `HEAD`, equal build/execution heads,
complete passing observations and the retained file hashes. The shared assertion refuses
reuse when any recorded input differs or is missing at `HEAD`. A future runtime change
therefore requires fresh evidence and an updated packet; a documentation-only head remains
eligible when all seven runtime inputs are identical.
This permits review of unchanged runtime results after an evidence-only commit without
pretending that the earlier run used the later commit. A fresh final-head run is supplied
only when it was actually executed; repair responses distinguish fresh checks from results
reused under this gate. Committing an emitted receipt would itself create another head.
The server still owns independent certification and final verification.

Reuse at a later commit also needs an inspectable machine result: a record under the packet's
`head-checks/` directory, written by an actual run of the packet-integrity, guard and wardrobe
cases at that commit, with the commit's runtime-input ids and per-case outcomes. The test
`test_committed_head_checks_validate_the_packet_at_their_heads` holds every record to the packet
manifest and to Git at the recorded commit. Every required case is an exact collected id (three
flows, three destinations, three wardrobe forms in both document modes), and
`test_head_check_cases_are_every_collected_variant` keeps that list equal to what pytest collects.
Its eleven-form denial table refuses a commit outside `HEAD` history, another packet, a changed,
missing or extra runtime input, an uncommitted tree, a skipped flow case, a skipped offline case,
one variant of a parametrized case standing in for all, a failed case and an empty case list.

The denial regression uses disposable Git repositories and advances their actual `HEAD`
after recording a manifest. Its table changes or removes an input in each of the seven
recorded categories and requires refusal in all 14 cases. A separate later documentation
and wiki commit remains accepted. These exercise the same assertion as all three retained
flow receipts and their shared offline result, without modifying real application inputs.

## Reuse and limits

The real GPU drawings, three current exported pages, reference comparison and explicit visual
acceptance recorded in `clothing-continuity.md` are reused implementation-owner observations
from before review round 1. The round-1 repairs change storage, archive versioning and preview
inheritance; they do not change sampling, composition prompts, masks, correction settings or
retry limits. No new paid request or art-generation run is required to check these repairs.
Those historical results retain their original owner, commit history, image hashes, failed
baseline and visual limits. They are not relabelled as a fresh current-head GPU run.

Focused offline properties additionally run both supported archive versions against the
current importer and a frozen version-1 reader, and run both base page/state writers across
current pages, retained pages, the saved script, two saved results and a replaced script.
The completion report names the executed tests and current-head runtime identity. The server
owns its round command, independent certification and final verification.
