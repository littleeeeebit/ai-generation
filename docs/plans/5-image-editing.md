# Phase 5 — uploads, i2i and inpainting

Goal: pick any gallery image, or drop a file of one's own into the app, and redraw it. "i2i"
re-renders the whole image at a chosen strength. "Inpaint" repaints only a masked area, drawn with
a brush or picked by clicking an object, through Anima's trained LLLite inpainting weights. An
uploaded image arrives with its prompt already filled in by a WD tagger. Every result lands in the
gallery with a link to the image it came from.

This phase adds the first inputs that are images, so it widens three layers at once: storage
(uploads and masks), the request (a shared base for every Anima pipeline), and the engine (the
LLLite port). It adds three pipelines, three engine modules, one table and two endpoints.

Decisions this phase rests on (decision log in `0-overview.md`, 2026-09-25):

| Decision | Chosen |
| --- | --- |
| F6 inputs | Gallery items and uploaded files; an upload becomes a gallery Artifact |
| F6 inpainting | LLLite only (`anima-lllite-inpainting-v2`), no differential-diffusion fallback |
| F6 mask | Brush, eraser, invert, plus SAM click-to-select |
| WD tagger | This phase: fill the prompt of uploads. Phase 8: video prompts. Phase 10: every image, gallery search |
| Model file location | Read in place from the ComfyUI folders for now; moved into `<data_dir>/models/` when ComfyUI is retired |

The privacy boundary applies: tests use synthetic images and masks; live checks use images the
agent generates from its own prompts, and the agent reads only API fields (status, sizes, ids).

## Verified facts (2026-09-25)

| Item | Fact | Effect |
| --- | --- | --- |
| diffusers img2img | `AnimaImg2ImgVaeEncoderStep` and `AnimaImg2ImgCoreDenoiseStep` in 0.40.0; `AnimaAutoCoreDenoiseStep` picks img2img when `image_latents` is in the state | The VAE encode and latent preparation exist. The sigma schedule is ours (`KSampler`), so the ComfyUI `denoise` semantics are implemented here |
| LLLite inpainting file | `ComfyUI/models/controlnet/anima-lllite-inpainting-v2.safetensors`, 62.6 MiB. Metadata: `lllite.version` 2, `cond_in_channels` 4, `inpaint_masked_input` true, `target_layers` `self_attn_q_pre,self_attn_kv_pre,mlp_fc1_pre`, `cond_dim` 128, `cond_emb_dim` 64, `mlp_dim` 64, `cond_resblocks` 4, no ASPP. Keys `lllite_dit_blocks_{0..27}_{self_attn_q_proj,self_attn_k_proj,self_attn_v_proj,mlp_layer1}.*` and `lllite_conditioning1.*` | Trained on Anima-Base v1.0 (28 blocks): the phase 2 block map places it on 2.9B, and the 12 inserted blocks get no module |
| LLLite references | `kohya-ss/ComfyUI-Anima-LLLite` (Apache-2.0, 550 lines, `control_net_lllite_anima.py`) and ComfyUI core `comfy/ldm/anima/lllite.py` + `AnimaLLLiteApply` in `comfy_extras/nodes_model_patch.py` (GPL-3.0) | Port the Apache one. The core node is what a ComfyUI parity image uses |
| Mask convention | White (1.0) = repaint, black = keep. Resized nearest to the control image, binarised at 0.5, appended as channel 4 scaled to [−1, 1]; with `inpaint_masked_input` the RGB inside the mask is zeroed first. A 4-channel weight without a mask is an error | Implemented exactly; the error kept |
| Recommended use | Model card: use img2img with a mask, otherwise colours shift slightly. Comfy-Org's template: 30 steps, CFG 4, euler + simple, LLLite strength 1.0 over the whole schedule, image resized to 1 MP | Inpainting starts from the source latents with a noise mask, not from empty latents |
| SAM | `facebook/sam3` and `facebook/sam3.1` are gated (manual approval). The ComfyUI folder holds `sam3.1_multiplex_fp16` in ComfyUI's own layout. `facebook/sam2.1-hiera-large` is Apache-2.0 and ungated; transformers 5.17 has `Sam2Model` | Click-to-select uses SAM 2.1. SAM 3's gain is text prompts, which were not chosen |
| WD tagger | `SmilingWolf/wd-eva02-large-tagger-v3` (Apache-2.0): `model.safetensors`, `config.json`, `selected_tags.csv`, loaded with `timm`. `timm` is not in the env. Categories in the CSV: 9 rating, 0 general, 4 character | Add `timm` to `requirements.txt`. Weights fetched by the tool script to `<data_dir>/models/wd-tagger/` |
| Upload parsing | `python-multipart` is already pinned | `UploadFile` works without a new dependency |
| Frontend | No canvas library installed | The mask painter uses a native `<canvas>`; U2's react-konva waits for the comic editor |

