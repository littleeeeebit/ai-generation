"""Phase 23: Run to end. One episode run walks a finite, explicit sequence of the stages the editor's
buttons already run:

    beats → pages → panels → layout → render → colour → unify → upscale (optional) → bubbles
    → balloon art (optional) → lettering → the selected exports

Every stage is started through the same service operation its button calls (service.start_script,
start_layout, start_render, …), so it is checked, planned and recorded exactly as a manual run is,
and its job goes through the queue as a top-level job. The runner is a task on the event loop, never
a queue job: nothing runs inside the GPU worker waiting on the worker (no nested submission, no
deadlock). It polls the job row until it ends, reconciles the episode and decides from the document
as it now stands. A stage is never asked what it did; it is asked what is left (`*_todo`), so a stage
whose outputs are current is skipped, a resume submits only what is missing or stale, and an edit
made meanwhile is picked up on the stage's next pass.

Gates: the three script stages, layout, render and bubbles. `review` mode pauses at a gate whose
outputs are in review (the bubbles gate, which has no acceptance, once per run); Continue (resume of
a paused run) accepts what is in review there as it stands, edited or not, and goes on. `to_end`
accepts every successful review state on its own. Neither ever takes a creative choice the stages
do not already make: a layout comes from the adopted (or explicitly named) provider, never another
in its place, and Mica's blind judgment stays the user's.

Failures stop the run at the stage that can be repaired there (`stopped`, with blocking attention
naming the panel or page); notices that need no stop (a tail-less balloon, a staging check, a pose
with no library match, a generated balloon drawn as vector) are listed without blocking. The runner
retries nothing itself: a refused answer keeps the script module's one repair, a transient provider
error the clients' own two retries (Gemini's and Jev's max_retries=2), and GPU work none: a failed
render stops at its panel, and only an explicit Retry or Resume runs it again.

A run is stored in the stage state with the document (`orchestrations`: run id -> the record below,
`orchestration`: the latest run's id), written with store.update so recording progress never moves
the revision a client edits against:

    {id, request_id, mode, target, formats, input, layout_provider, status, current_stage,
     start_revision, resumed_revision, created_at, updated_at, finished_at, error, cancel_requested,
     stage_runs: [{stage, status, run_ids, job_ids, input_hash, attempts, seconds, note, started_at,
                   finished_at, exports, before}],
     attention: [{stage, target, message, blocking}], estimate, actual_metrics, passed, continue}

`status`: running | paused (at a gate) | stopped (attention) | done | cancelled | interrupted (the
app stopped under it; recover marks it, and every child run the queue lost is reconciled by
service.recover). One run per episode is active (running or paused) at a time.
"""

import asyncio
import contextlib
import json
import logging
import os
import shutil
import time
import uuid
from collections.abc import Callable

from pydantic import ValidationError

from studio.comic import cast_stage, export, hybrid, hybrid_service, layouts, lettering, mica, poses, scoring, service
from studio.comic.models import Page
from studio.comic.script import NO_LEAD, BeatsInput, PagesInput, PanelsInput
from studio.engine import llm
from studio.engine.registry import ANIMA, ANIMA_FOLDER
from studio.jobs.store import Episode, Job, Store, now
from studio.pipelines.upscale_seedvr2 import missing as seedvr2_missing
from studio.settings import Settings

log = logging.getLogger(__name__)

STAGES = ("beats", "pages", "panels", "layout", "render", "colour", "unify", "upscale", "bubbles", "balloon_art",
          "lettering", "export")  # fmt: skip
GATES = ("beats", "pages", "panels", "layout", "render", "bubbles")
SCRIPT = ("beats", "pages", "panels")
FORMATS = ("png", "layered", "pdf", "cbz")
ACTIVE = ("running", "paused")
TERMINAL = ("done", "failed", "cancelled")  # a job's (jobs.queue)
POLL = 0.25  # seconds between reads of a job row or an export
PASSES = 3  # a stage is planned at most this often in one drive (an edit made meanwhile), then it stops
# Sweeps over every stage in one drive. The exports are written only by a sweep that began at the
# revision the episode still has (each stage then found its work current), and kept only when the
# episode still has it once they are written; an edit landing meanwhile takes another sweep.
SWEEPS = 6
PLACEMENT_STOPS = ("collision", "overflow", "unknown_speaker", "uncertain_detection")
KEPT_RUNS = 10  # finished run records kept per episode, newest
PANELS_PER_PAGE = (3, 6)  # the stated range an estimate uses before the panel script says how many
# Measured on this machine (RTX 3080 10 GB), seconds, until the episode has its own timings: a
# candidate 37–55 s (phase 13, cold start included), a face detail 33–52 s (phase 14), a unifying
# pass 51–66 s (phase 18), an upscale 41 s cold (phase 21); the rest are rough bounds of CPU or
# hosted work.
PRIOR = {
    "script": (10, 90), "layout": (3, 25), "candidate": (37, 55), "score": (2, 11), "detail": (33, 52),
    "colour": (1, 7), "unify": (51, 66), "upscale": (41, 60), "detect": (1, 6), "balloon_art": (40, 120),
    "export": (1, 4), "moss_candidate": (125, 170),  # MOSS Base + CharRef at 832×1216 (docs/plans/moss/2-charref.md)
    # MOSS 4: a page at 1024×1440, 45 of 50 steps from its scaffold: 251 s cold (40 s of it the load) on
    # the RTX 3080 (docs/plans/moss/4-page-layout.md), the high end with a SeedVR2 upscale
    "moss_page": (200, 320),
    "hybrid_page": (300, 720),
}  # fmt: skip
PAGE_BYTES = 6 * 1024**2  # about what one page weighs in a PNG, PDF or CBZ export, generously


class Refused(ValueError):
    """A run request the episode cannot take now (422)."""


# --- what each stage still has to do, read from the document as it stands


def script_todo(ep: Episode, stage: str) -> str:
    """`generate` (empty, or a generated document whose inputs changed since), `review` or
    `accepted`. A document written or edited by hand is never regenerated: it goes to review."""
    sc, st = service.script(ep), service.state(ep)
    s = service.status(st, sc, stage)
    if s == "empty":
        return "generate"
    if s == "accepted" or stage == "beats":
        return s
    run = st["runs"].get(service._stage(st, stage).get("run_id") or "")
    doc = service._doc(sc, stage)
    if run is None or not run.get("result") or service.doc_hash(type(doc).model_validate(run["result"])) != service.doc_hash(doc):
        return "review"
    snap = service._snapshot_of(ep, sc, stage, run["input"])
    return "review" if snap is not None and service._hash(snap) == run["input_hash"] else "generate"


def render_todo(ep: Episode) -> list[tuple[str, str]]:
    """(panel id, `render` | `resume` | `detail` | `wait`) in reading order, so a continuation's
    source comes first. A panel whose current render is current is left; an imported image too."""
    ps, st, sc, es = service.pages(ep), service.state(ep), service.script(ep), service.settings(ep)
    out = []
    for page in ps:
        for p in page.in_order():
            pid, run = str(p.id), service._current_run(st, str(p.id))
            if run is None:
                if p.image_id is None:
                    out.append((pid, "render"))
                continue
            if run["status"] == "running":
                out.append((pid, "wait"))
                continue
            h = service.input_hash(p, sc, es, ps)
            if run['input_hash']==h and not hybrid_service.edge_current(p,st):
                out.append((pid,'resume'))
                continue
            if run["status"] in ("review", "accepted") and run["input_hash"] == h and not service.source_stale(ps, st, es, p):
                if service.detail_stale(run, es):
                    out.append((pid, "detail"))
                continue
            out.append((pid, "resume" if service.resumable(st, pid, h) else "render"))
    return out


def renders_in_review(ep: Episode) -> list[tuple[str, dict]]:
    """Each panel whose current render is current and still in review: (panel id, its run)."""
    ps, st, sc, es = service.pages(ep), service.state(ep), service.script(ep), service.settings(ep)
    out = []
    for page in ps:
        for p in page.in_order():
            run = service._current_run(st, str(p.id))
            if run is not None and run["status"] == "review" and run["input_hash"] == service.input_hash(p, sc, es, ps) and hybrid_service.edge_current(p,st):
                out.append((str(p.id), run))
    return out


def layout_todo(ep: Episode) -> dict[str, list[str]]:
    """Pages by what their layout needs: `ask` (no layout, or its answer is stale, failed or was
    cancelled), `review` (an answer to apply and accept), `wait` (being asked). A page laid out by
    hand on another layout than its answer is left as the user's explicit manual path, an answer in
    review included; so is a page still laid out as its accepted answer whose question went stale
    with an edit (a line's text weighs in it) while its panel count stayed: the accepted layout is
    not asked again on its own."""
    ps, st = service.pages(ep), service.state(ep)
    views = service._layouts_view(ep, ps, st)
    out = {"ask": [], "review": [], "wait": []}
    for page in ps:
        v = views.get(str(page.id))
        status = v and v["status"]
        kept = v is not None and status == "stale" and v["source"] in ("jev", "mica") and len((v["result"] or {}).get("frames") or []) == len(page.panels)
        manual = v is not None and page.layout_id is not None and v["source"] == "manual" and page.layout_id != (v["result"] or {}).get("layout_id")
        if status == "accepted" or kept or (manual and status != "running"):
            continue
        if status == "review":
            out["review"].append(str(page.id))
        elif status == "running":
            out["wait"].append(str(page.id))
        elif page.layout_id is None or status in ("stale", "failed", "cancelled"):
            out["ask"].append(str(page.id))
    return out


