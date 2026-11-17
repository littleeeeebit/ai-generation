# Panorama still-image round trip

This is implementation and development evidence for `integrate-panorama-still-roundtrip`.
The still-image scope is unfinished until the native fidelity and 10 GB trials below settle.
No production optimization default is chosen by these experiments.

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
| `scene-chaining` | Scene copies retain managed assets and geometry, then accept independent edits | Snapshot copying; live propagation between scenes remains unimplemented |
| `preview` | Perspective look-around and unfolded preview inside Studio | Browser and Tauri checks on synthetic imagery |
| `seam-prep` | Saved width, offset and blur; rolled image and two masks | Odd/even widths, bounded offsets and inverse roll |
| `legacy-nodes` | Still Stickers, Cutout and Preview operations share this renderer | Legacy JSON state import remains unimplemented |
| `erp-outpaint` | Native Qwen 2.1 and the pinned panorama LoRA | Real 4 MP fidelity and memory trial pending |

Painting and masks are saved spherical strokes with separate erase operations. Scene saves
use compare-and-swap revisions and retain revision documents. Captures retain their scene
revision, image, mask and camera. Images live in the existing managed artifact store; requests
carry artifact IDs, never filesystem paths. Reopening validates referenced files before rendering.

The six inventory nodes map to the unified still editor: Panorama Studio, Stickers, Cutout,
both Preview nodes and Seam Prep. Their video, timeline, translated world cameras, mesh/splat,
MoGe, H3 cross-view and LTX outputs remain assigned to the other two tasks in the spec.
No result here establishes those excluded capabilities.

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
controls, original dimensions, quantization and the simple sigma grid at shift 0.69. It rejects
unsupported dimensions instead of resizing the requested workload. Uploaded alpha is retained;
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
remained in place. The editor reinserted it using the saved capture geometry. Its receipt is
`artifacts/panorama/browser/native-edit.json`. This development check predates per-phase native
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
the synthetic PNG hashes, complete scene geometry, 1408×1408 captures and 2816×1408 ERPs. Each
capture, outpaint and seam workload has baseline and KV-cache cases, two repeats each. Model
files and package versions are frozen by the same lab, which records every failure and samples
GPU memory, host memory and spill indicators. Trials go through the native queue, and the lab
creates each scene and immutable capture through the production API.

```powershell
conda run --no-capture-output -n ai-generation python tools/panorama_fixture.py artifacts/panorama/fixtures --lab-manifest docs/lab/panorama.manifest.json
conda run --no-capture-output -n ai-generation python tools/lab.py --manifest docs/lab/panorama.manifest.json freeze
conda run --no-capture-output -n ai-generation python tools/lab.py --manifest docs/lab/panorama.manifest.json run --run panorama-still
```

Open: invisible boundaries for unmasked edits; 2 MP/4 MP baseline and optimization trials;
outpaint seam fidelity; legacy state compatibility and live scene chaining. Server-owned final
verification and independent review are pending. The editor rendering is not completion evidence
for these open items.
