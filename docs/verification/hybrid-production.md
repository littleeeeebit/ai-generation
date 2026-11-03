# Unified hybrid comic workflow — implementation evidence

This is an implementation receipt, not completed acceptance. The production editor route uses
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

The third page remains under development. Job 266's actual source contained an extra head;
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
claim automatic parity with every supervised trial, unfamiliar-cast acceptance or normal-desktop
adoption of the complete hybrid workflow. The Run to end check reuses completed art and manually
accepted agent-authored script/layout fixtures; it does not exercise paid script/layout providers
or establish a new multi-page orchestration render run.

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
Final code, remaining affected fixtures, checks and test cleanup remain
pending. Repository-wide verification is server-owned.
