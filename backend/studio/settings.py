"""The one absolute data directory. Every path the backend and the tools touch derives from it.

Every variable the program reads is in KNOWN; the settings screen edits them in the env file
(`Settings.env_path`: STUDIO_ENV_FILE from the real environment, else <repo>/.env) through
write_env, and a change applies when the backend restarts.
"""

import io
import os
import re
import tempfile
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import dotenv

# backend/studio/settings.py -> repo root. Stable because `studio` is installed editable.
REPO_ROOT = Path(__file__).resolve().parents[2]


# The allowed values of STUDIO_GEMINI_MODEL and STUDIO_LOCAL_MODEL, and DeepSeek's one model (on
# its own API, chosen by the user 2026-10-28); engine/llm.py and requests take them from here. Local: uncensored builds only, picked by the phase 3 bake-off (user,
# 2026-09-25); Ollama tags, `ollama pull` each one.
GEMINI_MODELS = ("gemini-3.5-flash-lite", "gemini-3.1-flash-lite")
LOCAL_MODELS = (
    "hf.co/HauhauCS/Gemma-4-E4B-Uncensored-HauhauCS-Aggressive:Q4_K_M",
    "hf.co/HauhauCS/Qwen3.5-9B-Uncensored-HauhauCS-Aggressive:Q4_K_M",
    "hf.co/llmfan46/Qwen3.5-9B-ultra-uncensored-heretic-GGUF:Q4_K_M",
)
# What one Gemini call may hold, in tokens: its context and, within it, its answer (the
# flash-lite models' published limits). A panel script checks its worst case against these.
GEMINI_CONTEXT = 1_048_576
GEMINI_OUTPUT = 65_536
DEEPSEEK_MODELS = ("deepseek-flash",)
# deepseek-flash, from api-docs.deepseek.com (Models & Pricing, read 2026-10-28): context "1M",
# read as the smaller 10^6; output 384K, which the API states as max_tokens in [1, 393216].
DEEPSEEK_CONTEXT = 1_000_000
DEEPSEEK_OUTPUT = 393_216
# Who may write: the hosted providers send the text out, local stays on this PC.
Provider = Literal["gemini", "deepseek", "local"]
MODELS = {"gemini": GEMINI_MODELS, "deepseek": DEEPSEEK_MODELS, "local": LOCAL_MODELS}
HOSTED_LIMITS = {"gemini": (GEMINI_CONTEXT, GEMINI_OUTPUT), "deepseek": (DEEPSEEK_CONTEXT, DEEPSEEK_OUTPUT)}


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
    # The step cache on Anima's text-to-image sampling (engine.step_cache, MagCache, speed plan 1):
    # steps are skipped while their accumulated calibrated error stays under this. 0 is off.
    # 0.06 passed the plan's quality gate: 0.971 -> 0.573 s/step, tag adherence -1.6 points, no
    # artefact. STUDIO_STEP_CACHE.
    step_cache: float = 0.06
    # Anima's block linears as INT8 ConvRot through comfy-kitchen, from the file
    # tools/quantize_anima.py writes; LoRAs on them run as runtime terms (speed plan 3):
    # 0.371 -> 0.202 s/step at 1024², peak 8.27 -> 6.08 GiB. On by user choice although a LoRA at
    # strength 1 drifts 7.44 mean abs pixel from bf16 (phase-4 bar 6.7; bf16 against itself 6.21).
    # STUDIO_ANIMA_INT8.
    anima_int8: bool = True
    # Prompt expansion defaults, the phase 3 bake-off winners (2026-09-25). Gemini: character +
    # series 62.5 % vs 50 % for 3.1. Local: the highest character + series accuracy among the
    # uncensored builds at 100 % schema validity (1.6 M downloads). The local model is one of
    # LOCAL_MODELS, all uncensored builds (user, 2026-09-25).
    gemini_model: str = "gemini-3.5-flash-lite"
    local_model: str = "hf.co/HauhauCS/Gemma-4-E4B-Uncensored-HauhauCS-Aggressive:Q4_K_M"
    local_llm_url: str = "http://127.0.0.1:11434"
    # The hosted provider that translates a Korean idea for the local model.
    translate_provider: str = "gemini"
    # The context (prompt and answer, in tokens) a panel script call asks Ollama for. Measured
    # 2026-09-27 at 32768 with a 1.1 GiB desktop: Gemma-4-E4B 6.05 GiB, Qwen3.5-9B 8.49 GiB of 10.
    local_context: int = 32768
    # The loopback port of the local Mica helper (comic phase 12), started only while it answers.
    mica_port: int = 8010
    # System RAM the model registry may fill with resident groups (Anima ≈ 7 GiB, Wan ≈ 34 GiB);
    # it also never loads past what the machine has free. STUDIO_RAM_BUDGET_GB.
    ram_budget_gb: float = 52.0
    # The env file load() read and write_env writes. Looked up at construction, so a test's
    # REPO_ROOT stands in for the repository's.
    env_path: Path = field(default_factory=lambda: REPO_ROOT / ".env")
    # KNOWN names set in the real environment when load() ran: they win over the env file.
    from_environment: frozenset[str] = frozenset()

    # Every model is under models_dir, one folder per kind (diffusion_models, vae, text_encoders,
    # controlnet, loras, upscale, llm, pose, depth, segmentation, detection, taggers, scorers). A
    # bundle a loader reads as one folder (a diffusers layout, SeedVR2's DiT and VAE) stays whole
    # under its main kind. tools/fetch_models.py puts each file where these read it.
    @property
    def models_dir(self) -> Path:
        return self.data_dir / "models"

    @property
    def loras_dir(self) -> Path:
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
        return self.models_dir / "taggers" / "gelbooru.csv"

    # The rest are fetched by tools/fetch_models.py unless noted.
    @property
    def lllite_inpaint_path(self) -> Path:
        return self.models_dir / "controlnet" / "anima-lllite-inpainting-v2.safetensors"

    @property
    def tagger_dir(self) -> Path:
        return self.models_dir / "taggers" / "pixai-tagger-v1.0"

    @property
    def sam_dir(self) -> Path:
        return self.models_dir / "segmentation" / "sam2.1-hiera-large"

    @property
    def control_weights(self) -> dict[str, Path]:
        """Control type -> its LLLite weight."""
        d = self.models_dir / "controlnet"
        return {
            "pose": d / "anima-lllite-pose-1.safetensors",
            "depth": d / "anima-lllite-depth-1.safetensors",
            "any": d / "anima-lllite-any-test-like-v2.safetensors",
        }

    @property
    def dwpose_dir(self) -> Path:
        return self.models_dir / "pose" / "dwpose"

    @property
    def rtmw_dir(self) -> Path:
        return self.models_dir / "pose" / "rtmw"  # tools/fetch_pose_candidates.py rtmw

    @property
    def depth_dir(self) -> Path:
        return self.models_dir / "depth" / "depth-anything-v2-large"

    @property
    def face_detector_path(self) -> Path:
        return self.models_dir / "detection" / "face_yolov9c.pt"

    # Phase 7. The code goes to vendor/ (seedvr2-code); its CLI reads the DiT and VAE from one folder.
    @property
    def seedvr2_code_dir(self) -> Path:
        return self.data_dir / "vendor" / "seedvr2"

    @property
    def seedvr2_weights_dir(self) -> Path:
        return self.models_dir / "upscale" / "seedvr2"

    # Phase 8, Wan2.2 I2V (the experts from Civitai). umT5's tokenizer is inside its own file.
    @property
    def wan_high_path(self) -> Path:
        return self.models_dir / "diffusion_models" / "DasiwaWAN22I2V14BLightspeed_snatchkissHighV11.safetensors"

    @property
    def wan_low_path(self) -> Path:
        return self.models_dir / "diffusion_models" / "DasiwaWAN22I2V14BLightspeed_snatchkissLowV11.safetensors"

    @property
    def umt5_path(self) -> Path:
        return self.models_dir / "text_encoders" / "umt5_xxl_fp8_e4m3fn_scaled.safetensors"

    @property
    def wan_vae_path(self) -> Path:
        return self.models_dir / "vae" / "Wan2_1_VAE_fp32.safetensors"

    # Phase 9, MiniMax H3: the checkpoint and turbo LoRA were put here by hand; the encoder, VAEs
    # and configs are fetched beside them by tools/fetch_models.py.
    @property
    def h3_dir(self) -> Path:
        return self.models_dir / "diffusion_models" / "minimax-h3"

    # MOSS-Image: Comfy-Org's INT8 files and OpenMOSS's configs and tokenizer, each in its
    # repository's own subfolder.
    @property
    def moss_dir(self) -> Path:
        return self.models_dir / "diffusion_models" / "moss-image"


