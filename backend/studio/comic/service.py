"""Episode operations. All of them run on the event loop, the only thread that touches the store;
a recipe reaches `complete` through ctx.with_store.

Every change to the document or a stage adds one to the revision (an export's manifest entry
does not), and a client's change names the revision it read (Conflict otherwise). Stage state (`stage_state_json`):

    panels:  {panel_id: {status, run_id, job_id, input_hash, outputs, error}}
    runs:    {request_id: {run_id, job_id, panel_id}}   a repeated request returns its run
    exports: {export_id: {page_id, format, path, revision, width, height, created_at}}

A render commits its image only while the panel's inputs still hash as they did when it was
queued, and only for the run the panel last started; any other result stays an episode asset.
"""

import hashlib
import json
import os
import uuid
from collections.abc import Callable
from pathlib import Path

from studio.comic import render
from studio.comic.models import SERVER_FIELDS, Page, Pages, Panel, blank_page
from studio.jobs.store import Artifact, Episode, Job, Store, now

# One image per panel on Anima (phase 13 makes it candidates): what the plan fixes for phase 1.
RENDER = {"engine": 2, "megapixels": 1.0, "steps": 30, "batch": 1}


class Conflict(Exception):
    """The episode changed since the client read it (409)."""


class Invalid(ValueError):
    """A request the document cannot take (422); the message names what is wrong."""


def pages(ep: Episode) -> list[Page]:
    return Pages.model_validate({"pages": json.loads(ep.pages_json)}).pages


def _dump(ps: list[Page]) -> str:
    return json.dumps([p.model_dump(mode="json") for p in ps], ensure_ascii=False)


def state(ep: Episode) -> dict:
    return {"panels": {}, "runs": {}, "exports": {}, **json.loads(ep.stage_state_json)}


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
    return store.add(Episode(id=str(uuid.uuid4()), title=title, pages_json=_dump(ps)))


def save(store: Store, ep: Episode, revision: int, raw_pages: list, title: str | None) -> Episode:
    """The whole page list, validated as one (pydantic.ValidationError). A panel's image and seed
    stay what the store holds: only a render or an import sets them."""
    new = Pages.model_validate({"pages": raw_pages}).pages
    old = {str(p.id): p for page in pages(ep) for p in page.panels}
    for page in new:
        for p in page.panels:
            kept = old.get(str(p.id))
            for f in SERVER_FIELDS:
                setattr(p, f, getattr(kept, f) if kept else None)
    values = {"pages_json": _dump(new)}
    if title is not None:
        values["title"] = title
    return _write(store, ep, revision, **values)


def _size(p: Panel) -> str:
    """The panel's shape as t2i's ratio: the art is generated in the frame's aspect."""
    return f"{round(p.box.w * render.W)}:{round(p.box.h * render.H)}"


def input_hash(p: Panel) -> str:
    """Everything a panel's render depends on; a change marks its image stale."""
    key = {"prompt": p.prompt, "ratio": _size(p), "settings": RENDER}
    return hashlib.sha256(json.dumps(key, sort_keys=True).encode()).hexdigest()


def start_render(store: Store, submit: Callable[[str, dict], Job], ep: Episode, revision: int,
                 request_id: str, panel_id: str) -> dict:
    """Queue comic.render for one panel. `submit` is the queue's (pydantic.ValidationError for a
    request t2i refuses). Submit and the stage write happen with no await between them, so the
    job is linked before the worker can start it."""
    st = state(ep)
    if request_id in st["runs"]:
        return {**st["runs"][request_id], "revision": ep.revision}
    if ep.revision != revision:
        raise Conflict(f"the episode changed since revision {revision}; reload it")
    p = panel(pages(ep), panel_id)
    if p is None:
        raise Invalid(f"no panel {panel_id} in this episode")
    if not p.prompt.strip():
        raise Invalid("the panel has no prompt")
    run_id, h = str(uuid.uuid4()), input_hash(p)
    image = {**RENDER, "prompt": p.prompt, "ratios": [_size(p)]}
    job = submit("comic.render", {"episode_id": ep.id, "panel_id": panel_id, "run_id": run_id, "input_hash": h, "image": image})
    st["panels"][panel_id] = {"status": "running", "run_id": run_id, "job_id": job.id, "input_hash": h, "outputs": [], "error": None}
    st["runs"][request_id] = {"run_id": run_id, "job_id": job.id, "panel_id": panel_id}
    ep = _write(store, ep, revision, stage_state_json=json.dumps(st))
    return {"run_id": run_id, "job_id": job.id, "revision": ep.revision}


def complete(store: Store, episode_id: str, panel_id: str, run_id: str, input_hash_: str, ids: list[int], seed: int) -> None:
    """A render's result, from its recipe. The last image becomes the panel's only when this is
    the panel's current run and its inputs still hash the same; otherwise the run is marked stale
    and the image stays an asset of the episode. Nothing is written for a deleted episode."""
    ep = store.get(Episode, episode_id)
    if ep is None:
        return
    st, ps = state(ep), pages(ep)
    p, ps_state = panel(ps, panel_id), st["panels"].get(panel_id)
    if p is None or ps_state is None or ps_state["run_id"] != run_id:
        return
    current = input_hash(p) == input_hash_ and bool(ids)
    ps_state.update(status="review" if current else "stale", outputs=ids)
    values = {"stage_state_json": json.dumps(st)}
    if current:
        p.image_id, p.seed = ids[-1], seed
        values["pages_json"] = _dump(ps)
    store.update_episode(ep.id, ep.revision, **values)  # the event loop: nothing wrote in between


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


def view(store: Store, ep: Episode) -> dict:
    """The document as the API returns it. A panel's stage is read against its job (a run the
    process lost is `failed` once the queue marks it interrupted) and against its inputs (an image
    whose prompt changed since is `stale`)."""
    ps, st = pages(ep), state(ep)
    stages = {}
    for page in ps:
        for p in page.panels:
            s = st["panels"].get(str(p.id))
            if s is None:
                continue
            s = dict(s)
            if s["status"] == "running":
                job = store.get(Job, s["job_id"])
                if job is None or job.status in ("failed", "cancelled"):
                    s["status"], s["error"] = (job.status, job.error) if job else ("failed", "the job is gone")
            elif s["status"] == "review" and input_hash(p) != s["input_hash"]:
                s["status"] = "stale"
            stages[str(p.id)] = s
    return {
        "id": ep.id,
        "title": ep.title,
        "revision": ep.revision,
        "created_at": ep.created_at,
        "updated_at": ep.updated_at,
        "pages": [p.model_dump(mode="json") for p in ps],
        "panels": stages,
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
    """Why the page cannot be exported yet, or None."""
    empty = [i + 1 for i, p in enumerate(page.panels) if p.image_id is None]
    if empty:
        return f"page {page.index + 1} is unfinished: panel {', '.join(map(str, empty))} has no image"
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
