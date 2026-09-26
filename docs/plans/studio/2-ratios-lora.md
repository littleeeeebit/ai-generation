# Phase 2 — aspect ratios and LoRA

Goal: in the generate bar, pick one aspect ratio or a pool that draws a new ratio per image, set
a pixel budget, and stack Anima LoRAs with separate model and text-encoder strengths. The
results should match what ComfyUI produces with the same files. LoRAs get their own management
screen. This phase adds no new layers. It widens the `t2i.anima` request, adds one engine module,
one table and two endpoints, and adds screens and controls to the frontend.

Decisions this phase rests on (decision log in `0-overview.md`, 2026-09-25):

| Decision | Chosen | Differs from the overview |
| --- | --- | --- |
| F1 draw method, unit | Shuffle bag, per image | No (recommendation) |
| F1 pixel budget | User-set, default 1 MP | No recommendation existed |
| F3 application | Merge into the weights, ComfyUI style | Yes — F3 said `set_adapters` hot-swap. Reasons in work item 4 |
| F3 strength | Separate model and text-encoder strength per LoRA | — |
| F3 management screen | In this phase, with previews, tags and favourites | — |

## Verified facts (2026-09-25)

| Item | Fact | Effect |
| --- | --- | --- |
| The user's LoRAs | `C:\ComfyUI_windows_portable\ComfyUI\models\loras` holds 25 `.safetensors`: 18 Anima with 28 blocks, 2 Anima with 40 blocks (trained on 2.9B, "2.9B" in the name), 4 Wan2.2, 1 SDXL LyCORIS | Three kinds share one folder, so the loader must classify each file |
| Anima LoRA format | kohya: `lora_unet_blocks_{i}_{self_attn,cross_attn}_{q,k,v,output}_proj` and `…_mlp_layer{1,2}` (10 modules per block), plus `lora_te_layers_{i}_{self_attn_{q,k,v,o}_proj, mlp_{gate,up,down}_proj}` on all 28 Qwen3 layers. `lora_down` / `lora_up` / `.alpha`, bf16, rank 64, alpha 16. No `llm_adapter` keys | Text-encoder LoRA is part of every file. It must be applied |
| Anima metadata | `ss_base_model_version=anima`, `ss_network_module=networks.lora_anima`, `ss_tag_frequency` present, `ss_keep_tokens=0`. The 28- and 40-block files carry identical metadata | The block count is the only thing that tells base from 2.9B. Tag frequency is the only trigger-word hint |
| Wan LoRA format | `diffusion_model.blocks.{i}.{self_attn.q, cross_attn.k, ffn.0}` with `lora_A` / `lora_B`, 40 blocks; two of the four files have no metadata | Wan must be told apart by module names, not by block count (Wan 14B also has 40) |
| diffusers 0.40.0 | `AnimaLoraLoaderMixin.lora_state_dict` converts only keys that start with `diffusion_model.`; `_lora_loadable_modules` is `transformer` and `text_conditioner`, not `text_encoder`. Hot-swap refuses text-encoder keys | None of the user's Anima files load through diffusers as-is |
| ComfyUI patching | `comfy/lora.py` `calculate_weight(…, intermediate_dtype=torch.float32)` computes the patched weight in fp32 and casts back. Text-encoder keys map as `lora_te_` + module name with `.` → `_` | The merge mirrors this so results match ComfyUI |
| Base transformer | `<data_dir>/models/anima-base-diffusers/transformer` exists (downloaded by the phase 1 converter) | The 2.9B block map can be derived by hashing, as the overview requires |

## Scope

In:

- Ratio pool + pixel budget in the `t2i.anima` request, shuffle-bag draw per image
- LoRA engine: scan and classify files, convert kohya and ComfyUI keys, 2.9B block remap, merge
  into the transformer and text encoder
- `block_map.json` written by the converter
- LoRA metadata table (favourite, trigger words, pinned preview) and `/loras` endpoints
- Frontend: ratio picker, megapixel field, LoRA chips, LoRA screen, justified-row gallery
- Measurements: compile behaviour across shapes, LoRA apply time, ComfyUI parity

