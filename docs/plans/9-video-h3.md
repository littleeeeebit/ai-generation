# Phase 9 — MiniMax H3: video with sound, four modes

Goal: MiniMax H3 (the DaSiWa Hybrid v2 fine-tune) runs locally in all four of its modes: from a
first frame (I2VA), between a first and a last frame (FL2VA), from text alone (T2VA), and from up
to nine reference images (Ref2VA). It makes a stereo soundtrack in the same pass, dialogue
included, with a mute option. LoRAs apply in every mode, the turbo LoRA among them. H3 is a 33B
transformer with a 32B text encoder, so on a 10 GB card the phase is mostly about memory: INT8
weights with a rotation, streamed block by block, and an encoder that is never resident.

This phase adds the INT8 ConvRot format to the phase 8 quantized linear, H3 loading and memory
handling, one pipeline family (`*.h3`), the `h3` LoRA family with full-delta patches, and audio in
the video writer.

Decisions this phase rests on (decision log in `0-overview.md`, 2026-09-25):

| Decision | Chosen |
| --- | --- |
| F5b MiniMax H3 | DaSiWa MiniMax H3 Hybrid v2 int8 + the turbo multistep LoRA. Modes I2VA, FL2VA, T2VA, Ref2VA. Audio on, mute option. LoRAs apply to i2v |
| H3 default canvas | 480p class (≈ 0.4 MP), 5 s, turbo 4 steps; all user-changeable |
| F5 video prompt | The phase 8 LLM prompt writer, with an H3 style |
| Missing model files | Fetched by the tool; the H3 checkpoint and turbo LoRA already sit in `<data_dir>/models/minimax-h3/` |

Privacy boundary: as phase 8. The H3 files are public releases; only tensor layout is read.

## Verified facts (2026-09-25)

