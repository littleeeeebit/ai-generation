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
    # Preview adapters are opt-in; existing installations keep v1a.
    snapref_version: str = "v1a"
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
    def snapref_path(self) -> Path:
        """The selected pinned adapter, with its SHA256SUMS beside it."""
        if self.snapref_version not in ("v1a", "v2a-pre2"):
            raise ValueError(f"unknown SnapRef version: {self.snapref_version}")
        return self.models_dir / "controlnet" / f"snapref-{self.snapref_version}" / f"snapref_{self.snapref_version.replace('-', '_')}.safetensors"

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
        snapref_version=check("STUDIO_SNAPREF_VERSION", os.environ.get("STUDIO_SNAPREF_VERSION")) or Settings.snapref_version,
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
        Var("STUDIO_DATA_DIR", "path", "모델, 결과물, studio.db가 있는 폴더", "저장소 폴더", editable=False),
        Var("STUDIO_VAE_TILING", "bool", "VAE를 조각으로 나눠 풂: 1024²에서 최대 메모리가 11 GiB 대신 7.1 GiB", _on(Settings.vae_tiling)),
        Var("STUDIO_COMPILE", "bool", "트랜스포머를 torch.compile로 컴파일: 단계가 빨라지지만 새 크기의 첫 실행에 2분쯤 걸림", _on(Settings.compile)),
        Var("STUDIO_SAGE", "bool", "SageAttention 사용. 끄면 PyTorch SDPA로, ComfyUI 그림에 더 가깝고 느림", _on(Settings.sage)),
        Var("STUDIO_STEP_CACHE", "threshold", "Anima 텍스트→그림의 단계 캐시(MagCache): 오차가 이 값보다 작은 동안 단계를 건너뜀 (0은 끔, 클수록 많이 건너뜀)", str(Settings.step_cache)),
        Var("STUDIO_ANIMA_INT8", "bool", "Anima 트랜스포머를 INT8(ConvRot, comfy-kitchen)로: 단계가 빠르고 VRAM을 덜 씀. tools/quantize_anima.py를 한 번 돌려야 함", _on(Settings.anima_int8)),
        Var("STUDIO_SNAPREF_VERSION", "choice", "Anima 참고 어댑터: v1a는 기본, v2a-pre2는 비교용 미리보기 (재시작 필요)", Settings.snapref_version, ("v1a", "v2a-pre2")),
        Var("STUDIO_RAM_BUDGET_GB", "float", "작업 사이에 모델이 머물 수 있는 시스템 RAM (GiB)", str(Settings.ram_budget_gb)),
        Var("STUDIO_H3_MEMTRACE", "file", "진단용: H3 작업마다 CUDA 메모리 스냅숏을 이 파일에 씀"),
        Var("GEMINI_API_KEY", "secret", "Gemini 열쇠. 확장, 만화 대본, 영상 프롬프트, 한국어 아이디어 번역에 씀"),
        Var("DEEPSEEK_API_KEY", "secret", "DeepSeek(api.deepseek.com) 열쇠. 확장, 만화 대본, 영상 프롬프트, 한국어 아이디어 번역에 씀"),
        Var("TYPESAFE_API_KEY", "secret", "TypeSafe 열쇠. 만화에서 Jev가 칸 배치를 고를 때 씀 (studio.comic.choice)"),
        Var("STUDIO_GEMINI_MODEL", "choice", "기본 Gemini 모델", Settings.gemini_model, GEMINI_MODELS),
        Var("STUDIO_LOCAL_MODEL", "choice", "기본 로컬 모델 (Ollama)", Settings.local_model, LOCAL_MODELS),
        Var("STUDIO_LOCAL_LLM_URL", "url", "Ollama 주소", Settings.local_llm_url),
        Var("STUDIO_TRANSLATE_PROVIDER", "choice", "로컬 모델에 넘길 한국어 아이디어를 번역할 서비스 (아이디어가 그곳으로 보내짐)",
            Settings.translate_provider, ("gemini", "deepseek")),
        Var("STUDIO_LOCAL_CONTEXT", "int", "로컬 모델의 칸 대본 요청 한 번이 담을 토큰 수 (Ollama num_ctx). 클수록 VRAM을 더 씀", str(Settings.local_context)),
        Var("STUDIO_MICA_PORT", "int", "만화 칸 배치용 로컬 Mica 도우미의 포트 (응답할 때만 씀)", str(Settings.mica_port)),
        # A proxy URL can carry a password.
        Var("HTTPS_PROXY", "secret", "태그 사전 도구가 쓰는 HTTP 프록시. 백엔드의 Gemini, DeepSeek 요청도 이것을 거침"),
        Var("GELBOORU_API_KEY", "secret", "Gelbooru 열쇠. tools/fetch_gelbooru_tags.py에 씀"),
        Var("GELBOORU_USER_ID", "int", "Gelbooru 사용자 번호. tools/fetch_gelbooru_tags.py에 씀"),
        Var("CIVITAI_TOKEN", "secret", "Civitai 토큰. tools/convert_anima29b.py와 Wan 전문가 모델(tools/fetch_models.py)에 씀"),
    )
}
# A line that sets a variable, as python-dotenv reads it.
_ASSIGN = re.compile(r"\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=")


def check(name: str, value) -> str | None:
    """The trust boundary for a value from the settings screen: the text to write, or None to
    remove the line (null or blank). Raises ValueError with a message a person can act on."""
    var = KNOWN.get(name)
    if var is None:
        raise ValueError(f"모르는 변수: {name}")
    if not var.editable:
        raise ValueError(f"{name}: 여기서 바꾸지 않음")
    if value is None or value == "":
        return None
    if var.kind == "bool":
        if not isinstance(value, bool):
            raise ValueError(f"{name}: 켜기나 끄기만 받음")
        return _on(value)
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise ValueError(f"{name}: 글자나 숫자만 받음")  # noqa: TRY004 - one error type, one 422
    text = str(value)
    if any(c in text for c in "\r\n\0=\"'"):
        raise ValueError(f"{name}: 줄바꿈, NUL, '=', 따옴표는 쓸 수 없음")
    if var.kind == "int" and not text.isdigit():
        raise ValueError(f"{name}: 0 이상의 정수만 받음")
    if var.kind == "float":
        try:
            ok = float(text) > 0
        except ValueError:
            ok = False
        if not ok:
            raise ValueError(f"{name}: 0보다 큰 수만 받음")
    if var.kind == "threshold":
        try:
            ok = 0 <= float(text) < 1
        except ValueError:
            ok = False
        if not ok:
            raise ValueError(f"{name}: 0(끔) 이상 1 미만의 수만 받음")
    if var.kind == "url" and not re.fullmatch(r"https?://\S+", text):
        raise ValueError(f"{name}: http:// 또는 https:// 주소만 받음")
    if var.kind == "choice" and text not in var.choices:
        raise ValueError(f"{name}: {', '.join(var.choices)} 중 하나만 받음")
    if var.kind in ("path", "file"):
        p = Path(text)
        if not p.is_absolute():
            raise ValueError(f"{name}: 절대 경로만 받음")
        if not (p.exists() if var.kind == "path" else p.parent.is_dir()):
            raise ValueError(f"{p if var.kind == 'path' else p.parent} 폴더가 없음")
    # Whatever python-dotenv would read differently ('#' after a space, edge whitespace) is refused.
    if dotenv.dotenv_values(stream=io.StringIO(f"{name}={text}\n")).get(name) != text:
        raise ValueError(f"{name}: 쓴 그대로 다시 읽히지 않는 값 (공백 뒤의 # 이나 앞뒤 공백)")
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
