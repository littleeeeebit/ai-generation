"""Every model the program uses: its files, where they are, whether they are there, what needs
them, and the command that fetches what is missing. The models screen (GET /models) reads it.

ENTRIES and CODE are tools/fetch_models.py's table (pinned revisions); the specs name their files
from it, so the screen's fetch command and the tool agree.
"""

from dataclasses import dataclass
from pathlib import Path

from studio.settings import LOCAL_MODELS, Settings


@dataclass(frozen=True)
class Entry:
    repo: str
    revision: str  # a commit, so the files never change under the backend
    files: tuple[str, ...]
    dir: str  # under <data_dir>/models; settings.py reads it from there


ENTRIES = {
    # Apache-2.0, ungated. transformers' Sam2Model layout (not the .pt checkpoint).
    "sam2.1-hiera-large": Entry(
        "facebook/sam2.1-hiera-large",
        "665f8e2ad61cf5f53d65644ff27c8ee525124610",
        ("config.json", "model.safetensors", "preprocessor_config.json", "processor_config.json"),
        "sam2.1-hiera-large",
    ),
    # Apache-2.0. timm's local-dir layout: config.json + model.safetensors, and the tag list.
    "wd-eva02-large-tagger-v3": Entry(
        "SmilingWolf/wd-eva02-large-tagger-v3",
        "b25b82a03f7282e41aa2f257a52c7583b710bd1c",
        ("config.json", "model.safetensors", "selected_tags.csv"),
        "wd-tagger",
    ),
    # Phase 6. Control LLLites: circlestone-labs non-commercial licence (personal use). All three
    # are 28-block weights, placed on 2.9B through the block map.
    "lllite-pose": Entry(
        "kohya-ss/Anima-LLLite",
        "36ba7f2f498a1ca63cc77fc7a1298652f72d4524",
        ("anima-lllite-pose-1.safetensors",),
        "anima-lllite",
    ),
    "lllite-depth": Entry(
        "kohya-ss/Anima-LLLite",
        "36ba7f2f498a1ca63cc77fc7a1298652f72d4524",
        ("anima-lllite-depth-1.safetensors",),
        "anima-lllite",
    ),
    "lllite-any": Entry(
        "kohya-ss/Anima-LLLite",
        "36ba7f2f498a1ca63cc77fc7a1298652f72d4524",
        ("anima-lllite-any-test-like-v2.safetensors",),
        "anima-lllite",
    ),
    # Apache-2.0. YOLOX-L person boxes and the 133-keypoint whole-body model, run by onnxruntime.
    "dwpose": Entry(
        "yzd-v/DWPose",
        "1a7144101628d69ee7a3768d1ee3a094070dc388",
        ("yolox_l.onnx", "dw-ll_ucoco_384.onnx"),
        "dwpose",
    ),
    # CC-BY-NC-4.0 (personal use). transformers' depth_anything layout.
    "depth-anything-v2": Entry(
        "depth-anything/Depth-Anything-V2-Large-hf",
        "7581137eff8d4e94f6e796d3baea0e9fa79b22d2",
        ("config.json", "model.safetensors", "preprocessor_config.json"),
        "depth-anything-v2-large",
    ),
    # Apache-2.0. A pickle: pinned by revision, and loaded only from this fetched path.
    "face-yolo": Entry(
        "Bingsu/adetailer",
        "53cc19de382014514d9d4038601d261a7faa9b7b",
        ("face_yolov9c.pt",),
        "adetailer",
    ),
    # Phase 9, MiniMax H3 (MiniMax H3 Community License). The checkpoint and turbo LoRA were put in
    # minimax-h3/ by hand; these add the rest beside them, each in its repository's own subfolder.
    # Qwen3-VL-32B cut at layer 50 (what H3 reads), INT8 ConvRot: 25.3 GiB, streamed per job.
    "h3-encoder-int8": Entry(
        "Comfy-Org/MiniMax-H3",
        "bf92c4091e333e69b8ca1998e0a669f15cb0832b",
        ("text_encoders/qwen3vl_32b_minimax_h3_int8_convrot.safetensors",),
        "minimax-h3",
    ),
    # diffusers layout, fp32 on disk (9.7 GiB), loaded as bf16.
    "h3-vae": Entry(
        "MiniMaxAI/MiniMax-H3",
        "42ed227ee7df40d41602854ae760620d6eb651fe",
        (
            "vae/config.json",
            "vae/diffusion_pytorch_model.safetensors.index.json",
            *(f"vae/diffusion_pytorch_model-0000{i}-of-00003.safetensors" for i in (1, 2, 3)),
        ),
        "minimax-h3",
    ),
    "h3-audio-vae": Entry(
        "MiniMaxAI/MiniMax-H3",
        "42ed227ee7df40d41602854ae760620d6eb651fe",
        ("audio_vae/config.json", "audio_vae/diffusion_pytorch_model.safetensors"),
        "minimax-h3",
    ),
    # Configs for the transformer and the encoder, the schedulers, and the tokenizer and processor.
    "h3-configs": Entry(
        "MiniMaxAI/MiniMax-H3",
        "42ed227ee7df40d41602854ae760620d6eb651fe",
        (
            "modular_model_index.json",
            "transformer/config.json",
            "text_encoder/config.json",
            "scheduler/scheduler_config.json",
            "audio_scheduler/scheduler_config.json",
            *(f"tokenizer/{f}" for f in ("merges.txt", "tokenizer.json", "tokenizer_config.json", "vocab.json")),
            *(
                f"processor/{f}"
                for f in (
                    "chat_template.json", "merges.txt", "preprocessor_config.json", "tokenizer.json",
                    "tokenizer_config.json", "video_preprocessor_config.json", "vocab.json",
                )
            ),
        ),
        "minimax-h3",
    ),
}


