# Generative image and video studio — overview and decision list

This is a decision list, not an implementation plan. It lays out the options at each fork so an
abstract request can be narrowed into a concrete program. The first row of each options table is
the recommendation, and it rests on the verified facts below. Once the decisions settle, this file
is split into phase plans (`1-…`, `2-…`).

Readers are agents. The person reads chat replies, not this file.

## Decision log

| Date | Decision | Chosen | Differs from recommendation |
| --- | --- | --- | --- |
| 2026-09-24 | B1 inference engine | Own engine on diffusers | Yes — recommended ComfyUI headless. Consequences in "B1 outcome" |
| 2026-09-24 | F2 LLM location | Both API and local, behind one adapter | Yes — recommended API only |
| 2026-09-24 | U1 frontend stack | React + Vite + shadcn/ui, wrapped in Tauri | Yes — recommended web only |
| 2026-09-24 | U3 screen paradigm | Gallery-centred, plus a dedicated comic editor | No |
| 2026-09-24 | Purpose | P1 (follows from U3) | No |
| 2026-09-24 | Image model | Civitai `Anima-2.9B` v1.0 | — |
| 2026-09-24 | Task modes | Image: t2i, i2i, inpainting. Video: t2v, i2v (F5, F6) | — |
| 2026-09-24 | Usage | Personal only. No commercial use, no multi-user → B7 fixed at A | No |
| 2026-09-24 | C3 layout library source | Extract from MangaZero | Partly — recommended hand-made templates to start, MangaZero to extend |
| 2026-09-24 | C4 panel render | One generation per panel | No |
| 2026-09-24 | C5 lighting consistency | Scene tags → colour matching → low-strength i2i unifying pass | Adds step D to the recommendation |
| 2026-09-24 | C6 speech bubbles | Vector by default, generated-in-image as an option | No |
| 2026-09-24 | U1 backend launch | Tauri spawns the Python backend as a sidecar | Yes — recommended a separately started backend. The HTTP-only contract stays, so a browser can still attach during development |
| 2026-09-24 | F4 SeedVR2 model | 3B FP8 | No |
| 2026-09-24 | F5 first Wan pipelines | I2V-A14B + distillation LoRA, Animate-2-14B | Adds Animate-2 |
| 2026-09-24 | Phase ordering | Vertical slice | No |
| 2026-09-24 | Sampler parity | Pulled into phase 1 at the user's request: ComfyUI-equivalent samplers and schedules in the engine | Yes — phase 1 had recorded it as a later quality task |
| 2026-09-24 | Palette (design pass step 4) | Monochrome graphite, dark | No — recorded in `DESIGN.md` |
| 2026-09-25 | F1 draw method, unit | Shuffle bag, per image | No |
| 2026-09-25 | F1 pixel budget | User-set (`megapixels`), default 1 MP | No recommendation existed |
| 2026-09-25 | F3 application | Merge into the weights (ComfyUI style), not `set_adapters` | Yes — reasons in `2-ratios-lora.md` work item 4 |
| 2026-09-25 | F3 strength | Separate model and text-encoder strength per LoRA | — |
| 2026-09-25 | F3 management screen | Previews, tags, favourites, in phase 2 | — |
| 2026-09-25 | F2 flow | Automatic: expansion inside the generate job, one variant per image | Yes — recommended expand → preview → generate |
| 2026-09-25 | F2 tag dictionary | Gelbooru tag API | Yes — recommended a Danbooru API fetch |
| 2026-09-25 | F2 providers | API = Gemini, `gemini-3.5-flash-lite` or `gemini-3.1-flash-lite` (measured); local = Ollama, model chosen by a bake-off of stock, abliterated and Heretic builds. One adapter module: Gemini over its OpenAI-compatible endpoint, Ollama over its native `/api/chat` | Yes — recommended Claude API; the Anthropic format drops out. Details in `3-prompt-expansion.md`. The local candidates and the VRAM path are superseded by the rows below |
| 2026-09-25 | F2 Korean input | Gemini translates a Korean idea before the local model; refusals and Korean understanding are not bake-off criteria | — |
| 2026-09-25 | Privacy boundary | Agents read ComfyUI structure only; never records, logs, images, LoRA metadata or TIPO | — (user mandate, `.wiki/privacy-boundary.md`) |
| 2026-09-25 | F2 local models | Uncensored builds only (abliterated, Heretic, uncensored), never stock. Candidates picked by release date and Hugging Face downloads. Selectable: `HauhauCS/Gemma-4-E4B-Uncensored-HauhauCS-Aggressive` (default, highest character accuracy at 100 % schema validity), `HauhauCS/Qwen3.5-9B-Uncensored-HauhauCS-Aggressive`, `llmfan46/Qwen3.5-9B-ultra-uncensored-heretic` — all Q4_K_M; any other is a 422 | Yes — the plan's bake-off included stock builds |
| 2026-09-25 | F2 Gemini models | Both selectable; default `gemini-3.5-flash-lite` (character + series 62.5 % vs 50 %), also used for translation | — (the plan's rule picked it) |
| 2026-09-25 | F2 time budget | At most 1 minute of expansion per image, first model load excluded. Rules out Qwen3.8-27B (dense, split across GPU and CPU) and Qwen3.6-35B-A3B (18 GB, reloaded per job) | — (user requirement) |
| 2026-09-25 | F2 VRAM path | The local LLM runs on the GPU while Anima waits in system RAM (`ModelRegistry.offload`), then moves back: no reload, no recompile. Every load and move back passes one gate (`Expander.free_gpu`): our models confirmed unloaded; another Ollama model holding VRAM refuses the move | Yes — replaces the plan's beside / evict / CPU modes |
| 2026-09-25 | F2 tag dictionary fetch | Count-ordered `pid` paging, stopped at count 50: 147 640 tags. `tools/split_proxy.py` (`--split-hello`) passes this network's SNI filter | Yes — the plan specified a full scan by id (measured at ~11 h) |
| 2026-09-25 | F2 Gemini safety settings | None sent: the OpenAI-compatible endpoint rejects them, and the documented default is Off | Yes — the plan set the lowest block level explicitly |
| 2026-09-25 | Planning horizon | Every phase up to the comic is planned now, in full: phases 4–11 (see "Roadmap to the comic"). The comic recipe itself (C2–C8, Jev, layout library, lettering) is phase 12 and is not planned yet | — (user requirement) |
| 2026-09-25 | Phase order | Engine parity first, then image editing, upscaling, video, screens, character sheets | No |
| 2026-09-25 | Left out before the comic | Latent previews during sampling (optimization cost), a fast ESRGAN-class upscaler, frame interpolation, character LoRA training (C1-B) | — |
| 2026-09-25 | Model file location | Read in place from the ComfyUI model folders for now. Once this program replaces ComfyUI, models move into `<data_dir>/models/`, converted where that helps; every plan marks the in-place paths as temporary | — (user: ComfyUI will be retired) |
| 2026-09-25 | Missing model files | Fetched by a tool script per phase (pinned versions, `CIVITAI_TOKEN` from `.env`), skipped when already present. Exception: the H3 checkpoint and its turbo LoRA, moved by hand into `<data_dir>/models/minimax-h3/` | No |
| 2026-09-25 | Prompt weighting | ComfyUI syntax: `(tag)`, `(tag:1.2)`, `\(` escapes. The LLM expansion still emits no weights | No |
| 2026-09-25 | Baseline parity | Fix until the no-LoRA ComfyUI pair is as close as the LoRA pair (mean abs pixel diff about 7, same pose), comparing text encoding, attention and VAE tensor by tensor | No |
| 2026-09-25 | F6 inputs | Gallery items and uploaded files; an upload becomes a gallery Artifact | No |
| 2026-09-25 | F6 inpainting | LLLite only (`anima-lllite-inpainting-v2`), no differential-diffusion fallback | Partly — recommended LLLite plus a differential fallback |
| 2026-09-25 | F6 composition control | Pose and depth, each with a preprocessor that extracts it from an image. Lineart and scribble dropped | Narrows the overview's four |
| 2026-09-25 | F6 mask | Brush, eraser, invert, plus SAM click-to-select | Adds SAM |
| 2026-09-25 | Face detailer | New: detect anime faces, re-draw each face enlarged through inpainting. A generate-bar toggle (original kept) and a follow-up action | — (new feature) |
| 2026-09-25 | WD tagger | New: fills prompts of uploads, feeds the video prompt expansion, and tags every image for gallery tag search | — (new feature) |
| 2026-09-25 | F4 invocation | Follow-up action on any Artifact, plus an "upscale when done" option on recipes | Adds the recipe option |
| 2026-09-25 | F5 Wan model | Civitai DaSiWa Wan2.2 I2V 14B Lightspeed, High + Low experts (`DasiwaWAN22I2V14BLightspeed_boundbite{High,Low}V10`), both required | Yes — replaces official GGUF + distillation LoRA |
| 2026-09-25 | F5 Wan LoRA | Strength per expert (High, Low) on one chip; pairs found by `high`/`low` in file names; a one-sided LoRA goes to its expert only | No |
| 2026-09-25 | F5 Wan defaults | First frame plus an optional last frame; 480p class at the source ratio, 81 frames, 16 fps; all user-changeable | No |
| 2026-09-25 | F5 over-smooth motion | Both fixes: at generation (the slow, floating motion of distilled models) and as a post-process frame hold (on twos / threes, variable) for a cel-animation feel | — (user requirement) |
| 2026-09-25 | F5 t2v | A recipe, Anima first frame → i2v (the first recipe in the job layer), plus H3 T2VA | No |
| 2026-09-25 | F5 video prompt | The F2 adapter writes it per model from the source image's prompt, its WD tags and a short idea; off = typed by hand | No |
| 2026-09-25 | F5b MiniMax H3 | New video model: DaSiWa MiniMax H3 Hybrid v2 int8 with a turbo multistep LoRA. Modes I2VA, FL2VA, T2VA, Ref2VA. Audio on, mute option. LoRAs must apply to i2v | — (user requirement) |
| 2026-09-25 | C1 character sheet | Before the comic: fixed tags + LoRAs with strengths + reference images, one chip in the generate bar; the references also feed H3 Ref2VA | Widens C1-A |
| 2026-09-25 | Settings screen keys | Typed in the app, written to `.env`; the screen shows only "set" | No |
| 2026-09-25 | Reproducing pre-phase-4 images | Kept: a request without the new `engine` field runs the phase 1–3 conditioning path, so copied parameters still reproduce | No |
| 2026-09-25 | H3 default canvas | 480p class (≈0.4 MP), 5 s, turbo 4 steps; all user-changeable | No |
| 2026-09-25 | F6 composition control, final | Pose, depth, and `anima-lllite-any-test-like-v2` (the Base v1.0 mixed control: lineart, scribble, greyscale input) | Adds any-test-like v2 to pose and depth |
| 2026-09-26 | F5 Wan motion defaults | `motion_amplitude` 1.15, `cfg_high` 2.0 (a more decisive move for ~1.6× the time of a clip), from the user's A/B of 1.0 / 1.15 / 1.3 × 1.0 / 2.0 | `cfg_high` differs — the plan shipped 1.0 |
| 2026-09-26 | F5 Wan LoRAs at run time | Applied as runtime terms on the FP8 layers (`y += s·(x·Aᵀ)·Bᵀ`), never merged: a merge would need a bf16 copy of each 14 GB expert | No |
| 2026-09-26 | F5 Wan memory | Only the running expert's RAM is pinned, released when a clip ends; a video upscale runs with every model dropped from RAM and VRAM first; Anima and Wan are never resident together — fetching one drops the other (Anima offloaded beside Wan left 0.7 GiB free and paged for 4.5 min) | Yes — the plan pinned both experts (27 GB) and kept both families in RAM within a 52 GB budget |
| 2026-09-26 | F5 i2v size | The first frame's own ratio at the megapixel budget; no ratio picker in Animate | — (user requirement) |
| 2026-09-26 | Queue, not batch | VRAM is the limit (RAM is not), so work runs one piece at a time: a bar batch of N becomes N queued jobs (seed + 1 each), SeedVR2 streams video in chunks, and the bar shows every running and waiting job with its place and a cancel | Unit "per image" confirmed; adds the visible queue |

## Purpose

| Candidate | One line | Consequence |
| --- | --- | --- |
| P1 (chosen) | A solo creator mass-produces images from a few tags and a sentence, then carries picked ones into video, upscaling and comics | The gallery is the centre; everything else is a follow-up action on a gallery item |
| P2 | A comic author makes pages; image generation is raw material | The page editor is the centre |
| P3 | Several people share one GPU | Accounts, queue fairness and permissions come first |

## Verified facts (2026-09-24)

| Item | Fact | Effect on design |
| --- | --- | --- |
| Hardware | RTX 3080 10GB (Ampere, sm_86), 64GB system RAM | NVFP4, SageAttention 3 and FP8 compute are out (Blackwell/Ada only). FP8 is a storage format only. Large models assume RAM offload |
| Image model | Civitai `Anima-2.9B` v1.0 (2026-08-13, community fine-tune of Anima). bf16 5.6GB, int8 2.9GB. Same architecture as Anima 2B with DiT blocks 28 → 40, identical block shapes and key names, 2.92B parameters | Loads into the diffusers Anima pipeline with the block count set to 40. Text encoder (Qwen3-0.6B) and VAE (Qwen-Image VAE) come from original Anima |
| 2.9B block layout | The 12 extra blocks are interleaved: each starts as a copy of the block before it, then is trained. New positions: 2, 5, 8, 11, 14, 17, 21, 24, 27, 30, 33, 36. The other 28 positions are the frozen originals, byte-identical to `anima-base-v1.0` blocks 0–27 in order (verified by hashing norms of every block and the full `q_proj` of blocks 7, 8 and 39) | LoRA and LLLite trained on base Anima address blocks 0–27. Remap base block `b` to the `b`-th original position; the new blocks get no adapter. Derive the map by hashing at load time rather than hard-coding it |
| 2.9B prompting | Character must be followed by its series, then many appearance tags. Keep `highres`, `absurdres`, year tags; artist tags recommended; weighting and negatives matter; prompt the background; `cinematic composition`, `dynamic angle` help | Goes into the F2 expansion instructions |
| Anima conventions | Danbooru tags + natural language mixed; lowercase tags with spaces; tag order `[quality/meta/year/safety] [1girl/1boy…] [character] [series] [@artist] [general]`; artists need `@`; weights need higher values than SDXL; 512²–1536² | F2 output assembly and F1 pixel budget |
| Anima control | `Comfy-Org/Anima-LLLite`: pose, depth, lineart, scribble, inpainting. Reference implementation `kohya-ss/ComfyUI-Anima-LLLite` (Apache-2.0, `control_net_lllite_anima.py`) | Inpainting and composition control exist; they must be ported into the engine |
| Licence | Anima is non-commercial; this program is personal | No constraint. Distribution, billing and multi-user features are out of scope |
| Video | Newest open weights in Wan-AI's official HF org are Wan2.2 (I2V-A14B, T2V-A14B, TI2V-5B, Animate-2-14B from 2026-07). Wan 2.5/2.6 are API only. A third-party claim of Wan 2.7 open weights is not backed by the official org | Local video is designed on Wan2.2 |
| Upscaler | SeedVR2 v2.5.24 (2025-12): 3B/7B, FP8 and GGUF, image and video, BlockSwap, VAE tiling, standalone CLI, Apache-2.0 | Runs as a subprocess (F4) |
| diffusers Anima | `AnimaModularPipeline` since 2026-05, img2img blocks since 2026-07, both in release 0.40.0. Official converted `circlestone-labs/Anima-Base-v1.0-Diffusers`. Converter `scripts/convert_anima_to_diffusers.py` | B1 is feasible |
| diffusers Anima LoRA | `AnimaLoraLoaderMixin` rejects ComfyUI-format `.alpha` keys; fix PR #14165 still open | Pin diffusers and patch the conversion in the engine |
| ComfyUI memory (reference) | Dynamic VRAM default since v0.18 (2026-03); async offload and pinned memory default on NVIDIA | The techniques to reproduce in B1 |
| Jev | TypeSafe AI's hosted "System One" model: state + typed questions (`Choice`, `Score`, `Noul`) → constrained answers with probabilities; questions in one request run in parallel. Text only, 64k context (32k state), $0.042 per million input tokens, SDK `typesafe-sdk` 0.7.1, no documented cap on options. Open Jev-compatible reimplementations exist (AnyJev, ruling, poorjev) | C3 layout selection and other closed-set choices |

## Verified facts (2026-09-25)

| Item | Fact | Effect on design |
| --- | --- | --- |
| DaSiWa Wan2.2 I2V | Two files, 13.5 GiB each, in `ComfyUI/models/diffusion_models`. ComfyUI quantized format (`quantization.bits` FP8): per linear an `F8_E4M3` weight, an `F32` scalar `weight_scale` and a `U8` `comfy_quant` descriptor; keys `model.diffusion_model.blocks.*`. Existing pieces: `umt5_xxl_fp8_e4m3fn_scaled`, `Wan2.1_VAE` | The engine reads ComfyUI's scaled FP8 and computes in bf16. Both experts fit in 64 GB RAM together; VRAM takes blocks by swap |
| MiniMax H3 | MiniMaxAI, open weights (2026-07-28), MiniMax H3 Community License. 33B dense transformer (about 13B of it AdaLN, precomputable), encoder = Qwen3-VL-32B, video VAE f16t4, stereo audio VAE (32 kHz). 24 fps, 4–15 s, native canvas 1344×768 at 16:9. Tasks T2VA, I2VA, FL2VA, Ref2VA (up to 9 images). diffusers 0.40.0 (already pinned) ships `MiniMaxH3ModularPipeline`, modular blocks only | B1 holds: no second engine. The encoder is the hardest part on 10 GB |
| H3 files | Moved to `<data_dir>/models/minimax-h3/`: `DasiwaMinimaxH3_dasiwaHybridV2_int8` (19.5 GiB, transformer only, keys `blocks.*`, `I8` weights with row-wise `F32` scales and `comfy_quant`, "INT8 Row-wise ConvRot (runtime)") and `minimax_h3_fl2va_bf16_turbo_multistep_fro099_r48_pruned` (0.8 GiB, `lora_A`/`lora_B`/`alpha` at ranks 1–512 plus full `diff`/`diff_b` patches on the AdaLN projections, keys `diffusion_model.*`). Still missing: the Qwen3-VL-32B encoder (int8 25 GiB on Comfy-Org; its NVFP4 build is Blackwell-only), video VAE, audio VAE | The LoRA merge must learn `diff` patches and per-key ranks. ConvRot int8 needs a runtime rotation before the int8 matmul; Ampere has int8 tensor cores |
| H3 cost estimate | The checkpoint is guidance-distilled: one forward per step, no unconditional pass (diffusers `denoise.py`). 50 blocks, attention width 7168, ≈19.3B parameters in the block linears. 768p (1344×768), 5 s ≈ 130k tokens: ≈5e15 FLOP in linears + ≈2.4e16 in attention per forward, about 11 min on the 3080. 480p class (≈0.4 MP), 5 s ≈ 50k tokens: about 2.5 min per forward. Turbo 4 steps ≈ 45 min (768p) / 10 min (480p); non-distilled 25 steps ≈ 4.5 h / 1 h. Minimum clip length is 5 s (`17n + 5` frames at 24 fps) | Turbo and a 480p-class canvas are the defaults. Activations at 768p (the MLP intermediate alone ≈7 GiB) need chunked feed-forward. Estimates, measured in phase 9 |
| Other files already present | `anima-lllite-inpainting-v2` (controlnet), SAM 3.1 and SAM ViT-B, SeedVR2 `seedvr2_ema_3b_fp8_e4m3fn` + `ema_vae_fp16`, `animayume_v10BaseFinal` (another Anima fine-tune) | Pose and depth LLLite, a face detector and a WD tagger are the files still to fetch for phases 5–6 |

## Architecture

```
┌──────────── Frontend (shell: shows state, collects input) ─────────────┐
│  gallery · generate bar · job queue · video · upscale · comic editor    │
└───────────────▲─────────────────────────────┬──────────────────────────┘
       event stream (progress, previews)       │ REST (types generated from OpenAPI)
┌───────────────┴─────────────────────────────▼──────────────────────────┐
│ API layer       validate request → create Job → publish events          │
├────────────────────────────────────────────────────────────────────────┤
│ Job layer       queue · scheduler (one GPU) · recipes (pipeline chains) │
├────────────────────────────────────────────────────────────────────────┤
│ Pipelines       t2i │ i2i │ inpaint │ prompt │ t2v │ i2v │ upscale │     │
│                 comic.* │ …  never import each other; I/O is Artifacts  │
├────────────────────────────────────────────────────────────────────────┤
│ Engine layer    model registry · VRAM budget · runner (diffusers)        │
├────────────────────────────────────────────────────────────────────────┤
│ Storage         artifact files + metadata DB + generation parameters     │
└────────────────────────────────────────────────────────────────────────┘
```

### The contract that keeps pipelines orthogonal

Pipelines never call each other. Every pipeline has one shape — typed request in, list of
Artifacts out — and composition happens one level up, in recipes that pass Artifact IDs along.
The comic recipe does not import t2i; it creates t2i jobs and receives their result IDs.

```python
class Pipeline(Protocol):
    name: str                      # "t2i.anima", "i2v.wan22", "upscale.seedvr2"
    Request: type[BaseModel]       # input schema = source of the frontend form
    def run(self, req, ctx) -> list[Artifact]: ...
```

What follows from it:

- A new feature is one registered pipeline. No other pipeline changes.
- `Request` schemas reach the frontend through OpenAPI, so forms are drawn from schemas and the
  frontend holds no logic.
- Swapping a model is another pipeline with the same `Request` shape.

## Backend decisions

### B1. Inference engine

| Option | What | Gains | Costs |
| --- | --- | --- | --- |
| A (recommended) | ComfyUI headless; pipelines fill workflow JSON templates | Native Anima/Wan/LLLite/SeedVR2 support and all memory tricks for free | Workflow JSON becomes the contract; custom-node version pinning; two processes |
| B | Import ComfyUI core (`comfy.*`) as a library | One process, fine control, memory management kept | Internal API, breaks on updates |
| C (chosen) | Own engine on diffusers/PyTorch, porting ComfyUI techniques | Full control, minimal dependencies | Engine owns memory management, LoRA conversion, previews |
| D | Mixed: images on A, video on a dedicated runner | Best path per modality | Two engines contending for VRAM |

### B1 outcome — own engine on diffusers

| Item | Status |
| --- | --- |
| Anima-2.9B | No diffusers conversion published. Convert with `scripts/convert_anima_to_diffusers.py`, transformer config `num_layers` = 40. Original Turbo/Aesthetic convert the same way |
| Anima LoRA | Pin diffusers 0.40.0; the engine folds `.alpha` into the weights before loading (the logic of PR #14165), then applies the 2.9B block remap |
| Anima LLLite | Not in diffusers. Port `control_net_lllite_anima.py` from `kohya-ss/ComfyUI-Anima-LLLite`; architecture params are read from safetensors metadata. Apply the 2.9B block remap |
| Wan2.2 | Official `Wan-AI/Wan2.2-I2V-A14B-Diffusers`, `T2V-A14B-Diffusers`, `TI2V-5B-Diffusers`, `Animate-2-14B-Diffusers` |
| SeedVR2 | Outside diffusers; standalone CLI (F4) |

What ComfyUI gave for free that the engine now owns:

| ComfyUI technique | Means in the own engine | Still to build |
| --- | --- | --- |
| Dynamic VRAM, async offload, pinned memory | diffusers group offloading with CUDA streams | Cross-model residency: which model to evict |
| Model cache and switching | None | Model registry + LRU + VRAM budget table. The core of the engine |
| FP8 storage | Layerwise casting (store FP8, compute bf16) | — |
| GGUF | diffusers GGUF quantization config | File conventions |
| SageAttention 2 | diffusers attention backend switch | Fallback when missing |
| VAE tiling | VAE tiling methods | — |
| Caching | First Block Cache and other diffusers cache hooks | Per-pipeline toggles |
| `torch.compile` | Regional (per-block) compile | Recompile policy vs F1 random ratios |
| LoRA hot-swap | Own merge with CPU backups (phase 2); diffusers' loader reads neither kohya keys nor the text encoder | Format conversion (kohya/ComfyUI) and the 2.9B remap |
| Progress and previews | Step callbacks | Latent → low-res preview (TAESD-style or linear approximation) |
| Embedded workflow metadata | None | B5 parameter embedding |

Re-check the diffusers API names above against the pinned version at implementation time.

### B2. Optimizations (multi-select)

Only what works on an RTX 3080 10GB.

| Class | Technique | Target | Note |
| --- | --- | --- | --- |
| Memory | Group offload with streams, pinned memory | All | B1 outcome |
| Memory | Block swap | Wan 14B, SeedVR2 | 64GB RAM makes it viable |
| Memory | VAE tiling | High-res, video, upscale | Near-lossless |
| Memory | Text encoder on CPU / freed right after encoding | Wan (umT5); Anima's Qwen3-0.6B can stay on GPU | |
| Quantization | FP8 weight storage, bf16 compute | Wan, SeedVR2 | Ampere has no FP8 compute |
| Quantization | GGUF Q4–Q8 | Wan 14B, SeedVR2 7B | The realistic way to fit 14B in 10GB |
| Attention | SageAttention 2 | All | Ampere supported; SA3 is Blackwell-only |
| Compile | `torch.compile` | DiT blocks | First-run cost; recompiles on resolution change |
| Fewer steps | Distilled Anima (8–12 steps, CFG 1) | t2i | Only if a distilled 2.9B appears; base 2.9B needs full steps |
| Fewer steps | lightx2v-style 4–8 step Wan LoRAs | t2v, i2v | What makes video usable on 10GB |
| Caching | TeaCache / MagCache / First Block Cache | Wan, long t2i | Quality/speed trade; small gain on distilled models |
| Guidance | CFG 1 (distilled), CFG-Zero*, APG | All | CFG 1 removes the unconditional pass |
| Residency | Model LRU, pre-warm the recent pipeline | Engine | Load time dominates perceived speed |

Default set: memory techniques + GGUF for Wan + SageAttention 2 + Wan step distillation.
Turn on `torch.compile` and caching only after measuring.

### B3. API and realtime

| Option | What | Gains | Costs |
| --- | --- | --- | --- |
| A (recommended) | FastAPI REST + WebSocket (progress, preview images) | Auto OpenAPI, bidirectional (cancel, reprioritise) | Reconnect handling |
| B | FastAPI REST + SSE | One-way, simpler | Binary previews awkward |
| C | gRPC | Strong types | Browser needs a gateway |
| D | tRPC / GraphQL | Frontend convenience | Little benefit with a Python backend |

### B4. Job queue and scheduling

One GPU, so one GPU job at a time.

| Option | What | Gains | Costs |
| --- | --- | --- | --- |
| A (recommended) | In-process asyncio queue + SQLite job table (restart recovery) | Zero dependencies, sufficient | Single machine |
| B | Redis + arq/RQ | Separate workers | Run Redis |
| C | Celery | Mature | Heavy, weak on Windows |
| D | Temporal/Prefect | Retries for long recipes | Overkill |

Scheduling policy: FIFO / group by model to minimise loads (recommended) / priority (previews
before batches).

### B5. Storage and metadata

| Option | What | Note |
| --- | --- | --- |
| A (recommended) | Filesystem (`outputs/YYYY-MM-DD/`) + SQLite + parameters embedded in PNG/MP4 | Reproducible from files alone |
| B | PostgreSQL + filesystem | Only for P3 |
| C | S3-compatible (MinIO) + DB | Only for cloud GPU |

Artifact record: `id, kind(image|video|page|text), path, parent_ids, pipeline, request_json, seed, created_at`.
`parent_ids` gives lineage ("which image did this video come from").

### B6. How pipelines are defined

Python modules + a registry decorator, discovered by scanning `pipelines/`. Workflow-JSON
pipelines left with B1-A; entry-point plugins are overkill for one user.

### B7. Deployment

Fixed: local, single user, `localhost` only, no auth. Sending heavy jobs to a cloud GPU stays
possible because the frontend only knows an address (U1 outcome).

## Feature decisions

### F1. Aspect ratios and random generation

Ratios are "ratio + pixel budget"; resolution is computed. Anima works in 512²–1536², so the
default budget is about 1024², sides snapped to multiples of 16.

| Decision | Options |
| --- | --- |
| Draw method | Uniform / weighted / shuffle bag — no repeat until all used (recommended) / sequential |
| Unit | Per image (recommended) / per batch |
| Presets | 1:1, 4:5, 3:4, 2:3, 9:16, 16:9, 21:9, custom |
| Pixel budget | Fixed ~1MP / per ratio / user-set |
| Reproducibility | Drawn ratio and seed stored on the Artifact (required) |

With `torch.compile`, every resolution change recompiles. If both are on, pick either dynamic
shapes (`dynamic=True`) or per-ratio precompilation.

### F2. LLM prompt expansion

Input: base tags + a natural-language description. Output: Danbooru tags + natural-language caption.

| Decision | Options | Note |
| --- | --- | --- |
| LLM location | Decided: Gemini (API) and Ollama (local) behind one adapter module | Gemini over its OpenAI-compatible endpoint; Ollama over its native `/api/chat`, the only Ollama API that takes `keep_alive`. The local LLM runs on the GPU while Anima waits in system RAM (decision log, F2 VRAM path) |
| Output format | JSON schema enforced. Phase 3 narrows it to `{rating, characters[], series[], general[], caption}` per variant | Code assembles the Anima tag order; quality, year and artist tags stay with the user |
| Tag validation | Decided: Gelbooru tag dictionary + typo fix (no alias source in the Gelbooru API) | Drops tags that do not exist |
| Variants | 1 / N (recommended, multiplied with F1 ratios) | |
| Mode | Tags only / caption only / mixed (recommended) | Anima trained on mixed |
| User tags | Locked (recommended) / editable by the LLM | |
| Cache | Reuse on identical input | Not in phase 3: each Generate should give new variants, and a call costs about half a cent |

The 2.9B prompting rules from the facts table go into the system instructions.

### F3. LoRA

| Decision | Options |
| --- | --- |
| Scope | Namespaced by base model; Anima and Wan LoRAs never mix |
| Application | Stack with per-LoRA strength |
| Metadata | Trigger words from the safetensors header (recommended) / Civitai lookup / manual |
| Switching | Decided: merge into the weights from CPU backups (ComfyUI style); the engine does format conversion and the 2.9B remap. `set_adapters` dropped — see `2-ratios-lora.md` |
| Management screen | File list only / previews, tags, favourites |

### F4. Upscaling (SeedVR2)

| Decision | Options | Note |
| --- | --- | --- |
| Model | 3B FP8 (recommended) / 3B GGUF / 7B GGUF / 7B sharp | 7B needs block swap on 10GB and is slow |
| Integration | Standalone CLI as a subprocess (recommended) / import repo code as a library | A subprocess returns all VRAM on exit and isolates dependencies; cost is model reload time |
| Targets | Image and video, same pipeline, branch on `kind` | |
| Invocation | Standalone pipeline (recommended) / post-step option | Standalone works on any Artifact |

The SeedVR2 repo is pinned to a commit; its requirements are merged into `requirements.txt`.

### F5. Video — t2v and i2v (Wan)

| Option | Model | On 10GB | Use |
| --- | --- | --- | --- |
| A (recommended) | i2v: Wan2.2-I2V-A14B GGUF + 4–8 step distillation LoRA | Works with block swap and offload; 480p first | i2v quality |
| B | t2v: Wan2.2-T2V-A14B GGUF + distillation LoRA | Same as A | t2v quality |
| C | Wan2.2-TI2V-5B — one model for t2v and i2v | Comfortable, 720p | Speed, iteration |
| D | Wan2.2-Animate-2-14B | Works, slow | Drive a character with a reference video |
| E | Register all and choose in the UI | — | Registration is the only cost |

t2v can also be a recipe: Anima first frame → Wan i2v. The style then matches Anima, which is
better for anime output.

Further decisions: first frame only / first and last frame; length (81 frames default); expand the
video prompt with F2 or not. A14B alternates high-noise and low-noise experts, so their
residency policy sets the speed.

### F6. Image modes — t2i, i2i, inpainting

Three pipelines over the same Anima model, differing only in input.

| Mode | Means | Status |
| --- | --- | --- |
| t2i | Anima base pipeline | In diffusers |
| i2i | Start from noised source latents (strength 0–1) | In diffusers 0.40.0 |
| Inpainting | LLLite inpainting weights (4-channel, mask input) | Port from `kohya-ss/ComfyUI-Anima-LLLite` |
| Composition control | LLLite pose, depth, lineart, scribble | Follows the inpainting port; only the weights change |

| Option | Method | Gains | Costs |
| --- | --- | --- | --- |
| A (recommended) | LLLite inpainting | Trained inpainting, natural seams | Port work plus the 2.9B remap |
| B | Differential diffusion (reset unmasked latents every step) | Model-agnostic, tens of lines | Seams can show |
| C | A by default, B as fallback | Both | Two paths |

The mask is painted in the frontend (brush, eraser, invert) and sent as a black-and-white PNG.

## Comic decisions

There is no standard method. Single-model page generators (DiffSensei, DreamingComics) do not fit
Anima's architecture, so the comic is a recipe of stages taken from different places. Each stage
is its own pipeline; what flows between stages is one page document.

```
situation (natural language)
 1 script      LLM → per panel {scene, characters, shot, lighting, lines[speaker, emotion]}  (C2)
 2 layout      deterministic filter → Jev Choice among existing layouts                       (C3)
 3 render      one Anima generation per panel at the panel's ratio (+ character sheet/LoRA)    (C4)
 4 post        scene tags → colour matching → low-strength i2i unifying pass                  (C5)
 5 bubbles     shape, size, position, tail                                                    (C6)
 6 lettering   find the bubble interior, fit text at its centre                               (C7)
 7 compose     page document → PNG / webtoon / PDF, layers kept                               (C8)
```

The page document (JSON) holds the layout, per-panel prompts, seeds and image IDs, bubble shapes
and lines. C8's layered format is this document, so any stage can be rerun alone (edit a line →
rerun 5–7 only).

### C1. Character consistency

| Option | Method | Consistency | Cost |
| --- | --- | --- | --- |
| A (start here) | Character sheet: fixed tag set per character + seed policy | Weak (hair, clothes) | Near zero |
| B | Character LoRA trained on Anima base (kohya `anima_train_network.py`), remapped to 2.9B | Strong | Training per character; a training pipeline |
| C | Reference edit model (Qwen-Image-Edit-2511, multi-reference) | Medium–strong | 20B-class, slow on 10GB; style may drift from Anima |
| D | Composition control + partial regen: LLLite pose/lineart, inpaint faces only | Supporting | Models already exist |
| E | Port research methods (DiffSensei, CVPR 2025; DreamingComics, 2025-12) | Strong | Different architectures; DreamingComics code not linked |

Path: A → add D → B for characters that need it. C and E are watched, not planned.

### C2. Script and dialogue (LLM, F2 adapter)

The script comes back as JSON: per panel scene, characters, shot, lighting, and lines (speaker,
emotion, text). Shots come from a closed list that maps straight to Danbooru tags
(`close-up`, `cowboy shot`, `full body`, `from above`, `from below`, `dutch angle`, …).

| Decision | Options |
| --- | --- |
| When lines are written | With the script (recommended; bubble sizes known early) / after rendering, by a vision LLM looking at the finished panel / script first, vision pass to polish |
| Granularity | Whole page at once / two steps: story beats → panels (recommended) |
| Line constraints | Max characters per bubble; Korean wraps at word (eojeol) boundaries |
| Lighting and time of day | Set once per scene, injected into every panel prompt (C5 step 1) |

### C3. Layout selection — existing layout library + Jev

Decided source: MangaZero (DiffSensei's dataset, MIT). Extract panel boxes per page, normalise to
unit coordinates, deduplicate by panel-set similarity, keep hundreds to thousands of layouts.
A recursive-split procedural generator is still needed as the "none fit" fallback.

| Source | Scale | Status |
| --- | --- | --- |
| MangaZero panel boxes, normalised and deduplicated | Hundreds–thousands | Chosen |
| Recursive-split procedural generator | Unlimited | Required fallback |
| Hand-made templates | 30–50 | Not chosen; cheap to add later |
| Panel detector (YOLO26 Manga109 segmentation, MIT) over one's own pages | Any | Not chosen |
| Manga109-s | Tens of thousands of panels | Academic licence, application needed |

Each layout carries a text description, because Jev cannot see images: panel count, row
structure, reading direction, per-panel area rank and aspect, emphasis panel, diagonals /
borderless / bleed, rhythm (slow build, climax…). Everything except rhythm is computed from
coordinates; rhythm is labelled once by an LLM.

| Option | Method | Gains | Costs |
| --- | --- | --- | --- |
| A (recommended) | Deterministic filter (panel count = script panel count, reading direction, page ratio) down to tens of candidates, then one Jev `Choice` with the script as state; in the same request a `Noul`: "does the emphasis panel match the climax panel?" | Fast, cheap, probabilities; low confidence falls back to the generator | External API |
| B | Jev `Score` per candidate → top | Full ranking | One question per candidate (still one request) |
| C | General LLM JSON choice (F2 adapter) | No Jev needed | Slower, no probabilities |
| D | Jev-compatible open implementation (AnyJev, ruling…) over a local model | Offline; matches F2's local path | Calibration quality varies |
| E | Embedding similarity (script summary ↔ layout description) | Instant, no model call | Shallow judgement |

Per the Jev docs, include a "none fit" option; if chosen, use the procedural generator. The same
pattern picks shot type per panel and bubble shape per line (C6).

### C4. Rendering inside the layout

Decided: one generation per panel. Panel ratio → F1 resolution → Anima → crop to the panel.
Existing pipelines unchanged, maximum resolution per panel; continuity across panels is C5's job.

Kept as later options: whole-page generation with panel borders as LLLite lineart control (needs
SeedVR2 for resolution); overscan + outpaint across borders for panel-breaking figures (after F6);
per-panel pose picked from a pose library by Jev and fixed with LLLite pose.

Monochrome manga: generate with `monochrome, greyscale, screentone`, or generate in colour and
convert to halftone.

### C5. Consistency post-processing — lighting and colour

Decided pipeline, in order:

1. Scene tags: C2's scene lighting, time of day and colour tone go into every panel prompt. Free,
   largest effect.
2. Colour matching: move each panel's LAB mean/variance (or histogram) to a reference panel.
   Deterministic and instant; cannot change light direction.
3. Low-strength i2i unifying pass: each panel through Anima i2i (strength 0.2–0.35) with the
   shared lighting prompt. Lighting converges while style holds; characters can drift slightly,
   so keep the pre-pass image in the page document for rollback.

Not planned: page-wide LUT grading; relighting models (Qwen-Image-Edit-2509-Relight LoRA, LBM
relighting) — 20B-class, slow on 10GB, style drift.

### C6. Speech bubbles

Decided: vector bubbles by default, generated-in-image as an option.

| Path | Method | Gains | Costs |
| --- | --- | --- | --- |
| Default | Vector bubbles drawn at composition. Size from line length, tail aimed at the speaker's face | Full control of shape and position; edits need no regeneration | Can look pasted on |
| Option: generated | Anima draws empty bubbles from tags; the C7 detector finds them | Blends with the art style | Count and position uncontrolled; mismatches force regeneration |
| Option: inpainted (later) | Mask at a chosen spot → LLLite inpainting draws only the bubble → C7 finds the interior | Position control + style | After F6; slow |

Shape follows the line's emotion (normal, shout, thought, whisper, narration) — a closed set, so
a Jev `Choice`. Position: the lowest-cost cell on a candidate grid that avoids detected faces and
bodies and preserves reading order.

### C7. Lettering — find the bubble, put the text at its centre

| Detector | What | Licence |
| --- | --- | --- |
| `ShadowB/Manga109-panel-balloon-text-yolov26-segmentation` (recommended) | YOLO26s; panel, balloon and text masks; self-reported mAP50 0.975 | MIT |
| `ogkalu/comic-text-and-bubble-detector` | RT-DETR-v2; bubble / text in bubble / free text; boxes only; loads with transformers | Apache-2.0 |
| `kitsumed/yolov8m_seg-speech-bubble` | Single-class bubble segmentation | Check upstream card (converted copy is GPL-3.0) |
| `ragavsachdeva/magiv3` | Panels, characters, text, speaker matching | Heavy |

With vector bubbles the shape is already known and no detection is needed; detection serves the
generated-bubble option and face avoidance.

Centring is not the box centre. Take the point inside the mask farthest from its edge (maximum of
OpenCV `distanceTransform`) as the centre, find the largest rectangle around it that stays inside
the mask, and binary-search the font size to fit. Text then never touches the wall of an oval or
irregular bubble. Horizontal (Korean) or vertical (Japanese) writing; render as SVG (editable,
recommended) or bake with Pillow.

### C8. Output formats (multi-select)

Single-page PNG / webtoon vertical strip / PDF, CBZ / layered (page document JSON + panel images).
The layered form is what makes per-stage reruns and editor changes possible.

### C9. Comic to video

Animate panels with F5 i2v for a motion comic. Pipelines are orthogonal, so the new code is one
recipe. Only "now or later" is open.

## Frontend decisions

The frontend is a shell: it renders state and forwards input to the API; it holds no generation
logic or validation rules. Forms are drawn from backend `Request` schemas.

### U1. Stack

Decided: React + Vite + TypeScript + Tailwind + shadcn/ui + Motion + TanStack Query + Zustand,
wrapped in Tauri. Rejected: SvelteKit (small canvas ecosystem), SolidJS (small ecosystem),
Next.js (SSR is pointless for a local tool), Gradio/Streamlit (cannot meet the "intuitive,
sensory, flexible" bar).

### U1 outcome — Tauri

The web UI inside Tauri still talks to the Python backend only over HTTP and WebSocket.
Who starts the backend — decided B (sidecar); see "Sidecar consequences".

| Option | What | Gains | Costs |
| --- | --- | --- | --- |
| A (recommended) | Backend runs separately; Tauri only knows its address. During development the UI also opens in a browser | Frontend and backend independent; a remote GPU works unchanged | Two launches |
| B | Tauri spawns the Python backend as a sidecar | One icon | Bundling Python and CUDA dependencies is heavy |
| C | A for development, B for release | Both | Two paths |

Tauri-only APIs (file dialogs, drag-and-drop, notifications) are optional enhancements; the UI
must work in a plain browser.

### U2. Supporting libraries

| Use | Options |
| --- | --- |
| API types | `openapi-typescript` + `openapi-fetch` (recommended) / orval |
| Gallery | TanStack Virtual masonry (recommended) / react-photo-album |
| Comic editor canvas | react-konva (recommended) / Fabric.js / tldraw (check SDK licence) |
| Mask painting (F6) | Same canvas library as the comic editor |
| Video | Native `<video>` (recommended) / Vidstack |
| Shortcuts | Native `keydown` / tinykeys |

### U3. Screen paradigm

Decided: gallery feed + bottom generate bar + right detail drawer; video, upscale, i2i, inpaint
and "add to comic" are follow-up actions on a selected item; the comic has its own editor screen.
(Rejected: workspace tabs, node graph, chat-driven.)

### U4. Screens (draft)

1. Gallery — generate bar, ratio picker, LoRA chips, job queue
2. Detail drawer — parameters, lineage, follow-up actions (video, upscale, i2i, inpaint, variants, add to comic)
3. Comic editor — page list, panel canvas, character sheets, bubble and line editing
4. Models and LoRAs
5. Settings — LLM keys and endpoints, Jev key, optimization toggles, storage paths

Values (colours, type, spacing) go into `DESIGN.md` before building; polish follows the
`design-pass` skill.

### U5. Three things to fix before wiring screens to the server

| Item | Default |
| --- | --- |
| Account boundary | Single local user (B7). No accounts |
| Async ownership | Every result arrives with a `job_id`. A screen applies only the `job_id`s it created; unknown IDs only refresh the gallery. Late results of cancelled jobs are dropped |
| Validity | "May this be submitted" (schema validation, backend) and "is this worth keeping" (user choice, favourites) are separate questions |

## Environment

Dependencies live in one file, `requirements.txt` at the repo root; the Python version is stated
in its header comment.

| Item | Value | Why |
| --- | --- | --- |
| Python | 3.12.x | numpy 2.5 and the SeedVR2 CLI need ≥3.12; `triton-windows` needs <3.15; every wheel below exists for 3.12 |
| CUDA | 13.0 wheels (`torch==2.14.0+cu130`) | PyPI's Windows torch is CPU-only; driver 591 supports CUDA 13; sm_86 still supported |
| SageAttention | 2.2.0 Windows wheel (woct0rdho build, cu130, torch ≥2.10) | PyPI only has 1.x |
| diffusers | `==0.40.0` | First release with Anima t2i and img2img; the LoRA `.alpha` workaround targets this version |
| OpenCV | `opencv-python`, not headless | SeedVR2 requires it; the two packages cannot coexist |
| ultralytics | AGPL-3.0 | Fine for personal use |

```
conda create -n ai-generation python=3.12
conda activate ai-generation
python -m pip install --upgrade pip setuptools wheel
python -m pip install -r requirements.txt
python -m pip install -e backend --no-deps   # from phase 1 on: makes `studio` importable anywhere
```

Verification (2026-09-24): `uv pip compile` for Python 3.12 on Windows resolves with no conflicts
(103 packages; the CUDA torch build is selected). Actual install and GPU runs are not yet verified.

SeedVR2 runs as a subprocess in this same environment. Its code is `numz/ComfyUI-SeedVR2_VideoUpscaler`
pinned to a commit; its requirements are merged into `requirements.txt`.

## Phase ordering

| Option | Order | Trade-off |
| --- | --- | --- |
| A (recommended) | Vertical slice: one t2i path end to end (backend + frontend) → ratios and LoRA → prompt expansion → i2i and inpainting → upscale → video → comic | A usable program after every phase |
| B | All backend, then all frontend | Contract validated late |
| C | Engine and optimizations first, measured, then features | Speed settled early, nothing visible for long |

## Sidecar consequences (U1 = B)

- The sidecar owns a Python 3.12 + CUDA environment. Bundling it (PyInstaller or an embedded venv)
  is heavy; the first sidecar launches the existing conda env's interpreter by path and defers
  real bundling.
- Until bundling, "sidecar" means a process spawned from Rust (`std::process::Command`), not
  Tauri's `Command.sidecar`, which only runs binaries declared in `bundle.externalBin`.
- Tauri must stop the backend on exit and must not orphan GPU memory; SeedVR2 subprocesses are
  children of the backend, so killing the tree matters.
- The contract is unchanged: the UI still speaks only HTTP/WebSocket to an address, so a
  browser attaches to the same backend during development.

## Roadmap to the comic

Phases 1–3 are merged (`1-t2i-slice.md`, `2-ratios-lora.md`, `3-prompt-expansion.md`). Every phase below gets its own plan at the level of phases 1–3 (verified
facts, work items, checks, exit criteria); what only a measurement can settle is written as a
table to fill in after measuring. Model paths that point into the ComfyUI folders are marked as
temporary in each plan (decision log, model file location).

| Phase | File | Contents |
| --- | --- | --- |
| 4 | `4-engine-parity.md` | Baseline ComfyUI parity (text encoding, attention, VAE, compared tensor by tensor); ComfyUI prompt weighting |
| 5 | `5-image-editing.md` | Uploads as Artifacts; shared request base for image pipelines; `i2i.anima`; LLLite port with the 2.9B remap; `inpaint.anima`; mask canvas (brush, eraser, invert, SAM click); WD tagger (upload prompt fill) |
| 6 | `6-control-detailer.md` | LLLite pose, depth and any-test-like v2 with their preprocessors; face detailer as a generate-bar toggle and a follow-up action |
| 7 | `7-upscale.md` | `upscale.seedvr2` as a subprocess, image and video; follow-up action; audio track preserved |
| 8 | `8-video-wan.md` | Offload engine (block swap, FP8 scaled); `i2v.wan22` on DaSiWa High + Low; per-expert LoRAs; over-smooth fixes (generation side and frame hold); video prompt via F2 + WD tags; recipe layer and the Anima → i2v recipe with the upscale option; video in the gallery |
| 9 | `9-video-h3.md` | `*.h3` pipelines for I2VA, FL2VA, T2VA, Ref2VA; Qwen3-VL-32B encoder on 10 GB; ConvRot int8; turbo LoRA and H3 LoRAs (`diff` patches); audio with mute |
| 10 | `10-screens.md` | Settings screen (keys to `.env`, toggles, paths, defaults); models screen; WD tags for every image and gallery tag search |
| 11 | `11-characters.md` | Character sheets: tags, LoRAs, reference images; a generate-bar chip; references into H3 Ref2VA |
| 12 | — | The comic recipe (C2–C8). Not planned yet |

## Open questions

None blocking. Phases 1–11 are implemented (2026-09-26); next is planning phase 12, the comic.
