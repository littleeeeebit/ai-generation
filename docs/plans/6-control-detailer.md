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

Measured 2026-09-25/26 on the RTX 3080 10 GB, engine 2, 30 steps, 3:4 at 1 MP unless noted,
sage, compiled. Every prompt is the agent's own; the agent looked only at images it made.

### Automated checks

203 backend tests and 14 frontend tests pass; the frontend builds; ruff is clean on every file
this phase touched. New: `test_control_detailer.py` (20 tests) covers the list in Checks, plus
extraction and redraw end to end with fakes, sketch uploads, controls reaching the LLLite at the
working size (and stacked on inpainting), `detail_faces` making two images with the original as
parent, and the `detail.face` action (tagger prompt for uploads, failure on no face). The
`t2i.anima` schema fixture was regenerated: the diff is only the new `controls` and
`detail_faces` fields.

### GPU numbers (`tools/smoke_control.py`)

| Check | Result |
| --- | --- |
| s/step, no control / pose / depth / any / three stacked | 0.902 / 0.979 / 0.947 / 0.934 / 0.999: one control +4–9 %, three +11 % |
| DWPose (CPU) | 5.6 s first (sessions load), 2.5–3.4 s after; 1 person, 18/18 body points |
| Depth Anything V2 Large (loaded per call) | 3.7–3.8 s including the load |
| Grey | 0.0 s |
| First run of a new LLLite combination | 148–178 s cold (torch.compile), 43–48 s once inductor's disk cache has it |
| Back to a combination seen before (pose after depth, any, three) | 30.1 s: no recompile |
| Wide 16:9 + `detail_faces`, 3 faces | 301 s including the compile of the face-crop inpaint graph; the 2nd and 3rd face at 1.0 s/step |
| `detail.face` action, 3 faces, 30 steps | 32.3 s per face |
| Detailed pixels in that 1360×768 image | 13,695 changed of 1,044,480; everything outside the ellipses bit for bit |
| Peak VRAM, wide + detail | 8.59 GiB allocated |

The ComfyUI pair for depth control is dropped under the privacy boundary (ComfyUI never runs,
`.wiki/privacy-boundary`); the LLLite port's weight-level parity from phase 5 stands, and the
three control weights parse and place on the same port.

### Found and fixed on the GPU

- DWPose's SimCC scores go past 1 (1.14 seen) and below 0. The `Point` bound of 0–1 would have
  refused the editor's save of a real pose; scores are now any finite number, pinned by a test.
- Every new set of active LLLites is its own compiled graph, and dynamo's default
  `recompile_limit` of 8 would silently drop the transformer to eager after 8 (none,
  inpainting, three controls, stacks, face crops). `load_anima` raises it to 64.
- The LLLite cache kept only the last call's weights, so switching control types reloaded them
  into new module objects. It now keeps every loaded file for the life of the model: the three
  controls (7.5–22.2 MiB each) and the inpainting weight.
- The face detector ran at ultralytics' default 640 px: a 40 px face in a 1 MP wide shot scored
  below 0.4 and was missed, and small faces are the ones worth redrawing. It now runs at the
  image's own long side (the same face scores 0.71).
- A wide shot whose people face away has no face to find: the smoke tool now reports it instead
  of failing, and its wide prompt asks for faces toward the viewer.

### Live run in the app

A scratch data dir whose `models/` links each model folder but not `loras`, so no user image or
LoRA was on screen or listed. Driven in the browser; results read from the API; the images
judged in `tools/contact_sheet.py` grids (which now draw control maps and the detailed copy's
original).

| Step | Result |
| --- | --- |
| t2i, full body, 3:4 | #1, 880×1184, with the model load and compile |
| Drawer "Extract pose" | #2 control, parents `[1]`; a Pose chip at S 1.5 appears in the bar |
| Pose editor: raise the hand-on-hip arm, "Save pose" | #3 control, parents `[1]`; the hand points followed the wrist |
| Generate with the edited pose, new prompt | #4, parents `[3]`, 40 s: the new character holds both arms up |
| Drawer "Extract depth" | #5 control, parents `[1]`, 2 s |
| Generate with depth only | #6, parents `[5]`, 42 s: the source's silhouette in armour |
| Sketch (a house in lines), "Use sketch" | #7 control upload, `type: sketch`; a Lines chip |
| Generate with the sketch | #8, parents `[7]`, 40 s: the house as drawn, door and window in place |
| Wide 16:9 with Faces on | #9 original and #10 detailed, parents `[9]`, 2 faces, 202 s with a compile |
| Drawer "Detail faces" on #4 | Faces mode filled from #4 (prompt, seed, pose control); #11 `detail.face`, parents `[4, 3]`, 227 s with a compile |

The gallery grid lists images only; the maps show in the drawer as "pose #3" chips.

Judged from the grids: all three controls carry the source's pose into a different prompt;
depth and any-test-like also carry the silhouette (a boy under the source's dress map comes out
in a skirt), as expected of those maps. Detailed faces are sharper in eyes and line work with no
visible seam. At strength 0.4 the redraw can change what the prompt leaves open: one girl's
violet eyes came out brown in #10.

### Where the code differs from the plan's list

- `anima_base.sample` applies and clears the controls around every sampling call, and
  `inpaint_anima.repaint` is the one inpaint step that both inpainting and the detailer call.
  `source_image` and `params` moved into `anima_base` (a circular import otherwise).
- `Output.derived_from` lets a pipeline name an earlier output of the same run as a parent; the
  queue fills in its saved id. That is how the detailed copy gets `parents = [original]`.
- `detail_faces.faces` is written into the stored request: the faces found, 0 when there was no
  second image.
- Controls also apply in the face pass, cropped to each face's region, so a detailed face keeps
  the pose.
- The frontend's action is a "Faces" mode in the generate bar (prompt optional, face prompt,
  strength, crop factor, max faces), filled from the image by the drawer's "Detail faces".
- `engine/lllite.py` (cache kept) and `engine/registry.py` (recompile limit) changed;
  `tools/smoke_control.py` is the GPU smoke.
