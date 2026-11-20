# Freefield catalogue and native image runs

Studio uses the 120 entries at `neuregex/freefield@f0c2358a46c7008ff8503d4324b6cc8bc7657e75`. The catalogue retains the upstream categories, video tabs, packs, sibling modes, controls, and named presets. The inventory assigns 70 image entries, 46 video entries, two audio entries, and two model-free smoke cases. Nine video graphs also name the FLUX decode node that produces their prerequisite still. [Inventory](../lab/inventory.json)

Depth Map runs the pinned MoGe 2 ViT-L normal checkpoint with Microsoft's v2 model. Both the saved job and the output PNG identify the checkpoint hash and code revision. Remove Background uses the dedicated BiRefNet checkpoint. The two smoke entries draw a solid RGB image and invert an uploaded image. The dated checks below identify which workflows have run on the target.

## RTX 3080 run on 2026-11-20

Run `freefield-stills-20261120` generated three 1024 × 1024 MOSS Base originals at 50 steps. Each redraw used its original as its parent, 30 Anima steps, strength 0.6, and the artist tag `@wagashi \(dagashiya\)`. The browser and desktop tests uploaded the same redraw bytes into separate scratch Studio stores. Each test opened the workflow, set the controls, submitted a job, opened its output in the gallery, and restored its request.

| Scene | Lab original → redraw (artifact IDs) | Browser colored depth / OpenGL normals (job IDs) | Desktop colored depth at detail 9 (job ID) |
| --- | --- | --- | --- |
| Greenhouse | 535 → 538 | 13 / 3 | 2 |
| Observatory | 536 → 539 | 15 / 7 | 4 |
| Ferry | 537 → 540 | 17 / 11 | 6 |

All nine maps opened at 1024 × 1024. In the greenhouse the near flowers and table separate from the rear doorway. The telescope barrel changes depth along its length. The ferry railing and courier separate from the distant harbor. The normal maps show the greenhouse roof structure, telescope cylinder, and the plane of the folded map. On the ferry scene Studio recorded 2.15 GiB peak reserved GPU memory at detail 6 and 2.36 GiB at detail 9. These measurements include only PyTorch's allocator in that Studio process.

Browser smoke job 1 produced the requested solid-color image. Jobs 19, 21 and 23 inverted the three redraws. Every RGB channel of each decoded output equalled 255 minus the corresponding input channel. The initial colored-depth check timed out selecting a field in the browser controller. Selecting the workflow by its accessible combobox name allowed the repeated three-scene run to pass.

The lab manifest freezes the default and higher-detail variants. Run `tools/verify_freefield.mjs` through `tools/image_benchmark.py` for the browser, or with `--desktop` against an isolated Studio WebView. The run's source images, submitted requests, PNG hashes, output comparisons and 400 px and 1440 px screenshots live under `artifacts/panorama/character-scenes/results/freefield-stills-20261120/`. [Lab manifest](../lab/freefield.manifest.json)

## Frozen image cases and GPU results

At `a9cabc9`, the lab ran 70 case definitions for 68 creative workflows. Image-input cases expanded across the three redraws above, giving 196 trials. Six passed. Preflight recorded 163 as unexecuted for gated weights and 27 for missing dependencies. The requests, model identities, per-trial blockers and attempts are in `artifacts/lab/runs/freefield-stills-20261120/results/freefield-stills-20261120.json`. Character (3 Photos) still needs multiple views of each subject. Inpaint still needs a brush mask for each source. The nine mixed-media image stages also await native runs.

Depth jobs 638, 640 and 642 produced artifacts 542, 544 and 546 at detail 6. Jobs 644, 646 and 648 produced artifacts 548, 550 and 552 at detail 9. Peak reserved memory was 2.13 GiB and 2.36 GiB respectively. Visual readback showed the foreground flowers, telescope barrel and raised map at both settings. Both maps of the observatory also showed a dark patch around the far end of the telescope. The ordered reference cases bind different redraws to each slot. Photodump requires four distinct decoded images. Remove Background requires a foreground matte in an RGBA PNG and checks all source RGB pixels, including those under transparency.

SHA-256 checks against the pinned upstream lock passed for the installed MoGe checkpoint, MOSS SFT checkpoint and MOSS VAE. On 2026-11-20 Hugging Face accepted the configured credential, then denied access to all four FLUX files at revision `9d36114cf7a2e03a45c28f5cc4987d20ebfdb6c1` with HTTP 403. The four files were absent from the pinned Hub cache and the checked Studio public model directories. The selected storage destination is `D:\StudioModels\freefield`. The host rejected creating that directory because it lies outside the task's writable roots.

## Remove Background on 2026-11-21

