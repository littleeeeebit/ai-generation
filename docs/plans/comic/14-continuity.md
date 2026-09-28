# Phase 14 — Face detail and previous-panel continuity

Goal: apply face detail to selected candidates and reuse a previous panel through i2i only when the script explicitly declares a valid continuation.

Prerequisite: [Phase 13](13-candidates.md). The [overview](0-overview.md) defines shared persistence, privacy and verification contracts.

## Decisions this phase rests on

All four consistency tools are required; this phase adds face detail and previous-panel i2i to sheets, before pose integration. Continuation requires the same scene, shot size and angle.

## Verified facts (2026-09-27)

- [detail_face.py](../../../backend/studio/pipelines/detail_face.py) supplies a face detailer; combined image generation can return raw and detailed outputs, whereas standalone no-face behaviour needs explicit handling.
- [detect.py](../../../backend/studio/engine/detect.py) detects faces, not character identity. [i2i_anima.py](../../../backend/studio/pipelines/i2i_anima.py) preserves source aspect ratio and accepts controls/detail options.

## Scope

In: Selected-image detail, validated continuation DAG, stable source selection, configurable strength and conservative multi-character handling.

Out: Face recognition, assigning distinct identity prompts to unknown detected faces, reference-edit models.

## Repository changes

```text
backend/studio/recipes/comic.py      detail/continuation sequencing
backend/studio/comic/service.py      descendant invalidation
backend/studio/comic/models.py       detailed/source image IDs
frontend/src/comic/EpisodeEditor.tsx continuity and detail controls
backend/tests/test_comic_continuity.py
```

Paths below existing directories are additions unless described as changes. Reuse the preceding phase’s modules rather than introducing parallel services.

## Work items

### 1. Resolve source dependencies

Topologically order selected panels by reading order and `continues_from`. Revalidate same scene/shot/angle at run time, including manual script edits. A dependent candidate consumes its predecessor’s selected detailed image, before colour matching/unify/upscale/lettering. If its predecessor has no faces, consume the selected raw image. Do not silently substitute t2i when a declared source is missing; stop with a resolvable source dependency error.

### 2. Render continuation candidates

Use `i2i.anima` instead of t2i for those panels, default strength 0.45 with a 0.2–0.8 user control. Each candidate uses the same predecessor plus its own seed. If layout ratio differs, create a comic-owned source crop at the target supported rectangle before i2i, storing transform and parent IDs; do not stretch the predecessor or let source-ratio inheritance override the new panel. Use the resolved destination panel tags and scene lighting.

### 3. Detail only the kept image

Run face detection on the selected raw candidate and skip with an explicit no_faces result when empty. Default detail strength 0.4, crop factor 2.5, 20 steps, max 4 faces, using existing limits. Use a generic quality/face prompt plus scene tags for multi-lead panels; per-character prompts require explicit manual face-to-speaker anchors, never largest-face guesses. Save raw and detailed IDs separately, no `outputs[-1]` assumptions. A manual candidate switch reruns detail only for that candidate and marks descendants stale.

### 4. Review continuity

Inspector shows source panel, strength, raw/detailed toggle and no-face notice. The render gate reviews the selected detailed output before scene post-processing. All concrete source IDs are stored in the snapshot, so rerunning a later panel reproduces the same dependency version.

## Request, response and stored shapes

```text
PanelImages {selected_raw_id, detailed_id?, detail_status:done|no_faces|disabled,
  continuation:{panel_id,source_artifact_id,crop_artifact_id?,strength}?}
RenderOptions {detail_faces:true, detail_strength:0.4, continuation_strength:0.45}
```

Use existing render/keep endpoints; changing source, strength or detail options invalidates the panel and downstream continuation chain.

## Checks

### Automated

Fake image steps test no-face success, raw/detailed ordering, multi-candidate grouping, invalid continuation cycles, source failure and candidate switch invalidation. Check target-ratio crop transforms and exact stored parent/source IDs. Ensure no cross-character identity prompt is inferred from face area.

### Live in the app

Use the scratch app and agent-authored data under the overview’s verification contract. Create two scratch panels with matching scene/shot/angle and mark the second as continuing from the first. Render both, compare raw/detail views and inspect the stored source. Switch the predecessor candidate and confirm the second becomes stale. Run a face-free scenery panel and verify detail skips successfully.

## Exit criteria

Face detail and continuation are usable, reproducible and correctly invalidated. A no-face panel remains renderable, and all four image stages retain their distinct IDs.

## Risks

