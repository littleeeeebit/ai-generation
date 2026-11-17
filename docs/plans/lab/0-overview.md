# Lab 0 — an autonomous optimization lab for the RTX 3080 10 GB

Goal: a researched, reproducible experiment system that evaluates optimization candidates on this
machine without supervision, before the user picks production settings. It records the upstream
work it measures against (Panorama Stickers, Freefield) at immutable revisions, inventories what
those upstreams do, keeps a primary-source register of the candidate techniques, and runs frozen
trials through the studio app one at a time, recovering from failures by itself.

Out of this plan: paid compute or paid evaluation services; running ComfyUI or reading private user
assets (the user's LoRAs are not linked into the lab's data dir); replacing upstream models or
changing a workflow's inputs without recording it; choosing production defaults (the user decides
after reading the results).

Decisions this plan rests on (spec `build-autonomous-10gb-optimization-lab`, 2026-11-17):

| Decision | Chosen | Rejected |
| --- | --- | --- |
| How trials run | A local autonomous programme: the lab starts the backend, submits, watches, inspects, retries and moves on | Human approval or manual operation between experiments |
| Acceptance | 10 GB and upstream workflow fidelity are requirements | Larger-GPU requirements, replacement models, silently reduced workloads |
| Engine | The studio's own backend and queue, with its timing recorder, the speed gate's submit-and-poll pattern and the contact sheet | A second generation engine |

## What is recorded where

| File | What | Made by |
| --- | --- | --- |
| `docs/lab/lock.json` | Upstream commits and tarball sha256, every model the upstreams reference with its Hugging Face commit and LFS sha256, ComfyUI and custom-node commits, the studio's own pinned fetch entries, the env's package versions; `unresolved` lists what could not be pinned | `tools/lab_upstream.py lock` |
| `docs/lab/inventory.json` | Every Panorama Stickers node, capability and example workflow and every Freefield app, each with its implementation task and an observable acceptance case; the model-free smoke entries apart | `tools/lab_upstream.py inventory` |
| `docs/lab/research.json` | The research register: one entry per technique | by hand, from primary sources |
| `docs/lab/sources.json` | Each register URL fetched, with its status and the quoted-text checks | `tools/lab.py sources` |
| `docs/lab/manifest.json`, `manifest.lock.json` | The frozen programme: workloads, cases, the baseline, and the hash of each trial | by hand; `tools/lab.py freeze` |
| `docs/lab/results/<run>.json` | A run's statuses with denominators, per-trial metrics, comparisons and consolidated blockers | `tools/lab.py report` |
| `artifacts/lab/` (not committed) | The upstream trees, the scratch data dir, each run's `results.jsonl`, `state.json`, backend logs, outputs, browser screenshots and contact sheet | `tools/lab.py run` |

## Upstreams (resolved 2026-11-17)

| Upstream | Commit | Licence | Notes |
| --- | --- | --- | --- |
| `nomadoor/ComfyUI-Panorama-Stickers` | `6db991a7ef077170ce51a2f32e29737678285183` | MIT | v2.1.1; 6 nodes, 6 example workflows. Requires ComfyUI `>=0.35.0`: a range, recorded as unresolved |
| `neuregex/freefield` | `f0c2358a46c7008ff8503d4324b6cc8bc7657e75` | MIT | 120 apps; pins ComfyUI `e3bee7ffcb7d` (0.42.0), ComfyUI-LTXVideo `44c8a36b7c31`, ComfyUI-CrossViewWarp `fbb1e93c7193` |
| `neuregex/ComfyUI-freefield` | `56c2f6bb435510d1bb36b6c6218488052d974381` | MIT | The same apps as a ComfyUI tab; its catalogue is an older Freefield commit |

"Freefield" matched several GitHub repositories; `neuregex/freefield` is the original (1.5 k stars,
the others are recent copies), and its README names the ComfyUI node. Every one of the 121 model
references resolved to a Hugging Face commit with the file present and its LFS sha256 recorded.
The repositories' `main` moves, so the commit recorded is the one `main` pointed at on the day; the
LFS sha256 is the content identity. The only unresolved item is Panorama's ComfyUI version range.

## Inventory

- Panorama Stickers: 6 nodes (Panorama Studio, Stickers, Cutout, Preview (legacy), Preview, Seam
  Prep), 16 capabilities read from the README and the node schemas, 6 example workflows. 13
  capabilities and all 6 nodes are model-free: they are the Panorama smoke entries.
