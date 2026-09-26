# Phase 8 — image to video with Wan2.2 (DaSiWa Lightspeed)

Goal: on any image, press "Animate", describe the motion in a few words (or let the LLM write it
from the image), and get a 5-second clip from the DaSiWa Wan2.2 I2V experts, with LoRAs per expert.
Two fixes for the too-smooth look of distilled Wan are built in: stronger motion at generation, and
an optional cel-animation frame hold afterwards. A "text to video" recipe chains Anima, Wan and
optionally SeedVR2 in one job. This is the first model that does not fit the card, so the engine
learns quantized weights, block swapping and RAM residency here.

This phase adds the engine's quantized linear, the offload path and RAM-aware residency, two
pipelines (`i2v.wan22`, `video.retime`), the recipe layer with its first recipe, and Wan LoRAs.

Decisions this phase rests on (decision log in `0-overview.md`, 2026-09-25):

| Decision | Chosen |
| --- | --- |
| F5 Wan model | DaSiWa Wan2.2 I2V 14B Lightspeed BoundBite v10, High + Low, both required |
| F5 Wan LoRA | Strength per expert on one chip; pairs found by `high`/`low` in file names; a one-sided LoRA goes to its expert only |
| F5 Wan defaults | First frame plus an optional last frame; 480p class at the source ratio, 81 frames, 16 fps; all user-changeable |
| F5 over-smooth motion | Both: stronger motion at generation, and a post-process frame hold (twos / threes / variable) |
| F5 t2v | Recipe: Anima first frame → Wan i2v (the first recipe), plus H3 T2VA in phase 9 |
| F5 video prompt | The F2 adapter writes it from the source's prompt, its WD tags and a short idea; off = typed by hand |
| F4 invocation | "Upscale when done" as a recipe option |
| Model file location | Read in place from the ComfyUI folders for now |

Privacy boundary: tests use synthetic tensors and files; the Wan and LoRA files are opened only for
their tensor layout (key names, dtypes, shapes), never for LoRA training metadata; live checks use
agent-generated first frames and agent-written motion ideas.

## Verified facts (2026-09-25)

| Item | Fact | Effect |
| --- | --- | --- |
| The experts | `ComfyUI/models/diffusion_models/DasiwaWAN22I2V14BLightspeed_boundbite{High,Low}V10.safetensors`, 13.53 GiB each. Metadata `quantization.bits` FP8, tool `darksidewalker/dasiwa-wan2.2-master`. Per linear: `weight` `F8_E4M3`, `weight_scale` `F32` scalar, `comfy_quant` `U8` = `{"format": "float8_e4m3fn"}`; biases and norms `F16`. Keys `model.diffusion_model.blocks.{0..39}.…` | Scaled FP8, one scale per tensor: `W = weight.to(bf16) · scale`. Stored FP8 in RAM, computed in bf16 (Ampere has no FP8 math) |
| The author's settings (Civitai model 1981116, BoundBite v10 versions 2761725 / 2761870) | 4 steps, CFG 1, Euler with `simple` or `linear_quadratic`; "go-to": 0.52–0.83 MP, `linear_quadratic`, 4 steps, 16 fps, sigma shift 5, 81 frames ≈ 5 s. LoRAs at 0.3–1, one or two per expert pair. Negative prompts do nothing at CFG 1. 480p "only for fast samples", blurs fine detail | Defaults: 4 steps, CFG 1, euler + linear_quadratic, shift 5. The 480p default is the user's decision; the budget field lets it rise to 0.83 MP |
| Other files | `text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors` (6.27 GiB), `vae/Wan2.1_VAE.safetensors` (0.47 GiB). No CLIP vision is needed by Wan2.2 I2V A14B | The tokenizer (`google/umt5-xxl` files) comes from `Wan-AI/Wan2.2-I2V-A14B-Diffusers`, tokenizer folder only |
| diffusers | `WanImageToVideoPipeline` in 0.40.0 has `transformer_2`, `boundary_ratio` (high expert for timesteps ≥ `boundary_ratio · 1000`), `guidance_scale_2`, `last_image` (first + last frame), `num_frames` 81, 480×832 defaults; modular `Wan22Image2VideoBlocks`. `loaders/single_file_utils.py` has `convert_wan_transformer_to_diffusers` and `convert_wan_vae_to_diffusers` | Key conversion is reused; the quantized tensors ride along under the converted names |
| comfy-kitchen | PyPI `comfy-kitchen` 0.2.35, Apache-2.0, a `cp312-abi3-win_amd64` wheel; it holds ComfyUI's quantized layouts and kernels (FP8, INT8 tensor-wise, ConvRot) | A candidate for the quantized linear, measured against a plain eager dequantize (work item 1) |
| Slow-motion fix (PainterI2V, `princepainter/ComfyUI-PainterI2V`, no licence file) | On the i2v conditioning latents: `diff = later − first`, `scaled = first + (diff − mean(diff)) · amplitude + mean(diff)`, clamp ±6; amplitude 1.15 default, 1.0–2.0 | Re-implemented from the idea (a few lines of arithmetic), not copied |
| Token count | 832×480, 81 frames: 21 latent frames × 52 × 30 ≈ 32.8k tokens per forward | Fits in activations on 10 GB with the expert's blocks swapped in and out |
| RAM budget | 64 GB: both experts 27 GB (FP8), umT5 6.3 GB, VAE 0.5 GB, Anima offloaded ≈ 7 GB plus LoRA backups up to 5.7 GB | ≈ 46 GB resident is possible; H3 (phase 9, ≈ 45 GB) cannot sit beside Wan, so residency becomes RAM-aware |

