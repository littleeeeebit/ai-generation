# One-page MOSS to Anima hybrid trial

## Revised demonstration requirement

After rejecting the fifteen-page Anima draft's quality, the person selected a one-page
hybrid experiment: MOSS draws the first approved page as one image from natural language;
Anima then corrects its six character appearances using the approved references. Keep the
faceless tall boy, short girl, casual clothes and exact episode tag
`@wagashi \(dagashiya\)`. This is a comparison checkpoint, not approval to replace the
renderer, regenerate fifteen pages or ship an automatic hybrid comic mode.

The previous readiness requirements and evidence remain in
[moss-readiness.md](moss-readiness.md). The earlier draft and references remain in
[romcom-snapref-comparison.md](romcom-snapref-comparison.md). Nothing in private stores,
user galleries, secrets, logs, LoRA metadata or ComfyUI was inspected or changed.

## Small production change

`inpaint.anima` now accepts the existing optional `SnapRef` request model. It verifies
reference artifact kinds through that model, captures the reference before the target's
LLLite inpainting control is installed, and repaints through the existing sampler and mask
composite. Optional reference guidance forces full-step CFG; inpainting already has no step
cache. Success and exceptions clear the reference and restore the CFG endpoint. Output
parents include the actual reference images. With no reference, the existing sampling,
LLLite control and composite remain unchanged. No conditioning mathematics, character
selection, renderer default or global negative-prompt default changed.

The general image form still has no new public SnapRef picker. A scratch-only harness in
`frontend/tests/hybrid-page.*` prefills the production `GenerateBar`, displays the reference
and mounts the production `MaskEditor`. It verifies the resolved scratch destination before
mounting. Actual button clicks call real routes; it supplies no fake rendering responses.
Its query cache disables unrelated catalogues. This is test apparatus, not a product screen.

## Isolated execution

The backend uses the absolute data directory `artifacts/romcom-approved/data`, an empty
agent-created provider env file, `STUDIO_COMPILE=0` and
`STUDIO_SNAPREF_VERSION=v2a-pre2`. It runs on 8765; Vite runs on 5173. References are the
approved agent-generated Anima artifacts 8 and 10. The existing 65,772,872-byte LLLite
inpainting weight was hard-linked into the owned scratch control directory; no model was
downloaded or written into the normal model directory.

The initial budget was one 1.40625 MP MOSS render and six sequential approximately 0.8 MP
Anima crops, on the RTX 3080 10 GB with 64 GB RAM and about 134 GiB disk free. Two additional
background-only inpainting passes removed MOSS's unwanted balloons. The second repairs an
incomplete first removal mask; it is not a concealed character reroll. SAM masks were
prepared before restarting the scratch backend to release its resident GPU model, so it
would not compete with reference-guided Anima. No paid providers were called.

MOSS job 105, artifact 88, used Base + CharRef at 1.0, reference 10, 1024 × 1440, 50 steps,
CFG 3, shift 5 and negative-branch skip 22. Its English prompt described all four panels
and both characters; there was no JSON layout or scaffold. It took 322.827 seconds including
96.577 seconds of cold loading; peak allocated VRAM was 6.43 GiB. MOSS kept four frames
and varied the gestures, but added garbled balloons despite the prompt and changed the
girl's trousers into a skirt. Only the girl was an image reference; the boy was described.

The agent selected six context rectangles and prompted SAM through the actual mask editor.
The first pass missed some hair/clothes or included a neighbour's sleeve. Additional
positive/negative clicks repaired four masks. All mask attempts remain in the evidence.
This preparation was supervised, not an automatic person-to-reference assignment system.

| Correction | Job | Artifact | Seconds | Peak allocated GiB |
| --- | --- | --- | --- | --- |
| Initial balloon removal | 145 | 128 | 76.982 | 6.14 |
| Panel 1 boy | 146 | 129 | 45.529 | 7.46 |
| Panel 2 girl | 147 | 130 | 44.473 | 7.46 |
| Panel 3 boy | 148 | 131 | 46.153 | 7.46 |
| Panel 3 girl | 149 | 132 | 43.043 | 7.46 |
| Panel 4 boy | 150 | 133 | 38.275 | 7.46 |
| Panel 4 girl | 151 | 134 | 39.280 | 7.47 |
| Balloon outline/tail mask repair | 153 | 136 | 33.628 | 6.24 |

