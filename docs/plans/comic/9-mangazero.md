# Phase 9 — MangaZero layout library

Goal: import a reproducible library of rectangular page layouts from MangaZero metadata, with useful previews and no source manga image downloads.

Prerequisite: [Phase 8](8-monochrome.md). The [overview](0-overview.md) defines shared persistence, privacy and verification contracts.

## Decisions this phase rests on

MangaZero is the layout source; fixed B5 ratio; RTL reading; no spreads; geometry must remain editable.

## Verified facts (2026-09-27)

- [MangaZero dataset card](https://huggingface.co/datasets/jianzongwu/MangaZero) declares MIT and metadata containing frames and page widths. [Sample rows](https://datasets-server.huggingface.co/rows?dataset=jianzongwu/MangaZero&config=default&split=train&offset=0&length=3) include y2 values near 1100 and a width1 of 1537; a universal height of 1000 is not supported.
- Frame boxes are axis-aligned; metadata cannot recover diagonal panel boundaries, true trim margins or bleed. The importer must state its normalization method.

## Scope

In: Pinned metadata fetch, spread splitting, conservative filtering, content-envelope normalization, deduplication, deterministic descriptions and library browser.

Out: MangaDex/image retrieval, source dialogue/caption storage, inferred original polygons, imported spreads.

## Repository changes

```text
tools/fetch_comic_layouts.py         pinned metadata download/import
backend/studio/comic/layouts.py      layout schema and filters
assets/comic/layouts/               derived JSON, manifest and licence
backend/studio/api/comic.py         layout list/preview endpoints
frontend/src/comic/LayoutPicker.tsx  geometry-only library browser
backend/tests/test_comic_layouts.py
```

Paths below existing directories are additions unless described as changes. Reuse the preceding phase’s modules rather than introducing parallel services.

## Work items

### 1. Pin the accessible metadata

Resolve the dataset revision and actual metadata filenames through the Hugging Face API, record hashes/licence, and stream to a temporary download before atomic completion. Do not fetch image URLs. Keep only row provenance IDs, widths and frame coordinates; discard captions, character and dialogue content. Record source and retained counts in an import report. Ship derived geometry JSON and its provenance manifest, not a runtime dependence on datasets-server.

### 2. Split and normalize honestly

Split at `meta.width1`, translate the second half’s x coordinates, reject nonfinite/degenerate/out-of-width boxes and affected halves containing split-crossing frames. Reject likely nested spreads when half-width divided by frame-envelope height exceeds 1.0; count each exclusion reason. For each remaining half, use the retained boxes’ content envelope as the normalization basis, then fit it inside the B5 page’s default inset. This preserves relative boxes while deliberately losing unknown original margins. Do not label it original page normalization.

### 3. Produce deterministic templates

Retain 1–8 frames, preserve the dataset’s retained reading order and validate it against a conservative RTL row heuristic; ambiguous cases are excluded or explicitly tagged for manual review, not silently reordered. Deduplicate by panel count and normalized coordinate rounding at 0.01, retaining provenance for all duplicates. Compute area rank, ratio, row pattern, emphasis index and estimated text capacity. Import flags default to border=true/bleed=false because bboxes cannot establish them. Generate the textual rhythm description from geometry; a one-time LLM label is unnecessary for functional selection.

### 4. Make the library inspectable

Expose count/ratio/order filters and thumbnail previews drawn from geometry alone. The user can select any template manually and edit it later. If import yields no acceptable layouts, report that failure and keep existing manual pages usable; phase 10 adds the automatic fallback.

## Request, response and stored shapes

```text
LayoutTemplate {id, version, source:{dataset,revision,row,half},
  normalization:"frame-envelope", panels:[{order,polygon,area_rank,ratio}],
  features:{count,rows,emphasis_index,text_capacity}, description}
GET /comic-layouts?panel_count=4 → {items,manifest_hash,import_counts}
```

IDs are hashes of canonical normalized geometry and ordering, independent of download row order.

## Checks

### Automated

Synthetic spread rows cover y2>1000, crossing frames, width1 representing a spread, empty halves, NaN, duplicate layouts and ambiguous order. Assert no caption/image URL is included in derived output and normalization stays within bounds. Rerunning import on the same pinned fixture is byte-stable.

### Live in the app

Use the scratch app and agent-authored data under the overview’s verification contract. Open Comics → Layout library, filter 3/4/5 panels, inspect geometry thumbnails and provenance, choose a layout for a scratch page and save/reopen it. Confirm the page uses metadata-only geometry and no source-image network request. Record real retained counts after the pinned import.

## Exit criteria

A reproducible nonempty layout library is browsable and manually applicable. Its geometry assumptions, dropped rows and provenance are explicit.

## Risks

Bounding boxes omit margins and irregular borders. Conservative rejection can shrink the library; the following phase’s fallback covers unsupported counts. Do not repeat the brief’s incorrect 1000-pixel assumption.

## Outcome (2026-09-27)

### As built

| Item | What it is |
| --- | --- |
| Pin | `tools/fetch_comic_layouts.py`: `jianzongwu/MangaZero` at `f76afc50889006362bdbdb13cf43bf7eec54082e`, `annotations.json` (411,925,023 bytes, sha256 `e4350132…94eef`, its LFS oid). The tool checks size, hash and the card's `license: mit` against the Hub API, streams to `<data_dir>/cache/mangazero/<rev>/annotations.json.part`, verifies, renames; `--source` imports a local copy, hash-checked. No image URL is fetched |
| Row shape | A row is two source pages joined: `meta.width1` / `width2`, `url1` / `url2`, `frames[].bbox` `[x1, y1, x2, y2]`, the right-hand page's frames listed first. 477 rows carry only one width while their boxes still span two pages; they cannot be split and are rejected (`missing_width`). Page heights run from about 1000 to over 1900 px |
| Import | `comic/layouts.py`: split at `width1` (a box up to 2% of the narrower page past the split is clipped), per-half rejection with counted reasons, overlaps up to 2% of the smaller frame split at their middle, same-side edges within 1.5% of the envelope snapped to one line, `order_check` (RTL rows; column reading tagged `review`; a contradiction rejected), `frame-envelope` fit into `PANEL_BOX` (uniform scale, centred), a 1%-of-width minimum gutter, frames under 4% of the page rejected, dedup on geometry at 0.01, id `mz-` + sha256 of that key |
| Assets | `assets/comic/layouts/layouts.json` (7.3 MB: per template id, row, half, boxes in 1/10000 of the page, order verdict, duplicates), `manifest.json` (pin, rules, counts, `layouts_sha256`), `LICENSE-MangaZero.txt`. Features and descriptions are derived at load by the same functions, not stored: the full expanded form measured 50 MB |
| Template | `GET /comic-layouts` returns LayoutTemplate: `source {dataset, revision, row, half}`, `duplicates`, `normalization: frame-envelope`, `border: true`, `bleed: false`, panels `{order, polygon, area_rank, area, ratio, text_capacity}`, features `{count, rows, emphasis_index, main, main_shape, text_capacity, order}`, description |
| API | `GET /comic-layouts?panel_count&main_shape&order&offset&limit` → `{items, total, manifest_hash, import_counts, source}`; `GET /comic-layouts/{id}`. No library: an empty answer with an empty hash |
| Order | Browse order (`browse_order`): panel count, then one template per family (rows pattern and largest panel) in turn, the most seen family first |
| Page | `Page.layout_id` (optional; no schema bump, old documents load as `null`): the template the frames were last set from |
| Frontend | Comics → Layouts (filters, thumbnails drawn from geometry, import report, Show more); the editor's ▦ opens the same picker in the inspector, preset to the page's panel count. `doc.applyLayout` keeps panel ids and reading order, adds or drops trailing empty panels, carries balloons with their panel (inside the frame when they fit); `panelsBeyond` disables layouts that would drop a panel holding content (a written line, prompt, render, scene, cast or camera) |

### Counts of the pinned import

| | |
| --- | --- |
| Rows, halves | 32,715 rows, 65,430 halves |
| Retained halves | 40,931 |
| Dropped | overlap 19,242 · crossing 1,674 · too_many 1,665 · missing_width 954 · spread 759 · order 100 · empty 91 · small 12 · out_of_width 2 · nonfinite 0 · degenerate 0 |
| Templates | 37,472 (1: 37, 2: 1,765, 3: 4,035, 4: 7,197, 5: 9,516, 6: 8,145, 7: 4,666, 8: 2,111); 60 tagged `review` |
| Rerun | Byte-identical on the pinned file (rerun into a second directory, compared byte for byte); about 8 s for the whole import |
| Superseded | Phase 10 squares every outline to the inset (import version 2) and widens the gutters to 34 px in a tier and 68 px between tiers (version 3): 34,853 templates from 40,912 halves; see [phase 10's outcome](10-layout-geometry.md#outcome-2026-09-27) |

Overlap is the dominant loss: about a third of the halves have boxes overlapping by more than 2%,
mostly slanted borders whose bounding boxes collide. Dedup at 0.01 merges little (the pages are
drawn by hand); 0.01 is kept as specified.

### Measured in the app

Backend on 8765 with an empty scratch data dir, the running Vite on 5173, driven over CDP. Comics
→ Layouts, final library: Panels 3 → 4,035, 4 → 7,197, 5 → 9,516; Largest panel Wide → 5,197,
Square → 3,429; Reading order and Show more (96 cards) fired; the nine "Pages left out" reasons
list the manifest's counts. In a scratch episode, ▦ opened the picker in the inspector; a 4-panel
card applied `mz-001a5e395be2`: four frames in the template's order, the note "Undo takes it
back", and Undo removed the layout line. Applied again, saved, reloaded: `layout_id`, all four
polygons equal to the template's, the panel 1 balloon inside panel 1's new frame. The only hosts
requested were `localhost:5173` and `127.0.0.1:8765`. After the re-import below, that id reads
"· not in the library"; the picker opened preset to 4 panels, `mz-00dec08f47c9` applied and saved
at rev 4, reopened with its id. With a written line in panel 4, 1-panel cards were disabled with
"1 written line past panel 1" and 4-panel cards stayed enabled. At 400 px nothing scrolls sideways.
After review round 1 the block covers any content: with only a prompt in panel 3 of 4, every
1- and 2-panel card was disabled ("1 panel with content past panel 2") and 3-panel cards enabled;
Undo left the stored episode at rev 4 with the prompt empty. Round 2 widened the block to any
change since the panel was added (an unwritten line, a crop), and rejected both halves a box off
the page reaches across the split: one more half of the real data went (40,932 → 40,931 retained,
the same 37,472 templates, one fewer duplicate).

Found and fixed during the run, after the user asked whether the misaligned layout was intended:
the boxes kept the annotators' hand-drawn jitter, so edges meant to line up missed by a few pixels,
and some frames touched with no gutter. Edge snapping and the minimum gutter were added and the
library re-imported (38,006 → 37,472 templates, since near-copies now coincide); a library-wide
check finds no facing pair under the gutter. Under plain "most seen first", the first page of
results was near-identical equal-row stacks; the family round-robin replaced it.

Tests: `test_comic_layouts.py` 25 (split, envelope bounds, valid pages, each rejection counted,
noise split, edge snap, gutters, column reading tagged, duplicates with row-order-free ids,
features, no caption or URL in the assets and byte-stable rewrites, an empty import writes
nothing, the API's filters and paging, no library, `layout_id` saved and read, the shipped library
against its manifest); `doc.test.ts` 2. Gate: backend 472 passed, frontend `npm test` 43 passed,
`tsc -b` clean, oxlint no new warnings, ruff clean on the changed files.

### Deliberate cuts

- No server-side preview endpoint: thumbnails are drawn from the template's polygons, and the
  editor's existing draft preview renders a chosen layout on the page.
- Balloons keep their size when their panel shrinks; phase 19 places them.
- Editing frames after applying a layout keeps `layout_id` (the line reads "· frames edited");
  nothing re-links a page to the library.
- The page's own frame margins are the default inset for every template; per-template margins,
  bleed and borders wait for phase 10's editing.
