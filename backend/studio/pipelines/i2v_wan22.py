"""i2v.wan22: an image to a clip on Wan2.2 I2V A14B, the DaSiWa Lightspeed High + Low experts.

The high-noise expert samples while the timestep is at or above `boundary` · 1000, the low-noise
one after it (diffusers' boundary_ratio). Defaults are the model author's: 4 steps, CFG 1, euler
with linear_quadratic, shift 5, 81 frames at 16 fps. Conditioning is diffusers' (and ComfyUI's
WanImageToVideo): the first frame, grey frames, and optionally the last frame, VAE-encoded, with a
4-channel mask of which frames are given.

Two fixes for the slow, floating motion of distilled Wan: `motion_amplitude` on the conditioning
latents (the idea of PainterI2V, re-implemented from its arithmetic), and `hold`, the frame hold
of video.retime run on the finished clip.
"""

import math
import secrets
from collections.abc import Iterator
from pathlib import Path
from typing import Literal

from PIL import Image, ImageOps
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PrivateAttr,
    ValidationInfo,
    field_validator,
    model_validator,
)

from studio import storage
from studio.engine import lora
from studio.engine import tagger as tagger_mod
from studio.engine.llm import Expander, ExpandError, has_hangul
from studio.engine.sampling import SAMPLERS, SCHEDULERS, KSampler
from studio.engine.wan import WAN, on_gpu
from studio.pipelines import anima_base as base
from studio.pipelines import video_retime
from studio.pipelines.base import ArtifactRef, Cancelled, Output, RunContext

# Wan2.2's own sample_neg_prompt (Wan-AI/Wan2.2 wan/configs/shared_config.py). No effect at CFG 1.
NEGATIVE = (
    "色调艳丽，过曝，静态，细节模糊不清，字幕，风格，作品，画作，画面，静止，整体发灰，最差质量，低质量，"
    "JPEG压缩残留，丑陋的，残缺的，多余的手指，画得不好的手部，画得不好的脸部，畸形的，毁容的，形态畸形的肢体，"
    "手指融合，静止不动的画面，杂乱的背景，三条腿，背景人很多，倒着走"
)
MIN_SIDE, MAX_SIDE = 128, 2048
TIME_STRIDE = 4  # the VAE's temporal compression
AMPLITUDE_CLAMP = 6.0  # PainterI2V's clamp on the scaled latents
# Share of the job's progress per stage; sampling is split evenly over the steps.
SPANS = {"encode": (0.0, 0.05), "sample": (0.05, 0.85), "decode": (0.85, 0.97), "hold": (0.97, 1.0)}


class WanLoraRef(BaseModel):
    """One chip: a pair (x_high + x_low) or a single file. `name` is any file of it; a file meant
    for one expert applies there only, and the other strength is ignored."""

    model_config = ConfigDict(extra="forbid")

    name: str
    strength_high: float = Field(1.0, ge=-4.0, le=4.0, title="High")
    strength_low: float = Field(1.0, ge=-4.0, le=4.0, title="Low")
    _files: dict[str, Path] = PrivateAttr()  # expert -> file

    @model_validator(mode="after")
    def _resolve(self, info: ValidationInfo):
        loras_dir = (info.context or {}).get("loras_dir")
        if loras_dir is None:
            raise ValueError("LoRAs cannot be validated without loras_dir in the context")
        path = lora.resolve(loras_dir, self.name)
        found = lora.inspect(path, self.name)
        if not found.selectable:
            raise ValueError(f"LoRA {self.name!r}: {found.reason}")
        if found.family != "wan":
            raise ValueError(f"LoRA {self.name!r} is a {found.family.capitalize()} LoRA, not a Wan one")
        if found.expert is None:
            self._files = {"high": path, "low": path}
            return self
        self._files = {found.expert: path}
        other = "low" if found.expert == "high" else "high"
        folder = self.name.rpartition("/")[0]
        for sibling in sorted(path.parent.glob("*.safetensors")):
            rel = f"{folder}/{sibling.name}" if folder else sibling.name
            if lora.expert_of(rel) == (other, found.pair):
                partner = lora.inspect(sibling, rel)
                if partner.selectable and partner.family == "wan":
                    self._files[other] = sibling
                break
        return self


class VideoOrigin(BaseModel):
    """What an LLM-written motion prompt came from. Written by the pipeline; ignored on input."""

    idea: str
    idea_en: str | None = None
    provider: str
    model: str
    locked: str = ""  # the request's own prompt, put before what the LLM wrote