Out:

- Civitai metadata lookup (F3 "Metadata" chose the header)
- Wan LoRAs → phase 6. They are listed on the LoRA screen but not selectable
- LyCORIS variants (LoHa, LoKr), DoRA → refused with a reason on the screen, added when a file
  that needs them appears
- Recording LoRA file hashes in the artifact → names only. Add when retrained files reuse names
- Moving the ratio and LoRA fields into a shared request base → phase 4, when i2i needs them

## Repository changes

```
backend/studio/
  engine/lora.py          new: scan, classify, key map, remap, merge
  pipelines/t2i_anima.py  ratios, megapixels, loras fields; shuffle bag; calls lora.apply
  jobs/store.py           LoraMeta table; preview fallback query
  api/app.py              GET /loras, PATCH /loras/{name}
  settings.py             loras_dir
tools/convert_anima29b.py writes block_map.json
frontend/src/
  RatioPicker.tsx, LoraChips.tsx, Loras.tsx (screen)
  Gallery.tsx             justified rows
DESIGN.md                 grid section, LoRA screen
```

## Work items

### 1. Ratios and pixel budget (F1)

`width` and `height` leave the request. Two fields replace them:

| Field | Type | Default | Validation |
| --- | --- | --- | --- |
| `ratios` | `list[str]`, 1–16 items | `["1:1"]` | Each matches `^[1-9]\d{0,3}:[1-9]\d{0,3}$`, and its computed size is inside the bounds below |
| `megapixels` | float | 1.0 | 0.25–2.25 (512² to 1536²). 1 MP = 1024² pixels |

One item means a fixed ratio; several mean a pool.

Size from ratio `a = w/h` and budget `P = megapixels · 1024²`: `width = round16(sqrt(P·a))`,
`height = round16(sqrt(P/a))`, `round16` rounding to the nearest multiple of 16. Each side must be
256–2048. Validation computes the size of every ratio in the pool, so a bad ratio fails with 422
at submit, naming the ratio, not halfway through a batch.

Old requests keep working. A `model_validator(mode="before")` removes `width` and `height`
from the input. When only one of them is present, the other takes its phase 1 default (1024),
so `{width: 896}` still means 896×1024. The pair fills in only the fields the input lacks: `ratios=["{w}:{h}"]` when
`ratios` is absent, and `megapixels = w·h / 1024²` when `megapixels` is absent. A field the
input carries always wins, so a ratio or budget typed after copying is kept.
The size comes back exact, because `sqrt(w·h · w/h)` is `sqrt(w²)`. Phase 1 PNGs therefore still
reproduce.

"Copy parameters" on an old image also has to reach this validator. Today `toRequest` in
`GenerateBar.tsx` sends only keys that the schema lists, so a copied `width` / `height` would be
dropped and the request would fall back to 1:1 at 1 MP. `toRequest` therefore also sends every
value whose key the schema does not list, unchanged. The backend accepts such keys or refuses
them; the frontend needs no field-specific rule. Because supplied fields win, a ratio the user picks
after copying replaces the copied size. Until then the picker shows the copied pair as a custom
`W:H`.

Draw: shuffle bag per image. The pipeline instance keeps one bag per pool (key: the sorted
ratio tuple). A bag is refilled with a shuffled copy of the pool when empty. It uses an unseeded
`random.Random`, because the drawn ratio is recorded, not re-derived.
`# ponytail: bags live in process memory and reset on restart; persist them if that is ever noticed.`
There is one GPU worker, so no lock.

Each image's stored params carry `ratios=[drawn]` and the same `megapixels`, so reproducing one
image redraws nothing. The artifact row already has `width` / `height` columns for display.

Presets live in the frontend only, as a presentation list: 1:1, 4:5, 5:4, 3:4, 4:3, 2:3, 3:2,
9:16, 16:9, 21:9. That is the overview's list plus the flipped orientations. The backend accepts
any `W:H`.

### 2. Compile across shapes (measure, then decide)