def load() -> Settings:
    # Keys live in the env file whatever the cwd; a variable already in the environment wins.
    # STUDIO_ENV_FILE comes from the real environment only: it is read before the file is.
    raw_env = os.environ.get("STUDIO_ENV_FILE") or None
    env_path = REPO_ROOT / ".env" if raw_env is None else Path(raw_env)
    if not env_path.is_absolute():
        raise SystemExit(f"STUDIO_ENV_FILE must be an absolute path, got {raw_env!r}")
    # Blank reads as unset everywhere below; left in, it would still stop load_dotenv from
    # setting the file's value.
    for n in KNOWN:
        if os.environ.get(n) == "":
            del os.environ[n]
    from_environment = frozenset(n for n in KNOWN if n in os.environ)
    dotenv.load_dotenv(env_path, override=False)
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
        step_cache=float(os.environ.get("STUDIO_STEP_CACHE") or Settings.step_cache),
        anima_int8=_flag("STUDIO_ANIMA_INT8", Settings.anima_int8),
        gemini_model=os.environ.get("STUDIO_GEMINI_MODEL") or Settings.gemini_model,
        local_model=os.environ.get("STUDIO_LOCAL_MODEL") or Settings.local_model,
        local_llm_url=os.environ.get("STUDIO_LOCAL_LLM_URL") or Settings.local_llm_url,
        translate_provider=os.environ.get("STUDIO_TRANSLATE_PROVIDER") or Settings.translate_provider,
        local_context=int(os.environ.get("STUDIO_LOCAL_CONTEXT") or Settings.local_context),
        mica_port=int(os.environ.get("STUDIO_MICA_PORT") or Settings.mica_port),
        ram_budget_gb=float(os.environ.get("STUDIO_RAM_BUDGET_GB") or Settings.ram_budget_gb),
        env_path=env_path,
        from_environment=from_environment,
    )


