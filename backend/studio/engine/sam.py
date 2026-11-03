"""SAM 2.1 hiera-large (Apache-2.0) through transformers: click points -> one object mask."""

from dataclasses import dataclass
from pathlib import Path

from PIL import Image


@dataclass
class Point:
    x: float  # source pixels
    y: float
    positive: bool


class Sam:
    """Loaded on first use, fp16 on the GPU (0.9 GB beside Anima), and kept. Only the GPU worker
    calls it, so there is no lock. The image embedding of the last source is kept: an editor
    session clicks the same image again and again."""

    def __init__(self, model_dir: Path):
        self.dir = model_dir
        self._model = self._processor = None
        self._cached: tuple | None = None  # (key, image embeddings)

    def mask(self, image: Image.Image, points: list[Point], key) -> Image.Image:
        """An L mask at the image's size, 255 = the object the points pick. `key` names the
        image for the embedding cache (the source artifact id)."""
        import torch

        if self._model is None:
            if not (self.dir / "model.safetensors").is_file():
                raise RuntimeError(
                    f"SAM 2.1 not found in {self.dir}; run `python tools/fetch_models.py sam2.1-hiera-large`"
                )
            from transformers import Sam2Model, Sam2Processor

            self._processor = Sam2Processor.from_pretrained(self.dir)
            self._model = Sam2Model.from_pretrained(self.dir, dtype=torch.float16).to("cuda").eval()
        image = image.convert("RGB")
        inputs = self._processor(
            images=image,
            input_points=[[[[p.x, p.y] for p in points]]],
            input_labels=[[[int(p.positive) for p in points]]],
            return_tensors="pt",
        ).to("cuda")
        with torch.inference_mode():
            if self._cached is None or self._cached[0] != key:
                pixels = inputs["pixel_values"].to(torch.float16)
                self._cached = (key, self._model.get_image_embeddings(pixels))
            out = self._model(
                image_embeddings=self._cached[1],
                input_points=inputs["input_points"].to(torch.float16),
                input_labels=inputs["input_labels"],
                multimask_output=False,
            )
        masks = self._processor.post_process_masks(out.pred_masks.float().cpu(), inputs["original_sizes"])
        m = masks[0][0, 0].numpy()  # image 0, object 0, the one mask
        return Image.fromarray((m > 0).astype("uint8") * 255)  # 2-D uint8: mode L

    def release(self) -> None:
        """Drop the segmentation model and its cached embedding before comic inpainting."""
        import gc

        import torch

        self._cached = self._model = self._processor = None
        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
