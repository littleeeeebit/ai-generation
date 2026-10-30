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

What it cannot do is make a bf16 matmul faster than the tensor cores allow. Inductor already
sends Anima's linears to cuBLAS on the same tensor cores. What TensorRT can save is the time
outside the matmuls: fusion, kernel launches and attention.

## Verified facts (2026-10-30)

| Item | Fact | Effect |
| --- | --- | --- |
| The package | `torch-tensorrt 2.14.0+cu130`, cp312, `win_amd64`, is on download.pytorch.org (the wheel was downloaded to a temp folder and never installed) and pins torch 2.14, the env's version | Installing it would not have been the blocker |
| The shipped baseline | Since speed plan 3 (PR #56), Anima runs compile + sage + INT8 by default: 0.202 / 0.215 / 0.206 s/step at 1024², 832×1248 and 1360×768 | The spec's "compile + sage" baseline is no longer what users run |
| bf16 compile + sage | 0.371 / 0.361 / 0.366 s/step at the same presets (speed plan 3) | The best bf16 path today |
| Where a forward goes | Compiled sage forward at 1024²: 481 ms. The 40 blocks' linears take 374 ms (78%), and attention plus elementwise work take 107 ms. Within 4% at the other two presets (speed plan 3's estimate) | Only that 22% is open to TensorRT on bf16 |
| Attention | SageAttention 2 is a custom kernel TensorRT does not convert. Swapping it for TensorRT's bf16 attention gives up sage's lead: SDPA ran 1.10 s/step against sage's 0.90 (phase 4, compiled, 1024², before the step cache) | Either sage stays in PyTorch, with its 80 calls a forward (self and cross attention in 40 blocks) each an engine boundary, or TensorRT's attention runs slower than sage |

## Estimate

s/step scales with the forward time, because the step cache and the CFG tail skip the same steps
either way. TensorRT on bf16 can only shrink the 22% outside the matmuls.

- Ceiling, against the shipped default: if the non-matmul time went to zero, which it cannot,
  bf16 TensorRT would run 0.371 × 0.78 = 0.29 s/step at 1024². That is 43% slower than INT8's
  0.202. Clearing 15% over INT8 needs ≤ 0.172 s/step, so bf16 TensorRT would have to be 54%
  faster than Inductor on a forward that is 78% tensor-core-bound matmul. It cannot.
- Ceiling, against bf16 compile + sage: the most it could gain is 22%, and only by removing all
  attention and elementwise time.
- Realistic, against bf16 compile + sage: Inductor already fuses the elementwise work around the
  linears. Sage attention is faster than TensorRT's bf16 attention, and keeping sage in PyTorch
  splits the graph into about 80 engine segments. A realistic gain is 5–10%. That would be below
  the bar even on the comparison that flatters TensorRT. Even above it, the path would still run
  slower than the INT8 default.
- Costs it would carry: one engine build per profile (minutes each for 2.9B on a 10 GB card), a
  refit after every LoRA set change (2.35 B bf16 weights), and a second copy of the weights in
  the engine beside PyTorch's, on a card where INT8 just freed 2.2 GiB.
- A TensorRT INT8 engine is the only kind that could compete with plan 3. It is out of this spec,
  and plan 3 already covers that ground with kitchen's kernels under Inductor.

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
estimate above. A bf16 TensorRT engine can at best reach about 0.29 s/step at 1024², 43% slower
than the shipped INT8 default (0.202). Against bf16 compile + sage, its ceiling is 22% and its
realistic gain is 5–10%. Either way it misses the 15% bar.

- No code, setting, requirements file or package was added. `STUDIO_TRT` does not exist, and
  `torch.compile` stays the only transformer compiler. This plan is the whole change.
- The clean-up is a revert of this PR, which removes only this document.
- No engine was built, so nothing was measured on this card. The 22% ceiling is arithmetic from
  speed plan 3's measured share. The 5–10% figure is a judgement from how Inductor and sage
  already cover the non-matmul time.
- What would reopen the question: a TensorRT build that runs sage-class INT8 attention plus INT8
  linears inside one engine, on a card where that beats kitchen + Inductor. That would be a new
  spec, not this one.