- Freefield: 40 workflow apps, 5 IC-LoRA apps, 72 template apps, 1 draft (`moss-image`), and the
  2 model-free smoke apps (`smoke`, `smoke-invert`), listed apart.
- 42 implementation tasks. The studio already covers part of three: `impl-h3-official` (H3 runs, but
  on the DaSiWa Hybrid, euler only, 5–14 s), `impl-moss-upstream` (the same SFT INT8 transformer, a
  different encoder file and sampler), `impl-seedvr2-int8` (3B FP8 through the CLI). The rest are
  new. The acceptance case of a Freefield app is its own `test` inputs with the output types its
  manifest declares; of a Panorama item, an observable geometric or contract check.
- Ampere notes are attached where a weight format matters: Panorama's H3 workflow names an NVFP4
  encoder (Blackwell only), and FP8 files run here only as weight-only storage.

## Research register

24 entries; 42 source URLs, all fetched on 2026-11-17 (`sources.json`: 0 failing). Status:
`implemented` (in the shipped baseline), `candidate` (primary source for the mechanism, applies to a
studio model, not built), `hypothesis` (no primary evidence that it applies here).

| Technique | Status | Studio | Lab case |
| --- | --- | --- | --- |
| Offloading granularity | implemented | H3, Wan block-level | `h3-baseline` |
| Bounded prefetch, pinned memory | implemented | H3, Wan (`use_stream`, pinned Arena) | `h3-baseline` |
| Lazy or sharded loading | implemented | H3 encoder streamed per job | `h3-baseline` |
| CPU text encoder | candidate | — | `anima-cpu-encoder` (unexecuted: not built) |
| Exact attention tiling | candidate | SDPA fallback | `h3-exact-attention`, the fidelity references |
| SageAttention | implemented | default on | every baseline |
| Head chunking | candidate | — | `h3-head-chunking` (unexecuted) |
| Projection chunking | implemented | H3 `CHUNK` | `h3-baseline` |
| Feed-forward chunking | implemented | H3 | `h3-baseline` |
| Buffer reuse, in-place, expandable segments | implemented | server, H3 | every baseline |
| Fused kernels (kitchen INT8 + SwiGLU) | implemented | Anima INT8, H3 | `anima-baseline`, `h3-baseline` |
| Spatial and temporal VAE tiling | implemented | Anima, H3 | `anima-vae-untiled` |
| ConvRot | implemented | Anima, H3, MOSS INT8 | the baselines |
| Weight-only quantization | implemented | Wan FP8, SeedVR2 FP8 | not in a lab workload |
| SVDQuant | hypothesis | — | `anima-svdquant` (unexecuted: no weights, no package) |
| Mixed precision | implemented | throughout | every case |
| FirstBlockCache | candidate | installable, not selectable | `anima-first-block-cache` (unexecuted) |
| MagCache | implemented | Anima 0.06 | `anima-baseline` |
| TeaCache | candidate | — | `anima-teacache` (unexecuted) |
| TaylorSeer | candidate | — | `anima-taylorseer-lite` (unexecuted) |
| DBCache | candidate | — | `anima-dbcache` (unexecuted) |
| Spectrum | hypothesis | — | `h3-spectrum` (unexecuted; no paper located) |
| Sparse attention | hypothesis | — | `h3-sparse-attention` (unexecuted) |
| Regional compilation | implemented | Anima blocks under the step cache | `anima-baseline` |
| CFG tail | implemented | Anima `cfg_end` 0.6 | `anima-baseline` |

## How a trial runs

1. `freeze` hashes the manifest. A trial's ID is `<case>-<hash12>-r<repeat>`, the hash covering the
   pipeline, the full request (prompt, seed, size, duration, steps, sampler, guidance, LoRAs), the
   settings and the output contract, and the identity `freeze` writes into the lock: the sha256 of
   every model file the workload loads (the whole model folder, so checkpoints, LoRAs, encoders, VAEs
   and configs, plus the tagger every job runs; hidden download caches left out) and the versions of
   Python and the packages that compute (`PACKAGES` in `tools/lab.py`). `run` refuses a manifest
   that changed after `freeze`, and models or packages that hash differently from the lock.
   A run copies its manifest, lock and a receipt (start time, `HEAD`, the git tree of `backend`,
   `tools` and `frontend/src`, the OS, CPU, RAM, GPU name, driver, memory and compute capability)
   into `runs/<id>/inputs/` when it starts, and refuses to start with uncommitted code there. A
   resume with another manifest, lock or code trees is refused, and `report` reads the pinned
   copies, never today's manifest.