## Scope

In:

- Uploads: file → gallery Artifact (`pipeline = "upload"`)
- Masks as hidden Artifacts (`kind = "mask"`) so a request can name them and reproduce
- `parent_ids` filled for the first time, and shown in the drawer as lineage
- A shared request base for Anima pipelines; `t2i.anima` moves onto it unchanged
- `i2i.anima` with ComfyUI-equivalent `denoise`
- LLLite engine port with the 2.9B block remap and the sigma window
- `inpaint.anima`: LLLite inpainting + latent noise mask + a feathered pixel composite
- Mask editor: brush, eraser, invert, clear, grow/feather, SAM click (positive and negative points)
- WD tagger (engine module) filling an upload's prompt
- `tools/fetch_models.py` with the first entries (SAM 2.1, WD tagger); later phases add theirs

Out:

- Pose, depth and any-test-like control → phase 6 (the LLLite port here is what they reuse)
- Face detailer → phase 6
- Outpainting (extending past the borders) → not planned before the comic; C4 lists it for later
- Tagging every generated image and tag search → phase 10
- SAM 3 text prompts → not chosen

## Repository changes

```
backend/studio/
  engine/lllite.py          new: load, remap, wrap target linears, sigma window
  engine/sam.py             new: SAM 2.1 point prompts -> mask
  engine/tagger.py          new: WD tagger (CPU in this phase)
  engine/sampling.py        schedule(..., denoise) as ComfyUI's KSampler
  pipelines/anima_base.py   new: AnimaRequest (shared fields), sampling helpers
  pipelines/t2i_anima.py    on the base; no behaviour change
  pipelines/i2i_anima.py    new
  pipelines/inpaint_anima.py new
  jobs/store.py             artifacts listing excludes masks; ArtifactTag table
  jobs/queue.py             Output.parents -> parent_ids; validation context gains artifact lookup
  pipelines/sam_mask.py     new: sam.mask (points -> mask Artifact)
  api/app.py                POST /uploads, GET /artifacts/{id}/tags
  storage.py                write uploads and masks
  settings.py               comfy_models_dir (temporary), lllite paths, tagger/sam dirs
tools/fetch_models.py       new: pinned downloads, skip if present
frontend/src/
  GenerateBar.tsx           mode: t2i / i2i / inpaint, source chip
  MaskEditor.tsx            new: canvas painter + SAM clicks
  Gallery.tsx               drop / paste upload, lineage in the drawer, i2i / inpaint actions
DESIGN.md                   mask editor, mode switch, lineage
requirements.txt            timm pinned
```

## Work items

### 1. Shared request base

`pipelines/anima_base.py` defines `AnimaRequest` with every field `T2IAnimaRequest` has today
except `ratios` and `megapixels`: `prompt`, `negative_prompt`, `loras`, `steps`, `cfg`, `sampler`,
`scheduler`, `shift`, `seed`, `batch`, `expand`, `origin`, and phase 4's `engine`. Validators that
belong to those fields move with them (`_prompt_or_expand`, LoRA resolution, the `engine` rule).
`T2IAnimaRequest(AnimaRequest)` adds `ratios`, `megapixels` and the legacy-size validator.
The shared run steps move with it too: expansion, `ctx.engine.get(ANIMA)`, LoRA apply, the
`KSampler` setup. The OpenAPI schema of `t2i.anima` must come out identical; a test compares it.

