# Speed 2 — CFG tail truncation on Anima

Goal: the Anima sampler can skip the unconditional forward after a chosen fraction of the steps,
and the default fraction is the one the quality gate passes.

Out of this plan: other guidance schedules (adaptive guidance, guidance intervals at the start);
MOSS pipelines; the step cache, INT8 and TensorRT specs.

Decisions this plan rests on (spec `speed-cfg-tail-truncation`, 2026-10-30):

| Decision | Chosen | Rejected |
| --- | --- | --- |
| What | Truncate guidance at the tail, as a request field. A CFG step is two forwards; late steps add detail that guidance barely changes; a field keeps old images reproducible | A global setting only |

## Verified facts (2026-10-30)

Sources: diffusers 0.40.0 as installed (`guiders/classifier_free_guidance.py`,
`guiders/guider_utils.py`, `modular_pipelines/anima/denoise.py`, `modular_pipelines/anima/encoders.py`,
`hooks/mag_cache.py`); `engine/step_cache.py`, `engine/parity.py`, `pipelines/anima_base.py`,
`comic/service.py`.

| Item | Fact | Effect |
| --- | --- | --- |
| The guider's own stop | `ClassifierFreeGuidance` takes `start`/`stop` fractions. `_is_cfg_enabled` is false outside `int(start·n) <= step < int(stop·n)`; then `num_conditions` is 1, `prepare_inputs_from_block_state` returns the conditional batch alone, and `forward` returns `pred_cond` | Truncation is `guider._stop = cfg_end`: no loop change, one forward a step past the stop |
| The loop | `AnimaLoopDenoiser` calls `guider.set_state(step=i, num_inference_steps=n)` each step, then runs one transformer forward per batch the guider prepares | The stop counts the run's own steps, so the face detailer and i2i use the same fraction of theirs |
| The text step | Both engines decide whether to encode the negative by `guider.num_conditions > 1`, before the loop, while the guider still holds the previous run's last step | Unreset, a run after a truncated one would encode no negative and fail at step 0: the text step resets the guider state first |
| MagCache | One state per guider pass (`pass1` conditional, `pass2` unconditional, named by `_NamesPasses`). Its skip decision reads the step's ratio, not the other pass | The conditional pass keeps its skip pattern; the unconditional state just stops early and is reset at step 0 of the next image |
| Old requests | No stored request carries `cfg_end` | A request without the key validates as 1.0 (as `engine` does for phase 1–3 requests) |
| Comic episodes | Settings are stored where the phase 19.5 base reads them, whose model forbids unknown fields; the renderer is held in the stage state for that reason | `cfg_end` is held in the stage state too, only when not 1; an episode without it renders at 1 and hashes as before |

## Estimates (before any measurement)

The app's default after speed 1: 1 MP, 30 steps, CFG 4.5, euler / sgm_uniform / shift 3, compiled,
sage, MagCache 0.06. Measured there: 0.962 s per computed CFG step (two forwards, 0.481 s each),
13.2 s of sampling, 19.2 s a panel.

MagCache's pattern on that trajectory, simulated from `RATIOS` with diffusers' rule (C computed,
S skipped): `CCCCCC SSSC SSSC SSSC SSSC SSC SC SC CC`, 14 computed steps. Past the stop each
computed step is one forward instead of two:

| `cfg_end` | Stop step | Computed steps with CFG / without | Forwards | Sampling | Panel |
| --- | --- | --- | --- | --- | --- |
| 1.0 | — | 14 / 0 | 28 | 13.5 s | 19.2 s |
| 0.8 | 24 | 10 / 4 | 24 | 11.5 s | ~17.3 s |
| 0.7 | 21 | 9 / 5 | 23 | 11.1 s | ~16.8 s |
| 0.6 | 18 | 9 / 5 | 23 | 11.1 s | ~16.8 s |

Steps 18–20 are skipped by the cache, so 0.6 and 0.7 cost the same with the cache on; they differ in
quality only (skipped steps then reuse the conditional residual alone). Off the cache's trajectory
(i2i, inpaint, the face detailer, other samplers, under 20 steps) every step computes, so 0.7 saves
9 of 60 forwards (15%) and 0.6 12 (20%). Turbo runs at CFG 1 and gains nothing. VRAM: no change
(the batch is one either way).

