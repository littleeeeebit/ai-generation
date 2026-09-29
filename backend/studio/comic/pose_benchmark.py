"""The anime pose benchmark (comic phase 15): which pose extractor reads generated anime poses,
measured before any pose library is built on one.

Samples: 120 images the app generates from agent-written prompts (assets/comic/pose/corpus-v1.json,
twelve buckets of ten, pinned by sha256 in PROMPTS) under a comic.pose_samples job, so they stay
out of the gallery. Each is annotated by hand in the pose editor: every visible person with an
explicit id, a body box and the 18 OpenPose body joints, each visible or not, all as fractions of
the image. Freezing draws the split (SPLIT: at most two calibration images per bucket, by hash),
requires the fixed review sample (REVIEW images, one per bucket at most) to have been checked, and
hashes the images and the annotations. After that the annotations are locked and a run measures
only against those hashes.

Metrics, per candidate, on the test images:
- person recall: ground-truth persons matched one-to-one by box IoU >= IOU, greedily by IoU;
- PCK: correct visible joints of matched persons over their visible joints, where a joint is correct
  when drawn (score at or above the candidate's threshold) within PCK x the ground-truth box's
  longer side;
- usable recall: persons matched with at least USABLE of their visible joints correct, over all
  ground-truth persons (the end-to-end number the rule ranks by);
- the same PCK and usable recall reading the ground-truth boxes instead of the detector's
  (keypoint-only), so a detector miss shows apart from a keypoint failure;
- false persons (unmatched predictions drawing any joint), invisible joints drawn, latency (p50,
  p95 over every image, loading apart) and the process's peak resident memory above its baseline.
The threshold is the one with the best joint F1 on the calibration images (a wrong, invisible or
unmatched joint drawn is a false positive), the lowest on a tie, frozen with the run. The thresholds
tried are LEVELS quantiles of the candidate's own joint scores on those images, since the scales
differ: DWPose and ViTPose score about 0-1, RTMW's SimCC maxima about 1-8.

Selection (RULE_VERSION): among measured candidates within RAM_LIMIT_MIB, on the CPU and at p95 <=
P95_LIMIT seconds per image, the highest usable recall; within TIE of it, the lower median latency.
At AUTOMATIC or more the extractor may run unattended ("automatic"); below, every capture opens a
preview to correct ("assisted"). With nothing measured, DWPose and manual correction stay the
capture tool, labelled unqualified for automatic use.

Candidates are pinned in CANDIDATES: DWPose (the studio's control extractor), RTMW with rtmlib's
HumanArt YOLOX (fetched by tools/fetch_pose_candidates.py), ViTPose-B with RT-DETR through
transformers (same tool), and the illustration-specific estimator the phase 15 plan cites, excluded
with its evidence. All run on the CPU at batch 1.
"""

import gc
import hashlib
import importlib.util
import json
import math
import threading
import time
import uuid
from collections import Counter
from pathlib import Path
from typing import Annotated

import numpy as np
from PIL import Image
from pydantic import BaseModel, ConfigDict, Field, model_validator

from studio.jobs.store import Artifact, Job, PoseBenchmark, PoseRun, Store, now
from studio.settings import REPO_ROOT, Settings

JOINTS = 18
NAMES = (
    "nose", "neck", "right shoulder", "right elbow", "right wrist", "left shoulder", "left elbow", "left wrist",
    "right hip", "right knee", "right ankle", "left hip", "left knee", "left ankle", "right eye", "left eye",
    "right ear", "left ear",
)  # fmt: skip
IOU = 0.5
PCK = 0.1
USABLE = 0.8
AUTOMATIC = 0.70
P95_LIMIT = 10.0  # seconds per 1 MP image
RAM_LIMIT_MIB = 4096  # the process's peak above its baseline while the candidate loads and reads
TIE = 0.01
RULE_VERSION = 2  # 2: thresholds from each candidate's score quantiles (1: a fixed 0.05-1.0 grid)
SPLIT = {"calibration": 20, "test": 100}
PER_BUCKET_CALIBRATION = 2
REVIEW = 10
LEVELS = 20  # thresholds tried: the 0th, 5th … 95th percentile of the calibration joint scores
MAX_PERSONS = 8

PROMPTS_DIR = REPO_ROOT / "assets" / "comic" / "pose"
PROMPTS = {"v1": "aa5bbf090736a019926001ee215084e3941d7b539881bbb1e66406e34ff97726"}
FETCH = "python tools/fetch_pose_candidates.py"
MANIFEST = "manifest.json"

# COCO-17 body order to OpenPose's 18, the neck (1) made from the shoulders (rtmlib's
# convert_coco_to_openpose: their mean, at the lower score).
COCO_TO_OPENPOSE = (0, None, 6, 8, 10, 5, 7, 9, 12, 14, 16, 11, 13, 15, 2, 1, 4, 3)