## Scope

In:

- `engine/quant.py`: a quantized `Linear` for ComfyUI's `float8_e4m3fn` layout (phase 9 adds INT8 ConvRot)
- Loading the DaSiWa experts, umT5 and the Wan VAE from ComfyUI-format files
- Block-level offload with CUDA streams for the experts; umT5 run once per job, then released
- RAM-aware residency in `ModelRegistry`
- `i2v.wan22`: first frame, optional last frame, expert switch, motion amplitude, optional CFG on
  the high expert, LoRAs per expert, LLM-written motion prompt
- `video.retime`: frame hold on twos, threes or variable, as a follow-up and as an i2v option
- Recipe layer and `t2v.anima_wan` with "upscale when done"
- Wan LoRAs: classification (phase 2 already tells `wan` apart), high/low pairing, runtime application

Out:

- Official Wan2.2 GGUF, T2V-A14B, TI2V-5B, Animate-2 (replaced by DaSiWa, decision log)
- Frame interpolation (dropped before the comic)
- Wan Animate / reference-video driving

## Repository changes

```
backend/studio/
  engine/quant.py            new: QuantLinear, comfy_quant parsing, eager dequant (+ kitchen if chosen)
  engine/wan.py              new: load experts / umT5 / VAE from ComfyUI files, offload setup
  engine/registry.py         RAM-aware residency; offload by group; helpers released after use
  engine/lora.py             wan family: pairing, runtime patches on QuantLinear
  engine/llm.py              video_prompt()
  pipelines/i2v_wan22.py     new
  pipelines/video_retime.py  new
  recipes/base.py            new: Recipe contract, ctx.step
  recipes/t2v_anima_wan.py   new
  jobs/queue.py              ctx.step saves each step's outputs as they come
settings.py                  wan file paths (temporary in-place), wan tokenizer dir
tools/fetch_models.py        entry: wan-tokenizer
tools/smoke_i2v.py           new: timing, VRAM, RAM
frontend/src/
  AnimatePanel.tsx           new: i2v form (source, last frame, idea, LoRA pairs, hold)
  LoraChips.tsx              Wan pairs with High / Low strengths
  Gallery.tsx                "Animate", "Hold frames" actions; recipe steps grouped in the drawer
requirements.txt             comfy-kitchen pinned, only if work item 1 picks it
```

## Work items

### 1. Quantized linear (`engine/quant.py`)

`QuantLinear(nn.Module)` holds `weight` (FP8), `scale` (float32 scalar), `bias`, and a `format`.
Forward: `F.linear(x, dequant(weight, scale).to(x.dtype), bias)`, plus the runtime LoRA terms of
work item 6. `from_comfy(state, prefix)` reads `comfy_quant` (JSON bytes) and refuses formats it
does not implement, naming them. Phase 9 adds `int8_tensorwise` with `convrot`.

Measure, then decide (`tools/smoke_i2v.py`):

| Implementation | What |
| --- | --- |
| Eager | `weight.to(bfloat16) * scale` per call, then `F.linear` |
| Eager + compile | The same inside the compiled block, so the cast fuses |
| comfy-kitchen | Its FP8 layout ops |

