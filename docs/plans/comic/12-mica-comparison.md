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

## Outcome (2026-09-28)

Result: Mica is not adopted. On the frozen v1 corpus Jev and Mica agree on 54 of 200 pages (27.0%) against the 170 (85%) the rule needs; Jev stays the default layout chooser. Mica's runtime itself works on this machine and releases the card. All 146 disagreements are judged and the report reads `retained_jev` (report `2ab45df2`). Of the 146, Jev's layout was judged better on 54, Mica's on 40, equal on 46, and neither fit on 6. Mica answers NONE (the generated layout) on 62 of them, Jev on 25.

Deviation from work item 4: the plan says the user judges and no agent vote replaces theirs. The user delegated the judging to the agent in chat ("you do the judging", 2026-09-28). The agent judged blind, from the screen's view only (page intent, A/B label and frames, never a provider). It applied one fixed rubric from `docs/knowledge/manga-craft.md` to every item. The rubric took 40% from the target panel's area against the largest panel's, and its width. The target was the peak-emphasis panel, or the panel the hint names: first, last, or the one with the most dialogue; "same size" hints scored evenness instead. It took 15% from one panel dominating the rest, 25% from the fit between shot and frame (wide ≥ 1.1 aspect, full body ≤ 1.0), and 20% from area share against dialogue share. Neither fits when both score under 0.55; a lead of 0.07 is better, less is equal. Six items were checked by eye against the rubric. Four agreed. c170 changed the rule to "neither first": both sides gave the peak panel a thin strip. c156 is left at equal, where the eye leaned towards A. The judgments were entered through the screen's buttons. They describe disagreement quality only and do not change the result, which the 54 of 200 already decided.

### As built

| Item | What it is |
| --- | --- |
| Pins | `studio/comic/mica.py`: code `akivet/Mica-v0.1-4B` at `24e8cea`, each `mica/*.py`, `codebook_255.json`, `calibration.json`, LICENSE and NOTICE by sha256; weights `sky7350/Mica-v0.1-4B` at `ca36594`, `Q5_K_M` GGUF plus tokenizer, template and config by sha256; runtime llama.cpp `b11010` CUDA 12.4 Windows zip and its cudart zip by sha256. `runtime_hash` covers all three. `tools/fetch_mica.py [code] [weights] [runtime]` streams through `.part` files, checks each hash and writes a `manifest.json` per part. Weights go to `models/mica-v0.1-4b`, code and runtime under `vendor/` in the data dir. `missing(settings)` names the part not fetched at its pin |
| Helper | `python -m studio.comic.mica_server` from the app's own conda env: Mica's unchanged `typesafe_server` handler behind a Bearer check on a per-launch token, bound to 127.0.0.1 on `STUDIO_MICA_PORT` (8010), `allow_reuse_address = False` (Windows SO_REUSEADDR would share a busy port), `CREATE_NO_WINDOW`, and a parent-PID watchdog that exits within a second of the backend. `DirectJudge` from `calibration.json`: n_ctx 4096, one sequence, max_length 4096. `mica.Helper` checks the budget and the port, starts it, waits for health (load timeout 180 s, cancel checked), hands out a `TypeSafeClient` (no retries, 30 s), and on close kills the process tree and waits for the card to return within 256 MiB of the pre-launch baseline (15 s). No separate environment: the app's transformers 5.17 renders Mica's prompts byte-identically to its pinned 5.5.0 |
| Budget | `estimate_mib` = GGUF bytes + KV (8 attention layers × 2 × 4 heads × 256 × context × 2 bytes) + recurrent state + 1024 MiB compute + 512 MiB CUDA context = 5064 MiB at 4096. It must fit under free memory minus 1024 MiB headroom, measured by `nvidia-smi` after Anima is offloaded and Ollama's models unloaded (`before_gpu`); otherwise the run fails with "Mica does not fit" and `fits: false`. An over-long question is refused by Mica's own tokenizer before inference (its 400 `max_length` becomes "longer than Mica's context") |
| Provider | `choice.PROVIDERS` jev / mica; one `ask(client, question, provider)` checks both answers the same way. `ComicLayoutRequest.provider`; a layout run takes the named provider or `choice.current(store)` (Mica only after an adopted comparison), 422 with the reason when that provider is not ready. No fallback to the other provider. Mica's answer records the helper's metrics as `runtime` on the page |
| Corpus | `tools/build_choice_corpus.py` (seed 12) wrote `assets/comic/choice/corpus-v1.json`: 200 agent-written questions, 1–8 panels (8/18/28/34/34/32/24/22), kinds dialogue 50, action 50, quiet 30, reveal 40, against 30, Korean turn hooks and hints. Frozen by sha256 in `choice.CORPORA` before either provider was asked; the longest is 3143 of Mica's 4096 tokens |
| Comparison | `ChoiceComparison` table. `POST /comic-choice-comparisons {corpus_id}` (422 without the key or Mica, 409 while one runs) queues `comic.compare`: Jev on all 200, then Mica on all 200, answers stored as they come. Agreement is exact top-1 over all 200, a failure counts as disagreement, `needed = ceil(count × 0.85)`. Metrics: failures, latency p50/p95, returned models, the helper's memory. `report_hash` digests the report. Status `running → needs_review`, `failed` on error, cancel or a dead run |
| Blind review | A/B per item from `sha256(comparison id / item id)`; until every disagreement is judged an item shows only the page intent and each side's label and frames, never a provider or error text. `POST …/judgments` saves better_a / better_b / equal / neither per item. Once all are judged the providers show; a report that cannot adopt settles to `retained_jev` |
| Adopt | `POST …/adopt {report_hash}`: 409 for a stale hash; 422 with the reasons unless the run is complete, agreements ≥ needed, Mica fitted and released the card, the installed runtime hash equals the compared one, and every disagreement is judged. Records hash, model and time; `current` becomes mica |
| Frontend | Layout card: an Ask [Jev / Mica] switch (default the current chooser), "Asking Mica…", "Mica's confidence", and the runtime line "Mica loaded in 8.0 s · 3,421 MiB of the card at its peak · card released". Comics → Layout chooser tab (`ChoiceCompare.tsx`): chooser summary, Compare, comparison rows, report with stat tiles, Adopt with its reasons, and the blind disagreement cards |

