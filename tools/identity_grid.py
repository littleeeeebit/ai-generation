"""Comic plan 24: does SnapRef keep the phase-23 leads (하나, 미나) the same people on Anima?

Through the running app (a scratch data dir: agent-written sheets, prompts and images only):

    1. each lead's reference, drawn by the sheet's '참고 그림 만들기' route (POST /characters/{id}/reference);
    2. one fixed script of four panels from the phase-23 rainy-café situation (each lead alone, then
       both, staged with the phase 19.5 hint sentence), each at the same two seeds, under each condition:
       `tags` (no picture), `snapref` (the stitched references, strength 0) and `guided`
       (the same with ref guidance 6.0).

Two agreements per render, both PixAI tags (tagger.adherence):
- `sheet`: the comic's own check (studio.comic.identity), the share of the leads' identity tags (hair,
  eyes, outfit nouns the prompt asks for) the render shows. The prompt asks for them too, so tags only
  is expected near its ceiling here.
- `reference`: the share of the identity tags the tagger reads on the leads' references (the same
  categories: hair, eyes, outfit, so a pink cardigan or black pantyhose the sheet never named) the
  render shows. What SnapRef is for; the plan's margin is on it.
Seconds per candidate are the job's own timing total without tagging; peak VRAM is the job's
allocated peak and the card's (nvidia-smi, every process).

    python tools/identity_grid.py run --out artifacts/identity24/grid [--api http://127.0.0.1:8765] [--label 2.9b]

`run` resumes where it stopped (state.json) and writes report.json and grid.png (a row per panel and
seed: the prompt and each condition's render with its agreement and misses written in).
"""

import argparse
import json
import statistics
import textwrap
import time
from pathlib import Path

from charref_benchmark import image
from PIL import Image, ImageDraw
from staging_benchmark import Vram, call, font, wait

from studio import settings as settings_mod
from studio.comic import identity
from studio.engine import tags

SEEDS = (20261102, 20261103)
MEGAPIXELS = 1.0
GUIDANCE = 6.0
MARGIN = 0.10  # plan 24: SnapRef passes at mean reference agreement >= tags only + MARGIN ...
SHEET_LOSS = 0.05  # ... and mean sheet agreement no lower than tags only - SHEET_LOSS
LEADS = {
    "하나": "1girl, short black hair, bob cut, school uniform, red ribbon",
    "미나": "1girl, long blonde hair, ponytail, green eyes, cardigan",
}
PLACE = "cafe, indoors, window, rain, wooden table, warm lighting"
# Mina offers the umbrella and speaks first, so she stands on the right (phase 19.5).
HINT = "The girl with long blonde hair stands on the right; the girl with short black hair stands on the left."
PANELS = {
    "hana-window": (["하나"], "3:4", f"1girl, solo, {LEADS['하나']}, standing by the window, looking outside, worried, cowboy shot, {PLACE}"),
    "mina-umbrella": (["미나"], "3:4", f"1girl, solo, {LEADS['미나']}, holding umbrella, folded umbrella, smile, upper body, {PLACE}"),
    "offer": (["하나", "미나"], "4:3", (f"2girls, {LEADS['하나']}, {LEADS['미나']}, offering umbrella, holding umbrella, "
                                       f"surprised, cowboy shot, {PLACE}. {HINT}")),
    "laugh": (["하나", "미나"], "4:3", (f"2girls, {LEADS['하나']}, {LEADS['미나']}, laughing, smile, closed eyes, upper body, "
                                       f"{PLACE}. {HINT}")),
}  # fmt: skip
CONDITIONS = ("tags", "snapref", "guided")
# Staging order right to left is 미나, 하나; the stitched picture runs left to right.
ORDER = ("하나", "미나")


def drawing(timings: dict) -> float:
    """A job's seconds without the auto-tagging of its saved image (the gallery's, not the render's)."""
    return round(timings["total"] - timings["phases"].get("tagging", 0.0), 1)


