"""Phase 22: an episode's export as page PNGs, a layered package, PDF or CBZ; and the layered
package's import into a new episode.

An export is frozen when it starts: the pages as drawn (service.showing), their hashes and every
artifact they read are taken on the event loop (snapshot), then a thread writes the files one page
bitmap at a time (run) into the episode's export folder under `.<export_id>.tmp`, renamed into
place whole once every file is written. Its manifest entry (stage state `exports`) is recorded as
`running` first and as `ready`, `failed` or `cancelled` at the end; exports change no document, so
the revision stays. A cancelled or failed export removes its temporary folder only, after checking
that the folder lies below the export root. Nothing here goes through the job queue's outputs
(Output.file is the house MP4).

Reading order is the document's: pages 1..N in sequence, right to left within a page, said as
metadata (PDF /Direction /R2L, ComicInfo Manga=YesAndRightToLeft), never by reordering pages.

The layered package (EXPORT_SCHEMA) is the episode as documents plus the files they name:
manifest.json (models.ExportManifest), episode.json (models.LayeredEpisode), pages/NNNN.json (the
page document) and pages/NNNN.svg (the page as drawn, its images and fonts referenced relatively),
assets/<sha256>.png (each image once, by content) and fonts/ (the fonts the pages use, their OFL
notices and the font manifest). No absolute local path is ever written. Import checks the archive
and its stage state (read_package), then does the import in memory (rehearse), all before anything
is stored; then stores each asset as a comic.import artifact of the new episode and remaps every
artifact id (a failure from there takes back what it stored); page, panel, line and bubble UUIDs
stay. Runs are not carried, so nothing resumes; the stage results current at export are adopted
as current (adopt), and each panel's rollback history (history: candidates, earlier passes and
upscales, current or not) is kept in the episode's stage state as `layers`, so a reexport packages
it again.
"""

import asyncio
import hashlib
import io
import json
import os
import re
import shutil
import stat
import threading
import uuid
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from xml.etree import ElementTree
from xml.sax.saxutils import escape

from PIL import Image

from studio.comic import hybrid_service, lettering, render, service
from studio.comic.models import (
    EXPORT_SCHEMA,
    LEGACY_EXPORT_SCHEMA,
    SCHEMA_VERSION,
    EpisodeSettings,
    ExportFile,
    ExportManifest,
    LayeredEpisode,
    LayeredState,
    Page,
    Pages,
    Script,
)
from studio.jobs.store import Artifact, Character, Episode, Location, Store, now

DPI = 300  # the PDF page box: 1702 × 2400 px is 5.67 × 8 in (B5's ratio, not a print size)
MAX_ARCHIVE_BYTES = 2 * 1024**3
MAX_ENTRIES = 4096
MAX_EXPANDED = 8 * 1024**3
KINDS = ("image", "mask", "control")  # the artifact kinds a page names (a video never)
ZIP_TIME = (1980, 1, 1, 0, 0, 0)  # every entry's time: the same export gives the same archive
MIME = {"png": "image/png", "pdf": "application/pdf", "cbz": "application/vnd.comicbook+zip", "layered": "application/zip"}
# What a placement flag means (bubbles.place), as an export's attention list says it.
PLACEMENT = {
    "unknown_speaker": "its balloon has no tail: the speaker has no anchor in the art",
    "collision": "its balloon covers a face or another balloon, or reads out of order",
    "overflow": "its balloon does not fit the panel even at 24 px",
    "uncertain_detection": "detection may have missed someone near its balloon",
}
# The keys whose integers are artifact ids, in page documents and the stage results packaged.
ID_KEYS = frozenset({
    "image_id", "staging_kept", "map", "source_id", "mask_id", "art_id", "crop_id", "inpaint_id", "reference_id",
    "matched_id", "pre_unify_id", "unified_id", "output_id", "copy_id",
})  # fmt: skip


class Cancelled(Exception):
    pass


def confined(root: Path, path: Path) -> Path:
    """`path` resolved, when it lies below `root`; ValueError otherwise. Nothing outside the
    export root is ever written, served or removed."""
    base, full = root.resolve(), path.resolve()
    if full == base or not full.is_relative_to(base):
        raise ValueError(f"{path} is not below {root}")
    return full


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def _walk(node, fn):
    """`node` with every integer under an ID_KEYS key replaced by fn(it)."""
    if isinstance(node, dict):
        return {k: fn(v) if k in ID_KEYS and isinstance(v, int) and not isinstance(v, bool) else _walk(v, fn) for k, v in node.items()}
    if isinstance(node, list):
        return [_walk(v, fn) for v in node]
    return node


def ids_in(node) -> set[int]:
    found: set[int] = set()
    _walk(node, lambda v: found.add(v) or v)
    return found


def drawn_ids(page: Page) -> set[int]:
    """The artifacts a drawn page reads (render.page_svg): its panels' images and balloon art."""
    out = {p.image_id for p in page.panels if p.image_id is not None}
    for b in page.bubbles:
        if b.generated is not None:
            out |= {b.generated.art_id, b.generated.mask_id}
    return out


def filename(title: str) -> str:
    """The title as a file name: characters Windows refuses replaced."""
    return re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", title).strip(" .") or "episode"


# --- preflight --------------------------------------------------------------------------------------


