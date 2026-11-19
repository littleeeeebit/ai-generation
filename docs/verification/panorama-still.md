# Panorama still-image round trip

Studio captures, edits and reinserts still panorama views using saved camera geometry.
Whole-frame outpaint reference encoding restored the missing surroundings in both
4 MP cases on the RTX 3080. The dated records below retain the earlier fidelity and
memory failures, including the same-backend capture repeat and the visible color
boundary in an unmasked camera return. [Rainy station](#the-whole-4-mp-reference-restores-the-rainy-station) · [Original village](#original-4-mp-village-in-studio)

## Source and scope

The inventory is `docs/lab/inventory.json`, Panorama revision
`6db991a7ef077170ce51a2f32e29737678285183`. Its immutable model identities remain in
`docs/lab/lock.json`. Public upstream source and example workflows were read; ComfyUI was
never executed. Synthetic assets are made by `tools/panorama_fixture.py`.

| Inventory capability | Studio implementation | Acceptance |
| --- | --- | --- |
| `paste-to-erp` | Ordered image stickers, camera geometry, opacity and background colour | Premultiplied alpha and overlap pixel checks |
| `frame-cutout` | Camera preview and immutable capture | Coordinate-coded ray inversion at seams, poles, roll and differing aspect ratios |
| `sticker-state-return` | Capture ID retains the camera used to reinsert an edited artifact | Current camera changes cannot move the returned image |
| `erp-180` | Square half-sphere import, render and export; 360° remains 2:1 | Back hemisphere is absent rather than repeated |
| `scene-chaining` | Linked copies inherit source changes and retain local field overrides | Unchanged export pixels match; source yaw/opacity changes propagate while a local roll remains |
| `preview` | Perspective look-around and unfolded preview inside Studio | Browser and Tauri checks on synthetic imagery |
| `seam-prep` | Saved width, offset and blur; rolled image and two masks | Odd/even widths, bounded offsets and inverse roll |
| `legacy-nodes` | Version 1 state import with managed image bindings, separate Cutout sampling and ordered paint | Ten pinned PNG comparisons; browser and desktop import/reopen/capture/reinsert/export |
| `erp-outpaint` | Native Qwen 2.1 and the pinned panorama LoRA | Frozen 4 MP station and village fill and wrap checks pass, with inspected camera views below |

Painting and masks are saved spherical strokes with separate erase operations. Scene saves
use compare-and-swap revisions and retain revision documents. Captures retain their scene
revision, image, mask and camera. Images live in the existing managed artifact store; requests
carry artifact IDs, never filesystem paths. Reopening validates referenced files before rendering.

The six inventory nodes map to the unified still editor: Panorama Studio, Stickers, Cutout,
both Preview nodes and Seam Prep. Their video, timeline, translated world cameras, mesh/splat,
MoGe, H3 cross-view and LTX outputs remain assigned to the other two tasks in the spec.
No result here establishes those excluded capabilities.

The user explicitly selected preserving legacy compatibility on 2026-11-18. Completion includes
opening legacy `state_json`, binding its images to managed Studio assets, and retaining its
sampling, independent FOVs, crop and paint-order semantics through capture, editing, reopening
and reinsertion. Native-operation equivalence alone does not satisfy this acceptance. The port
must not resolve any legacy path into ComfyUI or the user's existing asset folders.

## Native generation contract

The user selected upgrading Diffusers; `requirements.txt` pins `0.43.0`. The official Qwen
configs and processor are pinned at `Qwen/Qwen-Image-2.1@d26bb61231c349cf6b7896fa83353113880e1ba3`.
The three model files are the inventory's INT8 ConvRot transformer, INT8 ConvRot Qwen3-VL 8B
encoder and BF16 VAE from `Comfy-Org/Qwen-Image-2.1@aacf31a6d48e707f352ecba714cee0680da3479b`.
The panorama LoRA is pinned at `nomadoor/qwen-image-2.1-360-panorama-outpaint-lora@e559d4437d9d4a997f21a98713d501c8743cce1d`.
Every weight is SHA256-checked. Models exposes missing files and their pinned fetch commands;
fetching a corrupt pinned file replaces and verifies it.

The cutout example uses seed 123, 25 steps, CFG 1, Euler/simple, full denoising and reference
resolution 0. Outpainting uses seed 1234 and LoRA strength 0.8. The native path retains these
controls, quantization and the simple sigma grid at shift 0.69. Reference resolution 0 rounds
each side to a multiple of 32 with Lanczos, as the pinned upstream node does. Artifact parameters
record input size, reference size and resampling. Reinsertion keeps the saved capture geometry;
an aspect change is accepted only for that capture's verified native result. Seam repair requires
aligned dimensions so its saved pixel offset cannot change. Uploaded alpha is retained;
the native pipeline receives RGBA. An optional painted mask composites only the selected region.
Seam repair uses its saved rolled geometry and reverses that roll after compositing.

The text encoder, transformer and VAE offload through Diffusers. One transformer block remains
resident across its feed-forward token chunks. Cancellation and failures release all offload
groups and runtime LoRA terms. Condition KV caching is an explicit experiment, initially off.

## Development checks, 2026-11-18

The browser used `artifacts/panorama/live`, a blank agent-owned environment file and only the
public Qwen model junction. The built Tauri app used `artifacts/panorama/desktop`, its own blank
environment and WebView profile. Neither store points at the user's gallery or LoRAs.
Playwright controlled the real browser and native WebView over CDP, without mocked API responses.

`node tools/verify_panorama.mjs` and its `--desktop` variant imported a synthetic village,
placed a translucent sticker at the wrap boundary, set roll to 20°, painted a mask, saved,
captured, reloaded, moved the camera, reinserted the original capture, exported PNG and prepared
seam masks. Both passed 20 recorded actions and had zero page errors. No horizontal overflow
was measured at 1280 or 400 pixels. The native narrow view reserves 15 pixels for its scrollbar.
The exported panorama and camera screenshots were inspected. Receipts and pictures remain in
`artifacts/panorama/browser` and `artifacts/panorama/desktop-check`.

The first browser attempt exposed a deferred state update reading an already-cleared gesture;
the update now retains the previous scene before clearing it. The repeated flow passed.
Native edit job 11 failed during checkpoint loading because the header reader returns two
values; the loader now unpacks them. Job 12 was deliberately cancelled after five steps to
repair repeated weight transfers inside the feed-forward chunk loop. It recorded 554.962 s
total and 0.88 GiB peak allocated memory; it produced no accepted output. These are failures,
not fidelity evidence. Job 13 then completed all 25 steps at the same 1024×1024 input, seed
and prompt in 249.472 s, with 1.12 GiB allocated and 1.32 GiB reserved peaks. The agent inspected
the actual result: both roofs became blue while the houses, tilted horizon and circular sticker
remained in place. The editor reinserted it using the saved capture geometry. Job 13 and its
output remain in the isolated live store. This development check predates per-phase native
timing instrumentation; its recorded step counter is zero even though the UI reached 25/25.

`node tools/verify_panorama_saved.mjs` exported that generated reinsertion, then imported a
180° image, captured a portrait view at pitch 80° and roll -30°, reinserted it and exported
the square panorama. After closing and reopening the native app, its isolated scene survived.
Submitting an edit without models returned 422; Model management showed the exact pinned
fetch command. The agent inspected the generated panorama: the two edited roofs cross the
ERP seam correctly, but an unmasked generation changed the sky/ground colours enough to show
the returned frame's perimeter. This fidelity limitation remains open; geometric correctness
does not establish an invisible edit boundary. The saved-check receipt has zero page errors.

Focused validation so far:

- Diffusers compatibility: 105 passed across Anima INT8, LoRA, H3, Wan, MOSS and CharRef files.
- Geometry, API and Qwen contracts: 36 passed in 93.30 s.
- Frozen Panorama lab input identity and capture routing: 4 passed, 182 deselected.
- Frontend schema regeneration and production build passed; navigation test passed.
- `cargo build --manifest-path frontend/src-tauri/Cargo.toml` passed for the actual desktop shell.

## Frozen lab programme and open evidence

`docs/lab/panorama.manifest.json` is separate from the earlier lab programme. Its builder records
the synthetic PNG hashes, complete scene geometry, 1448×1448 captures and 2880×1440 ERPs. Each
capture, outpaint and seam workload has baseline and KV-cache cases, two repeats each. Model
files and package versions are frozen by the same lab, which records every failure and samples
GPU memory, host memory and spill indicators. Trials go through the native queue, and the lab
creates each scene and immutable capture through the production API. Upstream megapixels mean
1024² pixels: the 2 MP/multiple-8 capture is 1448² and Qwen aligns it to 1440²; the
4 MP/multiple-32 panorama is 2880×1440.

The first programme, `20261118-panorama1` at `b958318`, incorrectly used 1408² and 2816×1408.
It was stopped when this discrepancy was found, rather than accepted as upstream workload
evidence. Its first submission timed out during cold model validation. Job 224 subsequently
completed 25 steps: 474.226 s total, 189.950 s sampling, 27.333 s decode and 177.991 s tagging;
peak allocated/reserved memory was 1.81/2.05 GiB. Its separate `stopped.json` retains the job
and artifacts. The parent runner and owned backend were stopped; no remaining trial was run.
Cold validation now runs off the API event loop and the lab allows 600 s for a cold submission.

The corrected browser flow passed 25 actions, including a linked scene, inherited opacity and
a retained local roll, with zero page errors. Captures record the resolved scene as well as the
camera, so later changes to a source cannot rewrite their provenance. Cycles and excessive
inheritance depth are refused. The camera is local to each editor.

`python tools/verify_panorama_reference.py` compares only the pinned upstream's committed
synthetic PNGs and native output. This read-only comparison gave zero difference
for `stickers_background_only` and at most one 8-bit channel value for
`studio_camera_single_shot` (mean 0.0779). These images were read without importing or running
upstream Python. Legacy Cutout intentionally uses different pixel sampling from modern Studio;
this comparison does not establish legacy-format compatibility.

Native browser job 32 used the corrected 1448² capture and returned 1440² with the recorded
Lanczos alignment. All 25 steps completed in 356.326 s, including 180.504 s sampling and
19.887 s decode; allocated/reserved peaks were 1.88/2.08 GiB. Its isolated store has no tagger,
so its total cannot be compared directly with the lab's tagged jobs. The editor reinserted
and exported the result using its original 179° yaw and 20° roll. The inspected export again
shows blue roofs crossing the wrap boundary correctly, with a visible sky/ground colour change
around the returned frame. This remains an unsuccessful invisible-boundary fidelity case.
The job-specific receipt is `artifacts/panorama/browser/native-edit-32.json`.

The updated desktop flow also passed all 25 actions, including linked inheritance, at 1280 and
400 px with zero page errors. Both the resulting frame and linked-scene screenshot were inspected.
All browser and desktop servers were stopped before freezing the corrected 12-trial programme.

The final focused pass for this revision was 43 passed in 88.38 s across
`test_panorama.py`, `test_panorama_api.py`, `test_qwen21.py` and `test_panorama_generation.py`.
`test_lab.py -k panorama` passed 3 checks (184 deselected). The generated schema and frontend
production build passed. The test cleanup audit retained these distinct geometry, lifecycle,
inheritance, provenance and preprocessing checks; it found no obsolete or duplicate check to
remove. This is focused development evidence, not the server's repository gate.

```powershell
conda run --no-capture-output -n ai-generation python tools/panorama_fixture.py artifacts/panorama/fixtures --lab-manifest docs/lab/panorama.manifest.json
conda run --no-capture-output -n ai-generation python tools/lab.py --manifest docs/lab/panorama.manifest.json freeze
conda run --no-capture-output -n ai-generation python tools/lab.py --manifest docs/lab/panorama.manifest.json run --run panorama-still
```

Open: invisible boundaries for unmasked edits; 2 MP/4 MP baseline and optimization trials;
outpaint seam fidelity; legacy state compatibility. Server-owned final
verification and independent review are pending. The editor rendering is not completion evidence
for these open items.

## Host-memory correction

The corrected programme `20261118-panorama2`, at `f0324b5`, completed four 2 MP capture trials.
Warm baseline sampling took 179.377 s; the two cached samples took 148.744 and 141.989 s.
All four decoded RGB outputs were pixel-identical. Reserved VRAM rose from 2.08 to 7.18 GiB
with caching, and device-wide use reached 9.46 GiB. Caching remains an experiment, not a default.

System memory was unacceptable: the baseline reached 37.27 GiB RSS with only 0.36 GiB free
system RAM. The runner was stopped after the capture trials; its already-submitted 4 MP
outpaint job 248 completed separately in 957.396 s, with 754.966 s sampling and 3.42/3.82 GiB
allocated/reserved VRAM. Its process had approximately 69 GiB private committed memory while
running. `artifacts/lab/runs/20261118-panorama2/stopped.json` retains that separate job and its
artifact. It is not promoted to a completed lab trial. Both owned processes were stopped;
free system RAM recovered to 46.47 GiB. The agent should have stopped at the earlier RAM pressure.
Visual inspection of artifact 160 found the village retained in the centre but a magenta grid
around it instead of the requested completed landscape. Outpaint fidelity failed and remains open.

The Qwen loader retained its contiguous weight arenas while non-streamed Diffusers offloading
replaced their tensors. It now requests independent CPU allocations. The existing scale helper
already copies scales out of mapped checkpoints; redundant extra scale clones were removed
after the measurement. Other models retain their existing contiguous, pinnable allocation.
The storage test verifies values and independent ownership.

The lab now stops its owned backend immediately below 8 GiB available system RAM, saves a
`memory-pressure` verdict, and stops the programme without retrying or continuing on resume.
This is a failed capacity case, not a reduced workload. Qwen cache requests above 2 MP are
refused before model validation. The first cached transformer call also counts the actual
condition-image and prompt prefix and refuses more than 8192 tokens (4 GiB of BF16 K/V across
32 layers). A 4 MP image would need about 7.9 GiB for that cache alone; its cached cases remain
open without attempting Windows memory fallback. Full-size uncached requests remain available.

Ordinary scene copies and generated panorama result scenes now detach their source link.
Linked copies continue to inherit source changes; the browser check distinguishes the two.
The repeated browser flow passed 28 actions with zero page errors at 1280 and 400 px, including
changing the source after making an ordinary copy and verifying that the copy stayed unchanged.
Focused checks passed: Qwen/generation/Wan, 44 in 27.68 s; final Qwen/generation after the scale
ownership change, 12 in 6.97 s; lab, 188 in 155.02 s. The frontend build passed. The cleanup audit
retained distinct storage-ownership, cache-capacity and watchdog checks, extended the existing
unresponsive-backend check, and found no obsolete tests, duplicate observations, skips or xfails
to remove in the affected files. This is not final verification or task completion.

The bounded follow-up `20261118-panorama-memory` ran only the two identical 2 MP baseline cases
at `c13b95f`, with caching off. The source, manifest and model identities are in its committed
report. It stopped its owned backend after the two cases; the remaining ten programme cases
are explicitly not yet run.

| Measurement | Before, cold / warm | Independent allocations, cold / warm |
| --- | --- | --- |
| Backend peak RSS, GiB | 34.52 / 37.27 | 21.85 / 21.66 |
| Minimum free system RAM, GiB | 1.43 / 0.36 | 19.76 / 21.61 |
| Allocated / reserved VRAM, GiB | 1.88 / 2.08, both | 1.88 / 2.08, both |
| Sampling, seconds | 204.475 / 179.377 | 179.415 / 170.655 |
| Whole job, seconds | 442.857 / 251.283 | 455.198 / 214.998 |

The cold job's total did not improve; model loading and tagging vary independently of sampling.
The cold before/after RGB images were pixel-identical. No model, input size, step count, prompt
or seed was reduced to achieve the RAM saving. The lab sampler covers each entire attempt.
An auxiliary PowerShell process-memory counter overflowed its initial Int32 accumulator; its
`windows-memory.json` peak counters are invalid. Its corrected replacement starts partway
through the first job and is not used for the table.
Both source/result rows were inspected in the generated contact sheet. After cleanup, 43.81 GiB
of system RAM was free. The final watchdog edge check refuses host exhaustion even when the
same poll reports a finished job, before another trial can start. Its focused pass together
with Qwen and generation checks was 17 passed, 184 deselected in 5.93 s; the test cleanup pass
extended the existing table rather than adding a duplicate test.

The 25th research entry records condition-prefix caching, its 2 MP pixel comparison and its
memory constraint. Both new code sources were fetched at the Diffusers 0.43.0 commit
`423ab90580b2847998591669b8326f47b6d14d8b`; the source receipt retains their hashes and text checks.
The pinned LoRA card requires the trigger sentence containing `360°`. The fixture previously
used `360 degree`; its corrected prompt is frozen as manifest `1e01689350e1`. Prior runs keep
their original pinned prompt and unsuccessful fidelity verdict. The card also says its training
data is mostly realistic scenery and other styles were untested. That is a possible limitation
of this synthetic flat-illustration case, not evidence that the native implementation is correct.

## Legacy import development check, 2026-11-18

`state_json` imports retain the original document as provenance and bind source IDs to uploaded
Studio artifacts. The imported scene preserves separate horizontal and vertical FOVs, crops,
all saved shots, stable sticker/group order, ERP brush geometry and inline paint rasters.
Cached paint, mask and group images can be bound separately; the mask reads the source alpha,
as upstream does. A `pano_sticker_state` payload reconstructs its vertical FOV from its saved
source aspect. Original filenames are never resolved against the filesystem. The upstream's
unused `cutout_render_layer` metadata remains in the retained source document.

Legacy Cutout uses its original ERP sample origin. Legacy Stickers interpolates straight-alpha
endpoint texels before compositing; modern native stickers retain premultiplied pixel-center
sampling. Legacy 180-degree output crops and resizes the overlay but stretches its background.
The first comparison exposed that distinction; it was corrected before recording the pass.
Paint uses bounded great-circle subdivision and brush stamping. Documents, stroke points,
decoded rasters and stamp buffers have explicit limits; the per-stroke stamp cache is capped
at 16 MiB. The equations follow the pinned MIT upstream; its notice is retained in
`docs/licenses/Panorama-Stickers.txt`. No upstream Python module was imported or executed.

`python tools/verify_panorama_reference.py` in the required conda environment compared ten
public synthetic PNG fixtures: background, modern camera, legacy Cutout, rotated sticker,
crop, alpha overlap, paint, mask, interleaved paint/stickers and legacy 180-degree output.
Every RGB maximum difference was at most 1/255; the mask maximum was 0.459/255 after scaling
the 16-bit reference. These are development comparisons, not generated-model fidelity proof.

`node tools/verify_panorama_legacy.mjs` and its `--desktop` form operated the production import
controls, bound synthetic files, captured at yaw 179/pitch 80/roll 37, selected another saved
camera, reinserted using the retained capture, exported, reloaded and checked the saved source
and geometry. Both passed with zero page errors and no horizontal overflow at 1280 and 400 px.
The exported panorama and the portrait camera frame were inspected. A subsequent browser and
desktop run exercised the cached layer and external capture uploads described below.
The first browser attempt selected shot 1 by its label instead of shot index 1;
the driver now selects an explicit option value and checks the resulting vertical FOV.

The final focused command for this checkpoint was
`conda run --no-capture-output -n ai-generation python -m pytest backend/tests/test_panorama.py backend/tests/test_panorama_legacy.py backend/tests/test_panorama_api.py -q --tb=short`:
44 passed in 54.71 s. API schema regeneration and `npm --prefix frontend run build` passed.
The test cleanup audit covered those three test files and both panorama browser drivers;
their assertions cover distinct current geometry, persistence, validation and UI behavior.
No obsolete test, duplicate observation, skip or xfail was removed. This is not the repository
gate or final verification. Version 2 Studio-state import, modern edge sampling fidelity and
the pending generation cases are not established by this checkpoint.

## Corrected-trigger outpaint trial, 2026-11-18

`20261118-panorama-outpaint3` ran at `84f87a2`, frozen manifest `1e01689350e1`, with
the exact `360°` trigger, seed 1234, 25 steps, the pinned LoRA at 0.8 and a 2880 × 1440
synthetic input. The first baseline attempt timed out while creating its scene, before a
generation job was submitted. That transport failure remains in the report. The second
baseline submitted job 264 and produced artifact 176. Both cache attempts were refused
before generation because the unchanged 4 MP workload exceeds the cache capacity bound.
The remaining eight programme trials were not selected and remain not yet run.

Job 264 took 1354.794 s: 323.464 s model load, 31.969 s text encode, 40.201 s VAE encode,
776.103 s sampling, 53.313 s VAE decode and 114.123 s tagging. Peak backend RSS was
21.10 GiB and minimum available system RAM was 17.40 GiB. Allocated/reserved VRAM peaks
were 3.41/3.82 GiB; total device use peaked at 6.46 GiB. The run stopped both backends it
started. No model, resolution or sampling workload was reduced.

The runner's one `passed` result establishes only its automated output contract. The agent
inspected the actual source and decoded PNG: the village remains in the centre, but a magenta
grid fills the surrounding area. Visual fidelity failed again. Correcting the trigger did not
resolve it; the still-image scope remains unfinished. The retained output is
`artifacts/lab/data/outputs/2026-11-18/176-708c14ce.png`, also copied into the run's outputs.
Neither the LoRA's style limitation nor the lower memory use establishes successful outpainting.

RGBA readback narrows that observation: 91.09% of output pixels have alpha at most 10/255;
the magenta grid is mostly hidden RGB in transparent regions. The input's green is opaque.
The failure is missing panorama content, not merely a displayed colour error.
An isolated VAE diagnostic retained green at 256 and 512 pixels with tiling off and at 512
with tiling on. Reconstructing the actual 2880 × 1440 input with the production leaf offloader
also retained green, with faint tile boundaries. That VAE-only round trip took 46.156 s and
peaked at 0.50 GiB allocated VRAM. Its images and measurements are in
`artifacts/panorama/vae-probe/`; no transformer or LoRA ran in that diagnostic.

The first no-LoRA diagnostic, `20261118-panorama-no-lora`, failed during direct submission:
that lab path still used the default 30 s HTTP timeout, while the Panorama submit path already
allowed 600 s for cold SHA256 checks. Direct submission now uses the same finite 600 s bound.
The failed attempt remains a transport failure and supplies no image comparison. The cleanup
audit extended the existing submission and resume tests with the timeout check, retaining all
distinct retry-budget and transport assertions. No test was removed. The affected command
`conda run --no-capture-output -n ai-generation python -m pytest backend/tests/test_lab.py -k 'panorama_trial or resumed_browser_trial or restarts_never or transport_or_decoding' -q --tb=short`
passed 44 checks, with 145 deselected, in 15.58 s.

The follow-up diagnostic `20261118-panorama-no-lora2`, at `bda240b`, submitted job 271
through the native queue using the same source artifact 175, prompt, seed 1234, 25 steps
and 2880 × 1440 dimensions. Its separate frozen manifest explicitly selects the pipeline's
no-LoRA capture mode without claiming a camera capture. It is a diagnostic comparison, not
a replacement for the upstream outpaint workflow. Artifact 183 retained the green background
instead of filling it; no pixel had alpha at most 10/255, but mean alpha was only 146.72/255.
Both the adapter and no-adapter images therefore fail the requested panorama completion.

The no-LoRA job took 735.346 s, including 462.015 s sampling. Peak allocated/reserved VRAM
was 3.41/3.82 GiB, peak backend RSS 21.50 GiB and minimum available RAM 8.44 GiB. The runner
stopped its backend. This is not an optimization recommendation: the adapter was removed
only to isolate its effect, and host conditions differed from the earlier run. Further full-model
trials were held after this comparison. No production setting or pinned model was changed.

Read-only comparison with ComfyUI `e3bee7ffcb7d6547ed0bcd15221792f3b8646b17` found the
64 latent means and standard deviations exactly equal to the pinned Diffusers VAE config.
`artifacts/panorama/reference/latent-conventions.json` retains the fetched source hashes and
comparison. The diagnostic parsed numeric literals; it did not import or execute upstream code.
This eliminates one suspected conversion mismatch, not the open fidelity failure.

The expanded version 1 import check exercised cached paint, a cached mask, an ordered
paint group, an independent camera handoff and an external image slot. Importing a wide
image recalculated the slot's vertical field of view from its bound dimensions. Its
saved source document retained the original pose. Chromium and the Tauri WebView each
exported and reopened all three variants. The results and PNGs are under
`artifacts/panorama/legacy-import-browser` and `artifacts/panorama/legacy-import-desktop`.
Malformed saved groups, strokes and lists returned validation errors before scene creation.
The focused legacy and API tests passed 31 cases. The frontend production build passed.

On November 18 the user requested meaningful character imagery for visual acceptance.
The new examples must show anime women in distinct situations, generated by Studio's
MOSS text-to-image workflow and then redrawn by Anima image-to-image with the literal
artist tag `@wagashi \(dagashiya\)`. Keep both images and their parent relationship for
each scene. The geometric fixtures continue to measure projection and the frozen lab
workloads retain their original inputs.

The first real Anima redraw, job 97, failed before its first denoising step. Under the
pinned Diffusers 0.43.0 the guider still called the removed `HookRegistry._set_context`.
The guider now supplies a Diffusers `CacheContext` for each pass, clears it at cleanup
and invalidates child registries when a benchmark removes hooks. The failed job remains
in the scratch store. The focused command
`python -m pytest backend/tests/test_step_cache.py -q --tb=short` in the repository's
conda environment passed 13 checks. The test audit retained the distinct CFG pass,
new-image reset, idle redraw, skip schedule, compile and hook removal checks.

## Character artwork used in the editor

Studio generated three 1024 × 1024 MOSS Base originals at 50 steps. In the gallery,
the agent opened each result, clicked Redraw, entered the artist tag and scene tags,
and submitted Anima at 30 steps and strength 0.6. Each saved redraw names the original
as its parent. The largest allocated GPU peak among the six successful jobs was 6.08 GiB.

| Scene | MOSS job / artifact | Anima job / artifact | Observed result |
| --- | --- | --- | --- |
| Rain at the station | 94 / 92 | 98 / 95 | The woman keeps her teal coat and umbrella beside the train. Both images show an open umbrella. |
| At the pottery wheel | 95 / 93 | 99 / 96 | The potter keeps both hands on the clay. The redraw gives the bowl a shallower rim and the hands less clay. |
| Lanterns on the river | 96 / 94 | 100 / 97 | The kneeling pose, violet yukata and glowing lantern remain visible. The far bank and bridge change. |

Each final illustration became the managed background of its own 180° scene. The editor
captured the station character, the potter's hands and the lantern on the water. The
first festival detail included the edge of the half-sphere. Narrowing the view to 60°
kept the final detail inside the artwork. Each unfolded export matched its Anima image
pixel for pixel. These framing checks use square illustrations. The 360° generation
failure recorded above remains open.

The six full-resolution WebP images in `assets/panorama/characters/` were decoded and
compared with the original RGBA pixels. The accompanying `provenance.json` records
the requests, seeds, source links, timings and hashes. The top row below shows MOSS
and the bottom row shows Anima.

![Three MOSS originals paired with their Anima redraws](panorama-characters.jpg)

## Rainy station at 2048 × 1024

Job 274 stopped during cold Qwen loading when available system RAM crossed the lab's
8 GiB floor. It saved zero generated artifacts. The prepared input, artifact 185, shows
the woman under a clear umbrella beside the train. Exactly 85.8025% of its pixels are
opaque green. Fill quality, output alpha and the wrap seam therefore remain unmeasured.

The selected diagnostic used the lossless Anima station redraw in a 100° square camera
view on a 360° canvas. The frozen case specifies seed 1234, 25 Euler steps, the panorama
adapter at 0.8 and caching off. To reproduce the input, decode
`assets/panorama/characters/station-anima.webp` with Pillow, convert to RGB and save
as PNG at the path in the manifest. The resulting SHA256 was
`07c634706cbce526951166096919e722530dfa8b9ee76275f7a568a982df4c6d`.

| Observed during the attempt | GiB |
| --- | ---: |
| Available system RAM before launch | 27.90 |
| Minimum available system RAM | 7.55 |
| Peak backend resident memory | 20.03 |
| Peak total device memory in use | 2.65 |

The attempt took 301.4 s including submission. The backend and sampler both stopped,
and the lab port had no listener afterward. The scratch database contained zero artifacts
for job 274. The 4 MP outpaint fidelity failure and the separate cache capacity limit
remain open.

The focused command at `893eca6` was
`python tools/lab.py --manifest docs/lab/panorama-station-2mp.manifest.json run --run 20261118-station-2mp`
in the repository's conda environment. The runner recorded one failed trial in one attempt.
The attempt counters are in the run's `results.jsonl`. The committed report records the
frozen model identities, verdict and process cleanup. [Lab report](../lab/results/20261118-station-2mp.json)

## Qwen loader memory on the station case

Job 277 completed the same frozen trial on commit `1076559`. The old loader read the
6.76 GiB transformer checkpoint before the 8.71 GiB encoder checkpoint and kept both
models resident. With the revised loader, Diffusers prepares the reference and encodes
the prompt, Studio drops the encoder and its offload hooks, then loads the transformer
and its outpaint adapter. Subsequent jobs reload those two components. The 0.63 GiB VAE
stays available across phases. Positional checkpoint reads give each CPU tensor its own
storage without mapping the complete file or copying an already matching tensor.

| Station trial | Before | After |
| --- | ---: | ---: |
| Available system RAM before launch, GiB | 27.90 | 29.50 |
| Peak sampled backend RSS, GiB | 20.03 | 17.44 |
| Minimum available system RAM, GiB | 7.55 | 10.98 |
| Completed sampling steps | 0 | 25 |
| Saved outputs | 0 | 1 |

The before column stops at the watchdog cutoff. The after column covers the complete job,
including tagging. Job 277 took 692.468 s, including 38.405 s of model loading, 380.829 s
of sampling and 202.740 s of tagging. Allocated and reserved GPU memory peaked at 1.90
and 2.09 GiB. The lab detected no spill and stopped its backend and sampler.
[Run report](../lab/results/20261118-station-staged-2mp.json)

The output retained the woman, umbrella and train in the center. The pure green disappeared,
but only 0.58% of the formerly green area reached alpha 245/255. A checkerboard shows
through most of the area where the platform, canopy and rails should continue. Across the
wrap seam the mean RGB jump on a gray matte was 7.32/255, against a median of 1.08/255
between neighboring columns. This image fails the requested fill and seam inspection.
[Pixel measurements](../lab/results/20261118-station-staged-2mp-pixels.json)

![Prepared input and generated output with the wrap seam at the edge and in the center](panorama-station-outpaint.jpg)

The agent opened job 277 in the running editor and used its result to create a 360° scene.
The lab shut down its backend before the first export finished. Reopening the saved result
with a new backend on the same isolated store produced a 2048 × 1024 PNG and camera frame
190 at 768 × 512, with zero browser page errors. The frame shows the woman's face, umbrella
and train. The exported panorama shows the scene's green background through the translucent
surroundings. Viewing the generated RGB channels alone revealed teal shading with small
reflections below the central image. Forcing opacity would not recover the missing station.

### Camera capture and repeat

The original capture programme ran its two baseline trials on the staged loader. Cold
job 286 completed in 736.539 s, with a 13.89 GiB backend peak and at least 13.15 GiB
available system RAM. The preceding loader's cold capture peaked at 21.85 GiB. Host
load and the amount of available RAM differed between runs. [Capture run](../lab/results/20261118-capture-staged.json)

Job 291, the repeat in the same backend, hit the 8 GiB floor. Its attempt record shows
19.17 GiB peak backend RSS and 7.67 GiB minimum available RAM. The lab stopped the backend
and sampler. There is no warm output or timing comparison. The ten unselected cases in
this programme did not run. Periodic stack and RSS samples in the run's `phase-memory.jsonl`
show encoding followed by transformer loading. Their six-second interval missed the
watchdog peak and cannot identify the allocation that crossed the floor.

Job 286 and the earlier job 253 share a frozen scene, seed and prompt. Their camera input
images differ at 28 of the 1448 × 1448 pixels, by one RGB level. After alignment, 49 of
the 1440 × 1440 pixels differ by one level. Their generated images have RGB mean absolute
difference 0.1815/255 and a maximum alpha difference of 16/255. A separate replay uses the
saved source artifact 163 directly to isolate the model loader from camera rasterization.

Job 292 replayed job 253's complete request and the identical source PNG on commit
`01d7fd2`. All 2,073,600 output pixels matched across all four channels. Cold backend
RSS peaked at 17.42 GiB, down from 21.85 GiB. The 25-step job took 329.165 s and
reserved 2.08 GiB of VRAM. Minimum available system RAM was 9.85 GiB. The difference
in whole-job time includes variable model loading and tagging. The new loader thus
preserved this edit's output while using less peak RAM. The repeated-job failure still
needs investigation. [Saved request](../lab/results/20261118-capture-staged-identical-input.json) ·
[Run report](../lab/results/20261118-capture-staged-identical.json) ·
[RGBA comparison](../lab/results/20261118-capture-staged-identical-pixels.json)

The three development commands ran in the repository's `ai-generation` conda environment.
The last one references managed artifact IDs in the original isolated store.

```powershell
python tools/lab.py --manifest docs/lab/panorama-station-2mp.manifest.json run --run 20261118-station-staged-2mp
python tools/lab.py --manifest docs/lab/panorama.manifest.json run --run 20261118-capture-staged --only panorama-capture-baseline
python tools/lab.py --manifest artifacts/panorama/capture-identical-input.manifest.json run --run 20261118-capture-staged-identical
```

The test cleanup pass folded success, encoder failure and sampling cancellation into the
phase-ownership test. It checks that failure offloads the active model before a traceback
can retain its GPU weights. The existing storage test now covers both a matching dtype
and a cast. The Wan, H3 and MOSS loader tests exercise the shared loader's contiguous
path. All distinct assertions remain. The focused command passed 50 tests in 22.02 s.

```powershell
python -m pytest backend/tests/test_qwen21.py backend/tests/test_panorama_generation.py backend/tests/test_video_wan.py backend/tests/test_video_h3.py::test_loader_maps_every_key_once_and_runs backend/tests/test_video_h3.py::test_loader_names_a_missing_key_in_the_file_spelling backend/tests/test_moss.py::test_the_int8_file_runs_as_the_vendored_model backend/tests/test_moss_charref.py::test_without_a_reference_the_stock_path_is_bitwise -q --tb=short
```

## Comparison with the author's two still workflows

In the pinned cutout graph, the first Studio shoots a square perspective view. Its `first_frame`
supplies both the reference to Qwen and the sampling dimensions. The second Studio inherits
the first scene and receives both the decoded edit and the original `sticker_state`. Studio's
managed capture records the geometry for this return. The roof edit demonstrated placement at
179° yaw and 20° roll, but its visible rectangular colour boundary failed inspection.
The upstream example itself saves version 2 state. Studio's file importer accepts legacy
version 1. Reconstructing a scene in Studio and reopening it exercises a different operation
from importing that example. [Pinned cutout graph](https://github.com/nomadoor/ComfyUI-Panorama-Stickers/blob/6db991a7ef077170ce51a2f32e29737678285183/example_workflows/qwen-image-2.1-panorama-cutout.json)

The outpaint example captures two sky stickers on opaque green. Its `first_frame` supplies
the image reference and output dimensions, and the decoded image feeds Save and Preview.
Neither a camera crop nor a separate mask goes into Qwen. The graph references two external
images, `denen.png` and `denen2.png`, which are absent from the pinned tree. Its prompt describes
two students in a low-poly rural landscape. The first station diagnostic used one square
anime illustration at the center. Both programs use the pinned model files, seed 1234,
25 Euler/simple steps, CFG 1 and adapter strength 0.8. The author's graph requests 4 MP.
The adapter card gives 2048 × 1024 as its tested size and describes the training images as
mostly realistic scenery. It does not establish a cause for the missing painted surroundings.
[Pinned outpaint graph](https://github.com/nomadoor/ComfyUI-Panorama-Stickers/blob/6db991a7ef077170ce51a2f32e29737678285183/example_workflows/qwen-image-2.1-360-erp-outpaint.json) · [Adapter card](https://huggingface.co/nomadoor/qwen-image-2.1-360-panorama-outpaint-lora)

The original lab classified a correctly sized PNG with RGB variation as a pass. Applied
retrospectively to the saved PNGs, the revised outpaint contract rejects both artifact 176
(4 MP village, 0.00% filled to two decimal places) and artifact 188 (2 MP station, 0.58%).
It counts pixels only where the actual input was opaque pure green. At least half of that area
must change colour and reach alpha 245/255. This catches a largely absent background.
Scenery, continuity and the seam still require visual inspection. The original run reports
retain the contracts under which they ran. [One-view station measurements](../lab/results/20261118-station-staged-2mp-pixels.json)

### Two-view station diagnostic

The passenger view and the new attendant view use the two sticker poses read directly from
the pinned graph. The original station prompt, model files, seed and controls remain fixed.
The new illustration and the placement of both references changed together. These are two
artistically related views of a station, drawn independently.

| Reference | Center crop from 1024² | Yaw, pitch | Horizontal, vertical field of view |
| --- | --- | --- | --- |
| Passenger and train | 1024 × 606 | −9.02°, −1.83° | 87.58°, 59.13° |
| Attendant and shelter | 729 × 1024 | 163.60°, −20.96° | 52.98°, 70.02° |

In the gallery, job 293 generated a station attendant with MOSS Base at 50 steps and seed
1944231394. Redraw job 294 used artifact 202 as its parent, Anima at 30 steps and strength
0.6, seed 279365462 and the literal artist tag `@wagashi \(dagashiya\)`. Both show the
attendant, yellow flag, wet platform and wooded hills. The redraw moves the red signal
and changes the station lighting. Both 1024² originals are retained as lossless WebP.
[MOSS](../../assets/panorama/characters/station-attendant-moss.webp) · [Anima](../../assets/panorama/characters/station-attendant-anima.webp)

To reproduce the two frozen fixture PNGs, decode `station-anima.webp` and
`station-attendant-anima.webp` under `assets/panorama/characters/` to RGB. With Pillow,
crop at boxes `(0, 209, 1024, 815)` and `(147, 0, 876, 1024)` respectively and save as
PNG at the paths in the manifest. Both crops retain their original pixels.
[Two-view manifest](../lab/panorama-station-two-views.manifest.json)

Job 298 used the pinned Qwen weights on the RTX 3080. The two illustrations covered only
13.38% of the canvas (the one-view station covered 14.20%). Of the remaining green area,
99.99% became nearly opaque and changed colour. Looking between the pictures shows platform
lights, rails and buildings on one side and a station sign and wooded hills on the other.
The job took 366.817 s, with 2.09 GiB peak reserved VRAM, 17.34 GiB peak backend RSS
and at least 11.18 GiB available system RAM. The two-view result demonstrates that this
configuration can fill the scene. It does not isolate which input difference produced the
improvement. [Run report](../lab/results/20261118-station-two-views.json) · [Full panorama and four camera views](panorama-station-two-views.jpg)

At yaw 180° a straight vertical break cuts through the yellow sky, hillside and rails.
Across that join the mean RGB difference was 32.08/255, while even the strongest adjacent
column pair elsewhere averaged only 11.83/255. The run report's pass is for the fill-only
contract frozen at the time. The current outpaint and seam contracts also reject a wrap
whose mean jump on a neutral gray matte exceeds every interior column jump by more than
one 8-bit level. Artifact 207 fails this check. The check detects an exceptionally strong
join. A misplaced rail or a change of drawing style can still require visual inspection.

The browser opened job 298's result as a new scene. The agent set the seam width to 256 px
and blur to 24 px, then submitted native Qwen seam repair at seed 123 and 25 steps. Job 302
used rolled image 208 and its saved mask 210. It finished in 339.104 s. The source and
result align after undoing the saved 1024 px roll. The mean join difference fell to
3.19/255 against a median interior difference of 3.28/255. Of 307,200 pixels touched
by the feathered mask, 282,521 changed. Every pixel outside it matched across all four
channels. The sky and hillside now continue through the wrap. The train and passenger
remain visible on the opposite side. The rails still change direction awkwardly near
the shelter. [Same camera before and after seam repair](panorama-station-wrap.jpg)

The browser driver initially stopped while downloading the finished result. Reopening
the same job completed the image readback, a new result scene, camera capture 212
at 180° and PNG export with zero browser page errors. The saved lossless WebP decodes
to the same RGBA pixels as the 2048 × 1024 editor export. The export passes both
the fill and wrap checks against input 206. All owned servers were stopped.
The original 4 MP single-view failure, unmasked capture boundary and repeated-job
memory failure remain open. [Full-resolution editor export](panorama-station-final.webp)

## Two-view station at the upstream 4 MP size

The user selected the two saved station views for the 4 MP comparison. The frozen
workload changes the ERP and expected PNG dimensions from 2048 × 1024 to 2880 × 1440.
Both references, crops, sticker poses, prompt, model files, package versions, seed 1234,
25 Euler/simple steps and adapter strength 0.8 match the 2 MP case. Condition caching
is off in both. The comparison uses the raw outpaint from each job before any seam repair.
The original 4 MP single-view case remains in its own programme.
[Frozen station workload](../lab/panorama-station-two-views-4mp.manifest.json)

Job 309 finished all 25 steps on the RTX 3080. Both figures survived, but the model
left the space between them almost transparent. In the originally green region, the
median alpha was 12/255. Inspecting the RGB channels alone showed a green grid there.
The station did not continue around the camera. [Raw 4 MP image with original alpha](panorama-station-four-mp.webp)

| Raw two-view outpaint | 2048 × 1024, job 298 | 2880 × 1440, job 309 |
| --- | ---: | ---: |
| Originally green pixels replaced with nearly opaque color | 99.99% | 0.29% |
| Mean RGB jump across wrap, on gray (levels out of 255) | 32.08 | 5.67 |
| Strongest interior jump on the same matte | 11.83 | 4.66 |
| Elapsed time, including tagging | 366.817 s | 1022.072 s |
| Backend peak resident RAM | 17.34 GiB | 17.20 GiB |
| Minimum available system RAM | 11.18 GiB | 12.16 GiB |
| Peak allocated / reserved VRAM | 1.90 / 2.09 GiB | 3.41 / 3.82 GiB |

The smaller 4 MP wrap jump reflects the nearly empty image. Both raw images failed
the wrap check. Neither job registered GPU memory spill. The lab recorded the 4 MP
trial as a failure and stopped its backend. [Run report](../lab/results/20261118-station-two-views-4mp.json) · [Measurements and browser receipt](../lab/results/20261118-station-two-views-4mp-pixels.json)

In the browser the agent opened artifact 218 as a new scene, reloaded it, exported
the PNG, and captured the four views below. The passenger and the shelter are visible
at their saved directions. The two views between them show the green background. The
browser recorded zero page errors. The raw WebP linked above decodes to the exact
RGBA pixels of artifact 218. [Input, raw output and four editor captures](panorama-station-four-mp.jpg)

Compositing the result over the green scene made the editor export opaque. A median
exported fill pixel was RGB (2, 252, 2), close enough to the key to look green. The
original exact-color check counted that tint as replacement. The lab now counts a
replacement only if alpha reaches 245 and at least one RGB channel differs from the
key by more than five levels. Rechecking the saved pixels rejected both the raw 4 MP
image and its export (2.27% fill). The repaired 2 MP export still passes. Raw and
exported imagery can pass simple numerical checks while having poor scene geometry.

Both prepared inputs were fully opaque. On the saved PNGs the pinned vision processor
produced 2,048 merged image tokens at 2 MP and 4,050 at 4 MP, as expected from the
full input dimensions. A CPU check compared the initial noise from the installed Diffusers 0.43.0 pipeline
with the pinned reference sampler's CPU float32 draw, cast to BF16 and packed for
the same latent grid. At seed 1234 all 1,036,800 values matched. This rules out a
different initial noise draw in that check. The stage responsible for the lost fill,
unmasked capture edges, and the earlier repeated-job memory failure remain open.
[Reference sampler](https://github.com/Comfy-Org/ComfyUI/blob/e3bee7ffcb7d6547ed0bcd15221792f3b8646b17/comfy/sample.py)

Focused development commands in the repository's conda environment:

```powershell
python tools/lab.py --manifest docs/lab/panorama-station-two-views-4mp.manifest.json run --run 20261118-station-two-views-4mp
python -m pytest backend/tests/test_lab.py -k 'panorama or outpaint_contract or wrap_contract or a_run_refuses_an_unfrozen_or_changed_manifest' -q --tb=short
```

The lab reported one failed trial. The focused tests passed 6 checks with 185
deselected. The existing fill-area regression now also checks tint from flattening
over green. The separate wrap and missing-reference checks remain applicable.

### Station VAE reconstruction at both sizes

The user selected a trace of the native image encoder and decoder. The input was the
saved, fully opaque station from editor job 302. For the larger case Pillow resized that
same image to 2880 × 1440 with Lanczos. Each reconstruction was compared to its own
input at the same size. The diagnostic verified the weight hash and used Studio's
tiled BF16 Qwen VAE on the RTX 3080, with Diffusers reference preprocessing, posterior
mode encoding, latent normalization and inverse normalization, decoding and RGBA
postprocessing. Both traces recorded zero denoising steps.

| Filled station input | Mean absolute RGB error (out of 255) | Output pixels with alpha ≥245 | Alpha range | Encode / decode | Peak reserved VRAM |
| --- | ---: | ---: | ---: | ---: | ---: |
| 2048 × 1024 | 2.31 | 99.970% | 195–255 | 8.76 / 19.52 s | 0.510 GiB |
| 2880 × 1440 | 2.13 | 99.976% | 191–255 | 12.09 / 38.19 s | 0.537 GiB |

From yaw 77°, both reconstructions show the curving rails, post and wet platform
between the two source illustrations. From −9°, both retain the passenger, umbrella
and train lights. The rightmost column shows the actual failed generation, composited
over gray to expose its missing content.
[Same camera views across all four images](panorama-station-vae-trace.jpg) · [Reconstruction measurements](../lab/results/20261118-station-vae-trace.json)

A third trace used the exact prepared PNG from job 309, verified against its saved hash.
Of the 3,592,182 pixels that started opaque green, 99.950% retained alpha ≥245.
Their median alpha was 254/255 and their mean absolute RGB error was 2.30/255. In
job 309's generated result the median alpha over those same pixels was 12/255.
The isolated VAE round trip reproduced neither the transparency loss on the prepared
input nor a missing platform on the filled input. Job 309 retained its final PNG
only. These runs cannot attribute the failure to a particular conditioning or denoising
step, or establish how the decoder responds to that job's generated latents.
[Prepared-input measurements](../lab/results/20261118-station-vae-job309.json)

The diagnostic uses the lab model directory and writes its PNGs and JSON to
`artifacts/panorama/station-vae-trace/`. The second command also needs the
input PNG saved by the two-view 4 MP lab trial. The selected Qwen tests passed
4 checks, with 7 deselected. The diagnostic's GPU checks cover latent shape,
finite values, output dimensions, RGBA and the two recorded VAE phases.

```powershell
conda run --no-capture-output -n ai-generation python tools/trace_panorama_vae.py
conda run --no-capture-output -n ai-generation python tools/trace_panorama_vae.py --job-309
conda run --no-capture-output -n ai-generation python -m pytest backend/tests/test_qwen21.py -k 'reference_zero or only_the_active_qwen_phase' -q --tb=short
```

### Denoising trace of the 4 MP station

The user selected one replay of job 309. The diagnostic calls the native Qwen engine
with the original input PNG, the frozen prompt and seed, and the same model files,
package versions, sampling schedule and adapter strength. It checks the source PNG
and the original output against their recorded SHA256 values. The separate process
uses the lab memory watchdog. Its timings exclude the Studio queue and post-job tagging.

At each Euler step the diagnostic retains the model's predicted clean latent,
`sample - sigma * velocity`, while the scheduler advances its ordinary noisy sample.
The early images are estimates of the eventual output. The last estimate must equal
the actual final latent. The VAE decodes the saved estimates after sampling releases
the transformer, so intermediate previews never become inputs to the next step.

All 4,147,200 pixels in the replay matched job 309 in all four channels. Sampling
took 612.65 s. PyTorch peaked at 3.41 GiB allocated and 3.82 GiB reserved. The
trace process peaked at 11.86 GiB resident RAM and available system RAM stayed
above 16.88 GiB. Per-process GPU shared-memory counters were unavailable in this
trace. These timings and process measurements apply to the diagnostic invocation.

The first predicted image already shows the two reference illustrations separated by
green. In the camera view at yaw 77°, the platform is absent. At step 5 the drawings
are sharper, while the surrounding area shows almost entirely as checkerboard. Viewing
the RGB channels without alpha reveals a green grid. The six inspected full panoramas
show no rails or platform joining the drawings.

| Denoising step | Median alpha in the original green area (0–255) | Nearly opaque, non-key fill |
| ---: | ---: | ---: |
| 1 | 83 | 0.00% |
| 5 | 13 | 0.13% |
| 10 | 11 | 0.25% |
| 15 | 12 | 0.28% |
| 20 | 12 | 0.30% |
| 25 | 12 | 0.29% |

A 128 × 128 patch between the views was also decoded at **every** step. It lies entirely
in the original green area, inside the unblended portion of a single decoder tile.
Its median alpha fell from 82 to 44, 21, 15 and 12 over steps 1–5. It stayed between
11 and 12 through step 25. All six full decodes matched the corresponding patch
byte for byte. Decoding the saved step-25 prediction also reproduced the final PNG.
The observed failure is present in the first prediction and persists in the final
image. This single replay cannot distinguish a problem with reference conditioning
from the model's learned response to this scene at 4 MP. Native 4 MP quality remains open.
[Checkpoint images and opacity curve](panorama-station-denoising.jpg) · [All 25 measurements](../lab/results/20261118-station-denoising-trace.json)

These commands use the isolated lab data directory and its environment file. The
first writes one set of checkpoints to a fresh `artifacts/panorama/station-denoising-trace/`.
The second decodes those files without another sampling run. The focused tests cover
the scheduler, reference alignment, model handoff, lab watchdog and fill contract.

```powershell
conda run --no-capture-output -n ai-generation python tools/trace_panorama_denoising.py run
conda run --no-capture-output -n ai-generation python tools/trace_panorama_denoising.py decode
conda run --no-capture-output -n ai-generation python -m pytest backend/tests/test_qwen21.py backend/tests/test_lab.py -k 'simple_schedule_matches or only_the_active_qwen_phase or reference_zero or the_watchdog_needs or outpaint_contract' -q --tb=short
```

### Five steps with a smaller station reference

The user selected a reference-resolution diagnostic. It takes job 309's saved
2880 × 1440 prepared image and downsamples it to 2048 × 1024 with Lanczos for
both Qwen reference encoders. The target remains 2880 × 1440. The worker checks
the vision input dimensions, the VAE reference tensor and the target latent
shape during the run. It uses the frozen weights, prompt, seed 1234, 25-step
Euler/simple schedule and LoRA strength 0.8. It stops immediately after saving
the fifth prediction. The upstream-size reference and its saved trace remain
the baseline for this experiment.

| Step | Platform median alpha, original reference | Platform median alpha, smaller reference |
| ---: | ---: | ---: |
| 1 | 82 | 165 |
| 2 | 44 | 187 |
| 3 | 21 | 223 |
| 4 | 15 | 236 |
| 5 | 12 | 241 |

At step 5, the nearly opaque, non-green fraction of the 3,592,182 originally green
pixels increased from **0.13% to 68.24%**. Their median alpha increased from 13
to 253 out of 255. All five predictions used the same sigma as their baseline
counterparts. The saved platform patch matched the corresponding full-frame pixels
at steps 1 and 5 for both reference sizes.

With the smaller reference, the fifth prediction shows a canopy above the woman
and train, track beside them, a dark hillside and reflections on the opposite side.
The attendant remains visible at the shelter. The space between the views is still
blurry. At 180° the shelter meets a different hillside and sky abruptly. On a gray
matte the wrap jumps 30.11/255 against a strongest interior jump of 5.24/255.
The smaller reference improved early fill for this station and seed. Final detail,
seam continuity and final fill with that reference remain unmeasured.
[Matched predictions and camera views](panorama-station-reference-resolution.jpg) · [Five-step measurements](../lab/results/20261118-station-reference-resolution.json)

Sampling the five steps took 95.04 s. Peak process RSS was 17.44 GiB, minimum
available system RAM was 13.14 GiB, and peak allocated/reserved VRAM was
2.64/3.08 GiB. Checkpoint decoding ran separately. The opt-in experiment uses the
trace helper in an isolated worker. It leaves the regular Studio path and original
4 MP acceptance case in place.

```powershell
conda run --no-capture-output -n ai-generation python tools/trace_panorama_denoising.py run --small-reference
conda run --no-capture-output -n ai-generation python tools/trace_panorama_denoising.py decode --small-reference
conda run --no-capture-output -n ai-generation python -m pytest backend/tests/test_qwen21.py backend/tests/test_lab.py -k 'simple_schedule_matches or only_the_active_qwen_phase or reference_zero or the_watchdog_needs or outpaint_contract' -q --tb=short
```

The focused tests passed 7 checks with 195 deselected. The trace checked the
dimensions and stopping point on the GPU, and independent PNG readback verified
the reported opacity and fill. Server-owned final verification remains pending.

### Final station panorama with a 2048 × 1024 reference

One full run used job 309's prepared station image, pinned Qwen weights, seed 1234,
LoRA strength 0.8 and all 25 Euler/simple steps. The diagnostic downsampled only
the reference for the vision encoder and VAE. The output was 2880 × 1440. All five
initial checkpoint files matched the earlier short run byte for byte, and the final
predicted clean latent matched the scheduler's final sample. This reference size is
an experimental departure from the pinned graph's same-size reference and target.

| Raw output on the same scene and seed | Nearly opaque fill of the original green area | Platform median alpha | Wrap jump / strongest interior jump (0–255) |
| --- | ---: | ---: | ---: |
| 2880 × 1440 reference, step 25 | 0.29% | 12 | 5.67 / 4.66 |
| 2048 × 1024 reference, step 5 | 68.24% | 241 | 30.11 / 5.24 |
| 2048 × 1024 reference, step 25 | 99.96% | 255 | 48.57 / 14.27 |

The final raw image filled 3,590,824 of 3,592,182 keyed pixels. In Studio's
passenger view the face, red hair clip, umbrella handle and train lights are distinct.
At 77° the frame now shows rails, sleepers, fencing and a wooded slope. The opposite
view shows reflections that read as standing water across much of the walkway. At
180° a straight vertical join cuts through the sky, wires, hillside and track beside
the attendant. The panorama passes the fill criterion and fails the wrap criterion.
[Input, step 5, export and four camera captures](panorama-station-small-reference-full.jpg)

The agent imported the raw PNG as the background of a new 360° Studio scene, set
the width to 2880 and the matte to the source green, saved it, reloaded it and
exported the PNG. The editor captured four 768 × 512 views with pitch −10°, roll
0° and a horizontal field of view of 78°. The browser reported zero page errors.
The export's wrap jump was 48.55/255 against 14.28/255 for the strongest interior
jump. Its pixels matched an independent green composite exactly at 4,147,035 of
4,147,200 positions, with a maximum difference of one channel level. The linked
WebP reproduces all exported pixels exactly. [Full-resolution Studio export](panorama-station-small-reference-full.webp) · [Measurements and capture identities](../lab/results/20261118-station-small-reference-full.json)

Sampling took 376.56 s on the RTX 3080, compared with 612.65 s in the matched
full-size-reference trace. Peak process RSS increased from 11.86 to 17.42 GiB.
Available system RAM stayed above 13.86 GiB in the new run. PyTorch peaked at
2.64 GiB allocated and 3.14 GiB reserved, with 5.73 GiB peak GPU use across the
device. Each trace ran once in a fresh worker. Repeated-job RAM and original 4 MP
fidelity remain open.

```powershell
conda run --no-capture-output -n ai-generation python tools/trace_panorama_denoising.py run --small-reference-full
conda run --no-capture-output -n ai-generation python -m pytest backend/tests/test_qwen21.py backend/tests/test_lab.py -k 'simple_schedule_matches or only_the_active_qwen_phase or reference_zero or the_watchdog_needs or outpaint_contract or wrap_contract' -q --tb=short
```

The focused checks passed 8 tests with 194 deselected in 18.68 s. The scheduler,
reference alignment, phased model loading, watchdog, alpha and wrap tests each
cover a distinct behavior. Server-owned final verification remains pending.

### Masked repair of the 4 MP station seam

Job 332 left a visible vertical cut in the station at 180°. In the matched camera
captures the attendant and platform shelter stay in place, but the overhead wires,
hillside and rails still end abruptly in the middle of the view. The measured RGB
jump at the exact wrap fell from 48.55 to 6.66 on the 0–255 scale. The strongest
jump moved one pixel to the left and measured 39.43, against 14.28 for the
strongest column pair away from the join. The 4 MP seam repair failed visual
acceptance. [Before and after at 180°](panorama-station-seam-4mp.jpg) · [Full-resolution Studio export](panorama-station-seam-4mp.webp)

The agent reopened the saved station in Studio, set a 256 px band, offset 0 and
24 px blur, and submitted one native Qwen seam edit at seed 123 and 25 steps.
The queue used the full 2880 × 1440 rolled source (artifact 238) and its feathered
mask (240). After undoing the recorded 1440 px roll, the input matched all
4,147,200 pixels of the preceding editor export. The repair changed 401,070 of
432,000 pixels inside the feathered band. Every RGBA channel at all 3,715,200
pixels outside it matched the input, both in the model result and in the new
Studio export. The reopened result scene supplied a 768 × 512 capture with the
original yaw 180°, pitch −10°, roll 0° and horizontal field of view 78°. The
browser reported zero page errors and both owned servers stopped.

The RTX 3080 job took 678.09 s including tagging, with 492.46 s spent sampling.
PyTorch peaked at 3.41 GiB allocated and 3.82 GiB reserved. Device-wide use
reached 6.81 GiB. Sampling the backend process after submission observed up to
12.88 GiB resident RAM and at least 15.74 GiB available system RAM. The earlier
repeated-job memory failure and original upstream-size outpaint remain open.
[Job, mask, camera and pixel measurements](../lab/results/20261118-station-seam-4mp.json)

The previous lab check accepted this result because it treated the displaced cut
as an interior edge. The corrected check compares the wrap and the immediately
adjacent column pair on each side against the remaining interior pairs. It rejects
both the raw repair and the downloaded export. The earlier 2 MP station repair
still passes the same check. The focused regression covers shifts in both
directions, a strong interior edge, transparency and the disabled check.

```powershell
conda run --no-capture-output -n ai-generation python -m pytest backend/tests/test_lab.py backend/tests/test_panorama.py backend/tests/test_panorama_generation.py -k 'wrap_contract or seam_preparation_is_reversible or native_mask_and_alignment or outpaint_contract' --tb=short -q
```

The focused run passed 9 tests with 211 deselected in 3.27 s. Server-owned final verification remains pending.

### A 2 MP seam patch on the saved 4 MP station

The patch passed the lab's fill and wrap checks after Studio exported it at
2880 × 1440. In the matched 180° capture, the sky transition is softer, but the
overhead wires still break and the rail from the shelter ends abruptly against
foliage. The patch therefore fails visual acceptance for a continuous station.
[Same camera before and after](panorama-station-patch-2mp.jpg) · [Full-resolution Studio export](panorama-station-patch-2mp.webp)

| Studio export | Strongest jump at the wrap or one pixel to either side (0–255) | Pixels changed outside the 4 MP mask |
| --- | ---: | ---: |
| Original station, artifact 229 | 48.55 | 0 |
| Direct 4 MP repair, artifact 244 | 39.43 | 0 |
| Transferred 2 MP patch, artifact 253 | 2.73 | 0 |

Job 340 used the original export, artifact 229. The diagnostic rolled it by
1440 px, resized it with Lanczos to 2048 × 1024, and reversed the roll by 1024 px.
In the Studio editor, the agent imported that copy and submitted one native seam
edit with the same prompt, seed 123 and 25 steps as job 332. Its 256 px band and
24 px blur were specified in the smaller image's pixels. The managed result
preserved all 1,789,952 pixels outside its feathered mask.

For the transfer, the diagnostic rolled the 2 MP result to put the join in the
middle, enlarged it with Lanczos to 2880 × 1440 and composited it on the scene's
green matte. It blended this patch onto the rolled original through the exact
saved 4 MP mask (artifact 240), then reversed the original roll. Studio imported
the patched PNG as a new scene. After reloading it, the agent captured the same
768 × 512 view and exported artifact 253. All 3,715,200 pixels outside the mask
matched the original across RGBA in both the transfer and the export. Inside the
band, 406,743 of 432,000 pixels changed. Even the strongest column jump anywhere
in the band was only 7.55/255, below the 14.28/255 elsewhere in the image.
The lossless WebP reproduces the exported pixels exactly.

The GPU job took 353.2 s, including 202.1 s sampling, versus 678.1 s total for
the direct 4 MP repair. PyTorch reserved 2.09 GiB at peak and device-wide GPU use
reached 4.90 GiB. During monitoring, backend RSS peaked at 10.76 GiB and available
system RAM stayed above 17.68 GiB. The browser recorded zero page errors and both
owned servers stopped. These are single-job measurements. Original 4 MP fidelity
and repeated-job memory remain open. [Run and pixel measurements](../lab/results/20261118-station-patch-2mp.json)

The focused seam, wrap, fill and alignment command above passed 9 tests with
211 deselected in 0.52 s. Server-owned final verification remains pending.

### Interrupted masked camera edit of the station track

Job 347 produced no edited frame. The agent duplicated the patched 4 MP scene in
Studio and painted four spherical mask strokes over the broken wires and rails.
It captured the saved 768 × 512 view at yaw 180°, pitch −10°, roll 0° and a 78°
horizontal field of view. The RGBA capture matched the preceding inspection frame
pixel for pixel. The mask selected 55,923 of 393,216 pixels and excluded the
attendant. The browser selected masked capture editing with seed 123 and 25 steps.
[Captured view and submitted mask](panorama-station-camera-mask.jpg)

The job progress counter stayed at zero before the watchdog requested cancellation
and the isolated backend stopped. Available system RAM had fallen from 24.9 GiB
at the first job poll to 7.74 GiB, below the 8 GiB floor. Across 38 independent
samples, the backend reached 17.47 GiB RSS and device-wide GPU use reached
3.86 GiB. The queue had no phase timings at shutdown. These samples establish host
memory pressure but cannot identify the allocation or model phase responsible.

Before restart, the scratch database held one running job, progress zero, and no
output for job 347. Normal Studio startup marked it failed with error
`interrupted`. The browser reopened the capture and its mask, artifacts 254 and
255, and verified the scene had no returned sticker. Rail and wire continuity
after a camera edit, reinsertion and post-edit pixel preservation remain unmeasured.
[Request, memory samples and recovery result](../lab/results/20261118-station-camera-edit-interrupted.json)

```powershell
conda run --no-capture-output -n ai-generation python -m pytest backend/tests/test_panorama_api.py::test_saved_paint_mask_preview_and_seam_outputs backend/tests/test_panorama_generation.py::test_native_mask_and_alignment_keep_geometry_and_processing_receipt backend/tests/test_lab.py::test_the_watchdog_needs_progress_backend_work_or_disk_reads_to_stay_alive -q --tb=short
```

The focused tests passed 4 cases in 15.01 s. Server-owned final verification remains pending.

### Preserving the area outside a returned camera mask

Exporting the unchanged 768 × 512 station capture as an opaque sticker changed 169,748
pixels outside its projected mask. Reprojection sampled the captured background a second
time. Studio now makes the zero-mask pixels transparent when rendering a native masked
result as a returned sticker. The generated image retains its original pixels in the
gallery. Feathered pixels retain the blend already applied by the generation pipeline.

The check recreated the saved station, its camera and its four mask strokes in a temporary
store. Both capture and mask matched the saved inputs pixel for pixel. The check used the
unchanged capture as the edit fixture and exported through the production API. All
4,100,141 pixels outside the mask matched the original 2880 × 1440 panorama across RGBA.
This measures projection. The appearance of the repaired rails and wires still requires a
generated result. [Station pixel comparison](../lab/results/20261118-station-camera-mask-projection.json)

```powershell
conda run --no-capture-output -n ai-generation python -m pytest backend/tests/test_panorama_api.py backend/tests/test_panorama_generation.py::test_native_mask_and_alignment_keep_geometry_and_processing_receipt -q --tb=short
```

The focused check passed 22 cases in 27.46 s, including a feathered mask across the wrap,
a changed background and an unchanged gallery image.

### Traced native camera retry on the station

Job 348 completed, but the station still fails visual inspection. The camera now shows a
foreground rail, sleepers and ballast. They meet the foliage at the rounded brush edge and
do not join the track beside the shelter. The new overhead lines still end in the sky and
hillside. The attendant and yellow flag are intact. These defects are already visible in
the native masked result before reinsertion. [Camera before, mask, edit and reopened view](panorama-station-camera-edit.jpg) · [Lossless 2880 × 1440 export](panorama-station-camera-edit.webp)

The browser reopened the saved scene and capture. The SHA256 of both the input and mask
matched job 347, as did every queue request field, including seed 123, the prompt and 25
steps. Only one new job reached the queue. The RTX 3080 run started with 30.34 GiB of
available system RAM. It completed in 164.57 s with 73.05 s in sampling and 49.03 s in
tagging. Peak PyTorch allocation and reservation were 0.65 and 0.74 GiB respectively.

| Phase | Highest observed backend RSS (GiB) | Lowest observed available system RAM (GiB) |
| --- | ---: | ---: |
| Load VAE and pipeline | 1.59 | 28.38 |
| Load text encoder | 9.78 | 20.03 |
| Text encoding | 10.70 | 18.70 |
| Load transformer | 13.72 | 15.48 |
| VAE encoding | 13.87 | 15.32 |
| Sampling | 9.48 | 19.85 |
| VAE decoding | 9.50 | 20.53 |
| Tagging | 9.52 | 20.11 |

The backend recorded phase transitions and sampled memory at a nominal 250 ms interval.
The smallest observed RAM headroom was during VAE encoding. At queue completion, backend
RSS was 4.60 GiB and available system RAM was 24.68 GiB. Job 347 had no phase trace. This
one successful retry leaves the cause of that interruption and repeated-job reliability open.

Studio reinserted artifact 256 with the saved camera at yaw 180°, pitch −10° and horizontal
field of view 78°. The browser reloaded the scene, recaptured it as artifact 257 and exported
artifact 259. All 337,293 pixels outside the original camera mask and all 4,100,141 pixels
outside its projected export mask matched their originals across RGBA. Inside the export
mask, 46,936 of 47,059 pixels changed. Comparing the reopened camera directly with the
native result, all opaque pixels matched. The differences were confined to 666 partially
transparent pixels composited over the background, with at most two RGB levels of change.
The lab size and wrap checks passed, and the browser recorded zero page errors.
[Request, phase measurements and pixel checks](../lab/results/20261118-station-camera-edit.json)

The pinned cutout graph connects the full decoded image (node 8) to the second Studio
node (103) along with the capture geometry (node 105). Job 348 used Studio's optional
mask to composite the decoded image with the original capture. Only that composite was
saved, so this retry cannot show whether a continuous rail existed outside the selected
area in the full decoded image. [Pinned cutout graph](https://github.com/nomadoor/ComfyUI-Panorama-Stickers/blob/6db991a7ef077170ce51a2f32e29737678285183/example_workflows/qwen-image-2.1-panorama-cutout.json)

```powershell
conda run --no-capture-output -n ai-generation python -m pytest backend/tests/test_panorama_api.py::test_reopened_masked_return_only_covers_selected_pixels backend/tests/test_panorama_generation.py::test_native_mask_and_alignment_keep_geometry_and_processing_receipt -q --tb=short
```

The focused checks passed 3 cases in 1.61 s. Server-owned final verification remains pending.

### Full camera edit with the same station input

Job 352 shows two continuous rails and sleepers running from beside the shelter to the
lower-right foreground. The wires extend beyond the former brush strokes. Applying the
saved mask to this full edit reproduced job 348 exactly in all 393,216 RGBA pixels.
The rounded cut through the ballast came from clipping the edit to that mask.
[Original capture, masked edit and full edit](panorama-station-full-camera-comparison.jpg) · [Lossless full camera](panorama-station-full-camera.webp)

The browser reopened scene revision 3 and selected the **original capture** (artifact 254).
The source and old mask matched their previous SHA256 hashes. The browser disabled masked
editing and submitted the same prompt, seed 123 and 25 steps. The change from revision 2
records the preceding reinsertion. Both jobs used the same 768 × 512 model input. Studio
saved artifact 260 with artifact 254 as its only parent. The browser reopened the result
with zero page errors.

The Studio preview API projected artifact 260 with the saved 78° camera geometry and
viewed the result at 108°, alongside the saved scene at the same wider angle. The rails
stop against the rectangular return boundary and miss the rails below it. The shelter
and sky also show the frame edge. The full edit changed 337,034 of the 337,293 pixels
outside the old mask. Both previews were temporary. The scene retained its previous
revision and sticker after inspection. The full return fails panorama continuity.
[108° projection comparison](panorama-station-full-camera-wide.jpg)

This single cold-backend run started with 30.004 GiB available RAM and took 202.68 s,
including 92.20 s of sampling and 56.83 s of tagging. The phase trace observed peak backend
RSS of 10.70 GiB and minimum available RAM of 20.04 GiB during text encoding. PyTorch
recorded 0.65 GiB allocated and 0.74 GiB reserved at peak. The output passed the lab's
image-count, size and nonblank checks. Repeated-job memory reliability and the 4 MP
panorama's visual acceptance remain open. [Request, trace summary and pixel comparison](../lab/results/20261118-station-full-camera.json)

The same two focused pytest selectors used for job 348 passed 3 cases in 4.29 s.
Server-owned final verification remains pending.

### Guided 108° station edit

Job 357 drew rails, sleepers and ballast through the foliage, but the rails still stop at the
bottom of the return. A 126° preview on the clean station shows the existing foreground rail
between the two generated railheads. The sky wires and the shelter also change. The agent
retained artifact 265 as a camera image and left the return unsaved. [The rail junction enlarged 3×](panorama-station-guided-wide-join.png) · [Original and temporary return at 126°](panorama-station-guided-wide-return.jpg)

In Studio the agent duplicated the clean station scene with background 250, set the camera
to 108° at yaw 180°, pitch −10° and roll 0°, and saved a 768 × 512 capture (261). It matched
the same view rendered from the preceding 4 MP export across all RGBA pixels. Two painted
blue-gray strokes on the duplicate traced the shelter-side track toward the foreground
steel. The guided capture (263) differs from the clean one in 1,178 pixels, all within
the railway area. The receipt retains both the intended anchors in camera pixels and the
actual strokes saved by Studio. [Original, guides and result](panorama-station-guided-wide-camera.jpg) · [Lossless model input](panorama-station-guided-wide-input.webp) · [Lossless model output](panorama-station-guided-wide.webp)

The agent submitted one unmasked Qwen camera edit through the browser with seed 123,
25 steps and condition caching off. The browser reopened the result with zero page
errors. Two temporary Studio previews used the same clean 126° view, first on its own,
then with the generated image projected using the saved 108° camera. The projection
affected rows 76–435 in the 768 × 512 preview. The crop above shows the discontinuity
where row 435 meets the original scene below. The saved scene and its layers matched
before and after the preview.

The run took 130.05 s, including 66.69 s sampling. It started with 30.03 GiB available
RAM. VAE encoding had both the highest sampled backend RSS (17.48 GiB) and lowest
available RAM (13.39 GiB). Peak PyTorch allocation and reservation were 0.65 and
0.74 GiB. The lab's image-count, size and nonblank checks passed. The camera output
and the open panorama fidelity failure are recorded separately. [Request, measurements and guide coordinates](../lab/results/20261118-station-guided-wide.json)

```powershell
conda run --no-capture-output -n ai-generation python -m pytest backend/tests/test_panorama.py::test_capture_geometry_reinserts_each_pixel_at_its_original_ray backend/tests/test_panorama.py::test_sparse_brush_segments_join_across_seam_and_pole -q --tb=short
```

The focused checks passed 7 cases in 5.84 s. Server-owned final verification remains pending.

### Fitting the saved track to the original foreground

The fitted track reaches both foreground rails in the 126° station view. The full generated
return had cut off at the bottom of the camera rectangle. The local fit instead joins the
rails higher up, where the clean capture shows both railheads. The sleepers look narrow
in the middle of the bend and the overhead wires still break against the sky.
[Original, full generated return and fitted track at the same camera angle](panorama-station-fitted-track-comparison.png)

The experiment reused artifact 265. In the 768 × 512 capture, manually marked pairs of
railheads locate the source and destination track on successive rows. Shape-preserving
cubic interpolation connects those marks and maps the source rows to the destination rows.
The rail spacing sets the horizontal scale on each row. The layer uses a feathered edge
along the ballast and a shadow colour sampled from both ends of the original track.
The saved transparent PNG can be reinserted directly at the recorded camera pose.
[Return layer](panorama-station-fitted-track-layer.png) · [Control points and measurements](../lab/results/20261118-station-fitted-track.json)

In the clean station duplicate the agent captured the 108° view, uploaded that layer
through the returned-image control, reloaded, recaptured the view, and exported the
2880 × 1440 panorama. Layer 268 retained the geometry of capture 266. The original
scene and its revision matched before and after. The browser recorded zero errors,
the duplicate had zero generation jobs, and both owned servers stopped.
[Lossless Studio export, artifact 271](panorama-station-fitted-track.webp)

| Observation | Measurement |
| --- | --- |
| Foreground rail alignment in the 108° capture | Before fitting, the left rail missed by 3–6 px on three sampled rows and the right by 42–47 px on four. After fitting, both were within 1 px. The check locates the brightest smoothed pixel within 5 px of each marked railhead before feathering. It measures these fitted overlaps. |
| Shape of the sleepers | Four crosswise edges between the rails retained 42–53% of their original length. Their maximum measured departure from straight was 0.022 px under the coordinate transform. Compression is visible in the enlarged comparison. |
| 126° recapture, artifact 272 | 4,806 pixels changed, all within the projected layer in rows 299–409. The original foreground at the old rectangular boundary (row 435) and below matched exactly. |
| Full panorama | 22,703 of 4,147,200 pixels changed. Every pixel outside the projected alpha matched the original export. The lab's count, size, nonblank and wrap checks passed. |

This establishes a local geometric repair using existing generated pixels. The native 4 MP
outpaint fidelity failure and the repeated-job RAM failure remain open. The capture, alpha
and reopening tests cover distinct behavior and all seven cases passed in 41.59 s.
Server-owned final verification is pending.

```powershell
conda run --no-capture-output -n ai-generation python -m pytest backend/tests/test_panorama.py::test_capture_geometry_reinserts_each_pixel_at_its_original_ray backend/tests/test_panorama.py::test_transparent_edges_and_sticker_order_preserve_alpha_compositing backend/tests/test_panorama_api.py::test_capture_reopen_reinsert_preserves_saved_geometry_and_history -q --tb=short
```

### Which reference changes the 4 MP station prediction?

On job 309's station and seed, the first prediction follows the resolution of the
VAE reference grid. Keeping the original VAE grid and shrinking the image seen by the
vision-language model left the green field intact. Keeping vision at full resolution
and shrinking the VAE reference produced a diffuse, more opaque background. Holding
the VAE grid at 4 MP while removing detail above 2 MP kept the green field too. The
matched cases are visible across the panorama. Each thumbnail shows a first-step
prediction composited on the same gray. [Five matched previews](panorama-station-crossed-reference.jpg)

The pinned graph connects the Studio node's `first_frame` to both the Qwen reference
and the target-size input. The Qwen node requests resolution zero, so both encoders
see the original image rounded to multiples of 32. For this station that is already
2880 × 1440. A CPU probe stopped at the native text encoder's input and compared it
with the saved opaque reference (artifact 217) and the tokenizer files from the lab's
ComfyUI reference revision. Reversing vision patch packing recovered every normalized
RGB component within 0.00000006. All four normalized VAE input channels matched
exactly. The 4,147 input token IDs and every language-model rotary position matched
the expected sequence. Removing 14 system tokens left 83 text tokens, with the
reference inserted after eight. The 4,050 vision slots correspond to 16,200 spatial
reference tokens. These checks cover the encoder inputs and their positions. The
upstream example's two external images remain unavailable for an output comparison.
[Pinned graph](https://github.com/nomadoor/ComfyUI-Panorama-Stickers/blob/6db991a7ef077170ce51a2f32e29737678285183/example_workflows/qwen-image-2.1-360-erp-outpaint.json) · [Reference tokenizer and image-slot handling](https://github.com/Comfy-Org/ComfyUI/blob/e3bee7ffcb7d6547ed0bcd15221792f3b8646b17/comfy/text_encoders/qwen_image21.py)

| Vision-language input | VAE reference | Median platform alpha (0–255) | Median alpha across the entire green area | Whole predicted latent RMSE to the 4 MP / 4 MP control |
| --- | --- | ---: | ---: | ---: |
| 4 MP | 4 MP | 82 | 83 | 0 |
| 2 MP | 4 MP | 80 | 81 | 0.0178 |
| 4 MP | 2 MP | 162 | 156 | 0.5894 |
| 2 MP | 2 MP | 165 | 160 | 0.6025 |
| 4 MP | 4 MP grid, 2 MP detail | 87 | 85 | 0.0683 |

The two diagonal controls use saved predictions. For each crossed pair a fresh worker
on the RTX 3080 used the frozen input, weights, adapter, seed 1234 and the first sigma
of the same 25-step schedule. Each target stayed at 4 MP. Only the named branch
received the 2048 × 1024 Lanczos copy. The diagnostic resized the contiguous placeholder
span to fit the VAE grid and checked that every contextualized text vector survived
unchanged. The denoiser replaces that span with spatial reference latents. The
decoder reproduced the platform crop exactly from each full predicted frame.
The workers peaked at 17.09 and 10.70 GiB RSS respectively, with at least 13.82 and
20.23 GiB system RAM available during encoding and sampling. Both exited cleanly.
[Requests, measurements and output hashes](../lab/results/20261118-station-crossed-reference.json)

Shrinking the VAE reference changes both its encoded values and how many spatial
tokens the denoiser attends to. The last row holds the grid fixed to separate them.
The VAE received the 2048 × 1024 copy, upscaled with Lanczos back to 2880 × 1440,
so it kept the control's 4,050 reference slots and positions but only 2 MP of detail.
Vision stayed at 4 MP. Its 83 retained text vectors matched the 4 MP vision case
byte for byte. The prediction stayed close to the 4 MP control and kept the green
field: latent RMSE 0.068 against 0.589 for the shrunken grid. Loss of detail
therefore accounts for little of the shift. The smaller grid accounts for most of it,
either through the token count or because its positions no longer line up
with the 4 MP target. This run cannot distinguish those two. The fixed-grid worker
peaked at 17.26 GiB RSS with at least 9.94 GiB system RAM available, and exited
cleanly. None of these single-step traces predicts final quality. The earlier 25-step run with both
references reduced filled 99.96% of the green region but retained a visible seam.
Native 4 MP fidelity and same-process repeated-job memory remain open.

The following commands use the isolated lab data and environment. The CPU probe
expects `vocab.json`, `merges.txt` and `tokenizer_config.json` from the
[reference tokenizer directory](https://github.com/Comfy-Org/ComfyUI/tree/e3bee7ffcb7d6547ed0bcd15221792f3b8646b17/comfy/text_encoders/qwen25_tokenizer).
It checks all three file hashes.

```powershell
conda run --no-capture-output -n ai-generation python tools/trace_panorama_conditioning.py artifacts/panorama/reference/qwen25_tokenizer
conda run --no-capture-output -n ai-generation python tools/trace_panorama_denoising.py run --crossed-reference small-vision
conda run --no-capture-output -n ai-generation python tools/trace_panorama_denoising.py decode --crossed-reference small-vision
conda run --no-capture-output -n ai-generation python tools/trace_panorama_denoising.py run --crossed-reference small-vae
conda run --no-capture-output -n ai-generation python tools/trace_panorama_denoising.py decode --crossed-reference small-vae
conda run --no-capture-output -n ai-generation python tools/trace_panorama_denoising.py run --crossed-reference blurred-vae
conda run --no-capture-output -n ai-generation python tools/trace_panorama_denoising.py decode --crossed-reference blurred-vae
conda run --no-capture-output -n ai-generation python -m pytest backend/tests/test_qwen21.py backend/tests/test_lab.py -k 'simple_schedule_matches or only_the_active_qwen_phase or reference_zero or the_watchdog_needs or outpaint_contract or wrap_contract' -q --tb=short
```

Eight focused checks passed with 194 deselected in 8.16 s. The scheduler, phase
ownership, reference alignment, watchdog, fill and wrap checks guard separate
behaviors. Server-owned final verification remains pending.

### The whole 4 MP reference restores the rainy station

Studio encoded the outpaint reference in overlapping 256-pixel tiles. A tile in the
green area could contain only the key color. Its encoder could not attend to either
station drawing outside the tile. The VAE reconstruction test above showed that these
latents could reproduce green accurately. The loss of context is one explanation for
their different effect during denoising. The comparison isolates encoding the reference
in tiles as a whole, including its padding, attention and blending. It uses job 309's identical PNG,
4 MP reference and target, weights, prompt, seed, adapter strength and 25-step schedule.

| Rainy station at 2880 × 1440 | Tiled reference | Whole reference |
| --- | ---: | ---: |
| Median opacity in the green area at step 1 (out of 255) | 83 | 229 |
| Median opacity there after 25 steps | 12 | 255 |
| Nearly opaque non-green fill after 25 steps | 0.29% | 99.94% |
| Wrap jump / strongest interior jump (levels out of 255) | 5.67 / 4.66 | 5.81 / 9.46 |
| Peak allocated / reserved GPU memory (GiB) | 3.41 / 3.82 | 4.53 / 5.89 |

All 16,200 spatial reference tokens kept their positions. The text vectors matched
the full-resolution vision control byte for byte. The full run reproduced the short
run's first predicted latent exactly. The whole-reference worker peaked at 10.91 GiB
resident RAM and 8.66 GiB device-wide GPU use on the RTX 3080. The new trace also
used a single CPU copy of the text encoder weights. These fresh-worker measurements
do not settle the earlier same-backend capture memory failure.
[Frozen request, raw pixels, timings and Studio receipts](../lab/results/20261118-station-whole-reference.json)

Studio now encodes a still outpaint reference as one image. The encoder keeps its
convolutions and attention across the full field. Single-frame encoding can omit
the temporal cache. Computing channel normalization in horizontal bands bounds its
FP32 temporary tensors. The decoder still uses its original tiles. The diagnostic
checked every posterior value on a 256 × 256 station crop against the native encoder.
Two earlier full-frame attempts reached the 6 GiB allocator limit during normalization.
The successful run applied the row calculation directly to the offloaded modules.

The agent imported the result in an isolated Studio, saved and reopened the scene,
exported the PNG, and captured the passenger, platform, wrap and opposite views.
Both raw output and export passed the lab's fill and wrap checks. The front view
retains the passenger, clear umbrella and train. The side view now contains rails,
trees and hillside houses. At 180° the track continues past the attendant's shelter.
The browser reported zero page errors. The figure shows the original source, both
25-step outcomes and the four actual camera frames.
[Comparison and camera frames](panorama-station-whole-reference.jpg) · [Lossless Studio export](panorama-station-whole-reference.webp)

Two single-step controls help explain the earlier resolution result. Both used
the 2048 × 1024 VAE reference, full-resolution vision and a 2880 × 1440 target.
Spreading the same 8,192 tokens over the target's spatial extent lowered median
opacity from 156 to 138. Duplicating the tokens at their existing positions lowered
it to 114. The encoded VAE values matched across these two interventions. The first
duplicate-token attempt stopped at 7.93 GiB available RAM and produced no prediction.
Using the single-copy encoder gave identical retained text and completed the control.
The direct whole-reference comparison above establishes the larger effect on the
original scene and includes the final image.
[Step-one predictions](panorama-station-reference-tokens.jpg) · [Controls and failed attempts](../lab/results/20261118-station-reference-tokens.json)

```powershell
python tools/trace_panorama_denoising.py run --crossed-reference aligned-vae
python tools/trace_panorama_denoising.py run --crossed-reference double-vae
python tools/trace_panorama_denoising.py run --crossed-reference whole-vae
python tools/trace_panorama_denoising.py run --whole-vae-full
```

### Original 4 MP village in Studio

The original village outpaint also recovered. With the same seed, prompt, weights,
adapter and 25 steps, nearly opaque fill went from 0.00% to 99.97%. The original
green region's median alpha rose from 1 to 255. In the editor the agent imported
the frozen source, selected 360° outpaint and clicked Generate. Every submitted
source pixel matched job 264. Job 13 used the production loader in a fresh scratch
store. The agent opened the generated result as a scene, reloaded it, exported the
PNG and captured the front, side and 180° wrap. The browser recorded zero errors.

The blue sky and meadow continue around the viewer. The wrap view shows a row of
houses at a consistent horizon. Faint bands remain in the flat colors. On the raw
output the wrap jump was 2.01/255 against 5.46/255 for the strongest interior jump.
The lab accepted both raw and exported images. Generation took 894.60 s, including
802.14 s sampling. Peak allocation was 4.52 GiB and reservation 5.50 GiB. The
backend peaked at 17.51 GiB RSS with at least 8.94 GiB available system RAM during
the browser run. This scratch store did not load the tagger.
[Village comparison and camera views](panorama-village-whole-reference.jpg) · [Lossless Studio export](panorama-village-whole-reference.webp) · [Request and measurements](../lab/results/20261118-village-whole-reference.json)

A separate check used the production encoder on the frozen station PNG. All
1,036,800 normalized VAE values had the same byte hash as the 25-step station
diagnostic. The host's original 8 GiB memory watchdog stayed active in the lab
and browser runs. Both owned Studio servers exited after the camera checks.

### Repeated 2048 × 1024 station outpaint

The lab submitted job 277's saved input and request twice through the production
queue. Jobs 366 and 367 shared one backend, ran all 25 steps with the tagger
enabled, and returned identical RGBA values at every one of the 2,097,152 pixels.
Nearly opaque non-green fill rose from 0.58% in job 277 to 99.96% in each repeat.
The new image extends the canopy, reflections and rails beyond the original
cutout. The mean edge jump measured 13.82/255 on a gray matte, close to the
strongest interior jump of 14.80/255. Both images passed the frozen wrap check.
[Visual comparison](panorama-station-whole-reference-repeat.jpg) · [Lab run](../lab/results/20261118-station-whole-reference-repeat.json) · [Source, pixel and memory measurements](../lab/results/20261118-station-whole-reference-repeat-pixels.json)

| Production measurement | Cold, job 366 | Repeat, job 367 |
| --- | ---: | ---: |
| Job duration including tagging | 461.01 s | 372.53 s |
| Sampling | 327.48 s | 255.58 s |
| Peak backend RSS | 17.44 GiB | 16.00 GiB |
| Minimum available system RAM | 8.90 GiB | 9.74 GiB |
| Peak device-wide GPU memory | 5.46 GiB | 5.48 GiB |

Both jobs peaked at 2.29 GiB allocated and 2.70 GiB reserved. The lab observed
no spill and stopped its sampler and backend. The separate warm camera capture
(job 291) remains a recorded memory failure at 7.67 GiB available. The 4 MP KV
cache still exceeds the capacity limit, and the visible color boundary in the
unmasked camera edit remains a fidelity limitation.

### Focused verification on the whole-reference change

In a fresh Studio store with no model files, the agent opened Panorama, created
a scene, chose 360° outpainting, entered a prompt and clicked Generate. Studio
returned HTTP 422 with the transformer, encoder, VAE, configuration and panorama
adapter IDs. Clicking Model Management displayed a separate pinned fetch command
for each. The browser recorded zero page errors.

The following checks ran with Python from the `ai-generation` environment.

```powershell
python -m pytest backend/tests/test_qwen21.py backend/tests/test_panorama_generation.py backend/tests/test_lab.py -k "qwen21 or panorama_generation or outpaint_contract or wrap_contract or the_watchdog_needs" -q --tb=short
python -m pytest backend/tests/test_panorama.py backend/tests/test_panorama_api.py backend/tests/test_panorama_legacy.py backend/tests/test_fetch_models.py::test_pinned_huggingface_recovery_replaces_invalid_bytes_and_checks_download -q --tb=short
python tools/verify_panorama_reference.py
```

The first command passed 19 checks and deselected 188. The second passed 59.
All ten pinned legacy images matched within one channel level, including the
paint mask. The test audit retained the whole-frame encoder and row-normalization
regressions alongside the capture, geometry, legacy import and lab checks.

## Inspecting the Panorama review runs

On November 19 at 07:05 KST, Studio finished generating a 1024 × 512 coastal station from text with MOSS Base. The original shows a woman in a yellow raincoat beside a wet platform and tracks curving along the sea. Its PNG embeds the prompt and seed 219574. Both editors import that file. Each host compares the imported pixels with the original and checks that the saved camera capture lists the same background among its inputs. [Original PNG](../../assets/panorama/samples/coastal-station.png) · [Generation record](../../assets/panorama/samples/generation.json)

The rainy-station memory comparison uses its original frozen input so its before and after trials remain comparable. Studio releases the cached image tagger before each native panorama edit and loads it again to tag the result. In the same-backend diagnostic, releasing the idle tagger recovered 1.81 GiB of resident RAM. The production check counts stored tags for both station outputs and compares their pixels against the frozen reference. [Earlier failed repeat and measured tagger release](../lab/results/20261119-station-tagger-residency.json)

Both registered editor runs start with an empty store and exercise recovery from missing models. Each then attaches just the public files needed for the camera edit, captures a 384 × 256 view, turns the camera, runs 25 native editing steps and exports the returned image. The receipts identify the build the editor loaded and the backend process that answered. The generated job, its input, its result and the returned sticker can be followed by ID.

| Owner execution | Observations retained in Git |
| --- | --- |
| Browser and isolated API | [Receipt](evidence/panorama/browser/receipt.json), [native job and saved camera](evidence/panorama/browser/native-edit.json), [export](evidence/panorama/browser/native-roundtrip.png) |
| Desktop WebView and its own API | [Receipt](evidence/panorama/desktop/receipt.json), [native job and saved camera](evidence/panorama/desktop/native-edit.json), [export](evidence/panorama/desktop/native-roundtrip.png) |
| Focused offline checks | [Named cases and outcomes](evidence/panorama/offline.xml) |
| Station cold and warm runs | [Measured trials, hardware, pinned controls and original baseline](../lab/results/panorama-reviewed-station.json), [earlier measured pair at 34d5abf](../lab/results/20261118-station-34d5abf.json) |

After checking out the review candidate, `conda run --no-capture-output -n ai-generation python tools/verify_panorama_packet.py HEAD` reads these records directly from Git. It checks the native job and image relationships, export digests, offline results and station comparison. It accepts a later commit only when its tree differs from the execution commit exclusively in the eight named evidence files. This lets the review commit carry the actual outputs while retaining the identity of the code that produced them. The repository gate and independent review have separate owners.

The bounded round entry point is `tools/verify_round.py`. When a proposal adds, changes or removes any of the eight evidence files, it runs the comparison against the proposed commit. Its output records both commit IDs, the observed hosts, the offline test count and the cold and warm memory measurements. A mismatch fails the command. Server certification requires the repository owner to register this entry point as the round command in the tracked verification policy. The existing full pytest command remains the local final gate.
