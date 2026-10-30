# Speed 3 — Anima's block linears in INT8 ConvRot, LoRAs as runtime terms

Goal: Anima 2.9B can run its transformer's block linears as INT8 ConvRot through comfy-kitchen,
with LoRAs on those layers applied as runtime terms. A setting selects it, and parity and speed
decide the default.

Out of this plan: INT8 for the text conditioner or the VAE; changes to LLLite's own weights or to
the block map; MOSS, Wan or H3 quantization; TensorRT.

Decisions this plan rests on (spec `speed-anima-int8-runtime-lora`, 2026-10-30):

| Decision | Chosen | Rejected |
| --- | --- | --- |
| LoRAs on INT8 layers | Runtime terms, and the bf16 merge path stays as it is. A merge into INT8 weights loses the LoRA to rounding. The Wan path already runs runtime terms on quantized layers | Requantizing after each merge |
| Number format | INT8. The RTX 3080 (Ampere) has INT8 tensor cores and no FP8 | FP8 layerwise casting (storage only, no speedup on Ampere) |
| Default (user, after the measurements) | INT8 on. It is 40–46% faster. Two of the three parity pairs are inside the phase-4 bar, and the LoRA pair at strength 1 misses by 0.74, against a bf16 self-spread of 6.21 | bf16 default with INT8 opt-in; 12 more seeds first |

## Verified facts (2026-10-30)

Sources: comfy-kitchen as installed (`comfy_kitchen/__init__.py`, `backends/cuda`), diffusers
0.40.0 (`transformer_cosmos.py`), torch 2.14.0+cu130, `engine/quant.py`, `engine/lora.py`,
`engine/lllite.py`, `engine/registry.py`, and the MOSS INT8 file's header.

| Item | Fact | Effect |
| --- | --- | --- |
| The layout | Comfy-Org's INT8 files store, per layer, `weight` I8 (out, in), `weight_scale` F32 (out, 1) and `comfy_quant` U8 JSON `{"format": "int8_tensorwise", "convrot": true, "convrot_groupsize": 256}`. `quant.QuantLinear` reads exactly this | The Anima file is written in the same layout, so the loader is `quant.quantize`, as MOSS's |
| Group 256 | Every Anima block linear has 2048, 1024 or 8192 input features | All are divisible by 256 |
| kitchen under compile | `ck.int8_linear` dispatches through a Python registry that logs. `torch.compile(fullgraph=True)` refuses it ("logging.Logger method not supported") | Anima is compiled. Without a wrapper, every QuantLinear would break the graph, which means 400 breaks a forward. A `torch.library.custom_op` with a fake shape keeps the graph whole (checked: fullgraph passes) |
| LLLite | `lllite.install` turns `type(mod) is nn.Linear` targets (self q/k/v, cross q, mlp layer1) into `LLLiteLinear` | The targets become QuantLinear, so they need a QuantLinear subclass with the same input correction |
| LoRA key map | `lora.key_map` takes `nn.Linear` only; QuantLinear is a plain `nn.Module` | The map must take QuantLinear too. A QuantLinear target gets a runtime term, a Linear target is merged as before |
| Compile guards | A Python float in a module attribute is a guard constant | Strength and alpha / rank are folded into the up factor. Each layer holds one term with every LoRA's factors stacked, so a strength change is not a recompile, and neither is a second LoRA of the same total rank |
| Converted transformer | One file, `transformer/diffusion_pytorch_model.safetensors`, bf16, diffusers names. `_keep_in_fp32_modules` is `learnable_pos_embed`, and Anima does not use it | The INT8 file keeps diffusers names. The loader builds the model on meta from the folder's config |

## Estimate (before any end-to-end measurement)

These are kernel times on this card, measured one shape at a time (bf16 `F.linear` against
`ck.int8_linear` with ConvRot 256, 50 calls each). They cover the block linears of one forward at
1024² (4096 image tokens, 512 text tokens). The LoRA term is rank 32, `addmm_` in place:

| Linear (per block) | Rows | in → out | bf16 | INT8 | LoRA term |
| --- | --- | --- | --- | --- | --- |
| self q, k, v, out (×4) | 4096 | 2048 → 2048 | 0.659 ms | 0.268 ms | 0.096 ms |
| cross q, out (×2) | 4096 | 2048 → 2048 | 0.660 ms | 0.294 ms | 0.097 ms |
| cross k, v (×2) | 512 | 1024 → 2048 | 0.050 ms | 0.099 ms | 0.039 ms |
| mlp in | 4096 | 2048 → 8192 | 2.645 ms | 0.827 ms | 0.284 ms |
| mlp out | 4096 | 8192 → 2048 | 2.659 ms | 1.068 ms | 0.207 ms |

