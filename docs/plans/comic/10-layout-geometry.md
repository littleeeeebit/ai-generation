# Phase 10 — Layout filtering, fallback and geometry

Goal: produce a valid layout for every scripted page and edit panel polygons, borderless panels and page-edge bleed.

Prerequisite: [Phase 9](9-mangazero.md). The [overview](0-overview.md) defines shared persistence, privacy and verification contracts.

## Decisions this phase rests on

Deterministic filtering before typed Choice; B5 RTL; borderless and bleed included now; figures breaking frames excluded; recursive split fallback when nothing fits.

## Verified facts (2026-09-27)

- Phase 9 imports rectangles with computed features; it does not recover original diagonal borders.
- [Existing image request sizing](../../../backend/studio/pipelines/anima_base.py) constrains generation dimensions. Ultra-narrow polygons need a supported render rectangle plus crop, not an invalid image request.

## Scope

In: Filtering/ranking, fallback geometry, manual selection and polygon editing, clipping/crop math, borderless and bleed.

Out: Hosted/local Choice until phases 11–12; automatic figures outside frames; spreads.

## Repository changes

```text
backend/studio/comic/layouts.py      filter, rank, recursive split
backend/studio/comic/models.py       polygon/bleed validation
backend/studio/comic/render.py       clipping and render crop
frontend/src/comic/LayoutPicker.tsx  candidates/fallback
frontend/src/comic/PageCanvas.tsx    vertices, border and bleed
backend/tests/test_comic_layouts.py
```

Paths below existing directories are additions unless described as changes. Reuse the preceding phase’s modules rather than introducing parallel services.

## Work items

### 1. Filter and rank deterministically

Require exact panel count, valid RTL order and page ratio. Rank by shot-ratio mismatch, text-capacity penalty and emphasis-area mismatch, with fixed documented coefficients 0.45/0.35/0.20 after normalization. Return at most 12 layouts in stable score/ID order for Choice. Preserve full manual library access. Panel-to-cell mapping follows script reading order; do not let a layout selector reorder story content.

### 2. Guarantee a fallback

Recursively split the usable rectangle into N leaves, allocating larger area to the emphasized panel, alternating horizontal/vertical splits subject to minimum leaf width/height 0.12. Order row cells right to left and rows top to bottom. For 1–8 panels, if an emphasis split violates minimums, use equal rows with the last row balanced. Validate no overlap and no zero area. The generator uses a deterministic seed/hash of the page intent.

### 3. Add polygon and bleed editing

Permit 3–8 vertices per simple panel polygon, finite coordinates within page bounds, clockwise canonical winding and no self-intersections. Reject overlaps beyond shared borders; borderless changes only the stroke. Bleed snaps selected edges to trim bounds, with no extra print area. Render in explicit panel order and clip each image to its polygon. Provide numeric vertex/crop editing as a keyboard alternative to drag. Bubbles and SFX remain separately editable.

### 4. Map geometry to image requests

Use bounding-box ratio at a 1 MP default, round to supported multiples and enforce Anima side bounds (256–2048 as currently implemented). Clamp unsupported extreme aspect ratios and crop to the requested panel polygon with a stored focal point. Store requested polygon, actual render size and crop transform. Geometry edits only invalidate renders whose requested ratio/crop policy changes; stroke-only edits recompose without GPU work.

## Request, response and stored shapes

```text
POST /comics/{id}/layout-candidates {page_id,expected_revision}
→ {question_hash,candidates:[{layout_id,score,features}],fallback}
PATCH /comics/{id} {expected_revision,pages:[...canonical page documents...]}
PanelGeometry {polygon:[[x,y],...],border:{enabled,width},bleed_edges:[],
  render_size:[w,h],crop:{mode:"cover",focal:[x,y]}}
```

Fallback result has its own stable layout ID and provenance `generated`, never a fake MangaZero ID.

## Checks

### Automated

Exercise N=1..8, missing library, none-fit, all shot types, high dialogue load, self-crossing polygons, overlap, bleed clipping and extreme ratios. Assert stable order, finite supported render sizes and text-only/stroke-only edits avoid GPU invalidation.

### Live in the app

Use the scratch app and agent-authored data under the overview’s verification contract. Filter layouts for a scratch scripted page, choose a candidate, force an empty shortlist and apply the fallback. Drag one diagonal edge, set another panel borderless and snap a third to the page edge. Render/export and inspect clipping, RTL order and unchanged neighbouring panels after a crop edit.

## Exit criteria

Every valid scripted page can get a usable layout with or without a library match. Manual geometry, borderless and bleed persist and export correctly.

## Risks

Heuristic ranking is provisional selection support, not an aesthetic verdict. Conservative overlap rules intentionally exclude figure cut-outs and overlapping frame compositions.
