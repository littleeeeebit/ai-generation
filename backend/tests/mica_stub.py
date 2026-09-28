"""A stand-in for studio.comic.mica_server in tests: the same arguments, token and wire format, no
model. MICA_STUB picks how it behaves: ok (answers MICA_STUB_CHOICE, else the first label), never
(never listens), exit (prints and exits 7 while loading), overflow (400 as Mica refuses a long
prompt), malformed (answers a label it was not offered). MICA_STUB_LOAD: seconds before listening."""

import argparse
import json
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ap = argparse.ArgumentParser()
ap.add_argument("--port", type=int, required=True)
ap.add_argument("--parent", type=int, required=True)
port = ap.parse_known_args()[0].port
mode, token = os.environ.get("MICA_STUB", "ok"), os.environ["MICA_TOKEN"]
print("stub: loading", flush=True)
if mode == "exit":
    print("stub: no CUDA device found", flush=True)
    sys.exit(7)
if mode == "never":
    time.sleep(600)
time.sleep(float(os.environ.get("MICA_STUB_LOAD", "0")))


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, obj):
        data = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _allowed(self):
        if self.headers.get("authorization") == f"Bearer {token}":
            return True
        self._send(401, {"error": "unauthorized"})
        return False

    def do_GET(self):
        if self._allowed():
            self._send(200, {"status": "ok"})

    def do_POST(self):
        if not self._allowed():
            return
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if mode == "overflow":
            return self._send(400, {"error": "Input exceeds max_length; evidence was not truncated"})
        labels = list(body["questions"]["layout"]["criteria"])
        pick = "L99" if mode == "malformed" else os.environ.get("MICA_STUB_CHOICE") or labels[0]
        probs = {k: 0.9 if k == pick else 0.1 / (len(labels) - 1) for k in labels}
        self._send(200, {"model": "mica-v0.1-4b-Q5_K_M", "latency_ms": 5,
                         "answers": {"layout": {"type": "choice", "choice": pick, "answer": pick, "probabilities": probs, "confidence": 0.9}},
                         "usage": {"input_tokens": 321, "output_tokens": 0}})  # fmt: skip

    def log_message(self, *a):
        pass


class Server(ThreadingHTTPServer):
    allow_reuse_address = False


Server(("127.0.0.1", port), Handler).serve_forever()
