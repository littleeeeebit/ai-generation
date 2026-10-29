# Speed 1 — phase timings, a step cache on Anima, and a few-step Turbo mode

Goal: every image job reports where its time goes; a diffusers step cache on the Anima
transformer cuts s/step; a few-step Anima Turbo mode exists if such weights exist. Each change is
on by default only when the quality gate below passes; otherwise it ships off, with the numbers.

Out of this plan: CFG tail truncation, INT8 Anima, TensorRT (their own specs); MOSS caches
(Spectrum) and the MOSS 8-step DMD LoRA; changing the compile or sage defaults.

Decisions this plan rests on (spec `speed-profile-step-cache-fewstep`, 2026-10-29):

| Decision | Chosen | Rejected |
| --- | --- | --- |
| Order | Measure phases first, then the cache and few-step: sampling is about 75% of a 36 s panel, and the two largest levers are fewer forwards per step and fewer steps | Tuning compile modes first (about 5%) |
| Default | The quality gate decides: caches and distilled weights change the picture, and comic consistency must not pay for speed silently | On by default with a toggle |

## Verified facts (2026-10-29)

Sources: diffusers 0.40.0 as installed (`hooks/first_block_cache.py`, `mag_cache.py`,
`taylorseer_cache.py`, `hooks/_helpers.py`, `models/transformers/transformer_cosmos.py`,
`modular_pipelines/anima/`, `loaders/lora_conversion_utils.py`); the Hugging Face API for
`circlestone-labs` (model list, `circlestone-labs/Anima` @ `f973fc41` tree and README,
`circlestone-labs/Anima-Official-LoRAs` @ `218b5466` tree); the Turbo LoRA's safetensors header,
read with an HTTP range request from the public repository.

| Item | Fact | Effect |
| --- | --- | --- |
| Anima's transformer | `CosmosTransformer3DModel`: no `CacheMixin`, and its block class `CosmosTransformerBlock` is not in diffusers' `TransformerBlockRegistry`. Blocks are called positionally (`hidden_states` first) and return one tensor | The cache hooks need the block registered (`return_hidden_states_index=0`, no encoder output) before they can be applied |
| Cache state per pass | The block caches keep their state in a `StateManager` that raises unless a context is set; stock pipelines wrap each forward in `transformer.cache_context("cond")`. Anima's modular loop (`AnimaLoopDenoiser`) sets none; it runs one forward per guider batch (cond, then uncond: CFG is two batch-1 forwards) | The guider names each pass as it prepares it and resets the cache state at step 0 of every sampling (work item 2) |
| FirstBlockCache | Head block always runs; if its residual changed by less than `threshold` (relative absmean) since the last full step, every other block is skipped and the cached tail residual is added. The decision is `torch.compiler.disable`d (one `.item()` per forward) | Works with any sampler and step count. Cost of a skipped forward: 1 of 40 blocks |
| MagCache | Skips whole forwards by accumulated magnitude ratios; needs `mag_ratios` calibrated per model and schedule, and the step count at apply time (ratios are interpolated) | A calibration per sampler/schedule; re-applied per request when the step count changes |
| TaylorSeer | Default mode keeps Taylor factors for every attention module's output; `use_lite_mode` turns every block into a zero-returning skip and extrapolates only `proj_out`, on a fixed `cache_interval` | See the estimate below |
| Turbo weights | `circlestone-labs` publishes Anima-Turbo v1.0 and v1.1 checkpoints (4,182,230,656 B: the 2B, 28-block model) and `anima-turbo-lora-v0.1`/`v0.2` (148,902,616 B). Nothing for 2.9B. The README: "Distilled version for fast generations. Use at CFG 1 and 8-12 steps" | No 2.9B Turbo checkpoint exists. The official Turbo LoRA is a 28-block LoRA, which reaches 2.9B through the block remap every base LoRA already uses |
| Turbo LoRA header | v0.2, LFS sha256 `1b55e40b…4cd3caf1`: 1016 BF16 tensors, `diffusion_model.blocks.0–27.*` (all attention, MLP and AdaLN projections) in `lora_A`/`lora_B` spelling, plus `diffusion_model.llm_adapter.blocks.0–5.*` (60 tensors); no `alpha` keys | Our key map covers the transformer and the text encoder only, so the adapter keys would be refused as unmatched. diffusers maps `llm_adapter.` to `text_conditioner.`; the key map gets the same |

