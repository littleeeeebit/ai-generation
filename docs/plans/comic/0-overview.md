# Comic — implementation overview

## Goal

Turn a situation sentence and selected character sheets into an editable, multi-page manga
episode in the existing studio. The finished track provides script generation, page layouts,
consistent panel art, Korean lettering and PNG, layered, PDF and CBZ delivery. Colour is the
default; monochrome is available. Reading runs right to left.

Implement the numbered plans in order. Each phase leaves a usable application. Phase 1 finishes
a manual episode all the way to PNG; later phases replace manual steps and add controls.
This overview owns decisions and shared contracts. Algorithms and checks belong in the phase plans.

## Structure

### One comic feature inside the studio

Add Comics beside Gallery. Episodes own script JSON, page documents, stage state and export
manifests. Image Artifacts remain in the studio store, linked through jobs named `comic.*`.
Comics lists those images; ordinary Gallery and related discovery queries exclude them.
Filter on the parent job’s pipeline: a recipe step’s Artifact retains the step’s pipeline name.

Reuse the queue, character sheets, F2 transports, Anima, face detailer, control extraction and
SeedVR2. Comic recipes call registered pipelines through `ctx.step`; pipelines never import
one another. Add small comic modules when needed, registered in `server.py`.

### Stage flow

```text
episode cast slots → portrait candidates → pick / same-seed tag-group edits → character sheets
situation + cast + locations + settings
  → beats [gate] → page split [gate] → panel script [gate]
  → layout [gate]
  → candidates → score → face detail / continuation [render gate]
  → scene colour match → unifying i2i → optional per-panel upscale
  → vector or generated balloon art → placement + SVG lettering [bubbles gate]
  → PNG pages + layered package + PDF + CBZ
```

Continuation belongs to rendering: a dependent panel consumes its predecessor’s selected,
detailed art before colour matching. Render in dependency order. Gates pause for edits.
Run to end skips successful review gates; errors stop the affected dependency chain.
Manual operations remain available.

The cast stage lives above the situation inside the episode editor. Gender counts create up
to eight episode-owned slots; each generates one to eight portraits with the episode renderer
and style layer. Picking and editing use the existing appearance route, queue and tagger.
Four redraw attempts per slot are allowed across candidate picks. Saving makes an ordinary
character sheet with the chosen picture as its first reference, then binds it as a lead in
slot order. Removing a slot before beats acceptance leaves its sheet in Characters. Looks was
removed after the person's comparison-grid judgment. See [the layout](../../../DESIGN.md#comic-cast-stage)
and [verification](../../verification/cast-stage.md). The existing no-lead gate remains.

### Persistent contracts

One `Episode` table holds `id, title, revision, schema_version, script_json, settings_json,
stage_state_json, pages_json, created_at, updated_at`. Document IDs are stable UUIDs, never
array offsets. Pages have reading-order indices. The first page is a left page in this RTL
convention; odd pages end before a turn and subsequent sides alternate. There are no spreads.

Coordinates are normalized to the trim rectangle. Output is 1702 × 2400 pixels
(`round(2400 / 1.41)`); record pixel rounding. Panels store polygons, clipping, border/bleed
flags, script references, render snapshots, candidates, selected and stage image IDs, bubbles
and SFX. Bleed reaches the page edge and clips there. Figures never cross panel frames.
Composite artwork before SVG bubbles and lettering.

Stage state is `pending | running | review | accepted | failed | cancelled | stale`, plus
input hash, job ID, attempt ID and output references. Mutations carry `expected_revision`;
mismatches return 409. Runs carry a client request UUID; repeating it returns the same run.
Commit results only if the recorded input hash is current. Late results remain available
without replacing newer work. Reconcile saved artifacts after interruption; keep external
calls and GPU work outside database transactions.

Text edits invalidate lettering/export and placement when dimensions change. Geometry edits
invalidate only changed render crops and dependents. Cast, location, scene and prompt edits
invalidate affected renders. Candidate changes invalidate continuation descendants and post
stages. Scene-reference changes invalidate that scene’s colour match. Keep old artifacts.