Each character correction used its own single reference, SnapRef v2a-pre2 `cs` at strength
0, reference budget 1 MP, inpaint strength 0.55, 30 steps, CFG 4.5, CFG end 1, mask grow 0
and feather 8. Each actual job's timing notes name the adapter, and its output parents name
the reference. The actual artist tag is present in all six character requests. Both cleanup
passes have no SnapRef and operate only on balloon masks. All eight inpainting jobs finished.
The inpainting browser receipts record no page errors or failed requests.

The final scratch instance is `e2569c5b-bf90-41d1-a62a-ba7ca8fda55f`. Its resolved model
root remains below `artifacts/romcom-approved/data/models`; restarts did not change the
store or references. Job requests and IDs, rather than process-local state, identify outputs.

## Inspection and scope limits

The page was assembled at the original 1024 × 1440 by resizing only corrected crops and
compositing inside their masks. Exact pixel comparisons found zero changed pixels outside
each job's mask and zero outside the union of final page correction masks. The original
MOSS page is retained, including its garbled text. The comparison's MOSS baseline receives
the same balloon cleanup as the hybrid, so the character comparison does not confuse
text removal with identity correction.

The approved six Korean lines were lettered afterward with the existing comic Page models,
placement and SVG/PNG renderer, at 1702 × 2400. This is offline fixture assembly using
file-backed image keys, not persisted artifact IDs or a new integrated episode renderer.
The actual generated panel cuts supply the pixels. Placement uses inspected head regions
and confirmed speaker anchors. The last exchange and one middle balloon were adjusted
editorially for reading order, head clearance and visible tails. Final checks confirm six
fitted text objects per version, no protected-head intersections and tail endpoints outside
the balloon bodies. Head protection does not prove all possible semantic placement errors.

Visual inspection: the hybrid retains the whole-page MOSS scene/perspective and gets closer
to the approved Anima hair, eyes, facial rendering and clothes; the girl in panel 3 now has
trousers. It does not solve anatomy. The overlapping hands in the final panel remain malformed,
and some facial attitude and shading changed. The person must judge the style; no quality
pass, reliable fully automatic correction or reference-adapter superiority is claimed.

The visible comparison provides cleaned MOSS versus hybrid with the same Korean dialogue,
the untouched MOSS original, the previous Anima page, both approved references, six original
crop/output pairs and the final masks. Full-resolution PNGs are linked in that window.
Generated evidence and assert-based trial scripts stay outside Git under
`artifacts/romcom-approved/results/hybrid-page/` and its parent.

## Focused checks and test cleanup

All Python commands use the existing `ai-generation` conda environment.

| Command | Final result |
| --- | --- |
| `python -m pytest backend/tests/test_image_editing.py backend/tests/test_control_detailer.py -q` | 69 passed in 104.39 s |
| `python -m pytest backend/tests/test_image_editing.py::test_inpainting_uses_its_reference_and_clears_it_before_the_next_job backend/tests/test_image_editing.py::test_lineage_and_the_composite -q` | 5 passed in 21.27 s after retaining the original parent-list semantics |
| `npm run gen:api` in `frontend/` | Regenerated against the updated scratch backend; no committed schema difference |
| `npm run build` in `frontend/` | Passed; existing Vite configuration and large-chunk warnings |
| `npm run lint` in `frontend/` | Passed; six existing warnings outside changed files |
| `npx tsc --noEmit --jsx react-jsx --module ESNext --moduleResolution bundler --target ES2022 --esModuleInterop --skipLibCheck --types vite/client,node tests/hybrid-page.tsx` | Passed after the harness's schema type/shape guard |
| `node artifacts/romcom-approved/hybrid-form-check.mjs` | PASS: final production form mounts with reference and exact style, no new jobs or page errors |
| `python artifacts/romcom-approved/hybrid-composite.py` | PASS: crop and page pixels outside all correction masks are unchanged |
| `python artifacts/romcom-approved/hybrid-letter-check.py` | PASS: both six-line pages fit, avoid protected heads and have visible tail endpoints |