## Estimates (before any measurement)

The baseline is phase 4's: 1 MP, 30 steps, sage, compiled, 0.917 s/step (two forwards of
about 0.46 s), 7.15 GiB peak allocated; the spec's 36 s panel.

| Phase | Estimate | From |
| --- | --- | --- |
| Text encode | ≤ 1 s (Qwen3-0.6B, two prompts) | Model size |
| Sampling | 27.5 s (30 × 0.917) | Phase 4 |
| VAE decode | 1.4 s tiled | `settings.py` |
| Model move back from RAM | 1.5 s; a load from disk 20–30 s (first job only) | `registry.py` |
| LoRA merge | Seconds on a change of set, 0 when unchanged | Phase 2 |
| Detailer | About 1 s/step on a face crop, 20 steps per face | Phase 6 |
| Remainder (expansion, tagging, saving) | 2–5 s; PixAI on the CPU is 1.8–3.2 s per image | Phase 19.5 |

Step caches, at 1 MP, 30 steps:

| Cache | s/step | Panel | Extra VRAM | Risk |
| --- | --- | --- | --- | --- |
| FirstBlockCache, threshold giving ~40% skipped forwards | 0.92 → ~0.57 | 36 → ~26 s | ~0.1 GiB (head output, head residual and tail residual, 16 MiB each, per pass) | Graph breaks and recompiles under the whole-transformer compile; skipped steps late in the schedule soften detail |
| MagCache at the same skip rate | ~0.56 | ~26 s | ~0.03 GiB | Calibration per sampler/schedule; ratios interpolated across step counts |
| TaylorSeer default | — | — | ~5 GiB (80 attention modules × 2 factors × 16 MiB × 2 passes) | Does not fit beside Anima's 7–8 GiB on a 10 GB card: not run |
| TaylorSeer lite, interval 3 | ~0.35 (2 of 3 steps extrapolated) | ~17 s | Small | Whole-output extrapolation at a fixed interval: the likeliest to blur |

Turbo LoRA on 2.9B: CFG 1 is one forward per step, ~0.46 s/step; 10 steps ≈ 4.6 s of sampling,
a panel ≈ 8–10 s, plus a merge of a few seconds whenever the LoRA set changes. Quality is the open
question: the LoRA was distilled on the 28-block model, and 2.9B's 12 inserted blocks get no
adapter, so the student behaviour may not carry over (blur or burn at CFG 1).

## Work items

### 1. Phase timings on every job

- A per-job recorder (`studio/engine/timing.py`): `phase(name)` adds wall seconds between CUDA
  synchronisations, counted only at the outermost level (a detailer's own sampling counts as
  detailer, not twice); `step()` counts sampling steps. It is a context variable: no-ops outside a
  job, so the engine code needs no extra arguments.
