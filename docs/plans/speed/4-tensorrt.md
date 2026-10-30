# Speed 4 — a TensorRT trial for Anima's transformer

Goal: decide whether a TensorRT path for the Anima transformer pays. If it clears 15% s/step at
the image window's ratio presets, it ships behind one setting. If it does not, nothing of it stays.

Out of this plan: TensorRT for the text conditioner, the VAE, MOSS, Wan or H3; FP8 or INT8
engines (Ampere has no FP8, and INT8 is speed plan 3); replacing torch.compile as the default when
the gain is below the bar; adding tensorrt to `requirements.txt`.

Decisions this plan rests on (spec `speed-tensorrt-trial`, 2026-10-30):

| Decision | Chosen | Rejected |
| --- | --- | --- |
| Shape of the change | One module, one flag, one optional requirements file, one call site in `load_anima`, so a single PR revert removes it (the user wanted it easy to undo) | A TRT backend woven through the registry and the sampler |
| The bar | 15% s/step at the ratio presets, measured against compile + sage | Measuring against eager PyTorch, which would flatter it |
| Route | torch-tensorrt's dynamo backend, which keeps the vendored transformer and the LLLite hooks in PyTorch | ONNX export + trtexec, which has no published path for the Cosmos-based Anima transformer |
| Close on the estimate (user, 2026-10-30) | The arithmetic below settles it, so nothing is built or installed | Probing one forward in a throwaway env; the full trial as specified; the full trial measured against bf16 |

## What TensorRT does

TensorRT is NVIDIA's inference compiler. It takes a fixed computation graph and builds an
engine: a plan for one GPU that picks the fastest kernel per layer by timing candidates
("tactics"), fuses elementwise work into its neighbours, plans the memory, and can run a lower
precision. An engine is built for a range of input shapes (an optimisation profile). A shape
outside every profile needs a new build, which takes minutes for a model this size. Weights can
be swapped into a built engine (refit) without a rebuild, which is how a merged LoRA would apply.

torch-tensorrt's dynamo backend does this from a `torch.compile`-style trace. Ops TensorRT can
convert go into engines, and the rest (a custom kernel such as SageAttention) stay in PyTorch,
with a hand-over at every boundary.

No compiler can make a bf16 matmul faster than the card's tensor-core peak. Inductor already
sends Anima's linears to cuBLAS on those tensor cores. TensorRT can choose other matmul kernels
(tactics), and it can save time outside the matmuls: fusion, kernel launches and attention. How
much of that it would win here was not measured. The estimate below separates what the peak
bounds from what is judgement.

## Verified facts (2026-10-30)

