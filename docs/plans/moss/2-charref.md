# MOSS 2 — a character from one reference picture (CharRef v2)

Goal: MOSS Base draws a character from one reference picture through the CharRef v2 LoRA, chosen
with the character chip, and a benchmark grid with tagger agreement shows how well it follows the
reference against an Anima baseline.

Out of this plan: more than one reference per image; the comic renderer (the next plan); training
LoRAs; the 8-step DMD LoRA and other MOSS speed LoRAs; a face-embedding identity score.

Decisions this plan rests on (the spec `moss-charref-reference`, 2026-10-29):

| Decision | Chosen | Rejected |
| --- | --- | --- |
| Mechanism | Port the Ostris edit mechanism into the vendored transformer: the official pipeline is text-to-image only, and the LoRA was trained in ai-toolkit's edit mode, where it does nothing useful without reference latents and the K/V cache | Loading the LoRA on the stock pipeline and judging the result |
| LoRA | Runtime terms on the INT8 layers, as the Wan path does | Merging into a bf16 copy |
| Measure | Tagger agreement on hair, eye and character tags as the number; the grid as the judgment (PixAI and the staging benchmark already measure identity this way) | Grid only; face-embedding similarity |
| Judge | The person judges "follows the reference" from the grid | An agent-chosen pass threshold |

## Verified facts (2026-10-29)

Sources, read for this plan: the CharRef card and file header (`7err4/MOSS-Image-CharRef` @
`70db7d88`); Ostris's ComfyUI node (`ostris/ComfyUI-MOSS-Image-Ostris-Edit` @ `8f9b50c0`,
`nodes.py`); ai-toolkit's MOSS model, the code the LoRA was trained with (`ostris/ai-toolkit` @
`b69b9831`, `extensions_built_in/diffusion_models/moss_image/`); ComfyUI's Qwen3.5 encoder and
MOSS tokenizer (`Comfy-Org/ComfyUI` @ `0df1646a`); transformers 5.17's `Qwen3_5Model`.

