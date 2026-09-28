# Phase 16 — Generated pose library and render controls

Goal: capture generated poses into a tagged library and apply suitable poses automatically or manually to comic panels.

Prerequisite: [Phase 15](15-pose-benchmark.md). The [overview](0-overview.md) defines shared persistence, privacy and verification contracts.

## Decisions this phase rests on

All four consistency tools; generated-image source only; tags include shot, action and headcount; extractor chosen by the preceding anime benchmark.

## Verified facts (2026-09-27)

- [control_extract.py](../../../backend/studio/pipelines/control_extract.py) accepts editable body/face/hand keypoints and creates control Artifacts. [PoseEditor.tsx](../../../frontend/src/PoseEditor.tsx) already edits them.
- Anima requests accept up to three LLLite controls. Reuse that path; no new conditioning model is required by this phase.

## Scope

In: Pose entries, comic-owned extraction controls, tag filtering/ranking, manual correction and pose-aware panel rendering.

Out: User image harvesting, pose training, automatic identity matching, new ControlNet architecture.

## Repository changes

```text
backend/studio/jobs/store.py        PoseEntry table
backend/studio/comic/poses.py       capture/filter/selection
backend/studio/recipes/comic.py     comic.pose_capture and render controls
backend/studio/api/comic.py         pose library endpoints
frontend/src/comic/PoseLibrary.tsx  library and editor
backend/tests/test_comic_pose.py
```

Paths below existing directories are additions unless described as changes. Reuse the preceding phase’s modules rather than introducing parallel services.

## Work items

### 1. Store reusable poses

A pose entry holds source artifact ID, extractor manifest, corrected keypoints, shot, action tags, visible person count, preview control ID and timestamps. Source must be an image explicitly selected from generated comic assets; no directory scan. Store coordinates in the phase-6 representation and validate finite values, person count and joint array sizes. User corrections are a new entry revision; rendered snapshots retain the old control ID.

### 2. Capture using the benchmark result

Use the selected extractor. Assisted mode always opens a preview before save; automatic mode still exposes correction. Tag shot/action/headcount from the generating panel’s script, with editable confirmation. An empty extraction opens the manual pose editor rather than saving an empty usable pose. Render normalized stick skeletons through the existing control extraction pipeline and save under a `comic.*` outer job.

### 3. Select at render time

Filter exact visible headcount and compatible shot, rank action-tag overlap then shot match, stable entry ID as tie-break. If no suitable entry exists, record no_match and generate without pose; show the missing-library hint. A manual pinned entry overrides ranking. Transform coordinates to the panel render rectangle with contain/centred padding by default; preserve relative body proportions. Snapshot the resulting control image and transform.

### 4. Compose with existing controls

Default pose strength 0.7, active range 0–0.8, user editable using existing request limits. Include the pose for t2i and continuation i2i. Merge explicitly selected depth/line controls without exceeding three; report overflow before queueing. Give a per-panel disable and preview so a mismatched library pose cannot silently dominate the art.

## Request, response and stored shapes

```text
PoseEntry {id,revision,source_artifact_id,extractor_id,keypoints,
  shot,action_tags:[],head_count,control_artifact_id,corrected}
PanelPose {mode:"auto"|"pinned"|"off",pose_id?,pose_revision?,
  strength:0.7,start:0,end:0.8,selection_reason,control_artifact_id?}
POST /comic-poses/capture {episode_id,source_artifact_id,...}
GET /comic-poses?shot=full_body&head_count=2
```

Mutation endpoints use revision checks. Deleting entries does not delete control Artifacts referenced by runs.

## Checks

### Automated

Test exact headcount filtering, stable ties, no-match behaviour, empty extraction, invalid keypoints, control overflow and changed library revision. Verify rendered requests retain the exact saved control and use the standard Anima validation.

### Live in the app

Use the scratch app and agent-authored data under the overview’s verification contract. From a scratch generated panel click Save pose, inspect/correct joints, set tags and save. Render a matching second panel in Auto mode and inspect the selected skeleton. Pin another entry, disable pose, and compare outputs. Test a two-person no-match case and ensure generation still works with an explicit notice.

## Exit criteria

The library is usable from generated images to panel rendering, including correction and no-match fallback. Character sheets, face detail, pose and previous-panel i2i are all integrated.

## Risks

Tag matching does not guarantee composition quality. Manual pin/disable is necessary. Photo-trained extraction failures remain visible through the selected benchmark mode rather than being hidden by empty controls.

## Outcome (2026-09-28)