class I2VRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: int = Field(title="First frame")
    last: int | None = Field(None, title="Last frame")
    # Motion and camera in natural language. Blank only with expand; with both, the typed text
    # comes first.
    prompt: str = ""
    negative_prompt: str = NEGATIVE
    megapixels: float = Field(0.4, ge=0.2, le=0.83, title="Megapixels")  # 10⁶ px: 0.4 ≈ 848×480
    frames: int = Field(81, ge=17, le=161, title="Frames")
    fps: int = Field(16, ge=8, le=30, title="FPS")
    steps: int = Field(4, ge=1, le=40)
    cfg: float = Field(1.0, ge=1.0, le=10.0, title="CFG")  # the low-noise expert
    # The high-noise expert: above 1 gives motion more room, at twice the cost of those steps.
    # 2.0 by the user's A/B (2026-09-26): a more decisive move for ~1.6× the time of a clip.
    cfg_high: float = Field(2.0, ge=1.0, le=10.0, title="CFG high")
    sampler: Literal[SAMPLERS] = "euler"
    scheduler: Literal[SCHEDULERS] = "linear_quadratic"
    shift: float = Field(5.0, ge=1.0, le=20.0)
    boundary: float = Field(0.9, ge=0.0, le=1.0, title="Boundary")  # the I2V-A14B config value
    motion_amplitude: float = Field(1.15, ge=1.0, le=2.0, title="Motion amplitude")  # 1.0: off
    loras: list[WanLoraRef] = Field([], max_length=4, title="LoRAs")
    hold: Literal["none", "twos", "threes", "auto"] = Field("none", title="Hold")
    expand: base.Expand | None = None
    origin: VideoOrigin | None = None
    seed: int = Field(default_factory=lambda: secrets.randbelow(2**32), ge=0, lt=2**32)
    _source: ArtifactRef = PrivateAttr()
    _last: ArtifactRef | None = PrivateAttr(None)

    @field_validator("frames")
    @classmethod
    def _four_n_plus_one(cls, v: int) -> int:
        if v % TIME_STRIDE != 1:
            raise ValueError("frames must be 4n + 1 (17, 21, …, 81, …, 161)")
        return v

    @model_validator(mode="after")
    def _inputs(self, info: ValidationInfo):
        if not self.prompt.strip() and self.expand is None:
            raise ValueError("prompt must not be blank unless expand is set")
        self._source = base.artifact(info, self.source, "image", "source")
        w, h = self._source.width, self._source.height
        if max(w, h) > min(w, h) * MAX_SIDE / MIN_SIDE:
            raise ValueError(f"the first frame is {w}×{h}; a clip keeps its ratio, at most {MAX_SIDE // MIN_SIDE}:1")
        if self.last is not None:
            self._last = base.artifact(info, self.last, "image", "last")
        return self

    def size(self) -> tuple[int, int]:
        """The source's ratio at `megapixels`, sides rounded to 16. One scale for both sides, bent
        only as far as the side bounds need, so the ratio holds (the validator refuses what no
        scale fits)."""
        w, h = self._source.width, self._source.height
        k = math.sqrt(self.megapixels * 1e6 / (w * h))
        k = min(max(k, MIN_SIDE / min(w, h)), MAX_SIDE / max(w, h))
        return tuple(base.round16(s * k) for s in (w, h))


# --- the steps, each testable without the models -------------------------------------------------


def amplify(cond, amplitude: float, has_last: bool):
    """PainterI2V's motion amplitude, in place on the conditioning (1, 4 + 16, T, h, w): each
    later frame's latent difference to the first is scaled about its own mean over (C, H, W), so
    the mean change is kept and the spread grows. The given frames (first, and last) stay."""
    if amplitude == 1.0:
        return cond
    lat = cond[:, 4:]
    end = lat.shape[2] - (1 if has_last else 0)
    first, later = lat[:, :, :1], lat[:, :, 1:end]
    diff = later - first
    mean = diff.mean(dim=(1, 3, 4), keepdim=True)
    lat[:, :, 1:end] = (first + (diff - mean) * amplitude + mean).clamp(-AMPLITUDE_CLAMP, AMPLITUDE_CLAMP)
    return cond


def mask(frames: int, h: int, w: int, has_last: bool):
    """diffusers' mask_lat_size: 1 for a given frame, the first repeated over the VAE's temporal
    stride, folded to (1, 4, T, h, w)."""
    import torch

    m = torch.zeros(1, 1, frames, h, w)
    m[:, :, 0] = 1
    if has_last:
        m[:, :, -1] = 1
    m = torch.cat([m[:, :, :1].repeat_interleave(TIME_STRIDE, dim=2), m[:, :, 1:]], dim=2)
    return m.view(1, -1, TIME_STRIDE, h, w).transpose(1, 2)


