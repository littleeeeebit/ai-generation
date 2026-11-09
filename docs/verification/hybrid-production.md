# Unified hybrid comic workflow — implementation evidence

This records implementation and bounded isolated acceptance. The production editor route uses
the shared recipe in `comic/hybrid_service.py` and `recipes/hybrid.py`.
The renderer selector and older generation routes are retired for new work. The earlier
three-page supervised comparison remains separate evidence in `hybrid-page-trial.md`.

## Isolated editor run, 2026-11-03

The backend readiness response identified instance `a726c4aa-4ff3-4e6a-b74e-a736f920667a`
and the absolute model directory `artifacts/romcom-approved/data/models`. A separate shared
dependency check found MOSS Base, its encoder/configs/VAE, CharRef, Anima, SnapRef v2a-pre2,
SAM, PixAI, face YOLO and RTMW present there. Later backend restarts get new instance IDs.
No normal-backend destination is inferred from this scratch installation.

The agent prepared a separate one-page episode from its approved first-date script, bound
the previously approved sheets and exact artist tag `@wagashi \(dagashiya\)`, and operated
the normal Comics editor: open episode, open Details and This page, select the first panel,
then Draw. All GPU steps run through the registered queue recipe. No paid provider runs,
experiment mask/crop/head/balloon coordinates or successful-render mocks are used.

The agent inspected these actual failures and repaired the shared code:

- Job 257 produced three frames for four scripted panels and painted numeric panel labels.
  The recipe paused before segmentation or correction. The prompt compiler now uses natural
  positional labels, actor names and readable camera descriptions, without numbered panels or
  internal cast IDs. The original output remains saved.
- Job 258 produced four frames, but the detector returned two. Pixel inspection showed the
  lower gutter contained values 244–247, below the former near-white threshold. The detector
  now recognizes near-white gutters with neighboring frame ink and tolerates small intrusions.
  It also recognizes the earlier continuation pages. A synthetic regression includes shaded
  gutters, an intruding silhouette and white scenery that must not become another frame.
- The editor resumed job 259 from job 258's saved composition, without another MOSS draw.
  Segmentation paused on the final panel's faceless boy: a body-centred head estimate landed
  about seven crop pixels outside his tilted face. Actual RTMW landmarks identified his head;
  the shared seeding code now uses those landmarks and RTMW's calibrated raw-score threshold.
  The mask safety check was retained. All crops, masks and failed inputs remain managed artifacts.
- Job 260 resumed the same composition and cached crops. All six foreground people passed
  segmentation and assignment, followed by six actual reference-guided Anima corrections,
  managed composition/cuts and automatic Korean lettering. It took 365.958 seconds and peaked
  at 7.61 GiB allocated VRAM. No experiment mask or lettering coordinates were imported.
- Jobs 261 and 262 rechecked those same images without generation steps. Masked final tags
  supply verified identities for staging, including the faceless lead. Reusing the registry's
  existing small-model GPU handoff reduced this recheck from 358.577 to 46.192 seconds;
  peak allocated VRAM was 1.19 GiB in the latter. No artwork changed.

The first automatic page exported through the actual editor as PNG, PDF and CBZ. Readback
verified 1702 × 2400 PNG, one-page PDF and a CBZ containing the identical PNG and ComicInfo.
Visual inspection found six fitted Korean lines, visible speaker tails and no protected-head
intersections. Minor hair/clothing drift and stiff gestures remain; this is no perfect-identity claim.

The approved second page used a separate agent episode. Job 263 produced the correct four
frames and eight actual Anima corrections in 632.566 seconds, at 7.58 GiB allocated peak.
Final assignment paused because one incidental `white_shirt` tag competed with four distinguishing
boy tags. Actual masked-image readback confirmed zero overlapping person-mask pixels and
clear hoodie/trouser/hair evidence. Assignment now requires a clear evidence lead and still
refuses ties or weak distinctions. Job 265 reused all saved images, completed in 32.294 seconds
with zero generation steps, and placed all seven lines. PNG/PDF/CBZ exports are ready and the
actual PNG was inspected. The background remains a shopping street through the bookshop
discovery beat; this visible source drift was retained rather than concealed by an art reroll.

A resume bug was also found: changed input hashes could silently start another composition.
Job 264 was cancelled after one sampling step; it saved no new composition. Resume now finds
a matching retained attempt or refuses before submission. A newer unrelated attempt cannot
hide matching checkpoints. Only an explicit Draw action starts a new composition. Fresh runs
are no longer marked as resumed when collecting timing estimates.

The third page exposed further shared failures. Job 266's actual source contained an extra head;
face detection found it although body detection counted only two people. The shared workflow
now refuses excess heads early and its compiler states each character appears once per frame.
Job 267 tested that compiler change and produced the correct head count. Its next pause came
from an occluded shoulder: one torso landmark and a detected head were reliable, but the
former two-torso-landmark requirement refused the figure. Shared seeding now accepts one
verified torso point plus a verified head, retaining mask coverage and neighbour exclusion.
Job 268 resumed that same composition, completed seven actual corrections in 378.676 seconds
at 7.61 GiB allocated peak, and paused on a final balloon reading-order collision. Job 269
retained the proposed placement and diagnostics without generation steps. Those diagnostics
showed that a cropped faceless figure's mask fallback protected most of his torso as a head,
pushing the first balloon too low. Head protection now prefers verified RTMW head landmarks
before that conservative fallback. Job 270 reused the same artwork and completed automatic
lettering with zero generation steps. All four panels reached review.

Through the normal editor, Run to end then accepted the current third-page art and lettering,
skipped the disabled/irrelevant post stages and completed PNG/PDF/CBZ. Its recorded generation
and provider job list is empty. The retained source is 1024 × 1440, and the exported PNG is
1702 × 2400; the one-page PDF opens and the CBZ contains the identical PNG plus ComicInfo.
Independent actual-image readback verified zero changed pixels outside each of seven correction
masks and outside the page's combined masks. The final six Korean lines were inspected without
manual placement edits. The three-page automatic reader is visible, with checked full-resolution
links and right-to-left keyboard navigation. Static poses and minor clothing/shoe drift remain.

Run outputs and the browser controller are under `artifacts/romcom-approved/results/hybrid-production/`
and `artifacts/romcom-approved/hybrid-production.mjs`, outside Git. The receipt does not yet
claim automatic parity with every supervised trial or a normal-store comic render. The initial
Run to end check reuses completed art and manually
accepted agent-authored script/layout fixtures; it does not exercise paid script/layout providers
or establish a new multi-page orchestration render run; the later fresh two-page check below
supplies that separate evidence.

The editor was operated at 1440 and 400 px. Actual MOSS composition and per-character Anima
prompts, including the exact artist tag, are visible. Retired pose, continuation and unifying
generation controls are absent, while historical images remain available. Document and scroll
widths match at both sizes and no browser page error occurred. A panel edit now retires the
whole page's preview; dialogue edits and retired controls do not change its artwork inputs.

Agent-authored manual script/layout preparation was also exercised. The first-page fixtures
pass preflight without paid providers and preserve its stored images, masks and head protection.
The second-page script was refused by existing shot-variety validation; that check was not
weakened. Third-page preparation passed. One export harness was retired by the concurrent fixture
revision change; the subsequent Run to end used the current revision and verified all three
formats. Harness timing/readback bugs did not trigger replacement artwork.

## Focused checks so far

The later fixture migration keeps saved pre-hybrid art, candidates, identity retries, colour
matches and unifying results as historical records instead of queuing retired generators.
Existing selection, sheet-copy refresh, staleness, layered rollback and frozen-reader recovery
checks remain. Obsolete per-panel sampling/expansion tests are retired; current recipe tests
check that old candidate counts still produce one shared page and that saved candidates can
be selected with CharRef absent, without queuing a job. A new validation regression refuses
an unresolved panel before any page work is submitted. Preview uses the same named LoRA-limit
validation. A hybrid character-name refresh correctly reports its effect on composition.

`python -m pytest backend/tests/test_comic_colour.py backend/tests/test_comic_layouts.py backend/tests/test_comic_script.py backend/tests/test_comic_post.py backend/tests/test_comic_moss.py backend/tests/test_comic_moss_page.py backend/tests/test_cfg_tail.py -q --tb=short --maxfail=3`
passed 153 cases in 156.32 seconds. The prompt/style/hybrid-API set passed 72 cases in 96.53
seconds. The export set with its two associated reference/script checks passed 14 cases in
94.69 seconds. The candidate set passed 21 cases in 38.90 seconds. The identity set passed
11 cases with two remaining obsolete generation setups; those were rewritten to seed saved
unchecked candidates, and their focused recovery check then passed both cases in 8.72 seconds.
Subsequent frame/foreground regressions passed 35 helper cases in 12.15 seconds.
After those changes, the helper/hybrid-API/identity/history/CFG set passed 63 cases in
84.81 seconds. Regenerated API types and the frontend build passed; lint exited 0 with the
same six unrelated warnings. The build retains the existing Vite configuration and chunk warnings.

A new isolated two-page, six-panel bakery-walk episode, with a newly generated and editor-saved
Anima portrait, exercised fresh Run to end generation. Job 272 saved source 338 and paused on
background-person counting. The actual distant passer-by was 17% of the main figure's area,
29% of its width and 60% of its height. Foreground comparison now uses all three measurements;
cropped and shorter comparable companions still stop the workflow. Job 273 resumed the same
source and exposed a 12-pixel background face beside a 205-pixel foreground face. Tiny heads
are filtered at foreground scale; comparable and duplicated heads remain guarded. Job 274
reused source 338 and completed its corrections and automatic lettering. Job 275 composed page
two, source 352. Its three frames are correct, but a sloping vertical gutter defeated the
straight-column parser. Closed-outline extraction now preserves actual polygons and uses the
existing RTL ordering helper. The actual source and synthetic slanted-gutter regression were
checked. Job 276 resumed the same second-page source and completed its corrections and
lettering. The original Run to end then finished all stages and PNG/PDF/CBZ, with no browser
errors and no paid-provider jobs. Independent download verification found two 1702 × 2400
PNGs, two PDF pages, and byte-identical PNGs in the CBZ with ComicInfo. Each of the six actual
corrections and both final composites has zero changed pixels outside its masks. The complete
run's jobs saved exactly two MOSS compositions: artifacts 338 and 352. All recovery reused
them. Both exported pages were visually inspected: the new character's bangs, brown eyes and
black jacket follow the portrait; Korean text is readable, faces are clear and tails point
toward the speaker. The lower outfit varies because the portrait and saved tags do not define
it. This is an isolated automatic acceptance fixture, separate from the approved date draft.

That actual multi-page stop also exposed a frontend error: completed page-one candidates hid
Retry for a failed page two. The editor now asks for candidate selection only while a candidate
actually remains unselected. Its visible Retry was used to resume the retained page. Failed
frame and people checks now retain the raw source and detections before validation. All new
evidence remains in `artifacts/romcom-approved/results/hybrid-production/new-two-page/`.

The hybrid helper/service tests cover image-derived frames, unique assignment, faceless head
seeding, mask safety, text-cleanup refusal, managed artifact kinds/bounds, unchanged pixels,
durable placement, resume, obsolete-run ownership and configured model-directory validation.
The later helper runs passed 30 and 31 cases as regressions were added. The earlier combined helper, SnapRef and selected image
editing run passed 42 cases; the newly added cases have their separate focused results.

`npm run gen:api` regenerated committed API types against the scratch backend on 8765.
`npm run build` passed after retiring old controls and adding actual request previews, with the
existing Vite configuration and chunk-size warnings. `node --test src/comic/doc.test.ts` passed
43 cases. `npm run lint` exited 0 with six existing warnings outside changed files. The combined
hybrid/API/cast/dependency set passed 83 cases before subsequent focused additions. The broader
comic/helper/API pass reached 88 passing cases and one lifecycle-test scheduling race; that test
now waits for the source pipeline to enter before editing. The subsequent focused command
`python -m pytest backend/tests/test_comic.py backend/tests/test_comic_hybrid.py backend/tests/test_comic_hybrid_api.py backend/tests/test_comic_cast.py backend/tests/test_comic_dependencies.py -q --tb=short --maxfail=3`
passed 140 cases in 145.70 seconds. The dependency browser regressions passed five cases,
including late episode/backend responses and failed readiness/preflight refreshes.
The current single-workflow native desktop check also passed on agent-owned episode
`9f5fc4de-34f1-4f16-b750-5be6c5eda144`. Nonsecret readiness identified backend instance
`81811a5b-daee-44b5-9800-709ec3ad17ec` on port 17851 and the resolved normal model directory
`C:\Users\dasdk\PycharmProjects\ai-generation\models`. CharRef was valid there; the pinned
SnapRef preview was installed into that confirmed directory with the existing fetch tool.
The open editor's Recheck then reported all twelve dependencies ready on the same instance,
without an episode edit or backend restart. Through actual native browser controls the agent
generated two Anima engine-2 portraits at 2:3, selected each candidate and saved both sheets.
Each save cleared only its corresponding unfinished-slot blocker. Reload retained both sheet
bindings and first references, and the no-lead blocker was absent. The guarded harness made
no out-of-scope requests and reported no page errors. Its screenshot was visually inspected.
This proves normal-backend readiness and cast persistence, not a normal-store comic render.
The report and screenshot are `artifacts/moss-readiness/results/normal-hybrid-desktop-report.json`
and `normal-hybrid-desktop-saved.png`, outside Git. `node tools/normal_moss_check.mjs` exited 0:
`PASS: normal native app readiness refresh and two durable sheet saves verified by agent`.

## Recovery and final focused audit

The real editor rechecked external CharRef removal and restoration on the scratch backend.
Candidate generation, page redraw, saved-step processing and Run to end were disabled while
the file was absent. Recheck restored readiness without an episode edit; artwork IDs and
sheet bindings stayed unchanged. The enabled Draw stage heading is navigation, not a job.
The speaker inspector's separate redraw now shares the dependency guard. Its reversed-staging
browser contract used a synthetic read response only; it did not stand in for GPU acceptance.

Cancellation testing found an actual durability gap: the queue had saved a yielded composition,
but its generator had not returned to write the step checkpoint. Resume sampled again. A step
intent now records the owning job, output boundary, pipeline and expected count before work.
Recovery verifies the saved files and refuses ambiguous outputs. Partial deterministic cuts
can finish again; a saved composition is reused. The runner regression failed before this fix
and passed after it. Saved hybrid cuts also remain valid sources for the developer pose library.

Actual editor job 277 was cancelled, followed by a backend restart. Job 278 resumed the retained
work with zero sampling steps in 29.207 seconds. A further repeated-resume check, job 279,
exposed numerical detector drift: one SAM point changed from approximately (408.84990, 286.51032)
to (408.84769, 286.51234). Recomputed masks changed request hashes and unintentionally repeated
90 correction steps. That diagnostic output is retained alongside the earlier output. The
shared recipe now persists validated, artifact-bound segmentation before correction, rechecks
mask safety when resuming, and repeats final identity/head/lettering verification. It does not
recompute validated mask inputs. Successful pre-receipt attempts can recover their validated
analysis; incomplete analysis is never promoted. This is saved image analysis, not a page-number
lookup or hand-authored coordinates.

After the repair, actual editor job 280 resumed with zero sampling steps in 23.296 seconds,
1.18 GiB peak allocated VRAM and identical artwork IDs. Completion appeared in the editor
without reopening it. The repeated-resume regression makes the detector fail if called again
and verifies that neither composition nor reference corrections repeat. Missing, extra and
wrong-pipeline interrupted outputs have separate refusal regressions. Backend transport was
restarted during this isolated exercise; this receipt does not claim to diagnose every host
process exit.

