# Freefield catalogue and native image runs

On the RTX 3080 10 GB, Studio completed all 70 still-image workflows and all nine prerequisite image stages. Each ran on three agent-authored scenes through the browser. The 237 jobs produced 246 PNGs because Photodump returns four images per scene. Every output opened in the gallery and matched the downloaded bytes. The browser restored the saved controls and parents, and the receipts retained the upstream revision and model hashes. The dated sections below describe the images, including weak identity matches, partial outfit transfers and lettering errors.

## What the round verifies

The [execution catalogue](freefield-executions.json) lists the three job IDs for each of the 79 workflows, the model revision, the owner builds and the measured memory. The original owner at `55f413e4b43c3e936f9b818d6d7988f7bd7ff45c` reported each scene's visual result below. The original receipts identify the backend instance, job, saved request and image bytes. They do not identify a Git commit for each individual job.

On Windows 11 build 26200, commit `6809de9ec308335f11f3d77b828fa3becc28e709` opened the 120 catalogue forms and nine prerequisite image forms in Chromium 149.0.7827.55. The Models API found all 20 members of the four pinned bundles, including the VAE configuration shared by two bundles. Readiness, download repair and the native loaders check each installed file against the lab lock. A replacement of the same length now marks the affected model unavailable. A failed transfer preserves the existing file until the installer has verified the replacement. Jobs 1–3 used one backend and each opened, downloaded and restored a 1024 × 1024 red bicycle against a white wall. The three PNGs matched byte for byte. Resident memory after the gallery visits measured 15.41, 15.42 and 15.50 GiB. Across 547 one-second samples, the machine retained at least 11.89 GiB of free physical memory and 44.16 GiB of commit headroom. The complete measurements and bundle identity are in the execution catalogue.

Build `befb7d88627cd94125ae432274d974dc71828030` repeated the browser run on Windows 11 build 26200, Python 3.12.14 and Chromium 149.0.7827.55 on the 10 GiB RTX 3080. All 129 forms opened without a page error. Jobs 1–3 generated, downloaded and restored the same red bicycle. All three PNGs had SHA-256 `22b20f0ceb557a267a5f08395a2e97b4636959b3f5659211d78aa10a896327de`. After each gallery visit the backend used 15.42, 15.62 and 15.49 GiB of resident memory. Across 671 samples the lowest free physical memory was 29.37 GiB and the lowest commit headroom was 43.05 GiB.

The archive contains the 237 original requests and 246 PNGs, the desktop download repair and the cancellation at 6.25% progress. Its three paired memory comparisons, 33-job worker run and 12,391 headroom samples are historical owner observations. Their records lack a measured Git revision. The round checks their archive integrity and requires a separate build-bound performance comparison for R9.

The performance owner starts one scratch Studio process per checkout. It reads the backend import path from the process listening on the app port, records that checkout's clean Git revision and implementation digest, and checks them again after the jobs. The browser receipts identify the backend instance. The job windows record the same instance, build, process ID and creation time. A continuous trace records resident memory, private bytes, free physical memory and Windows commit headroom from the first request through the last gallery visit.

Run `freefield-r2-memory-20261122` compared the resident encoder and default worker pool at `31cc8d40fdb07ea71bed3fa486ce8f80829bdf3f` with the streamed encoder and persistent worker at `7f76fba6db71de0b88085f37da39596063f2e0cd`. Windows 11 build 26200 used Python 3.12.14, an RTX 3080 with 10,240 MiB and driver 610.88. Both builds used the same browser bundle and allocator settings. The three input pairs came from MOSS jobs 835–837 and Anima redraws 838–840. The first Chameleon job started cold in each backend. The other two reused that process.

| Scene | Baseline peak private GiB | Candidate peak private GiB | Browser output on both builds |
| --- | ---: | ---: | --- |
| Greenhouse | 18.568 | 15.126 | Red-and-white chameleon on the florist's scarf |
| Observatory | 18.659 | 16.919 | Chameleon perched on the telescope |
| Ferry | 19.754 | 17.009 | Chameleon on the passenger's shoulder |

Each PNG matched its partner byte for byte. The largest paired private-memory peak fell by 2.745 GiB. Post-gallery resident memory was 13.750, 13.790 and 13.794 GiB on the baseline and 10.334, 10.334 and 10.361 GiB on the candidate. These jobs measure the two optimizations together.

The baseline trace contains 3,850 samples across 423.304 seconds. The candidate completed 33 generation jobs across 11 workflows that shared the FLUX.3 Klein engine. Its 34,960 samples span 4,032.891 seconds. The backend peaked at 10.758 GiB resident. Windows retained at least 26.614 GiB of free physical memory and 39.577 GiB of commit headroom. This owner run measures repeated FLUX use. [Execution catalogue](freefield-executions.json)

The live candidate process used the `ai-generation` interpreter with PyTorch 2.14.0+cu130 and CUDA 13.0. The shared launcher takes the host name in `WIKI_VERIFICATION_ENVIRONMENT`, the run description in `WIKI_VERIFICATION_SCOPE`, `playwright-chromium` in `WIKI_VERIFICATION_BROWSER` and the review mount in `WIKI_VERIFICATION_ARTIFACTS`. The performance owner obtains the measured head from the checkout.

## Native engine transitions

Both checkouts now run the same 11 workflows on the same three scenes. Each checkout starts with an empty Studio model registry and keeps its backend alive through all 33 jobs. For image edits the browser uploads the Anima redraw. For text-to-image workflows it submits the scene description. The verifier checks the submitted inputs, saved request and all decoded output channels on both sides of every pair.

Studio's health API supplies the active model group and cumulative loads and moves before and after each job. The verifier checks those observations against the native dispatch for the pinned workflow, including the intermediate writers for Create Image and MOSS. The registry state at the end of each job must match the start of the next. Windows sampling continues while the previous model is replaced, through the first render and through both subsequent requests. Create Image and MOSS switch between the writer and image model even on those repetitions.

Run `freefield-r3-engines-20261122` used MOSS Base jobs 841–843 and their Anima redraws 844–846. The greenhouse florist, observatory astronomer and ferry passenger appear in that order in each set of three. BiRefNet's cutouts retained the florist's bouquet and the passenger's map, and removed the telescope beside the astronomer. The MoGe depth maps separate the three figures from their backgrounds. The brick-toy filter renders the map, telescope and flowers as bricks, and the SeedVR2 outputs retain the original illustrated compositions. The MOSS ferry image shows the passenger holding her unfolded map on deck. After the switch back to FLUX, the final three images depict the scenes as packaged figures.

The first baseline attempt stopped during the third MOSS request. At sample 50,525 Windows had 9.983 GiB of free physical memory and the backend was using 29.53 GiB resident. The comparison restarted from the first scene with an 18 GiB Windows working-set maximum on each scratch backend. The owner reads the limit back from Windows before the first job and after the last. Private bytes and system commit are measured separately. The interrupted run contributes no pairs to the comparison.

Candidate instance `d915594c-657a-4233-8c2c-b9ad74ebf126` completed all 33 jobs with matching requests and pixels, but its process trace had a 25.358-second gap during the first Krea2 render. The independent system monitor recorded 26 observations during that gap, with at least 20.910 GiB of free physical memory. The round 3 owner then repeated all 33 jobs in a new candidate process.

