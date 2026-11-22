# Panorama video and animation

Studio saves a timeline in each scene revision. The playhead, clip offsets and key positions use timeline frames. A decoder selects color and depth at the corresponding presentation time. Frame, 180° and 360° exports evaluate the same pose as a camera capture and stream one frame at a time to the encoder. A render job retains its resolved revision so it can be retried after an interruption.

## Pinned capability checklist

The source is Panorama Stickers at `6db991a7ef077170ce51a2f32e29737678285183`. The inventory records each node, example workflow, capability and acceptance condition. [Inventory](../lab/inventory.json)

| Capability | Owner and evidence |
| --- | --- |
| `paste-to-erp`, `frame-cutout`, `sticker-state-return` | The still stage records projection, capture, alignment and legacy reference comparisons. [Still round trip](panorama-still.md) |
| `erp-outpaint`, `paint-mask`, `seam-prep` | The still stage records the native Qwen outpaint and seam workflows, wrap checks, mask painting and known quality limits. [Still generation](panorama-still.md) |
| `scene-chaining`, `legacy-nodes` | The still stage owns linked overrides and version 1 imports. The timeline stage imports version 2 animation lanes and clip placement. [Still compatibility](panorama-still.md) |
| `world-reshoot`, `world-mesh-splat` | The World stage owns still reconstruction, translated views, mesh and splat rendering. The timeline extends it with temporal depth, MoGe video, animated glTF and World tracks. [World scenes](panorama-world.md) |
| `video-background`, `keyframes-video`, `erp-180` | The timeline editor accepts video backgrounds, Sky stickers and World planes. Playback, saved playhead and all three video projections share the scene renderer. [Host check](../../tools/verify_panorama_timeline.mjs) |
| `preview` | The browser and Windows app displayed the walking clips in the editor. Seeking in the detached window updated the editor on both hosts. |
| `h3-crossview` | The timeline stage feeds source video and audio and the MoGe camera guide to H3 with the dedicated CrossView-Warp LoRA. The production check uses the installed DaSiWa H3 Hybrid V2 INT8 base. |
| `ltx-360vr` | The original text-to-video workflow is pending by decision. Its saved loaders select the 22B checkpoint, Gemma encoder, distilled adapter, spatial upscaler and 360VR adapter for three stages. |

The six upstream node IDs are PanoramaStudio, PanoramaStickers, PanoramaCutout, PanoramaPreview, PanoramaPreviewNode and PanoramaSeamPrep. Their Studio counterparts are the scene editor, Sky placement, camera capture, look-around preview and seam preparation. The four Qwen example graphs belong to the still and World records. The other two examples are `pika-h3-flex-moge3-crossview.json` and `LTX-2.3_360vr_distilled_3stage.json`.

## Verification with genuine footage

