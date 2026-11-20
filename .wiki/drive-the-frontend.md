---
scope: project
severity: contract
triggers: ["(?s).+"]
slots: []
sources: []
sources_withheld: true
links: ["privacy-boundary"]
---

# The agent runs the frontend itself and drives it to check that the work works

Rule. Every change a user can reach is checked by the agent in the running app: start the backend
on a scratch data dir and the Vite frontend, open it in the browser (Claude in Chrome), and operate
it the way the user would — pick the mode, fill the form, press the buttons, watch the job chip,
open the result in the drawer and play it. A feature is not done until that has been done for it,
and the report says what was clicked and what came back. Unit tests, smoke scripts and direct
pipeline calls do not replace it; a direct run is only for diagnosing something the app run
already showed, or for an engine knob the UI does not expose.

The defaults the app ships and the settings a check runs at fit this machine — RTX 3080 10 GB,
64 GB RAM, 8 cores — not the model's maximum: a default must run within the card's VRAM with
headroom, and a size the card cannot hold is recorded as not fitting rather than run.

This is a mandatory instruction from the user (2026-09-26) and it does not lapse. It holds inside
the privacy boundary: the browser points at a scratch data dir, never at the user's gallery, and
the prompts in it are ones the agent wrote.

## Video footage

When porting a workflow, follow its structure and the purpose of each input. Keep the model or adapter that supplies the requested capability. A compatible installed base can be reused after checking its inputs and testing the result. File hashes identify what ran. For CrossView, the dedicated component is Cseti's CrossView-Warp LoRA. The source video and audio supply the reference, and the depth-warped camera shot supplies the guide.

Never create or use mock videos, including in tests, benchmarks, previews and app verification. Obtain a real clip from a Studio video generation job using an agent-authored prompt, or use footage the user explicitly supplies for the task. Keep its provenance and file hash with the run. For generated footage, keep the pipeline, job ID, seed and parent artifact IDs.

The Panorama timeline check previously used a generated clock pattern and a tone. A camera pan over a single illustration also leaves the subject stationary. Neither exercises motion in the source video. Withdraw results that depend on such stand-ins and rerun them with genuine footage. When the source is missing, record the check as pending.

P0. The video must come from the female character's artist-tagged i2i redraw. Generate her with MOSS Base, redraw the resulting image with Anima at 30 steps and strength 0.6 using `@wagashi \(dagashiya\)`, then animate that exact redraw. Check the submitted i2i prompt, its source ID and the video job's source ID. A missing redraw or a mismatch invalidates every result obtained with that video.

The footage must show the subject performing the requested action. Reusing an older H3 clip of a paper boat for a walking-person task violated this rule. For Panorama, generate the three walking women specified in `docs/lab/video-character-scenes.json` and inspect each woman's gait in the resulting video. A generation failure leaves the corresponding check pending. Changing subjects requires the person's explicit decision.

## Benchmarks that use images

Image-input benchmarks start with a new three-scene set for each run. Use the repository's
`tools/image_benchmark.py` runner or the autonomous lab. They generate MOSS Base character
scenes, redraw each through Anima and run every candidate on all three images. The run retains
the source artwork, parent IDs, prompts, seeds and results for visual inspection. See
`AGENTS.md` for the invocation and `docs/lab/character-scenes.json` for the scene descriptions.

## Why

Only the app shows whether the frontend works — the schema reaching the form, the buttons, the
queue, playback — and the user uses the app, not the scripts.

## What goes wrong

In phase 7 the agent measured SeedVR2 with its CLI directly and the user stopped it. In phase 9
it again measured H3 with `tools/smoke_h3.py` while the new H3 forms had never been opened in a
browser; the user asked whether the frontend was being run at all and made this rule the top one.
