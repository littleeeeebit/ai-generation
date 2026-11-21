"""Where a job's time goes: wall seconds per phase, recorded while the job runs.

The queue runs each job under a recorder (`run()`); engine code marks its phases with
`phase(name)` and sampling steps with `step()`, both no-ops outside a job, so nothing needs a
recorder passed in. A phase counts only at the outermost level: a face detail's own sampling is
`detailer` time, not sampling time twice. Each boundary synchronises CUDA, so queued kernels are
charged to the phase that launched them.
"""

import contextlib
import contextvars
import sys
import time
from collections.abc import Iterator
from dataclasses import dataclass, field


@dataclass
class Recorder:
    phases: dict[str, float] = field(default_factory=dict)  # name -> seconds, in first-seen order
    steps: int = 0  # steps of the outermost `sampling` phases
    notes: list[str] = field(default_factory=list)  # what ran differently than asked, and why
    _outer: str | None = None  # the outermost phase running now
    _peaks: tuple[int, int] = (0, 0)  # allocated and reserved bytes, peaks before a reset_peak()

    def summary(self, total: float, peak_vram_gib: float | None, memory: dict[str, float] | None = None) -> dict:
        """What the job row stores: `phases` in seconds, `steps`, `total`, `other` (time in no
        phase: expansion, saving), the peak allocated VRAM, and `memory` (GiB, PyTorch's view):
        the caching allocator's peak reserve and what was still allocated and reserved once the
        job and its tagging had ended (the models the registry keeps on the GPU)."""
        # A block that ran without work (the VAE encoder of a text-to-image run) is left out.
        phases = {k: round(v, 3) for k, v in self.phases.items() if v >= 0.005}
        return {
            "phases": phases,
            "steps": self.steps,
            "total": round(total, 3),
            "other": round(max(total - sum(self.phases.values()), 0.0), 3),
            "peak_vram_gib": None if peak_vram_gib is None else round(peak_vram_gib, 2),
            **({"memory": {k: round(v, 2) for k, v in memory.items()}} if memory else {}),
            **({"notes": self.notes} if self.notes else {}),
        }


_current: contextvars.ContextVar[Recorder | None] = contextvars.ContextVar("timing", default=None)


def _sync() -> None:
    torch = sys.modules.get("torch")
    if torch is not None and torch.cuda.is_available():
        torch.cuda.synchronize()


def run(rec: Recorder, fn, *args):
    """fn(*args) with `rec` recording, on this thread (the queue calls it in its GPU thread)."""
    token = _current.set(rec)
    try:
        return fn(*args)
    finally:
        _current.reset(token)


@contextlib.contextmanager
def phase(name: str) -> Iterator[None]:
    rec = _current.get()
    if rec is None or rec._outer is not None:
        yield
        return
    _sync()
    t0 = time.perf_counter()
    rec._outer = name
    try:
        yield
    finally:
        _sync()
        rec._outer = None
        rec.phases[name] = rec.phases.get(name, 0.0) + time.perf_counter() - t0


def reset_peak() -> None:
    """torch.cuda.reset_peak_memory_stats() for code that logs a peak per phase, with the job's
    peak so far kept for job_peaks(): the queue's peak is read once, at the job's end."""
    torch = sys.modules.get("torch")
    if torch is None or not torch.cuda.is_available():
        return
    if (rec := _current.get()) is not None:
        rec._peaks = job_peaks()
    torch.cuda.reset_peak_memory_stats()


def job_peaks() -> tuple[int, int]:
    """The running job's peak allocated and reserved bytes, across any reset_peak()."""
    torch = sys.modules.get("torch")
    rec = _current.get()
    a, r = rec._peaks if rec is not None else (0, 0)
    if torch is None or not torch.cuda.is_available():
        return a, r
    return max(a, torch.cuda.max_memory_allocated()), max(r, torch.cuda.max_memory_reserved())


def note(text: str) -> None:
    """A line the job's timings carry (a cache or a CFG tail switched off, a size lowered); once each."""
    rec = _current.get()
    if rec is not None and text not in rec.notes:
        rec.notes.append(text)


def step() -> None:
    """One sampling step began; counted only when `sampling` is the outermost phase."""
    rec = _current.get()
    if rec is not None and rec._outer == "sampling":
        rec.steps += 1


@contextlib.contextmanager
def sampling_step() -> Iterator[None]:
    with phase("sampling"):
        step()
        yield
