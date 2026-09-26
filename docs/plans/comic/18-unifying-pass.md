# Phase 18 — Default low-strength unifying pass

Goal: run the selected low-strength i2i unifying pass by default while preserving before/after art and all reproducible inputs.

Prerequisite: [Phase 17](17-colour-match.md). The [overview](0-overview.md) defines shared persistence, privacy and verification contracts.

## Decisions this phase rests on

Unifying pass on by default; follows scene tags and colour matching; low strength 0.2–0.35; mono still receives a unifying pass but skips colour matching.

## Verified facts (2026-09-27)

- [i2i_anima.py](../../../backend/studio/pipelines/i2i_anima.py) accepts source images, strength and standard Anima settings; use the existing engine instead of a new relighting model.
- [queue.py](../../../backend/studio/jobs/queue.py) serializes GPU jobs, and the [registry](../../../backend/studio/engine/registry.py) owns model residency.

## Scope

In: Default-enabled per-panel i2i, shared lighting prompts, stable input/seed, selective retry, rollback and post-stage progress.

Out: New diffusion model, whole-page i2i, baking bubbles/text into this pass.

## Repository changes

```text
backend/studio/recipes/comic.py      comic.unify
backend/studio/comic/prompts.py      unify prompt purpose
backend/studio/comic/models.py      unifying settings and IDs
frontend/src/comic/EpisodeEditor.tsx unify before/after and enable
backend/tests/test_comic_post.py
```

Paths below existing directories are additions unless described as changes. Reuse the preceding phase’s modules rather than introducing parallel services.

## Work items

### 1. Define the source and prompt

Use current colour-matched art for colour panels, otherwise selected detailed/raw art. Never consume previous unify/upscale/lettering output. Resolve the saved destination panel prompt plus shared scene lighting/time tags using the same sheet snapshot and final mono resolver; no new expansion call. Preserve the exact prompt and LoRAs in the job. Default strength 0.25 with allowed range 0.2–0.35; 30 steps, supported source dimensions and batch 1. Use a separately stored deterministic post seed.

### 2. Run one panel at a time

Preflight all target sources and model dependencies, enqueue through `ctx.step("i2i.anima", ...)`, and save each output immediately. Disable automatic face-detail recursion in this pass; face detail has already completed. Reuse explicit pose controls only if the user opts to retain them, default off to avoid overconstraining a light pass. Apply the grayscale safeguard after mono outputs.

### 3. Preserve rollback

Store `pre_unify_id` and `unified_id` separately. Before/after and Use original choose the active post image without deleting either. Disabling unify marks it skipped and uses the pre-unify result; later enabling reruns only missing/stale unifying outputs. Candidate, lighting or matching changes invalidate the relevant post results. A cancelled job retains finished panels and resumes missing ones.

### 4. Show actual cost

Add post-stage progress by panel, settings and current source. Estimate from the number of panels and observed i2i time, separately from candidates and detail. Default on must be reflected in Run stage and final Run to end previews; do not hide its GPU cost.

## Request, response and stored shapes

```text
UnifySettings {enabled:true,strength:0.25,steps:30,retain_pose:false}
PanelUnify {status,pre_unify_id,unified_id?,seed,request_hash,
  active:"unified"|"original"}
POST /comics/{id}/runs {expected_revision,request_id,stage:"unify",panel_ids:[...]}
```

Changing `active` only invalidates later image placement/lettering/export stages, not raw generation.

## Checks

### Automated

Stub i2i to check exact source, strength defaults/bounds, no detail recursion, no repeated matching/unify input and phase-8 monochrome handling. Test cancellation after one panel and resumed missing steps. Verify rollback preserves all parent IDs.

### Live in the app

Use the scratch app and agent-authored data under the overview’s verification contract. Run the default unifying pass on a two-panel scratch scene, inspect before/after faces and lines, choose original for one panel and export. Disable/re-enable the pass, change scene lighting and confirm only required stages become stale. Record per-panel time and peak VRAM with Mica/Ollama released.

## Exit criteria

Default-on unification is usable, reversible and reproducible with visible costs. It does not destroy lettered text because lettering always occurs later.

## Risks

Even low-strength i2i can change identity or composition. Keep before/after and rollback obvious; resource fit and visual inspection are required before accepting the default.