- Matmul share: the 40 blocks' linears take 374 ms of the 481 ms compiled sage forward that speed
  plan 2 measured, so they are 78% of it. Attention and the elementwise work make up the remaining
  107 ms. The shares at 832×1248 (4056 tokens) and 1360×768 (4080) are the same within 4%:
  358 and 360 ms.
- Cross-attention k and v run over 512 text rows. INT8 is slower there (quantizing the input
  costs more than it saves), so they stay bf16. INT8 covers the other eight linears of each block,
  2.35 B parameters.
- Speed: the linears go from 374 to about 150 ms, so a forward goes from 0.48 to about 0.26 s.
  After quantization overhead outside the kernel and the compile's lost fusion around the custom
  op, expect 30–45% less s/step. The spec's 15% bar sits well inside that range.
- With a LoRA on every block linear (rank 32), the terms add about 46 ms a forward. That is back
  to about 0.31 s, still well above the bar.
- VRAM: 2.35 B parameters drop from 2 B to 1 B each, which saves 2.2 GiB. The 8.24 GiB peak at
  1 MP would fall to about 6 GiB.
- Quality risk: per-layer error is about 1% (H3, phase 9). Thirty steps amplify bf16-level
  differences into pose changes (compile alone moves one seed by 13.3 mean abs pixel, phase 4),
  so parity is judged over six seeds against the phase-4 bar: ≤ 7 without a LoRA and ≤ 6.7 with one.

## Work items

1. `quant.int8_linear`: a `torch.library.custom_op` around `ck.int8_linear` (input activation
   included), with a fake that gives the output shape. `QuantLinear` calls it on kitchen's path.
   `quant.quantize_weight(w, group)` returns q and s as the files hold them.
2. `tools/quantize_anima.py`: reads the converted bf16 transformer and writes
   `anima-2.9b/anima-2.9b-int8-convrot.safetensors`. The eight linears of each block (`INT8_LINEARS`
   in `registry.py`) become per-row INT8, ConvRot 256, with `weight_scale` and `comfy_quant`, and
   every other tensor is copied as it is. The write is atomic and refuses to overwrite without
   `--force`.
3. `Settings.anima_int8` / `STUDIO_ANIMA_INT8` (bool, a restart applies it). With it on,
   `load_anima` loads every component but the transformer as before. The transformer is built on
   meta from its config, its block linears are swapped for QuantLinear, and it is filled from the
   INT8 file. A missing file fails the load and names the tool.
4. LoRA: `key_map` maps QuantLinear too, and `apply` gives each QuantLinear target one runtime
   term. That term stacks every LoRA's down factors, and its up factors carry strength · alpha / rank.
   Linear targets (cross k/v, the text encoder, the text conditioner) merge with backups as today.
   On a failure, every term goes back to none, alongside the merge restore.
5. LLLite: a QuantLinear target becomes `LLLiteQuantLinear`, the same correction on its input.
6. Catalogue: an `anima-2.9b-int8` entry for the file, fetched by `python tools/quantize_anima.py`.
   Every Anima pipeline needs it while the setting is on.
7. `tools/parity_image.py --int8`: ours bf16 against ours INT8, same settings and seeds, with no
   ComfyUI. `--strength` sets the LoRA's model strength. `tools/speed_gate.py run --ratio`.

## Checks

Automated (no GPU):

- The quantize tool on a tiny real `CosmosTransformer3DModel` (one block, hidden 256): the file
  holds I8 weights, (out, 1) F32 scales and the comfy_quant JSON for exactly the eight linears of
  each block. Every other tensor is bitwise the source. The loader's model gives the bf16 model's
  output within the INT8 error, and a second write without `--force` is refused.
- A runtime term against the merge: the same LoRA (28-block, remapped onto the block map, at
  strength 0.8) on a QuantLinear transformer adds exactly what the merged bf16 weights add,
  `x (W + ΔW)ᵀ − x Wᵀ`. A text-encoder key still merges. A switch to no LoRA leaves no term, and a
  failed file leaves no term and no merge.
- LLLite on a QuantLinear target adds its correction to the layer's input.
- Settings: `STUDIO_ANIMA_INT8` round trip. Catalogue: the entry and its pipelines follow the setting.

