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

## Outcome (2026-09-29)

Result: a scene's panels can be moved toward one reference panel's colours on the CPU in about a second per panel. The match is its own artifact, drawn on the page and exported only while it is current, and one toggle away from the art it came from. Every live check in the plan was run in the app. The transform as specified in work item 2 (version 1) was replaced after the live check (version 2); see "Transform, version 2".

### As built

| Item | What it is |
| --- | --- |
| Settings | `EpisodeSettings.colour_match` (default on) and `scene_colour: {scene_id: SceneColour {reference_panel_id, strength 0–1 (0.5), excluded}}`. They live in the episode's settings, not on `Scene`, because a scene edit stales the scene's renders and a colour choice must not. A save drops entries of scenes that no longer exist |
| Reference | `service.colour_reference`: the user's pick when it still has art in the scene (`user`); otherwise the first panel in reading order whose accepted image is current (`accepted`); otherwise, when one colour panel has art, that one (`only`). Otherwise an error names the fix ("no panel of this scene is accepted yet") |
| Plan and hash | `service.colour_plan` hashes only what a panel's status depends on: `colour.VERSION`, the source image and, for `done`, the reference image and strength. A reference change stales only that scene's matched panels; mono, skipped and reference panels stay current. A new image for the reference stales its scene |
| Statuses | `done` (a matched artifact), `identity` (the reference, or strength 0: no pixels written, no job), `skipped_mono`, `excluded`. Only `done` panels become job items; a run with none records its results at once and returns `job_id: null` |
| Stage | `POST /comics/{id}/runs {stage: "colour", scene_ids}` → `comic.colour {episode_id, run_id, items}`, which calls the `comic.colour_match` step per panel (`parents [source, reference]`, source and reference sha256 in the transform). Hidden from the gallery like every comic step. The input is always the panel's `image_id`, never an earlier match |
| Drawing | `service.showing` swaps a panel's image for its match only when the match is current, colour matching is on and the status is `done`. The canvas, preview, page SVG and export all draw through it. `page_hash` is taken on the page as drawn, so exports made before phase 17 stay current |
| Export | Refused with "page 1, panel 1: its scene colour match is stale; run Colour match for scene 1, exclude the panel, or turn colour matching off" while a required match is stale or missing. With colour matching off, the art exports as rendered |
| Frontend | Renders gains "Match scene colours". Each scene inspector gains a Colour match fieldset: reference, strength, one row per panel (thumbnail, status, Before/After, Skip), Match colours with its status, and the note for a match past the gap threshold. Badges gain "colour stale" and "colour to match". See DESIGN.md "Comic phase 17" |

### Transform, version 2

