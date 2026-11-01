---
scope: project
severity: preference
triggers: []
slots: []
sources: []
links: []
---

# assets/ — shipped comic data, every file pinned by hash

## What it is for

Data the comic pipeline needs at run time and that is committed rather than fetched. Everything
lives under `assets/comic/`, in four folders:

| Folder | Holds | Read by |
| --- | --- | --- |
| `fonts/` | Four OFL Korean fonts, their licences and `manifest.json` (family, file, sha256, upstream source and commit per font) | `backend/studio/comic/lettering.py:37` (`FONTS_DIR`), loaded once at `backend/studio/comic/lettering.py:62-64` |
| `layouts/` | The MangaZero-derived page layout library: `layouts.json`, `manifest.json`, `LICENSE-MangaZero.txt` | `backend/studio/comic/layouts.py:52` (`LAYOUTS_DIR`), `Library` at `backend/studio/comic/layouts.py:431-441`, cached at `backend/studio/comic/layouts.py:456-458` |
| `choice/` | `corpus-v1.json`, 200 frozen page questions for the Jev-versus-Mica layout Choice comparison (comic phase 12) | `backend/studio/comic/choice.py:259` (`CORPUS_DIR`) |
| `pose/` | `corpus-v1.json`, agent-written prompts for the anime pose benchmark (comic phase 15) | `backend/studio/comic/pose_benchmark.py:80` (`PROMPTS_DIR`) |

## Entry points

None of its own; it is data. The loaders above are the entry points. The emotion-to-font map that
decides which font draws which balloon is `backend/studio/comic/lettering.py:39-45` (normal and
narration Noto Sans KR, shout Black Han Sans, thought Gaegu, whisper Gowun Dodum).

## What depends on it, and what it depends on

- Lettering, the page SVG and exports read the fonts: `backend/studio/comic/render.py:41` subsets
  them into the SVG, `backend/studio/comic/render.py:65` picks the format, and the layered export
  packs each font with its manifest hash at `backend/studio/comic/export.py:538`.
- The run-to-end preflight blocks a run when a font file is missing
  (`backend/studio/comic/runner.py:405-412`).
- The layout library's manifest hash enters each Choice question's input hash
  (`backend/studio/comic/choice.py:117-120`, used at `backend/studio/comic/service.py:3361`), so a
  changed library invalidates earlier layout answers.
- The frontend mirrors the font ids by hand in `frontend/src/comic/doc.ts:17`.
- Writers: `tools/fetch_comic_layouts.py:10` writes `layouts/`; `tools/build_choice_corpus.py:3`
  writes `choice/corpus-v1.json`. No tool writes `fonts/` or `pose/`; they were placed by hand and
  are pinned.

## What trips a newcomer

- Every file is pinned by sha256, so editing one breaks a check rather than changing behaviour:
  fonts are verified against their manifest by `backend/tests/test_comic.py:377`; the Choice corpus
  against `CORPORA` at `backend/studio/comic/choice.py:263` (refused at
  `backend/studio/comic/choice.py:282-283`); the pose corpus against `PROMPTS` at
  `backend/studio/comic/pose_benchmark.py:81` (refused at
  `backend/studio/comic/pose_benchmark.py:178-179`). A rebuilt corpus needs its new hash written
  into the code.
- Line endings must never be converted, or every hash changes on checkout: `.gitattributes:1-8`
  marks all four folders `-text`.
- A missing layout library is not an error: `Library` falls back to an empty record list
  (`backend/studio/comic/layouts.py:437-439`), so a broken import shows up as "no templates", not
  as an exception.
- Paths derive from `REPO_ROOT` (`backend/studio/settings.py:20`), not from `STUDIO_DATA_DIR`:
  assets are part of the checkout, while models and outputs live in the data directory.
- The page size the layouts are normalised to (1702 × 2400) is `backend/studio/comic/lettering.py:36`,
  repeated in `frontend/src/comic/doc.ts:3-4`; the layout import rules carry a `VERSION`
  (`backend/studio/comic/layouts.py:53`) whose change re-derives every template.
