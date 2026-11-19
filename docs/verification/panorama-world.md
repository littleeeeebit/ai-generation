# Panorama World scenes

Studio imports static World geometry, places objects and captures a translated viewpoint. The still editor and its directional Sky come from `integrate-panorama-still-roundtrip`, merged at `db1f279`. The pinned Panorama inventory identifies `world-reshoot` and `world-mesh-splat` as the static World capabilities. [Pinned inventory](../lab/inventory.json)

| Input | Controls and behavior |
| --- | --- |
| Mesh | GLB, embedded glTF, OBJ and STL. Scene nodes retain their transforms. Studio validates and stores the geometry by content hash. |
| Gaussian splat | PLY, SPLAT, KSPLAT and SPZ. The renderer composites projected splats against World geometry at camera depth. |
| Depth | MoGe 3 point maps and depth NPZ inputs, including calibrated multi-view depth. Resolution level, refinement, field of view, masking and projection reach the reconstruction job. |
| Composition | Images can be placed in World space with crop and lens controls. Meshes, splats and images have position, rotation, scale, opacity and visibility. Camera translation moves near objects farther across the frame than distant ones. Sky directions stay fixed. |
| View completion | Qwen Image 2.1 with the AnyAngle adapter takes the original reference and the translated capture. It accepts the prompt, seed, step count, adapter strength and mask. Saved revisions and captures retain the asset references for reopening. |

## Three generated scenes

The benchmark reproduces the generation sequence in `artifacts/panorama/character-scenes`. The first three jobs generated new 1024 × 1024 MOSS Base originals at 50 steps. Studio's Redraw action used each original as the source of an Anima job at 30 steps and strength 0.6. Each redraw received the same artist tag followed by its own character, action and setting. The originals, redraws, seeds, prompts and parent artifact IDs are under `artifacts/panorama/character-scenes/results/world-scenes/`. [Scene recipes](../lab/character-scenes.json)

| Scene | MOSS → Anima job | What the camera reveals | Missing pixels in the 512 × 512 browser capture |
| --- | --- | --- | ---: |
| Greenhouse florist | 33 → 36 | The watering can and bouquet cross the workbench and greenhouse aisle. | 85,836 (32.7%) |
| Observatory astronomer | 34 → 37 | The telescope overlaps the dome and mountain skyline. Reconstruction also masks much of the night sky. | 142,650 (54.4%) |
| Ferry courier | 35 → 38 | The near railing and map move across the harbour. The generated strip at the far right stays dark. | 84,968 (32.4%) |

In each browser scene the operator placed the reconstructed surface, captured it, moved the camera 0.35 along X and captured again. Masked completion used 25 steps and seed 1234. All three outputs preserved every known pixel. Importing an OBJ, a splat and the reconstructed NPZ, saving and reopening retained four World objects and the translated camera. An FBX upload and a missing content hash each produced an explicit validation error.

The visual comparison has six columns covering the original, redraw, reconstructed view, translated capture, highlighted missing region and completed frame. The run retains the full images, screenshots, job parameters, pixel counts and per-scene verdicts beside the comparison. Generate the browser or desktop sheet from its saved frames with `python tools/panorama_world_results.py world-scenes browser` or `desktop`.

## Reproducing the benchmark

New repository image benchmarks generate a fresh three-scene set through `tools/image_benchmark.py`. The same run ID binds every candidate to the same three source hashes. The autonomous lab expands each image case into three trials and pins the resulting manifest, model identity and source revision. [Repository benchmark instructions](../../AGENTS.md)

```text
python tools/image_benchmark.py --run <id> --case browser --side 512 -- node tools/verify_panorama_world.mjs
python tools/lab.py --manifest docs/lab/panorama-world.manifest.json run --run <id>
```

The lab renders a 1888 × 1056 view with a mesh and splat, reconstructs a 512 × 512 image at MoGe resolution level 9, and completes a translated 1888 × 1056 capture with the AnyAngle adapter. Each case uses the three generated scenes. The input resolution, render resolution and CPU/GPU memory measurements are separate in the report. [Frozen programme](../lab/panorama-world.manifest.json)
