"""Tag expansion eval: the committed ideas of tools/eval_expand/ideas.json, scored against the Gelbooru
dictionary only (no GPU, no image).

    python tools/eval_expand.py record --provider deepseek --model deepseek-flash
    python tools/eval_expand.py score tools/eval_expand/runs/*.json

`record` makes the real calls through the app's Expander, as a job would: per idea a Korean one
translated first, then one expansion of --n variants with empty locked tags (and the adapter's one retry when the first answer does not
validate), then, for the tags still unknown after the fixer, the repair call. It stores the answers,
the offers, the picks, seconds and tokens in tools/eval_expand/runs/<provider>-<model>.json.

`score` reads only those files and the dictionary, so it reruns offline whenever the tag module
changes. The no-repair rows always follow the current module. The repair rows rest on the
recorded offers and the picks made from them, so `score` recomputes every offer: one that differs
marks the repair row stale and is named on stderr, and that run is recorded again. Per run it
prints two rows, without and with the repair round:

- schema: ideas whose first answer validated with the right count (without the retry)
- hit / fixed / repaired / unknown: of every tag the LLM wrote; unknown is what the pipeline drops
  for not being a usable dictionary tag (not in it, or deprecated), and an artist tag is a hit it
  still drops; rare: kept tags under tags.FLOOR posts
- char + series: variants of a named idea whose every expected character and series lands with
  the right type; rating: variants with the idea's rating
- s / call: the expansion call, plus a Korean idea's translation before it; the repair row adds
  the repair call's mean over every idea
- $ / 1k ideas: from the tokens at each call's list price (DeepSeek at its peak rate); a
  translation at its translator model's price

    python tools/eval_expand.py render --provider deepseek --model deepseek-flash [--api URL]
    python tools/eval_expand.py adherence tools/eval_expand/runs/render-*.json

`render` draws SUBSET through the running app (t2i.anima with the idea to expand, one image each,
the same seed for every provider) and stores each image's adherence: the requested general and
character tags PixAI found in it, as the queue stored them. `adherence` prints a row per run:
found / in PixAI's vocabulary pooled over the images, the per-image mean, and the share of the
requested tags outside that vocabulary (not counted). `tools/contact_sheet.py` with the printed
ids draws the grid (idea, prompt, render, missed tags).
"""

import argparse
import json
import sys
import time
import urllib.request
from pathlib import Path

from pydantic import ValidationError
from studio import settings as settings_mod
from studio.engine import tags
from studio.engine.llm import Expander, ExpandError, Variant, Variants, expand_messages, has_hangul

HERE = Path(__file__).parent / "eval_expand"
# USD per million tokens in / out: Gemini's list prices (phase 3 plan); DeepSeek's cache-miss peak
# rate (api-docs.deepseek.com, read 2026-10-28; off-peak is half).
PRICES = {"gemini-3.5-flash-lite": (0.30, 2.50), "gemini-3.1-flash-lite": (0.25, 1.50), "deepseek-flash": (0.30, 1.20)}
# The ideas `render` draws: safe-rated only, so the grid opens anywhere; one character, two, Korean
# and no character at all. Eight per provider keep a run near ten minutes on this machine.
SUBSET = ("miku-stage", "frieren-grimoire", "ko-rem-maid", "multi-rem-ram", "ko-multi-anya-loid",
          "cat-window", "knight-campfire", "ko-neon-umbrella")
SEED = 20261028


def ideas() -> list[dict]:
    return json.loads((HERE / "ideas.json").read_text(encoding="utf-8"))


def check_set(d: tags.Dictionary, items: list[dict]) -> None:
    """Every expected character and series is in the dictionary with its type."""
    for it in items:
        for want, kind in [*((c, tags.CHARACTER) for c in it["characters"]), *((s, tags.COPYRIGHT) for s in it["series"])]:
            if d.types.get(tags.normalise(want)) != kind:
                raise SystemExit(f"{it['id']}: {want!r} is not a type {kind} tag in the dictionary")


def timed(ex: Expander, messages, provider, model, schema):
    start = time.monotonic()
    try:
        out, usage = ex.generate_structured(messages, provider, model, schema)
        error = None
    except ValidationError:  # billed all the same: the usage was logged before the answer was checked
        out, usage, error = None, ex.last_usage, "invalid"
    except ExpandError as e:
        out, usage, error = None, ex.last_usage, str(e)
    return out, {"seconds": round(time.monotonic() - start, 2), "usage": usage, "error": error}


