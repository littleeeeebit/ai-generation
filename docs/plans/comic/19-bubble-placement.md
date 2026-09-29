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

## Outcome (2026-09-29)

Result: Place balloons detects faces and bodies once per shown image, then places every unlocked balloon of the page on the CPU in about 0.2 s. There is no model call past detection. A tail is drawn only toward an anchor: a proposed one while the art shows one face for one speaker, otherwise one the user placed. Locked balloons stay where they were dropped. Collisions and overflows are flagged, never hidden. Every live check in the plan was run in the app. The live check found four placement faults against `docs/knowledge/manga-craft.md` §6, all fixed and tested (see "Found live and fixed").

### As built

| Item | What it is |
| --- | --- |
| Detection | `bubbles.detect(image, faces, bodies)`: the face detailer's `FaceDetector` and RTMW's HumanArt person boxes (`Rtmw.persons`, CPU; the server shares one `Rtmw` with ControlExtract). Boxes are stored as fractions of the image with their confidence, per panel, for the image the page shows (`service.shown_ids`: the unifying pass or colour match while current, else the art), versioned by `DETECT_VERSION`. A new crop, frame or a larger copy of the same image needs no new detection. A missing or failing detector is recorded as such |
| Occupancy | `bubbles.occupancy`: faces grown 10% a side, bodies 5%, protected rectangles (`Panel.protected`, at most 8, art fractions) count as faces. `uncertain` names why: no art, not detected on the shown image, a detector error, a detection under 0.5 confidence, or fewer faces plus protected areas than the people the panel names |
| Placement | `bubbles.place`: balloons sized by phase 3's lettering (38 px down to 24 px in steps of 2), on a 64 × 64 lattice over the panel, costed `100·face + 30·body + 20·bubble + 4·tail + 2·reading` on 128² summed-area tables. Clean positions (no face, no balloon, not inverted) are the only candidates while any exists at any size. Among them, first those whose line to the speaker crosses no one else's face and no earlier balloon's line to its speaker. A position must keep the text interior inside the frame and at most 20% of the box outside it. With nothing clean, the cheapest fitting position is flagged `collision`; with nothing fitting, the balloon stays at 24 px capped to the panel and is flagged `overflow` |
| Order | `bubbles.before`: two balloons overlapping vertically by half the lower one form a row read right to left; otherwise the upper one is read first. A position that would read before an earlier line's balloon, or after a later locked one, is inverted |
| Tails | `bubbles.tail`: from the ellipse edge toward the anchor, at most 0.6 of the balloon's shorter side. The tail stops 12 px short of the speaker's face and of any other balloon, and is a 12 px stub when the balloon is right against the speaker. Narration has none; a thought's is dots |
| Speakers | `SpeakerAnchor {speaker_ref, point, source: manual / single_face, confirmed}` on the panel, a point of the art. `propose` adds an unconfirmed `single_face` anchor only for one face, at most one person named and one speaker. Otherwise a line gets `unknown_speaker` and no tail: no anchor, no speaker named, or a speaker outside the panel's cast ("offscreen") |
| Locks | `Bubble.position_locked`: set by any drag or edit of the box, rotation or tail; Reset placement clears it. A locked balloon keeps its box and is scored where it is. Its tail is redrawn when its speaker's anchor moved, or when its tip is still where the last placement drew it; a tip moved by hand stays |
| Stage | `POST /comics/{id}/runs {stage: "bubbles", page_ids}`. Panels whose shown image has no detection go to `comic.bubbles` (one `comic.detect` step each, recorded as soon as it is made). With none to detect, the page is placed in the request and `job_id` is null. The placement hash (`bubbles.inputs`) covers frames, crops, shown images, detections, lines, cast, anchors, protected areas, balloon fonts, locks, boxes and tails (the placed ones' too, so a page moved back by an undo reads stale) and the sounds; `page_hash` ignores anchors, protected areas and locks, so exports stay current |
| View | `EpisodeDoc.bubbles` (per page: status none / current / stale, run id, per-balloon cost, attention, explanation, px, anchor, locked), `bubbles_run`, `occupancy` (per panel: shown image, detection, uncertain, people) |
| Frontend | The Balloons block in the left column (Place balloons, status). Speakers in the panel inspector (detection summary; per speaker Confirm, Place on the page, Remove, X/Y; protected areas). A Speaker select and the Placed block (Reset placement, flags, "Why here · cost") in the line inspector. Canvas overlays for faces, bodies, protected areas and anchors, all draggable. See DESIGN.md "Comic phase 19" |
| Tool | `tools/contact_sheet.py --comic EPISODE` draws a row per page: each panel's art with its occupancy and anchors, the latest export, and every line with its speaker, size, cost and flags |

### Measured in the app

Setup:

- Backend on 8765 with the scratch data dir `artifacts/live-comic19` (models linked in, no LoRAs) and `STUDIO_COMPILE=0`; frontend on Vite 5173, driven over CDP. ComfyUI was not used.
- Scratch episode "Scratch balloons": one page, one panel, leads Scratch Mina and Scratch Hana. The agent prompt was "2girls, facing each other, talking, park, trees, cowboy shot, daytime". One candidate at 848 × 1232 took about 62 s and was accepted (#2).
- Three agent-written lines:
  - 1.1, Mina: "하나야, 오늘 공원에 와 줘서 고마워."
  - 1.2, Hana: "당연하지! 날씨가 정말 좋다."
  - 1.3, Mina: "저기 벤치에 앉을까?"

What happened:

- First Place balloons: one `comic.bubbles` job, about 3 s including the detectors' first load. It found 2 faces (0.94, 0.91) and 2 bodies (0.93, 0.91) for 2 people, so nothing was uncertain.
- Two faces and two speakers, so nothing was proposed. The status read "2 without a speaker" and no tail was drawn.
- Anchors: the crosshair for each speaker, then a click on each face, gave Mina (29.1, 23.5) and Hana (64.2, 24.5) % of the art.
- Placing again then showed the faults below. After the fixes (rev 22):
  - Line 1 sits top centre with its tail down-left to Mina.
  - Line 2 sits beside Hana's head, one row lower, with its tail to Hana.
  - Line 3 sits beside Mina's head on the left, in line 2's row, and reads after it.
  - No face is covered, no tail crosses another, and nothing was flagged.
  - Every line was lettered at 38 px. The inspector showed "Covers 0% face, 47% body, 0% balloons · tail 20% of the panel away … 2642 clean of 3960 positions that fit".
- Drag, then rerun: line 1 was dragged over Mina (X 25.3, Y 3.5). The line read "Placed by hand: Place balloons keeps it". Place balloons (rev 24) kept its box and redrew its tail straight down to Mina ("1 clean of 1 positions"). Lines 2 and 3 were placed around it in order.
- Protected area:
  - Add, then X 78, Y 4, Width 22, Height 26, right of Hana's head: a stand-in for something the detectors missed.
  - X first read 70: the field clamps X to 100 − width, and the width was still the default 30.
  - Reflow (rev 26) moved line 2 below the area, beside Hana's chin, with its tail up to her. Line 3 followed into its row. The locked line 1 did not move.
- Collision:
  - Line 3 was dragged onto Mina's face and placed (rev 28). Line 3 read "Covers a face, another balloon, or reads out of order: move it" (cost 143.89, no tail).
  - Line 1 was flagged too: its tail now ran into line 3.
  - The aside read "Placed as the page is now · 2 to fix" in red.
  - Reset placement on line 3, then Place balloons (rev 30), cleared both flags.
- Export: the same `POST /comics/{id}/exports` the Export PNG button makes, called directly so no file landed in the user's Downloads. It gave 1702 × 2400. Each tail points at its own speaker's face, the order runs line 1 (top) → line 2 (right) → line 3 (left, same row), and all text is at 38 px.
- Cost: placing a three-balloon page takes 164 ms on the CPU (mean of 5, the live geometry). Detection runs once per shown image. VRAM was not sampled: the face detector is the detailer's small one, and bodies run on the CPU.
- Grid: `bubbles19.png` from `tools/contact_sheet.py --comic`: the art with faces, bodies, the protected area and both anchors; the export; and each line's speaker, 38 px, cost and flags.

Found live and fixed (each with a test that fails without it):

- Line 2 sat on line 1's line to Mina, so line 1's tail pointed into line 2's balloon: it read as one speaker's connected balloons. A balloon's box now costs as a balloon on an earlier balloon's line to its speaker (`Field.sights`).
- Balloons at the top sat about 35% outside the frame: only the text interior had to be inside. At most 20% of the box may now be outside, as manga-craft's checklist sets (`OUTSIDE`).
- A dragged balloon kept its old tail tip, which then pointed at the other girl. A locked balloon's tail is now redrawn unless the user moved its tip.
- Line 2's tail pointed over Mina's face at Hana, and later two tails converged on one point. Positions whose line to the speaker crosses another face or an earlier balloon's line now come first (`crosses`); the others are used only when no such position is clean.
- In the editor: the Corners fields' screen-reader labels escaped the inspector's scroll box. A selected panel made the document 2319 px tall, so the page jumped when a control scrolled into view. The inspector is now `relative`.

Checks:

- `test_comic_bubbles.py` (21 tests) covers:
  - faces and bodies avoided, grid ties and repeatability;
  - three lines right to left, then down; the order rule;
  - a tall two-person panel read in order, mostly inside its frame, with no tail over the other face or across the first tail;
  - a box on an earlier tail's way, and a line cutting across it;
  - a locked box kept, and flagged over a face; a dragged balloon's tail redrawn, and a hand-moved tip kept;
  - an offscreen speaker, never the largest face, the single-face proposal;
  - the tail stopping short of the face, narration without a tail;
  - overflow at 24 px; sounds and protected areas occupied;
  - each uncertain reason; crops and larger copies.
  - Through the app with fake detectors: a text edit reflows with no job; a dragged balloon stays and exports stay current; an unknown page and a repeated request id.
- `test_comic_continuity.py` excludes the new fields from the pre-phase-14 export check.
- The full backend suite passed (716); ruff shows no findings in the changed files.
- Frontend: tsc, oxlint (nothing in `src/comic`) and 55 tests pass (3 new: art fractions, speakers and cast, conflict labels).

### Deliberate cuts

- Reading order wins over nearness. When the first speaker stands left, her balloon still reads first at the upper right. Its tail crosses the panel, just short of the other face. manga-craft's answer, "move the characters", is a composition matter for the render, not for placement. [Phase 19.5](19.5-speaker-staging.md) plans it.
- Bodies weigh 30 against the tail's 4, as planned. Over a cowboy shot, a balloon prefers the strip above the heads to sitting beside its speaker's shoulder.
- Placement is greedy, line by line. An earlier balloon does not avoid the line of a later locked one to its speaker.
- Automatic acceptance stopping on a collision or overflow belongs to phase 23's run to end. Until then the flags are shown, not enforced.
- The inspector's X of a protected area is clamped to 100 − width. Widen first, then move.
