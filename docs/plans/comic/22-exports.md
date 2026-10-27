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

## Outcome (2026-10-27)

Implemented in `backend/studio/comic/export.py`, with schemas in `models.py`, routes in `api/comic.py`, and the editor's `ExportPanel.tsx` plus `exports.ts`. Every export, PNG included, now runs through one path: preflight, snapshot, a background writer, then an atomic rename. The pre-phase-22 synchronous PNG route is gone.

- **Frozen revision (work item 1).** `preflight` reads the stored episode.
  - It blocks on: an unfinished panel or line, which is the rule the PNG export already used; a colour match, unifying pass or upscale that is not final; and an image file a page draws that is missing on disk. Missing art stays blocking, with no blank-panel override.
  - It flags for attention: a panel image made for an earlier prompt or setting; a run's attention messages; balloons placed for an earlier version of the page; per-line placement flags such as "its balloon has no tail"; and staging messages. These export only with `override_attention`, and the list is written into the manifest (`overrides`).
  - `snapshot` freezes the drawn pages, the image bytes' hashes and the revision. `run` writes in `asyncio.to_thread`, drawing one page bitmap at a time. PDF parts are spilled to disk, and img2pdf embeds their PNG streams without decoding them.
  - Cancel sets an event checked between pages. `discard` then removes only `.<export_id>.tmp`, after `confined()` checks the absolute path is under `data/comics/<episode>/`.
  - `recover` runs at startup: it marks an export cut off by a restart as failed and removes its temporary folder.
- **Formats (work item 2).**
  - PNG is `render.page_png`, unchanged and byte-identical.
  - PDF: img2pdf 0.6.3 at a fixed 300 DPI (408.48 × 576 pt for 1702 × 2400), then pypdf 6.19.0 sets `/ViewerPreferences /Direction /R2L`, `/Title` and decimal page labels 1..N.
  - CBZ: `0001.png`… then `ComicInfo.xml` with `Manga=YesAndRightToLeft`, `LanguageISO=ko` and the page list. Entries carry a fixed 1980-01-01 timestamp, so the same document gives the same bytes.
  - Layered ZIP:
    - `assets/<sha256>.png`, deduplicated by content;
    - `pages/NNNN.json` (the page document) and `pages/NNNN.svg`, whose images point to `../assets/` and whose `@font-face` points to `../fonts/`;
    - `fonts/` with the fonts used, their OFL texts and the font manifest;
    - `episode.json`, holding the settings, the script, the asset table, the stage state current at export and the rollback `layers` (`export.history`: per panel, every candidate and output of its render runs and every colour match, unifying pass, upscale and mirrored copy recorded for it, current or stale);
    - `manifest.json`, written last.

    `render.page_svg` gained `href` and `font_src` hooks. Their defaults reproduce the old data-URI SVG exactly.
- **Downloads (work item 3).**
  - Exports live under `data/comics/<episode>/<export_id>/`, never in Artifacts or `Output.file`; a test asserts the queue is never called.
  - The episode's stage metadata keeps one entry per export: format, status, page ids, page hashes, files (relative path, name, sha256, bytes), the revision and `document_hash`, overrides, bytes, error and created time.
  - `GET …/download?file=k` serves a ready file with its MIME type and download name, after the confinement check.
  - A repeated `request_id` returns its own export. An identical ready export (same format, pages, overrides and page hashes) is reused. A stale `expected_revision` gives 409.
  - Multi-page PNG lists per-page files.
- **Reimport (work item 4).** `POST /comics/import` takes the ZIP as multipart.
  - `read_package` enforces 2 GB, 4096 entries and 8 GB expanded. It rejects absolute paths, drive letters, `..`, symlinks, duplicate names, unlisted or missing entries, wrong hashes or sizes, an unsupported `schema_version` or format, a wrong asset kind or dimensions, and any SVG that holds a DOCTYPE, entity, script, foreign object or style-sheet instruction, or loads anything outside the archive. The SVG is parsed: every `href`/`src` and every CSS value (style sheets and attributes) must name a packaged file, and CSS that fetches without `url()` (`@import`, `image-set()`, escapes) is refused. Text a balloon draws is not read as a reference.
  - The stage state is checked whole against `models.LayeredState`, the shape the app writes each record in. `export.rehearse` then does the import in memory under the package's own ids: composed, viewed and packaged as the stored episode will be. All of this happens before anything is stored.
  - Assets are uploaded as comic-owned Artifacts (`comic.import`, untagged), and every image id in the documents and state is remapped. Page, panel, line and scene UUIDs are kept. Stage results current at export are adopted by recomputing their plan hashes, so they read current in the new store. A failure once storing began takes back what it stored: the import's jobs, their images and the files.
  - Runs are not imported, so nothing auto-resumes. The rollback layers are kept in the episode's stage state (`layers`), so exporting the imported episode packages them again.

### Decisions made while implementing

- A layered package always holds every page; a page subset gives 422. The editor shows the size estimate for layered only, since only layered carries history.
- The colour reference was the scene's first accepted render. Renders are not imported, so the import pins that panel as the reference and says so in a warning. A second warning counts the earlier images (candidates and earlier passes) that came along for rolling back.
- Export entries recorded by the old app (one per page, PNG) are normalised on read. They still list, download and go stale.
- The toolbar's quick Export PNG never overrides attention. Only the export panel's checkbox does, and the flags it overrides are recorded.

