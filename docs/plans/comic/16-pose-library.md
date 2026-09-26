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
