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

The timeline branch's execution owner ran the wardrobe, boundary and dialogue editors at
`70071ab73a638974831fc212f85d767ac3f58c36` on Windows with Python 3.12.14 and Chromium
149. Each used its own disposable store. The wardrobe editor retained the red jacket after
reopening and exported a 1702 × 2400 PNG. All three boundary routes preserved the requested
frames. The dialogue editor reopened the saved lines and checked the lettered export.
The receipts recorded 37, 188 and 90 HTTP responses respectively, and all 18 assertions passed.

After the round gate changed, the execution owner repeated the same three flows at
`923dedb868f26cb28ebb0aa4240d740922df9012`. The wardrobe, boundary and dialogue editors
recorded 39, 188 and 91 responses respectively. All 18 assertions passed on these inputs.

The World branch's measurements at `1076cd6` describe its earlier runtime.
[Optimization-lab run](evidence/clothing/28554b5/README.md) · [Earlier wardrobe run](evidence/clothing/66b57e4/README.md)

The tracked pointer contains the SHA-256 digest of the current review archive. The owner
stores the archive as `results/clothing/<digest>.zip` under `artifacts/review` or a mounted
`WIKI_VERIFICATION_ARTIFACTS` directory. It contains the original observations, browser
actions and requests, screenshots, synthetic exports, and focused test outcomes. [Archive digest](evidence/clothing/CURRENT)

The packet tests verify the archive digest and the hashes of its individual exhibits. They
match the recorded commit and the candidate against all seven groups of inputs, including
the application, frontend, verifier tools, fixtures, assets, dependencies and flow registration.
A change to any group requires fresh measurements.

The archive also contains the machine record of a later check against the same inputs.
For each recorded check, the tests require a commit in the candidate’s history, the recorded
Git objects, a clean runtime tree and a passing result for every required case. There are
three flow receipts, three destination checks and six wardrobe request variants.
`test_head_check_cases_are_every_collected_variant` checks that list against pytest collection.
The owner supplies these results for independent review. The server owns final verification.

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
