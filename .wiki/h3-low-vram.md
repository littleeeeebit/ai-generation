---
scope: project
severity: contract
triggers: ["(?i)vram|메모리|memory|offload|오프로드|스필|spill|shared gpu|공유 메모리|OOM|느려|crawl|H3|minimax|attention|어텐션|sage|kitchen|aimdo|fallback"]
slots: []
sources: []
links: ["drive-the-frontend"]
---

# How others fit MiniMax H3 (and big video DiTs) on small cards — collected 2026-09-26

Rule. Before changing how H3 (or any large video model) uses VRAM, read this page and start
from what is already solved here; add to it what a new search finds. A clip that does not fit
the 10 GB card must fail loudly or be refused before it runs, never crawl through Windows'
system-memory fallback.

## Why

Phase 9: at 0.4 MP our H3 path spilled past 10 GB at 14 s, and at 5 s once a LoRA was
attached (FL2VA). The Windows driver silently moved the overflow to system RAM, and one step
went from 13 s to 139 s, then to ~19 min. Meanwhile a user report puts ComfyUI's H3 at
1024×1792 × 124 frames (≈ 4.5× our pixels) on a 12 GB RTX 4070, peaking at 11.6 GB. The gap
is in our implementation, not in the model.

## What ComfyUI does (read from its code, `C:\ComfyUI_windows_portable\ComfyUI`, 2026-09-05 build)

- `comfy/ldm/minimax/model.py`: every residual and modulation is in place. `_mod_scale_shift`
  runs `h[a:b].mul_(1+scale).add_(shift)` and `_mod_gate` runs `x[a:b].addcmul_(out, gate)` per
  contiguous segment of rows (modality × timestep), with no per-row `index_select` tables of
  full size. RMSNorm and rope are fused in place on the qkv buffer (`ck.rms_rope_split_half_`).
  Attention takes `mask=None` (flash/sage path, O(n) memory).
- `comfy/ops.py` `linear_input_act`: the MLP's SwiGLU is folded into the INT8 input quantizer of
  `fc2` (`ck.int8_linear(..., input_act="swiglu")`), so the 2×ffn-wide intermediate is never
  written out in bf16.
