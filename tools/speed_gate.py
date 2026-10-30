"""The speed quality gate (speed plan 1): the same 8 prompts x 2 seeds at 1 MP rendered through the
running app for each configuration, then compared in one grid with tag adherence, the phase-13
scorer, s/step, panel seconds and peak VRAM.

python tools/speed_gate.py run baseline [--api http://127.0.0.1:8765]
python tools/speed_gate.py run turbo --lora anima-turbo-lora-v0.2.safetensors --steps 10 --cfg 1
python tools/speed_gate.py run cfg-end-0.7 --cfg-end 0.7
python tools/speed_gate.py run int8-2x3 --cfg-end 0.6 --ratio 2:3
python tools/speed_gate.py report baseline fbc-0.08 turbo --out artifacts/speed/gate.png

`run` submits t2i.anima jobs (POST /jobs) one at a time, each with an `origin` whose `requested`
tags make the app read tag adherence from its own tagger, and writes artifacts/speed/gate/<label>.json
with each job's artifact, adherence and timings. Whatever the configuration needs on the server
(STUDIO_STEP_CACHE, a restart) is set before; the label only names it. `report` scores the images
with the provisional comic scorer (cafe_aesthetic, CPU), prints a table against the first label
and writes the grid: a row per prompt and seed, a column per label.
"""

import argparse
import json
import statistics
import sys
import textwrap
import time
import urllib.request
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
from contact_sheet import BG, FG, MUTED, font  # noqa: E402

OUT = Path(__file__).resolve().parents[1] / "artifacts" / "speed" / "gate"
PREFIX = "masterpiece, best quality, score_7, safe, highres, absurdres, year 2025, "
# Agent-written, SFW, chosen to span what panels need: one figure close and full, two figures,
# a lying pose from above, motion, scenery without people, chibi, and monochrome.
PROMPTS = [
    "1girl, solo, upper body, smile, looking at viewer, long hair, silver hair, blue eyes, hooded coat, cherry blossoms, outdoors, blue sky",
    "1boy, solo, full body, standing, short hair, black hair, red eyes, gakuran, hands in pockets, city, street, night, neon lights",
    "2girls, sitting, bench, park, autumn leaves, twintails, blonde hair, ponytail, brown hair, scarf, holding cup, laughing",
    "1girl, solo, from above, lying, on bed, white dress, barefoot, flower, bedroom, sunlight, window, closed eyes",
    "1girl, solo, running, motion blur, sportswear, ponytail, pink hair, green eyes, stadium, sweat, dynamic angle",
    "no humans, scenery, castle, mountain, lake, reflection, sunset, cloud, forest",
    "1girl, solo, chibi, cat ears, maid, maid headdress, apron, holding tray, cake, cafe, open mouth",
    "monochrome, greyscale, 1boy, solo, portrait, glasses, messy hair, serious, suit, necktie, rain",
]
SEEDS = (101, 202)
CELL = 256


