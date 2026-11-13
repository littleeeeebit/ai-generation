"""Approved dialogue verification only; production server and replays share a durable spend cap.

Run through the ai-generation conda environment, with STUDIO_DATA_DIR set to the isolated
artifacts/dialogue-action-roles/review-r1/data directory. `serve` runs studio.server on 8765;
`baseline` and `current` each replay the tracked ten-case input once. Results stay ignored.
"""

import argparse
import json
import math
import os
import runpy
import subprocess
import sys
import threading
import types
import uuid
from contextlib import contextmanager
from pathlib import Path

import httpx
import openai
from studio.comic import models, script
from studio.engine import llm
from studio.settings import GEMINI_OUTPUT, REPO_ROOT, load

MODEL = "gemini-3.5-flash-lite"
ROOT = REPO_ROOT / "artifacts/dialogue-action-roles/review-r1"
RESULTS = ROOT / "results/live"
CAP_MICRO_USD = 500_000
CAP_REQUESTS = 12


class CappedTransport(httpx.BaseTransport):
    """Reserve before every physical request, including SDK retries; never record headers."""

    def __init__(self, output, transport):
        self.output, self.transport = Path(output), transport
        self.output.mkdir(parents=True, exist_ok=True)

    @contextmanager
    def ledger(self):
        lock = self.output / "meter.lock"
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        try:
            path = self.output / "usage.json"
            entries = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
            yield entries
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(entries, indent=2), encoding="utf-8")
            tmp.replace(path)
        finally:
            os.close(fd)
            lock.unlink()

    def handle_request(self, request):
        body = request.read()
        payload = json.loads(body)
        if (request.url.scheme != "https" or request.url.port not in (None, 443)
                or request.url.host != "generativelanguage.googleapis.com" or request.method != "POST"
                or request.url.path != "/v1beta/openai/chat/completions" or payload.get("model") != MODEL):
            raise RuntimeError("verification allows only the approved Gemini model endpoint")
        for field in ("max_completion_tokens", "max_tokens"):
            if field in payload and (type(payload[field]) is not int or not 0 < payload[field] <= GEMINI_OUTPUT):
                raise RuntimeError("verification output limit exceeds the approved model bound")
        # UTF-8 body bytes plus envelope slack bound input tokens conservatively.
        reserve = math.ceil((len(body) + 4096) * 0.30 + GEMINI_OUTPUT * 2.50)
        with self.ledger() as entries:
            if len(entries) >= CAP_REQUESTS or sum(e["micro_usd"] for e in entries) + reserve > CAP_MICRO_USD:
                raise RuntimeError("approved verification cap reached; renewed approval required")
            number = len(entries) + 1
            entries.append({"request": number, "model": MODEL, "micro_usd": reserve, "usage": "unknown"})
        (self.output / f"request-{number}.json").write_bytes(body)
        response = self.transport.handle_request(request)
        response.read()
        raw = response.json() if response.status_code == 200 else {}
        if response.status_code == 200:
            (self.output / f"response-{number}.json").write_bytes(response.content)
        usage = raw.get("usage") or {}
        prompt, answer = usage.get("prompt_tokens"), usage.get("completion_tokens")
        with self.ledger() as entries:
            entry = entries[number - 1]
            entry["status"] = response.status_code
            if all(isinstance(x, int) and x >= 0 for x in (prompt, answer)):
                entry.update(tokens_in=prompt, tokens_out=answer, usage="actual",
                             micro_usd=math.ceil(prompt * 0.30 + answer * 2.50))
        return response

    def close(self):
        self.transport.close()


