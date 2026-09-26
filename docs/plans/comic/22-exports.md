# Phase 22 — Layered, PDF and CBZ export

Goal: export a complete episode as individual PNGs, a portable layered package, PDF and CBZ with consistent reading order.

Prerequisite: [Phase 21](21-panel-upscale.md). The [overview](0-overview.md) defines shared persistence, privacy and verification contracts.

## Decisions this phase rests on

PNG per page; layered page-document JSON plus panels; PDF/CBZ; RTL metadata; 2400-pixel page height; no webtoon strip.

## Verified facts (2026-09-27)

- [queue.py](../../../backend/studio/jobs/queue.py) treats `Output.file` as house MP4, so PDF/ZIP files must not use that output path.
- [img2pdf 0.6.3](https://pypi.org/project/img2pdf/) can embed raster pages in PDF. Python’s [zipfile](https://docs.python.org/3/library/zipfile.html) supplies CBZ/layered archives; [pypdf 6.19.0 viewer preferences](https://pypdf.readthedocs.io/en/stable/user/viewer-preferences.html) documents `create_viewer_preferences()` and direction `/R2L`. Pin that release and verify compatibility with the environment during implementation.

## Scope

In: Atomic export manifests/downloads, all four formats, portable assets/fonts/licences, layered reimport and reading-order metadata.

Out: PDF/ZIP as video Artifacts, physical print imposition/trim specifications, reverse ordering twice, webtoon strips.

## Repository changes

```text
backend/studio/comic/export.py       PNG/SVG/package/PDF/CBZ writers
backend/studio/comic/models.py       export and import schemas
backend/studio/api/comic.py          export/download/import endpoints
frontend/src/comic/ExportPanel.tsx  format/progress/download/import
requirements.txt                    img2pdf and pypdf pins
backend/tests/test_comic_export.py
```

Paths below existing directories are additions unless described as changes. Reuse the preceding phase’s modules rather than introducing parallel services.

## Work items

### 1. Export a frozen accepted revision

Preflight all pages for missing/stale active image IDs, unresolved text overflow and incomplete required stages. Allow explicit override of nonblocking attention flags such as tail-less offscreen speech, recording it in the manifest; do not export missing panels as blank without intent. Snapshot the document/revision and hash every referenced file. Run CPU export outside the event loop, at most one page bitmap at a time. Cancellation removes only that export’s temporary directory after verifying its absolute path stays under the export root.

### 2. Write every format

PNG uses the canonical page compositor at 1702×2400. Layered ZIP contains manifest.json, episode.json, pages/0001.json and .svg, assets/<hash>.png, fonts and OFL notices; include active art plus referenced candidate/pre-post layers needed to edit or roll back. Deduplicate content by hash and never write absolute local paths. SVG uses relative packaged image/font references. PDF embeds PNG pages in reading sequence, sets `/ViewerPreferences /Direction /R2L`, title and page labels. Use a consistent 300-DPI page box derived from output pixels; B5 here is the chosen aspect ratio, not a print-size certification. CBZ contains zero-padded PNGs and ComicInfo.xml with `Manga=YesAndRightToLeft`; page sequence stays 1..N.

### 3. Store downloads separately from image Artifacts

Use managed export IDs and an episode export manifest with format, relative path, revision/hash, bytes, created time and state. Write files to a task-owned temporary location and rename atomically after success. Serve through `/comics/{id}/exports/{export_id}/download` with validated root confinement and correct MIME/filename. Repeated identical export requests can reuse a ready manifest; changed revisions produce new exports. Do not route PDF/ZIP through `Output.file`.

### 4. Prove portability with reimport

Layered import is a deliberate user action into a new episode. Enforce archive size/count/uncompressed-byte bounds (2 GB, 4096 entries, 8 GB expanded), reject absolute paths, drive letters, `..`, symlinks, duplicate names and external SVG resources. Validate schema version, hashes and image dimensions before committing; import asset copies through comic ownership, remap artifact IDs, preserve stable document UUIDs and disable run-state auto-resume. Unsupported schema versions give an explicit error, never guessed migration.

## Request, response and stored shapes

```text
POST /comics/{id}/exports
 {expected_revision,request_id,format:"png"|"layered"|"pdf"|"cbz",page_ids?}
→ {export_id,status:"running",revision}
GET /comics/{id}/exports/{export_id} → {status,bytes,download_url,error?}
POST /comics/import (multipart layered ZIP) → {episode_id,revision,warnings}
ExportManifest {schema_version,episode_revision,document_hash,format,files:[{path,sha256,bytes}]}
```

For PNG with multiple pages return a manifest of per-page download IDs; CBZ is the explicit archive choice.

## Checks

### Automated

Export a synthetic two-page episode, reopen PNG/PDF/ZIP, verify dimensions, order, RTL metadata, hashes and font assets. Round-trip layered import into an empty temp store and compare canonical page documents after ID remapping. Test traversal/zip bomb limits, wrong hashes, stale revision, cancellation and no MP4 conversion.

### Live in the app

Use the scratch app and agent-authored data under the overview’s verification contract. Export every format from a finished scratch episode, download through the UI, inspect page 1/2 order and Korean rendering in PNG/PDF and a CBZ reader if available. Open layered ZIP contents through the import UI in a second scratch data directory, edit a line and export again. Record reader-specific RTL support; file metadata correctness does not prove every reader obeys it.

## Exit criteria

All chosen formats are downloadable, ordered and reproducible. Layered output can be reopened without original local paths, and the video Artifact contract remains untouched.

## Risks

Layered candidate history can be large; show estimated bytes before exporting and stream files. Reader RTL support varies. Archive validation is required because reimport crosses a file trust boundary.