CANDIDATES = {
    "dwpose": {
        "name": "DWPose (YOLOX-L + dw-ll_ucoco_384)",
        "source": "yzd-v/DWPose @ 1a7144101628d69ee7a3768d1ee3a094070dc388, as the studio's pose control reads it "
                  "(engine/preprocess.py, a port of easy_dwpose 1.0.2)",
        "licence": "Apache-2.0",
        "dir": "pose/dwpose",
        "files": {
            "yolox_l.onnx": (216_746_733, "7860ae79de6c89a3c1eb72ae9a2756c0ccfbe04b7791bb5880afabd97855a411"),
            "dw-ll_ucoco_384.onnx": (134_399_116, "724f4ff2439ed61afb86fb8a1951ec39c6220682803b4a8bd4f598cd913b1843"),
        },
        "preprocess": "image to a 512 short side (sides multiples of 64), RGB; YOLOX-L on a 640 letterbox, person "
                      "score > 0.3, NMS 0.45; each box x1.25 to 288x384, ImageNet mean/std; SimCC argmax, score the "
                      "lower of the x and y maxima; neck 1 when both shoulders > 0.3",
        "fetch": "python tools/fetch_models.py dwpose",
    },
    "rtmw": {
        "name": "RTMW-l 384x288 + YOLOX-m HumanArt (rtmlib 'performance')",
        "source": "Tau-J/rtmlib @ 03a1693e59e4f7cd84582c0fb30459b3bf18ad42, Wholebody mode 'performance': "
                  "openmmlab onnx_sdk yolox_m_8xb8-300e_humanart-c2c7a14a and "
                  "rtmw-dw-x-l_simcc-cocktail14_270e-384x288_20231122",
        "licence": "Apache-2.0 (rtmlib; mmpose, whose RTMW and HumanArt YOLOX these exports are)",
        "dir": "pose/rtmw",
        "files": {
            "yolox_m_humanart.onnx": (101_400_344, "3dea6513388889f0fff4b77bf7a26013600321b9eb9ceb0e9a400a82572f5f23"),
            "rtmw-dw-x-l_384x288.onnx": (229_320_930, "bd033156e5104c4f5d2edfe0453e02661e30a2f3da453ec93c8764d561b83054"),
        },
        "preprocess": "full image; YOLOX-m HumanArt on a 640 letterbox (pad 114), BGR 0-255 as its pipeline.json "
                      "(to_rgb false), NMS inside the export, person score > 0.3 (rtmlib); each box x1.25 to "
                      "288x384, RGB (its pipeline.json to_rgb true; rtmlib passes the caller's array unconverted), "
                      "ImageNet mean/std; SimCC argmax / 2, score the mean of the x and y maxima (rtmlib)",
        "fetch": f"{FETCH} rtmw",
    },
    "vitpose": {
        "name": "ViTPose-B simple + RT-DETR r50vd (transformers)",
        "source": "usyd-community/vitpose-base-simple @ a93ac0c67e0b7e2c55287d21d4c460c8f3c54d45; "
                  "PekingU/rtdetr_r50vd_coco_o365 @ 457857cec8ac28ddede40ecee9eed2beca321af8; "
                  "the transformers ViTPose documentation's detector-then-pose path",
        "licence": "Apache-2.0 (both model cards)",
        "dir": "pose/vitpose-base",
        "files": {
            "vitpose/config.json": (1_798, "72fc2f0fc29eef43e87aa0ddd4c1269c5226ae157a99d0057019dd40129fed7c"),
            "vitpose/preprocessor_config.json": (363, "9b11cadc98c30b968a70cc1658ce1fbd74b721b0f21402a2ff8bc1dc9d1474a0"),
            "vitpose/model.safetensors": (343_673_076, "85375373893ddd3641f3912821073e53f5435f9e966e1dca59d004454bfe4fdf"),
            "rtdetr/config.json": (5_113, "2ed2a305c51eef46715eb755a02b2a266ecfb752936cc9574bb5714601c2742d"),
            "rtdetr/preprocessor_config.json": (841, "ffb4b9461a1dad746be8f0f9c8330ed7743a1ba5fba4f75c232cd281b3d4c64a"),
            "rtdetr/model.safetensors": (172_175_856, "59abc0b00bea0cc8f7e9ce053c29189a348605bb337123609a7fe02e4ea830a0"),
        },
        "preprocess": "RT-DETR resized to 640x640, person (label 0) >= 0.3; ViTPose affine 192x256 per box (COCO "
                      "xywh), ImageNet mean/std; heatmap argmax with DARK (kernel 11); 17 COCO joints, neck the "
                      "shoulders' mean at the lower score",
        "fetch": f"{FETCH} vitpose",
        "needs": ("scipy",),  # transformers' VitPose image processor (affine warp, heatmap smoothing)
    },
    "bizarre": {
        "name": "bizarre-pose-estimator (Chen & Zwicker, WACV 2022, arXiv 2108.01819)",
        "source": "ShuhongChen/bizarre-pose-estimator @ b72005c2521c42c34df5c91c3660abab4a86a00c",
        "licence": "AGPL-3.0 (code); the weights state none",
        "excluded": "Illustration-specific, but no pinnable checkpoint and no multi-person inference path: the weights "
                    "are bizarre_pose_models.zip in a Google Drive folder with no revision or checksum, stored as "
                    "PyTorch Lightning .ckpt pickles; its pose_estimator.py cuts one box from a whole-image "
                    "character segmentation, so two or three people come back as one; the documented environment "
                    "is a Docker image on PyTorch 1.8.1 / CUDA 11.1, and its Hugging Face Space (which installs "
                    "detectron2 and gdowns the zip) is in BUILD_ERROR (checked 2026-09-28)",
    },
}


class BenchError(Exception):
    """A request the benchmark refuses (422)."""


class Conflict(BenchError):
    """A request made against a state that changed or is busy (409)."""


# --- the corpus ---------------------------------------------------------------------------------


def prompts(corpus_id: str) -> dict:
    """The prompt file, checked against its pin."""
    want = PROMPTS.get(corpus_id)
    if not want:
        raise BenchError(f"there is no pose corpus {corpus_id!r}")
    path = PROMPTS_DIR / f"corpus-{corpus_id}.json"
    try:
        data = path.read_bytes()
    except OSError:
        raise BenchError(f"pose corpus {corpus_id} is missing ({path.name})") from None
    if hashlib.sha256(data).hexdigest() != want:
        raise BenchError(f"pose corpus {corpus_id} is not the pinned file: its sha256 differs")
    return json.loads(data)


def seed(corpus_id: str, bucket: str, index: int) -> int:
    return int.from_bytes(hashlib.sha256(f"{corpus_id}/{bucket}/{index}".encode()).digest()[:4], "big")


