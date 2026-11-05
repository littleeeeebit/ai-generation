"""A page's layout as a typed Choice (phase 11): one question per page, built once, asked of hosted
Jev (TypeSafe) or of local Mica (phase 12, studio.comic.mica) word for word, through the same
TypeSafe client.

The question: `state` holds the page's intent (side, turn hook, emphasis hint and, per panel in
reading order, shot, angle, action tags, each written line's length, emphasis and how many people
it draws; never a line's text, an image, a sheet or a note; the hook, hint and tags go as written,
names in them included) and each shortlisted layout's frames on one line each. The instructions
name each panel of two or more people and the frame width it needs (layouts.needs), and a
candidate too narrow for one says so in its criterion. The one named
question `layout` offers L01…Lnn, the shortlist (layouts.shortlist) in its order, plus NONE, which
takes the generated layout (layouts.fallback). The sidecar `mapping` names the layout each label
stands for and `frames` its geometry; neither is sent. `hash` covers exactly what is sent and the
mapping, so two providers asked the same hash were asked the same thing.

Size: phase 12's Mica holds 4096 tokens with its template and answer. A question over BUDGET
estimated tokens (TOKENS_PER_BYTE, measured on Jev) is made shorter step by step (LEVELS), the
same way for every provider.

The adapter never makes an answer up: a missing key, a refused or failed call, or an answer that
names no offered label or carries a probability that is not a finite 0–1 is a ChoiceError the
user sees and asks again after. For Jev the SDK retries only 408/429/5xx, timeouts and dropped
connections, twice within RETRY_SECONDS; Mica is never retried. Neither provider stands in for
the other: a failure is shown, and the user asks again, with either, or lays the page out by hand.

The comparison (phase 12): the frozen corpus (CORPORA, tools/build_choice_corpus.py) asked of both
providers in one comic.compare job, stored as a ChoiceComparison row whose `report_json` holds
both raw answers per item and the metrics (`report`). Agreement is exact top-1 equality over every
item, failures counted as disagreement; THRESHOLD of them adopts Mica, once the run completed, the
helper fitted and released the card, and the user judged every disagreement blind (`blind`).
"""

import hashlib
import json
import math
import os
import time
import uuid
from pathlib import Path

import httpx2
from typesafe_sdk import (
    RetryPolicy,
    TypeSafeAPIConnectionError,
    TypeSafeAPIError,
    TypeSafeAPIResponseValidationError,
    TypeSafeAPITimeoutError,
    TypeSafeAuthenticationError,
    TypeSafeBadRequestError,
    TypeSafeClient,
    TypeSafeError,
    TypeSafePermissionDeniedError,
    TypeSafeRateLimitError,
)

from studio.comic import layouts
from studio.comic.models import length
from studio.comic.prompts import digest
from studio.jobs.store import ChoiceComparison, Job, Store, now
from studio.settings import REPO_ROOT

VERSION = 2  # of the question's form; a change makes every stored answer stale (2: people per panel)
PROVIDER = "jev"
MODEL = "jev-latest"  # the alias asked; each answer stores the concrete model that answered
MICA_MODEL = "mica-v0.1-4b-Q5_K_M"  # the name the local helper answers as (studio.comic.mica pins the rest)
PROVIDERS = {"jev": ("Jev", MODEL), "mica": ("Mica", MICA_MODEL)}
KEY = "TYPESAFE_API_KEY"
NONE = "NONE"
BUDGET = 3072
TIMEOUT = 20.0  # seconds per HTTP attempt
RETRY_SECONDS = 45.0
INSTRUCTIONS = (
    "Choose the layout for this manga page. It reads right to left, then top to bottom; panel n takes "
    "frame n. Pick the layout whose frames best fit each panel's shot, action, dialogue and emphasis, "
    "the most emphasized panel in the largest frame; NONE if none fits. Frames are listed in reading "
    "order as 'n: x<left>-<right> y<top>-<bottom>' in page fractions from the top left, then shape and "
    "share of the panel area. line_lengths: characters per written line."
)
NONE_TEXT = "No candidate fits; a layout is generated from the page intent instead."
# Each step makes the question shorter: 1 cuts the action tags and hints to TRIM characters, 2 drops
# each frame's shape and area (its coordinates hold both), 3 drops the action tags and hints, 4
# sends no frames, only each layout's description. Measured on the shipped library at 12
# candidates (tokens as estimated below): every count 1–8 keeps its frames' coordinates, 8 panels
# at level 2 without script text and at level 3 with 200-character hooks, hints and action tags.
LEVELS = 5
TRIM = 60
# Tokens per UTF-8 byte of the sent JSON. Jev counted 2436 and 2109 input tokens for 4182 and 3664
# bytes (0.58, 2026-09-27); rounded up. Phase 12 counts with Mica's own tokenizer and refuses what
# still does not fit.
TOKENS_PER_BYTE = 0.6