def preflight(store: Store, ep: Episode, page_ids: list[str], data_dir: Path) -> tuple[list[str], list[str]]:
    """What stops an export of the pages (`blocking`: a panel without art, a line that fits no
    balloon, a required colour match, pass or upscale not current, an image file gone) and what
    asks for the user's say (`attention`: an image made for an earlier prompt, balloons placed for
    an earlier page, a placement or staging flag such as tail-less speech). An export past the
    attention list records it in its manifest; a blocking reason is never overridden."""
    ps, st, sc, es = service.pages(ep), service.state(ep), service.script(ep), service.settings(ep)
    wanted = [service.page_of(ep, pid) for pid in page_ids]
    _, tints, passes, shown = service.post_view(ps, st, sc, es)
    blocking = []
    for page in wanted:
        why = (hybrid_service.edge_problem(page, st) or service.unfinished(page) or service.colour_unfinished(page, tints, sc) or service.unify_unfinished(page, passes)
               or service.upscale_unfinished(page, shown))  # fmt: skip
        if why is None:
            for i in sorted(drawn_ids(service.showing(page, shown, st, es))):
                art = store.get(Artifact, i)
                if art is None or not (data_dir / art.path).is_file():
                    why = f"page {page.index + 1}: image #{i} it draws is gone; render or import the panel again"
                    break
        if why is not None:
            blocking.append(why)
    doc = service.view(store, ep)
    where = {str(q.id): (page, q) for page in wanted for q in page.panels}
    at = lambda pid: f"Page {where[pid][0].index + 1}, panel {where[pid][1].order + 1}"
    attention = []
    for pid, s in doc["panels"].items():
        if pid in where and (s["status"] == "stale" or s["image_stale"]):
            attention.append(f"{at(pid)}: its image was made for an earlier prompt or setting")
    attention += [a["message"] for a in doc["attention"] if a["target"] in where]
    for page in wanted:
        placed = doc["bubbles"][str(page.id)]
        if placed["status"] == "stale":
            attention.append(f"Page {page.index + 1}: its balloons were placed for an earlier version of the page")
        owners = page.owners()
        for b in page.bubbles:
            if b.line_id not in owners:
                continue
            p, line = owners[b.line_id]
            for flag in (placed["placements"].get(str(b.id)) or {}).get("attention", []):
                attention.append(f"Page {page.index + 1}, panel {p.order + 1}, line {p.lines.index(line) + 1}: {PLACEMENT.get(flag, flag)}")
    for pid, c in doc["staging"].items():
        if pid in where and c["attention"]:
            attention.append(c["message"] or f"{at(pid)}: {c['attention']}")
    return blocking, attention


# --- the frozen export ------------------------------------------------------------------------------


@dataclass
class Job:
    id: str
    episode_id: str
    format: str
    title: str
    revision: int
    root: Path  # the episode's export folder
    pages: list[Page]  # as drawn, in sequence
    grey: list[set]  # each page's monochrome panels
    paths: dict[int, Path]  # every artifact the export reads
    meta: dict[int, dict]  # each artifact's width, height and kind
    page_hashes: dict[str, str]
    overrides: list[str]
    layered: dict | None = None  # episode.json and the page documents, before the assets are written
    cancel: threading.Event = field(default_factory=threading.Event)
    task: object = None

    @property
    def schema_version(self) -> int:
        return self.layered['schema_version'] if self.layered else LEGACY_EXPORT_SCHEMA

    def check(self) -> None:
        if self.cancel.is_set():
            raise Cancelled

    def read(self, i: int) -> bytes | None:
        path = self.paths.get(i)
        return path.read_bytes() if path is not None else None

    @property
    def tmp(self) -> Path:
        return self.root / f".{self.id}.tmp"


def _package(ps: list[Page], st: dict, sc: Script, es: EpisodeSettings) -> dict:
    """What a layered package holds besides its files: the page documents, the stage results
    current now (a stale one is history, not packaged; its images still are, as layers), each
    scene's colour reference the accepted render chose (import pins it: runs are not carried) and
    each panel's rollback history (history)."""
    scenes, tints, passes, ups = service.post_view(ps, st, sc, es)
    placed = service.bubbles_view(ps, st, sc, es, ups)[0]
    state = {
        "colour": {sid: {"panels": {pid: rec for pid, rec in e.get("panels", {}).items() if (tints.get(pid) or {}).get("current")}}
                   for sid, e in st.get("colour", {}).items()},
        "unify": {pid: {"result": v["result"]} for pid, v in passes.items() if v["current"]},
        "upscale": {pid: {"result": v["result"]} for pid, v in ups.items() if v["current"] and v["result"]},
        "mirror": {pid: {"copy_id": m["copy_id"], "source_id": m["source_id"]} for pid, m in st.get("mirror", {}).items()},
        "sizes": st.get("sizes", {}),
        "occupancy": st.get("occupancy", {}),
        "bubbles": {pid: {"placements": v["placements"]} for pid, v in placed.items() if v["status"] == "current"},
        "colour_refs": {sid: s["reference_panel_id"] for sid, s in scenes.items() if s["reference_by"] == "accepted" and s["reference_panel_id"]},
        "script": {k: {"accepted": v["accepted"]} for k, v in st.get("script", {}).items() if isinstance(v, dict) and v.get("accepted")},
    }  # fmt: skip
    # Packages carry finished crops, not the retained hybrid composite a perimeter marking classifies.
    pages = [p.model_dump(mode='json') for p in ps]
    for page in pages:
        for panel in page['panels']:
            panel.pop('edge_intent')
            panel.pop('edge_source')
            if not panel['outfits']:
                panel.pop('outfits')
    script = sc.model_dump(mode='json')
    for panel in (script.get('panels') or {}).get('panels', []):
        if not panel['outfits']:
            panel.pop('outfits')
    version = EXPORT_SCHEMA if any(p.get('outfits') for page in pages for p in page['panels']) or any(
        p.get('outfits') for p in (script.get('panels') or {}).get('panels', [])) else LEGACY_EXPORT_SCHEMA
    return {"schema_version": version, "pages": pages, "state": state, "layers": history(ps, st),
            "settings": es.model_dump(mode="json"), "script": script}  # fmt: skip