def setup(api: str, state: dict, save) -> None:
    for name, sheet in LEADS.items():
        c = state["leads"].setdefault(name, {})
        if "id" not in c:
            c["id"] = call(api, "POST", "/characters", {"name": name, "tags": sheet})["id"]
            save()
        if "reference" not in c:
            j = wait(api, call(api, "POST", f"/characters/{c['id']}/reference")["id"], timeout=1800)
            [row] = [r for r in call(api, "GET", "/characters") if r["id"] == c["id"]]
            c["reference"], c["seconds"] = row["references"][0], drawing(j["timings"])
            print(f"{name}: reference #{c['reference']} in {c['seconds']} s", flush=True)
            save()


def request(state: dict, panel: str, condition: str, seed: int) -> dict:
    leads, ratio, prompt = PANELS[panel]
    req = {"prompt": prompt, "ratios": [ratio], "megapixels": MEGAPIXELS, "seed": seed}
    if condition != "tags":
        req["snapref"] = {"images": [state["leads"][n]["reference"] for n in ORDER if n in leads]}
        if condition == "guided":
            req["snapref"]["guidance"] = GUIDANCE
    return req


def render(api: str, state: dict, label: str, save) -> None:
    for condition in CONDITIONS:
        for panel in PANELS:
            for seed in SEEDS:
                key = f"{label}/{condition}/{panel}/{seed}"
                if key in state["renders"]:
                    continue
                j = wait(api, call(api, "POST", "/jobs", {"pipeline": "t2i.anima", "request": request(state, panel, condition, seed)})["id"],
                         timeout=3600)  # fmt: skip
                [art] = [a for a in call(api, "GET", f"/jobs/{j['id']}/artifacts") if a["kind"] == "image"]
                t = j["timings"]
                state["renders"][key] = {"image_id": art["id"], "seconds": drawing(t), "peak_vram_gib": t.get("peak_vram_gib"),
                                         "phases": t["phases"], "notes": t.get("notes", [])}  # fmt: skip
                print(f"{key}: #{art['id']} in {drawing(t)} s, {t.get('peak_vram_gib')} GiB", flush=True)
                save()


def found(api: str, artifact: int) -> set[str]:
    return {t["tag"].replace(" ", "_") for t in call(api, "GET", f"/artifacts/{artifact}/tags")}


def agreement(api: str, state: dict, settings) -> dict:
    d = tags.load(settings.tags_path)
    vocabulary = frozenset(json.loads((settings.tagger_dir / "config.json").read_text(encoding="utf-8"))["tags"])
    # A reference's identity tags: what the tagger reads on it, in the check's categories.
    seen = {n: sorted(t for t in found(api, c["reference"]) if d.types.get(t) == tags.GENERAL and identity._kept(t))
            for n, c in state["leads"].items()}  # fmt: skip
    state["reference_tags"] = seen
    out = {}
    for key, r in state["renders"].items():
        _, _, panel, _ = key.split("/")
        leads, _, prompt = PANELS[panel]
        got = found(api, r["image_id"])
        out[key] = {"sheet": identity.check(identity.tags_of([LEADS[n] for n in leads], prompt, d), got, vocabulary),
                    "reference": identity.check(list(dict.fromkeys(t for n in leads for t in seen[n])), got, vocabulary)}  # fmt: skip
    return out


def report(state: dict, checked: dict, label: str) -> dict:
    out = {"label": label, "seeds": SEEDS, "megapixels": MEGAPIXELS, "guidance": GUIDANCE, "threshold": identity.THRESHOLD,
           "margin": MARGIN, "sheet_loss": SHEET_LOSS, "reference_tags": state.get("reference_tags"),
           "references": {n: {k: c[k] for k in ("reference", "seconds")} for n, c in state["leads"].items()}}  # fmt: skip
    for condition in CONDITIONS:
        keys = [k for k in state["renders"] if k.startswith(f"{label}/{condition}/")]
        if not keys:
            continue
        secs = [state["renders"][k]["seconds"] for k in keys]
        mean = lambda m, ks: round(statistics.mean(checked[k][m]["agreement"] for k in ks), 3)
        out[condition] = {
            "mean_sheet": mean("sheet", keys),
            "mean_reference": mean("reference", keys),
            "sheet_agreeing": f"{sum(identity.agrees(checked[k]['sheet']) for k in keys)}/{len(keys)}",
            "per_panel": {p: {m: mean(m, [k for k in keys if f"/{p}/" in k]) for m in ("sheet", "reference")} for p in PANELS},
            "seconds_median": statistics.median(secs),
            "peak_vram_gib": max(state["renders"][k]["peak_vram_gib"] or 0 for k in keys),
            "notes": sorted({n for k in keys for n in state["renders"][k]["notes"]}),
        }
    base = out.get("tags")
    for condition in CONDITIONS[1:]:
        if base and condition in out:
            c = out[condition]
            c["passes"] = (c["mean_reference"] >= base["mean_reference"] + MARGIN
                           and c["mean_sheet"] >= base["mean_sheet"] - SHEET_LOSS)  # fmt: skip
    out["vram_card_peak_mib"], out["vram_card_total_mib"] = state.get("vram_peak_mib"), state.get("vram_total_mib")
    return out


