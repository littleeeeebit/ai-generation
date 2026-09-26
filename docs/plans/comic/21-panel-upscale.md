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