The final editor Run to end accepted the retained pages and produced fresh PNG/PDF/CBZ exports
with no generation jobs. `verify-hybrid-recovery-final.py` checked two 1702 × 2400 PNGs, a
two-page PDF, byte-identical CBZ pages and ComicInfo, and zero changed pixels outside all six
correction masks and both composite unions. The only MOSS compositions remain 338 and 352.
Both final exported pages were inspected: readable Korean, clear heads and recognisable hair,
eyes and jacket; lower clothing and small pose/prop variations remain. Earlier downloads and
the approved date draft/comparisons were preserved. Recovery evidence is outside Git under
`artifacts/romcom-approved/results/hybrid-production/new-two-page/`, including its
`recovery-final/` subdirectory. The original automatic three-page reader remains independent.

Final focused checks, always through the existing conda environment for Python:

| Command | Result |
| --- | --- |
| `python -m pytest backend/tests/test_comic.py backend/tests/test_comic_hybrid.py backend/tests/test_comic_hybrid_api.py backend/tests/test_comic_pose.py backend/tests/test_comic_continuity.py backend/tests/test_comic_staging.py -q --tb=short --maxfail=3` | 170 passed in 250.61 s before the later segmentation receipt; its affected paths were checked below |
| `python -m pytest backend/tests/test_comic_runner.py -q --tb=short --maxfail=4` | 26 passed, two outdated fixture assertions failed; no production failure was hidden |
| `python -m pytest backend/tests/test_comic_runner.py::test_a_restart_marks_the_run_interrupted_and_resume_submits_only_what_is_missing backend/tests/test_comic_runner.py::test_a_balloon_collision_stops_the_run_at_the_balloons_until_it_is_moved -q --tb=short --maxfail=2` | Both repaired assertions passed in 64.45 s; collision now uses the actual protected head |
| `python -m pytest backend/tests/test_comic_runner.py::test_repeated_resume_keeps_validated_masks_and_never_repeats_reference_corrections backend/tests/test_comic_runner.py::test_cancel_after_a_saved_candidate_and_resume_reuses_it backend/tests/test_comic_hybrid_api.py -q --tb=short --maxfail=2` | Cancellation and twelve API cases passed; the new test's helper supplied a forbidden candidate count |
| `python -m pytest backend/tests/test_comic_runner.py::test_repeated_resume_keeps_validated_masks_and_never_repeats_reference_corrections -q --tb=short` | Corrected helper: 1 passed in 35.81 s |
| `python -m pytest backend/tests/test_comic_pose.py::test_capture_previews_the_extraction_then_saves_the_corrected_pose backend/tests/test_comic_pose.py::test_an_empty_or_thin_extraction_is_never_saved -q --tb=short` | 2 passed in 8.56 s after removing retired generation fixtures |
| `node --test src/comic/doc.test.ts tests/dependencies.test.mjs` in `frontend/` | 47 passed, zero failed/skipped |
| `npm run gen:api`, `npm run build`, `npm run lint` in `frontend/` | Passed; same Vite/chunk warnings and six unrelated lint warnings |

The final cleanup audited changed tests and callers, removed tests of retired comic sampling,
pose-control, continuation, detail, scoring and renderer branches, and folded their still-valid
storage/selection contracts into synthetic saved-art fixtures. Cancellation, restart, stale
edits, all review gates, legacy detail/source staleness, frozen-reader compatibility, pose
capture, dependency security and frontend ownership regressions remain. No test was removed
to bypass a current failure. No expired skip or xfail remained; the Windows-only stdin skip
still applies on other platforms. Generated audit inventories stay outside Git.

Repository-wide verification remains pending and server-owned. No paid call, user-data
migration, push, PR publication, merge or review was performed.

## Review round 1 repairs

F1 removed the one-person identity shortcut. Every detected person now needs positive
appearance evidence, including a sole scripted character. The shared check has two existing
recipe callers: initial reference assignment and final corrected-image verification. The
separate saved-segmentation branch now checks the saved tags and assignment before reusing
corrections; it cannot preserve an unsupported assignment from an older receipt. The adjacent
face-to-speaker identification already required positive evidence and was left unchanged.

`test_every_person_requires_positive_identity_evidence` expresses the rule across twelve
one- and two-person cases. `test_single_person_identity_failure_stops_before_acceptance`
exercises the actual recipe and queue with synthetic model transports at initial, corrected
and resumed stages. Rejected initial or final identities never reach page cuts or acceptance;
rejected saved identity retains the previous artwork and adds no outputs. These are offline
safety checks, not new GPU quality measurements.

F2 replaced consecutive top-edge grouping with recursive cuts over the complete geometry,
using the existing layout library's tier/stack rules. Scene labels follow that same traversal.
The two compiler callers are the editor preview and new page submission; both now report
unsupported structure or conflicting reading order without an internal error or queued job.
The downstream frame-outline ordering and page construction were audited separately: tests
carry mirrored tall panels, a nested stack and ordinary rows through image-derived frames
and page construction, preserving panel identities and positions. The existing slanted-frame
test also checks the prompt, using the same border tolerance as detected outline ordering.
The library's existing recursive reading and structural scoring remain unchanged. This
follows manga-craft section 2: a right-hand stack reads top to bottom before its tall left
neighbour; it must not become three full-width rows.

Before production edits, the new identity and composition properties produced nine failures
and nine passes, demonstrating both defects. After the final code and test cleanup audit:

```powershell
conda run --no-capture-output -n ai-generation python -m pytest backend/tests/test_comic_hybrid.py backend/tests/test_comic_hybrid_api.py backend/tests/test_comic_style.py backend/tests/test_comic_layouts.py backend/tests/test_comic_runner.py::test_repeated_resume_keeps_validated_masks_and_never_repeats_reference_corrections -q --tb=short --maxfail=3
```

Result: 142 passed in 115.31 seconds. The cleanup audited those five files, including all
added and changed tests. None was obsolete, superseded or duplicate: the property tables,
queue-stage refusal, preview/submission and frame round-trip checks cover different failure
boundaries. No skip or xfail needed removal.

The normal production backend ran against the new isolated store
`artifacts/hybrid-review-r1/data` on 8765, with an empty agent-owned environment file and the
model-directory junction resolving to the repository's model directory. This was a scratch
store, not the user's normal episode store. A visible browser used the production editor on
an agent-created three-panel page. The agent selected the top-right panel through the object
list, edited its prompt and opened the whole-page request. The returned and displayed prompt
retained the right-hand top/bottom stack beside the full-height left panel, and the screenshot
was inspected. No page errors or out-of-scope requests occurred. Evidence stays outside Git
in `artifacts/hybrid-review-r1/results/`; the bounded browser driver is beside it. No provider
or GPU sampling was called. This verifies editor compilation, not the image model's adherence
to the new prose. Existing GPU evidence above is not relabelled as a new generation run.
The backend and Vite listeners were stopped by their verified process IDs after the check.

`npm --prefix frontend run gen:api` produced no contract diff. The frontend build passed with
the existing Vite configuration and chunk-size warnings. The full repository gate remains
server-owned for this repair commit.

## Review round 2: compiler-version transition

The recursive compiler repair now advances the hybrid workflow version from 3 to 4.
Old composition receipts no longer match current page inputs. Explicit Resume refuses
them before submission and retains their saved requests, artifacts and page documents;
Draw is required to create a new composition. This invalidates all version-3 attempts,
including ones whose simple row layout happened to be compatible. It does not delete or
migrate their artwork.

The shared hash has three other consumers beyond explicit Resume: panel staleness,
run-to-end render planning through candidate resumability, and active worker ownership.
The transition test checks the planner and the worker's saved-output lookup, progress,
checkpoint and final commit guards. Snapshot version metadata already uses the same
constant and requires no separate change.

`test_pre_recursive_compiler_receipts_cannot_resume_or_commit` freezes the pre-repair
version-3 hash and row-only request for a tall-left/right-stack page, rather than deriving
the old version from current code. Its six cases cover failed, cancelled and completed
attempts with either a completed checkpoint or a saved output awaiting its checkpoint.
The first case failed before the version change because the API returned 202 rather than
422. All six pass after it; no new job is queued and saved files remain byte-identical.

The affected command, through the existing conda environment, was:

```powershell
conda run --no-capture-output -n ai-generation python -m pytest backend/tests/test_comic_hybrid.py backend/tests/test_comic_hybrid_api.py backend/tests/test_comic_runner.py::test_repeated_resume_keeps_validated_masks_and_never_repeats_reference_corrections backend/tests/test_comic_runner.py::test_cancel_after_a_saved_candidate_and_resume_reuses_it backend/tests/test_comic_runner.py::test_a_restart_marks_the_run_interrupted_and_resume_submits_only_what_is_missing -q --tb=short --maxfail=3
```

Result: 78 passed in 109.00 seconds. Current-version receipts still reuse saved work,
including repeated Resume, cancellation and restart. The final test cleanup audited
these three test files and retained every case: the new version-transition property
does not replace the existing same-version recovery or artifact-ownership regressions.
No obsolete test, duplicate, skip or xfail needed removal.

A visible browser exercised the real editor against the isolated store at
`artifacts/hybrid-review-r2/data`, with its own empty environment file and models reached
through a junction. The agent selected its synthetic saved page and clicked the saved-step
Resume action. The app displayed the refusal, the API returned 422, no GPU work was queued,
and the episode revision, page document and saved composition bytes remained unchanged.
The inspected screenshot and returned values are outside Git under
`artifacts/hybrid-review-r2/results/`. An initial fixture startup failed because the synthetic
document omitted its current schema marker; only that agent-owned fixture was corrected.
No user record was read or changed. Both listeners were stopped by verified process IDs.
This is recovery-boundary evidence; no new GPU generation or paid provider call was made.
The full gate remains server-owned. No API contract or frontend source changed.

## Bounded frame redraw recovery (2026-11-04)

The hybrid recipe now catches `Review` only around a frame's foreground-count,
extra-comparable-person and `face_owners` checks. It redraws that frame at most twice,
then reports the composition's frame label, the detector's reason and the redraw count.
Mask, pose, identity-assignment and lettering uncertainty still stop at their existing
checks. The whole-page composition compiler, page seed policy, layout stage, Anima
correction, SnapRef, assignment and `moss_page` renderer remain unchanged.

Each `redraw:{frame}:{attempt}` uses `t2i.moss`, the page's reference and sampling
settings, the shared style and character descriptions, and only that panel's scene
sentence. The original drawn frame is its init at strength 0.9. Its seed is the page
seed plus twice the frame index plus the attempt, modulo 2^32. Dimensions stay close
to the frame, on multiples of 16, with MOSS's 0.25 MP minimum and the existing 0.8 MP
crop budget before rounding. The existing crop, page-cut resize, full-frame mask and
`comic.hybrid_composite` steps manage artifacts and enforce unchanged outside pixels.

The original composition remains `analysis.raw`; subsequent segmentation, cleanup
and person corrections use the working page after its frame redraws. Saved
segmentation retains that working source. Partial segmentation retains each attempt's
artifact, body and face detections, time and review reason; Retry reuses those detections
and saved redraw outputs, including an output saved before cancellation interrupted
its checkpoint. The existing panel inspector displays the attempt artifacts, detection
counts and review reasons. `hybrid.VERSION` remains 4 and `HybridRequest` is unchanged.

### Actual retained page: bounded failure, acceptance still open

The person explicitly approved restarting their backend. `POST /restart` returned
202 with exit code 75; the app started PID 87900 on port 15529 with the new code.
A separate visible Chrome profile was controlled through CDP on 9222, without OS
pointer input. The existing episode-restricted normal-editor harness was pointed only
at episode `ade42e1c-2fe3-46c6-9b27-6da6de5da9ec`, page 1
(`90707532-03bc-4945-a6b2-7de7de080b2d`). This specific real-page check is required
by the task; no unrelated gallery, record, environment file or log was read.

The editor's existing Retry button (`다시 시도`) returned 202 and resumed render job
55 from composition 48. No new whole-page draw occurred. Its top-right frame box is
`[701, 0, 1024, 807]`; both MOSS redraws rendered at 336 × 816, then resized to the
323 × 807 frame. Their original init is artifact 49. Sampling kept the page's
reference and used seeds 3463074745 and 3463074746.

| Attempt | Artifact | Seconds | Peak whole-card MiB | Detections | Result |
| --- | --- | --- | --- | --- | --- |
| Original | 48 (frame crop 49) | Reused | Not sampled | 1 body, 1 face | Missing one scripted person |
| Redraw 1 | 50 | 104.938 | 8064 | 3 bodies, 3 faces | Extra comparable people |
| Redraw 2 | 54 | 36.203 | 7853 | 1 body, 1 face | Missing one scripted person |

The first duration includes cold MOSS loading. `nvidia-smi` whole-card memory was
sampled at roughly one-to-two-second intervals, including desktop and Chrome allocations;
these are sampled card peaks, not PyTorch allocation peaks. The entire check peaked
at 8064 MiB on the 10240 MiB card.

Visual inspection confirms the detector failures: redraw 1 split the frame into an
upper two-person scene and a lower third-person close-up, while redraw 2 contains
only the girl. The run stopped with
`TOP RIGHT PANEL: found 1 foreground people for 2 scripted people after 2 frame redraws`.
Page 1 did not reach the accepted review state. Its successful-recovery acceptance
condition is still open; this evidence does not claim completion or authorize another
pair of generations.

Both redraw composites (53 and 56) were compared pixel-for-pixel with composition
48 outside the frame box: zero changed pixels in each. Their managed composite
receipts also report zero changes outside masks. The raw composition and all failed
attempts remain saved. The inspector's original and both redraw details were opened
and inspected in Chrome. The harness blocked one nonessential layout-library read
when opening the inspector; it did not block Retry or the attempt records.

Evidence stays outside Git in `artifacts/hybrid-frame-redraw/results/`: `retry.json`,
`live.json`, `pixel-check.json`, `history.png` and `first-live-grid.png`, with bounded
browser, observation, grid and pixel-check scripts. The grid shows the original
frame, both redraws and the last attempted full page, explicitly labelled as not
accepted. The existing generic contact-sheet command could not handle a reference
render without a `source`; the small evidence grid reads only the specified artifacts.

