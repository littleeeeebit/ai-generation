# Phase 19 — Automatic bubble placement and speaker anchors

Goal: place emotion-shaped bubbles automatically without model calls, avoiding faces/bodies and preserving Korean reading order.

Prerequisite: [Phase 18](18-unifying-pass.md). The [overview](0-overview.md) defines shared persistence, privacy and verification contracts.

## Decisions this phase rests on

Shape follows script emotion; placement uses lowest-cost cells avoiding faces and bodies; reading order kept; SVG text and manual editing retained.

## Verified facts (2026-09-27)

- [detect.py](../../../backend/studio/engine/detect.py) returns face boxes only, without speaker identity or body boxes.
- Phase 15 measures person/pose detection on anime. Its selected body detector and phase-16 keypoints can supply body occupancy, with manual masks for misses. Face area is not a speaker identifier.
- Until this phase, nothing places balloons. `doc.applyLayout` (phase 9) keeps each balloon's size and moves its centre to the same relative point of the new frame. In phase 10's live check a tall close-up became a wide frame; after re-rendering, its two balloons sat on the eye (scratch episode, rev 38). Placement must run after a layout change and after a re-render, not only when a line is written. The spec for order and position is `docs/knowledge/manga-craft.md` §6.

## Scope

In: Occupancy map, deterministic placement costs, speaker anchors, tails, manual overrides and failure visibility.

Out: LLM bubble choices, face recognition, automatic hidden changes to dialogue or image content.

## Repository changes

```text
backend/studio/comic/bubbles.py     occupancy, placement and tails
backend/studio/comic/lettering.py    shape/interior integration
backend/studio/comic/models.py      anchors, locks and attention flags
backend/studio/recipes/comic.py     comic.bubbles
frontend/src/comic/PageCanvas.tsx   anchors/occupancy/placement edits
backend/tests/test_comic_bubbles.py
```

Paths below existing directories are additions unless described as changes. Reuse the preceding phase’s modules rather than introducing parallel services.

## Work items

### 1. Build conservative occupancy

Detect on the final active panel image, which is post-unify and, when enabled later, post-upscale. Transform face/body boxes into panel/page coordinates. Use measured detector confidences; expand face boxes by 10% and body boxes by 5%. Pose skeleton envelopes can supplement bodies but do not imply a full silhouette. Missing detections produce a visible low-confidence flag and allow manual protected rectangles. Never claim undetected regions are safe.

### 2. Place in reading order

Size bubbles with phase-3 lettering first. On a 64×64 normalized panel grid, enumerate positions whose interior stays inside the panel. Minimize normalized cost `100*face_overlap + 30*body_overlap + 20*existing_bubble_overlap + 4*tail_distance + 2*reading_penalty`. Reject face overlap and bubble overlap when any feasible zero-overlap candidate exists. Process lines in explicit script order, preferring upper-right then left within a row and downward rows. Detect order inversions against earlier placements, and use stable row/column tie-breaks. Include fixed SFX boxes as occupied regions.

### 3. Attach tails only with evidence

Map speaker refs to user anchors. A single visible speaker/face may be proposed automatically; multi-speaker panels require confirmed anchors or explicit script screen-position mapping that the user reviews. Unknown/offscreen speakers get a tail-less bubble and attention flag. Compute tail endpoints on the bubble boundary and stop before the face box; avoid crossing other bubbles. Narration has no tail, thought uses dots.

### 4. Keep manual edits authoritative

Dragging a bubble sets position_locked; editing an anchor invalidates only related tails. Reflow operates on unlocked bubbles; Reset unlocks explicitly. If no readable placement fits, retain a visible editable proposal, flag collision/overflow and stop automatic acceptance rather than shrinking below the minimum font. Manual correction clears the flag after validation. Store the cost explanation for debugging in the inspector, not as normal product copy.

## Request, response and stored shapes

```text
SpeakerAnchor {speaker_ref,point:[x,y],source:"manual"|"single_face",confirmed}
BubblePlacement {bubble_id,box,tail?,position_locked,cost,
  attention:["unknown_speaker"|"collision"|"overflow"|"uncertain_detection"]}
POST /comics/{id}/runs {expected_revision,request_id,stage:"bubbles",page_ids:[...]}
```

Placement hashes include current art ID, line/style metrics, anchors, protected regions and fixed SFX.

## Checks

### Automated

Synthetic face/body rectangles test avoidance, grid ties, RTL line order, three bubbles, locked positions, offscreen speaker and impossible fit. Verify tails do not assume largest face identity, coordinate transforms survive crops/upscale, and text-only reflow triggers no image job.

### Live in the app

Use the scratch app and agent-authored data under the overview’s verification contract. Place three Korean bubbles on a scratch two-speaker panel, inspect avoidance and confirm speaker anchors. Drag one bubble, rerun placement and verify it stays locked. Add a protected rectangle for a missed body and reflow. Export and check tail direction, order and font size; resolve collisions through the inspector.

## Exit criteria

Automatic placement handles normal pages, preserves manual edits and surfaces crowded/uncertain cases. It makes no extra model call and never silently assigns the wrong speaker.

## Risks

Rectangular detections overprotect empty space and can miss anime bodies. Deterministic failure flags and manual correction are part of the usable feature, not a substitute for measuring detector quality.
