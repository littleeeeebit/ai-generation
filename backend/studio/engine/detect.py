"""Face boxes: Bingsu/adetailer `face_yolov9c.pt` (Apache-2.0; anime and real faces) through
ultralytics (AGPL-3.0, personal use)."""

import os
from pathlib import Path

from PIL import Image

MIN_CONFIDENCE = 0.4

Box = tuple[float, float, float, float]  # x0, y0, x1, y1 in image pixels


class FaceDetector:
    """Loaded on first use by the GPU worker (the only caller) and kept: ~100 MB of VRAM. The
    .pt file is a pickle, so it is read only from the path tools/fetch_models.py pinned."""

    def __init__(self, path: Path):
        self.path = path
        self._model = None

    def boxes(self, image: Image.Image) -> list[Box]:
        """Faces at MIN_CONFIDENCE or above, largest first."""
        return [b for b, _ in self.detect(image)]

    def detect(self, image: Image.Image) -> list[tuple[Box, float]]:
        """Faces at MIN_CONFIDENCE or above with their confidence, largest first."""
        if self._model is None:
            if not self.path.is_file():
                raise FileNotFoundError(
                    f"face detector not found at {self.path}; run `python tools/fetch_models.py face-yolo`"
                )
            os.environ.setdefault("YOLO_OFFLINE", "1")  # no update checks or downloads at run time
            from ultralytics import YOLO

            self._model = YOLO(str(self.path))
        # At the image's own size, not ultralytics' 640: a 40 px face in a 1 MP wide shot scores
        # 0.71 at 1344 and is missed at 640, and small faces are the ones worth redrawing.
        size = -(-max(image.size) // 32) * 32
        [result] = self._model.predict(
            image.convert("RGB"), conf=MIN_CONFIDENCE, imgsz=size, verbose=False
        )
        found = [(tuple(float(v) for v in b), float(c))
                 for b, c in zip(result.boxes.xyxy.cpu().tolist(), result.boxes.conf.cpu().tolist())]  # fmt: skip
        return sorted(found, key=lambda f: -(f[0][2] - f[0][0]) * (f[0][3] - f[0][1]))