The initial affected test run found one stale golden schema description left by the earlier
SnapRef version-selection change: 1 failed, 68 passed. Only that description was updated;
no field or validation assertion was removed. The new parametrized regression covers real
API reference validation, successful masked composition/lineage, missing weights, failed
reference capture, interrupted sampling, CFG restoration, LLLite cleanup, and the following
reference-free job. The cleanup audit retained all current image-editing/detailer regressions
and the golden schema check; it found no obsolete tests, duplicate coverage to remove or
expired skips/xfails. Final repository verification remains server-owned and pending.

The final parent-list cleanup preserves the original reference-free lineage expression.
All recorded trial parent arrays contain unique IDs, so the final expression produces the
same provenance for these actual jobs; the five focused lineage/cleanup checks ran after
that change. The successful GPU evidence is reused for unchanged sampling and masks.
After final checks, only the owned progress browsers were closed. Scratch backend PID 50100
and Vite PID 80176 were stopped after process and instance/destination verification.
The final file-based comparison window was reopened against the last lettered PNGs and
its controls were rechecked; it remains open. No new fifteen-page run, push, PR or review
was started. The next step depends on the person's visual judgment.

## Approved hand refinement checkpoint

The person selected `Refine this hybrid`: repair the final panel's overlapping hands on
this one page, preserving the previous hybrid and all other pages. This does not authorize
a fifteen-page hybrid replacement or a new automatic renderer. The agent treated both
interacting hands as one connected region rather than repainting each person's hand in
isolation. The reviewed mask includes their sleeve junctions but excludes both faces.

The resumed backend instance was `f32d155a-0351-411b-b357-d3c37f42e608`, with the same
absolute `artifacts/romcom-approved/data/models` destination. The production `GenerateBar`
was mounted in the existing isolated harness, the actual Generate button was clicked, and
its POST response was watched before submission. Job 156 produced artifact 139 in 43.839
seconds, peak allocated VRAM 6.14 GiB. It used the existing Anima LLLite inpainting weight,
30 steps, CFG 4.5, CFG end 1, strength 0.85, grow 0, feather 8 and seed 202611041. The
request includes the exact artist tag. No SnapRef was used for this hands-only pass; the
unmasked faces and clothes provide context. There was one attempt, with no hidden reroll.

The context rectangle is `(432, 1120, 368, 320)` on the 1024 × 1440 hybrid page, enlarged
to 928 × 800 for generation. Its bounded mask covers the clasp and adjacent sleeves.
The resulting crop is composited back inside the original mask. Exact comparisons confirm
zero changed pixels outside the working mask and zero outside the final page hand mask.
The original six-line lettering document, speaker anchors and protected head regions are
reused unchanged; text still fits. Previous hybrid PNGs and lettering are retained.

Visual inspection shows a much clearer clasp in place of the fused fingers. The contact
pose and wrists remain somewhat stiff; this is a local improvement, not an anatomy quality
guarantee. The full page retains its faces, background, framing and approved height difference.
The visible before/after window offers enlarged hand crops, the full lettered pages and
original PNG links. Its two controls were exercised with no browser page errors. The person's
judgment was pending at that checkpoint; the remaining fifteen-page draft was not regenerated.

Evidence remains outside Git in `artifacts/romcom-approved/results/hybrid-page/hands/`:
`report.json`, `manifest.json`, mask/source/output images, preserved before and after crops,
`refined-page.png`, `refined-lettered.png`, `composite-check.json`, `browser-check.json` and
the visible comparison screenshot. The assert-based preparation, actual-form driver,
composite and viewer scripts are in the agent-owned artifact directory. The composite check
reported `PASS: zero changed pixels outside hand mask; original six-line lettering reused
unchanged`. No production code or contracts changed after commit `0159409`; its focused
regression evidence above is reused. This checkpoint changes documentation only.

After the comparison opened and its final screenshot was inspected, the scratch backend
PID 81924 and Vite PID 13124 were stopped after checking their command lines and the backend
instance/destination. The file-based comparison remains open. Both trial JavaScript drivers
pass `node --check`; `git diff --check` passes. No new model download, paid provider call,
production-code change, push, PR or review was started for this refinement.

## Accepted one-page result

