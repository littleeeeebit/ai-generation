"""Control maps from an image (phase 6): DWPose or RTMW keypoints (RTMW since comic phase 15)
and their drawing, Depth Anything V2 depth, greyscale.

DWPose is a port of easy_dwpose 1.0.2 (the tool the pose LLLite's card names; Apache-2.0):
YOLOX-L person boxes, then the 133 whole-body keypoints of each box, both through onnxruntime
on the CPU, on the image resized to a 512 short side. The drawing is its `draw_openpose` in
controlnet_aux's `draw_pose` rule (Apache-2.0): a point under 0.3 confidence is not drawn. It is
drawn at the detection size and resized to the source, as easy_dwpose does, so line widths match
what the weight was trained on.

A pose is plain data, normalised to the image (0–1), so the pose editor can move points and the
backend redraws: [{"body": 18 × [x, y, score], "face": 68 or 0 points, "hands": 2 or 0 × 21}].
Body points are in OpenPose order; hands are [left, right].
"""

import colorsys
import math
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

MIN_SCORE = 0.3
DETECT_SHORT_SIDE = 512
EPS = 0.01
# OpenPose body: 1-based point pairs, and one colour per limb and per point (RGB).
LIMBS = [
    (2, 3), (2, 6), (3, 4), (4, 5), (6, 7), (7, 8), (2, 9), (9, 10), (10, 11), (2, 12), (12, 13),
    (13, 14), (2, 1), (1, 15), (15, 17), (1, 16), (16, 18), (3, 17), (6, 18),
]  # fmt: skip
COLORS = [
    (255, 0, 0), (255, 85, 0), (255, 170, 0), (255, 255, 0), (170, 255, 0), (85, 255, 0),
    (0, 255, 0), (0, 255, 85), (0, 255, 170), (0, 255, 255), (0, 170, 255), (0, 85, 255),
    (0, 0, 255), (85, 0, 255), (170, 0, 255), (255, 0, 255), (255, 0, 170), (255, 0, 85),
]  # fmt: skip
HAND_EDGES = [
    (0, 1), (1, 2), (2, 3), (3, 4), (0, 5), (5, 6), (6, 7), (7, 8), (0, 9), (9, 10), (10, 11),
    (11, 12), (0, 13), (13, 14), (14, 15), (15, 16), (0, 17), (17, 18), (18, 19), (19, 20),
]  # fmt: skip


class ModelMissing(Exception):
    pass


def detect_size(w: int, h: int) -> tuple[int, int]:
    """easy_dwpose's resize_image: short side 512, both sides rounded to a multiple of 64."""
    k = DETECT_SHORT_SIDE / min(w, h)
    return round(w * k / 64) * 64, round(h * k / 64) * 64


# --- drawing ------------------------------------------------------------------------------------


def draw_pose(people: list[dict], size: tuple[int, int]) -> Image.Image:
    """The pose map at `size`, drawn on black at the detection size and resized (Lanczos)."""
    import cv2

    W, H = detect_size(*size)
    canvas = np.zeros((H, W, 3), dtype=np.uint8)
    seen = lambda p: p[2] >= MIN_SCORE
    for i in range(17):
        for person in people:
            a, b = (person["body"][j - 1] for j in LIMBS[i])
            if not (seen(a) and seen(b)):
                continue
            Y, X = np.array([a[0], b[0]]) * float(W), np.array([a[1], b[1]]) * float(H)
            length = ((X[0] - X[1]) ** 2 + (Y[0] - Y[1]) ** 2) ** 0.5
            angle = math.degrees(math.atan2(X[0] - X[1], Y[0] - Y[1]))
            polygon = cv2.ellipse2Poly(
                (int(np.mean(Y)), int(np.mean(X))), (int(length / 2), 4), int(angle), 0, 360, 1
            )
            cv2.fillConvexPoly(canvas, polygon, COLORS[i])
    canvas = (canvas * 0.6).astype(np.uint8)
    for i in range(18):
        for person in people:
            p = person["body"][i]
            if seen(p):
                cv2.circle(canvas, (int(p[0] * W), int(p[1] * H)), 4, COLORS[i], thickness=-1)

    def at(p):  # a drawable point in canvas pixels, or None
        x, y = int(p[0] * W), int(p[1] * H)
        return (x, y) if seen(p) and x > EPS and y > EPS else None

    for person in people:
        for p in map(at, person["face"]):
            if p:
                cv2.circle(canvas, p, 3, (255, 255, 255), thickness=-1)
    for person in people:
        for hand in person["hands"]:
            for ie, (e0, e1) in enumerate(HAND_EDGES):
                a, b = at(hand[e0]), at(hand[e1])
                if a and b:
                    rgb = colorsys.hsv_to_rgb(ie / len(HAND_EDGES), 1.0, 1.0)
                    cv2.line(canvas, a, b, [c * 255 for c in rgb], thickness=2)
            for p in map(at, hand):
                if p:
                    cv2.circle(canvas, p, 4, (0, 0, 255), thickness=-1)
    return Image.fromarray(canvas).resize(size, Image.Resampling.LANCZOS)