i2i preserves more than identity and can repeat composition; expose strength and the explicit continuation link. Detection cannot establish identity in crowded panels, so conservative generic detail is the default.

## Outcome (2026-09-28)

Result: after scoring, the kept candidate alone is face-detailed. A panel with no face finishes with an explicit `no_faces` result and keeps its raw image. A panel may continue from an earlier one of the same scene, shot and angle. Its candidates are then drawn by `i2i.anima` from that panel's kept image, detailed when it was. A comic-owned crop is made first when the shapes differ. Every ID involved is stored, and a change upstream stales the chain below it. Every live check in the plan was run in the app.

### As built

| Item | What it is |
| --- | --- |
| Settings | `EpisodeSettings.detail_faces` (default on) and `detail_strength` (0.05–1, default 0.4). Crop factor 2.5, 20 steps and at most 4 faces are fixed (`service.DETAIL`) |
| Panel | `continues_from` (a panel id or null) and `continuation_strength` (0.2–0.8, default 0.45). A save refuses only a self link. Everything else is checked when a render is asked for and again in the preview, because a later edit can break a link. The panel script's `continues_from` (phase 7) is carried onto the page panel by `panels_plan`. `page_hash` leaves both fields out, so exports made before phase 14 stay current |
| Source rule | `service.source(pages, state, script, settings, panel)` returns `(source panel, image id)` or None, and raises `Invalid` with the fix. The possible errors: a panel the episode no longer has; a panel not read earlier (forward or circular links); another scene, shot or angle; "page 1, panel 1 is rendering"; "render page 1, panel 1 first"; and "changed since its image was made: render it again". The source image is the panel's `image_id`, which is the kept detailed image when there is one and the raw image otherwise, so a no-face source gives its raw image. The render preview returns it as `source_id`/`source_error`, apart from the prompt's `error`. Order is enforced by refusal: the dependent panel cannot render before its source. Rendering a whole chain in order is left to phase 23 |
| Staleness | `input_hash` gains `continues: {from, image, of: input_hash(source), fits, strength, focus}` for a link to an earlier panel. A new source image, a source edit, a strength change, or a move to another scene, shot or angle (`fits`, which catches two scenes with the same tags) therefore stales the panel, and down the chain. Recursion follows only earlier links, so it cannot cycle. A source whose face detail is stale is about to get another image with no edit of its own. `service.source_stale` catches that, following the chain. It judges the image the source holds, not its latest run (`image_detail_stale`: the candidate that made the image, as its detail or raw image), so a replacement that is queued, running, failed or cancelled keeps the chain held, and the dependent panel then reads `stale` (`PanelStage.source_stale`). Render and Accept refuse it until the source is detailed again, and the source's new image then stales it through the hash |
| Crop | When the source's size is not the panel's render size, `comic.crop` (new `ComicCrop` pipeline) cuts the largest rectangle of the target shape (`fit_box`'s size) and scales it with Lanczos to the render size. It saves an artifact whose parent is the source. Where the cut sits is `service.crop_box`: on `Panel.continuation_focus`, the user's point as a fraction of the source, when set (`focus`); otherwise around the faces that face detail's `FaceDetector` finds in the source (`faces`); otherwise centred (`centre`, also when no detector is fetched). With faces, the largest face and every other face that fits alongside it are kept whole, with half a face height above (hair) and a quarter below (chin), and their centre sits on the upper third where that room allows. The chosen `box` and `placed` are written into the crop's own params, so re-running that request reproduces the crop without detecting again. The snapshot stores `continuation {panel_id, source, crop {size, focus, box, placed}, crop_artifact_id, strength}`, and `record_crop` fills in the box and placement from the crop artifact, plus each candidate step's parent. A resumed group keeps the crop it was drawn from. `continuation_focus` is a render input. A same-size source is drawn from directly |
| Candidates | `service.candidate_step` returns `t2i.anima` with the seed, or `i2i.anima` with source, strength and seed. The i2i request is the t2i request without `ratios`, `megapixels` and `detail_faces`. Each candidate draws from the same source with its own seed. The request hash of each planned step covers the source, so recovery after a restart matches it |
| Detail | After `service.select`, the recipe runs `detail.face` on the kept raw image with the render's seed and strength, `crop_factor 2.5`, `steps 20`, `max_faces 4` and the hidden `none_ok` flag (`SkipJsonSchema`, not a form field): no face returns `[]` rather than failing. Panels with one character or none use the render's prompt, as expanded. Panels with more characters use `GENERIC_FACE` plus the scene's tags and location LoRAs, never one character's identity. The candidates take 85% of the job's progress and the detail takes the rest. `record_phase` stores `rendering`, `scoring` or `detailing` for the status line |
| Shapes | `PanelCandidate.detail: Detail {status done/no_faces/disabled, artifact_id, hash, seconds}`. `PanelStage` gains `images: PanelImages {selected_raw_id, detailed_id, detail_status, detail_seconds}`, `detail_stale`, `continuation: StageContinuation`, `phase`. The snapshot is version 5 and adds `detail`, `continuation` and `source_id`. The plan's `PanelImages.continuation` is on the stage as `continuation`, since it belongs to the run, not the kept image; its `source_artifact_id` is `source` |
| Detail staleness | A detail stores `detail_hash(settings)`. When the setting changes, the render still stands and `detail_stale` is set; Accept refuses until the detail is redone. A running run is never detail-stale, and neither is a `no_faces` result, because no setting changes it |
| Keep | Keeping a candidate whose detail is current, or keeping one with detail off, is synchronous as in phase 13. Otherwise the Keep submits a run that renders and scores nothing, starts in the `detailing` phase and details only that candidate (`start_render(keep=index)`). The same Keep on the kept candidate redoes a stale detail, and with detail off it switches to the raw image. Any new panel image stales the panels that continue from it |
| Frontend | Renders settings: Detail faces and its strength. Panel inspector: Continues from (earlier panels of the same scene, shot and angle, plus the current link) with Strength; "Crop of the source" (Around its faces / Centre on a point, with Source X and Y in %); the source id or its error under "Renders with", which also disables Render; the last render's source and crop; the kept image with its Face detail/Raw toggle and a notice (detailed in N s, no face found, face detail was off); Detail again or Use the raw image. `doc.unlink` clears a link when its panel is deleted. The editor's timed re-read now also reads once at the end of its window, so a phase that sends no events (CPU scoring) still shows. See DESIGN.md "Comic phase 14" |

### Measured in the app

Backend on 8765 with the scratch data dir `artifacts/live-comic14` (models joined to the repo's `models/` by a junction), `STUDIO_COMPILE=0`; frontend on Vite 5173, driven over CDP. Scratch episode "Scratch continuity", page 1 with three panels, 2 candidates each, 30 steps, agent prompts:

- Panel 1, 864 × 1232, scene 1: "1girl, school uniform, black hair, sitting at desk, classroom, window, afternoon sunlight, looking outside, upper body". Candidates 74.48 s (cold, including Anima's load) and 44.78 s; scoring 3.12 s; candidate 2 kept by score (0.995 against 0.934); face detail 44.08 s, the first in the process. Raw #2, detailed #3.
- Panel 2, 864 × 1232, no scene: "no humans, scenery, classroom, empty desks, window, afternoon sunlight, curtains". Candidates 62.76 s (after a backend restart) and 51.70 s; the detail step found no face in 0.66 s and the run finished with `no_faces`, keeping raw #4 as the panel image.
- Panel 3, 1232 × 848, scene 1, continuing from panel 1 at 0.45: "… looking at viewer, smile, upper body". Before panel 1 had an image, Render was disabled with "render page 1, panel 1 first: page 1, panel 3 continues from its image". Afterwards it was drawn from #3: crop #6 (box 0, 318, 864, 913 of the 864 × 1232 source, scaled to 1232 × 848, parent #3), then i2i candidates #7 and #8 (49.52 s and 43.64 s, parent #6), with #8 kept by score (0.968 against 0.962). Face detail took 39.30 s and made #9. The i2i kept the classroom light and composition and took the new prompt's smile and gaze.
- Detail by the numbers: 33–52 s per face at 20 steps (52 s includes Anima's load after a restart), in line with studio phase 6's 1 s per inpaint step plus detection. The raw and detailed pairs were compared zoomed on their changed region (`sheet-faces.png`). Eyes and line work are sharper, and #9's eyes meet the viewer. At strength 0.4 the first pair's eye colour moved from grey-green to darker.
- Switching panel 1 to candidate 1: a Keep run that only detailed (no render, no score), reading "Detailing faces" and "#1 · its faces are being detailed", made #10 in 33 s. Panel 3 went stale ("Drawn from #3; its source is now #10"), its Keep buttons were disabled, and its preview read "Redrawn from image #10".
- Face detail strength 0.4 → 0.5: panel 1 read "The face detail setting changed since: detail it again before accepting", Accept was disabled, and Detail again made #11 at 0.5. Accept then worked. Detail off: "Use the raw image" put #1 back at once with "face detail was off", and the panel returned to review. The no-face panel stayed current through both changes.
- Panel 3 rendered again after that and drew from #1, the raw image, since detail was off. The flow was crop #12 (parent #1), then candidates #13 and #14 (58.95 s cold after a restart, then 45.02 s), scoring 3.0 s, and `detail_status: disabled` with no detail step. The panel read current again. #13 kept the source's profile, window and light and added the smile, but did not turn to face the viewer as prompted. At 0.45 the source's composition wins over a changed gaze, which is the plan's stated risk; a higher strength is the control for it.
- VRAM (nvidia-smi, whole device, 1 s samples; about 830 MiB belongs to other programs at idle): t2i renders held 8.9–9.2 GiB, like phase 13's 9073 MiB. i2i and detail steps held 9.4–9.7 GiB, with short spikes to 9.8–10.0 GiB at step starts and when the auto-tagger loaded. Nothing failed or fell back.
- Screen at 400 px (same-origin iframe): `scrollWidth` 385 of 400, and the inspector's new sections are 338 px.
- Found live and fixed:
  - A run still detailing reported its kept image as detail-stale.
  - The scoring phase never showed, because the throttled re-read dropped the last render event.
  - A Keep run showed "Rendering · 2 of 2 candidates 0%".
  - The kept image read "made before face detail" while it was being detailed.
  - A no-face panel went detail-stale when the setting changed.
  - A run made stale by its source offered "Use the raw image", which the server would refuse.
  - The stale status blamed the panel rather than its source.
  - The crop was centred, so panel 3's crop #6 of #3 (rows 318–913) cut the top of the head. It now follows the faces; see the next item.
  - A resumed continuation's snapshot dropped the id of the crop its carried candidates were drawn from (found by the new resume test).
- Face-aware crop, measured after the fix: panel 1 kept candidate 2 again (#2, raw, since detail was off), and panel 3 was rendered again from it. comic.crop found the face and cut rows 188–783 (`placed: faces`, crop #15), keeping the whole head with room above, instead of the centred rows 318–913 (`sheet-crop-faces.png`). Candidates #16 and #17 (60.58 s cold after a restart, then 49.81 s; scoring 2.98 s) kept the whole head, and #16 took the smile. Detection was not timed on its own, because it runs inside the crop step. The Crop of the source control switched to Centre on a point (X 50, Y 50), took Y 20 ("cropped on your point" in the preview) and switched back ("cropped around its faces").
- Review round 1 fixes, checked across pages: B on page 2 continues from panel 1. With detail on at 0.5, panel 1 (raw #2) was detail-stale, and B's Render was disabled with "detail page 1, panel 1 again first". Detail again on panel 1 was started from page 1, and the editor switched to page 2 while it ran. B's error first read "is rendering", then cleared, and Render came on with no edit on page 2 (#18, 53.41 s). B then drew from #18 through crop #19 (`placed: faces`) and got detail #22. Strength 0.6: B read stale with "Its source is to be detailed again". A second tab then ran Detail again on panel 1 (#23). The first tab, still on page 2, updated to "Drawn from #18; its source is now #23" with Render enabled and the preview reading "Redrawn from image #23".
- Review round 2 fix, checked live: B was rendered from #23, then strength 0.5 made it source-stale. A second tab ran Detail again on panel 1. Sampled every 5 s while it was detailing, B read stale on page 2, with no Accept and Render disabled. When #27 attached, B read "Drawn from #23; its source is now #27" and Render came on. B never read current in between.
- Checks: after review round 2's fix, the full backend suite passed (600, including 20 in `test_comic_continuity.py`); ruff shows no new findings in the changed files; frontend tsc, oxlint (nothing in `src/comic`) and 48 tests pass.

### Deliberate cuts

- Continuation order is enforced, not scheduled. A dependent panel refuses to render until its source has an image current for its inputs. Walking the chain in order ("run to end") is phase 23's job.
- A crop still zooms in when the shapes differ (a portrait source continued by a wide panel keeps 864 × 595 of 864 × 1232). The plan orders a crop; outpainting the missing sides to keep the source's shot size would be a separate step.
- `_link` rehashes the chain for every panel in it, which is quadratic in chain length. It is marked `ponytail:`; memoise it if chains grow long.
- If the backend dies mid-detail, the orphan detail artifact is not adopted: the panel shows `detail_stale`, and Detail again redoes it.
- A Keep with detail off overwrites the candidate's stored detail record, so turning detail back on details it again rather than reusing the old image.
- Per-character face prompts need manual face-to-speaker anchors (phase 19). Until then crowded panels get the generic prompt.
