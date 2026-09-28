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

## Outcome (2026-09-28)

Result: panels render 1–8 candidates, default 2, one after another. Each is saved as it finishes. Groups of more than one are scored on the CPU by the pinned cafe_aesthetic classifier, and the highest score is kept. The user can keep any other, and an interrupted group resumes only its missing candidates. Every live check in the plan was run in the app.

### As built

| Item | What it is |
| --- | --- |
| Fetch | `tools/fetch_comic_scorer.py` downloads `cafeai/cafe_aesthetic` at `48a3437` into a temp dir and checks config, preprocessor, README and `pytorch_model.bin` by sha256. It loads the bin with `from_pretrained(weights_only=True, use_safetensors=False)`, requires no missing, unexpected or mismatched keys, and writes `model.safetensors`. The conversion is deterministic (sha256 `36e784c2…3715`), and the tool checks that hash. It keeps config, preprocessor, README and the safetensors (343,929,984 bytes), writes `manifest.json` (pins, repo, revision, licence AGPL-3.0, a note that the weights were converted), and swaps the whole directory into `models/cafe-aesthetic`. The Models screen lists it as "Comic candidate scorer (cafe_aesthetic, provisional)" with the fetch command |
| Scorer | `studio/comic/scoring.py`. `missing(settings)` holds until the manifest is a JSON object naming every pin and each file has its pinned size. It runs on every episode read, so it does not hash, but a partial install is refused before any render. `load()` builds the config, preprocessor and weights from bytes that hash to their pins, so an altered or foreign model is refused before it scores. `config()` sets num_labels 2 and rebuilds label2id from id2label, refusing any other id2label. The weights load strictly (`load_state_dict(strict=True)`) on the CPU in eval mode; any load error becomes "the scorer does not load as pinned". `probability()` requires logits of shape (1, 2) that are all finite, and returns softmax P(label 1) in double. `score_images(paths, model_manifest) -> list[Score]` loads once and scores one image at a time under `inference_mode` with the pinned `BeitImageProcessor`. `ComicRender(score=…)` is the replaceable callable; there is no registry |
| Shapes | `EpisodeSettings.candidates` (1–8, default 2). The panel stage has `candidates: PanelCandidates {count, base_seed, items: PanelCandidate[], selected_index, selected_by score/manual/single, selections[{index, by, at}], score_error, timing {render, score, total}}`. A `PanelCandidate` is `{index, seed, raw_artifact_id, score {value, scorer, version, preprocess}?, status pending/rendered/scored/failed, error, seconds}`. `PanelCandidate` is named apart from phase 10's layout `Candidate`, since both share the OpenAPI namespace. The stage also has `resume`: the missing indices, or null. The episode has `render_estimate {low, high, samples}` and `scorer_missing` |
| Seeds | A new run draws `base_seed` with `secrets.randbelow(2**32)`; candidate i uses `(base + i) mod 2**32`. The render snapshot (version 4) stores `{count, base_seed, seeds}`, and each planned step stores its concrete seed and a `candidate` key |
| Run | `POST …/runs {stage: render, candidate_count?, resume?}`: the two fields are allowed only for render, and never together. Count > 1 with the scorer missing is 422 with the setup message, before any job is queued. The recipe checks the scorer again before GPU work and fails the run if the files vanished. The prompt is expanded once, and each candidate's request hash is recorded. After every candidate the stage records its artifact and seconds (`candidate_rendered`). A failure marks it failed, and a cancel leaves it pending. Scoring runs after the last render, on the CPU, with cancel checked before and after. A score error is stored and nothing is selected. Ties go to the lower index |
| Resume | A cancelled or failed run whose inputs still hash the same can be resumed (`resume: true`). The group carries over with its seeds and stored images, and so do the earlier expansion and mono resolution. Only the pending indices are rendered; when none are pending, the group is only scored. Recovery after a backend restart matches each step by pipeline, seed and parents |
| Keep | `POST …/panels/{panel_id}/keep {expected_revision, candidate_index}` works on a review or accepted run whose inputs are current (409 otherwise); keeping the already-kept candidate changes nothing. It appends `{index, by: manual, at}`, sets the panel's image, seed and render size, and moves an accepted panel back to review. Every other image stays in the group. Accept refuses a group with nothing selected ("no candidate could be scored: keep one first") |
| Estimate | Uses the last 8 candidate renders on the episode: `count × min … count × max` seconds, shown as "about 1 min 17 s–1 min 49 s (from 2 renders)"; the actual totals are stored in `timing` |
| Frontend | `CandidatePicker.tsx` is the contact sheet (see DESIGN.md "Comic phase 13"). The editor's Renders settings have the count and its note. The panel inspector has the estimate, the disabled Render with its reason, the status text for each phase, Keep, and Resume |

