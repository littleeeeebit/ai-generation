# Freefield catalogue and native image runs

Studio uses the 120 entries at `neuregex/freefield@f0c2358a46c7008ff8503d4324b6cc8bc7657e75`. The catalogue retains the upstream categories, video tabs, packs, sibling modes, controls, and named presets. The inventory assigns 70 image entries, 46 video entries, two audio entries, and two model-free smoke cases. Nine video graphs also name the FLUX decode node that produces their prerequisite still. [Inventory](../lab/inventory.json)

Depth Map runs the pinned MoGe 2 ViT-L normal checkpoint with Microsoft's v2 model. Both the saved job and the output PNG identify the checkpoint hash and code revision. The two smoke entries draw a solid RGB image and invert an uploaded image. The other 69 creative image entries and the nine mixed-media still stages await native implementation and app verification.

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