def apply_frames(page: Page, layout_id: str, frames: list) -> Page:
    """The page on a layout, as the editor's applyLayout does when the counts match: its panels take
    the frames in reading order, lose their bleed, and each balloon keeps its place relative to its
    panel's frame and its size. ValueError when the counts differ (the page needs the editor)."""
    order = page.in_order()
    if len(frames) != len(order):
        raise ValueError(f"page {page.index + 1} has {len(order)} panels and its layout {len(frames)} frames: lay it out in the editor")
    raw = page.model_dump(mode="json")
    by_id = {p["id"]: p for p in raw["panels"]}
    box = lambda poly: (min(x for x, _ in poly), min(y for _, y in poly), max(x for x, _ in poly), max(y for _, y in poly))
    moved = {}
    for p, frame in zip(order, frames):
        q = by_id[str(p.id)]
        before, after = box(q["polygon"]), box(frame)
        q.update(polygon=[[min(1.0, max(0.0, x)), min(1.0, max(0.0, y))] for x, y in frame], bleed_edges=[])
        for line in q["lines"]:
            moved[line["id"]] = (before, after)
    for b in raw["bubbles"]:
        if b["line_id"] not in moved:
            continue
        (a0, b0, a1, b1), (c0, d0, c1, d1) = moved[b["line_id"]]

        def to(x, y, a0=a0, b0=b0, a1=a1, b1=b1, c0=c0, d0=d0, c1=c1, d1=d1):
            return c0 + (x - a0) / max(a1 - a0, 1e-9) * (c1 - c0), d0 + (y - b0) / max(b1 - b0, 1e-9) * (d1 - d0)
        bx = b["box"]
        cx, cy = to(bx["x"] + bx["w"] / 2, bx["y"] + bx["h"] / 2)
        inside = lambda v, lo, span, size: min(max(v, lo), lo + span - size) if size <= span else v
        x = min(max(inside(cx - bx["w"] / 2, c0, c1 - c0, bx["w"]), 0.0), 1 - bx["w"])
        y = min(max(inside(cy - bx["h"] / 2, d0, d1 - d0, bx["h"]), 0.0), 1 - bx["h"])
        b["box"] = {**bx, "x": x, "y": y}
        if b.get("tail"):
            b["tail"] = [min(1.0, max(0.0, v)) for v in to(*b["tail"])]
    raw["layout_id"] = layout_id
    return Page.model_validate(raw)


def _undrawn(ep: Episode) -> dict[str, str]:
    """Generated balloons the page shows without artwork -> the input hash artwork for them is made
    at (service.balloon_hash, as start_balloon_art plans it)."""
    ps, st, sc, es = service.pages(ep), service.state(ep), service.script(ep), service.settings(ep)
    ups = service.post_view(ps, st, sc, es)[3]
    shown, out = service.shown_ids(ps, st, ups), {}
    for page in ps:
        owners, art = page.owners(), {b.id: b.generated for b in service.showing(page, ups, st, es).bubbles}
        for b in page.bubbles:
            if b.mode == "generated" and art.get(b.id) is None and b.line_id in owners:
                p, line = owners[b.line_id]
                out[str(b.id)] = service.balloon_hash(b, p, line, shown[str(p.id)], es)
    return out


def notices(ep: Episode) -> list[dict]:
    """What a run lists: placement flags (a tail-less balloon among them), staging checks, renders
    that found no pose in the library, generated balloons drawn as vector. None of them stops a run
    but a balloon that collides or overflows (`blocking`): the plan stops those for repair."""
    ps, st, sc, es = service.pages(ep), service.state(ep), service.script(ep), service.settings(ep)
    ups = service.post_view(ps, st, sc, es)[3]
    placed, _, checks = service.bubbles_view(ps, st, sc, es, ups)
    out = []
    for page in ps:
        owners = page.owners()
        for b in page.bubbles:
            if b.line_id not in owners:
                continue
            p, line = owners[b.line_id]
            where = f"Page {page.index + 1}, panel {p.order + 1}, line {p.lines.index(line) + 1}"
            for flag in (placed[str(page.id)]["placements"].get(str(b.id)) or {}).get("attention", []):
                out.append({"stage": "bubbles", "target": str(p.id), "message": f"{where}: {export.PLACEMENT.get(flag, flag)}",
                            "blocking": flag in PLACEMENT_STOPS})  # fmt: skip
            if b.mode == "generated" and b.generated is not None and b.generated.detection == "fallback_vector":
                out.append({"stage": "balloon_art", "target": str(p.id), "message": f"{where}: the generated balloon is drawn as vector ({b.generated.reason})",
                            "blocking": False})  # fmt: skip
        for p in page.in_order():
            c = checks.get(str(p.id))
            if c and c["attention"]:
                out.append({"stage": "bubbles", "target": str(p.id), "message": c["message"] or f"Page {page.index + 1}, panel {p.order + 1}: {c['attention']}",
                            "blocking": False})  # fmt: skip
            run = service._current_run(st, str(p.id))
            pose = ((run or {}).get("snapshot") or {}).get("pose") or {}
            if pose.get("status") == "no_match":
                out.append({"stage": "render", "target": str(p.id), "message": f"Page {page.index + 1}, panel {p.order + 1}: {pose.get('reason')}",
                            "blocking": False})  # fmt: skip
            if bare := [x["lead"] for x in ((run or {}).get("snapshot") or {}).get("pictures", []) if x["artifact_id"] is None]:
                who = ", ".join(sc.sheets.characters[i].name if i in sc.sheets.characters else f"#{i}" for i in bare)
                out.append({"stage": "render", "target": str(p.id), "blocking": False,  # plan 24
                            "message": f"Page {page.index + 1}, panel {p.order + 1}: {who} has no reference picture, so is drawn from tags"})  # fmt: skip
            if skipped := ((run or {}).get("snapshot") or {}).get("skipped"):  # MOSS 3: Anima-only stages, skipped
                why = "; ".join(s["reason"] for s in skipped)
                out.append({"stage": "render", "target": str(p.id), "blocking": False,
                            "message": f"Page {page.index + 1}, panel {p.order + 1}: skipped on MOSS: {why}"})  # fmt: skip
        pr = st["runs"].get(st.get("page_runs", {}).get(str(page.id)) or "")
        if pr is not None and pr["status"] == "done" and pr.get("notice") and any(p.image_id in pr["outputs"] for p in page.panels):  # MOSS 4: shown cuts
            out.append({"stage": "render", "target": None, "blocking": False, "message": f"Page {page.index + 1}: {pr['notice']}"})
    return out


# --- the preflight


def _script_input(ep: Episode, given: dict | None) -> dict | None:
    """The situation input every script stage of a run follows, read when the stage needs it. Before
    beats exist, the one the run was given, else the latest beats run's. Once they exist, the one they
    were written from (`_written_from`), however the beats changed since the run began."""
    st, sc = service.state(ep), service.script(ep)
    if service.status(st, sc, "beats") != "empty" and (written := _written_from(ep)) is not None:
        return written
    if given is not None:
        return cast_stage.input_of(ep, given)
    run = st["runs"].get(service._stage(st, "beats").get("run_id") or "")
    return cast_stage.input_of(ep, run and run.get("input"))


def _written_from(ep: Episode) -> dict | None:
    """The input of the beats run whose result is the current beats; for beats edited by hand since,
    the newest that wrote any. Not merely the latest submitted: a regeneration that failed, went stale
    or is still running did not write what the episode shows."""
    st, sc = service.state(ep), service.script(ep)
    doc = service._doc(sc, "beats")
    wrote = [r for r in st["runs"].values() if r["stage"] == "beats" and r.get("result") and r["status"] != "stale"]
    current = [r for r in wrote if doc is not None and service.doc_hash(type(doc).model_validate(r["result"])) == service.doc_hash(doc)]
    return (current or wrote or [{}])[-1].get("input")


def _same_input(given: dict, written: dict | None) -> bool:
    """A run's situation input is the one the episode's beats were written from: once beats exist the
    run never writes them again, so a different one would be acknowledged and silently not used."""
    try:
        return written is not None and BeatsInput.model_validate(given).model_dump() == BeatsInput.model_validate(written).model_dump()
    except ValidationError:
        return False


