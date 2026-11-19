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

The first check used MoGe resolution level 0, a dark background and masked completion. It tested whether the model preserved known pixels but missed the incorrect sampling of their color during camera movement. These are the historical numbers for that check.

| Scene | MOSS → Anima job | What the camera reveals | Missing pixels in the first 512 × 512 browser capture |
| --- | --- | --- | ---: |
| Greenhouse florist | 33 → 36 | The watering can and bouquet cross the workbench and greenhouse aisle. | 85,836 (32.7%) |
| Observatory astronomer | 34 → 37 | The telescope overlaps the dome and mountain skyline. Reconstruction also masks much of the night sky. | 142,650 (54.4%) |
| Ferry courier | 35 → 38 | The near railing and map move across the harbour. The generated strip at the far right stays dark. | 84,968 (32.4%) |

In each browser scene the operator placed the reconstructed surface, captured it, moved the camera 0.35 along X and captured again. Masked completion used 25 steps and seed 1234. All three outputs preserved every known pixel. Importing an OBJ, a splat and the reconstructed NPZ, saving and reopening retained four World objects and the translated camera. An FBX upload and a missing content hash each produced an explicit validation error.

The visual comparison has six columns covering the original, redraw, reconstructed view, translated capture, highlighted missing region and completed frame. The run retains the full images, screenshots, job parameters, pixel counts and per-scene verdicts beside the comparison. Generate the browser or desktop sheet from its saved frames with `python tools/panorama_world_results.py world-scenes browser` or `desktop`.

## Color and coverage when the camera turns