Render snapshots contain final prompts, LoRAs, settings, seeds, sheet content hashes and
source/control IDs. Resolve sheets once per run, then submit concrete requests with
`characters: []` to prevent duplicate tags. Location references are human aids, never Anima
inputs. For LoRA conflicts, explicit requests win, then lead order, then location. Deduplicate
exact names; validate the existing eight-LoRA and three-lead limits before queue submission.

### Implementation and verification rules

Every phase inherits these rules:

- Read source and current wiki rules before implementation. Do not open user records, images,
  prompts, logs, secrets, LoRA metadata or TIPO. Never run or modify ComfyUI.
- Tests use temporary stores and synthetic fixtures. Live checks use a separate scratch data
  directory, agent-authored prompts and agent-generated images. Drive the frontend and record
  clicks, returned states, dimensions, counts and timings. Inspect those generated results.
- Apply design-pass when implementing screens, following `DESIGN.md`. Canvas actions have
  keyboard-accessible inspector equivalents, visible focus and labelled controls.
- Estimate RAM, VRAM, disk and work count first. Defaults must fit RTX 3080 10 GB with headroom,
  64 GB RAM and eight CPU cores. Serialize GPU work and release competing models. Record an
  oversized configuration as not fitting instead of running it.
- Fetch models with pinned manifests into `<data_dir>/models/`, recording commit, filenames,
  hashes and licence. Fonts and layout metadata have separate pinned asset manifests.
- Run focused backend checks and frontend type/lint/tests when applicable; broaden only for
  concrete regression risks. Implementation live checks are required, not already executed
  by this planning task.
- Write UTF-8 without BOM. Atomically export below the configured data directory. Download
  routes accept managed IDs rather than paths.

## Decisions

These are authoritative user choices. Dates and differences from the recommendation are
preserved. The 2026-09-24 rows originated in the studio plan.

### Product and delivery

| Date | Decision | Chosen | Differs from recommendation |
| --- | --- | --- | --- |
| 2026-09-26 | Plan layout | Studio plans in `docs/plans/studio/`, comic plans in `docs/plans/comic/` | No |
| 2026-09-26 | Format | Japanese-style page manga, right-to-left reading | No |
| 2026-09-26 | Unit | A multi-page episode | Yes — recommended a single page |
| 2026-09-26 | Episode length | User-set, default 4 pages, at most 16 | No |
| 2026-09-26 | Page size | B5 ratio (1:1.41), fixed | No |
| 2026-09-26 | Output resolution | 2400 px tall for screens; SeedVR2 per panel as an option, off by default | No |
| 2026-09-26 | Spreads | Later. The page split knows left and right pages, nothing more | No |
| 2026-09-26 | Beyond the frame | Borderless panels and bleed now; figures breaking the frame later | No |
| 2026-09-26 | C9 motion comic | Out of the plan | Yes — recommended a last phase |
| 2026-09-26 | C8 outputs | PNG per page, layered (page document JSON + panels), PDF / CBZ | Drops the webtoon strip |
| 2026-09-26 | Gallery | Comics are separate from the gallery; panels and pages live in the comic screen | Yes — recommended pages in the gallery |
| 2026-09-26 | Storage | An episode table holding the script JSON, stage state and the page documents; panel images are Artifacts hidden from the gallery | No |
| 2026-09-26 | Phase order | Vertical slice: a manual episode end to end first | No |

### Script and review

| Date | Decision | Chosen | Differs from recommendation |
| --- | --- | --- | --- |
| 2026-09-26 | Automation | A review gate after each stage (script → layout → render → bubbles); the user edits and continues. A "run to the end" button skips the gates | No |
| 2026-09-26 | Script input | A situation sentence plus chosen character sheets; the LLM writes everything; the JSON stays editable | No |
| 2026-09-26 | C2 granularity | Three calls: beats → page split → panels. Each is a review gate | No |
| 2026-09-26 | C2 LLM | Gemini by default, the local models selectable (the F2 adapter) | No |
| 2026-09-26 | C2 lines | Written with the script | No |
| 2026-09-26 | Dialogue language | Korean, horizontal, wrapped at word (eojeol) boundaries | No |
| 2026-09-26 | Line limits | At most 40 characters per bubble and 3 bubbles per panel; a script over them is rejected by the schema and regenerated. Both user-changeable | No |
| 2026-09-26 | Cast | Leads from character sheets; extras written by the LLM as fixed tags within the episode | No |

