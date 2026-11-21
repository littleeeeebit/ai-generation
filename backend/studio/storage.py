"""Artifact files. A PNG or MP4 carries its own generation parameters; the DB is only an index
over them.

Video is the house MP4: H.264 yuv420p, AAC when there is sound, the parameters in the `comment`
tag, moov first (+faststart), and a JPEG poster beside it. One ffmpeg does all of it: the binary
imageio-ffmpeg bundles, never whatever is on PATH.
"""

import io
import json
import os
import re
import secrets
import subprocess
from datetime import date
from pathlib import Path

import imageio_ffmpeg
from PIL import Image, ImageOps
from PIL.PngImagePlugin import PngInfo

META_KEY = "studio"
UPLOAD_FORMATS = ("PNG", "JPEG", "WEBP")
UPLOAD_SIDES = (64, 4096)
UPLOAD_BYTES = 50 * 1024**2
VIDEO_TYPES = ("video/mp4", "video/webm", "video/quicktime")
VIDEO_BYTES = 2 * 1024**3
VIDEO_SECONDS = 60
POSTER_SIDE = 512


def read_upload(data: bytes, kind: str) -> Image.Image:
    """The trust boundary for a file from outside. Raises ValueError for anything that is not a
    PNG, JPEG or WebP within the side limits, or that Pillow refuses (its decompression-bomb
    limit included). Applies EXIF rotation. Standard uploads use RGB or a binary mask.
    Freefield can request RGBA pixels or continuous red-channel mask values."""
    try:
        im = Image.open(io.BytesIO(data))
        fmt = im.format
    except Exception as e:  # noqa: BLE001 - whatever Pillow refuses is not an image to us
        raise ValueError(f"not a readable image: {e}") from None
    if fmt not in UPLOAD_FORMATS:
        raise ValueError(f"{fmt or 'unknown'} is not accepted; send PNG, JPEG or WebP")
    lo, hi = UPLOAD_SIDES
    if not all(lo <= s <= hi for s in im.size):
        raise ValueError(f"{im.width}×{im.height}: each side must be {lo}–{hi}")
    try:  # a truncated or corrupt body shows up here, on decode
        im = ImageOps.exif_transpose(im)
        if kind == "rgba":
            return im.convert("RGBA")
        if kind == "red-mask":
            return im.convert("RGB").getchannel("R")
        if kind == "mask":
            return im.convert("L").point(lambda v: 255 if v >= 128 else 0)
        return im.convert("RGB")
    except Exception as e:  # noqa: BLE001
        raise ValueError(f"not a readable image: {e}") from None


def encode_png(image: Image.Image, meta: dict) -> bytes:
    """The slow half (PNG compression); needs no artifact id, so it runs before the DB insert."""
    info = PngInfo()
    # ASCII-escaped, so it always fits a tEXt chunk
    info.add_text(META_KEY, json.dumps(meta))
    buf = io.BytesIO()
    image.save(buf, format="PNG", pnginfo=info)
    return buf.getvalue()


def _new_path(data_dir: Path, artifact_id: int, ext: str) -> tuple[Path, str]:
    day = date.today().isoformat()  # noqa: DTZ011 - folders follow the user's local day
    # The suffix keeps names unique although ids are not: SQLite hands a rolled-back row's id to
    # the next insert, and that row's file may already exist (write done, commit never happened).
    rel = Path("outputs") / day / f"{artifact_id}-{secrets.token_hex(4)}.{ext}"
    path = data_dir / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    return path, rel.as_posix()


def write_png(data_dir: Path, artifact_id: int, data: bytes) -> str:
    """Write encoded PNG bytes under outputs/; return the path relative to data_dir (posix)."""
    path, rel = _new_path(data_dir, artifact_id, "png")
    # "x": never overwrite an existing image, whoever wrote it.
    with open(path, "xb") as f:
        try:
            f.write(data)
            f.flush()
        except OSError:
            f.close()
            path.unlink(missing_ok=True)
            raise
    return rel