Pipelines added from here on accept `engine: 2` only (phase 4).

### 2. Uploads and masks

`POST /uploads` (multipart, one file, `kind` = `image` or `mask`):

- Trust boundary. Size ≤ 50 MB; Pillow must open it as PNG, JPEG or WebP; decompression-bomb
  limit left at Pillow's default and caught as 422; each side 64–4096. EXIF orientation applied,
  then converted to RGB (image) or `L` binarised at 128 (mask).
- Re-encoded as PNG through `storage.encode_png` with meta `{"pipeline": "upload", "request":
  {"filename": <name>, "kind": <kind>}}`; the original bytes are not kept.
- Stored as an Artifact under a finished job (`pipeline = "upload"`, status `done`), because
  `Artifact.job_id` is not nullable and an upload then flows through the same events as a job.
  `kind` is `image` or `mask`; `parent_ids` for a mask is `[the image it was drawn on]` when the
  form names one.
- `GET /artifacts` leaves out `kind = "mask"`. `/artifacts/{id}/file` still serves masks.

Response: the Artifact, plus `suggested_prompt` for an image (work item 7).

### 3. Sources in requests

Request fields name Artifacts by id: `source: int` (i2i, inpaint) and `mask: int` (inpaint).
The validation context gains `artifacts`: a function id → `(kind, path, width, height)` or `None`,
built by `create_app` from the `Store`. As with `loras_dir`, a missing context fails closed. The
validator checks existence and kind (`source` is `image`, `mask` is `mask`) and keeps the path in
a `PrivateAttr`. The worker validates again, so a source deleted in between fails the job with a
message.

`Output` gains `parents: list[int]`; `JobQueue._save` writes them to `parent_ids`. The drawer shows
"from #id" with a thumbnail and walks the chain on click.

### 4. `i2i.anima`

