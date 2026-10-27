# Phase 21 — Optional per-panel SeedVR2

Goal: optionally upscale panel artwork with SeedVR2 before balloon artwork and lettering, keeping final pages at 2400 pixels tall.

Prerequisite: [Phase 20](20-generated-bubbles.md). The [overview](0-overview.md) defines shared persistence, privacy and verification contracts.

## Decisions this phase rests on

SeedVR2 per panel is optional and off by default; page output is fixed at 2400 pixels tall; lettering remains vector until export.

## Verified facts (2026-09-27)

- [upscale_seedvr2.py](../../../backend/studio/pipelines/upscale_seedvr2.py) already exposes image upscaling and runs through the existing resource-managed path; its scale range is 1.5–4 and maximum-resolution control is available.
- [queue.py](../../../backend/studio/jobs/queue.py) supports sequential recipe steps. No whole-page upscale is needed to increase panel detail.

## Scope

In: Per-panel toggle, target-size calculation, model preflight, sequential upscaling and before/after selection.

Out: Whole-page/text upscaling, video upscaling, enabling by default, output pages taller than 2400.

## Repository changes

```text
backend/studio/recipes/comic.py      comic.upscale wrapper
backend/studio/comic/models.py      upscale options/IDs
backend/studio/comic/service.py     post-stage dependency order
frontend/src/comic/EpisodeEditor.tsx upscale control and estimate
backend/tests/test_comic_post.py
```

Paths below existing directories are additions unless described as changes. Reuse the preceding phase’s modules rather than introducing parallel services.

## Work items

### 1. Calculate useful work

Compute each panel’s needed pixel rectangle from the final page geometry and crop. Source is current unified art or its selected pre-unify alternative. If the source already covers the target rectangle, record skipped_sufficient. Otherwise choose `max(1.5, min(4, needed_scale))`, cap long side at 2400 and document any remaining shortfall instead of silently multiplying page resolution. Unsupported extreme ratios use the existing cover crop. Default disabled means no SeedVR2 model load.

### 2. Use the existing pipeline

Preflight pinned model availability and estimated memory, use existing tiled image defaults (512-pixel tiles), batch 1 and one panel at a time. Call `upscale.seedvr2` through `ctx.step`; preserve source parents and concrete options. Let the existing runtime release competing models. Save each output immediately and make cancellation/resume operate per panel.

### 3. Insert it before bubbles

Upscale sits after colour/unify, before phase-19 detection and phase-20 balloon art. Changing its active image invalidates detection/placement/generated balloon art and export, while keeping base render and post IDs. Recompute all coordinate transforms from normalized document coordinates; never apply the scale twice. Vector lettering is composited at final page resolution after this stage.

### 4. Expose comparison and cost

Add episode default Off and per-panel override, estimated target dimensions and before/after switch. A model download error leaves the accepted source usable; it does not silently report upscale success. Users can explicitly skip and export the original.

## Request, response and stored shapes

```text
UpscaleSettings {enabled:false}
PanelUpscale {enabled_override?,source_id,target_size:[w,h],scale?,
  max_resolution:2400,output_id?,status:done|skipped_disabled|skipped_sufficient|failed,
  active:"source"|"upscaled"}
POST /comics/{id}/runs {expected_revision,request_id,stage:"upscale",panel_ids:[...]}
```

Stored output dimensions come from the actual Artifact, not the requested estimate.

## Checks

### Automated

Stub SeedVR2 to test disabled/sufficient skips, scale lower/upper bounds, target resolution, cancellation and normalized transform stability. Verify bubbles/SFX are absent from input and a failed upscale does not invalidate the accepted source.

### Live in the app

Use the scratch app and agent-authored data under the overview’s verification contract. Enable upscale on one scratch panel needing more pixels, run it through the UI, compare artwork and check actual dimensions. Export a 1702×2400 page and confirm text remains sharp with unchanged placement. Disable upscale and verify the original is restored. Record time and memory with no competing GPU model.

## Exit criteria

Per-panel upscale is optional, correctly ordered and reversible. Default exports work without loading SeedVR2, and output page dimensions remain fixed.

## Risks

Upscaling can alter drawn texture and faces. The comparison switch and original retention are required. Oversized targets are rejected from estimates rather than tested on the 10 GB card.

## Outcome (2026-10-27)

Implemented as one post layer after colour and unify: `service.post_view` now returns colour, unify and `upscale_view`, and the upscale view's `shown_id` is the image every later reader takes (`shown_ids`, `showing`). Detection, placement, generated balloon artwork and export hashes already key on that image id, so a change of the active image invalidates them with no new bookkeeping, while the panel's `image_id`, colour matches and unify passes keep their ids. Nothing upstream reads an upscale.