| Item | Fact | Effect |
| --- | --- | --- |
| Checkpoint | `<data_dir>/models/minimax-h3/DasiwaMinimaxH3_dasiwaHybridV2_int8.safetensors`, 19.5 GiB, transformer only. Metadata: `modelspec.architecture` `minimax_h3`, `quantization.bits` "INT8 Row-wise ConvRot (runtime)", native resolution 2560×1440. 50 blocks. Per block: `attn.qkv_proj` I8 [21504, 5376], `attn.out_proj` I8 [5376, 7168], `mlp.fc1` I8 [28672, 5376], `mlp.fc2` I8 [5376, 14336], each with a row-wise F32 `weight_scale` [rows, 1] and `comfy_quant` = `{"format": "int8_tensorwise", "orig_dtype": "torch.bfloat16", "convrot": true, "convrot_groupsize": 256, "per_row": true}`; `adaln_proj.linear` BF16 [96768, 8]; norms BF16 | Dequantize: `W = H_256(q · scale)` along the input dimension, where `H_256` is the normalised Hadamard applied per group of 256 (comfy-kitchen's eager `dequantize_int8_convrot_weight`). Or rotate the input and use INT8 matmul |
| Hybrid | The DaSiWa card: "Hybrid (REF2VA + FL2VA compatible)". The official release has two partitions, `transformer` (t2va, fl2va) and `transformer_ref` (ref2va) | One module object serves as both `transformer` and `transformer_ref` |
| Turbo LoRA | `<data_dir>/models/minimax-h3/minimax_h3_fl2va_bf16_turbo_multistep_fro099_r48_pruned.safetensors`, 0.8 GiB, F32. `format` `dasiwa_minimax_h3_extracted_lora`, `source_base` `minimax_h3_fl2va_bf16`, ranks 1–512 per key. Keys: `diffusion_model.blocks.{0..49}.{attn.qkv_proj, attn.out_proj, mlp.fc1, mlp.fc2}.{lora_A.weight, lora_B.weight, alpha}` and `blocks.{i}.adaln_proj.linear.{diff, diff_b}` (full weight and bias deltas); outside the blocks, `diffusion_model.token_refiner.blocks.{0,1}.{attn.qkv_proj, attn.out_proj, mlp.fc1, mlp.fc2}` (low-rank) and `diffusion_model.final_layer.adaln_proj.linear.{diff, diff_b}` | Extracted against the official FL2VA base, not the Hybrid: how well it fits Ref2VA on the Hybrid is measured, not assumed. The loader must accept the refiner and final-layer keys, or the default `turbo: true` fails |
| Non-block layers in the checkpoint | `token_refiner.blocks.{0,1}.*` and `final_layer.{adaln_proj.linear, norm, video_out, audio_out}` are BF16, not INT8 (≈ 0.77 B parameters in the refiner) | Their LoRA terms are merged into the BF16 weights with backups (≈ 1.5 GiB for the refiner), not run through `QuantLinear` |
| diffusers | 0.40.0 ships `MiniMaxH3Blocks` / `MiniMaxH3ModularPipeline` (modular only) with `workflow=` `t2va` / `fl2va` / `ref2va`, `MiniMaxH3Transformer3DModel` (`to_q`/`to_k`/`to_v` or fused `to_qkv`, gated MLP), `AutoencoderKLMiniMaxH3`, `AutoencoderKLMiniMaxH3Audio`, `MiniMaxH3Scheduler` for video and audio, and `MiniMaxH3LoraLoaderMixin`. The denoise block states the checkpoint is guidance-distilled: no unconditional pass, no guider | One forward per step. The fused `to_qkv` takes the checkpoint's `qkv_proj` as is |
| Frames and canvas | 24 fps; `num_frames` snaps up to `17n + 5` and must give 5–15 s (5 s = 124 frames). Height and width multiples of 32. Config `canvas_short_edge` 768, `canvas_max_pixels` 1 032 192 | Default 124 frames at a ≈ 0.4 MP canvas from the source ratio |
| References | Up to 9 image, 3 video, 3 audio references, at most 12, "in the order the model should read them"; the prompt refers to them by that order | Ref2VA here takes gallery images only |
| Encoder | Qwen3-VL-32B. Official `text_encoder/` is 62 GiB (bf16); Comfy-Org `text_encoders/qwen3vl_32b_minimax_h3_int8_convrot.safetensors` 25.28 GiB (the same INT8 ConvRot format); the NVFP4 build is Blackwell-only | The INT8 file, streamed layer by layer from disk for each job; never resident in RAM |
| VAEs | Official `vae/` (diffusers layout, 9.7 GiB, fp32) and `audio_vae/` (0.56 GiB); Comfy-Org has `minimax_h3_video_vae_fp16` (4.85 GiB, ComfyUI layout) | The official diffusers folders: no key conversion. Loaded as bf16 (4.9 GiB in RAM) |
| DaSiWa settings | Non-distilled: `res_multistep` or `euler` with `simple`, video shift 10–12, audio shift 3–5, 20–25 steps. Turbo: `euler` or `lcm` with `simple`, video shift 6–12, audio shift 3–5, 4 or 8 steps | Turbo defaults: euler, 4 steps, video shift 8, audio shift 4 |
| Cost (0-overview estimate) | ≈ 2.5 min per forward at 0.4 MP × 5 s, ≈ 11 min at 768p × 5 s; the MLP intermediate at 768p is ≈ 7 GiB | Feed-forward chunked over tokens; measured |

## Scope

In:

- `int8_tensorwise` + ConvRot in `QuantLinear`: dequantize path and an INT8 matmul path, measured
- Loading the Hybrid checkpoint into `MiniMaxH3Transformer3DModel` (fused qkv), resident in RAM,
  blocks streamed to the GPU as phase 8
- The encoder streamed from the INT8 file for each job, then dropped
- Pipelines `i2va.h3`, `fl2va.h3`, `t2va.h3`, `ref2va.h3`, sharing one request base
- Sound: stereo AAC in the MP4; `mute` skips audio decode
- The `h3` LoRA family: low-rank terms at run time, `diff` / `diff_b` merged into the BF16 AdaLN
  weights with backups; the turbo LoRA as a switch
- The phase 8 LLM prompt writer with an H3 style (speech and sound), quoted dialogue kept verbatim
- The recipe `t2v.anima_h3` (Anima first frame → I2VA), and H3 as a choice in "Animate"
- Fetch entries: encoder (Comfy-Org INT8), VAEs, tokenizer, processor and configs (official)

Out:

- Video and audio references in Ref2VA (images only)
- H3-Regenerate-2K and the ControlNet Union patches
- Non-distilled defaults (available by switching turbo off)

## Repository changes

```
backend/studio/
  engine/quant.py           int8_tensorwise + convrot: dequant and int8 paths
  engine/h3.py              new: load transformer, stream encoder, VAEs, FFN chunking
  engine/registry.py        minimax-h3 group; encoder is not a resident
  engine/lora.py            h3 family; diff / diff_b patches with backups
  engine/llm.py             video_prompt(target="h3")
  pipelines/h3.py           new: H3Request base, i2va / fl2va / t2va / ref2va
  recipes/t2v_anima_h3.py   new
  storage.py                audio in write_video (from a waveform)
tools/fetch_models.py       entries: h3-encoder-int8, h3-vae, h3-audio-vae, h3-configs
tools/smoke_h3.py           new
frontend/src/
  AnimatePanel.tsx          model choice Wan / H3; H3 fields; last frame; references picker; mute
  GenerateBar.tsx           "Text to video" gains H3 T2VA and the H3 recipe
```

## Work items

### 1. INT8 ConvRot in `QuantLinear`

Two paths, both behind `QuantLinear`, measured on a real block and chosen once:

| Path | Forward |
| --- | --- |
| Dequantize | `W = rotate_back(q.float() · scale)` per call (group Hadamard of 256 along the input dim) → bf16 → `F.linear`. Cost: one rotation per layer per call |
| INT8 matmul | Rotate `x` by the same Hadamard, quantize `x` per row to INT8, `torch._int_mm(x_q, qᵀ)`, rescale by both scales. Ampere has INT8 tensor cores. Cost: activation quantization error |

The Hadamard build and the rotation follow comfy-kitchen's eager code (Apache-2.0); if phase 8
adopted comfy-kitchen, its kernels are the third row of the measurement. Bar: output of one block
within bf16 tolerance of the dequantize path (the reference) for the chosen path.

### 2. Loading and memory (`engine/h3.py`)

- Transformer: build `MiniMaxH3Transformer3DModel` from the official `transformer/config.json`
  (fetched) on the meta device with fused projections; map checkpoint names (`blocks.{i}.attn.qkv_proj`
  → `transformer_blocks.{i}.attn.to_qkv`, `out_proj` → `to_out.0`, `mlp.fc1`/`fc2`,
  `adaln_proj.linear`, `token_refiner.*`, `proj_in`, `audio_proj_in`, `context_embedder`, final
  layers) by a table checked against the meta model's `state_dict` keys: every key matched once, or
  the load fails with the lists. INT8 linears become `QuantLinear`; the rest load as bf16.
- RAM: the transformer stays resident (≈ 19.5 GiB) and pinned; blocks stream to the GPU with
  phase 8's group offload.
- Encoder: `Qwen3VLForConditionalGeneration` from the official config on the meta device; each
  decoder layer is materialised from the mmapped INT8 file onto the GPU, run, and freed, in order
  (sequential offload of a model that is used once per job). The vision tower runs the same way when
  an image is given. Nothing of it stays in RAM beyond the OS page cache.
- VAEs: official folders, bf16, tiled video decode.
- Feed-forward chunking: the MLP runs over token chunks (default 16k tokens), so the intermediate
  never exceeds ≈ 1 GiB. The attention runs whole through sage (phase 1's backend).
- RAM residency: `minimax-h3` ≈ 25 GiB (transformer + VAEs) in the phase 8 registry; with the
  default budget, loading it drops the Wan group and keeps Anima.

### 3. Pipelines

`H3Request` (shared):

| Field | Default | Note |
| --- | --- | --- |
| `prompt` | — | Blank only with `expand` |
| `megapixels` | 0.4 | 0.2–1.03; sides multiple of 32 |
| `seconds` | 5 | 5–14; converted to the next `17n + 5` frames at 24 fps (15 would snap to 362 frames, past the 15 s limit) |
| `steps` | 4 | 1–40 |
| `turbo` | true | Applies the turbo LoRA at `turbo_strength` 1.0 |
| `video_shift`, `audio_shift` | 8.0, 4.0 | Set on the two `MiniMaxH3Scheduler`s |
| `loras` | `[]` | Up to 4 `h3` LoRAs `{name, strength}` |
| `mute` | false | Skips the audio decode; the file has no audio stream |
| `expand` | `None` | As phase 8, `target = h3` |
| `seed` | drawn | |

Per mode:

| Pipeline | Adds | diffusers workflow | Canvas ratio from |
| --- | --- | --- | --- |
| `i2va.h3` | `source` | `fl2va` with `image` | the source |
| `fl2va.h3` | `source`, `last` | `fl2va` with `image` and `last_image` | the source |
| `t2va.h3` | `ratio` (a `W:H` like phase 2) | `t2va` | `ratio` |
| `ref2va.h3` | `references` (1–9 image Artifacts, ordered), `ratio` | `ref2va` | `ratio` |

Progress per step; cancel per step and per decode tile. Output: an MP4 at 24 fps with the audio
(`parents` = every input Artifact).

The sampler is diffusers' `MiniMaxH3Scheduler` as shipped (flow Euler) with the shifts above;
`KSampler` is not used for H3 in this phase, because no ComfyUI parity is sought for it.

### 4. Audio in the video writer

`storage.write_video` (phase 7) gains a waveform input: frames and a `(2, samples)` float tensor at
the returned rate → ffmpeg with AAC 192 kb/s stereo. `video.retime` (phase 8) and
`upscale.seedvr2` (phase 7) already copy audio through.

### 5. H3 LoRAs

- Classification: family `h3` when its keys fall in these groups, each mapped by the checked name
  table of work item 2:

  | Key group | diffusers target | Layer dtype | Applied |
  | --- | --- | --- | --- |
  | `blocks.{0..49}.attn.{qkv,out}_proj`, `blocks.{i}.mlp.fc{1,2}` (low-rank) | `transformer_blocks.{i}.attn.{to_qkv, to_out.0}`, `.ff.*` | INT8 | Run-time terms in `QuantLinear` (phase 8's method), per-key rank honoured |
  | `token_refiner.blocks.{0,1}.attn.{qkv,out}_proj`, `.mlp.fc{1,2}` (low-rank) | `token_refiner.refiner_blocks.{0,1}.*` | BF16 | Merged into the weight with a CPU backup |
  | `blocks.{i}.adaln_proj.linear`, `final_layer.adaln_proj.linear` (`diff`, `diff_b`) | `transformer_blocks.{i}.adaln_proj.linear`, `norm_out.linear` | BF16 | Merged with a CPU backup |

  Anything else (a text-encoder key, an unknown module) refuses the file with the unmatched keys, as
  phase 2. Block count must be 50.
- Merged weights are restored from their backups when the set changes, as phase 2 does for Anima.
  Backups: ≈ 1.5 GiB for the refiner and 1.5 MiB per AdaLN projection, counted in the group's RAM
  size.
- The turbo LoRA is loaded from `models/minimax-h3/` by the `turbo` switch, not listed as a chip.

### 6. Prompts

`video_prompt(target="h3")` writes H3's style: scene and subject, action and camera, then sound and
speech, with each spoken line in double quotes after its speaker. H3 supports dialogue in 11
languages, so quoted text in the user's idea is kept verbatim: the Korean-to-English translation on
the local path is told to leave quoted spans untouched, and the H3 instructions keep them as given.
Ref2VA prompts refer to references as "the first reference", "the second reference", in order.

### 7. Recipe and UI

- `t2v.anima_h3`: `t2i.anima` → `i2va.h3`, with "upscale when done" and `hold` as phase 8's recipe.
- "Animate" gains a model switch: Wan (fast, no sound) / H3 (sound, slower); H3 shows "last
  frame", "mute", and a time estimate from the phase's measurements.
- "Text to video" offers H3 T2VA directly and the Anima-first recipe.
- Ref2VA: pick up to 9 gallery images in order; phase 11 adds "from a character".

## Checks

Automated (no GPU):

- ConvRot: quantize a random bf16 weight with a Hadamard rotation + row-wise INT8, dequantize →
  within INT8 error of the original; the INT8 matmul path matches the dequantize path within the
  bound on random inputs; group size must divide the input dim.
- Name map on a synthetic 2-block H3-shaped checkpoint: every key once; a missing `qkv_proj` fails
  naming it.
- `seconds` → frames: 5 → 124, 14 → 345 (the next `17n + 5`); 4 and 15 → 422.
- `ratio` sizing: multiples of 32, within `canvas_max_pixels`.
- H3 LoRA: the real turbo file's key names (tensor names only; it is a public release outside
  `models/loras`) classify as `h3` with zero unmatched keys, including the refiner and final-layer
  groups; a synthetic file with an unknown module is refused naming it; `diff` merge then restore is bitwise `W0`; runtime rank-1 and rank-512 terms equal a
  merged reference within tolerance; a `lora_te_*` key refuses the file.
- `write_video` with a waveform: the audio stream exists with 2 channels at the given rate; `mute`
  → no audio stream.
- Translation keeps quoted Korean spans verbatim (fake local model).
- Ref2VA: 10 references → 422; order preserved into the pipeline call.

GPU, by hand (`tools/smoke_h3.py`):

- Quant path choice (work item 1).
- Encoder streaming time and peak VRAM; one job's full timeline (encode, each step, video decode,
  audio decode) at 0.4 MP × 5 s, turbo 4 steps; peak VRAM, process RAM.
- The same at 768p × 5 s for the record (expected ≈ 45 min).
- Chunk size sweep for the feed-forward (8k / 16k / 32k tokens).
- Turbo LoRA effect on Ref2VA: the user judges a pair with and without it.

Live: I2VA from an agent-generated image with an LLM-written prompt that includes a quoted line;
FL2VA between two agent images; T2VA from text; Ref2VA with three gallery images; one H3 LoRA if
the folder has one; mute once. Each MP4 plays in the drawer with sound (except the muted one). The
user judges the results.

## Exit criteria

- All automated checks green.
- Timeline, VRAM and RAM numbers in the Outcome section; the quant path chosen.
- The live run done for all four modes.

## Risks

| Risk | Signal | Fallback |
| --- | --- | --- |
| The Comfy-Org encoder layout does not map onto transformers' Qwen3-VL | Unmatched keys | Stream the official bf16 `text_encoder/` shards instead (62 GiB on disk, still never resident) |
| Streaming the encoder is too slow | > 2 min per job | Keep the INT8 encoder resident when Wan is not (25 GiB fits beside the transformer only with Anima dropped from RAM) |
| Activations overflow 10 GB even chunked | OOM in attention at 0.4 MP | Lower default to 0.3 MP; attention in query chunks |
| The turbo LoRA does not suit the Hybrid | Noise or smearing at 4 steps | 8 steps; or turbo off with 20 steps as a slow, clean mode |
| A time per clip far beyond the estimate | > 20 min at the default | Record it; the UI shows the measured estimate before submit |

## Outcome

Measured 2026-09-26 on the RTX 3080 10 GB with 64 GB of RAM, with NVIDIA's "Prefer No Sysmem
Fallback" set for the env's `python.exe` (the user's setting). Every prompt is the agent's own,
and the agent looked only at clips it made.

### Automated checks

The backend suite passes (275 tests, the GPU ones included), as do the 19 frontend tests; the
frontend type-checks. `test_video_h3.py` has 28 tests. They cover the list in Checks, plus:
- comfy-kitchen's `int8_linear` against the exact product (the same ~1% as the eager path)
- the fused SwiGLU input
- the in-place blocks against diffusers' own block math
- a cancel inside a step's blocks
- the recipe's video step checked at submit
- a size above the measured fit refused at the API with its reason, references counted
- a forward stopped mid-way leaving nothing of the model on the GPU (a real group-offloaded tiny model)

`request.test.ts` pins `h3Frames` and the estimate against the two measured jobs.

### Decisions taken

| Item | Decision | Why |
| --- | --- | --- |
| Quant path | INT8 matmul, through comfy-kitchen's `int8_linear` (ConvRot 256, SwiGLU fused into fc2's quantizer) | User's choice for both. Kitchen is 2–18× faster than the eager `_int_mm` with about ⅓ of its memory, and its error is the same |
| FFN chunk | 4096 rows | Found with a memory snapshot. At 16 384 the qkv output, the q/k norms and diffusers' float32 rotary temporaries were live together, about 2.2 GiB |
| Blocks | Our own in-place forward: modulation and gated residual per contiguous run of rows, fp32 `norm_out` per run | diffusers built full-size `index_select` copies out of place. Same math (test) |
| Allocator | `PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True` set by the server | Reserved at 5 s went from 7.55 to 5.77 GiB with no speed cost |
| Past the card | Fails with an OOM, never spills | User's driver setting. The spill had made a 14 s step take 139 s, then about 19 min |
| VAE | fp16 (fp32 on disk), moved in only for decode | Its decode autocasts to fp16 anyway; 4.9 GiB |
| Residency | H3 is its own family: loading it drops Anima and Wan from RAM | Phase 8's rule; 25 GiB in RAM |