def history(ps: list[Page], st: dict) -> dict[str, list[int]]:
    """Each panel's images kept for rolling back, current or not: every candidate and output its
    render runs made, every colour match, unifying pass, upscale and mirrored copy recorded for it
    (a stale one too: its result is not adopted, its image is still one to go back to) and the
    layers an import brought, which no run holds."""
    out = {}
    for page in ps:
        for p in page.panels:
            pid = str(p.id)
            held = set(st.get("layers", {}).get(pid, []))
            for run in st["runs"].values():
                if run.get("panel_id") == pid:
                    held |= set(run.get("outputs", []))
                    for c in service.group_of(run).items if run.get("candidates") else []:  # retry candidates included
                        held |= {i for i in (c.raw_artifact_id, c.detail and c.detail.artifact_id) if i is not None}
            for e in st.get("colour", {}).values():
                held |= ids_in(e.get("panels", {}).get(pid, {}))
            for key in ("unify", "upscale", "mirror"):
                held |= ids_in(st.get(key, {}).get(pid, {}))
            if held:
                out[pid] = sorted(held)
    return out


def _prune(doc: dict, have: set[int]) -> dict:
    """The package without what names an image whose file is gone: a stage result or layer is
    left out, a picked map dropped, a balloon's art dropped (it draws as a vector balloon)."""
    for page in doc["pages"]:
        for p in page["panels"]:
            p["controls"] = [c for c in p["controls"] if c["map"] in have]
            if p.get("staging_kept") not in have:
                p["staging_kept"] = None
        for b in page["bubbles"]:
            if b.get("generated") and not ids_in(b["generated"]) <= have:
                b.update(generated=None, mode="vector")
    s = doc["state"]
    for e in s["colour"].values():
        e["panels"] = {k: v for k, v in e["panels"].items() if ids_in(v) <= have}
    for key in ("unify", "upscale", "mirror", "occupancy"):
        s[key] = {k: v for k, v in s[key].items() if ids_in(v) <= have}
    s["sizes"] = {k: v for k, v in s["sizes"].items() if int(k) in have}
    doc["layers"] = {k: [i for i in v if i in have] for k, v in doc["layers"].items() if any(i in have for i in v)}
    return doc


def snapshot(store: Store, ep: Episode, data_dir: Path, fmt: str, page_ids: list[str], overrides: list[str]) -> Job:
    """The export as it is now (on the event loop): the drawn pages, their hashes and the files they read."""
    ps, st, sc, es = service.pages(ep), service.state(ep), service.script(ep), service.settings(ep)
    shown = service.post_view(ps, st, sc, es)[3]
    wanted = [service.page_of(ep, pid) for pid in page_ids]
    drawn = [service.showing(p, shown, st, es) for p in wanted]
    ids = {i for p in drawn for i in drawn_ids(p)}
    layered = None
    if fmt == "layered":
        layered = _package(ps, st, sc, es)
        ids |= ids_in({"pages": layered["pages"], "state": {k: layered["state"][k] for k in ("colour", "unify", "upscale", "mirror", "occupancy")}})
        ids |= {int(k) for k in layered["state"]["sizes"]} | {i for v in layered["layers"].values() for i in v}
    paths, meta = {}, {}
    for i in ids:
        art = store.get(Artifact, i)
        if art is not None and art.kind in KINDS and (data_dir / art.path).is_file():
            paths[i], meta[i] = data_dir / art.path, {"width": art.width, "height": art.height, "kind": art.kind}
    if layered is not None:
        _prune(layered, set(paths))
    return Job(
        id=str(uuid.uuid4()), episode_id=ep.id, format=fmt, title=ep.title, revision=ep.revision,
        root=service.exports_dir(data_dir, ep.id), pages=drawn, grey=[service.mono_panels(p, es) for p in wanted],
        paths=paths, meta=meta, page_hashes={str(p.id): service.page_hash(p, es) for p in drawn}, overrides=overrides,
        layered=layered,
    )  # fmt: skip


def entry(job: Job, request_id: str) -> dict:
    """The manifest entry recorded as the export starts."""
    return {
        "id": job.id, "format": job.format, "schema_version": job.schema_version,
        "request_id": request_id, "status": "running", "revision": job.revision,
        "page_ids": list(job.page_hashes), "page_hashes": job.page_hashes, "overrides": job.overrides,
        "document_hash": None, "files": [], "bytes": None, "error": None, "created_at": now().isoformat(), "finished_at": None,
    }  # fmt: skip


def record(store: Store, episode_id: str, export_id: str, values: dict) -> bool:
    """Write an export's manifest entry (added, or updated with `values`). The row is read here, so
    a run or export recorded meanwhile stays (the event loop: nothing writes between the read and
    the write). False when the episode is gone."""
    ep = store.get(Episode, episode_id)
    if ep is None:
        return False
    st = service.state(ep)
    st["exports"][export_id] = {**st["exports"].get(export_id, {}), **values}
    service.put_state(store, ep.id, st)
    return True


