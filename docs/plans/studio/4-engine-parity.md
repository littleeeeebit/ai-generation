# Phase 4 — engine parity and prompt weighting

Goal: the same prompt, seed and settings give the same picture here as in ComfyUI, without a LoRA
as well as with one, and `(tag:1.2)` means what it means in ComfyUI. Phase 2 left one open
measurement: with no LoRA, a ComfyUI image and ours differ by a mean absolute pixel difference of
15.5 with a different pose, while the 40-block LoRA pair differs by 6.7 and matches. Every later
image phase (i2i, inpainting, control, detailer) is checked against ComfyUI, and a baseline gap
would hide porting errors, so this phase comes first.

This phase adds no layer, no table and no endpoint. It adds one engine module
(`studio/engine/prompt.py`), one comparison tool, and one request field.

Decisions this phase rests on (decision log in `0-overview.md`, 2026-09-25):

| Decision | Chosen |
| --- | --- |
| Phase order | Engine parity first |
| Baseline parity bar | Fix until the no-LoRA pair is as close as the LoRA pair: mean abs pixel diff about 7, same pose |
| Prompt weighting | ComfyUI syntax: `(tag)`, `(tag:1.2)`, `\(` escapes. The LLM expansion still emits no weights |
| Reproducing pre-phase-4 images | Kept: a request without the new `engine` field runs the phase 1–3 path |

The privacy boundary (`.wiki/privacy-boundary.md`) applies. Every prompt used for a comparison is
one the agent writes for it. ComfyUI's `output/`, `temp/`, `user/`, `/history` and `/queue` stay
closed; images come back over a websocket and are compared by a script, never opened by the agent.

## Verified facts (2026-09-25)

Read from the user's ComfyUI 0.34.5 (commit `7fd919f0`) and the pinned diffusers 0.40.0.

| Item | Fact | Effect |
| --- | --- | --- |
| ComfyUI text conditioning length | `comfy/ldm/anima/model.py` `preprocess_text_embeds`: after the LLM adapter, the conditioning is zero-padded to 512 tokens (`F.pad(out, (0, 0, 0, 512 - n))`) | The DiT cross-attends over 512 keys, the padding included: zero keys still take softmax weight |
| diffusers text conditioning length | `AnimaTextConditioner` output goes to the transformer at its natural length; nothing in `modular_pipelines/anima/` or `transformer_cosmos.py` pads it | The prime suspect for the baseline gap. Work item 2 confirms or clears it by measurement |
| ComfyUI adapter masks | ComfyUI calls `llm_adapter(text_embeds, text_ids)` with no masks; diffusers passes `target_attention_mask` and `source_attention_mask` | Equal for one unpadded prompt. Differs for the empty or short negative prompt |
| ComfyUI tokenizers | Qwen3: no start or end token, `min_length=1`, pad 151643. T5: end token added. Both parse weights from the same text | Tokens are compared first (work item 2), before any tensor |
| ComfyUI weighting on Anima | `AnimaTokenizer.tokenize_with_weights` sets every Qwen3 weight to 1.0. The T5 weights (`t5xxl_weights`) multiply the LLM adapter output row by row: `out = out * t5xxl_weights`, before padding | Weighting is one multiplication per T5 token after the adapter. The Qwen3 input is the text with the weight syntax removed |
| ComfyUI weight syntax | `comfy/sd1_clip.py`: `parse_parentheses` + `token_weights`. `(x)` multiplies by 1.1 per level, `(x:1.3)` sets 1.3 (times the outer level), a non-numeric suffix after `:` counts as plain text at ×1.1, `\(` and `\)` are literal | The parser is ported, not reinvented, and pinned by tests against ComfyUI's own function |
| Parentheses in our prompts | `engine/tags.py` `render` leaves `rem (re:zero)` as is; phase 3 relied on the engine not parsing weights | Under ComfyUI syntax that tag would become `rem re:zero` at ×1.1. The new path escapes tag and caption parentheses |
| ComfyUI attention on this machine | `run_nvidia_gpu.bat` starts ComfyUI with `--windows-standalone-build` only: PyTorch SDPA, not SageAttention | Comparisons run our engine with native attention too, so the kernel difference is measured separately |
| ComfyUI noise | `comfy/sample.py` `prepare_noise`: `torch.randn` on CPU, float32, `torch.Generator` seeded with the seed, full latent shape | Checked against our noise tensor bit for bit |
| ComfyUI VAE | Full decode, tiled only on OOM (`decode_tiled_`, three tile shapes averaged). Ours is tiled by default (phase 1) | Measured on the same latent, tiled and untiled |