def record(args) -> None:
    s = settings_mod.load()
    d = tags.load(s.tags_path)
    items = ideas()
    check_set(d, items)
    ex = Expander(s)
    out_path = args.out or HERE / "runs" / f"{args.provider}-{args.model}.json"
    rows = []
    for it in items:
        idea, translation = it["idea"], None
        if has_hangul(idea):
            ex.last_usage, error, start = None, None, time.monotonic()
            try:
                idea = ex.translate(idea)
            except ExpandError as e:  # as anima_base.english: a hosted expander reads the Korean as written
                if args.provider == "local":
                    raise
                error = str(e)
            # Billed by the translator's own model (in its usage), blocked answers included
            translation = {"seconds": round(time.monotonic() - start, 2), "usage": ex.last_usage, "error": error}
        messages = expand_messages("", idea, args.n)
        calls, variants = [], None
        for _ in range(2):  # the adapter's one retry
            out, call = timed(ex, messages, args.provider, args.model, Variants)
            calls.append(call)
            if out is not None and len(out.variants) == args.n:
                variants = [v.model_dump() for v in out.variants]
                break
        row = {"id": it["id"], "idea_en": idea if idea != it["idea"] else None, "translation": translation,
               "calls": calls, "variants": variants, "offers": {}, "picks": {}, "repair": None}
        if variants:
            row["offers"] = tags.offers(d, written(variants))
        if row["offers"]:
            start = time.monotonic()
            try:
                picks, usage = ex.repair(idea, row["offers"], args.provider, args.model)
                row["picks"], row["repair"] = picks, {"seconds": round(time.monotonic() - start, 2), "usage": usage}
            except ExpandError as e:
                row["repair"] = {"seconds": round(time.monotonic() - start, 2), "usage": ex.last_usage,
                                 "error": str(e)}
        rows.append(row)
        print(f"{it['id']}: {'ok' if variants else 'failed'}, {len(row['offers'])} offered, {len(row['picks'])} repaired",
              file=sys.stderr)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps({"provider": args.provider, "model": args.model, "n": args.n, "rows": rows},
                                   ensure_ascii=False, indent=1), encoding="utf-8")
    print(out_path)


def written(variants: list[dict]) -> list[str]:
    """Every tag the stored variants wrote, as the pipeline checks them."""
    return [t for v in variants for t in Variant.model_validate(v).tags()]


def cost(model: str, usage: dict | None) -> float:
    if not usage or model not in PRICES:
        return 0.0
    pin, pout = PRICES[model]
    return ((usage["tokens_in"] or 0) * pin + (usage["tokens_out"] or 0) * pout) / 1e6


def stale_offers(d: tags.Dictionary, row: dict) -> list[str]:
    """The tags whose offer the current tag module would make differently from the recorded one.
    The picks answered the recorded offer, so a repair row resting on a stale one describes an
    earlier pipeline."""
    if not row["variants"]:
        return []
    fresh = tags.offers(d, written(row["variants"]))
    return sorted(t for t in fresh.keys() | row["offers"].keys() if fresh.get(t) != row["offers"].get(t))


def score_run(d: tags.Dictionary, run: dict, items: dict, repair: bool) -> dict:
    n, model = run["n"], run["model"]
    k = {"hit": 0, "fixed": 0, "repaired": 0, "unknown": 0, "rare": 0, "total": 0}
    named = named_ok = rating_ok = 0
    valid = 0
    seconds, dollars = [], 0.0
    stale = 0
    for row in run["rows"]:
        it = items[row["id"]]
        stale += len(stale_offers(d, row)) if repair else 0
        first = row["calls"][0]
        valid += first["error"] is None and row["variants"] is not None and len(row["calls"]) == 1
        seconds.append(first["seconds"])
        dollars += sum(cost(model, c["usage"]) for c in row["calls"])
        if t := row.get("translation"):  # every Korean idea's, before its expansion, at the translator's price
            seconds[-1] += t["seconds"]
            dollars += cost((t["usage"] or {}).get("model"), t["usage"])
        if repair and row["repair"]:
            seconds[-1] += row["repair"]["seconds"]
            dollars += cost(model, row["repair"]["usage"])
        if it["characters"]:
            named += n
        for v in row["variants"] or []:
            wrote = written([v])
            c = tags.check(d, wrote, row["picks"] if repair else None)
            k["total"] += sum(1 for t in wrote if tags.normalise(t))
            k["fixed"] += len(c.fixed)
            k["repaired"] += len(c.repaired)
            k["unknown"] += len(c.repairable())
            k["rare"] += len(c.rare)
            rating_ok += v["rating"] == it["rating"]
            if it["characters"]:
                chars = {tags.normalise(t) for t in c.by_type.get(tags.CHARACTER, [])}
                series = {tags.normalise(t) for t in c.by_type.get(tags.COPYRIGHT, [])}
                named_ok += ({tags.normalise(t) for t in it["characters"]} <= chars
                             and {tags.normalise(t) for t in it["series"]} <= series)
    k["hit"] = k["total"] - k["fixed"] - k["repaired"] - k["unknown"]
    ideas_n = len(run["rows"])
    pct = lambda a, b: f"{100 * a / b:.1f} %" if b else "—"
    return {
        "row": f"{model}{' + repair' if repair else ''}{f' (stale: {stale} offers differ)' if stale else ''}",
        "schema": pct(valid, ideas_n),
        # No answer validated (every idea blocked): no tag shares, but schema, time and cost still count
        "hit / fixed / repaired / unknown": " / ".join(f"{100 * k[x] / k['total']:.1f}" for x in
                                                        ("hit", "fixed", "repaired", "unknown")) + " %"
        if k["total"] else "—",
        "rare": pct(k["rare"], k["total"]),
        "char + series": pct(named_ok, named),
        "rating": pct(rating_ok, n * ideas_n),
        "s / call": f"{sum(seconds) / ideas_n:.1f}" if ideas_n else "—",
        "$ / 1k ideas": f"{1000 * dollars / ideas_n:.2f}" if ideas_n else "—",
    }