The previous multi-engine packet at `dc5381b` recorded 33 matching output pairs. Its baseline collector passed the continuity check with a 4.5962731-second maximum interval. The candidate collector failed with a 7.500693-second interval. Round 3 used a separately added observer for that candidate's peak and headroom figures. Those figures have been withdrawn from R9.

### Driver-owned measurements

Run `freefield-r4-collector-20261123` compared baseline `31cc8d40fdb07ea71bed3fa486ce8f80829bdf3f` with candidate `ee4024fd8c63696dea7b339b738c38bc252637d8` on Windows 11 build 26200, Python 3.12.14 and the RTX 3080 with 10,240 MiB, driver 610.88. MOSS Base jobs 847, 848, 849 generated the greenhouse, observatory and ferry scenes. Anima jobs 850, 851, 852 redrew them. Each build used the same inputs, browser bundle, 0.58 allocator fraction and 18 GiB backend working-set limit. Each completed 33 jobs across eight native stacks and two prompt writers. All 33 pairs matched in saved request, input identity, dimensions, mode and decoded pixels. 33 of 33 downloaded PNGs also matched byte for byte.

I inspected the three scene sequences on both builds. The brick-toy edits rebuilt the bouquet, telescope and map in bricks. The cutouts kept the florist's flowers and the passenger's map, while the astronomer's telescope lost its stand. After switching from MOSS back to FLUX, all three final renders showed the characters in figure packaging.

Before submitting the first job, the driver verified the scratch backend and waited for its collector to sample that process. After the last gallery visit it joined the collector and recorded the SHA-256 of the exact CSV bytes in the host receipt. Packaging and offline verification each check those bytes against the receipt. The same readings determine continuity, reserve between jobs, every per-job peak and the final warm working set.

| Build | Backend PID and instance | Process samples | Minimum free RAM / commit (GiB) | Collector SHA-256 |
| --- | --- | --- | ---: | --- |
| Baseline | 17848, `675c4672-a50a-4420-a262-492f2db16f49` | 37,271 readings across 4,409.510 seconds, largest interval 0.444507 seconds | 17.178 / 17.615 | `fa5369be062c91cf9bfd44d80e83c1d5ae3aed6687f9eabf8daca1fe0c4d482e` |
| Candidate | 4716, `b6570bff-1f5f-417d-b89e-fa6e009f80dc` | 45,313 readings across 6,022.298 seconds, largest interval 0.848757 seconds | 14.039 / 22.415 | `05cdb8cdcc7957ebb631ed103345dc7fb18a12c454ef83b2e3e63636c14cfeb6` |

Peak private bytes below are in GiB, in greenhouse, observatory and ferry order. The final columns give the lowest free physical memory and commit headroom from the previous gallery visit through the new workflow's first gallery visit.

| Workflow | Baseline peak private | Candidate peak private | Baseline free / commit at switch | Candidate free / commit at switch |
| --- | ---: | ---: | ---: | ---: |
| chameleon-still | 18.56 / 18.66 / 19.83 | 15.12 / 17.01 / 15.42 | 25.04 / 37.35 | 26.93 / 39.56 |
| angles | 30.07 / 31.19 / 31.17 | 28.75 / 28.84 / 28.84 | 24.44 / 25.27 | 27.48 / 25.14 |
| brick-toy | 20.79 / 20.40 / 20.38 | 15.65 / 15.64 / 15.64 | 23.11 / 34.81 | 26.10 / 37.37 |
| depth-map | 17.65 / 9.62 / 9.62 | 12.75 / 8.81 / 8.81 | 23.58 / 37.77 | 25.92 / 39.90 |
| styles | 29.24 / 31.61 / 32.67 | 28.58 / 28.60 / 28.60 | 17.18 / 26.78 | 14.04 / 23.65 |
| remove-bg | 29.65 / 14.87 / 14.86 | 25.58 / 10.83 / 10.83 | 19.53 / 25.27 | 16.27 / 25.14 |
| upscale | 14.11 / 14.42 / 14.53 | 13.53 / 13.69 / 13.83 | 30.68 / 41.44 | 28.72 / 39.13 |
| z-image | 22.92 / 23.89 / 23.75 | 22.22 / 22.23 / 22.22 | 23.25 / 32.04 | 20.59 / 30.44 |
| create-image | 22.67 / 23.13 / 23.89 | 19.30 / 18.34 / 18.32 | 22.94 / 31.74 | 20.76 / 29.69 |
| moss-image | 22.64 / 28.74 / 34.83 | 18.33 / 18.56 / 18.43 | 21.04 / 31.90 | 24.89 / 36.00 |
| figure-3d | 37.47 / 34.60 / 31.37 | 18.66 / 18.81 / 18.81 | 19.60 / 17.61 | 27.46 / 35.85 |

Chameleon's largest private-memory peak fell from 19.827 to 17.008 GiB. The working set after its third gallery visit fell from 13.932 to 10.518 GiB. These are sampled extrema for the worker and encoder changes together. Elapsed times include browser operations and filesystem I/O with uncontrolled cache state.

To reproduce the comparison, use a clean baseline worktree with the installed frontend dependencies and the same isolated verification environment as the browser owner. Run `python tools/measure_freefield_memory.py before <baseline-worktree> <new-run-id>`, then `python tools/measure_freefield_memory.py after . <same-run-id>`. Package them with `python tools/pack_freefield_results.py --memory <run-id> <new-zip-path>`. The packet SHA-256 is `f86434e98ff88a968f3cd90c76ab61d0c65f50d46ec78a62261c4f03980beac8`. [Per-scene measurements and build identities](freefield-executions.json)

The verification host uses `python -I tools/verify_freefield_host.py` for a candidate's new browser receipt, three gallery PNGs and memory readings under `results/freefield/<commit>/`. The RTX 3080 target has 10 GiB of video memory. Measurements here ran serially with a 10 GiB free system memory and commit reserve. The retained owner archive was assembled with `python tools/pack_freefield_results.py 6809de9ec308335f11f3d77b828fa3becc28e709`. Its location is `results/freefield/catalogue-images-r1.zip` under the mounted verification artifacts or the main worktree's `artifacts/review`. SHA-256 is `551e791918721e6bd0d92bb0fe92ba3415f862026834f8dba4e7f82a3c099e23`. The round calls `python tools/verify_freefield_packet.py HEAD` and the affected tests. Missing data, changed runtime inputs or a candidate browser receipt from another build fail the check.