## Scope

In:

- A tensor-level comparison harness, ComfyUI side and ours, stage by stage
- Finding and fixing every divergence up to the parity bar
- An `engine` request field: absent means the phase 1–3 path, `2` the ComfyUI-matching path
- ComfyUI weight syntax in the engine, with escaping in the expansion assembly
- The image-level parity pair repeated without a LoRA

Out:

- Latent previews during sampling (dropped before the comic, decision log)
- A1111 `[tag]` down-weighting (not chosen)
- Weights written by the LLM (not chosen)
- Embedding syntax (`embedding:name`): no textual-inversion files exist for Anima

## Repository changes

```
backend/studio/
  engine/prompt.py        new: ComfyUI weight parser, escape, weighted conditioning
  engine/tags.py          render/assemble take an `escape` flag
  pipelines/t2i_anima.py  `engine` field; ComfyUI-matching conditioning on engine 2
tools/
  parity_comfy.py         new: runs under ComfyUI's embedded Python, dumps tensors
  parity_compare.py       new: runs ours on the same inputs, prints per-stage differences
  parity_image.py         new: the image pair over ComfyUI's websocket, prints the pixel diff
frontend/src/request.ts   always sends `engine` (schema default)
```

## Work items

### 1. The `engine` field

`T2IAnimaRequest.engine: Literal[1, 2] = 2`. A `model_validator(mode="before")` sets `engine = 1`
when the key is absent from the input, so every stored phase 1–3 request (none carries the key)
takes the old path, while the frontend, which sends every schema field, gets 2. This is the same
rule as phase 2's legacy size: what the input lacks is filled from what old requests meant.
Stored params always carry the field that ran.

| Engine | Conditioning | Prompt text |
| --- | --- | --- |
| 1 | diffusers as shipped, natural length, masks | Literal; parentheses are text |
| 2 | Whatever work item 2 finds ComfyUI does (padding to 512 at least) | ComfyUI weight syntax |

The phase 5 shared request base moves this field there, so every Anima pipeline carries it.
Pipelines added in later phases accept only 2, because none of their requests predate this phase.

### 2. Stage-by-stage comparison, then the fixes

Order matters: a difference upstream shows up in every stage after it, so each stage is compared
on identical inputs, not on the previous stage's output of each side.

| Stage | Input given to both | Compared | Bar |
| --- | --- | --- | --- |
| 1. Tokens | Three agent-written prompts: plain tags, tags + caption, one with `(x:1.3)` and `\(` | Qwen3 ids, T5 ids, T5 weights | Equal |
| 2. Qwen3 hidden states | Stage 1 ids | Last hidden state fed to the adapter | max abs diff ≤ 1e-2 (bf16) |
| 3. Adapter output + weighting + padding | Stage 2 states | Conditioning tensor, shape included | Shape equal; values ≤ 1e-2 |
| 4. Negative / empty prompt | The default negative and `""` | Stages 1–3 | As above |
| 5. Noise | Seed 1234, 1024², the latent shape | Initial noise | Bitwise |
| 6. One transformer forward | Fixed latent, sigma 0.5, stage 3 conditioning; SDPA on both sides | Model output | ≤ 2e-2 mean abs |
| 7. Latent normalisation | A fixed latent | ComfyUI `Wan21` process_out vs diffusers latents mean/std | ≤ 1e-5 |
| 8. VAE decode | A fixed latent | Pixels; ours tiled and untiled | Untiled ≤ 1 mean abs pixel; tiled recorded |

`tools/parity_comfy.py` runs with `C:\ComfyUI_windows_portable\python_embeded\python.exe`,
imports `comfy.*` from the ComfyUI folder, loads `anima29B_v10`, `qwen_3_06b_base` and
`qwen_image_vae` by file name, and writes each stage's tensors to one `.safetensors` file in the
scratch directory. It reads no workflow, no history and no output folder. `tools/parity_compare.py`
runs in the `ai-generation` env, rebuilds each stage from the same inputs through our pipeline
blocks, and prints one line per stage: shapes, max and mean abs difference, pass or fail.

Each divergence found gets a fix on the engine 2 path only, in `engine/prompt.py` or as a wrapper
around the diffusers block that produces the stage (the conditioning step's output is padded,
for example), never by patching diffusers files. Expected fixes, to be confirmed by the harness:

- Pad the conditioning to 512 with zeros, positive and negative alike.
- Match the negative/empty-prompt masking to ComfyUI's call without masks.
- Anything stages 1, 2 or 7 turn up.

Record every stage's before-and-after numbers in the Outcome section.

### 3. Weight syntax (`engine/prompt.py`)

- `parse(text) -> list[tuple[str, float]]`: `parse_parentheses` and `token_weights` from
  `comfy/sd1_clip.py`, ported with ComfyUI's rules above, including escapes via
  `escape_important` / `unescape_important`. ComfyUI is GPL-3.0 and this program is personal and
  unpublished; the port names its source in the docstring.
- Qwen3 input: the concatenated segment text with the syntax removed, all weights 1.0, as ComfyUI.
- T5 input: each segment tokenised on its own and its tokens given the segment weight, the end
  token weight 1.0. The adapter output is multiplied row by row by these weights before the
  padding, as `preprocess_text_embeds` does.
- `escape(text)`: `(` → `\(`, `)` → `\)`.

`tags.assemble` gains `escape: bool`. On engine 2 the pipeline passes `True`: dictionary tags and
the caption are escaped, and the locked tags are left exactly as typed, since they are the user's
syntax. The LLM instructions do not change; they already forbid weights.

Weights above 2 or below 0 are allowed, as in ComfyUI. The frontend shows nothing special for the
syntax in this phase.

### 4. Image-level pair

`tools/parity_image.py` sends a workflow built in code (not read from the user's files) to the
running ComfyUI over its API: `anima29B_v10`, `qwen_3_06b_base`, `qwen_image_vae`,
ModelSamplingAuraFlow 3.0, KSampler euler + sgm_uniform, 30 steps, CFG 4.5, seed 1234, 1024², an
agent-written prompt, no LoRA. The image returns through a `SaveImageWebsocket` node
(`websocket_image_save.py`, already installed), so nothing lands in `output/`. The tool generates
ours with the same settings on engine 2, SDPA and then sage, and prints the mean absolute pixel
difference of each against ComfyUI. It writes both images to the scratch directory for the user
to look at; the agent reads only the printed numbers.

Also run once with the 40-block LoRA of phase 2's pair to confirm it stays at or under 6.7.

## Checks

Automated (no GPU, `python -m pytest`):

- Parser, table-driven against values produced by ComfyUI's own `token_weights` (captured once by
  `tools/comfy_reference.py` into `backend/tests/comfy_reference.json`, as phase 1 did for the
  samplers): `a, (b), ((c)), (d:1.3), (e:0.5), ((f:1.2)), (g:x)`, unbalanced `((h)`, `\(i\)`.
- `escape` round trip: `parse(escape(s))` is one segment equal to `s` at weight 1.0 for any
  string with parentheses.
- `assemble(escape=True)`: dictionary tag `rem (re:zero)` → `rem \(re:zero\)`; a locked
  `(masterpiece:1.2)` is kept verbatim; a caption with `(…)` is escaped.
- Weighted conditioning on a fake adapter: rows scale by the segment weights, the end-token row by
  1.0, and the result is padded to 512 with zeros.
- `engine` rule: a stored phase 3 request (no key) validates to `engine == 1`; `{}` from the
  frontend with the key → 2; `engine: 3` → 422.
- Engine 1 is untouched: with a fake pipeline, an engine 1 request produces the same conditioning
  call arguments as before this phase (no padding, parentheses kept).

GPU, by hand:

- `tools/parity_compare.py`: every stage within its bar.
- `tools/parity_image.py`: no-LoRA pair ≤ 7 mean abs pixel diff (SDPA), sage recorded; LoRA pair
  ≤ 6.7.
- Speed: `tools/smoke_t2i.py` on engine 2 within 3% of phase 2's s/step (padding to 512 lengthens
  cross-attention keys slightly).

Live: in the app, generate with `(1girl:1.3), solo` and with `1girl, solo`, same seed. Both finish;
the stored params show `engine: 2`. Copy parameters from a phase 3 image and generate: the new
image's params show `engine: 1`, and the user confirms it matches the original.

## Exit criteria

- All automated checks green.
- Per-stage numbers and both image-pair numbers in the Outcome section, meeting the bars.
- The user has compared the image pair and the re-generated phase 3 image.

## Risks