Quality risk: the last 30–40% of a flow schedule at shift 3 sets texture and line detail. Without
guidance the conditional prediction alone can soften contrast and colour saturation slightly and
let tags that CFG pushed (small props, eye colour) drift. The gate decides.

## Work items

1. `AnimaRequest.cfg_end`: 0.5–1.0, default `CFG_END` (the gate's), titled "CFG end", right after
   `cfg` so the form draws it beside CFG. A request without the key is 1.0 (`_legacy_cfg_end`).
   Every Anima pipeline (t2i, i2i, inpaint, detail.face) has it.
2. `AnimaPipeline.model` sets `pipe.guider._stop = req.cfg_end` with the CFG scale.
3. `parity.TextEncoderStep` resets the guider state (`set_state(0, None, None)`) before either
   engine's encode.
4. Comic: `EpisodeSettings.cfg_end` (default 1, an episode without it), held in the stage state when
   not 1; `service.create` gives a new episode `CFG_END`. The Anima render request passes the
   episode's value, and the input hash includes it when not 1. MOSS panels do not take it.
5. Frontend: `cfg_end` is a shared Anima field (kept across t2i / i2i / inpaint), steps by 0.05, and
   a face redraw copies it from the image. The comic episode's Renders settings show "CFG end" for
   an Anima episode (hidden for MOSS, which does not take it).
   Review round 1 added two rules. First, an older Anima image's own value is 1. A face redraw or
   "Copy parameters" of a request stored without the field fills 1, not the form default
   (`request.ownRequest`, `request.detailValues`). Second, the comic preview fingerprint
   (`doc.renderInputs`) includes an Anima episode's CFG end, so changing it shows the panel stale
   before the backend has hashed the new value.
6. `tools/speed_gate.py run --cfg-end`.

## Checks

Automated (no GPU):

- A request without `cfg_end` is 1.0, with it as given; the schema default is `CFG_END`; 0.49 and
  1.01 are refused; i2i has the field.
- The real Anima loop and guider on a fake transformer at 10 steps, `cfg_end` 0.7: steps 0–6 run the
  conditional and unconditional forwards and give the CFG prediction, steps 7–9 one conditional
  forward and its prediction as it is; the next run's text step still encodes the negative.
- A new episode reads `CFG_END`, held in the stage state, not in the settings column; 1.0 removes
  it; 0.4 is refused. The render request carries the episode's value; changing it stales the panel.
- Frontend: retargeting between Anima modes keeps `cfg_end`; `npm test`, `tsc -b`, build.

Quality gate, as speed 1's (`tools/speed_gate.py`, through the running app): 8 prompts × seeds 101
and 202 at 1 MP, 30 steps, CFG 4.5, the shipped cache on; `cfg_end` 1.0 (before), 0.8, 0.7 and
0.6. The default is the lowest fraction whose mean tag adherence drops at most 3 points and whose
grid the agent sees clean. The Outcome records s/step and seconds per panel for each.

Live, through the app (scratch data dir, backend 8765, Vite 5173, visible Chrome over CDP): the
image window shows "CFG end" beside CFG with the default; a job at the default completes and its
drawer shows the sampling time; a comic panel render's request carries the episode's value. The
node.exe on 5173 is killed by PID afterwards.

## Outcome

Measured 2026-10-30 on the RTX 3080 10 GB, through the app on a scratch data dir (backend 8765):
compiled, sage, MagCache 0.06, 1 MP (1024²), 30 steps, CFG 4.5, euler / sgm_uniform / shift 3.

### Quality gate (`tools/speed_gate.py run cfg-end-<f> --cfg-end <f>`)

The 8 prompts × seeds 101 and 202, 16 jobs per fraction, one run after another on one backend.
Adherence is in points (found / (found + missed)). The scorer is the phase-13 provisional scorer's
mean. s/step, sampling and panel are medians. The panel is the job's total, tagging included.

| `cfg_end` | Adherence | Δ | Scorer | s/step | Sampling | Panel | Peak |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1.0 (before) | 91.3 | — | 0.872 | 0.456 | 13.7 s | 19.8 s | 8.24 GiB |
| 0.8 | 91.9 | +0.5 | 0.873 | 0.379 | 11.4 s | 16.9 s | 8.26 GiB |
| 0.7 | 90.8 | −0.5 | 0.873 | 0.366 | 11.0 s | 16.5 s | 8.26 GiB |
| 0.6 | 90.8 | −0.6 | 0.877 | 0.370 | 11.1 s | 17.1 s | 8.27 GiB |

The estimates held: 13.5 → 11.5 s at 0.8 and 11.1 s at both 0.7 and 0.6. Sampling is 19% faster
at 0.6 or 0.7; on the cache's trajectory they run the same 23 forwards. The panel medians differ
by 0.6 s between 0.7 and 0.6, inside the CPU tagger's spread (the minimum panel is 15.8 s against
16.6 s). Each adherence move is under the tagger's 1.6-point spread between identical runs (speed 1).
VRAM moves by 0.03 GiB at most.

