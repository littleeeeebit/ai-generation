"""Compare actual Studio captures to the pinned Panorama project's standalone PyTorch renderer."""

import argparse
import hashlib
import json
from pathlib import Path
import sys
from types import SimpleNamespace

import numpy as np
import torch
from PIL import Image, ImageDraw, ImageOps
from contact_sheet import font
from torch.nn import functional as F

from image_benchmark import ROOT, run_folder
from lab import write_atomic

# The pure renderer and its local import closure at Panorama 6db991a7.
MODULES = {
    "__init__": "edab487ae70a51a0f67ebb2f5ed2a283dfe8072a1cc5cfc43833164afebf9c83",
    "mesh_render": "33a4c9d753a90d2e0ea8d47cce616b841ae3350a3ea68dd95a5e6344a1858ac1",
    "world_render": "36de3db4621d0a8ac3d0c5a2f1f685e5c8cda5720167aeec483150505a0e867e",
    "world": "8336176e51e1e06586b676d807da42708d723aed0fd93b692667686222f260e7",
    "math": "ca23db92b4cbd944cca78f3e3ed604f2545c0e705806c9f39db7998489bb2384",
    "gltf_animation": "1c3544f94426e12fb2def47d5fecf8adddffa6ed4ef9af9191b8ccd409563292",
    "three_dfg_lut": "62d87b34b8e7c8efe5154f4946e7fb6e2cc658c2d5d43bda2af9858bf3bf3371",
}


def reference_item(grid):
    """Build Panorama's single-frame MoGe triangle and texture input independently of Studio."""
    from core.mesh_render import MeshItem

    points = torch.from_numpy(grid["points"])
    h, w = points.shape[:2]
    finite = torch.isfinite(points).all(-1)
    z = torch.where(finite, points[..., 2], 0)[None, None]
    span = F.max_pool2d(z, 3, 1, 1) + F.max_pool2d(-z, 3, 1, 1)
    keep = (
        finite
        & torch.from_numpy(grid["mask"])
        & (span[0, 0] <= z[0, 0].clamp_min(1e-6) * 0.04)
    )
    y, x = torch.meshgrid(
        torch.linspace(0, 1, h), torch.linspace(0, 1, w), indexing="ij"
    )
    indices = keep.flatten().long().cumsum(0).reshape(h, w) - 1
    a, b, c, d = indices[:-1, :-1], indices[:-1, 1:], indices[1:, 1:], indices[1:, :-1]
    quad = keep[:-1, :-1] & keep[:-1, 1:] & keep[1:, 1:] & keep[1:, :-1]
    faces = torch.cat(
        [torch.stack((a, c, b), -1)[quad], torch.stack((a, d, c), -1)[quad]]
    )
    return MeshItem(
        points[keep] * torch.tensor([1, -1, -1]),
        faces,
        torch.stack((x, y), -1)[keep],
        texture=torch.from_numpy(grid["image"]).float() / 255,
        unlit=True,
    )