### Layout and editor

| Date | Decision | Chosen | Differs from recommendation |
| --- | --- | --- | --- |
| 2026-09-24 | C3 layout library source | Extract from MangaZero | Partly — recommended hand-made templates to start, MangaZero to extend |
| 2026-09-26 | C3 selection | Deterministic filter, then a typed `Choice`. Jev (hosted) and `sky7350/Mica-v0.1-4B` (local) are compared on the same question set; if their top-1 agreement is ≥ 85 %, Mica is used. The user judges the disagreeing items blind | Adds Mica (user proposal) |
| 2026-09-26 | Editor canvas | react-konva | Yes — recommended native SVG |

### Rendering and consistency

| Date | Decision | Chosen | Differs from recommendation |
| --- | --- | --- | --- |
| 2026-09-24 | C4 panel render | One generation per panel | No |
| 2026-09-26 | C4 candidates | User-set, default 2 per panel, auto-scored by an aesthetic model, the best kept. 1 = no scoring | Yes — recommended 1 with per-panel retry |
| 2026-09-26 | Aesthetic score criteria | Not decided here. A follow-up plan (`n.1`) after the phase that first needs it | — |
| 2026-09-26 | C1 per-panel tools | All four: character sheets, face detailer, pose library by shot, i2i from the previous panel | Adds pose library and previous-panel i2i |
| 2026-09-26 | Pose library source | Poses extracted from generated images and kept with tags (shot, action, head count). The extractor is chosen by measuring recall on anime images first | — |
| 2026-09-26 | Previous-panel i2i | Only where the script marks a panel `continues_from` (same scene, shot size and angle) | No |
| 2026-09-26 | Locations | Location sheets, like character sheets: tags + LoRAs; reference images are for the person, not fed to Anima | Yes — recommended per-scene location tags |
| 2026-09-24 | C5 lighting consistency | Scene tags → colour matching → low-strength i2i unifying pass | Adds step D to the recommendation |
| 2026-09-26 | C5 unifying pass | On by default | Yes — recommended off |
| 2026-09-26 | Colour | Colour by default; monochrome is an option | No |
| 2026-10-29 | Panel renderer | An episode setting: Anima (default) or MOSS Base + CharRef, Picture 1 the panel's first staged character's first reference. On MOSS the pose controls, face detail, previous-panel i2i and unifying pass (all Anima) are skipped and recorded per panel (`docs/plans/moss/3-comic-renderer.md`) | No |
| 2026-11-02 | Lead identity on Anima | SnapRef v1a on 2.9B (through the block map) reads each panel's first two staged leads' first references, stitched; ref guidance off. A tagger identity check drops candidates under 0.6 before the aesthetic score, retrying once at strength + 1 (`24-identity.md`) | No — 2.9B passed the grid's margin, so base v1.0 was not needed |
| 2026-09-26 | Monochrome | `monochrome, greyscale, screentone` added, and every colour tag removed — prompt, expansion and character-sheet tags alike — by a colour-word dictionary match (`blue hair`, `red eyes`, `colorful`, …) | Adds the colour-tag removal |

### Bubbles and lettering