### Measured in the app

Backend on 8765 with the scratch data dir `artifacts/live-comic12`, `STUDIO_COMPILE=0`, the Jev key from the repo `.env` (never read). Frontend on Vite 5173, driven over CDP. Scratch episode "Scratch Mica layout", written by the agent.

- First question through the helper aborted it (exit 3, "OMP Error #15"): importing torch loads `libiomp5md.dll` next to llama's `libomp.dll`. The helper blocks the torch import (`sys.modules["torch"] = None`); Mica's prompt rendering does not need it and is unchanged. Torch here is cu130 (`*_13` DLLs), llama's are CUDA 12.4 (`*_12`), so the CUDA DLLs do not collide.
- Ask Mica on page 1 (4 panels): L01 at 26%, 0.48 s, 2080 tokens in; loaded in 8.0 s, 3,421 MiB above the baseline at peak, card released. Accepted at rev 8; the page line reads "chosen by Mica (L01)".
- Ask Mica on page 2, cancelled while loading: the run reads Cancelled, the process tree is gone, nothing listens on 8010, the card is back at 1000 MiB.
- Rendered page 1 panel 1 with Anima right after ("1girl, school uniform, empty classroom, window, afternoon sunlight, wide shot", 1936 × 544, seed 3246699269): a clean image, Anima resident again at 8.9 GB.
- The comparison (report `860aa8e1`): Jev 81 s for 200 questions, including one 20 s read timeout that its retry recovered; Mica loaded in 7.8 s and answered 200 in 1 min 45 s. Agreement 54 of 200 (27.0%). Failures: Jev 1, Mica 0. Latency p50/p95: Jev 203/266 ms (jev-1.13.0), Mica 500/609 ms. Mica's memory: baseline 1304 MiB, peak 4748 MiB (3,444 MiB above baseline, against the 5064 MiB estimate), after 1307 MiB, released. The helper exits with code 15 when killed.
- A second comparison cancelled during Jev's half reads "Failed · cancelled"; one Jev call already sent completed after the cancel and was dropped.
- Judging through the buttons: each saved at once and survived a backend restart. Once the last of the 146 was judged, the report read "Jev retained", "All judged: each page now says which was Jev and which Mica", and each card named its providers ("A · L09 · Mica", "B · NONE (generated) · Jev"). Judgments change the report hash (`860aa8e1` → `2ab45df2`), so an adopt must be made from the report as last read. A burst of clicks is safe: the endpoint changes the report without awaiting, so requests apply one at a time. While the tab is hidden the screen's polling pauses (TanStack Query's default) and catches up on return.
- Found live: the adopt reasons showed the raw status ("the comparison is retained_jev"). `choice.SETTLED` now words each settled status ("Jev was retained on this comparison", "the comparison failed", …), in the reasons and in the error for judging a settled comparison.
- Screen at 400 px (same-origin iframe): `scrollWidth` 400, one 333 px column, nothing past the edge.