def reusable(st: dict, fmt: str, page_ids: list[str], revision: int, overrides: list[str], data_dir: Path) -> dict | None:
    """A ready export of the same request at the same revision whose files are all still there."""
    for e in map(service.export_entry, st["exports"].values()):
        if fmt == 'layered' and 'schema_version' not in e:
            continue  # Earlier archives may label wardrobe fields as version 1; keep them as history.
        if (e["status"], e["format"], e["page_ids"], e["revision"], e["overrides"]) == ("ready", fmt, page_ids, revision, overrides) \
                and e["document_hash"] and all((data_dir / f["path"]).is_file() for f in e["files"]):
            return e
    return None


def discard(job: Job) -> None:
    """Remove the export's temporary folder, and nothing else."""
    try:
        tmp = confined(job.root, job.tmp)
    except ValueError:
        return
    shutil.rmtree(tmp, ignore_errors=True)


def recover(store: Store, data_dir: Path) -> None:
    """At startup: an export the last process was writing failed, its temporary folder removed."""
    for ep in store.episodes():
        st = service.state(ep)
        lost = [e for e in st["exports"].values() if e.get("status") == "running"]
        for e in lost:
            e.update(status="failed", error="the app stopped while it was written; export again", finished_at=now().isoformat())
            root = service.exports_dir(data_dir, ep.id)
            try:
                shutil.rmtree(confined(root, root / f".{e['id']}.tmp"), ignore_errors=True)
            except ValueError:
                pass
        if lost:
            service.put_state(store, ep.id, st)


# --- writers (a thread) -----------------------------------------------------------------------------


def run(job: Job) -> dict:
    """Write the export and move it into place; what to add to its manifest entry."""
    tmp = confined(job.root, job.tmp)
    tmp.mkdir(parents=True)
    hashes = {}
    for i, path in sorted(job.paths.items()):
        job.check()
        hashes[i] = _sha(path)
    document_hash = service._hash({
        "format": job.format, "revision": job.revision, "pages": job.page_hashes, "files": sorted(hashes.items()),
        "overrides": job.overrides, **({"layered": job.layered} if job.layered else {}),
    })  # fmt: skip
    written = WRITERS[job.format](job, tmp, hashes, document_hash)
    job.check()
    final = confined(job.root, job.root / job.id)
    files = [{"path": f"comics/{job.episode_id}/{job.id}/{name}", "name": download, "page_id": page_id,
              "sha256": _sha(tmp / name), "bytes": (tmp / name).stat().st_size} for name, download, page_id in written]  # fmt: skip
    os.replace(tmp, final)
    return {"status": "ready", "document_hash": document_hash, "files": files, "bytes": sum(f["bytes"] for f in files),
            "finished_at": now().isoformat()}  # fmt: skip


RUNNING: dict[str, Job] = {}  # export id -> its job while a thread writes it (this process's)


async def write(store: Store, data_dir: Path, job: Job) -> None:
    """Write the export in a thread and record how it ended; a failed or cancelled one leaves nothing."""
    try:
        values = await asyncio.to_thread(run, job)
    except Cancelled:
        values = {"status": "cancelled", "finished_at": now().isoformat()}
    except Exception as e:  # noqa: BLE001 - a writer's failure is the export's, recorded on it
        values = {"status": "failed", "error": str(e) or repr(e), "finished_at": now().isoformat()}
    finally:
        RUNNING.pop(job.id, None)
    if values["status"] != "ready":
        discard(job)
    if not record(store, job.episode_id, job.id, values):  # the episode was deleted meanwhile
        shutil.rmtree(service.exports_dir(data_dir, job.episode_id), ignore_errors=True)


def begin(store: Store, ep: Episode, data_dir: Path, fmt: str, page_ids: list[str], overrides: list[str],
          request_id: str) -> dict:
    """Start an export its caller checked (preflight): a ready identical one is reused, else it is
    frozen now and written by a task on the event loop; the Export panel and the episode runner
    (phase 23) alike. Returns {export_id, status, revision}."""
    st=service.state(ep)
    for page in service.pages(ep):
        if str(page.id) in page_ids and (why:=hybrid_service.edge_problem(page,st)):
            raise service.Invalid(why)
    if (same := reusable(st, fmt, page_ids, ep.revision, overrides, data_dir)) is not None:
        return {"export_id": same["id"], "status": "ready", "revision": ep.revision}
    job = snapshot(store, ep, data_dir, fmt, page_ids, overrides)
    record(store, ep.id, job.id, entry(job, request_id))
    RUNNING[job.id] = job
    job.task = asyncio.create_task(write(store, data_dir, job))
    return {"export_id": job.id, "status": "running", "revision": ep.revision}


def _page_png(job: Job, k: int) -> bytes:
    """The canonical compositor's page (render.page_png), as the PNG export has always drawn it."""
    return render.page_png(render.page_svg(job.pages[k], job.read, None, job.grey[k]))


def _png(job: Job, tmp: Path, hashes: dict, document_hash: str) -> list[tuple]:
    out = []
    for k, page in enumerate(job.pages):
        job.check()
        name = f"page-{k + 1:04}.png"
        (tmp / name).write_bytes(_page_png(job, k))
        out.append((name, f"{filename(job.title)}-p{page.index + 1}.png", str(page.id)))
    return out