### Measured in the app

Backend on 8765 with the scratch data dir `artifacts/live-comic13` (models joined to the repo's `models/`), `STUDIO_COMPILE=0`. Frontend on Vite 5173, driven over CDP. Scratch episode "Scratch candidates", 1 page, 1 panel, agent prompt "1girl, school uniform, sitting at desk, classroom, window, afternoon sunlight, looking outside, upper body", 848 × 1232, 30 steps.

- Scorer on the CPU (standalone, same code): model load 0.8 s, then about 0.5 s per image. The process grew by about 958 MiB of RSS including the torch and transformers imports, with a peak working set of 1304 MiB. On an agent image it gave 0.7444, the same as the reference transformers pipeline. In the app a whole scoring phase, load included, took 1.77 s for 2 images and 1.95 s for 3. After review round 1, hashing the weights before loading them adds about 0.3 s: 2.29 s for the same 2 images in a warm process, with the same scores. A fresh process's first call also pays the transformers import (10.7 s).
- Default 2: candidate 1 took 54.39 s (cold, including Anima's load) and candidate 2 took 38.73 s; scoring 1.77 s, total 94.98 s. Peak VRAM sampled at 9073 MiB. Scores were 0.9895 and 0.9937, so candidate 2 was kept by score. Both images were inspected: the same classroom scene, differently composed. The estimate read "about 1 min 17 s–1 min 49 s (from 2 renders)".
- Keep candidate 1 set image 1 and "Kept · your choice" (rev 7). Accept and Export PNG (1702 × 2400) followed. The export shows candidate 1, and after a full reload the panel reads Accepted with candidate 1 kept.
- Count 1: one render of 36.56 s (total 36.59 s), `selected_by: single`, no score and no scoring time; the sheet reads "Kept · the only one".
- Count 3, cancelled when the first candidate appeared (44 s after Render): the run settled as cancelled 7.5 s after the click, keeping artifact 4 and marking indices 1 and 2 missing. The half-rendered candidate 2 left no artifact. "Resume: render 2 more" rendered artifacts 5 and 6 only (37.61 s kept, then 38.70 s and 37.22 s). All three were scored (0.9827, 0.9859, 0.9808), and candidate 2 was kept by score; the run total was 77.95 s. Seeds 3971527144 to 3971527146.
- Scorer missing (manifest moved aside, then restored): `scorer_missing` carries the setup message, and with 3 candidates set Render is disabled with "Can't render 3 candidates: set 1 under Renders, or fetch the scorer (Models screen)".
- Screen at 400 px (same-origin iframe): `scrollWidth` 381 of 396, two 163 px cards a row.
- Found live and fixed:
  - The sheet showed "0 of 2" through a whole run. The `artifact.created` reload arrived before `candidate_rendered` had stored the candidate, because tagging runs between the save and the step's return. The editor now re-reads at most every 3 s on the render job's updates.
  - 0.989 and 0.994 both read "0.99"; scores now carry three decimals.
  - "no score" showed on candidates still rendering or pending.
  - The resume note said "kept" for rendered.
- Checks: backend 570 passed, ruff clean on the changed files, frontend tsc, oxlint and 47 tests.

### Deliberate cuts and notes for 13.1

- The setup error names the fetch command and the Models screen instead of linking to it: switching views unmounts the editor and would drop an unsaved draft.
- The sheet's progress depends on a timed re-read (3 s) on job updates, marked `ponytail:` in the editor. A server event per candidate is the upgrade if the lag matters.
- "Invalidates post-processing and continuation descendants": today the only descendant is an export, which goes stale when Keep changes the panel image. There is no face detail (phase 14) or continuation yet, so scoring runs on the raw t2i outputs, as the plan orders.
- For 13.1: on colour classroom renders the scores saturate at 0.98–0.99, and all 5 scored candidates fall within 0.013 of each other. The model card warns that it rates manga-like, messy or sketch images as not aesthetic, so monochrome panels are the risk to measure first. The scorer is used as-is.