The Checks' chunk sweep was replaced by the snapshot, which named the chunk as the peak. Parity
against ComfyUI was not run (privacy boundary).

The size limit was measured, not estimated. `latent_size` is the sequence relative to 0.4 MP ×
5 s, and a reference adds one latent frame:

| Size | latent_size | Sampling reserved | Result |
| --- | --- | --- | --- |
| 1.03 MP × 5 s | 2.58 | 6.9 GiB | fits, 40 s a step; decode peak 6.5 GiB (tiled, so the same as at 0.4 MP) |
| 0.4 MP × 14 s | 2.78 | 6.9 GiB | fits, 42 s a step |
| 0.6 MP × 14 s | 4.17 | 8.8 GiB | spilled into system RAM, about 4 min a step; cancelled |

`MAX_LATENT` is 3.0: the backend refuses more with the reason, and the bar shows "Too big for
10 GB" before submit. The 768p record run is covered by this: 1.03 MP fits at 5 s only (6 s is 3.28), and 0.4 MP × 14 s
takes up to 6 references.

### Why the task manager showed 29 GB

The card has 10 GB. Windows' "GPU memory" adds shared memory: RAM that CUDA had pinned, and
what the driver spilled when an allocation didn't fit (sysmem fallback). Before the fixes,
sampling reserved 7.55 GiB at 5 s and more at 14 s, beside the encoder and VAE, so the
overflow went to system RAM at about 30× the cost. The fixes below shrank the working set;
the no-fallback setting makes any remaining misfit fail loudly.

