# Phase 6 — composition control and the face detailer

Goal: steer a generation with the pose, the depth, or a sketch or line drawing taken from another
image. Also make small faces sharp by redrawing each one enlarged, either inside the generate job
or later on any gallery image. Both build on phase 5: control is more LLLite weights on the same
port, and the detailer is inpainting driven by a face detector.

This phase adds three LLLite weights, three preprocessors, one detector, two pipelines
(`control.extract`, `detail.face`) and two request fields. No new layer, no new table.

Decisions this phase rests on (decision log in `0-overview.md`, 2026-09-25):

| Decision | Chosen |
| --- | --- |
| F6 composition control | Pose, depth, and `anima-lllite-any-test-like-v2` (lineart, scribble or greyscale input) |
| Face detailer | Generate-bar toggle (original kept) and a follow-up action on any image |
| Model file location | Fetched into `<data_dir>/models/` by `tools/fetch_models.py` |

Privacy boundary: tests use synthetic images; live checks use agent-generated images, and the agent
reads API fields only.

## Verified facts (2026-09-25)

| Item | Fact | Effect |
| --- | --- | --- |
| Control weights | `kohya-ss/Anima-LLLite` (circlestone-labs non-commercial licence; personal use): `anima-lllite-pose-1` 22.2 MiB, `anima-lllite-depth-1` 7.5 MiB, `anima-lllite-any-test-like-v2` 15.6 MiB. None is in the ComfyUI folder | Fetched by the tool |
| Their generation | Pose and depth are Preview3-era weights. The card says they work on Base v1.0 "with somewhat reduced quality". any-test-like v2 is trained on Base v1.0 | All three are 28-block weights: phase 2's block map places them on 2.9B |
| Pose conditioning | DWPose "standard" output: coloured body skeleton, white face keypoints, hand keypoints, made with `easy_dwpose`. Targets `self_attn_q_pre,self_attn_kv_pre`. The card warns its effect is "noticeably weaker" than the others: a soft prior | Default strength above 1; the pose map is drawn in DWPose's exact style |
| Depth conditioning | Depth Anything V2, white = near, black = far. Target `self_attn_q_pre` | Depth normalised to 0–255 per image, near = white |
| any-test-like v2 conditioning | Lineart (white background, black lines), scribble (HED / PiDiNet style) or greyscale, all heavily augmented | Two inputs need no extractor: the source in greyscale, or a sketch drawn in the app |
| DWPose models | `yzd-v/DWPose` (Apache-2.0): `yolox_l.onnx` (person detector) and `dw-ll_ucoco_384.onnx` (133 keypoints). `onnxruntime` 1.30.0 has a cp312 Windows wheel; it is not in the env | CPU inference through onnxruntime. Drawing follows `controlnet_aux`'s `draw_pose` (Apache-2.0) |
| Depth model | `depth-anything/Depth-Anything-V2-Large-hf`, CC-BY-NC-4.0 (personal use), loads with transformers 5.17 `depth_anything` | GPU fp16, run as a job |
| Face detector | `Bingsu/adetailer` (Apache-2.0) `face_yolov9c.pt`: best of the repo's face models, mAP50 0.748, trained on anime and real faces. `ultralytics` 8.4.161 is pinned | `.pt` files are pickles: pinned by revision hash, loaded only from the fetched path |

## Scope

In:

- `controls` on every Anima request (t2i, i2i, inpaint): up to 3 LLLite controls stacked
- `control.extract` pipeline: pose, depth, greyscale from an image → a control map Artifact
- Pose map editing: drag body keypoints of an extracted pose
- Sketch canvas for any-test-like input (the phase 5 mask editor in "sketch" mode)
- `detail.face` pipeline and a `detail_faces` option on t2i and i2i
- Fetch entries for the three weights, DWPose, Depth Anything V2 and the face detector

Out:

- Lineart and scribble LLLite weights (any-test-like v2 covers both)
- Hand detailer: the same pipeline with `hand_yolov9c.pt` is one entry later; not asked for
- Person segmentation for the comic's bubble placement → the comic phase

## Repository changes

```
backend/studio/
  engine/preprocess.py        new: DWPose (onnxruntime), pose drawing, depth, greyscale
  engine/detect.py            new: YOLO face boxes
  pipelines/anima_base.py     `controls` field; LLLite set/clear for each control
  pipelines/control_extract.py new
  pipelines/detail_face.py    new; the detail step is also called by t2i/i2i after sampling
  jobs/store.py               artifacts listing excludes kind "control" unless asked
tools/fetch_models.py         entries: lllite-pose, lllite-depth, lllite-any, dwpose, depth-anything-v2, face-yolo
frontend/src/
  ControlChips.tsx            new: control chips with type, strength, window
  PoseEditor.tsx              new: SVG keypoints over the map
  MaskEditor.tsx              sketch mode
  Gallery.tsx                 "Extract pose / depth", "Detail faces" actions
requirements.txt              onnxruntime pinned
```

## Work items

### 1. Control request field

`AnimaRequest.controls: list[Control] = []`, at most 3.

| Field | Type | Default | Note |
| --- | --- | --- | --- |
| `type` | `pose` / `depth` / `any` | — | Picks the weight file |
| `map` | Artifact id, kind `control` | — | Validated through the phase 5 `artifacts` context |
| `strength` | float, 0–2 | pose 1.5, depth 1.0, any 1.0 | Pose defaults higher because the card calls it weak |
| `start`, `end` | float, 0–1 | 0.0, 1.0 | Percent of the schedule, as ComfyUI's node |