def corpus_samples(corpus_id: str) -> list[dict]:
    """Every sample the corpus asks for, not yet generated."""
    return [
        {"id": f"{b['id']}-{i + 1:02d}", "bucket": b["id"], "index": i, "prompt": p, "seed": seed(corpus_id, b["id"], i),
         "ratio": b["ratio"], "artifact_id": None, "width": None, "height": None, "annotation": None,
         "annotation_version": 0, "reviewed": False}
        for b in prompts(corpus_id)["buckets"] for i, p in enumerate(b["prompts"])
    ]  # fmt: skip


def _rank(key: str, samples: list[dict], per_bucket: int, count: int) -> list[str]:
    """`count` sample ids in the order sha256(key/id) ranks them, at most `per_bucket` per bucket."""
    picked, per = [], Counter()
    for s in sorted(samples, key=lambda s: hashlib.sha256(f"{key}/{s['id']}".encode()).hexdigest()):
        if len(picked) < count and per[s["bucket"]] < per_bucket:
            picked.append(s["id"])
            per[s["bucket"]] += 1
    return picked


def review_ids(samples: list[dict]) -> list[str]:
    """The fixed sample checked by eye before freezing."""
    return _rank("review", samples, 1, REVIEW)


def split(samples: list[dict]) -> dict[str, str]:
    cal = set(_rank("split", samples, PER_BUCKET_CALIBRATION, SPLIT["calibration"]))
    return {s["id"]: "calibration" if s["id"] in cal else "test" for s in samples}


# --- annotations --------------------------------------------------------------------------------

Frac = Annotated[float, Field(ge=-1.0, le=2.0, allow_inf_nan=False)]  # an invisible joint may lie off the image
Unit = Annotated[float, Field(ge=0.0, le=1.0, allow_inf_nan=False)]


class GTPerson(BaseModel):
    """One visible person: an id unique in the image, the body box (x0, y0, x1, y1) and the 18 body
    joints in OpenPose order, each [x, y, visible]; fractions of the image."""

    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=1, max_length=40)
    box: tuple[Unit, Unit, Unit, Unit]
    joints: list[tuple[Frac, Frac, bool]] = Field(min_length=JOINTS, max_length=JOINTS)

    @model_validator(mode="after")
    def _sane(self):
        x0, y0, x1, y1 = self.box
        if not (x0 < x1 and y0 < y1):
            raise ValueError("the box needs x0 < x1 and y0 < y1")
        seen = [(x, y) for x, y, v in self.joints if v]
        if not seen:
            raise ValueError(f"person {self.id!r} has no visible joint: mark one, or remove the person")
        if any(not (0 <= x <= 1 and 0 <= y <= 1) for x, y in seen):
            raise ValueError(f"person {self.id!r} has a visible joint outside the image")
        return self


class Annotation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    persons: list[GTPerson] = Field(max_length=MAX_PERSONS)

    @model_validator(mode="after")
    def _ids(self):
        ids = [p.id for p in self.persons]
        if len(set(ids)) != len(ids):
            raise ValueError("person ids must be unique in the image")
        return self


# --- metrics ------------------------------------------------------------------------------------


def iou(a, b) -> float:
    """Of two x0 y0 x1 y1 boxes; the same in fractions as in pixels."""
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def match(gt_boxes: list, pred_boxes: list) -> dict[int, int]:
    """Ground-truth index -> prediction index, one-to-one at IoU >= IOU, highest IoU first."""
    pairs = sorted(((iou(g, p), gi, pi) for gi, g in enumerate(gt_boxes) for pi, p in enumerate(pred_boxes)),
                   key=lambda x: (-x[0], x[1], x[2]))  # fmt: skip
    out: dict[int, int] = {}
    for v, gi, pi in pairs:
        if v < IOU:
            break
        if gi not in out and pi not in out.values():
            out[gi] = pi
    return out


def score_person(gt: dict, body: list | None, t: float, size: tuple[int, int]) -> dict:
    """A ground-truth person against a predicted body (18 x [x, y, score], fractions) at threshold t."""
    w, h = size
    x0, y0, x1, y1 = gt["box"]
    limit = PCK * max((x1 - x0) * w, (y1 - y0) * h)
    visible = correct = wrong = drawn_invisible = 0
    for j, (gx, gy, vis) in enumerate(gt["joints"]):
        drawn = body is not None and body[j][2] >= t
        if vis:
            visible += 1
            if drawn and math.hypot((body[j][0] - gx) * w, (body[j][1] - gy) * h) <= limit:
                correct += 1
            elif drawn:
                wrong += 1
        elif drawn:
            drawn_invisible += 1
    return {"visible": visible, "correct": correct, "wrong": wrong, "drawn_invisible": drawn_invisible,
            "usable": body is not None and visible > 0 and correct >= USABLE * visible}  # fmt: skip


def evaluate(gt: list[dict], pred: list[dict], t: float, size: tuple[int, int], given: bool = False) -> dict:
    """One image: each ground-truth person's score, and the predictions nobody matched that draw a
    joint. `given`: pred[i] was read in gt[i]'s box (keypoint-only), so they pair by index."""
    pairs = {i: i for i in range(min(len(gt), len(pred)))} if given else match([g["box"] for g in gt], [p["box"] for p in pred])
    persons = [{"id": g["id"], "pred": pairs.get(i), **score_person(g, pred[pairs[i]]["body"] if i in pairs else None, t, size)}
               for i, g in enumerate(gt)]  # fmt: skip
    taken = set(pairs.values())
    false = [i for i, p in enumerate(pred) if i not in taken and any(q[2] >= t for q in p["body"])]
    false_joints = sum(q[2] >= t for i in false for q in pred[i]["body"])
    return {"persons": persons, "false": false, "false_joints": false_joints}


def f1(evals: list[dict]) -> float:
    tp = sum(p["correct"] for e in evals for p in e["persons"])
    fn = sum(p["visible"] - p["correct"] for e in evals for p in e["persons"])
    fp = sum(p["wrong"] + p["drawn_invisible"] for e in evals for p in e["persons"]) + sum(e["false_joints"] for e in evals)
    return 2 * tp / (2 * tp + fp + fn) if tp else 0.0