def denoise(high, low, ks: KSampler, x, cond, pos, neg, steps: int, boundary: float, cfg: float, cfg_high: float):
    """The sampling loop over both experts. An expert is called as
    expert(hidden_states=, timestep=, encoder_hidden_states=, return_dict=False)[0]."""
    import torch

    ks.set_timesteps(steps, device=x.device)
    for t in ks.timesteps:
        expert, scale = (high, cfg_high) if float(t) >= boundary * 1000 else (low, cfg)
        inp = torch.cat([x, cond], dim=1).to(torch.bfloat16)
        ts = t.reshape(1)
        with torch.no_grad():
            v = expert(hidden_states=inp, timestep=ts, encoder_hidden_states=pos, return_dict=False)[0]
            if scale > 1.0:
                u = expert(hidden_states=inp, timestep=ts, encoder_hidden_states=neg, return_dict=False)[0]
                v = u + scale * (v - u)
        x = ks.step(v, t, x)[0]
    return x


def write_mp4(frames, path: Path, fps: int) -> None:
    """(F, H, W, 3) uint8 frames as the house H.264 (yuv420p, CRF 16)."""
    import imageio_ffmpeg

    _, h, w, _ = frames.shape
    writer = imageio_ffmpeg.write_frames(
        str(path), (w, h), fps=fps, codec="libx264", pix_fmt_out="yuv420p", macro_block_size=1,
        output_params=["-crf", "16", "-preset", "medium"], ffmpeg_log_level="error",
    )  # fmt: skip
    writer.send(None)
    try:
        for frame in frames:
            writer.send(frame.tobytes())
    finally:
        writer.close()


def _stored_prompt(path: Path) -> str | None:
    """The prompt an image of ours was made from; an upload has none."""
    try:
        prompt = storage.read_meta(path)["request"].get("prompt")
    except (KeyError, ValueError, OSError, AttributeError):
        return None
    return prompt if isinstance(prompt, str) and prompt.strip() else None


class I2VWan22:
    name = "i2v.wan22"
    Request = I2VRequest

    def __init__(self, expander: Expander | None = None, tagger: tagger_mod.Tagger | None = None):
        self.expander, self.tagger = expander, tagger

    def motion_prompt(self, req: I2VRequest, ctx: RunContext, first: Image.Image) -> tuple[str, VideoOrigin | None]:
        """The prompt that runs, and its origin. Runs before Wan is fetched: a local model gets
        the GPU while the video models wait in system RAM."""
        e = req.expand
        if e is None:
            return req.prompt, req.origin
        if self.expander is None:
            raise ExpandError("prompt expansion is not configured in this server")
        model = e.model or self.expander.default_model(e.provider)
        local = e.provider == "local"
        idea_en = self.expander.translate(e.idea) if local and has_hangul(e.idea) else None
        tags = None
        if self.tagger is not None and self.tagger.available:
            tags = tagger_mod.to_prompt(self.tagger.tag(first))
        if local:
            ctx.engine.offload()
        written = self.expander.video_prompt(
            "wan", _stored_prompt(req._source.path), tags, idea_en or e.idea, e.provider, model
        )
        ctx.check_cancel()
        locked = req.prompt.strip()
        origin = VideoOrigin(idea=e.idea, idea_en=idea_en, provider=e.provider, model=model, locked=locked)
        return f"{locked} {written}".strip(), origin

    def run(self, req: I2VRequest, ctx: RunContext) -> Iterator[Output]:
        """Yields the raw clip before holding it, so the queue saves it first: a hold that fails
        or is cancelled leaves the clip in the gallery."""
        size = req.size()
        first = _image(req._source, req.source, size)
        last = None if req._last is None else _image(req._last, req.last, size)
        prompt, origin = self.motion_prompt(req, ctx, first)

        models = ctx.engine.get(WAN)
        try:
            frames = self._sample(req, ctx, models, prompt, first, last, size)
        finally:
            models.release()  # done, failed or cancelled: no RAM stays pinned until the next clip

        raw = ctx.scratch / "i2v.mp4"
        write_mp4(frames, raw, req.fps)
        params = req.model_copy(update={"prompt": prompt, "expand": None, "origin": origin, "hold": "none"}).model_dump()
        parents = [req.source] + ([req.last] if req.last is not None else [])
        yield Output(file=raw, kind="video", seed=req.seed, params=params, parents=parents)
        if req.hold != "none":
            held = ctx.scratch / "held.mp4"
            video_retime.retime(raw, held, req.hold, 24, None, ctx, SPANS["hold"])
            yield Output(file=held, kind="video", seed=req.seed, params={**params, "hold": req.hold}, derived_from=0)

    def _sample(self, req: I2VRequest, ctx: RunContext, models, prompt: str, first, last, size):
        """LoRAs on both experts, the conditioning, the two-expert denoise and the decode: the
        clip's frames as uint8 (T, H, W, 3)."""
        import torch

        for expert, name in ((models.high, "high"), (models.low, "low")):
            patches = []
            for ref in req.loras:
                if name in ref._files:
                    if not ref._files[name].is_file():
                        raise lora.LoraError(f"LoRA {ref.name!r} was removed after the job was queued")
                    strength = ref.strength_high if name == "high" else ref.strength_low
                    patches.append(lora.WanPatch(ref._files[name], ref.name, strength))
            lora.wan_apply(expert, patches)

        progress = _spans(ctx)
        pos = models.encode_text(prompt)
        neg = models.encode_text(req.negative_prompt) if max(req.cfg, req.cfg_high) > 1.0 else None
        cond = amplify(_condition(models.vae, first, last, req.frames, size), req.motion_amplitude, last is not None)
        progress("encode", 1.0)
        ctx.check_cancel()

        def on_step(i: int, n: int) -> None:
            progress("sample", i / n)
            ctx.check_cancel()

        ks = KSampler(req.sampler, req.scheduler, req.shift, torch.Generator("cpu").manual_seed(req.seed), on_step)
        noise = base.noise(req.seed, cond[:, 4:]).to("cuda")
        x = ks.start(torch.zeros_like(noise), noise, req.steps)
        x = denoise(models.high, models.low, ks, x, cond.to("cuda"), pos, neg, req.steps, req.boundary, req.cfg, req.cfg_high)
        return _decode(models.vae, x, lambda p: progress("decode", p), ctx)


