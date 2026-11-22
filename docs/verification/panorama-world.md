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

The first review used the `world-round1` images in Studio jobs 429–434. The initial lab run returned HTTP 500 during the save/read change. All nine cases passed when the lab replayed the frozen programme on the repaired service.

## Review round 2

A capture can produce several stickers, and each sticker can later get its own camera settings. The still release assigned a new sticker ID when it reinserted a capture. After upgrading, the World editor could recover the capture itself but showed the old release's flattened camera on the new sticker. The editor now recovers the missing settings from the linked capture. It preserves subsequent edits made in either release, including a deliberate reset on another sticker from the same capture.

The regression opens the same scratch database with the actual still release at `db1f279` and the World release at `f30f567`. It compares the full cameras for two stickers across the current scene, list, saved revisions, and a fork and its saved input. One sticker retained the yaw and field of view edited in the still release. A later save with a camera reset and another reinsertion produced two distinct cameras. [Cross-release test](../../backend/tests/test_panorama_rollback.py)

In the running editor, Chromium 149 opened revision 7 from that database on Windows 11 build 26200. Selecting the reset sticker showed a 90° field of view and lens curve 1. Selecting the newly returned sticker showed 210° and 0.4, even though the still release had stored 179°. The API returned positions of `[0, 0, 0]` and `[1, 0, 0]` respectively. The receipt records both sticker IDs, their common capture, build identities, and the screenshot hash.

Studio generated fresh MOSS originals in jobs 478–480 and redrew them in Anima jobs 481–483. Each of the three subjects went through all three lab workloads on the RTX 3080 with 10 GiB of device memory and driver 610.88. The lab measured and reported the jobs at `f30f567`. The input record retains each original, redraw and parent artifact identity, the generation settings, the frozen workloads and the output hashes.

| Workload on all three scenes | Time per trial | Peak device use | Peak backend RAM |
| --- | ---: | ---: | ---: |
| Mixed World capture, 1888 × 1056 | 3.33–3.86 s | 5.82–5.83 GiB | 4.13–4.15 GiB |
| MoGe reconstruction, level 9 | 13.47–16.27 s | 5.82 GiB | 4.05–4.09 GiB |
| Full-frame AnyAngle, 1888 × 1056 | 285.20–419.48 s | 5.83–5.93 GiB | 18.15–18.30 GiB |

The lab's example camera mostly sees the greenhouse roof, part of the telescope enclosure, and small patches of the harbour. The generated florist's face is obscured. The other two completions show the astronomer beside the telescope and the courier holding the map, but little of either figure was visible in the input from this angle. These full-frame edits measure generation and memory. The paired raw views below measure camera accuracy.

In the browser, Studio and the pinned renderer agreed on every coverage pixel after a 12° turn in each scene. Across all nine 512 × 512 poses the largest difference was 11 coverage pixels, and the largest mean absolute difference in visible color was 0.00022 on an 8-bit scale. The translated captures had 38.9%, 42.4% and 45.6% missing pixels respectively. AnyAngle filled the gaps in all three. It also drew a second figure behind the florist and extra telescope hardware beside the astronomer. The ferry result retained one courier with her map.

The native app also compared a 1888 × 1056 view looking back toward each subject. Studio and the pinned renderer disagreed on 2, 2 and 1 coverage pixels out of 1,993,728. Full-frame AnyAngle filled the 51.4%, 52.3% and 65.3% missing regions. The greenhouse shows a single florist in this frame. The observatory still shows extra telescope hardware. The ferry retains the courier and fills the harbour behind her.

The browser and native owners recorded 70 and 85 API observations respectively, including rejection of an unsupported upload and a missing asset in each scene. Every scene reopened with its camera and four World objects. Both hosts ran the production sources at `f30f567` with fresh scratch databases on Windows 11 build 26200 and Python 3.12.14. Chromium 149 and WebView2 157 served the same JavaScript bundle. The native receipt identifies the executable, backend process and port. The raw images for both hosts are under `artifacts/panorama/character-scenes/results/world-round2/`. The packet check verifies the measured production inputs against the candidate commit.

## Inspecting the review results

For `world-round2`, the execution owners supplied 12 files in `world-round2.zip`. The local copy is under the repository’s configured review directory at `artifacts/review/results/panorama-world/world-round2/`. It contains five JSON records (two hosts, lab, input provenance and rollback), five JPEG comparison sheets, one editor screenshot and the original 89-case JUnit report. The individual files beside it are available for local viewing. The round 3 change moved these bytes and verified them again. The historical archive has SHA-256 `f50261e6072824283ce37cd238f459dc67e7b19d32d75f8a79094d7d8cc9cd05`.