Phase 1 turned `torch.compile` on: 0.46 s vs 0.60 s per forward at 1024², about 2 min for the
first compile of a shape and about 15 s once Inductor's disk cache is warm. Random ratios make
shape changes the norm. Dynamo's defaults at the pinned torch — automatic dynamic shapes after
the first shape change, and the recompile limit — are to be read off `torch._dynamo.config`
before measuring, not assumed.

Measure with `tools/smoke_t2i.py` (new `--ratios` flag): s/step at 1:1, then 2:3, then 16:9,
then 1:1 again, with the compile time of each and `TORCH_LOGS=recompiles`.

| Result | Action |
| --- | --- |
| The dynamic-shape graph is within 5% of the static s/step | Keep the defaults |
| Slower than that | `mark_static` per shape, raise the recompile limit to cover the presets, accept one compile per new shape |
| Either way, compile time dominates short sessions | Keep `STUDIO_COMPILE=0` documented as the switch; no precompilation in this phase |

Record the numbers in the Outcome section.

### 3. LoRA files and classification

`Settings.loras_dir = <data_dir>/models/loras`. To use the ComfyUI folder, create a junction once
(no admin rights needed), with no new setting:

```
mklink /J C:\Users\dasdk\PycharmProjects\ai-generation\models\loras C:\ComfyUI_windows_portable\ComfyUI\models\loras
```

The scan runs `rglob("*.safetensors")` under `loras_dir` and reads only each header (the 8-byte
length, then the JSON). A file's name is its path relative to `loras_dir`, in posix form.

| Family | Rule |
| --- | --- |
| `anima` | kohya `lora_unet_blocks_*` / `lora_te_layers_*`, or dotted `diffusion_model.blocks.{i}.self_attn.q_proj` style |
| `wan` | `diffusion_model.blocks.{i}` with `self_attn.q` / `ffn.0` style names |
| `other` | Anything else, SDXL included |

An `anima` file also records its block count (28 → base, remapped; 40 → native; anything else →
unsupported), rank, alpha, whether it has text-encoder keys, and the top 20 tags of
`ss_tag_frequency` summed over datasets. Keys with `hada_`, `lokr_`, `dora_scale` mark it
unsupported with that reason. Only supported `anima` files are selectable.

`# ponytail: headers re-read on every GET /loras (25 files); cache by (path, mtime, size) if it measures slow.`

### 4. Key map, 2.9B remap, merge

Why merge rather than `set_adapters` (the F3 line this phase reverses):

- peft wraps each `Linear`. With `torch.compile` on, every change of adapter set recompiles, or
  hot-swap pins the rank and target set up front, and hot-swap refuses the text encoder.
- A merged model costs nothing per step. An adapter adds two matmuls per targeted layer, every
  step.
- Text-encoder LoRA needs its own code under diffusers anyway. Merging handles the transformer
  and the text encoder with one function.
- ComfyUI merges. Matching it is how "the same LoRA looks the same here" is checked.

Cost: changing the LoRA set means restore + re-merge, and the backups take RAM. Both are measured.

Key map. Built from the model's actual module names, the way ComfyUI builds its map, not by
splitting underscores:

- Transformer: for each block `i` and each block-level original module name in diffusers' own
  table (the `rename_dict` in `_convert_non_diffusers_anima_lora_to_diffusers`), map
  `lora_unet_blocks_{i}_{orig with . → _}` and `diffusion_model.blocks.{i}.{orig}` to
  `transformer_blocks.{j}.{renamed}`. The block index `j` comes from the remap below. Non-block
  modules (`final_layer`, `t_embedder`, `x_embedder`) map the same way without an index.
- Text encoder: `lora_te_` + the module path below the text encoder's root, `.` → `_`, for every
  `Linear` in `pipe.text_encoder`. Observed keys start at `layers_0_`; which root prefix kohya
  strips (`model.` or none) is fixed at implementation by matching the real file.
- Any LoRA key that maps to no module refuses the whole LoRA, listing the unmatched keys.
  ComfyUI only warns, and a silently half-applied LoRA reads as "this LoRA is weak".

