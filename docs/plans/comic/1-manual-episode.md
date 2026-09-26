# Phase 1 — Manual episode to PNG

Goal: create a manual episode in Comics, render one panel on each page, edit a Korean line and SFX, save, reopen and export a finished PNG page.

Prerequisite: implemented studio phases 1–11. The [overview](0-overview.md) defines shared persistence, privacy and verification contracts.

## Decisions this phase rests on

Manual vertical slice first; episode default 4 pages, maximum 16; one generation per panel; RTL B5 ratio; Comics separate from Gallery; react-konva; SVG lettering, vector bubbles and SFX from the start.

## Verified facts (2026-09-27)

- [Store](../../../backend/studio/jobs/store.py) and [queue](../../../backend/studio/jobs/queue.py) save inline step outputs as Artifacts attached to the outer Job. Filter by Job ownership, not Artifact pipeline.
- [RunContext](../../../backend/studio/pipelines/base.py) provides `step` and `with_store`; the recipe contract lives in [recipes/base.py](../../../backend/studio/recipes/base.py).
- [react-konva 19.3.0](https://registry.npmjs.org/react-konva/19.3.0) requires React ^19.3.0; the current frontend specifies ^19.2.8. [resvg_py 0.5.0](https://pypi.org/project/resvg_py/) provides a Windows renderer wheel. Neither integration has been run here.

## Scope

In: Episode persistence, simple comic screen, one fixed rectangular panel per page, manual prompts, one bubble and one SFX, one font, PNG download.

Out: Layout selection, LLM calls, multiple candidates, full transform editor and advanced lettering. Those controls appear in later phases, not as broken placeholders.

## Repository changes

```text
backend/studio/comic/models.py       document schemas
backend/studio/comic/service.py      revision-safe episode operations
backend/studio/comic/render.py       SVG and page composition
backend/studio/jobs/store.py         Episode table and gallery queries
backend/studio/api/comic.py          router, included by api/app.py
backend/studio/recipes/comic.py      comic.render and comic.import
backend/studio/server.py             dependencies and registration
frontend/src/Comics.tsx              list and manual episode form
frontend/src/comic/PageCanvas.tsx    fixed panel SVG canvas
frontend/src/App.tsx                 Comics navigation
frontend/package.json, lockfile      React/react-konva/konva
assets/comic/fonts/                  font and OFL notice
requirements.txt                    resvg_py
backend/tests/test_comic.py          focused store/render checks
```

Paths below existing directories are additions unless described as changes. Reuse the preceding phase’s modules rather than introducing parallel services.

## Work items

### 1. Persist a minimal complete document

Add the Episode table without rebuilding existing tables. Create 1–16 pages, default 4, each with a stable page/panel UUID and fixed inset rectangle. Provide list/create/get/update/delete; deleting an episode removes ownership links, never shared Artifacts. Keep orphan cleanup out. Create empty valid pages, then let the user render them individually.

### 2. Queue one manual render

Register `comic.render`; validate episode revision and selected panel before submission. Validate concrete child requests with `recipes.base.check_step`, using its `planned` source placeholders when an earlier step will create an input. Use existing `t2i.anima` through `ctx.step`, batch 1, engine 2, 1 MP, 30 steps. Save source Artifact IDs and concrete seed. Persist job linkage before work and use input-hash checks on completion. Recipes return an empty output list after saving child Artifacts, preventing duplicate outer outputs. Register `comic.import` for comic-owned image imports; do not route them through ordinary Gallery uploads. The default final candidate count becomes 2 in phase 13; this slice exposes one only.

### 3. Keep discovery separate

Centralize the outer Job `comic.%` exclusion and apply it to Gallery listing/count/search/tag-backfill discovery and newest-per-LoRA preview queries. Preserve direct ID lookup for comic documents. Provide episode-scoped asset listing; reject image IDs outside an episode unless explicitly imported. Do not accidentally exclude ordinary image jobs with similarly named step pipelines.

### 4. Draw and export the same page

Bundle pinned Noto Sans KR and its OFL notice. Canonical SVG contains panel clipping, an ellipse bubble, explicit Korean text lines and bold outlined/rotated SFX. Escape XML and reject external SVG resources. Embed the same font bytes for preview and supply them to resvg. Konva displays the SVG as an image with selectable document objects; JSON and SVG remain vector sources, with no stored lettering PNG. Backend exports 1702×2400 PNG. Start with manual line breaks; phase 3 supplies eojeol wrapping. Update React/react-dom together for the peer requirement and verify the lockfile.

### 5. Finish the actual UI path

Add title/page count, page list, panel prompt, Render, line/SFX fields, Save and Export PNG. Show progress/cancel using existing job state. Support keyboard form editing. Font readiness must precede preview capture and export comparison.

## Request, response and stored shapes

```json
POST /comics
{"title":"Scratch episode","page_count":4}

POST /comics/{id}/runs
{"expected_revision":1,"request_id":"uuid","stage":"render","panel_ids":["uuid"]}

202 {"run_id":"uuid","job_id":12,"revision":2}
```

`PATCH /comics/{id}` accepts `{expected_revision, pages, title?}` with complete schema validation. Return the canonical document and new revision. `POST /comics/{id}/exports` accepts `{expected_revision, format:"png", page_ids:[...]}` and returns managed export IDs. Partial blank pages may be saved; exporting an unfinished page returns a named validation error.

## Checks

### Automated

Test create/reopen, limits 0/17, stale revision 409, duplicate run UUID, stale completion and Gallery exclusion with a synthetic outer comic job whose Artifact pipeline is `t2i.anima`. Render a synthetic coloured panel with Korean text; assert output size, clipping and no external SVG fetch. Run frontend type/lint checks and a focused page-document test.

### Live in the app

Use the scratch app and agent-authored data under the overview’s verification contract. Click Comics → New, keep 4 pages, enter an agent-written café scene, render page 1, edit a Korean line and an outlined SFX, Save, reload and Export PNG. Inspect the page and compare browser/export text bounds within one output pixel after scale normalization. Render the remaining simple pages and verify all are reopenable. Switch to Gallery and confirm comic images are absent. Record per-panel elapsed time and peak memory; do not extrapolate a promised episode duration.

## Exit criteria

A manual multi-page episode survives restart and produces readable, correctly sized PNGs through the frontend. Comic assets do not leak into Gallery. No LLM or new GPU model is necessary.

## Risks

The font renderer and browser can disagree; fix explicit line positioning/font loading before accepting the slice. A four-page smoke check costs real generation time, so estimate first and use one panel per page. Store and queue changes touch existing Gallery behaviour and need the focused ownership regression check.

## Outcome (2026-09-27)

### As built

| Item | What it is |
| --- | --- |
| Ownership | An episode's images are the artifacts of jobs named `comic.*` whose request carries its `episode_id`. Episode ids are UUIDs, so a deleted episode's jobs never pass to a new one. `store.NOT_COMIC` (outer job pipeline, never the artifact's) filters Gallery listing and search, the tag backfill's batch and count, and the per-LoRA preview |
| Server-owned fields | `image_id` and `seed` on a panel are set only by a render's completion or an import; PATCH keeps the stored values whatever the client sends. The frontend's `rebase` joins a finished render into an unsaved draft, and reports a conflict when anything a client edits changed on the server |
| Revision | Every document or stage write adds one (create 1, save, run start, render completion). An export's manifest entry does not |
| `comic.import` | The job name an imported file is stored under (`queue.upload(pipeline=…)`), not a registered pipeline: a file upload cannot be submitted through `/jobs` |
| Stage view | Stored `running` is read against its job at GET (`failed`/`cancelled` with the job's error); `review` becomes `stale` when the panel's input hash changed |
| Fonts | Noto Sans KR Regular and Bold from `notofonts/noto-cjk@165c01b4` `Sans/SubsetOTF/KR`, OFL; hashes in `assets/comic/fonts/manifest.json`, checked by a test. The preview SVG embeds subsets (fontTools, about 0.1 s warm per weight) |
| Text layout | Every character has its own x from the font's advances (`render._text`). With `text-anchor="middle"` Chrome drew a 12-character line 3 px wider than resvg at 38 px; `text-rendering="geometricPrecision"` did not change that |

### Measured in the app

Scratch data dir `artifacts/live-comic1` (model folders as junctions, empty `loras`, own env
file); prompts written by the agent.

| Item | Value |
| --- | --- |
| Panel render, 848 × 1232, 30 steps | 146 s cold (load and first compile at this shape), 61 s after a backend restart, then 30 s and 28 s warm |
| Peak VRAM, whole card, during renders | 8968 MiB of 10240 |
| Backend working set after four renders (current, not a peak) | 3.7 GiB |
| Page PNG export | 1702 × 2400; four pages in 8.0 s |
| Browser vs export, dialogue ink bounds at 1702 × 2400 | Within 1 px on every edge at thresholds 64, 128 and 200; ink centroid within 0.5 px |

Flow in Chrome: Comics → New ("Café scratch episode", 4 pages) → page 1 prompt → Render; the
line `어서 오세요!` / `오늘의 커피 드릴까요?` and the SFX `딸랑` typed while it ran and kept, unsaved,
when the image landed → Save (rev 5) → reload → reopened with both → Export PNG. Pages 2–4
rendered from the queue, reopened after a reload and a backend restart. Gallery empty throughout.
A render cancelled at 13 % shows Cancelled; a synthetic PNG through "Image file" became page 2's
art as `comic.import`.