The pinned renderer samples the unlit source texture in linear light. Studio previously interpolated vertex colors, split depth quads along the other diagonal and normalized geometry around its bounding box for intersection tests. Distant geometry could then cause missed hits near the camera. On the original 512-pixel observatory view, the old renderer marked 33.96% of pixels missing where upstream marked 31.35%. Across the original three reconstructions the largest mean absolute difference on visible RGB channels was 4.08 on an 8-bit scale. The corrected path samples the original texture, follows the upstream mesh and performs intersections in local optical coordinates. [Upstream renderer at the pinned revision](https://github.com/nomadoor/ComfyUI-Panorama-Stickers/blob/6db991a7ef077170ce51a2f32e29737678285183/comfyui_pano_suite/core/mesh_render.py)

The second check used level 9, the example workflow's gray background and full-frame AnyAngle. For each scene, the browser saved the original pose, a pure 12° yaw and a translation of 0.35 along X. The comparator ran the pinned standalone renderer on the same point map and camera. The table counts pixels where only one renderer reported a surface, out of 262,144 pixels per capture. The maximum mean color error on overlapping surfaces was 0.00091 on the 8-bit scale. The gray night sky and the areas revealed behind the characters appear in both renderers. Each pair is visible in `browser-upstream/upstream-comparison.jpg` under the run directory. [Comparison script](../../tools/compare_panorama_world.py)

| Scene | Original | Yaw | Translation |
| --- | ---: | ---: | ---: |
| Greenhouse florist | 0 | 0 | 0 |
| Observatory astronomer | 1 | 0 | 4 |
| Ferry courier | 2 | 0 | 13 |

The upstream example supplies the original photo as reference 1 and the camera capture as reference 2. Studio passes both references in that order at their aligned sizes. It encodes each reference as one spatial field. The example uses a full-frame edit, 25 Euler steps, CFG 1, seed 1234, adapter strength 1 and reference resolution 0. The mask-only control remains available for an edit that must preserve visible pixels exactly. [Pinned AnyAngle workflow](https://github.com/nomadoor/ComfyUI-Panorama-Stickers/blob/6db991a7ef077170ce51a2f32e29737678285183/example_workflows/qwen-image-2.1-moge3-anyangle.json)

The lab also replayed the example's saved camera position and rotation at 1888 × 1056, horizontal FOV 86.9° and lens curve 0.23. The pose belongs to the example's original reconstruction. On the new greenhouse scene, the camera saw zero textured pixels. AnyAngle generated a recognizable florist from the original reference alone. On the observatory and ferry it saw 1,268,470 and 180,939 non-gray pixels respectively out of 1,993,728. A generated frame from an empty capture cannot establish that the requested viewpoint was preserved.

The pinned renderer independently returned 0, 1,268,471 and 180,938 visible pixels for those same full-resolution cameras. The coverage masks differed at a total of two pixels across all three frames. The reference replay used the original point maps and the saved camera position, yaw, pitch, roll, field of view and curve. The gray areas show the scene's chosen background color. A new Studio scene starts with dark gray; the upstream example selects `#949494` in its background control.

In the native desktop app, the preview stayed visible while the angle changed. For each subject the newly displayed 12° yaw frame matched the saved capture pixel for pixel. The desktop then kept the subjects in view by moving 0.35 along X and looking back with yaw −8° and pitch 3°, keeping the 1888 × 1056 lens settings. The visible surface covered 54.8% of the florist frame, 38.8% of the astronomer and 37.0% of the courier. Coverage differed from the pinned renderer by zero, one and zero pixels respectively. Each scene reopened with its camera, mesh, splat and depth assets.

The three full-frame completions show the florist at the bench, the astronomer at the telescope and the courier holding the map, with the gaps filled. The faint second silhouette seen behind the florist in the earlier 512-pixel browser result is absent in the 2 MP desktop result. The model redrew details including the watering can and flowers. `desktop-upstream/comparison.jpg` shows the original generations, the camera captures, their missing regions and the completions. `desktop-upstream/upstream-comparison.jpg` pairs the four raw camera poses with the pinned renderer.

## RTX 3080 lab measurements

All nine trials ran on a 10 GiB RTX 3080 using the three redraws. Device use is a system-wide sample. Backend RSS measures host RAM. The capture-only measurement includes resident model and application memory and has no PyTorch allocation trace. The other two workloads have per-job allocation measurements.

| Workload on all three scenes | Elapsed | Device memory peak | Backend RSS peak | PyTorch allocation peak |
| --- | ---: | ---: | ---: | ---: |
| 1888 × 1056 mixed World capture | 4.19–6.41 s for capture | 6.17–6.19 GiB | 4.00–4.17 GiB | Unmeasured |
| MoGe level 9, 512 × 512 source | 43.0–98.2 s per trial | 6.50–6.56 GiB | 4.08 GiB | 3.64 GiB |
| AnyAngle 25 steps, 1024 × 1024 reference, 1888 × 1056 capture | 471.2–631.9 s per trial | 6.17–6.40 GiB | 12.46–18.96 GiB | 2.41–2.42 GiB |

The reconstruction and AnyAngle trials reported no suspected spill. The lab leaves spill classification unknown for capture-only trials. The per-trial times, memory and output identities are in `artifacts/lab/runs/world-scenes/results/world-scenes.json`. The actual camera conditioning beside each generated frame is in `anyangle-2mp.jpg` under the image benchmark run.

## Reproducing the benchmark

New repository image benchmarks generate a fresh three-scene set through `tools/image_benchmark.py`. The same run ID binds every candidate to the same three source hashes. The autonomous lab expands each image case into three trials and pins the resulting manifest, model identity and source revision. [Repository benchmark instructions](../../AGENTS.md)

```text
python tools/image_benchmark.py --run <id> --case browser-upstream --side 512 -- node tools/verify_panorama_world.mjs
python tools/compare_panorama_world.py <id> browser-upstream --data artifacts/lab/data
python tools/lab.py --manifest docs/lab/panorama-world.manifest.json run --run <id>
```

The lab renders a 1888 × 1056 view with a mesh and splat, reconstructs a 512 × 512 image at MoGe resolution level 9, and completes a translated 1888 × 1056 capture with the AnyAngle adapter. Each case uses the three generated scenes. The input resolution, render resolution and CPU/GPU memory measurements are separate in the report. [Frozen programme](../lab/panorama-world.manifest.json)

## Review round 1

The still release at `db1f27998003` can now list, open, edit and reinsert a capture in the same database after a World save. Its document contains the flat view it understands. The additional camera fields and geometry are stored with their revision in the same transaction. Reopening in the World editor restores them alongside edits saved during rollback. The regression test starts the actual still-release API against the scratch database and reads the edited history back through the World API. [Rollback tests](../../backend/tests/test_panorama_rollback.py)

An opaque surface between a red foreground splat and a blue background splat used to show 64 units of blue on the center ray. The renderer now sorts the individual contributions on each ray across files. The regression covers opaque mesh and translucent image surfaces with both splats in one file, reversed in that file, and split across two files. [Depth-order tests](../../backend/tests/test_panorama_world.py)

Studio generated three new originals in jobs 429–431 and redrew them in jobs 432–434. The browser, native editor and lab use this same cohort, `world-round1`. The retained input record includes the prompts, seeds, artifact parents, source hashes, frozen workload and output identities. Full-resolution source art and host captures live under `artifacts/panorama/character-scenes/results/world-round1/`. [Generation and input record](evidence/panorama-world/inputs.json)

The first lab attempt returned HTTP 500 for all nine cases while the save/read repair was in progress. Its scratch records remain under `artifacts/lab/runs/world-round1/`. The lab replayed the frozen programme on the corrected service at `dac82fee` in `world-round1-repair` and all nine cases passed. The reporter at `634354d5` records both revisions, the Windows environment, the GPU driver, and the measured package and model identities. [Lab owner report](evidence/panorama-world/lab.json)

| Workload on three scenes | Elapsed | Device memory peak | Backend RSS peak |
| --- | ---: | ---: | ---: |
| Mixed 1888 × 1056 capture | 3.22–3.91 s | 5.85 GiB | 4.12–4.16 GiB |
| MoGe reconstruction | 12.29–15.70 s | 5.86–5.93 GiB | 4.04–4.11 GiB |
| Full-frame 1888 × 1056 AnyAngle | 277.20–292.97 s | 5.96 GiB | 17.95–18.45 GiB |

The lab's example camera sees only a small part of the ferry scene. Its completion shows the courier and map, but the limited visible input cannot establish the exact viewpoint. The contact sheet includes the raw input for each completion. [Nine lab outputs and camera inputs](evidence/panorama-world/lab-comparison.jpg)

The browser compared the original pose, a 12° yaw and a translation for each subject. Pure yaw had zero coverage disagreements in all three images. The largest coverage difference over the nine poses was three pixels out of 262,144. The 512-pixel translated observatory frame crops most of the astronomer at the left edge. The upstream pair shows the sampled surface and the completion sheet shows what the model generated beyond it. [Browser owner receipt](evidence/panorama-world/browser.json) · [Paired raw views](evidence/panorama-world/browser-upstream-comparison.jpg) · [Browser completions](evidence/panorama-world/browser-comparison.jpg)

The native editor also captured a 1888 × 1056 frame looking back toward each subject. Studio and upstream disagreed on two coverage pixels for the florist, two for the astronomer and zero for the courier. The completed frames show the florist with her bouquet, the astronomer with the telescope, and the courier with the map. The two hosts exercised separate scratch databases and recorded six reconstruction jobs, six full-frame edit jobs, missing-asset and unsupported-format errors, and reopening after reload. Browser Chromium 149 and native WebView2 157 loaded the same measured JavaScript bundle. The native receipt includes the executable hash and the port and process of its own backend. [Native owner receipt](evidence/panorama-world/desktop.json) · [Paired raw views](evidence/panorama-world/desktop-upstream-comparison.jpg) · [Native completions](evidence/panorama-world/desktop-comparison.jpg)

The round command checks both registered owner receipts, compares their execution inputs with the candidate Git tree, verifies the retained comparison images and lab report, and runs the affected tests. The offline record identifies its execution revision in the suite name. The full PNGs stay in the local run directory. [Packet check](../../tools/verify_world_packet.py) · [Offline test results](evidence/panorama-world/offline.xml) · [Registered host commands](../../verification.json)