class ChoiceError(Exception):
    """A layout Choice that did not answer; the message says why and never holds the key."""


def key_set() -> bool:
    return bool(os.environ.get(KEY, "").strip())  # read per call: settings.load() reads .env at start


def page_intent(page, sc) -> dict:
    """What the question tells the chooser about a page (see the module docstring)."""
    written = {p.id: p for p in sc.panels.panels} if sc.panels else {}
    split = next((sp for sp in sc.page_split.pages if sp.id == page.id), None) if sc.page_split else None
    return {
        "side": page.side,
        "turn_hook": split.turn_hook if split else None,
        "emphasis_hint": (split.emphasis_hint or None) if split else None,
        "panels": [
            {"panel": i + 1, "shot": p.shot, "angle": p.angle,
             "action": written[p.id].action_tags if p.id in written else "",
             "line_lengths": [length(x.text) for x in p.lines if x.text.strip()],
             "emphasis": written[p.id].emphasis if p.id in written else 0.5, "people": len(p.cast())}
            for i, p in enumerate(page.in_order())
        ],
    }  # fmt: skip


def input_hash(want: dict, intent: dict, manifest_hash: str) -> str:
    """What a page's question is made from (the shortlist follows from it): a stored answer whose
    page no longer hashes the same is stale."""
    return digest({"v": VERSION, "rank": layouts.RANK_VERSION, "library": manifest_hash, "want": want, "intent": intent})


def _num(v: float) -> str:
    return f"{v:.2f}".removeprefix("0")  # .06: page fractions, 0–1


def _frames(panels: list[dict], level: int) -> str:
    """A layout's frames on one line, in reading order (the form INSTRUCTIONS explains)."""
    out = []
    for p in panels:
        (x0, y0), _, (x1, y1), _ = p["polygon"]
        more = f" {layouts.shape(p['ratio'])} {round(p['area'] * 100)}%" if level < 2 else ""
        out.append(f"{p['order'] + 1}: x{_num(x0)}-{_num(x1)} y{_num(y0)}-{_num(y1)}{more}")
    return "; ".join(out)


def _at(intent: dict, level: int) -> dict:
    """The intent as sent at `level`: panels in reading order (their place says their number), and
    no key that holds nothing."""
    cut = (lambda s: s) if level == 0 else (lambda s: s[:TRIM] if s else s) if level < 3 else (lambda s: None)
    full = {**intent, "turn_hook": cut(intent["turn_hook"]), "emphasis_hint": cut(intent["emphasis_hint"]),
            "panels": [{k: v for k, v in {**p, "action": cut(p["action"])}.items() if k != "panel" and v not in (None, "", [])}
                       for p in intent["panels"]]}  # fmt: skip
    return {k: v for k, v in full.items() if v is not None}


def tokens(sent: dict) -> int:
    return math.ceil(len(json.dumps(sent, ensure_ascii=False, sort_keys=True).encode()) * TOKENS_PER_BYTE)


