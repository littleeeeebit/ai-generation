"""Genuine audiovisual media from the Studio walking-scene run."""

import subprocess
from itertools import islice
from pathlib import Path

import imageio_ffmpeg
import numpy as np

FOOTAGE = Path(__file__).parent / "fixtures/walking-platform.mp4"


def rgb_frames(path=FOOTAGE, count=None):
    reader = imageio_ffmpeg.read_frames(str(path))
    try:
        width, height = next(reader)["size"]
        return np.stack([np.frombuffer(raw, np.uint8).reshape(height, width, 3) for raw in islice(reader, count)])
    finally:
        reader.close()


def waveform(path=FOOTAGE):
    raw = subprocess.check_output([imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-i", str(path),
                                   "-vn", "-ar", "32000", "-ac", "2", "-f", "f32le", "-"])
    return np.frombuffer(raw, "<f4").reshape(-1, 2).T.copy()