def grid(api: str, state: dict, checked: dict, label: str, path: Path) -> None:
    w, h, pad, text = 340, 300, 10, 380
    rows = [(p, s) for p in PANELS for s in SEEDS]
    out = Image.new("RGB", (pad + text + 3 * (w + pad), 60 + (h + pad) + len(rows) * (h + 40 + pad)), (23, 23, 23))
    d, big, small = ImageDraw.Draw(out), font(20), font(14)
    d.text((pad, 12), f"Plan 24 identity grid ({label}), {MEGAPIXELS} MP, threshold {identity.THRESHOLD}. "
                      f"Columns: tags only | SnapRef | SnapRef + ref guidance {GUIDANCE}", fill=(250, 250, 250), font=big)  # fmt: skip
    y = 50
    for i, n in enumerate(ORDER):
        out.paste(image(api, state["leads"][n]["reference"], (w, h)), (pad + text + i * (w + pad), y))
        d.text((pad + text + i * (w + pad), y + h - 18), f"{n} reference: {LEADS[n]}", fill=(255, 80, 80), font=small)
    d.multiline_text((pad, y), "References, drawn by\n'참고 그림 만들기'", fill=(200, 200, 200), font=small)
    y += h + pad
    for panel, seed in rows:
        d.multiline_text((pad, y), "\n".join([f"{panel} · seed {seed}", *textwrap.wrap(PANELS[panel][2], 46)]),
                         fill=(200, 200, 200), font=small, spacing=3)  # fmt: skip
        for i, condition in enumerate(CONDITIONS):
            key, x = f"{label}/{condition}/{panel}/{seed}", pad + text + i * (w + pad)
            if key not in state["renders"]:
                continue
            r, c = state["renders"][key], checked[key]
            out.paste(image(api, r["image_id"], (w, h)), (x, y))
            colour = (120, 230, 120) if identity.agrees(c["sheet"]) else (255, 110, 110)
            d.text((x, y + h + 2), f"sheet {c['sheet']['agreement']:.0%} · ref {c['reference']['agreement']:.0%} · {r['seconds']} s",
                   fill=colour, font=small)  # fmt: skip
            d.text((x, y + h + 19), f"ref missed: {', '.join(c['reference']['missed']) or '-'}"[:52], fill=(200, 200, 200), font=small)
        y += h + 40 + pad
    out.save(path)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", choices=("run",))
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--api", default="http://127.0.0.1:8765")
    ap.add_argument("--label", default="2.9b", help="the checkpoint the server runs; renders are kept per label")
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    path = a.out / "state.json"
    state = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"leads": {}, "renders": {}}

    def save():
        path.write_text(json.dumps(state, indent=1, ensure_ascii=False), encoding="utf-8")

    vram, began = Vram(), time.monotonic()
    setup(a.api, state, save)
    render(a.api, state, a.label, save)
    vram.stop.set()
    state["vram_peak_mib"] = max(state.get("vram_peak_mib") or 0, vram.peak)
    state["vram_total_mib"] = getattr(vram, "total", None)
    save()
    checked = agreement(a.api, state, settings_mod.load())
    rep = report(state, checked, a.label) | {"cells": checked, "minutes": round((time.monotonic() - began) / 60, 1)}
    (a.out / f"report-{a.label}.json").write_text(json.dumps(rep, indent=1, ensure_ascii=False), encoding="utf-8")
    grid(a.api, state, checked, a.label, a.out / f"grid-{a.label}.png")
    print(json.dumps({k: v for k, v in rep.items() if k != "cells"}, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
