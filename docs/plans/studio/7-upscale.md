# Phase 7 — upscaling with SeedVR2, and video Artifacts

Goal: any image or video in the gallery gets an "Upscale" action that runs SeedVR2 3B and lands a
sharper, larger copy next to it. A video keeps its sound. Because upscaling is the first pipeline
that takes and returns video, this phase also makes video a first-class Artifact: stored as MP4
with its parameters inside, played in the gallery, and accepted as an upload. Phase 8 then only has
to produce frames.

This phase adds one pipeline (`upscale.seedvr2`), video storage, video uploads and a poster
endpoint. SeedVR2 runs as a child process, so the engine does not change.

Decisions this phase rests on (decision log in `0-overview.md`):

| Decision | Chosen |
| --- | --- |
| F4 model | SeedVR2 3B FP8 |
| F4 integration | Standalone CLI as a subprocess |
| F4 targets | Image and video, one pipeline, branching on `kind` |
| F4 invocation | Follow-up action on any Artifact; the "upscale when done" recipe option comes with the recipe layer in phase 8 |
| Model file location | Weights read in place from `ComfyUI/models/SEEDVR2` for now; the code is fetched into `<data_dir>/vendor/` so ComfyUI can be retired |

Privacy boundary: tests use synthetic images and a synthetic MP4 made by ffmpeg; live checks use
agent-generated images.

## Verified facts (2026-09-25)

| Item | Fact | Effect |
| --- | --- | --- |
| Installed SeedVR2 | `ComfyUI/custom_nodes/seedvr2_videoupscaler`, version 2.5.24, with `inference_cli.py`. Weights in `ComfyUI/models/SEEDVR2`: `seedvr2_ema_3b_fp8_e4m3fn.safetensors`, `ema_vae_fp16.safetensors` | The CLI and weights exist; the code is re-fetched from upstream at that version rather than run from ComfyUI's folder |
| CLI options | `input` (file or folder), `--output`, `--output_format png/mp4`, `--video_backend opencv/ffmpeg`, `--model_dir`, `--dit_model`, `--resolution` (target short side, default 1080), `--max_resolution`, `--batch_size` (default 5), `--seed`, `--color_correction` (default `lab`), `--temporal_overlap`, `--dit_offload_device`, `--vae_offload_device`, `--blocks_to_swap`, `--vae_encode_tiled` / `--vae_decode_tiled` with tile size and overlap, `--attention_mode` (`sdpa`, `sageattn_2`, …), `--compile_dit` | Every knob the pipeline needs is a flag |
| Audio | The CLI has no audio handling | The pipeline copies the source's audio stream into the result with ffmpeg |
| ffmpeg | `imageio-ffmpeg` 0.6.0 is pinned and bundles a binary (`imageio_ffmpeg.get_ffmpeg_exe()`); a system ffmpeg also exists but is not relied on | One ffmpeg for muxing, metadata and posters |
| Requirements | SeedVR2's own requirements are already merged into `requirements.txt` (einops, omegaconf, rotary-embedding-torch, psutil, tqdm, matplotlib, gguf, opencv-python) | No new pins |
| Anima residency | Anima-2.9B peaks at 7.1 GiB; a subprocess cannot share it | `ctx.engine.offload()` before the spawn, as the local LLM path does; the next Anima job moves it back without a reload |

## Scope

In:

- Video Artifacts: `kind = "video"`, MP4 (H.264, yuv420p, AAC when there is audio), parameters in
  the MP4 `comment` tag, a poster JPEG, playback in the gallery and drawer
- Video uploads (MP4, WebM, MOV) next to image uploads
- `Output` carrying an already-encoded file, not only a PIL image
- `upscale.seedvr2`: image and video, progress, cancel that kills the process tree, audio copied
- The SeedVR2 code fetched at 2.5.24 into `<data_dir>/vendor/seedvr2`

Out:

- SeedVR2 7B and GGUF variants (F4 chose 3B FP8)
- A fast ESRGAN-class upscaler (dropped before the comic)
- The recipe post-step → phase 8

## Repository changes

```
backend/studio/
  storage.py                  write_video (mux + metadata), poster, read_meta for MP4
  pipelines/base.py           Output: image | file (+ kind, fps, has_audio)
  pipelines/upscale_seedvr2.py new
  jobs/queue.py               saves file outputs; kind/size from the file
  api/app.py                  uploads accept video; GET /artifacts/{id}/poster; /health reports registry counters
  engine/registry.py          loads / moves counters per group
  settings.py                 seedvr2 code dir, weights dir (temporary in-place path)
tools/fetch_models.py         entry: seedvr2-code (git archive at the 2.5.24 tag, pinned commit)
frontend/src/
  Gallery.tsx                 video tiles (poster, hover preview), <video> in the drawer, "Upscale"
```

## Work items

### 1. Video Artifacts

`Output` becomes `Output(seed, params, parents, image=None, file=None)`; exactly one of `image`
and `file` is set. A `file` is a path the pipeline wrote in the job's scratch folder; the queue
moves it under `outputs/<day>/<id>-<hex>.<ext>` after embedding metadata.

