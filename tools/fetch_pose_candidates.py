"""Fetch the pose benchmark's candidate extractors (comic phase 15), each file checked against its
sha256 in studio.comic.pose_benchmark.CANDIDATES.

    python tools/fetch_pose_candidates.py rtmw vitpose

rtmw    -> <data_dir>/models/pose/rtmw: the two openmmlab onnx_sdk exports rtmlib's Wholebody
           'performance' mode names (Tau-J/rtmlib @ 03a1693), each zip checked by sha256, only its
           end2end.onnx kept (renamed) and checked again.
vitpose -> <data_dir>/models/pose/vitpose-base: usyd-community/vitpose-base-simple and
           PekingU/rtdetr_r50vd_coco_o365 at their pinned revisions (safetensors, config,
           preprocessor config).

Each folder gets manifest.json last (pins, sources, licence), which the backend requires. DWPose is
fetched by tools/fetch_models.py dwpose. STUDIO_DATA_DIR as for the backend.
"""

import json
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

from fetch_mica import download, sha256  # the same streamed, hash-checked download

from studio import settings as settings_mod
from studio.comic import pose_benchmark as pb

OPENMMLAB = "https://download.openmmlab.com/mmpose/v1/projects"
ZIPS = {  # file kept -> (zip url, zip sha256)
    "yolox_m_humanart.onnx": (f"{OPENMMLAB}/rtmposev1/onnx_sdk/yolox_m_8xb8-300e_humanart-c2c7a14a.zip",
                              "a000224fd8ba283202bc62d4a5fcdfe353adb9f468777dbac1ea2ada2093adde"),
    "rtmw-dw-x-l_384x288.onnx": (f"{OPENMMLAB}/rtmw/onnx_sdk/rtmw-dw-x-l_simcc-cocktail14_270e-384x288_20231122.zip",
                                 "a87e1af41a0a067776dba7d46e1c21c8f6e9f18e247e0e606718dd1f31e96ffd"),
}  # fmt: skip
HF = {  # subfolder -> (repo, revision)
    "vitpose": ("usyd-community/vitpose-base-simple", "a93ac0c67e0b7e2c55287d21d4c460c8f3c54d45"),
    "rtdetr": ("PekingU/rtdetr_r50vd_coco_o365", "457857cec8ac28ddede40ecee9eed2beca321af8"),
}


def rtmw(tmp: Path, out: Path) -> None:
    for name, (url, zip_sha) in ZIPS.items():
        z = tmp / url.rsplit("/", 1)[1]
        download(url, z, zip_sha)
        with zipfile.ZipFile(z) as f:
            [inner] = [n for n in f.namelist() if n.rsplit("/", 1)[-1] == "end2end.onnx"]
            with f.open(inner) as src, (out / name).open("wb") as dst:
                shutil.copyfileobj(src, dst)
        if (got := sha256(out / name)) != pb.pins("rtmw")[name]:
            raise SystemExit(f"rtmw: {name} from the zip hashes {got}, not the pinned one")
    (out / pb.MANIFEST).write_text(json.dumps({
        "pins": pb.pins("rtmw"), "zips": {k: {"url": u, "sha256": s} for k, (u, s) in ZIPS.items()},
        "source": pb.CANDIDATES["rtmw"]["source"], "licence": pb.CANDIDATES["rtmw"]["licence"],
    }, indent=1) + "\n", encoding="utf-8")  # fmt: skip


def vitpose(tmp: Path, out: Path) -> None:
    for name, want in pb.pins("vitpose").items():
        sub, file = name.split("/")
        repo, rev = HF[sub]
        download(f"https://huggingface.co/{repo}/resolve/{rev}/{file}", out / name, want)
    (out / pb.MANIFEST).write_text(json.dumps({
        "pins": pb.pins("vitpose"), "repos": {k: {"repo": r, "revision": v} for k, (r, v) in HF.items()},
        "source": pb.CANDIDATES["vitpose"]["source"], "licence": pb.CANDIDATES["vitpose"]["licence"],
    }, indent=1) + "\n", encoding="utf-8")  # fmt: skip


FETCHERS = {"rtmw": rtmw, "vitpose": vitpose}


def fetch(settings, cid: str) -> None:
    dest = pb.model_dir(cid, settings)
    if pb.missing(cid, settings) is None:
        print(f"{cid}: present in {dest}")
        return
    print(f"{cid}: {pb.CANDIDATES[cid]['source']}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        out = Path(tmp) / "out"
        out.mkdir()
        FETCHERS[cid](Path(tmp), out)
        shutil.rmtree(dest, ignore_errors=True)
        shutil.move(out, dest)
    print(f"{cid}: ready in {dest}")


if __name__ == "__main__":
    wanted = sys.argv[1:] or list(FETCHERS)
    if unknown := [c for c in wanted if c not in FETCHERS]:
        sys.exit(f"unknown: {', '.join(unknown)}; choose from {', '.join(FETCHERS)}")
    settings = settings_mod.load()
    for cid in wanted:
        fetch(settings, cid)
        if why := pb.missing(cid, settings):
            sys.exit(f"{cid}: {why}")