def score(args) -> None:
    d = tags.load(settings_mod.load().tags_path)
    items = {it["id"]: it for it in ideas()}
    check_set(d, list(items.values()))
    out = []
    for path in args.runs:
        run = json.loads(Path(path).read_text(encoding="utf-8"))
        for row in run["rows"]:
            if bad := stale_offers(d, row):
                print(f"{path}: {row['id']}: offers recorded under another tag module: {', '.join(bad)}; "
                      "record again", file=sys.stderr)
        out += [score_run(d, run, items, False), score_run(d, run, items, True)]
    cols = list(out[0])
    print("| " + " | ".join(cols) + " |\n|" + " --- |" * len(cols))
    for r in out:
        print("| " + " | ".join(r[c] for c in cols) + " |")


def call(api: str, path: str, body: dict | None = None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(api + path, data, {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())


def render(args) -> None:
    items = {it["id"]: it for it in ideas()}
    jobs = []
    for id in args.ideas.split(","):
        expand = {"idea": items[id]["idea"], "provider": args.provider, "model": args.model}
        jobs.append((id, call(args.api, "/jobs", {"pipeline": "t2i.anima", "request": {"expand": expand, "seed": SEED}})["id"]))
    rows = []
    for id, job in jobs:  # the queue runs them in order
        while (j := call(args.api, f"/jobs/{job}"))["status"] not in ("done", "failed", "cancelled"):
            time.sleep(2)
        arts = call(args.api, f"/jobs/{job}/artifacts") if j["status"] == "done" else []
        art = arts[0] if arts else {}
        rows.append({"id": id, "job": job, "status": j["status"], "error": j["error"], "artifact": art.get("id"),
                     "prompt": json.loads(art["request_json"])["prompt"] if art else None,
                     "adherence": art.get("adherence")})
        print(f"{id}: {j['status']}, #{art.get('id')}, {adherence_text(art.get('adherence'))}", file=sys.stderr)
    out_path = args.out or HERE / "runs" / f"render-{args.provider}-{args.model}.json"
    out_path.write_text(json.dumps({"provider": args.provider, "model": args.model, "seed": SEED, "rows": rows},
                                   ensure_ascii=False, indent=1), encoding="utf-8")
    print(out_path)
    print(",".join(str(r["artifact"]) for r in rows if r["artifact"]))


def adherence_text(a: dict | None) -> str:
    if not a:
        return "no adherence"
    return f"{len(a['found'])} / {len(a['found']) + len(a['missed'])} found, {len(a['outside'])} outside"


def adherence(args) -> None:
    print("| run | images | found / in vocabulary | per-image mean | outside the vocabulary |\n| --- | --- | --- | --- | --- |")
    for path in args.runs:
        run = json.loads(Path(path).read_text(encoding="utf-8"))
        got = [r["adherence"] for r in run["rows"] if r["adherence"]]
        found = sum(len(a["found"]) for a in got)
        known = sum(len(a["found"]) + len(a["missed"]) for a in got)
        outside = sum(len(a["outside"]) for a in got)
        means = [len(a["found"]) / (len(a["found"]) + len(a["missed"])) for a in got if a["found"] or a["missed"]]
        pct = lambda a, b: f"{100 * a / b:.1f} %" if b else "—"
        print(f"| {run['model']} | {len(got)} / {len(run['rows'])} | {found} / {known} ({pct(found, known)}) | "
              f"{pct(sum(means), len(means))} | {outside} / {known + outside} ({pct(outside, known + outside)}) |")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(required=True)
    r = sub.add_parser("record")
    r.add_argument("--provider", required=True, choices=("gemini", "deepseek", "local"))
    r.add_argument("--model", required=True)
    r.add_argument("--n", type=int, default=4)
    r.add_argument("--out", type=Path)
    r.set_defaults(func=record)
    s = sub.add_parser("score")
    s.add_argument("runs", nargs="+")
    s.set_defaults(func=score)
    d = sub.add_parser("render")
    d.add_argument("--provider", required=True, choices=("gemini", "deepseek", "local"))
    d.add_argument("--model", required=True)
    d.add_argument("--ideas", default=",".join(SUBSET))
    d.add_argument("--api", default="http://127.0.0.1:8765")
    d.add_argument("--out", type=Path)
    d.set_defaults(func=render)
    a = sub.add_parser("adherence")
    a.add_argument("runs", nargs="+")
    a.set_defaults(func=adherence)
    args = p.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