| Date | Decision | Chosen | Differs from recommendation |
| --- | --- | --- | --- |
| 2026-09-24 | C6 speech bubbles | Vector by default, generated-in-image as an option | No |
| 2026-09-26 | C6 bubble shape and place | Shape from the script's emotion field; position by rule (lowest-cost cell avoiding faces and bodies, reading order kept). No model call | Drops the Jev `Choice` for shapes |
| 2026-09-26 | Sound effects | Vector text from the start: a script field, bold font, rotation, outline | Yes — recommended later |
| 2026-09-26 | C7 lettering | SVG, editable; rasterized only on export, by the backend with the same fonts | No |
| 2026-09-26 | Fonts | A few free (OFL) Korean fonts bundled, mapped by emotion | No |
| 2026-09-29 | Reading order against the speaker's side | A phase 19.5 stages each scene's speakers (who stands right), checks renders against it and fixes a reversed one by a visible mirror, a new render or keeping it | No |
| 2026-11-01 | SFX and balloon scale, place and turn | The panel script gives each sound a size class (small, medium, large) and an anchor (a cast key or `action`); the server does the geometry. Text scales with √(panel area / (page area / 5)): sounds at 120 · scale · φ^k (k = −1, 0, 1) clamped to the panel's inscribed box, balloon fits from 38 · scale down to max(24, 24 · scale). Sounds are placed by `bubbles.Field` with the balloons' energy (own weights: faces and balloons avoided, bodies free), turned along the bearing from their anchor within ±45° unless the script turns them; a user-moved sound is locked. The linear tail term becomes a Gaussian attraction 8 · (1 − exp(−d² / 2σ²)), σ = a quarter diagonal, so beside the speaker beats an empty corner while faces still win (placement version 3 re-places pages on open) | Replaces the linear tail and the fixed sound at x + 0.3w, y + 0.8h, 15 % of the panel height |

## Phases

| Phase | Working increment | Status |
| --- | --- | --- |
| 1 | [Manual episode to PNG](1-manual-episode.md) | |
| 2 | [Page editing and durable stage state](2-editor-state.md) | |
| 3 | [Korean lettering, emotion shapes and SFX](3-lettering.md) | |
| 4 | [Location sheets and render snapshots](4-locations.md) | |
| 5 | [Situation to story beats](5-script-beats.md) | |
| 6 | [Beats to page split](6-script-pages.md) | |
| 7 | [Page split to panel script](7-script-panels.md) | |
| 8 | [Monochrome prompt resolution](8-monochrome.md) | |
| 9 | [MangaZero layout library](9-mangazero.md) | |
| 10 | [Layout filtering, fallback and geometry](10-layout-geometry.md) | |
| 11 | [Hosted layout Choice](11-jev-choice.md) | |
| 12 | [Local Mica and the adoption comparison](12-mica-comparison.md) | |
| 13 | [Panel candidates and provisional scoring](13-candidates.md) | |
| 14 | [Face detail and previous-panel continuity](14-continuity.md) | |
| 15 | [Measure anime pose extraction](15-pose-benchmark.md) | |
| 16 | [Generated pose library and render controls](16-pose-library.md) | |
| 17 | [Scene colour matching](17-colour-match.md) | |
| 18 | [Default low-strength unifying pass](18-unifying-pass.md) | |
| 19 | [Automatic bubble placement and speaker anchors](19-bubble-placement.md) | |
| 19.5 | [Speaker staging](19.5-speaker-staging.md) | |
| 20 | [Optional generated balloon artwork](20-generated-bubbles.md) | |
| 21 | [Optional per-panel SeedVR2](21-panel-upscale.md) | Complete — PR #44 |
| 22 | [Layered, PDF and CBZ export](22-exports.md) | Complete — PR #45 |
| 23 | [Run to end, recovery and episode acceptance](23-automation.md) | Complete — PR #46 |

Phase 13 introduces a provisional scorer and a replaceable scoring function. Write `13.1`
only after phase 13 is implemented, to settle aesthetic criteria using actual results.
There is no `13.1` plan in this set.

## Boundaries and outstanding measurements

Included: borderless panels, bleed, optional generated balloon artwork, editable SVG lettering,
location sheets and all four selected consistency tools. The old exclusion of generated
bubbles contradicted the decision log and is removed.

Excluded: motion comics, webtoon strips, spreads, figures breaking frames, series above episodes,
character training, reference-edit models, dedicated relighting models and page-wide LUT grading.

Source inspection establishes interfaces, not performance. Phase plans own the remaining
measurements: font agreement, episode time, Mica Windows loading and Jev agreement, anime pose
recall, scorer usefulness and generated-balloon success. Mica uses its native backend, not
Ollama. MangaZero metadata does not establish a universal height of 1000; phase 9 explicitly
normalizes frame content envelopes. Detailed citations and fallback behaviour live in the
phase that uses each fact.