2.9B remap. A 28-block file maps base block `b` to `block_map[b]`. A 40-block file is identity.
The 12 inserted blocks get no delta from a base LoRA, as the overview decided.

`block_map.json` (in `<data_dir>/models/anima-2.9b-diffusers/`, a list of 28 positions) is
written by `tools/convert_anima29b.py`. It hashes each block of the base transformer and of the
2.9B transformer (sha256 over every tensor of the block, in key order), then matches each base
block to the one 2.9B block with the same hash. It fails unless all 28 match, the positions
increase, and they equal the complement of the overview's verified list (2, 5, 8, 11, 14, 17, 21,
24, 27, 30, 33, 36). A mismatch means the checkpoint is not the one verified. When the output
folder already exists and only this file is missing, the converter writes just this file, so no
`--force` re-conversion is needed. If the file is missing at runtime, 28-block LoRAs are refused
with an error that names the converter command. 40-block LoRAs still work.

Merge (`lora.apply(pipe, loras)`, called by `t2i.anima` before sampling):

1. Target: for every touched weight, `delta = Σ strength · (up @ down) · alpha / rank`, using
   `strength_model` for transformer keys and `strength_te` for text-encoder keys. It is computed in
   fp32 on the GPU, as ComfyUI does.
2. Backup: the first time a weight is touched, its original is copied to CPU. Backups live as
   long as the loaded pipeline and are dropped with it on eviction. The state sits on the pipeline
   object, so `ModelRegistry.get` keeps its signature.
3. Write: `weight.data.copy_((backup.float() + delta).to(weight.dtype))`, always from the backup,
   so switching sets never accumulates rounding. Weights the previous set touched and this one
   does not are restored from the backup.
4. Skip everything when the requested set (names, both strengths, file mtimes) equals the one
   applied.
5. If anything fails midway, restore every weight that has a backup (not only the ones this
   set touched, since weights patched only by the previous set would stay patched), record the
   applied set as empty, then raise. A failed job leaves the base model, and the next job merges
   its own set from scratch.

`copy_` keeps the same `Parameter` object, so the compiled graph should see the new values
without recompiling. This is checked in the smoke run (work item 7), not assumed.

Request field `loras: list[LoraRef]`, at most 8. `LoraRef = {name, strength_model = 1.0,
strength_te = 1.0}`, strengths −4 to 4. Validation happens in the request and only there. The directory
comes from the `Settings` given to `create_app`, never from `studio.settings.load()`, which
would ignore a data directory injected by tests or by a caller. `JobQueue` receives `loras_dir`
and passes `context={"loras_dir": …}` to both of its validations: `model_validate` at submit and
`model_validate_json` in the worker. The validator reads `info.context` and refuses when the
context is missing, so a caller without one fails closed. The resolved path is kept on the
`LoraRef` as a private attribute (`PrivateAttr`, not dumped), and `run` reads it from there, so
`RunContext` does not change. The validator checks each name. The name must be relative, with no
`..`, and must resolve to a file inside `loras_dir`: this is a trust boundary. The file must be a
supported `anima` file. A file deleted between submit and run fails the job with that message.

### 5. LoRA metadata and API

