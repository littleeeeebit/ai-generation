# MOSS 3 — MOSS Base + CharRef as a comic renderer

Goal: a comic episode can choose MOSS (Base + CharRef) as its panel renderer and runs from the
situation line to every export with it.

Out of this plan: MOSS versions of the LLLite pose controls, the Anima face detailer,
previous-panel i2i and the unifying pass; more than one reference per panel (a panel keeps the
identity of its first staged character only); changing the default renderer (Anima stays the
default); layout JSON prompts for panels.

Decisions this plan rests on (the spec `moss-comic-renderer`, 2026-10-29):

| Decision | Chosen | Rejected |
| --- | --- | --- |
| Anima-only stages | Skipped under MOSS and recorded on the panel with the reason: running Anima's detailer, i2i continuation or unifying pass on a MOSS panel restyles it with Anima and defeats the consistency being tested | Porting each tool to MOSS here |
| Where the switch lives | An episode setting, default Anima: existing episodes and tests keep their behaviour; one switch per episode is enough to compare | A per-panel renderer |

## Verified facts (2026-10-29)

| Item | Fact | Effect |
| --- | --- | --- |
| Episode settings storage | `EpisodeSettings` forbids unknown fields, and the phase 19.5 reader (`test_comic_rollback.py`) must still open what the app stores. Phase 21 keeps its upscale settings in the stage state for that reason (`_settings_storage`) | `renderer` is held the same way: in `stage_state_json` only when it is `moss`. An episode without it reads `anima` |
| Sheet copies | An episode renders from its copies of the sheets (`models.Sheet`: name, tags, Anima LoRAs, hash). They hold no pictures; the references are on the live `Character` row | Picture 1 is read from the live sheet when the render is queued and recorded on the run (`snapshot.picture`). A new first reference on a sheet does not stale rendered panels; a re-render takes it |
| "First staged character" | `staging.of` gives a scene's people right to left (its own staging, else the order they first speak, then the leads who never speak) | `service.picture_lead`: the first of the panel's leads in that order, else its first lead. Extras have no sheet and no picture |
| t2i.moss | Takes a `reference` image artifact (Base only, CharRef present, else 422) and adds `Same character and art style as Picture 1.` once at run time; no LoRAs, no controls, no i2i (MOSS 1, MOSS 2) | The comic sends the panel's finalised prompt as it would to Anima, with the reference; the prefix is the pipeline's. Card sampling: 50 steps, CFG 3, shift 5, skip layer 22 |
| Size | `t2i_moss.size` equals `t2i_anima.size` inside 0.25–2 MP; every comic render is 1 MP (`RENDER`), clamped ratios included (2048×512) | The same `render_size` and ratio for both renderers |
| Time | MOSS Base + CharRef at 832×1216: median 133 s per image, 168 s cold (MOSS 2); Anima 37–55 s per candidate | The runner's estimate prior for a MOSS candidate is 125–170 s |

## Work items

1. Setting. `EpisodeSettings.renderer: anima | moss` (default anima); `_settings_storage` and
   `settings()` hold it in the stage state when it is `moss`.
2. Render request (`comic/service.py`). `PIPELINE`, `MOSS_RENDER`, `ANIMA_ONLY` (each skipped
   stage's reason), `moss`, `detailing`, `unifying`, `picture_lead`, `picture`. On MOSS:
   `input_hash` covers pipeline t2i.moss, MOSS Base, the prompt, size, settings and the picture's
   lead, not LoRAs, pose or the continuation link; `start_render` sends t2i.moss with
   `MOSS_RENDER`, the ratio and the reference, plans the steps as t2i.moss with the reference as
   parent, and records `renderer`, `picture` and `skipped` in the snapshot.
3. Skips. `source()` and `source_stale` return none on MOSS (no continuation); `detailing` and
   `unifying` replace the raw settings wherever the service decides (detail hash and staleness,
   keep, unify view); `start_unify` refuses on MOSS. `recipes/comic.py`: `ComicRenderRequest.renderer`
   validates the image against its pipeline and refuses a continuation or detail on MOSS.
4. Runner (`comic/runner.py`). Preflight needs t2i.moss and the CharRef file (blocking with the
   fetch command), skips the Anima conversion check, notes the renderer; the estimate uses the MOSS
   prior and the effective detail and unify. The unify stage is `skipped` with its reason; each
   MOSS panel's skips are a non-blocking notice, and the render stage's note counts them.
5. Editor (`EpisodeEditor.tsx`, `doc.ts`). Renders: an Anima / MOSS + CharRef switch; on MOSS a
   note in place of the face detail and unifying pass controls. A panel rendered on MOSS lists its
   Picture 1 and each skipped stage with its reason. `renderInputs` includes the renderer, so a
   switch reads as an unsaved render change until the preview hashes it.

## Checks

- Backend, no GPU (`backend/tests/test_comic_moss.py`, `test_comic_runner.py`): the setting's
  storage and refusal; a renderer switch stales a render and an Anima panel hashes as before; a
  MOSS panel's request (t2i.moss, the first staged lead's first reference though another lead is
  first, the Anima prompt unchanged and unprefixed, card sampling, no LoRAs), its snapshot, steps
  and candidates' artifacts; a lead without a reference; a continuing panel with a picked map
  rendered from its prompt with pose, continuation, detail and unify recorded as skipped, and the
  same panel refused on Anima; unify refused and keep starting no detail; a run to end on MOSS
  (unify skipped with its reason, two panels' notices, every candidate on MOSS, the exports
  ready); preflight blocking without CharRef.
