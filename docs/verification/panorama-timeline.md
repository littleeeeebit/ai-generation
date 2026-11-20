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
| `h3-crossview` | Generation remains open. The graph requires source video and audio, MoGe warp guidance, the original Ref2VA checkpoint, Flex and CrossView adapters and the two VAEs. |
| `ltx-360vr` | Generation remains open. The saved loader widgets select the 22B checkpoint, Gemma encoder, distilled adapter, spatial upscaler and 360VR adapter across three stages. |

The six upstream node IDs are PanoramaStudio, PanoramaStickers, PanoramaCutout, PanoramaPreview, PanoramaPreviewNode and PanoramaSeamPrep. Their Studio counterparts are the scene editor, Sky placement, camera capture, look-around preview and seam preparation. The four Qwen example graphs belong to the still and World records. The other two examples are `pika-h3-flex-moge3-crossview.json` and `LTX-2.3_360vr_distilled_3stage.json`.

## Verification with genuine footage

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

The lab rendered each walking clip as a Sky sticker across the 360° join at 1280 × 640. All six trials passed the frame count, frame rate and per-frame seam checks. For each woman, FFmpeg decoded 124 distinct frames, and all 124 frame hashes matched between the 16-row and 64-row variants. The subject was a sticker in these silent renders. Audio was checked separately on a video background. [Lab results](../lab/results/panorama-women-walking-20261120.json)

### Studio app checks

The browser opened the platform clip as a background and a Sky sticker. The camera had rotation keys at frames 0 and 123. Reopening the saved scene restored frame 7. Seeking to frame 3 in the detached preview updated the editor and displayed a camera image. Browser jobs 48–50 played in their own job rows. FFprobe counted 124 video frames at 24 fps and 244 AAC packets per file. Frame and 360° exports were 1280 × 640. The 180° export was 640 × 640.

During concurrent depth reconstruction, browser playback from frame 7 through frame 123 took 6.43 seconds for 4.83 seconds of timeline time. The editor displayed frames 7, 8 and 123 in that run. Interactive playback skipped most of the source motion under this load.

Cancelling browser job 51 left it with zero artifacts. Job 53 was rendering the same scene when its launcher's standard input closed. After restart, Studio reported the job as interrupted with zero artifacts. Clicking its retry button produced job 54 with the identical saved request. The browser played job 54's sole output.

The Windows app reconstructed the promenade clip with MoGe in job 14. The saved scene contained all 124 depth surfaces with presentation times matching the source to within 10 microseconds and a playhead at frame 7. The app played World render job 15. FFprobe counted 124 frames at 640 × 640 and 24 fps.

Windows jobs 18–20 played the arcade clip in Frame, 180° and 360° at the same dimensions and duration as the browser exports. The detached window sought to frame 3. During editor playback from frame 7, the playhead displayed 7, 8, 82 and 123 in 5.46 seconds. The projection checks on both hosts placed the same square video in the background and sticker slots. This duplicates the subject and only exercises placement, timing and encoding.

### Comparison with the upstream CrossView example

The upstream example wires MoGe geometry into the World slot and leaves the background and sticker slots empty. Its camera changes both position and rotation at frames 0, 73 and 140. The original video and audio travel separately to H3. The magenta pixels in the camera guide mark areas the new camera can see that the source failed to cover. The generation stage supplies those areas. [Pinned graph](https://github.com/nomadoor/ComfyUI-Panorama-Stickers/blob/6db991a7ef077170ce51a2f32e29737678285183/example_workflows/pika-h3-flex-moge3-crossview.json)

The comparison below uses the same promenade clip, the same MoGe surfaces and the exact first two camera keys on both sides. The desktop app imported the graph's saved camera and captured frames 0 and 73. The reference column uses the pinned project's standalone mesh renderer. Both views use the graph's magenta background, 0.5 megapixels and eight-pixel rounding. The corrected importer produces 968 × 544. At those dimensions the two renderers disagreed on coverage at zero pixels in frame 0 and two pixels in frame 73. The source clip ends at frame 123. The depth surfaces used Studio's resolution level 1, while the example requests level 9. This comparison verifies two camera guides with shared geometry. The final H3 generation remains open.

![The promenade source, Studio World guide and upstream World guide at two camera positions](evidence/panorama-timeline/crossview-renderer-comparison.jpg)

## Generation inputs

The pinned LTX workflow connects `EmptyLTXVLatentVideo` and `LTXVEmptyLatentAudio` to the first sampler, with text conditioning. It has no input for an Anima redraw. A run of that graph cannot establish the required female-character i2i lineage. Adding an image condition would change the original workflow.

The user selected keeping the original LTX workflow pending. Its original conditioning stays assigned in the checklist and video acceptance remains open.

The LTX graph sets 121 frames at 24 fps and starts at 512 × 256. Two successive 2× latent upscales reach 2048 × 1024. All three Euler stages use seed 12345. The distilled and 360VR adapter strengths are 0.5 and 0.6. Audio latents pass through the stages alongside video. The loader selects `ltx-2.3-22b-dev-fp8.safetensors`. An older 19B filename survives in the graph's download suggestions. The 360VR adapter has SHA256 `2bb6650077b0cae497ecf87b86c2f095629f2782ea1b86bf4256142db3162a83`. An unauthenticated file request returned HTTP 401. [Adapter version](https://civitai.com/models/2327337?modelVersionId=2816797)

The H3 graph uses the pruned INT8 ConvRot Ref2VA transformer, Pika H3 Flex at strength 1, CrossView-Warp at 0.8 and the Qwen3-VL 32B NVFP4 AWQ encoder. It passes the source video and audio into Ref2VA and the MoGe-resampled view into the guide at frame zero. Its six-second control resolves to 141 frames. LCM uses seed 1234 and six transitions through the graph's explicit sigma schedule. The existing Studio H3 image-reference pipeline uses a different checkpoint and conditioning. Native execution and production verification of both pinned workflows remain open.

The walking clips used the H3 installation in `models/diffusion_models/minimax-h3`. That folder contains the DaSiWa Hybrid V2 INT8 checkpoint, the FL2VA turbo adapter, the Qwen3-VL INT8 ConvRot encoder and Diffusers-format video and audio VAEs. None of its weight files has the byte length of any of the six original H3 CrossView files. The six filenames were also absent from the searched repository model directories and the corresponding Hugging Face cache entries. This checks file identity only. Matching individual VAE tensors across different storage formats would require a separate comparison.

Cseti distributes CrossView-Warp as a 596 MB LoRA for H3 Ref2VA. The 39.7 GiB figure is the combined size of the six files selected by nomadoor's saved example. Comparing the adapter's safetensors index at revision `94dc2a07c5a3f7e10b7c1d053cc700762d15c35d` with the installed DaSiWa Hybrid V2 INT8 index matched all 200 LoRA down/up pairs to base layers by name and input/output dimensions. A generation run with the source video, audio and depth-warp guide is still needed to establish output quality on this hybrid. [Cseti's usage instructions](https://huggingface.co/Cseti/MiniMax-H3_Ref2VA-LoRA-CrossView-Warp_v1#usage-comfyui)