def preflight(store: Store, settings: Settings, pipelines: dict, engine, ep: Episode, formats: list[str],
              given: dict | None = None, layout_provider: str | None = None) -> dict:
    """What a run of the episode would do and what stops it, before any expensive work: inputs and
    limits, the providers it would call (that a key is set, never the key), the model files and
    pipelines its stages need, Mica's state, the scorer for more than one candidate, the font assets
    and the disk an export takes. Counts, the defaults it runs with and a time range from this
    episode's own timings (PRIOR before any). Nothing is changed, nothing is read into it that is
    secret, and no provider stands in for another."""
    from studio.comic.hybrid_service import adopt, cramped

    ep = adopt(ep)
    ps, st, sc, es = service.pages(ep), service.state(ep), service.script(ep), service.settings(ep)
    candidates = 1
    colour_match = False
    blocking, info = [], []
    cast_problem = cast_stage.unfinished(ep)
    if cast_problem:
        blocking.append(cast_problem)
    inp = _script_input(ep, given)
    try:
        beats_in = BeatsInput.model_validate(inp) if inp is not None else None
    except ValidationError as e:
        blocking.append(f"the situation input is not valid: {e.errors()[0]['msg']}")
        beats_in = None
    if given is not None and beats_in is not None and service.status(service.state(ep), sc, "beats") != "empty" \
            and not _same_input(cast_stage.input_of(ep, given), _written_from(ep)):
        blocking.append("the situation, leads or locations differ from the ones these beats were written from: generate the beats "
                        "again in Script › Beats to run from them, or put the form back as the beats were written")  # fmt: skip
    todo_script = {s: script_todo(ep, s) for s in SCRIPT}
    generates = [s for s, t in todo_script.items() if t == "generate"]
    if "beats" in generates and beats_in is None:
        blocking.append("write the situation, leads and locations (Script › Beats) or the beats first: there is nothing to run from")
    # No character: generated beats would hold none, and stored beats without one leave the panels none to keep.
    if (not cast_problem and "beats" in generates and beats_in is not None and not beats_in.lead_ids) or service.leadless(sc):
        blocking.append(NO_LEAD)
    provider = beats_in.provider if beats_in else "gemini"
    if generates and provider in llm.KEYS and not os.environ.get(llm.KEYS[provider], "").strip():
        blocking.append(f"{llm.KEYS[provider]} is not set: the script stages ask {llm.NAMES[provider]} "
                        "(set it in Settings and restart, or choose another provider)")
    for s in generates:
        if f"comic.{s}" not in pipelines:
            blocking.append(f"this server does not run comic.{s}")
    # The panel count: the panel script's when there is one, else the stated range per page.
    pages_n = len(sc.page_split.pages) if sc.page_split else (beats_in.page_count if beats_in else len(ps))
    if sc.panels is not None or todo_script["panels"] == "accepted":
        low = high = sum(len(p.panels) for p in ps) if todo_script["panels"] == "accepted" else len(sc.panels.panels)
    else:
        low, high = pages_n * PANELS_PER_PAGE[0], pages_n * PANELS_PER_PAGE[1]
    # Layout: the adopted provider, or the one named; never another in its place.
    chooser = service.chooser(store, mica.missing(settings))
    named = layout_provider or chooser["provider"]
    ready = {p["id"]: p for p in chooser["providers"]}[named]
    asks = todo_script["panels"] != "accepted" or bool(layout_todo(ep)["ask"])
    if asks and not ready["ready"]:
        blocking.append(f"layouts are asked of {ready['name']}, which cannot answer: {ready['why']}")
    if asks and "comic.layout" not in pipelines:
        blocking.append("this server does not run comic.layout")
    info.append(f"layouts: {ready['name']}" + (" (adopted)" if named == "mica" else "" if layout_provider else " (Mica not adopted)"))
    # Rendering: Anima (or MOSS with CharRef), the scorer for more than one candidate, the face detailer.
    renders = len(render_todo(ep)) if todo_script["panels"] == "accepted" else high
    paged = service.paged(es)
    if paged:  # MOSS 4: a render is a page
        renders = len({service.page_with(ps, service.panel(ps, pid)).id for pid, _ in render_todo(ep)}) \
            if todo_script["panels"] == "accepted" else pages_n  # fmt: skip
    for name in ('comic.hybrid', 't2i.moss', 'inpaint.anima', 'sam.mask', 'comic.hybrid_crop', 'comic.hybrid_mask',
                 'comic.hybrid_composite', 'comic.page_cut', 'comic.page_scaffold'):
        if renders and name not in pipelines:
            blocking.append(f"this server does not run {name}")
    if renders and not service.moss(es) and engine is not None and engine.has(ANIMA) \
            and not (settings.models_dir / ANIMA_FOLDER / "modular_model_index.json").is_file():
        blocking.append(f"Anima is not converted at {ANIMA_FOLDER}: run `python tools/convert_anima29b.py`")
    from studio.engine.comic_dependencies import hybrid_dependencies
    blocking.extend(f"{d['name']} is missing or invalid at {d['destination']}"
                    for d in hybrid_dependencies(settings.models_dir, anima_int8=settings.anima_int8) if not d['ready'])
    info.append('workflow: natural-language MOSS page, detected frames and people, reference-guided Anima corrections, vector dialogue')
    # The frames Draw would refuse (hybrid_service.cramped): on pages the run draws afresh, not
    # resumes, and whose layout it will not ask for first.
    if todo_script["panels"] == "accepted":
        asked = {pid for ids in layout_todo(ep).values() for pid in ids}
        fresh = {pid for pid, action in render_todo(ep) if action == "render"}
        for page in ps:
            if str(page.id) not in asked and any(str(p.id) in fresh for p in page.panels):
                blocking.extend(cramped(page))
    if renders and es.candidates > 1 and not paged and (why := scoring.missing(settings)):
        blocking.append(f"{es.candidates} candidates need the scorer: {why}")
    # Post stages.
    ups = service.post_view(ps, st, sc, es)[3]
    upscaling = sum(1 for v in ups.values() if v["required"] and v["status"] != "done")
    if es.upscale.enabled or es.upscale.panels:
        up = pipelines.get("upscale.seedvr2")
        why = seedvr2_missing(up.weights_dir) if up is not None else "upscale.seedvr2 is not installed on this server"
        if why and (upscaling or es.upscale.enabled):
            blocking.append(f"upscaling is on, and SeedVR2 cannot run: {why}")
    for name, on in (("comic.colour", colour_match), ("comic.unify", service.unifying(es)), ("comic.bubbles", True)):
        if on and name not in pipelines:
            blocking.append(f"this server does not run {name}")
    generated = [b for p in ps for b in p.bubbles if b.mode == "generated"]
    if generated and "comic.balloon_art" not in pipelines:
        blocking.append("generated balloons need comic.balloon_art, which this server does not run")
    # Fonts and the disk an export takes.
    try:
        fonts = lettering.manifest()
        gone = [f for f, entry in fonts.items() if not (lettering.FONTS_DIR / entry["file"]).is_file()]
    except (OSError, ValueError, KeyError):
        gone = ["the font manifest"]
    if gone:
        blocking.append(f"font assets are missing ({', '.join(gone)}): the lettering cannot be drawn")
    need = PAGE_BYTES * pages_n * sum(f != "layered" for f in formats)
    if "layered" in formats:
        drawn = any(p.image_id is not None for page in ps for p in page.panels)
        need += export.estimate(store, ep, settings.data_dir) if drawn else high * es.candidates * 3 * 2 * 1024**2
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(settings.data_dir).free
    if free < 2 * need:
        blocking.append(f"the exports need about {need / 1024**2:.0f} MB and the data disk has {free / 1024**2:.0f} MB free")
    # The estimate, from this episode's own timings where it has them.
    own = lambda est, prior: (est["low"], est["high"]) if est else prior
    cand = own(service.render_estimate(st), PRIOR["moss_candidate" if service.moss(es) else "candidate"])
    per_render = [es.candidates * c + (PRIOR["score"][k] if es.candidates > 1 else 0) + (PRIOR["detail"][k] if service.detailing(es) else 0)
                  for k, c in enumerate(cand)]  # fmt: skip
    if paged:  # a page each: its render, upscale and cut
        per_render = list(own(service.page_estimate(st), PRIOR['hybrid_page']))
    fewest = renders if todo_script["panels"] == "accepted" or paged else low  # renders at the low end
    if todo_script["panels"] == "accepted":
        passes = service.post_view(ps, st, sc, es)[2]
        unifies = sum(1 for v in passes.values() if v["required"] and not v["current"])
    else:
        unifies = high if service.unifying(es) else 0
    lo_hi = lambda n, pair: [n * pair[0], n * pair[1]]
    parts = {
        "script": lo_hi(len(generates), PRIOR["script"]),
        "layout": lo_hi(pages_n if asks else 0, PRIOR["layout"]),
        "render": [fewest * per_render[0], renders * per_render[1]],
        "colour": lo_hi(len(sc.scenes) or 1, PRIOR["colour"]) if colour_match else [0, 0],
        "unify": lo_hi(unifies, own(service.unify_estimate(st), PRIOR["unify"])),
        "upscale": lo_hi(upscaling, own(service.upscale_estimate(st), PRIOR["upscale"])),
        "bubbles": lo_hi(high, PRIOR["detect"]),
        "balloon_art": lo_hi(sum(b.generated is None for b in generated), PRIOR["balloon_art"]),  # art not drawn yet
        "export": lo_hi(pages_n * len(formats), PRIOR["export"]),
    }  # fmt: skip
    flags = [n["message"] for n in notices(ep)]
    return {
        "blocking": blocking,
        "notices": info + flags,
        "counts": {"pages": pages_n, "panels_low": low, "panels_high": high, "candidates": candidates, "renders": renders,
                   "unify": unifies, "upscale": upscaling, "generated_balloons": len(generated), "formats": len(formats)},
        "defaults": {"candidates": candidates, "detail_faces": service.detailing(es), "colour_match": colour_match,
                     "unify": service.unifying(es), "upscale": es.upscale.enabled, "colour_mode": es.colour_mode,
                     "renderer": es.renderer},
        "providers": {"script": provider, "layout": named},
        "estimate": {"low": round(sum(v[0] for v in parts.values())), "high": round(sum(v[1] for v in parts.values())), "parts": parts},
        "disk": {"free_bytes": free, "need_bytes": need},
    }  # fmt: skip