def _pdf(job: Job, tmp: Path, hashes: dict, document_hash: str) -> list[tuple]:
    import img2pdf
    from pypdf import PdfReader, PdfWriter
    from pypdf.constants import PageLabelStyle

    parts = []
    for k in range(len(job.pages)):
        job.check()
        part = tmp / f".page-{k + 1:04}.png"
        with Image.open(io.BytesIO(_page_png(job, k))) as im:  # img2pdf refuses alpha; the page is opaque
            im.convert("RGB").save(part, "PNG")
        parts.append(part)
    job.check()
    raw = img2pdf.convert([str(p) for p in parts], layout_fun=img2pdf.get_fixed_dpi_layout_fun((DPI, DPI)))
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(raw)))
    writer.create_viewer_preferences().direction = "/R2L"
    writer.add_metadata({"/Title": job.title})
    writer.set_page_label(0, len(parts) - 1, style=PageLabelStyle.DECIMAL, start=1)
    with (tmp / "episode.pdf").open("wb") as f:
        writer.write(f)
    for p in parts:
        p.unlink()
    return [("episode.pdf", f"{filename(job.title)}.pdf", None)]


def comic_info(job: Job) -> str:
    """ComicInfo.xml (the Anansi schema v2): right-to-left manga, pages 0..N-1 in sequence."""
    pages = "".join(f'<Page Image="{k}" ImageWidth="{render.W}" ImageHeight="{render.H}"/>' for k in range(len(job.pages)))
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<ComicInfo xmlns:xsd="http://www.w3.org/2001/XMLSchema" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
        f"<Title>{escape(job.title)}</Title><PageCount>{len(job.pages)}</PageCount><LanguageISO>ko</LanguageISO>"
        f"<Manga>YesAndRightToLeft</Manga><Pages>{pages}</Pages></ComicInfo>"
    )


def _zip_put(zf: zipfile.ZipFile, name: str, data: bytes | None = None, path: Path | None = None) -> None:
    """One entry at the fixed time: PNG stored (already compressed), the rest deflated; a file from
    disk is streamed, never read whole."""
    info = zipfile.ZipInfo(name, ZIP_TIME)
    info.compress_type = zipfile.ZIP_STORED if name.endswith(".png") else zipfile.ZIP_DEFLATED
    info.external_attr = 0o644 << 16
    if data is not None:
        zf.writestr(info, data)
        return
    with path.open("rb") as src, zf.open(info, "w") as dst:
        shutil.copyfileobj(src, dst, 1 << 20)


def _cbz(job: Job, tmp: Path, hashes: dict, document_hash: str) -> list[tuple]:
    with zipfile.ZipFile(tmp / "episode.cbz", "w") as zf:
        for k in range(len(job.pages)):
            job.check()
            _zip_put(zf, f"{k + 1:04}.png", _page_png(job, k))
        _zip_put(zf, "ComicInfo.xml", comic_info(job).encode("utf-8"))
    return [("episode.cbz", f"{filename(job.title)}.cbz", None)]


def _layered(job: Job, tmp: Path, hashes: dict, document_hash: str) -> list[tuple]:
    listed: list[ExportFile] = []
    held: set[str] = set()
    fonts: set[str] = set()
    manifest = lettering.manifest()

    with zipfile.ZipFile(tmp / "layered.zip", "w") as zf:

        def put(name: str, data: bytes | None = None, path: Path | None = None, sha: str | None = None) -> None:
            _zip_put(zf, name, data, path)
            size = len(data) if data is not None else path.stat().st_size
            listed.append(ExportFile(path=name, sha256=sha or hashlib.sha256(data).hexdigest(), bytes=size))

        def asset(data: bytes | None = None, path: Path | None = None, sha: str | None = None) -> str:
            sha = sha or hashlib.sha256(data).hexdigest()
            name = f"assets/{sha}.png"
            if name not in held:
                put(name, data, path, sha)
                held.add(name)
            return name

        def font(fid: str, chars: str) -> str:
            fonts.add(fid)
            return f"../fonts/{manifest[fid]['file']}"

        assets = {}
        for i, path in sorted(job.paths.items()):
            job.check()
            assets[i] = {"path": asset(path=path, sha=hashes[i]), **job.meta[i]}
        names = []
        for k, page in enumerate(job.layered["pages"]):
            job.check()
            name = f"pages/{k + 1:04}"
            names.append(f"{name}.json")
            put(f"{name}.json", json.dumps(page, ensure_ascii=False, indent=1).encode("utf-8"))
            svg = render.page_svg(job.pages[k], job.read, None, job.grey[k], href=lambda d: "../" + asset(data=d), font_src=font)
            put(f"{name}.svg", svg.encode("utf-8"))
        for fid in sorted(fonts):
            f = manifest[fid]
            put(f"fonts/{f['file']}", path=lettering.FONTS_DIR / f["file"], sha=f["sha256"])
            put(f"fonts/{f['licence_file']}", path=lettering.FONTS_DIR / f["licence_file"], sha=f["licence_sha256"])
        put("fonts/manifest.json", json.dumps({"fonts": {fid: manifest[fid] for fid in sorted(fonts)}}, ensure_ascii=False, indent=1).encode("utf-8"))
        doc = LayeredEpisode(
            schema_version=job.schema_version, title=job.title, revision=job.revision, settings=job.layered["settings"],
            script=job.layered["script"], pages=names, assets=assets, state=job.layered["state"], layers=job.layered["layers"],
        )  # fmt: skip
        put("episode.json", doc.model_dump_json(indent=1).encode("utf-8"))
        out = ExportManifest(schema_version=job.schema_version, episode_revision=job.revision, document_hash=document_hash,
                             format="layered", files=listed, overrides=job.overrides)  # fmt: skip
        _zip_put(zf, "manifest.json", out.model_dump_json(indent=1).encode("utf-8"))
    return [("layered.zip", f"{filename(job.title)}-layered.zip", None)]