The person selected `Keep this version` after reviewing the hand refinement. The accepted
comparison artifact is `artifacts/romcom-approved/results/hybrid-page/hands/refined-lettered.png`
(1702 × 2400), with `refined-page.png` retaining the 1024 × 1440 art without vector dialogue.
The previous hybrid, raw MOSS image, earlier Anima page and fifteen-page Anima draft remain
preserved. This acceptance closes the one-page hybrid experiment; it does not approve an
automatic hybrid renderer, accept the earlier fifteen-page draft's quality, or authorize
regenerating it. The supervised mask/anchor preparation and remaining wrist stiffness are
explicit limits. The final comparison window remains open independently of the stopped
scratch servers. No further generation was performed after acceptance.

The original dependency-recovery and normal-desktop acceptance conditions remain satisfied
by their existing receipts. The complete Anima draft remains delivered as requested, with its
documented defects. Focused verification is recorded above and in the linked receipts;
the repository-wide gate and final verification remain pending and server-owned.

## Requested continuation to three pages

After accepting the refined first page, the person requested the same hybrid method through
pages 2–3. This extends the supervised comparison to three pages, retaining the approved
storyboard, references, casual clothes, height difference and exact artist tag. Page 1 remains
unchanged. Pages 2 and 3 continue the awkward street conversation and the shared-book scene.
The budget is two sequential 1.40625 MP MOSS renders and approximately fifteen sub-1 MP
Anima person corrections, plus locally required balloon/hand repairs, on the same 10 GB card.
No paid provider, new model download, automatic renderer or fifteen-page hybrid replacement
is authorized by this continuation. Execution and inspection results will be recorded below.

### Actual continuation results

Both pages were generated through actual production-form clicks against the same isolated
`romcom-approved/data` store, with the empty provider environment and existing weights.
MOSS jobs 157 and 158 produced artifacts 140 and 141 in 236.605 and 200.921 seconds,
respectively, each with 6.43 GiB peak allocated VRAM. Both use the same Base/CharRef settings
as page 1, reference 10, exact artist tag and natural-language four-panel descriptions.
There was one MOSS render per page, no JSON scaffold and no hidden page reroll.

Page 2 retains the awkward street conversation; page 3 establishes the bookshop, the shared
blue book and a closer final two-shot. The agent inspected both raw pages before choosing
eight and seven character crops respectively. The actual SAM editor created the masks.
One initial page-2 girl mask selected pavement because a point missed the trousers; positive
and negative points corrected it before Anima ran. Its original mask and artifact IDs are
retained. The mask-driver's initial console counter still said six; the saved region lists
contain all eight/seven masks, and the counter was corrected for subsequent execution.

After all masks were inspected, scratch backend PID 56064 was stopped and restarted to
release SAM before Anima. The replacement instance is
`1adc8453-9f42-4530-aef5-44f7ba34512d`; nonsecret readiness again confirms the absolute
`artifacts/romcom-approved/data/models` destination. All fifteen character corrections
use their actual single reference (boy 8, girl 10), SnapRef v2a-pre2 `cs`, strength 0,
reference budget 1 MP, inpaint strength 0.55, 30 steps, CFG 4.5, CFG end 1, grow 0 and
feather 8. The crop budget is approximately 0.8 MP. Actual requests retain the artist tag,
and timing notes/output parents identify the adapter and references.

| Page / operation | Jobs | Artifacts | Reported seconds |
| --- | --- | --- | --- |
| 2: initial unwanted-balloon removal | 235 | 218 | 75.054 |
| 2: eight character corrections | 236–243 | 219–226 | 304.453 |
| 2: remaining white-outline repair | 246 | 229 | 48.493 |
| 3: stray hair outside the close-up's frame | 249 | 232 | 51.963 |
| 3: seven character corrections | 250–256 | 233–239 | 262.466 |

The background passes have no SnapRef. Page 2's initial removal left narrow white shapes;
a second bounded mask repaired those remnants, explicitly subtracting all person masks.
Both attempts remain available. Page 3 drew no speech balloons; its cleanup removes only
a small hair spill from the neighbouring frame. No character was rerolled, and no additional
joint-hand repair was needed on these two pages. Peak allocated VRAM was 7.49 GiB for
character work and 6.26 GiB or less for background work. MOSS and inpainting reported
1,179.955 seconds total, excluding mask preparation, browser and editorial time.