| Item | Fact | Effect |
| --- | --- | --- |
| The package | `torch-tensorrt 2.14.0+cu130`, cp312, `win_amd64`, is on download.pytorch.org (the wheel was downloaded to a temp folder and never installed) and pins torch 2.14, the env's version | Installing it would not have been the blocker |
| The shipped baseline | Since speed plan 3 (PR #56), Anima runs compile + sage + INT8 by default: 0.202 / 0.215 / 0.206 s/step at 1024², 832×1248 and 1360×768 | The spec's "compile + sage" baseline is no longer what users run |
| bf16 compile + sage | 0.371 / 0.361 / 0.366 s/step at the same presets (speed plan 3) | The best bf16 path today |
| A forward | Compiled sage forward at 1024²: 481 ms, measured (speed plan 2) | The baseline the bounds below divide by |
| Matmul work | The 40 blocks' linears hold 19.4 TFLOP a forward at 1024². That is shape arithmetic: per block, six 4096 × 2048 → 2048, two 512 × 1024 → 2048, and 4096 × 2048 → 8192 and back | Fixed by the model, whatever kernel runs it |
| Matmul time today | Speed plan 3 timed each linear shape alone (`F.linear`, 50 calls): 52.1, 52.0 and 51.7 TFLOPS for the large shapes, 374 ms a forward summed. That is 78% of the 481 ms, but it is a sum of isolated timings, not a profile of the compiled forward | The 78 / 22% split is an estimate |
| The card's peak | RTX 3080 (GA102 whitepaper): 59.5 TFLOPS dense bf16 with FP32 accumulate at the 1710 MHz rated boost, which scales to 73.1 at the 2100 MHz maximum SM clock that `nvidia-smi` reports | The linears already run at 71–87% of it |
| Attention | Phase 4 compared PyTorch SDPA with SageAttention 2 in PyTorch: 1.10 against 0.90 s/step (compiled, 1024², before the step cache). TensorRT's own attention was never measured, and neither was whether torch-tensorrt converts the sage call | No measured fact about TensorRT attention; see the judgement below |

## Estimate

s/step scales with the forward time, because the step cache and the CFG tail skip the same steps
either way. That holds as long as the time outside the transformer is small. Any such time only
shrinks TensorRT's relative gain.

- Hard bound, against the shipped default. It assumes nothing about TensorRT's kernels. A bf16
  forward cannot run its 19.4 TFLOP of linears faster than the card's peak, which takes 266 ms at
  73.1 TFLOPS. Even if attention and every other op took no time, the floor is 0.371 × 266 / 481
  = 0.205 s/step at 1024², level with INT8's 0.202. Clearing 15% over INT8 needs ≤ 0.172 s/step,
  which is a 223 ms forward: 87 TFLOPS on the linears alone, above the card's peak. Attention adds
  6.2 TFLOP a forward of its own (84 ms at peak), so the real floor is higher still.
- Conditional bound, against bf16 compile + sage: if the linears kept today's 374 ms, TensorRT
  could cut only the other 22% and would run at least 0.29 s/step. That is an assumption, not a
  limit: better tactics could shave the linears too. With matmuls at the card's peak and nothing
  else costing time, the arithmetic ceiling is 45%.
- Judgement, against bf16 compile + sage (not measured): a realistic gain of 5–10%. The reasons:
  the linears already reach 71–87% of peak, which leaves little for tactics; Inductor already fuses
  the elementwise work around them; and sage attention would either stay in PyTorch, splitting
  the graph at its 80 calls a forward (self and cross attention in 40 blocks), or give way to
  TensorRT's bf16 attention. I expect that attention to be slower than sage, as PyTorch's SDPA is,
  but that was not measured. If this judgement is wrong, TensorRT could clear 15% over bf16, yet
  by the hard bound it would still not clear it over the shipped default.
- Costs it would carry (expected, not measured): one engine build per profile, likely minutes
  each for 2.9B on a 10 GB card; a refit after every LoRA set change (2.35 B bf16 weights); and,
  unless PyTorch's copy were freed, the weights held twice on a card where INT8 just freed 2.2 GiB.
- By the hard bound, only an engine below bf16 precision could beat plan 3 by 15%. Ampere has no
  FP8, and an INT8 engine is out of this spec. Plan 3 already covers INT8 with kitchen's kernels
  under Inductor.

## Work items (would have been)

None were built. Had the estimate left room, these were the items:

1. `engine/trt.py`: compile the transformer forward with torch-tensorrt's dynamo backend (bf16),
   with shape profiles for the image window's ratio presets at 1 MP. Engines cached on disk under
   `<data_dir>`. A LoRA set change refits the engine's weights instead of rebuilding. Active
   LLLite controls fall back to the compiled path and log it.
2. `Settings.trt` / `STUDIO_TRT` (bool, default off), listed on the settings screen.
3. `requirements-trt.txt` with `torch-tensorrt` and `tensorrt`, outside `requirements.txt`.
4. One call in `load_anima`, in place of `pipe.transformer.compile()` when the setting is on.
   Missing packages or a failed build log one warning and keep the compiled path.

## Checks (would have been)

- Tests: the fallback without the packages and on a build failure, and the LLLite fallback.
- Through the app at 1024×1024, 832×1248 and 1360×768, with and without TRT: s/step, engine
  build seconds per shape, refit seconds after a LoRA change, peak VRAM, and the same-seed mean abs
  pixel diff.

## Outcome

**The trial did not pay, and nothing was built.** On 2026-10-30 the user chose to close it on the
estimate above. The card's bf16 peak alone holds a bf16 TensorRT engine at 0.205 s/step or more at
1024², level with the shipped INT8 default (0.202) and short of the 0.172 the bar needs. Against
bf16 compile + sage, the expected gain is 5–10%. That is a judgement, with an arithmetic ceiling
of 45%.

- No code, setting, requirements file or package was added. `STUDIO_TRT` does not exist, and
  `torch.compile` stays the only transformer compiler. This plan is the whole change.
- The clean-up is a revert of this PR, which removes only this document.
- No engine was built, so nothing about TensorRT was measured on this card. The 0.205 s/step floor
  comes from the model's shapes, the card's published peak and its maximum clock. The 0.29 s/step
  figure assumes today's matmul time stays as it is. The 5–10% figure is a judgement, as is the
  claim that TensorRT's attention would trail sage.
- What would reopen the question: a TensorRT build that runs sage-class INT8 attention plus INT8
  linears inside one engine, on a card where that beats kitchen + Inductor. That would be a new
  spec, not this one.
