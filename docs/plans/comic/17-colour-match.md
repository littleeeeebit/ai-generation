# Phase 17 — Scene colour matching

Goal: reduce colour drift between panels in the same scene with reversible CPU colour matching.

Prerequisite: [Phase 16](16-pose-library.md). The [overview](0-overview.md) defines shared persistence, privacy and verification contracts.

## Decisions this phase rests on

Consistency order is scene tags → colour matching → low-strength i2i; monochrome skips colour matching; no relighting model or page-wide LUT.

## Verified facts (2026-09-27)

- [requirements.txt](../../../requirements.txt) already includes NumPy, Pillow and OpenCV, sufficient for bounded LAB statistics and blending.
- Phase 14 separates raw/detailed image IDs from later stages; colour matching must consume selected detailed art, never a previously matched image on rerun.

## Scope

In: Scene reference selection, robust LAB matching, strength preview, reversible artifact chain and scene-scoped invalidation.

Out: Learned relighting, page-wide grading, background segmentation or matching unrelated scenes.

## Repository changes

```text
backend/studio/comic/colour.py      CPU LAB transform
backend/studio/recipes/comic.py      comic.colour stage
backend/studio/comic/models.py      scene reference and matched IDs
frontend/src/comic/EpisodeEditor.tsx reference/strength/before-after
backend/tests/test_comic_colour.py
```

Paths below existing directories are additions unless described as changes. Reuse the preceding phase’s modules rather than introducing parallel services.

## Work items

### 1. Choose a stable reference

Default to the first accepted rendered panel in the scene’s reading order; allow a user override. Snapshot the exact source artifact ID. Match other panels against that source, not against each other, to avoid accumulating drift. Scene changes reset only that scene’s reference/post stages. The reference panel records an identity transform.

### 2. Match robust colour statistics

Convert sRGB to float LAB with a single documented OpenCV conversion. Compute per-channel mean/std after excluding the darkest/brightest 2% of luminance; use all pixels if the retained sample is too small. Apply mean/std matching with std epsilon and scale clamped to 0.5–2.0. Blend the transformed LAB result with the source at strength 0.5 by default, 0–1 editable; clip valid channels on conversion back. Preserve alpha. Save transform parameters and source/reference hashes. Process one image at a time on CPU.

### 3. Make reruns reversible

Save a comic-owned matched image Artifact with both source/reference parents. Strength 0 records an identity result without unnecessary duplicate pixels where supported. Monochrome records skipped_mono and uses its source directly. Never overwrite the detailed source or take matched output as the next input. Candidate/reference changes mark all dependent scene matches and later stages stale.

### 4. Review at scene level

Show reference choice, strength and before/after toggles for each panel. The user can exclude one panel from matching when its composition or intended lighting differs. Persist overrides, and pass the chosen current result to phase 18.

## Request, response and stored shapes

```text
SceneColour {reference_panel_id,reference_artifact_id,strength:0.5}
PanelColour {status:done|identity|skipped_mono|excluded,source_id,reference_id?,
  matched_id?,transform:{mean_src,std_src,mean_ref,std_ref,scale,blend,version}}
POST /comics/{id}/runs {expected_revision,request_id,stage:"colour",scene_ids:[...]}
```

Export remains possible from accepted art if colour is explicitly disabled; stale colour is never silently treated as current.

## Checks

### Automated

Synthetic constant, black/white, saturated, alpha and ordinary colour images verify finite transforms, clamp limits, no division by zero, identity at zero and mono skip. Assert rerun uses the original source and scene-reference changes invalidate only that scene’s descendants.

### Live in the app

Use the scratch app and agent-authored data under the overview’s verification contract. Open a scratch scene with two independently generated panels, run Colour match, compare before/after and adjust strength. Select another reference and confirm affected badges, then rerun. Switch one test episode to mono and confirm no LAB job is scheduled.

## Exit criteria

Colour matching is reproducible, reversible and scene-local. The user can compare and override it without regenerating base images.

## Risks

Whole-image statistics can transfer a dominant object’s colour to another composition. Robust clipping and adjustable blending limit that effect; no claim of semantic relighting is made.