def compare(folder, case, data, upstream):
    package = upstream / "comfyui_pano_suite"
    for module, expected in MODULES.items():
        if (
            hashlib.sha256(
                (package / "core" / (module + ".py")).read_bytes()
            ).hexdigest()
            != expected
        ):
            raise ValueError(
                f"Reference renderer differs from the pinned revision: {module}"
            )
    sys.path.insert(0, str(package))
    from core.mesh_render import render_mesh
    from core.world import world_rotation
    from core.world_render import CameraView

    if not data.resolve().is_relative_to((ROOT / "artifacts").resolve()):
        raise ValueError("Select an agent-owned scratch Studio")
    reports = []
    rows = json.loads((folder / "sources.json").read_bytes())
    assert len(rows) == 3
    side = 220
    poses = [
        ("original", "Original", "before", "before-mask", 0, 0, 0),
        ("yaw", "Yaw 12°", "yaw-image", "yaw-mask", 12, 0, 0),
        ("translated", "Moved", "image", "mask", 0, 0, 0.35),
    ]
    if case == "desktop-upstream":
        poses.append(("framed", "Framed 2 MP", "conditioning-image", "conditioning-mask", -8, 3, 0.35))
    sheet = Image.new("RGB", (2 * len(poses) * side, len(rows) * (side + 45) + 35), "#f5f3ef")
    draw = ImageDraw.Draw(sheet)
    for index, (_, title, *settings) in enumerate(poses):
        for i, renderer in enumerate(("Studio", "upstream")):
            draw.text(((2 * index + i) * side + 4, 4), f"{title} · {renderer}", font=font(15), fill="#252525")
    for scene_index, row in enumerate(rows):
        dest = folder / case / row["name"]
        receipt = json.loads((dest / "receipt.json").read_bytes())
        job = receipt["panorama.reconstruct"]["params"]
        geom = job["geometry"]
        assert Path(geom).name == geom and geom.endswith(".npz")
        path = data / "panorama-world" / geom
        assert hashlib.sha256(path.read_bytes()).hexdigest() == path.stem
        with np.load(path, allow_pickle=False) as grid:
            item = reference_item(grid)
        for pose_index, (pose, _, shot, mask, yaw, pitch, x) in enumerate(poses):
            with Image.open(dest / (shot + ".png")) as captured:
                camera = json.loads(captured.info["studio"])["request"]["camera"]
                pixels = np.asarray(captured.convert("RGB"))
            assert (camera["yaw"], camera["pitch"], camera["roll"]) == (yaw, pitch, 0)
            assert camera["position"] == [x, 0, 0]
            if pose == "yaw" and (case == "desktop-upstream" or (dest / "yaw-preview.png").exists()):
                with Image.open(dest / "yaw-preview.png") as preview:
                    np.testing.assert_array_equal(np.asarray(preview.convert("RGB")), pixels)
            known = np.asarray(Image.open(dest / (mask + ".png")).convert("L")) == 0
            h, w = pixels.shape[:2]
            projection = SimpleNamespace(
                kind="perspective",
                width=w,
                height=h,
                hfov_deg=86.9 if pose == "framed" else job["hfov"],
                curve=0.23 if pose == "framed" else 1.0,
                coverage=360,
            )
            view = CameraView(
                np.array([x, 0.0, 0.0]), world_rotation(yaw, pitch, 0.0), projection
            )
            ref, _ = render_mesh(view, item)
            visible = ref[..., 3].numpy() > 0.5
            rgb = (
                np.rint(
                    np.where(visible[..., None], ref[..., :3].numpy(), 148 / 255) * 255
                )
                .clip(0, 255)
                .astype(np.uint8)
            )
            Image.fromarray(rgb).save(dest / (pose + "-upstream.png"))
            column = pose_index * 2
            top = 35 + scene_index * (side + 45)
            for i, array in enumerate((pixels, rgb)):
                sheet.paste(
                    ImageOps.contain(
                        Image.fromarray(array),
                        (side - 4, side - 4),
                        Image.Resampling.LANCZOS,
                    ),
                    ((column + i) * side + 2, top),
                )
            draw.text(
                (4, top + side), row["name"].title(), font=font(16), fill="#252525"
            )
            common = known & visible
            assert common.any()
            error = np.abs(rgb.astype(float) - pixels)[common]
            reports.append(
                {
                    "scene": row["name"],
                    "pose": pose,
                    "pixels": w * h,
                    "upstream_missing": int((~visible).sum()),
                    "studio_missing": int((~known).sum()),
                    "coverage_disagreement": int((visible != known).sum()),
                    "overlap_rgb_mae": float(error.mean()),
                    "overlap_rgb_p99": float(np.percentile(error, 99)),
                }
            )
    write_atomic(
        folder / case / "upstream-comparison.json", json.dumps(reports, indent=2)
    )
    sheet.save(folder / case / "upstream-comparison.jpg", quality=92)
    for report in reports:
        print(report)
        assert report["coverage_disagreement"] / report["pixels"] <= 0.0001
        assert report["overlap_rgb_mae"] <= 0.05 and report["overlap_rgb_p99"] <= 1
    print(f"{len(reports)} captures matched the pinned Panorama renderer")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run")
    parser.add_argument("case", choices=("browser-upstream", "desktop-upstream"))
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument(
        "--upstream",
        type=Path,
        default=ROOT / "artifacts/lab/upstream/panorama-stickers@6db991a7ef07",
    )
    args = parser.parse_args()
    torch.set_num_threads(4)
    with torch.inference_mode():
        compare(run_folder(args.run), args.case, args.data, args.upstream)