Found in review, round 1 (each reproduced by a test first):

- A sampler thread that failed to start, after the helper was launched, skipped the reaping guard. The guard now begins right after launch, and only a started sampler is joined.
- A card that could not be read after the kill counted as released, because the baseline stood in for the missing reading. Released now needs an actual reading.
- Failures per provider, shown before the reveal, named the side showing "No answer". Until every disagreement is judged the report gives only the total (`failed`; `failures` is null), and the tile reads "3 in all · by provider once all are judged". Checked live on a synthetic unrevealed report in the scratch DB, deleted afterwards.
- A cancel during the last answer, or while Mica closed, let the comparison finish. It is now checked once each provider's pass has closed, which covers both cases; removing that check turns both new tests red.
- Any past adoption made Mica current, even after the pins or the context changed. `current` now needs an adoption of the installed runtime hash; the layout run and the chooser read it through `service.chooser`.

Found in review, round 2 (reproduced first):

- A comparison where one side answered no item still showed blind A/B cards. Its error and the empty model list named that side, and every "No answer" was its. `choice.judgeable` holds only for a finished review in which both sides answered. When it does not hold, the report is revealed, the buttons are locked and the section says it cannot be judged blind. Checked live on a synthetic failed report in the scratch DB, deleted afterwards. The same rule covers the "does not fit" branch of `finish`.
- A card that could not be read before launch skipped the budget check and was recorded as fitting. The helper now refuses to start ("could not read the card's memory") and records no `fits`. Since a helper is only launched on a measured card, the unmeasured branches in the sampler and in `close` are gone.

Found in review, round 3 (reproduced first): a cancel accepted after Mica's answers were saved but before the report was completed still let it complete, and adopt answered 200. The report is now completed inside a store callback, which runs on the event loop where the cancel is accepted, and that callback checks the flag first. A cancel before the write fails the comparison; one after it finds it finished. The check after each pass stays: a cancel during Jev's last answer never starts Mica, and a test now covers it.

Tests: `test_comic_mica.py`, 22 tests and 31 cases with a stub helper (`tests/mica_stub.py`): start, answer and reap; card not released; card not readable before launch or after the kill; a side that answered nothing, revealed and locked; a sampler that cannot start; a cancel after the last question (during Jev's or Mica's last answer, while closing, right after Mica's answers are saved); only an adoption of the installed runtime making Mica current; never ready; exit while loading; cancel while loading; port in use; does not fit; overflow and malformed answers; exactly 170 and 169 of 200 with 5 failures; runtime changed and stale hash; stable blind labels with providers hidden; the app end to end on a synthetic 178-of-200 report (judge 22, adopt, the next layout run uses Mica); a failed helper cannot adopt; cancelling a Mica layout run reaps it; a named provider that is not ready is refused; a dead run reads failed. The adopted path was exercised only on these synthetic reports.

The gate, after review round 4 (no new findings): the full backend suite gives 556 passed; frontend `npm test` 46 passed, `tsc -b` clean, oxlint adds no warnings; `ruff check` is clean on the changed files except `store.py`'s existing UP017.

### Deliberate cuts

- No Models-screen catalogue entry for Mica: `tools/fetch_mica.py` fetches it, and the chooser says what is missing and how to fetch it.
- The Hugging Face repo's `calibration.json` differs from the code repo's; the code repo's (the server's, temperature 1.124) is pinned and used.
- The live check ran with `STUDIO_COMPILE=0`; compile affects only Anima, not Mica.
- The corpus stays at v1 after this result, as the plan requires; a new corpus or quantization means a fresh full comparison.
