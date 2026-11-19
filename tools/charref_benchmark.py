"""MOSS plan 2: how well does MOSS Base with CharRef v2 follow one reference picture, against Anima?

Through the running app (a scratch data dir: agent-written sheets, prompts and images only), for
three synthetic characters whose sheets differ in hair colour, hair length and eye colour:

    1. three fresh MOSS Base character scenes, each redrawn through Anima and bound to its sheet;
    2. four scenes at one fixed seed, each rendered twice with the character's chip on:
       MOSS Base, where the chip lends the reference to CharRef (prompt = prefix, scene, the
       sheet's tags), and Anima with the sheet's tags and LoRAs (the same scene and tags, no picture).

Each result's PixAI tags (GET /artifacts/{id}/tags) are compared with its reference's on hair
colour, hair length, eye colour and character tags: a cell's match share is the share of the
reference's tags in those groups that the result has too.

    python tools/charref_benchmark.py run --out artifacts/charref-benchmark [--api http://127.0.0.1:8765]

`run` resumes where it stopped (state.json) and writes renders.json, charref-report.json and
contact-sheet.png (a row per character and scene: reference | MOSS + CharRef | Anima, the prompt
and the tag matches written in).
"""

import argparse
import hashlib
import uuid
import io
import json
import re
import statistics
import textwrap
import time
import urllib.request
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageDraw
from staging_benchmark import Vram, call, font, wait
from image_benchmark import ROOT, prepare

CHARACTER = 4  # studio/engine/tags.py: PixAI's character category
SEED = 20261029
RATIO, MEGAPIXELS = "13:19", 832 * 1216 / 1024**2  # 832×1216, the card's examples' size
# Agent-written, original characters: one hair colour, one hair length, one eye colour each, apart.
CHARACTERS = {
    "Hina": "1girl, solo, pink hair, long hair, twintails, yellow eyes, sailor collar, white shirt, blue skirt, red neckerchief",
    "Kaito": "1boy, solo, black hair, short hair, red eyes, black jacket, white shirt, silver necklace",
    "Lena": "1girl, solo, blonde hair, medium hair, blue eyes, hair ribbon, green dress, white cardigan",
}
REFERENCE_SCENES = {
    "Hina": "tying a blue ribbon to a parcel at a post office counter, shelves behind her",
    "Kaito": "sorting sheet music beside a piano in a sunlit rehearsal room",
    "Lena": "carrying a basket of pears past the open shutters of a fruit shop",
}
SCENES = {
    "library": "sitting at a desk in a library, reading a book, bookshelves, indoors, warm lighting, upper body",
    "rooftop": "standing on a rooftop at sunset, wind, city skyline, orange sky, cowboy shot",
    "beach": "walking on a beach, ocean, blue sky, summer, full body",
    "kitchen": "cooking in a kitchen, holding a ladle, steam, indoors, from side, upper body",
}
ENGINES = ("moss", "anima")
COLOURS = {"aqua", "black", "blonde", "blue", "brown", "green", "grey", "light_blue", "light_brown", "light_green",
           "light_purple", "orange", "pink", "purple", "red", "silver", "white", "yellow"}  # fmt: skip
LENGTHS = {"very_short_hair", "short_hair", "medium_hair", "long_hair", "very_long_hair", "absurdly_long_hair"}
GROUPS = ("hair_colour", "hair_length", "eye_colour", "character")


def group(tag: str, category: int) -> str | None:
    """Which compared group a PixAI tag is in, None for the rest."""
    if category == CHARACTER:
        return "character"
    if tag in LENGTHS:
        return "hair_length"
    if (m := re.fullmatch(r"(.+)_(hair|eyes)", tag)) and m.group(1) in COLOURS:
        return "hair_colour" if m.group(2) == "hair" else "eye_colour"
    return None


def compared(api: str, artifact: int) -> dict[str, list[str]]:
    """The artifact's PixAI tags in each compared group (tagged on first request)."""
    out = {g: [] for g in GROUPS}
    for t in call(api, "GET", f"/artifacts/{artifact}/tags"):
        name = t["tag"].replace(" ", "_")
        if (g := group(name, t["category"])) is not None:
            out[g].append(name)
    return out


def match(ref: dict[str, list[str]], got: dict[str, list[str]]) -> dict:
    """The reference's compared tags the result has, per group and in all."""
    want = [(g, t) for g in GROUPS for t in ref[g]]
    hit = [(g, t) for g, t in want if t in got[g]]
    return {"wanted": len(want), "matched": len(hit), "share": round(len(hit) / len(want), 3) if want else None,
            "missed": [t for g, t in want if (g, t) not in hit],
            "extra": [t for g in GROUPS for t in got[g] if t not in ref[g]]}  # fmt: skip