Pick the fastest at equal output (max abs diff vs a bf16 reference layer ≤ bf16 rounding). If
kitchen wins, pin it; otherwise it is not added.

### 2. Loading (`engine/wan.py`)

- Transformer: read the header, strip `model.diffusion_model.`, run diffusers'
  `convert_wan_transformer_to_diffusers` on the key names, and build `WanTransformer3DModel` from
  the I2V-A14B config on the meta device. Each target `Linear` is replaced by a `QuantLinear`
  filled from the file (mmap, no copy until pinned). Any key left over or missing fails the load
  with the list.
- umT5: the fp8-scaled file through the same quant path into transformers `UMT5EncoderModel`
  (layout checked at implementation; a mismatch means converting names first). It runs on the GPU
  once per job and is released from VRAM right after encoding; its RAM copy stays resident.
- VAE: `convert_wan_vae_to_diffusers` → `AutoencoderKLWan`, bf16, tiled decode on.
- Every path passes through `Settings.comfy_models_dir` with the phase 5 "temporary" comment.

### 3. Offload and residency

- Each expert: diffusers group offloading at block level (`enable_group_offload`, `use_stream=True`,
  one block per group) with pinned host memory, so block `i+1` copies while block `i` computes.
  Measured: s/step pinned vs pageable, and how many blocks can stay resident (a `resident_blocks`
  knob) before the 10 GB ceiling.
- Only one expert is on the GPU at a time: the switch at the boundary offloads the high expert's
  resident blocks before the low expert's arrive.
- `ModelRegistry`: models are named groups (`anima-2.9b`, `wan22-i2v`, and later `minimax-h3`),
  each with a RAM size. `get(name)` keeps its signature. Before loading a group that does not fit
  in the RAM budget (`Settings.ram_budget_gb`, default 52), it drops the least recently used other
  groups from RAM. Anima's LoRA backups count toward its size. The `before_gpu` gate (local LLM)
  applies to every move onto the GPU, as in phase 3.
- `torch.compile` for the Wan blocks is off by default here and measured once: compile time vs
  s/step gain for a 4-step job. On only if the whole job gets faster.

### 4. `i2v.wan22`

Request:

| Field | Default | Note |
| --- | --- | --- |
| `source` | — | Image Artifact, the first frame |
| `last` | `None` | Optional image Artifact, the last frame |
| `prompt` | `""` | Motion and camera, natural language. Blank only with `expand` |
| `negative_prompt` | Wan's default | Has no effect at CFG 1; kept for CFG > 1 |
| `megapixels` | 0.4 | 0.2–0.83; size from the source's ratio, sides multiple of 16 (480p class = 832×480 at 16:9) |
| `frames` | 81 | `4n + 1`, 17–161 |
| `fps` | 16 | 8–30; the rate the file is written at |
| `steps` | 4 | 1–40 |
| `cfg` | 1.0 | Low-noise expert |
| `cfg_high` | 1.0 | High-noise expert; > 1 gives motion more room at twice the cost for those steps |
| `sampler`, `scheduler`, `shift` | euler, linear_quadratic, 5.0 | The phase 1 samplers |
| `boundary` | 0.9 | Switch to the low expert when the timestep drops below `boundary · 1000` (the I2V-A14B config value) |
| `motion_amplitude` | 1.15 | 1.0–2.0; 1.0 is off |
| `loras` | `[]` | Up to 4 `WanLoraRef {name, strength_high, strength_low}` |
| `hold` | `none` | `none` / `twos` / `threes` / `auto`: runs `video.retime` after (work item 7) |
| `expand` | `None` | `{idea, provider, model}` (work item 5) |
| `seed` | drawn | |