After the check, the Vite listener's command line was verified and `taskkill /PID
77456 /F` succeeded. Port 5173 has no listener. The person's restarted backend remains
running. No paid provider, whole-page reroll, data migration, push, publication, merge
or independent review was performed.

### Focused checks and test cleanup

The cleanup audited `backend/tests/conftest.py`, `backend/tests/test_comic_hybrid.py`,
`backend/tests/test_comic_runner.py` and `backend/tests/test_comic_hybrid_api.py` after
the production code was final. No test was obsolete, superseded, duplicate or an expired
skip/xfail. The full-frame composite test covers the page's outside-pixel invariant;
the existing masked-correction test covers a separate correction boundary and remains.
The queue tests cover missing people, comparable extras and excess heads; they check
the frame box, scene, reference, init, size, seed, continuation into correction, the
two-redraw cap, repeated Retry and cancellation after an output is saved. Existing
identity, mask, ownership, version-transition and saved-segmentation tests remain.

Every Python command below ran through `conda run --no-capture-output -n ai-generation`.
The three-file affected command was `python -m pytest backend/tests/test_comic_hybrid.py
backend/tests/test_comic_runner.py backend/tests/test_comic_hybrid_api.py -q --tb=short
--maxfail=3`: 109 passed and the existing 16-page all-export case timed out at its
300-second ceiling, in 1131.78 seconds overall. Its saved synthetic state and traceback
show all 16 render jobs completed and export still running; no failed generation was
hidden. Only that case was selected for a rerun with `STUDIO_TEST_PATIENCE=900`, keeping
its assertions and production code unchanged.

The rerun command was `python -m pytest
backend/tests/test_comic_runner.py::test_run_to_end_goes_from_the_situation_through_every_export[16]
-q --tb=short` with that environment override: 1 passed in 376.01 seconds. Thus every
selected affected case passed, with the explicitly recorded longer wait for the
16-page export case; the original three-file command's timeout is not reported as a pass.

`npm run build` in `frontend/` passed, with the existing Vite configuration and chunk
size warnings. `npm run lint` passed with six existing warnings in unrelated components.
`git diff --check` passed. The live pixel-check script printed
`2 redraw composites: 0 changed pixels outside frame; 0 new whole-page draws`.
The repository-wide gate is pending and remains server-owned.

## Approved prompt repair and one bounded recheck

After inspecting the first failure, the person approved strengthening the shared frame
prompt, restarting the backend and one fresh pair of redraws from composition 48.
This is a development recheck after changed redraw inputs, not an automatic third
attempt on an unchanged request. The production limit remains two redraws for an
unchanged frame request. The goal still requires page 1 to reach normal render review;
it has not been reduced to accepting the bounded failure.

The redraw prompt now asks for the complete foreground cast in one continuous anime
illustration, one camera view and one uninterrupted physical space. It includes only
the current panel's character descriptions and scene sentence. Its explicit negative
prompt names comic pages, multiple panels, split screens, inset portraits, collages,
multiple views, inner borders, duplicated people and extra heads. The whole-page
prompt and its negative prompt are unchanged.

Changed-request outputs now replace their copied attempt's stale timing, detections
and review reason, and discard later attempt records from the old cycle in the new
run's analysis. The earlier run's complete analysis and managed artifacts remain
retained. An unchanged request still finds its saved output and retains its timing.
The new regression test exercises a changed output following copied failed receipts,
including the absence of a stale second attempt after the new first attempt passes.

The approved restart returned 202 and exit code 75. The app restarted the backend as
PID 86508 on port 56924. Vite was started again with `npm run dev` on 5173. Visible
Chrome over CDP clicked the same existing Retry button, which returned 202 and ran
render job 56. The raw composition remained 48 and init 49 was reused. The actual
saved requests confirm the strengthened positive and negative prompts and strength 0.9.

| Recheck attempt | Artifact | Seconds | Peak whole-card MiB | Detections | Result |
| --- | --- | --- | --- | --- | --- |
| 1 | 57 | 50.297 | 7878 | 4 bodies, 3 faces | Extra comparable people |
| 2 | 60 | 36.937 | 7903 | 1 body, 1 face | Missing one scripted person |

The two frame seeds remained 3463074745 and 3463074746, as derived from the page seed
and attempt by the existing implementation. Visual inspection shows that each seed
repeated its broad failure pattern despite the changed prompt: the first produced
inner panels and extra appearances, and the second produced a single girl. This is
evidence that the prompt repair alone did not recover this retained frame; it does
not prove that a different seed or another setting will succeed.

The run again stopped with the exact labelled two-redraw review reason. Page 1 still
has no accepted corrected output, and no further generation is authorized by the
one-pair recheck. The app's attempt details show the new artifacts, new times and new
detections rather than the earlier records. No Anima correction or assignment check
was weakened to accept these images.

The combined grid is
`artifacts/hybrid-frame-redraw/results/recheck/all-redraws-grid.png`: original frame,
both first-check redraws, both recheck redraws and the last attempted page 62, marked
as not accepted. `recheck/live.json`, `retry.json`, `pixel-check.json` and `history.png`
record this cycle. The pixel script also fetched the earlier job's artifacts and
compared them with its first-check receipt: unchanged. All four redraw composites
(53, 56, 59, 62) have zero changed pixels outside the original frame, and no new
whole-page draw occurred. Its final output was
`4 redraw composites: 0 changed pixels outside frame; earlier artifacts unchanged; 0 new whole-page draws`.

After the recheck, `node.exe` PID 75400 was verified as this Vite listener and killed
with `taskkill /PID 75400 /F`. Port 5173 has no listener. The restarted person's
backend remains available; no unrelated record or log was read.

The focused hybrid checks passed 60 cases in 99.73 seconds during the repair, and the
changed-request receipt regression passed independently in 0.94 seconds after the
final prompt addition. The final test cleanup retains the existing frame-boundary,
identity, cancellation, same-request reuse and cap tests; the new receipt test covers
different behavior and supersedes none of them. No test, skip or xfail was removed.

After the live recheck and final cleanup, the affected command was:

```powershell
conda run --no-capture-output -n ai-generation python -m pytest backend/tests/test_comic_hybrid.py backend/tests/test_comic_runner.py::test_failed_frame_redraws_once_and_continues_with_its_own_scene backend/tests/test_comic_runner.py::test_three_people_failures_stop_after_two_redraws_and_retry_never_resamples backend/tests/test_comic_runner.py::test_cancel_after_saved_frame_redraw_and_resume_reuses_it -q --tb=short --maxfail=2
```

Result: 60 passed in 95.87 seconds. The full repository gate remains server-owned;
the live normal-render-review acceptance remains blocked by the actual model outputs.

## Approved fresh-seed recheck: people checks recovered, pose gate blocked

The person approved changing only the frame seed derivation, another backend restart
and one additional pair of fresh-seed redraws. The frame stream now hashes its frame
index, positive prompt and negative prompt. Its offset is
`2 + int(hash[:8], 16) % (2^32 - 4)`; the actual seed is the page seed plus twice the
frame index plus this offset plus the attempt, modulo 2^32. This excludes the former
`page_seed + frame*2 + 1/2` pair while keeping unchanged requests deterministic. The
whole-page seed and saved composition request remain unchanged. Tests cover zero,
ordinary and maximum page seeds, the former-pair exclusion and identical replay requests.

The backend restart returned 202 and exit code 75; the app restarted it as PID 82992
on port 52551. Visible Chrome over CDP clicked Retry in the same restricted episode
editor. Job 57 reused composition 48 and init 49, then sampled artifact 63 at
336 × 816 with seed 4211868473. It took 53.250 seconds, including pipeline loading,
and the sampled whole-card peak was 7864 MiB.

This output passes the original failing checks: two foreground bodies, two faces,
and valid face ownership. Visual inspection confirms two people together in one
continuous scene, with no inner panel. The next existing safety check stopped the
run before SAM or Anima correction: `pose detection found no reliable torso landmark`.
The saved first person's shoulder/hip scores are 2.3374786, 2.9657912, 2.0267594 and
1.7945993. Each is below the existing calibrated RTMW threshold 2.9885. No threshold,
pose rule, mask check, correction or assignment logic was weakened.

Only one draw from this approved pair was used. The second fresh seed, 4211868474,
has not been sampled. Retry with the current triggers would reuse output 63 and
stop at the same pose gate; pose-evidence failures are outside the current automatic
frame-redraw trigger. Extending that trigger requires a scope decision, rather than
silently treating the pose uncertainty as a count failure. Normal render review is
still not reached, and this remains an incomplete acceptance condition.

Evidence is under `artifacts/hybrid-frame-redraw/results/fresh-seeds/`. Its
`all-redraws-grid.png` includes the original frame, all five redraws from the three
checks and last attempted page 65, explicitly not accepted. The pixel/retention check
printed `5 redraw composites: 0 changed pixels outside frame; earlier artifacts unchanged; 0 new whole-page draws`.
Both earlier jobs' artifacts match their saved receipts unchanged. The app's attempt
history shows artifact 63 with the two bodies and faces, followed by the pose review
reason. The Vite listener PID 84856 was verified as `node.exe` serving this frontend
and killed with `taskkill /PID 84856 /F` afterward. The person's backend stays running.

The affected hybrid and runner checks passed 60 cases in 106.97 seconds after the
seed change. The expanded seed-boundary regression then passed its three cases in
6.24 seconds. The cleanup audited the changed hybrid and runner tests and their
existing cancellation, saved-output and composite checks: none was obsolete,
superseded, duplicate or an expired skip/xfail, so none was removed. The unchanged
frontend build/lint and earlier API evidence still apply. The full repository gate
remains pending and server-owned.

After this live check, the same affected hybrid/runner command passed all 62 cases
in 93.20 seconds, including the expanded seed-boundary parameters. `git diff --check`
passed. The remaining live blocker is the unmodified pose-evidence gate, not a failed
focused regression or a new whole-page composition.

## Approved pose-evidence retry

The person approved adding insufficient torso/head pose evidence to the bounded
frame retry and using the one remaining fresh draw. The shared frame check now runs
the existing `hybrid.seeds` validation for every detected person before creating any
person mask. A `Review` for missing reliable torso or faceless-head landmarks advances
the same two-attempt loop. The calibrated threshold 2.9885, seed selection rules,
mask checks, Anima correction, SnapRef and assignment are unchanged.

Each attempt records its pose points and scores, tied to its working source artifact.
Changed sources invalidate cached pose data. Resume reuses the saved pose data as
well as body/face detections, so a stopped attempt cannot obtain a different result
from detector drift. The returned pose data is reused by the ordinary correction
loop; the former second pose inference was removed. Previously validated saved
segmentation continues to reuse its masks and corrections.

The approved restart returned 202 and exit code 75; the app restarted the backend as
PID 81476 on port 38172. Visible Chrome over CDP clicked Retry. Job 58 reused artifact
63, recorded its insufficient torso evidence, and sampled only the remaining seed
4211868474. That new render is artifact 67, at 336 × 816, from init 49 at strength 0.9.
It took 51.360 seconds, including pipeline loading, and peaked at a sampled whole-card
7831 MiB. Its detections contain one body and one face, so the run stopped with
`TOP RIGHT PANEL: found 1 foreground people for 2 scripted people after 2 frame redraws`.
Artifact 63's saved time remains 53.250 seconds; it was not sampled again.

The existing inspector shows both attempt reasons: pose evidence on 63 and missing
people on 67. The remaining approved draw has now been used. The current implementation
cannot resume this unchanged request into another sample, and page 1 has still not
reached normal render review. No safety check was bypassed to manufacture acceptance.

All six MOSS draws across the initial check, prompt recheck and fresh-seed pair used
the original one-person init 49. The two-person output 63 remains retained, but the
current policy does not use it as the init for a subsequent redraw. This is a recorded
observation, not evidence that using a different init will guarantee recovery.

Evidence is under `artifacts/hybrid-frame-redraw/results/pose-retry/`. Its combined
grid includes the original frame, all six redraws and last attempted page 69, marked
as not accepted. The pixel/retention script printed
`6 redraw composites: 0 changed pixels outside frame; earlier artifacts unchanged; 0 new whole-page draws`.
The earlier three render jobs' artifacts match their original receipts unchanged.
After inspecting the attempt history in Chrome, the Vite listener PID 58136 was
verified as this frontend's `node.exe` and killed with `taskkill /PID 58136 /F`.
Port 5173 has no listener; the person's backend remains available.

The pre-live focused checks passed 65 cases in 165.62 seconds. Tests now exercise
low torso confidence and missing faceless-head landmarks at the real threshold,
successful continuation after one redraw, and a persistent pose failure stopping
after two redraws. On repeated Retry, stub detectors and pose inference are changed
to raise if called, proving reuse of the failed attempts' saved evidence. The cleanup
retains the separate mask, assignment, crop-boundary, seed and cancellation regressions;
none was obsolete, superseded, duplicate or an expired skip/xfail.

The post-live affected command was:

```powershell
conda run --no-capture-output -n ai-generation python -m pytest backend/tests/test_comic_hybrid.py backend/tests/test_comic_hybrid_api.py backend/tests/test_comic_runner.py::test_failed_frame_redraws_once_and_continues_with_its_own_scene backend/tests/test_comic_runner.py::test_three_people_failures_stop_after_two_redraws_and_retry_never_resamples backend/tests/test_comic_runner.py::test_cancel_after_saved_frame_redraw_and_resume_reuses_it backend/tests/test_comic_runner.py::test_repeated_resume_keeps_validated_masks_and_never_repeats_reference_corrections -q --tb=short --maxfail=2
```

Result: 88 passed in 224.38 seconds. `git diff --check` passed. Full repository
verification is still server-owned; no `done-report` is claimed while the required
normal render review remains unmet.

## Saved two-person init and completed page-1 recovery, 2026-11-04

The person selected `Use saved two-person init (Recommended)`: use the latest saved
candidate passing the existing foreground-count and head-ownership checks as the
next frame init, preserve that choice for resume, restart the backend and permit one
additional pair at strength 0.9. The shared rule selects from actual saved detections;
there is no artifact-ID or page-coordinate lookup in production. If no candidate
qualifies, the original drawn frame remains the init. The choice is saved before
sampling and copied through partial-segmentation recovery, so a later candidate cannot
change the request or spend another draw during unchanged Retry. The two-attempt cap,
pose threshold, SAM safety and identity checks remain enforced.

The revised requirement includes the previously approved single-scene frame prompt,
fresh deterministic frame seed stream and retry on insufficient torso/head pose
evidence. It also includes repairing an actual lettering failure found after the art
completed, described below. Whole-page composition, its seed, layout selection,
Anima corrections, SnapRef, assignment and the `moss_page` image renderer are unchanged.
`hybrid.VERSION` remains 4 and `HybridRequest` is unchanged. These development rechecks
do not make ordinary Retry an unbounded reroll.

After the authorized restart, backend PID 70300 served port 41390. Visible Chrome over
CDP clicked the existing Retry button in the restricted normal episode editor. Job 59
reused raw composition 48 and selected working page 65, containing the two-person
redraw 63. Init crop 70 is pixel-identical to that page's actual top-right frame
`[701, 0, 1024, 807]`. Artifact 71 used seed 4211868473, 336 × 816 and strength 0.9.
It took 52.063 seconds including pipeline loading. The sampled whole-card MOSS peak
was 7822 MiB; the complete six-person correction run peaked at 9091 MiB of 10240 MiB.
No second draw from this last pair was needed.

The raw detector returned three body proposals and two faces on 71. The existing
foreground filter discarded the small background proposal; the two scripted people
passed head ownership and pose validation. All four frames, six SAM masks and six
reference assignments passed without manual masks or altered thresholds. Anima
corrections 87–92 formed final composite 93 and cuts 94–97. Final identity checks
passed. Frame composite 74 and every earlier failed output remain managed artifacts.

| Retained redraw | Seconds, including pipeline loading | Result at its actual checks |
| --- | --- | --- |
| 50 | 104.938 | Extra comparable people / inner panels |
| 54 | 36.203 | One foreground person instead of two |
| 57 | 50.297 | Extra comparable people / inner panels |
| 60 | 36.937 | One foreground person instead of two |
| 63 | 53.250 | Count and heads passed; reliable torso evidence missing |
| 67 | 51.360 | One foreground person instead of two |
| 71 | 52.063 | Foreground, heads and pose passed; six corrections completed |

### The actual lettering blocker and shared repair

Job 59 stopped after successful art correction with
`panel 4: the fitted dialogue overlaps a protected head`. Readback of this job's saved
proposed page, detections and placements showed a numerical mismatch: the search
box started at y 1910.4126984127, but storing its normalized coordinates at four
decimals moved it to y 1910.4. The protected head ended at y 1910.41151283185. The
stored box therefore overlapped by 0.0115128 pixels vertically, about 1.091 square
pixels. The 128-cell occupancy raster missed this thin intersection. This was an
actual final-geometry error, not a reason to weaken the final head guard.

Shared balloon search now rounds its dimensions and position to the stored geometry
before measuring it, and checks exact protected rectangles in addition to raster
occupancy. The placement cache version advances from 3 to 4, so earlier receipts are
recomputed; render hashes and saved art are unaffected. There is no collision
tolerance or page-specific balloon offset. Saved-page replay passed all four fitted
balloons' head, tail and overflow checks with no rendering. The regression covers
positive subpixel overlap, touching/disjoint boxes and storage rounding.

The first storage-rounding test fixture used y 500.05, which rounds away from the
test's head instead of into it. The test run had 64 passes and that new fixture
failure. Correcting the input to y 500.03 retained the collision assertion; all four
new cases then passed. No production guard was relaxed and no test was removed.

After another authorized restart, backend PID 50988 served port 25887. Chrome clicked
Retry again. Job 60 reused composition 48, redraw 71, all masks, corrections 87–92,
composite 93 and cuts 94–97. It saved no new image artifacts. The shared lettering
repair completed, and every page-1 panel reached normal `review` with hybrid phase
`done`. The inspector says character correction and dialogue placement are complete,
shows original 48, corrected 93, redraw 71 at 52.1 seconds and both person masks.
The watcher then clicked the existing Cancel control to stop the four-page run at
this acceptance checkpoint. Page 1 remains in normal review; the whole episode was
not accepted or exported as finished.

The restricted transport blocked only the unrelated layout-catalogue request when
the inspector opened. Retry and the actual queue used real routes and outputs; there
were no browser page errors. A first inspector script timed out because Details was
collapsed. Opening Details, This page and the first panel through their actual
controls exposed the production history successfully.

### Final evidence and limits

Evidence is under `artifacts/hybrid-frame-redraw/results/lettering-fix/`:
`live.json`, `retry.json`, `current.json`, `history.png`, `editor.png`, `pixel-check.json`,
`final-page.svg`, `final-page.png` and `all-redraws-final-grid.png`. The grid includes
the original frame, all seven retained redraws with detector overlays and the final
lettered page. The PNG is rasterized from the current normal page SVG route using
the existing renderer. It is evidence, not a persisted episode export.

Independent pixel comparison verified all seven frame composites and the final
six-person composite against their own sources and mask unions. Earlier job artifact
lists match their original saved receipts unchanged. The final assertion output was:

```text
7 redraws retained; 8 composites: 0 changed pixels outside masks; 0 whole-page draws; final Retry: 0 new images; 4 panels in review
```

Visual inspection confirms a continuous two-person top-right scene, a faceless boy,
the retained three neighboring frames and fitted Korean text off the protected heads.
Against `manga-craft.md`, the top tier reads right to left into a dominant full-width
bottom tier (§1–3, editorial/measured evidence). The boy's thought balloon intrudes
slightly into the neighboring top panel; the bottom narration occupies body space
and sits well below the top of its tier. Those are editorial limitations under §6,
not a perfect-placement claim. Anatomy and exact character/style parity are not
established by this recovery check. The task does not regenerate the other pages.

After capturing the final editor and history, PID 74400 was verified by command line
as this frontend's Vite `node.exe` and killed with `taskkill /PID 74400 /F`. Port 5173
has no listener. The person's restarted backend remains running. No paid provider,
private unrelated record, gallery, log, secret or ComfyUI was accessed.

### Final focused checks and test cleanup

After the code was final, the cleanup audited `backend/tests/conftest.py`,
`backend/tests/test_comic_hybrid.py`, `backend/tests/test_comic_hybrid_api.py`,
`backend/tests/test_comic_runner.py` and `backend/tests/test_comic_bubbles.py`.
The frozen-init parameter cases cover fallback, a valid candidate, rejected extra
heads and the latest qualifying candidate across zero/ordinary/maximum seeds.
The partial-segmentation integration test proves a newly passing redraw cannot change
the already saved init on Retry. These supplement, rather than duplicate, the existing
pending-step cancellation and fully saved segmentation tests. The exact-head and
stored-coordinate regressions cover separate failure sites. Existing mask, assignment,
reading-order, locked-balloon, stale-result and export checks still guard current
behavior. No obsolete path, superseded test, duplicate observation or expired skip/xfail
was found; no test was removed.

The final affected command, using the existing conda environment, was:

```powershell
& "$env:USERPROFILE\anaconda3\Scripts\conda.exe" run --no-capture-output -n ai-generation python -m pytest backend/tests/test_comic_hybrid.py backend/tests/test_comic_hybrid_api.py backend/tests/test_comic_bubbles.py backend/tests/test_comic_runner.py::test_partial_segmentation_resume_keeps_the_saved_init_choice backend/tests/test_comic_runner.py::test_failed_frame_redraws_once_and_continues_with_its_own_scene backend/tests/test_comic_runner.py::test_three_people_failures_stop_after_two_redraws_and_retry_never_resamples backend/tests/test_comic_runner.py::test_cancel_after_saved_frame_redraw_and_resume_reuses_it backend/tests/test_comic_runner.py::test_repeated_resume_keeps_validated_masks_and_never_repeats_reference_corrections backend/tests/test_comic_runner.py::test_a_balloon_collision_stops_the_run_at_the_balloons_until_it_is_moved -q --tb=short --maxfail=2
```

Result: `164 passed in 316.62s (0:05:16)`. `git diff --check` passed. The earlier frontend
build and lint evidence applies to the unchanged inspector implementation. No route,
Pydantic request/response or mirrored frontend constant changed in this repair, so
there is no API-type contract change. The earlier broad hybrid/runner check's 16-page
timeout and diagnosed bounded rerun remain recorded above, rather than relabeled as
a clean full run. Full repository verification is pending and server-owned.

## Review round 1: complete frame scenes and honest recovered timings

F1 reproduced in `test_frame_redraw_keeps_the_complete_multiline_scene`: the whole-page
request retained the scene's later lines, while its redraw lost them. Frame drawing
now takes the full description from the structured panel request and uses the same
scene formatter as page composition, including camera wording and cast constraints.
Only the human-readable frame label is read from the page prompt. The property is
that an accepted multiline scene keeps all its content and camera details while
excluding the neighboring panel's scene. The integration table covers ordinary line
breaks, normalized Windows line breaks and a paragraph break.

The first test draft also tried a standalone carriage return through script generation;
that fixture stopped at existing script validation instead of exercising the redraw.
It was removed from this scene-preservation table. The Windows-line-break assertion
was corrected to compare the script's existing normalized text. Neither input
validation nor the scene assertion was weakened. The accepted ordinary/paragraph
cases demonstrated the actual truncated-redraw defect before the repair.

The scene audit found one faulty consumer, frame redraw, and two other consumers to
check separately: page composition and per-person correction. The page producer now
shares the formatter; correction already uses the complete description and is unchanged.
The isolated differential script `review-round-1/page_prompt_check.py` compared the
previous committed page compiler with the repair across three geometries, four line
separators and four camera sizes. Result:
`48 page prompts are byte-identical before and after shared scene formatting`.
The whole-page prompt, layout and whole-page seed policy did not change.

F2 reproduced by extending
`test_cancel_after_saved_frame_redraw_and_resume_reuses_it`: the resumed attempt
reported 0.078 seconds despite reusing an already saved image. The timer now lives
inside the step's actual execution branch. Fresh work supplies its measured duration;
saved-output lookup supplies none. If interruption saved the image but not its timing,
the recovered receipt leaves `seconds` absent. It never substitutes lookup time or
the containing job's total time. An already saved measured duration remains unchanged.

The recovery audit counts two storage paths separately: pending-output recovery and
checkpoint lookup. The cancellation test now tables both real stored states, requiring
no further sampling and no invented duration. The partial-segmentation resume test
also verifies preservation of a previously measured duration. One display consumer,
the inspector, already supports absent duration and needs no production change.
Two nearby wall timers were checked separately: generated-balloon painting measures
its actual uncached step, and the runner accumulates current execution time. Neither
labels saved-output lookup as the earlier redraw's generation duration.

The first repaired focused run passed 70 tests in 51.50 seconds. The final cleanup
audits `backend/tests/test_comic_hybrid.py`, `backend/tests/test_comic_runner.py`,
`backend/tests/test_comic_hybrid_api.py` and the shared synthetic fixture in
`backend/tests/conftest.py`. The stale-attempt test still checks replacement of the
old duration and now uses an explicit measured value from its step stub. The existing
cancellation test was extended, rather than duplicated. Frame-boundary, reference,
cap, saved-mask and receipt-integrity regressions remain relevant. No current check
or expired skip/xfail was removed; the invalid intermediate carriage-return fixture
above is the only discarded test parameter.

After the final code and test-cleanup audit, the affected command was:

```powershell
& "$env:USERPROFILE\anaconda3\Scripts\conda.exe" run --no-capture-output -n ai-generation python -m pytest backend/tests/test_comic_hybrid.py backend/tests/test_comic_hybrid_api.py backend/tests/test_comic_runner.py::test_frame_redraw_keeps_the_complete_multiline_scene backend/tests/test_comic_runner.py::test_partial_segmentation_resume_keeps_the_saved_init_choice backend/tests/test_comic_runner.py::test_failed_frame_redraws_once_and_continues_with_its_own_scene backend/tests/test_comic_runner.py::test_three_people_failures_stop_after_two_redraws_and_retry_never_resamples backend/tests/test_comic_runner.py::test_cancel_after_saved_frame_redraw_and_resume_reuses_it backend/tests/test_comic_runner.py::test_repeated_resume_keeps_validated_masks_and_never_repeats_reference_corrections -q --tb=short --maxfail=2 --basetemp=artifacts/hybrid-frame-redraw/review-round-1/final-tests
```

Result: `102 passed in 285.54s (0:04:45)`. The scene property passed all three accepted
forms; the cancellation/timing property passed both storage paths; the measured-time
preservation case passed. No API model, route or production frontend changed, so no
API regeneration or additional frontend build was needed. `git diff --check` passed.

The production backend was then started on 8765 against the cancellation test's
synthetic store under `artifacts/hybrid-frame-redraw/review-round-1/final-tests/`, with
an empty agent-owned provider environment file and compilation disabled. Visible
Chrome over CDP opened the real episode editor through a temporary harness restricted
to this store. Opening Details, This page and the first panel showed the recovered
artifact under `Frame redraw 1`, with no seconds suffix. The API receipt also had no
duration field. This checks actual saved data and the existing optional-time display;
no rendering request or fake HTTP response was supplied. The final browser assertion
printed `Synthetic saved-output inspector: redraw artifact visible; unknown generation duration omitted; 0 page errors; no generation requested`.
Evidence is `review-round-1/inspector.json` and `inspector.png` under the task's
artifact directory. The unrelated layout-catalogue request stayed blocked by the
restricted harness, as in the earlier inspector checks.

Backend PID 89464 and Vite PID 55356 were identified by command line and stopped by
PID. Ports 8765 and 5173 have no listeners, and the two temporary harness files were
removed. The person's backend was not restarted and no new GPU generation was run.
Old historical timing records are not rewritten: a duration lost before a checkpoint
remains unknown rather than reconstructed from unrelated job totals. The previous
GPU recovery evidence remains applicable; the full repository gate and next review
remain server-owned.

## Gate repair: observe status and budget serialized episode work

The server's final check failed only
`test_run_to_end_goes_from_the_situation_through_every_export[16]`; the other 1153
tests passed. At its 300-second ceiling, the recorded run was still advancing through
page rendering, with ten page jobs submitted and no failure reason. The earlier
900-second diagnostic allowance recorded above had established eventual completion,
but did not repair the normal gate's polling cost.

The runner integration helper fetched the entire editor document every 50 ms while
waiting. Each request reconciles the episode and projects panel hashes, candidate
history, placement, post-processing and export state. A completed four-page baseline,
instrumented without replacing any producer or output, took 171.18 seconds in the
test body and made 237 editor projections, totaling 60.407 seconds inside the view
function. This is test-observation work competing with the background run, not a
model-generation duration.

The helper now reads the existing latest orchestration status through the active
test client's event-loop portal, keeping store access on its owning loop. It requests
the normal API document once the run leaves `running`, so the original reconciliation
and all final response assertions still execute. No new connection, client, route or
production behavior is introduced. The existing client fixture still creates and
closes the app and portal. The 50-ms polling interval, sixteen pages, real hybrid
recipe, synthetic model transports, every export format and second-run reuse
assertions are unchanged.

The existing one/four/sixteen-page test now also counts document reads and requires
exactly one while waiting for its first completed run. It retains checks for accepted
script stages, every page's artwork, queue submission thread, all jobs finishing,
page order, PNG size, PDF page count, CBZ members, layered documents and export reuse.
This strengthens the existing integration test instead of adding a duplicate
successful-run test. The audit also covers review pauses, cancellation,
restart, stale edits and export interruption because they share this helper.

Diagnostic instrumentation and its measurements remain outside Git under
`artifacts/hybrid-frame-redraw/gate-repair/`. The first instrumentation draft failed
to preserve a static method descriptor and produced a diagnostic-only TypeError;
that wrapper was corrected before the completed baseline measurement above. No
production fix was inferred from that instrumentation error.

The first repaired sixteen-page diagnostic still reached the 300-second total
deadline, but at a later point: all sixteen page jobs had completed and the first
export was running. Rendering took 239.94 seconds; the method profile recorded only
three editor projections, totaling 0.353 seconds, across the requests it reached.
Persistent stage bookkeeping took 176.761 seconds across 609 writes. This confirms
that eliminating projection polling helps but cannot make a fixed five-minute
episode allowance cover all sixteen serialized pages and four exports on this host.
The failed diagnostic is retained as `profile-light-poll.json`; it is not a pass.

The episode wait now budgets the existing patience allowance per group of four
pages. With the default patience, one through four pages still allow 300 seconds;
sixteen allow at most 1200 seconds. Individual job waits and the shared default
remain 300 seconds. This is a finite functional-test watchdog, not a production
latency requirement. It changes no transport retry, model work, result assertion or
server-owned final-verification setting. A fake-clock table for one, four and sixteen
pages verifies that a stalled run still raises a timeout rather than waiting forever.
The previous 900-second environment override is no longer needed to run the ordinary
sixteen-page case.

The final test-cleanup pass audits `backend/tests/test_comic_runner.py` and the
unchanged `backend/tests/conftest.py` patience/fixture contracts. All callers of the
wait helper remain covered: initial runs, review continuation, cancellation, restart,
stale edits and export interruption. The new stalled-run table checks a separate
watchdog failure; the single-document-read assertion is folded into the existing
end-to-end table. No test, result assertion, skip or xfail was deleted, and no obsolete
path or superseded duplicate was found.

After the code was final, the affected-file command was:

```powershell
& "$env:USERPROFILE\anaconda3\Scripts\conda.exe" run --no-capture-output -n ai-generation python -m pytest backend/tests/test_comic_runner.py -q --tb=short --maxfail=2 --durations=50
```

Result: `45 passed in 1414.78s (0:23:34)`, with no patience environment override.
The one/four/sixteen-page end-to-end test bodies took 61.46, 140.31 and 502.24 seconds,
respectively. All three required exactly one editor-document read during their first
wait. The sixteen-page case completed all formats, checked page counts/order and
archive contents, then reused its finished artwork and exports on a second run.
The three stalled-run watchdog cases also passed. Review gates, cancellation, saved
redraw timing, restart, stale edits and generated-balloon recovery all passed in the
same affected-file run. These are host observations, not production speed guarantees.

`git diff --check` passed. This repair changes only the runner test helper, its
regressions and this evidence; it needs no frontend build, API regeneration, backend
restart or new GPU generation. The full pytest/debt gate was not repeated by the
implementer and remains server-owned. The pre-existing untracked wiki decision file
is outside this repair and was left untouched.

## Review round 4: count only tracked graph inputs

The graph refresh committed after the gate repair counted a local untracked decision,
although the reviewed tree contains only records 001–071. The graph's decision count
is corrected to 71; the unrelated local file is neither published nor removed.
`test_graph_counts_use_only_tracked_sources` reproduces the mismatch and checks the
property across decision records, project pages and corpus documents using Git's
tracked-file list rather than a working-directory glob.

Two other inventory counts are audited separately: project pages and corpus documents.
The decision subset count for injectable records is also checked against the tracked
records. The document corpus contains no decision entries, so it does not publish the
local extra record. No application code, renderer or request contract changes.

The host refresh implementation currently includes untracked files when enumerating
decisions. It is outside this repository and was not edited in this repair. A tracked
snapshot is used to verify the committed graph with the existing builder; a refresh
of the dirty original checkout can reintroduce the local extra record, which the
new tracked-input contract test rejects.

The focused regression first produced one failure and two passes, with only the
decision inventory disagreeing. After correcting the graph, the same command passed:

```powershell
& "$env:USERPROFILE\anaconda3\Scripts\conda.exe" run --no-capture-output -n ai-generation python -m pytest backend/tests/test_wiki_graph.py -q --tb=short
```

Result after the final source-list restriction: `3 passed in 14.91s`. The test-cleanup
pass audited this new file: its three
cases cover different inventory sources, and there is no prior graph-count test to
duplicate, obsolete behavior to retain or expired skip/xfail to remove. No tests were
deleted. No application test or GPU generation was rerun for this metadata repair.

The assertion-based `test_clean_tracked_snapshot_rebuilds_committed_graph` check
archives only the indexed Markdown and JSON inputs into an owned temporary repository,
then calls the existing graph builder there. The local extra record is absent from
that tracked snapshot. It verifies the entire graph, all edges and all counts, as well
as the canonical serialized graph bytes. The rebuilt counts are 63 documents, 38 linked,
8 read, 17 orphans, 12 project pages, 71 decisions and 11 injectable decisions.
The checker remains under `artifacts/hybrid-frame-redraw/review-round-4/check_graph.py`.
The corpus update uses the existing document summarizer for this verification document
only. Full repository verification remains server-owned.

## Review round 6: repair the shared refresh source

Maintenance commit `5c93736` changed the decision count back from 71 to 72.
The existing tracked-input regression reproduced the recurrence: one failure and
two passes in 20.24 seconds. Correcting the graph alone in round 4 had not repaired
the source of the refresh, so that earlier passing snapshot did not prevent this
failure.

The person explicitly extended this repair to the shared generator in the sibling
`wiki-agent` repository. Its `tool/repo_graph.py` enumerated both tracked and
untracked decisions. It now uses only Git's tracked list. The shared repair is
committed separately as `2be9e68`; unrelated edits in that repository are untouched.
The untracked local decision in this repository is neither read, published nor
removed by the repaired enumeration.

There is one other affected aggregate: the count of injectable decisions. Both
counts come from the same filtered records. Three writing entry points use that
shared graph builder: merge preparation, startup index refresh and the graph
command. The two other inventory sources, project pages and corpus documents,
remain covered by this repository's existing regression.

The shared worktree test now covers a table of ignored and ordinary untracked
records, each with and without injection triggers. Each case keeps tracked records
in both checkouts and requires identical graph data and serialized bytes. It also
requires correct total and injectable counts and an unchanged local record.
Before the production fix, the ordinary untracked cases failed and the ignored
cases passed: two failures and two passes in 6.83 seconds.

Focused checks in the shared repository used the same Conda runtime:

```powershell
& "$env:USERPROFILE\anaconda3\Scripts\conda.exe" run --no-capture-output -n ai-generation python -m pytest -o addopts= tool/test_repo_graph.py tool/test_maintenance.py -q --tb=short
```

Result: `17 passed in 12.25s`. The empty additional-options setting runs these
selected files serially because this Conda environment does not have the sibling
repository's configured parallel-test plugin. An initial invocation without that
override failed during argument parsing; it ran no tests. No dependency was added.

The test-cleanup pass audited the expanded shared worktree test, its graph and
merge-indexing neighbors, and this repository's inventory test. The existing
worktree regression was expanded rather than duplicated; its ignored-file and
repository-name protections remain. No tests were removed, skipped or weakened.

After the shared fix, two consecutive refreshes in a fresh process against this
checkout preserved every graph byte, including counts of 71 decisions and 11
injectable decisions. The local untracked record remained present.
`test_repeated_refresh_preserves_tracked_graph` passed. The original Conda command
for `backend/tests/test_wiki_graph.py` then passed all three cases in 1.50 seconds.
`test_clean_tracked_snapshot_rebuilds_committed_graph` also passed against the final
tracked snapshot, reproducing the complete graph and its canonical bytes. These
assertion-based checks remain in the owned trial artifacts directory.

This source change does not reload modules in an already-running wiki-agent
process. Restart wiki-agent before its next maintenance run so it loads the
repaired enumeration. No host process was restarted here. Application rendering,
GPU generation and the full server-owned gate are outside this focused recheck.

## Review round 8: restore the committed tracked inventory

F3 reproduced at maintenance commit `e1f877c`: the existing
`test_graph_counts_use_only_tracked_sources[decisions]` failed with 72 versus 71.
The focused file reported `1 failed, 2 passed in 11.63s`. That commit changed
only the decision aggregate in the graph, from 71 back to 72; the tracked
decision inventory did not change.

The graph was regenerated using the shared builder in a fresh Conda process,
restoring 71 decisions and retaining 11 injectable decisions. The on-disk shared
builder still contains the tracked-only enumeration from `2be9e68`, which is an
ancestor of the current shared checkout. No new shared source repair was needed.
The existing local untracked record was left untouched and unpublished.

The property remains that an unpublished record cannot change a committed graph,
whether ignored or ordinarily untracked, with or without injection triggers.
`test_a_pr_worktree_writes_what_the_original_checkout_writes` checks that table,
including identical graph bytes in the original checkout and a clean worktree;
all four cases passed in 2.75 seconds. This is one other affected aggregate,
`injectable_decisions`, and two separately checked inventory sources, project
pages and corpus documents. Three publishing entry points use the shared builder:
merge preparation, startup index refresh and the graph command.

After regeneration, the affected repository command was:

```powershell
& "$env:USERPROFILE\anaconda3\Scripts\conda.exe" run --no-capture-output -n ai-generation python -m pytest backend/tests/test_wiki_graph.py -q --tb=short
```

Result: `3 passed in 10.08s`. The shared property check used:

```powershell
& "$env:USERPROFILE\anaconda3\Scripts\conda.exe" run --no-capture-output -n ai-generation python -m pytest -o addopts= tool/test_repo_graph.py::test_a_pr_worktree_writes_what_the_original_checkout_writes -q --tb=short
```

It ran from the sibling shared repository. The assertion-based
`test_repeated_refresh_preserves_tracked_graph` also passed: two refreshes in a
fresh process preserved every graph byte. The tracked-snapshot check
`test_clean_tracked_snapshot_rebuilds_committed_graph` reproduced the full graph
and its canonical bytes from the final staged inputs.

The test-cleanup audit retained the three local inventory cases and the four
shared worktree cases: they cover distinct sources and local-record states.
No test code changed, and no duplicate, obsolete case or expired skip was found.
Only graph metadata, this evidence and its corpus summary changed. No renderer,
frontend, API, GPU or full-suite check was repeated; the round gate remains
server-owned.

Fresh-process evidence does not establish the module version held by the running
host that produced the maintenance commit. No host restart or in-process reload
was performed in this repair. An older host must load the shared fix before its
next maintenance publication; changing the committed graph alone cannot reload it.

## Guard: people in narrow frames (2026-11-04)

The rule and its constants are in `docs/plans/comic/10-layout-geometry.md`, section
"People need width". This records the check on the person's real page.

The person chose to have the agent start their backend on the new code (commit
`cc896b1`). It ran as `python -m studio.server --port 8765` in the `ai-generation`
env with the default repo-root data dir, which holds episode
`ade42e1c-2fe3-46c6-9b27-6da6de5da9ec`. Vite served 5173. A separate visible Chrome
(profile under `artifacts/layout-guard/`) was driven over CDP 9223 with Playwright.
Clicks were page-level CDP events, never OS pointer input.

Before. Page 1 (`90707532-…`, revision 82, `layout_id mz-baba8eab7b79`) stored the
frames MOSS had drawn and the detector had found. Panel 1, a two-person wide shot,
sat in the top-right frame at 0.40 wide to tall. Panel 4, also two people, was
1.63. The two single-person bust panels were 0.44 and 0.41.

| Step in the normal editor | Result |
| --- | --- |
| Select panel 1 on the canvas, press 다시 그리기 (Draw) | `POST /runs` 422, no job queued. The editor shows: `Page 1: the top right panel (panel 1) is 0.40 wide to tall, too narrow for its 2 people side by side, which need at least 0.90. Choose another layout in This page › Choose layout, then Draw.` |
| 세부 설정 › 이 쪽 › 레이아웃 고르기 | Intent `people [2, 1, 1, 2]`. 12 of 7,003 shown, every `people` part 0. Panel 1's frame is 0.98–3.33 across the twelve and 2.96 in the generated layout. Panel 4's is 0.92–4.73 |
| Use suggestion 1 `mz-88c0a6dc0530`, 저장 | 200, revision 83. Panel 1 is the top full-width frame at 1.91, panel 4 the bottom at 3.26 |
| Select panel 1, press Draw | 202, job 62, revision 84 |

Job 62 ran to its end, as the person chose. It took 862.238 s: model load 24.2 s,
text encode 20.3 s, sampling 768.7 s over 50 steps. It peaked at 6.44 GiB allocated
VRAM; whole-card memory was not sampled. Raw composition 98 (1024 × 1440, seed
2097751381) was inspected. It has four frames in three tiers. The top full-width
frame holds both scripted people side by side, the boy on the left and the girl on
the right. The middle tier has the boy on the right and the girl on the left, and the
bottom frame has both. The workflow then paused at segmentation with
`person mask misses a verified foreground point` (panel 1's first person, source
99). That pause is in a later stage this change does not touch. The page's panels
show `실패 · 옛 그림`; their saved steps can be resumed from the editor. The
composition and the earlier page-1 artwork are kept as managed artifacts.

Finding, not addressed here. The layout the original page was drawn from,
`mz-baba8eab7b79`, gave panel 1 a frame 1.30 wide to tall. MOSS drew that top tier
much taller, and its columns came out at 0.40. `hybrid.finish` then stored the
detected frames as the page's polygons. The composition prompt describes only the
row and column structure, not proportions, so MOSS chooses the sizes. The guard keeps
the requested layout wide enough, and Draw refuses geometry that is already too
narrow. It cannot stop MOSS from drawing a column narrower than requested. Closing
that would need the compiler's wording or a check on the detected frames. Both are
outside this change.

Screenshots and readings stay outside Git in `artifacts/layout-guard/`:
`draw-refused.png`, `suggestions.png` with `suggestions.json`, `applied.png`,
`draw-accepted.png`, `after-run.png`, `raw98.png`, and `before.json` / `after.json`.
The controller is `live.mjs`. Afterwards the backend (PID 88332), the Vite `node.exe`
on 5173 (PID 35352) and the check's Chrome (PID 89568) were confirmed by command line
and stopped with `taskkill /PID … /F /T`. No listener remains on 8765, 5173 or 9223.

Offline: `test_comic_layouts.py` 57 passed, `test_comic_choice.py` 23 passed, and
the two new `test_comic_hybrid_api.py` cases passed. A further 155 passed in
`test_comic_runner.py`, `test_comic_script.py`, `test_comic_export.py`,
`test_comic_post.py` and `test_comic.py`. Of the hybrid, mica, cast, dependencies,
style, moss and identity files, 197 passed and 5 failed: `test_comic_style.py`'s old
reader save and four identity "PR base" cases. Two of them were rerun on the
unchanged parent and failed the same way. They check out an older commit in a
subprocess, which asserts which `studio` package it imports, and fail there.

## One-click episode loop (2026-11-04)

After the guard, the person asked for a loop of looking at results and fixing them,
with no hard-coded values, until **Run to end** draws a watchable 10-page episode
in one click. Later instructions: art style `@wagashi \(dagashiya\)` for the
episode, a full-body cast reference that is never cropped, a heroine who does not
look overly mature, the male character as an extra, and fixing the MOSS page
composition, whose quality was unwatchable.

Setup. A scratch store (`artifacts/oneclick/data2`, git-ignored) and the
scratch backend on 8765 were restarted on each commit. Vite ran on 5173 and a
visible Chrome on CDP 9223, driven by Playwright page-level events only. The
episode was built entirely in the editor:

- `하나의 도서관`, style tags set in 세부 설정 › 에피소드 before any picture;
- one female slot `하나`, three candidates, candidate 3 picked, then a same-seed
  redraw;
- the sheet saved, with `petite, short` added and `no pants` replaced by
  `black shorts` on the Characters screen;
- a Korean situation naming 하나 the only lead and 도윤 an extra classmate of
  average height;
- 10 pages and Gemini, then **끝까지 실행**.

Findings and the shared fixes made for them, in the order they appeared:

| What was seen | Cause | Fix (commit) |
| --- | --- | --- |
| A dark-clothed figure masked as its pale face alone | SAM's single best mask was the face | Multimask, then the largest candidate that holds every positive and no negative point and covers at most `MASK_COVER[1]` (`2eb56a4`) |
| A repaired panel script stopped the run on craft slips (opener shot, repeats, close-up runs, lead margin) | The repair returned the same slips | `settle_craft` puts the craft rules right after the repair; shot, angle and emotion are schema enums (`c435fdc`, `8317f2c`) |
| MOSS drew 5 frames for 4, or none of the requested proportions | The composition started from noise | It starts from `comic.page_scaffold` of the requested frames at `PAGE_RENDER` strength, with `pagelayout.NEGATIVE`; a frame redraw starts from a scaffold of the frame (`8317f2c`) |
| Cast references were busts, so MOSS redrew frames as portraits; the heroine looked adult | `PORTRAIT` asked for `adult, portrait, upper body` | `REFERENCE` asks for a full body, standing, on white, with no age word (`d994748`) |
| A wide shot's small figure stopped the page (no torso landmark) | Too few pixels for landmarks | A distant figure is seeded from its body box (`d994748`) |
| The extra 도윤 was written `c2`; the repair kept it | The prompt's "character keys (c1, …)" invited new keys | Character keys are the listed ones only, and the error tells the repair to declare anyone else under extras (`70245a0`) |
| A tiptoe close-up of her feet failed after two redraws | No face, head or torso landmark | A near figure with none of those is a fragment: left as drawn, counted out of assignment (`70245a0`) |
| The heroine, drawn into the extra's close-up, was taken for him | One shared `shirt` tag was enough evidence | A person tagged only with the other count tag (`1girl` against `1boy`) is never that character (`70245a0`) |
| A good mask was refused | The hip-midpoint seed fell on a book held at the waist | No separate hip seed; the torso seed already averages the hips (`70245a0`) |
| Page 5: 3 frames found for 5 | Two frames per column shared one black border line, with no white gutter | A frame short of the count is split on a thin straight ink line near a requested frame edge; a bookshelf edge is not one (`09c18af`) |
| Page 5: the extra speaks over his hands-only close-up, so there was no tail anchor and detection was uncertain | A fragment had no head to protect or anchor | A fragment's visible part is protected, and it anchors the one unidentified cast member's tail (`4e2d045`) |
| Page 5 redraw: two touching people's masks overlapped by 202 px | 178 px were 21 loose specks of the boy's mask; 24 px were the seam where the two touch | A whole-person mask keeps only the pieces holding a positive seed. A seam under `SEAM` (0.2%) of the later mask is trimmed off it through `comic.hybrid_mask`, so every pixel still has one owner; more is still refused (`3c5d2c8`) |
| Page 5 redraw: a mask covered 1.9% of its crop (face plus a sliver of desk) | The torso seed averaged shoulders with hips hidden under the desk, so it fell on the desk edge | The torso is seeded from reliable shoulders, and from the hips only without them (`b96fc69`) |
| Page 2: an orange-haired girl was left uncorrected in the extra's panel | A cast-stage lead's identity held no count tag, so a `1boy` extra was evidence-neutral for her | A cast-stage lead's identity carries its slot's count tag (`1girl` / `1boy`) outside the prompt (`5858dbf`) |
| Page 7: a close-up under an umbrella was refused (the mask missed a verified foreground point) | Her shoulders were below the frame; pose put them on the bottom border line, and SAM's mask held only her face | A torso landmark within `EDGE` (3%) of its crop's edge is not shown there. A figure whose only torso landmarks are such is seeded from its head; with no head it is still refused (`ba04ff7`) |
| Page 9: a two-shot of faces stopped after 2 redraws ("found 1 foreground people for 2", then "no reliable torso landmark") | The boy's body was below a short wide frame: his body box scored 0.46 under a 0.86 face, and his shoulders scored unreliable | A body box under `BODY_SCORE` (0.5) but at least `FACE_BODY` (0.3) counts when it alone would hold a detected face no confident body holds, by the same geometry as `face_owners`. A near figure whose body reaches the crop's bottom with no torso shown, and with a face or head landmarks, is seeded from its head (`9dfad69`) |
| Page 9 then stopped at lettering (`uncertain_detection`) | Lettering reported the face-kept body's raw 0.46 as a detection under 50% | A person's body detection is lettered with the stronger of its body and face scores (`5522973`) |
| Page 10: a two-shot stopped ("person masks overlap"); 885 px were shared | The girl's mask ran a ragged fringe along the boy's shirt, about 150 px long and up to 10 px thick. That is 1.3% of his mask, and its thickness (2.8% of his mask's side) is no different from a mask spilling onto an arm, so neither an area nor a thickness threshold separates it | `SEAM` is gone. A pixel both masks claim stays with the mask it lies deeper inside, by distance to that mask's edge. Each mask that gives pixels up is rewritten through `comic.hybrid_mask` and must still hold its own seeds; strict separation is still checked after (`33d364a`) |
| Fresh episode: all three male cast candidates had long hair and read as girls | The random look's hair-style row was shared by both genders: four of its five styles are long or tied | A male slot draws its hair style from male styles (`ff4824c`) |
| Every page's run time was mostly outside any GPU phase: page 8 had 1,900 of 2,588 s unaccounted, and trivial steps took about 1 min | The open editor re-read the 1.5 MB episode every 1.5 s. Each read costs about 2.8 s of server CPU (`json.loads` of the stage state 19 times alone is 1.27 s), on the same process as the job; with the tab parked, `/health` answered in 0.24 s instead of over 10 s | Every editor re-read first asks `GET /comics/{id}/stamp`: the revision, a CRC of the stage state, and job starts and ends. It reads the episode only when the stamp changed (`0d650a9`) |
| Pages 7 and 9: corrected faces lost the composed smile for the sheet's flat, half-lidded look | The correction prompt held the panel's actions but no expression, and the reference set the face | The correction carries the tagger's facial-expression tags (`EXPRESSIONS`) found on the composed person, never its identity tags (`44b1c17`) |
| Fresh run, page 2: the redrawn middle frame was two pictures side by side (the girl, a border, the boy) despite the prompt's "no dividing lines" | The people check counted two people and passed | A frame crossed by an unbroken ink line (`INNER_BORDER`, 98% of its height or width) with detected people centred on both sides fails like a wrong count. Replayed over all 76 saved attempts of both runs, it flags only this one: a shelf's edge and a door frame beside one person do not (`e21e7bc`) |
| Fresh run, page 3: stopped on "tags do not uniquely identify" | The boy showed only an eye and cheek at the wide frame's corner; the body box covered that sliver, SAM masked it, and the tagger read `1girl, green_eyes` | A frame whose people pass the count but fail segmentation or identification is redrawn like a count failure, at most twice; such an attempt is never a later redraw's starting drawing (`e21e7bc`) |
| Fresh run, page 3: a two-shot redraw stopped on "no reliable torso landmark" | The girl's shoulders scored 2.83 and 2.93 against 2.99. Her reliable hips lay on the frame's bottom edge, 3 px below a body box that stopped 8 px short of it, so they did not count as cut off | A reliable torso landmark within `EDGE` of the body box and at the crop's edge is cut-off evidence too (`a8f5aa1`) |
| Fresh run, page 3: the same frame then failed all three drawings. The first was a good over-the-shoulder shot with the boy's back to us, refused for "fewer than two reliable head landmarks"; the third swapped hair and eye colours between the two, which is rightly refused | Seen from behind, his only reliable head landmark was one ear (4.33) | A faceless figure's head seed needs one reliable head landmark, not two (`c6c37ec`). The frame still failed: its back view's pose put a shoulder at ear height, so the mask held only his hair. The person chose to raise the frame redraw limit `FRAME_REDRAWS` from 2 to 4 (`7a6fae8`) |
| Fresh run, page 3: the fourth redraw was good (하나, and 도윤 with black hair, green eyes and the blue sweater), yet "tags do not uniquely identify" | The style drew 도윤 girlish, the tagger said `1girl`, and the count tag rule zeroed his three distinguishing tags | Being tagged only with another character's count tag costs `MARGIN` (2) tags of evidence instead of all of it. The original intruder (one shared `shirt`) and the page-3 eye sliver (one `green_eyes`) still fail (`e16437d`) |
| Fresh run, page 4: a frame redraw signed itself "@HAGUSHI" in a corner | The episode style `@wagashi \(dagashiya\)` reaches MOSS verbatim, and neither MOSS negative named signatures | The page and frame-redraw negatives add `signature, watermark, artist name` (`8a60bce`) |
| Fresh run, page 5: "found 3 readable frames for 4" | Template `mz-57938b3af1ff` has rows 6.9% and 4.5% of the page high; the detector finds frames only from 8% | `layouts.DRAWN` (the detector's `MIN_FRAME`) keeps such templates out of the shortlist, and Draw and the preflight refuse a page that has one (`e89c4cb`; plan 10, "Frames the renderer can find") |
| Second fresh run ("우산 하나", leads 민준 and 유나), page 2: "an unwanted text region overlaps a protected person" | The top frame bled to three page edges, so the lower tier's white gutters and margin formed one region under the cleanup's area cap. Its holes were the two frames, so it read as a balloon holding both people | White reaching the canvas edge is the page's margin, never a balloon (`068dc70`) |
| Second fresh run, page 5: "found 3 readable frames for 4" on a drawable layout (`mz-969a7dc34fa6`) | MOSS ignored the scaffold: it drew the requested top strip and the row below it as one panel. Detection was right | A composition whose frames cannot be read is drawn again from the same scaffold with the next seed, at most `PAGE_REDRAWS` (2) times, each its own resumable step (`874d59b`) |
| Second fresh run, page 5 (redrawn): "balloon placement needs review (collision)" in panel 3 | An extreme close-up: its face box (bangs and braids, grown for protection) covered the whole frame, so no balloon position was clean | A face the pose outlines is protected brows to jaw; the hair stays a body the balloon may cover (`a55d55f`) |
| Second fresh run, page 9: "found 1 foreground people for 2 scripted people after 4 frame redraws" | The script listed both leads as drawn in "close up on the boy's surprised face"; every drawing rightly showed his face alone | A `close_up` frame must show at least one of its scripted people, each still identified among the whole cast (`dfdbfe6`) |
| Second fresh run, page 5 (resumed after `a55d55f`): still "collision" | The protected head was the outline, but the detector's face box still reached placement as a face | The largest face's detection is replaced by the outline, so placement and protection see the same head (`0e92b27`) |
| Second fresh run, exports: page 6 lettered "혼자서도 할 / 수 / 있었거든요?!"; page 3's rain sound covered the walking couple | Greedy wrapping at a narrow balloon left one short eojeol alone. A sound with no maker was weighted like an anchored SFX, which may cover its maker's body, so it went to the art's centre | Lines stay as many as greedy wrapping makes, broken as evenly as they go. A sound nobody makes avoids bodies as a balloon does (`AMBIENT_WEIGHTS`) (`d8bd678`) |

### Second fresh run: outcome

**끝까지 실행** on "우산 하나" finished all 10 pages (run panel: `끝남 · 142분`)
with no blocking attention. Its earlier stops each became one row above and were
resumed through the editor; no value was set by hand. The run's exports were
downloaded through the run panel's links: 10 PNG pages at 1702×2400, a 10-page
PDF, a CBZ of 11 entries, and a layered ZIP of 69 files.

`d8bd678` was checked live without a GPU redraw: pages 6 and 3 got
**이 쪽 › 말풍선 놓기** and a PNG re-export. Page 6 now reads
"혼자서도 할 수 / 있었거든요?!". Page 3's rain sound sits in the sky, clear of
both people.

Stamp polling was checked on the same episode. Idle for 30 s, the open editor
sent only `/health` (6), `/models` (1) and one run-to-end preflight: no stamp
and no episode read. After a queued balloon placement on page 6, it asked the
stamp once and read the episode once. Over the following 40 s it sent neither
again.

Residuals, recorded and not blocking:

- MOSS often ignores left/right staging (21 non-blocking notes).
- Frame redraws drift in clothing colour and lighting: page 8's green shirt, a
  warm frame on page 9, and a night frame on page 10.
- 유나 is not always drawn shorter than 민준.
- Page 3's background is blurred.
- A speaker the close-up leaves out would still stop at lettering
  (`unknown_speaker`). No such page appeared.

Screenshots and exports are in `artifacts/oneclick/shots` and
`artifacts/oneclick/exports` (git-ignored): `exports-sheet.png`,
`p6-before-after.png`, `p3-before-after.png`, `s18-drawn.png`.

One change was tried and reverted. Adopting a same-seed redraw with its edited
groups would have kept `petite, short`. The cast tests pin the deliberate
retag-from-the-picture behaviour, though, so the height words were added on the
Characters screen instead.

## Third run: tags then prose (2026-11-05)

The person read the second run's export and judged pages 1, 4 and 5 good and the rest slop:
- broken panels;
- clothes and backgrounds that kept changing;
- no continuity between scenes;
- a height difference that never varied;
- no perspective.

They set the prompt format (Danbooru tags, then 500 to 700 characters of prose per panel). They
asked for SDXL drawing sizes, cropped and never squashed, and reviewed the negative baseline
(the MOSS guide's tested tags without `nsfw`). Plan 5 records the rules (`792aa11`).

The same episode, "우산 하나", was rescripted in the editor: 40 panels with prose of 492 to 699
characters and three scene settings. The panel script was accepted with `확정`. The new casts no
longer fit five layouts: frames on pages 2, 4, 5, 6 and 7 were too narrow for two people side by
side. The guard disabled `끝까지 실행`, and each page's layout was re-picked with
`이 쪽 › 레이아웃 고르기` (the first suggestion) before the run.

| What was seen | Cause | Fix (commit) |
| --- | --- | --- |
| Every two-person panel of the second run noted "유나 stands left, but the scene stages 유나 right" | The hybrid prompt never carried the staging, and the new prose put the leads on whichever side the model chose | The prose panel's prompt ends with the scene's staging sentence (`staging.hint`), and the script is told to write each person on that side (`792aa11`) |
| A prose panel ignored the prompt edited in the editor, and monochrome | The prose prompt replaced the panel's own tags | The tags are the people counted, then all of the panel's own tags; the prose follows (`792aa11`) |
| Page 1: a white band with a second border above the bottom-right panel | MOSS drew a 31 px empty strip panel against the frame, and the frame split on the requested edge kept it | A frame's outer band that runs border, at least a gutter of blank rows, then a second line before the art is cut off. Replayed over the 31 saved compositions, only that frame moves (`f586427`) |
| From page 2 to 3 the server stopped answering (`/health` over 10 s), and episode reads kept arriving after the tab had left | The run panel's 1.5 s poll started 2.7 s episode reads before the last had finished: 630 stamp asks and 79 back-to-back reads in four minutes, then a backlog of hundreds | One re-read at a time, a call during one making one more after it, and each read spaced by the last one's duration. Afterwards the tab sent about 50 stamp asks a minute, with reads only on change (`d32525f`) |
| Page 2's first panel: the correction drew 유나's red hair salmon pink | Her sheet held `red hair, pink hair`, both read off her picture (하나's held `grey hair, blue hair`) | A sheet made from a picture keeps its strongest hair and eye colour unless the tagger says they are mixed (`616cb5e`). The existing sheets keep their tags; a new pick reads them again |
| Page 3 stopped: "found 3 readable frames for 4 after 2 page redraws" | Four full-width rows 289, 250, 191 and 484 px high: MOSS evened the rows, merged two, or drew the people across a gutter | The page is assembled from its scaffold, every frame drawn as a failed frame is redrawn (`a2f3276`) |
| Page 3, assembled: the boy's hoodie black in the first frame and royal blue in the second and fourth | His sheet held `hoodie` (0.88) with no colour: the hoodie in his picture is two-tone, and black hoodie scored 0.08 under the 0.17 threshold. Where the prose named no colour, each frame redraw chose one | A garment found without a colour keeps the tagger's likeliest colour of it beside it (`97f43da`) |
| Page 3's third frame, a 4.8:1 close-up: cut through the eyes, showing nose to chin | The redraw at 1536×640 was cut back at its centre. Its first drawing, a good close-up, failed the people check on the chin and shirt the centre kept | The cut moves just enough to hold the faces found on the whole drawing; a face longer than the cut keeps its brows and eyes (`561c776`) |
| Page 5 stopped: "panel 4: the speaker has no visible balloon tail" | A long thought of the small far girl was placed at the largest size against her protected head. Too near for a tail cost no more than the panel's far corner, and nothing flagged it. Replaying the saved placement reproduced it | Positions with room for a tail come first, before a smaller size is tried; the replay gives the balloon a tail at cost 1.05 instead of 17.3 (`31f083f`) |
| Page 5's first frame and page 6's second: black pillars beside the picture, or a thick black border inside the frame | The redraw's margins repeated the frame's edge pixels, and that edge is its ink border: the scaffold frame's 6 px outline became 105 px black bars in the starting sketch, which MOSS kept | The margins repeat the first line inside the outline (`04bfb5b`) |
| Page 10 stopped: "found 0 foreground people for 1 scripted people after 4 frame redraws" on a 894×306 bust of her | The second redraw drew her well and passed validation, then was refused ("no reliable torso landmark") when seeded again on its correction crop, grown to 1344×768's shape 30 px past the frame's bottom. The last two redraws started from a sketch with black bars above and below (the outline padding) and came back as that flat grey | Seeds are judged on the frame-bound crop in both places (`9048992`); the padding fix (`04bfb5b`) removes the bars |
| Page 10's lower-middle close-up stopped: three of four redraws showed a second boy beside him | MOSS pasted the page's reference picture, his full-body standing sheet figure, into the redraw | Redraws carry no reference; a face reaching a frame's bottom edge counts as cut off, so a close-up is seeded from its head (`3c17221`) |
| Page 10 drawn again with `그리기`: three compositions merged rows (three frames for four, then five), so the page was assembled; the top frame's first redraw, with no reference, was flat grey | An assembled frame's redraw started at 0.9 from its scaffold's flat grey, and without the reference MOSS kept it. The earlier redraws from the same scaffold drew people only because the reference picture steered them | With no saved drawing whose people passed, a redraw is drawn from text at its bucket; a saved drawing still starts one at `REDRAW_STRENGTH` (this change) |
| Page 10 drawn again on that change: one composition, its top and upper-middle frames redrawn from text with both leads in the rain; but the lower-middle close-up of the boy showed only the top of his hair, and passed | MOSS drew his head across the gutter, face in the frame below. The face detector boxed the hair 360 by 60 at the frame's bottom edge, the body detector the hair, and the pose check found landmarks in it | A face box at the bottom edge showing less than `FACE_SHOWN` (0.6) of its width fails the frame (`hybrid.cut_heads`). Uncut faces measured 0.88 to 1.1 tall to wide; replayed over the run's 58 saved attempts, only this frame among those that passed is refused. The top edge is not checked: page 2's scripted hand close-up shows the boy's chin above the book |

The redraws drawn from text came back in a softer, more painted rendering than the page's flat
composition (background drift, a recorded residual).

Seen good on pages 1 and 2:
- one-point perspective down the aisles;
- the same library in every frame;
- the outfits held (her black jacket and grey trousers, his black hoodie and shorts);
- 민준 a head taller, standing on his staged side.

Page 5's correction drew the boy's black hoodie grey, the body colour of his two-tone sheet
picture, while his sheet named no colour; the garment-colour rule (`97f43da`) gives the correction
prompt `black hoodie` on a sheet made after it. The girl's hair went salmon from her old `red hair,
pink hair` sheet, which `616cb5e` fixes for new sheets.

Page 4 passed on its first composition: one study table and one room in all four frames, each
lead on their staged side, the outfits held, and a believable eye level.

Page 5 passed after the resume on the tail fix: every balloon has a tail, the boy's hoodie black
and her hair red throughout. Page 6 (the rain at the entrance) passed on its first run. Its
bottom frame drew his colourless-sheet hoodie teal, and its close-up of him lost the rain behind
him to a plain gradient (residual: background drift between frame redraws). Thought balloons sit
at 27 to 36 px in the handwriting font, within the lettering ladder (`MIN_PX` 24), and read
smaller than speech at 44 px.

Pages 7 to 9 passed on their first run: the shared umbrella, the rain and each lead's side held
from frame to frame, with close shots and a wide establishing shot of the library. Page 8's top
frame still shows the outline padding's bars (drawn before `04bfb5b`).

## Fourth run: a fresh episode on the fixes (2026-11-05)

A new episode, "비 오는 날의 도서관", was built in the editor:
- style `@wagashi \(dagashiya\)`;
- 태준, made into a sheet from candidate 3 of three (black hair, blue sweater, black pants);
- 소라, the youthful heroine, from candidate 1 (red ponytail, brown cardigan, grey pleated skirt);
- the same situation with the new names, and 10 pages.

Both sheets came out with one hair colour and coloured garments (`616cb5e`, `97f43da`). The
height words (`average height`, `petite, short`) were added on the Characters screen. One press
of `끝까지 실행` wrote the script, chose the layouts and started drawing.

| What was seen | Cause | Fix (commit) |
| --- | --- | --- |
| Pages 1 and 3: every redrawn frame had no black frame outline | The redraw is drawn edge to edge and was pasted over the whole frame box, border included | Only the inside of the frame's own ink outline is replaced (`hybrid.outline`, shared with `hybrid.pad`); the backend was restarted on it at page 4 and the run resumed |

Page 1 held her outfit across three frames. Its top-right frame (her full-body reach, 192×330)
meets the close-up beside it at a single ink line instead of a white gutter. Page 2 kept one
library and both outfits through the book hand-off. Page 3 has her pointing at him down an
aisle with one-point perspective.

Page 4 passed on its first composition: one study table, both outfits and every frame outline
held. Page 5's three compositions could not be read, so it was assembled; all four frames were
drawn from text (`114eb9f`). They kept one reading room (green lamps, arched windows) and the
outfits, with their outlines (`7380622`). They were rendered more painterly than the composed
pages.

Pages 6 to 8 passed without a stop:
- page 6: the entrance in the rain, umbrella and bag carried over, her shorter than him;
- page 7: the shared umbrella and the height difference;
- page 8: the umbrella two-shot, her eye close-up, his wet sweater, and the walk away through one
  park.

Page 8's top frame drew her ponytail down and her nearly his height (residuals). Each page's
redrawn frames were again rendered more painterly than its composition.

| What was seen | Cause | Fix (commit) |
| --- | --- | --- |
| Page 9, his close-up: the sweater's blue changed along a straight line across his chest | The body box stopped 124 px above the frame's bottom while the sweater ran on. The crop built from it ended there, the mask covered 86% of the crop's bottom line, and the correction's blue ended at that edge | A person whose mask covers at least `MASK_REACH` (0.1) of a crop side inside the frame is cropped again to that frame edge and segmented once more (`hybrid.reach`, `641b05c`). Replayed over the run's 57 people, 6 crops grow, the others are unchanged |

### Fourth run: outcome

The run ended `done` with no attention raised. One press of `끝까지 실행` wrote the script, chose
the layouts, drew all 10 pages, placed the lettering and exported. The backend was restarted
once, at page 4, onto the outline fix, and the run resumed with `다시 시도`. The run panel's
exports were downloaded through the app into `artifacts/oneclick/exports/`:
- 10 PNG pages at 1702×2400;
- the PDF;
- the CBZ;
- the layered ZIP.

Each was opened and viewed:
- the PNG pages, one by one;
- the PDF in Chrome's viewer (10 pages);
- the CBZ: 10 PNG pages and `ComicInfo.xml`, with page 5 extracted and viewed;
- the layered ZIP: `pages/0001..0010.json` and `.svg`, `assets/`, `fonts/`, `episode.json` and
  `manifest.json`. Page 7's SVG, opened in place in Chrome, draws the art, the balloon and the
  SFX with the bundled fonts.

Stamp polling was checked again on this episode with the current editor (after `d32525f`).
Idle for 30 s, the editor sent only `/health` (5), `/models` (1) and one run-to-end preflight:
no stamp and no episode read. After a queued balloon placement on page 6 it asked the stamp
once and read the episode once, both at 3.0 s, and sent neither again over the next 40 s.

Page 10 closes the story: the umbrella face-off drawn as a full-bleed frame, then the walk away
and the two close-ups.

| What was seen | Cause | Fix (commit) |
| --- | --- | --- |
| Thought balloons read smaller than speech; page 1's narrow top-right frame held a four-line thought at the floor | Gaegu draws its syllables 0.59 em against Noto Sans KR's 0.82, so at the 24 px floor a thought read as speech at 17 px | Each font's px range is scaled by the fallback's drawn size over its own (`Font.size`, `SIZE_SAMPLE`, `lettering.text_px(panel, font_id)`). Re-placing all 10 pages' balloons through `이 쪽 › 말풍선 놓기` on the restarted backend raised no stop; thoughts now read at the size of speech (`exports/replaced-p1..10.png`) |

Residuals:
- Frames drawn from text are more painterly than their page's composition.
- Hair drifts between frames (page 8's ponytail down), and so does relative height (page 8 top).
- Narration is written as a reader's question ("소라의 다음 대사는 무엇일까요?"), a habit of the
  script stage.
- A thin coloured fringe runs along page 9's top frame edges.
- Page 9's sweater seam was drawn before `641b05c`.
- `641b05c` and `be6d2cd` came after the run's pages were drawn. `hybrid.reach` is checked by
  its unit test and by the replay over the run's 57 people, not by a fresh drawing. The
  lettering size is checked by re-placing all 10 pages.

## Retry on the retained page after the guard (2026-11-08)

The narrow-column guard section above recorded the Draw refusal, the layout suggestion and
the accepted Draw (job 62) on the person's page. No record showed what the editor's resume
does there once the guard is in. This check covers that and nothing else: one page, episode
`ade42e1c-2fe3-46c6-9b27-6da6de5da9ec`, page 1 (`90707532-…`). No other episode, gallery,
log, environment file or record was read. The episode was neither accepted nor exported.

Setup. No backend was running. The person chose to have the agent start one on current main
(`57d946a`) and stop it afterwards. It ran as `python -m studio.server --port 8765` in the
`ai-generation` env with the default repo-root data dir; the editor read revision 85 of the
episode from it. Vite served 5173. A visible, maximized Chrome (window 1920 × 953, profile under
`artifacts/retry-after-guard/`) was driven over CDP 9224 with Playwright page-level events
only, never OS pointer or keyboard input. At the person's request, a Chrome left from an
earlier check (PID 71852, CDP 9222) was confirmed by command line and stopped first.

Before the press, read-only from the store and through `hybrid_service`:

| Panel (reading order) | Frame wide to tall | People | Needs |
| --- | --- | --- | --- |
| 1 | 1.91 | 2 | 0.90 |
| 2 | 0.92 | 1 | none |
| 3 | 0.96 | 1 | none |
| 4 | 3.26 | 2 | 0.90 |

Layout `mz-88c0a6dc0530`, the suggestion applied in the guard check. `hybrid_service.cramped`
returned `[]`: Draw would not be refused on this page now. The attempt the resume matches
(same input hash, `8fb46a27…`, under current main) is run `b1ab06d9-…`, job 62, `failed` with
`person mask misses a verified foreground point`. Its checkpoints hold composition 98 and
the crops and masks of the first two frames' people; it paused at segmentation.

The control. The `다시 시도` label now belongs to the run control (`RunPanel`). On this
episode that control would resume the cancelled four-page Run to end, whose target is export.
That is outside this check. The page's own resume is the 1컷 card's `저장한 단계부터 검사·처리`
button (`EpisodeEditor.tsx`, `onResume`). It is the control that sends `resume: true` to
`hybrid_service.start`, past the guard. Selecting panel 1 on the canvas and pressing it sent:

```json
POST /comics/ade42e1c-2fe3-46c6-9b27-6da6de5da9ec/runs
{"expected_revision": 85, "request_id": "f520002f-1d48-4be3-b72f-29dd3a045c24", "stage": "render",
 "panel_ids": ["d1116717-e169-44f6-927f-848912ed7807"], "resume": true}