Request: `AnimaRequest` + `source`, `strength: float = 0.6` (0.05–1.0, ComfyUI's `denoise`),
`megapixels: float | None = None`. The size is the source's, scaled to `megapixels` when given, and
rounded to multiples of 16 within 256–2048 either way; the source is resized with Lanczos to that
size before encoding.

Sampling, as ComfyUI's KSampler with `denoise < 1`: `schedule(scheduler, steps, shift, denoise)`
builds the schedule for `int(steps / denoise)` steps and keeps the last `steps + 1` sigmas.
The start latent is `(1 − σ0) · x0 + σ0 · noise` (flow noise scaling), with the noise drawn as
phase 4 matched. The expansion works as in t2i; the source's own prompt is not read
automatically, and "Copy prompt" in the drawer is how the user reuses it.

Output params: the request with `seed` per image and `batch: 1`; `parents = [source]`.

### 5. LLLite port (`engine/lllite.py`)

Port of `control_net_lllite_anima.py` (Apache-2.0; the file header names the source commit):
conditioning trunk (`_Conditioning1`, resblocks, optional ASPP), per-target `LLLiteModuleDiT`,
architecture read from the safetensors metadata, the version check that refuses v1 key layouts.

Attachment to the diffusers transformer:

- Targets map through phase 2's names: original `blocks.{b}.self_attn.{q,k,v}_proj` and
  `blocks.{b}.mlp.layer1` → the diffusers module path via `lora.RENAME`, block `b` → `block_map[b]`
  for 28-block weights. A weight whose block count is neither 28 nor 40 is refused.
- `_pre` targets add the module's output to the input of the projection. Implemented as a
  wrapper module around each target `Linear`, installed once at model load and inert (multiplier
  0, no conditioning) until a job sets it. Reason: with `torch.compile` on, adding and removing
  hooks per job would recompile the transformer; a wrapper with a stable structure should not.
  Checked in the smoke run, not assumed.
- Per job: `lllite.set(pipe, weights, cond_image, mask, strength, start, end)` loads the weights
  (cached by path and mtime), encodes the conditioning once, and switches the wrappers on;
  `lllite.clear(pipe)` switches them off in a `finally`. The sigma window compares the current
  sigma, published by `KSampler` before each model call, against `start` and `end` as ComfyUI's
  percent-to-sigma conversion does.
- Several LLLites at once (phase 6 stacks pose + depth) sum their corrections, as cascaded nodes do.

### 6. `inpaint.anima`

Request: `AnimaRequest` + `source`, `mask`, `strength: float = 1.0` (denoise), `lllite_strength:
float = 1.0` (0–2), `grow: int = 8` px, `feather: int = 12` px, `megapixels: float | None = None`.

Run:

1. Source and mask resized to the working size (mask nearest). Mask grown by `grow`.
2. LLLite inpainting conditioning: RGB with the mask area zeroed, plus the mask, as in the facts.
3. Sampling from the source latents with a latent noise mask (ComfyUI `SetLatentNoiseMask`): after
   every step, latents outside the mask are reset to the source latents noised to the next sigma.
4. Decode, then composite: result inside the mask, the original source pixels outside, blended
   over a `feather`-pixel Gaussian edge. Pixels outside the mask are therefore unchanged.

Output params carry `source` and `mask`; `parents = [source, mask]`.

### 7. WD tagger (`engine/tagger.py`)

`timm.create_model("local-dir:<dir>")`, fp16 on CPU in this phase, 448² input with the model's
own preprocessing (pad to square with white, BGR as `wdv3-timm` does). Thresholds: general 0.35,
character 0.85. Output tags go through `tags.render` and are ordered as `tags.assemble` orders
them; the rating is the highest-scoring rating tag. Results are written to a new table
`artifact_tag(artifact_id, tag, category, score)` so phase 10 can search them.

After an image upload the endpoint runs the tagger in a worker thread and returns
`suggested_prompt`. The generate bar fills the prompt with it only when the prompt is empty.
`GET /artifacts/{id}/tags` returns stored tags, computing them first when absent.

`# ponytail: CPU tagging, ~1–3 s per upload; phase 10 decides GPU placement for bulk tagging.`

### 8. SAM click-to-select (`engine/sam.py`)

A job pipeline `sam.mask` with request `{source, points: [{x, y, positive}]}` returns one mask
Artifact; the editor waits for its `job_id` and merges the mask into the painted one. It runs in
the GPU worker like any job, so it never races a generation for VRAM. SAM 2.1 hiera-large through
transformers `Sam2Model` + processor, fp16. Loading it evicts nothing: 0.9 GB beside Anima's 7.1 GiB peak.
The image embedding is cached per source for the editor session.

### 9. Model files

`tools/fetch_models.py <name>` downloads a pinned revision from Hugging Face into
`<data_dir>/models/<dir>` and skips files already present. Entries this phase: `sam2.1-hiera-large`,
`wd-eva02-large-tagger-v3`. `CIVITAI_TOKEN` is read from `.env` for entries that need it (phase 8
on). Files read in place from ComfyUI (the LLLite weight) go through one setting,
`Settings.comfy_models_dir` (env `STUDIO_COMFY_MODELS`, default
`C:\ComfyUI_windows_portable\ComfyUI\models`), marked in code as temporary:
`# temporary: in-place ComfyUI path until models move into <data_dir>/models (decision log)`.

### 10. Frontend

Follow `design-pass`; record values in `DESIGN.md`.

- Upload: drop a file anywhere on the gallery, or paste. It appears as a tile with an "upload"
  badge. The drawer offers the same follow-up actions as for generated images.
- Drawer actions: "i2i" and "Inpaint" put the bar into that mode with the image as a source chip.
  The bar's form is drawn from the selected pipeline's schema, as today; `source` and `mask` are
  not shown as number fields but as the chip and the mask editor.
- Mask editor (full-screen over the gallery): the source image, a native `<canvas>` for the mask
  at the source's resolution, brush (size slider, `[` `]`), eraser, invert, clear, undo. SAM mode:
  click adds a positive point, alt-click a negative one; the returned mask merges into the canvas.
  "Use mask" uploads the canvas as a `mask` and fills the request's `mask`.
- Lineage: "from #id" in the drawer, as in work item 3.
- Regenerate API types.

## Checks

Automated (no GPU, `python -m pytest`):

- `t2i.anima` OpenAPI schema unchanged by the move onto the base (snapshot compare).
- Uploads: PNG, JPEG with EXIF rotation, WebP accepted; a text file, a 5000² image and 60 MB → 422;
  a mask is binarised; masks do not appear in `GET /artifacts` but serve at `/file`.
- Sources: unknown id → 422; a mask given as `source` → 422; no context → refused; a source
  deleted after submit fails the job with a message.
- `schedule(..., denoise)`: equals ComfyUI's values for denoise 0.6 and 0.3 (added to
  `comfy_reference.json` by `tools/comfy_reference.py`).