The live check found version 1 (mean/std matching on every LAB channel) lifeless: the panels agreed but both lost colour. Measured on the far pair (sunset #1, blue hour #2), matching #2 toward #1 at 0.5 left chroma at 22.4, below both panels (33.0 and 44.9), and lifted the black point from 3 to 14 (21 at 0.8). Halfway between opposite hues is grey, and a mean shift on L lifts shadows along with everything else. Version 2 (`colour.py`, `VERSION = 2`; the version is in the plan hash, so every version 1 match went stale) differs in three ways:

- L maps the source's 2nd and 98th percentiles linearly onto their targets, with the span's ratio clamped to 0.5–2. A gamma, also clamped to 0.5–2, carries the median to its target. Blacks stay black.
- a and b still use mean/std matching with the scale clamp and the blend. Both are then scaled about neutral so the mean chroma lands between the two panels'. The gain is clamped to 0.5–2.
- `gap`, the CIE76 distance between the two mean colours, is stored in the transform. The episode view marks a current match `far` when its gap passes `GAP = 15`; see "Gap threshold". The verdict is not stored, so a new threshold reaches matches already made. The editor then says the panel differs by more than drift, and names both fixes: one lighting and time of day for the scene and a new render, or Skip when the difference is the shot or is meant.

On the same far pair, version 2 kept black points at 8–9 and chroma at 34–39. The hues still read odd: a cyan or green sky. That pair is a lighting difference that no global transfer bridges, hence the note. The pair the feature is for, two renders with the same lighting tags, came out at gap 4.4, chroma gain 1.01 and gamma 1.24, and looked natural.

### Gap threshold

Measured in the app on 25 renders of one classroom and one character. There were five lightings (sunset, blue hour, afternoon, overcast, night), each in three shots: a desk upper body, a full body by the window, and a face close-up. Fifteen were made from the studio's Text mode. Seven more were duplicate prompts with new seeds, and three were the episode's earlier panel renders. That gives 57 same-lighting pairs and 243 different-lighting pairs. One render meant as 2:3 came out 3:2, because the ratio click did not register; a mean-colour measure barely notices. The first fifteen are in `gap-renders.png`, where every row shows the lighting its prompt asked for. The measure is the distance between the mean LAB colours of each pair's retained pixels, as `colour.match` computes it.

| Measure | Same lighting | Different lighting | Fewest errors |
| --- | --- | --- | --- |
| L, a, b (CIE76) | median 6.4, max 32.4 | median 43.2, min 12.0 | 4 at a cut of 12 |
| a, b only | median 4.3, max 30.5 | median 26.8, min 5.0 | 14 at a cut of 8 |
| L only | median 4.0, max 13.3 | median 24.0, min 0.2 | 37 at a cut of 6 |

The colour-only measure puts afternoon and night 5 apart, since the two differ in brightness, not hue, so L stays in. Every same-lighting pair above 11.8 is a close-up against a wider shot, with warm skin against a blue sky or a dark room; the largest is 32.4. Content differs there, not light, which is the risk this plan names. A match would push the face's colours, so flagging it is useful, but the note has to name the shot as a cause as well as the light.

| Cut | Same-lighting pairs flagged | Different-lighting pairs missed |
| --- | --- | --- |
| 12 | 4 | 0 |
| 15 | 3 | 5: blue hour against night, afternoon against overcast |
| 20 | 2 | 24, the same neighbours |
| 25 | 1 | 37, the same neighbours |

The cut is 15. At 12 it would sit on the closest different-lighting pair (12.0) and leave no margin above drift (11.8). At 15 the misses are neighbouring lights, where a match stays gentle. Clamp hits were tried as a signal instead and dropped: at strength 0.5, 27% of same-lighting matches under a gap of 10 hit the a/b std clamp.

### Measured in the app

Backend on 8765 with the scratch data dir `artifacts/live-comic17`, `STUDIO_COMPILE=0`; frontend on Vite 5173, driven over CDP. Scratch episode "Scratch colour", one page, two panels in scene 1, 1 candidate each, agent prompts:

- Panel 1: "1girl, school uniform, black hair, sitting at desk, classroom, window, sunset, orange sky, warm light, upper body" (#1, 58.78 s cold). Panel 2: "… standing by window, classroom, blue hour, dim light, cold colors, upper body" (#2, 40.84 s).
- Before any Accept, the scene read "Can't match: no panel of this scene is accepted yet", and Match colours was disabled. After panel 1 was accepted, it became the reference by "the first accepted panel". Match made #3 (parents [2, 1]) in 1.6 s from click to done; the job itself took 0.8–1.2 s warm. Strength 0.8 made #4, and Before/After switched the row's thumbnail between #2 and #4.
- Picking panel 2 as reference and saving: panel 1's badge read "accepted · colour stale", and the status read "1 panel to match". Match made #5 for panel 1, and panel 2 read "as rendered" as the reference.
- Monochrome, then Match: no job was queued (`job_id` null; the jobs list ended at #5). Both panels recorded `skipped_mono`, and the page drew the art.
- Back to colour: the match was stale (its result was now `skipped_mono`). Export was refused with the message above, both over the API and through the Export PNG button's note. Match made #6, and export then gave a 1702 × 2400 PNG.
- Skip on panel 1 read "left as rendered"; clearing it made #6 current again with no job. Match scene colours off drew and exported the art (`shown_id` 1 and 2) and disabled the fieldset; on again made #6 current again with no job.
- Version 2: after the restart the old match read stale. Rematch made #7, with gap 75.6 and the far note shown; that first job after a restart took 6.6 s. Panel 2 was then rendered again with panel 1's sunset tags (#8, 55 s cold), and panel 1 was matched to it: #9 at 0.5 and #10 at 0.8, with gap 4.4, no note and 0.9 s per job. Grids: `colour17.png` (version 1: #3, #4, #6) and `colour17-v2.png` (#7, #9, #10), made by `tools/contact_sheet.py`, which now labels a colour match's reference and writes both panels' prompts in.
- Threshold at 15, judged on view: panel 2 was rendered again at night ("… standing by window, classroom, night, moonlight, dark, lamp light, upper body", #33), and panel 1 (sunset) was matched to it (#34, gap 74.2). The view returned `far: true` for panel 1 and false for the reference, and the note showed.
- Screen at 400 px (same-origin iframe): `scrollWidth` 400 of 400. The Colour match fieldset is 353 px, and with the note showing nothing overflows; the note wraps to 80 px (five lines).
- Found live and fixed:
  - Match colours was enabled while the scene could not match.
  - An unsaved strength still read "Every panel is current". It now reads "Strength 0.8, unsaved: Match to apply it".
  - The reference row read "stale: match again" while nothing was to match.
  - A stale match was offered in Before/After.
  - Version 1's grey, milky result; see "Transform, version 2".
- Review round 1 fixes:
  - A run started at 0.8 that finished after the strength went back to 0.5 replaced the 0.5 match, current again, with its own stale one. The page fell back to the art and export refused. Reproduced first with a gated `comic.colour_match` step. Round 1 kept a current record; round 2 found that a stale one was still replaced (0.5 stored, run at 0.8, 0.9 saved before it landed, and 0.5 could no longer come back). `colour_matched` now stores a result only while the panel's plan, computed from the episode as it is, has the hash the run was given. Any other result stays an episode asset.
  - The canvas kept the old art after a match landed: the preview's key read no colour result. Round 1 added each panel's `shown_id`, which checked live: with the term, a new SVG came 2.1 s after Match with no edit; without it, none came. Round 2 found that `shown_id` follows the saved settings while the preview draws under the draft's, so a match could land unseen while the draft had colour matching on and the saved episode did not. The key now reads each panel's stored record (its hash and matched id). A live attempt at that race did not reach it: the job, about a second long, finished before the draft change.
  - Strength 0 still asked for a reference, so a scene with nothing accepted could not keep its art as rendered. Strength 0 is now identity before a reference is needed; the reference panel stays identity at any strength, so its hash does not move.
  - A save carrying the scenes but no settings left a deleted scene's colour settings behind, where they counted against the cap. `save()` prunes them on every save that changes the scenes.
- Checks: `test_comic_colour.py` (41) covers synthetic pairs, the flat and alpha cases, full and half strength against the reference's levels and chroma, and the far-pair regression (version 1 gave chroma 20 against a floor of 47 and a black point of 28 against 11). It also covers the stage through the app: rerun from the art, identity with no job, scene-local staleness, the default reference, mono and skipped panels with no job, colour matching off, a deleted scene, and `far` judged on view (a new threshold reaches stored matches, and a stale match is never far). After review round 3 (no new findings), the full backend suite passed (682); ruff shows no findings in the changed files. Frontend: tsc, oxlint (nothing in `src/comic`) and 51 tests pass.

### Deliberate cuts

- If the backend dies mid-run, a match already saved is not adopted: the run ends failed, and Match makes it again.
- The auto-tagger runs on each match artifact, as on every saved image.
- `GAP` rests on one classroom and one character in five lightings. Other locations, casts and styles may drift more; since the verdict is judged on view, changing the number needs no rematch.
- A far match is still made and shown after the note; refusing it would take away a choice that belongs to the person.
- Whole-image statistics remain (the plan's risk): a dominant object's colour can still carry over.
