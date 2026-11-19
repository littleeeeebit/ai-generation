"""Stream a resolved scene revision into the Studio video artifact queue."""

import subprocess
from fractions import Fraction
from pathlib import Path

import imageio_ffmpeg
from pydantic import Field, PrivateAttr, ValidationInfo, model_validator

from studio.panorama import Model, Scene
from studio.panorama_media import SceneFrames, sources
from studio.pipelines.base import Output
from studio.storage import probe


class VideoRequest(Model):
    scene_id: str = Field(min_length=1, max_length=64)
    revision: int = Field(ge=1)
    scene: Scene
    strip_rows: int = Field(64, ge=1, le=256)
    _root: Path = PrivateAttr()

    @model_validator(mode="after")
    def inputs(self, info: ValidationInfo):
        self._root = Path(info.context["models_dir"]).parent
        if self.scene.camera.width % 2 or self.scene.camera.height % 2:
            raise ValueError("H.264 video requires even output dimensions")
        pixels = 0
        for asset in self.scene.assets():
            ref = info.context["artifacts"](asset)
            if ref is None or ref.kind not in ("image", "video"):
                raise ValueError(f"Scene source {asset} requires an image or video")
            pixels += ref.width * ref.height
        if pixels > 67_108_864:
            raise ValueError("Scene sources exceed 64 megapixels")
        return self


class PanoramaVideo:
    name = "panorama.video"
    Request = VideoRequest

    def run(self, req, ctx):
        scene = req.scene
        assets = ctx.with_store(lambda store: sources(store, req._root, scene))
        timeline = scene.timeline
        fps = Fraction(timeline.fps).limit_denominator(1_000_000)
        output = ctx.scratch / "panorama.mp4"
        command = [imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y",
                   "-f", "rawvideo", "-pixel_format", "rgb24", "-video_size", f"{scene.camera.width}x{scene.camera.height}",
                   "-framerate", str(fps), "-i", "pipe:0"]
        if scene.background:
            row, path = assets[0][scene.background]
            if row.kind == "video" and probe(path).get("audio_codec"):
                track = timeline.tracks.get("background")
                start, trim, count = 0, 0, timeline.length
                if track:
                    start, trim = track.clip.start, track.clip.trim
                    count = min(timeline.length - start, track.clip.duration or timeline.length - start)
                trim += max(0, -start)
                count += min(0, start)
                if count > 0:
                    delay = round(max(0, start) / fps * 48000)
                    filters = (f"aresample=48000,atrim=start={float(trim / fps)}:duration={float(count / fps)},"
                               f"asetpts=PTS-STARTPTS,adelay={delay}S:all=1,apad,"
                               f"atrim=duration={float(timeline.length / fps)}")
                    command += ["-i", str(path), "-map", "0:v:0", "-map", "1:a:0", "-af", filters, "-c:a", "aac"]
        command += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "16", str(output)]
        ctx.check_cancel()
        with SceneFrames(scene, req._root, assets) as renderer, (ctx.scratch / "encoder.txt").open("w+b") as errors:
            with subprocess.Popen(command, stdin=subprocess.PIPE, stderr=errors) as encoder:
                try:
                    for frame in range(timeline.length):
                        ctx.check_cancel()
                        image, _ = renderer.render(frame, strip_rows=req.strip_rows)
                        encoder.stdin.write(image.convert("RGB").tobytes())
                        ctx.progress((frame + 1) / timeline.length)
                    encoder.stdin.close()
                    if encoder.wait():
                        raise BrokenPipeError()
                except BrokenPipeError:
                    errors.seek(0)
                    raise ValueError(f"Video encoding failed: {errors.read(2000).decode(errors='replace')}") from None
                finally:
                    if encoder.poll() is None:
                        encoder.kill()
        ctx.check_cancel()
        return [Output(file=output, kind="video", parents=sorted(scene.assets()), seed=None, params=req.model_dump())]