@dataclass(frozen=True)
class Var:
    """One variable of the env file. `kind`: secret (write-only), bool, int, float, threshold
    (0 to below 1), url, path (absolute, exists), file (absolute, its folder exists), choice. Every change needs a
    restart: Settings is built once per process."""

    name: str
    kind: str
    help: str
    default: str = ""  # what an unset variable means, for the screen
    choices: tuple[str, ...] = ()
    editable: bool = True


def _on(value: bool) -> str:
    return "1" if value else "0"


def _flag(name: str, default: bool) -> bool:
    """A bool variable: "0" is off, "1" on, unset the default."""
    value = os.environ.get(name)
    return default if value is None else value != "0"


KNOWN = {
    v.name: v
    for v in (
        # Moving the data dir moves every file the program owns: a manual step, not a setting.
        Var("STUDIO_DATA_DIR", "path", "Models, outputs and studio.db", "the repository", editable=False),
        Var("STUDIO_VAE_TILING", "bool", "Tiled VAE decode: 7.1 GiB peak instead of 11 at 1024²", _on(Settings.vae_tiling)),
        Var("STUDIO_COMPILE", "bool", "torch.compile the transformer: faster steps, ~2 min on a shape's first run", _on(Settings.compile)),
        Var("STUDIO_SAGE", "bool", "SageAttention; off is PyTorch SDPA, closer to ComfyUI's images, slower", _on(Settings.sage)),
        Var("STUDIO_STEP_CACHE", "threshold", "Step cache (MagCache) on Anima's text-to-image sampling: steps are skipped while their error stays under this (0 off; higher skips more)", str(Settings.step_cache)),
        Var("STUDIO_ANIMA_INT8", "bool", "Anima's transformer in INT8 (ConvRot, comfy-kitchen): faster steps, less VRAM; needs tools/quantize_anima.py once", _on(Settings.anima_int8)),
        Var("STUDIO_RAM_BUDGET_GB", "float", "System RAM (GiB) models may stay in between jobs", str(Settings.ram_budget_gb)),
        Var("STUDIO_H3_MEMTRACE", "file", "Diagnosis: each H3 job dumps a CUDA memory snapshot here"),
        Var("GEMINI_API_KEY", "secret", "Gemini, for expansion, comic scripts, video prompts and translating Korean ideas"),
        Var("DEEPSEEK_API_KEY", "secret", "DeepSeek (api.deepseek.com), for expansion, comic scripts, video prompts and translating Korean ideas"),
        Var("TYPESAFE_API_KEY", "secret", "TypeSafe, for Jev's layout choice in comics (studio.comic.choice)"),
        Var("STUDIO_GEMINI_MODEL", "choice", "Default Gemini model", Settings.gemini_model, GEMINI_MODELS),
        Var("STUDIO_LOCAL_MODEL", "choice", "Default local model (Ollama)", Settings.local_model, LOCAL_MODELS),
        Var("STUDIO_LOCAL_LLM_URL", "url", "Ollama base URL", Settings.local_llm_url),
        Var("STUDIO_TRANSLATE_PROVIDER", "choice", "Who translates a Korean idea for the local model (the idea is sent there)",
            Settings.translate_provider, ("gemini", "deepseek")),
        Var("STUDIO_LOCAL_CONTEXT", "int", "Tokens a local panel-script call may hold (Ollama num_ctx); more takes more VRAM", str(Settings.local_context)),
        Var("STUDIO_MICA_PORT", "int", "Loopback port of the local Mica helper for comic layouts (only while it answers)", str(Settings.mica_port)),
        # A proxy URL can carry a password.
        Var("HTTPS_PROXY", "secret", "HTTP proxy for the tag dictionary tool; the backend's Gemini and DeepSeek calls use it too"),
        Var("GELBOORU_API_KEY", "secret", "Gelbooru, for tools/fetch_gelbooru_tags.py"),
        Var("GELBOORU_USER_ID", "int", "Gelbooru user id, for tools/fetch_gelbooru_tags.py"),
        Var("CIVITAI_TOKEN", "secret", "Civitai, for tools/convert_anima29b.py and the Wan experts (tools/fetch_models.py)"),
    )
}
# A line that sets a variable, as python-dotenv reads it.
_ASSIGN = re.compile(r"\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=")


