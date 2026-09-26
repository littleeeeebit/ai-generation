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