def job(api: str, pipeline: str, request: dict) -> tuple[int, float]:
    """One job through the queue: its artifact and its created-to-finished seconds."""
    j = wait(api, call(api, "POST", "/jobs", {"pipeline": pipeline, "request": request})["id"], timeout=3600)
    took = datetime.fromisoformat(j["finished_at"]) - datetime.fromisoformat(j["created_at"])
    [art] = [a for a in call(api, "GET", f"/jobs/{j['id']}/artifacts") if a["kind"] == "image"]
    return art["id"], round(took.total_seconds(), 1)


def setup(api: str, state: dict, out: Path, save) -> None:
    """Generate three references in the scratch Studio and bind each to its character."""
    settings = call(api, "GET", "/settings")
    data = Path(next(s["running"] for s in settings if s["name"] == "STUDIO_DATA_DIR")).resolve()
    if not data.is_relative_to((ROOT / "artifacts").resolve()):
        raise ValueError("CharRef benchmarks require a scratch Studio under artifacts")
    if state["characters"] and "source_run" not in state:
        raise ValueError("This output contains a historical benchmark. Choose a new output directory.")
    state.setdefault("source_run", "charref-" + uuid.uuid4().hex)
    save()
    recipes = []
    for name, tags in CHARACTERS.items():
        scene = REFERENCE_SCENES[name]
        recipes.append({"name": name.lower(), "prompt": f"A medium-wide anime film still of {tags}. The character is {scene}.",
                        "tags": f"{tags}, {scene}, medium wide shot"})
    recipe_file = out / "reference-scenes.json"
    recipe_file.write_text(json.dumps(recipes, indent=2), encoding="utf-8")
    folder, rows = prepare(state["source_run"], recipe_file, api, data)
    jobs = json.loads((folder / "jobs.json").read_bytes())
    for (name, tags), row in zip(CHARACTERS.items(), rows, strict=True):
        reference = row["anima"]["artifact"]
        with urllib.request.urlopen(f"{api}/artifacts/{reference}/file", timeout=30) as response:
            if hashlib.sha256(response.read()).hexdigest() != row["anima"]["sha256"]:
                raise ValueError("The reference artifact changed in this scratch Studio")
        c = state["characters"].setdefault(name, {})
        if "id" not in c:
            c["id"] = call(api, "POST", "/characters", {"name": name, "tags": tags})["id"]
            save()
        if "reference" not in c:
            call(api, "PATCH", f"/characters/{c['id']}", {"references": [reference]})
            c["reference"] = reference
            c["seconds"] = sum(jobs[f"{row['name']}-{stage}"]["timings"]["total"] for stage in ("t2i.moss", "i2i.anima"))
            print(f"{name}: reference #{c['reference']} in {c['seconds']} s", flush=True)
            save()


def render(api: str, state: dict, engine: str, save) -> None:
    """Every character × scene on one engine, with the character's chip; one at a time."""
    for name, c in state["characters"].items():
        for scene, prompt in SCENES.items():
            key = f"{name}/{scene}/{engine}"
            if key in state["renders"]:
                continue
            req = {"prompt": prompt, "characters": [c["id"]], "ratios": [RATIO], "megapixels": MEGAPIXELS, "seed": SEED}
            pipeline = "t2i.moss" if engine == "moss" else "t2i.anima"
            if engine == "moss":
                req["variant"] = "base"
            art, seconds = job(api, pipeline, req)
            ran = json.loads(call(api, "GET", f"/artifacts/{art}")["request_json"])
            state["renders"][key] = {"image_id": art, "seconds": seconds, "prompt": ran["prompt"], "reference": ran.get("reference")}
            print(f"{key}: #{art} in {seconds} s", flush=True)
            save()


def collect(api: str, state: dict) -> list[dict]:
    rows = []
    refs = {name: compared(api, c["reference"]) for name, c in state["characters"].items()}
    for key, r in state["renders"].items():
        name, scene, engine = key.split("/")
        got = compared(api, r["image_id"])
        rows.append({"key": key, "character": name, "scene": scene, "engine": engine, **r,
                     "reference_tags": refs[name], "tags": got, **match(refs[name], got)})  # fmt: skip
    return rows