| Item | Fact | Effect |
| --- | --- | --- |
| The file | `moss_image_charref_v2.safetensors`, 148,697,656 B, LFS sha256 `1a77e982…0bac05`, Apache-2.0. 504 tensors, all BF16: `diffusion_model.layers.N.proj.{q,k,v,o,ffn_up_gate,ffn_down}.lora_{A,B}.weight` for N = 0–41, rank 32, no `alpha` keys (alpha = rank: the card's rank 32 / alpha 32). The keys are ComfyUI's dotted `diffusion_model.` names in peft's `lora_A`/`lora_B` spelling | Catalogue entry `moss-charref` under `<data_dir>/models/loras`. Every target is a block projection, all INT8 in the Comfy-Org file: runtime terms only, nothing merged |
| q, k, v | ai-toolkit trains on a fused `proj.qkv` and saves q, k and v apart (ComfyUI's convention); the Comfy-Org model (and ours) has the fused layer | The three pairs become one exact term on `proj.qkv`: downs stacked (96 × 3072), ups block-diagonal (9216 × 96), each with its alpha / rank |
| Card usage | Ostris's patch with kv_cache on, CharRef at 1.0; the prompt starts with `Same character and art style as Picture 1.`; negative = the same encoder with an empty prompt (and the picture); 50 steps, CFG 3, skip layer 22. Trained on MOSS Base | `t2i.moss` with a reference: Base only, the prefix once, the negative is the empty prompt with the picture; the card's sampling is already the default |
| Reference tokens | The reference's VAE latents (128 channels, 16 px grid) go after the text tokens, RoPE coordinates (r, f, h, w) = (1, text length, centred row, centred column): the target and the text have r = 0; the target's f is the text length too | `reference_rope`; the text length is each branch's own, so positive and negative have different reference K |
| Timestep 0 | The reference tokens take the block modulation of t = 0 (the shared `shared_block_modulation` at time embedding 0) | `_modulation(…, 0.0)` |
| Isolation and K/V cache | ai-toolkit's `kv_cache: true` (CharRef's training): reference queries attend only to reference keys, the target and text attend to all. So the reference's K/V do not depend on the step or the target: one pass over the reference alone at t = 0 records each block's post-RoPE K/V, and every step appends them as extra keys. A skipped block (22, negative branch) records nothing. ai-toolkit and the node keep one cache per branch | `reference_kv` per branch, once per image; `forward` appends them. The prediction is read from the target's tokens only |
| Vision tower | ai-toolkit's edit mode loads `Qwen3_5Model` with its vision tower; the picture is downscaled (never up, bicubic, antialiased, sides ≥ 32) to fit 384² pixels, then Qwen's `Qwen2VLImageProcessor` (Qwen/Qwen3.5-9B's preprocessor_config: patch 16, temporal 2, merge 2, mean and std 0.5, 256²–4096² pixels; it snaps sides to 32). The user turn is `Picture 1: <\|vision_start\|>` + `<\|image_pad\|>` × (grid / 4) + `<\|vision_end\|>` + prompt, chat-templated with thinking on, not truncated; `mm_token_type_ids` marks the pads for multimodal RoPE. The processor's own resize breaks the budget: its 256² minimum enlarges a 64×64 picture to 256×256, and its rounding to 32 takes 600×400 (470×314 after the 384² fit) to 480×320 = 153,600 px | `vision_input`, `token_ids(…, image_tokens)`, `encode(…, pixels)`. `vision_input` picks the final size itself: each side rounded to 32 but never past the picture's own, the longer side trimmed by 32 while over 384², and the processor's minimum lowered to 32² so it keeps that size (checked on its grid). A side under 32 px is refused at the request. An 832×1216 picture is 320×448 to the tower, 140 tokens, as in ai-toolkit; 600×400 is 448×320 and 64×64 stays 64×64 |
| Encoder file | `model.visual.*`: 27 blocks with INT8 ConvRot `attn.qkv`, `attn.proj`, `mlp.linear_fc{1,2}` (group 64) and bf16 biases and norms; bf16 `patch_embed` (Conv3d), `pos_embed`, `merger`. MOSS's `text_encoder/config.json` carries the vision config | The tower is read whole onto the GPU (0.5 GiB) for a prompt with a picture and dropped after; its key check names missing and leftover keys |
| Reference latents | ai-toolkit: at most 1 MP (`control_image_max_pixels`, downscaled only, bilinear), sides rounded to 16, VAE posterior mean, packed 2×2 as `(c pi pj)` and batch-norm normalised, the inverse of MOSS's decode | `reference_latents`. A sheet's first reference is an Anima render of about 1 MP (832×1216 is 52 × 76 = 3,952 tokens); a smaller picture is kept as it is, except that a side is rounded to 16 never past its own length (ai-toolkit's rounding would take 700 to 704; here it is 688). The VAE encodes tiled when `STUDIO_VAE_TILING` is on, as it decodes |
| Memory | A 1 MP reference's K/V: 2 × 3,952 × 3,072 × 2 B = 48.6 MB per block, 2.0 GiB per branch, 4.0 GiB for both; the card has about 1.8 GiB free beside the resident transformer and a 1.7 GiB desktop | The caches wait in pinned system RAM and stream to the GPU block by block into two fixed buffers on a side stream (`KvStream`). The first version allocated a fresh GPU tensor per block, the CPU queued a step ahead and the job ran out of memory |

## Work items

1. Catalogue and fetch. `moss-charref` in `engine/catalogue.py` ENTRIES (pinned) and specs (family
   image, no pipeline: plain `t2i.moss` runs without it); `python tools/fetch_models.py
   moss-charref` puts it in `<data_dir>/models/loras`.
2. Transformer (`engine/moss.py`). The patched block takes cached K/V (`kv`) or records its own
   (`capture`); without either it runs the vendored attention unchanged. `reference_kv`,
   `forward`, `KvStream`; `sample(…, reference=)` computes each branch's cache once per image.
   Without a reference `sample` runs the stock forward, bitwise as before.
3. Encoder (`engine/moss.py`). `vision_input`, `token_ids` with the picture's placeholders,
   `encode` through `Qwen3_5Model` (the streamed language model and the vision tower) for a
   prompt with a picture; the encoding LRU is keyed by prompt and picture.
4. LoRA (`engine/lora.py`). `moss_key_map`, `moss_targets` (every key reaches a layer as a pair
   with at most an alpha, q, k and v all three, or the file is refused naming the keys; a
   `diff` / `diff_b` full delta is refused too, since an INT8 layer cannot take one), `moss_apply` (runtime terms on
   the QuantLinears, strength × alpha / rank, factors on the layer's device; none restores the
   stock model). `MossModels.to` carries the terms with the transformer.
5. Request and run (`pipelines/t2i_moss.py`, `pipelines/cast.py`). `reference` (an image
   artifact; Base only, CharRef present, else a 422 naming the fetch command) and
   `reference_strength` (1.0, 0–2). A character chip on Base lends the first character's first
   reference unless the request names one; SFT's characters bring tags only. The run applies
   CharRef, prefixes the prompt once, encodes both prompts with the picture, encodes the
   reference latents and samples; the stored params hold the prefixed prompt and the reference,
   which is the output's parent.
6. Image window. MOSS Base shows a reference slot: the picked image ("Picture 1 #id", cleared with
   ✕), or the chip's character's first reference ("Picture 1: name"), or a hint; the drawer's
   "Use as reference" sets it. With a reference the prompt shows the prefix above it and the
   Reference strength knob appears; switching to SFT drops the picked reference.
7. Benchmark (`tools/charref_benchmark.py`, modelled on `tools/staging_benchmark.py`). Three
   agent-written characters with apart hair colour, hair length and eye colour; each one's
   reference an Anima render of its tags on a white background, set as the sheet's first
   reference; four scenes at seed 20261029, 832×1216, rendered with the character's chip as MOSS
   Base + CharRef and as Anima (the sheet's tags and LoRAs). PixAI tags of each result against
   the reference's on hair colour, hair length, eye colour and character tags; a contact sheet
   (reference | MOSS + CharRef | Anima, prompt and matches written in) and a JSON report with each
   cell's match share and the mean per engine, seconds and peak VRAM.

## Checks

- Backend, no GPU (`backend/tests/test_moss_charref.py`): the cached reference equals a joint
  isolated pass on both branches (the negative's skipped block and own text length included);
  without a reference the forward is the vendored one bitwise, and a job after a CharRef job
  samples bitwise as before it; runtime terms equal the merged LoRA (q/k/v rows, alpha / rank,
  strength); the real file's header matches every key on the full-size model and a stray or a
  missing k is refused by name; the picture's vision input and placeholders; reference latents
  invert decode, at most 1 MP; the request's refusals; a character lends its first reference to
  Base only; the prefix once; the catalogue entry.
- Frontend: `npm test`, `npm run build`.
- Live, through the app on a scratch data dir: the benchmark over the API; then the image window
  in a visible scratch Chrome over CDP (no OS pointer): MOSS Base with a character chip (the slot
  and the prefix shown), Generate; "Use as reference" from a drawer, Generate; switch to SFT (the
  slot gone, the reference dropped). Seconds per image and peak VRAM (nvidia-smi, 250 ms).
- The person judges the grid: does MOSS + CharRef follow the reference well enough?

## Outcome

Run 2026-10-29 on the RTX 3080 10 GB, the app on a scratch data dir (`STUDIO_DATA_DIR`, an empty
env file), CharRef fetched with `python tools/fetch_models.py moss-charref`, and the benchmark
driven through the API with `python tools/charref_benchmark.py run --out
artifacts/charref-benchmark`. Characters, scenes and prompts are the agent's own (the tool's
`CHARACTERS` and `SCENES`). Both engines get the sheet's tags in the prompt (the chip's cast);
MOSS also gets the picture. So the grid shows what the reference adds on top of the tags.

### Grid

[`assets/2-charref/contact-sheet.jpg`](assets/2-charref/contact-sheet.jpg): per row, the
reference | MOSS Base + CharRef v2 | Anima, with both prompts, the matches and the tagger's misses
and extras written in. The report is
[`assets/2-charref/charref-report.json`](assets/2-charref/charref-report.json).

### Tagger agreement (PixAI, the reference's tags in each group found in the result)

| Engine | Cells | Mean share | Hair colour | Hair length | Eye colour | Character |
| --- | --- | --- | --- | --- | --- | --- |
| MOSS Base + CharRef | 12 | 0.910 | 1.00 | 0.75 | 1.00 | none |
| Anima (sheet tags) | 12 | 0.875 | 1.00 | 0.69 | 1.00 | none |

The character group is empty for both: the tagger finds no character tag on agent-made
characters, which is correct. All misses are hair length: Hina's `very_long_hair` in a bust or
cropped shot (MOSS 3 cells, Anima 2), and Lena's `medium_hair` read as `short_hair` (MOSS 1,
Anima 3). The tagger cannot see what the reference adds beyond the tags: outfit details and hair
style.

### Time and memory

| | Seconds per image (job created to finished) | Peak VRAM (whole card, nvidia-smi 250 ms, ~0.95 GiB desktop in it) |
| --- | --- | --- |
| MOSS Base + CharRef, 832×1216 | median 133.1 (125.4–147.4); 167.7 for the first job (load 25 s, encoder with the picture 12.5 s) | 8,709 MiB (the jobs 7,997–8,709) |
| Anima, 832×1216 | median 37.0 (34.7–45.7); 81.4 for the first job (load) | 9,727 MiB (Anima's own load, as in MOSS 1) |

A forward with the reference takes 1.16 s against MOSS 1's 0.81 s at the same size (3,952 extra
keys in every block and the K/V streamed from RAM): +44 % per image. Both branches' K/V took
2.2 s per image. The first CharRef job ran out of memory in the per-block copies; `KvStream`
(two fixed GPU buffers, events) fixed it, and the 25 jobs after it (23 benchmark, 2 browser) ran without a failure.

### Every cell, by eye

Hina's reference: pink very long twintails with orange bobbles, yellow eyes, a long-sleeved white
sailor top, navy collar, red neckerchief, navy pleated skirt.

- Hina / library / MOSS: twintails, yellow eyes, long sleeves, collar and neckerchief as drawn;
  the bobbles shrink to small ties.
- Hina / library / Anima: pink hair worn loose, the twintails lost; a beige top.
- Hina / rooftop / MOSS: twintails, yellow eyes, long sleeves, navy collar, red neckerchief over the
  skyline; no bobbles.
- Hina / rooftop / Anima: one side ponytail and short sleeves; paler pink.
- Hina / beach / MOSS: the twintails with the orange bobbles, as in the reference; short sleeves
  and loafers.
- Hina / beach / Anima: low twin braids, short sleeves, barefoot.
- Hina / kitchen / MOSS: from the side, the twintail with an orange bobble; short sleeves.
- Hina / kitchen / Anima: a side ponytail, short sleeves; the colours right, no bobbles.

Kaito's reference: messy black short hair, red eyes, an oversized black jacket over a white tee,
a silver chain, black trousers.

- Kaito / library / MOSS: black jacket, white tee and silver chain, as in the reference.
- Kaito / library / Anima: a blazer over a white collared shirt, no tee; hair over the eyes.
- Kaito / rooftop / MOSS: jacket, tee, chain and black trousers, as in the reference.
- Kaito / rooftop / Anima: an open dress shirt under the jacket; no tee.
- Kaito / beach / MOSS: jacket, tee and chain; grey jeans and boots, lighter than the reference.
- Kaito / beach / Anima: a hooded jacket, tee, blue jeans, sandals.
- Kaito / kitchen / MOSS: a navy-black jacket, white tee, chain, from the side.
- Kaito / kitchen / Anima: a black jacket over a tee; the chain faint.

Lena's reference: wavy blonde medium hair, blue eyes, a green ribbon, a white cardigan over a
green dress.

- Lena / library / MOSS: blonde, green ribbon, blue eyes, cardigan and green dress; hair shorter.
- Lena / library / Anima: wavy blonde medium hair, cardigan, green shirt; no ribbon in view.
- Lena / rooftop / MOSS: the hair turns orange in the sunset (the tagger's `orange_hair`); green
  dress, a lilac cardigan.
- Lena / rooftop / Anima: blonde, a dark green collared dress, cardigan, a black ribbon.
- Lena / beach / MOSS: blonde, cardigan, green dress and the reference's tan shoes; a dark ribbon.
- Lena / beach / Anima: a short blonde bob, cardigan, green dress.
- Lena / kitchen / MOSS: blonde, green ribbon, cardigan, green dress; hair longer.
- Lena / kitchen / Anima: a blonde bob, a blue ribbon and an added blue apron.

In short: MOSS + CharRef keeps what the reference shows and the tags do not name (Hina's
twintails in 4 of 4 against Anima's 0 clear ones, the bobbles twice, Kaito's tee and chain in 4
of 4 against Anima's 2). It drifts on sleeve length (Hina 2 of 4) and once on hair colour (Lena,
rooftop). The tagger's numbers are close (0.91 against 0.875) because both engines get the tags.

### Image window (browser)

A visible scratch Chrome over CDP, DOM events only (`artifacts/charref/ui.py`):

- MOSS Base, before a chip: the slot hint, no prefix, no Reference strength. After the Lena chip:
  "Picture 1: Lena", "Starts with: Same character and art style as Picture 1.", and the knob
  ([`assets/2-charref/ui-chip.jpg`](assets/2-charref/ui-chip.jpg)).
- Generate (job 29, 182.7 s with the MOSS reload after Anima): the request had `reference: null`
  and `characters: [3]`. The stored prompt starts with the prefix once and ends with Lena's tags;
  `reference` is 3 and the parent is #3.
- The drawer's "Use as reference" on #2, the chip removed: "Picture 1 #2"
  ([`assets/2-charref/ui-drawer2.jpg`](assets/2-charref/ui-drawer2.jpg)). Generate (job 30,
  125.4 s): `reference: 2`, the prefix once, parent #2.
- MOSS SFT: slot, prefix and knob gone; back on Base the picked #2 was dropped and the chip's
  "Picture 1: Lena" showed again.
- The two renders beside their references:
  [`assets/2-charref/ui-results.jpg`](assets/2-charref/ui-results.jpg). Lena by the window: blonde
  (warmer than the reference), green ribbon, cardigan over the green dress. Kaito on the bench:
  black jacket, white tee, silver chain, red eyes.

### The person's judgement

Asked on 2026-10-29 with the grid open. The answer:

> 만약에 이미지 자체의 퀄리티를 배재하고, "캐릭터의 특징을 잘 따랐냐?"에 집중한다면, 그렇다고 할 수
> 있다. 다만, 자세한 특징 및 아트 스타일이 다르다.

That is: setting the image quality itself aside and asking only "did it follow the character's
features?", yes. But the detailed features and the art style differ from the reference. So
MOSS + CharRef follows the reference's character features. It does not carry over the fine
details or the reference's art style, although the prefix asks for "the same art style".