def thresholds(items: list[tuple[list, list, tuple[int, int]]]) -> list[float]:
    """LEVELS quantiles of every predicted joint score in the items, each a score that occurs, so
    the grid follows the candidate's scale; the lowest draws every joint."""
    scores = [q[2] for _, pred, _ in items for p in pred for q in p["body"]]
    if not scores:
        return [0.0]
    # Unrounded: a threshold rounded up past its score would no longer draw that score's joints.
    return sorted({float(v) for v in np.quantile(scores, [i / LEVELS for i in range(LEVELS)], method="lower")})


def calibrate(items: list[tuple[list, list, tuple[int, int]]]) -> tuple[float, dict[str, float]]:
    """The threshold with the best joint F1 over (gt, pred, size) items, the lowest on a tie, and
    every threshold's F1."""
    grid = thresholds(items)
    table = {t: f1([evaluate(g, p, t, s) for g, p, s in items]) for t in grid}
    best = max(grid, key=lambda t: (round(table[t], 9), -t))
    return best, {f"{t:g}": round(v, 4) for t, v in table.items()}


def _share(a: int, b: int) -> float | None:
    return round(a / b, 4) if b else None


def summarize(evals: list[dict]) -> dict:
    persons = [p for e in evals for p in e["persons"]]
    matched = [p for p in persons if p["pred"] is not None]
    visible = sum(p["visible"] for p in matched)
    invisible = sum(JOINTS - p["visible"] for p in matched)
    usable = sum(p["usable"] for p in persons)
    return {
        "images": len(evals),
        "persons": len(persons),
        "matched": len(matched),
        "person_recall": _share(len(matched), len(persons)),
        "pck": _share(sum(p["correct"] for p in matched), visible),
        "usable": usable,
        "usable_recall": _share(usable, len(persons)),
        "false_persons": sum(len(e["false"]) for e in evals),
        "invisible_drawn": _share(sum(p["drawn_invisible"] for p in matched), invisible),
    }


def percentile(xs: list[float], p: int) -> float | None:
    """Nearest rank."""
    xs = sorted(xs)
    return xs[max(0, math.ceil(p * len(xs) / 100) - 1)] if xs else None


def fits(row: dict) -> bool:
    return (row["status"] == "done" and row["peak_ram_mib"] is not None and row["peak_ram_mib"] <= RAM_LIMIT_MIB
            and not row["peak_vram_mib"] and row["p95"] is not None and row["p95"] <= P95_LIMIT)  # fmt: skip


def select(rows: list[dict]) -> dict:
    """The declared rule over the report's rows ({id, status, usable_recall, p50, p95, peak_ram_mib,
    peak_vram_mib})."""
    eligible = [r for r in rows if fits(r) and r["usable_recall"] is not None]
    if not eligible:
        measured = [r["id"] for r in rows if r["status"] == "done"]
        why = ("measured candidates exceed the memory or latency limits: " + ", ".join(measured)) if measured else "no candidate was measured"
        return {"selected_id": "dwpose", "mode": "unqualified",
                "reason": f"{why}; DWPose with manual correction stays the capture tool, unqualified for automatic use"}  # fmt: skip
    best = max(r["usable_recall"] for r in eligible)
    tied = [r for r in eligible if r["usable_recall"] >= best - TIE - 1e-9]
    pick = min(tied, key=lambda r: (r["p50"], r["id"]))
    mode = "automatic" if pick["usable_recall"] >= AUTOMATIC else "assisted"
    others = [r["id"] for r in tied if r is not pick]
    reason = (f"highest usable recall {pick['usable_recall']:.1%} among {len(eligible)} fitting"
              + (f"; within {TIE:.0%} of {', '.join(others)}, lower median latency" if others else "")
              + (f"; at least {AUTOMATIC:.0%}: unattended extraction" if mode == "automatic"
                 else f"; under {AUTOMATIC:.0%}: every capture opens a preview to correct"))  # fmt: skip
    return {"selected_id": pick["id"], "mode": mode, "reason": reason}


# --- the candidates -----------------------------------------------------------------------------


def model_dir(cid: str, settings: Settings) -> Path:
    return settings.models_dir / CANDIDATES[cid]["dir"]


def pins(cid: str) -> dict:
    return {name: sha for name, (_, sha) in CANDIDATES[cid]["files"].items()}