# --- the run record


def runs(ep: Episode) -> dict:
    return service.state(ep).get("orchestrations", {})


def latest(ep: Episode) -> dict | None:
    st = service.state(ep)
    return st.get("orchestrations", {}).get(st.get("orchestration") or "")


def _new(request_id: str, mode: str, formats: list[str], inp: dict | None, provider: str | None, revision: int, estimate: dict) -> dict:
    at = now().isoformat()
    return {
        "id": str(uuid.uuid4()), "request_id": request_id, "mode": mode, "target": "export", "formats": formats,
        "input": inp, "layout_provider": provider, "status": "running", "current_stage": None,
        "start_revision": revision, "resumed_revision": None, "created_at": at, "updated_at": at, "finished_at": None,
        "error": None, "cancel_requested": False,
        "stage_runs": [{"stage": s, "status": "pending", "run_ids": [], "job_ids": [], "input_hash": None, "attempts": 0,
                        "seconds": 0.0, "note": None, "started_at": None, "finished_at": None, "exports": {}, "before": None}
                       for s in STAGES],
        "attention": [], "estimate": estimate, "actual_metrics": {"seconds": 0.0, "jobs": [], "stages": {}},
        "passed": [], "continue": None,
    }  # fmt: skip


def _stage_rec(run: dict, stage: str) -> dict:
    return next(r for r in run["stage_runs"] if r["stage"] == stage)


def _active(st: dict, but: str | None = None) -> dict | None:
    """The episode's active (running or paused) run other than `but`: at most one may be, whichever
    run record a request names."""
    return next((r for r in st.get("orchestrations", {}).values() if r["status"] in ACTIVE and r["id"] != but), None)