- LLLite on synthetic weights: metadata parsing; 28-block keys land on `block_map` positions; a
  v1 key layout is refused; a 4-channel weight without a mask raises; wrappers are exact
  identities after `clear` (bitwise equal outputs on a toy block); the sigma window switches at the
  right step.
- Inpaint composite: outside the mask the output equals the source bitwise (feather 0); the mask
  conversion zeroes RGB inside the mask and scales channel 4 to [−1, 1].
- Tagger ordering on a fake model output: rating first, counts, characters, then general.
- `lineage`: an i2i result's `parent_ids` is `[source]`; inpaint's is `[source, mask]`.

GPU, by hand:

- LLLite weight-level parity: the kohya node's module and ours on the same input and conditioning
  → equal within bf16 tolerance.
- No recompile across inpaint → t2i → inpaint: the smoke tool prints the change in
  `torch._dynamo.utils.counters["stats"]["unique_graphs"]` over the sequence, which must be 0
  after the first shape is compiled. A number, not a log.
- ComfyUI image pair for inpainting, as phase 4's harness: the Comfy-Org template settings with the
  core `AnimaLLLiteApply`, an agent-generated source and a synthetic rectangular mask. Mean abs pixel
  diff inside the mask recorded; outside must be 0 on our side by construction.
- s/step with LLLite on vs off, and the idle cost of inert wrappers on plain t2i (must be ≤ 2%).

Live: in the app, generate an image from an agent-written prompt; i2i it at 0.5; inpaint a
brushed region and a SAM-clicked object; upload a generated PNG from the scratch directory and
check the prompt fills in. Each result shows its parent in the drawer. The user judges the images.

## Exit criteria

- All automated checks green.
- Parity, recompile and speed numbers in the Outcome section.
- The live run done; the user has looked at the i2i and inpaint results.

## Risks

| Risk | Signal | Fallback |
| --- | --- | --- |
| Inert wrappers break compile or slow plain t2i | Recompiles, or t2i s/step up > 2% | Install wrappers only while an LLLite job runs and accept one recompile per switch; measure which costs less |
| LLLite effect weaker on 2.9B than on base | Inpainted area ignores the surrounding colours | Strength up to 2; compare with the 40-block remap off. Record, since the weight is trained on base |
| Colour shift at mask edges | Visible seam | Larger feather; the model card's advice (img2img with mask) is already the default |
| SAM 2.1 poor on anime line art | Masks leak across lines | Keep brush as the primary tool; try SAM 3.1 through its ComfyUI-layout file later |
| Tagger slow on CPU | > 5 s per upload | Run it on the GPU lane as a job, like `sam.mask` |

## Outcome