WRITERS = {"png": _png, "pdf": _pdf, "cbz": _cbz, "layered": _layered}


def estimate(store: Store, ep: Episode, data_dir: Path) -> int:
    """About what a layered package of the episode weighs: its images once each and its fonts (the
    SVGs and JSON are small). Shown before exporting: candidate history can be large."""
    job = snapshot(store, ep, data_dir, "layered", [str(p.id) for p in service.pages(ep)], [])
    sizes = {}
    for path in job.paths.values():
        sizes[path] = path.stat().st_size
    fonts = {lettering.FALLBACK} | {lettering.EMOTION_FONT[line.emotion] for p in job.pages for q in p.panels for line in q.lines}
    fonts |= {b.style_overrides.font_id for p in job.pages for b in p.bubbles if b.style_overrides.font_id}
    fonts |= {s.font_id for p in job.pages for s in p.sfx}
    manifest = lettering.manifest()
    return sum(sizes.values()) + sum((lettering.FONTS_DIR / manifest[f]["file"]).stat().st_size for f in fonts if f in manifest)


# --- import -----------------------------------------------------------------------------------------

DRIVE = re.compile(r"^[A-Za-z]:")
CSS_URL = re.compile(r"""url\(\s*(['"]?)(.*?)\1\s*\)""", re.IGNORECASE | re.DOTALL)
# CSS that fetches with no url(): an import (a bare string is enough), an image set, or an escape
# that spells url( or @import some other way. A package's SVGs write none of these.
CSS_FETCH = re.compile(r"@import|image-set\s*\(|\\", re.IGNORECASE)
ASSET = re.compile(r"^assets/[0-9a-f]{64}\.png$")


class Rejected(ValueError):
    """The archive is not a layered package this app can import; the message says why."""


@dataclass
class Package:
    zf: zipfile.ZipFile
    episode: LayeredEpisode
    pages: list[Page]
    manifest: ExportManifest

    def read(self, name: str) -> bytes:
        return self.zf.read(name)


def _names(zf: zipfile.ZipFile) -> dict[str, zipfile.ZipInfo]:
    infos = zf.infolist()
    if len(infos) > MAX_ENTRIES:
        raise Rejected(f"the archive holds {len(infos)} entries; at most {MAX_ENTRIES} are read")
    if sum(i.file_size for i in infos) > MAX_EXPANDED:
        raise Rejected(f"the archive expands past {MAX_EXPANDED // 1024**3} GB")
    seen, out = set(), {}
    for i in infos:
        n = i.filename
        parts = n.rstrip("/").split("/")
        if not n or "\\" in n or n.startswith("/") or DRIVE.match(n) or any(p in ("", ".", "..") for p in parts):
            raise Rejected(f"the archive names an unsafe path: {n!r}")
        if stat.S_ISLNK(i.external_attr >> 16):
            raise Rejected(f"the archive holds a symbolic link: {n!r}")
        if n.casefold() in seen:
            raise Rejected(f"the archive names {n!r} twice")
        seen.add(n.casefold())
        if not i.is_dir():
            out[n] = i
    return out


def _json(zf: zipfile.ZipFile, names: dict, name: str):
    if name not in names:
        raise Rejected(f"the archive has no {name}")
    try:
        return json.loads(zf.read(name))
    except ValueError as e:
        raise Rejected(f"{name} is not JSON: {e}")


def _svg_refs(svg: str, here: str, names: dict) -> None:
    """Every resource the SVG can load is a packaged file: each element's attributes (href, src
    and any CSS value), its style sheets and no style sheet instruction. Text a balloon draws is
    not read as a reference."""
    if re.search(r"<!(DOCTYPE|ENTITY)|<\?xml-stylesheet", svg, re.IGNORECASE):
        raise Rejected(f"{here} declares entities or an outside resource")
    try:
        root = ElementTree.fromstring(svg)  # safe here: no DOCTYPE, so no entity to expand or fetch
    except ElementTree.ParseError as e:
        raise Rejected(f"{here} is not an SVG document: {e}")

    def ref(r: str) -> None:
        r = r.strip()
        if r.startswith("#"):
            return
        target = "pages/" + r if not r.startswith("../") else r[3:]
        if not re.fullmatch(r"(assets/[0-9a-f]{64}\.png|fonts/[\w.-]+)", target) or target not in names:
            raise Rejected(f"{here} references an outside resource: {r[:80]!r}")

    def css(text: str) -> None:
        if m := CSS_FETCH.search(text):
            raise Rejected(f"{here} references an outside resource: {text[m.start():m.start() + 80]!r}")
        for m in CSS_URL.finditer(text):
            ref(m.group(2))

    for el in root.iter():
        tag = el.tag.rsplit("}", 1)[-1].lower() if isinstance(el.tag, str) else ""
        if tag in ("script", "foreignobject"):
            raise Rejected(f"{here} holds a {tag} element")
        if tag == "style":
            css("".join(el.itertext()))
        for k, v in el.attrib.items():
            ref(v) if k.rsplit("}", 1)[-1].lower() in ("href", "src") else css(v)