class Runner:
    """The episode runs of one app: their tasks on the event loop, and what each waits on."""

    def __init__(self, store: Store, queue, settings: Settings):
        self.store, self.queue, self.settings = store, queue, settings
        self.tasks: dict[str, asyncio.Task] = {}  # run id -> its drive
        self.waiting: dict[str, tuple[str, str, str]] = {}  # run id -> (episode id, "run" | "export", the id it waits on)
        self.drawn: dict[str, dict[tuple[str, str], str]] = {}  # run id -> (balloon, input hash) its drive sent for artwork -> why it has none

    # --- requests (on the event loop)

    def preflight(self, ep: Episode, formats: list[str], inp: dict | None, provider: str | None) -> dict:
        return preflight(self.store, self.settings, self.queue.pipelines, self.queue.engine, ep, formats, inp, provider)

    def start(self, ep: Episode, revision: int, request_id: str, mode: str, formats: list[str], inp: dict | None,
              provider: str | None) -> dict:
        """A new run of the episode, or the one this request_id started. Conflict: the episode changed
        since `revision`, or another run is active; Refused: the preflight's first blocking reason."""
        st = service.state(ep)
        held = st.setdefault("orchestrations", {})
        if (seen := next((r for r in held.values() if r["request_id"] == request_id), None)) is not None:
            return seen
        if (cur := _active(st)) is not None:
            raise service.Conflict(f"a run of this episode is {cur['status']}: continue, resume or cancel it first")
        if ep.revision != revision:
            raise service.Conflict(f"the episode changed since revision {revision}; reload it")
        pf = self.preflight(ep, formats, inp, provider)
        if pf["blocking"]:
            raise Refused(pf["blocking"][0])
        run = _new(request_id, mode, list(dict.fromkeys(formats)), inp, provider, ep.revision, pf["estimate"])
        ended = [r for r in held.values() if r["status"] not in ACTIVE]
        for old in sorted(ended, key=lambda r: r["created_at"])[: max(0, len(ended) - KEPT_RUNS + 1)]:
            del held[old["id"]]
        held[run["id"]], st["orchestration"] = run, run["id"]
        st['renderer'] = 'hybrid'
        service.put_state(self.store, ep.id, st)
        self._launch(ep.id, run["id"])
        return run

    def resume(self, ep: Episode, run_id: str, revision: int) -> dict:
        """Continue a paused run (what is in review at its gate is accepted as it stands), or resume a
        stopped, cancelled or interrupted one from the document as it is now: every stage is planned
        again, so only missing or stale work is submitted. A running one is returned as it is."""
        st = service.state(ep)
        run = st.get("orchestrations", {}).get(run_id)
        if run is None:
            raise service.Invalid(f"no run {run_id} in this episode")
        if run["status"] == "running" and run_id in self.tasks:
            return run
        if run["status"] == "done":
            raise service.Invalid("this run has finished: start a new one")
        if ep.revision != revision:
            raise service.Conflict(f"the episode changed since revision {revision}; reload it")
        if (cur := _active(st, run_id)) is not None:
            raise service.Conflict(f"another run of this episode is {cur['status']}: continue or cancel it first")
        from studio.engine.comic_dependencies import require_hybrid
        try:
            require_hybrid({'models_dir': self.settings.models_dir, 'anima_int8': self.settings.anima_int8})
        except ValueError as e:
            raise service.Invalid(str(e)) from e
        st['renderer'] = 'hybrid'
        run["continue"] = run["current_stage"] if run["status"] == "paused" else None
        run.update(status="running", error=None, cancel_requested=False, finished_at=None, resumed_revision=ep.revision)
        run["attention"] = [a for a in run["attention"] if not a["blocking"]]
        for rec in run["stage_runs"]:
            if rec["status"] in ("stopped", "cancelled", "interrupted", "running"):
                rec["status"] = "pending"
        st["orchestration"] = run_id
        service.put_state(self.store, ep.id, st)
        self._launch(ep.id, run_id)
        return run

    def cancel(self, ep: Episode, run_id: str) -> dict:
        """Stop the run: the stage job it waits on is cancelled through its own run's cancel (the queue
        stops it at its next step; what earlier steps saved stays attached), an export stops at its next
        page. Idempotent; a run that ended is left as it is."""
        run = runs(ep).get(run_id)
        if run is None:
            raise service.Invalid(f"no run {run_id} in this episode")
        if run["status"] not in ACTIVE:
            return run
        if run["status"] == "paused" or run_id not in self.tasks:
            return self._end(ep.id, run_id, "cancelled")
        run = self._record(ep.id, run_id, lambda r: r.update(cancel_requested=True))
        self._propagate(run_id)
        return run

    def reopen(self, ep: Episode, run_id: str, stage: str, revision: int) -> Episode:
        """Send a gate's accepted output back to review and pause the run there, so the user edits it
        and continues. Script stages: the document's acceptance is dropped (the stages after it read
        review too); layout: the pages' accepted answers; render: the accepted renders; bubbles: the
        gate is to pass again."""
        run = self._idle(ep, run_id, revision)
        if stage not in GATES:
            raise service.Invalid(f"{stage} has no review gate")
        st = service.state(ep)
        if stage in SCRIPT:
            st["script"].get(stage, {}).pop("accepted", None)
        elif stage == "layout":
            for entry in st["layouts"].values():
                entry.pop("accepted", None)
        elif stage == "render":
            for entry in st["panels"].values():
                r = st["runs"].get(entry.get("run_id") or "")
                if r is not None and r["status"] == "accepted":
                    r["status"] = "review"
                entry.pop("accepted", None)
        run = st["orchestrations"][run_id]
        run["passed"] = [g for g in run["passed"] if g != stage]
        run.update(status="paused", current_stage=stage, finished_at=None)
        _stage_rec(run, stage)["status"] = "review"
        st["orchestration"] = run_id  # an earlier run reopened is the episode's run again
        return service._write(self.store, ep, revision, stage_state_json=json.dumps(st))

    def reset(self, ep: Episode, run_id: str, stage: str, revision: int) -> Episode:
        """Put a stage's previous output back: a script document's newest overwritten version, the
        frames a layout replaced when this run applied it, each panel's previous render (still on
        record, its image kept). Invalid where the stage keeps no previous output."""
        run = self._idle(ep, run_id, revision)
        st = service.state(ep)
        if stage in SCRIPT:
            kept = service._stage(st, stage).get("replaced") or []
            if not kept:
                raise service.Invalid(f"the {service.WHAT[stage]} keeps no earlier version to go back to")
            ep = service.save_script(self.store, ep, revision, stage, kept[0][service.DOCS[stage][1]])
        elif stage == "layout":
            before = _stage_rec(run, "layout").get("before")
            if not before:
                raise service.Invalid("this run applied no layout to take back")
            ps = service.pages(ep)
            raw = [p.model_dump(mode="json") for p in ps]
            for page in raw:
                if (b := before.get(page["id"])) is not None:
                    frames = {q["id"]: q for q in b["panels"]}
                    for q in page["panels"]:
                        if q["id"] in frames:
                            q.update(polygon=frames[q["id"]]["polygon"], bleed_edges=frames[q["id"]]["bleed_edges"])
                    page["layout_id"], page["bubbles"] = b["layout_id"], b["bubbles"]
            ep = service.save(self.store, ep, revision, raw, None)
            ep = self._clear_before(ep, run_id)
        elif stage == "render":
            ps = service.pages(ep)
            changed = False
            for page in ps:
                for p in page.panels:
                    pid = str(p.id)
                    cur = service._current_run(st, pid)
                    prev = next((r for r in reversed(list(st["runs"].values()))
                                 if r["stage"] == "render" and r["targets"] == [pid] and r is not cur
                                 and r["status"] in ("review", "accepted") and service._chosen(r)[0] is not None), None)  # fmt: skip
                    if cur is None or prev is None:
                        continue
                    image, seed, _ = service._chosen(prev)
                    service._show(ps, p, image, seed, service._render_size(prev))
                    prev["status"] = "review"
                    st["panels"][pid] = {"run_id": prev["id"]}
                    changed = True
            if not changed:
                raise service.Invalid("no panel has an earlier render to go back to")
            ep = service._write(self.store, ep, revision, pages_json=service._dump(ps), stage_state_json=json.dumps(st))
        else:
            raise service.Invalid(f"{stage} keeps no previous output here: use its own controls (Use original, Use source)")
        return ep

    def _clear_before(self, ep: Episode, run_id: str) -> Episode:
        self._record(ep.id, run_id, lambda r: _stage_rec(r, "layout").update(before=None))
        return self.store.get(Episode, ep.id)

    def _idle(self, ep: Episode, run_id: str, revision: int) -> dict:
        run = runs(ep).get(run_id)
        if run is None:
            raise service.Invalid(f"no run {run_id} in this episode")
        if run["status"] == "running":
            raise service.Invalid("the run is running: cancel it, or wait for its gate, first")
        if (other := _active(service.state(ep), run_id)) is not None:  # it would change what that run works on
            raise service.Conflict(f"another run of this episode is {other['status']}: continue or cancel it first")
        if ep.revision != revision:
            raise service.Conflict(f"the episode changed since revision {revision}; reload it")
        return run

    # --- startup and shutdown

    def recover(self) -> None:
        """At startup, after service.recover reconciled the child runs the queue lost: a run the last
        process was driving is `interrupted`, its stage too; Resume takes it on from the document."""
        for ep in self.store.episodes():
            st = service.state(ep)
            lost = [r for r in st.get("orchestrations", {}).values() if r["status"] == "running"]
            for run in lost:
                run.update(status="interrupted", error="the app stopped while this run was running: resume it")
                for rec in run["stage_runs"]:
                    if rec["status"] == "running":
                        rec.update(status="interrupted", note="the app stopped during this stage")
            if lost:
                service.put_state(self.store, ep.id, st)

    async def stop(self) -> None:
        """The app is stopping: the drives end where they are (recover marks them interrupted)."""
        for task in list(self.tasks.values()):
            task.cancel()
        for task in list(self.tasks.values()):
            with contextlib.suppress(BaseException):  # each drive's own end; the app is stopping
                await task

    # --- the drive

    def _launch(self, episode_id: str, run_id: str) -> None:
        task = asyncio.create_task(self._drive(episode_id, run_id))
        self.tasks[run_id] = task
        task.add_done_callback(lambda _: self.tasks.pop(run_id, None))

    def _record(self, episode_id: str, run_id: str, change: Callable[[dict], object]) -> dict | None:
        """Change the run's record as stored now (read and written with no await between: nothing on
        the event loop writes in between). The revision stays: progress is not an edit."""
        ep = self.store.get(Episode, episode_id)
        if ep is None:
            return None
        st = service.state(ep)
        run = st.get("orchestrations", {}).get(run_id)
        if run is None:
            return None
        change(run)
        run["updated_at"] = now().isoformat()
        service.put_state(self.store, episode_id, st)
        return run

    def _run(self, episode_id: str, run_id: str) -> dict | None:
        ep = self.store.get(Episode, episode_id)
        return None if ep is None else runs(ep).get(run_id)

    def _stopping(self, episode_id: str, run_id: str) -> bool:
        run = self._run(episode_id, run_id)
        return run is None or run.get("cancel_requested", False)

    def _end(self, episode_id: str, run_id: str, status: str, error: str | None = None) -> dict | None:
        def change(r):
            r.update(status=status, error=error, finished_at=now().isoformat() if status in ("done", "cancelled") else None)
            if status == "cancelled":
                for rec in r["stage_runs"]:
                    if rec["status"] in ("running", "review"):
                        rec["status"] = "cancelled"
        return self._record(episode_id, run_id, change)

    def _attend(self, episode_id: str, run_id: str, stage: str, items: list[dict]) -> None:
        """Replace the stage's attention with `items`."""
        self._record(episode_id, run_id, lambda r: r.update(attention=[a for a in r["attention"] if a["stage"] != stage] + items))

    def _propagate(self, run_id: str) -> None:
        """A cancel reaching what the run waits on now."""
        if (held := self.waiting.get(run_id)) is None:
            return
        episode_id, kind, ident = held
        if kind == "export":
            if (job := export.RUNNING.get(ident)) is not None:
                job.cancel.set()
            return
        ep = self.store.get(Episode, episode_id)
        if ep is not None and ident in service.state(ep)["runs"]:
            service.cancel(self.store, self.queue.cancel, ep, ident)

    async def _drive(self, episode_id: str, run_id: str) -> None:
        """Sweeps over STAGES until one that began at the revision the episode still has wrote the
        exports and the episode still has it: every stage then found its work current (a panel edited
        while balloons were placed renders again first), and every format is of that one revision (an
        edit landing while they were written is planned and exported again)."""
        began = time.monotonic()
        settled: dict[str, tuple[str, str | None]] = {}  # stage -> what it ended as in an earlier sweep
        try:
            for _ in range(SWEEPS):
                revision = self._ep(episode_id).revision
                for stage in STAGES:
                    if stage == "export" and self._ep(episode_id).revision != revision:
                        break  # this sweep changed the episode, or an edit came: plan every stage again first
                    if (ended := await self._step(episode_id, run_id, stage, settled)) is not None:
                        self._end(episode_id, run_id, *ended)
                        return
                else:
                    if self._ep(episode_id).revision == revision:
                        self._end(episode_id, run_id, "done")
                        self._record(episode_id, run_id, lambda r: r.update(current_stage=None))
                        return
            why = "the episode kept changing while the run finished it: review it, then resume"
            self._attend(episode_id, run_id, "export", [*self._kept(episode_id, run_id, "export"),
                                                        {"stage": "export", "target": None, "message": why, "blocking": True}])
            self._end(episode_id, run_id, "stopped", why)
        except asyncio.CancelledError:
            raise  # the app is stopping: recover marks the run interrupted
        except Exception as e:  # an unexpected failure stops the run with its reason
            log.exception("episode run %s failed", run_id)
            self._end(episode_id, run_id, "stopped", f"the run failed unexpectedly: {e!r}")
        finally:
            self.waiting.pop(run_id, None)
            self.drawn.pop(run_id, None)
            self._record(episode_id, run_id, lambda r: r["actual_metrics"].update(wall_seconds=round(time.monotonic() - began, 2)))

    async def _step(self, episode_id: str, run_id: str, stage: str, settled: dict) -> tuple | None:
        """One stage, recorded; how the run ends there ((status, error)), or None to go on. A later
        sweep that finds nothing to do keeps the note the stage ended with before."""
        if self._stopping(episode_id, run_id):
            return ("cancelled",)
        start = time.monotonic()
        self._record(episode_id, run_id, lambda r, s=stage: (
            r.update(current_stage=s),
            _stage_rec(r, s).update(status="running", started_at=now().isoformat(), finished_at=None)))
        status, note, target = await getattr(self, f"_{stage}")(episode_id, run_id)
        if status == "review":
            status, note, target = self._gate(episode_id, run_id, stage)
        if note is None and settled.get(stage, ("",))[0] == status:
            note = settled[stage][1]
        settled[stage] = (status, note)
        seconds = time.monotonic() - start

        def settle(r, s=stage, status=status, note=note, seconds=seconds):
            rec = _stage_rec(r, s)
            rec.update(status=status, note=note, finished_at=now().isoformat(), seconds=round(rec["seconds"] + seconds, 2))
            r["actual_metrics"]["stages"][s] = rec["seconds"]
            r["actual_metrics"]["seconds"] = round(r["actual_metrics"]["seconds"] + seconds, 2)
        self._record(episode_id, run_id, settle)
        if status == "cancelled" or self._stopping(episode_id, run_id):
            return ("cancelled",)
        if status == "review":
            return ("paused",)
        if status == "stopped":
            self._attend(episode_id, run_id, stage, [*self._kept(episode_id, run_id, stage),
                                                     {"stage": stage, "target": target, "message": note, "blocking": True}])
            return ("stopped", note)
        return None

    def _kept(self, episode_id: str, run_id: str, stage: str) -> list[dict]:
        run = self._run(episode_id, run_id) or {"attention": []}
        return [a for a in run["attention"] if a["stage"] == stage and not a["blocking"]]

    def _gate(self, episode_id: str, run_id: str, stage: str) -> tuple[str, str | None, str | None]:
        """A gate with outputs in review: to_end (or a Continue at this gate) accepts them as they
        stand; review mode pauses."""
        run = self._run(episode_id, run_id)
        if run["mode"] != "to_end" and run.get("continue") != stage:
            return "review", None, None
        try:
            self._accept(episode_id, run_id, stage)
        except (service.Invalid, service.Conflict, ValueError) as e:
            return "stopped", _message(e), None
        self._record(episode_id, run_id, lambda r: r.update(passed=[*r["passed"], stage], **{"continue": None}))
        return "done", "accepted", None

    def _accept(self, episode_id: str, run_id: str, stage: str) -> None:
        """Accept the gate's outputs in review, each read from the episode as it is now."""
        ep = self.store.get(Episode, episode_id)
        if stage in SCRIPT:
            if service.status(service.state(ep), service.script(ep), stage) == "review":
                service.accept(self.store, ep, ep.revision, stage, None, service.doc_hash(service._doc(service.script(ep), stage)))
        elif stage == "layout":
            self._apply_layouts(episode_id, run_id)
        elif stage == "render":
            for pid, r in renders_in_review(ep):
                ep = self.store.get(Episode, episode_id)
                service.accept(self.store, ep, ep.revision, "render", r["id"], r["input_hash"])

    def _apply_layouts(self, episode_id: str, run_id: str) -> None:
        """Each page's answer in review accepted as the page stands: a page with no layout yet takes
        the answer's frames (as the editor applies them) and is saved first, the frames it replaced
        kept on the run for Reset (the earliest per page: a reopened layout applied again keeps what
        the run first replaced); a page already on the answer's layout keeps its frames as edited; a
        page laid out by hand on another layout stays manual (layout_todo leaves it)."""
        ep = self.store.get(Episode, episode_id)
        ps, st = service.pages(ep), service.state(ep)
        views = service._layouts_view(ep, ps, st)
        by_id = {str(p.id): p for p in ps}
        picks = {pid: v["result"] for pid, v in views.items() if v["status"] == "review" and v["result"]
                 and by_id[pid].layout_id in (None, v["result"]["layout_id"])}  # fmt: skip
        if not picks:
            return
        apply = {pid for pid in picks if by_id[pid].layout_id is None}
        if apply:
            new = [apply_frames(p, picks[str(p.id)]["layout_id"], picks[str(p.id)]["frames"]) if str(p.id) in apply else p for p in ps]
            ep = service.save(self.store, ep, ep.revision, [p.model_dump(mode="json") for p in new], None)
            self._keep_before(episode_id, run_id, ps, apply)
        ep = self.store.get(Episode, episode_id)
        service.accept_layouts(self.store, ep, ep.revision, [{"page_id": pid, "question_hash": res["question_hash"]} for pid, res in picks.items()])

    def _keep_before(self, episode_id: str, run_id: str, ps: list[Page], ids: set[str]) -> None:
        """The frames and balloons the pages `ids` had before this run laid them out, kept for Reset:
        the earliest per page (a reopened layout applied again keeps what the run first replaced)."""
        before = {str(p.id): {"layout_id": p.layout_id, "bubbles": [b.model_dump(mode="json") for b in p.bubbles],
                              "panels": [{"id": str(q.id), "polygon": [list(v) for v in q.polygon], "bleed_edges": list(q.bleed_edges)} for q in p.panels]}
                  for p in ps if str(p.id) in ids}  # fmt: skip
        self._record(episode_id, run_id, lambda r: _stage_rec(r, "layout").update(before={**before, **(_stage_rec(r, "layout").get("before") or {})}))

    # --- starting and waiting

    def _start(self, episode_id: str, run_id: str, stage: str, fn: Callable[[Episode], dict]) -> dict | str:
        """Start a stage operation on the episode as it is now; its run and job are recorded on the
        stage. The reason as a string when the operation refuses (the stage stops there)."""
        ep = self.store.get(Episode, episode_id)
        try:
            out = fn(ep)
        except (service.Invalid, service.Conflict, ValidationError, ValueError, KeyError) as e:
            return _message(e)
        job_id = out.get("job_id")
        job = job_id and self.store.get(Job, job_id)

        def note(r):
            rec = _stage_rec(r, stage)
            rec["run_ids"].append(out["run_id"])
            rec["attempts"] += 1
            if job_id is not None:
                rec["job_ids"].append(job_id)
                r["actual_metrics"]["jobs"].append({"stage": stage, "job_id": job_id, "pipeline": job.pipeline if job else None})
        self._record(episode_id, run_id, note)
        return out

    async def _wait(self, episode_id: str, run_id: str, stage_run_id: str, job_id: int | None) -> dict | None:
        """Until the stage run's job ends, then the episode reconciled and the stage run as it ended.
        A cancel asked meanwhile reaches the job (_propagate)."""
        self.waiting[run_id] = (episode_id, "run", stage_run_id)
        try:
            if self._stopping(episode_id, run_id):
                self._propagate(run_id)
            while job_id is not None:
                job = self.store.get(Job, job_id)
                if job is None or job.status in TERMINAL:
                    break
                await asyncio.sleep(POLL)
        finally:
            self.waiting.pop(run_id, None)
        ep = self.store.get(Episode, episode_id)
        if ep is None:
            return None
        ep = service.reconcile(self.store, ep)
        return service.state(ep)["runs"].get(stage_run_id)

    async def _op(self, episode_id: str, run_id: str, stage: str, fn: Callable[[Episode], dict]) -> dict | str:
        """_start, then _wait: the stage run as it ended, or the reason it could not start."""
        out = self._start(episode_id, run_id, stage, fn)
        if isinstance(out, str):
            return out
        ended = await self._wait(episode_id, run_id, out["run_id"], out.get("job_id"))
        return ended if ended is not None else "the episode was deleted"

    def _ep(self, episode_id: str) -> Episode:
        ep = self.store.get(Episode, episode_id)
        if ep is None:
            raise RuntimeError("the episode was deleted")
        return ep

    @property
    def submit(self):
        return self.queue.submit

    # --- the stages: each returns (status, note, target), status done | skipped | review | stopped | cancelled

    async def _beats(self, episode_id: str, run_id: str):
        return await self._script(episode_id, run_id, "beats")

    async def _pages(self, episode_id: str, run_id: str):
        return await self._script(episode_id, run_id, "pages")

    async def _panels(self, episode_id: str, run_id: str):
        return await self._script(episode_id, run_id, "panels")

    async def _script(self, episode_id: str, run_id: str, stage: str):
        what = service.WHAT[stage]
        for _ in range(PASSES):
            ep = self._ep(episode_id)
            todo = script_todo(ep, stage)
            if todo != "generate":
                return ("done", None, None) if todo == "accepted" else ("review", None, None)
            raw = self._input(ep, run_id, stage)
            if raw is None:
                return "stopped", "write the situation, leads and locations (Script › Beats) or the beats, then resume", None
            ended = await self._op(episode_id, run_id, stage, lambda e, raw=raw: service.start_script(
                self.store, self.submit, e, e.revision, str(uuid.uuid4()), stage, raw, self.settings.local_context))
            if isinstance(ended, str):
                return "stopped", f"the {what}: {ended}", None
            if self._stopping(episode_id, run_id) or ended["status"] == "cancelled":
                return "cancelled", None, None
            if ended["status"] == "failed":
                return "stopped", f"the {what} failed: {ended['error']}", None
            # review: the next pass reads it; stale: an edit came meanwhile, so plan again
        return "stopped", f"the {what} kept changing while it was generated: review it, then resume", None

    def _input(self, ep: Episode, run_id: str, stage: str) -> dict | None:
        run = runs(ep)[run_id]
        beats = _script_input(ep, run["input"])
        if stage == "beats":
            return beats
        provider = {k: beats[k] for k in ("provider", "model")} if beats else {}
        if stage == "pages":
            st = service.state(ep)
            last = st["runs"].get(service._stage(st, "pages").get("run_id") or "")
            count = (beats or {}).get("page_count") or (last and last["input"].get("page_count")) or len(service.pages(ep))
            return PagesInput.model_validate({**provider, "page_count": count}).model_dump()
        return PanelsInput.model_validate(provider).model_dump()

    async def _layout(self, episode_id: str, run_id: str):
        run = self._run(episode_id, run_id)
        provider = run["layout_provider"]
        asked_once: set[str] = set()
        for _ in range(PASSES):
            ep = self._ep(episode_id)
            todo = layout_todo(ep)
            if todo["wait"]:
                st = service.state(ep)
                r = service._layout_run(st, todo["wait"][0])
                await self._wait(episode_id, run_id, r["id"], r["job_id"])
                continue
            ask = [pid for pid in todo["ask"] if pid not in asked_once]
            if not ask:
                if todo["ask"]:
                    index = {str(p.id): p.index + 1 for p in service.pages(ep)}
                    first = todo["ask"][0]
                    st = service.state(ep)
                    r = service._layout_run(st, first)
                    why = ((r or {}).get("results", {}).get(first) or {}).get("error") or (r or {}).get("error") or "no answer"
                    return "stopped", f"page {index[first]}'s layout: {why}", first
                run = self._run(episode_id, run_id)
                generated = bool(_stage_rec(run, "layout").get("generated")) and "layout" not in run["passed"]
                return ("review", None, None) if todo["review"] or generated else ("done", None, None)
            asked_once.update(ask)
            lib = await asyncio.to_thread(layouts.library)
            ep = self._ep(episode_id)
            asked = await asyncio.to_thread(service.layout_questions, ep, ask, lib)
            # A page with nothing to ask takes the generated layout from its intent (what the
            # editor offers there), applied as a manual layout.
            empty = [pid for pid, q in asked.items() if "error" in q]
            if empty and (why := self._fallback(episode_id, run_id, empty)) is not None:
                return "stopped", why, empty[0]
            questions = {pid: q for pid, q in asked.items() if "error" not in q}
            if not questions:
                continue
            chooser = service.chooser(self.store, mica.missing(self.settings))
            name = provider or chooser["provider"]
            ready = {p["id"]: p for p in chooser["providers"]}[name]
            if not ready["ready"]:
                return "stopped", f"layouts are asked of {ready['name']}, which cannot answer: {ready['why']}", None
            ended = await self._op(episode_id, run_id, "layout", lambda e, questions=questions, name=name: service.start_layout(
                self.store, self.submit, e, e.revision, str(uuid.uuid4()), questions, name))
            if isinstance(ended, str):
                return "stopped", f"layout: {ended}", None
            if self._stopping(episode_id, run_id) or ended["status"] == "cancelled":
                return "cancelled", None, None
        return "stopped", "the pages kept changing while their layouts were asked: review them, then resume", None

    def _fallback(self, episode_id: str, run_id: str, page_ids: list[str]) -> str | None:
        ep = self._ep(episode_id)
        sc, ps = service.script(ep), service.pages(ep)
        new = []
        for p in ps:
            if str(p.id) not in page_ids:
                new.append(p)
                continue
            gen = layouts.fallback(layouts.intent(p, sc))
            try:
                new.append(apply_frames(p, gen["id"], [q["polygon"] for q in gen["panels"]]))
            except ValueError as e:
                return str(e)
        try:
            service.save(self.store, ep, ep.revision, [p.model_dump(mode="json") for p in new], None)
        except (service.Invalid, service.Conflict, ValidationError) as e:
            return _message(e)
        self._keep_before(episode_id, run_id, ps, set(page_ids))
        # Laid out by the run, like an answer: the layout gate shows them before anything is rendered.
        self._record(episode_id, run_id, lambda r: _stage_rec(r, "layout").update(
            generated=list(dict.fromkeys([*(_stage_rec(r, "layout").get("generated") or []), *page_ids]))))
        index = {str(p.id): p.index + 1 for p in ps}
        self._attend(episode_id, run_id, "layout", [*self._kept(episode_id, run_id, "layout"), *(
            {"stage": "layout", "target": pid, "blocking": False,
             "message": f"Page {index[pid]}: no library layout fits it; it takes the layout generated from its intent"}
            for pid in page_ids)])  # fmt: skip
        return None

    async def _render(self, episode_id: str, run_id: str):
        done: set[str] = set()  # panels this drive rendered: never twice (no repeated GPU work, no OOM loop)
        draw = lambda pl: poses.draw(self.store, self.settings.data_dir, episode_id, pl)
        while True:
            ep = self._ep(episode_id)
            try:
                todo = render_todo(ep)
            except service.Invalid as e:
                return "stopped", _message(e), None
            if not todo:
                break
            pid, action = todo[0]
            where = _where(ep, pid)
            if pid in done:
                return "stopped", f"{where} changed again after it was rendered: review it, then resume", pid
            done.add(pid)
            if action == "wait":
                r = service._current_run(service.state(ep), pid)
                ended = await self._wait(episode_id, run_id, r["id"], r["job_id"])
            elif action == "detail":
                ended = await self._detail(episode_id, run_id, pid)
            else:
                ended = await self._op(episode_id, run_id, "render", lambda e, pid=pid, action=action: service.start_render(
                    self.store, self.submit, e, e.revision, str(uuid.uuid4()), pid, None, action == "resume",
                    scoring.missing(self.settings), None, draw))
            if isinstance(ended, str):
                return "stopped", f"{where}: {ended}", pid
            if self._stopping(episode_id, run_id) or (ended or {}).get("status") == "cancelled":
                return "cancelled", None, None
            if ended is None or ended["status"] not in ("review", "accepted"):
                why = (ended or {}).get("attention") or (ended or {}).get("error") or "it did not finish"
                # The reason stays the backend's English (DESIGN.md); what to press is Korean.
                ep, snap = self._ep(episode_id), (ended or {}).get("snapshot") or {}
                if (p := service.panel(service.pages(ep), pid)) is None:  # removed since: no button to describe
                    return "stopped", f"{where} failed: {why}", pid
                page = service.page_with(service.pages(ep), p)
                if snap.get("renderer") == "hybrid":
                    page_run = service.state(ep)["runs"].get(snap.get("page_run"), {})
                    return "stopped", f"{hybrid_stop(page, page_run)} ({why})", pid
                return "stopped", (f"{page.index + 1}쪽 {p.order + 1}번째 칸에서 멈췄습니다. "
                                   f"'다시 시도'를 누르면 그 칸을 다시 그립니다. ({why})"), pid
        found = [n for n in notices(self._ep(episode_id)) if n["stage"] == "render"]
        self._attend(episode_id, run_id, "render", found)
        moss = sum("skipped on MOSS" in n["message"] for n in found)
        note = f"MOSS: {moss} panel{'s' * (moss != 1)} skipped Anima-only steps (listed below)" if moss else None
        return ("review", note, None) if renders_in_review(self._ep(episode_id)) else ("done", note, None)

    async def _detail(self, episode_id: str, run_id: str, pid: str):
        """The kept candidate detailed again at the episode's setting (Keep, as the panel's button)."""
        ep = self._ep(episode_id)
        run = service._current_run(service.state(ep), pid)
        index = run["candidates"]["selected_index"]
        try:
            ep = service.keep(self.store, self.submit, ep, ep.revision, pid, index)
        except (service.Invalid, service.Conflict) as e:
            return _message(e)
        r = service._current_run(service.state(ep), pid)

        def note(x):
            rec = _stage_rec(x, "render")
            rec["run_ids"].append(r["id"])
            rec["job_ids"].append(r["job_id"])
            x["actual_metrics"]["jobs"].append({"stage": "render", "job_id": r["job_id"], "pipeline": "comic.render"})
        self._record(episode_id, run_id, note)
        return await self._wait(episode_id, run_id, r["id"], r["job_id"])

    async def _colour(self, episode_id: str, run_id: str):
        ep = self._ep(episode_id)
        if service.paged(service.settings(ep)):
            return 'skipped', 'the hybrid page keeps its shared background palette', None
        if not service.settings(ep).colour_match:
            return "skipped", "colour matching is off", None
        for _ in range(PASSES):
            ep = self._ep(episode_id)
            ps, st, sc, es = service.pages(ep), service.state(ep), service.script(ep), service.settings(ep)
            tints = service.colour_view(ps, st, sc, es)[1]
            scenes = list(dict.fromkeys(str(p.scene_id) for page in ps for p in page.panels
                                        if (v := tints.get(str(p.id))) and v["required"] and not v["current"]))  # fmt: skip
            if not scenes:
                mono = sum(1 for v in tints.values() if v["planned"] == "skipped_mono")
                return "done", f"{mono} monochrome panel{'s' if mono != 1 else ''} left as drawn" if mono else None, None
            ended = await self._op(episode_id, run_id, "colour", lambda e, scenes=scenes: service.start_colour(
                self.store, self.submit, e, e.revision, str(uuid.uuid4()), scenes))
            if isinstance(ended, str):
                return "stopped", f"colour match: {ended}", None
            if self._stopping(episode_id, run_id) or ended["status"] == "cancelled":
                return "cancelled", None, None
            if ended["status"] == "failed":
                return "stopped", f"colour match failed: {ended['error']}", None
        return "stopped", "the colour match kept going stale: review the scenes, then resume", None

    async def _unify(self, episode_id: str, run_id: str):
        ep = self._ep(episode_id)
        es = service.settings(ep)
        if not es.unify.enabled:
            return "skipped", "the unifying pass is off", None
        if service.moss(es):
            return "skipped", f"MOSS: {service.ANIMA_ONLY['unify']}", None
        for _ in range(PASSES):
            ep = self._ep(episode_id)
            ps, st, sc, es = service.pages(ep), service.state(ep), service.script(ep), service.settings(ep)
            passes = service.post_view(ps, st, sc, es)[2]
            need = [pid for pid, v in passes.items() if v["required"] and not v["current"]]
            if not need:
                return "done", None, None
            if bad := next((pid for pid in need if passes[pid]["error"]), None):
                return "stopped", f"{_where(ep, bad)}: {passes[bad]['error']}", bad
            ended = await self._op(episode_id, run_id, "unify", lambda e, need=need: service.start_unify(
                self.store, self.submit, e, e.revision, str(uuid.uuid4()), need))
            if isinstance(ended, str):
                return "stopped", f"unifying pass: {ended}", None
            if self._stopping(episode_id, run_id) or ended["status"] == "cancelled":
                return "cancelled", None, None
            if ended["status"] == "failed":
                return "stopped", f"the unifying pass failed: {ended['error']}. Retry passes the rest", None
        return "stopped", "the unifying pass kept going stale: review the panels, then resume", None

    async def _upscale(self, episode_id: str, run_id: str):
        ep = self._ep(episode_id)
        ps, st, sc, es = service.pages(ep), service.state(ep), service.script(ep), service.settings(ep)
        ups = service.post_view(ps, st, sc, es)[3]
        if not any(v["enabled"] for v in ups.values()):
            return "skipped", "upscaling is off", None
        need = [pid for pid, v in ups.items() if v["required"] and v["status"] != "done"]
        if not need:
            sharp = sum(v["enabled"] and v["status"] == "skipped_sufficient" for v in ups.values())
            return "done", f"{sharp} panel{'s' * (sharp != 1)} already as sharp as drawn" if sharp else None, None
        up = self.queue.pipelines.get("upscale.seedvr2")
        missing = seedvr2_missing(up.weights_dir) if up is not None else "upscale.seedvr2 is not installed on this server"
        ended = await self._op(episode_id, run_id, "upscale", lambda e: service.start_upscale(
            self.store, self.submit, e, e.revision, str(uuid.uuid4()), need, missing))
        if isinstance(ended, str):
            return "stopped", f"upscale: {ended}", None
        if self._stopping(episode_id, run_id) or ended["status"] == "cancelled":
            return "cancelled", None, None
        if ended["status"] == "failed":
            return "stopped", f"the upscale failed: {ended['error']}. Retry upscales the rest", None
        return "done", None, None

    async def _bubbles(self, episode_id: str, run_id: str):
        for _ in range(PASSES):
            ep = self._ep(episode_id)
            ps, st, sc, es = service.pages(ep), service.state(ep), service.script(ep), service.settings(ep)
            placed = service.bubbles_view(ps, st, sc, es, service.post_view(ps, st, sc, es)[3])[0]
            stale = [pid for pid, v in placed.items() if v["status"] != "current"]
            if not stale:
                found = [n for n in notices(ep) if n["stage"] == "bubbles"]
                self._attend(episode_id, run_id, "bubbles", [n for n in found if not n["blocking"]])
                if stops := [n for n in found if n["blocking"]]:  # moved or reworded there, Resume places it again
                    more = f" (and {len(stops) - 1} more)" if len(stops) > 1 else ""
                    return "stopped", f"{stops[0]['message']}{more}: move it or shorten the line, then resume", stops[0]["target"]
                passed = "bubbles" in (self._run(episode_id, run_id) or {}).get("passed", [])
                return ("done", None, None) if passed else ("review", None, None)
            ended = await self._op(episode_id, run_id, "bubbles", lambda e, stale=stale: service.start_bubbles(
                self.store, self.submit, e, e.revision, str(uuid.uuid4()), stale))
            if isinstance(ended, str):
                return "stopped", f"balloon placement: {ended}", None
            if self._stopping(episode_id, run_id) or ended["status"] == "cancelled":
                return "cancelled", None, None
            if ended["status"] == "failed":
                return "stopped", f"balloon placement failed: {ended['error']}", None
        return "stopped", "the pages kept changing while their balloons were placed: review them, then resume", None

    async def _balloon_art(self, episode_id: str, run_id: str):
        ep = self._ep(episode_id)
        if not any(b.mode == "generated" for page in service.pages(ep) for b in page.bubbles):
            return "skipped", "no balloon is set to Generated", None
        # Tried once per balloon and input: a result dropped because its balloon moved meanwhile is drawn
        # again for where it is now; one that failed at this input is drawn as vector and said so.
        drawn = self.drawn.setdefault(run_id, {})
        missing = _undrawn(ep)
        need = [bid for bid, h in missing.items() if (bid, h) not in drawn]
        if need:
            ended = await self._op(episode_id, run_id, "balloon_art", lambda e: service.start_balloon_art(
                self.store, self.submit, e, e.revision, str(uuid.uuid4()), need))
            if self._stopping(episode_id, run_id) or (isinstance(ended, dict) and ended["status"] == "cancelled"):
                return "cancelled", None, None
            why = ended if isinstance(ended, str) else ended["error"] or "no artwork came back"
            drawn.update({(bid, missing[bid]): why for bid in need})  # keyed by the input it was sent at
        ep = self._ep(episode_id)
        failed = {why for bid, h in _undrawn(ep).items() if (why := drawn.get((bid, h)))}
        self._attend(episode_id, run_id, "balloon_art", [
            *[n for n in notices(ep) if n["stage"] == "balloon_art"],
            *[{"stage": "balloon_art", "target": None, "blocking": False,
               "message": f"generated balloon artwork failed ({why}): those balloons are drawn as vector"} for why in sorted(failed)]])  # fmt: skip
        return "done", "drawn as vector" if failed else None, None

    async def _lettering(self, episode_id: str, run_id: str):
        ep = self._ep(episode_id)
        for page in service.pages(ep):
            if why := service.unfinished(page):
                return "stopped", why, str(page.id)
        return "done", None, None

    async def _export(self, episode_id: str, run_id: str):
        run = self._run(episode_id, run_id)
        made = []
        for fmt in run["formats"]:
            ep = self._ep(episode_id)
            page_ids = [str(p.id) for p in service.pages(ep)]
            blocking, attention = export.preflight(self.store, ep, page_ids, self.settings.data_dir)
            if blocking:
                return "stopped", blocking[0], None
            if stops := [n for n in notices(ep) if n["blocking"]]:  # never exported past: what stops at the balloons stops here too
                return "stopped", stops[0]["message"], stops[0]["target"]
            # What it exports past is what the run already listed as notices, recorded in the manifest.
            out = export.begin(self.store, ep, self.settings.data_dir, fmt, page_ids, attention, str(uuid.uuid4()))
            self._record(episode_id, run_id, lambda r, fmt=fmt, out=out: _stage_rec(r, "export")["exports"].update({fmt: out["export_id"]}))
            if out["status"] == "running":
                self.waiting[run_id] = (episode_id, "export", out["export_id"])
                try:
                    if self._stopping(episode_id, run_id):
                        self._propagate(run_id)
                    while out["export_id"] in export.RUNNING:
                        await asyncio.sleep(POLL)
                finally:
                    self.waiting.pop(run_id, None)
            e = service.state(self._ep(episode_id))["exports"].get(out["export_id"], {})
            if e.get("status") == "cancelled" or self._stopping(episode_id, run_id):
                return "cancelled", None, None
            if e.get("status") != "ready":
                return "stopped", f"the {fmt} export failed: {e.get('error')}", None
            made.append(fmt)
        return "done", ", ".join(made), None


