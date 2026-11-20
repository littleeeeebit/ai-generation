"""Reshoot a reference video using its soundtrack and a frame-zero Panorama camera guide."""

import subprocess
from pathlib import Path

import imageio_ffmpeg
import numpy as np
import torch
from pydantic import Field, PrivateAttr, ValidationInfo, model_validator

from studio import storage
from studio.engine import h3, lora
from studio.engine.catalogue import ENTRIES
from studio.engine.wan import on_gpu
from studio.panorama import Model
from studio.pipelines.anima_base import artifact
from studio.pipelines.base import ArtifactRef, Output
from studio.pipelines.h3 import ref_size


class CrossViewRequest(Model):
    scene_id: str = Field(min_length=1, max_length=64)
    source: int = Field(gt=0)
    guide: int = Field(gt=0)
    prompt: str = Field(default="crossview", min_length=1, max_length=4096)
    width: int = Field(ge=32, le=2048, multiple_of=32)
    height: int = Field(ge=32, le=2048, multiple_of=32)
    frames: int = Field(ge=22, le=141)
    seed: int = Field(default=1234, ge=0, lt=2**32)
    _source: ArtifactRef = PrivateAttr()
    _guide: ArtifactRef = PrivateAttr()
    _adapter: Path = PrivateAttr()

    @model_validator(mode="after")
    def resolve(self, info: ValidationInfo):
        if self.source == self.guide:
            raise ValueError("Select the original clip and a separately rendered World guide")
        if self.frames % 17 != 5 or self.width * self.height > 524288:
            raise ValueError("CrossView requires 17n + 5 frames and a canvas of at most 524288 pixels")
        self._source = artifact(info, self.source, "video", "source")
        self._guide = artifact(info, self.guide, "video", "guide")
        entry = ENTRIES["h3-crossview-warp"]
        self._adapter = Path(info.context["models_dir"]) / entry.dir / entry.saved(entry.files[0])
        if not self._adapter.is_file():
            raise ValueError("Install the CrossView-Warp LoRA with tools/fetch_models.py h3-crossview-warp")
        return self


def read_clip(path, size, limit, check):
    stream = imageio_ffmpeg.read_frames(str(path), pix_fmt="rgb24", output_params=["-vf", f"scale={size[0]}:{size[1]}:flags=bicubic"])
    try:
        meta = next(stream)
        if abs(meta["fps"] - h3.FPS) > 0.001:
            raise ValueError("CrossView source and guide must run at 24 fps")
        w, h = size
        pixels = np.empty((limit, h, w, 3), dtype=np.uint8)
        count = 0
        for frame in stream:
            check()
            if count == limit:
                raise ValueError("The input clip exceeds the requested target duration")
            pixels[count] = np.frombuffer(frame, dtype=np.uint8).reshape(h, w, 3)
            count += 1
        if count < 22 or count % 17 != 5:
            raise ValueError(f"Input contains {count} frames. H3 video references need at least 22 frames and 17n + 5 frames")
        return pixels[:count], meta
    finally:
        stream.close()


def encode_clip(vae, frames, check):
    from diffusers.models.autoencoders.vae import DiagonalGaussianDistribution

    mean = torch.tensor(h3.PIXEL_MEAN, device="cuda").view(1, 3, 1, 1, 1)
    std = torch.tensor(h3.PIXEL_STD, device="cuda").view(1, 3, 1, 1, 1)
    chunk = vae.config.clip_length
    moments = []
    with torch.autocast("cuda", dtype=torch.float16):
        for start in range(0, len(frames), chunk):
            check()
            batch = frames[start:start + chunk]
            if len(batch) < chunk:
                batch = np.concatenate((batch, np.repeat(batch[-1:], chunk - len(batch), axis=0)))
            pixels = torch.from_numpy(batch).permute(3, 0, 1, 2)[None].to("cuda", torch.float32)
            pixels.div_(255).sub_(mean).div_(std)
            moments.append(vae._encode_clip(pixels).cpu())
    # The temporal encoder drops tokens only after concatenating every clip's posterior.
    stats = torch.cat(moments, dim=2)
    if vae.config.token_drop:
        stats = stats[:, :, :-vae.config.token_drop]
    latent = DiagonalGaussianDistribution(stats).sample(generator=torch.Generator().manual_seed(h3.ENCODE_SEED))
    shape = (1, -1, 1, 1, 1)
    return ((latent.half().float() - torch.tensor(vae.config.latents_mean).view(shape)) /
            torch.tensor(vae.config.latents_std).view(shape))