2. Precheck, before any GPU work: compute capability, Python packages, model files and a declared
   missing implementation. A blocked case is recorded `unexecuted` or `incompatible` with every
   blocker, and the run moves on.
3. Setup: the backend runs from the env's interpreter on `artifacts/lab/data` with a task-owned empty
   env file and only the controlled settings (`STUDIO_SAGE`, `STUDIO_COMPILE`, `STUDIO_STEP_CACHE`,
   `STUDIO_ANIMA_INT8`, `STUDIO_VAE_TILING`, `STUDIO_LOCAL_LLM_URL`) changed, plus
   `PYTORCH_CUDA_ALLOC_CONF` for the OOM fault case, which caps the allocator so the job raises a real
   CUDA OOM (this card's driver spills to system memory instead). A port held by another
   process stops the run (8765) or blocks the browser trials (5173) instead of being taken over.
   The run records each process it starts, the backend, npm and the node that listens, by pid and
   creation time, and stops only a process that still matches that record. Repeats of one case
   share one backend: the first after a (re)start is the cold measurement, the next one warm. After
   the last repeat of a case with other settings the backend restarts at the baseline and
   `/settings` must report the baseline before the next case.
4. Observation, once a second: the job's status and progress, NVML device memory, the backend
   tree's RSS, CPU time and disk reads, available RAM, and Windows' per-process GPU dedicated and
   shared usage (`typeperf`). The watchdog keeps an attempt alive while progress moves, the backend
   uses CPU or reads from disk; `stall_s` without any of them or `max_s` in all cancels the job, and
   a cancel that has not landed in 30 s restarts the backend. A backend that does not answer is
   a crash only when its process has ended; one that is alive but slow to answer (H3 leaves the
   host under 1 GiB of free RAM, and in run gpu6 that held a reply back for 40 s) is judged by the
   same watchdog, on its CPU time and disk reads.
5. Inspection: the outputs are downloaded and held to the contract (count, kind, size, fps, frame
   count, audio stream, not uniform). Retries up to `attempts`, with a fresh backend after an OOM,
   a stall, a crash or a transport failure (a reset connection, a download cut short); a response
   or output that does not decode is an `error` attempt. A request the backend refuses (422) is
   `incompatible` and not retried. None of these stops the next trial.
6. Every attempt and the trial's final status go to `results.jsonl`; `state.json` names the job in
   flight, so a killed run resumes by reattaching to it. An attempt already recorded is never
   observed again, and one that settled its trial (a pass, or a failure no retry helps) finalises
   the trial on resume without submitting anything.

Statuses: `passed`, `failed`, `timed-out`, `incompatible`, `unexecuted`, and `not yet run` for a
planned trial with no record. Each count is reported over the number of planned trials. A metric
that was not measured, or a comparison whose reference did not run, stays `null`.

## Metrics, units and limits

| Metric | Unit | Source | Limit |
| --- | --- | --- | --- |
| Phases, total, steps | s | the job's `engine.timing` record | CUDA-synchronised at phase edges only; `other` is time in no phase |
| Cold or warm | label | `/health` load and move counters around the job, and whether it is the backend's first job | `cold-load` includes compile when the shape is new |
| Peak allocated, peak reserved | GiB | `torch.cuda.max_memory_*` over the job (`timings.memory`), kept across H3's per-phase resets by `timing.reset_peak` | PyTorch's caching allocator only: the CUDA context and other processes are not in it |
| Post-job residency | GiB | `torch.cuda.memory_allocated/reserved` after the job and its tagging | the registry keeps the last model on the GPU on purpose |
| Device memory | GiB | NVML used, sampled 1 Hz | device-wide: the desktop's ~1.6 GiB is in it |
| CPU RAM | GiB | backend tree RSS (peak) and system available (minimum), 1 Hz | Windows' standby list is not counted as used |
| Disk | GiB | growth of the scratch data dir (outputs, database, scratch) per attempt | model files are linked, not counted |
| Spill | `suspected` / `none` / `unknown` | a reserve within 0.25 GiB of the card, the device sampled full (within 0.05 GiB), or, without explicit offload, the process's shared GPU usage more than 0.1 GiB above the 0.08 GiB every normal job shows | 1 Hz sampling misses sub-second peaks, so the reserve peak is not compared with Windows' dedicated count (that misfired in run gpu2); with explicit offload pinned host memory counts as shared, so there only the first two apply. A suspected spill fails the trial |
| Output difference | mean abs pixel, 0–255 | the candidate's file against the baseline's and the fidelity reference's (8 frames for video) | `null` when sizes or frame counts differ or a reference did not run |

## Running it

```text
python tools/lab_upstream.py lock        # network; rewrites docs/lab/lock.json
python tools/lab_upstream.py inventory
python tools/lab.py sources              # network
python tools/lab.py freeze
python tools/lab.py run --run <id>       # the same id resumes
python tools/lab.py report --run <id>
```

The run needs ports 8765 and 5173 free; it starts and stops its own backend and Vite, and stops
only processes it started.

## Outcome

The record is run `20261117-gpu5` (`docs/lab/results/20261117-gpu5.json`): the whole frozen
programme in one run on the final code, unattended, 04:14–05:14 UTC. Earlier runs are kept
because each one changed the lab:

- `gpu1` was the first programme. Every H3 trial failed because the pinned INT8 text encoder
  was absent. That led to workload-level file requirements, so a missing file now blocks a
  trial in precheck. The runner was killed mid-H3 job and resumed; it reattached to the job
  in flight.
- `gpu2` was stopped after four trials. Comparing PyTorch's exact reserve peak with Windows'
  1 Hz dedicated count flagged normal jobs as spills.
- `gpu3`: the browser reload passed, a real OOM was forced, and the stall and missing-service
  faults ran. The untiled VAE passed under the then 0.5 GiB shared threshold although its
  decode ran 40× slower. The spill rule now counts any shared usage above the normal floor.
- `gpu4` was stopped after the H3 baseline. H3 reported no sampling or decode phases and a
  0.01 GiB peak. The studio fix is in `engine/timing.py` and `pipelines/h3.py`: H3 now marks
  its phases, and per-phase peak resets keep the job's peak.

### Statuses (gpu5, denominator 24)

| Status | Count | Trials |
| --- | --- | --- |
| passed | 7 | anima-baseline ×2, anima-fidelity r0, h3-baseline, h3-fidelity, h3-exact-attention, moss-baseline |
| failed | 4 | anima-fidelity r1 (spill, not expected), anima-vae-untiled (spill, expected), fault-missing-service (dependency, expected), fault-oom (oom ×2, expected) |
| timed-out | 1 | fault-stalled-service (stall ×2, expected) |
| incompatible | 1 | panorama-pika-h3-fidelity (NVFP4 encoder: compute capability 10.0) |
| unexecuted | 11 | the cache candidates, CPU encoder, SVDQuant, H3 head chunking, Spectrum, sparse attention, and the two Freefield fidelity references |
| not yet run | 0 | |

### Measurements (gpu5)

| Trial | Warmth | Total s | Main phases, s | Peak alloc / reserved GiB | Device peak GiB | Backend RSS GiB | Free RAM min GiB | Spill |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| anima-baseline r0 | cold-load | 322.9 | load 193.5, sampling 65.7 (compile), decode 11.5, tagging 48.8 | 6.01 / 6.04 | 6.71 | 8.6 | 31.9 | none |
| anima-baseline r1 | warm-from-ram | 14.5 | move 1.3, sampling 6.4, decode 1.2 | 6.07 / 6.12 | 6.75 | 9.8 | 30.8 | none |
| anima-fidelity r0 | cold-load | 223.4 | load 162.1, sampling 52.2, decode 1.3 | 8.20 / 8.23 | 9.62 | 10.9 | 25.5 | none |
| anima-fidelity r1 | cold-load | 121.0 | load 32.7, text encode 24.7, sampling 55.3 | 8.20 / 8.23 | 9.83 | 11.0 | 24.9 | suspected |
| anima-vae-untiled | cold-load | 59.2 | load 33.5, sampling 11.2, decode 3.1 | 8.82 / 9.23 | 9.95 | 8.8 | 29.9 | suspected |
| h3-baseline | cold-load | 576.8 | load 217.8, LoRA 19.5, text encode 83.0, sampling 54.3 (4 steps), video decode 38.9, tagging 155.5 | 5.51 / 5.82 | 6.87 | 40.0 | 0.67 | none |
| h3-fidelity | cold-load | 797.4 | load 409.2, text encode 73.0, sampling 268.1 (20 steps), video decode 20.7 | 5.51 / 5.82 | 7.21 | 40.0 | 0.34 | none |
| h3-exact-attention | cold-load | 705.3 | load 365.5, sampling 93.9 (4 steps), video decode 31.4 | 5.51 / 5.84 | 6.93 | 38.7 | 0.34 | none |
| moss-baseline | cold-load | 217.5 | load 101.6, text encode 19.4, sampling 86.7 (50 steps) | 6.00 / 6.16 | 7.62 | 10.9 | 31.3 | none |

Post-job residency is 0.92–0.98 GiB allocated after Anima and MOSS (the registry keeps the last
model) and 0.01 GiB after H3 (its pinned arena is released). Scratch-disk growth is 0.7–2.7 MB
per job, the output and database rows only.

What the comparisons say:

- Spatial VAE tiling costs no fidelity: untiled against tiled differs by 0.19 mean absolute
  pixel. Untiled decode reserves 3.2 GiB more and fills the card.
- SageAttention against exact SDPA on H3: sampling is 1.73× faster (54.3 s against 93.9 s,
  same 4 steps), and the clip differs by 14.7 mean absolute pixel over 8 frames.
- The H3 fidelity reference (turbo off, 20 steps, SDPA) samples in 268 s against the shipped
  54 s.
- The Anima fidelity reference (bf16, no step cache, SDPA, CFG on every step) samples in
  52 s cold against 6.4 s warm for the shipped path. Its 9.6 GiB device peak leaves almost no
  headroom; r1 spilled during text encode.
- Cold totals vary run to run with the OS file cache and torch.compile's cache: the Anima
  baseline's cold total was 46.8 s in gpu1, 74.7 s in gpu3 and 322.9 s in gpu5. Compare
  candidates by phase.

### Recovery demonstrated without intervention

| Fault | Where | What happened |
| --- | --- | --- |
| OOM | `fault-oom`, gpu3 and gpu5 | Allocator capped at 2 GiB: a real CUDA OOM, a fresh backend for the second attempt, then the baseline restored and checked through `/settings` before the next trial |
| Stalled job | `fault-stalled-service` | The expansion service accepted the connection and never answered. The job sat at 0 % until the 45 s watchdog cancelled it, twice, and the run moved on |
| Failed dependency | `fault-missing-service`, and gpu1's absent encoder | The job failed on the dependency, was retried once and recorded; independent trials continued |
| Browser reload | `anima-fidelity` ×2, `h3-baseline` (gpu5) | Chrome over CDP reloaded the app mid-job; the job chip came back from the server's queue (H3: #46 at 8 % before and after), and the result appeared in the gallery with no page errors |
| Runner killed | gpu1 | The resumed run reattached to the job in `state.json` instead of submitting it again |
| Spill | `anima-vae-untiled`, `anima-fidelity` r1 | Recorded as a failed trial with its numbers kept; a spilled repeat is never a comparison reference |

### Consolidated blockers (for the user's decision; none was asked during the run)

- Hardware:
  - The NVIDIA "Prefer No Sysmem Fallback" policy is not in effect for
    `envs\ai-generation\python.exe`: over-full jobs spill silently rather than OOM. It is a
    per-program setting only the user can make.
  - Panorama's PIKA → H3 workflow names an NVFP4 encoder, which needs Blackwell.
  - H3 brings 64 GB of RAM down to 0.34 GiB free.
- Missing implementations (each has its inventory or register task):
  - a setting that selects FirstBlockCache or TaylorSeer over MagCache;
  - TeaCache coefficients for Anima;
  - a CPU placement of Anima's encoder;
  - H3 head-group attention;
  - Spectrum (WanGP licence, and turbo leaves no step to forecast);
  - a sparse-attention kernel;
  - MOSS's er_sde sampler and window;
  - the official H3 checkpoint path;
  - Panorama Studio, MoGe 3 and CrossViewWarp.
- Missing packages or files:
  - `cache_dit` and `nunchaku`, and SVDQuant weights for Anima (none published);
  - `spas_sage_attn`;
  - MOSS's `qwen3.5_9b_w4a8_gptq` encoder;
  - the official `minimax_h3_fl2va_pruned_int8_convrot` checkpoint.
- Reproducibility: Panorama Stickers states ComfyUI `>=0.35.0`, a range with no pinned
  revision (`lock.json` `unresolved`).

### Limits

- The upstream workflows' fidelity references are frozen, but none can run here until those
  implementation tasks land. The fidelity references that ran are the studio's own workloads
  with their approximations off.
- One run per configuration, two repeats only for the Anima baseline and fidelity: the
  numbers are observations, not distributions.
- The device peak and the per-process GPU counters are 1 Hz samples. The spill verdict is
  "suspected", from the rules above, not a driver report.
- The H3 encoder was fetched for the lab: the catalogue's pinned file, sha256 checked against
  `lock.json`.