Independent SHA-256 readback against `docs/lab/lock.json` matched all 34 image model files, totalling 103,095,247,188 bytes. This includes the 31 files installed on D and the three shared Studio files. All four gated FLUX files matched. The FLUX text tokenizer and configuration are separately pinned to Qwen's revision `ebb281ec70b05090aa6165b016eac8ec08e71b17`.

Studio loaded the downloaded BiRefNet checkpoint through the D-drive junction. The native workflow keeps the source RGB and attaches the predicted foreground as its alpha channel. The browser and Windows app each uploaded all three redraws, ran Remove Background, opened the result and restored the saved request.

| Scene | Browser job | Desktop job | Pixels with alpha ≥ 128 |
| --- | ---: | ---: | ---: |
| Greenhouse | 25 | 8 | 34.39% |
| Observatory | 27 | 10 | 31.73% |
| Ferry | 29 | 12 | 33.19% |

Each decoded 1024 × 1024 PNG contained the original RGB values at every pixel and alpha values spanning 0–255. The browser and desktop outputs matched in all four channels. The greenhouse cutout retained the florist and the foreground flowers, the observatory cutout retained the woman and telescope, and the ferry cutout retained the passenger, map and bag. The telescope tripod has a partially removed leg. The first browser attempt in the fully equipped lab timed out during the greenhouse upload. The table records the subsequent runs in the isolated browser and desktop stores. Receipts, full PNGs, screenshots and the composited comparison are in the benchmark run's `remove-bg-browser` and `remove-bg-desktop` directories.

## AI Influencer Photo and Billboard

AI Influencer Photo jobs 37, 39 and 41 used the same three redraws. All three outputs show a platinum-haired woman wearing glasses and tasting food at a night market. The greenhouse and observatory subjects retain their green apron and mustard top, respectively. The ferry subject wears grey and appears older than the reference. Each output reopened with its saved controls. The three-image comparison is in the run's `ai-influencer-photo-browser` directory.

Billboard jobs 43 and 45 finished. The browser lost its connection during job 47, and the backend exited before recording an output. The repeat used block prefetch with the CPU weights retained and a 0.58 allocator fraction. Jobs 49, 51 and 53 each show the original character and scene on an illuminated skyscraper display above a nighttime plaza. The three results opened in the browser and restored their saved requests. The GPU reserved 3.08–3.10 GiB. Job 49 took 336.5 seconds including loading the models. The two warm jobs took 50.7 and 64.9 seconds. The individual receipts and comparison are in `billboard-browser-stream`.

## Expand Image

Browser jobs 55, 57 and 59 expanded the three 1024 × 1024 redraws to 1408 × 1408. Each result opened and restored its saved request. The extension continues the original scene on all four sides. The observatory and ferry have a visible square join between the original and generated regions. Both fail the workflow's seamless-extension goal. The full PNGs and comparison are in `expand-image-browser-stream`.

## Models, fixtures and interrupted jobs

The catalogue now registers 70 image workflows and nine prerequisite still-image stages. The lab manifest includes a separate baseline for each and 68 experimental cases. Inpaint binds a brush mask for each redraw. Character (3 Photos) binds the redraw, its MOSS original and an alternate view of the same person. A missing view blocks only its case. Mixed Media accepts a video after the benchmark has checked its prompt, generation job, parent redraw and SHA-256.

The Z-Image transformer, Krea transformer and encoder, and SeedVR2 transformer and VAE matched the native model parameter names and dimensions against the installed files. The Krea vintage-tarot and style-reference adapter targets also matched. MediaPipe found a 20,885-pixel face mask on the greenhouse redraw and reported no face on a blank image. These checks cover model loading and geometry. Image quality still requires per-workflow readback.

The first Relight job, 61, was interrupted before any output when Windows had 1.7 GB of virtual memory available. The subsequent loader reads the active Qwen block's FP8 weights on demand. Job 63 and FLUX jobs 65, 67 and 69 exposed a separate Windows integrity-check bug. An open file handle reported a different change time from the pathname for the same unmodified file. The integrity check now uses the handle's change time consistently and compares the pathname's identity, size and modification time. It caches the digest only after checking that the file stayed stable throughout the read.

## Brick Toy through the FLUX reference-edit workflow

Browser jobs 31, 33 and 35 each restored their saved request after opening the result. All three used the pinned FLUX.3 Klein INT8 transformer, Qwen3-VL 4B INT8 text encoder and full FLUX.2 VAE. The run used seed 1, 16 Euler steps, a 1 MP reference, and the upstream Brick Toy prompt with empty extra direction.

The 1024 × 1024 outputs show interlocking bricks. The florist retains the green apron, orange flowers and greenhouse, with a white table along the bottom edge. The astronomer holds a brick telescope over a white table. The passenger's red coat, map and dark shoulder bag are recognizable in the third model. That model stands on a white table in a room, with the ferry backdrop removed. The PNGs, submitted requests and side-by-side readback are in the benchmark run's `brick-toy-browser` directory.