The following records identify the original generation and editor runs. The round gate checks the [archived measurements](#archived-measurements-at-614de4a). Review of a new candidate also uses the [live editor checks](#live-editor-checks-on-the-reviewed-commit).

The earlier browser and desktop runs used a clock pattern. Their playback, export, reconstruction and recovery results have been withdrawn. The earlier six strip-size trials used camera motion over still illustrations. Their output comparisons have also been withdrawn.

The subsequent paper-boat run also used the wrong subject. Its tests and exports provide no acceptance evidence for this task. The required sources are full-body walking clips on a railway platform, seaside promenade and covered market arcade. [Scene definitions](../lab/video-character-scenes.json)

Run `panorama-women-walking-20261120` generated each woman with MOSS Base at 1024 × 1024 and 50 steps. The Anima jobs used the corresponding MOSS artifact, 30 steps, strength 0.6 and the artist tag `@wagashi \(dagashiya\)`. The artifact IDs below belong to the isolated Studio run.

| Scene | MOSS job / artifact | Anima i2i job / artifact |
| --- | --- | --- |
| Platform | 23 / 21 | 28 / 24 |
| Promenade | 24 / 22 | 29 / 25 |
| Arcade | 25 / 23 | 30 / 26 |

Every accepted video must identify its redraw as its parent and show the woman's walking motion. The run's `jobs.json` and the embedded Studio metadata bind each clip to its source. Missing lineage or missing motion is a P0 defect.

| H3 output | SHA-256 of the original MP4 | Motion observed at eight-frame intervals |
| --- | --- | --- |
| Platform, job 43, artifact 27 from 24 | `40114dc42260f3c8fb5fcbc193d9503595803cfc2be924d48ec84baa02645d4f` | Both white shoes remain visible as the forward leg changes, the rear heel lifts and the platform benches move behind the yellow coat. [Original clip](../../backend/tests/fixtures/walking-platform.mp4) |
| Promenade, job 44, artifact 28 from 25 | `35053f1b3e0c7dd1864278b65c051e6e582804749aa2ea9eaf5f2b56bb4f1675` | The woman approaches the camera. Her dark shoes exchange the leading position and the auburn braid swings to either side. |
| Arcade, job 45, artifact 29 from 26 | `637a64613f262a8322e877b7a5396761488650579b54197c78be1d0ea5411759` | The boots alternate between a planted heel and a lifted toe as the woman walks left past the green shutters. Her tote swings with her stride. |

All three original MP4s have 124 frames at 640 × 640 and 24 fps, with AAC audio. The timeline trim regression uses the original platform file. It checks sample correlation against the source after a three-frame trim and one-frame delay at 8 fps, along with silence before the clip and the image at each output frame.

The lab rendered each walking clip as a Sky sticker across the 360° join at 1280 × 640. All six trials passed the frame count, frame rate and per-frame seam checks. For each woman, FFmpeg decoded 124 distinct frames, and all 124 frame hashes matched between the 16-row and 64-row variants. The subject was a sticker in these silent renders. Audio was checked separately on a video background.

### Studio app checks

The browser opened the platform clip as a background and a Sky sticker. The camera had rotation keys at frames 0 and 123. Reopening the saved scene restored frame 7. Seeking to frame 3 in the detached preview updated the editor and displayed a camera image. Browser jobs 48–50 played in their own job rows. FFprobe counted 124 video frames at 24 fps and 244 AAC packets per file. Frame and 360° exports were 1280 × 640. The 180° export was 640 × 640.

During concurrent depth reconstruction, browser playback from frame 7 through frame 123 took 6.43 seconds for 4.83 seconds of timeline time. The editor displayed frames 7, 8 and 123 in that run. Interactive playback skipped most of the source motion under this load.

Cancelling browser job 51 left it with zero artifacts. Job 53 was rendering the same scene when its launcher's standard input closed. After restart, Studio reported the job as interrupted with zero artifacts. Clicking its retry button produced job 54 with the identical saved request. The browser played job 54's sole output.

The Windows app reconstructed the promenade clip with MoGe in job 14. The saved scene contained all 124 depth surfaces with presentation times matching the source to within 10 microseconds and a playhead at frame 7. The app played World render job 15. FFprobe counted 124 frames at 640 × 640 and 24 fps.

Windows jobs 18–20 played the arcade clip in Frame, 180° and 360° at the same dimensions and duration as the browser exports. The detached window sought to frame 3. During editor playback from frame 7, the playhead displayed 7, 8, 82 and 123 in 5.46 seconds. The projection checks on both hosts placed the same square video in the background and sticker slots. This duplicates the subject and only exercises placement, timing and encoding.

### Comparison with the upstream CrossView example

The upstream example wires MoGe geometry into the World slot and leaves the background and sticker slots empty. Its camera changes both position and rotation at frames 0, 73 and 140. The original video and audio travel separately to H3. The magenta pixels in the camera guide mark areas the new camera can see that the source failed to cover. The generation stage supplies those areas. [Pinned graph](https://github.com/nomadoor/ComfyUI-Panorama-Stickers/blob/6db991a7ef077170ce51a2f32e29737678285183/example_workflows/pika-h3-flex-moge3-crossview.json)

The archived comparison uses the same promenade clip, the same MoGe surfaces and the exact first two camera keys on both sides. The desktop app imported the graph's saved camera and captured frames 0 and 73. The reference column uses the pinned project's standalone mesh renderer. Both views use the graph's magenta background, 0.5 megapixels and eight-pixel rounding. The corrected importer produces 968 × 544. At those dimensions the two renderers disagreed on coverage at zero pixels in frame 0 and two pixels in frame 73. The source clip ends at frame 123. The depth surfaces used Studio's resolution level 1, while the example requests level 9. This comparison verifies two camera guides with shared geometry.

The review archive includes the two camera positions side by side in `crossview-renderer-comparison.jpg`.

### Generated CrossView video

Windows job 31 generated a new view from the promenade walking clip. On the saved World render, selecting the original video submitted the guide's 124 frames at 24 fps. Studio aligned the 968 × 544 guide to H3's 960 × 544 grid. The input and output frame counts matched. FFprobe counted 124 video frames and reported a 5.167-second stereo AAC track. Hashing each decoded frame found 124 distinct images. The desktop app played the result from job 31's own row.

The woman's auburn hair, teal jacket and light trousers follow the sloping walkway into the close shot and recede with the camera. At frame 36 the guide and output both crop the top of her head. Over the 124 guide frames, magenta holes averaged 87.8% of the image. H3 filled them with sky, buildings and a large overhead structure. Those surroundings are inferred from the visible scene. Inspecting every eighth frame showed the jacket and unobserved structure carrying through the camera turn.

The result is desktop artifact 29, SHA-256 `e47f879ae2477cb32550688c97b21ecdd1fea03debeaba4731f87722dc5bbd98`. Its parents are original upload 27 and World guide 25. FFmpeg's compressed video and audio stream hashes matched the genuine promenade H3 output across upload. Studio recorded seed 1234, CrossView-Warp strength 0.8, 871.8 seconds total and 6.72 GiB peak reserved GPU memory. A separate explicit 141-frame memory check also finished at the same dimensions. [Memory measurements](../../.wiki/h3-low-vram.md)

## Generation inputs

The pinned LTX workflow connects `EmptyLTXVLatentVideo` and `LTXVEmptyLatentAudio` to the first sampler, with text conditioning. It has no input for an Anima redraw. A run of that graph cannot establish the required female-character i2i lineage. Adding an image condition would change the original workflow.

The user selected keeping the original LTX workflow pending. Its original conditioning stays assigned in the checklist and video acceptance remains open.

The LTX graph sets 121 frames at 24 fps and starts at 512 × 256. Two successive 2× latent upscales reach 2048 × 1024. All three Euler stages use seed 12345. The distilled and 360VR adapter strengths are 0.5 and 0.6. Audio latents pass through the stages alongside video. The loader selects `ltx-2.3-22b-dev-fp8.safetensors`. An older 19B filename survives in the graph's download suggestions. The 360VR adapter has SHA256 `2bb6650077b0cae497ecf87b86c2f095629f2782ea1b86bf4256142db3162a83`. An unauthenticated file request returned HTTP 401. [Adapter version](https://civitai.com/models/2327337?modelVersionId=2816797)

The H3 graph uses the pruned INT8 ConvRot Ref2VA transformer, Pika H3 Flex at strength 1, CrossView-Warp at 0.8 and the Qwen3-VL 32B NVFP4 AWQ encoder. It passes the source video and audio into Ref2VA and the MoGe-resampled view into the guide at frame zero. The six-second control caps the source load at 141 frames. Node 146 measures the rendered guide and connects its width, height and batch length to the generation node. The 124-frame promenade guide therefore requests a 124-frame reshoot. LCM uses seed 1234 and six transitions through the graph's explicit sigma schedule. Studio's CrossView pipeline encodes the original video and audio as a Ref2VA reference and inserts the World guide at the target positions starting at frame zero. The installed DaSiWa H3 uses its FL2VA turbo adapter and native six-step Euler sampler with video shift 8 and audio shift 4.

The walking clips and native CrossView run use the H3 installation in `models/diffusion_models/minimax-h3`. It contains the DaSiWa Hybrid V2 INT8 checkpoint, FL2VA turbo adapter, Qwen3-VL INT8 ConvRot encoder and both VAEs. The dedicated CrossView-Warp adapter is installed in the sibling `minimax-h3-crossview` directory.

Cseti's adapter at revision `94dc2a07c5a3f7e10b7c1d053cc700762d15c35d` occupies 596,452,584 bytes. Its SHA-256 is `aab492964261f6611ced672c70866ce9d64bab66fbd28fd39d26bcd09c852f91`. All 200 LoRA down/up pairs match the installed base layers by name and dimensions. [Cseti's model card](https://huggingface.co/Cseti/MiniMax-H3_Ref2VA-LoRA-CrossView-Warp_v1)

## Live editor checks on the reviewed commit

After the last commit, the execution owner runs both registered flows in order, first `panorama-timeline-browser` and then `panorama-timeline-desktop`. Each starts its own backend and opens the production editor with the original walking footage. The browser check saves and reopens the timeline, plays its exports, cancels a job and retries an interrupted job after restarting the backend. The Windows check also reconstructs the promenade depth sequence and generates a new CrossView video from the camera guide and the original picture and sound.

For host execution, `WIKI_VERIFICATION_HEAD` is the full commit being reviewed and `WIKI_VERIFICATION_ARTIFACTS` points to the absolute destination `results/panorama-timeline/<commit>` under the owner's artifact root. Each editor writes its own receipt there.

The round gate reads both receipts from that commit's directory and checks the served build revision, API responses and registered editor assertions. The gate prints each validated receipt's SHA-256 and observation counts. A missing, duplicate or stale receipt fails the round. A mounted `WIKI_VERIFICATION_ARTIFACTS` root supplies both the archive and the per-commit results. With no mount, a linked checkout can read the main worktree's `artifacts/review` directory. The same checks can be run separately with `python -m pytest -q tests/acceptance/test_panorama_timeline_hosts.py`.

## Archived measurements at 614de4a

The browser and Windows editor flows load a production build from the requested commit, read its revision from the served page and hash the JavaScript the page loaded. Each flow checks the backend process, its listening port and its scratch data directory. The receipts retain the API methods, routes and statuses, the saved scene and job IDs, the frame counts decoded from the resulting files and the actions that played them. The native identity also includes the executable digest. [Registered flows](../../verification.json)

On Windows 11 build 26200 with Python 3.12.14, Chromium reopened the platform timeline at frame 7. It displayed frames 7, 8, 77 and 123 in 4.92 seconds. Its detached preview sought to frame 3. Browser jobs 3–5 produced the three projections with 124 frames each at 24 fps and stereo AAC. Cancelled job 6 and interrupted job 7 had zero artifacts. A different backend process reopened the same scratch store, and the browser retried job 7's exact request as job 8 and played the result.

WebView2 reopened the arcade scene and played all three exports. Playback displayed frames 7, 8, 53, 86 and 123 in 5.04 seconds. The desktop app also reconstructed all 124 timestamped promenade depth surfaces, rendered the pinned moving camera in job 9, and submitted that guide with the original walking footage and soundtrack in job 11. The result played for 5.167 seconds at 960 × 544 with 124 frames at 24 fps and stereo AAC. In the close view at frame 36 the camera cuts off the top of the woman's head in both the guide and the output. The buildings outside the visible guide are generated.

Both executions measured `614de4aa44668090d506aefb8865b83a3ef882c7` and loaded JavaScript with SHA-256 `3e8c88a2013baba9fa7b9220d70447ac28d178d17f5a826c94c6090f2a0a2e14`. The native executable had SHA-256 `42c8a44b5f5d968f275384fe1703af793dbab00bfaa824a603b2e869a34167b2`. The browser recorded 82 API responses and the native flow recorded 71. Both closed their owned processes after checking the results.

The lab replayed the original six strip-size trials on this build with the exact same three walking videos. All six passed. Each output contained 124 distinct decoded frames, and the 16-row and 64-row renders matched frame for frame for every subject. The lab report includes both editor receipts. The earlier report at `e1762fb` describes the original run.

The round command checks the archive against the candidate commit and runs the focused timeline tests. It checks source ancestry, application code, host drivers, dependencies, fixtures, lab controls and flow registration. It applies the candidate's assertions to both original owner receipts, verifies the generated CrossView MP4 against the native receipt, and decodes the six archived seam renders to compare all 744 frames with the recorded digests. [Round selection](../../tools/verify_round.py) · [Packet checks](../../tools/verify_timeline_packet.py)

The historical `panorama-timeline-r1-20261120` archive has SHA-256 `4aa0afeed84bb087c982e401de7af6c89a4e26b9be50e815600bae48d7b318ab`.

The historical archive is `results/panorama-timeline/panorama-timeline-r1-20261120/panorama-timeline-r1-20261120.zip` under the local `artifacts/review` directory or the mounted `WIKI_VERIFICATION_ARTIFACTS` root. Its 17 files include both editor receipts, the current and historical lab records, the frozen trial settings, frame digests, six seam renders, two CrossView videos and three visual comparisons. Job 11's video is `review-round1-crossview.mp4`, SHA-256 `ad8e2ed83932c4080422b734f2a1818b15eff634688bd1053362d9afe41e1cd2`. The separate historical job 31 video is `promenade-crossview.mp4`. The original platform clip and its provenance remain test inputs for decoding, trim and sound alignment.

## H3 loading on the Freefield branch

Run `timeline-freefield-36eaf6a` measured `36eaf6a4181270b6ed329cfaf936012a5f258eb1` on the RTX 3080 10 GB. The unpinned H3 transformer reads each block's INT8 projections when its forward runs. The video VAE reads its three checkpoint shards one tensor at a time and preserves the encoder and normalization layers' original precision.

| Windows process measurement | Original loader | Revised loader |
| --- | ---: | ---: |
| Private memory added while filling the transformer | 19.57 GiB | 1.51 GiB |
| Private memory after preparing the H3 engine | 40.22 GiB | 13.10 GiB |
| Resident memory added by loading the video VAE alone | 13.55 GiB | 5.20 GiB |
| Private memory added by loading the video VAE alone | 16.86 GiB | 7.81 GiB |

The transformer measurements used the same agent-generated CrossView source and guide. The VAE measurements used one fresh process per loader, the same pinned shards and four CPU threads. The two loads took 55.45 s and 6.53 s in that order. File-cache state was uncontrolled. All 704 parameters and buffers matched in shape, dtype and SHA-256. CrossView preparation also completed with unrestricted process residency, leaving at least 18.28 GiB of free physical RAM and 46.14 GiB of Windows commit headroom.

The two desktop runs used the same 12 GiB Windows working-set ceiling on the isolated Studio backend, a 0.72 CUDA allocator fraction and `STUDIO_H3_PIN_ARENA=0`. A one-second sampler stopped the original run at 9.86 GiB of remaining commit when sampling began. The revised run completed, with minimum physical and commit headroom of 17.16 GiB and 38.96 GiB. Studio recorded 1,046.11 s for job 11 and 6.72 GiB peak reserved VRAM.

The desktop app reopened and played the 960 × 544 promenade render. The source file hash, decoded camera guide, prompt and seed 1234 matched the archived native run. All 124 decoded RGB frames and all decoded stereo PCM samples matched. The new MP4 has SHA-256 `f638294a2d7decab986923da279a6cd516e106dbc3db36cda85a537da3d3cc44`. Its container bytes differ from the historical file. The comparison sheet shows the woman in teal moving from a tilted side view to a frontal view. Chromium also verified cancellation, restart, identical-request retry and detached playback. For each of the three walking sources, the two strip settings produced the same 124 distinct frames.

Historical archive SHA-256 `cc85d0ad00b6f61e734277a737489ced41253fc4d79dab40e43d2db14c65273e`.

## Candidate host measurements

Commit `0b535b7ace8a117236f336e66c00ce37f85577e3` ran the browser and native editor on Windows 11 build 26200 with Python 3.12.14 and the 10 GiB RTX 3080. The browser recorded 86 successful API responses and the native app recorded 69. The native check waits for the original video upload and verifies its dimensions before it evaluates the CrossView submission. Two earlier attempts exhausted the default 60-second response wait while the upload was still running.

Desktop job 11 used the same promenade footage, MoGe camera guide pixels, seed and models as the earlier owner. Its 960 × 544 video played in the app. The teal-clad woman walks toward the camera as the view turns from a tilted side angle to a frontal shot. All 124 decoded RGB frames and the stereo PCM matched the reference. The new MP4 SHA-256 is `e203c73c67a82bc1cd8d135e81ed5dad45a99070b8a860fb2d15948eb537135b`. The guide and output containers had different bytes from the historical files.

The isolated backend had a 16 GiB working-set ceiling during preparation and a 12 GiB ceiling for CrossView. The 10 GiB system reserve stayed active. Across 2,811 samples the minimum free physical memory was 15.09 GiB and the minimum commit headroom was 34.38 GiB. The job took 1,557.63 seconds and peaked at 6.72 GiB reserved VRAM. The 704-weight comparison and before-and-after loader memory figures above remain measurements from the earlier owner. In this run, both strip settings produced the same 124 distinct frames for each of the three original walking clips.

Review archive SHA-256 `94a5346d3a184beb73c97e4781e8ef985244fb181a007db913d9d69922c6c332`.

From the repository root, `python tools/verify_timeline_packet.py HEAD` verifies `results/panorama-timeline/timeline-freefield-0b535b7/timeline-freefield-0b535b7.zip` under `artifacts/review` or the mounted verification artifact root. A linked checkout can use the main worktree's copy. Use `--packet <archive>` for an explicit local copy.
