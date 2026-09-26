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