| Risk | Signal | Fallback |
| --- | --- | --- |
| The gap is the attention kernel, not the conditioning | Stages 1–8 pass, the image pair still differs on sage but not on SDPA | Offer SDPA for parity-critical work as a setting; keep sage as default for speed. Record which |
| Padding to 512 costs speed | s/step up more than 3% | Keep it: parity is the phase's point. Record the cost |
| diffusers blocks cannot be wrapped at the needed stage | The padded tensor never reaches the transformer | Subclass the one block in `studio`, register it in place of the shipped one |
| ComfyUI's embedded Python lacks something the dump needs | Import error in `parity_comfy.py` | Dump only what `comfy.*` exposes; compute the rest on our side from those tensors |
| Qwen3 hidden-state mismatch from a different final-norm convention | Stage 2 fails with a large, uniform offset | Take the layer ComfyUI takes (`layer="last"`, `layer_norm_hidden_state=False`) explicitly |

## Outcome

Measured 2026-09-25 against ComfyUI 0.34.5, RTX 3080 10 GB. Every prompt in the harness and the
image pairs is agent-written; the agent read only printed numbers.

### Corrections to the verified facts

| Plan said | Measured |
| --- | --- |
| diffusers passes the conditioning at its natural length; padding is the prime suspect | `AnimaTextConditioner` already zero-pads to `min_sequence_length` (512, in its config). Engine 1 and ComfyUI give the same conditioning for a plain prompt (stage 3, max 0). Weights must go on before that padding |
| `(x:1.3)` sets 1.3 times the outer level | It sets 1.3 outright: `((f:1.2))` is 1.2, `(a (b:1.5) c:0.8)` gives `b` 1.5. Pinned by `comfy_reference.json` |
| Qwen3 runs in bf16 on both sides | ComfyUI loads the bf16 file and runs Qwen3 in fp32 |

### What engine 2 changes

Three blocks replaced in the loaded pipeline (`engine/parity.py`, installed by `load_anima`), each
running the shipped code unless the call carries `engine=2`:

- Text: ComfyUI's tokenisation and weight syntax, Qwen3 in fp32 (`prompt.fp32`: the bf16
  parameters cast up for the encode and back, buffers untouched, then `empty_cache`), the adapter
  without masks, T5 weights row by row before the padding. An empty prompt encodes ComfyUI's pad
  token instead of a zeroed state.
- Timestep: fp32. The shipped loop casts `t` to bf16 before dividing by 1000, which turns 943.1
  into 0.9453 instead of 0.9431.
- Tag assembly: dictionary tags and the caption escaped; locked tags as typed.

### Per-stage numbers (`tools/parity_compare.py`)

| Stage | Before (engine 1) | After (engine 2) | Bar |
| --- | --- | --- | --- |
| 1. Tokens, 5 prompts | Plain ones equal; weighted prompt read as text; `""` gives Qwen id 0, not 151643 | All equal (Qwen ids, T5 ids, T5 weights) | Pass |
| 2. Qwen3 hidden states | bf16: max 3.9–8.7, rel 7e-2–1.4e-1 | fp32: max 3.8e-5–1.1e-4, rel ≤ 2.5e-6 | Pass |
| 3. Conditioning, same inputs | Plain 0; weighted 0.20; `""` 0.17 | 0 on all five | Pass |
| 3. Conditioning, text in | — | max 0–0.0195, mean ≤ 1.5e-4 (the bf16 cast before the adapter rounds a few values differently) | Recorded |
| 4. Negative, empty | See stages 1–3 | See stages 1–3 | Pass |
| 5. Noise, seed 1234, 1024² | Bitwise equal | Bitwise equal | Pass |
| 6. One forward, SDPA, σ 0.9431 | mean 0.0066–0.0071 | mean 0.0041–0.0043 | ≤ 2e-2, pass |
| 6. One forward, SDPA, σ 0.5 | mean 0.0050 | mean 0.0050 (0.5 is exact in bf16) | Pass |
| 6. One forward, sage, σ 0.9431 | mean 0.0070–0.0074 | mean 0.0041–0.0043 | Pass |
| 7. Latent normalisation | max 9.5e-7 | Same | Pass |
| 8. VAE decode, 512² | Untiled mean 0.19 (max 5.2); tiled mean 0.42 (max 17) | Same | Untiled pass |

### Image pairs (`tools/parity_image.py`)

A single seed turned out not to measure parity. Both engines repeat bit for bit run to run
(ComfyUI too), but `torch.compile` alone moves our seed 1234 image by 13.3 mean abs pixel. Thirty
steps amplify bf16-level differences into pose changes. So every pair was run over seeds 1234,
1–5, and the mean is the number.

