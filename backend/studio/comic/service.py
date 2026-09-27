"""Episode operations. All of them run on the event loop, the only thread that touches the store;
a recipe reaches `complete` through ctx.with_store.

Every change to the document or a stage adds one to the revision, in the same write (an export's
manifest entry does not), and a client's change names the revision it read (Conflict otherwise).
Stage state (`stage_state_json`):

    runs:     {run_id: {id, stage, targets, request_id, input_hash, job_id, status, outputs, error,
                        steps, attention}}
    requests: {request_id: run_id}          a repeated request returns its run
    panels:   {panel_id: {run_id, accepted}}  the panel's current run, and what was accepted
    exports:  {export_id: {page_id, page_hash, format, path, revision, width, height, created_at}}

A run's `steps` are planned when it is queued (pipeline, concrete request hash, seed, parents) and
get their `outputs` when it completes; after a crash or a cancel, what the job saved is matched
against them (reconcile). A render commits its image only while it is its panel's current run and
the panel's inputs still hash as they did when it was queued; any other result is kept as a late
(`stale`) result and stays an episode asset. Acceptance marks a run, never the whole document; an
edit to what the run depends on shows it `stale` again, its image still in place.
"""

import hashlib
import json
import os
import uuid
from collections.abc import Callable
from pathlib import Path

from studio.comic import lettering, render
from studio.comic.models import (
    MAX_BREAKS,
    MIN_SIDE,
    SCHEMA_VERSION,
    SERVER_FIELDS,
    EpisodeSettings,
    Page,
    Pages,
    Panel,
    blank_page,
    length,
)
from studio.engine.registry import ANIMA
from studio.jobs.store import Artifact, Episode, Job, Store, now
from studio.pipelines.t2i_anima import size as t2i_size

# One image per panel on Anima (phase 13 makes it candidates): what the plan fixes for phase 1.
RENDER = {"engine": 2, "megapixels": 1.0, "steps": 30, "batch": 1}
# What a render's input hash covers, versioned: a change here marks every image stale.
HASH_VERSION = 2


class Conflict(Exception):
    """The episode changed since the client read it (409)."""


class Invalid(ValueError):
    """A request the document cannot take (422); the message names what is wrong."""


def pages(ep: Episode) -> list[Page]:
    return Pages.model_validate({"pages": json.loads(ep.pages_json)}).pages


def _dump(ps: list[Page]) -> str:
    return json.dumps([p.model_dump(mode="json") for p in ps], ensure_ascii=False)


def settings(ep: Episode) -> EpisodeSettings:
    return EpisodeSettings.model_validate_json(ep.settings_json)


def state(ep: Episode) -> dict:
    return {"runs": {}, "requests": {}, "panels": {}, "exports": {}, **json.loads(ep.stage_state_json)}