`storage.write_video(src, meta) -> rel path`: ffmpeg `-c copy` remux with
`-metadata comment=<ASCII-escaped JSON>` and `-movflags +faststart`, so the file carries its own
parameters as a PNG does. `read_meta` reads it back with `ffmpeg -i … -f ffmetadata -`. A poster
(first frame, JPEG, 512 px long side) is written beside it; `GET /artifacts/{id}/poster` serves it
and, for images, serves the image itself. Width, height and duration come from probing the file.
Duration and fps are stored in the Artifact's `request_json` meta, not new columns.

Uploads (phase 5's endpoint) accept `video/mp4`, `video/webm`, `video/quicktime` up to 2 GB and
60 s: probed with ffmpeg, re-encoded to the house MP4 format only when the codec is not H.264
(otherwise remuxed), audio kept.

### 2. `upscale.seedvr2`

Request:

| Field | Default | Note |
| --- | --- | --- |
| `source` | — | Image or video Artifact |
| `scale` | 2.0 | 1.5–4; converted to `--resolution` = source short side × scale |
| `max_resolution` | 3840 | Caps the long side |
| `seed` | drawn | As every request |
| `batch_size` | 5 | Video only; must be `4n + 1` (validated) |
| `temporal_overlap` | 2 | Video only |
| `color_correction` | `lab` | CLI choices |

Run:

1. `ctx.engine.offload()`, then the registry's `before_gpu` gate (a local LLM holding VRAM refuses).
2. Export the source to the job scratch folder: the PNG as is; a video as its MP4.
3. Spawn `python <vendor>/inference_cli.py <input> --output <dir> --model_dir <weights>
   --dit_model seedvr2_ema_3b_fp8_e4m3fn.safetensors --attention_mode <sageattn_2 if phase 1
   found sage working, else sdpa> --vae_encode_tiled --vae_decode_tiled` plus the request's flags,
   with the same interpreter (`sys.executable`). `--blocks_to_swap` starts at 0 and is raised by the
   measurement in work item 3 only if 3B does not fit.
4. Progress from the CLI's output lines (batch `i/n`); cancel sets a flag the reader loop checks,
   which kills the process tree (`psutil`, children first) and raises `Cancelled`.
5. Video: copy the source's audio stream into the result (`-map 0:v -map 1:a? -c copy`).
6. Return one `file` Output with `parents = [source]`.

A non-zero exit fails the job with the last 20 lines of the CLI's stderr in the error. Those lines
are this program's own tool output about the job, not a ComfyUI log.

### 3. Measurements (GPU, by hand)

- Image: 1024² → 2048² time and peak VRAM (`nvidia-smi` sampled during the run), with and without
  sage.
- Video: a 5 s, 16 fps, 832×480 clip (made by ffmpeg's `testsrc2`, or phase 8's first output) at
  ×2, batch 5 and 9: time, peak VRAM, whether blocks must swap.
- Anima round trip: t2i → upscale → t2i: the second t2i does not reload Anima. Checked by
  counters, not logs: `ModelRegistry` counts `loads` and `moves` per group and `/health` reports
  them (added in this phase); across the round trip `loads` for Anima stays the same and `moves`
  rises by one.

## Checks

Automated (no GPU):

- `write_video` + `read_meta` round trip on a synthetic MP4 from `testsrc2` with a sine audio track:
  metadata equal, audio stream present, poster written.
- Video upload: H.264 remuxed, VP9 WebM re-encoded, a 70 s clip → 422, a renamed text file → 422.
- `Output` with neither or both of `image`/`file` → error at construction.
- Upscale with a fake CLI (a script that writes a known file and prints progress lines): progress
  events arrive; cancel kills it and its child; non-zero exit puts stderr's tail in the error;
  audio from the source is present in the result.
- `batch_size` 6 → 422.

Live: generate an image, upscale ×2; upload a short test clip with sound, upscale it; play both in
the drawer; the upscaled video has sound. The user judges quality.

## Exit criteria

- All automated checks green.
- Measurements in the Outcome section, including the blocks-to-swap decision.
- The live run done.

## Risks

| Risk | Signal | Fallback |
| --- | --- | --- |
| 3B FP8 does not fit 10 GB at ×2 video | CUDA OOM | `--blocks_to_swap` and `--dit_offload_device cpu`; smaller `batch_size` |
| Upstream CLI flags change | Unknown-argument error | The code is pinned at 2.5.24 by commit; upgrades are a deliberate change |
| Colour shift after upscale | Visible in the pair | `color_correction` choices are in the request |
| Orphaned CLI after a backend crash | GPU memory held after restart | The child is started in the backend's process group; Tauri's tree kill (phase 1) covers it |

## Outcome

Measured 2026-09-26 on the RTX 3080 10 GB. Every prompt is the agent's own. The test clip is
ffmpeg's `testsrc2` (832×480, 16 fps, 5 s) with a 440 Hz sine track, and the agent looked only
at images it made.

### Automated checks

215 backend tests and 15 frontend tests pass. The frontend type-checks and builds, and
`ruff check` is clean on every file this phase touched. New: `test_upscale.py` (12 tests) and
`fake_seedvr2.py`, a stand-in CLI that prints SeedVR2's chunk and batch lines, fails with 30
lines of stderr, or hangs with a child process. They cover the list in Checks, plus a VP9/Opus
WebM re-encoded to H.264/AAC, a GIF sent as video refused, progress running once across two
streamed chunks and never going back, the queue listing running and waiting jobs in order,
`scale` 5 and a missing source refused, and `/health`'s counters. `request.test.ts` pins how a
batch splits into jobs.

### GPU numbers (through the app, `nvidia-smi` sampled every 2 s)

| Check | Result |
| --- | --- |
| Image ×2, 1024² → 2048², sage | 34 s with the cold start, 26–27 s after |
| Image ×2, SDPA | 27.1 s; differs from sage by 1.76/255 mean absolute, colour means unchanged |
| Video ×2, 832×480 → 1664×960, batch 5, before chunking | 290 s, 26 batches, 9.88 GiB peak on the card |
| Video ×2, the same, streamed in 25-frame chunks (as shipped) | 302 s, 4 chunks, 7.35 GiB peak on the card (≈1 GiB of it the desktop) |
| Video, batch 9 | Before chunking it had not reached the DiT after 17 min, spilling into shared memory; chunking does not change the per-batch size, so it was not measured again. The default stays 5 |
| Anima round trip, t2i → upscale → t2i | `loads` for Anima stays 1, `moves` rises by one per upscale; the t2i after an upscale takes 19 s |

Blocks to swap: none. 3B FP8 fits with `--dit_offload_device cpu` and 512 px VAE tiles
(overlap 64), which moved the decode from 15–38 s per batch (spilling) to 5.8 s. Video adds
`--chunk_size 25 --cache_dit --cache_vae`, which keeps the peak flat for any clip length
without reloading the models per chunk.

### Live run in the app

A scratch data dir whose `models/` links each model folder except `loras`. Driven in the
browser; results read from the API; the images judged in a `tools/contact_sheet.py` grid, which
now shows a video by its poster and adds a centre crop of the source (Lanczos) and the result.

| Step | Result |
| --- | --- |
| t2i, batch 2 | Two jobs, #1 and #2, 1024², each with its own chip and place in the queue |
| Drawer "Upscale" ×2 on #1, then on #2 | #3 and #4, 2048², parents `[1]` and `[2]`; the second waited as "queued · 1" |
| Drop the test clip on the gallery | #5 video upload, 832×480, 0:05, 16 fps, sound; the tile shows its poster and duration |
| Drawer "Upscale" ×2 on #5 | #6, 1664×960, H.264 + AAC, 16 fps, 5.0 s, poster written; parents `[5]` |
| t2i after the upscale | #7, 19 s, no reload |
| Upscale #8 with a t2i #9 queued behind it, then × on #8's chip | The CLI process is gone, #8 `cancelled`, #9 ran next |

Judged from the grid: SeedVR2's line art is crisper than Lanczos at the same crop, with no
colour shift. The test clip is a colour-bar pattern, so it shows only that frames and colours
survive; the user judges quality on real video.

Playback, read from the `<video>` elements in Chrome: hovering #6's tile plays it muted in the
tile (1664×960); the drawer's player plays #6 and, through its "from #5" link, #5, both
unmuted with audio decoded (22 KB and 28 KB of audio by the 2–3 s mark), no media error. Chrome
does not load media in a hidden tab, so this needed the window in front; the user brought it
forward.

### Where the code differs from the plan's list

- `storage.write_video` became three steps, so the queue can probe before it places the file:
  `encode_video` (copy H.264 yuv420p and AAC, re-encode anything else, take the audio from a
  second file), `finish_video` (metadata + faststart + poster) and `place_video` (a rename into
  `outputs/`). The CLI writes MPEG-4 part 2 frames with no sound, so the result is always
  re-encoded once (x264 CRF 16), with the source's audio copied in.
- The queue gives each job a scratch folder under `<data_dir>/scratch`, removed when the job
  ends and emptied at start-up. Uploads use it too.
- Upstream has no tag for 2.5.24; the fetch pins commit `baec4b63` (the installed version's
  code, identical file for file) and writes a `.commit` stamp.
- The CLI runs through `studio/pipelines/seedvr2_cli.py`, which disables the CLI's
  `download_weight`. That step would write `.validation_cache.json` into ComfyUI's weights
  folder and can delete a weight it judges broken, and nothing is written under ComfyUI
  (`.wiki/privacy-boundary`).
- Progress is `(chunk + fraction of the chunk's four phases) / chunks`.
- Queue, not batch (user, 2026-09-26; decision log): the bar splits a batch of N into N jobs,
  `GET /jobs` lists running and waiting jobs, `job.updated` events carry the pipeline, and the
  bar's chips show every job on the server (`#id pipeline`, progress or "queued · place",
  cancel), so the drawer's upscale needs no hand-off to the bar.
- Upscale is offered at ×1.5, ×2, ×3 and ×4 in the drawer. `batch_size` and the other knobs
  are request fields only.