Measured 2026-09-25 on the RTX 3080 10 GB, engine 2, 1024², 30 steps, sage, compiled. Every
prompt is the agent's own; the agent read printed numbers only.

### Automated checks

181 backend tests and 9 frontend tests pass. New: `test_image_editing.py` (41 tests) covers the
list in Checks, plus two pinned against ComfyUI's own code through `tools/comfy_reference.py`:
the denoise schedules (normal, sgm_uniform, simple at 0.6 and 0.3) and the latent noise mask,
where `KSamplerX0Inpaint` wraps the toy denoiser for all five samplers. The `t2i.anima` schema
is compared as a JSON string, so field order is pinned too.

### GPU numbers (`tools/smoke_edit.py`, `tools/parity_lllite.py`)

| Check | Result | Bar |
| --- | --- | --- |
| LLLite weight-level parity, kohya's module vs ours, real weight | Conditioning and four target Linears (blocks 0, 13, 20, 27): max diff 0, bit for bit | bf16 tolerance |
| Recompiles over t2i → inpaint → t2i → inpaint → inpaint (LLLite 0) → i2i | 2 graphs after the first inpaint (inert, LLLite on), +0 after | 0 after the first |
| s/step, t2i / inpaint / i2i 0.5 | 0.889–0.909 / 0.979–1.016 / 0.938 | — |
| LLLite on vs off | +10 % per step (0.98–1.00 vs 0.89–0.91) | recorded |
| Idle cost of inert wrappers on t2i | 0.889–0.909 with, 0.905–0.920 without: none measurable | ≤ 2 % |
| Peak VRAM, inpaint and SAM | 8.40 GiB allocated | fits 10 GB |
| Outside the grown mask | max abs pixel diff 0 | 0 |
| LLLite 1 vs 0 inside the mask, same seed | mean abs 56.7 (two seeds at LLLite 1 differ by 41.4) | the weight acts |
| SAM 2.1, one click, 1024² | 1.6–3.2 s first (embedding), 0.03 s on the cached embedding | — |
| WD tagger on CPU, fp32 | 5.8–10.7 s first (load), 2.8–3.6 s after; 27 tags | > 5 s → GPU lane |

The ComfyUI image pair for inpainting was dropped (user, 2026-09-25): our own measurements
stand instead. `AnimaLLLiteApply` in ComfyUI core shadows kohya's node of the same name and
reads weights only from `models/model_patches`, which the pair would have needed.

### Found and fixed on the GPU

- The first inpaint peaked at 26 GiB and ran at 12 s/step: Windows spilled VRAM into system
  memory. `anima_base.encode` ran the VAE outside `no_grad`; its parameters require grad, so the
  source latents carried the encoder's autograd graph (18 GiB), and `pipe.scheduler` kept it
  alive into the next job. Fixed with `no_grad` and `test_encode_builds_no_autograd_graph`.
- Slow steps that moved from run to run (6–18 s/step) were VRAM pressure from outside: two idle
  backends each held a CUDA context (from `gpu_name()` at startup) beside a browser, leaving
  9.3 of 10.2 GB in use. Alone on the GPU, every step ran at speed. At 8.4 GiB peak, inpainting
  leaves little room for other GPU processes.
- Tools that build a `t2i.anima` request must say `engine: 2`; without the key the legacy rule
  gives engine 1, whose bf16 timestep is a different compiled graph.

### Live run in the app

| Step | Result |
| --- | --- |
| t2i, 3:4 | #27, 880×1184, 147 s with the first compile |
| i2i 0.5 | #28, parents `[27]`, 32 s |
| Mask upload (rectangle, parent 27) | #29, kind mask, not in the gallery |
| Inpaint with it | #30, parents `[27, 29]`, 199 s with the compile at this shape |
| `sam.mask`, one click | #31, kind mask, parents `[27]`, 2 s |
| Inpaint with SAM's mask | #32, parents `[27, 31]`, 36 s |
| Upload of an agent-made PNG | #33, 1024×1024, 7.1 s, suggested prompt of 27 tags |