### GPU numbers (through the app, 0.4 MP, 4 steps, turbo)

| Phase | 5 s (124 frames) | 14 s (345 frames) |
| --- | --- | --- |
| H3 load, cold | 115–176 s, 25.0 GiB in RAM | same |
| Encoder (streamed from disk; the time is the read, not the tokens: 39 tokens took 59 s) | 59–70 s, peak 4.9–5.4 GiB | 70 s |
| Sampling | 41–44 s (11 s a step), peak 2.4 / reserved 4.1 GiB | 167 s (42 s a step), peak 5.0 / reserved 6.9 GiB |
| Video decode | 20–22 s, peak 5.5–6.5 GiB | 56 s, peak 6.5 GiB |
| Audio decode | ~1–2 s | ~2 s |
| Job, H3 loaded | 119–139 s | 296 s |

Sampling at 5 s went from 61 s (eager INT8, diffusers blocks, chunk 16 384) to 44 s, and its
peak from 4.12 to 2.48 GiB. `.wiki/h3-low-vram.md` has the prior art (ComfyUI, comfy-kitchen,
KJNodes, Wan2GP), each run's numbers and the 14 s snapshot. The frontend's estimate is
72 s + steps · (8.7·k + 2.3·k²) + k · (20 + 2 audio) s, where k is the latent size relative
to 0.4 MP × 5 s.