- Recorded: `model load` and `model move` (`ModelRegistry.get` and `offload`), `LoRA merge`
  (`lora.apply`), `text encode`, `VAE encode`, `sampling` with its steps, `VAE decode` (the Anima
  pipeline's top-level blocks, wrapped in `parity.install`), `detailer` (`detail_face.after`).
  The queue adds the job's `total` seconds and its peak allocated VRAM.
- MOSS jobs record the same phase names on the MOSS engine's own functions, which every MOSS job
  calls: `moss.embeds`, `moss.reference_latents`, `moss.sample` with its steps, `moss.decode`, and
  `lora.moss_apply` as `LoRA merge`. SeedVR2's upscale runs in its own process, so its time is one
  `upscale` phase.
- Stored on the job row (`jobs.timings`, JSON, added by the same `ALTER TABLE` pattern as
  `artifacts.adherence`) and returned by `GET /jobs/{id}`. The drawer's job section shows them:
  each phase in seconds, sampling as steps × s/step, the remainder, the peak VRAM.
- `tools/smoke_t2i.py` runs under the same recorder and prints the same lines.

### 2. One step cache on the Anima transformer

- Choice: `tools/step_cache_bench.py` renders the same prompts with each candidate cache at two
  settings on the loaded pipeline (an engine knob the UI does not expose) and prints s/step and the
  mean absolute pixel difference against the uncached render. The fastest at equal quality ships;
  the others are recorded and not built. Measured: MagCache (Outcome).
- `studio/engine/step_cache.py`: registers `CosmosTransformerBlock`, applies MagCache to
  `pipe.transformer` at load (after `lllite.install`, before `compile`, so the traced graph has
  both), with ratios calibrated on Anima-2.9B at euler / sgm_uniform / shift 3, 30 steps.
- Those ratios belong to that trajectory, so the cache is installed idle (a threshold no error is
  under) and skips only inside `active(pipe, steps)`, which t2i sampling enters when the run is
  `eligible`: that sampler, scheduler and shift, full denoise, at least 20 steps (ratios
  interpolated to the step count). A redraw from a source, the face detailer and Turbo's 10 steps
  compute every step.
- The pipeline's guider gets a mixin whose `prepare_models` names the pass about to run (`pass1`,
  `pass2`: CFG's two forwards keep separate cache state) and resets every cache state on the first
  pass of step 0, so a new image never reuses the previous one's residuals.
- diffusers runs every hooked block inside `torch.compiler.disable`, so the whole-transformer
  compile breaks its graph at each block and the blocks run eager, cached or not.
  `step_cache.compile_blocks` compiles each block's own forward where its hook calls it.
- Setting `STUDIO_STEP_CACHE`: the threshold, `0` for off; its default set by the gate. Shown on
  the settings screen with the other engine switches.

### 3. Anima Turbo

- Catalogue and fetch entry `anima-turbo-lora` (v0.2, pinned) into `<data_dir>/models/loras`.
- The LoRA key map adds the text conditioner under `diffusion_model.llm_adapter.`.
- The image window gets a Turbo mode for Anima: it adds the Turbo LoRA at strength 1 and sets 10
  steps and CFG 1; leaving it removes the LoRA and restores the form's default steps and CFG.
- The gate passed it, so a new text-to-image form starts in Turbo when the LoRA is installed
  (a form already being edited, or parameters copied from an image, keep their own mode).

### 4. Quality gate

`tools/speed_gate.py` against the running backend: 8 agent-written prompts × 2 fixed seeds at
1 MP, 30 steps (Turbo: its own steps and CFG), submitted through `POST /jobs` with an `origin`
whose `requested` tags make the app compute tag adherence after tagging. Per configuration: mean
tag adherence (found / (found + missed), in points), mean phase-13 scorer probability, s/step,
panel seconds and peak VRAM from the jobs' timings. One grid: a row per prompt and seed, a column
per configuration, the prompt written under each row.

Rule: a change is on by default only if mean tag adherence drops at most 3 points against the
baseline and the agent sees no artefact in the grid; otherwise it ships off with the numbers.

## Checks

Automated (no GPU):

- The recorder: nested phases count once at the outermost level, steps are counted, nothing is
  recorded outside a job; the queue stores `timings` on the job; an old database gains the column.
- The cache hook on a fake transformer of real `CosmosTransformerBlock`s: inside `active()`, the
  first fifth of the steps compute, then at most three skip in a row, and a skipped step runs no
  block; outside it every step computes and the threshold returns to idle; the two guider passes
  keep separate state; step 0 starts empty; `eligible` holds only on the calibrated trajectory;
  `remove` takes every hook off; after `compile_blocks` every computed block runs through its
  compiled forward.
- The key map accepts `diffusion_model.llm_adapter.*` against a text conditioner; the setting
  validates the threshold.
- Frontend: the timings line and the Turbo preset as unit tests; `npm test`, `tsc -b`, build.

Live, through the app (scratch data dir, backend 8765, Vite 5173, visible Chrome over CDP): an
image job's drawer shows its phases; the settings screen shows `STUDIO_STEP_CACHE`; Turbo mode sets
steps and CFG and adds the LoRA chip; the gate's numbers come from these jobs. The node.exe on
5173 is killed by PID afterwards.

## Outcome

Measured 2026-10-29/30 on the RTX 3080 10 GB: compiled, sage, 1 MP (1024²), 30 steps, CFG 4.5,
euler / sgm_uniform, through the app on a scratch data dir unless said otherwise.

### Before and after

Jobs generated from the image window in the browser (CDP DOM events), steady state (the model
already loaded and compiled), timings read from each job's drawer:

| Configuration | s/step | Sampling | Panel (job total) | Peak VRAM |
| --- | --- | --- | --- | --- |
| Before: no cache (`STUDIO_STEP_CACHE=0`) | 0.962 | 28.8–28.9 s | 35.0 s | 8.21 GiB |
| After: MagCache 0.06, the new default | 0.440 | 13.2 s | 19.2 s | 8.23 GiB |
| Turbo (10 steps, CFG 1), the new form default | 0.494 | 4.9 s | 10.7 s | 8.24 GiB |

A panel is 2.2x faster with the cache and 3.3x with Turbo. The cache adds no measurable VRAM
(+0.02 GiB). A first job after a start adds a 15 s model load and the compile (63 s in all).

### Where a panel's time goes

The phases of a cache-off baseline job, against the estimates:

| Phase | Measured | Estimate |
| --- | --- | --- |
| Model move (Anima back from RAM) | 1.3–1.9 s, on every job | 1.5 s, on a model switch |
| Text encode | 0.2 s | ≤ 1 s |
| Sampling | 29.1 s (0.971 s/step) | 27.5 s |
| VAE decode | 1.1 s | 1.4 s |
| Tagging (PixAI, CPU) | 2.5 s | 2–5 s |
| Other | 0.4 s | — |
| First load from disk | 15.3 s | 20–30 s |
| LoRA merge (Turbo LoRA, on a change of set) | 0.4–1.7 s | seconds |
| Face detailer (one face, pose LLLite on) | 23.9 s | ~20 s |

The model move on every job means Anima leaves the GPU between jobs. That is a fixed 1.5 s of
each panel and a lead for a later plan. It is not changed here. Tagging runs on the CPU and once
took 239 s while the host was busy, so the gate reads medians. `tools/smoke_t2i.py` (direct, no
app) printed text encode 0.78 s, sampling 27.12 s (30 × 0.904 s/step), VAE decode 1.05 s, total
28.96 s, peak 8.28 GiB.

### Step cache choice (`tools/step_cache_bench.py`)

Four prompt/seed cases, against the uncached render. This is the mean absolute pixel difference
(0–255). The bench loads Anima without the shipped cache, so the reference is uncached and each
candidate runs alone with its own settings. `active()` changes only the cache that `install` put
on the transformer. Each candidate's blocks are compiled as the app compiles them. The run below
is from 2026-10-30, after review: its calibration reproduced `RATIOS` exactly.

| Cache | s/step | Speed-up | Pixel diff |
| --- | --- | --- | --- |
| none | 0.929 | 1× | 0 |
| TaylorSeer lite, interval 2 | 0.529 | 1.75× | 19.9 |
| TaylorSeer lite, interval 3 | 0.401 | 2.32× | 22.5 |
| FirstBlockCache 0.05 | 0.747 | 1.24× | 12.7 |
| FirstBlockCache 0.08 | 0.560 | 1.66× | 22.2 |
| FirstBlockCache 0.12 | 0.430 | 2.16× | 27.9 |
| MagCache 0.06 | 0.450 | 2.06× | 14.6 |
| MagCache 0.12 | 0.426 | 2.18× | 14.6 |

In the bench grid, MagCache kept every composition. FirstBlockCache from 0.08 and both TaylorSeer
settings redrew the castle and the outfits. TaylorSeer's default mode was not run: its estimate
(~5 GiB) does not fit beside Anima.

MagCache ships at 0.06, diffusers' default and the threshold the gate measured. 0.12 skips one
more late step (17 of 30, step 25), which is 5% faster at the same pixel difference. Moving the
default there needs its own gate run.

The first bench, before this design, ran every candidate with eager blocks and ranked them the
same way: MagCache 0.06 0.576 s/step at diff 13.7, FirstBlockCache 0.08 0.543 at 22.2,
TaylorSeer 3 0.376 at 22.5.

On the calibrated 30-step trajectory, MagCache at 0.06 skips 16 of 30 steps:
`CCCCCC SSSC SSSC SSSC SSSC SSC SC SC CC`, with C computed and S skipped. 14 computed steps ×
0.962 s ≈ 13.5 s, against 13.2 s measured. Off that trajectory it computes every step. Once its
blocks were compiled, an idle cache costs nothing: Turbo samples at 0.494 s/step with the cache
installed and 0.502 without.

### Quality gate (`tools/speed_gate.py`)

The 8 prompts × seeds 101 and 202 at 1 MP, 16 jobs per configuration. Tag adherence is in points
(found / (found + missed)). The scorer is the phase-13 provisional scorer's mean probability.

| Configuration | Adherence | Δ | Scorer | s/step | Panel | Peak |
| --- | --- | --- | --- | --- | --- | --- |
| Baseline | 92.4 | — | 0.863 | 0.971 | 34.9 s | 8.22 GiB |
| MagCache 0.06 | 92.5 | +0.1 | 0.873 | 0.453 | 19.5 s | 8.54 GiB* |
| Turbo LoRA, 10 steps, CFG 1 | 90.8 | −1.7 | 0.847 | 0.503 | 10.1 s | 8.52 GiB* |

\* These two runs followed a pose-control job whose LLLite weights stay loaded (+0.3 GiB). The
cache's own cost is the 0.02 GiB in the table above.

An earlier run, before `compile_blocks`, gave MagCache 90.9 (−1.6) at 0.573 s/step and Turbo
92.4 (−0.1) at 0.502. Turbo's images were the same in both runs, so the 1.6-point move is the
tagger's own spread between runs.

The grid ([assets/1-gate-grid.webp](assets/1-gate-grid.webp): a row per prompt and seed, columns
baseline / MagCache / Turbo) shows no artefact in either change:

- MagCache keeps every composition and pose and changes small details: a hand raised in #0 seed
  101, a castle spire, an eye colour in #6. In full-resolution crops of the bed and the chibi
  rows the line work and texture match the baseline, with no softening.
- Turbo is clean and sharp, with no blur or burn at CFG 1 on 2.9B. It restyles more: brighter
  colour, other characters for the same seed. In #6 seed 202 it drew a full-size maid with a
  small chibi beside her, not a chibi.

Both pass the rule, so both are on by default:

- `STUDIO_STEP_CACHE` defaults to 0.06.
- A new text-to-image form starts in Turbo when the LoRA is installed.

### Turbo weights

`circlestone-labs` publishes no 2.9B Turbo; both its Turbo checkpoints are the 2B model. The
official `anima-turbo-lora-v0.2` (2B, 28 blocks) reaches 2.9B through the base block remap. Its
`llm_adapter` keys patch the text conditioner. Its fetch entry is `anima-turbo-lora`, pinned to
`218b5466`. The spec asked for a 2.9B checkpoint or LoRA. It got the official LoRA on the remap,
and that passed the gate.

### Live checks

All live checks ran in visible Chrome over CDP, with no OS input:

- The settings screen shows `STUDIO_STEP_CACHE` with its help text and the 0.06 default. Setting
  it there wrote the scratch env file, and `POST /restart` (the screen's button exists only in the
  Tauri shell) applied it.
- In the image window, Turbo turns 30 steps / CFG 4.5 / no LoRA into 10 / 1 / the Turbo chip, and
  back again. A fresh form opens in Turbo.
- The drawer's Time section lists each phase, sampling as steps × s/step, the remainder and the
  peak VRAM ([assets/1-drawer-timings.webp](assets/1-drawer-timings.webp)).
- With the cache on, a pose-controlled t2i job completed: an LLLite inside the cached, compiled
  blocks, with the face detailer. Sampling took 14.0 s and the detailer 23.9 s. The output
  follows the extracted pose.
- Afterwards the Vite node.exe on 5173 (PID 59732) was killed by PID and the port is free. The
  scratch backend and scratch Chrome were stopped too.

### After review (2026-10-30)

These checks ran in the browser on the same scratch setup:

- A fresh form opens in Turbo (10 steps, CFG 1, the Turbo chip). Removing the Turbo chip with its
  ✕ leaves Turbo, as the button does: 30 steps, CFG 4.5, no chip. Adding the Turbo LoRA as a chip
  (from the picker or the LoRA screen) enters Turbo.
- With eight LoRAs chosen, the Turbo button is disabled and its tooltip reads "8 LoRAs are already
  selected: remove one to make room for the Turbo LoRA". Clicking it keeps the eight. With seven,
  Turbo turns on and puts its LoRA first among eight.
- MOSS jobs report their phases. The engine's encode, reference encode, sampling, decode and LoRA
  patch are timed where every MOSS job calls them.
  - MOSS Base, first job: model load 155.1 s, text encode 39.6 s, sampling 85.5 s
    (50 × 1.711 s/step), VAE decode 2.6 s, peak 6.00 GiB.
  - MOSS SFT: model load 50.6 s, sampling 85.5 s (50 steps), VAE decode 0.7 s. It shows no text
    encode line: the same prompt's encoding was reused.
- A SeedVR2 upscale runs as its own process. Its time is one `upscale` phase, not `other`.
- The Vite node.exe on 5173 (PID 34164) was killed by PID. The backend and Chrome were stopped.
