# Phase 20 — Optional generated balloon artwork

Goal: offer generated-in-image balloon artwork while retaining editable Korean vector text and a reliable vector fallback.

Prerequisite: [Phase 19.5](19.5-speaker-staging.md). The [overview](0-overview.md) defines shared persistence, privacy and verification contracts.

## Decisions this phase rests on

Vector bubbles default; generated-in-image optional; Korean SVG lettering remains editable; shapes derive from emotion with no layout/shape LLM call.

## Verified facts (2026-09-27)

- [inpaint_anima.py](../../../backend/studio/pipelines/inpaint_anima.py) provides masked Anima edits; reuse its standard request validation and pipeline registration.
- OpenCV is already installed for threshold/contour/distance-transform operations. No evidence establishes a reliable general manga balloon detector on generated art; constrain detection to requested balloon regions.

## Scope

In: Optional blank-balloon inpainting, ROI interior detection, shape-aware text fit, manual interior correction and per-bubble fallback.

Out: Asking Anima to write Korean dialogue, a new learned detector, overwriting pre-balloon art, mandatory generated bubbles.

## Repository changes

```text
backend/studio/comic/bubbles.py      ROI masks/interior detection
backend/studio/recipes/comic.py      comic.balloon_art
backend/studio/comic/models.py      generated mode and source/interior IDs
frontend/src/comic/EpisodeEditor.tsx generated/vector selector and repair
backend/tests/test_comic_bubbles.py
```

Paths below existing directories are additions unless described as changes. Reuse the preceding phase’s modules rather than introducing parallel services.

## Work items

### 1. Separate balloon pixels from lettering

Vector mode remains default. Generated mode starts from the final active panel art and phase-19 placement boxes. Create conservative masks inside those boxes, padded within the panel and excluding protected faces/bodies. Prompt for an empty balloon in the emotion shape, with negative text/glyph terms, using the existing inpaint path at strength 0.55, batch 1. Never pass the whole panel to `inpaint.anima`: it samples and saves at `SourceRequest.size()`, whose sides are capped at 2048 (`anima_base.py` `MAX_SIDE`), and phase 21 panels reach 2400 on the long side. Instead cut a comic-owned crop around each ROI (the balloon box plus a 25% context margin, clamped to the panel), resized to a supported size of at most 1 MP with sides multiple of 16, and inpaint that crop with its matching mask. Resize the result back to the crop's native pixel size and composite it into the full-resolution panel inside the feathered mask only; pixels outside the mask stay byte-identical. The composite is a new comic-owned Artifact at the panel's own dimensions, so the chosen upscale and every placement coordinate survive. Snapshot crop rectangle, scale, mask, source, seed and resolved mono-aware prompt. Do not feed dialogue to Anima. User text is overlaid later as SVG.

### 2. Detect only the intended interior

Within each planned ROI, find light low-saturation connected regions bounded by a darker outline; reject regions touching the ROI edge, covering less than 30% of the target box or colliding with protected masks. Use distance transform and the largest interior rectangle for phase-3 font fitting. Store contour/interior coordinates and confidence derived from these explicit checks. Treat candidates as geometry, not semantic proof of a speech balloon.

### 3. Make failure recoverable

If detection or minimum-size fitting fails, offer Draw interior, Retry or Use vector. Default automatic behaviour restores the source ROI and composites the normal vector bubble, recording the fallback; never place unreadable text into guessed art. Manual interior polygons are validated for self-intersection and fit. Preserve pre-balloon art and per-bubble masks so changing mode restores clean pixels rather than stacking balloons.

### 4. Resolve stage ordering

Phase 19 can compute provisional positions first. In generated mode phase 20 paints balloon art and determines interiors, then reruns lettering fit only; it must not move a generated balloon without regenerating its ROI. Future phase-21 upscale occurs before this sequence. Text edits that still fit the stored interior only re-letter; box/shape edits invalidate the affected balloon-art step. Keep a per-bubble mode override.

## Request, response and stored shapes

```text
Bubble {mode:"vector"|"generated", ...,
  generated:{source_id,mask_id,art_id,roi,crop:{rect,scale,crop_id,inpaint_id},
    interior_polygon,seed,
    detection:"accepted"|"manual"|"fallback_vector",reason?}}
POST /comics/{id}/runs {expected_revision,request_id,stage:"balloon_art",bubble_ids:[...]}
```

Generated art and text are separate layers in the page document and layered export.

## Checks

### Automated

Synthetic outlined balloons, blank regions, open contours, dark fills and protected faces test rejection/fallback. Verify text never enters the inpaint prompt, mode switching restores source pixels and repeated runs do not accumulate old balloons. With a synthetic 1702×2400 upscaled panel and a stub inpaint, assert the inpaint request is at most 1 MP with sides ≤ 2048, the composite keeps 1702×2400, and pixels outside the feathered mask are unchanged. Test a line edit inside/outside existing capacity.

### Live in the app

Use the scratch app and agent-authored data under the overview’s verification contract. Choose Generated on a scratch bubble, run the job and inspect empty artwork plus editable Korean text. Change the line without regenerating art, manually mark an interior, then test an intentional failed ROI and choose vector fallback. Switch back to Vector and confirm no ghost balloon remains. Export both modes.

## Exit criteria

Generated balloon artwork is a real optional path with editable text, bounded detection and clean fallback. Vector default remains reliable.

## Risks

Anima can still draw pseudo-text or alter adjacent pixels. Inspect each generated ROI, confine masks, and permit restoring the original; no success-rate promise is made before this phase’s live measurements.