def question(intent: dict, candidates: list[dict], fallback: dict, page_hash: str) -> dict:
    """The page's question: what is sent (`state`, `instructions`, `criteria`), the sidecar
    (`mapping`, `frames`), the shortening `level` it took and its `hash`. Candidates as
    layouts.shortlist gives them, at most 12."""
    labels = [f"L{i + 1:02d}" for i in range(len(candidates))]
    # Every shortening level keeps these: the chooser cannot see a frame's width from a description.
    people = [p.get("people", 0) for p in intent["panels"]]
    crowded = [(i, n) for i, n in enumerate(people) if layouts.needs(n)]
    instructions = INSTRUCTIONS + (
        " These panels show their people side by side and need a frame at least this wide to tall: "
        + "; ".join(f"panel {i + 1}, {n} people, {layouts.needs(n):.2f}" for i, n in crowded) + "."
        if crowded else ""
    )  # fmt: skip

    def criterion(c: dict) -> str:
        cramped = [f"panel {i + 1}'s {n} people" for i, n in crowded if layouts.narrow(c["template"]["panels"][i]["ratio"], n)]
        return c["template"]["description"] + (f" Too narrow for {' and '.join(cramped)}." if cramped else "")

    for level in range(LEVELS):
        frames_ = {label: _frames(c["template"]["panels"], level) for label, c in zip(labels, candidates)}
        sent = {
            "state": {"page_intent": _at(intent, level), **({"layout_frames": frames_} if level < 4 else {})},
            "instructions": instructions,
            "criteria": {**{label: criterion(c) for label, c in zip(labels, candidates)}, NONE: NONE_TEXT},
        }
        if tokens(sent) <= BUDGET:
            break
    else:
        raise ChoiceError(f"the page's question is {tokens(sent)} estimated tokens, past {BUDGET} even at its shortest")
    mapping = {**{label: c["layout_id"] for label, c in zip(labels, candidates)}, NONE: fallback["id"]}
    frames = {
        **{label: [p["polygon"] for p in c["template"]["panels"]] for label, c in zip(labels, candidates)},
        NONE: [p["polygon"] for p in fallback["panels"]],
    }
    return {
        "version": VERSION, **sent, "mapping": mapping, "frames": frames, "level": level, "tokens": tokens(sent),
        "input_hash": page_hash, "hash": digest({"v": VERSION, **sent, "mapping": mapping}),
    }  # fmt: skip


def body(q: dict) -> tuple[dict, dict]:
    """The question as every provider sends it: the state and the one named Choice."""
    return q["state"], {"layout": {"type": "choice", "instructions": q["instructions"], "criteria": q["criteria"]}}


def connect(transport: httpx2.BaseTransport | None = None) -> TypeSafeClient:
    """A client for one run: made in the job's thread, used for its pages, closed as it ends (use it
    in `with`); never shared. ChoiceError when there is no key."""
    if not key_set():
        raise ChoiceError(f"{KEY} is not set: enter it in Settings and restart the backend")
    retry = RetryPolicy(max_retries=2, timeout=RETRY_SECONDS)
    return TypeSafeClient(api_key=os.environ[KEY].strip(), model=MODEL, retry=retry, timeout=TIMEOUT, transport=transport)


def _why(e: TypeSafeError, provider: str) -> str:
    name = PROVIDERS[provider][0]
    if provider == "mica" and isinstance(e, TypeSafeBadRequestError):
        why = str((e.body or {}).get("error", "") if isinstance(e.body, dict) else "")[:200]
        if "max_length" in why:
            return "the question is longer than Mica's context (4096 tokens); it was refused before inference"
        return f"Mica refused the question: {why}"
    if isinstance(e, (TypeSafeAuthenticationError, TypeSafePermissionDeniedError)):
        return f"Jev refused the key ({e.status}): check {KEY} in Settings" if provider == "jev" else "Mica's helper refused its token"
    if isinstance(e, TypeSafeRateLimitError):
        return "Jev is rate limiting (429) after retries: ask again later"
    if isinstance(e, TypeSafeAPITimeoutError):
        return f"Jev did not answer within {TIMEOUT:.0f} s after retries: ask again" if provider == "jev" else "Mica did not answer in time: ask again"
    if isinstance(e, TypeSafeAPIConnectionError):
        return "Jev could not be reached after retries: check the connection and ask again" if provider == "jev" else "Mica's helper stopped answering"
    if isinstance(e, TypeSafeAPIResponseValidationError):
        return f"{name}'s answer was malformed at {e.field_path!r}"
    if isinstance(e, TypeSafeAPIError):
        return f"{name} failed: HTTP {e.status}"
    return f"{name} failed: {e}"


