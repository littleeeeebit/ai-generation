"""Tag expansion eval: the committed ideas of tools/eval_expand/ideas.json, scored against the Gelbooru
dictionary only (no GPU, no image).

    python tools/eval_expand.py record --provider deepseek --model deepseek-flash
    python tools/eval_expand.py score tools/eval_expand/runs/*.json

`record` makes the real calls through the app's Expander, as a job would: per idea one expansion
of --n variants with empty locked tags (and the adapter's one retry when the first answer does not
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
- s / call: the expansion call; the repair row adds the repair call's mean over every idea
- $ / 1k ideas: from the tokens at the provider's list price (DeepSeek at its peak rate)
"""

import argparse
import json
import sys
import time
from pathlib import Path

from pydantic import ValidationError
from studio import settings as settings_mod
from studio.engine import tags
from studio.engine.llm import Expander, ExpandError, Variants, expand_messages

HERE = Path(__file__).parent / "eval_expand"
# USD per million tokens in / out: Gemini's list prices (phase 3 plan); DeepSeek's cache-miss peak
# rate (api-docs.deepseek.com, read 2026-10-28; off-peak is half).
PRICES = {"gemini-3.5-flash-lite": (0.30, 2.50), "gemini-3.1-flash-lite": (0.25, 1.50), "deepseek-flash": (0.30, 1.20)}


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
        messages = expand_messages("", it["idea"], args.n)
        calls, variants = [], None
        for _ in range(2):  # the adapter's one retry
            out, call = timed(ex, messages, args.provider, args.model, Variants)
            calls.append(call)
            if out is not None and len(out.variants) == args.n:
                variants = [v.model_dump() for v in out.variants]
                break
        row = {"id": it["id"], "calls": calls, "variants": variants, "offers": {}, "picks": {}, "repair": None}
        if variants:
            row["offers"] = tags.offers(d, [t for v in variants for t in v["characters"] + v["series"] + v["general"]])
        if row["offers"]:
            start = time.monotonic()
            try:
                picks, usage = ex.repair(it["idea"], row["offers"], args.provider, args.model)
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
    fresh = tags.offers(d, [t for v in row["variants"] for t in v["characters"] + v["series"] + v["general"]])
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
        if repair and row["repair"]:
            seconds[-1] += row["repair"]["seconds"]
            dollars += cost(model, row["repair"]["usage"])
        if it["characters"]:
            named += n
        for v in row["variants"] or []:
            written = v["characters"] + v["series"] + v["general"]
            c = tags.check(d, written, row["picks"] if repair else None)
            k["total"] += sum(1 for t in written if tags.normalise(t))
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
    args = p.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
