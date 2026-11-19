"""Prepare the small mesh and splat overlays for World verification."""

from pathlib import Path
import struct
import sys


def create(folder):
    folder.mkdir(exist_ok=True, parents=True)
    (folder / "triangle.obj").write_text(
        "v -1 0 -3\nv 1 0 -3\nv 0 1 -3\nf 1 2 3\n", encoding="utf-8", newline="\n"
    )
    (folder / "amber.splat").write_bytes(
        struct.pack(
            "<6f8B",
            0.25,
            -0.1,
            1.5,
            0.12,
            0.22,
            0.09,
            255,
            180,
            32,
            245,
            255,
            128,
            128,
            128,
        )
    )
    (folder / "unsupported.fbx").write_bytes(b"synthetic unsupported input")


if __name__ == "__main__":
    create(Path(sys.argv[1]))