GPU, by hand (`tools/parity_image.py --int8`, seeds 1234 and 1–5, 1024², 30 steps, sage, compiled):

- The no-LoRA pair, INT8 against bf16: mean abs pixel diff recorded, bar ≤ 7.
- The LoRA pair (phase 2's 40-block file) at model strength 0.8 and at 1.0: INT8 runtime terms
  against the bf16 merge, bar ≤ 6.7.

Speed, through the app (scratch data dir, backend 8765): `tools/speed_gate.py run` at 1:1
(1024×1024), 2:3 (832×1248) and 16:9 (1360×768). Each is run with `STUDIO_ANIMA_INT8` off and on,
with a backend restart between them and the shipped defaults (compiled, sage, MagCache 0.06,
CFG end 0.6). The record is median s/step, the panel total and peak VRAM. The default becomes
INT8 only if s/step improves by at least 15% at every size and both parity pairs stay within the
phase-4 bar. The 1:1 run's adherence and grid are recorded beside it.

Live, through the app (visible scratch Chrome over CDP, Vite 5173): the settings screen shows the
new variable. With INT8 on, a t2i job with a LoRA, one with a pose control, and one face detail
finish, and each drawer shows its timings. Afterwards the node.exe on 5173 is killed by PID.

## Outcome

Measured 2026-10-30 on the RTX 3080 10 GB. `STUDIO_ANIMA_INT8` now defaults to on. That is the
user's choice (2026-10-30): the LoRA pair at strength 1 missed the phase-4 bar by 0.74, the rest
passed, and bf16 measured against itself moves nearly as much (see Parity).

### The file

`tools/quantize_anima.py` wrote 320 linears (eight in each of the 40 blocks) in INT8 ConvRot 256,
3.01 GiB in all, in 62 s. The bf16 transformer it was made from is 5.19 GiB.

### Parity (`tools/parity_image.py --int8`, sage, compiled, 1024², 30 steps, seeds 1234 and 1–5)

INT8 with runtime terms against bf16 with merged LoRAs, mean abs pixel diff:

| Pair | 1234 | 1 | 2 | 3 | 4 | 5 | Mean | Bar |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| No LoRA | 9.97 | 4.30 | 4.85 | 5.90 | 4.20 | 3.74 | **5.49** | ≤ 7: pass |
| Phase 2's 40-block LoRA, model 0.8 | 9.43 | 4.27 | 5.45 | 5.76 | 5.22 | 3.55 | **5.61** | ≤ 6.7: pass |
| The same LoRA, model 1.0 | 9.09 | 6.74 | 5.21 | 8.87 | 7.84 | 6.89 | **7.44** | ≤ 6.7: miss |
| Reference: bf16 eager against bf16 compiled, LoRA 1.0 | 5.19 | 5.60 | 5.03 | 9.47 | 5.75 | 6.22 | 6.21 | — |

- In the grids (`artifacts/speed/int8-parity/grid-*.webp`), every seed keeps its pose,
  composition, colours and the LoRA's look. The one visible change is seed 3 at LoRA 1.0, where
  one hand on the coat becomes two. Seed 1234 without a LoRA changes coat details.
- A runtime term adds what the merge adds (the unit test). The miss at 1.0 comes from the INT8
  base, not from the term. On real activations (one bf16 render, steps 3, 10 and 20), every
  quantized linear is 0.65–1.05% off, and no layer type stands out. `ff.net.0.proj` is 0.65%,
  `attn1.to_out.0` 1.05%. Keeping any one type in bf16 would cost its speed and leave the rest.
- Eager against compiled bf16 on the same six seeds is 6.21, so the bar sits 0.5 above the
  engine's own spread. INT8's 7.44 is 1.2 above that spread.

### Speed (`tools/speed_gate.py`, through the app)

The scratch data dir with backend 8765 was restarted between bf16 and INT8. Both ran the shipped
defaults: compiled, sage, MagCache 0.06, CFG 4.5, CFG end 0.6, 30 steps. The 8 prompts × seeds
101 and 202 gave 16 jobs per size. s/step and the job total are medians:

| Size | bf16 s/step | INT8 s/step | Δ | bf16 job | INT8 job | Peak bf16 → INT8 | Adherence bf16 / INT8 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1024×1024 | 0.371 | 0.202 | −46% | 17.1 s | 11.0 s | 8.27 → 6.08 GiB | 90.8 / 89.6 |
| 832×1248 | 0.361 | 0.215 | −40% | 16.5 s | 11.6 s | 8.27 → 6.08 GiB | 92.5 / 93.6 |
| 1360×768 | 0.366 | 0.206 | −44% | 16.6 s | 10.8 s | 8.27 → 6.08 GiB | 90.7 / 91.8 |

- The estimate held: the linears went from 374 to about 150 ms a forward, and sampling at 1024²
  went from 11.3 to 6.1 s. Every size clears the 15% bar by more than twice.
- The adherence moves (−1.2 to +1.1) are inside the tagger's 1.6-point spread between identical
  runs (speed 1). The 1:1 grid (`artifacts/speed/gate/int8-grid-1x1.png`) is clean. Compositions,
  colours, line work and the monochrome hatching match. The visible change is the chibi maid's
  apron in prompt 6, seed 202.
- The first job after a restart pays the compile, as before: 43.8 s with INT8, 41.6 s with bf16.

### Live, through the app

The setup was backend 8765 on the scratch data dir, Vite 5173, and a visible scratch Chrome over
CDP with DOM events only:

- Settings showed `STUDIO_ANIMA_INT8` with its help line. "On" was chosen there, and the screen
  said "1 change waits for a restart". After the backend command restarted, the row read On, and
  the API reported `running: 1` with nothing pending. Models listed "Anima 2.9B transformer, INT8
  ConvRot, 3.0 GB", needed by every Anima pipeline.
- Turbo used the official turbo LoRA, whose 448 block modules hit INT8 layers (runtime terms),
  cross k/v and adaLN (merged), and 60 text-adapter modules (merged). Job #269 ran cold after the
  restart, and its drawer showed "LoRA merge 0.9 s, sampling 11.5 s · 10 × 1.147 s/step, peak
  VRAM 6.09 GiB". Job #270 ran warm: sampling 3.09 s for 10 steps (0.309 s/step).
- "Extract pose" on that image gave map #273. Job #272 (Turbo + pose) and job #273 (pose, 30
  steps, no LoRA; the LoRA set reverted in 0.09 s) both finished, and the boy follows the girl's
  framing and umbrella hand. "Detail faces" on #275 then ran `detail.face` job #274 (20 steps,
  strength 0.4, the pose kept) to artifact #276, at peak 6.34 GiB. All five images are clean
  (`artifacts/speed/live-results.webp`).