def report(rows: list[dict], state: dict) -> dict:
    out = {"cells": {r["key"]: {k: r[k] for k in ("share", "matched", "wanted", "missed", "extra", "seconds")} for r in rows}}
    for engine in ENGINES:
        mine = [r for r in rows if r["engine"] == engine]
        shares = [r["share"] for r in mine if r["share"] is not None]
        by_group = {}
        for g in GROUPS:
            want = sum(len(r["reference_tags"][g]) for r in mine)
            hit = sum(1 for r in mine for t in r["reference_tags"][g] if t in r["tags"][g])
            by_group[g] = round(hit / want, 3) if want else None
        secs = [r["seconds"] for r in mine]
        out[engine] = {"cells": len(mine), "mean_share": round(statistics.mean(shares), 3) if shares else None,
                       "by_group": by_group, "seconds_median": statistics.median(secs) if secs else None,
                       "seconds": sorted(secs)}  # fmt: skip
    out["references"] = {n: {"image_id": c["reference"], "seconds": c["seconds"]} for n, c in state["characters"].items()}
    out["vram_peak_mib"], out["vram_total_mib"] = state.get("vram_peak_mib"), state.get("vram_total_mib")
    return out


def image(api: str, id: int, box: tuple[int, int]) -> Image.Image:
    with urllib.request.urlopen(f"{api}/artifacts/{id}/file", timeout=30) as r:
        im = Image.open(io.BytesIO(r.read())).convert("RGB")
    im.thumbnail(box)
    return im


def sheet(api: str, rows: list[dict], state: dict, path: Path) -> None:
    """A row per character and scene: reference | MOSS + CharRef | Anima, and the text column."""
    w, h, pad, text = 260, 380, 10, 560
    by = {r["key"]: r for r in rows}
    order = [(n, s) for n in CHARACTERS for s in SCENES]
    out = Image.new("RGB", (pad + 3 * (w + pad) + text, 50 + len(order) * (h + 34 + pad)), (23, 23, 23))
    d, big, small = ImageDraw.Draw(out), font(20), font(15)
    d.text((pad, 12), f"CharRef benchmark, seed {SEED}, 832×1216. Columns: reference | MOSS Base + CharRef v2 | Anima (sheet tags)",
           fill=(250, 250, 250), font=big)  # fmt: skip
    y = 50
    for name, scene in order:
        moss, anima = by.get(f"{name}/{scene}/moss"), by.get(f"{name}/{scene}/anima")
        ref = state["characters"][name]["reference"]
        for i, (label, art) in enumerate((("reference", ref), ("MOSS + CharRef", moss and moss["image_id"]), ("Anima", anima and anima["image_id"]))):
            x = pad + i * (w + pad)
            if art is not None:
                out.paste(image(api, art, (w, h)), (x, y))
            r = moss if i == 1 else anima if i == 2 else None
            score = f" · {r['matched']}/{r['wanted']} · {r['seconds']} s" if r else f" #{ref}"
            d.text((x, y + h + 4), f"{label}{score}", fill=(250, 250, 250), font=small)
        tx = pad + 3 * (w + pad)
        lines = [f"{name} / {scene}", ""]
        for r, label in ((moss, "MOSS"), (anima, "Anima")):
            if r:
                lines += [f"{label} prompt:", *textwrap.wrap(r["prompt"], 64), f"missed: {', '.join(r['missed']) or '-'}",
                          f"extra: {', '.join(r['extra']) or '-'}", ""]  # fmt: skip
        d.multiline_text((tx, y), "\n".join(lines), fill=(200, 200, 200), font=small, spacing=3)
        y += h + 34 + pad
    out.save(path)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", choices=("run",))
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--api", default="http://127.0.0.1:8765")
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    path = a.out / "state.json"
    state = json.loads(path.read_text()) if path.exists() else {"characters": {}, "renders": {}}

    def save():
        path.write_text(json.dumps(state, indent=1))

    vram = Vram()
    began = time.monotonic()
    setup(a.api, state, a.out, save)
    for engine in ENGINES:  # one family at a time: MOSS and Anima never wait beside each other
        render(a.api, state, engine, save)
    vram.stop.set()
    state["vram_peak_mib"] = max(state.get("vram_peak_mib") or 0, vram.peak)
    state["vram_total_mib"] = getattr(vram, "total", None)
    save()
    rows = collect(a.api, state)
    (a.out / "renders.json").write_text(json.dumps(rows, indent=1, ensure_ascii=False))
    rep = report(rows, state)
    (a.out / "charref-report.json").write_text(json.dumps(rep, indent=1, ensure_ascii=False))
    sheet(a.api, rows, state, a.out / "contact-sheet.png")
    print(json.dumps({e: rep[e] for e in ENGINES} | {"vram_peak_mib": rep["vram_peak_mib"],
                                                     "minutes": round((time.monotonic() - began) / 60, 1)}, indent=1))  # fmt: skip


if __name__ == "__main__":
    main()