202 {"run_id": "8381b3bc-af6a-4a10-bdcf-7b30c6b28b8d", "job_id": 63, "revision": 86}
```

Job 63 ran to its end: `done` in 766.054 s (model load 204.8, text encode 23.3, reference
encode 8.5, sampling 294.4, VAE 12.3, model move 4.7, other 217.9). It peaked at 7.49 GiB
allocated VRAM and 8676 MiB sampled whole-card memory (every 5 s, desktop and Chrome included).
The page run `bf34e9e9-…` records `resumed_from b1ab06d9-…` and keeps composition 98 as its raw
source. No new page composition was drawn.

- On composition 98, current main's segmentation passed the panel that had paused: panel 1's
  two people were masked as 108 and 110 (crops 107 and 109). Panels 2 and 3 gave masks 112 and 114.
- Panel 4's first attempt failed identification (`the masked person's tags do not uniquely
  identify one scripted character`). Its frame alone was redrawn once: init crop 119
  (1024 × 461), MOSS 121 at 1536 × 640 (attempt 274.14 s, including a 183 s cold MOSS load and
  68.6 s of sampling), cut back 122, mask 124, working page 125. Its people became masks 129
  and 131.
- Six Anima corrections, 132–137, then composite 138 and page cuts 139–142.

All four page-1 panels reached normal `review` at revision 87, with no attention entry. The
1컷 card reads `검토`, and the inspector says character correction and dialogue placement are
complete. Composite 138 was inspected beside 98. Panels 1–3 keep 98's drawing with the corrected
people. Panel 4's redrawn frame shows both scripted people, but its classroom is lighter and has
lockers the other frames lack. Faces stay faceless, as the sheets ask. That background drift is
recorded, not repaired.

What this did and did not show about the guard. The page's geometry is not one the guard
refuses, so this live check does not show the resume bypassing a refusal. It shows that after
the guard, the resume on the retained attempt is accepted (202, not 422) and carries the real
page into render review. The bypass on a too-narrow frame rests on
`test_resume_of_a_retained_attempt_on_a_too_narrow_frame_is_accepted`
(`backend/tests/test_comic_hybrid_api.py:396`). It was rerun for this record: 1 passed.

Also seen, not investigated. While the run control was idle it showed a preflight line for
page 3: `the top left panel (panel 3) is 0.63 wide to tall, too narrow for its 2 people`.
Page 3 is outside this check.

Evidence stays outside Git in `artifacts/retry-after-guard/`: `before.png`, `retry.png`,
`after.png`, `compare-98-138.png` (98 left, 138 right), `before.json`, `retry.json`, `job63.json`,
`job63-watch.log`, the controller `live.mjs`, the read-only probe `before.py` and `stop.log`.
Afterwards the backend (PID 73212, `python -m studio.server --port 8765`), the Vite `node.exe`
on 5173 (PID 98564) and the check's Chrome (PID 76968, CDP 9224) were confirmed by command
line and stopped by PID. No listener remains on 8765, 5173 or 9224, and no backend of the
person's was running before or after.

## Fifth run: a fresh episode from the cast screens (2026-11-08)

This run built a fresh episode on `main` at `86f62e8`, which has the cast and sheet screens of
PRs #75 and #77, and the fixes `641b05c` and `be6d2cd`. It looped as the fourth run did: each
stop was fixed in shared code, the backend restarted on the commit, and the run resumed with
`다시 시도`. The store was a scratch one, `artifacts/fifth-run/data`, served by a scratch backend
on 8765. The editor ran in a visible, maximized Chrome driven over CDP 9225, with page-level
events only. The only paid calls were Gemini's, for the script and the layout.

Setup, all in the editor:
- a new episode, "골목 끝 다과점";
- style `@wagashi \(dagashiya\)` under 고급 › 에피소드 › 화풍 태그;
- two cast slots made from candidates:
  - 준호 (male): candidate 1 was saved as sheet #1. Of his three candidates, the third never
    finished: the backend exited with a segmentation fault (139) right after offloading
    `anima-2.9b` to system RAM, with no traceback and no Windows event entry. A restart with
    `PYTHONFAULTHANDLER=1` never saw it again, and the job is recorded `failed: interrupted`.
  - 서아 (female): candidate 1 of three was saved as sheet #2.
- height words on the Characters screen: `average height` for 준호, `petite, short` for 서아;
- a Korean situation: a summer-vacation romantic comedy in an old alley sweet shop, ending in a
  rain shower shared under the eaves;
- 10 pages, with Gemini as the script provider.

`끝까지 실행` was pressed once, at 16:38.

| What was seen | Cause | Fix (commit) |
| --- | --- | --- |
| Script, panels stage: the panel script was refused for short proses | Gemini's first answer had nearly every prose under `PROSE[0]` (13 replayed answers: 38–39 of 39 short). The one repair left up to 32 short or overran `PROSE_CEILING`, and the fourth run's own request replayed on current code failed the same way | Before an answer is judged, each short prose is lengthened by sentences the model writes to append, at most `PROSE_PASSES` (3) calls (`script.lengthen`, `d465495`). On the resume the stage passed with one answer and two lengthen calls |
| Page 1, panel 1: `balloon placement needs review (collision)`; 3,984 positions fit, none clean | A hands close-up's fragment box held three quarters of the frame and was protected as a head | A fragment is a body in placement: balloons may cover it at `WEIGHTS["body"]` (`fragments` in its detection, `bubbles.occupancy`, `b312fc8`) |
| Page 1, panel 2: `the speaker has no visible balloon tail` | A thought over the close-up girl's hair, her head filling a narrow frame: its 23 clean positions all lay within `TAIL_GAP` + 2·`MIN_TAIL` of her head, so `bubbles.tail` drew none | A balloon within `BESIDE` of the head of the only person its panel shows is theirs without a tail (`bubbles.beside`, `tailless` "beside", `46fa1e1`) |
| Page 3, panel 3: `unknown_speaker, uncertain_detection` | A close-up of both players' fists was one fragment, so nobody was identified. Her thought had no anchor, and "0 faces found for 2 people" was counted against both leads | In `UNSEEN_SHOTS` (`close_up`) a cast speaker with no anchor is an off-panel voice: no tail and no question. The people count asks for one person (`70333be`). The same panel's staging is `not_staged`, not `unverified` (`62cf50f`) |
| Page 4, panel 2: `balloon placement needs review (collision)`, no clean position | A long thought in a narrow 437×512 bust frame was 394×328 px at its floor (`ASPECT` 1.8) and overlapped her head wherever it went | When the usual block is clean nowhere at any size, the search runs again at `WIDE` (4.0): 426×138 under her chin, clean, with a tail (`3586030`, which also counts a fragment as another person in `beside`) |

Each fix has its unit test in the file that owns it:
- `test_comic_script.py`: `test_short_proses_are_lengthened_by_appended_sentences_before_the_answer_is_judged`;
- `test_comic_bubbles.py`:
  - `test_a_fragment_filling_its_frame_is_a_body_its_speakers_balloon_may_cover`;
  - `test_a_balloon_against_the_head_of_the_only_person_shown_is_theirs_without_a_tail`;
  - `test_a_close_ups_speaker_it_does_not_show_is_an_off_panel_voice`;
  - `test_a_balloon_clean_nowhere_in_its_usual_shape_is_tried_wider_before_it_collides`;
- `test_comic_staging.py`: `test_the_check_reads_staged_reversed_unverified_and_not_staged`, extended.

Before each restart, the stopped page's retained record was replayed through `bubbles.place`
and the lettering check: pages 1, 3 and 4 validated. The `WIDE` replay moved only the stuck
balloon; every other balloon of those pages kept its box. Focused runs:
- `test_comic_bubbles.py` and `test_comic_staging.py`: 108 passed;
- `test_comic_staging.py`, `test_comic_hybrid.py` and `test_comic_hybrid_api.py`: 156 passed.

Each resume drew no new composition. It lettered the retained drawing again: 15 s and 18 s for
page 1, 41 s for page 3, 56 s for page 4.

Drawing time per page (the `comic.hybrid` job that drew it; peak VRAM 7.5 GiB on every page):

| Page | Seconds | Note |
| --- | --- | --- |
| 1 | 869 | stopped twice in lettering, resumed on the retained drawing |
| 2 | 1862 | all three compositions unreadable: assembled, every frame drawn from text |
| 3 | 1114 | stopped in lettering, resumed |
| 4 | 1068 | stopped in lettering, resumed |
| 5 | 927 | |
| 6 | 982 | |
| 7 | 1074 | |
| 8 | 885 | |
| 9 | 812 | |
| 10 | 1278 | |

### Fifth run: outcome

The run ended `done` at 21:38 with no attention raised: none on the run, none on the episode,
no staging flag and no balloon flag. One press of `끝까지 실행` did the whole run:
- wrote the beats, pages and panels;
- chose the layouts;
- drew all 10 pages;
- placed the balloons and lettered them;
- exported.

The run records 11,567 s of stage time, 11,219 s of it rendering. The backend restarted five
times on fixes, at the five stops. After the third restart it was launched detached from the
agent's task runner: at its two-hour limit the runner stops a task's whole process tree, and
it had already taken the first Chrome.

The run panel's links downloaded the exports through the app into
`artifacts/fifth-run/exports-fifth/` (moved there from `exports/` before the sixth run):
- 10 PNG pages at 1702×2400;
- the PDF;
- the CBZ;
- the layered ZIP.

Each was opened and viewed:
- the 10 PNG pages: 9 and 10 one by one, 1 to 8 on two contact sheets of four
  (`shots/fifth/export-sheet-1-4.png`, `-5-8.png`);
- the PDF in Chrome's viewer: 10 pages;
- the CBZ: `0001..0010.png` and `ComicInfo.xml`, with page 6 extracted and viewed;
- the layered ZIP: `pages/0001..0010.json` and `.svg`, `assets/`, `fonts/`, `episode.json` and
  `manifest.json`. Page 7's SVG, opened in place in Chrome, draws the art, the balloons and the
  sound with the bundled fonts.

The story reads through the 10 pages:
- the reach for the last bag of marbles;
- the rock-paper-scissors bet and the sweeping;
- the recognition: they played in the same alley as children;
- the downpour and the shared candy under the eaves;
- her offer to come back tomorrow, and the sunset close.

Fixes that landed after a page was already drawn:
- `b312fc8` and `46fa1e1` re-lettered page 1, `70333be` page 3 and `3586030` page 4, each on its
  retained drawing; none of those pages was drawn again.
- `3586030`'s `WIDE` shape and its `beside` correction came after pages 1 to 3 were lettered.
  The replay shows their balloons unchanged under it.
- `62cf50f` changes a read-time view: page 3's staging flag cleared once the backend ran it.
- `d465495` landed before any page was drawn and wrote every page's panel script.

Residuals seen (none stopped the run):
- Hair and clothing drift in redrawn frames:
  - page 4's last close-up draws her hair black, page 5's second-row two-shot brown;
  - page 8's last frame puts her in a school blazer;
  - his grey-green hoodie turns teal on pages 6, 7 and 10.
- Page 2 was assembled: its frames, drawn from text, are more painterly than the composed pages.
- Page 1's last frame draws her straining face oddly puffed. Page 7's top-right frame sets a
  giant first-person hand before a tiny her.
- Page 9's bottom-left thought trails its dots toward his hoodie rather than toward her.
- Page 10's sound "노을" sits in the wide blank gutter between its two frames, in no frame.
  Page 4's gutter under its top frame is as wide.
- Page 10's closing narration is a reader's question ("내일은 어떤 이야기가 기다리고 있을까.").

Evidence stays outside Git in `artifacts/fifth-run/`:
- the controller `drive.mjs` and its steps `s1`…`s11`;
- `restart.sh`, `watch.py`, `watch.log` and `watch-cur.log`;
- `backend.log`, which starts each backend with its commit;
- each stop's retained record (`stop2`…`stop5-hybrid.json`) and its panel renders in `shots/fifth/`;
- the prose replays in `results/`;
- `timings.py`, `dump_hybrid.py` and `show_panel.py`.

### Fifth run: the person's verdict (2026-11-09)

The person viewed the ten pages and judged them not watchable, for three things that never
stopped the run:
- page 10's sound in the gutter;
- dialogue that is cringeworthy translationese (오글거림, 번역체);
- inconsistent proportions: the male lead suddenly drawn about ten heads tall. This is not the
  scripted height gap between the leads.

The fixes:

| What was seen | Cause | Fix (commit) |
| --- | --- | --- |
| Page 10's "노을" in the blank gutter between two frames | `bubbles.home` kept a sound whose centre lay in no frame where it was | A sound in no frame moves into the nearest frame (`49e4b2d`); replayed on page 10's record, it moved into the bottom frame and the page validated |
| Dialogue as translationese | The lines are written inside the English panel script, in the same answer as the prose | `script.speak`: one more call under the Korean instructions `script.SPOKEN` rewrites every line and narration as spoken Korean, within `max_chars` (`eb778f7`) |
| Page 4's top frame: the boy with a broom drawn long-legged, 8.5 face heights tall | The prose rule asked "how tall each is beside the other", and the prose made the gap the subject ("towering a full head above the short girl"). Nothing measured a figure | `script.HEIGHTS` gives heights only as the tags do. `hybrid.heads_tall` measures each person whose face and ankle show; over `HEADS_MAX` (8.0) the frame is redrawn (`eb778f7`) |

`HEADS_MAX` was tuned on the fifth run's retained records (`artifacts/fifth-run/measure_heads.py`):
- every standing figure whose ankle showed measured 6.1 to 7.5 face heights;
- page 4's boy measured 8.5;
- seated, cut and foreshortened figures measured lower.

The grid of the full-figure frames is `results/heads-grid.png`. Page 2's top frame, a high angle,
measured 5.4 though it read tall; its prose was the "towering" one.

`SPOKEN` was replayed three times on the fifth run's 47 lines (`replay_speak.py`,
`results/replay-speak-1.json`, `-2.json`, `replay-speak.json`):
- The first wording cut meaning ("내기에서 진 건 진 거고..." lost its reason) and dropped question
  and exclamation marks. It kept one 존댓말 slip to a classmate ("왜 보를 내요") and left the
  closing narration a question.
- The third, with rules on meaning, register between peers, punctuation and plain narration,
  rewrote 28 of 47 lines without those slips. Examples: "치사하게 왜 보를 내고 그래!" and
  "석양이 지는 골목에 비가 갠다."

Focused runs on `eb778f7`:
- `test_comic_hybrid.py` and `test_comic_script.py`: 146 passed;
- `test_comic_hybrid_api.py`: 26 passed;
- `test_comic_runner.py`: 51 passed, run on the dialogue pass before `HEIGHTS`, the proportion
  check and the `SPOKEN` tuning. Its fakes answer the dialogue pass by `SPOKEN`'s unchanged
  opening, and its fake pose has no ankle, so the proportion check never measures;
- `test_comic_script.py` after the last `SPOKEN` wording: 52 passed.

The person chose a fresh full run to prove the fixes: the sixth run below.

## Sixth run: a fresh episode on the verdict's fixes (2026-11-09)

This run built a fresh episode on `eb778f7`, which carries the three fixes above. The store, the
scratch backend on 8765 and the visible, maximized Chrome on CDP 9225 were the fifth run's, and
the editor was again driven with page-level events only. The only paid calls were Gemini's, for
the script and the layout.

Setup, all in the editor:
- a new episode, "소나기 그친 다과점";
- style `@wagashi \(dagashiya\)`;
- two cast slots of three candidates each:
  - 태오 (male): candidate 3 (red hair, green eyes, hoodie) was saved as sheet #3;
  - 유나 (female): candidate 1 (brown hair, long hair, green eyes, blue sweater) was saved as
    sheet #4;
- height words on the Characters screen: `average height` for 태오, `petite, short` for 유나;
- the fifth run's Korean situation with the leads renamed: an old alley sweet shop, the last bag
  of marbles on the top shelf, rock-paper-scissors, recognition, a shower under the eaves, and
  her offer to come back tomorrow;
- 10 pages, with Gemini as the script provider.

`끝까지 실행` was pressed once, at 07:12.

No stop: the run raised no attention, so there is no stop table and no fix. Once, the backend was
stopped for the person's use of the GPU. That was at 08:56, while page 6 was being drawn: its
job 41 is recorded `failed: interrupted` after 1,483 s. The backend restarted at 09:12 on `a1158be`,
which adds only the verdict record to `eb778f7`. The run panel reported `interrupted` ("the app
stopped while this run was running: resume it"). One press of `다시 시도` resumed it, and page 6
was drawn again from its start.

Script stages: beats 6 s, pages 4 s, panels 82 s (with its lengthen and `SPOKEN` calls), layout
10 s.

Drawing time per page (the `comic.hybrid` job that drew it; peak VRAM 7.5 to 7.6 GiB on every
page):

| Page | Seconds | What the composition needed |
| --- | --- | --- |
| 1 | 553 | composed on the first drawing |
| 2 | 1189 | two drawings unreadable (3 and 2 frames for 4); the third composed. A frame with nobody found was redrawn |
| 3 | 1687 | all three drawings unreadable (3 frames for 4): assembled, every frame drawn from text |
| 4 | 1028 | one drawing unreadable (3 for 4); the second composed |
| 5 | 1187 | one drawing read as 5 frames for 4; the second composed. A frame with an extra person was redrawn |
| 6 | 1532 | composed. Two frames were redrawn after pose found no head or torso landmark. The interrupted attempt before it took 1,483 s |
| 7 | 1285 | one drawing unreadable (2 for 3). Three frames were redrawn: a person in the people-less frame, and two two-shots with nobody found |
| 8 | 1145 | composed. Redrawn: a frame with a duplicated head, and a two-shot with one person found |
| 9 | 1058 | one drawing read as 5 frames for 4; the second composed |
| 10 | 744 | composed on the first drawing |

No frame was refused by `HEADS_MAX`: no record carries a "heads tall" review.

### Sixth run: outcome

The run ended `done` at 10:56 with no attention raised: none on the run, none on the episode, no
staging flag and no balloon flag. Rendering took 11,408 s across the ten pages' jobs; the
interrupted attempt added 1,483 s. Export took 128 s.

The run panel's links downloaded the exports through the app into
`artifacts/fifth-run/exports-sixth/`:
- 10 PNG pages at 1702×2400;
- the PDF;
- the CBZ;
- the layered ZIP.

Each was opened and viewed:
- the 10 PNG pages, one by one (`shots/sixth/export-p01.jpg` … `-p10.jpg`);
- the PDF in Chrome's viewer: 10 pages (`shots/sixth/open-pdf.png`);
- the CBZ: `0001..0010.png` and `ComicInfo.xml` (`YesAndRightToLeft`), with page 3 extracted and
  viewed;
- the layered ZIP: `pages/0001..0010.json` and `.svg`, `assets/`, `fonts/`, `episode.json` and
  `manifest.json`. Page 7's SVG, opened in place in Chrome, draws the art, the narration box and
  the sounds with the bundled fonts (`shots/sixth/open-svg-p7.png`).

What the fifth run's verdict asked for, as seen on these pages:
- Sounds in gutters: every sound lies in a frame, including page 9, whose gutter between its
  second and third frames is wide.
- Translationese: the lines read as spoken Korean between classmates. Examples: "키도 작으면서.
  내가 꺼내줄게.", "졌으면 약속대로 가게 정리 도와야지.", "그치? 일부러 찾아둔 거라구.". The
  narration is plain: "갑자기 하늘이 어두워진다.", "여름날의 추억이 반짝이기 시작한다.".
- Proportions: no figure is drawn far taller than the others. The tallest standing figures
  (page 5's bottom frame, page 9's top right) read about seven heads.

Residuals seen (none stopped the run):
- Two lines misuse the auxiliary of 도와주다, both 유나's:
  - page 3, "누가 작대? 안 도와주거든!" (for "안 도와줘도 되거든!");
  - page 9, "저기, 내일도 와서 도와주면 안 돼?" asks him to come help, while she is the one
    offering ("도와줘도 돼?"). His "응? 내일도?" and her "응! 내일 꼭 올게!" follow her meaning.
- Page 6, "그걸 네가 어떻게 알어?": a spoken spelling of 알아.
- Page 5's composition has frames out to the page edge (0.4% margins) where the other pages keep
  the layout's 5–6%. Its bottom frame holds a row border MOSS drew inside it, visible as two
  short ticks at the frame's left and right edges.
- Page 7's top two frames carry a strip of MOSS's own gutter and the next panel's edge along
  their bottom border.
- Page 3 was assembled: its frames, drawn from text, are softer and more painterly than the
  composed pages, and its third frame sets her small and far behind his close head.
- Clothing drift: 유나's sweater is pale blue in page 10's top frames, and the pale shading on
  its chest reads oddly. 태오's hoodie ranges from navy to cyan across pages 1, 4 and 8.

Evidence stays outside Git in `artifacts/fifth-run/`:
- `watch.log`, from `=== sixth run`;
- `backend.log`, whose starts give each commit;
- `exports-sixth/` and `shots/sixth/`;
- `ep6.json`, the episode as the API returned it after the run.

### Sixth run: the person's verdict (2026-11-09)

The person viewed the ten pages, with the residuals above named to them, and judged them
watchable. The residuals stay recorded and unfixed.