Exact comparisons report zero changed pixels outside each inpainting mask and outside
each page's combined correction masks, before editorial display transforms. Page 2's
final panel drew the girl on the left; that panel alone is mirrored for display/lettering
to restore the preceding panels' screen direction and avoid crossed dialogue tails.
The unmirrored hybrid is retained. This mirror intentionally changes the displayed
background orientation; the pixel-invariance claim does not apply across that transform.
Page 1 is referenced directly, unchanged: its accepted lettered PNG SHA256 is
`3076de96bd324afff88a71aa9195dfb7aadd3a200505752a115c81089397c1fd`.

The approved page-2/page-3 fixture supplies all seven/six Korean lines, unchanged. Inspected
speaker anchors and protected heads replace provisional coordinates. Existing placement,
letter fitting and SVG/PNG rendering produce 1702 × 2400 pages. The first page-2 placement
intersected one protected head; a narrower side balloon corrected it. One page-3 tail
endpoint was hidden inside its balloon; the agent set a visible endpoint toward the boy.
Final checks run after those edits: 13 text objects fit, no protected-head intersections,
and no hidden tail endpoints. Editorial placement is still supervised. The two page-3
exchanges put the boy's first line higher on the left and the girl's reply lower on the
right for speaker clarity; this deviates from the preferred upper-right-first arrangement
in manga-craft §6 (editorial/measured guidance), and needs the person's reading judgment.

Visual inspection confirms the warm street/bookshop perspective, recognisable reference
hair/eyes and faceless boy, varied views and coherent book prop. Remaining limits include
static paired poses, small changes in hair volume, a smaller height gap in some long shots,
the girl's dark lower clothing in page 2's last frame, and exaggerated face shadows already
present in the approved male reference. Those are preserved for judgment rather than
concealed with extra character rerolls. The method has not established a reliable automatic
comic renderer or solved every anatomy, style or reading-order problem.

The final visible reader offers pages 1, 2 and 3, each full-resolution PNG, the original
MOSS comparison, and right-to-left keyboard navigation. All controls were exercised with
no browser page errors. Both inpainting browser reports also record zero page errors and
failed requests. Actual screenshots of pages 2 and 3 were inspected after final lettering.
Generated evidence and assert-based helpers remain outside Git under
`artifacts/romcom-approved/results/hybrid-continuation/` and its parent; `summary.json`
records each job, artifact, timing, backend instance and page-1 digest. The person's visual
acceptance of pages 2–3 is pending. No later pages were generated or existing episodes changed.

Focused commands after final preparation:

- `node artifacts/romcom-approved/hybrid-continue-moss.mjs`: both actual MOSS forms completed.
- `node artifacts/romcom-approved/hybrid-continue-masks.mjs 2` and `3`: actual SAM masks saved;
  page 2's one corrected mask was rerun and inspected.
- `node artifacts/romcom-approved/hybrid-continue-inpaint.mjs 2` and `3`: all 18 actual Anima
  jobs completed; page 2's second invocation runs only its added outline-repair task.
- `python artifacts/romcom-approved/hybrid-continue-composite.py 2` and `3`: PASS, zero pixels
  changed outside correction masks, across 10 and 8 real outputs respectively.
- `python artifacts/romcom-approved/hybrid-continue-letter.py 2 --check` and `3 --check`:
  PASS, seven/six fitted lines, no protected-head intersections or hidden tail endpoints.
- `node artifacts/romcom-approved/show-three-hybrid.mjs`: PASS, visible three-page hybrid
  reader, original comparison and RTL keyboard navigation verified; window remains open.
- `node --check` on all four continuation/browser drivers: passed.

Every Python command ran through `conda run --no-capture-output -n ai-generation python`.
No production source, request contracts or committed tests changed. Existing focused
regression evidence remains applicable; the final gate remains server-owned and pending.

After final visual inspection and backend/destination verification, scratch backend PID
80336 and Vite PID 82572 were stopped after checking their command lines. No listener
remains on 8765 or 5173. The file-based three-page reader remains open. No paid calls,
model downloads, PDF/CBZ regeneration, push, PR or review were started for this continuation.