def read_package(source) -> Package:
    """Check a layered package before anything is stored: its entries (count, expanded size, no
    unsafe path, link or duplicate), its schema version, every file against the manifest's hash and
    size (no file it does not list), its documents, the SVGs' references (only packaged files) and
    each image's dimensions. Rejected says what is wrong."""
    try:
        zf = zipfile.ZipFile(source)
    except zipfile.BadZipFile as e:
        raise Rejected(f"not a ZIP archive: {e}")
    names = _names(zf)
    raw = _json(zf, names, "manifest.json")
    version = raw.get("schema_version") if isinstance(raw, dict) else None
    if version not in (LEGACY_EXPORT_SCHEMA, EXPORT_SCHEMA):
        raise Rejected(f"unsupported layered package version {version!r}: this app reads versions 1 and 2")
    try:
        manifest = ExportManifest.model_validate(raw)
    except ValueError as e:
        raise Rejected(f"manifest.json is not a layered manifest: {e}")
    if manifest.format != "layered":
        raise Rejected(f"the archive is a {manifest.format} export, not a layered package")
    listed = {f.path: f for f in manifest.files}
    if len(listed) != len(manifest.files):
        raise Rejected("manifest.json lists a file twice")
    if extra := sorted(set(names) - set(listed) - {"manifest.json"}):
        raise Rejected(f"the archive holds files its manifest does not list: {extra[:3]}")
    for name, f in listed.items():
        if name not in names:
            raise Rejected(f"the manifest lists {name}, which the archive does not hold")
        if names[name].file_size != f.bytes:
            raise Rejected(f"{name} is {names[name].file_size} bytes; the manifest says {f.bytes}")
        h = hashlib.sha256()
        try:
            with zf.open(names[name]) as src:
                while chunk := src.read(1 << 20):
                    h.update(chunk)
        except (zipfile.BadZipFile, OSError) as e:
            raise Rejected(f"{name} cannot be read: {e}")
        if h.hexdigest() != f.sha256:
            raise Rejected(f"{name} does not match its hash in the manifest")
    raw = _json(zf, names, "episode.json")
    if not isinstance(raw, dict) or raw.get("schema_version") != version:
        raise Rejected(f"unsupported episode.json version {raw.get('schema_version') if isinstance(raw, dict) else None!r}")
    try:
        doc = LayeredEpisode.model_validate(raw)
        page_docs = [_json(zf, names, n) for n in doc.pages]
        pages = Pages(pages=[Page.model_validate(page) for page in page_docs]).pages
        EpisodeSettings.model_validate(doc.settings)
        Script.model_validate(doc.script)
        if version == LEGACY_EXPORT_SCHEMA and (any('outfits' in p for page in page_docs for p in page.get('panels', [])) or
                any('outfits' in p for p in (doc.script.get('panels') or {}).get('panels', []))):
            raise Rejected('wardrobe fields require layered package version 2')
    except ValueError as e:
        raise Rejected(f"the package's documents do not validate: {e}")
    try:
        LayeredState.model_validate(doc.state)
    except ValueError as e:
        raise Rejected(f"the package's stage state does not read: {e}")
    named = ids_in([p.model_dump(mode="json") for p in pages]) | ids_in(
        {k: doc.state.get(k, {}) for k in ("colour", "unify", "upscale", "mirror", "occupancy")})
    named |= {int(k) for k in doc.state.get("sizes", {})} | {i for v in doc.layers.values() for i in v}
    if missing := sorted(named - set(doc.assets)):
        raise Rejected(f"the package names image #{missing[0]} but holds no file for it")
    for i, a in doc.assets.items():
        path = a.get("path", "")
        if not ASSET.match(path) or path not in names:
            raise Rejected(f"image #{i}'s file {path!r} is not in the package")
        if a.get("kind", "image") not in KINDS:
            raise Rejected(f"image #{i} is of kind {a.get('kind')!r}; a package holds {', '.join(KINDS)}")
        try:
            with zf.open(names[path]) as src, Image.open(src) as im:
                if im.format != "PNG" or im.size != (a.get("width"), a.get("height")):
                    raise Rejected(f"{path} is {im.format} {im.size[0]} × {im.size[1]}; the package says PNG {a.get('width')} × {a.get('height')}")
        except Rejected:
            raise
        except Exception as e:  # noqa: BLE001 - Pillow's own refusal, its decompression-bomb limit included
            raise Rejected(f"{path} is not a readable image: {e}")
    for n in doc.pages:
        svg = n.removesuffix(".json") + ".svg"
        if svg in names:
            _svg_refs(zf.read(svg).decode("utf-8", "replace"), svg, names)
    return Package(zf=zf, episode=doc, pages=pages, manifest=manifest)