class PanoramaCrossView:
    name = "panorama.crossview"
    Request = CrossViewRequest

    @torch.no_grad()
    def run(self, req, ctx):
        from diffusers.modular_pipelines.minimax_h3.encoders import MiniMaxH3Ref2VATextEncoderStep
        from diffusers.modular_pipelines.minimax_h3.references import MiniMaxH3VideoReference

        size = (req.width, req.height)
        reference_size = ref_size(req._source.width, req._source.height, req.width * req.height)
        source, meta = read_clip(req._source.path, reference_size, req.frames, ctx.check_cancel)
        guide, _ = read_clip(req._guide.path, size, req.frames, ctx.check_cancel)
        if len(source) != len(guide):
            raise ValueError("Reference and camera guide must have the same number of input frames")
        models = ctx.engine.get(h3.H3)
        try:
            audio = None
            if meta.get("audio_codec"):
                cmd = [imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-i", str(req._source.path),
                       "-map", "0:a:0", "-t", str(len(source) / h3.FPS), "-ac", "2", "-ar", str(models.rate),
                       "-f", "f32le", "pipe:1"]
                pcm = subprocess.run(cmd, check=True, capture_output=True).stdout
                audio = torch.from_numpy(np.frombuffer(pcm, dtype="<f4").reshape(-1, 2).T.copy())
            reference = MiniMaxH3VideoReference(frames=source, fps=h3.FPS, audio=audio, sample_rate=models.rate)
            lora.h3_apply(models.transformer, models.studio_lora, [
                lora.H3Patch(models.folder / h3.TURBO, "turbo", 1.0),
                lora.H3Patch(req._adapter, "CrossView-Warp", 0.8),
            ])
            step = MiniMaxH3Ref2VATextEncoderStep()
            vision, images, videos, times = step._gather_vision_features(models.processor, [reference], h3.FPS)
            ids, tags = step._build_presentation(models.tokenizer, req.prompt, [reference], images, videos, times)
            embeds = h3.encode(models.folder, models.processor, ids, vision)
            ctx.check_cancel()
            ctx.progress(0.05)
            with on_gpu(models.vae.encoder), on_gpu(models.vae.quant_conv):
                visual = encode_clip(models.vae, source, ctx.check_cancel)
                ctx.check_cancel()
                ctx.progress(0.07)
                warp = encode_clip(models.vae, guide, ctx.check_cancel)
            soundtrack = None
            if audio is not None:
                with on_gpu(models.audio_vae):
                    z = models.audio_vae.encode(audio[:, None].cuda(), return_dict=False)[0].mode().float().cpu()
                config = models.audio_vae.config
                soundtrack = ((z.transpose(1, 2) - torch.tensor(config.latents_mean)) /
                              torch.tensor(config.latents_std)).reshape(-1, z.shape[1])
            ctx.progress(0.1)
            ctx.check_cancel()
            hooks = [block.register_forward_pre_hook(lambda *_: ctx.check_cancel())
                     for block in models.transformer.transformer_blocks]
            try:
                rows, audio_rows = h3.sample(models.transformer, embeds, tags, [warp, visual], None,
                    req.frames, size, 6, 8.0, 4.0, req.seed, lambda i, n: ctx.progress(0.1 + 0.75 * i / n),
                    reference=reference, soundtrack=soundtrack)
            finally:
                for hook in hooks:
                    hook.remove()
            video = h3.decode_video(models.vae, rows, req.frames, size, lambda *_: ctx.check_cancel())
            wave = h3.decode_audio(models.audio_vae, audio_rows, req.frames).numpy()
            ctx.check_cancel()
        finally:
            models.release()
        out = ctx.scratch / "crossview.mp4"
        storage.write_video(video, out, h3.FPS, wave, models.rate)
        ctx.check_cancel()
        params = {
            **req.model_dump(), "checkpoint": h3.CHECKPOINT, "adapter": req._adapter.name, "strength": 0.8,
            "turbo": h3.TURBO, "turbo_strength": 1.0, "source_frames": len(source), "source_audio": audio is not None,
            "fps": h3.FPS, "steps": 6, "video_shift": 8.0, "audio_shift": 4.0,
        }
        return [Output(file=out, kind="video", seed=req.seed, parents=[req.source, req.guide], params=params)]