Table `lora_meta(name primary key, favourite bool, trigger_words JSON list, preview_artifact_id
nullable)`. A row appears on the first `PATCH`. Renaming a file orphans its row (accepted).

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/loras` | Every scanned file: name, family, blocks, rank, alpha, has TE, top tags, size, mtime, selectable or reason, plus meta and the resolved preview id |
| `PATCH` | `/loras/{name:path}` | `favourite`, `trigger_words`, `preview_artifact_id`; same name guard as the request |

The preview is the pinned artifact, or else the newest artifact whose request used the LoRA. That
fallback is one SQLite query using `json_each(request_json, '$.loras')` and
`json_extract(value, '$.name') = :name`, with no extra table. The image comes from the existing
`/artifacts/{id}/file`.

### 6. Frontend

Follow `design-pass` for the new controls and the new screen; record values in `DESIGN.md`.

- Values: the generate bar's values are flat strings today, and `Gallery`'s `onCopy`
  stringifies params. `ratios` and `loras` are arrays, so values become JSON values and copy
  passes params through unchanged. `toRequest` sends keys the schema does not list as they are
  (work item 1).
- Ratio picker (replaces the size select): preset chips plus a custom `W:H` input. Click selects
  one ratio; a "random" toggle turns the selection into a multi-select pool. It shows the budget
  as "~1.0 MP", not a computed size, because the size math stays in the backend. The actual size
  is on every artifact.
- `megapixels`: an ordinary schema-drawn number field.
- LoRA chips, above the knob row: "+ LoRA" opens a searchable list of selectable files,
  favourites first. A chip shows the name, model and TE strength, and remove. Under the chips,
  suggestions (trigger words first, then top tags) append to the prompt on click.
- LoRA screen: "Gallery / LoRAs" in the header, as view state in `App` with no router. It shows a
  card grid: preview or placeholder, name, a badge (`2.9B` / `base → remapped`), rank/alpha, TE,
  favourite star, trigger-word editor, top tags, and "Use", which adds a chip and returns to the
  gallery. Non-selectable files (Wan, SDXL, unsupported) sit dimmed in a collapsed section with
  their reason.
- Detail drawer: lists the image's LoRAs with "set as preview" on each.
- Gallery: justified rows (each tile `flex-grow: w/h`, `flex-basis: w/h · row height`) replace
  square crops. Order stays newest first and infinite scroll still appends. This replaces the
  TanStack Virtual masonry that `DESIGN.md` anticipated: CSS keeps reading order and needs no
  library. Virtualisation still waits until it is measured to be needed.
- Regenerate API types from `/openapi.json`.

### 7. Measurements (GPU, by hand)

Extend `tools/smoke_t2i.py`:

- Compile across shapes: work item 2.
- LoRA: apply time for the first set, for a switch to another set, and for an unchanged set;
  extra process RAM for the backups; s/step with and without a LoRA (they should be equal);
  `TORCH_LOGS=recompiles` stays quiet across a LoRA switch; the output changes when only a LoRA
  strength changes (proof that the compiled graph reads the new weights).
- ComfyUI parity: the same prompt, seed, sampler, size and LoRA at the same strengths, once with
  a 28-block file and once with a 40-block file, in the user's ComfyUI and here. Record both
  images and the mean absolute pixel difference in the PR. Visual equivalence is the bar. Bit
  equality is not expected, because attention kernels differ.

## Checks

Automated (no GPU, `python -m pytest`):

- Sizes: every preset at 1.0 MP gives multiples of 16 with the area within 3% of the budget;
  `832:1216` at `832·1216/1024²` gives exactly 832×1216; legacy `{width: 896, height: 1152}`
  gives 896×1152; `{width, height, ratios: ["16:9"]}` → 16:9 at `w·h / 1024²` with no error;
  `{width: 896, height: 1152, megapixels: 2.0}` → 896:1152 at 2.0 MP; `{width: 896}` → 896×1024
  and `{height: 896}` → 1024×896, as in phase 1; a ratio with a
  side over 2048 → 422 naming it.
- Copy of a phase 1 image, end to end through the API: POST the stored params of a phase 1
  request (`width: 896, height: 1152`, no `ratios`) → the artifact is 896×1152.
- `toRequest` (frontend, `npm test`; move it into its own module next to `jobState.ts` so node
  can import it): a key missing from the schema is sent unchanged.
- Shuffle bag: a pool of 3 drawn 6 times gives each ratio exactly twice, and each run of 3 draws
  from a bag boundary is a permutation.
- Classification on synthetic headers: kohya 28 → anima/base; kohya 40 → anima/native; dotted Wan
  40 → wan; LoHa keys → unsupported with a reason; SDXL → other.
- Key map on a tiny fake module tree: every key of a synthetic kohya file maps; an unknown key
  refuses the LoRA and lists it; a 28-block file lands on `block_map` positions.
- Block map: hashing on synthetic blocks finds the inserted positions and fails on a mismatch.
- Merge on a toy `Linear`: apply A → `W0 + ΔA`; switch to B → bitwise equal to applying B fresh;
  empty set → `W0` bitwise. Rollback: apply A (touching weights x and y), then B (touching y and
  z) fails at z → x, y and z are all `W0` bitwise, and applying A again merges A in full, not
  "unchanged, skipped".
- Settings injection: an app built with a temp `Settings` whose `loras_dir` holds a file that
  the repo default dir does not → the request validates at submit and again in the worker, and a
  name that exists only in the default dir → 422. Validation without a context → refused.
- Name guard: `../x.safetensors` and an absolute path → 422, on both the request and `PATCH`.
- API: `GET /loras` over a temp dir of synthetic files; `PATCH` round trip; the preview fallback
  picks the newest artifact whose params list the LoRA (fake pipeline).

Live (the adapter's `live_cmd`): with the junction in place, launch the Tauri app. Select the
pool {2:3, 3:2, 1:1}, batch 3, one 28-block and one 40-block LoRA, with a TE strength different
from the model strength. Three images of three different ratios land in the justified gallery.
The drawer shows each one's drawn ratio and its LoRAs. Set one as a LoRA preview and favourite
that LoRA: the screen shows the preview and the picker lists it first. Restart the app: the
favourite and the preview remain. Copy parameters from a phase 1 image and generate: same size as
the original.

## Exit criteria

- All automated checks green.
- Compile-across-shapes numbers recorded, and the decision from work item 2 taken.
- LoRA measurements and both ComfyUI parity pairs recorded in the PR.
- Live run done as described, with a screenshot in the PR.

## Risks

| Risk | Signal | Fallback |
| --- | --- | --- |
| kohya text-encoder prefix differs from the module path | The LoRA is refused with every `lora_te_*` key unmatched | Adjust the root prefix in the key map; the refusal is the test |
| The compiled graph caches weights (freezing) | Output unchanged after a strength change | Reset the compiled module after a merge (`torch._dynamo.reset()` is global, so prefer recompiling only the transformer) and measure the cost |
| Dynamic shapes much slower | Work item 2 numbers | Static per shape, as in the table there |
| Backup RAM too high next to later models | Process RAM in the smoke | Restore from the model's own safetensors on disk (mmap) instead of keeping CPU copies |
| Merge differs from ComfyUI | Parity pair visibly different | Diff the merged weights of one layer against ComfyUI's `calculate_weight` on the same inputs |

## Outcome (2026-09-25)

Checks:

- Automated: `python -m pytest`, 54 passed; `npm test`, 6 passed; `tsc -b` clean.
- Real files: all 20 Anima LoRAs in the ComfyUI folder map with zero unmatched keys (18 base,
  2 native); 4 Wan and 1 SDXL file classify as not usable. The kohya text-encoder root is the
  bare `Qwen3Model` (`lora_te_layers_0_…` = `layers.0.…`), so no prefix is stripped.
- `block_map.json` from hashing the real weights: `[0, 1, 3, 4, 6, 7, 9, 10, 12, 13, 15, 16, 18,
  19, 20, 22, 23, 25, 26, 28, 29, 31, 32, 34, 35, 37, 38, 39]` — the complement of the verified
  list. 20 s, written without re-conversion.
- Merge vs ComfyUI, weight level: ComfyUI's own `load_lora` + `calculate_weight` (fp32
  intermediate) against `lora._write` on the same real weights and LoRA tensors, on CPU. Five
  layers (transformer and TE keys, 28- and 40-block files, strengths 0.8, 1.0, 0.6, −1.5):
  bitwise equal, 0 differing elements.

Compile across shapes (work item 2). Dynamo defaults at torch 2.14: `automatic_dynamic_shapes`
on, `recompile_limit` 8. 20 steps, sage, compiled, s/step median:

| Shape | Size | First step (compile) | s/step |
| --- | --- | --- | --- |
| 1:1 | 1024×1024 | 15.6 s (static graph, disk cache warm) | 0.886 |
| 2:3 | 832×1248 | 145.0 s (recompile: dynamic graph) | 0.869 |
| 16:9 | 1360×768 | 126.1 s (recompile: guard `w <= h` in the resize) | 0.862 |
| 1:1 again | 1024×1024 | 0.7 s | 0.887 |
| 3:2 | 1248×832 | 0.8 s (reuses the landscape graph) | 0.890 |

Decision: keep the defaults. The dynamic graphs are within 5% of static (they run at 1.04 MP,
slightly more pixels, and are no slower). The cost is one compile per orientation, about 2–2.5 min
each on a cold cache; every later shape of that orientation reuses it. Three graphs in total, well
under the limit.

LoRA (work item 7, `smoke_t2i.py --loras`, one 28-block then one 40-block file):

| Measure | Result |
| --- | --- |
| Apply, first set | 3.97 s |
| Apply, switch to another set | 4.58 s |
| Apply, unchanged set | 0.00 s |
| Backups | 596 weights, process RSS +5.68 GiB |
| s/step without / with a LoRA | 0.903 / 0.918 (noise) |
| `TORCH_LOGS=recompiles` across switches | silent |
| Strength 1.0 vs 0.5, same seed | mean abs pixel diff 23.7: the compiled graph reads the new weights |

Live (backend + Vite in Chrome rather than the Tauri shell): pool {2:3, 3:2, 1:1}, batch 3, yuni
(28-block, M 0.9 / TE 0.5) + seven 2.9B (40-block, M 0.4 / TE 0.2) gave 832×1248, 1024×1024 and
1248×832, each storing its drawn ratio. The drawer lists both LoRAs with their strengths; "Set as
preview" pinned image 5 to yuni, while seven fell back to its newest image (7). The favourite put
yuni first in the picker and the screen. After a backend restart both remained. A phase 1 request
(`width: 896, height: 1152`, no `ratios`) posted unchanged gave 896×1152. Screenshot:
`assets/phase2-live-check.jpg`.

Found while checking parity: ComfyUI maps LoRA keys by name, so a 28-block LoRA on 2.9B lands
on 2.9B blocks 0–27, including the inserted blocks 2, 5, 8, …, not on the remapped positions.
A 28-block ComfyUI parity image therefore differs from ours by design; only the 40-block pair
can match. Decided with the user (2026-09-25): the image pair is made for the 40-block file
only; the 28-block path is covered by the weight-level parity above plus the block map.

ComfyUI parity, image level (the user's ComfyUI 0.x, headless over its API: `anima29B_v10`,
`qwen_3_06b_base`, `qwen_image_vae`, LoraLoader, ModelSamplingAuraFlow 3.0, KSampler euler +
sgm_uniform, 30 steps, CFG 4.5, seed 1234, 1024², the default prompt of `smoke_t2i.py`):

| Pair | Mean abs pixel diff | Visual |
| --- | --- | --- |
| seven 2.9B (40-block), M 1.0 / TE 1.0 | 6.7 | Equivalent: same composition, face, pose, hands and petals |
| No LoRA (baseline) | 15.5 | Same scene, palette and character, different pose |

`assets/phase2-comfy-parity.jpg`: ComfyUI left, studio right; no LoRA on top, the LoRA below.
The LoRA pair meets the bar. The baseline's pose drift is phase 1's pipeline (text encoding,
attention kernel, tiled VAE), not the merge; worth its own look when sampler parity comes up.

Tauri shell (release build, `tauri build --no-bundle`, so the frontend is served from
`http://tauri.localhost`, the origin CORS has to pass): the backend reached ready, the gallery
showed the pooled images in justified rows (`assets/phase2-tauri.png`), yuni was still first on
the LoRA screen after the restarts, and toggling a favourite from the app wrote 1 then 0 to
`lora_meta` (PATCH, with its preflight, from the Tauri origin). Closing the app took the backend
down with it.