def ask(client: TypeSafeClient, q: dict, provider: str = PROVIDER) -> dict:
    """The provider's answer to the question as a stored LayoutChoice; ChoiceError when it gave none."""
    state, questions = body(q)
    start = time.monotonic()
    try:
        res = client.system_one(state, questions, model=PROVIDERS[provider][1])
    except TypeSafeError as e:
        raise ChoiceError(_why(e, provider)) from None
    return answer(q, res.model, res.answers.get("layout"), time.monotonic() - start, res.usage, provider)


def _unit(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and 0 <= v <= 1


def answer(q: dict, model: str, got, seconds: float, usage, provider: str = PROVIDER) -> dict:
    """An answer checked against the question: its label one of those offered, its confidence and
    every probability a finite number in 0–1, over offered labels only."""
    name = PROVIDERS[provider][0]
    if got is None or getattr(got, "type", None) != "choice":
        raise ChoiceError(f"{name}'s answer holds no layout choice")
    if got.choice not in q["mapping"]:
        raise ChoiceError(f"{name} chose {got.choice[:40]!r}, which was not offered")
    probs = dict(got.probabilities)
    if not set(probs) <= set(q["mapping"]) or not all(map(_unit, probs.values())) or not _unit(got.confidence):
        raise ChoiceError(f"{name}'s probabilities are malformed: not finite 0–1 values over the offered labels")
    return {
        "provider": provider,
        "question_version": q["version"],
        "question_hash": q["hash"],
        "input_hash": q["input_hash"],
        "choice": got.choice,
        "layout_id": q["mapping"][got.choice],
        "frames": q["frames"][got.choice],
        "model_requested": PROVIDERS[provider][1],
        "model": model,
        "confidence": got.confidence,
        "probabilities": probs,
        "seconds": round(seconds, 3),
        "tokens": {"input": usage.input_tokens, "output": usage.output_tokens},
    }


# --- the comparison (phase 12)

CORPUS_DIR = REPO_ROOT / "assets" / "comic" / "choice"
# Corpus id -> the sha256 of its file (tools/build_choice_corpus.py), frozen before either provider
# was asked. v1: 200 pages of 1–8 panels; with Mica's template the longest is 3143 tokens of its
# 4096 (Mica's tokenizer, 2026-09-28).
CORPORA = {"v1": "6d933d6242b5c4bfa409e0716f47f4c9fc919f481e446f9ba56f1e363375e831"}
THRESHOLD = 85  # percent of all items, failures included, that must agree for Mica to be adopted
JUDGMENTS = ("better_a", "better_b", "equal", "neither")


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def corpus(corpus_id: str) -> dict:
    """The frozen corpus, checked against its pin; ChoiceError when unknown, missing or changed."""
    want = CORPORA.get(corpus_id)
    if not want:
        raise ChoiceError(f"there is no corpus {corpus_id!r}")
    path = CORPUS_DIR / f"corpus-{corpus_id}.json"
    try:
        data = path.read_bytes()
    except OSError:
        raise ChoiceError(f"corpus {corpus_id} is missing ({path.name})") from None
    if hashlib.sha256(data).hexdigest() != want:
        raise ChoiceError(f"corpus {corpus_id} is not the frozen file: its sha256 differs from the pin")
    return json.loads(data)


def needed(count: int) -> int:
    """Agreements that adopt Mica: 170 of 200."""
    return -(-count * THRESHOLD // 100)


def _rank(xs: list[float], p: int) -> float | None:
    """The nearest-rank percentile."""
    xs = sorted(xs)
    return xs[max(0, math.ceil(p * len(xs) / 100) - 1)] if xs else None


def metrics(answers: dict, ids: list[str]) -> dict:
    """From both providers' answers ({provider: {item id: LayoutChoice | {error}}}) over the corpus
    ids: exact top-1 agreements over every item (an item a provider failed or never reached
    disagrees), failures, latency p50/p95 of the answered ones, the models that answered, and the
    items that disagree in corpus order."""

    def ok(p, i):
        r = answers.get(p, {}).get(i)
        return r if r and "error" not in r else None

    agree = {i for i in ids if (a := ok("jev", i)) and (b := ok("mica", i)) and a["choice"] == b["choice"]}
    answered = {p: [r for i in ids if (r := ok(p, i))] for p in PROVIDERS}
    return {
        "count": len(ids), "needed": needed(len(ids)), "agreements": len(agree),
        "agreement_rate": round(len(agree) / len(ids), 4) if ids else 0.0,
        "failures": {p: len(ids) - len(rs) for p, rs in answered.items()},
        "latency": {p: {"p50": _rank([r["seconds"] for r in rs], 50), "p95": _rank([r["seconds"] for r in rs], 95)}
                    for p, rs in answered.items()},
        "models": {p: sorted({r["model"] for r in rs}) for p, rs in answered.items()},
        "disagreements": [i for i in ids if i not in agree],
    }  # fmt: skip


def a_is_jev(comparison_id: str, item_id: str) -> bool:
    """Which provider an item's preview A shows: drawn from the ids, so it stays the same on every
    view and says nothing about the answers."""
    return hashlib.sha256(f"{comparison_id}/{item_id}".encode()).digest()[0] % 2 == 0


def report_hash(report: dict) -> str:
    return digest(report)


SETTLED = {"running": "the comparison is still running", "failed": "the comparison failed",
           "retained_jev": "Jev was retained on this comparison", "adopted": "Mica is already adopted from it"}


def why_not(report: dict, runtime_hash: str | None) -> list[str]:
    """Why Mica cannot be adopted from this comparison; empty when it can. `runtime_hash`: the
    installed Mica's (mica.runtime_hash), None when it is not installed."""
    m, mem, out = report.get("metrics") or {}, report.get("memory") or {}, []
    if report["status"] != "needs_review":
        out.append(SETTLED[report["status"]])
    if not m or m["count"] != report["count"]:
        out.append("the run did not answer the whole corpus")
    elif m["agreements"] < m["needed"]:
        out.append(f"{m['agreements']} of {m['count']} agree; adopting needs {m['needed']} ({THRESHOLD}%)")
    if mem.get("fits") is not True:
        out.append("Mica did not fit the card with headroom")
    elif mem.get("released") is not True:
        out.append("the card was not seen released after Mica closed")
    if runtime_hash != report["runtime_hash"]:
        out.append("the installed Mica is not the one compared")
    left = [i for i in m.get("disagreements") or [] if i not in report["judgments"]]
    if left:
        out.append(f"{len(left)} disagreement{'s' if len(left) > 1 else ''} still to judge")
    return out


def settle(report: dict, runtime_hash: str | None) -> None:
    """Once every disagreement is judged, a comparison that cannot adopt Mica retains Jev; one that
    can waits for the user's adopt."""
    m = report.get("metrics") or {}
    judged = all(i in report["judgments"] for i in m.get("disagreements") or [])
    if report["status"] == "needs_review" and judged and why_not(report, runtime_hash):
        report["status"] = "retained_jev"


def silent(m: dict) -> list[str]:
    """The providers that answered no item of the corpus."""
    return [p for p in PROVIDERS if m["failures"][p] == m["count"]]


def judgeable(report: dict) -> bool:
    """Whether its disagreements can be judged blind: a finished review (or its retained result)
    where both providers answered. When one answered nothing, every "no answer" is that one's."""
    m = report.get("metrics")
    return report["status"] in ("needs_review", "retained_jev") and bool(m) and not silent(m)


def view(cid: str, report: dict, runtime_hash: str | None) -> dict:
    """A comparison as the screen shows it. While it is judged blind, an item says only what A and
    B chose (label and frames), never which provider is which nor a provider's error text; once
    every disagreement is judged, or when it cannot be judged at all, `revealed` and each item's
    providers."""
    m = report.get("metrics") or {}
    can = judgeable(report)
    revealed = bool(m) and (not can or all(i in report["judgments"] for i in m["disagreements"]))
    items = []
    if m:
        by_id = {it["id"]: it for it in corpus(report["corpus_id"])["items"]}
        for i in m["disagreements"]:
            it, q = by_id[i], by_id[i]["question"]
            sides = ("jev", "mica") if a_is_jev(cid, i) else ("mica", "jev")

            def shown(p, q=q, i=i):
                r = report["answers"].get(p, {}).get(i)
                return {"choice": r["choice"], "frames": q["frames"][r["choice"]]} if r and "error" not in r else {"choice": None, "frames": None}

            items.append({
                "id": i, "kind": it["kind"], "panels": it["panels"], "page_intent": q["state"]["page_intent"],
                "a": shown(sides[0]), "b": shown(sides[1]), "judgment": report["judgments"].get(i),
                **({"a_provider": sides[0], "b_provider": sides[1]} if revealed else {}),
            })  # fmt: skip
    reasons = why_not(report, runtime_hash)
    shown_m = {k: v for k, v in m.items() if k != "disagreements"}
    if shown_m:  # failures per provider would name the side that shows no answer: a total until revealed
        shown_m |= {"failed": sum(m["failures"].values()), "failures": m["failures"] if revealed else None}
    return {
        "id": cid, **{k: report[k] for k in ("corpus_id", "corpus_hash", "question_version", "count", "status", "error",
                                             "jev_model", "mica_model", "mica_revision", "quant", "runtime_hash",
                                             "memory", "adoption", "created_at")},
        "threshold": THRESHOLD, "metrics": shown_m or None,
        "judged": sum(1 for i in m.get("disagreements") or [] if i in report["judgments"]),
        "revealed": revealed, "judgeable": can, "items": items, "adoptable": not reasons, "why_not": reasons,
        "report_hash": report_hash(report),
    }  # fmt: skip


def judge(report: dict, items: list[dict], runtime_hash: str | None) -> None:
    """Record blind judgments ({id, judgment}) of disagreeing items; ChoiceError for another item
    or a comparison with nothing to judge. A judgment may be changed until adoption."""
    if not judgeable(report):
        raise ChoiceError(f"{SETTLED.get(report['status'], 'the comparison has no answers')}: nothing to judge")
    open_ = set(report["metrics"]["disagreements"])
    for x in items:
        if x["id"] not in open_:
            raise ChoiceError(f"item {x['id']} is not a disagreement of this comparison")
    report["judgments"] |= {x["id"]: x["judgment"] for x in items}
    settle(report, runtime_hash)


def adopt(report: dict, seen_hash: str, runtime_hash: str | None, at: str) -> None:
    """Adopt Mica from this report, named by the hash the user read (ChoiceError otherwise)."""
    if seen_hash != report_hash(report):
        raise ChoiceError("the comparison changed since it was read; reload it")
    if reasons := why_not(report, runtime_hash):
        raise ChoiceError("Mica cannot be adopted: " + "; ".join(reasons))
    report["adoption"] = {"provider": "mica", "model": report["mica_model"], "report_hash": seen_hash,
                          "runtime_hash": runtime_hash, "at": at}  # fmt: skip
    report["status"] = "adopted"


def finish(report: dict, memory: dict) -> None:
    """Both runs ended: the metrics, then needs_review; retained_jev when Mica did not fit; failed
    when a provider answered no item."""
    ids = [it["id"] for it in corpus(report["corpus_id"])["items"]]
    report["memory"] = memory
    report["metrics"] = metrics(report["answers"], ids)
    quiet = silent(report["metrics"])
    if memory.get("fits") is False:
        report["status"], report["error"] = "retained_jev", "Mica does not fit the card with headroom"
    elif quiet:
        report["status"], report["error"] = "failed", f"{PROVIDERS[quiet[0]][0]} answered no item"
    else:
        report["status"] = "needs_review"


# The rows (ChoiceComparison), on the event loop like every store write.


def _report(row: ChoiceComparison) -> dict:
    return json.loads(row.report_json)


def _save(store: Store, row: ChoiceComparison, report: dict) -> ChoiceComparison:
    return store.update(ChoiceComparison, row.id, status=report["status"], report_json=json.dumps(report), updated_at=now())


def start_comparison(store: Store, submit, corpus_id: str, pins: dict) -> ChoiceComparison:
    """Queue comic.compare for the corpus; ChoiceError for an unknown or changed corpus or while
    another comparison runs. `pins`: the Mica being compared (mica_model, mica_revision, quant,
    runtime_hash)."""
    if any(r.status == "running" for r in store.comparisons()):
        raise ChoiceError("a comparison is already running; wait for it or cancel it")
    c = corpus(corpus_id)
    cid = str(uuid.uuid4())
    job = submit("comic.compare", {"comparison_id": cid, "corpus_id": corpus_id})
    report = {"corpus_id": corpus_id, "corpus_hash": CORPORA[corpus_id], "question_version": c["question_version"],
              "count": c["count"], "jev_model": MODEL, **pins, "status": "running", "error": None,
              "created_at": now().isoformat(), "answers": {}, "memory": {}, "metrics": None, "judgments": {},
              "adoption": None}  # fmt: skip
    return store.add(ChoiceComparison(id=cid, corpus_id=corpus_id, job_id=job.id, report_json=json.dumps(report)))


def record_answers(store: Store, cid: str, provider: str, answers: dict) -> None:
    """One provider's answers to the whole corpus, from the job."""
    row = store.get(ChoiceComparison, cid)
    if row is not None and row.status == "running":
        report = _report(row)
        report["answers"][provider] = answers
        _save(store, row, report)


def end_comparison(store: Store, cid: str, memory: dict, error: str | None = None) -> None:
    """The job ended: finished (finish, then settle), or failed with `error`; what the helper
    measured is kept either way. When Mica could not start for want of room, Jev is retained."""
    row = store.get(ChoiceComparison, cid)
    if row is None or row.status != "running":
        return
    report = _report(row)
    if error is None:
        finish(report, memory)
        settle(report, report["runtime_hash"])
    else:
        fits = memory.get("fits") is not False
        report |= {"memory": memory, "error": error, "status": "failed" if fits else "retained_jev"}
    _save(store, row, report)


def reconcile(store: Store, row: ChoiceComparison) -> ChoiceComparison:
    """A comparison still `running` whose job ended without saying so (the backend stopped under
    it) is failed."""
    if row.status == "running":
        job = store.get(Job, row.job_id) if row.job_id is not None else None
        if job is None or job.status in ("done", "failed", "cancelled"):
            report = _report(row)
            report |= {"status": "failed", "error": (job and job.error) or "the run ended before it finished"}
            row = _save(store, row, report)
    return row


def comparison(store: Store, cid: str) -> tuple[ChoiceComparison, dict]:
    row = store.get(ChoiceComparison, cid)
    if row is None:
        raise KeyError(cid)
    row = reconcile(store, row)
    return row, _report(row)


def update_comparison(store: Store, cid: str, change) -> dict:
    """change(report) on the stored report (judge, adopt), then saved; ChoiceError from it."""
    row, report = comparison(store, cid)
    change(report)
    _save(store, row, report)
    return report


def current(store: Store, runtime_hash: str | None) -> str:
    """The provider a layout run uses unless the user names one: Mica once a comparison adopted the
    runtime installed now (`runtime_hash`, mica.runtime_hash; None when Mica is not fetched), else
    Jev. Any other pin, quantisation or context needs its own comparison."""
    adopted = (json.loads(r.report_json) for r in store.comparisons() if r.status == "adopted")
    return "mica" if runtime_hash is not None and any(rep["runtime_hash"] == runtime_hash for rep in adopted) else PROVIDER