def check(name: str, value) -> str | None:
    """The trust boundary for a value from the settings screen: the text to write, or None to
    remove the line (null or blank). Raises ValueError with a message a person can act on."""
    var = KNOWN.get(name)
    if var is None:
        raise ValueError(f"unknown variable {name}")
    if not var.editable:
        raise ValueError(f"{name} is not changed here")
    if value is None or value == "":
        return None
    if var.kind == "bool":
        if not isinstance(value, bool):
            raise ValueError(f"{name} takes true or false")
        return _on(value)
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise ValueError(f"{name} takes a {var.kind}")  # noqa: TRY004 - one error type, one 422
    text = str(value)
    if any(c in text for c in "\r\n\0=\"'"):
        raise ValueError(f"{name}: newlines, NUL, '=' and quotes are not allowed")
    if var.kind == "int" and not text.isdigit():
        raise ValueError(f"{name} takes a whole number")
    if var.kind == "float":
        try:
            ok = float(text) > 0
        except ValueError:
            ok = False
        if not ok:
            raise ValueError(f"{name} takes a number above 0")
    if var.kind == "threshold":
        try:
            ok = 0 <= float(text) < 1
        except ValueError:
            ok = False
        if not ok:
            raise ValueError(f"{name} takes a number from 0 (off) to below 1")
    if var.kind == "url" and not re.fullmatch(r"https?://\S+", text):
        raise ValueError(f"{name} takes an http:// or https:// URL")
    if var.kind == "choice" and text not in var.choices:
        raise ValueError(f"{name} takes one of {', '.join(var.choices)}")
    if var.kind in ("path", "file"):
        p = Path(text)
        if not p.is_absolute():
            raise ValueError(f"{name} takes an absolute path")
        if not (p.exists() if var.kind == "path" else p.parent.is_dir()):
            raise ValueError(f"{p if var.kind == 'path' else p.parent} does not exist")
    # Whatever python-dotenv would read differently ('#' after a space, edge whitespace) is refused.
    if dotenv.dotenv_values(stream=io.StringIO(f"{name}={text}\n")).get(name) != text:
        raise ValueError(f"{name}: the value would not read back as written")
    return text


def read_env(path: Path) -> dict[str, str]:
    """The file's non-blank values."""
    if not path.is_file():
        return {}
    return {k: v for k, v in dotenv.dotenv_values(path).items() if v}


def write_env(path: Path, changes: dict[str, str | None]) -> None:
    """Set or remove the named lines; every other line and comment stays as it was. The first
    line of a name is replaced in place and its repeats dropped; a new name goes at the end. The
    new text goes to a temporary file beside it, then replaces the file in one step. Writes are
    serialised: two at once would each start from the same file and the later one drop the
    earlier one's change."""
    with _write_lock:
        _write_env(path, changes)


_write_lock = threading.Lock()


def _write_env(path: Path, changes: dict[str, str | None]) -> None:
    text = path.read_bytes().decode("utf-8") if path.is_file() else ""
    nl = "\r\n" if "\r\n" in text else "\n"
    out, seen = [], set()
    for line in text.splitlines(keepends=True):
        m = _ASSIGN.match(line)
        if m is None or m[1] not in changes:
            out.append(line)
        elif m[1] not in seen:
            seen.add(m[1])
            if changes[m[1]] is not None:
                out.append(f"{m[1]}={changes[m[1]]}{nl}")
    if out and not out[-1].endswith(("\n", "\r")):
        out[-1] += nl
    out += [f"{k}={v}{nl}" for k, v in changes.items() if k not in seen and v is not None]
    fd, tmp = tempfile.mkstemp(prefix=".env-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write("".join(out).encode("utf-8"))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
