"""video.retime: hold each drawing for two or three frames, for a cel-animation feel (F5).

Distilled Wan moves smoothly and a little floaty at 16 fps. Hand-drawn animation shows a drawing
for 2 ("on twos") or 3 ("on threes") frames of a 24 fps timeline. `auto` holds fast passages on
twos and the rest on threes, in segments of at least MIN_SEGMENT output frames so the rhythm does
not flicker. The drawing shown at any output frame is the source frame nearest to the time that
drawing starts. Sound is copied unchanged, so the duration stays.

Frames stream through (two passes over the source for `auto`), so a long upload never sits in
memory whole.
"""

from pathlib import Path
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PrivateAttr,
    ValidationInfo,
    model_validator,
)

from studio import storage
from studio.pipelines import anima_base as base
from studio.pipelines.base import ArtifactRef, Output, RunContext

HOLD = {"twos": 2, "threes": 3}
MIN_SEGMENT = 6  # output frames; both holds divide it
AUTO_PERCENTILE = 70  # the default threshold: this percentile of the clip's own motion


class RetimeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: int = Field(title="Source")  # a video
    mode: Literal["twos", "threes", "auto"] = Field("twos", title="Hold")
    fps_out: int = Field(24, ge=8, le=60, title="Output fps")
    # auto: the mean absolute luma change per frame (0–255) above which a passage is held on
    # twos. None: the clip's 70th percentile.
    threshold: float | None = Field(None, ge=0, le=255, title="Threshold")
    _source: ArtifactRef = PrivateAttr()

    @model_validator(mode="after")
    def _source_exists(self, info: ValidationInfo):
        self._source = base.artifact(info, self.source, "video", "source")
        return self


def motion(path: Path) -> list[float]:
    """Mean absolute luma difference of each frame to the one before, on a quarter-size grey
    image; frame 0 takes frame 1's value."""
    import imageio_ffmpeg
    import numpy as np

    out, prev = [], None
    frames = imageio_ffmpeg.read_frames(str(path))
    try:
        w, h = next(frames)["size"]
        for raw in frames:
            rgb = np.frombuffer(raw, np.uint8).reshape(h, w, 3)[::4, ::4].astype(np.float32)
            luma = rgb @ np.array([0.299, 0.587, 0.114], np.float32)
            if prev is not None:
                out.append(float(np.abs(luma - prev).mean()))
            prev = luma
    finally:
        frames.close()
    return [out[0] if out else 0.0, *out]


def schedule(n_src: int, fps_in: float, fps_out: int, mode: str, moves: list[float] | None = None,
             threshold: float | None = None) -> list[int]:
    """The source frame shown at each output frame."""
    import numpy as np

    n_out = max(1, round(n_src / fps_in * fps_out))
    nearest = lambda j: min(round(j / fps_out * fps_in), n_src - 1)
    if mode in HOLD:
        runs = [[HOLD[mode], n_out]]
    else:
        cut = float(np.percentile(moves, AUTO_PERCENTILE)) if threshold is None else threshold
        runs = []
        for j in range(n_out):
            hold = 2 if moves[nearest(j)] > cut else 3
            if runs and runs[-1][0] == hold:
                runs[-1][1] += 1
            else:
                runs.append([hold, 1])
        runs = _merge_short(runs)
    shown, start = [], 0
    for hold, length in runs:
        # A one-frame remainder would flash a drawing for a single frame; the segment's last
        # drawing keeps it instead. A two-frame one on threes is simply a drawing on twos.
        last = length // hold - 1 if length % hold == 1 and length > hold else None
        for j in range(length):
            g = j // hold if last is None else min(j // hold, last)
            shown.append(nearest(start + g * hold))
        start += length
    return shown


def _merge_short(runs: list[list[int]]) -> list[list[int]]:
    """Fold every run shorter than MIN_SEGMENT into its longer neighbour, shortest first."""
    while len(runs) > 1:
        short = [i for i, r in enumerate(runs) if r[1] < MIN_SEGMENT]
        if not short:
            break
        i = min(short, key=lambda k: runs[k][1])
        neighbours = [k for k in (i - 1, i + 1) if 0 <= k < len(runs)]
        k = max(neighbours, key=lambda n: runs[n][1])
        runs[k][1] += runs[i][1]
        del runs[i]
        merged: list[list[int]] = []  # a merge can leave two runs of one hold side by side
        for r in runs:
            if merged and merged[-1][0] == r[0]:
                merged[-1][1] += r[1]
            else:
                merged.append(r)
        runs = merged
    return runs


def retime(src: Path, dst: Path, mode: str, fps_out: int, threshold: float | None, ctx: RunContext,
           span: tuple[float, float] = (0.0, 1.0)) -> None:
    """Write `src` held on `mode` at `fps_out` as a house MP4 at `dst`, its sound copied."""
    import imageio_ffmpeg

    meta = storage.probe(src)
    n_src = max(1, round(meta["duration"] * meta["fps"]))
    moves = motion(src) if mode == "auto" else None
    if moves is not None:
        n_src = len(moves)
    shown = schedule(n_src, meta["fps"], fps_out, mode, moves, threshold)
    ctx.check_cancel()

    held = dst.with_suffix(".held.mp4")
    w, h = meta["size"]
    writer = imageio_ffmpeg.write_frames(
        str(held), (w, h), fps=fps_out, codec="libx264", pix_fmt_out="yuv420p", macro_block_size=1,
        output_params=["-crf", "16", "-preset", "medium"], ffmpeg_log_level="error",
    )  # fmt: skip
    writer.send(None)
    reader = imageio_ffmpeg.read_frames(str(src))
    lo, hi = span
    try:
        next(reader)
        index, frame = -1, None
        for j, want in enumerate(shown):
            while index < want:
                try:
                    frame = next(reader)
                except StopIteration:  # the header's frame count was an estimate
                    break
                index += 1
            writer.send(frame)
            if j % 8 == 0:
                ctx.progress(lo + (hi - lo) * j / len(shown))
                ctx.check_cancel()
    finally:
        reader.close()
        writer.close()
    storage.encode_video(held, dst, audio_from=src)


class VideoRetime:
    name = "video.retime"
    Request = RetimeRequest

    def run(self, req: RetimeRequest, ctx: RunContext) -> list[Output]:
        src = req._source.path
        if not src.is_file():
            raise FileNotFoundError(f"source #{req.source} was removed after the job was queued")
        out = ctx.scratch / "retimed.mp4"
        retime(src, out, req.mode, req.fps_out, req.threshold, ctx)
        return [Output(file=out, kind="video", seed=None, params=req.model_dump(), parents=[req.source])]