- Target (work item 1): `upscale_target` takes the scale the frame draws the art at (`render.placement`'s cover or contain), from the frame's page pixels and the art's `render_size`. At or below 1 it is `skipped_sufficient`; otherwise the request scale is `max(1.5, min(4, need))`, the long side is capped at 2400 and the remainder is stored as `shortfall`. A source already 2400 px long gains nothing and also reads sufficient, with its shortfall stated.
- Pipeline (work item 2): `comic.upscale` runs one `upscale.seedvr2` step per panel through `ctx.step`, batch 1, with the pipeline's existing 512 px VAE tiles and DiT offload. Each output is recorded as soon as it is saved (`service.upscaled`), with the Artifact's own pixels, its source as parent and the concrete request on the run step. A cancel keeps finished panels; a rerun sends only the rest. A failed step is recorded as the panel's `failed` status before the job fails. The preflight (`upscale_seedvr2.missing`) refuses before anything is queued when the weights are absent.
- Order (work item 3): the source is unify's shown image (the pass, or its pre-unify original under Use original); a stale colour match or pass holds the upscale with a message. Art placement is computed once from normalized frame coordinates and the actual image size, so no scale is applied twice. Lettering stays vector and is rasterized at 1702 × 2400 after this stage.
- Editor (work item 4): Renders has a Panel upscale toggle (default Off), a run over every panel that needs it, progress, cancel and an estimate from measured runs. The panel inspector has As the episode / On / Off, the estimated target, a Before/After switch, Use source, and Upscale this panel. A failed or stale upscale is never shown and blocks export with a message naming the two explicit ways out: Use source, or turning the panel off.

### Decisions made while implementing

- `UpscaleSettings` also holds `panels` (the per-panel override) and `original` (Use source). They are user choices saved with the document's revision, as `unify.original` is.
- The settings are stored in stage metadata (`upscale_settings`), not in `settings_json`. The phase 19.5 rollback reader forbids unknown settings fields; this keeps a rolled-back app able to open and save episodes, and a base save keeps the upscale settings.
- `PanelUpscale.status` is None for a panel that is on and needs a run but has no current result. The four named statuses keep their meanings.
- A detection is stored per panel for the image shown, so switching between source and upscale re-runs detection on the next Place balloons. With the same fractional detections, placement returns the same balloons.
- The target is computed from the source's own pixels (`upscale_source_size`). A unifying pass may resize its source: i2i rounds each side to 16 within 256–2048, so a 3000 × 3000 import comes back from Unify as 2048 × 2048. `unified` therefore records the pass Artifact's size in stage metadata (`sizes`). A pass recorded before this falls back to i2i's rule, and any other source keeps `render_size`, since a colour match or mirror does not change the size.
- The view's `waits` field gives the reason a run cannot start: the colour match or unifying pass is stale. It is kept apart from the panel's own last `error`, so a failed upscale is retried only once its source is final. Both the server and the editor check `waits`, never `status != "failed"`.

### Scratch app measurements

Backend on 8765, Vite on 5173, data in `artifacts/phase21/data` with an empty env file, model junctions excluding LoRAs, and `STUDIO_COMPILE=0`. The source was rendered by Anima in the scratch app from an agent-written prompt. The backend was then restarted, so nothing else was resident on the card during the upscale.

| Measure | Value |
| --- | --- |
| Frame / source | 1498 × 2160 px frame, full panel; source 848 × 1232 (Anima 1 MP) |
| Needed / requested | ×1.766 (cover) / scale 1.766, max_resolution 2400 |
| Estimated / Artifact | 1498 × 2176 / 1498 × 2176 |
| Step time | 41.05 s (41.2 s wall), SeedVR2 cold start included |
| Card peak | 7863 MiB whole card; 6550 MiB above the 1313 MiB desktop baseline; about 2.3 GiB free on the 10 GB RTX 3080 |

### Browser verification

Driven in headless Chrome over CDP, with DOM events only. Opened the episode, selected the panel and confirmed the Upscale inspector read Off with "Estimated 1498 × 2176 at ×1.766". Set the panel to On and pressed Save and upscale. The status read "Upscaling 1 of 1" and the frame badge "to upscale". Once finished, the inspector read "Upscaled · #2 at 1498 × 2176 from #1 in 41 s", and Before/After switched the thumbnail between #1 and #2.

Ticked Use source, saved, placed balloons and exported the page from the source: 1702 × 2400. Unticked it and saved. Placement read stale, the panel had no detection on #2, the export read stale and the panel's `image_id` stayed #1. Placed again: the balloon box was identical and had no tail. The second export is 1702 × 2400.

On the page, the art rectangle moved by 0.35 px at most (y 112 → 112.17, height 2175.99 → 2175.65), because SeedVR2's integer output size has a marginally different aspect. Inside the balloon, the two exports differ by 0 on every channel: the lettering is identical and sharp. Edge variance in the face region rose from 667 to 1578.

Set the panel to Off and saved: the source returned (#1 shown, status `skipped_disabled`, upscale #2 kept). The source export read current again and the upscaled export stale.

![Source and SeedVR2 result, their face crops, and both exported pages with the same balloon crop](assets/phase21/upscale.png)

SeedVR2 sharpened line work (eyes, mouth, scarf outline) against a Lanczos enlargement of the same crop. The face and knit texture stayed as drawn; the visible change is limited to slightly crisper edges.

### Automated checks

`backend/tests/test_comic_post.py` drives the real `upscale.seedvr2` pipeline and `comic.upscale` against the fake CLI, which now honours `--max_resolution`. The tests cover:

- the target's 1.5 floor, its 4 ceiling, the 2400 cap with shortfall, sufficient sources (cover and contain) and the capped-out case;
- default Off: no SeedVR2 call and exports work;
- a panel override and the run: request, batch 1, Artifact size, parents and options;
- the upscale input being the bare art, not the lettered page;
- invalidation of detection, placement and export, with the base id kept;
- an identical art rectangle and identical balloons after re-placing, and a 1702 × 2400 export;
- reversal by turning the panel off;
- the pass as source, reading order, cancel and resume per panel, and a source change reading stale;
- a waiting colour match, a CLI failure kept as `failed` with the source shown and export refused until Use source or Off, a retry refused while a pass turned on after the failure is not yet run, and the missing-weights preflight;
- a pass smaller than the art it was drawn from: the target comes from the pass's pixels, so a large import that covers its frame still needs an upscale once unified;
- sufficient skips, and pruning of deleted panels.

`test_comic_rollback.py` checks that upscale settings stay out of the base settings and survive a base save. `doc.test.ts` covers the editor's target selection.
