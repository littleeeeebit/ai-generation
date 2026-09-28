"""The Mica helper process (phase 12), started by studio.comic.mica.Helper; never imported by the
backend itself.

    python -m studio.comic.mica_server --code DIR --gguf FILE --hf DIR --runtime DIR --n-ctx 4096
        --name NAME --port 8010 --parent PID          (MICA_TOKEN in the environment)

Mica's own /v1/systemone server (mica.typesafe_server at the pinned commit, unchanged), on
127.0.0.1 only, with its DirectJudge at one sequence and `--n-ctx` tokens: a prompt longer than
that is refused (HTTP 400) before any inference, never truncated. Every request, /health included,
must carry `Authorization: Bearer $MICA_TOKEN` (401 otherwise), so the backend never talks to
another program that took the port. The process exits on its own within a second of its parent's
end, so a backend that dies never leaves Mica holding the GPU. torch is kept out (see below).
"""

import argparse
import os
import sys
import threading
import time
from http.server import ThreadingHTTPServer

import psutil


def main() -> None:
    ap = argparse.ArgumentParser()
    for name in ("--code", "--gguf", "--hf", "--runtime", "--name"):
        ap.add_argument(name, required=True)
    ap.add_argument("--n-ctx", type=int, required=True)
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--parent", type=int, required=True)
    a = ap.parse_args()
    token = os.environ.pop("MICA_TOKEN")

    def orphaned():
        while psutil.pid_exists(a.parent):
            time.sleep(1)
        os._exit(3)

    threading.Thread(target=orphaned, daemon=True).start()
    # torch (which transformers imports when it can) brings Intel's libiomp5md.dll; llama.cpp's CPU
    # backend brings LLVM's libomp.dll, and the two abort the process at the first question (OMP
    # Error #15). The helper needs only the tokenizer, which renders byte for byte the same without.
    sys.modules["torch"] = None
    sys.path.insert(0, a.code)
    from mica import typesafe_server as ts
    from mica.direct_backend import DirectJudge
    from transformers import AutoTokenizer

    class Handler(ts.Handler):
        def _allowed(self) -> bool:
            if self.headers.get("authorization") == f"Bearer {token}":
                return True
            self._send(401, {"error": "unauthorized"})
            return False

        def do_GET(self):
            if self._allowed():
                super().do_GET()

        def do_POST(self):
            if self._allowed():
                super().do_POST()

    tok = AutoTokenizer.from_pretrained(a.hf)
    ts.JUDGE = DirectJudge.from_calibration(a.gguf, tok, os.path.join(a.code, "calibration.json"), runtime_dir=a.runtime,
                                            n_ctx=a.n_ctx, n_seq_max=1, max_length=a.n_ctx, flash_attn=-1, n_ubatch=512)  # fmt: skip
    ts.MODEL_NAME = a.name

    class Server(ThreadingHTTPServer):
        allow_reuse_address = False  # on Windows it would let a second socket share a port in use

    server = Server(("127.0.0.1", a.port), Handler)  # listening only once the model is loaded
    print(f"mica: serving on 127.0.0.1:{a.port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