@dataclass(frozen=True)
class Code:
    repo: str  # on GitHub
    commit: str
    dir: str  # under <data_dir>/vendor; settings.py reads it from there


CODE = {
    # Apache-2.0. SeedVR2's standalone CLI, run as a subprocess (phase 7). v2.5.24 has no tag
    # upstream; this is the commit that set version = "2.5.24" (2025-12-24).
    "seedvr2-code": Code(
        "numz/ComfyUI-SeedVR2_VideoUpscaler",
        "baec4b634f9b81d74e881f8172e7b25399741e12",
        "seedvr2",
    ),
}
STAMP = ".commit"  # written last: a folder without it is an unfinished unpack

ANIMA_PIPES = ("t2i.anima", "i2i.anima", "inpaint.anima", "detail.face", "t2v.anima_wan", "t2v.anima_h3", "comic.render")
WAN_PIPES = ("i2v.wan22", "t2v.anima_wan")
H3_PIPES = ("i2va.h3", "fl2va.h3", "t2va.h3", "ref2va.h3", "t2v.anima_h3")
FAMILIES = ("image", "control", "video", "upscale", "llm")
TAGGER = "wd-tagger"  # the registry's name for the tagger, a small model


@dataclass(frozen=True)
class Spec:
    name: str
    title: str
    family: str  # one of FAMILIES
    # A folder counts as present when it holds any file; its size is what it holds.
    files: tuple[Path, ...]
    pipelines: tuple[str, ...]  # the pipelines that cannot run without it
    fetch: str | None = None  # the command that gets it; None: put there by hand
    resident: str | None = None  # the model registry's name for it (residency, unload)