Run: encode the prompt with umT5; VAE-encode the first frame (and the last) into the i2v
conditioning latents as diffusers does; apply `motion_amplitude` to the conditioning latents after
the first frame (PainterI2V's arithmetic, above); sample with `KSampler` over the high expert, then
the low expert, switching at `boundary`; decode tiled; write frames to MP4 at `fps` (H.264, CRF 16)
into the job scratch folder; return a `file` Output with `parents = [source]` (and `last`).
Progress counts steps across both experts; cancel is checked per step and per decode tile row.

### 5. Motion prompt from the LLM

`Expander.video_prompt(target, source_prompt, wd_tags, idea, provider, model) -> str`: one English
paragraph for Wan (subject, action, how it moves, camera move, pace), a JSON schema
`{prompt: string}` enforced as in phase 3, Korean ideas translated first on the local path, the
local model moved in while the video models wait in RAM through the same `free_gpu` gate. Inputs:
the source's stored prompt when it has one, its WD tags (phase 5 tagger), and the idea. The
instruction asks for visible motion and a pace word ("quickly", "snaps", "whips"), because
distilled Wan drifts toward slow motion. Stored params carry the written prompt and
`expand: null`, plus an `origin` as in phase 3, so a copy reproduces without an LLM.

### 6. Wan LoRAs

- Classification exists (`wan` family, phase 2). Each file also records whether it targets the
  high or the low expert: from `high` / `low` (case-insensitive, as a word or `_H`/`_L` suffix) in
  the name; neither → both.
- Pairing: names equal after removing the high/low token form one pair; the chip shows the pair
  with two strengths. A one-sided file shows one strength and applies to its expert only.
- Application: runtime, inside `QuantLinear`: `y += s · (x @ Aᵀ) @ Bᵀ · alpha / rank` per touched
  layer, with `A`, `B` on the GPU in bf16 for the job. Reason: merging into FP8 weights would
  either re-quantize (lossy, drifts with every switch) or need 27 GB of backups; runtime terms cost
  two small matmuls per touched layer and switch instantly. This differs from phase 2's merge for
  Anima on purpose, and is recorded in the decision log when the phase lands.
- Key map: `diffusion_model.blocks.{i}.{self_attn.q,…,ffn.0,ffn.2}` → the converted diffusers names;
  unmatched keys refuse the LoRA with the list, as phase 2.

### 7. `video.retime` (frame hold)

Request `{source (video), mode: twos | threes | auto, fps_out = 24, threshold = auto}`. Output is a
video at `fps_out` in which each "drawing" is held for 2 or 3 output frames; the drawing shown at
output time `t` is the source frame nearest to the drawing's own time. `auto` measures motion per
source frame (mean absolute luma difference to the previous frame): segments above the threshold
(default: the clip's 70th percentile) are held on twos, the rest on threes, with segments at least
6 output frames long so the rhythm does not flicker. Audio, when present, is copied unchanged, so
duration is preserved. `parents = [source]`.

As an i2v option (`hold`), the raw clip is saved first and the held clip saved as its child, so the
user can compare and keep either.

### 8. Recipe layer and `t2v.anima_wan`

`Recipe` has the same shape as a pipeline (`name`, `Request`, `run(req, ctx)`), and `ctx.step(name,
request) -> list[int]` validates `request` against that pipeline, runs it inline in the same GPU
job, saves its outputs at once (they appear in the gallery while the recipe continues) and returns
the new Artifact ids. Recipes never import pipelines; they name them. `parents` chain naturally
because each step's request names the previous step's ids. Cancel stops the current step, and the
saved steps stay.

`t2v.anima_wan` request: `image` (a `t2i.anima` request without `batch`), `video` (an
`i2v.wan22` request without `source`), `detail_faces: bool`, `upscale: bool` (runs
`upscale.seedvr2` at ×2 on the clip), `hold`. Anima runs, then is offloaded to RAM, then the Wan
experts load; the registry's residency decides what stays in RAM.

### 9. Frontend

Follow `design-pass`; record in `DESIGN.md`.

- "Animate" on an image opens `AnimatePanel`: first frame (the image), last frame (optional, pick
  from the gallery), idea box with the LLM toggle and provider, LoRA pairs, the defaults of work
  item 4 with an "advanced" fold for `cfg_high`, `motion_amplitude`, `boundary`, and the hold mode.
- "Text to video" in the generate bar: the t2i form plus the video fields and the upscale toggle;
  it submits `t2v.anima_wan`.
- The drawer groups a recipe's Artifacts under its job and shows each step's parent.

## Checks

Automated (no GPU):

- `QuantLinear` on synthetic FP8 weights and scales: output equals `F.linear` with the dequantized
  bf16 weight; an unknown `comfy_quant` format is refused by name.
- Loader on a synthetic 2-block Wan-shaped checkpoint in ComfyUI layout: keys convert, a missing or
  extra key fails with the list.
- Registry residency with fake groups and a small budget: loading a third group drops the least
  recently used; the `before_gpu` gate runs on every GPU move.
- Expert switch: with a fake schedule, the high expert serves timesteps ≥ `boundary · 1000` and the
  low one the rest, exactly once each in order.
- Motion amplitude on synthetic latents: amplitude 1.0 is identity; the mean over (C, H, W) of the
  difference is preserved at any amplitude.
- Wan LoRA pairing: `x_high.safetensors` + `x_low.safetensors` → one pair; `y_HIGH_v2` and
  `y_LOW_v2` → one pair; `z.safetensors` → both experts; runtime LoRA equals a merged reference on a
  toy layer within bf16 tolerance.
- `video.retime`: a synthetic 16 fps clip with numbered frames → twos at 24 fps shows each drawing
  exactly twice and the right source numbers; `auto` never makes a segment shorter than 6 frames;
  duration within one frame of the source; audio stream kept.
- `frames` 80 → 422; `megapixels` 1.0 → 422.
- Recipe with fake pipelines: steps save in order, parents chain, a cancel in step 2 keeps step 1's
  Artifact.
- `video_prompt` with the fake Gemini of phase 3: schema enforced, Korean translated on the local path.

GPU, by hand (`tools/smoke_i2v.py`):

- Quant implementation choice (work item 1) and compile on/off.
- 832×480, 81 frames, 4 steps: s/step per expert, total time, peak VRAM, process RAM; pinned vs
  pageable; `resident_blocks` sweep.
- One-forward parity against ComfyUI through the phase 4 harness: the same latents, timestep and
  conditioning into the ComfyUI `WAN22` model loaded from the DaSiWa file and into ours: mean abs
  diff recorded.
- Motion A/B with agent-written prompts: amplitude 1.0 / 1.15 / 1.3 × `cfg_high` 1.0 / 2.0, and each
  hold mode. The user judges them and sets the defaults; the chosen values go into the Outcome.

Live: in the app, animate an agent-generated image with an LLM-written motion prompt; with a last
frame; with one Wan LoRA pair; run the text-to-video recipe with upscale on; hold a clip on twos.
The user judges the videos.

## Exit criteria

- All automated checks green.
- Speed, VRAM, RAM and parity numbers in the Outcome section; the quant and compile decisions taken.
- Motion defaults set from the user's A/B choice.
- The live run done.

## Risks

| Risk | Signal | Fallback |
| --- | --- | --- |
| Pinned 27 GB is refused or slows Windows | `cudaHostAlloc` failure, or the desktop stutters | Pin only the active expert; pageable for the other |
| umT5 file layout does not fit transformers | Missing keys at load | Convert names from ComfyUI's `comfy/text_encoders/t5.py` layout; the official bf16 umT5 from the Diffusers repo as a fallback download |
| Block swap too slow | > 60 s per step | Keep more blocks resident at lower resolution; Q8 GGUF of the same DaSiWa release (author's own) as a second option |
| Motion fixes make limbs smear | User rejects all A/B variants | Keep amplitude 1.0 default, and rely on the hold post-process |
| Runtime LoRA terms break the compiled graph | Recompiles per LoRA change | Keep compile off for Wan (the default) |

## Outcome

Measured 2026-09-26 on the RTX 3080 10 GB with 64 GB of RAM. Every prompt and motion idea is the
agent's own, and the agent looked only at clips it made.

### Automated checks

247 backend tests and 16 frontend tests pass; the frontend type-checks. `test_video_wan.py` (31
tests) covers the list in Checks, plus: the raw clip yielded (and so saved) before its hold runs,
a cancel between recipe steps never starting the next, a first frame's ratio kept against the
side bounds (beyond 16:1 refused), the tiny checkpoint written in ComfyUI layout by a reverse
rename, LoRA backups counting toward residency, free RAM (not only the budget) forcing a drop,
another family dropped before anything moves, both experts unpinned when Wan leaves the GPU and
when a clip fails, a one-frame remainder in `auto` hold absorbed into the last drawing, and a
Wan LoRA refused by Anima. `test_upscale.py` adds: a clip upscales with nothing resident, an image
with the models kept in RAM. `request.test.ts` pins the text-to-video request (`t2vRequest`).

### Decisions taken

| Item | Decision | Why |
| --- | --- | --- |
| Quant | Eager `QuantLinear`: FP8 in RAM, `W = weight · scale` per layer, `F.linear` in bf16 | Ampere has no FP8 matmul (comfy-kitchen's path needs sm_89+). Per-forward cost is the H2D copy, not the cast |
| Compile | Off, not run | Estimated: a forward is 27 s of which the 13.5 GB copy per expert is the floor at PCIe 4.0; compile can fuse only the cast |
| `resident_blocks` | 0 (every block streams), not swept | Estimated: the card's peak is 8–9 GiB with 0 resident; each resident block costs ~0.35 GB and saves < 0.1 s |
| Pinning | Only the running expert, released when a clip ends | Windows counts pinned RAM as "shared GPU memory"; with both pinned the task manager showed 47 GB shared and the user flagged it. Unpinned between jobs: 86 MB shared. Re-pinning costs ~0.1 s |
| Tokenizer | umT5's SentencePiece model from the file itself (`spiece_model`) | Same as ComfyUI; no download |
| Residency | Anima and Wan never together: fetching one drops the other; a video upscale drops everything | See the RAM finding below; user choice |
| Motion defaults | `motion_amplitude` 1.15, `cfg_high` 2.0 | The user's A/B (`artifacts/smoke-i2v/ab-grid.jpg`) |
| i2v size | The first frame's ratio at `megapixels`, sides rounded to 16; no ratio picker | User requirement |

Parity against ComfyUI was not run: the privacy boundary forbids running ComfyUI in any form. If
wanted, it is a check for the user to run and report.

### GPU numbers (`tools/smoke_i2v.py`, 848×480, 81 frames, 4 steps)

| Check | Result |
| --- | --- |
| Wan load (both experts, umT5, VAE) | 92–124 s cold; 204 s when Anima was also in RAM |
| System RAM held by the group | 33.7 GiB (`WAN_RAM_GB` 34) |
| One expert forward | 26.7–28.5 s |
| Clip, `cfg_high` 1.0 | 142–149 s, card peak 7.8–8.4 GiB |
| Clip, `cfg_high` 2.0 (shipped) | 224–230 s, card peak 9.0 GiB |
| Hold (twos / threes / auto) | 0.8–1.1 s per clip |

### RAM finding

In the first live recipe run, the registry moved Anima (7 GB) into RAM when Wan (34 GB) was
already resident, because the 52 GB budget was checked only on loads, not on the move off the GPU.
Free RAM fell to 0.7 GiB and the job stalled for 4.5 minutes while Windows paged. Fix, by user
choice: groups have a family, and fetching one drops every resident group of another family
first. The cost: an image after a clip loads Anima from disk again (the rerun's image step took
90 s from a cold Anima, against ~30 s warm).

### Live run in the app

A scratch data dir whose `models/` links each model folder except `loras`, plus a synthetic Wan
LoRA pair (`synthetic-motion_{high,low}`, rank 4). Driven in the browser; results read from the
API; clips judged as frame strips.

| Job | Result |
| --- | --- |
| Animate an agent image, motion prompt typed | Clip 848×480, 81 frames, 16 fps |
| Last frame + the LoRA pair (H/L strengths) | Clip with parents first and last; the pair resolved to one chip |
| Motion prompt from a Korean idea (Gemini) | English motion prompt, idea kept in `origin`; clip done |
| Recipe, upscale on, hold twos | Image #5 1360×768 → clip #6 848×480 → upscaled #7 1696×960 → held #8 24 fps, 5.08 s. One coherent push-in; the held copy matches frame for frame. It ran into the RAM stall above |
| Hold frames from the drawer on clip #6 | Artifact #9, `video.retime` twos, 24 fps, parent #6 |
| Recipe again, with the family drop | 828 s: image #10 80 s (cold Anima), Anima dropped in 2 s, clip #11 381 s (Wan load 154 s), upscale #12 357 s, hold #13 5 s. No stall. The clip turns and cuts to a close-up mid-way, the umbrella changing colour: the motion prompt asked for a lot |
| Wan alone from #10, a small motion | Clip #15 346 s (load 115 s): tilts the umbrella and smiles; stable |

Free RAM, sampled every second (idle: 45.7 GiB of 63.8): an upscale alone never goes below 39.6
GiB; a Wan clip holds 11.5 GiB free while sampling (the 34 GiB of the group), and dips to 5.6 GiB
during the load. In the recipe the dip reached 0.7 GiB, with no stall. The extra ~6 GiB is the
load's read of each file through a memory map, which Windows counts as in use until it closes;
file-backed pages can be discarded without paging, unlike Anima's 7 GB before the fix. That split
is an inference, not measured.

The one visible miss: the prompt said red eyes and the close-up shows violet ones. That comes from
Anima's first frame, not from Wan.

Also observed: `POST /jobs` took ~20 s to answer while Wan was loading; the cause was not
traced. Not fixed in this phase.