- Afterwards, node.exe on 5173 (PID 43904), the backend (PID 36400) and the scratch Chrome
  (PID 54632) were killed by PID, and nothing listens on 5173, 8765 or 9222.

### Limits

- A new LoRA set, or a control set, is a new compiled graph on INT8 as on bf16, because the term
  shapes are guarded. One term per layer, with the strength folded in, means a strength change
  and a second LoRA of the same total rank reuse the graph.
- While Anima is offloaded, its LoRA factors stay on the GPU (rank 32 over 320 layers is about
  100 MB).
- The file is made locally. A machine without it fails the Anima load with the command to run,
  and the Models screen names it.
- Review round 1: comfy-kitchen was installed in the env but declared nowhere, so an install from
  `requirements.txt` would have loaded INT8 Anima on QuantLinear's eager path (2–18× slower than
  kitchen, phase 9) without a word. `requirements.txt` now pins `comfy-kitchen==0.2.35`. With
  INT8 on, `load_anima` refuses to start when kitchen is missing or its CUDA backend cannot run
  `int8_linear` (`quant.kitchen_problem`). The error names the install command and the setting
  that turns INT8 off. H3 and MOSS keep their deliberate eager fallback, which is out of this plan.

### Focused checks

- `conda run -n ai-generation python -m pytest backend/tests/test_anima_int8.py
  backend/tests/test_lora.py backend/tests/test_video_h3.py backend/tests/test_video_wan.py
  backend/tests/test_moss.py backend/tests/test_moss_charref.py backend/tests/test_image_editing.py
  backend/tests/test_screens.py backend/tests/test_step_cache.py
  backend/tests/test_control_detailer.py`: all passed (208 before the default changed). After it,
  `test_anima_int8.py test_screens.py test_fetch_models.py test_api.py test_moss.py`: 61 passed.
- `npx tsc -b` and `npm run build` in `frontend/`: exit 0. The frontend is unchanged, because
  the settings screen draws the new variable from the backend's list.
