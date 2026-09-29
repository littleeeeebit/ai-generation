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

## Outcome (2026-09-29)

Result: the unifying pass is on by default. Each scene panel is redrawn once by `i2i.anima` at strength 0.25. The source is what the page showed before the pass: the panel's current colour match, else its art. The prompt is the saved panel prompt plus the scene's lighting and time tags. Both images are kept. The page shows the pass only while it is current, the pass is on and the panel is not set to Use original. Every live check in the plan was run in the app. The pass costs about what a render costs (see "Measured in the app").

### As built

| Item | What it is |
| --- | --- |
| Settings | `EpisodeSettings.unify: UnifySettings {enabled: true, strength: 0.25 (0.2–0.35), steps: 30, retain_pose: false, original: [panel ids]}`. The plan's per-record `active` lives in `original` here. It chooses what the page shows, sits in the draft so undo covers it, and never causes a rerun. A save drops the ids of deleted panels |
| Plan and hash | `service.unify_plan` takes the colour stage's `shown_id` for the panel, read with colour matching as saved. A match that is required but not current is an error ("its scene colour match is not current: match the scene's colours first"), never a fallback to the art. The request is `{prompt, loras, source, strength, steps, seed, batch: 1}`; the render's pose and picked maps are added only under `retain_pose`. The prompt is the panel's resolved prompt through `prompts.finalise(…, "unify")`, so mono gets the mono lead and loses its colour tags. There is no expansion call. The hash covers the version, the model and that request, so a new source, prompt, LoRA, strength, step count or pose choice stales the pass. Use original and the on/off toggle do not |
| Seed | `service.unify_seed`: the first 32 bits of a hash of the panel id. It is stored on the record and is the same for every pass of that panel |
| Stage | `POST /comics/{id}/runs {stage: "unify", panel_ids}` → `comic.unify {episode_id, run_id, items}`. It makes one `ctx.step("i2i.anima", …)` call per panel in reading order with `detail_faces: None`, and saves each result as it lands (`PanelUnify {status: "done", pre_unify_id, unified_id, seed, request_hash, hash, run_id, seconds}`). Panels whose pass is current are skipped; a run with nothing left is a 422. The recipe checks every request against the step's own schema before the job is queued. The results are hidden from the gallery, like every comic step's |
| Drawing and export | `service.post_view` gives colour, then unify. The canvas, preview, page SVG and export draw each panel's unify `shown_id`. Export is refused while a required pass is missing or stale: "page 1, panel 1: its unifying pass was never run (or is stale); run Unify, use the panel's original, or turn the unifying pass off" |
| Cost | `unify_estimate` gives the low and high of the latest 8 passes' seconds, shown before a run as "N panels to unify · …". During a run the status reads "Unifying k of N: Page p, panel q from #src · %" |
| Frontend | Renders gains the "Unifying pass" toggle, Pass strength, Keep poses in the pass, Unify with Cancel, and the status line. The panel inspector gains a Unifying pass fieldset: thumbnail, status, Before/After, Use original and, while stale, Unify this panel. Badges gain "pass stale" and "to unify". See DESIGN.md "Comic phase 18" |

### Measured in the app

Setup:

- Backend on 8765 with the scratch data dir `artifacts/live-comic18` (models linked in, no LoRAs) and `STUDIO_COMPILE=0`; frontend on Vite 5173, driven over CDP.
- Ollama held no model and Mica was not loaded.
- Scratch episode "Scratch unify": one page, two panels in scene 1 lit "sunset, orange sky, warm light" / "evening", 1 candidate each.
- Agent prompts: "1girl, school uniform, black hair, sitting at desk, classroom, window, upper body" and "… standing by window, classroom, looking outside, cowboy shot".

What happened:

- Renders #2 (76 s cold) and #3 (42 s), both accepted. Match colours made #4 for panel 2 against panel 1.
- Export PNG before any pass was refused with the message above.
- Unify from the Renders panel: panel 1 #2 → #5 (seed 3534887356) in 51.2 s, and panel 2 #4 (the match) → #6 (seed 2343622631) in 66.5 s. The status read "Unifying 1 of 2: Page 1, panel 1 from #2 · 0%", then "Every scene panel is unified."
- Faces and lines, in `unify-sheet.png` and in `face-crops.png` (panel 1's face at full size):
  - Composition, frame lines and the window hold. Phase correlation finds no shift, and the mean absolute difference is 6.9/255 at 0.25 and 7.8 at 0.3.
  - The face is redrawn: the eye, ear and jaw change shape, and some of phase 14's face-detail sharpness goes. It stays on model at this size; a close-up would show more.
  - This is the risk the plan names, and the plan's answer to it is Before/After with Use original.
- Before/After in the panel's fieldset switched the thumbnail between #2 and #5. Use original on panel 1, then save: the view read `active: original` and `shown_id` 2, and the status ended "the page shows the original". Export PNG gave a 1702 × 2400 PNG.
- Unifying pass off, then save: panel 2 showed #4, and no job ran. On again: #6 was current again under the same run id, and no job ran.
- Lighting changed to "dusk, purple sky, dim light":
  - Both renders read stale, since lighting is in the render prompt.
  - The auto reference needs a current accepted panel, so it lost its panel, and the colour match and the pass went stale with it.
  - With the lighting back, all three were current again, and no job ran.
- A pass-only change, strength 0.3, staled only the passes; the renders stayed accepted and the colour match current.
- Unify at 0.3, cancelled after panel 1:
  - The status read "Cancelled after 1 of 2; Unify passes the rest".
  - Panel 1 kept #7 (54.0 s); panel 2 stayed stale, showing #4.
  - Unify again ran only panel 2 (#4 → #8, 52.4 s).
- Cost:
  - Each pass was 30 steps at 1.27–2.13 s/it: 44–63 s of sampling, 51–66 s per panel from the step's start.
  - The renders were 30 steps at 1.28–1.34 s/it. ComfyUI's denoise semantics run the full step count on the truncated schedule, so a pass costs as much as a render.
  - The slowest pass (2.05 s/it) ran while other programs held about 1.7 GiB of VRAM, twice phase 14's 830 MiB.
- VRAM (nvidia-smi, whole device, 1 s samples over the 0.3 run and its rerun):
  - Peak 9983 MiB of 10240, with 35 samples at or above 9700.
  - That is the same band as phase 14's i2i steps (9.4–9.7 GiB, with spikes to 10.0). Nothing failed or fell back.
- Review loop, 4 rounds (the fourth found nothing):
  - The batch Unify chose panels from the saved `required`, so turning the pass on or clearing Use original without saving left Unify disabled.
  - A running `comic.unify` was never re-read, so its per-panel progress and finished panels stood still until it ended. It now gets the render's throttled re-read; live, the status moved to "Unifying 2 of 2: Page 1, panel 2 from #4" mid-run.
  - The batch named a panel deleted in the draft, and Unify this panel posted a panel the save had made current again; both got a 422. The three are one cause: targets taken from the read before the save that Unify makes. Every Unify now saves, re-reads the episode and passes only what needs it (`doc.unifyTargets`, with a test). Checked live for the deletion and the single-panel cases.
  - Repeating the pass at 0.25 after the fixes gave #9 and #10, pixel-identical to #5 and #6 (same source, seed, prompt and strength).
- Found live and fixed: phase 17's "Match scene colours" toggle, 176 px wide in the 145 px aside, made the aside scroll sideways. It is now "Scene colours". "Expand prompts" (147 px, from an earlier phase) still leaves 2 px of sideways scroll.

Checks:

- `test_comic_post.py` (10 tests) covers:
  - the default pass: sources, strength, steps, seed, prompt, no controls, no detail, parents, not in the gallery, prompts kept in the job, the estimate, export, and nothing to run;
  - seed stability and the strength bounds;
  - a rerun drawing from the pre-unify image, and colour drawing from the art;
  - Use original and off with no job;
  - a lighting change against a colour change;
  - mono, with grey export pixels;
  - a cancel keeping the passed panel;
  - a deleted panel, and a render run naming one panel.
- The full backend suite passed (692); ruff shows no findings in the changed files.
- Frontend: tsc, oxlint (nothing in `src/comic`) and 52 tests pass.

### Deliberate cuts

- A panel with no scene has no lighting to share and is not unified; it shows and exports its art.
- If the backend dies mid-run, a pass already saved is not adopted: the run ends failed, and Unify makes it again.
- `/jobs` lists only live jobs; a finished run's exact prompts are read from `GET /jobs/{id}`.
- The pass is on by default, so an export made before phase 18 of a page with scene panels reads stale until Unify runs or the pass is turned off.
- Steps stay at the plan's 30. At about a render's cost per panel, fewer steps are the obvious lever. That is a quality call to make on a sheet, not here.
- "Run to end" previews belong to phase 23; until then the estimate shows in Renders.