The shared H3 loader also selects the Timeline acceptance checks on this branch. After the final commit, run the Freefield browser and both registered Timeline hosts on that commit. Run the Timeline browser first and the desktop second, using the original walking footage and the 10 GiB reserve. Before submitting the round, run `python tools/verify_freefield_packet.py HEAD` and `python -m pytest -q tests/acceptance/test_panorama_timeline_hosts.py`. The latter prints the browser and desktop receipt digests for the candidate. [Timeline host setup and receipt locations](panorama-timeline.md#live-editor-checks-on-the-reviewed-commit)

The receipt index is `artifacts/freefield/results/browser-image-checks.json`. The frozen lab manifest contains 79 baselines and 89 experimental cases, including alternate adapters, layouts, prompt settings and allocator limits. The 237 jobs above cover one case per workflow. Additional experiments that ran on the card are identified with their job IDs below. [Frozen trials](../lab/freefield.manifest.lock.json)

Studio uses the 120 entries at `neuregex/freefield@f0c2358a46c7008ff8503d4324b6cc8bc7657e75`. The catalogue retains the upstream categories, video tabs, packs, sibling modes, controls, and named presets. The inventory assigns 70 image entries, 46 video entries, two audio entries, and two model-free smoke cases. Nine video graphs also name the FLUX decode node that produces their prerequisite still. [Inventory](../lab/inventory.json)

Depth Map runs the pinned MoGe 2 ViT-L normal checkpoint with Microsoft's v2 model. Both the saved job and the output PNG identify the checkpoint hash and code revision. Remove Background uses the dedicated BiRefNet checkpoint. The two smoke entries draw a solid RGB image and invert an uploaded image. The dated checks below identify which workflows have run on the target.

A browser check opened all 120 catalogue forms, compared their ordered input fields and named preset options with the inventory, opened all nine prerequisite still forms, and returned to their video entries. The video and audio forms kept their execution buttons disabled. The check recorded zero page errors in `artifacts/freefield/results/catalogue-navigation.json`.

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

At `a9cabc9`, the lab ran 70 case definitions for 68 creative workflows. Image-input cases expanded across the three redraws above, giving 196 trials. Six passed. Preflight recorded 163 as unexecuted for gated weights and 27 for missing dependencies. The requests, model identities, per-trial blockers and attempts are in `artifacts/lab/runs/freefield-stills-20261120/results/freefield-stills-20261120.json`. At that point, Character (3 Photos) lacked alternate views, Inpaint lacked brush masks and the nine mixed-media stages had yet to run. The later browser runs below cover each of them.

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

Browser jobs 55, 57 and 59 expanded the three 1024 × 1024 redraws to 1408 × 1408. Each result opened and restored its saved request. All three retained a visible join at 16 steps. The greenhouse repeats a watering can and flowers at the lower border. The observatory duplicates a lamp and star chart. The ferry repeats the lighthouse and misaligns the railing. The full PNGs and comparison are in `expand-image-browser-stream`. The lab also registers the upstream slider's 32-step setting to test whether these joins persist with more denoising steps.

Jobs 200, 206 and 211 repeated the same inputs at 32 steps. Artifacts 167, 172 and 177 still show the duplicate watering can, lamp and lighthouse respectively. The passenger's bag also ends at the sharp inner rectangle and starts again below it. Increasing the step count did not remove the joins on any of the three images. The source and both settings appear side by side in `expand-image-32-browser/step-comparison.jpg`.

## Models, fixtures and interrupted jobs

In a fresh Windows desktop store, the Models screen downloaded `flux3-config` from its pinned Hugging Face revision. The installed file was 1,505 bytes with SHA-256 `edac7703329133edfc53e46ac0081835144c99d7eebf28b71c732694d435224d`. During concurrent model loading, desktop startup exceeded the shell's 60-second wait. Reloading the WebView after the backend reported ready opened the app. A second clean installation showed the Qwen3-VL 4B configuration as 1.5 KiB, with 69 workflows in its expandable list. Both downloads reported zero WebView page errors. Screenshots and receipts are in `artifacts/freefield/download-check` and `download-check-2`. In the browser store, cancelling queued Create Image job 74 from its workflow form left it cancelled with zero artifacts.

The Windows Models screen marked an intentionally truncated 17-byte FLUX configuration as invalid, including its file row. Pressing Download replaced it with the pinned 1,505-byte file. The saved bytes matched SHA-256 `edac7703329133edfc53e46ac0081835144c99d7eebf28b71c732694d435224d`. The check used an isolated store and recorded zero WebView page errors in `artifacts/freefield/download-repair/receipt.json`.

The catalogue registers 70 image workflows and nine prerequisite still-image stages. The lab manifest includes a baseline for each and 89 experimental cases. Seven compare the same request with a 0.58 CUDA allocator fraction on the 10 GB card, including both fixed-seed Bullet Time stages and Remove Background. Each of the nine Krea Styles adapters has its own case and file requirement. The Create Image caption experiment requires the local prompt writer. Inpaint binds a brush mask for each redraw. Character (3 Photos) binds the redraw, its MOSS original and an alternate view of the same person. A missing view blocks only its case. Mixed Media accepts a video after the benchmark has checked its prompt, generation job, parent redraw and SHA-256.

The Z-Image transformer, Krea transformer and encoder, and SeedVR2 transformer and VAE matched the native model parameter names and dimensions against the installed files. The Krea vintage-tarot and style-reference adapter targets also matched. MediaPipe found a 20,885-pixel face mask on the greenhouse redraw and reported no face on a blank image. The per-workflow browser runs below record what these models produced.

The first Relight job, 61, was interrupted before any output when Windows had 1.7 GB of virtual memory available. The subsequent loader reads the active Qwen block's FP8 weights on demand. Job 63 and FLUX jobs 65, 67 and 69 exposed a separate Windows integrity-check bug. An open file handle reported a different change time from the pathname for the same unmodified file. The integrity check now uses the handle's change time consistently and compares the pathname's identity, size and modification time. It caches the digest only after checking that the file stayed stable throughout the read.

## Relight

Browser Relight job 71 opened and restored artifact 66 from greenhouse parent 64. The result shows a bright orange sunset through the greenhouse windows, a rim of light on the florist and a long floor shadow. The apron, face, poppies and pose remain recognizable. The 1024 × 1024 PNG has SHA-256 `e365e91e3ddbde1a60342e092b4f15b2681e85cbe10e70e6ad57a1c35830d2fc`. Studio recorded 2,290.798 s total, including 1,438.622 s of cold loading and file verification, with 1.40 GiB peak reserved VRAM. The four-step request completed while this revision's timing recorder counted zero denoising steps. The readback is in `relight-browser-blocks/greenhouse`.

The observatory Relight run also completed. Job 76 produced artifact 69 from parent 67. The observatory dome, telescope, tripod and star charts retained their positions. The blue night sky changed to orange sunset light with matching highlights on the astronomer's face and sleeve. The PNG's SHA-256 is `aacc143cd561406133243310ae1cc0c71973e7eed81a48bc0016dc6fbbf20fce`.

Ferry job 80 produced artifact 80 from parent 71. The sun lit the water, map edges and coat while the woman, railing, bag and lighthouse retained their positions. All three Relight results reopened with their saved controls. The ferry PNG has SHA-256 `dd7ede2fdc0a6ac79199937fbe38e69e1cd96ed328dca9d4e2156a71b46a2b47`. Studio recorded 789.198 s total and 1.40 GiB peak reserved. Its sampling steps were uncounted on this revision.

## Brick Toy through the FLUX reference-edit workflow

Browser jobs 31, 33 and 35 each restored their saved request after opening the result. All three used the pinned FLUX.3 Klein INT8 transformer, Qwen3-VL 4B INT8 text encoder and full FLUX.2 VAE. The run used seed 1, 16 Euler steps, a 1 MP reference, and the upstream Brick Toy prompt with empty extra direction.

The 1024 × 1024 outputs show interlocking bricks. The florist retains the green apron, orange flowers and greenhouse, with a white table along the bottom edge. The astronomer holds a brick telescope over a white table. The passenger's red coat, map and dark shoulder bag are recognizable in the third model. That model stands on a white table in a room, with the ferry backdrop removed. The PNGs, submitted requests and side-by-side readback are in the benchmark run's `brick-toy-browser` directory.

## Angles

Angles job 73 used the four-step Lightning adapter and the camera adapter with the 45° left preset. The browser opened artifact 68 and restored the controls. The doorway moved to the left and the worktable changed perspective. The red hair, headscarf, apron and poppies remained recognizable. The input and output establish a change of viewpoint. The scene provides no calibrated measurement of its angle.

Parent 65 and the greenhouse redraw had identical decoded RGBA pixels. Studio re-encoded the uploaded PNG with its own metadata. The downloaded result matched the saved comparison output at SHA-256 `a8340e8448dd1c58d3a466c35af56f63d2f33412c997e947955f9f0b32ec290d`. The warm run took 767.656 seconds with 1.38 GiB peak reserved VRAM. The comparison is in `angles-browser-native/greenhouse/readback.jpg`.

Angles job 79 produced artifact 78 from parent 70. The telescope now points nearly toward the viewer. The astronomer, yellow sweater, open sketchbook and dome remain recognizable. The uploaded parent matched the pixels of the observatory redraw. The PNG's SHA-256 is `17d1e3324bb3cbe6f723792a734053e08b76bf8a7c518e1af9a474ad13e7535d`. The complete run took 806.863 s with 1.40 GiB peak reserved. The recorder captured one of its four sampling steps when the offload hook restored the previous forward method. The recorded 170.887 s covers that single step.

Angles job 88 produced artifact 81 from ferry parent 79. The passenger turns from profile to a three-quarter view. The railing, boat and buildings shift relative to her, while the map, hair ribbon, red coat and bag remain recognizable. The PNG matched the stored artifact at SHA-256 `b7704bb729f7c57bc061f5fe31c684f5cc562d1b9ba78397e2a42cfa53a1f162`. Studio recorded 753.413 s and 1.32 GiB peak reserved. The previous timing hook counted zero steps. All three alternate views are saved for Character (3 Photos). The run's `alternate-views.json` ties their hashes and managed uploads to redraws 538–540 and Angles artifacts 68, 78 and 81.

## Transparency and painted inputs

The browser uploaded the three verified Remove Background PNGs through the Upscale and Inpaint forms. Every RGBA byte survived the Upscale upload. Inpaint retained every red-channel value as a grayscale mask, including intermediate values. Each mask recorded its selected image as its parent. The image and mask pairs were 72/73, 74/75 and 76/77 in the scratch store. The managed files and parent receipts are in `upload-rgba-and-soft-mask`.

The browser verifier now runs the lab's image contract on each downloaded result. For Inpaint it checks the source at the workflow's 1 MP size, requires an edit inside the grown brush mask and compares every protected RGB pixel. The run stores the output before validating it so a failed edit remains available for inspection. The autonomous lab retains the source and brush alongside its result.

## Shots

Browser jobs 90, 92 and 94 applied the close-up preset to the same three redraws. The florist's headscarf and apron remain visible. The astronomer's face fills the frame beside the telescope eyepiece. The ferry passenger keeps her profile, red shoulder and the map at the edge of the image. The uploaded parents 82, 84 and 86 matched the redraws pixel for pixel. Artifacts 83, 85 and 87 matched the downloaded PNGs byte for byte. The three comparisons are in `shots-browser-native/comparison.jpg`.

Studio recorded all four sampling steps on each run. Sampling took 291.380, 243.478 and 233.642 seconds respectively. Total job times were 387.007, 313.225 and 296.224 seconds, with peaks of 1.40, 1.38 and 1.38 GiB reserved.

## Zooms

Browser jobs 96, 98 and 100 produced artifacts 89, 91 and 93 from parents 88, 90 and 92. Each submitted Zooms request and restored form contained the upstream close-up instruction. The Shots default uses the same instruction, seed, model and adapters. Each independently rendered Zooms result matched the corresponding Shots result at every RGB pixel. PNGs retained their separate job metadata.

The registered `zooms-alternate` case moves the camera far back and selects a wide-angle lens. In greenhouse job 102, the florist and flower table fill a small part of the far end of the aisle. The roof, floor and both rows of plants extend toward the viewer. The browser reopened artifact 95, restored the pull-back control, and retained the source and result comparison in `zooms-pullback-browser/greenhouse/readback.jpg`.

Observatory job 104 and ferry job 106 retained the telescope and map respectively. Both show more of the setting, but the pull-back is modest and the scene changes handedness. The lamp and eyepiece move to the opposite side of the astronomer. The passenger faces the other direction and the lighthouse moves from left to right. The three pull-backs took 696.551, 691.432 and 471.312 seconds at 1.32 GiB peak reserved. All three downloaded PNGs matched the managed artifacts, and the three uploaded parents matched the source redraws.

## Installing the Depth Map and Upscale inference code

The Windows Models screen opened an isolated store with a stale MoGe checkout and missing SeedVR2 code. Clicking Download on each row installed the pinned sources and changed both rows to installed. MoGe transferred 11,600,986 bytes and SeedVR2 transferred 4,864,981 bytes. Readback found the expected commit in each checkout, the MoGe model module and the SeedVR2 model configuration. The previous MoGe directory retained its local file. The screenshots and receipt for desktop instance `2ac77abd-a83b-4067-9d1c-fca2139aadd1` are in `artifacts/freefield/code-download/`.

## What's Next

Browser jobs 108, 110 and 112 used the dedicated Next Scene adapter and the preset asking the camera to pull back. The greenhouse result shows the full watering can, worktable and roof around the florist. The observatory result reveals the astronomer's shoes, the tripod and the rest of her desk. The ferry result keeps the red coat, folded map, shoulder bag and harbor. Its framing changes little and the passenger now faces the opposite direction. These are individual stills.

The browser opened artifacts 101, 103 and 105 and restored the selected instructions. The source pixels matched the three redraws and the saved output bytes matched the managed artifacts. All three jobs completed four steps with 1.32 GiB peak reserved. The run retained the comparisons in `whats-next-browser-native/`.

## Failures during the first Upscale, Z-Image and Styles runs

Upscale jobs 114, 118 and 122 used the original redraws at 2×. Jobs 116, 120 and 124 used the three verified cutouts at 4×. All six failed inside SeedVR2's tiled VAE encoder before producing an artifact. The standalone loader normally sets an optional logger on the codec. Studio now initializes it when constructing the same codec.

Z-Image jobs 125–127 failed loading the pinned Qwen encoder and produced zero artifacts. Its file contains 177 FP8 and 12 NVFP4 projection tags. Studio now decodes the packed projections using their original per-block and per-tensor scales before offloading the encoder. The full encoder loaded on the CPU, including the 1024 × 2560 key projection in layer 5.

Krea Styles job 128 completed prompt enhancement but failed during conditioning, with zero artifacts. Qwen3-VL looked up CUDA token IDs in the CPU embedding table before its language-model offload hook ran. The Studio loader now makes that table available during multimodal prompt encoding.

## Upscale and Z-Image after loader repairs

The next Upscale and Z-Image attempts reached denoising, then failed when a transformer block used CPU parameters with CUDA activations. Both models iterate their block lists directly. Diffusers now attaches an offload hook to each called block. The Freefield MOSS transformer uses the same calling pattern.

Upscale jobs 147, 149 and 151 produced 2048 × 2048 images from the three 1024 × 1024 redraws at 2×. The poppy petals, telescope fittings, map and harbor remain recognizable. The outputs have stronger color and finer edge contrast. All three differ from a Lanczos enlargement of the same input. Total job times were 36.343, 10.369 and 10.262 seconds. Peak reserved memory was 2.60 GiB or less. The comparisons are in `upscale-browser-native-121103/`.

Z-Image jobs 158–160 used the three original scene descriptions as text prompts. Each produced a new 1024 × 1024 image in eight steps. The florist ties orange poppies beside a blue watering can. The astronomer looks into a blue telescope beside a lit lamp. The ferry passenger holds an unfolded map in front of a sunlit harbor. The three jobs took 41.164, 11.990 and 13.477 seconds with 3.06 GiB peak reserved. The PNGs and restored request receipts are in `z-image-browser-native-121255/`.

## 4× transparent cutouts and Krea Styles

At 4×, SeedVR2 exceeded both the 5.8 and 8 GiB allocation limits while applying rotary embeddings to all attention heads together. Applying the same rotation to groups of heads gave identical values for all four query and key tensors in a focused comparison. Browser jobs 171, 173 and 175 then produced 4096 × 4096 RGBA cutouts. They took 68.988, 49.429 and 56.984 seconds with 7.69, 7.95 and 7.93 GiB peak reserved.

Every alpha pixel of artifacts 137, 139 and 141 matched the corresponding Lanczos-enlarged source matte. Viewed against gray, the ribbon ends among the poppies, the telescope fittings and the ferry passenger's hair and map retain their silhouettes. The originals and upscales appear side by side in `upscale-4x-matte-rotary/foreground-comparison.jpg`.

Krea Styles jobs 167–169 used the three scene descriptions, prompt enhancement and the vintage tarot adapter. Artifacts 133–135 show engraved outlines and printed shading on the florist with orange poppies, the astronomer with a star chart and blue telescope, and the ferry passenger with a red coat and map. Each is a text-to-image request. The runs took 275.679, 146.913 and 148.335 seconds and peaked at 3.19, 3.09 and 3.09 GiB reserved. The restored requests and three images are in `styles-browser-native-121544/`.

## Style Reference

The three browser requests used the same lighthouse prompt, seed 1, eight steps and disabled enhancement. Only the style reference changed. With the greenhouse reference, job 177 produced an orange-and-white tower among olive rocks under gray clouds. With the observatory, job 179 produced an ochre tower under deep blue clouds. With the ferry, job 181 produced a coral tower surrounded by turquoise water. All three show waves breaking against the cliff. The ferry result has a bright sky despite the requested storm.

The uploaded style references 142, 144 and 146 matched the redraws pixel for pixel. The PNGs matched artifacts 143, 145 and 147 byte for byte. All three used 3.81 GiB peak reserved. The comparison and restored requests are in `style-reference-browser-native/`. A separate loader check attached each of the nine Styles adapters to its 264 named projections and confirmed all hooks were removed after each selection.

## Draft MOSS Image

Jobs 182–184 used the pinned W4A8 encoder, MOSS SFT, ER-SDE sampler and 25 steps. With prompt rewriting disabled, each request used its scene description and no image parent. Artifact 148 shows the florist tying a ribbon around the poppies, with the watering can beside her. Artifact 149 shows the astronomer looking through a brass-mounted telescope, with a red lamp and chart on the desk. Artifact 150 shows the passenger studying an unfolded map while the island and shoreline pass behind the rail. The three 1024 × 1024 PNGs and restored requests are in `moss-image-browser-native/`.

The jobs took 222.490, 222.083 and 314.100 seconds at 3.85 GiB peak reserved. Each job reloaded the prompt encoder and image model. Loading accounted for 126.538, 97.397 and 193.654 seconds respectively.

With local prompt rewriting enabled, jobs 185, 186 and 188 still drew the florist tying poppies, the astronomer using her telescope and the passenger holding a map on deck. All three compositions changed. The florist's hands moved to the right, the astronomer moved to the left of the telescope and the passenger raised her map on the opposite side. The writer took 242.12, 349.37 and 454.09 seconds respectively. Each run completed 25 sampling steps, and all three PNGs matched their managed artifacts. The comparison is in `moss-image-caption-browser/`.

Browser job 187 passed an authored layout JSON through the prompt field with rewriting disabled. The three `abs_centralized` boxes specified a title across the top, an orange lighthouse at left and a blue ferry at right. Artifact 153 spells “TIDE TABLE” correctly and places both illustrations below it. On the 1024 × 1024 PNG, the black title ink spans x=109–916 and y=57–221. All 52,872 title pixels fell inside its box. All 34,163 sampled orange pixels in the left illustration and 125,644 blue pixels in the right illustration fell inside their respective boxes. The poster also has a thin vertical divider between the illustrations.

The browser decoded the full-size gallery image and restored the submitted JSON verbatim. The PNG has SHA-256 `01111f71c19a4ea4b5ff3a2a9030e570bfb3764b1e3d3edca1e1eef1a6571723`. Job 187 took 323.160 seconds at 3.85 GiB peak reserved. Its receipt and image are in `artifacts/freefield/results/moss-layout-browser/`. Trial `moss-image-layout-2bab24501bbc-r0` extends the frozen program to 161 cases and preserves the previous 160 trial hashes.

## Create Image

FLUX jobs 189–191 drew the three authored descriptions with seed 1, 15 steps and prompt expansion disabled. Artifact 155 places the florist and blue watering can at the potting table. Artifact 156 shows the astronomer at the eyepiece under the domed roof. In artifact 157 the passenger carries a map beside the ferry rail, with a lighthouse visible across the harbor. The jobs took 115.946, 27.004 and 30.362 seconds.

Enabling the workflow's local prompt upsampler produced artifacts 158–160 in jobs 192–194. The greenhouse contains more potted plants, the telescope points right across the open dome and the passenger holds her map across her coat and looks to the right. The three jobs took 704.650, 525.225 and 505.135 seconds. All six PNGs matched the corresponding managed files. The comparisons are in `create-image-browser-native/` and `create-image-caption-browser/`.

The browser cancelled a separate Create Image job, 201, after Studio reported it running at 6.25% progress. The workflow row displayed the cancelled status and the job ended with zero artifacts. Face Swap job 204 then completed on the same backend. The screenshot and receipt are in `artifacts/freefield/results/active-cancel-sampling/`. Job 198 was also cancelled, but its check did not establish whether sampling had started.

## Face Swap

Jobs 197, 204 and 209 used the next scene's redraw as the face donor. The three target/donor artifact pairs were 161/162, 165/166 and 170/171. The uploaded pixels matched both source files in request order. The saved results were artifacts 164, 169 and 174.

The MediaPipe oval covered 20,885 pixels on the florist, 7,564 on the astronomer and 3,938 on the passenger. Mean absolute RGB differences inside the ovals ranged from 15 to 71 per channel, compared with less than 2 outside each oval. The florist acquired her donor's dark bangs and eye, but the new features sit awkwardly over her profile. The astronomer's eye changed with little visible donor likeness. The passenger retained most of her original face and acquired a red mark under one eye. These three illustrated scenes show localized editing and weak identity transfer. The target, donor and result face crops are in `face-swap-browser-native/face-comparison.jpg`.

## Inpaint

Jobs 214, 217 and 220 used the instruction “a red scarf” with separate authored brush masks. The image/mask pairs 175/176, 179/180 and 182/183 matched the original redraw pixels and brush red channels. Artifacts 178, 181 and 184 preserved every RGB value outside the brush grown by eight pixels. The florist acquired a red scarf and a darker collar. Neither the astronomer nor the ferry passenger acquired a visible scarf. Inside the original brush, the mean absolute channel change was 45.3, 3.5 and 2.4 respectively on a 0–255 scale. `inpaint-browser-native/brush-comparison.jpg` shows each original crop, mask and result side by side.

After the interrupted session, Studio finished two queued collar checks. Artifact 208 again shows a red scarf on the florist. A brush following the neckline of the astronomer's mustard sweater still produced little visible change in artifact 213. Mean absolute differences inside that brush were 4.9 red, 3.7 green and 3.5 blue levels.

## Photodump

Browser jobs 243, 245 and 247 each returned four distinct 832 × 1248 portraits from one redraw. The browser opened all 12 at their saved dimensions and restored each job's controls. The four compositions show a rooftop at dusk, a station platform, a mirror selfie and a rain-lit street. The florist retains her apron and scarf in all four. The astronomer's mustard sweater changes to white in the mirror. The passenger retains her ponytail across the set, while her red coat and likeness vary. The comparison and individual receipts are in `photodump-memory-recovery/`.

These runs used the resident FLUX text encoder and completed 64 sampling steps per job. Total times were 240.2, 221.5 and 200.6 seconds. Studio reported 2.52 GiB peak reserved GPU memory on each run. The greenhouse pixels matched all four images from earlier job 222.

### FLUX encoder memory on the RTX 3080

Jobs 249, 251 and 253 repeated the same three Photodump requests with the encoder's 252 INT8 projections read from the pinned checkpoint one block at a time. These projections occupy 3.38 GiB. The browser opened all four results from each job, restored the controls and verified the source hash. All 12 decoded RGB images matched the resident-encoder results pixel for pixel.

| Scene | Peak backend working set, resident → streamed | Peak backend private bytes, resident → streamed | Four prompt encodes, resident → streamed | Whole job, resident → streamed |
| --- | ---: | ---: | ---: | ---: |
| Greenhouse | 13.59 → 8.39 GiB | 18.17 → 13.69 GiB | 7.2 → 21.3 s | 240.2 → 256.0 s |
| Observatory | 13.95 → 9.28 GiB | 18.46 → 13.68 GiB | 6.4 → 21.3 s | 221.5 → 322.0 s |
| Ferry | 13.61 → 10.16 GiB | 18.19 → 14.67 GiB | 4.3 → 31.7 s | 200.6 → 284.3 s |

The scratch monitor sampled the backend and Windows memory every half second during each job. Available physical RAM reached a minimum of 17.26 GiB in the three streamed jobs. PyTorch's peak reserved GPU memory ranged from 2.52 to 2.54 GiB. The streamed greenhouse job included a 4.6-second cold load. Sampling and VAE times also varied between runs, so the prompt-encode column isolates the most relevant time cost. The comparison is in `artifacts/freefield/results/photodump-encoder-comparison.json`.

## Catalogue runs with the streamed encoder

Each row gives the scratch browser job IDs in greenhouse, observatory and ferry order. The browser opened the full-size result and restored its request for every job. The three-scene receipts and comparisons are under `freefield-stills-20261120/<workflow>-browser-streamed/`.

| Workflow | Jobs | Observed result |
| --- | --- | --- |
| Moodboard | 257, 261, 265 | Rotating the same three style references produced three coastal lighthouses. The first stands on a rocky headland. The other two stand behind harbor buildings and have similar framing. Their mean absolute RGB difference was 8.3, 7.6 and 5.5 levels per channel. |
| Character (3 Photos) | 269, 273, 277 | Each request used the subject's Anima redraw, MOSS original and alternate view in that order. The three subjects appeared on a beach with their original hair and clothing. The astronomer kept her forward-reaching pose after the telescope disappeared. The passenger kept her map and bag. |
| AI Influencer | 278–280 | These text-only requests produced full-length photographic portraits. The florist holds poppies beside a watering can. The astronomer handles a small telescope beside a star chart. The passenger holds her map by a harbor railing. |
| Breakdown | 282, 284, 286 | All three sheets isolate recognizable parts against white. The second separates the telescope, mount, tripod, star chart and parts of the astronomer. The ferry sheet separates the ponytail, coat, map and bag. The small annotations are largely illegible. |
| Bullet Time Splash prerequisite | 288, 290, 292 | A suspended sheet of water wraps around each character. The poppies, telescope and folded map remain in their respective settings. |
| Bullet Time White prerequisite | 294, 296, 298 | Each character appears in a full-length airborne pose on white with a soft shadow. The passenger turns away from the camera and retains her shoulder bag. |
| Burning Sunset | 300, 302, 304 | Orange evening skies appear through the greenhouse roof, observatory dome and above the harbor. The three subjects keep their poses and props. |
| 1960s Café | 306, 308, 310 | The florist appears beside a chrome café counter with pendant lights. The astronomer stays at her telescope and the passenger stays on the ferry. Those two images show the faded film palette but miss the requested change of location. |
| Chameleon prerequisite | 312, 314, 316 | A white chameleon with red patches is distinct on the astronomer's head and against the passenger's raised map. On the florist the red and white patches merge into her headscarf and the animal is difficult to distinguish. |
| Character | 318, 320, 322 | All three single-reference portraits moved to a beach at sunset. Each retained the subject's clothing and props, including the astronomer's telescope and the passenger's map and shoulder bag. |
| Character Swap | 331, 334, 337 | With the donor portraits rotated in scene order, the florist acquired the astronomer's dark blue hair and the astronomer acquired the passenger's brown hair. The ferry passenger acquired the florist's red hair and headscarf. Each kept the first image's pose, clothing and surroundings. The face changes were subtler than the hair changes. |
| Cinema Studio | 338–340 | The wide shots show a florist trimming poppies in a sunlit greenhouse, an astronomer at an eyepiece against a star field and a passenger reading a map across from a lighthouse. Each came from its scene prompt at 1344 × 768 with seed 1 and 15 ER SDE steps. |
| Cinema Video prerequisite | 341–343 | The prerequisite form independently produced the three wide shots. With the same prompt, camera controls, size, sampler and seed, its output matched the corresponding Cinema Studio image pixel for pixel in all three scenes. |
| Cloud Surf prerequisite | 345, 347, 349 | Each subject balances barefoot on a board above sunset clouds. The apron, mustard sweater and red jacket distinguish the three. All three original backgrounds were replaced. |
| Color Grade | 351, 353, 355 | Shadows turned teal while skin and highlights warmed in all three images. The change is clearest on the observatory dome and the passenger's map. The flowers, instruments, railing and subjects stayed in place. |
| Comic Book | 357, 359, 361 | All three became single inked panels with halftone textures and a caption box in the upper left. The telescope, map and flowers remain recognizable. The generated caption lettering is largely illegible. |
| Commercial Faces | 363, 365, 367 | The sportswear preset produced tightly framed photographic portraits against a dark concrete background, with black athletic shirts and rim lighting. The headscarf and ponytail carry over, but likeness is weak across the illustration-to-photo conversion. |
| Edit | 369, 371, 373 | The instruction to replace the background with a beach worked in all three scenes. The florist keeps her worktable, the astronomer keeps her telescope and lamp, and the passenger keeps her raised map and bag. |
| Edit Text | 381, 383, 385 | The plain redraws have no visible “OPEN” sign. Their outputs retain the original compositions. Jobs 375, 377 and 379 below check the requested replacement against legible text. |
| Morph prerequisite | 393, 395, 397 | The Renaissance effect produced seated oil portraits with folded hands, dark period dress and a misty landscape. The faces and styling converge toward the Mona Lisa across the three subjects. Their original facial differences are difficult to recognize. |
| Roller Coaster prerequisite | 399, 401, 403 | All three subjects raise both hands from the front seat behind a padded restraint. The florist's apron, astronomer's sweater and passenger's jacket carry over. The first and third faces become photographic. |
| Volcano Ad prerequisite | 405, 407, 409 | Each setting became a black lava field with orange fountains and smoke. The florist's poppies, astronomer's telescope and passenger's map remain visible, with the volcanic light reflected on the subjects. |
| Fashion Factory | 412, 415, 418 | The full-length studio portraits keep the florist's apron, astronomer's sweater and passenger's jacket. Although the two uploaded parents matched the expected subjects and order, a second portrait in the garment slot did not visibly transfer its outfit. |
| Outfit Swap | 421, 424, 427 | With the same rotated second portraits, the astronomer's top turned pink and the passenger's top turned pale blue. The florist kept her green apron. None of the three reproduced the donor's complete outfit. |
| Try On | 430, 433, 436 | Two full-person portraits produced little garment transfer. The green apron, mustard sweater and red jacket remained identifiable in their original scenes. |
| 3D Figure | 438, 440, 442 | All three subjects appear inside hanging blister packs. Their poses and props remain recognizable as miniature scenes. The telescope figure has a gloss highlight on its sleeve and the ferry pack has molded recesses around the figure's boots. |
| Fridge Ad | 444, 446, 448 | The three subjects are framed against chilled drink shelves and glass with condensation. The florist's hands remain in their original pose after the poppies disappear. The astronomer keeps her telescope, and the passenger keeps her map. |
| Game Styles | 489, 491, 493 | The cel-shaded action preset preserves the florist at her worktable, gives the astronomer a fitted costume and reframes the passenger from behind. The telescope and map disappear. |
| Giallo | 495, 497, 499 | The scenes darken with grain, deep shadows and red or blue accent lighting. The astronomer and telescope remain at the chart table. A yellow-gloved hand appears at the ferry railing. |
| Giant Product | 501, 503, 505 | Each character towers over pedestrians and cars in a city plaza at sunset. The giant telescope and folded map retain the original subjects' gestures. |
| Glitter Sticker | 507, 509, 511 | Each subject has a die-cut outline on white and a multicolored foil texture. The foil follows distinct objects, including the flowers, telescope barrel and map. |
| Graffiti Ad | 513, 515, 517 | Each image appears painted on a brick wall with visible mortar, overspray and drips. The first two retain most of their scene. The passenger and map are isolated against blue paint. |
| Headshot | 519, 521, 523 | All three became photographic head-and-shoulders portraits in dark jackets and white shirts on gray. The florist keeps her headscarf and the ferry subject keeps a ponytail. The latter two faces look similar. |
| Image Effects | 525, 527, 529 | The digital glitch preset displaces horizontal bands across all three originals and splits color channels at their edges. The flowers, telescope and map remain identifiable through the distortion. |
| J-Magazine | 531, 533, 535 | Each image became a magazine cover. Bright headlines and smaller colored boxes frame the original subjects, with the telescope and map still visible. Some of the Japanese-style lettering is malformed. |
| J-Poster | 537, 539, 541 | All three posters use a red sunburst, black vertical lettering and a distressed paper border. The flowers, telescope and raised map anchor the original poses. |
| Japanese Show | 543, 545, 547 | Each subject appears across a four-panel television layout with caption bars and a numbered or colored overlay. The panels repeat nearly the same pose in each scene. |
| Macro Product | 549, 551, 553 | Three close-ups isolate the florist's apron fabric, the astronomer's chart cover and the passenger's bag clasps. Surface texture and seams are visible. |
| Macro Scene | 555, 557, 559 | Water droplets and mist cover a dark setting in all three results. The florist and astronomer remain in frame with their tools. The ferry crop concentrates on the passenger's bag and jacket. |
| Mascot | 561, 563, 565 | All three subjects appear on a stadium pitch. The florist and astronomer hold lion mascots. The passenger still holds her map, with no mascot visible. |
| Meme | 566–568 | Each photographic scene has the requested legible caption, “WHEN THE TESTS” at the top and “PASS FIRST TRY” at the bottom. The three scenes show flower arranging, a telescope and the ferry passenger reading a map. |
| Micro Beasts | 570, 572, 574 | Small gray kittens perch on the subjects' heads, shoulders and arms, as well as on the telescope and map. All three locations and poses remain recognizable. |
| Mural | 576, 578, 580 | Each scene became a weathered wall painting beside pedestrians. Cracked paint and exposed masonry interrupt the subjects, and their scale against the street is clear. |
| Outfit Vending | 582, 584, 586 | Illuminated vending-machine compartments display clothing from each scene. The florist's display also holds flowers and a bag. The ferry display repeats the red shirt, dark bag and folded map. |
| Packshot | 588, 590, 592 | Each subject appears on a dark studio background with a soft floor shadow. The flowers, telescope and map remain, but the florist and passenger end abruptly at the hips. |
| Paint App | 594, 596, 598 | A blue title bar and narrow tool palette frame each grainy drawing. The greenhouse retains its interior, while the astronomer and passenger appear against white. |
| Pixel Game | 600, 602, 604 | All three scenes use blocky pixel shading and an interface strip at the top. Inventory icons are visible above the telescope and harbor scenes. |
| Plushie | 606, 608, 610 | Each subject became a seated fabric doll on a bed. The florist keeps her scarf, green apron and orange flowers. The other dolls retain the subjects' hair and clothing colors. |
| Poster | 612, 614, 616 | All three have a legible black “NOIR” heading above the original illustration and a white border. The florist layout puts smaller copy beside the subject. The smaller generated lettering is unreliable. |
| Product Shot | 618, 620, 622 | Each illustrated subject sits on a white marble display plinth against a light studio background. The framing cuts off the lower bodies. The florist's flowers, the telescope and the passenger's bag remain recognizable. |
| Renaissance | 624, 626, 628 | All three compositions became dark, warm-toned paintings in ornate gold frames. The flowers, telescope, raised map and the subjects' original positions remain visible. |
| Render 3D | 630, 632, 634 | All three become softly lit 3D cartoon characters with rounded faces and modeled fabric. The observatory retains its setting, while the florist and passenger move to simple gradient backgrounds. |
| Sketch to Real | 636, 638, 640 | Converting the redraws introduces photographic textures in the flowers, telescope and water. The observatory keeps its original composition. The florist and passenger retain some stylized facial proportions. |
| Skin Enhancer | 642, 644, 646 | Side-by-side face crops show subtle changes to shading. Facial features, hair, poses and settings remain recognizable. The mean absolute RGB difference within the three 350 px square crops was 7.00, 6.52 and 6.15 on a 0–255 scale. |
| Style Snap | 648, 650, 652 | The astronomer and passenger appear in wider, full-length views with new shoes. The florist holds a sneaker but keeps her apron and waist-up framing. The complete outfit change is weak in these scenes. |
| UGC Shot | 654, 656, 658 | A photographic hand holds each illustrated subject like a small cutout in a kitchen. The subjects keep their apron, telescope and map respectively. These inputs exercise the holding gesture and background replacement. |
| Victory Card | 660, 662, 664 | Each result shows a queen of hearts on green felt beside a stack of chips. The florist retains her headscarf and apron. The other two portraits face forward, with a looser likeness to their source profiles. |

For Moodboard and Character (3 Photos), all 18 managed parent images matched the expected pixels and slot order. The nine output PNGs from those two workflows and AI Influencer matched the files served by Studio. Both Bullet Time stages restored the upstream fixed seed `563228241303057`.

### Historical worker measurements

The owner used an instrumented scratch server for these runs. The following numbers describe that server. The records contain no Git identity for its loaded implementation.

Chameleon jobs 312, 314 and 316 ran serially on two threads from the default executor in a fresh scratch backend. Its working set after generation reached 8.336, 9.216 and 9.230 GiB. Garbage collection at the end of job 314 did not change its working set to four decimal places. Releasing PyTorch's pinned host cache returned 0.141 GiB. The next three Character jobs used two threads, including one new inference thread, and finished at 9.219, 10.098 and 10.170 GiB.

Jobs 324, 326 and 328 replayed the Chameleon requests in a fresh backend using one thread for generation and post-generation tagging. All three decoded images matched their respective earlier outputs pixel for pixel. The working sets after generation were 8.335, 8.339 and 8.339 GiB. The reductions for the second and third jobs were 0.877 and 0.891 GiB. These measurements use half-second system sampling plus a process reading immediately after each job's generation. They establish the effect of thread reuse for these requests. The individual native allocations responsible were not identified.

The production queue then ran both cinema workflows on one thread in a fresh backend. The six jobs finished generation at 8.318–8.325 GiB working set, including the first cold load. PNG encoding continued on the shared executor.

A longer run covered 33 generation jobs from 375 through 448, including single references, paired references and video inputs. The same worker handled all 33. Its post-generation working set ranged from 8.340 to 8.384 GiB. Across the half-second samples, Windows had at least 24.369 GiB of available physical memory and 54.088 GiB of commit headroom.

The final uninterrupted scratch backend handled the garment checks and the remaining catalogue cases through Victory Card job 664. Across 12,391 samples its peak working set was 8.451 GiB and its peak private allocation was 14.913 GiB. Windows retained at least 18.229 GiB of available physical RAM and 47.183 GiB of commit headroom. The half-second samples are in `artifacts/freefield/results/clothing-memory.csv`.

### Edit Text with a legible target

Each 1024 × 1024 redraw received the same dark, cream-bordered sign at pixel bounds (225, 805) to (799, 970), with “OPEN” in 107 px Arial Bold. Browser jobs 375, 377 and 379 replaced the lettering with a legible “CLOSED” in all three scenes. The same color, border and position remained visible after the edit. The model also changed pixels outside the sign. Mean absolute change there ranged from 3.65 to 5.97 levels per RGB channel on the 0–255 scale. The `edit-text-printed-sign` case stores the source and parent digest alongside each output.

### Mixed Media prerequisite

The browser uploaded the three walking clips from `panorama-women-walking-20261120`, selected the Anime still stage, opened the result and restored its video parent. All 124 decoded frames of each managed upload matched the corresponding H3 source. The benchmark also verified the original file digest, submitted motion prompt, seed and redraw parent.

| Scene | H3 job / Anima parent | Uploaded clip / still job | Source SHA-256 | First-frame readback |
| --- | --- | --- | --- | --- |
| Platform | 43 / 24 | 375 / 387 | `40114dc42260f3c8fb5fcbc193d9503595803cfc2be924d48ec84baa02645d4f` | The woman in the mustard coat keeps her stride beside the bench. The redrawn profile has a visible eye and sharper contours. |
| Promenade | 44 / 25 | 377 / 389 | `35053f1b3e0c7dd1864278b65c051e6e582804749aa2ea9eaf5f2b56bb4f1675` | The woman in teal keeps her forward step, long braid and position against the waterfront railing. |
| Arcade | 45 / 26 | 379 / 391 | `637a64613f262a8322e877b7a5396761488650579b54197c78be1d0ea5411759` | The side view retains the brown boots, hanging bag and green shutter, with cleaner lines in the clothing and pavement. |

### Isolated garment references

Studio Create Image jobs 449–451 generated three front-facing product photos on white. Each used an agent-authored prompt, seed 1 and disabled prompt expansion. The greenhouse scene received a cyan striped polo with a navy collar, the observatory scene a red and black checked flannel shirt, and the ferry scene a yellow rain jacket with a navy zipper and cuffs. The three source jobs, prompts, output files and hashes are in `garment-product-photos/<scene>/`. Fashion Factory, Outfit Shot and Try On bind the corresponding file as `<scene>-garment.png` beside the three redraws. A missing garment leaves its scene pending. Outfit Swap retains the portrait of the person wearing the donor outfit.

Fashion Factory jobs 454, 457 and 460 put all three garments on the subjects in full-length studio portraits. The polo stripes, flannel checks and rain jacket zipper are visible. Try On jobs 463, 466 and 469 put the same garments on the original subjects while retaining the greenhouse, telescope and harbor. The florist's headscarf, astronomer's pose and passenger's bag remain recognizable. The browser reopened each image, restored its two input IDs and recorded the submitted source hashes.

Outfit Shot jobs 472, 475 and 478 produced studio crops showing the individual garments. The florist wears her polo over pale long sleeves, and the close crop of the flannel cuts off most of the astronomer's face. Jobs 481, 484 and 487 replayed all three through the manifest-bound browser check. The three garment input hashes matched the Create Image files and the output pixels matched the corresponding earlier job in all three scenes.