def missing(cid: str, settings: Settings) -> str | None:
    """Why the candidate cannot run, or None. The excluded one always; a fetched one until its
    manifest names the pins and every file has its pinned size (the run then checks the bytes)."""
    c = CANDIDATES[cid]
    if "excluded" in c:
        return c["excluded"]
    if lack := [m for m in c.get("needs", ()) if importlib.util.find_spec(m) is None]:
        return f"needs {', '.join(lack)}: run `pip install -r requirements.txt`"
    d = model_dir(cid, settings)
    whole = all((d / f).is_file() and (d / f).stat().st_size == n for f, (n, _) in c["files"].items())
    if cid != "dwpose":  # fetch_models.py writes no manifest for DWPose; the sizes and the run's hashes stand in
        try:
            m = json.loads((d / MANIFEST).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            m = None
        whole = whole and isinstance(m, dict) and m.get("pins") == pins(cid)
    return None if whole else f"not fetched at its pins: run `{c['fetch']}`"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while b := f.read(1 << 20):
            h.update(b)
    return h.hexdigest()


def verify(cid: str, settings: Settings) -> dict[str, str]:
    """Each file's sha256; BenchError when one is not its pin."""
    d, got = model_dir(cid, settings), {}
    for name, (_, want) in CANDIDATES[cid]["files"].items():
        got[name] = sha256(d / name)
        if got[name] != want:
            raise BenchError(f"{name} is not the pinned file (sha256 {got[name][:12]}…): fetch it again with `{CANDIDATES[cid]['fetch']}`")
    return got


def _openpose(kp: np.ndarray, score: np.ndarray, W: int, H: int) -> list[list[list[float]]]:
    """COCO-17 body keypoints (N, 17, 2) in pixels and scores (N, 17) -> OpenPose 18 as fractions."""
    out = []
    for k, s in zip(kp, score):
        body = []
        for c in COCO_TO_OPENPOSE:
            if c is None:
                (x, y), v = (k[5] + k[6]) / 2, min(s[5], s[6])
            else:
                (x, y), v = k[c], s[c]
            body.append([round(float(x) / W, 5), round(float(y) / H, 5), round(float(v), 5)])
        out.append(body)
    return out


def _people(bodies: list, boxes: np.ndarray) -> list[dict]:
    return [{"box": [round(float(v), 5) for v in b], "body": body} for body, b in zip(bodies, boxes)]


class DWPoseReader:
    """The studio's DWPose (engine/preprocess.py), loaded fresh for the measurement."""

    def __init__(self, d: Path):
        from studio.engine import preprocess

        self.m = preprocess.DWPose(d)
        self.m.detect(Image.new("RGB", (64, 64)))  # loads both sessions now, not in the first image's time

    def __call__(self, image: Image.Image, boxes: list | None = None) -> list[dict]:
        people, found = self.m.detect(image, boxes)
        return _people([p["body"] for p in people], found)


class RtmwReader:
    """The studio's RTMW (engine/preprocess.py, since this benchmark selected it), loaded fresh for
    the measurement; its raw scores, which the calibration reads."""

    def __init__(self, d: Path):
        from studio.engine import preprocess

        self.m = preprocess.Rtmw(d)
        self.m.raw(Image.new("RGB", (64, 64)))  # loads both sessions now, not in the first image's time

    def __call__(self, image: Image.Image, boxes: list | None = None) -> list[dict]:
        W, H = image.size
        kp, score, found = self.m.raw(image, boxes)
        return _people(_openpose(kp[:, :17], score[:, :17], W, H), found / np.array([W, H, W, H], dtype=np.float32))


class VitPoseReader:
    """RT-DETR person boxes, then ViTPose-B on each, through transformers on the CPU: the path the
    transformers ViTPose documentation shows. No box, no person."""

    def __init__(self, d: Path):
        import torch
        from transformers import (
            RTDetrForObjectDetection,
            RTDetrImageProcessor,
            VitPoseForPoseEstimation,
            VitPoseImageProcessor,
        )

        self.torch = torch
        kw = {"local_files_only": True}
        self.det_proc = RTDetrImageProcessor.from_pretrained(d / "rtdetr", **kw)
        self.det = RTDetrForObjectDetection.from_pretrained(d / "rtdetr", use_safetensors=True, **kw).eval()
        self.pose_proc = VitPoseImageProcessor.from_pretrained(d / "vitpose", **kw)
        self.pose = VitPoseForPoseEstimation.from_pretrained(d / "vitpose", use_safetensors=True, **kw).eval()

    def __call__(self, image: Image.Image, boxes: list | None = None) -> list[dict]:
        torch = self.torch
        image = image.convert("RGB")
        W, H = image.size
        scale = np.array([W, H, W, H], dtype=np.float32)
        with torch.inference_mode():
            if boxes is None:
                out = self.det(**self.det_proc(images=image, return_tensors="pt"))
                res = self.det_proc.post_process_object_detection(out, target_sizes=torch.tensor([(H, W)]), threshold=0.3)[0]
                found = res["boxes"][res["labels"] == 0].numpy().astype(np.float32)
            else:
                found = np.asarray(boxes, dtype=np.float32).reshape(-1, 4) * scale
            if len(found) == 0:
                return []
            coco = found.copy()
            coco[:, 2:] -= coco[:, :2]
            out = self.pose(**self.pose_proc(image, boxes=[coco], return_tensors="pt"))
            res = self.pose_proc.post_process_pose_estimation(out, boxes=[coco])[0]
        kp = np.stack([r["keypoints"].numpy() for r in res])
        sc = np.stack([r["scores"].numpy() for r in res])
        return _people(_openpose(kp, sc, W, H), found / scale)


READERS = {"dwpose": DWPoseReader, "rtmw": RtmwReader, "vitpose": VitPoseReader}


class Peak:
    """The process's resident memory while open: the baseline and the peak (bytes), sampled every
    20 ms. The whole process's, so another thread's allocation lands in it too."""

    def __enter__(self):
        import psutil

        self._p = psutil.Process()
        self.baseline = self.peak = self._p.memory_info().rss
        self._stop = threading.Event()
        self._t = threading.Thread(target=self._run, daemon=True)
        self._t.start()
        return self

    def _run(self):
        while not self._stop.wait(0.02):
            self.peak = max(self.peak, self._p.memory_info().rss)

    def __exit__(self, *exc):
        self._stop.set()
        self._t.join()
        self.peak = max(self.peak, self._p.memory_info().rss)


def mib(n: int) -> int:
    return round(n / 2**20)


def measure(cid: str, settings: Settings, frozen: dict, progress, check_cancel, readers=READERS) -> tuple[dict, dict]:
    """One candidate over the frozen set: (summary, per-sample predictions and scoring). `frozen`:
    corpus_hash, annotations_version and samples [{id, bucket, split, path, size, persons}]. A
    candidate that is not fetched or not its pins comes back excluded, never with zero accuracy."""
    c = CANDIDATES[cid]
    base = {"candidate": cid, "corpus_hash": frozen["corpus_hash"], "annotations_version": frozen["annotations_version"],
            "rule_version": RULE_VERSION, "source": c["source"], "licence": c["licence"], "preprocess": c.get("preprocess")}  # fmt: skip
    if (why := missing(cid, settings)) is not None:
        return {**base, "status": "excluded", "exclusion_reason": why}, {}
    try:
        hashes = verify(cid, settings)
    except BenchError as e:
        return {**base, "status": "excluded", "exclusion_reason": str(e)}, {}
    samples = frozen["samples"]
    preds, seconds = {}, {}
    with Peak() as mem:
        t0 = time.perf_counter()
        reader = readers[cid](model_dir(cid, settings))
        load = time.perf_counter() - t0
        for i, s in enumerate(samples):
            check_cancel()
            with Image.open(s["path"]) as im:
                image = im.convert("RGB")
            t = time.perf_counter()
            people = reader(image)
            seconds[s["id"]] = time.perf_counter() - t
            given = reader(image, [p["box"] for p in s["persons"]]) if s["persons"] else []
            preds[s["id"]] = {"people": people, "given": given}
            progress((i + 1) / len(samples))
        del reader
        gc.collect()
    items = lambda part, key: [(s["persons"], preds[s["id"]][key], s["size"]) for s in samples if s["split"] == part]
    threshold, table = calibrate(items("calibration", "people"))
    out, by_bucket, test, given = {}, {}, [], []
    for s in samples:
        e = evaluate(s["persons"], preds[s["id"]]["people"], threshold, s["size"])
        g = evaluate(s["persons"], preds[s["id"]]["given"], threshold, s["size"], given=True)
        out[s["id"]] = {**preds[s["id"]], "seconds": round(seconds[s["id"]], 4), "eval": e, "eval_given": g}
        if s["split"] == "test":
            test.append(e)
            given.append(g)
            by_bucket.setdefault(s["bucket"], []).append(e)
    times = list(seconds.values())
    summary = {
        **base, "status": "done", "hashes": hashes, "threshold": threshold, "calibration_f1": table,
        "metrics": summarize(test),
        "keypoint_only": {k: v for k, v in summarize(given).items() if k not in ("matched", "person_recall", "false_persons")},
        "buckets": {b: summarize(v) for b, v in sorted(by_bucket.items())},
        "latency": {"p50": round(percentile(times, 50), 4), "p95": round(percentile(times, 95), 4), "images": len(times),
                    "load_seconds": round(load, 3)},
        "memory": {"baseline_mib": mib(mem.baseline), "peak_mib": mib(mem.peak), "peak_ram_mib": mib(mem.peak - mem.baseline),
                   "peak_vram_mib": None, "device": "cpu"},
    }  # fmt: skip
    return summary, out


# --- the stored benchmark -----------------------------------------------------------------------


def data(row: PoseBenchmark) -> dict:
    return json.loads(row.data_json)


def _save(store: Store, row: PoseBenchmark, d: dict) -> PoseBenchmark:
    return store.update(PoseBenchmark, row.id, data_json=json.dumps(d), revision=row.revision + 1, updated_at=now())


def benchmark(store: Store, bid: str) -> PoseBenchmark:
    row = store.get(PoseBenchmark, bid)
    if row is None:
        raise KeyError(bid)
    return row


def sample(d: dict, sid: str) -> dict:
    for s in d["samples"]:
        if s["id"] == sid:
            return s
    raise BenchError(f"no sample {sid} in this benchmark")


def create(store: Store, corpus_id: str) -> PoseBenchmark:
    d = {"corpus_id": corpus_id, "prompts_hash": PROMPTS.get(corpus_id), "samples": corpus_samples(corpus_id),
         "generation": None, "runs_job": None, "frozen": None}  # fmt: skip
    return store.add(PoseBenchmark(id=str(uuid.uuid4()), corpus_id=corpus_id, data_json=json.dumps(d)))


def _job(store: Store, ref: dict | None) -> dict | None:
    if not ref:
        return None
    job = store.get(Job, ref["job_id"])
    return {"job_id": ref["job_id"], "status": job.status if job else "failed", "progress": job.progress if job else 0.0,
            "error": job.error if job else "the job is gone"}  # fmt: skip


def _busy(store: Store, ref: dict | None) -> bool:
    j = _job(store, ref)
    return j is not None and j["status"] in ("queued", "running")


def start_generation(store: Store, bid: str, submit) -> PoseBenchmark:
    """Queue comic.pose_samples for every sample without an image."""
    row = benchmark(store, bid)
    d = data(row)
    if d["frozen"]:
        raise Conflict("the benchmark is frozen")
    if _busy(store, d["generation"]):
        raise Conflict("samples are already being generated")
    todo = [{"sample_id": s["id"], "prompt": s["prompt"], "seed": s["seed"], "ratio": s["ratio"]}
            for s in d["samples"] if s["artifact_id"] is None]  # fmt: skip
    if not todo:
        raise BenchError("every sample already has its image")
    job = submit("comic.pose_samples", {"benchmark_id": bid, "items": todo})
    d["generation"] = {"job_id": job.id}
    return _save(store, row, d)


def record_sample(store: Store, bid: str, sid: str, artifact_id: int) -> None:
    """A generated image lands on its sample (comic.pose_samples, on the event loop)."""
    row = benchmark(store, bid)
    d = data(row)
    art = store.get(Artifact, artifact_id)
    s = sample(d, sid)
    # Only the benchmark's own running generation fills samples without an image; anything else (a
    # frozen benchmark, a job posted to /jobs by hand) could replace an image and drop its annotation.
    if d["frozen"] or s["artifact_id"] is not None or not _live(store, (d["generation"] or {}).get("job_id")):
        raise Conflict(f"sample {sid} is not one this benchmark's running generation fills")
    s |= {"artifact_id": artifact_id, "width": art.width, "height": art.height, "annotation": None,
          "annotation_version": s["annotation_version"] + 1, "reviewed": False}  # fmt: skip
    _save(store, row, d)


def save_annotation(store: Store, bid: str, sid: str, expected_version: int, annotation: dict) -> PoseBenchmark:
    row = benchmark(store, bid)
    d = data(row)
    if d["frozen"]:
        raise Conflict("the benchmark is frozen: its annotations are locked")
    s = sample(d, sid)
    if s["artifact_id"] is None:
        raise BenchError(f"sample {sid} has no image yet")
    if s["annotation_version"] != expected_version:
        raise Conflict(f"sample {sid} changed since version {expected_version}; reload it")
    checked = Annotation.model_validate(annotation)
    s |= {"annotation": checked.model_dump(mode="json"), "annotation_version": expected_version + 1, "reviewed": False}
    return _save(store, row, d)


def set_reviewed(store: Store, bid: str, sid: str, reviewed: bool, expected_version: int) -> PoseBenchmark:
    """Checked by eye applies to the annotation version the reviewer saw; a newer one is a 409."""
    row = benchmark(store, bid)
    d = data(row)
    if d["frozen"]:
        raise Conflict("the benchmark is frozen")
    if sid not in review_ids(d["samples"]):
        raise BenchError(f"sample {sid} is not in the review sample")
    s = sample(d, sid)
    if s["annotation_version"] != expected_version:
        raise Conflict(f"sample {sid} changed since version {expected_version}; reload it")
    if reviewed and s["annotation"] is None:
        raise BenchError(f"annotate sample {sid} before marking it reviewed")
    s["reviewed"] = reviewed
    return _save(store, row, d)


def blockers(d: dict) -> list[str]:
    """What stops a freeze."""
    out = []
    if n := sum(s["artifact_id"] is None for s in d["samples"]):
        out.append(f"{n} samples have no image")
    if n := sum(s["artifact_id"] is not None and s["annotation"] is None for s in d["samples"]):
        out.append(f"{n} samples are not annotated")
    by_id = {s["id"]: s for s in d["samples"]}
    if n := sum(not by_id[i]["reviewed"] for i in review_ids(d["samples"])):
        out.append(f"{n} of the {REVIEW} review samples are not marked reviewed")
    return out


def digest(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


def freeze(store: Store, bid: str, expected_revision: int, data_dir: Path) -> PoseBenchmark:
    """Draw the split and hash the images and annotations; the annotations lock."""
    row = benchmark(store, bid)
    if row.revision != expected_revision:
        raise Conflict(f"the benchmark changed since revision {expected_revision}; reload it")
    d = data(row)
    if d["frozen"]:
        raise Conflict("the benchmark is already frozen")
    if why := blockers(d):
        raise BenchError("cannot freeze: " + "; ".join(why))
    files = {}
    for s in d["samples"]:
        art = store.get(Artifact, s["artifact_id"])
        if art is None:
            raise BenchError(f"sample {s['id']}'s image #{s['artifact_id']} was deleted")
        files[s["id"]] = sha256(data_dir / art.path)
    corpus = [{k: s[k] for k in ("id", "bucket", "prompt", "seed", "ratio")} | {"sha256": files[s["id"]]} for s in d["samples"]]
    parts = split(d["samples"])
    d["frozen"] = {"at": now().isoformat(), "corpus_hash": digest(corpus),
                   "annotations_version": digest({s["id"]: s["annotation"] for s in d["samples"]}),
                   "split": parts, "files": files}  # fmt: skip
    return _save(store, row, d)


def frozen_set(store: Store, bid: str, data_dir: Path) -> dict:
    """What a run measures: the frozen samples with their files, sizes, split and persons."""
    d = data(benchmark(store, bid))
    f = d["frozen"]
    samples = []
    for s in d["samples"]:
        art = store.get(Artifact, s["artifact_id"])
        samples.append({"id": s["id"], "bucket": s["bucket"], "split": f["split"][s["id"]], "path": data_dir / art.path,
                        "size": (art.width, art.height), "persons": s["annotation"]["persons"]})  # fmt: skip
    return {"corpus_hash": f["corpus_hash"], "annotations_version": f["annotations_version"], "samples": samples}


def start_runs(store: Store, bid: str, submit, candidate_ids: list[str]) -> PoseBenchmark:
    row = benchmark(store, bid)
    d = data(row)
    if not d["frozen"]:
        raise BenchError("freeze the benchmark before measuring candidates")
    if unknown := [c for c in candidate_ids if c not in CANDIDATES]:
        raise BenchError(f"unknown candidates: {', '.join(unknown)}")
    if _busy(store, d["runs_job"]):
        raise Conflict("candidates are already being measured")
    runs = {c: str(uuid.uuid4()) for c in dict.fromkeys(candidate_ids)}
    job = submit("comic.pose_bench", {"benchmark_id": bid, "runs": runs})
    on = {k: d["frozen"][k] for k in ("corpus_hash", "annotations_version")} | {"rule_version": RULE_VERSION}
    for c, rid in runs.items():
        store.add(PoseRun(id=rid, benchmark_id=bid, candidate_id=c, job_id=job.id,
                          result_json=json.dumps({"candidate": c, "status": "running", **on})))  # fmt: skip
    d["runs_job"] = {"job_id": job.id}
    return _save(store, row, d)


def _live(store: Store, job_id: int | None) -> bool:
    """The job is the one running now: the queue runs one job at a time, so a recipe whose owning
    job is running is that job, and one posted to /jobs by hand never owns anything."""
    job = store.get(Job, job_id) if job_id is not None else None
    return job is not None and job.status == "running"


def open_runs(store: Store, bid: str, runs: dict[str, str]) -> None:
    """Each candidate -> run id is a run start_runs queued for this benchmark and candidate, still
    running and owned by the running job: a comic.pose_bench job posted to /jobs by hand cannot
    replace a measurement, nor claim a run whose own job was cancelled before it started."""
    for cid, rid in runs.items():
        r = store.get(PoseRun, rid)
        if r is None or r.benchmark_id != bid or r.candidate_id != cid or r.status != "running" or not _live(store, r.job_id):
            raise Conflict(f"run {rid} is not a running {cid} run of this benchmark")


def record_run(store: Store, bid: str, rid: str, summary: dict, samples: dict) -> None:
    open_runs(store, bid, {summary["candidate"]: rid})
    store.update(PoseRun, rid, status=summary["status"], result_json=json.dumps(summary), samples_json=json.dumps(samples))


def reconcile(store: Store, runs: list[PoseRun]) -> list[PoseRun]:
    """A run still `running` whose job ended without saying so (the backend stopped under it) failed."""
    out = []
    for r in runs:
        if r.status == "running":
            job = store.get(Job, r.job_id) if r.job_id is not None else None
            if job is None or job.status in ("done", "failed", "cancelled"):
                s = json.loads(r.result_json) | {"status": "failed", "error": (job and job.error) or "the run ended before it finished"}
                r = store.update(PoseRun, r.id, status="failed", result_json=json.dumps(s))
        out.append(r)
    return out


def rows(d: dict, runs: list[PoseRun]) -> list[dict]:
    """Each candidate's report row from its runs on the frozen hashes: the latest while it runs,
    else the latest measured one, so a cancelled or failed re-run does not drop a measurement;
    else the latest (failed, cancelled)."""
    f = d["frozen"] or {}
    latest, measured = {}, {}
    for r in runs:
        s = json.loads(r.result_json)
        # only runs on the frozen hashes under the current rule; older rules calibrated differently
        if (s.get("corpus_hash"), s.get("annotations_version"), s.get("rule_version")) == (
            f.get("corpus_hash"), f.get("annotations_version"), RULE_VERSION):
            latest[r.candidate_id] = (r, s)
            if r.status == "done":
                measured[r.candidate_id] = (r, s)
    for cid, (r, _) in latest.items():
        if r.status != "running" and cid in measured:
            latest[cid] = measured[cid]
    out = []
    for cid, c in CANDIDATES.items():
        # an excluded candidate reads excluded whatever its run did (cancelled or interrupted before it)
        r, s = (None, {}) if "excluded" in c else latest.get(cid, (None, {}))
        status = r.status if r else ("excluded" if "excluded" in c else "not_run")
        m, lat, mem = s.get("metrics") or {}, s.get("latency") or {}, s.get("memory") or {}
        out.append({
            "id": cid, "name": c["name"], "status": status, "run_id": r.id if r else None,
            "exclusion_reason": s.get("exclusion_reason") or c.get("excluded"), "error": s.get("error"),
            "threshold": s.get("threshold"), "person_recall": m.get("person_recall"), "pck": m.get("pck"),
            "usable_recall": m.get("usable_recall"), "usable": m.get("usable"), "persons": m.get("persons"),
            "false_persons": m.get("false_persons"), "invisible_drawn": m.get("invisible_drawn"),
            "keypoint_only": s.get("keypoint_only"), "bucket_metrics": s.get("buckets"),
            "p50": lat.get("p50"), "p95": lat.get("p95"), "load_seconds": lat.get("load_seconds"),
            "peak_ram_mib": mem.get("peak_ram_mib"), "peak_vram_mib": mem.get("peak_vram_mib"),
            "hashes": s.get("hashes"), "manifest": {"source": c["source"], "licence": c["licence"],
                                                     "preprocess": c.get("preprocess"), "pins": c.get("files") and pins(cid)},
            "fits": None,
        })  # fmt: skip
        out[-1]["fits"] = fits(out[-1]) if status == "done" else None
    return out


def report(d: dict, runs: list[PoseRun]) -> dict | None:
    if not d["frozen"]:
        return None
    rs = rows(d, runs)
    chosen = select(rs)
    body = {"rule_version": RULE_VERSION, "corpus_hash": d["frozen"]["corpus_hash"],
            "annotations_version": d["frozen"]["annotations_version"], "split": SPLIT, **chosen,
            "limits": {"p95_seconds": P95_LIMIT, "ram_mib": RAM_LIMIT_MIB, "automatic": AUTOMATIC, "tie": TIE,
                       "iou": IOU, "pck": PCK, "usable": USABLE},
            "candidates": rs}  # fmt: skip
    return body | {"report_hash": digest(body)}


def view(store: Store, row: PoseBenchmark, settings: Settings) -> dict:
    d = data(row)
    runs = reconcile(store, store.pose_runs(row.id))
    review = set(review_ids(d["samples"]))
    parts = (d["frozen"] or {}).get("split") or {}
    buckets = [{k: b[k] for k in ("id", "label", "shot", "persons")} for b in prompts(row.corpus_id)["buckets"]]
    return {
        "id": row.id, "corpus_id": row.corpus_id, "revision": row.revision, "created_at": row.created_at,
        "status": "frozen" if d["frozen"] else "collecting", "buckets": buckets,
        "samples": [s | {"review": s["id"] in review, "split": parts.get(s["id"])} for s in d["samples"]],
        "generation": _job(store, d["generation"]), "runs_job": _job(store, d["runs_job"]),
        "counts": {"samples": len(d["samples"]), "generated": sum(s["artifact_id"] is not None for s in d["samples"]),
                   "annotated": sum(s["annotation"] is not None for s in d["samples"]),
                   "persons": sum(len(s["annotation"]["persons"]) for s in d["samples"] if s["annotation"]),
                   "reviewed": sum(s["reviewed"] for s in d["samples"] if s["id"] in review), "review": len(review)},
        "blockers": blockers(d),
        "frozen": d["frozen"] and {k: v for k, v in d["frozen"].items() if k in ("at", "corpus_hash", "annotations_version")},
        "candidates": [{"id": cid, "name": c["name"], "fetch": c.get("fetch"), "missing": missing(cid, settings),
                        "excluded": "excluded" in c} for cid, c in CANDIDATES.items()],
        "report": report(d, runs),
    }  # fmt: skip


def run_detail(store: Store, bid: str, rid: str) -> dict:
    """One run with its per-sample predictions and scoring, for the failure view."""
    r = store.get(PoseRun, rid)
    if r is None or r.benchmark_id != bid:
        raise KeyError(rid)
    return {"id": r.id, "candidate_id": r.candidate_id, "status": r.status, "summary": json.loads(r.result_json),
            "samples": json.loads(r.samples_json)}  # fmt: skip
