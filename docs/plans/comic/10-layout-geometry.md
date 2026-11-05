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

## Outcome (2026-09-27)

### As built

| Item | What it is |
| --- | --- |
| Intent | `layouts.intent(page, script)`: panel count, shots, written lines and the panel script's emphasis (0.5 when unscripted), in reading order |
| Squared outlines | Import rule version 2 (`layouts.square`, after the thin-frame check): every frame side with no frame beyond it moves out to the page inset, then `gutters` runs again for frames that only met at a corner before. Every template's outline is the inset's rectangle: the uniform fit's leftover band and hand-drawn ragged margins are gone. Version 2 gave 35,628 templates (was 37,472; near-copies coincide once squared). By count after version 3 (below, `manifest.json`, review-order templates included): 1: 1 · 2: 303 · 3: 3,175 · 4: 7,007 · 5: 9,488 · 6: 8,135 · 7: 4,662 · 8: 2,082 |
| Gutters | Import rule version 3 and the fallback share `models.GUTTER` 0.02 of the page width between panels in a tier (34 px) and `TIER_GUTTER` 0.0284 of its height between tiers (68 px, twice in pixels), from Shogakukan's 4–6 mm and 8–10 mm on a 220 × 310 mm manuscript page (docs/knowledge/manga-craft.md §2). The source's in-tier gaps nearly all touched (90% under 18 px) and its tier gaps ran 17–54 px, so almost every gutter comes out at the page's. The split's scaffolds use the same pair. Re-imported: 34,853 templates from 40,912 retained halves (`small` 12 → 31, frames the wider gutters left too thin), byte-identical on rerun, 13 s. Across the library: 0 outlines off the inset, 0 overlapping pairs, 0 facing pairs under either gutter; 176 pages keep in-tier gaps drawn wider than 1.5 × their narrowest tier gap |
| Filter | Exact panel count and order `rtl`; a page of another shape stretches its outer frames when squared, and the shot score sees the result. 4 panels: 7,003 pass |
| Rank | `score(panels, want, boxes)`, lower first, `RANK_VERSION` 4, weights shot 0.30, text 0.25, emphasis 0.10, tiers 0.10, order 0.15, dominant 0.10, and people 1.0 (see [People need width](#people-need-width-2026-11-04)). Shot: `min(1, \|ln(ratio / SHOT_RATIO[shot])\| / ln 3)` averaged over panels with a shot (`close_up` 1.2, `bust` 0.9, `cowboy` 0.75, `full_body` 0.6, `wide` 1.8). Text: balloons needed beyond each frame's `text_capacity`, over all needed. Emphasis: half the L1 distance between area shares and the normalized `0.5 + emphasis` weights. Structure (`layouts.structure`): tiers is the share of horizontal gutter length not on a straight cut across the page; order is 1 when the frames' order differs from `reading(boxes)` (tiers top down, cells right to left, stacks top down, so a stack beside a tall panel is read first; None for a pinwheel); dominant is `1 − (largest / next − 1) / 0.5`, clipped. Library-wide: tiers 0 on 62.5%, order 0 on 99.8%, dominant 0 on 44%. `shortlist` returns at most 12: each family's best (frames per row and the largest panel, as the browser's families) by (score, id), then each family's second, and so on, every template too narrow for a panel's people after all the others. 0.3–0.6 s on the full library |
| Fallback | `fallback(want)`: rows of cells, read right to left and top to bottom, `GUTTER` between cells and `TIER_GUTTER` between rows. The emphasized panel gets a row of its own at weight 2, and each panel of two or more people one at weight 1; the others go in pairs, and each row of two leans 3:2 then 2:3 in turn (`STAGGER` 1.5), so in-tier gutters never line up in consecutive tiers. When a run is odd, `random.Random(sha256(intent))` decides whether its lone panel comes first. A row holding people is capped at the height that keeps their frames `needs` wide; what it gives up goes to the other rows. Any leaf under `MIN_LEAF` 0.12 → equal rows of two, leaning the same way, people still capped. The id is `gen-` + sha256 of the boxes, with provenance `generated`, border on and no bleed. Its shape matches a template, so the editor applies it the same way |
| API | `POST /comics/{id}/layout-candidates {page_id, expected_revision}` → `{question_hash, manifest_hash, intent, matching, candidates:[{layout_id, score, parts, template}], fallback}`. 409 on a revision mismatch, 422 for an unknown page. `question_hash` covers the rank version, intent, library hash and candidate ids. Nothing is stored |
| Polygon | `Panel.polygon`: 3–8 vertices, simple (no touching non-adjacent edges, no zero-length edge, no spike), clockwise on screen (positive signed area with y down), bounding box ≥ `MIN_SIDE`. Overlap is `models.overlaps(page)`: frames rasterized at half scale and eroded by `OVERLAP_PX` 4, so a shared border passes. It is checked on save (422) and listed in the preview's `problems`, never at load, so older pages still open |
| Border, bleed | `border {enabled, width 1–40}` changes only the stroke. `bleed_edges` ⊆ top/right/bottom/left: each needs an edge lying on that page line, and the list is stored in that order. The stroke leaves out bled edges (an open `<path>` with mitred joins); borderless draws none. Neither is "work" for layout blocking or staleness |
| Render size | Bounding-box ratio at 1 MP through t2i's `size()`. A side outside 256–2048 clamps to `4:1` / `1:4` (2048 × 512) and `ratio_clamped` says so. The input hash covers only the size, so stroke, bleed, crop and text edits keep a render and a box change stales it. The render snapshot (`SNAPSHOT_VERSION` 3) stores `geometry {polygon, render_size, clamped, crop}`. `Panel.render_size` is server-set from the snapshot or the imported image |
| Frontend | The ▦ picker opens with "Suggested for this page": the ranked cards with rank · score, then the Generated card, or "No library layout fits N panels" with the Generated card alone. "Save and rank" appears while the page is unsaved. The canvas draws panels as polygons with vertex circles and edge squares (an edge drag moves both endpoints); a whole-panel drag and arrow keys move the polygon. The inspector has per-corner X/Y fields with add and remove, Bordered/Borderless, line width, bleed Top/Right/Bottom/Left (the nearest edge moves to that side), and "Renders with W × H px" with a clamp note. `doc.withFrame` keeps edits clockwise and inside the page, and drops a bleed whose edge left the page line. The layout line reads "gen-… · generated" |

### Measured in the app

Backend on 8765 with a scratch data dir, the running Vite on 5173, driven over CDP; data seeded by an agent-written script. The scratch episode's page 1 is scripted with 4 panels: wide with 1 line, close-up with 2, full body with 0, bust with 1.

- Suggestions: ▦ showed "Best 12 of 5,402 library layouts with 4 panels, read right to left", scores 0.18–0.20, with the wide panel 1 on top in every card. Card 1, `mz-d3313b25bdeb`, applied and saved at rev 3; the balloons moved with their panels.
- Geometry edits: a drag on panel 2's bottom-left vertex slanted its left edge (x 667 → 881 page px). A drag on that edge's square moved both endpoints by 77 px. Panel 3 → Borderless. Panel 4 → bleed Left: its left edge moved to x = 0. Saved at rev 4, and the API read back the slanted polygon, `border.enabled: false` and `bleed_edges: ["left"]`.
- Empty shortlist: the backend was restarted with `layouts.library` patched to an empty `Library`, as in the test. Page 1's line then read "not in the library". Page 2 got three panels and was saved. ▦ said "No library layout fits 3 panels (no library imported): use the generated one". Generated applied `gen-dca4fc72eb7f`: panel 1 full width on top, then panel 2 on the right and panel 3 on the left. Saved at rev 6; the balloon moved with panel 1.
- Renders: after a normal restart, the four panels rendered at 1552 × 672, 768 × 1360, 848 × 1232 and 976 × 1072. The first took 146 s including the model load; the others about 30 s each, except one that ran alongside the backend test suite (178 s).
- Page result: the page shows art clipped to panel 2's slanted polygon, no stroke on panel 3, and panel 4 running to the left page edge with its other three sides stroked. Reading order is right to left.
- Crop edit: panel 2's crop changed to Show all with focus X 20 %, then saved at rev 15. No job was queued and all four `image_id`s were unchanged. The PNG exports before and after differ in 805,798 pixels inside panel 2's frame and none outside it.

Found in review by the user: the exported page did not line up. The chosen template's own frames
were ragged: panel 1 stopped at x 0.869 while panel 2 reached 0.932, and panel 4 stopped at y 0.899
while panel 2 reached 0.95. The ranking never looked at alignment, and all 12 candidates scored
0.18–0.20. The fix is the squared outlines above, not a ranking penalty, so every template in the
library and the browser is clean.

Rechecked in the app after the re-import, with the test edits undone (panel 3 bordered again,
panel 2's crop back to cover at 50 %):

- The old `mz-d3313b25bdeb` now reads "not in the library".
- ▦ showed "Best 12 of 7,075", scores 0.15–0.20, with square thumbnails.
- Card 1, `mz-c2d8750bc359`, applied and saved at rev 17. The frames are 0.06–0.94 across and 0.05–0.95 down, with 0.01 gutters, and bleed was cleared.
- The four panels went stale and were rendered again: 148 s for the first, including the model load, then 50, 31 and 32 s.
- The export (rev 26) shows a closed rectangle of frames with even gutters.

The art itself is plain t2i from short agent prompts, with no character sheet or scene. That is
left to phases 13–18. Balloons can sit over faces until phase 19 places them.

Found in review by the user, second round: the page still read as generated. The user asked for
manga domain knowledge to judge whether a layout is natural, not only valid; it is in
`docs/knowledge/manga-craft.md`, loaded by the wiki page `.wiki/manga-craft.md`. Checked against
it, three gaps showed: gutters equal both ways (tiers did not read as lines), the fallback's
in-tier gutters aligned down the page (the column-inviting pattern), and a ranking blind to tier
structure, order and a lead panel. The Gutters, Rank and Fallback rows above are the fix.

Rechecked in the app (backend restarted on the version 3 library, scratch episode):

- Page 1's ▦ first showed "Best 12 of 7,003", all twelve of one family (1-1-2, panel 2 leads,
  scores 0.136–0.143), every structure part 0. The family rule was added then: after a
  restart the twelve were 1-1-2, 1-2-1, 2-2, 1-1-2 (panel 1 leads), 1-2-1, 3-1, 1-2-1, 1-3, 2-2,
  2-2, 1-1-2 and 2-1-1, scores 0.136–0.203; the card text lists "tier lines", "reading order"
  and "lead panel".
- Card 1, `mz-33239642c2dc`, applied and saved at rev 27. Frames on the canvas: tier gutters
  539 → 607 and 1526 → 1594 (68 px), the in-tier gutter 980 → 1014 (34 px), the outline the
  inset. Exported at 1702 × 2400 (the old renders cropped to the new frames).
- Page 2 (3 panels, unscripted): Generated applied `gen-b1ed364c8fa2`, the wide panel 1, then
  cells of 878 and 586 px with a 34 px gutter below a 68 px tier gutter; saved at rev 28. Its
  export is refused as unfinished (no images), as before.
- A new page 3 with 6 panels: "Save and rank", then Generated `gen-f144d045b33b`: three tiers of
  two, the in-tier gutter at x 688–722, 980–1014, 688–722; saved at rev 30.

Tests: `test_comic_layouts.py` 56, of which 31 are new. They cover:

- squared outer sides, with inner sides and gutters kept, including a corner-only pair;
- the tier gutter at twice the in-tier one, in the import and the fallback, and the fallback's
  staggered in-tier gutters;
- the structure parts: a stack beside a tall panel read first, the tall panel between the two
  against the order, stepped columns, a grid with no lead, a pinwheel; and the shortlist taking
  each family's best before a near copy;

- the fallback for 1–8 panels with each emphasis, and the equal-rows case;
- the score weights, the filter and ranking, and tie order by id;
- the candidates API and saving a fallback, and no library;
- polygon validity (2 or 9 vertices, counter-clockwise, bow tie, fold-back, repeated vertex, off-page, NaN, no area), bleed validation, and overlap as a save 422 and a preview problem;
- bleed and borderless pixels in the PNG;
- the extreme-ratio clamp, a strip rendered at 4:1 with its geometry snapshot;
- stroke, text and crop edits keeping a render while a box change stales it.

`doc.test.ts` has 3 new tests. The gate: backend 503 passed, frontend `npm test` 46 passed, `tsc -b` clean, oxlint no new warnings, and `ruff check` clean on the changed files.

### Deliberate cuts

- The candidate response carries each template and its score `parts` instead of `features` alone, so the picker draws cards without a second request.
- The fallback is a two-level guillotine split (rows, then cells), not a deeper recursive alternation. It covers 1–8 panels within `MIN_LEAF`.
- The overlap check is a raster test (no polygon-clipping dependency), which gives a 4 px tolerance at page scale.
- Suggestions rank the stored page, so an unsaved page offers "Save and rank" first.
- Bubbles and SFX keep their positions when frames are edited by hand; only an applied layout carries balloons.

## People need width (2026-11-04)

Why. Episode `ade42e1c` page 1 put a two-person wide shot in its top-right frame,
323 × 807 on the 1024 × 1440 MOSS canvas, 0.40 wide to tall. MOSS drew one of the two
people, then a redraw drew three, then one again (`docs/verification/hybrid-production.md`,
"Actual retained page"). The ranking scored a frame's shape by shot alone. It never saw
how many people a panel holds, so nothing kept such a panel out of a column, and the
failure showed only after a four-minute composition.

The rule (`layouts.py`). A frame's ratio is its bounding box's width over height in
page pixels (1702 × 2400), rounded to 2 decimals, as `features` rounds it. A panel's
people are its leads plus its extras (`Panel.cast()`).

| Name | What it is |
| --- | --- |
| `PEOPLE_RATIO` | 0.45: the narrowest ratio per person shown side by side |
| `needs(people)` | `PEOPLE_RATIO × people` for 2 or more people: 0.90 for two, 1.35 for three, 1.80 for four; 0 for one or none, which are never flagged |
| `narrow(ratio, people)` | `ratio < needs(people)`: the one check every consumer below calls |
| `cramped(page)` | the page's panels whose frames are narrow for their people: index, ratio, people, needs |

Consumers, all through `narrow`:

- Intent: `layouts.intent` carries `people` per panel in reading order. An intent
  without it (the frozen corpus's tool) reads as no people.
- Rank: part `people` is 1 when any panel's frame is narrow for its people, else 0,
  with weight 1.0. The other six weights sum to 1.0, so a cramped template scores at
  least 1.0 and ranks behind any template that is not cramped. `shortlist` also puts
  cramped templates after the rest, since its family interleave would otherwise lift a
  family's cramped best above another family's second. `RANK_VERSION` 4: every stored
  layout answer goes stale and is asked again, because `choice.input_hash` covers it.
- Chooser: `choice.VERSION` 2. `page_intent` sends `people` per panel. The question's
  instructions name each panel of two or more people with the ratio it needs, for
  example `panel 1, 2 people, 0.90`. A shortlisted candidate that is cramped anyway
  ends its criterion with `Too narrow for panel 1's 2 people.`
- Fallback: each panel of two or more people takes a row of its own. Each row is capped
  at the height that keeps its people's frame at `needs` (1/UNIT under it, for rounding).
  What a capped row gives up goes to the other rows. If every row is capped, the
  leftover height stays above and below the frames. A one-panel page of two people gets
  a frame shorter than the inset this way. The equal-rows path caps
  the same way.
- Draw: `hybrid_service.start` refuses a fresh composition on a page with a cramped
  frame, before anything is queued. The 422 names the frame as the composition prompt
  labels it, with its number, ratio, people and needed ratio, and points to the picker:
  `Page 1: the right full-height panel (panel 1) is 0.35 wide to tall, too narrow for
  its 2 people side by side, which need at least 0.90. Choose another layout in This
  page › Choose layout, then Draw.` A resume of a retained attempt is never refused,
  because it keeps the composition already drawn. The `moss_page` and Anima per-panel
  renderers do not check.
- Run to end: the preflight adds the same messages to `blocking`, which disables Run to
  end. It does this for each page the run would draw fresh (`render_todo` action
  `render`, not `resume`) whose layout the run will not ask for first.

Not done. Existing pages are not laid out again automatically: Draw refuses them and
the person picks a layout. The prompt compiler's wording and the panel script stage are
unchanged. The ratio per person is a heuristic for people standing side by side. A
shot that stacks people in depth could fit a narrower frame, and the refusal still
stops it. Change `PEOPLE_RATIO` if that proves too strict.

## Frames the renderer can find (2026-11-05)

Why. In the one-click loop's fresh episode, page 5 was laid out with template
`mz-57938b3af1ff`, four full-width rows whose middle two are 6.9% and 4.5% of the page
high. The import keeps frames down to `MIN_FRAME` (4%). The hybrid renderer, though,
finds a drawn frame between white gutters only at `hybrid.MIN_FRAME` (12% of the page
wide, 8% high). MOSS drew three frames for four, and the page stopped after its
composition.

The rule (`layouts.py`). `DRAWN` = (0.12, 0.08) is the least frame the renderer finds, as
shares of the page's width and height. `hybrid.MIN_FRAME` is `layouts.DRAWN`, so the
detector and the layout guard cannot drift.

- Rank: `shortlist` skips every template with a box under `DRAWN`. Such a template never
  reaches the chooser, and it is not counted among the templates that passed.
- Fallback: unchanged. Its cells are at least `MIN_LEAF` (12%) of the page either way.
- Draw and Run to end: `layouts.undrawn(page)` lists the page's panels under `DRAWN`.
  `hybrid_service.cramped` adds one message for each of them to the narrow-frame
  refusals, so a fresh Draw is refused with a 422 and the preflight blocks Run to end:
  `Page 1: the bottom full-width panel (panel 2) is 90% of the page wide and 5% high,
  smaller than the 12% by 8% a drawn frame is found at. Choose another layout in This
  page › Choose layout, then Draw.` Resume is exempt, as for narrow frames.