The grid ([assets/2-gate-grid.webp](assets/2-gate-grid.webp): a row per prompt and seed, columns
1.0 / 0.8 / 0.7 / 0.6) is clean at every fraction:

- Every composition, pose, face and prop stays put. No row changes a character, a colour named in
  the prompt, or an object.
- At full resolution ([assets/2-gate-crops.webp](assets/2-gate-crops.webp): the monochrome hatching,
  the chibi's face, the sunlit bed, the silver-haired girl's eyes) line work, hatching and texture
  match the baseline. No softening, no washed-out colour.
- The one visible move is light. The sunlit window in #3 seed 101 is a little less bright, by the
  same amount at 0.8 as at 0.6.

All three pass, so the default is the lowest: `CFG_END = 0.6`. On the cache's trajectory it costs
what 0.7 costs. Off that trajectory every step computes, and 0.6 saves 12 of 60 forwards against 9
(i2i, inpaint, the face detailer, other samplers, short runs).

### Live, through the app

Backend 8765 on the scratch data dir, Vite 5173 and a visible scratch Chrome, all driven by CDP DOM
events (no OS input):

- The image window (Text, Anima, Turbo off) shows "CFG end 0.6" right after "CFG 4.5". All four
  Anima pipelines' schemas give 0.6.
- Generate from the form (prompt and seed typed in): job #171 stored `cfg_end` 0.6 and finished.
  Its drawer shows "sampling 16.9 s · 30 × 0.564 s/step". This was the first job after a restart,
  so the compile is in it (model load 27.1 s).
- With 0.85 typed into the form, the drawer's "Detail faces" switched to Faces and set CFG end to
  the image's 0.6.
- Comics: the episode editor shows "CFG end" under Renders. In episode "CFG end check" it was set
  to 0.85, with one candidate and face detail off; panel 1 got a prompt, then Save and Render.
  The `comic.render` job #172 carried `"cfg_end": 0.85` in its image request. It finished in
  27.9 s (sampling 20.3 s at 1498:2160), and the panel reads "to review" with a clean image.
- Afterwards the node.exe on 5173 (PID 24508), the backend and the scratch Chrome were killed by
  PID. Nothing listens on 5173, 8765 or 9222.
- After review round 1, the same setup: image #102, drawn before this change with no stored CFG
  end, was opened from the gallery. "Detail faces" changed the form's CFG end from 0.6 to 1, and
  "Copy parameters to generate bar" filled 1 in the Text form. Then the node.exe on 5173
  (PID 15732), the backend and Chrome were killed by PID.

### Focused checks at the head after review round 1

Exact commands and results (the full repository gate is the application's):

- `conda run -n ai-generation python -m pytest backend/tests/test_cfg_tail.py
  backend/tests/test_prompt.py::test_engine_2_text_step_writes_the_conditioning
  backend/tests/test_image_editing.py::test_t2i_schema_is_unchanged_by_the_base -q`: 6 passed in
  12.80 s. It covers the legacy rule and bounds, the sampler stopping CFG after 7 of 10 steps, the
  next run's negative, the comic episode's value, and the text-encoder step on the real guider.
- `npm test` in `frontend/`: 72 passed, 0 failed. This includes the face-redraw and copy rule
  (`request.test.ts`) and the preview fingerprint on a CFG end change (`comic/doc.test.ts`).
  Before the fix, those three new tests failed: the face redraw got 0.6, not 1, and the fingerprint
  kept the old hash.
- `npx tsc -b` exit 0; `npm run build` exit 0.
