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
- Setting `STUDIO_STEP_CACHE`: the threshold, `0` for off; its default set by the gate. Shown on
  the settings screen with the other engine switches.

### 3. Anima Turbo

- Catalogue and fetch entry `anima-turbo-lora` (v0.2, pinned) into `<data_dir>/models/loras`.
- The LoRA key map adds the text conditioner under `diffusion_model.llm_adapter.`.
- The image window gets a Turbo mode for Anima: it adds the Turbo LoRA at strength 1 and sets 10
  steps and CFG 1; leaving it removes the LoRA and restores the form's default steps and CFG.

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
  `remove` takes every hook off.
- The key map accepts `diffusion_model.llm_adapter.*` against a text conditioner; the setting
  validates the threshold.
- Frontend: the timings line and the Turbo preset as unit tests; `npm test`, `tsc -b`, build.

Live, through the app (scratch data dir, backend 8765, Vite 5173, visible Chrome over CDP): an
image job's drawer shows its phases; the settings screen shows `STUDIO_STEP_CACHE`; Turbo mode sets
steps and CFG and adds the LoRA chip; the gate's numbers come from these jobs. The node.exe on
5173 is killed by PID afterwards.

## Outcome