### Live check in the app

- **Setup.** Backend on 8765, Vite on 5173, headless Chrome driven over CDP with DOM events only. Scratch data was in `artifacts/phase22/data`. The episode "Phase 22 export check" was written by the agent: 2 pages, one Korean line each. It was rendered by Anima and finished through the app's API (accepted, colour matched, unified, balloons placed).
- **Baseline.** Before switching to this branch, the pre-phase-22 app (main at 9d3062b, in a worktree) exported both pages as baseline PNGs.
- **PNG.** With the override ticked (both balloons have no tail, because the lines name no speaker), PNG for both pages downloaded as two 1702 × 2400 files. Both are byte-identical to the baselines.
- **PDF.** 2 pages, each 408.48 × 576 pt holding a 1702 × 2400 image with the same pixels as that page's PNG. `/Direction /R2L`, title "Phase 22 export check", labels 1 and 2.
- **CBZ.** `0001.png`, `0002.png`, `ComicInfo.xml` (`Manga=YesAndRightToLeft`). Both pages have the same pixels as the PNGs.
- **Layered.** 16 entries: 7 assets (each panel's raw render and face-detail layer, panel 2's colour match, both unify passes), 2 page JSON, 2 SVG, the font, its OFL text, the font manifest, `episode.json`, then `manifest.json`. Every listed hash matches. No local path appears anywhere. All 4 SVG references resolve inside the archive. The estimate read about 10.3 MB; the file was 9.4 MB.
- **SVG.** Opened from the extracted folder in Chrome, both pages drew their art with Noto Sans KR loaded from `../fonts/`. They match the PNG except for antialiasing: under 0.08 % of pixels differ by more than 32 levels.
- **Staleness.** Ticking Use original on panel 1 and saving marked Layered, CBZ, PDF, the new PNG and the old page 1 PNG stale. The old page 2 PNG stayed current. Unticking and saving made them all current again.
- **Import.** After a restart on an empty `data2`, Import layered package (the file set over CDP) created the episode at rev 1. It warned that the colour reference is now pinned and that 4 candidate images came along. It opened with its art, detections and balloons.
- **Edit after import.** Editing line 1 made the placement read stale. Place balloons cleared it, and page 1 exported again at 1702 × 2400. The only change from the original is the balloon with the new text.

![PNG pages, layered SVGs in Chrome, the PDF in Chrome's two-page view, and the edited line after import](assets/phase22/exports.png)

Reader RTL support: Chrome's PDF viewer showed the title, labels and order. Its two-page view puts page 1 on the left: it does not apply `/R2L`, although the file sets it. No CBZ reader is installed on this machine, so ComicInfo's RTL flag is verified in the file only.

### Review round 1 (2026-10-28)

- A malformed stage record (a page's placement without `placements`) passed the checks; its assets were uploaded and the import then failed with a 500, leaving the jobs and files behind. The stage state is now checked against `LayeredState` and rehearsed before anything is stored, and a later failure takes back what was stored. The other stage sections (colour, unify, upscale, mirror, sizes, detections, colour references, script) are typed the same way.
- An imported episode's rollback layers were counted for a warning but not kept, so its reexport carried none. They are now kept in the stage state.
- Only current stage results and the current run's candidates reached the package. A stale upscale (turned off again) was lost, and so were stale colour matches and unifying passes and earlier render runs' images. `export.history` now packages all of them as layers.
- `@import "…"` in a packaged SVG's style sheet was accepted. The scan is now done on the parsed SVG. It also refuses `image-set()`, CSS escapes and style-sheet instructions, and it no longer reads balloon text as a reference.

### Automated checks

`backend/tests/test_comic_export.py` has 12 tests:

- every format's order, dimensions, RTL metadata, labels, fonts and hashes;
- no queue and no MP4 path;
- a layered round trip into an empty store, comparing canonical documents after remapping, byte-equal PNG pages and the same rollback layers in the package the imported episode exports;
- an upscale turned off again (stale, named by no detection) kept as a rollback layer, through an import and a reexport;
- an imported episode taking an edit and exporting again;
- import refusing traversal, a drive letter, an absolute path, a symlink, duplicates, unlisted entries, a wrong hash, schema 2, a wrong format, an outside SVG resource (an `href`, a quoted or bare `@import`, `image-set()`, an escaped `url(` and a style-sheet instruction), malformed stage records, wrong dimensions, a non-zip, and the entry, expanded-size and archive-size limits, with nothing stored; and a failure after the images are stored taking them back (no job, artifact or file left);
- request repeat, reuse, stale revision, the layered subset refusal and a reproducible CBZ;
- an active-image change staling every format;
- attention needing an override, which is recorded, and blocking reasons that are never overridden;
- a cancel removing only its folder, and a discard refusing an escape;
- recovery after a restart;
- generated balloon art and placements staying current through a round trip.

The existing comic tests use the new export flow. The frontend build, oxlint and `node --test` pass.
