"""Pinned model readiness and user-requested model downloads."""

import asyncio
import hashlib
import json
import os
import tempfile
import threading
import urllib.request
import uuid
import zipfile
from functools import lru_cache
from pathlib import Path

from huggingface_hub import hf_hub_download
from tqdm.auto import tqdm

from studio.engine.catalogue import CODE, COMIC_MOSS, ENTRIES, STAMP


def _stamp(stat):
    return (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)


_hash_locks = [threading.Lock() for _ in range(32)]


@lru_cache(maxsize=512)
def _digest(path: Path, stamp: tuple, cache: Path | None) -> str:
    if cache is not None:
        try:
            saved = json.loads(cache.read_bytes())
            if saved["stamp"] == list(stamp):
                return saved["sha256"]
        except (OSError, KeyError, TypeError, ValueError):
            pass
    with path.open("rb") as f:
        actual = hashlib.file_digest(f, "sha256").hexdigest()
        if _stamp(os.fstat(f.fileno())) != stamp or _stamp(path.stat())[:4] != stamp[:4]:
            raise OSError(f"Model changed during verification: {path.name}")
    if cache is not None:
        temporary = cache.with_suffix(f".{uuid.uuid4().hex}.tmp")
        try:
            cache.parent.mkdir(exist_ok=True)
            temporary.write_text(json.dumps({"stamp": stamp, "sha256": actual}), encoding="utf-8")
            temporary.replace(cache)
        except OSError:
            pass  # Read-only model stores still get an in-memory verification.
        finally:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
    return actual


def valid(path: Path, expected: str) -> bool:
    try:
        root = next((p for p in path.parents if p.name == "models"), None)
        path = path.resolve(strict=True)
        # Windows stat reports the creation time as ctime; the open handle reports the change time.
        with path.open("rb") as f:
            stamp = _stamp(os.fstat(f.fileno()))
        identity = hashlib.sha256(os.fsencode(os.path.normcase(path))).hexdigest()
        cache = root / ".studio-sha256" / identity if root and stamp[2] >= 64 * 1024**2 else None
        # The model screen and GPU loader can request the same large checksum concurrently.
        with _hash_locks[int(identity[:2], 16) % len(_hash_locks)]:
            return _digest(path, stamp, cache) == expected
    except OSError:
        return False


def dependencies(models: Path) -> list[dict]:
    out = []
    for name in COMIC_MOSS:
        entry = ENTRIES[name]
        files = [models / entry.dir / entry.saved(f) for f in entry.files]
        ready = all(valid(p, expected) if (expected := entry.expected_hash(f)) else p.is_file() and p.stat().st_size > 0
                    for p, f in zip(files, entry.files, strict=True))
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


class ModelDownload(Installer):
    """One user-requested catalogue entry, staged on the destination volume."""

    def __init__(self, models: Path, name: str):
        super().__init__(models)
        self.name = name
        self.cancelled = threading.Event()

    def start(self):
        if self.task is None or self.task.done():
            self.cancelled.clear()
        return super().start()

    def cancel(self):
        if self.task and not self.task.done():
            self.cancelled.set()
            self._update(status="cancelling")
        return self.state()

    async def _run(self):
        try:
            await asyncio.to_thread(self._download)
            self._update(status="cancelled" if self.cancelled.is_set() else "ready")
        except Exception as exc:
            if self.cancelled.is_set():
                self._update(status="cancelled")
            else:
                status = getattr(getattr(exc, "response", None), "status_code", None) or getattr(exc, "code", None)
                detail = f"HTTP {status}" if status else type(exc).__name__
                if isinstance(exc, OSError) and exc.errno == 28:
                    detail = "Insufficient disk space"
                elif isinstance(exc, ValueError) and str(exc).startswith("Invalid pinned file "):
                    detail = str(exc)
                host = "GitHub" if self.name in CODE else "Hugging Face"
                self._update(status="failed", error=f"{self.name}: {detail}. Check {host} access, disk space and the pinned revision.")

    def _download_code(self, code):
        from huggingface_hub.utils import WeakFileLock

        vendor = self.models.parent / "vendor"
        dest = vendor / code.dir
        vendor.mkdir(parents=True, exist_ok=True)
        with WeakFileLock(vendor / f".{code.dir}.lock", timeout=60):
            if code.installed(dest) or self.cancelled.is_set():
                return
            with tempfile.TemporaryDirectory(dir=vendor) as tmp:
                stage = Path(tmp)
                url = f"https://codeload.github.com/{code.repo}/zip/{code.commit}"
                archive = stage / "source.zip"
                with urllib.request.urlopen(url, timeout=60) as response, archive.open("wb") as out:
                    total = response.headers.get("Content-Length")
                    while chunk := response.read(1024**2):
                        if self.cancelled.is_set():
                            return
                        out.write(chunk)
                        self._update(downloaded=out.tell(), total=int(total) if total else None)
                self._update(status="validating")
                top = f"{code.repo.split('/')[-1]}-{code.commit}"
                with zipfile.ZipFile(archive) as zf:
                    for member in zf.infolist():
                        if self.cancelled.is_set():
                            return
                        if not member.filename.startswith(top + "/"):
                            raise ValueError("Invalid pinned file " + code.repo)
                        zf.extract(member, stage)
                tree = stage / top
                (tree / STAMP).write_bytes(code.commit.encode("ascii"))
                if self.cancelled.is_set():
                    return
                # Retain an existing checkout, including any operator changes, beside the new one.
                previous = None
                if dest.exists():
                    previous = vendor / f".{code.dir}-previous-{uuid.uuid4().hex}"
                    dest.rename(previous)
                try:
                    tree.rename(dest)
                except OSError:
                    if previous is not None:
                        previous.rename(dest)
                    raise
                self._update(total=archive.stat().st_size)

    def _download(self):
        if self.name in CODE:
            self._download_code(CODE[self.name])
            return
        entry = ENTRIES[self.name]
        written = 0
        owner = self

        class Progress(tqdm):
            def update(self, n=1):
                if owner.cancelled.is_set():
                    raise InterruptedError("Download cancelled")
                self.received = getattr(self, "received", self.n) + n
                progress = {"downloaded": written + self.received}
                if len(entry.files) == 1 and self.total is not None:
                    progress["total"] = self.total
                owner._update(**progress)
                return super().update(n)

        for filename in entry.files:
            dest = self.models / entry.dir / entry.saved(filename)
            if self.cancelled.is_set():
                return
            expected = entry.expected_hash(filename)
            if dest.is_file() and (valid(dest, expected) if expected else dest.stat().st_size > 0):
                written += dest.stat().st_size
                continue
            # Keep the Hub's resumable partial on the same volume, including directory junctions.
            staging = dest.parent / ".studio-downloads" / self.name
            cached = staging / filename
            got = Path(hf_hub_download(entry.repo, filename, revision=entry.revision, local_dir=staging,
                        force_download=cached.exists(), tqdm_class=Progress))
            self._update(status="validating")
            if not got.stat().st_size or (expected and not valid(got, expected)):
                raise ValueError(f"Invalid pinned file {filename}")
            if self.cancelled.is_set():
                return
            got.replace(dest)
            written += dest.stat().st_size
            self._update(status="downloading", downloaded=written)
        self._update(downloaded=written, total=written)