def _image(ref: ArtifactRef, id: int, size: tuple[int, int]) -> Image.Image:
    """An image at `size`, cropped to its ratio first (a last frame of another shape)."""
    if not ref.path.is_file():
        raise FileNotFoundError(f"image #{id} was removed after the job was queued")
    with Image.open(ref.path) as im:
        return ImageOps.fit(im.convert("RGB"), size, Image.Resampling.LANCZOS)


def _spans(ctx: RunContext):
    def progress(stage: str, p: float) -> None:
        lo, hi = SPANS[stage]
        ctx.progress(lo + (hi - lo) * p)

    return progress


def _condition(vae, first: Image.Image, last: Image.Image | None, frames: int, size: tuple[int, int]):
    """(1, 4 + 16, T, h, w) float32 on the CPU: the mask, then the normalised latents of the first
    frame, grey (0 in [-1, 1]) frames and the last frame; as diffusers' prepare_latents."""
    import torch

    w, h = size
    video = torch.zeros(1, 3, frames, h, w)
    video[:, :, 0] = base.to_tensor(first)[0] * 2 - 1
    if last is not None:
        video[:, :, -1] = base.to_tensor(last)[0] * 2 - 1
    with torch.no_grad(), on_gpu(vae):
        lat = vae.encode(video.to("cuda", vae.dtype)).latent_dist.mode().float().cpu()
    mean, std = _latent_stats(vae)
    lat = (lat - mean) / std
    return torch.cat([mask(frames, h // 8, w // 8, last is not None), lat], dim=1)


def _latent_stats(vae):
    import torch

    shape = (1, vae.config.z_dim, 1, 1, 1)
    return torch.tensor(vae.config.latents_mean).view(shape), torch.tensor(vae.config.latents_std).view(shape)


def _decode(vae, x, progress, ctx: RunContext):
    """Latents to (F, H, W, 3) uint8 frames, tiled. The decoder is called once per tile and
    latent frame; that call is the progress and cancel hook."""
    import torch

    mean, std = _latent_stats(vae)
    z = (x.float().cpu() * std + mean).to(vae.dtype)
    T, h, w = z.shape[2:]
    if vae.use_tiling:
        stride_h = vae.tile_sample_stride_height // 8
        stride_w = vae.tile_sample_stride_width // 8
        tiles = math.ceil(h / stride_h) * math.ceil(w / stride_w)
    else:
        tiles = 1
    calls = [0]

    def hook(module, args, kwargs):
        calls[0] += 1
        progress(min(calls[0] / (tiles * T), 1.0))
        if ctx.cancel.is_set():
            raise Cancelled

    handle = vae.decoder.register_forward_pre_hook(hook, with_kwargs=True)
    try:
        with torch.no_grad(), on_gpu(vae):
            video = vae.decode(z.to("cuda")).sample
            frames = ((video[0].float().clamp(-1, 1) + 1) * 127.5).round().to(torch.uint8)
            return frames.permute(1, 2, 3, 0).cpu().numpy()
    finally:
        handle.remove()