# A panel's people in plain Korean counting words; more are counted in digits.
_PEOPLE = {2: "두 사람", 3: "세 사람", 4: "네 사람"}


def hybrid_stop(page: Page, page_run: dict) -> str:
    """What 다시 시도 (the run's resume) and 다시 그리기 (the panel's Draw) each do now for a hybrid
    page that stopped the run, in plain Korean (the person's decision, 2026-11-08; DESIGN.md).
    Draw is refused when hybrid_service.cramped refuses a fresh composition; the frame redraws are
    spent when a frame of the run's saved analysis failed the last of its hybrid.FRAME_REDRAWS."""
    head = f"{page.index + 1}쪽에서 멈췄습니다."
    draw = "'다시 그리기'를 누르면 쪽 전체를 새로 그립니다."
    if hybrid_service.cramped(page):
        tight = layouts.cramped(page)
        n = tight[0]["people"] if tight else 0
        why = f"{_PEOPLE.get(n, f'{n}명')}이 들어갈 칸이 너무 좁습니다." if tight else "그리기에는 칸이 너무 작습니다."
        return (f"{head} {why} '다시 시도'를 누르면 저장된 그림부터 이어서 그립니다. '다시 그리기'는 지금 막혀 있습니다. "
                "먼저 '이 쪽 › 레이아웃 고르기'에서 다른 레이아웃을 고르세요.")
    frames = ((page_run.get("hybrid") or {}).get("analysis") or {}).get("panels") or []
    spent = [i for i, f in enumerate(frames)
             if len(a := f.get("attempts") or []) > hybrid.FRAME_REDRAWS and "review" in a[-1]]
    if spent:
        return (f"{head} {spent[0] + 1}번째 칸을 {hybrid.FRAME_REDRAWS}번 다시 그렸습니다. 그래도 인물이 맞지 않습니다. "
                f"'다시 시도'를 누르면 저장된 그림을 다시 확인합니다. 그 칸은 더 그리지 않습니다. 그림을 보고 직접 정하세요. {draw}")
    return (f"{head} '다시 시도'를 누르면 저장된 그림부터 이어서 그립니다. 인물이 맞지 않는 칸은 그 칸만 다시 그립니다. {draw}")


def _where(ep: Episode, pid: str) -> str:
    for page in service.pages(ep):
        for p in page.panels:
            if str(p.id) == pid:
                return f"page {page.index + 1}, panel {p.order + 1}"
    return f"panel {pid}"


def _message(e: Exception) -> str:
    if isinstance(e, ValidationError):
        return "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()[:3])
    arg = e.args[0] if e.args else repr(e)
    if isinstance(arg, list):  # service._paths: field errors
        return "; ".join(f"{'.'.join(map(str, x.get('loc', [])))}: {x.get('msg')}" for x in arg[:3])
    return str(arg)