# --- DWPose inference ---------------------------------------------------------------------------


def _nms(boxes: np.ndarray, scores: np.ndarray, thr: float) -> list[int]:
    x1, y1, x2, y2 = boxes.T
    areas = (x2 - x1 + 1) * (y2 - y1 + 1)
    order = scores.argsort()[::-1]
    keep = []
    while order.size > 0:
        i = order[0]
        keep.append(i)
        w = np.maximum(0.0, np.minimum(x2[i], x2[order[1:]]) - np.maximum(x1[i], x1[order[1:]]) + 1)
        h = np.maximum(0.0, np.minimum(y2[i], y2[order[1:]]) - np.maximum(y1[i], y1[order[1:]]) + 1)
        inter = w * h
        order = order[np.where(inter / (areas[i] + areas[order[1:]] - inter) <= thr)[0] + 1]
    return keep


def _person_boxes(session, img: np.ndarray) -> np.ndarray:
    """YOLOX-L, as easy_dwpose's inference_detector. Its class-aware NMS at 0.1 then the > 0.3
    person filter keep exactly the boxes that NMS over person scores > 0.3 keeps: a box can only
    be suppressed by a higher-scoring one."""
    import cv2

    size = (640, 640)
    r = min(size[0] / img.shape[0], size[1] / img.shape[1])
    padded = np.full((*size, 3), 114, dtype=np.uint8)
    resized = cv2.resize(img, (int(img.shape[1] * r), int(img.shape[0] * r)), interpolation=cv2.INTER_LINEAR)
    padded[: resized.shape[0], : resized.shape[1]] = resized
    x = np.ascontiguousarray(padded.transpose(2, 0, 1), dtype=np.float32)[None]
    out = session.run(None, {session.get_inputs()[0].name: x})[0]
    grids, strides = [], []
    for stride in (8, 16, 32):
        xv, yv = np.meshgrid(np.arange(size[1] // stride), np.arange(size[0] // stride))
        grid = np.stack((xv, yv), 2).reshape(1, -1, 2)
        grids.append(grid)
        strides.append(np.full((*grid.shape[:2], 1), stride))
    grid, stride = np.concatenate(grids, 1), np.concatenate(strides, 1)
    out[..., :2] = (out[..., :2] + grid) * stride
    out[..., 2:4] = np.exp(out[..., 2:4]) * stride
    pred = out[0]
    cx, cy, w, h = pred[:, 0], pred[:, 1], pred[:, 2], pred[:, 3]
    boxes = np.stack([cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2], 1) / r
    scores = pred[:, 4] * pred[:, 5]  # objectness × person
    keep = scores > MIN_SCORE
    boxes, scores = boxes[keep], scores[keep]
    return boxes[_nms(boxes, scores, 0.45)] if len(boxes) else boxes


def _warp(center: np.ndarray, scale: np.ndarray, out_w: int, out_h: int) -> np.ndarray:
    """easy_dwpose's get_warp_matrix at rotation 0: the box onto the model input."""
    import cv2

    def third(a, b):
        d = a - b
        return b + np.r_[-d[1], d[0]]

    src = np.zeros((3, 2), np.float32)
    src[0] = center
    src[1] = center + np.array([0.0, scale[0] * -0.5])
    src[2] = third(src[0], src[1])
    dst = np.zeros((3, 2), np.float32)
    dst[0] = [out_w * 0.5, out_h * 0.5]
    dst[1] = dst[0] + np.array([0.0, out_w * -0.5])
    dst[2] = third(dst[0], dst[1])
    return cv2.getAffineTransform(src, dst)


def _keypoints(session, boxes: np.ndarray, img: np.ndarray, combine=np.minimum) -> tuple[np.ndarray, np.ndarray]:
    """dw-ll_ucoco_384 on each box (the whole image when there is none): (N, 133, 2), (N, 133).
    Any RTMPose-family SimCC model reads the same way (comic phase 15's RTMW); `combine` merges the
    x and y maxima into the score (easy_dwpose takes the lower, rtmlib the mean)."""
    import cv2

    h, w = session.get_inputs()[0].shape[2:]
    if len(boxes) == 0:
        boxes = np.array([[0, 0, img.shape[1], img.shape[0]]], dtype=np.float32)
    mean, std = np.array([123.675, 116.28, 103.53]), np.array([58.395, 57.12, 57.375])
    all_kp, all_score = [], []
    for x0, y0, x1, y1 in boxes:
        center = np.array([x0 + x1, y0 + y1]) * 0.5
        bw, bh = (x1 - x0) * 1.25, (y1 - y0) * 1.25
        scale = np.array([bw, bw / (w / h)]) if bw > bh * (w / h) else np.array([bh * (w / h), bh])
        crop = cv2.warpAffine(img, _warp(center, scale, w, h), (int(w), int(h)), flags=cv2.INTER_LINEAR)
        x = ((crop - mean) / std).transpose(2, 0, 1)[None].astype(np.float32)
        simcc_x, simcc_y = session.run(None, {session.get_inputs()[0].name: x})
        loc = np.stack([simcc_x[0].argmax(1), simcc_y[0].argmax(1)], -1).astype(np.float32)
        val = combine(simcc_x[0].max(1), simcc_y[0].max(1))
        loc[val <= 0.0] = -1
        kp = loc / 2.0 / np.array([w, h]) * scale + center - scale / 2
        all_kp.append(kp)
        all_score.append(val)
    return np.array(all_kp), np.array(all_score)


def to_people(kp: np.ndarray, score: np.ndarray, W: int, H: int) -> list[dict]:
    """easy_dwpose's Wholebody tail and _format_pose: a neck between the shoulders, COCO order
    to OpenPose order, normalised by the detection size, split into body, face and hands."""
    info = np.concatenate([kp, score[..., None]], -1)
    neck = info[:, [5, 6]].mean(1)
    neck[:, 2] = np.logical_and(info[:, 5, 2] > MIN_SCORE, info[:, 6, 2] > MIN_SCORE).astype(int)
    info = np.insert(info, 17, neck, axis=1)
    mmpose = [17, 6, 8, 10, 7, 9, 12, 14, 16, 13, 15, 2, 1, 4, 3]
    openpose = [1, 2, 3, 4, 6, 7, 8, 9, 10, 12, 13, 14, 15, 16, 17]
    info[:, openpose] = info[:, mmpose]
    info[..., 0] /= W
    info[..., 1] /= H
    pts = lambda a: [[round(float(v), 5) for v in p] for p in a]
    return [
        {"body": pts(p[:18]), "face": pts(p[24:92]), "hands": [pts(p[92:113]), pts(p[113:134])]}
        for p in info
    ]


class DWPose:
    """Both ONNX sessions, on the CPU. Created on first use by the GPU worker (the only caller)
    and kept for the life of the process (~350 MB of RAM); nothing to close."""

    FILES = ("yolox_l.onnx", "dw-ll_ucoco_384.onnx")

    def __init__(self, model_dir: Path):
        self.dir = model_dir
        self._sessions = None

    def __call__(self, image: Image.Image) -> list[dict]:
        return self.detect(image)[0]

    def detect(self, image: Image.Image, boxes=None) -> tuple[list[dict], np.ndarray]:
        """The people and the boxes they were read in, (N, 4) x0 y0 x1 y1 as fractions of the image
        (the whole image when YOLOX found no one). `boxes`, as fractions, are read instead of
        YOLOX's: the pose benchmark's keypoint-only pass (comic phase 15)."""
        # ponytail: DWPose on CPU (~1 s per image); move to onnxruntime-gpu if extraction ever waits on it.
        import cv2

        if self._sessions is None:
            if not all((self.dir / f).is_file() for f in self.FILES):
                raise ModelMissing(f"DWPose not found in {self.dir}; run `python tools/fetch_models.py dwpose`")
            import onnxruntime as ort

            self._sessions = tuple(
                ort.InferenceSession(str(self.dir / f), providers=["CPUExecutionProvider"]) for f in self.FILES
            )
        det, pose = self._sessions
        rgb = np.asarray(image.convert("RGB"))
        W, H = detect_size(rgb.shape[1], rgb.shape[0])
        up = W * H > rgb.shape[0] * rgb.shape[1]
        img = cv2.resize(rgb, (W, H), interpolation=cv2.INTER_LANCZOS4 if up else cv2.INTER_AREA)
        scale = np.array([W, H, W, H], dtype=np.float32)
        found = _person_boxes(det, img) if boxes is None else np.asarray(boxes, dtype=np.float32).reshape(-1, 4) * scale
        kp, score = _keypoints(pose, found, img)
        if len(found) == 0:
            found = np.array([[0, 0, W, H]], dtype=np.float32)
        return to_people(kp, score, W, H), found / scale


# --- RTMW inference -----------------------------------------------------------------------------

# RTMW's SimCC scores run about 1 to 8, not DWPose's 0 to 1. The comic phase 15 benchmark
# calibrated 2.9885 as its threshold (best joint F1 on the calibration images, rule 2, report
# 487ffd61); scores are scaled so that it lands on MIN_SCORE, where the drawing and the editor cut.
RTMW_THRESHOLD = 2.9885


def _humanart_boxes(session, bgr: np.ndarray) -> np.ndarray:
    """rtmlib's YOLOX for an export with NMS inside: a 640 letterbox padded with 114 at the bottom
    right, then persons (label 0) scoring over 0.3: x0 y0 x1 y1 in image pixels and the score."""
    import cv2

    h, w = bgr.shape[:2]
    ratio = min(640 / h, 640 / w)
    padded = np.full((640, 640, 3), 114, dtype=np.uint8)
    resized = cv2.resize(bgr, (int(w * ratio), int(h * ratio)), interpolation=cv2.INTER_LINEAR)
    padded[: resized.shape[0], : resized.shape[1]] = resized
    x = np.ascontiguousarray(padded.transpose(2, 0, 1), dtype=np.float32)[None]
    dets, labels = session.run(None, {session.get_inputs()[0].name: x})
    keep = (dets[0, :, 4] > MIN_SCORE) & (labels[0] == 0)
    return dets[0, keep, :5] / np.array([ratio, ratio, ratio, ratio, 1], dtype=np.float32)


class Rtmw:
    """RTMW-l 384x288 with rtmlib's HumanArt YOLOX-m (its 'performance' mode), both through
    onnxruntime on the CPU, on the full image: the extractor the comic phase 15 benchmark selected
    for anime, in assisted mode. The same 133 whole-body points as DWPose, so the same people.
    Created on first use and kept, like DWPose (~500 MB of RAM)."""

    FILES = ("yolox_m_humanart.onnx", "rtmw-dw-x-l_384x288.onnx")

    def __init__(self, model_dir: Path):
        self.dir = model_dir
        self._sessions = None

    def __call__(self, image: Image.Image) -> list[dict]:
        kp, score, _ = self.raw(image)
        # ponytail: one threshold scales the face and hands too; it was calibrated on the body only.
        return to_people(kp, score / RTMW_THRESHOLD * MIN_SCORE, *image.size)  # at the threshold: exactly MIN_SCORE

    def raw(self, image: Image.Image, boxes=None) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """(N, 133, 2) points in pixels, (N, 133) raw scores (rtmlib's mean of the x and y maxima)
        and the (N, 4) x0 y0 x1 y1 pixel boxes read (the whole image when no one was found).
        `boxes`, as fractions, are read instead of the detector's (the benchmark's keypoint-only pass)."""
        det, pose = self._load()
        rgb = np.asarray(image.convert("RGB"))
        H, W = rgb.shape[:2]
        # The detector's pipeline reads BGR; the pose model's reads RGB (their pipeline.json to_rgb).
        found = (_humanart_boxes(det, np.ascontiguousarray(rgb[..., ::-1]))[:, :4] if boxes is None
                 else np.asarray(boxes, dtype=np.float32).reshape(-1, 4) * np.array([W, H, W, H], dtype=np.float32))  # fmt: skip
        kp, score = _keypoints(pose, found, rgb, combine=lambda x, y: (x + y) / 2)
        if len(found) == 0:
            found = np.array([[0, 0, W, H]], dtype=np.float32)
        return kp, score, found

    def persons(self, image: Image.Image) -> list[tuple[tuple[float, float, float, float], float]]:
        """The detector's person boxes alone (x0 y0 x1 y1 in pixels) with their scores: comic phase
        19's body occupancy. No keypoints are read."""
        det, _ = self._load()
        bgr = np.ascontiguousarray(np.asarray(image.convert("RGB"))[..., ::-1])
        return [(tuple(float(v) for v in d[:4]), float(d[4])) for d in _humanart_boxes(det, bgr)]

    def _load(self):
        if self._sessions is None:
            if not all((self.dir / f).is_file() for f in self.FILES):
                raise ModelMissing(f"RTMW not found in {self.dir}; run `python tools/fetch_pose_candidates.py rtmw`")
            import onnxruntime as ort

            self._sessions = tuple(
                ort.InferenceSession(str(self.dir / f), providers=["CPUExecutionProvider"]) for f in self.FILES
            )
        return self._sessions


# --- depth and grey -----------------------------------------------------------------------------


def normalise_depth(depth: np.ndarray) -> Image.Image:
    """Depth Anything's relative inverse depth (larger = nearer) -> L, min–max per image,
    near = 255, far = 0. A flat map is black."""
    d = depth.astype(np.float64)
    span = d.max() - d.min()
    d = (d - d.min()) / span if span > 0 else np.zeros_like(d)
    return Image.fromarray((d * 255).round().astype(np.uint8))


class Depth:
    """Depth Anything V2 Large, fp16 on the GPU. Loaded for each call and freed after it: 1.3 GB
    of weights is not worth keeping beside Anima for an occasional extraction."""

    def __init__(self, model_dir: Path):
        self.dir = model_dir

    def __call__(self, image: Image.Image) -> Image.Image:
        import gc

        import torch
        from transformers import AutoImageProcessor, AutoModelForDepthEstimation

        if not (self.dir / "model.safetensors").is_file():
            raise ModelMissing(
                f"Depth Anything V2 not found in {self.dir}; run `python tools/fetch_models.py depth-anything-v2`"
            )
        processor = AutoImageProcessor.from_pretrained(self.dir)
        model = AutoModelForDepthEstimation.from_pretrained(self.dir, dtype=torch.float16).to("cuda").eval()
        try:
            image = image.convert("RGB")
            inputs = processor(images=image, return_tensors="pt").to("cuda", torch.float16)
            with torch.inference_mode():
                out = model(**inputs)
            depth = processor.post_process_depth_estimation(out, target_sizes=[(image.height, image.width)])
            return normalise_depth(depth[0]["predicted_depth"].float().cpu().numpy())
        finally:
            del model
            gc.collect()
            torch.cuda.empty_cache()


def grey(image: Image.Image) -> Image.Image:
    """Luminance, for any-test-like's greyscale input."""
    return ImageOps.grayscale(image.convert("RGB"))