Mean abs pixel difference, no LoRA, `smoke_t2i.py`'s prompt, 1024², 30 steps:

| Path | SDPA, compiled | Sage, compiled | Seed 1234 alone (SDPA / sage) |
| --- | --- | --- | --- |
| Engine 1 (phase 1–3) | 8.49 | 9.62 | 16.46 / 16.69 |
| Engine 2 (shipped: Qwen3 in fp32) | 6.83 | 10.27 | 5.98 / 16.29 |
| Engine 2, Qwen3 left in bf16 | 6.02 | 8.03 | 5.36 / 6.55 |
| Engine 2, eager | 5.99 | — | 14.76 / — |

The 40-block LoRA of phase 2's pair (`seven 08-29 2.9B-000018`), M 1.0 / TE 1.0:

| Path | Seed 1234 | Mean of 6 seeds |
| --- | --- | --- |
| Engine 1, sage (phase 2 measured 6.7) | 5.89 | — |
| Engine 2, SDPA | 4.11 | 5.25 |
| Engine 2, sage | 5.45 | 8.01 |

Reading:

- On SDPA the no-LoRA pair meets the bar of about 7, down from 8.5 (16.5 at seed 1234), and the
  LoRA pair is at 5.3. The timestep accounts for the no-LoRA gain: for a weight-free prompt the
  text path already matched.
- On sage both stay above the bar (10.3, 8.0). This is the plan's first risk: every stage passes
  and the kernel remains. Fallback taken: `STUDIO_SAGE=0` switches the transformer to SDPA, sage
  stays the default. 1.10 vs 0.90 s/step.
- Qwen3 in fp32 is kept because it reproduces ComfyUI's computation (stage 2: 3.9 down to 1e-4).
  Left in bf16 it scored lower on these six seeds; the per-seed spread (3 to 16) is larger than
  that difference, so the images do not decide it.
- The LoRA pair meets 6.7 at seed 1234 on both kernels.

### The live check, and the bug it found

Run in the app over its API (agent-written prompts, the agent's own artifacts only). The phase 3
image was made by the pre-phase-4 code (`main`, in a temporary worktree) and its stored params,
which carry no `engine`, were posted back as the gallery's copy button does.

| Check | Result |
| --- | --- |
| Schema default for a new form | `engine: 2` |
| `(1girl:1.3), solo` and `1girl, solo`, seed 777 | Both done, stored `engine: 2`, prompts as typed; the weight changes the image (17.5 mean abs pixel) |
| Copied phase 3 params | Stored `engine: 1`; identical to the original, pixel for pixel |

The first run failed that last row by 12.75. Eager and fresh processes matched bit for bit; an
engine 2 job before the engine 1 one in the same process did not. The cause was the fp32 encode
itself: `text_encoder.to(bf16)` after it also rounded Qwen3's fp32 rotary `inv_freq` buffer, for
good, so every later encode changed — engine 1's and engine 2's own. All engine 2 image numbers
above were re-measured after the fix (`prompt.fp32` casts parameters only;
`test_fp32_moves_parameters_only_and_restores_them`). The earlier "seed 3 differs by 21 on the
LoRA pair" and the fp32 stage 2 residue of 1e-2 were the same bug.

### Speed and memory (`tools/smoke_t2i.py`, 1024², sage, compiled)

| Path | s/step | Peak allocated |
| --- | --- | --- |
| Engine 1 | 0.918 | 7.15 GiB |
| Engine 2 | 0.917 | 8.28 GiB, during the text encode only |
| Engine 2 before `empty_cache` | 1.041 | 8.28 GiB, 8.68 reserved |

The fp32 copy left 2.4 GB reserved beside the sampler and cost 15 % per step until the cache was
released after the encode.

### Repository changes that differ from the plan

- `engine/parity.py` holds the three blocks; `engine/prompt.py` holds parsing, tokenising and
  conditioning.
- The frontend change is in `GenerateBar.tsx`, not `request.ts`: `engine` joins the fields that
  are never drawn as a knob. `initialValues` already sends the schema default, and copied
  parameters send what they carry.
- `STUDIO_SAGE` in `settings.py`, `attention.py` and `.env.example`; `smoke_t2i.py --engine`.

### Still open for the user

- Look at the pairs in the scratch directory (`pair/`: `comfy-<seed>.png` against
  `ours-e2-native-<seed>.png` and `ours-e2-sage-<seed>.png`, and the `-lora` set).
- The live check added six agent-made images to the gallery (artifacts 21–26).