def read_meta(path: Path) -> dict:
    if path.suffix == ".mp4":
        tags = ffmpeg("-i", path, "-f", "ffmetadata", "-")
        m = re.search(r"^comment=(.*)$", tags, re.MULTILINE)
        if m is None:
            raise KeyError(f"{path.name} carries no parameters")
        return json.loads(re.sub(r"\\(.)", r"\1", m.group(1)))  # ffmetadata escapes = ; # \
    with Image.open(path) as im:
        return json.loads(im.text[META_KEY])


# --- video ---------------------------------------------------------------------------------------


def ffmpeg(*args) -> str:
    """Run the bundled ffmpeg; returns its stdout. A failure raises RuntimeError with the tail of
    ffmpeg's own report."""
    r = subprocess.run(
        [imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-nostdin", *map(str, args)],
        check=False,  # raised below with ffmpeg's own message
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if r.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {r.stderr.strip()[-2000:]}")
    return r.stdout


def probe(path: Path) -> dict:
    """ffmpeg's header of a video: codec, pix_fmt, audio_codec (absent: no sound), fps, size,
    duration. Raises ValueError for anything ffmpeg cannot read as a video."""
    try:
        frames = imageio_ffmpeg.read_frames(str(path))
        try:
            meta = next(frames)
        finally:
            frames.close()
    except Exception as e:  # noqa: BLE001 - whatever ffmpeg refuses is not a video to us
        last = (str(e).strip().splitlines() or [type(e).__name__])[-1]
        raise ValueError(f"not a readable video: {last[:300]}") from None
    if not meta.get("codec") or not meta.get("duration"):
        raise ValueError("not a readable video")
    return meta


def write_video(frames, path: Path, fps: int, audio=None, rate: int | None = None) -> None:
    """(F, H, W, 3) uint8 frames as H.264 (yuv420p, CRF 16); with `audio`, a (channels, samples)
    float waveform in [-1, 1] at `rate` Hz, as AAC 192 kb/s. No audio: no audio stream."""
    import wave

    import numpy as np

    _, h, w, _ = frames.shape
    wav = None
    if audio is not None:
        if not rate:
            raise ValueError("audio needs its sample rate")
        pcm = (np.clip(np.asarray(audio, dtype=np.float32), -1.0, 1.0) * 32767).round().astype("<i2")
        # Exactly the video's length, padded with silence or cut: ffmpeg's -shortest would stop
        # reading frames when the sound ends and break the pipe.
        n = round(len(frames) * rate / fps)
        pcm = np.pad(pcm[:, :n], ((0, 0), (0, max(0, n - pcm.shape[1]))))
        wav = path.with_suffix(".wav")
        with wave.open(str(wav), "wb") as f:
            f.setnchannels(pcm.shape[0])
            f.setsampwidth(2)
            f.setframerate(rate)
            f.writeframes(pcm.T.tobytes())  # interleaved
    writer = imageio_ffmpeg.write_frames(
        str(path), (w, h), fps=fps, codec="libx264", pix_fmt_out="yuv420p", macro_block_size=1,
        output_params=["-crf", "16", "-preset", "medium", *(["-b:a", "192k"] if wav else [])],
        ffmpeg_log_level="error", audio_path=None if wav is None else str(wav),
        audio_codec=None if wav is None else "aac",
    )  # fmt: skip
    writer.send(None)
    try:
        for frame in frames:
            writer.send(frame.tobytes())
    finally:
        writer.close()
        if wav is not None:
            wav.unlink(missing_ok=True)


def encode_video(src: Path, dst: Path, audio_from: Path | None = None) -> None:
    """`src` in the house format at `dst`: its video stream copied when already H.264 yuv420p,
    otherwise encoded; the sound (from `audio_from` when given, else src's own) copied when AAC,
    otherwise encoded; no sound stays no sound."""
    v = probe(src)
    a = probe(audio_from) if audio_from else v
    h264 = v["codec"] == "h264" and v["pix_fmt"].split("(")[0] == "yuv420p"
    vcodec = ["copy"] if h264 else ["libx264", "-pix_fmt", "yuv420p", "-crf", "16", "-preset", "medium"]
    acodec = ["copy"] if a.get("audio_codec") == "aac" else ["aac", "-b:a", "192k"]
    ffmpeg(
        "-y", "-i", src, *(["-i", audio_from] if audio_from else []),
        "-map", "0:v:0", "-map", f"{1 if audio_from else 0}:a:0?",
        "-c:v", *vcodec, "-c:a", *acodec, "-sn", "-dn", dst,
    )  # fmt: skip


def finish_video(src: Path, meta: dict) -> tuple[Path, Path]:
    """The slow half of saving a house MP4 (needs no artifact id): the parameters written in and
    the moov moved first, as `<src>.final.mp4`, and its poster as `<src>.poster.jpg`."""
    out, poster = src.with_suffix(".final.mp4"), src.with_suffix(".poster.jpg")
    # A timeline with per-frame geometry hashes can exceed the Windows command-line limit.
    metadata = src.with_suffix(".ffmetadata")
    comment = re.sub(r"([\\=;#])", r"\\\1", json.dumps(meta))
    metadata.write_text(f";FFMETADATA1\ncomment={comment}\n", encoding="utf-8")
    try:
        ffmpeg("-y", "-i", src, "-f", "ffmetadata", "-i", metadata, "-map", "0", "-c", "copy",
               "-map_metadata", "1", "-movflags", "+faststart", out)
    finally:
        metadata.unlink(missing_ok=True)
    side = POSTER_SIDE
    ffmpeg("-y", "-i", out, "-frames:v", "1", "-q:v", "3",
           "-vf", f"scale={side}:{side}:force_original_aspect_ratio=decrease", poster)  # fmt: skip
    return out, poster


def place_video(data_dir: Path, artifact_id: int, mp4: Path, poster: Path) -> str:
    """Move a finished MP4 and its poster under outputs/; return the MP4's path relative to
    data_dir (posix). Renames, so cheap on the event loop (scratch folders live in data_dir)."""
    path, rel = _new_path(data_dir, artifact_id, "mp4")
    os.rename(mp4, path)  # never overwrites on Windows; the random suffix covers the rest
    os.rename(poster, poster_path(path))
    return rel


def poster_path(path: Path) -> Path:
    """A video's poster; an image is its own."""
    return path.with_suffix(".jpg") if path.suffix == ".mp4" else path


def read_video_upload(src: Path, dst: Path) -> dict:
    """The trust boundary for a video from outside: ffmpeg must read it as a video within the
    side and length limits. Writes the house MP4 to `dst` (remuxed when already H.264 yuv420p,
    else re-encoded; sound kept) and returns its probe."""
    meta = probe(src)
    lo, hi = UPLOAD_SIDES
    if not all(lo <= s <= hi for s in meta["size"]):
        raise ValueError(f"{meta['size'][0]}×{meta['size'][1]}: each side must be {lo}–{hi}")
    if meta["duration"] > VIDEO_SECONDS:
        raise ValueError(f"{meta['duration']:.0f} s: videos may be up to {VIDEO_SECONDS} s")
    try:
        encode_video(src, dst)
    except RuntimeError as e:
        raise ValueError(str(e)) from None
    result = probe(dst)
    import cv2
    reader = cv2.VideoCapture(str(dst), cv2.CAP_FFMPEG, [cv2.CAP_PROP_N_THREADS, 1])
    try:
        result.update(frames=round(reader.get(cv2.CAP_PROP_FRAME_COUNT)), fps=reader.get(cv2.CAP_PROP_FPS))
        if result["frames"] < 1 or not result["fps"] > 0:
            raise ValueError("Could not determine video frame count and rate")
    finally:
        reader.release()
    return result
