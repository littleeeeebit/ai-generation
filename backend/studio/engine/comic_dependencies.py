"""Comic MOSS readiness and the single allowed, explicitly requested installation."""

import asyncio
import hashlib
import threading
import uuid
from functools import lru_cache
from pathlib import Path

from huggingface_hub import hf_hub_download
from tqdm.auto import tqdm

from studio.engine.catalogue import COMIC_MOSS, ENTRIES


@lru_cache(maxsize=512)
def _digest(path: Path, size: int, mtime: int, ctime: int) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def valid(path: Path, expected: str) -> bool:
    try:
        s = path.stat()
        return _digest(path, s.st_size, s.st_mtime_ns, s.st_ctime_ns) == expected
    except OSError:
        return False


def dependencies(models: Path) -> list[dict]:
    out = []
    for name in COMIC_MOSS:
        entry = ENTRIES[name]
        files = [models / entry.dir / entry.saved(f) for f in entry.files]
        ready = all(valid(p, entry.sha256) if entry.sha256 else p.is_file() and p.stat().st_size > 0 for p in files)
        out.append({"name": name, "ready": ready, "destination": str(files[0].resolve()),
                    "installable": name == "moss-charref"})
    return out


def missing(models: Path) -> list[str]:
    return [f"{d['name']} is missing or invalid at {d['destination']}" for d in dependencies(models) if not d["ready"]]


def require(context: dict | None) -> None:
    models = (context or {}).get("models_dir")
    if models is None:
        raise ValueError("MOSS comic dependencies cannot be checked without models_dir")
    if reasons := missing(Path(models)):
        raise ValueError("; ".join(reasons) + "; install CharRef or recheck dependencies in the comic editor")


def hybrid_dependencies(models: Path, *, anima_int8: bool = True) -> list[dict]:
    """The complete shared comic workflow, independent of the standalone adapter default."""
    from studio.engine.registry import ANIMA_FOLDER, ANIMA_INT8, BLOCK_MAP
    from studio.engine.catalogue import _size
    from studio.engine.snapref import read_sums
    from studio.settings import Settings

    s = Settings(data_dir=models.parent)
    out = dependencies(models)
    for name in ("sam2.1-hiera-large", "pixai-tagger-v1.0", "lllite-inpainting", "face-yolo", "snapref-v2a-pre2"):
        entry = ENTRIES[name];files = [models / entry.dir / entry.saved(f) for f in entry.files]
        ready = all(p.is_file() and p.stat().st_size > 0 for p in files)
        if ready and entry.sums:
            try:
                sums = read_sums(models / entry.dir / entry.sums)
                ready = all(p.name in sums and valid(p, sums[p.name]) for p in files if p.name != entry.sums)
            except (OSError, ValueError):
                ready = False
        out.append({"name": name, "ready": ready, "destination": str(files[0].resolve()), "installable": False})
    folder = models / ANIMA_FOLDER
    files = [folder / "modular_model_index.json", folder / BLOCK_MAP,
             *(folder / d for d in ("transformer", "text_conditioner", "text_encoder", "vae", "tokenizer", "t5_tokenizer", "scheduler"))]
    if anima_int8:
        files.append(folder / ANIMA_INT8)
    out.append({"name": "anima-2.9b", "ready": all((_size(p) or 0) > 0 for p in files),
                "destination": str(folder.resolve()), "installable": False})
    out.append({"name": "rtmw", "ready": all((s.rtmw_dir / f).is_file() and (s.rtmw_dir / f).stat().st_size > 0
                                             for f in ("yolox_m_humanart.onnx", "rtmw-dw-x-l_384x288.onnx")),
                "destination": str(s.rtmw_dir.resolve()), "installable": False})
    return out


def require_hybrid(context: dict | None) -> None:
    context = context or {};models = context.get("models_dir")
    if models is None:
        raise ValueError("hybrid comic dependencies cannot be checked without models_dir")
    gone = [f"{d['name']} is missing or invalid at {d['destination']}"
            for d in hybrid_dependencies(Path(models), anima_int8=context.get("anima_int8", True)) if not d['ready']]
    if gone:
        raise ValueError("; ".join(gone))


class Installer:
    def __init__(self, models: Path):
        self.models = models
        self.instance_id = str(uuid.uuid4())
        self._lock = threading.Lock()
        self._state = {"status": "idle", "downloaded": 0, "total": None, "error": None}
        self.task: asyncio.Task | None = None

    def state(self) -> dict:
        with self._lock:
            return dict(self._state)

    def _update(self, **values):
        with self._lock:
            self._state.update(values)

    def start(self) -> dict:
        # No await between checking and claiming the task: duplicate clicks share this transfer.
        if self.task is None or self.task.done():
            self._update(status="downloading", downloaded=0, total=None, error=None)
            self.task = asyncio.create_task(self._run())
        return self.state()

    async def _run(self):
        try:
            await asyncio.to_thread(self._download)
            self._update(status="ready")
        except Exception as e:
            self._update(status="failed", error=f"CharRef download or validation failed ({type(e).__name__}). Retry installation.")

    def _download(self):
        entry = ENTRIES["moss-charref"]
        [filename] = entry.files
        dest = self.models / entry.dir / entry.saved(filename)
        if valid(dest, entry.sha256):
            self._update(downloaded=dest.stat().st_size, total=dest.stat().st_size)
            return
        update = self._update

        class Progress(tqdm):
            def update(self, n=1):
                self.received = getattr(self, "received", self.n) + n
                update(downloaded=self.received, total=self.total)
                return super().update(n)

        # Hub's resumable, locked transfer stays separate from the usable model until verified.
        cache = self.models / ".downloads" / "moss-charref"
        cached = cache / filename
        got = Path(hf_hub_download(entry.repo, filename, revision=entry.revision, local_dir=cache,
                                  force_download=cached.exists() and not valid(cached, entry.sha256),
                                  tqdm_class=Progress))
        self._update(status="validating")
        if not valid(got, entry.sha256):
            raise ValueError("CharRef does not match the catalogue SHA256")
        dest.parent.mkdir(parents=True, exist_ok=True)
        got.replace(dest)
        self._update(downloaded=dest.stat().st_size, total=dest.stat().st_size)