def case_pack():
    cases = json.loads((REPO_ROOT / "backend/tests/fixtures/dialogue_roles.json").read_text(encoding="utf-8"))
    scene = models.Scene(setting="A shop doorway on a rainy afternoon.")
    pages = [uuid.uuid4(), uuid.uuid4()]
    doc = models.PanelsScript(scenes=[scene], panels=[models.PanelScript(
        page_id=pages[i // 5], order=i % 5, scene_id=scene.id, cast_refs=["lead:7", "lead:8"],
        shot="wide", angle="eye_level", prose=c["context"],
        lines=[models.Line(speaker_ref=c["speaker"], emotion=c.get("emotion", "normal"), text=c["source"])])
        for i, c in enumerate(cases)])
    snap = {"leads": [{"id": 7, "name": "미나", "tags": "1girl, red hair, green jacket"},
                      {"id": 8, "name": "준", "tags": "1boy, black hair, blue hoodie"}],
            "limits": {"max_chars": 40}, "beats": [],
            "pages": [{"id": str(p), "summary": "두 사람이 서로 짐을 들어 주거나 도움을 청하고 거절한다."} for p in pages]}
    return cases, doc, snap


def artwork():
    """Author simple fixture artwork; import it and position its manual lettering without changing a line."""
    from PIL import Image, ImageDraw, ImageFont

    held = json.loads((RESULTS / "episode-reopened.json").read_text(encoding="utf-8"))
    font = ImageFont.truetype(str(REPO_ROOT / "assets/comic/fonts/NotoSansKR-Regular.otf"), 30)
    with httpx.Client(base_url="http://127.0.0.1:8765", timeout=30) as api:
        ep = api.get(f"/comics/{held['id']}").raise_for_status().json()
        lines = [p["lines"] for p in ep["pages"][0]["panels"]]
        for i, panel in enumerate(ep["pages"][0]["panels"]):
            xs, ys = zip(*panel["polygon"])
            width, height = round((max(xs) - min(xs)) * 1702), round((max(ys) - min(ys)) * 2400)
            image = Image.new("RGB", (width, height), "#f7f2e8")
            draw = ImageDraw.Draw(image)
            draw.rectangle((0, height * .73, width, height), fill="#e6dfcf")
            draw.line((0, height * .73, width, height * .73), fill="#c0b6a5", width=3)
            draw.text((20, 18), str(i + 1), font=font, fill="#a49883")
            for x, colour, hair, name in ((width * .28, "#4d83ae", "#30343b", "준"),
                                          (width * .72, "#589473", "#a95947", "미나")):
                y = height * .54
                draw.rounded_rectangle((x - 48, y + 35, x + 48, y + 155), radius=20, fill=colour, outline="#3a3935", width=3)
                draw.line((x - 22, y + 153, x - 26, y + 205), fill="#45444a", width=12)
                draw.line((x + 22, y + 153, x + 26, y + 205), fill="#45444a", width=12)
                draw.ellipse((x - 38, y - 42, x + 38, y + 39), fill="#f2c8a6", outline="#3a3935", width=3)
                draw.pieslice((x - 39, y - 44, x + 39, y + 24), 180, 360, fill=hair)
                draw.ellipse((x - 15, y - 5, x - 10, y), fill="#30343b")
                draw.ellipse((x + 10, y - 5, x + 15, y), fill="#30343b")
                draw.arc((x - 10, y, x + 10, y + 18), 10, 170, fill="#725546", width=2)
                draw.text((x - 26, y + 212), name, font=font, fill="#3a3935")
            if i in (0, 3):
                x, y = width * .28, height * .54
                draw.rectangle((x - 67, y + 60, x + 67, y + 135), fill="#cca676", outline="#775b3d", width=4)
                draw.line((x, y + 62, x, y + 132), fill="#f0d7a9", width=10)
            if i in (1, 2):
                x, y = width * .72, height * .54
                draw.rounded_rectangle((x + 25, y + 95, x + 85, y + 165), radius=8, fill="#9a714e", outline="#674f37", width=3)
            if i == 4:
                x, y = width * .72, height * .54
                draw.rectangle((x - 37, y + 75, x + 37, y + 117), fill="white", outline="#77736d", width=2)
            path = RESULTS / f"manual-panel-{i + 1}.png"
            image.save(path)
            ep = api.post(f"/comics/{ep['id']}/imports", data={"panel_id": panel["id"], "expected_revision": ep["revision"]},
                          files={"file": (path.name, path.read_bytes(), "image/png")}).raise_for_status().json()
        page = ep["pages"][0]
        for panel in page["panels"]:
            xs, ys = zip(*panel["polygon"])
            x, y, w, h = min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)
            line = panel["lines"][0]
            speaker_x = .72 if line["speaker_ref"] == "lead:1" else .28
            bubble = next(b for b in page["bubbles"] if b["line_id"] == line["id"])
            bw = min(w * .80, 650 / 1702)
            bubble.update(box={"x": max(x + w * .05, min(x + w * speaker_x - bw / 2, x + w * .95 - bw)),
                               "y": y + h * .06, "w": bw, "h": h * .30},
                          tail=[x + w * speaker_x, y + h * .47], position_locked=True)
        response = api.patch(f"/comics/{ep['id']}", json={"expected_revision": ep["revision"], "pages": ep["pages"]})
        ep = response.raise_for_status().json()
        assert [p["lines"] for p in ep["pages"][0]["panels"]] == lines
        (RESULTS / "episode-lettered.json").write_text(json.dumps(ep, ensure_ascii=False, indent=2), encoding="utf-8")
        pre = api.post(f"/comics/{ep['id']}/exports/preflight", json={"format": "png"}).raise_for_status().json()
        print(json.dumps(pre, ensure_ascii=False))