Result: a rendered panel's image becomes a library pose through Save pose. RTMW (phase 15's pick, assisted mode) reads it, the editor always opens on the points with the panel's suggested tags, and the corrected points and confirmed tags are saved. A render then takes a pose from the library automatically (Auto), from a pinned entry at a fixed revision (Pinned), or not at all (Off). The pose is fitted to the render size, drawn as its own map, and sent as an Anima pose control, together with the panel's depth and line maps, three controls at most. Every live check in the plan was run in the app.

### As built

| Item | What it is |
| --- | --- |
| Store | `PoseEntry` table (`pose_entry`): id, revision, episode, source artifact, extractor manifest (RTMW, assisted, report hash, usable recall, threshold, the extraction's map id), keypoints in the phase-6 `Person` shape, shot, action tags, head count, map id, `corrected`, timestamps. `update_pose_entry` and `delete_pose_entry` apply only at the expected revision |
| Capture | `POST /comic-poses/extract` checks that the source is an image this episode's renders made (not an import, never a directory scan) and queues `comic.pose_capture` (its step: `control.extract` with RTMW). The response carries the suggested tags: the panel's shot, its script panel's action tags (else its prompt's, count tags aside), and its head count. `POST /comic-poses/capture` validates the points (1–8 people, each with at least 4 visible joints, finite values in −1..2, 18 body points, 0 or 68 face points, 0 or 2×21 hand points) and requires the head count to equal the people drawn. It then draws the map through `control.extract`'s request under a `comic.pose_capture` job and saves revision 1. `corrected` records whether the points differ from the extraction's. An empty extraction opens the editor with no one, and saving no one is refused |
| Library | `GET /comic-poses` (`shot`, `head_count` filters), `GET /{id}`, `PUT /{id}` (new points and/or tags as the next revision; new points draw a new map), `DELETE /{id}?expected_revision`. A stale revision gets 409. Deleting an entry leaves its maps and every render that used them |
| Selection | `poses.plan`: Off; Pinned (an error when the entry was deleted, or changed since its pinned revision: "pin it again"); Auto: exact head count (leads plus extras, else `1girl`-style tags), a shot within one step of the panel's (any shot when it has none), then the most shared action tags, then the exact shot, then the lowest id. No fit is `no_match`, with the reason and the Save pose hint, and the panel renders without a pose |
| Transform | `poses.transform` scales the entry's frame by one factor to fit inside (`contain`, the default) or fill (`cover`) the render size, centred, so body proportions hold. The snapshot keeps `{fit, source_size, size, scale, offset}` |
| Render | `Panel.pose` (`PanelPose`: mode, pose_id, pose_revision, strength 0.7, start 0, end 0.8, fit) and `Panel.controls` (`PanelControl` depth/any maps, at most 3). At submit the plan is taken, an error or more than 3 controls refuses the render before queueing, and an applied pose is drawn as a `comic.pose_map` artifact whose parent is the entry's map. `controls` is then the pose first, then the picked maps, for t2i and continuation i2i alike. A panel with no pose and no maps sends the request with no `controls` key, as before this phase. A resumed run takes its pose and controls from its snapshot. Snapshot version 6 adds `pose` (the plan without points, with the map drawn) and `controls` |
| Staleness | `input_hash` covers `pose` only when it differs from the default, and `controls` only when some are picked, so hashes from before this phase hold. Which entry Auto picks is not an input: a new library entry does not stale rendered panels. The snapshot records the pick, and the preview shows what a render would take now. A pinned revision is an input. `page_hash` leaves both fields out |
| Preview | `Resolved.pose` (the plan, with each person's body fitted to the render size) and `Resolved.pose_error`; `PanelStage.pose` (the last render's pose) |
| Frontend | `comic/PoseLibrary.tsx`: the Pose library tab (shot and people filters; cards with the skeleton over its source; Joints opens the pose editor and saves a revision; Tags edits them; delete asks once more) and the Save pose dialog (the pose editor with a tags aside, through the editor's new `side` slot). Panel inspector, "Pose from the library": Auto/Pinned/Off; the pinned entry, with "Pin revision N" when it changed; Strength, From and To; Whole pose, centred / Fill the render; the skeleton a render takes at the render's shape, with its reason (a pose error in red, which also disables Render); the last render's map and reason; the Depth and Lines maps of the panel's image as control chips; Save pose. The preview refreshes when the library changes. `ControlChips.onSketch` is optional; `api.awaitJob` waits on a job something else submitted. See DESIGN.md "Comic phase 16" |

### Measured in the app

Scratch data dir `artifacts/live-comic16`, agent-authored prompts, 1 candidate per render. The episode was driven over CDP in Chrome. The grids are `sheet-pose-library.png` and `sheet-pose-strength.png` in the scratch dir.

- Save pose. Panel 1 ("1girl, solo, standing, arms up, full body, …", #1, 848 × 1232) opened in the editor with RTMW's 18 joints and the suggested tags (full body, 1, and the prompt's non-count tags). Both hips sat low; they were moved from 46.9% to 42%, and the tags were cut to "standing, arms up, hands on head". The entry saved as revision 1, `corrected`, map #4.
- Auto. Panel 2 ("1girl, solo, standing, arms up, long blonde hair, school uniform, …", 1232 × 848) previewed "Auto: 2 of its 3 action tags (arms up, standing)" with the portrait skeleton centred in the landscape frame. Render #6 used pose map #5 (scale 0.688, offset 324 px) at strength 0.7, 0–0.8. The request's `controls` was exactly that map. The girl took the entry's hands-on-head pose, which the prompt does not ask for.
- Second entry. Panel 1 was redrawn with pose Off ("walking, waving, one arm raised", #7). RTMW missed both hips (16 of 18). Placing them in the joint list attached the legs, and the entry saved as map #10.
- Pin and Off. Panel 2 pinned to the walking entry rendered #12 (map #11); with pose Off it rendered #13 (`controls` absent). At 0.7 the pinned walking pose barely showed in #12: the prompt's "standing, arms up" held. The same held the other way round (`sheet-pose-strength.png`). Panel 1 ("walking, waving, one arm raised") in Auto took the hands-on-head entry. At 0.7 (#22) it kept one arm raised and walked; at 1.5 (#24) the pose won and both arms went up. So the 0.7 default lets the prompt win a conflict, as the plan's disable-and-preview item intends, and raising Strength makes the pose dominate.
- Two people. Panel 3 ("2girls, standing, arms up, holding hands, …") previewed "No library pose shows 2 people. It renders without a pose; save one from a rendered panel with Save pose" before rendering. It rendered #14 with `no_match` recorded.
- Controls. Depth (#15) and Lines (#16) from panel 2's image joined the Auto pose. A third map made the preview red ("the pose and 3 picked maps make 4 controls; a render takes 3: …"), and Render, Depth and Lines were disabled. With one map removed, render #19 sent pose #18 (0.7, 0–0.8), depth #15 and lines #16.
- Revisions. Panel 1 was pinned to the walking entry at revision 1. In the library its right wrist was moved (the hand followed) and saved as revision 2 (map #20). A tags edit then made revision 3. Panel 1 then read "The pinned pose was changed since it was pinned (revision 1 → 3)", with Render disabled. "Pin revision 3" cleared it.
- Delete. Deleting the walking entry left maps #10 and #20 served. Panel 1 read "740258c1 (deleted)" and "The pinned pose was deleted from the library: pick another, or Auto". A delete at a stale revision got 409.
- Filters. People 2 showed "No pose has these tags"; full body with 1 person showed both entries.
- All together (2026-09-29, the exit criterion). Character sheet Mina (made from gallery image #31) led panels 1 and 2 in one scene at a "School classroom" location, with Auto pose at 0.7 and Detail faces on. Panel 1 rendered with pose map #34 and was detailed into #36. Panel 2 continued from panel 1: i2i from #36 at 0.45 with pose map #37 → #38, detailed into #39. Both requests carried Mina's and the location's tags. The girl, uniform and room held across the two panels (`sheet-integration.png` in the scratchpad).
- Fixed during these checks: an Auto reason said "(near)" for a panel with no shot; it now says "(the panel names none)". Full UUIDs in the picker and on the cards were cut to 8 characters. Library cards stretched to the tallest in their row. The "Needs attention" list overflowed the inspector on an unbroken file path. A render with no pose and no maps sent `controls: []`; it now sends no key, as before.
- Checks. The full backend suite passes (640), with 38 tests in `test_comic_pose.py`. `ruff check` shows nothing new in the changed files; `store.py` UP017 predates this phase. Frontend tsc is clean, oxlint shows nothing in the changed files, and 51 tests pass.

### Deliberate cuts

- Face detail first failed on this machine: `settings.lllite_inpaint_path` pointed into `C:\ComfyUI_windows_portable`, which no longer exists, so the pose checks ran with Detail faces off. The weight is now a `tools/fetch_models.py` entry under `models/controlnet/` (studio decision "Model file location, final", 2026-09-28), and a panel render with Detail faces on then finished with its detail pass. Pose and face detail meet only in that the kept image (detailed or raw) is the Save pose source.
- Maps only from the panel's own image. Depth and Lines extract from the selected panel's image. Picking a map from another image, or sketching one, is left to the studio screen.
- Auto's pick is not a render input. A library change shows in the preview but does not stale rendered panels; Render again takes the new pick.