## World checks on the timeline branch

The previous archive measured `f30f567` before the World branch was squash-merged. The timeline branch descends from the squash commit, so the round check rejected that archive at its ancestry check. Run `world-walking-refresh-20261120` measured the timeline branch at `fc0fcb937a8b671f6bec970b63e41a58744589d9`.

Studio generated three fresh 1024 × 1024 MOSS originals in jobs 541–543 and redrew the corresponding artifacts 445–447 in Anima jobs 544–546. The lab and the two editor hosts used redraws 448–450 of the platform, promenade and arcade. These are still-image World measurements. The timeline report records the separately generated walking footage, its exact redraw parents and the H3 CrossView video. [Scene recipes](../lab/video-character-scenes.json) · [Video evidence](panorama-timeline.md)

| Workload on all three redraws | Output dimensions | Time per trial | Peak device use |
| --- | --- | ---: | ---: |
| Mixed World capture | 1888 × 1056 | 2.80–4.45 s | 5.93–5.97 GiB |
| MoGe reconstruction, level 9 | 512 × 512 | 13.94–15.66 s | 5.90–5.92 GiB |
| Full-frame AnyAngle | 1888 × 1056 | 273.77–300.43 s | 5.93–6.27 GiB |

All nine RTX 3080 lab trials produced the requested output. The wide AnyAngle lab camera kept the platform woman visible, showed only part of the promenade figure and left the arcade woman out of view. In the browser’s translated 512 × 512 captures, the missing regions covered 18.4%, 53.5% and 22.9% respectively. AnyAngle filled those regions in all three scenes. The arcade completion drew a second, overlapping figure.

All three scenes reopened on both hosts. Chromium recorded 75 API observations and nine upstream camera comparisons. The Windows app recorded 89 API observations and twelve comparisons, including one 1888 × 1056 view per subject. At that size, coverage differed from the upstream renderer by one pixel on the platform, zero on the promenade and two in the arcade. Across both hosts the largest mean absolute RGB difference on overlapping pixels was 0.00086 on the 8-bit scale. The native arcade completion also duplicated the woman. The platform and promenade completions each showed one woman.

The archive includes the original receipts, comparison sheets and a 100-test JUnit report. A separate browser run reopened revision 7 of the rollback fixture. The two stickers from the same capture displayed their distinct lenses of 90° at curve 1 and 210° at curve 0.4.

The archived `world-walking-refresh-20261120` results have SHA-256 `49b416b871f0fb0efd7d1426b1e41770ac79507a31da49931c0f668f01e3fd6f`.

## World checks after the video cancellation repair

Run `world-timeline-r1-20261120` measured `614de4aa44668090d506aefb8865b83a3ef882c7`. Studio generated new originals in jobs 580–582. Anima jobs 583–585 redrew artifacts 484–486, producing artifacts 487–489. All nine World lab trials passed on the 10 GiB RTX 3080 with driver 610.88. Device use peaked at 6.49 GiB. The full-frame lab renders measured 1888 × 1056. The wide camera shows the platform woman from the waist up, the promenade woman at a distance, and the arcade woman's body with her head hidden by the overhead structure.

Chromium reopened all three scenes and recorded 75 API observations and nine camera comparisons. In the translated square views, 26.1%, 27.8% and 23.7% of the platform, promenade and arcade images needed filling. A 12-degree turn gave the same coverage as the pinned renderer for all three. The largest disagreement across the nine poses was 18 of 262,144 coverage pixels.

The Windows editor recorded 89 API observations and twelve comparisons. For all three 1888 × 1056 views, the two renderers agreed on every coverage pixel. The completion filled the missing regions in all three views. It kept one woman in the platform and promenade scenes and drew a second overlapping woman in the arcade. The archive retains both hosts' comparison sheets and the 102-case offline report. A separate browser execution reopened rollback revision 7 and displayed both returned sticker lenses, 90° at curve 1 and 210° at curve 0.4.

The archived `world-timeline-r1-20261120` results have SHA-256 `e853f4b86dc86eba4ee8cc3d990605a0823bc3434f83e6c12daa0ddd71ce2a52`.

## World checks on the Freefield branch

Run `world-freefield-925004a` measured `925004a62d17bda305c0ff78213a9c80893613b3`. MOSS jobs 666–668 made the platform, promenade and arcade originals. Anima jobs 669, 671 and 672 redrew them at 30 steps and strength 0.6. The lab passed all nine render, reconstruction and AnyAngle cases, with 5.90 GiB peak device use. The reconstructions retain all three subjects. The lab's wide AnyAngle camera leaves the platform figure partially visible, the promenade view inverted and the arcade subject largely obscured.