def adopt(ps: list[Page], st: dict, sc: Script, es: EpisodeSettings) -> None:
    """The stage results packaged as current, current again under the new artifact ids: each
    record's hash set to its plan's now, in the order the stages read each other (colour, unify,
    upscale, then the balloon art and placements, which read the image the page shows)."""
    for s in sc.scenes:
        ref = service.colour_reference(ps, st, sc, es, s.id)[0]
        for pid, rec in st["colour"].get(str(s.id), {}).get("panels", {}).items():
            p = service.panel(ps, pid)
            if p is not None and (plan := service.colour_plan(p, ref, es, st)) is not None:
                rec["hash"] = plan["hash"]
    tints = service.colour_view(ps, st, sc, es)[1]
    for pid, e in st["unify"].items():
        p = service.panel(ps, pid)
        if p is not None and (plan := service.unify_plan(ps, st, sc, es, p, tints.get(pid))) is not None and plan["hash"]:
            e["result"]["hash"] = plan["hash"]
    passes = service.unify_view(ps, st, sc, es, tints)
    for pid, e in st["upscale"].items():
        p = service.panel(ps, pid)
        if p is None or p.image_id is None:
            continue
        before = passes.get(pid)
        source = before["shown_id"] if before else service.art_id(p, st)
        plan = service.upscale_plan(p, source, service.upscale_source_size(p, st, source, before), None)
        if plan is not None:
            e["result"].update(hash=plan["hash"], source_id=source)
    ups = service.upscale_view(ps, st, es, tints, passes)
    shown = service.shown_ids(ps, st, ups)
    for page in ps:
        owners = page.owners()
        for b in page.bubbles:
            if b.generated is not None and b.line_id in owners:
                p, line = owners[b.line_id]
                b.generated.hash = service.balloon_hash(b, p, line, shown[str(p.id)], es)
    recs = service.detections(st, shown)
    checks = service.staging_view(ps, sc, es, recs)
    for page in ps:
        if (held := st["bubbles"].get(str(page.id))) is not None:
            held["hash"] = service.placement_hash(page, shown, recs, checks)


def build(store: Store, episode_id: str, pkg: Package, ids: dict[int, int]) -> tuple[Episode, list[str]]:
    """The new episode from a checked package whose assets are stored (`ids`: packaged artifact id
    -> the new one), stored."""
    ep, warnings = compose(store, episode_id, pkg, ids)
    return store.add(ep), warnings


def rehearse(store: Store, pkg: Package) -> None:
    """The import done in memory under the package's own ids, before any image is stored: the
    episode composed, viewed and packaged as the app will once it is stored. A state that does not
    read is Rejected here, so a refused import stores nothing."""
    try:
        ep, _ = compose(store, str(uuid.uuid4()), pkg, {i: i for i in pkg.episode.assets})
        service.view(store, ep)
        _package(service.pages(ep), service.state(ep), service.script(ep), service.settings(ep))
    except Exception as e:  # noqa: BLE001 - whatever a malformed stage record breaks
        raise Rejected(f"the package's stage state does not read: {type(e).__name__}: {e}")


def compose(store: Store, episode_id: str, pkg: Package, ids: dict[int, int]) -> tuple[Episode, list[str]]:
    """The new episode, not stored: every id remapped, the results current at export adopted, the
    rollback layers kept, no runs."""
    d = pkg.episode
    m = ids.__getitem__
    raw_pages = _walk([p.model_dump(mode="json") for p in pkg.pages], m)
    s = _walk({k: d.state.get(k, {}) for k in ("colour", "unify", "upscale", "mirror", "occupancy")}, m)
    st = {
        "runs": {}, "requests": {}, "panels": {}, "exports": {}, "layouts": {},
        "colour": {sid: {"run_id": None, "panels": e.get("panels", {})} for sid, e in s["colour"].items()},
        "unify": s["unify"], "upscale": s["upscale"],
        "mirror": {pid: {**v, "run_id": None} for pid, v in s["mirror"].items()},
        "sizes": {str(ids[int(k)]): v for k, v in d.state.get("sizes", {}).items()},
        "occupancy": s["occupancy"],
        "bubbles": {pid: {"run_id": None, "hash": None, "placements": v["placements"]} for pid, v in d.state.get("bubbles", {}).items()},
        "script": d.state.get("script", {}),
        "layers": {pid: sorted({ids[i] for i in v}) for pid, v in d.layers.items()},
        "imported": {"title": d.title, "revision": d.revision, "document_hash": pkg.manifest.document_hash, "at": now().isoformat()},
    }  # fmt: skip
    es = EpisodeSettings.model_validate(d.settings)
    sc = Script.model_validate(d.script)
    ps = Pages(pages=[Page.model_validate(p) for p in raw_pages]).pages
    warnings = []
    at = {str(q.id): f"page {page.index + 1}, panel {q.order + 1}" for page in ps for q in page.panels}
    for sid, pid in d.state.get("colour_refs", {}).items():
        scene = next((x for x in sc.scenes if str(x.id) == sid), None)
        if scene is None or pid not in at:
            continue
        es.scene_colour[scene.id] = es.colour_of(scene.id).model_copy(update={"reference_panel_id": uuid.UUID(pid)})
        warnings.append(f"Scene {sc.scenes.index(scene) + 1}: its colour reference, {at[pid]}, is now pinned "
                        "(it was the first accepted render; renders are not imported)")  # fmt: skip
    for kind, Model, held in (("Character", Character, sc.sheets.characters), ("Location", Location, sc.sheets.locations)):
        for sid, copy in held.items():
            row = store.get(Model, sid)
            if row is None or row.name != copy.name:
                warnings.append(f"{kind} {copy.name} (#{sid}) is not in this app: the episode renders from its copy")
    adopt(ps, st, sc, es)
    shown = ids_in({"pages": raw_pages, "state": s})
    if n := len({i for v in st["layers"].values() for i in v} - shown):
        warnings.append(f"{n} earlier image{'s' if n != 1 else ''} (candidates and earlier passes) came along as episode assets, for rolling back")
    settings_ = service._settings_storage(es.model_dump(mode="json"), st)
    stored = service._page_storage(json.loads(service._dump(ps)), json.loads(settings_["stage_state_json"]))
    stored = service._sfx_storage({**stored, "script_json": sc.model_dump_json()})
    ep = Episode(id=episode_id, title=d.title, schema_version=SCHEMA_VERSION,
                 settings_json=settings_["settings_json"], **stored)  # fmt: skip
    return ep, warnings