### What the live runs found

- The per-block cancel hook iterated `transformer.blocks`, which doesn't exist (`transformer_blocks`), and the fake in the tests had the same mistake. Every live job failed until it was fixed.
- 14 s ran out of memory in the decode: the 4.9 GiB VAE was moved in while sampling's 7 GiB was still reserved. Fixes: `on_gpu` empties the cache before moving in, and the decoded video is post-processed in 16-frame chunks into a CPU uint8 tensor.
- 0.26 GiB stayed allocated after every job: the audio VAE's old-style `weight_norm` computes each conv's `weight` on the GPU as a plain attribute that `on_gpu` cannot move back. The norm is folded at load (bit-identical output). After a job the card now holds 0.02 GiB.
- The no-fallback driver setting did not stop the spill at 0.6 MP × 14 s: the step time tripled instead of an OOM. The size refusal is the guard.
- A forward stopped by a cancel left the running block group and the prefetched one on the GPU (the next job started with 1.08 GiB allocated): diffusers offloads a group only when its forward returns. `release()` now offloads every group, and puts back the module buffers that diffusers' stream path never restores (QuantLinear scales, ~11 MB).
- An `Arena` freed while page-locked stayed registered with CUDA, and the next buffer allocated at the same addresses lost its GPU-to-host copies (a test's merged LoRA weight never landed). `Arena.__del__` unpins.
- After a cancelled or failed job the card stayed 4 GB fuller (5.4 GB against 1.5–1.8 GB): the exception's traceback kept the finished frames and their tensors, and the cache was never emptied. The job queue now clears those frames and empties the cache for every pipeline. After a cancel the card is back at 1.8 GB.

### Live run in the app

Scratch data dir `artifacts/live9`, driven in Chrome. `artifacts/h3-strips.png` has six frames per clip with the prompts; `artifacts/turbo-ab.png` has
the turbo pair beside #5.

| Clip | Mode | Result |
| --- | --- | --- |
| #4 | I2VA, Korean quoted line | She lowers the hood and smiles; 5.17 s with sound |
| #5 | Ref2VA, references 1, 2, 3 | Girl, coat and pier combined in order; 5.17 s with sound |
| #10 | FL2VA, synthetic LoRA | Walks from the first frame to the last and waves; 5.17 s with sound |
| #11 | I2VA 14 s | Walks down the pier toward the sunset; 345 frames with sound |
| #13 | Recipe `t2v.anima_h3` (Anima still #12, then I2VA) | Shirt in the wind; plays in the drawer with audio decoding |
| #14 | T2VA, muted | Lantern rising past the roof as the camera tilts up; no audio stream |
| jobs #18, #20 | T2VA, cancelled while sampling | Stopped 0.45–0.6 s after Cancel |
| #17 | Ref2VA as #5, turbo, 4 steps (job 138 s) | Opens on a reference-like shot, then cuts to the pier |
| #18 | Ref2VA as #5, no turbo, 20 steps (job 280 s) | One continuous shot walking up the pier; no cut |
| – | T2VA 0.6 MP × 14 s in the bar | "Too big for 10 GB" before submit; Generate shows the backend's refusal |
| – | Page reloaded with the form filled | Mode, prompt, megapixels and seconds come back |

### Open

- The Chrome tab still reloads when an H3 job starts (navigation type "reload", not Vite, not discarded, no reload in the app's code), at the moment the 25 GiB weight arena is pinned. The bar's forms now survive it (`sessionStorage`, dropped when the tab closes).
- The turbo pair (`artifacts/turbo-ab.png`) is for the user to judge.
- The estimate for the recipe counts only the H3 part, and runs a little high without turbo (a step is 9.9 s without the LoRA's runtime terms, against 11.5 s with them).