def call(api: str, path: str, body: dict | None = None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(api + path, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        raw = r.read()
    return raw if path.endswith("/file") else json.loads(raw)


def request(prompt: str, seed: int, args) -> dict:
    tags = [t.strip() for t in prompt.split(",")]
    return {
        "prompt": PREFIX + prompt, "seed": seed, "steps": args.steps, "cfg": args.cfg, "cfg_end": args.cfg_end, "ratios": [args.ratio],
        "megapixels": 1.0, "batch": 1, "engine": 2,
        "loras": [{"name": args.lora, "strength_model": 1.0, "strength_te": 1.0}] if args.lora else [],
        "origin": {"idea": "speed gate", "provider": "none", "model": "none", "variant": 0, "locked": PREFIX + prompt,
                   "requested": [t.lower().replace(" ", "_") for t in tags]},
    }


def run(args) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    rows = []
    for p, prompt in enumerate(PROMPTS):
        for seed in SEEDS:
            job = call(args.api, "/jobs", {"pipeline": "t2i.anima", "request": request(prompt, seed, args)})
            while job["status"] not in ("done", "failed", "cancelled"):
                time.sleep(1)
                job = call(args.api, f"/jobs/{job['id']}")
            if job["status"] != "done":
                raise SystemExit(f"job {job['id']} {job['status']}: {job.get('error')}")
            [art] = call(args.api, f"/jobs/{job['id']}/artifacts")
            t = job["timings"]
            rows.append({"prompt": p, "seed": seed, "job": job["id"], "artifact": art["id"],
                         "adherence": art["adherence"], "timings": t})
            s = t["phases"].get("sampling", 0)
            print(f"{len(rows):2}/{len(PROMPTS) * len(SEEDS)} #{art['id']} prompt {p} seed {seed}: "
                  f"total {t['total']:.1f}s, sampling {s:.1f}s / {t['steps']} steps, peak {t['peak_vram_gib']} GiB", flush=True)
    (OUT / f"{args.label}.json").write_text(json.dumps({"label": args.label, "api": args.api, "rows": rows}, indent=1))


def points(a: dict | None) -> float | None:
    """Tag adherence in points: found / (found + missed); the tagger's outside tags do not count."""
    if not a or not (a["found"] or a["missed"]):
        return None
    return 100 * len(a["found"]) / (len(a["found"]) + len(a["missed"]))


def report(args) -> None:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
    from studio import settings as settings_mod
    from studio.comic import scoring

    runs = [json.loads((OUT / f"{label}.json").read_text()) for label in args.labels]
    images: dict[tuple[str, int], Image.Image] = {}
    manifest = scoring.manifest(settings_mod.load())
    stats = []
    for r in runs:
        paths = []
        for row in r["rows"]:
            path = OUT / "images" / f"{row['artifact']}.png"
            if not path.is_file():
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(call(r["api"], f"/artifacts/{row['artifact']}/file"))
            paths.append(path)
            with Image.open(path) as im:
                images[r["label"], row["artifact"]] = im.convert("RGB").resize((CELL, CELL), Image.Resampling.LANCZOS)
        scores = [s.value for s in scoring.score_images(paths, manifest)]
        rows = r["rows"]
        sampling = [row["timings"]["phases"]["sampling"] / row["timings"]["steps"] for row in rows]
        stats.append({
            "label": r["label"],
            "adherence": statistics.mean(x for row in rows if (x := points(row["adherence"])) is not None),
            "scorer": statistics.mean(scores),
            "s_step": statistics.median(sampling),
            "panel": statistics.median(row["timings"]["total"] for row in rows),
            "peak": max(row["timings"]["peak_vram_gib"] or 0 for row in rows),
        })
    base = stats[0]
    print(f"{'label':<16}{'adherence':>11}{'Δ':>7}{'scorer':>8}{'s/step':>8}{'panel s':>9}{'peak GiB':>10}")
    for s in stats:
        print(f"{s['label']:<16}{s['adherence']:>11.1f}{s['adherence'] - base['adherence']:>+7.1f}{s['scorer']:>8.3f}"
              f"{s['s_step']:>8.3f}{s['panel']:>9.1f}{s['peak']:>10.2f}")
    (OUT / "report.json").write_text(json.dumps(stats, indent=1))

    left, head = 300, 64
    sheet = Image.new("RGB", (left + CELL * len(runs), head + CELL * len(runs[0]["rows"])), BG)
    d = ImageDraw.Draw(sheet)
    for c, (r, s) in enumerate(zip(runs, stats)):
        x = left + c * CELL
        d.text((x + 6, 6), r["label"], fill=FG, font=font(16))
        d.text((x + 6, 28), f"adh {s['adherence']:.1f} · sc {s['scorer']:.2f}", fill=MUTED, font=font(13))
        d.text((x + 6, 44), f"{s['s_step']:.3f} s/step · {s['panel']:.1f} s", fill=MUTED, font=font(13))
        for i, row in enumerate(r["rows"]):
            sheet.paste(images[r["label"], row["artifact"]], (x, head + i * CELL))
    for i, row in enumerate(runs[0]["rows"]):
        text = f"#{row['prompt']} seed {row['seed']}\n" + "\n".join(textwrap.wrap(PROMPTS[row["prompt"]], 36))
        d.multiline_text((8, head + i * CELL + 8), text, fill=FG, font=font(13), spacing=3)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(args.out)
    print(f"grid: {args.out}")


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("label")
    r.add_argument("--api", default="http://127.0.0.1:8765")
    r.add_argument("--steps", type=int, default=30)
    r.add_argument("--cfg", type=float, default=4.5)
    r.add_argument("--cfg-end", type=float, default=1.0, help="the fraction of the steps CFG runs on (speed plan 2)")
    r.add_argument("--lora", help="a LoRA under the server's loras_dir, at strength 1")
    r.add_argument("--ratio", default="1:1", help="at 1 MP: 2:3 is 832x1248, 16:9 1360x768 (speed plan 3)")
    p = sub.add_parser("report")
    p.add_argument("labels", nargs="+")
    p.add_argument("--out", type=Path, default=OUT / "grid.png")
    args = ap.parse_args()
    run(args) if args.cmd == "run" else report(args)


if __name__ == "__main__":
    main()
