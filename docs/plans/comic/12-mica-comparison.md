# Phase 12 — Local Mica and the adoption comparison

Goal: run Mica locally on Windows and adopt it only when the user’s identical-question Jev agreement threshold is met.

Prerequisite: [Phase 11](11-jev-choice.md). The [overview](0-overview.md) defines shared persistence, privacy and verification contracts.

## Decisions this phase rests on

`sky7350/Mica-v0.1-4B` is the chosen local candidate; same question set as Jev; adopt at top-1 agreement ≥85%; user judges disagreements blind; Mica is exempt from the uncensored text-generation restriction.

## Verified facts (2026-09-27)

- [Mica README](https://github.com/akivet/Mica-v0.1-4B) and [native backend](https://github.com/akivet/Mica-v0.1-4B/blob/main/mica/direct_backend.py) use ctypes llama.cpp, including `llama.dll`; they do not implement this task through Ollama.
- [Weights](https://huggingface.co/sky7350/Mica-v0.1-4B/tree/ca36594cc2067c7252704f9f304cc10ef11c7c5c) include Q4_K_M ~3.07 GB, Q5_K_M ~3.51 GB and BF16 ~9.70 GB. The code targets [llama.cpp b11010](https://github.com/ggml-org/llama.cpp/releases/tag/b11010), with native context default 4096 and advertised ceiling 8192. Windows runtime compatibility is not yet measured.

## Scope

In: Pinned Q5 runtime/fetch, isolated hidden helper, queue residency, common Choice adapter, 200-question benchmark, blind comparison screen and recorded adoption.

Out: Ollama serving, BF16 trial on 10 GB, quantization search, replacing the main environment’s transformers or CUDA DLLs.

## Repository changes

```text
tools/fetch_mica.py                  weights/code/runtime manifests
backend/studio/comic/mica.py        helper lifecycle and Choice adapter
backend/studio/comic/choice.py      provider selection/adoption report
backend/studio/recipes/comic.py     exclusive layout execution
frontend/src/comic/ChoiceCompare.tsx blind disagreements and metrics
backend/studio/api/comic.py         comparison/adoption endpoints
backend/tests/test_comic_choice.py
```

Paths below existing directories are additions unless described as changes. Reuse the preceding phase’s modules rather than introducing parallel services.

## Work items

### 1. Package an isolated runtime

Pin Mica source commit, Q5_K_M weight revision, tokenizer files and b11010 CUDA 12.4 Windows runtime archive with hashes. Use an isolated helper environment if Mica’s transformers 5.5.0 requirement conflicts with the app’s 5.17.0. Never replace DLLs in the application environment. Bind to loopback on configurable port 8010, use a per-launch token, start hidden, check health, enforce timeout, and reap the process tree on shutdown/cancel. Store models under the configured models directory.

### 2. Budget and release GPU ownership

Estimate Q5 weights plus context/KV/scratch and driver headroom before launch; BF16 weights alone consume essentially the card and are excluded. Start with context 4096, one question at a time and the same ≤12+NONE shortlist. Count the final prompt with the native tokenizer; reject overflow before inference. Queue it exclusively, offload Anima/unload Ollama first, then close/reap Mica and verify GPU release before any image stage. If Q5 cannot fit with headroom, record not-fit and retain Jev; changing quantization requires a fresh full comparison.

### 3. Compare exactly the same 200 questions

Build a versioned, agent-authored corpus with 1–8 panels, Korean situations, dialogue-heavy/action pages, turn hooks and NONE cases. Freeze state, criteria text/order and IDs before either run. Persist both raw answers, concrete model/version, latency p50/p95, peak memory and failures. Agreement is exact top-1 equality divided by all 200 items; failures count as non-agreement. At least 170 agreements meets 85%. A failed or incomplete run cannot adopt Mica. Do not tune the corpus after viewing scores.

### 4. Let the user inspect disagreements blind

Display the same page intent and two geometry previews with randomized A/B labels, including NONE/fallback. Save better/equal/neither judgments without revealing providers until submitted. Collect user judgments; do not substitute agent aesthetic votes. Threshold determines technical adoption; blind judgments document disagreement quality without changing the agreed denominator. Adoption also requires successful runtime/memory checks. If user judgments are pending, keep adoption marked pending-review and Jev as current until that review is completed. Store the report hash and chosen model; users can still select providers explicitly.

## Request, response and stored shapes

```text
Comparison {id, corpus_hash, question_version, count:200,
  jev_model, mica_revision, quant:"Q5_K_M", runtime_hash,
  agreements, failures, agreement_rate, latency, memory,
  blind_judgments:{item_id:better_a|better_b|equal|neither},
  status:running|needs_review|adopted|retained_jev|failed}
POST /comic-choice-comparisons {corpus_id}
POST /comic-choice-comparisons/{id}/judgments {items:[...]}
POST /comic-choice-comparisons/{id}/adopt {report_hash}
```

No automatic hosted fallback when local execution fails; the user explicitly retries with Jev or manual layout.

## Checks

### Automated

Stub helper start/timeout/cancel, malformed Choice, context overflow, port collision and process reaping. Use exactly 169/200 and 170/200 fixtures, including failed responses, to test threshold. Verify blind labels are stable per item and answers are not exposed before submission.

### Live in the app

Use the scratch app and agent-authored data under the overview’s verification contract. Start the local Choice from the scratch UI, choose a layout, cancel another and render an Anima panel to verify GPU release. Run the 200-item comparison through its screen after the estimate, inspect metrics and ask the user to judge the blind disagreement items in that screen. Exercise adopt/retain with synthetic threshold reports separately; never claim real adoption from a fixture.

## Exit criteria

The local runtime is usable and safely released. A complete real comparison establishes adopt or retain; user blind judgments are recorded. If runtime cannot fit, the report records the measured/estimated blocker and Jev/manual remain usable.

## Risks

DLL compatibility, Qwen hybrid support, actual latency and anime-layout agreement are unmeasured. Marketing benchmark numbers do not replace this corpus. Real hosted access and user blind review are external acceptance dependencies.