def _hash(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _write(store: Store, ep: Episode, revision: int, **values) -> Episode:
    row = store.update_episode(ep.id, revision, **values)
    if row is None:
        raise Conflict(f"the episode changed since revision {revision}; reload it")
    return row


def panel(ps: list[Page], panel_id: str) -> Panel | None:
    return next((p for page in ps for p in page.panels if str(p.id) == panel_id), None)


def create(store: Store, title: str, page_count: int) -> Episode:
    ps = [blank_page(i) for i in range(page_count)]
    Pages(pages=ps)  # the same checks a save gets
    return store.add(Episode(id=str(uuid.uuid4()), title=title, pages_json=_dump(ps), schema_version=SCHEMA_VERSION))


def save(store: Store, ep: Episode, revision: int, raw_pages: list, title: str | None,
         new_settings: EpisodeSettings | None = None) -> Episode:
    """The whole page list, validated as one (pydantic.ValidationError) and against the episode's
    limits, the new ones when they change with it (Invalid). A panel's image and seed stay what
    the store holds: only a render or an import sets them."""
    new = Pages.model_validate({"pages": raw_pages}).pages
    if (why := lettering.check(new, new_settings or settings(ep))) is not None:
        raise Invalid(why)
    old = {str(p.id): p for page in pages(ep) for p in page.panels}
    for page in new:
        for p in page.panels:
            kept = old.get(str(p.id))
            for f in SERVER_FIELDS:
                setattr(p, f, getattr(kept, f) if kept else None)
    values = {"pages_json": _dump(new)}
    if title is not None:
        values["title"] = title
    if new_settings is not None:
        values["settings_json"] = new_settings.model_dump_json()
    return _write(store, ep, revision, **values)


def _ratio(p: Panel) -> str:
    """The panel's shape as t2i's ratio: the art is generated in the frame's aspect."""
    _, _, w, h = p.bounds
    return f"{round(w * render.W)}:{round(h * render.H)}"


def input_hash(p: Panel) -> str:
    """Everything a panel's render depends on, and nothing else: the prompt, the size t2i will
    generate at (a resize that keeps it keeps the image), the settings and the model. The crop,
    the lettering and the other panels are left out: changing them recomposes the page, no render."""
    return _hash({
        "v": HASH_VERSION,
        "pipeline": "t2i.anima",
        "model": ANIMA,
        "prompt": p.prompt,
        "size": t2i_size(_ratio(p), RENDER["megapixels"]),
        "settings": RENDER,
    })


def start_render(store: Store, submit: Callable[[str, dict], Job], ep: Episode, revision: int,
                 request_id: str, panel_id: str) -> dict:
    """Queue comic.render for one panel. `submit` is the queue's (pydantic.ValidationError for a
    request t2i refuses). Submit and the stage write happen with no await between them, so the
    run and its planned step are stored before the worker can start the job."""
    st = state(ep)
    if request_id in st["requests"]:
        run = st["runs"][st["requests"][request_id]]
        return {"run_id": run["id"], "job_id": run["job_id"], "revision": ep.revision}
    if ep.revision != revision:
        raise Conflict(f"the episode changed since revision {revision}; reload it")
    p = panel(pages(ep), panel_id)
    if p is None:
        raise Invalid(f"no panel {panel_id} in this episode")
    if not p.prompt.strip():
        raise Invalid("the panel has no prompt")
    run_id, h = str(uuid.uuid4()), input_hash(p)
    image = {**RENDER, "prompt": p.prompt, "ratios": [_ratio(p)]}
    job = submit("comic.render", {"episode_id": ep.id, "panel_id": panel_id, "run_id": run_id, "input_hash": h, "image": image})
    concrete = json.loads(job.request_json)["image"]  # as t2i stores it: defaults and the drawn seed
    step = {"target": panel_id, "pipeline": "t2i.anima", "request_hash": _hash(concrete), "seed": concrete["seed"], "parents": [], "outputs": None}
    st["runs"][run_id] = {
        "id": run_id, "stage": "render", "targets": [panel_id], "request_id": request_id, "input_hash": h,
        "job_id": job.id, "status": "running", "outputs": [], "error": None, "steps": [step], "attention": None,
    }  # fmt: skip
    st["requests"][request_id] = run_id
    st["panels"][panel_id] = {**st["panels"].get(panel_id, {}), "run_id": run_id}
    ep = _write(store, ep, revision, stage_state_json=json.dumps(st))
    return {"run_id": run_id, "job_id": job.id, "revision": ep.revision}


def _settle(ps: list[Page], st: dict, run: dict) -> None:
    """A run whose steps all have their outputs: its last image becomes its panel's while it is the
    panel's current run and the panel still hashes as it did when queued; otherwise the run keeps
    it as a late result (`stale`)."""
    last = run["steps"][-1]
    ids, pid = last["outputs"], run["targets"][0]
    p = panel(ps, pid)
    current = (
        p is not None and bool(ids) and st["panels"].get(pid, {}).get("run_id") == run["id"]
        and input_hash(p) == run["input_hash"]
    )  # fmt: skip
    run.update(status="review" if current else "stale", outputs=ids)
    if current:
        p.image_id, p.seed = ids[-1], last["seed"]


def complete(store: Store, episode_id: str, run_id: str, ids: list[int]) -> None:
    """A render's result, from its recipe. Only a run still running takes it: a repeated
    completion, or one reconcile already recovered, changes nothing. Nothing is written for a
    deleted episode."""
    ep = store.get(Episode, episode_id)
    if ep is None:
        return
    st, ps = state(ep), pages(ep)
    run = st["runs"].get(run_id)
    if run is None or run["status"] != "running":
        return
    run["steps"][-1]["outputs"] = ids
    _settle(ps, st, run)
    store.update_episode(ep.id, ep.revision, pages_json=_dump(ps), stage_state_json=json.dumps(st))  # the event loop: nothing wrote in between


def _recover(store: Store, ps: list[Page], run: dict, job: Job | None, st: dict) -> None:
    """A run whose job ended without completing it: the process died, or the job failed or was
    cancelled after a step had saved. Each planned step is matched against what the job saved
    (its pipeline, seed and parents). A step found exactly is taken, once; a step with nothing
    saved leaves the run failed or cancelled, to be run again; more than one candidate is
    ambiguous and waits for the user. Nothing is ever submitted again from here."""
    if not run["steps"]:  # nothing was planned (a phase 1 run whose job row is gone): nothing to match
        run.update(status="failed", error=(job.error or job.status) if job is not None else "the job is gone")
        return
    saved = store.job_artifacts(job.id) if job is not None else []
    taken = {i for s in run["steps"] for i in s["outputs"] or ()}
    for step in run["steps"]:
        if step["outputs"] is not None:
            continue
        found = [
            a.id for a in saved
            if a.id not in taken and a.pipeline == step["pipeline"] and a.seed == step["seed"]
            and json.loads(a.parent_ids)[: len(step["parents"])] == step["parents"]
        ]  # fmt: skip
        if len(found) != 1:
            ended = job.status if job is not None and job.status != "done" else "failed"
            error = (job.error or ended) if job is not None else "the job is gone"
            run.update(status="failed" if found else ended, error=error)
            if found:
                run["attention"] = (
                    f"job #{job.id} saved {len(found)} images that could each be this render's "
                    f"(#{', #'.join(map(str, found))}); none was attached. Render again, or import the one to keep"
                )
            return
        step["outputs"] = found
        taken.update(found)
    _settle(ps, st, run)
    run["attention"] = f"recovered from job #{job.id}, which ended {job.status}" + (f" ({job.error})" if job.error else "")


def reconcile(store: Store, ep: Episode) -> Episode:
    """Settle every run whose job has ended without completing it (see _recover). Runs whose job is
    still queued or running are left to it. Written only when something changed."""
    st, ps = state(ep), pages(ep)
    ended = []
    for run in st["runs"].values():
        if run["status"] != "running":
            continue
        job = store.get(Job, run["job_id"])
        if job is None or job.status in ("done", "failed", "cancelled"):
            ended.append((run, job))
    if not ended:
        return ep
    for run, job in ended:
        _recover(store, ps, run, job, st)
    return _write(store, ep, ep.revision, pages_json=_dump(ps), stage_state_json=json.dumps(st))


def cancel(store: Store, cancel_job: Callable[[int], object], ep: Episode, run_id: str) -> Episode:
    """Cancel a run's job. Idempotent: a run that already ended is left as it is. A running job
    stops only at its next step (after a model load, a minute or more), so the request is stored
    on the run: every view until then reads it as cancelling."""
    st = state(ep)
    run = st["runs"].get(run_id)
    if run is None:
        raise Invalid(f"no run {run_id} in this episode")
    if run["status"] == "running":
        cancel_job(run["job_id"])
        if not run.get("cancel_requested"):
            run["cancel_requested"] = True
            _write(store, ep, ep.revision, stage_state_json=json.dumps(st))
    return reconcile(store, store.get(Episode, ep.id))


def accept(store: Store, ep: Episode, revision: int, stage: str, run_id: str, input_hash_: str) -> Episode:
    """Accept a run's output for its panel. Only the panel's current run, in review, whose inputs
    still hash as the client and the server both read them; a failed or cancelled run never is.
    Accepting an accepted run again changes nothing."""
    st, ps = state(ep), pages(ep)
    run = st["runs"].get(run_id)
    if run is None or run["stage"] != stage:
        raise Invalid(f"no {stage} run {run_id} in this episode")
    pid = run["targets"][0]
    p = panel(ps, pid)
    if p is None:
        raise Invalid(f"the panel run {run_id} rendered was deleted")
    if st["panels"].get(pid, {}).get("run_id") != run_id:
        raise Conflict("a newer run replaced this one; reload it")
    if input_hash_ != run["input_hash"] or input_hash(p) != run["input_hash"]:
        raise Conflict("the panel changed since this image was made; render it again")
    if run["status"] == "accepted":
        return ep
    if run["status"] != "review":
        raise Invalid(f"a {run['status']} run cannot be accepted")
    if ep.revision != revision:
        raise Conflict(f"the episode changed since revision {revision}; reload it")
    run["status"] = "accepted"
    st["panels"][pid]["accepted"] = {"run_id": run_id, "image_id": run["outputs"][-1], "revision": revision + 1}
    return _write(store, ep, revision, stage_state_json=json.dumps(st))


def set_image(store: Store, ep: Episode, revision: int, panel_id: str, artifact_id: int) -> Episode:
    """An imported image as the panel's. Only an asset of this episode may be used."""
    if artifact_id not in {a.id for a in store.episode_artifacts(ep.id)}:
        raise Invalid(f"image #{artifact_id} does not belong to this episode")
    ps = pages(ep)
    p = panel(ps, panel_id)
    if p is None:
        raise Invalid(f"no panel {panel_id} in this episode")
    p.image_id, p.seed = artifact_id, None
    st = state(ep)
    st["panels"].pop(panel_id, None)  # no render owns it now
    return _write(store, ep, revision, pages_json=_dump(ps), stage_state_json=json.dumps(st))


def page_hash(page: Page) -> str:
    """What an export of the page shows: its art, frames and lettering."""
    return _hash(page.model_dump(mode="json"))


def view(store: Store, ep: Episode) -> dict:
    """The document as the API returns it (reconcile it first). A panel's stage is its current
    run's, `stale` once the panel no longer hashes as the run did (`run_status` keeps the run's
    own). `image_hash` is the input hash of the render that made the panel's image (None for an
    import), so the image reads stale after a failed or cancelled rerun too; the editor compares
    both hashes with the draft's (the preview's `input_hashes`). An export is stale once its page changed."""
    ps, st = pages(ep), state(ep)
    made = {i: r["input_hash"] for r in st["runs"].values() for i in r["outputs"]}  # image id -> its render's hash
    stages, attention = {}, []
    for page in ps:
        for p in page.in_order():
            run = st["runs"].get(st["panels"].get(str(p.id), {}).get("run_id") or "")
            if run is None:
                continue
            status, h = run["status"], input_hash(p)
            if status in ("review", "accepted") and h != run["input_hash"]:
                status = "stale"
            image_hash = made.get(p.image_id) if p.image_id is not None else None
            stages[str(p.id)] = {
                "status": status, "run_status": run["status"], "run_id": run["id"], "job_id": run["job_id"],
                "input_hash": run["input_hash"], "outputs": run["outputs"], "error": run["error"],
                "image_hash": image_hash, "image_stale": image_hash is not None and image_hash != h,
                "cancelling": run["status"] == "running" and run.get("cancel_requested", False),
            }  # fmt: skip
            if run["attention"] and status in ("review", "failed"):
                attention.append({"target": str(p.id), "message": f"Page {page.index + 1}, panel {p.order + 1}: {run['attention']}"})
    hashes = {str(p.id): page_hash(p) for p in ps}
    exports = [
        {**{k: e[k] for k in ("id", "page_id", "format", "width", "height", "created_at")},
         "stale": hashes.get(e["page_id"]) != e.get("page_hash")}
        for e in st["exports"].values()
    ]  # fmt: skip
    return {
        "id": ep.id,
        "title": ep.title,
        "revision": ep.revision,
        "created_at": ep.created_at,
        "updated_at": ep.updated_at,
        "settings": settings(ep).model_dump(),
        "pages": [p.model_dump(mode="json") for p in ps],
        "panels": stages,
        "attention": attention,
        "exports": exports,
    }


def artifact_bytes(store: Store, data_dir: Path, *ps: Page) -> Callable[[int], bytes | None]:
    """The panel images of `ps` for render.page_svg: paths looked up here, on the event loop;
    the files read by whichever thread renders."""
    paths = {}
    for page in ps:
        for p in page.panels:
            if p.image_id is not None and (art := store.get(Artifact, p.image_id)) is not None:
                paths[p.image_id] = data_dir / art.path

    def read(id: int) -> bytes | None:
        path = paths.get(id)
        return path.read_bytes() if path is not None and path.is_file() else None

    return read


def page_of(ep: Episode, page_id: str) -> Page:
    page = next((p for p in pages(ep) if str(p.id) == page_id), None)
    if page is None:
        raise Invalid(f"no page {page_id} in this episode")
    return page


def unfinished(page: Page) -> str | None:
    """Why the page cannot be exported yet, or None: a panel without art, a character no font
    draws, or a line that fits its balloon at no size (neither ever ships)."""
    empty = [p.order + 1 for p in page.in_order() if p.image_id is None]
    if empty:
        return f"page {page.index + 1} is unfinished: panel {', '.join(map(str, empty))} has no image"
    if why := lettering.undrawn(page):
        return why
    owners = page.owners()
    for b in page.bubbles:
        panel_, line = owners[b.line_id]
        if line.text.strip() and lettering.bubble(b, line, panel_).overflow:
            n = panel_.lines.index(line) + 1
            return (
                f"page {page.index + 1}, panel {panel_.order + 1}: line {n} does not fit its balloon even at "
                f"{lettering.MIN_PX} px; shorten it, add a break or make the balloon larger"
            )
    return None


def exports_dir(data_dir: Path, ep_id: str) -> Path:
    return data_dir / "comics" / ep_id


def export_png(ep: Episode, page: Page, png: bytes, data_dir: Path) -> dict:
    """Write one rendered page atomically (a temporary file renamed into place); the manifest
    entry to record. Its id is what the download route takes, never a path."""
    export_id = str(uuid.uuid4())
    folder = exports_dir(data_dir, ep.id)
    folder.mkdir(parents=True, exist_ok=True)
    tmp = folder / f".{export_id}.tmp"
    tmp.write_bytes(png)
    os.replace(tmp, folder / f"{export_id}.png")
    return {
        "id": export_id,
        "page_id": str(page.id),
        "page_hash": page_hash(page),
        "format": "png",
        "path": f"comics/{ep.id}/{export_id}.png",
        "revision": ep.revision,
        "width": render.W,
        "height": render.H,
        "created_at": now().isoformat(),
    }


def record_exports(store: Store, episode_id: str, entries: list[dict]) -> bool:
    """Exports change no document, so the revision stays; the manifest is only added to. The row
    is read here, not before rendering: a run or export started meanwhile stays recorded (the
    event loop: nothing writes between this read and write). False when the episode is gone."""
    ep = store.get(Episode, episode_id)
    if ep is None:
        return False
    st = state(ep)
    st["exports"].update({e["id"]: e for e in entries})
    store.update(Episode, ep.id, stage_state_json=json.dumps(st))
    return True


def _v2_pages(raw: list) -> None:
    """Phase 1 pages as phase 2's: a panel's `box` becomes a rectangle polygon with its order."""
    for page in raw:
        for i, p in enumerate(page["panels"]):
            b = p.pop("box")
            # Phase 1 took any positive size and let x + w pass 1 by 1e-9: a frame narrower than
            # MIN_SIDE is widened in place, and no corner lands past the page.
            w, h = max(b["w"], MIN_SIDE), max(b["h"], MIN_SIDE)
            x, y = min(b["x"], 1 - w), min(b["y"], 1 - h)
            x1, y1 = min(x + w, 1.0), min(y + h, 1.0)
            p.update(order=i, polygon=[(x, y), (x1, y), (x1, y1), (x, y1)])


def _holds(panel: dict, x: float, y: float) -> bool:
    xs, ys = [c[0] for c in panel["polygon"]], [c[1] for c in panel["polygon"]]
    return min(xs) <= x <= max(xs) and min(ys) <= y <= max(ys)


def _v3_text(text: str) -> str:
    """A phase 2 bubble's text as a valid line. Phase 2 held at most 40 characters besides its
    breaks, and any number of breaks: past the MAX_BREAKS-th, the parts holding something are
    joined by spaces and blank ones (layout only) dropped, so at most 40 + 39 characters result."""
    parts = text.split("\n")
    if len(parts) <= MAX_BREAKS + 1:
        return text
    rest = [p for p in parts[MAX_BREAKS:] if p.strip()]
    return "\n".join(parts[:MAX_BREAKS] + ([" ".join(rest)] if rest else []))


def _v3_pages(raw: list) -> None:
    """Phase 2 pages as phase 3's. A bubble's text becomes a normal line of the panel its centre
    is in, first in reading order, while that panel has fewer than the default three; otherwise
    of the first panel with room (phase 2 held at most three per panel on a page, so one always
    has). An SFX keeps its size as font_px and its outline's width (0.14 em); Black Han Sans now
    draws it."""
    per_panel = EpisodeSettings().bubbles_per_panel
    for page in raw:
        panels = sorted(page["panels"], key=lambda p: p["order"])
        for p in panels:
            p["lines"] = []
        for b in page["bubbles"]:
            cx, cy = b["box"]["x"] + b["box"]["w"] / 2, b["box"]["y"] + b["box"]["h"] / 2
            room = [p for p in panels if len(p["lines"]) < per_panel] or panels
            owner = next((p for p in room if _holds(p, cx, cy)), room[0])
            line = {"id": str(uuid.uuid4()), "emotion": "normal", "text": _v3_text(b.pop("text"))}
            owner["lines"].append(line)
            b["line_id"] = line["id"]
        for sfx in page["sfx"]:
            size = sfx.pop("size")
            # An SFX is one line now; phase 2 let it break.
            sfx.update(text=sfx["text"].replace("\n", " "), font_px=size, stroke_px=round(size * 0.14, 2))


def _upgrade(store: Store, ep: Episode) -> Episode:
    """An episode of an older schema in this one. Phase 1's per-panel stage entries become runs,
    each with its planned step read back from its job; an image made for what the panel still is
    keeps its review."""
    raw = json.loads(ep.pages_json)
    if ep.schema_version < 2:
        _v2_pages(raw)
    _v3_pages(raw)
    ps = Pages.model_validate({"pages": raw}).pages
    # A line past its tenth break gains joining spaces (_v3_text): the limit rises to the longest
    # line (at most 79, by the user's choice), so the upgraded episode still saves.
    limits = settings(ep)
    longest = max((length(line.text) for p in ps for q in p.panels for line in q.lines), default=0)
    limits = limits.model_copy(update={"max_chars": max(limits.max_chars, longest)})
    done = {"pages_json": _dump(ps), "settings_json": limits.model_dump_json(), "schema_version": SCHEMA_VERSION}
    if ep.schema_version >= 2:
        return _write(store, ep, ep.revision, **done)
    old = json.loads(ep.stage_state_json)
    run_request = {r["run_id"]: rid for rid, r in old.get("runs", {}).items()}
    st = {"runs": {}, "requests": {}, "panels": {}, "exports": old.get("exports", {})}
    for pid, s in old.get("panels", {}).items():
        job = store.get(Job, s["job_id"])
        image = json.loads(job.request_json).get("image") if job is not None else None
        steps = [] if image is None else [{
            "target": pid, "pipeline": "t2i.anima", "request_hash": _hash(image), "seed": image["seed"], "parents": [],
            "outputs": None if s["status"] == "running" else s["outputs"],
        }]  # fmt: skip
        p, h = panel(ps, pid), s["input_hash"]
        if p is not None and h == hashlib.sha256(json.dumps({"prompt": p.prompt, "ratio": _ratio(p), "settings": RENDER}, sort_keys=True).encode()).hexdigest():
            h = input_hash(p)  # phase 1's hash of the same inputs
        rid = run_request.get(s["run_id"])
        st["runs"][s["run_id"]] = {
            "id": s["run_id"], "stage": "render", "targets": [pid], "request_id": rid, "input_hash": h,
            "job_id": s["job_id"], "status": s["status"], "outputs": s["outputs"], "error": s["error"],
            "steps": steps, "attention": None,
        }  # fmt: skip
        if rid is not None:
            st["requests"][rid] = s["run_id"]
        st["panels"][pid] = {"run_id": s["run_id"]}
    return _write(store, ep, ep.revision, stage_state_json=json.dumps(st), **done)


def recover(store: Store) -> None:
    """At startup, after the queue marked the jobs the last process lost: every episode brought to
    this schema, and its ended runs reconciled."""
    for ep in store.episodes():
        if ep.schema_version < SCHEMA_VERSION:
            ep = _upgrade(store, ep)
        reconcile(store, ep)
