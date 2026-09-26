"""The one absolute data directory. Every path the backend and the tools touch derives from it."""

import os
from dataclasses import dataclass
from pathlib import Path

import dotenv

# backend/studio/settings.py -> repo root. Stable because `studio` is installed editable.
REPO_ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    # On by default: a full 1024x1024 decode peaks at 11 GiB and spills past a 10 GB card (17 s);
    # tiled it peaks at 7.1 GiB and takes 1.4 s. STUDIO_VAE_TILING=0 turns it off.
    vae_tiling: bool = True
    # torch.compile on the transformer: 0.46 s per forward vs 0.60 eager (1024x1024, sage).
    # Costs ~2 min on the very first call per shape, ~15 s once Inductor's disk cache is warm.
    # STUDIO_COMPILE=0 turns it off.
    compile: bool = True
    # SageAttention 2 on the transformer. Off (STUDIO_SAGE=0), attention is PyTorch SDPA, as in
    # ComfyUI on this machine: over six seeds the ComfyUI pair differs by 6.8 mean abs pixel on
    # SDPA and 10.3 on sage (phase 4, engine 2), at 1.10 vs 0.90 s/step (1024², compiled).
    sage: bool = True
    # Prompt expansion defaults, the phase 3 bake-off winners (2026-09-25). Gemini: character +
    # series 62.5 % vs 50 % for 3.1. Local: the highest character + series accuracy among the
    # uncensored builds at 100 % schema validity (1.6 M downloads). The local model is one of
    # llm.LOCAL_MODELS, all uncensored builds (user, 2026-09-25).
    gemini_model: str = "gemini-3.5-flash-lite"
    local_model: str = "hf.co/HauhauCS/Gemma-4-E4B-Uncensored-HauhauCS-Aggressive:Q4_K_M"
    local_llm_url: str = "http://127.0.0.1:11434"
    # temporary: in-place ComfyUI path until models move into <data_dir>/models (decision log)
    comfy_models_dir: Path = Path(r"C:\ComfyUI_windows_portable\ComfyUI\models")
    # System RAM the model registry may fill with resident groups (Anima ≈ 7 GiB, Wan ≈ 34 GiB);
    # it also never loads past what the machine has free. STUDIO_RAM_BUDGET_GB.
    ram_budget_gb: float = 52.0

    @property
    def models_dir(self) -> Path:
        return self.data_dir / "models"

    @property
    def loras_dir(self) -> Path:
        # To share ComfyUI's folder, make this a junction to it (mklink /J); no setting needed.
        return self.models_dir / "loras"

    @property
    def outputs_dir(self) -> Path:
        return self.data_dir / "outputs"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "studio.db"

    @property
    def tags_path(self) -> Path:
        # Built by tools/fetch_gelbooru_tags.py.
        return self.models_dir / "tags" / "gelbooru.csv"

    @property
    def lllite_inpaint_path(self) -> Path:
        return self.comfy_models_dir / "controlnet" / "anima-lllite-inpainting-v2.safetensors"

    # Both fetched by tools/fetch_models.py.
    @property
    def tagger_dir(self) -> Path:
        return self.models_dir / "wd-tagger"

    @property
    def sam_dir(self) -> Path:
        return self.models_dir / "sam2.1-hiera-large"

    # Phase 6, all fetched by tools/fetch_models.py.
    @property
    def control_weights(self) -> dict[str, Path]:
        """Control type -> its LLLite weight."""
        d = self.models_dir / "anima-lllite"
        return {
            "pose": d / "anima-lllite-pose-1.safetensors",
            "depth": d / "anima-lllite-depth-1.safetensors",
            "any": d / "anima-lllite-any-test-like-v2.safetensors",
        }

    @property
    def dwpose_dir(self) -> Path:
        return self.models_dir / "dwpose"

    @property
    def depth_dir(self) -> Path:
        return self.models_dir / "depth-anything-v2-large"

    @property
    def face_detector_path(self) -> Path:
        return self.models_dir / "adetailer" / "face_yolov9c.pt"

    # Phase 7. The code is fetched by tools/fetch_models.py (seedvr2-code); the weights are read
    # in place from ComfyUI's folder for now (decision log), never written there.
    @property
    def seedvr2_code_dir(self) -> Path:
        return self.data_dir / "vendor" / "seedvr2"

    @property
    def seedvr2_weights_dir(self) -> Path:
        return self.comfy_models_dir / "SEEDVR2"

    # Phase 8, Wan2.2 I2V: all read in place from ComfyUI's folders for now (temporary, decision
    # log). umT5's tokenizer is inside its own file.
    @property
    def wan_high_path(self) -> Path:
        return self.comfy_models_dir / "diffusion_models" / "DasiwaWAN22I2V14BLightspeed_boundbiteHighV10.safetensors"

    @property
    def wan_low_path(self) -> Path:
        return self.comfy_models_dir / "diffusion_models" / "DasiwaWAN22I2V14BLightspeed_boundbiteLowV10.safetensors"

    @property
    def umt5_path(self) -> Path:
        return self.comfy_models_dir / "text_encoders" / "umt5_xxl_fp8_e4m3fn_scaled.safetensors"

    @property
    def wan_vae_path(self) -> Path:
        return self.comfy_models_dir / "vae" / "Wan2.1_VAE.safetensors"

    # Phase 9, MiniMax H3: the checkpoint and turbo LoRA were put here by hand; the encoder, VAEs
    # and configs are fetched beside them by tools/fetch_models.py.
    @property
    def h3_dir(self) -> Path:
        return self.models_dir / "minimax-h3"


def load() -> Settings:
    # Keys live in <repo>/.env whatever the cwd; a variable already in the environment wins.
    dotenv.load_dotenv(REPO_ROOT / ".env", override=False)
    raw = os.environ.get("STUDIO_DATA_DIR") or None  # blank, as copied from .env.example
    data_dir = REPO_ROOT if raw is None else Path(raw)
    # A relative path would resolve against each process's own cwd, so the converter and the
    # Tauri-launched backend could land in different directories.
    if not data_dir.is_absolute():
        raise SystemExit(f"STUDIO_DATA_DIR must be an absolute path, got {raw!r}")
    return Settings(
        data_dir=data_dir,
        vae_tiling=os.environ.get("STUDIO_VAE_TILING") != "0",
        compile=os.environ.get("STUDIO_COMPILE") != "0",
        sage=os.environ.get("STUDIO_SAGE") != "0",
        gemini_model=os.environ.get("STUDIO_GEMINI_MODEL") or Settings.gemini_model,
        local_model=os.environ.get("STUDIO_LOCAL_MODEL") or Settings.local_model,
        local_llm_url=os.environ.get("STUDIO_LOCAL_LLM_URL") or Settings.local_llm_url,
        comfy_models_dir=Path(os.environ.get("STUDIO_COMFY_MODELS") or Settings.comfy_models_dir),
        ram_budget_gb=float(os.environ.get("STUDIO_RAM_BUDGET_GB") or Settings.ram_budget_gb),
    )