In the browser (a scratch data dir): the mode switch, source and mask chips, the drawer's
"Redraw (i2i)" and "Inpaint", and the mask editor's brush, invert, undo and "Use mask" all fire;
the mask came back as a 1024² mask artifact with parent `[1]`. The design pass is recorded in
`DESIGN.md`; the user picked magenta for the mask overlay.

### Every UI path, run for real

Against a scratch data dir that shares `models/` through a junction, so no user image is on
screen; the agent looked at its own results in `tools/contact_sheet.py` grids.

| Path | Where | Result |
| --- | --- | --- |
| Drop a file on the gallery | Browser | Outline while dragging, cleared on leave; tile with "upload" badge; the empty prompt filled with 27 tags, rating first |
| Paste an image | Browser | Second tile; a prompt already there is kept |
| Type while the tagger runs | Browser | Found a bug: the suggestion overwrote what was typed (stale closure). Fixed: it reads the bar when it arrives |
| Generate in Image mode | Browser | i2i job from the button, 68 s with the model load |
| A job that fails | Browser | The chip shows the error; dismiss clears it |
| "Made from" chips | Browser | Open the parent in the drawer; no copy button on uploads |
| Mask editor keys and tools | Browser | B / E / S, `[` `]`, brush, eraser, Ctrl+Z after erase and after Clear, Clear, invert |
| SAM in the editor | Browser | Include click 6.9 %; an Alt-click exclude re-runs SAM with both points |
| Reopen a saved mask | Browser | The mask comes back into the paint layer; painting more saves a new mask |
| Generate in Inpaint mode | Browser | Done in 53 s, parents `[source, mask]` |
| Desktop app (debug build) | Tauri window, driven through its accessibility tree | Spawned its backend; "Redraw (i2i)" → prompt → Generate → #19 "from #18"; closing the window stopped the backend |

Found on the way: `check_modular_index` compared paths literally and refused the model folder
reached through a junction, which the settings recommend for sharing folders. It now compares
resolved paths (`test_a_junction_to_the_model_folder_is_the_same_folder`).

What the agent saw in the results: i2i keeps the source at 0.3, changes details at 0.5 and pose
at 0.7, but none of 0.3–0.7 turned cherry blossoms into autumn or day into night; a scene change
needs more strength. Inpainting follows the prompt inside the mask with no visible seam: SAM's
hair mask became black hair with the face kept, a rectangle over the jacket became a sailor
uniform. SAM's mask steps into blocks where hair meets the ear, and #16 has a thin light rim
along the top of the head.

### Repository changes that differ from the plan

- `sampling.py` gains `Inpaint` and `KSampler.start` / `model_input`; `parity.LoopBeforeDenoiser`
  gives the model the masked input and switches the LLLite window each step. i2i and inpaint
  run on the text-to-image path with starting latents; diffusers' img2img steps are not used.
- LLLite targets become an `nn.Linear` subclass in place (`__class__` swap) rather than a
  wrapper module, so parameter names and the LoRA key map are unchanged. The network runs in
  fp32, as ComfyUI's node does (it follows the sampler's fp32 input).
- `storage.read_upload` holds the upload trust boundary; `JobQueue.upload` stores it as a job.
- The tagger runs in fp32, not fp16: CPU fp16 has no fast path here.
- `tools/fetch_models.py` does not read `CIVITAI_TOKEN` yet; phase 8 adds entries that need it.
- New tools: `smoke_edit.py`, `parity_lllite.py`, `contact_sheet.py` (results as one grid:
  source, mask over the source, result, prompt and settings). `comfy_reference.py` gains the denoise and
  inpaint sections.
- Mask artifacts must match their source's size; the inpaint request refuses otherwise.

### Still open for the user

- Look at the live results #28, #30 and #32 in the app (each shows its parent in the drawer),
  and the smoke images in the scratch directory (`smoke5/`).
- The tagger takes 3 s per upload on the CPU, over the 5 s risk line only on its first load.
