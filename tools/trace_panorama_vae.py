"""Reconstruct the saved, filled station at both outpaint sizes with Studio's tiled Qwen VAE."""

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
from PIL import Image
import torch

from studio.engine import qwen21, timing


@torch.inference_mode()
def reconstruct(pipe, image):
    width, height = image.size
    pixels = pipe.image_processor.preprocess(image, height=height, width=width)
    latents = pipe._encode_vae_image(pixels.unsqueeze(2).to("cuda", pipe.vae.dtype), generator=None)
    assert latents.shape == (1, 64, 1, height // 16, width // 16)
    assert torch.isfinite(latents).all()
    return decode_latents(pipe, latents)


@torch.inference_mode()
def decode_latents(pipe, latents):
    mean = latents.new_tensor(pipe.vae.config.latents_mean).view(1, -1, 1, 1, 1)
    std = latents.new_tensor(pipe.vae.config.latents_std).view_as(mean)
    decoded = pipe.vae.decode(latents * std + mean, return_dict=False)[0][:, :, 0]
    assert torch.isfinite(decoded).all()
    return pipe.image_processor.postprocess(decoded, output_type="pil")[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--job-309", action="store_true", help="trace the exact green input of the failed 4 MP job")
    prepared = parser.parse_args().job_309
    if prepared:
        source = Path("artifacts/lab/runs/20261118-station-two-views-4mp/outputs/reference-217.png")
        widths = (2880,)
    else:
        source = Path("docs/verification/panorama-station-final.webp")
        widths = (2048, 2880)
    folder = Path("artifacts/lab/data/models") / qwen21.FOLDER
    out = Path("artifacts/panorama/station-vae-trace")
    out.mkdir(parents=True, exist_ok=True)
    with qwen21.file(folder, "qwen21-vae").open("rb") as weight:
        digest = hashlib.file_digest(weight, "sha256").hexdigest()
    assert digest == qwen21.ENTRIES["qwen21-vae"].sha256
    report = {"source": source.as_posix(), "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
              "vae_sha256": digest, "gpu": torch.cuda.get_device_name(), "cases": []}
    with Image.open(source) as im:
        station = im.convert("RGBA")
    assert station.size == (widths[0], widths[0] // 2) and station.getchannel("A").getextrema() == (255, 255)
    if prepared:
        previous = Path("docs/lab/results/20261118-station-two-views-4mp-pixels.json")
        assert report["source_sha256"] == json.loads(previous.read_text(encoding="utf-8"))["reference_sha256"]
        out = out / "job-309"
        out.mkdir(exist_ok=True)
    models = qwen21.load(folder)
    try:
        for width in widths:
            image = station.resize((width, width // 2), Image.Resampling.LANCZOS)
            rec = timing.Recorder()
            torch.cuda.empty_cache()
            torch.cuda.reset_peak_memory_stats()
            print(f"Reconstructing {width} x {image.height}", flush=True)
            result = timing.run(rec, reconstruct, models.pipe, image)
            assert result.size == image.size and result.mode == "RGBA"
            assert set(rec.phases) == {"vae encode", "vae decode"} and rec.steps == 0
            result.save(out / f"{width}.png")
            rgba = np.asarray(result)
            error = np.abs(rgba[:, :, :3].astype(np.int16) - np.asarray(image)[:, :, :3])
            case = {"size": list(image.size), "rgb_mae_255": float(error.mean()),
                    "alpha_range": list(result.getchannel("A").getextrema()),
                    "alpha_ge_245_fraction": float((rgba[:, :, 3] >= 245).mean()),
                    "phases_s": {k: round(v, 3) for k, v in rec.phases.items()},
                    "peak_reserved_gib": round(torch.cuda.max_memory_reserved() / 2**30, 3),
                    "output_rgba_sha256": hashlib.sha256(rgba.tobytes()).hexdigest()}
            if prepared:
                key = (np.asarray(image) == [0, 255, 0, 255]).all(axis=2)
                case["key_pixels"] = int(key.sum())
                case["key_alpha_median"] = float(np.median(rgba[:, :, 3][key]))
                case["key_alpha_ge_245_fraction"] = float((rgba[:, :, 3][key] >= 245).mean())
                case["key_rgb_mae_255"] = float(error[key].mean())
            report["cases"].append(case)
            print(json.dumps(case), flush=True)
    finally:
        models.release()
    (out / "trace.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
