"""The Windows desktop's lifetime pipe must not deadlock a model's cold DLL imports."""

import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

import pytest

# A deadlock never finishes; an honest cold import of the MOSS pipeline took 11 to 23 s alone on
# this machine (2026-11-09) and over 40 s under the full suite's load, so the limit is wide.
IMPORT_LIMIT = 120


@pytest.mark.skipif(sys.platform != "win32", reason="Windows OpenBLAS DLL initialization and lifetime pipe")
def test_desktop_stdin_watch_allows_cold_moss_import_and_exits_on_eof():
    source = f"""
import importlib
import threading
from concurrent.futures import ThreadPoolExecutor
from studio.server import watch_stdin_shutdown

eof = threading.Event()
watch_stdin_shutdown(eof.set)
with ThreadPoolExecutor(max_workers=1) as worker:
    worker.submit(importlib.import_module, 'studio.engine.pipeline_moss_image').result(timeout={IMPORT_LIMIT})
print('IMPORT_OK', flush=True)
assert eof.wait(10), 'the watcher did not signal EOF'
"""
    p = subprocess.Popen([sys.executable, "-c", source], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW)
    reader = ThreadPoolExecutor(max_workers=1)
    try:
        line = reader.submit(p.stdout.readline).result(timeout=IMPORT_LIMIT + 30)
        assert line.rstrip(b"\r\n") == b"IMPORT_OK", line
        p.stdin.close()
        assert p.wait(timeout=10) == 0, p.stderr.read().decode(errors="replace")
    finally:
        if p.poll() is None:
            p.kill()
            p.wait()
        reader.shutdown()
        p.stdout.close()
        p.stderr.close()
