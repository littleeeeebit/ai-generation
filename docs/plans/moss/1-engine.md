# MOSS 1 — MOSS-Image as an image engine beside Anima

Goal: MOSS-Image Base and SFT, in Comfy-Org's INT8 ConvRot files, generate images from the image
window as an engine the user picks beside Anima, with the model card's own defaults, on the
RTX 3080 10 GB / 64 GB RAM machine. Results land in the gallery with parameters that reproduce
them.

Out of this plan: the bf16 MOSS transformer and encoder files; reference images, CharRef LoRA and
edit mode (the next plan); the comic renderer; JSON layout prompts and the colour/depth control
LoRA; MOSS i2i and inpainting; LoRA loading for MOSS (a MOSS request has no `loras` field, and a
character sheet's LoRAs are not carried into it).

Decisions this plan rests on (the spec `moss-image-engine`, 2026-10-29):

| Decision | Chosen | Rejected |
| --- | --- | --- |
| Weights | INT8 ConvRot transformer and encoder: the 5.0 GiB transformer stays on the 10 GB card beside activations, and the engine already runs this `comfy_quant` layout for H3 | bf16 with group offloading (9.5 GiB cannot stay resident; new offload code, 1.5–2× slower forwards) |
| Variants | Base and SFT both selectable: CharRef is trained on Base, SFT gives cleaner text and layouts | Base only |
| Encoder | Streamed layer by layer through the H3 encoder path | CPU bf16 encoder (18 GiB RAM, tens of seconds per prompt) |
| Pipeline code | The official `pipeline_moss_image.py` vendored (Apache-2.0, 440 lines); nothing runs remote code | `custom_pipeline` with `trust_remote_code` |

## Verified facts (2026-10-29)

| Item | Fact | Effect |
| --- | --- | --- |
| Releases | `OpenMOSS-Team/MOSS-Image-Base` @ `85975793`, `-SFT` @ `f972bd4b`, Apache-2.0, ungated. Same `pipeline_moss_image.py` (byte-identical), same transformer and scheduler configs | One vendored file and one config set for both |
| Comfy-Org files | `Comfy-Org/MOSS-Image` @ `530a4c94`: `diffusion_models/moss_image_{base,sft}_int8_convrot.safetensors` 5,413,698,958 B each; `text_encoders/qwen3.5_9b_int8_convrot.safetensors` 9,748,121,532 B; `vae/flux2-vae_small.safetensors` 249,521,340 B | Catalogue entries `moss-base-int8`, `moss-sft-int8`, `moss-encoder-int8`, `moss-vae`, plus `moss-configs` (OpenMOSS's configs and tokenizer) |
| Transformer | `MOSSImageTransformer`: dim 3072, 24 heads, 42 blocks, ffn 8192, text_dim 4096, latent_channels 128 (FLUX.2's 32 × 2×2 patch), so 1024² is a 64 × 64 token grid | — |
| INT8 layout | Per block: `proj.qkv` I8 [9216, 3072], `proj.o` [3072, 3072], `proj.ffn_up_gate` [16384, 3072], `proj.ffn_down` [3072, 8192], each with F32 row `weight_scale` and `comfy_quant` `{"format": "int8_tensorwise", "convrot": true, "convrot_groupsize": 256}`; norms, text embedder, time embedding and modulations BF16; `rope.bands` F32 [16]; `layers.N.comfy_attention.config` = `{"attention": "comfy_kitchen_int8"}` | The official model has `proj.q`, `proj.k`, `proj.v`; ComfyUI's `comfy/ldm/moss_image/model.py` (commit `0df1646a`) fuses them as `chunk(3)` = [q; k; v]. The engine builds the vendored model with a fused `proj.qkv`, so the file's names are the model's; the attention hint is skipped, `rope.bands` checked against the computed value |
| ffn order | Both the official and ComfyUI's block read `ffn_up_gate` as [hidden \| gate] into SiTU | No reorder |
| Encoder | `Qwen3_5Model` (transformers 5.17 has it): 32 decoder layers, 24 linear-attention (gated delta) and 8 full-attention, hidden 4096. The pipeline uses `last_hidden_state` (after the final norm) of the chat-templated prompt with `enable_thinking=True`, one unpadded forward per prompt | `Qwen3_5TextModel` on text alone: positions are plain aranges on all axes, as Qwen3_5Model gives text-only input |
| Encoder file | `model.language_model.*` (embed_tokens INT8 ConvRot too; every projection INT8 group 256), `model.visual.*` (group 64), `lm_head.*`, `mtp.*` | Only the language model is read; the rest is named as unused, anything else fails the load |
| VAE | `AutoencoderKLFlux2` with the small decoder (96–384 channels); `flux2-vae_small.safetensors` has the same 251 keys, shapes and dtypes as OpenMOSS's diffusers `vae/` weights | Built from OpenMOSS's `vae/config.json`, loaded strictly; decoded in float32 as the pipeline does |
| Sampling | Card defaults: flow-matching Euler, 50 steps, CFG 3, shift 5, negative branch skipping block 22 (zero-based), empty negative; two forwards per step; noise float32 from a CPU generator; sides positive multiples of 16 | `t2i.moss` defaults. The vendored `MOSSImageScheduler` snaps the shifted grid to the training grid |
| Kitchen | comfy-kitchen 0.2.35 fuses only `swiglu` into its INT8 quantizer, not SiTU | SiTU runs unfused before `ffn_down` |
| Download | `hf_hub_download` through Xet ran at ~2 MB/s and stalled unauthenticated; plain HTTPS ranges scale with connections | The files here were fetched with parallel ranges and checked against the Hub's LFS sha256; the catalogue's fetch command is unchanged |

## Work items

1. Catalogue and fetch. `engine/catalogue.py` ENTRIES `moss-base-int8`, `moss-sft-int8`,
   `moss-encoder-int8`, `moss-vae` (Comfy-Org, pinned) and `moss-configs` (OpenMOSS, pinned:
   transformer, text encoder, VAE and scheduler configs, tokenizer with its chat template), all
   under `<data_dir>/models/diffusion_models/moss-image` (`Settings.moss_dir`). Specs in the
   `image` family, each listing `t2i.moss`; the variants name their registry groups. GET /models
   reports them with present/missing and the fetch command.
2. Vendored pipeline. `engine/pipeline_moss_image.py`: the official file with an Apache-2.0
   header naming source and revision; unchanged below it.
3. Engine (`engine/moss.py`). The transformer: the vendored class on meta, `proj.q/k/v` replaced
   by one `proj.qkv`, the block forward patched (the original casts activations to its q weight's
   dtype, int8 here), filled through `wan.fill` so every block projection becomes a
   `quant.QuantLinear`. `transformer_names` checks the file against the model key for key and
   fails naming missing and leftover keys. The encoder: H3's streaming (meta model, each layer read
   with plain reads onto the GPU before it runs and dropped after), the INT8 embedding read row by
   row and dequantized as the layer would; its key check names unknown keys. Prompt encodings are
   kept in a small LRU, so a prompt (and the empty negative) is encoded once. Sampling is
   `MOSSImagePipeline.__call__`'s loop with a progress and cancel hook; decoding its batch-norm
   denormalisation and unpatchify, then the VAE, tiled when `STUDIO_VAE_TILING` is on.
4. Registry. Groups `moss-image-base` and `moss-image-sft` in one family `moss`: Base and SFT may
   wait in system RAM together, never beside Anima, Wan or H3. `lend_if_cheap` treats a MOSS group
   like Anima's (cheap to move for the tagger).
5. Pipeline (`pipelines/t2i_moss.py`). Request: prompt, negative (empty), `variant` base|sft,
   ratios and megapixels (0.25–2 MP, sides multiples of 16 in 256–2048; a side rounds down or up
   where the nearest multiple of 16 would leave the band), steps 50, CFG 3, shift 5,
   `uncond_skip_layer` 22 (null runs the negative whole), seed, batch, characters. Characters add
   their tags after the prompt as for Anima (`cast.apply`); their escaped parentheses are unescaped,
   since MOSS has no weight syntax. Stored params carry the drawn ratio, the seed and the final
   prompt. At CFG 1 no negative is encoded or run: one forward per step.
6. Image window. The Text mode's Model choice: Anima / MOSS Base / MOSS SFT. An engine entry may
   carry request values (MOSS's `variant`); switching between Anima and MOSS keeps the prompt,
   seed, batch, characters and ratios, and resets the rest to the target's defaults; Base ↔ SFT
   is one pipeline and keeps every value but the variant (`switchValues`). Copying a MOSS image's
   parameters opens MOSS with them, a null skip layer included (a null the schema allows is sent
   as null, not dropped to the default 22). The request has no `expand`, so the bar shows no
   Expand switch for MOSS and never sends one to it.
   An engine choice may name the one catalogue entry only it needs (`Engine.model`): a missing
   SFT file disables MOSS SFT alone, not MOSS Base, which shares `t2i.moss`.

## Checks

- Backend, no GPU (`backend/tests/test_moss.py`): request defaults and refusals; sizes (832×1216,
  2 MP 1:1 = 1440²); characters' tags join and no LoRAs come in; a synthetic Comfy-Org-style INT8
  file loads and matches the vendored model on the same dequantized weights, with and without the
  skipped block; the key map names a missing and a leftover key; encoder key classification; the
  embedding rows dequantize as the layer; catalogue paths, presence and fetch commands; the `moss`
  family never waits beside Anima; CFG 1 samples with no negative.
- Frontend: `npm test` (switching across families and Base ↔ SFT, a copied null skip layer, no
  `expand` to a schema without it), `npm run build`.
- Results on the final code (2026-10-29, after the review round 1 repairs):
  `python -m pytest tests/test_moss.py -q` → 10 passed in 11.60 s; `npm test` → tests 62, pass
  62, fail 0; `npm run build` → built in 1.07 s. The full suite is the server's gate.
- Live, through the app in the browser over CDP (no OS pointer), on a scratch data dir: one
  1024×1024 and one 832×1216 image per variant with an agent-written tag prompt; s/forward, total
  seconds per image, peak VRAM (nvidia-smi), encoder seconds; Anima renders again afterwards; all
  four images viewed and described; then the node.exe on 5173 killed by PID.

## Outcome

Live run 2026-10-29, through the app: backend on a scratch data dir, Vite on 5173, a visible
scratch Chrome window driven over CDP with DOM events (no OS pointer), the Text mode's Model
choice, the prompt, ratio, megapixels and seed set in the bar, Generate pressed. Card defaults as
the form showed them: Steps 50, CFG 3, Shift 5, Skip layer 22, empty negative. Seconds per image
are the job's created-to-finished time; VRAM is nvidia-smi's whole-card peak sampled every
250 ms, with the desktop's 1,768 MiB in it.

| Job | Variant | Size | Seed | Load | Encoder | s/forward (100 forwards) | Seconds | Peak VRAM |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | Base | 1024×1024 | 12345 | 25 s (cold) | 7.0 s prompt (54 tokens) + 4.3 s empty negative | 0.847 | 141.3 | 8,400 MiB |
| 2 | Base | 832×1216 | 777 | back from RAM | 3.2 s (49 tokens); negative cached | 0.807 | 89.5 | 8,457 MiB |
| 3 | SFT | 1024×1024 | 12345 | 6 s | none: both encodings cached | 0.856 | 95.8 | 8,431 MiB |
| 4 | SFT | 832×1216 | 777 | back from RAM | none: cached | 0.813 | 86.7 | 8,448 MiB |
| 5 | Anima | 1024×1024 | 12345 | MOSS groups dropped as another family, Anima loaded | — | — | 76.8 | 9,862 MiB (Anima's load) |
| 6 | Base, via the drawer's Copy parameters on job 1 | 1024×1024 | 12345 | 24 s | cached | 0.870 | 116.6 | 8,201 MiB |

Job 6 is bit-identical to job 1 (max absolute pixel difference 0); the PNG's `studio` text chunk
carries the pipeline and the full request (variant, ratio, megapixels, steps, CFG, shift, skip
layer, seed). The encoder warns that `causal_conv1d` and `flash-linear-attention` are not
installed and runs their PyTorch fallbacks; at 3–7 s per prompt that does not need fixing.

Prompts (written for this check): 1024² "1girl, solo, silver hair, long hair, blue eyes, white
sundress, straw hat, standing, sunflower field, blue sky, cumulus clouds, summer, smile, looking
at viewer, upper body"; 832×1216 "1boy, solo, black hair, short hair, red scarf, dark coat, hands
in pockets, standing, snowy street, night, street lamp, falling snow, full body, from side".

The images, viewed in one contact sheet:

- Job 1 (Base, 1024²): the silver-haired girl in a white sundress holds her straw hat with one
  hand, sunflowers to her waist, cumulus clouds in a blue sky, petals in the air. Clean anime
  rendering; every tag shows.
- Job 2 (Base, 832×1216): the boy stands side-on on a snowy pavement at night in a dark coat and
  red scarf, a street lamp top left, snow falling. Full body as asked, but small in the frame and
  dim; the hands are hidden by the coat.
- Job 3 (SFT, 1024²): the same girl, smiling at the viewer, a sunflower pinned to the hat, a
  sunflower field running to hills under clouds. Cleaner and more finished than Base on the same
  seed.
- Job 4 (SFT, 832×1216): the boy seen from the side and a little behind, scarf over the shoulder,
  a lit street of shop fronts, lamps and a parked car, snow falling. More detailed and better lit
  than Base.
- Job 5 (Anima, 1024²): the girl under a straw hat in a sunflower field; Anima renders normally
  after MOSS.

Found during the run and fixed: the SFT file from the earlier ranged fetch failed the Hub's LFS
sha256 and was fetched again (16 ranges, `b4d1475b…` matched); with SFT missing, MOSS Base was
disabled too, as the missing map was keyed by pipeline (now per engine choice, work item 6), and
the Model buttons repeated the React key `t2i.moss` (now keyed by label).

Review round 1 found four faults; each was reproduced, fixed and checked again in the app (visible
scratch Chrome over CDP):

| Fault | Reproduced | Checked in the app after the fix |
| --- | --- | --- |
| CFG 1 failed before sampling: the sampler indexed the absent negative | `None[None]` → `TypeError`, the new CPU test failed on the old code with it | Job 7, MOSS SFT at CFG 1 from the bar: done, 50 forwards (one per step), 0.365 s/forward at 592×880 |
| Base ↔ SFT reset ratios, megapixels and skip layer | `retarget` gave back `["1:1"]`, 1.0, 22 for 13:19, 0.5, 10 | MOSS Base set to 13:19, 0.5 MP, skip layer 10, then MOSS SFT: all three kept |
| A copied null skip layer was dropped, so the backend ran 22 | `toRequest` with `uncond_skip_layer: null` gave a body without it | Job 8 posted with null; its Copy parameters → Generate made job 9 with `uncond_skip_layer: null`, pixel-identical to job 8 |
| MOSS showed Expand and sent `expand`, which its request refuses (422) | `toRequest` sent `expand` to a schema without it | Expand shown for Anima, absent for MOSS Base and SFT |

Jobs 7 and 8 viewed: at CFG 1 the red-haired girl sits at a classroom desk by a window but her hair
is loose, not a ponytail (CFG 1 follows the prompt loosely); job 8 (CFG 3, no skipped block) has
the ponytail, the uniform with its red bow, the desk and the sunlit window.

The same rules elsewhere: among the bar's pipelines only `t2i.moss` has a nullable field with a
non-null default and only it lacks `expand` (checked over every request model); the negative is
built only in `t2i_moss`; the video forms already kept their values within one pipeline.