def specs(s: Settings) -> list[Spec]:
    from studio.comic import scoring
    from studio.engine import h3, preprocess, wan
    from studio.engine.registry import ANIMA, ANIMA_FOLDER, BLOCK_MAP
    from studio.pipelines.upscale_seedvr2 import DIT, VAE

    m = s.models_dir

    def fetched(name: str, title: str, family: str, pipelines=(), resident=None) -> Spec:
        e = ENTRIES[name]
        files = tuple(m / e.dir / f for f in e.files)
        return Spec(name, title, family, files, pipelines, f"python tools/fetch_models.py {name}", resident)

    anima = m / ANIMA_FOLDER
    convert = "python tools/convert_anima29b.py"
    return [
        Spec("anima-2.9b", "Anima 2.9B, converted", "image",
             (anima / "modular_model_index.json", anima / BLOCK_MAP,
              *(anima / d for d in ("transformer", "text_conditioner", "text_encoder", "vae", "tokenizer",
                                    "t5_tokenizer", "scheduler"))),
             ANIMA_PIPES, convert, ANIMA),
        # Read only by the converter, for the block map.
        Spec("anima-base", "Anima base, for the block map", "image", (m / "anima-base-diffusers",), (), convert),
        fetched("face-yolo", "Face detector (YOLOv9c)", "image", ("detail.face",)),
        fetched("wd-eva02-large-tagger-v3", "WD tagger (EVA02 large v3)", "image", ("tags.backfill",), TAGGER),
        Spec("lllite-inpainting", "LLLite inpainting", "control", (s.lllite_inpaint_path,), ("inpaint.anima", "detail.face")),
        fetched("lllite-pose", "LLLite pose control", "control"),
        fetched("lllite-depth", "LLLite depth control", "control"),
        fetched("lllite-any", "LLLite lines and sketch control", "control"),
        fetched("dwpose", "DWPose, pose extraction", "control"),
        # Apache-2.0. The pose extractor comic phase 15 selected; openmmlab zips, not a Hub repo.
        Spec("rtmw", "RTMW, anime pose extraction", "control", tuple(s.rtmw_dir / f for f in preprocess.Rtmw.FILES),
             (), "python tools/fetch_pose_candidates.py rtmw"),
        fetched("depth-anything-v2", "Depth Anything V2, depth extraction", "control"),
        fetched("sam2.1-hiera-large", "SAM 2.1, click to mask", "control", ("sam.mask",)),
        Spec("wan22-i2v", "Wan2.2 I2V experts, umT5 and VAE", "video",
             (s.wan_high_path, s.wan_low_path, s.umt5_path, s.wan_vae_path), WAN_PIPES, None, wan.WAN),
        Spec("minimax-h3", "MiniMax H3 transformer and turbo LoRA", "video",
             (s.h3_dir / h3.CHECKPOINT, s.h3_dir / h3.TURBO), H3_PIPES, None, h3.H3),
        fetched("h3-encoder-int8", "H3 text encoder (Qwen3-VL, INT8)", "video", H3_PIPES),
        fetched("h3-vae", "H3 video VAE", "video", H3_PIPES),
        fetched("h3-audio-vae", "H3 audio VAE", "video", H3_PIPES),
        fetched("h3-configs", "H3 configs, tokenizer and processor", "video", H3_PIPES),
        Spec("seedvr2", "SeedVR2 3B weights", "upscale",
             (s.seedvr2_weights_dir / DIT, s.seedvr2_weights_dir / VAE), ("upscale.seedvr2",)),
        Spec("seedvr2-code", "SeedVR2 CLI code", "upscale", (s.seedvr2_code_dir / STAMP,), ("upscale.seedvr2",),
             "python tools/fetch_models.py seedvr2-code"),
        Spec("gelbooru-tags", "Gelbooru tag dictionary", "llm", (s.tags_path,), (), "python tools/fetch_gelbooru_tags.py"),
        # AGPL-3.0. Comic phase 13: scores more than one candidate per panel; one needs nothing.
        Spec("cafe-aesthetic", "Comic candidate scorer (cafe_aesthetic, provisional)", "image",
             tuple(scoring.model_dir(s) / f for f in (scoring.WEIGHTS, scoring.MANIFEST)), (), scoring.FETCH),
    ]


def _size(p: Path) -> int | None:
    """Bytes on disk; None when missing (an empty folder is missing)."""
    if p.is_file():
        return p.stat().st_size
    if p.is_dir():
        sizes = [f.stat().st_size for f in p.rglob("*") if f.is_file()]
        return sum(sizes) if sizes else None
    return None


def report(s: Settings, residency: dict[str, str], installed: list[str] | None) -> list[dict]:
    """GET /models. `residency`: ModelRegistry.status(). `installed`: the local LLMs Ollama has,
    None when it is not reachable."""
    out = []
    for spec in specs(s):
        files = []
        for p in spec.files:
            size = _size(p)
            in_place = p.is_relative_to(s.comfy_models_dir)
            files.append({"path": str(p), "present": size is not None, "size": size or 0, "in_place": in_place})
        present = all(f["present"] for f in files)
        out.append({
            "name": spec.name, "title": spec.title, "family": spec.family, "pipelines": list(spec.pipelines),
            "files": files, "present": present, "size": sum(f["size"] for f in files),
            "location": "comfyui" if any(f["in_place"] for f in files) else "data",
            "residency": residency.get(spec.resident) if spec.resident else None,
            "resident": spec.resident,
            "fetch": None if present else spec.fetch,
        })
    for tag in LOCAL_MODELS:  # in Ollama's own store; it loads and unloads them per call
        present = installed is not None and tag in installed
        out.append({
            "name": tag, "title": tag.split("/")[-1], "family": "llm", "pipelines": [], "files": [],
            "present": present, "size": 0, "location": "ollama", "residency": None, "resident": None,
            "fetch": None if present else f"ollama pull {tag}",
        })
    return out