- `comfy/model_prefetch.py` + `comfy_aimdo`: weights stream per block with a prefetch queue. The
  allocator is comfy-aimdo ("AI Model Dynamic Offloader", github.com/Comfy-Org/comfy-aimdo):
  weights live in a VBAR (reserved GPU virtual address space), are faulted in just before use,
  and are evicted under pressure by priority. Its README says the `cuMemCreate`/`cuMemMap`
  allocator "behaves a lot better on Windows systems with System Memory fallback", and advises
  flushing PyTorch's caching allocator before each model run. Known issues: H3 crashes after an
  unload with DynamicVRAM on Windows (ComfyUI #15352), a slowdown when the models are on an HDD
  (#15661); the workaround there is `--disable-dynamic-vram`.
- Packages: `comfy-kitchen==0.2.31` (Apache-2.0, pip wheel `cp312-abi3-win_amd64` exists) and
  `comfy-aimdo==0.4.15`, on torch 2.13+cu130.

## comfy-kitchen (github.com/Comfy-Org/comfy-kitchen)

- A CUDA `int8_linear(x, q, scale, bias, out_dtype, convrot, convrot_groupsize, input_act)`:
  ConvRot rotation, per-row activation quantization and SwiGLU in one kernel (group 256, K ≤ a
  shared-memory limit), then cuBLASLt INT8. Registered for compute capability ≥ 8.0, so the RTX
  3080 (8.6) qualifies. It also has fused LoRA kernels (`lora_down`, `lora_up` arguments).
- It needs torch built for cu130+; on an older build it falls back to eager. One user measured
  H3 at 864×480 × 124 frames × 20 steps on an RTX 4060 Ti 16 GB going from 12 min 50 s to
  5 min 55 s (2.17×) just by moving to torch 2.13+cu130, which enabled the native INT8 ConvRot
  kernels (note.com/tank_ai/n/nab26edd4ab96).
- Our env has torch 2.14.0+cu130, and comfy-kitchen is not installed. Our `quant.QuantLinear`
  runs the same math eagerly: float32 copies of each 4 096-row chunk, an int32 product and its
  float32 copy. Those are transients the fused kernel never allocates.

## Kijai's H3 memory nodes (ComfyUI-KJNodes, `nodes/minimax_nodes.py`)

- MiniMax H3 Low VRAM Attention: attention over head groups (`head_chunks`, default 4). The
  heads are independent, so the output is identical, while sage's internal int8 q/k copies and
  float32 accumulator shrink by the chunk count. It also frees the normed block input right
  after the qkv GEMM, and the qkv buffer before `out_proj` allocates.
- MiniMax H3 Chunk FeedForward: the MLP over token chunks (default 2 chunks above 4 096
  tokens). This is exact, because INT8 activation quantization is per row.
- Token Counter: the packed sequence length before sampling. SageAttention's kernels overflow
  int32 offsets once `tokens × 7168 ≥ 2³¹` (≈ 299 k tokens) at H3's 56×128 heads.

## Other reports

- kingy.ai H3 guide: 12 GB is the realistic floor in ComfyUI. A ComfyUI maintainer ran
  864×480 × 124 frames × 20 steps on an RTX 3060 12 GB with 32 GB RAM in under 9 min. Start at
  0.4 MP × 5 s; `--use-sage-attention`; don't stack the low-VRAM flags blindly.
- note.com/sepiablue (RTX 4070 12 GB, 1024×1792 × 124 frames): 259–288 s, VRAM 11.6 GB, RAM
  ~18 GB. It used a fused turbo INT8 ConvRot model, block-sparse top-k 10 % attention (fastest),
  a tiled "Fast VAE Decode", an INT8 ConvRot video VAE, and `--disable-pinned-memory`. kitchen's
  INT8 attention was slower than sage there.
- Wan2GP / mmgp (github.com/deepbeepmeep/mmgp): per-model VRAM budgets plus a reserved
  `workingVRAM` for activations that wins over the budget; async prefetch of the next part
  (~20 %); pinned RAM; profile 4 (LowRAM_LowVRAM) targets 12 GB VRAM / 32 GB RAM and "longer
  videos". H3 is supported, with comfy-kitchen kernels.
- diffusers group offloading (huggingface.co/docs/diffusers/en/optimization/memory):
  `use_stream` prefetches the next group, and with `block_level` needs `num_blocks_per_group=1`.
  `record_stream` is faster at a little more memory. `low_cpu_mem_usage` pins on the fly. An HF
  thread on H3 (discuss.huggingface.co/t/178461) found that streamed offload has its own peak on
  top of the resident weights.
- Windows CUDA Sysmem Fallback (NVIDIA driver ≥ 536.40): an over-full card spills to system RAM
  over PCIe (~30× less bandwidth) instead of raising OOM. You can see it in Task Manager as
  "Shared GPU memory" rising while dedicated sits at the limit, though here pinned host memory
  also counts as shared. The fix is NVIDIA Control Panel → Manage 3D Settings → Program Settings
  → the interpreter that runs CUDA (`...\envs\ai-generation\python.exe`) → CUDA - Sysmem
  Fallback Policy → *Prefer No Sysmem Fallback*, then restart the app. It is a system setting
  the user makes, and it is per program (runaihome.com, 2026; nvidia.custhelp.com a_id 5490).
  Measured 2026-11-17 (optimization lab, `docs/plans/lab/0-overview.md`): it is not in effect
  for this interpreter. Anima's untiled VAE decode spilled (decode 298 s against 1.2 s; 0.28 GiB
  shared against the 0.08 GiB of every normal job) and never raised OOM. A real OOM can be forced
  per process with `PYTORCH_CUDA_ALLOC_CONF=...,per_process_memory_fraction:<f>`.
- Host RAM is H3's tight resource here, not VRAM (lab run 20261117-gpu5, 0.4 MP × 5 s, 64 GB RAM):
  the backend reached 40 GiB RSS, Windows counted 19.7 GiB of it as shared GPU memory (the pinned
  arena), and free system RAM fell to 0.34–0.67 GiB. Model load took 218–409 s and the tagging
  after the job 155 s, against VRAM peaks of 5.5 GiB allocated and 5.8 GiB reserved. Run
  20261117-gpu8 measured cold and warm in one backend: 292 s cold and 133 s warm. Free RAM
  fell to 0.3 GiB cold and recovered to 7 GiB warm. The text encode stays at 56 s warm (the
  offloaded encoder comes back from RAM every job). Under that pressure the server once took
  40 s to answer an HTTP request (run gpu6), so a client must not read a slow reply as a crash.
- PyTorch `PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True` works on this Windows machine
  (torch 2.14+cu130, checked 2026-09-26: the segment reports `is_expandable`). It is the
  standard answer to reserved-but-unused fragmentation.

## Wan2GP (github.com/deepbeepmeep/Wan2GP, commit 2345ae1, 2026-09-25)

The license is the WanGP Community License 2.0; mmgp is GPL-3.0. Read them for ideas and do
not copy their code into this repository.

- `models/minimax_h3/transformer.py`, early release: every block, attention and MLP takes its
  input as a one-item list and clears it (`_take`), so the caller's reference dies and the
  tensor is freed the moment it is consumed.
- The modulation and the gated residuals are in place over contiguous segments (`_modulate`,
  `_gated_residual`). With kitchen they are fused into the out projection, which writes
  `residual += gate · linear(x)` straight into the residual (`gated_linear`,
  `linear_with_fusion(..., residual=, residual_scale=, out=residual)`).
- The FFN chunk is sized so the 2×ffn intermediate is exactly one hidden-size buffer:
  `chunk = N · hidden / (2 · ffn)` rows, about N / 5.3 for H3. Each chunk's result is written
  back into the input buffer, so no second output tensor is ever allocated. SwiGLU goes into
  fc2's INT8 quantizer (`input_act="swiglu"`), or `silu_(gate).mul_(value)` in place.
- Attention: rope is applied in place on q and k with one small scratch, q/k RMSNorm and rope
  are fused, and the attention output reuses q's buffer (`pay_attention(..., recycle_q=True)`).
  `value.clone()` happens only where the kernel needs it.
- `shared/kernels/int8_backend.py`: an INT8 backend chosen at run time (Triton or comfy-kitchen,
  `comfy-kitchen >= 0.2.35` for the fused paths: `linear_multi` for q/k/v from one quantized
  input, `cutlass_int8_dequant`, fused residual epilogues).
- Length: past one window, sliding windows carry the overlapping video and audio into the next
  window (overlap rounded to 1, 18, 35, 52… frames, i.e. 17k + 1), so a long clip never has one
  giant sequence. There are also a "two phases" low-res-then-enhance mode, with 4-tile
  enhancement for VRAM, and step skipping (First Block Cache, Spectrum forecasting).
- mmgp: in the low-VRAM profiles the transformer holds 400–1200 MB of weights on the GPU, the
  rest streams asynchronously from pinned RAM, `workingVRAM` is reserved for activations, and
  a `vram_safety_coefficient` of 0.8 applies. The VAE tile size is chosen from the card's
  memory (`get_VAE_tile_size`).

| | ComfyUI | Wan2GP | Ours (phase 9 before the fix) |
| --- | --- | --- | --- |
| Modulation / residual | in place per segment | in place per segment, fused into out-proj with kitchen | diffusers: full-size `index_select` copies, out of place |
| Tensor lifetime | normed input alive through attention (KJ node frees it) | list hand-off frees each input on use | normed input and q/k/v alive together |
| FFN | fused SwiGLU into INT8 fc2 | chunk = one hidden buffer, output in place | 16 384-token chunks, fc1 output and silu copies |
| INT8 linear | kitchen CUDA | kitchen CUDA or Triton | eager `_int_mm` with float32 chunk copies |
| Attention memory | sage over all heads (KJ: head groups) | sage, output recycles q | sage over all heads, fresh output |
| Weights on GPU | aimdo VBAR, faulted per block | budget 0.4–1.2 GB, async | diffusers group offload, 1 block + prefetch |
| Past the card | aimdo evicts; OOM otherwise | sliding windows | silent sysmem spill (now the user's no-fallback setting) |

## Block streaming for the Panorama walking run

In the 2026-11-20 Panorama walking run, mapping the entire H3 transformer still crossed the lab's 8 GiB free-RAM floor during the first sampling step. With `STUDIO_H3_PIN_ARENA=0`, Studio reads each block's original INT8 weights when that block runs and releases them afterwards. Platform job 43 generated all 124 frames at 640 × 640 and 24 fps, with audio, from Anima redraw 24. Studio recorded 248.4 s for sampling, 440.3 s overall and 6.13 GiB peak reserved VRAM. This measurement covers that clip and run configuration.

Desktop CrossView job 29 used the promenade source and its soundtrack, 124 MoGe camera-guide frames, the DaSiWa Hybrid V2 INT8 base, and the CrossView-Warp adapter at 0.8. Its explicit 141-frame request at 960 × 544 and 24 fps finished in 961.9 seconds. PyTorch reported 5.51 GiB peak allocated and 6.86 GiB peak reserved on the RTX 3080, with a 0.72 allocator fraction and `STUDIO_H3_PIN_ARENA=0`. The app played the resulting 5.875-second stereo video.

Two failures preceded that measurement. Job 27 exceeded the GPU allocation limit before denoising. Encoding the source and guide one 17-frame VAE chunk at a time and moving only the active codec modules let job 28 finish both encodes. At the start of sampling Windows reported paging error 1455. Job 29 read the INT8 block tensors directly from the file and divided long-sequence attention into groups of seven heads.

On the Freefield branch, the unpinned H3 loader read INT8 projections directly at each block's forward and loaded the sharded video VAE one tensor at a time. Private process memory after engine loading fell from 40.22 to 13.10 GiB. The desktop CrossView render retained at least 38.96 GiB of Windows commit headroom. All 124 decoded frames and the stereo audio matched the earlier render. [Measurements and run conditions](../docs/verification/panorama-timeline.md#h3-loading-on-the-freefield-branch)

## What we measured and changed (2026-09-26, through the app)

FL2VA, 0.4 MP × 5 s, the synthetic LoRA, the same seed each time. Each line is one app run,
from `studio.pipelines.h3`'s per-phase log.

| Run | Sampling peak / reserved | Sampling time | Job |
| --- | --- | --- | --- |
| Baseline (eager INT8, diffusers blocks, CHUNK 16 384) | 4.12 / 7.55 GiB | 61 s | 161 s |
| + in-place blocks, kitchen, `expandable_segments` | 4.11 / 5.77 GiB | 48 s | 153 s |
| + CHUNK 4 096, bf16 `proj_in` output | 2.48 / 4.09 GiB | 44 s | 139 s |

The encoder (5.16 GiB) and the video decode (6.54 GiB) peaks did not move. At 5 s the decode is
the job's peak, and the sampling peak is the part that grows with length.

The step that found the real peak was a memory snapshot. Set `STUDIO_H3_MEMTRACE=<file>.pickle`
on the backend; it records from "encoded" to "sampled", and a replay of the trace lists what is
live at the peak by source line. In-place modulation alone did not move the peak. The qkv chunk
did: at 16 384 tokens the whole sequence was one chunk, so its output, the q/k norms and
diffusers' float32 rotary temporaries (bf16 · fp32 cos promotes) were live together, about
2.2 GiB. Now the peak is 0.8 GB of block weights (current plus prefetched) plus attention:
q/k/v and sage's internal int8/fp16 copies, about 100 KB per token. Kijai's head-group
attention is the next lever if length needs it.

I2VA 0.4 MP × 14 s (345 frames, about 40k tokens, k = 2.78 times the 5 s latent) now fits the
card: encoder 70 s, sampling 167 s (42 s a step, peak 5.04 / reserved 6.90 GiB), decode 56 s
(peak 6.52 GiB), job 296 s. Before the fixes a step at this length took 139 s through the
sysmem spill. The first run sampled fine and then ran out of memory in the decode: the 4.9 GiB
fp16 VAE was moved in while sampling's 7 GiB was still reserved. The fix was `on_gpu` emptying
the cache before the move-in, plus post-processing the decoded video in 16-frame chunks into a
CPU uint8 tensor, not one float32 copy. The 14 s snapshot at the sampling peak held q/k/v
1.7 GiB, sage's internals 1.7 GiB, weights 0.8 GiB, x 0.4 GiB, and the bf16 `proj_in` output
that diffusers' forward keeps alive, 0.4 GiB.

The fit was then measured. 1.03 MP × 5 s (k = 2.58) samples with 6.9 GiB reserved, and its
decode peaks at 6.5 GiB, as at 0.4 MP, because the VAE decode is tiled. 0.6 MP × 14 s
(k = 4.17) reserved 8.8 GiB and spilled into system RAM: a step took about 4 min instead of
76 s. The no-fallback driver setting did not turn that into an OOM, so a misfit crawls after
all. `pipelines/h3.py` therefore refuses latent_size above 3.0 (`MAX_LATENT`, references
counted as one latent frame each) before the encoder runs, and the bar says so before submit.
Head-group attention (Kijai) is what would raise the bound. The time per step fits 8.7·k + 2.3·k² s (linear layers plus attention); the frontend's
`h3Minutes` uses that.

After every job, 0.26 GiB stayed allocated. It was the audio VAE's old-style `weight_norm`: its
pre-hook writes each conv's `weight` as a plain attribute computed from the GPU `weight_g` /
`weight_v`, which `on_gpu` does not see and cannot move back. `remove_weight_norm` at load
folds it into a parameter, with bit-identical output. A module with forward-hook-computed
attributes needs the same check before it goes through `on_gpu`.

A cancelled or failed job left the card 4 GB fuller until the next job (5.4 GB against 1.5 GB
idle). The phase log's "end" line runs mid-unwind, so it cannot show this: watch nvidia-smi
after the job. The exception's traceback kept the finished frames and their tensors, and the
cache was never emptied. `jobs/queue.py` now calls `traceback.clear_frames` and empties the
cache on every cancelled or failed job.

Group offloading leaves weights behind on a stopped forward. diffusers offloads a group only when
its forward returns, so a cancel mid-step left the running block and the prefetched one on the GPU
(1.08 GiB at the next job's start). `h3.offload_all` offloads every group from `release()`. It
also puts back the module buffers, which diffusers' stream path onloads but never restores
(QuantLinear scales). And an `Arena` freed while page-locked stays registered with CUDA: the next
buffer at those addresses silently lost its GPU-to-host copies, so `Arena.__del__` unpins.

The Chrome tab reloaded twice during heavy VRAM phases (navigation type "reload", not Vite).
It is likely a GPU-process reset in the browser, so a live check may need the form refilled.

## Our path versus that (phase 9, before the fix)

diffusers' `MiniMaxH3TransformerBlock.forward` builds its modulation out of place. It makes
`index_select` copies of scale, shift and gate at full size for every row, plus `norm * (1 +
scale) + shift` and `residual + gate * out`, so each block holds several hidden-size
transients at once, where ComfyUI holds none. The same goes for `norm_out`, which runs
float32 over every row. Our attention processor keeps the normed input alive through
attention, and runs sage over all 56 heads at once. Our INT8 matmul is eager with float32
chunk copies. Cheapest first, from the prior art: in-place segment modulation; freeing the
input after qkv, with head-group attention; `expandable_segments`; smaller FFN chunks or a
fused SwiGLU; comfy-kitchen's `int8_linear` (a dependency, so the user decides); a token or
VRAM fit check before submit; and the no-fallback policy so a misfit fails loudly.