- Frontend: `npm test`, `npm run build`.
- Live, through the app on a scratch data dir: one 2-page episode with two characters (each with
  a reference picture the agent rendered) run to end on MOSS from the situation line, exporting
  PNG, PDF and CBZ; per-panel seconds, peak VRAM (nvidia-smi), whether the first staged character
  is recognisable across panels by eye; then an Anima episode run afterwards. The node.exe on 5173
  is killed by PID after.

## Outcome

Done 2026-10-29. Everything above holds as written.

Tests (no GPU): `test_comic_moss.py` 6 and `test_comic.py` together 47 passed; the comic
suites `test_comic_runner.py`, `_post`, `_rollback`, `_pose`, `_export`, `_candidates`,
`_continuity`, `_prompts`, `_staging`, `_bubbles` 285 passed. Frontend `npm test` 63/63 and
`npm run build` pass.

Live, through the app (scratch data dir, backend 8765, Vite 5173, visible Chrome driven over CDP):

- Setup. Two characters with one Anima reference each: 서연 (silver braid, white hoodie) and
  지호 (spiky red hair, navy suit). Episode "은빛 땋은 머리와 빨간 머리 MOSS". Situation: the
  rooftop at sunset, 서연 returns 지호's lost key. 2 pages, Gemini script, renderer
  MOSS + CharRef, Run to end with PNG, PDF and CBZ.
- Run. Finished in 30 min 28 s, against an estimate of 26–77 min. Every stage is done or
  skipped and none failed.
  - Renders: done, "MOSS: 7 panels skipped Anima-only steps (listed below)".
  - Unifying pass: skipped, "MOSS: the unifying pass is i2i.anima: the panel keeps its art".
  - Seven non-blocking notices name the skips for each panel: face detail and the unifying pass.
    No panel had a library pose or a continuation link, so none recorded those two.
  - The exports PNG (2 pages), PDF and CBZ (`0001.png`, `0002.png`, `ComicInfo.xml`) are ready
    and open.
  - The panel inspector lists "MOSS + CharRef · Picture 1: #2" and each skip with its reason.
- Picture 1. Every panel stages 지호 first (right), so every panel drew from 지호's reference
  (artifact 2). The snapshot records `picture {lead 3, artifact_id 2}`.
- Time per panel, two candidates each: 245–248 s, which is 119–125 s per candidate. The first
  panel took 281 s because its first candidate (158 s) carries the 24 s MOSS load. Scoring is
  under 2.1 s per panel. The prior of 125–170 s per candidate covers this.
- Peak VRAM (whole card, nvidia-smi, desktop included, of 10240 MiB):
  - 8880 MiB through the MOSS load and the first panel.
  - 8435 MiB over the remaining panels, colour, balloons, lettering and the exports.
  - Peak backend RSS 22.3 GB.
- Identity, by eye (references beside both pages): 지호 is recognisable in all seven panels:
  spiky red hair, green eyes, navy suit with white shirt and black tie. The suit drifts toward a
  brighter blue in a few panels. 서연, drawn from her tags only, also stays consistent: silver
  braid, purple eyes, white hoodie.
- Anima afterwards. Episode "옥상 열쇠 Anima", same leads, 1 page, with renderer Anima (the
  default). Run to end finished with every export ready (PNG, PDF, CBZ, Layered).
  - 5 panels rendered with face detail in 995 s, and the unifying pass ran in 248 s.
  - Its snapshots carry no `renderer`, and the page reads normally.
  - The card peaked at 9921 MiB while MOSS was still resident from the first episode.
- The node.exe on 5173 (PID 59084) and the backend were killed by PID, and the scratch Chrome
  was closed over CDP.

Left as stated in the plan: a new first reference on a sheet does not stale panels already
rendered; a re-render takes it.
