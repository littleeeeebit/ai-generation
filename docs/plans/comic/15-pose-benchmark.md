# Phase 15 — Measure anime pose extraction

Goal: measure pose extraction recall on generated anime images before choosing the library extractor, with a usable manual correction path.

Prerequisite: [Phase 14](14-continuity.md). The [overview](0-overview.md) defines shared persistence, privacy and verification contracts.

## Decisions this phase rests on

Pose library comes from generated images tagged by shot/action/headcount; choose extractor by measured anime recall first; estimate before model experiments.

## Verified facts (2026-09-27)

- [preprocess.py](../../../backend/studio/engine/preprocess.py) currently runs DWPose/YOLOX on CPU ONNX and maps whole-body points to the existing editor format.
- [rtmlib](https://github.com/Tau-J/rtmlib) exposes DWPose/RTMW ONNX paths; [transformers ViTPose](https://huggingface.co/docs/transformers/model_doc/vitpose) documents a separate top-down pose model. [Illustrated-character research](https://arxiv.org/abs/2108.01819) motivates anime-specific evaluation but does not establish an available compatible checkpoint.

## Scope

In: Versioned synthetic anime benchmark, annotation UI reuse, bounded candidate inventory, detector/keypoint diagnostics and a selection report.

Out: Training a detector, assuming paper results transfer, building a pose library before measuring extraction.

## Repository changes

```text
tools/fetch_pose_candidates.py       pinned eligible checkpoint manifests
backend/studio/comic/pose_benchmark.py metric computation and adapters
backend/studio/api/comic.py          benchmark dataset/run/report endpoints
frontend/src/comic/PoseBenchmark.tsx capture, correction and results
frontend/src/PoseEditor.tsx          reuse through props
backend/tests/test_comic_pose.py
```

Paths below existing directories are additions unless described as changes. Reuse the preceding phase’s modules rather than introducing parallel services.

## Work items

### 1. Define the benchmark before running it

Create 120 agent-generated images in scratch through Comics: 12 buckets covering close/full body, occlusion, foreshortening, one/two/three people and stylized proportions, 10 each. Keep seed/prompt/shot metadata and no user images. Generate at existing 1 MP defaults, reuse these images for every candidate. Manually annotate visible persons, body boxes and the 18 body joints using the existing pose editor, marking invisible joints. Reserve 20 for confidence calibration and freeze 100 for evaluation.

### 2. Inventory and preflight candidates

Include existing DWPose, one official RTMW ONNX configuration from rtmlib and one documented ViTPose base checkpoint. Resolve exact code/checkpoint revisions, licence, file size and preprocessing from primary sources into the manifest before downloading. An illustration-specific candidate enters only if a usable checkpoint/licence and reproducible inference path exist; otherwise record excluded with evidence. Estimate CPU RAM and any GPU residency, default CPU batch 1, and skip candidates whose resources already rule them out.

### 3. Separate detection from keypoint failure

Measure person recall at box IoU≥0.5 and joint PCK at 0.1 times ground-truth bbox max dimension on visible joints. Report end-to-end usable-pose recall: matched person with ≥80% visible joints correct. Also run keypoint-only scoring using the same ground-truth boxes where the adapter permits it, exposing detector misses separately. Include bucket breakdown, false positive persons, median/p95 latency and peak memory. Calibrate each confidence threshold only on the 20-image set, then freeze it.

### 4. Select by declared rule

Among candidates fitting memory and p95≤10 seconds per 1 MP image on this machine, choose highest usable-pose recall on the frozen 100, ties within one percentage point resolved by lower latency. Require ≥70% usable recall for unattended extraction; otherwise retain the best measured extractor in assisted mode with mandatory preview/correction. If none is runnable, existing DWPose plus manual correction remains the capture tool, labelled unqualified for automatic use. Publish counts, manifest hashes and exclusions; no invented success rate.

## Request, response and stored shapes

```text
PoseBenchmark {id,corpus_hash,split:{calibration:20,test:100},annotations_version,
  candidates:[{id,manifest,threshold,person_recall,pck,usable_recall,
    bucket_metrics,p50_ms,p95_ms,peak_ram,peak_vram,status,exclusion_reason?}],
  selected_id,mode:"automatic"|"assisted",selection_rule_version}
POST /comic-pose-benchmarks/{id}/runs {candidate_ids:[...]}
```

Annotations store normalized coordinates, visible flags and explicit person IDs; predictions use the phase-6 pose schema.

## Checks

### Automated

Synthetic perfect/missing/swapped persons and visible-joint fixtures test matching, PCK denominators, calibration/test separation and tie selection. Verify missing checkpoint records excluded rather than zero accuracy. Annotation save/reload must preserve invisibility and coordinates.

### Live in the app

Use the scratch app and agent-authored data under the overview’s verification contract. Open Pose benchmark, capture agent-generated samples, mark bodies/joints with the existing editor, freeze the split and run eligible candidates from the UI. Inspect failure thumbnails and final report; correct one missed anime pose manually and save it as a reusable capture. Record actual timing/resources without reading real image folders.

## Exit criteria

A reproducible report selects automatic or assisted extraction using measured anime recall. The correction workflow is usable regardless of model quality. All untested candidates have explicit reasons.

## Risks

Annotation costs time and carries human error; review a fixed ten-image sample before freezing. Availability of illustration-specific weights remains unresolved until implementation inventory; it is not a reason to skip the runnable baselines.

## Outcome (2026-09-28)

Result: the report selects **RTMW-l with rtmlib's HumanArt YOLOX-m, in assisted mode**. On the frozen 100 test images it has 66.2% usable-pose recall (92 of 139 persons). That is the best of the three candidates that fit, but under the 70% bar for unattended use, so every capture must open a preview to correct. DWPose (53.2%) and ViTPose-B (56.8%) were measured, and the illustration-specific estimator is excluded with its evidence. Report hash `487ffd61`, on corpus `925a09dc` and annotations `94b356ac`, rule version 2. The correction path was used live: a missed pose was corrected in the editor and saved as pose map #121. Every live check in the plan was run in the app. The annotation deviates from the plan: it was made by the agent's eye through the app's API, not joint by joint in the editor (see Deliberate cuts).

### As built

| Item | What it is |
| --- | --- |
| Corpus | `assets/comic/pose/corpus-v1.json`: 12 buckets × 10 agent-written prompts (close-up, cowboy shot, full body standing, full body action, sitting/crouching/lying, partly hidden, foreshortened, from behind, two apart, two touching, three people, stylized proportions), pinned by sha256 in `PROMPTS`. Each sample's seed is `sha256("v1/<bucket>/<i>")[:4]` |
| Drawing | `comic.pose_samples` renders each missing sample as a `t2i.anima` step at the 1 MP defaults for its ratio (3:4 880 × 1184, 2:3 832 × 1248, 3:2 1248 × 832). Each image lands on its sample as soon as it is saved. It is a `comic.*` job, so the gallery never shows these images |
| Annotation | `GTPerson {id, box (x0, y0, x1, y1), joints: 18 × [x, y, visible]}`, as fractions of the image. A visible joint must lie on the image; a hidden one may lie off it (−1 to 2). Ids are unique, there are at most 8 persons, and a person needs at least one visible joint. A save names `expected_version` (409 when stale), and a new image resets the annotation. The editor is `PoseEditor` with `inspector` (people, +Person, Remove, per-joint X/Y % fields and a Visible switch, click-to-place moving on to the next joint) and `boxes` (box fields, draggable corners, Fit box to the visible joints). The control pose map editor is `PoseMapEditor` on the same component. The shared types and colours live in `openpose.ts` |
| Review and freeze | `review_ids` draws a fixed review sample: 10 images, at most one per bucket, ranked by `sha256("review/<id>")`. Freeze needs every image drawn and annotated and all 10 reviewed. It names `expected_revision`, draws the split (20 calibration images, at most 2 per bucket, by `sha256("split/<id>")`), hashes every image file into the corpus hash and the annotations into their own hash, and locks the annotations |
| Candidates | `CANDIDATES` records for each candidate its source revision, licence, preprocessing and per-file size and sha256. DWPose is the studio's extractor (`preprocess.DWPose.detect`, which now also reads given boxes). RTMW is `rtmw-dw-x-l_384x288` plus `yolox_m_humanart`, the openmmlab onnx_sdk exports rtmlib's `performance` mode names, read through the same SimCC code with rtmlib's mean score. ViTPose is `usyd-community/vitpose-base-simple` plus `PekingU/rtdetr_r50vd_coco_o365` through transformers 5.17, which needs `scipy` (added at 1.18.1; a candidate lacking a package reads "needs scipy"). `tools/fetch_pose_candidates.py rtmw vitpose` fetches both, checks every file and writes the manifest last. The bizarre-pose-estimator is excluded: no pinnable checkpoint (a Google Drive zip with no revision or checksum, Lightning pickles), no multi-person path (one box per image from a segmentation), a PyTorch 1.8.1 Docker environment, and a Space in BUILD_ERROR. Files are 351 MB (DWPose), 331 MB (RTMW) and 516 MB (ViTPose), all run on the CPU at batch 1 |
| Measure | `comic.pose_bench` runs the named candidates one after another. Each image is read twice: end to end, and keypoint-only in the annotated boxes. Latency is the end-to-end read (p50, p95 over all 120), with loading timed apart. Memory is the process's peak RSS above its baseline, sampled every 20 ms. A candidate not fetched at its pins or not matching them is recorded `excluded` with the fetch command, never scored zero. A failure is stored as that run's result and the next goes on. A cancel stores the current and later runs `cancelled`. A run still `running` whose job ended (a restart) reads `failed` |
| Metrics | Persons match one to one at box IoU ≥ 0.5, greedily by IoU. PCK counts a visible joint as correct within 0.1 × the box's longer side in pixels. A person is usable with at least 80% of its visible joints correct; usable recall is over all ground-truth persons. Also reported: false persons, invisible joints drawn, the keypoint-only PCK and usable recall, and every metric per bucket |
| Calibration (rule 2) | The threshold is the one with the best joint F1 on the 20 calibration images (a wrong, invisible or unmatched joint drawn counts as a false positive), the lowest on a tie. The thresholds tried are 20 quantiles (0th to 95th percentile) of the candidate's own calibration scores. Rule 1's fixed 0.05–1.0 grid is gone: RTMW's scores run 0.9–7.8, so no threshold on that grid dropped a joint. The report counts only runs under the current rule |
| Selection | `select()`: among candidates measured on the CPU within 4096 MiB RSS and p95 ≤ 10 s, the highest usable recall wins; within one point, the lower p50. At least 70% is automatic, under it assisted. With nothing measured, DWPose with manual correction is labelled unqualified. A row shows the latest run while one runs, otherwise the latest measured run, so a cancelled or failed re-run keeps the measurement. An excluded candidate always reads excluded |
| API | `GET/POST /comic-pose-benchmarks`, `GET /{id}`, `POST /{id}/samples/generate`, `PUT /{id}/samples/{sid}/annotation`, `POST /{id}/samples/{sid}/review`, `POST /{id}/freeze`, `POST /{id}/runs {candidate_ids}`, `GET /{id}/runs/{rid}` (per-sample predictions and scoring for the failure view). Tables `pose_benchmark` (samples, annotations and the frozen split in `data_json`, with `revision`) and `pose_run`. The plan's shape is `report` on the benchmark: `{rule_version, corpus_hash, annotations_version, split, selected_id, mode, reason, limits, candidates[...], report_hash}`. Latency is in seconds (`p50`, `p95`) and memory in MiB (`peak_ram_mib`, `peak_vram_mib` null on the CPU); `mode` also takes `unqualified` |
| Frontend | Comics › Pose benchmark (`comic/PoseBenchmark.tsx`) holds: Start the v1 benchmark; Draw the N missing images with progress and Cancel; the image grid with its filter (all, not annotated, review sample, each bucket), white annotation overlays and Checked by eye on review images; Freeze with its blockers listed; the extractors with Measure and Cancel; the report (stat tiles, the table with Failures, usable poses by kind of shot, notes and exclusions, Pins and hashes); and Failures, where each test image with a miss shows the annotation in white and the prediction in OpenPose colours at the run's threshold. Opening a failure opens the prediction in the editor, and Save as pose map submits `control.extract` with those keypoints. See DESIGN.md "Comic phase 15" |

### Measured in the app

Backend on 8765 with the scratch data dir `artifacts/live-comic15` (models joined to the repo's `models/` by a junction), `STUDIO_COMPILE=0`; frontend on Vite 5173, driven over CDP.

- **Drawing.** Start the v1 benchmark, then Draw the 120 missing images: `comic.pose_samples` ran 16:48–18:13, 84.7 min, about 42 s per image. There are 40 images at each ratio.
- **Annotation.** 170 persons in 120 images, 2,242 of their 3,060 joints marked visible. The test split holds 139 persons, the calibration split 31. See the first Deliberate cut for how the annotation was made. The editor itself was used on close-01: click-to-place with auto-advance, box fields, a corner drag, and Save annotation through the versioned PUT. The review sample (close-09, cowboy-03, full_action-04, sitting-09, occluded-04, foreshortened-03, back-03, two_contact-03, three-05, stylized-03) was checked against an overlay sheet and marked Checked by eye in the UI. Freeze came at 18:14:47. Uncertain annotations were sitting-04, stylized-10 and occluded-10, where only a right ear shows.
- **Discarded runs.**
  - The first rule-1 run overlapped a pytest run, so its latency was contaminated.
  - The second was cut by a power loss at 18:46 with DWPose done. On restart the job read `failed · interrupted`, the unfinished runs were reconciled as failed, and the report fell back to DWPose, assisted. That was recovery working. It also showed that the excluded candidate, queued behind the others, read `failed`; that was fixed.
  - The third, rule 1, selected RTMW automatic at 74.1%. Its calibrated threshold was 0.05 and it drew every invisible joint. Its F1 was flat at 0.6283 across the whole 0.05–1.0 grid, because its scores run 0.92–7.78 (p1–p99). So the threshold never took effect, and usable recall, which does not charge for drawn invisible joints, favoured it. Rule 2 (quantile grid) followed. Before re-measuring, the stored predictions were re-scored under rule 2: RTMW 66.2% at 2.99, DWPose 53.2%, ViTPose 56.8%.
- **The rule-2 run** (19:14:51–19:25:31, all three from the UI) matched that estimate exactly:

| Candidate | Threshold | Persons found | PCK | Usable (end to end) | Usable (keypoint-only) | False persons | Invisible drawn | p50 / p95 | Load | Peak RSS |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| DWPose | 0.546 | 87.1% | 77.7% | 53.2% (74/139) | 51.1% | 11 | 51.4% | 1.68 / 2.40 s | 2.6 s | 547 MiB |
| RTMW | 2.989 | 92.1% | 85.0% | **66.2% (92/139)** | 68.3% | 20 | 65.7% | 1.39 / 2.13 s | 0.9 s | 505 MiB |
| ViTPose-B | 0.624 | 82.0% | 81.5% | 56.8% (79/139) | 61.2% | 43 | 59.5% | 0.76 / 1.25 s | 6.9 s | 1060 MiB |

- **Usable poses by bucket** (test persons; DWPose / RTMW / ViTPose): close-up 8/7/3 of 9; cowboy 8/8/7 of 8; full standing 8/8/9 of 9; full action 6/8/6 of 9; sitting 3/3/4 of 8; partly hidden 4/5/3 of 9; foreshortened 2/3/2 of 8; from behind 6/8/7 of 8; two apart 8/13/11 of 17; two touching 8/8/9 of 19; three 11/14/16 of 26; stylized 2/7/2 of 9.
  - RTMW's lead comes from stylized proportions (chibi), action and two-apart images.
  - Touching pairs, sitting and foreshortening defeat all three. Those are where assisted mode's preview matters.
  - The keypoint-only numbers are close to end-to-end (RTMW 68.3% against 66.2%), so the misses are mostly keypoints, not the detector. The exception is ViTPose, whose RT-DETR both misses persons (82.0% found) and adds 43 false ones.
- **Contact sheet.** One test image per bucket shows the annotation and each candidate's prediction at its threshold (`sheet-results.png`, scratch). It agrees with the table.
- **Resources.** Everything ran on the CPU, with no GPU residency. Peak RSS above baseline was 505–1060 MiB, far under the 4096 MiB limit. p95 was at most 2.4 s against the 10 s limit, so all three fit. Latency moved between runs with machine load: DWPose p95 was 5.39 s in the contaminated run, 3.81 s in the interrupted one, and 2.40 s here. The rule does not turn on it at any of them.
- **Correction.** RTMW's Failures listed 38 test images with a miss. The thumbnails showed the white annotation and the coloured prediction on the image, and each card has an accessible name ("Correct full_action-04"). full_action-04 (a knight in armour, 0/1 usable) opened in the editor with RTMW's prediction. The editor was used to:
  - add the missed neck, left shoulder, left wrist and left knee;
  - move the right knee;
  - hide the helmeted eyes and ears.

  "Save as pose map" then read "Saved full_action-04 as pose map #121; it is in the gallery for Control". #121 is a `control.extract` artifact whose parent is #34 (the sample's image) and whose request carries the corrected keypoints. Its rendered map shows the corrected skeleton.
- **Cancel.** Measure (DWPose alone), then Cancel, sent `DELETE /jobs/7`, and the job ended `cancelled` at 5.8%. Before the fix below, that cancelled run would have replaced DWPose's measurement in the report. After it, DWPose still read Measured at 53.2% and the verdict stayed RTMW · assisted.
- **Fixed during these checks:**
  - An excluded candidate read `failed` or `cancelled` when its queued run ended early.
  - RTMW's threshold did nothing on the fixed grid (rule 2).
  - A cancelled or failed re-run hid a completed measurement.
  - The editor's X/Y fields clipped their values (52 → 60 px).
  - On a narrow screen the editor's image overlapped the joint list. Below `lg` the body is now one scrolling column.
  - The Visible checkboxes had no names ("Nose visible", …).
  - The response data's tuples arrive as arrays in the types (openapi-fetch's `Readable<>`); the page now reads them as the schema's `Bench`.
- **Fixed in review (round 1):**
  - Save annotation sent the version of the latest refetch, not the one the editor opened on, so a newer save from another tab could be overwritten. It now sends the opened version and gets a 409.
  - A generation job posted to `/jobs` by hand could land on a frozen or already drawn sample and drop its annotation. `record_sample` now refuses it, and the job fails.
  - Re-measuring a candidate whose Failures were open crashed the page: the row's run id changed under the viewer. The viewer now holds the row it was opened from. Checked live: RTMW Measure while its Failures were open, the viewer stayed with its 38 cards, then Cancel (job 12 `cancelled`) returned the row to Measured 66.2%.
  - Thresholds were rounded to four decimals, which can lift the lowest above the score it came from. They are now unrounded. Re-scoring the stored predictions with exact quantiles moves the thresholds only in the fifth decimal (DWPose 0.54617, RTMW 2.98852, ViTPose 0.62382), with every test metric and the selection unchanged, so the rule-2 runs stand and were not re-measured.
- **Fixed in review (round 2):**
  - A `comic.pose_bench` job posted to `/jobs` by hand could name a finished run and replace its measurement. `open_runs` now checks, at job start and again on each write, that every run is a running run of that benchmark and candidate. Checked live: a job naming the finished DWPose run as `bizarre` (job 13) failed with the Conflict before measuring, and the report stayed identical.
  - Checked by eye did not name the annotation it applied to, so a delayed check could land on a newer annotation nobody had looked at. The review request now carries `expected_version`, and a changed annotation gets a 409.
- **Fixed in review (round 3):** a run cancelled while queued stays `running` until the next read reconciles it, and a job posted by hand could claim it. Both recipe writes now also require the owning job (the run's `job_id`, the benchmark's generation job) to be the one running. The queue runs one job at a time, so that job is the recipe itself. Checked live: t2i job 14 held the queue, RTMW measurement job 15 was cancelled while queued, and job 16, posted by hand onto its run, failed with the Conflict. The report stayed identical.
- **Hidden tab.** A hidden tab stops polling (TanStack Query pauses `refetchInterval` in the background) and catches up on focus or reload. A "Running" row therefore stays until the tab is looked at again. The data is unaffected.
- **Checks.** The full backend suite passes on the final code (621, including 21 in `test_comic_pose.py`). `ruff check` shows no new findings in the changed files; the one left, `store.py` UP017, predates this phase. Frontend tsc is clean, oxlint shows nothing in the changed files, and 51 tests pass (3 in `comic/pose.test.ts`).

### RTMW in the studio's extractor

Added after the report, at the user's request: the selection now drives the studio's own pose extraction, not only phase 16's capture.

- **`control.extract`** takes `extractor: "rtmw" | "dwpose"`, default `rtmw`. A redraw that carries keypoints runs neither.
- **`preprocess.Rtmw`** holds the benchmark's model pair and reading, and the benchmark's `RtmwReader` now wraps it. Its re-read of four stored samples matched the recorded predictions exactly.
- **Scores.** RTMW's raw SimCC scores (about 1–8) are scaled by `score / 2.9885 × 0.3`. The calibrated threshold therefore lands exactly on the drawing's `MIN_SCORE`, and the neck rule (both shoulders over it) still holds.
- **Model files.** The files are in `settings.rtmw_dir` (`models/pose/rtmw`), and the Models screen lists them as "RTMW, anime pose extraction" with its fetch command. Without the files, extraction fails and names `python tools/fetch_pose_candidates.py rtmw`.
- **Assisted mode.** Extract pose opens the pose editor on the new map, with a note that RTMW gets about two in three anime poses right. Cancel keeps the map as extracted, and Save redraws it through `control.extract`.
- **Live check.** Source #122 is an agent-prompted t2i image of a girl running and looking back.
  - Extract pose made #123 with RTMW, and the editor opened on it at 13 of 18 joints. The shoulders and hips were missed at scaled 0.26–0.29, just under the line.
  - DWPose on the same image (#124, through `extractor: "dwpose"`) drew the torso but misplaced an arm.
  - In the editor, the neck, both shoulders, the left elbow, the right wrist and the left knee were placed, and the right elbow was hidden. Save pose made #125 (parent #122, 17 of 18, keypoints body/face/hands only), and the Pose chip switched to #125.
  - One grid (`rtmw-extract-grid.png`, scratch) shows #122, #123, #124 and #125 side by side.
- **Checks.** The full backend suite passes (623, adding tests for the score scaling and the missing-files message). The existing lllite test now asks for `extractor: "dwpose"`, since its fixture fakes DWPose only. `ruff check` shows nothing new; the import-order findings in `test_control_detailer.py` and `tools/smoke_control.py` were there before this change.
- **Narrow screen.** At 400 px the editor is one column with no horizontal overflow. +Person, Remove, a Visible switch, joint picking, Reset and Cancel each changed the state as expected.

### Deliberate cuts

- **Who annotated.** The 120 images were annotated by the agent, not by hand in the editor. Each image was read on a 5% grid (with crops where needed), the annotations were saved through the same versioned `PUT …/annotation` the editor uses, and every batch was checked on an overlay sheet. The editor was used on one sample and for the correction. The plan's risk (annotator error) therefore applies with one annotator and no second reader. A person re-checking the three uncertain images, or the 38 RTMW failures, would firm up the numbers; each changed annotation stales the freeze by design.
- **Sample size.** The corpus is one model's style (Anima) and 120 images. One person in a single-person bucket is 11 points of that bucket, so the bucket rows are indications. The headline gap between RTMW and ViTPose is 13 persons of 139.
- **Invisible joints.** Usable recall does not charge for drawn invisible joints; the joint F1 that picks the threshold does. RTMW still draws 65.7% of the invisible joints at its threshold, which assisted mode's preview is there to catch.
- **Detector and keypoint pairs.** Each candidate keeps its own detector: DWPose's YOLOX-L, RTMW's HumanArt YOLOX-m and ViTPose's RT-DETR. Crossing detectors with keypoint models was not measured.
- **One threshold for all 133 points.** RTMW's threshold was calibrated on the 18 body joints. `control.extract` scales the face and hand scores by the same factor, which was never measured on them.
- **Draw's Cancel** shares Measure's handler and was not pressed live, because nothing was left to draw.
