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
