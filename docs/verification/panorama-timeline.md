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
| `preview` | The still and timeline editors provide embedded look-around and unfolded previews. The upstream standalone preview window remains open. |
| `h3-crossview` | Generation remains open. The graph requires source video and audio, MoGe warp guidance, the original Ref2VA checkpoint, Flex and CrossView adapters and the two VAEs. |
| `ltx-360vr` | Generation remains open. The saved loader widgets select the 22B checkpoint, Gemma encoder, distilled adapter, spatial upscaler and 360VR adapter across three stages. |

The six upstream node IDs are PanoramaStudio, PanoramaStickers, PanoramaCutout, PanoramaPreview, PanoramaPreviewNode and PanoramaSeamPrep. Their Studio counterparts are the scene editor, Sky placement, camera capture, look-around preview and seam preparation. The four Qwen example graphs belong to the still and World records. The other two examples are `pika-h3-flex-moge3-crossview.json` and `LTX-2.3_360vr_distilled_3stage.json`.

## Host checks

The timing fixture contains 16 frames at 8 fps with a 660 Hz audio track. The operator uploaded it as both background and sticker, set two camera keys, saved at frame 7, reopened and played through frame 15. Chromium and the Studio WebView played all three exports. Frame and 360° measured 128 × 64, and 180° measured 64 × 64. Each lasted two seconds. The decoder test separately checks all eight frames of a trimmed and delayed clip and the presence of its AAC stream.

In Chromium, job 17 was cancelled and job 18 was interrupted by terminating the isolated backend while the export was running. Neither job published an artifact. Reopening the scene after restart showed the interrupted job. Retrying it submitted the original request unchanged and job 19 produced one video. The browser recorded zero page errors.

## Generation inputs

The LTX graph sets 121 frames at 24 fps. The loader selects `ltx-2.3-22b-dev-fp8.safetensors`. An older 19B filename survives in the graph's download suggestions. The 360VR adapter has SHA256 `2bb6650077b0cae497ecf87b86c2f095629f2782ea1b86bf4256142db3162a83`. Its public version metadata was available, while the file request required authentication. [Adapter version](https://civitai.com/models/2327337?modelVersionId=2816797)

The H3 graph uses the pruned INT8 ConvRot Ref2VA transformer, Pika H3 Flex at strength 1, CrossView-Warp at 0.8 and the Qwen3-VL 32B NVFP4 AWQ encoder. It conditions generation on the source audiovisual sequence and the warped view, then decodes video and audio. The existing Studio H3 image-reference pipeline uses a different checkpoint and conditioning. Production runs of both pinned graphs are outstanding. The RTX 3080's ability to finish either full workflow at its requested shape remains unmeasured.
