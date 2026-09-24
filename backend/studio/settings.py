"""The one absolute data directory. Every path the backend and the tools touch derives from it."""

import os
from dataclasses import dataclass
from pathlib import Path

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


def load() -> Settings:
    raw = os.environ.get("STUDIO_DATA_DIR")
    data_dir = REPO_ROOT if raw is None else Path(raw)
    # A relative path would resolve against each process's own cwd, so the converter and the
    # Tauri-launched backend could land in different directories.
    if not data_dir.is_absolute():
        raise SystemExit(f"STUDIO_DATA_DIR must be an absolute path, got {raw!r}")
    return Settings(
        data_dir=data_dir,
        vae_tiling=os.environ.get("STUDIO_VAE_TILING") != "0",
        compile=os.environ.get("STUDIO_COMPILE") != "0",
    )
