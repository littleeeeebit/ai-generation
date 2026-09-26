# Phase 13 — Panel candidates and provisional scoring

Goal: render two candidates per panel by default, select the highest provisional aesthetic score, and let the user keep any candidate.

Prerequisite: [Phase 12](12-mica-comparison.md). The [overview](0-overview.md) defines shared persistence, privacy and verification contracts.

## Decisions this phase rests on

User-set candidate count, default 2; 1 skips scoring; best kept; one image generation per panel candidate; aesthetic criteria are settled only in a later 13.1 plan after this phase is implemented.

## Verified facts (2026-09-27)

- [cafeai/cafe_aesthetic](https://huggingface.co/cafeai/cafe_aesthetic/tree/48a343764f786abc1ca8aaddfcd60a688a70da9b) is an inspectable Beit image classifier, AGPL-3.0. Its [config](https://huggingface.co/cafeai/cafe_aesthetic/raw/48a343764f786abc1ca8aaddfcd60a688a70da9b/config.json) has `id2label` 0=not_aesthetic, 1=aesthetic but a stale ImageNet `label2id`; normalize the inverse mapping explicitly.
- The repository supplies PyTorch/transformers/Pillow already. The ~86M-parameter classifier implies roughly 344 MB fp32 weights before activation/loader overhead; CPU batch 1 avoids GPU competition. Usefulness for this comic is unmeasured.

## Scope

In: Sequential candidate generation, pinned default classifier, narrow replaceable scorer function, candidate selection/history and render cost estimates.

Out: Aesthetic rubric, scorer bakeoff, thresholds or score-based automatic extra retries. Do not create `13.1` yet.

## Repository changes

```text
tools/fetch_comic_scorer.py          pinned safe weight acquisition
backend/studio/comic/scoring.py     score_images function and metadata
backend/studio/recipes/comic.py     candidate loop and scoring
backend/studio/comic/models.py      candidate groups and selections
frontend/src/comic/CandidatePicker.tsx score and keep controls
backend/tests/test_comic_candidates.py
```

Paths below existing directories are additions unless described as changes. Reuse the preceding phase’s modules rather than introducing parallel services.

## Work items

### 1. Fetch and load the provisional scorer

Pin revision `48a343764f786abc1ca8aaddfcd60a688a70da9b`, config, preprocessor and weight checksum. Load on CPU with no remote code. The repository exposes a PyTorch bin: use `weights_only=True`, then optionally convert to safetensors in the fetch tool. Set num_labels=2 and rebuild label2id from id2label before loading. Reject shape mismatch and nonfinite output; never invent a score. Store licence and model manifest with the download.

### 2. Expose the intentionally small scoring boundary

`score_images(paths, model_manifest) -> list[Score]` loads once and processes sequentially using the pinned preprocessor. Default score is softmax probability of label 1, not a calibrated quality claim. Include scorer ID/version and preprocessing hash. A callable parameter allows a future scorer replacement; do not build a plugin registry. Ties choose lower candidate index deterministically.

### 3. Render and persist candidates

Allow 1–8 candidates, default 2, batch 1. Derive distinct reproducible seeds from the base seed and candidate index, storing concrete values. Save each candidate immediately and record progress. N=1 never loads the scorer. N>1 requires a valid model before GPU work starts; missing weights produce a setup error with a link to model fetching. Group all IDs by panel/candidate so later face-detail outputs cannot be mistaken for separate candidates. Interrupted groups retain finished images and offer resume for missing indices only.

### 4. Let the user override selection

Show a candidate contact sheet with provisional score, seed and Keep. Score raw candidates before face detail so only the selected image pays the detail cost. A manual Keep records provenance and invalidates post-processing and continuation descendants. Estimate candidate count×measured per-render time, present it as a range and record actual totals. Run the scoring phase with all image candidates on CPU; no concurrent GPU inference.

## Request, response and stored shapes

```text
Candidate {index, seed, raw_artifact_id, score:{value,scorer,version}?,
  status:pending|rendered|scored|failed}
PanelCandidates {count:2, base_seed, items:[], selected_index,
  selected_by:"score"|"manual"|"single"}
POST /comics/{id}/panels/{panel_id}/keep
  {expected_revision,candidate_index}
```

The `render` run accepts selected panel IDs and optional candidate_count; resolved count lives in the run snapshot.

## Checks

### Automated

Fake scores test N=1 never loading the scorer, stable seeds, tie handling, failed score, NaN and interrupted candidate groups. A small synthetic tensor check confirms the label mapping and probability index. Verify old candidate images remain accessible after changing the kept one.

### Live in the app

Use the scratch app and agent-authored data under the overview’s verification contract. Render a scratch panel with the default 2 candidates, inspect both and the selected result, Keep the other, save/reopen and export. Set count 1 and confirm scoring is skipped. Cancel a 3-candidate run after the first output and resume without regenerating it. Record scorer latency/RAM and candidate render timings.

## Exit criteria

Candidates are independently saved, reproducible, scored and selectable. Default 2 works within the resource budget; N=1 works without scorer weights. Implementation evidence is sufficient to write the deliberately deferred 13.1 plan next.

## Risks

This classifier is a provisional default, not evidence of anime aesthetic alignment. Scores must remain labelled as provisional until 13.1 defines criteria. CPU scoring can add latency but avoids risking the 10 GB GPU budget.