The map is resized to the latent size ×8 (the working image size) as the kohya node does. With
inpainting, a control stacks with the inpainting LLLite: phase 5's port already sums several.

`control` Artifacts are hidden from the gallery grid like masks, and shown in the drawer of the
image that used them.

### 2. `control.extract`

Request `{source, type: pose | depth | grey, detect_hands: bool = true, detect_face: bool = true}`,
output one `control` Artifact with `parents = [source]`.

- Pose: yolox_l person boxes → dw-ll_ucoco_384 keypoints per person, on CPU via onnxruntime →
  drawn on black at the source size in DWPose's standard colours and widths (port of
  `controlnet_aux` `draw_pose`). The keypoints are also stored in the Artifact's params, so the
  pose editor can move them and redraw.
- Depth: Depth Anything V2 Large, fp16 on the GPU, output resized to the source, min–max to 0–255,
  near = white. The model unloads after the job: 1.3 GB is not worth keeping beside Anima.
- Grey: luminance of the source, for any-test-like.

`# ponytail: DWPose on CPU (~1 s per image); move to onnxruntime-gpu if extraction ever waits on it.`

### 3. Pose editor

The drawer's pose map opens `PoseEditor.tsx`: an SVG over the source image with the 18 body
keypoints as draggable handles and the limbs as lines; face and hand points move with their
anchor (nose, wrists). "Save" posts the edited keypoints to `control.extract` with
`type: pose, keypoints: …`, which only redraws, and returns a new `control` Artifact. The drawing
stays in one place (the backend), so the editor never has to reproduce DWPose's colours.

### 4. Sketch input for any-test-like

The phase 5 mask editor gains a "sketch" mode: white background, black brush, an optional faint
source image underneath that is not saved. "Use sketch" uploads it as `kind = control` with
`request.type = "sketch"` and adds an `any` control chip.

### 5. Face detailer

Detection (`engine/detect.py`): `face_yolov9c.pt` through ultralytics, confidence ≥ 0.4, boxes
sorted by area; at most `max_faces` (default 4).

Per face, as Impact Pack's FaceDetailer does:

1. Crop region: the box grown by `crop_factor` (default 2.5), clipped to the image, snapped to a
   ratio whose size at ~1 MP is a multiple of 16.
2. Upscale the crop to that size (Lanczos) — a 120 px face becomes ~1000 px of pixels to draw.
3. Inpaint the crop through the phase 5 inpaint path: mask = the face box as an ellipse grown by
   `grow`; denoise `strength` (default 0.4); the image's own prompt, LoRAs and engine settings;
   optional `face_prompt` appended. The LLLite inpainting weight is used, as in phase 5.
4. Downscale the result and paste it back through a feathered ellipse.

`detail.face` request: `{source, strength = 0.4, crop_factor = 2.5, max_faces = 4, face_prompt =
"", steps = 20}` plus the source's generation settings, copied from its stored params when it has
them (an upload uses the tagger's prompt). Output: one image, `parents = [source]`.

`detail_faces: FaceDetail | None` on `t2i.anima` and `i2i.anima`: after each image, the same step
runs inside the job; both images are saved, the detailed one with `parents = [original]`. Anima
stays resident between the two, so no reload happens. No face found → only the original, and the
job's result says so.

## Checks

Automated (no GPU):

- `controls` validation: unknown type, a non-control Artifact as `map`, more than 3 → 422;
  `start > end` → 422.
- Pose drawing: synthetic keypoints → pixel colours at known limb midpoints equal DWPose's palette;
  missing keypoints (confidence < 0.3) draw nothing.
- Depth normalisation: a synthetic depth ramp maps near → 255, far → 0.
- Face crop geometry: boxes at the image edge are clipped; the crop size is a multiple of 16 near
  1 MP; paste-back leaves pixels outside every ellipse bitwise unchanged (feather 0).
- `detail_faces` with a fake detector returning no box → one output, and the result notes it.
- Three stacked LLLite controls on a toy block sum their corrections.

GPU, by hand:

- Speed: s/step with 1 and 3 controls vs none; detailer time per face; depth and DWPose
  extraction times.
- ComfyUI pair for depth control through the phase 4 harness with the core `AnimaLLLiteApply`:
  mean abs pixel diff recorded.

Live: generate a full-body image from an agent-written prompt; extract pose and depth; drag one
arm in the pose editor; generate with the pose, with the depth, and with a drawn sketch; generate a
wide shot with `detail_faces` on and run "Detail faces" on an older image. Each result links to its
parent and its control maps. The user judges the images.

## Exit criteria

- All automated checks green.
- Speed and parity numbers in the Outcome section.
- The live run done; the user has looked at every control and the detailer results.

## Risks

| Risk | Signal | Fallback |
| --- | --- | --- |
| Pose control too weak even at strength 2 | Output ignores the pose | Pair it with depth by default in the UI hint; record it. A retrained weight replaces the file only |
| Preview3-era weights clash with the 2.9B remap | Artifacts in control images | Compare the remap against native positions 0–27 and keep the better one per weight (a per-file setting) |
| Detailer seams on coloured backgrounds | Visible ellipse edge | Larger feather; colour-match the crop to the surrounding ring before paste |
| ultralytics pulls extra packages at import | New downloads at run time | Set `YOLO_OFFLINE=1`, load from the fetched path only |

## Outcome

To be written when the phase is done.