def main():
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("action", choices=("serve", "baseline", "current", "artwork"))
    args = ap.parse_args()
    if Path(os.environ.get("STUDIO_DATA_DIR", "")).resolve() != (ROOT / "data").resolve():
        raise SystemExit("verification requires its isolated STUDIO_DATA_DIR")
    load()  # The app loads credentials normally; never print or copy them to a command or file.
    # Settings edits in the scratch browser must not write the installation's environment file.
    scratch_env = ROOT / "provider.env"
    scratch_env.parent.mkdir(parents=True, exist_ok=True)
    scratch_env.touch(exist_ok=True)
    os.environ["STUDIO_ENV_FILE"] = str(scratch_env)
    settings = load()
    RESULTS.mkdir(parents=True, exist_ok=True)
    if args.action == "artwork":
        artwork()
        return
    transport = CappedTransport(RESULTS, httpx.HTTPTransport())
    with openai.OpenAI(api_key=os.environ.get("GEMINI_API_KEY") or "missing", base_url=llm.GEMINI_URL,
                       timeout=llm.TIMEOUTS["gemini"], max_retries=2,
                       http_client=httpx.Client(transport=transport)) as client:
        class MeasuredExpander(llm.Expander):
            def _hosted(self, provider, translating=False):
                if provider != "gemini" or translating or not os.environ.get("GEMINI_API_KEY"):
                    raise RuntimeError("verification allows only approved Gemini script calls with a configured key")
                return client

            def generate_structured(self, messages, provider, model, schema, context=None):
                if (provider, model) != ("gemini", MODEL):
                    raise RuntimeError("unapproved verification provider or model")
                result, usage = super().generate_structured(messages, provider, model, schema, context)
                with record_lock:
                    records.append({"schema": schema.__name__, "messages": messages,
                                    "answer": result.model_dump(mode="json") if result else None, "usage": usage})
                    (RESULTS / f"{args.action}-calls.json").write_text(
                        json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
                return result, usage

        record_path = RESULTS / f"{args.action}-calls.json"
        records = json.loads(record_path.read_text(encoding="utf-8")) if record_path.exists() else []
        record_lock = threading.Lock()
        if args.action == "serve":
            llm.Expander = MeasuredExpander
            sys.argv = ["studio.server", "--port", "8765"]
            runpy.run_module("studio.server", run_name="__main__")
        else:
            implementation = script
            if args.action == "baseline":
                implementation = types.ModuleType("dialogue_baseline")
                sys.modules[implementation.__name__] = implementation
                source = subprocess.run(["git", "show", "345edf6:backend/studio/comic/script.py"], cwd=REPO_ROOT,
                                        capture_output=True, encoding="utf-8", check=True).stdout
                exec(compile(source, "baseline_script.py", "exec"), implementation.__dict__)
            cases, doc, snap = case_pack()
            usage = implementation.speak(MeasuredExpander(settings), doc, snap, "gemini", MODEL, lambda: None, None)
            rows = [{"case": c["id"], "source": c["source"], "final": p.lines[0].text,
                     "intended_meaning": c["meaning"]} for c, p in zip(cases, doc.panels, strict=True)]
            (RESULTS / f"{args.action}-final.json").write_text(
                json.dumps({"usage": usage, "lines": rows}, ensure_ascii=False, indent=2), encoding="utf-8")
            print(json.dumps({"replay": args.action, "lines": len(rows), "usage": usage}))


if __name__ == "__main__":
    main()