Chromium recorded 79 API observations across nine camera comparisons. Windows desktop recorded 87 across twelve. The largest coverage disagreement with the reference renderer was one pixel. The translated browser captures had 19.7%, 19.5% and 30.0% missing coverage. Each completed view shows one woman. The desktop wide captures had 53.0%, 83.4% and 57.9% missing coverage. In the promenade completion the woman remains small within a visible rectangular patch. Revision 7 of the rollback fixture also reopened with both sticker lenses intact, 90° at curve 1 and 210° at curve 0.4.

The archived `world-freefield-925004a` results have SHA-256 `81addad552834e71cfdbbfaecf24e2a52af78791d546bd5692d077d21919fbcc`.

Run `world-freefield-e558e38` measured `36eaf6a4181270b6ed329cfaf936012a5f258eb1`. MOSS jobs 718–720 generated the three originals. After resuming that cohort, the browser waited for the parent image to appear before submitting each redraw. Anima jobs 722, 725 and 726 used the corresponding originals at 30 steps and strength 0.6. The benchmark rejected earlier submissions that had opened in text-to-image mode.

All nine World lab cases passed, with 5.96 GiB peak device use. Reconstruction retained each walking woman. At the lab's wide AnyAngle setting, the platform subject was small under the roof, a large warped surface hid most of the promenade subject's lower body, and the arcade subject appeared in the distance.

Chromium recorded 77 API observations across nine camera comparisons. The translated captures lacked 29.9%, 43.4% and 23.4% of the output pixels. The arcade completion duplicated the subject. The native Windows editor recorded 87 observations across twelve comparisons. Its wide captures lacked 84.8%, 70.6% and 55.4% of the output pixels. Each desktop completion showed one woman, with the platform subject much smaller in the wide shot. Both hosts agreed with the reference renderer to within four coverage pixels per comparison. A separate browser run reopened rollback revision 7 and verified both sticker lenses. The archive includes the two rollback tests and 76 offline evidence checks.

Historical archive SHA-256 `a6d41aea5b77ee657ff0e8bc5a253cea1454ce4d49be04eecc5e3c4fdcac43af`.

## Review repair regression

The nine World lab cases measured `d950af1ef9b78ec1599f730758e34872027b23bd` on a 10 GiB RTX 3080. MOSS jobs 772–774 generated the platform, promenade and arcade sources. Anima jobs 775–777 redrew them at 30 steps and strength 0.6. Jobs 780, 784 and 788 rendered the mixed scenes. Jobs 791, 793 and 795 reconstructed them. Jobs 800, 805 and 810 completed the camera views. Peak device use across the nine cases was 6.31 GiB. In the arcade lab view the overhead geometry obscures the woman's head.

The browser and desktop owners at `6809de9ec308335f11f3d77b828fa3becc28e709` used the same three sources. Chromium recorded 73 API responses and the Windows WebView recorded 91. The browser compared nine camera poses with the pinned renderer. The desktop compared twelve, including one framed view per scene. The largest coverage disagreement was three pixels out of 262,144 and the maximum mean visible-channel error was 0.00046 on the 8-bit scale. The completed images preserve the platform bench and arcade shutters. The promenade remains mostly white. Both owners reopened the saved scenes. The successful runs used a 12 GiB working-set ceiling for the isolated backend. One-second sampling found minimum free physical memory of 12.84 GiB in the browser and 10.09 GiB on desktop. The packet also contains the older editor's rollback readback and the scoped test reports.

Review archive SHA-256 `9ed0f4a789fcfc87cac70e0b328e808acff0c850e121f92680ccd4350a6eed87`.

`python tools/verify_world_packet.py HEAD` reads the checksum from the candidate commit and verifies the archive, source revisions, measured controls and output identities. The archive is at `results/panorama-world/world-freefield-d950af1/world-freefield-d950af1.zip` under the local `artifacts/review` directory or a mounted `WIKI_VERIFICATION_ARTIFACTS` root. A linked worktree can read the main worktree’s local copy. An owner with the file elsewhere can pass `--packet <archive>`.

To repeat the lab run, use `python tools/lab.py --manifest docs/lab/panorama-world.manifest.json run --run <new-run-id> --scenes docs/lab/video-character-scenes.json`. Set `STUDIO_WORLD_COHORT` to that run ID and `STUDIO_WORLD_SCENES` to the same recipe file. With the verification environment set by the owner, run `python -I tools/verify_dialogue_local.py --world browser` and then `python -I tools/verify_dialogue_local.py --world desktop`.
