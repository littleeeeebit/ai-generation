"""Episode operations. All of them run on the event loop, the only thread that touches the store;
a recipe reaches `complete` through ctx.with_store.

Every change to the document or a stage adds one to the revision, in the same write (an export's
manifest entry does not), and a client's change names the revision it read (Conflict otherwise).
Stage state (`stage_state_json`):

    runs:     {run_id: {id, stage, targets, request_id, input_hash, job_id, status, outputs, error,
                        steps, attention}}
    requests: {request_id: run_id}          a repeated request returns its run
    panels:   {panel_id: {run_id, accepted}}  the panel's current run, and what was accepted
    script:   {beats: {run_id, accepted: {hash, revision}, replaced: [...]},
               pages: {run_id, accepted: {hash, revision, beats}, replaced: [...], removed: [...]},
               panels: {run_id, accepted: {hash, revision, pages}, replaced: [...]}}
              the script's current run per stage, the hash of the document accepted (for the
              split and the panel script, also the hash of the stage before's document it was
              accepted from) and the documents overwritten by a generation or, when they were a
              generated draft, by hand; newest first (phase 5). `removed`: the edited page
              documents accepting a split removed (phase 6)
    exports:  {export_id: {id, format, request_id, status, revision, page_ids, page_hashes, overrides,
                           document_hash, files: [{path, name, page_id, sha256, bytes}], bytes, error,
                           created_at, finished_at}}
              each export and its files (phase 22, studio.comic.export); an entry from before phase
              22 is {page_id, page_hash, format, path, revision, width, height, created_at}
              (export_entry reads it as phase 22's)
    layouts:  {page_id: {run_id, accepted: {run_id, provider, layout_id, choice, question_hash, revision}}}
              the page's current layout run and the Choice answer accepted for it (phase 11;
              `provider` from phase 12, absent meaning jev)
    colour:   {scene_id: {run_id, panels: {panel_id: models.PanelColour}}}
              the scene's latest colour run and each panel's match (phase 17)
    unify:    {panel_id: {run_id, result: models.PanelUnify}}
              the panel's latest unifying run and its stored pass (phase 18)
    unify_run: run_id                        the episode's latest unifying run
    sizes:    {artifact_id: [w, h]}          a recorded pass's pixels (an upscale's source size)
    upscale:  {panel_id: {run_id, result: models.PanelUpscale}}
              the panel's latest upscale run and its stored upscale (phase 21)
    upscale_run: run_id                      the episode's latest upscale run
    occupancy: {panel_id: {image_id, v, run_id, size, faces, bodies, errors}}
              what the detectors found in the image the page showed for the panel (phase 19;
              bubbles.detect): boxes as fractions of that image, each with its confidence
    bubbles:  {page_id: {run_id, hash, placements: {bubble_id: {cost, attention, explain, px, anchor, locked}}}}
              the page's latest balloon placement: what it was placed from (bubbles.inputs) and
              each written line's balloon's record
    bubbles_run: run_id                      the episode's latest placement run
    mirror:   {panel_id: {copy_id, source_id, run_id}}
              the panel's mirrored copy and the image it mirrors (phase 19.5)
    removed:  {panel_id: {image_id, seed, render_size}}  a removed panel's server fields, so an undo
              that brings the panel back brings its image back (server_fields; REMOVED_KEPT)
    layers:   {panel_id: [artifact_id]}      an imported episode's rollback images, which no run
              holds (phase 22; export.history packages them again)
    imported: {title, revision, document_hash, at}  the layered package it was imported from
    sfx:      {pages, removed: {sfx_id: {size, anchor, rotation_hint, position_locked, at}},
               script: {sfx_id: {size, anchor}}, runs: {run_id: {...}}, replaced: {hash: {...}}}
              the sound fields the phase 19.5 base's Sfx and ScriptSfx forbid, held out of the
              pages, the script, panel runs' results and kept panel scripts (_sfx_storage, written
              by every episode write); `at` the box a page sound was stored at, so one the base
              moved or added reads back locked. Absent: no writer of this version stored it; its
              first write holds the sounds it has at the defaults

A script run (stage `beats`, `pages` or `panels`) has no steps: its job saves no images. It adds `input`
(what it was asked), `base` (the hash of the document it would replace), `result`, `usage` and,
when the local model still held the GPU as it ended, `warning`. Its result replaces the document
only while it is the stage's current run, its input still hashes the same and nobody edited the
document since it started; otherwise it stays on the run as a late (`stale`) result. The document
it replaces goes to the stage's `replaced` list, so no later run hides it.

A layout run (stage `layout`, phase 11) targets pages and saves nothing either. It adds `provider`
(jev or, from phase 12, mica; absent meaning jev), `runtime` (Mica's helper metrics), `questions`
(page id -> choice.question, built at submit) and `results` (page id -> the stored LayoutChoice, or
`{error}`), each written as its page is answered. An answer is the page's while its run is the
page's current one; it reads stale once the page's question inputs hash otherwise. Accepting marks
it; the client applies its frames and saves first, so a page whose layout_id is not the accepted
one was laid out by hand (`source` manual).

A run's `steps` are planned when it is queued (pipeline, concrete request hash, seed, parents) and
get their `outputs` when it completes; after a crash or a cancel, what the job saved is matched
against them (reconcile). A render commits its image only while it is its panel's current run and
the panel's inputs still hash as they did when it was queued; any other result is kept as a late
(`stale`) result and stays an episode asset. Acceptance marks a run, never the whole document; an
edit to what the run depends on shows it `stale` again, its image still in place.

A render run (phase 13) also holds `candidates` (models.PanelCandidates): one planned step per
candidate still to render (`candidate`: its index), each candidate recorded as its image is saved,
then scored (more than one) and one selected; the panel's image is the selected candidate's. An
interrupted group keeps what it rendered: a resume is a new run carrying the group over, which
renders only the missing candidates and scores them all. `resumed_from` names the run it continues.

Phase 14: the kept candidate alone gets a face detail (detail.face), stored on its candidate
(models.Detail) apart from its raw image; the panel's image is the detailed one, or the raw one
when no face was found or detail is off. `detail_hash` is the setting it was made with: another
setting leaves the image in place and says so (`detail_stale`) until it is detailed again. Keeping
another candidate reuses its detail when that is current; otherwise a new run carries the group
over (`keep`: the index) and runs only the detail. A panel that `continues_from` an earlier one is
drawn by i2i from that panel's image (source), cropped first by a comic.crop step to its own
render size when the two differ (`continuation` on the snapshot: the concrete ids). Its input hash
covers that image and the source panel's own hash, so a new image or an edit upstream stales every
panel down the chain.

Phase 17: a colour run (stage `colour`) targets scenes. Each matched panel's art is moved toward its
scene reference's art by a comic.colour_match step and stored on the scene, apart from the art it
was made from (models.PanelColour). Its hash is the plan it carried out (colour_plan), so a new art,
reference or strength reads it stale; the page shows a match only while it is current (showing),
and a render always draws from the art, never from a match.

Phase 18: a unify run (stage `unify`) targets panels. Each is redrawn by a light i2i.anima step from
what the page shows before the pass (its current colour match, else its art) and stored apart from
it (models.PanelUnify). Its hash is the plan it carried out (unify_plan): a new art, match, prompt,
LoRA or setting reads it stale. The page shows a pass only while it is current, the pass is on and
the panel is not set to its original (unify_view); nothing upstream ever draws from a pass.

Phase 21: an upscale run (stage `upscale`) targets panels. Each one whose upscale is on and whose
source (what the page shows after colour and unify) does not cover its frame is enlarged by an
upscale.seedvr2 step, one at a time, and stored apart from its source (models.PanelUpscale). The
page shows it only while it is current and active (upscale_view); since every later stage reads the
page's image (shown_ids), a new image there re-runs detection and placement and stales balloon
artwork and exports, while renders, matches and passes keep their ids. Nothing upstream ever draws
from an upscale. Off by default, so a default episode never loads SeedVR2.

Phase 19: a bubbles run (stage `bubbles`) targets pages. Each panel whose shown image has no
detection gets a comic.detect step (no image saved); then the pages' balloons are placed on the
document as it is then (studio.comic.bubbles), locked ones kept, and the placement is stored with
the hash of what it was placed from: an edit to a line, anchor, frame, crop or shown image reads it
stale. With every panel detected already (a text edit), the pages are placed on the request, no job.

Phase 19.5: a detection also tags each face (staging.tag_faces), so a panel is checked against its
scene's staging (staging_view): a panel drawn as staged proposes its speakers' anchors (only while
staging.VERIFIED), one drawn reversed or unverifiable is a notice. A mirror run (stage `mirror`)
stores a flipped copy of a panel's art and sets the server's `Panel.mirror`, flipping every
fraction of the art in the same write (set_mirror). Every reader of a panel's art goes through
art_id: the copy while mirror is on and the copy is of the current image, else the image.

MOSS 4: on the `moss_page` renderer a page is one comic.page_render job (start_page_render): t2i.moss
draws the page from its JSON layout (studio.comic.pagelayout), started from a scaffold of its
frames, SeedVR2 brings it to 2400 px tall, comic.page_cut cuts each frame. A page run (stage
`page`) records the layout, the upscale and the timings; each panel gets a render run of one
candidate that settles as a MOSS run does (page_rendered), and the page's sounds take the layout's
places, locked: the model drew them (showing leaves them unlettered). Its balloons are vector and
placed on the cuts by the bubble stage, as on any renderer.
"""

import hashlib
import io
import json
import math
import secrets
import uuid
from collections.abc import Callable, Sequence
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from studio.comic import (
    cast_stage,
    bubbles,
    choice,
    colour,
    layouts,
    lettering,
    mica,
    pagelayout,
    poses,
    prompts,
    render,
    staging,
)
from studio.comic import script as script_mod
from studio.comic.models import (
    MAX_BREAKS,
    MAX_PAGES,
    MAX_PANELS,
    MAX_SCENES,
    MIN_SIDE,
    SCHEMA_VERSION,
    SERVER_FIELDS,
    Beats,
    Box,
    Bubble,
    Detail,
    EpisodeSettings,
    GeneratedBalloon,
    Identity,
    Line,
    Page,
    Pages,
    PageSplit,
    Panel,
    PanelCandidate,
    PanelCandidates,
    PanelColour,
    PanelPose,
    PanelsScript,
    PanelUnify,
    PanelUpscale,
    Score,
    Script,
    Selection,
    Sfx,
    UpscaleSettings,
    blank_page,
    length,
    overlaps,
    rect,
    scaffold,
    seeds,
    side,
    simple,
)
from studio.engine.moss import MOSS_BASE
from studio.engine.registry import ANIMA
from studio.jobs.store import Artifact, Character, Episode, Job, Location, Store, now
from studio.pipelines import cast
from studio.pipelines.anima_base import MAX_SIDE as MAX_PX
from studio.pipelines.anima_base import MIN_SIDE as MIN_PX
from studio.pipelines.anima_base import CFG_END, AnimaRequest, round16
from studio.pipelines.t2i_anima import size as t2i_size
from studio.settings import Settings

# One image per candidate on Anima (phase 13: a run renders the candidates one by one).
RENDER = {"engine": 2, "megapixels": 1.0, "steps": 30, "batch": 1}
# What a render's input hash covers, versioned: a change here marks every image stale.
HASH_VERSION = 2
MAX_LORAS = cast.max_length(AnimaRequest, "loras")
# What a run stores of what it rendered: the sheets and scene it resolved, and the request.
# 2: phase 8, its colour mode, the monochrome record and the expansion. 3: phase 10, the geometry.
# 4: phase 13, the candidates (count, base seed and each seed; `seed` is the base). 5: phase 14, the
# face detail and the continuation (`source_id` is the source panel's image). 6: phase 16, the pose
# (poses.plan without its points: the entry, its map, the transform and why) and the controls sent.
SNAPSHOT_VERSION = 6
ESTIMATE_SAMPLES = 8  # the latest candidate render times a render's estimate is made from
# The face detail's knobs besides its strength: detail.face's defaults (phase 14).
DETAIL = {"crop_factor": 2.5, "steps": 20, "max_faces": 4}
# What a face is redrawn with in a panel of more than one character: no one's identity tags.
GENERIC_FACE = "masterpiece, best quality, detailed face, detailed eyes"
T2I_ONLY = ("ratios", "megapixels", "detail_faces", "snapref")  # what an i2i request of a t2i one leaves out
# Plan 24: an Anima panel draws its first staged leads from their first references (SnapRef), stitched
# side by side in one picture; the rest of its people from their tags.
PICTURES = 2
# MOSS 3: a panel on MOSS Base, the card's sampling (t2i.moss's defaults) at the render's megapixels,
# CharRef drawing its first staged character from that character's first reference.
MOSS_RENDER = {"variant": "base", "megapixels": RENDER["megapixels"], "batch": 1}
PIPELINE = {"anima": "t2i.anima", "moss": "t2i.moss", "moss_page": "t2i.moss"}
# MOSS 4: a page on MOSS Base at its layout's canvas (pagelayout.CAP), the card's sampling, started
# from the layout's scaffold (comic.page_scaffold: white gutters, the frames outlined) at this
# strength: from noise the model draws its own grid, not the layout's. Measured on one page
# (docs/plans/moss/4-page-layout.md): 0.8 keeps the scaffold's flat grey, 0.95 lets the grid drift.
PAGE_RENDER = {"variant": "base", "batch": 1, "strength": 0.9, "negative_prompt": pagelayout.NEGATIVE}
PAGE_STEPS = ("comic.page_render", "comic.page_scaffold", "comic.page_cut")
# What a MOSS panel skips, and why: each one runs Anima on the panel, which would redraw it in Anima's style.
ANIMA_ONLY = {
    "pose": "pose controls are Anima LLLite: the panel renders without its pose",
    "continuation": "previous-panel i2i is i2i.anima: the panel renders from its prompt",
    "detail": "the face detailer is detail.face on Anima: the kept candidate is used as rendered",
    "unify": "the unifying pass is i2i.anima: the panel keeps its art",
    "loras": "the episode's style and sheets' LoRAs are Anima LoRAs: MOSS takes none",
}
# What a `moss_page` panel skips besides: the scene colour match moved cuts of one page apart (navy to purple).
PAGE_SKIPS = {"colour": "the page is one render: its panels already share its palette, so colour matching leaves them as drawn"}


def moss(es: EpisodeSettings) -> bool:
    """Either MOSS renderer: every Anima-only stage is skipped (ANIMA_ONLY)."""
    return es.renderer in ("moss", "moss_page")


def paged(es: EpisodeSettings) -> bool:
    """MOSS 4: each page drawn at once by MOSS from its layout."""
    return es.renderer == "moss_page"


def detailing(es: EpisodeSettings) -> bool:
    """Whether kept candidates are face-detailed: the setting, on Anima only."""
    return es.detail_faces and not moss(es)


def unifying(es: EpisodeSettings) -> bool:
    """Whether the unifying pass runs: the setting, on Anima only."""
    return es.unify.enabled and not moss(es)


class Conflict(Exception):
    """The episode changed since the client read it (409)."""


class Invalid(ValueError):
    """A request the document cannot take (422); the message names what is wrong."""


def pages(ep: Episode) -> list[Page]:
    st, raw = state(ep), json.loads(ep.pages_json)
    if (held := _sfx_held(ep)) is not None:
        _sfx_give([s for p in raw for s in p["sfx"]], {**held["removed"], **held["pages"]}, PAGE_SFX_HELD, at=True)
    ps = Pages.model_validate({"pages": _page_data(raw, st)}).pages
    if any(b.generated is not None for p in ps for b in p.bubbles):
        es = settings(ep)
        shown = shown_ids(ps, st, post_view(ps, st, script(ep), es)[3])
        for page in ps:
            sync_balloon_art(page, es, shown)
    return ps


def _page_data(raw: list[dict], st: dict) -> list[dict]:
    held = st.get("balloon_art", {}).get("bubbles", {})
    for page in raw:
        for b in page["bubbles"]:
            if b["id"] in held:
                b.update(held[b["id"]])
    return raw


def _dump(ps: list[Page]) -> str:
    """Full page snapshots; durable writes pass through _page_storage."""
    return json.dumps([p.model_dump(mode="json") for p in ps], ensure_ascii=False)


def _page_storage(raw: list[dict], st: dict) -> dict:
    """Keep v3 pages readable by the Vector-only base, without losing Generated layers."""
    held = {}
    removed = st.get("script", {}).get("pages", {}).get("removed", [])
    snapshots = [p for entry in removed for p in _page_data(entry["pages"], st)]
    for page in [*raw, *snapshots]:
        for b in page["bubbles"]:
            generated = b.pop("generated", None)
            mode = b.get("mode", "vector")
            if mode != "vector" or generated is not None:
                held[b["id"]] = {"mode": mode, "generated": generated}
            b["mode"] = "vector"
    if held:
        st["balloon_art"] = {"version": 1, "bubbles": held}
    else:
        st.pop("balloon_art", None)
    return {"pages_json": json.dumps(raw, ensure_ascii=False), "stage_state_json": json.dumps(st)}


def _settings_storage(raw: dict, st: dict) -> dict:
    """Keep the settings readable by the phase 19.5 base, whose settings forbid unknown fields:
    per-panel upscaling (phase 21), the renderer (MOSS 3), the CFG end (speed 2) and episode style are held in the
    stage metadata, and only when they are not the default."""
    up = raw.pop("upscale", None)
    if up is not None and UpscaleSettings.model_validate(up) != UpscaleSettings():
        st["upscale_settings"] = up
    else:
        st.pop("upscale_settings", None)
    if (renderer := raw.pop("renderer", "anima")) != "anima":
        st["renderer"] = renderer
    else:
        st.pop("renderer", None)
    if (end := raw.pop("cfg_end", 1.0)) != 1.0:
        st["cfg_end"] = end
    else:
        st.pop("cfg_end", None)
    for key in ("style_tags", "style_loras"):
        if value := raw.pop(key, None):
            st[key] = value
        else:
            st.pop(key, None)
    return {"settings_json": json.dumps(raw), "stage_state_json": json.dumps(st)}


PAGE_SFX_HELD = ("size", "anchor", "rotation_hint", "position_locked")  # what the phase 19.5 base's Sfx forbids
SCRIPT_SFX_HELD = ("size", "anchor")  # and its ScriptSfx
PAGE_SFX_DEFAULTS = {k: Sfx.model_fields[k].default for k in PAGE_SFX_HELD}  # what a sound stored before them has


def _script_sounds(doc: dict | None) -> list[dict]:
    """The sounds of a panel script's JSON (models.PanelsScript)."""
    return [s for p in (doc or {}).get("panels", []) for s in p.get("sfx", [])]


def _at(s: dict) -> list:
    return [s["x"], s["y"], s["rotation"], s["font_px"]]


def _sfx_hold(sounds: list[dict], keys: tuple, old: dict, at: bool = False, legacy: dict | None = None) -> dict:
    """Pop `keys` off each sound, by its id. `at`: also the box it is stored at, so a move by the
    base shows. A sound already without them (as stored) keeps what `old` holds for it, box and
    all; one `old` does not hold gets `legacy` (the defaults: no writer of this version stored the
    episode yet), else nothing (the base added it)."""
    out = {}
    for s in sounds:
        if keys[0] in s:
            out[s["id"]] = {k: s.pop(k) for k in keys if k in s} | ({"at": _at(s)} if at else {})
        elif s["id"] in old:
            out[s["id"]] = old[s["id"]]
        elif legacy is not None:
            out[s["id"]] = legacy | ({"at": _at(s)} if at else {})
    return out


def _sfx_give(sounds: list[dict], held: dict, keys: tuple, at: bool = False) -> None:
    """Put the held fields back. A page sound the base moved, or added, comes back locked: the
    user placed it by hand."""
    for s in sounds:
        if keys[0] in s:
            continue
        h = held.get(s["id"])
        if h is None:
            if at:
                s["position_locked"] = True
            continue
        s.update({k: v for k, v in h.items() if k != "at"})
        if at and h.get("at") != _at(s):
            s["position_locked"] = True


def _removed_sounds(st: dict) -> list[dict]:
    return [s for e in st.get("script", {}).get("pages", {}).get("removed", []) for p in e["pages"] for s in p["sfx"]]


def _sfx_storage(values: dict, row: Episode | None = None) -> dict:
    """Keep the pages, the script and the stage state readable by the phase 19.5 base, whose Sfx and
    ScriptSfx forbid the fields sound placement added: they are held in the stage state's `sfx`, per
    document (`pages` and `removed` page snapshots by sound id, with the box each is stored at;
    `script`; `runs`, each panel run's result; `replaced`, each kept panel script by its hash).
    Each is rebuilt from the document as this write leaves it (`values`, else `row`'s): a page sound
    the base restored keeps what its snapshot held, and an episode no writer of this version stored
    yet holds its sounds at the defaults, not as added by the base."""
    if not values.keys() & {"pages_json", "script_json", "stage_state_json"}:
        return values
    stored = {"pages_json": "[]", "script_json": "{}", "stage_state_json": "{}"} if row is None else         {"pages_json": row.pages_json, "script_json": row.script_json, "stage_state_json": row.stage_state_json}  # fmt: skip
    old = json.loads(stored["stage_state_json"]).get("sfx")
    legacy = PAGE_SFX_DEFAULTS if old is None else None
    old = old or {}
    st = json.loads(values.get("stage_state_json", stored["stage_state_json"]))
    st.pop("sfx", None)
    _candidate_storage(st)
    pages_raw = json.loads(values.get("pages_json", stored["pages_json"]))
    script_raw = json.loads(values.get("script_json", stored["script_json"]))
    was_page, was_removed = old.get("pages", {}), old.get("removed", {})
    held = {
        "pages": _sfx_hold([s for p in pages_raw for s in p["sfx"]], PAGE_SFX_HELD, {**was_removed, **was_page}, True, legacy),
        "removed": _sfx_hold(_removed_sounds(st), PAGE_SFX_HELD, {**was_page, **was_removed}, True, legacy),
        "script": _sfx_hold(_script_sounds(script_raw.get("panels")), SCRIPT_SFX_HELD, old.get("script", {})),
        "runs": {rid: _sfx_hold(_script_sounds(r["result"]), SCRIPT_SFX_HELD, old.get("runs", {}).get(rid, {}))
                 for rid, r in st.get("runs", {}).items() if r.get("stage") == "panels" and r.get("result")},
        "replaced": {e["hash"]: _sfx_hold(_script_sounds(e["panels"]), SCRIPT_SFX_HELD, old.get("replaced", {}).get(e["hash"], {}))
                     for e in st.get("script", {}).get("panels", {}).get("replaced", [])},
    }  # fmt: skip
    out = dict(values)
    if "pages_json" in values:
        out["pages_json"] = json.dumps(pages_raw, ensure_ascii=False)
    if "script_json" in values:
        out["script_json"] = json.dumps(script_raw, ensure_ascii=False)
    return {**out, "stage_state_json": json.dumps({**st, "sfx": held})}


def _sfx_held(ep: Episode) -> dict | None:
    """What _sfx_storage holds; None for an episode no writer of it has stored (its sounds carry the defaults)."""
    return json.loads(ep.stage_state_json).get("sfx")


def _update(store: Store, ep_id: str, revision: int, **values) -> Episode | None:
    """The one way an episode row is written: store.update_episode, through _sfx_storage."""
    return store.update_episode(ep_id, revision, **_sfx_storage(values, store.get(Episode, ep_id)))


def put_state(store: Store, ep_id: str, st: dict) -> None:
    """Write the stage state alone, the revision left as it is (a run's or an export's bookkeeping),
    through _sfx_storage."""
    store.update(Episode, ep_id, **_sfx_storage({"stage_state_json": json.dumps(st)}, store.get(Episode, ep_id)))


def settings(ep: Episode) -> EpisodeSettings:
    raw = json.loads(ep.settings_json)
    held = json.loads(ep.stage_state_json)
    if (up := held.get("upscale_settings")) is not None:
        raw["upscale"] = up
    if "renderer" in held:
        raw["renderer"] = held["renderer"]
    if "cfg_end" in held:
        raw["cfg_end"] = held["cfg_end"]
    for key in ("style_tags", "style_loras"):
        if key in held:
            raw[key] = held[key]
    return EpisodeSettings.model_validate(raw)


def state(ep: Episode) -> dict:
    st = {"runs": {}, "requests": {}, "panels": {}, "script": {}, "exports": {}, "layouts": {}, "colour": {}, "unify": {}, **json.loads(ep.stage_state_json)}
    if (held := st.pop("sfx", None)) is not None:
        _sfx_give(_removed_sounds(st), {**held["pages"], **held["removed"]}, PAGE_SFX_HELD, at=True)
        for rid, r in st["runs"].items():
            if r.get("stage") == "panels" and r.get("result"):
                _sfx_give(_script_sounds(r["result"]), held["runs"].get(rid, {}), SCRIPT_SFX_HELD)
        for e in st["script"].get("panels", {}).get("replaced", []):
            _sfx_give(_script_sounds(e["panels"]), held["replaced"].get(e["hash"], {}), SCRIPT_SFX_HELD)
    _candidate_give(st)
    return st


def script(ep: Episode) -> Script:
    if (held := _sfx_held(ep)) is None:
        return Script.model_validate_json(ep.script_json)
    raw = json.loads(ep.script_json)
    _sfx_give(_script_sounds(raw.get("panels")), held["script"], SCRIPT_SFX_HELD)
    return Script.model_validate(raw)


_hash = prompts.digest


def _write(store: Store, ep: Episode, revision: int, **values) -> Episode:
    st = json.loads(values.get("stage_state_json", ep.stage_state_json))
    if "settings_json" in values:
        values.update(_settings_storage(json.loads(values["settings_json"]), st))
    if "pages_json" in values:
        values.update(_page_storage(json.loads(values["pages_json"]), st))
    row = _update(store, ep.id, revision, **values)
    if row is None:
        raise Conflict(f"the episode changed since revision {revision}; reload it")
    return row


def panel(ps: list[Page], panel_id: str) -> Panel | None:
    return next((p for page in ps for p in page.panels if str(p.id) == panel_id), None)


def create(store: Store, title: str, page_count: int) -> Episode:
    ps = [blank_page(i) for i in range(page_count)]
    Pages(pages=ps)  # the same checks a save gets
    st = {"cfg_end": CFG_END}  # a new episode renders at the image default; an older one has none: 1
    return store.add(Episode(id=str(uuid.uuid4()), title=title, schema_version=SCHEMA_VERSION,
                             **_sfx_storage(_page_storage(json.loads(_dump(ps)), st))))


def bind(store: Store, sc: Script, ps: list[Page]) -> None:
    """Every scene and sheet the pages and scenes name, checked; a sheet the episode has no copy
    of yet is copied from the store now (Invalid when it does not exist). Copies it already holds
    stay as they are: only refresh_sheets replaces them."""
    scenes = {s.id for s in sc.scenes}
    for page in ps:
        for p in page.panels:
            if p.scene_id is not None and p.scene_id not in scenes:
                raise Invalid(f"page {page.index + 1}, panel {p.order + 1} names a scene the episode does not have")
            if not set(p.extras) <= {e.id for e in sc.extras}:
                raise Invalid(f"page {page.index + 1}, panel {p.order + 1} names an extra the episode does not have")
    leads = {i for page in ps for p in page.panels for i in p.leads}
    _hold(store, sc, leads | {i for b in (sc.beats.beats if sc.beats else ()) for i in b.cast_refs},
          {s.location_id for s in sc.scenes if s.location_id is not None})


def _hold(store: Store, sc: Script, characters: set[int], locations: set[int]) -> None:
    """A copy of each named sheet the episode does not hold yet, taken from the store now."""
    for Model, what, held, ids in ((Character, "character", sc.sheets.characters, characters),
                                   (Location, "location", sc.sheets.locations, locations)):
        for id in sorted(ids - held.keys()):
            if (row := store.get(Model, id)) is None:
                raise Invalid(f"{what} #{id} does not exist")
            held[id] = prompts.sheet(row)


def save(store: Store, ep: Episode, revision: int, raw_pages: list, title: str | None,
         new_settings: EpisodeSettings | None = None, raw_scenes: list | None = None) -> Episode:
    """The whole page list, validated as one (pydantic.ValidationError) and against the episode's
    limits, the new ones when they change with it, and overlapping frames (Invalid), and the scenes
    when they come too. A panel's image, seed and render size stay what the store holds: only a
    render or an import sets them."""
    cast_stage.read(ep)
    new = Pages.model_validate({"pages": raw_pages}).pages
    if (why := lettering.check(new, new_settings or settings(ep))) is not None:
        raise Invalid(why)
    if why := next(filter(None, map(overlaps, new)), None):
        raise Invalid(why)
    sc = script(ep)
    if raw_scenes is not None:
        sc = Script.model_validate({**sc.model_dump(mode="json"), "scenes": raw_scenes})
    bind(store, sc, new)
    for i, s in enumerate(sc.scenes):
        if why := staging.problems(s, scene_panels(new, s.id), f"Scene {i + 1}"):
            raise Invalid(why[0])
    ps, st = pages(ep), state(ep)
    server_fields(ps, st, new)
    for page in new:
        sync_balloon_art(page, settings_=new_settings or settings(ep),
                         sources=shown_ids(new, st, post_view(new, st, sc, new_settings or settings(ep))[3]))
    values = {"pages_json": _dump(new), "script_json": sc.model_dump_json()}
    if _keep_removed(ps, st, new):
        values["stage_state_json"] = json.dumps(st)
    if title is not None:
        values["title"] = title
    # A deleted scene's colour settings go with it, so they never fill the settings' cap; that holds
    # for a save carrying only the scenes too. So does a deleted panel's Use original (phase 18) and
    # its upscale override and source choice (phase 21).
    es = new_settings if new_settings is not None else settings(ep)
    kept = {k: v for k, v in es.scene_colour.items() if k in {s.id for s in sc.scenes}}
    ids = {p.id for page in new for p in page.panels}
    original = [i for i in es.unify.original if i in ids]
    up = es.upscale.model_copy(update={"panels": {k: v for k, v in es.upscale.panels.items() if k in ids},
                                       "original": [i for i in es.upscale.original if i in ids]})  # phase 21, the same
    if new_settings is not None or len(kept) != len(es.scene_colour) or len(original) != len(es.unify.original) or up != es.upscale:
        unify = es.unify.model_copy(update={"original": original})
        values["settings_json"] = es.model_copy(update={"scene_colour": kept, "unify": unify, "upscale": up}).model_dump_json()
    return _write(store, ep, revision, **values)


REMOVED_KEPT = MAX_PAGES * MAX_PANELS  # removed panels whose fields are kept, the latest


def server_fields(ps: list[Page], st: dict, draft: list[Page]) -> None:
    """The server's fields (models.SERVER_FIELDS) on the pages a save or preview is given: what the
    store holds for each panel, on whatever page it now is; for a panel a save removed and the draft
    brings back (an undo), what it held then. A panel still without an image whose current render
    is accepted takes that render's image: one removed before its fields were kept came back with
    none while its render still read accepted."""
    old = {str(p.id): p for page in ps for p in page.panels}
    removed = st.get("removed", {})
    for page in draft:
        old_bubbles = {b.id: b for old_page in ps for b in old_page.bubbles}
        for b in page.bubbles:
            b.generated = old_bubbles[b.id].generated.model_copy(deep=True) if b.id in old_bubbles and old_bubbles[b.id].generated else None
        for p in page.panels:
            pid = str(p.id)
            was = {f: getattr(old[pid], f) for f in SERVER_FIELDS} if pid in old else removed.get(pid, {})
            size = was.get("render_size")
            p.image_id, p.seed, p.render_size = was.get("image_id"), was.get("seed"), tuple(size) if size else None
            p.mirror = was.get("mirror", False)
            run, acc = _current_run(st, pid), st["panels"].get(pid, {}).get("accepted")
            if p.image_id is None and run is not None and run["status"] == "accepted" and acc is not None:
                image, seed, _ = _chosen(run)
                if image == acc["image_id"]:
                    p.image_id, p.seed, p.render_size = image, seed, _render_size(run)


def _keep_removed(ps: list[Page], st: dict, new: list[Page]) -> bool:
    """Keep the server fields of each panel with an image that `new` removes, and forget those of
    the panels it brings back; the oldest go past REMOVED_KEPT. Whether `st` changed."""
    ids = {str(p.id) for page in new for p in page.panels}
    gone = {str(p.id): {f: getattr(p, f) for f in SERVER_FIELDS} for page in ps for p in page.panels
            if str(p.id) not in ids and p.image_id is not None}  # fmt: skip
    removed = st.setdefault("removed", {})
    back = [pid for pid in removed if pid in ids]
    if not gone and not back:
        return False
    for pid in back:
        del removed[pid]
    removed.update(gone)
    for pid in list(removed)[: max(0, len(removed) - REMOVED_KEPT)]:
        del removed[pid]
    return True


def _ratio(p: Panel) -> str:
    """The panel's shape as t2i's ratio: the art is generated in the aspect of the frame's bounding
    box, at RENDER's megapixels. A box t2i cannot make (a side past 256–2048 px) is clamped to the
    most extreme ratio it can, 4:1 or 1:4 at 1 MP (2048 × 512), and the frame shows a crop of it."""
    _, _, w, h = p.bounds
    ratio = f"{round(w * render.W)}:{round(h * render.H)}"
    if all(MIN_PX <= s <= MAX_PX for s in t2i_size(ratio, RENDER["megapixels"])):
        return ratio
    return "4:1" if w * render.W > h * render.H else "1:4"


def render_size(p: Panel) -> tuple[int, int]:
    """The pixels a render of the panel makes (what the input hash covers)."""
    return t2i_size(_ratio(p), RENDER["megapixels"])


def clamped(p: Panel) -> bool:
    """Whether the frame is too narrow for t2i, so its render is a crop of a 4:1 (1:4) image."""
    _, _, w, h = p.bounds
    return _ratio(p) != f"{round(w * render.W)}:{round(h * render.H)}"


def input_hash(p: Panel, sc: Script, es: EpisodeSettings, ps: list[Page]) -> str:
    """Everything a panel's render depends on, and nothing else: the resolved prompt and LoRAs
    (the panel's own prompt, its leads, its scene and location, as the episode holds them), the
    size t2i will generate at (a resize that keeps it keeps the image), the settings and the
    model, (phase 8) monochrome with its dictionary's version and the expansion, when on,
    (phase 14) the panel it continues from (_link) and (phase 16) its pose setting and picked maps.
    Which library entry an auto pose takes is not an input: a library change stales no render (the
    run's snapshot names what it took). The crop, the border and bleed, the frame's
    exact vertices (its box's ratio is the size), the lettering and the other panels are left out:
    changing them recomposes the page, no render. The face detail is not a render input
    (detail_hash). A panel without LoRAs hashes as it did before phase 4, a colour one without
    expansion as before phase 8, one that continues from none as before phase 14, one with the default pose and no maps as
    before phase 16. Phase 19.5: the render hint, when the panel has one (render_hint), so a
    staging or line edit that moves its people to other sides stales it; a panel without one
    hashes as before. MOSS 3: a MOSS panel hashes its prompt, size, settings and the lead whose
    reference is its Picture 1 (picture_lead), not what it skips (ANIMA_ONLY: sheet LoRAs, pose, the
    panel it continues from); an Anima panel hashes as before. Speed 2: an Anima panel's CFG end,
    when it is not 1. Episode style settings count even when deduped or skipped, so an edit
    stales every panel and its recorded skip information; empty styles preserve old hashes."""
    if paged(es):
        return page_input_hash(page_with(ps, p), sc, es, ps)
    r = prompts.resolve(p, sc, es)
    hint = render_hint(p, sc, es, ps)[0] if p.scene_id is not None else None
    if moss(es):
        return _hash({
            "v": HASH_VERSION,
            "pipeline": PIPELINE["moss"],
            "model": MOSS_BASE,
            "prompt": r.prompt,
            "size": render_size(p),
            "settings": MOSS_RENDER,
            "picture": picture_lead(p, sc, ps),
            **({"style": es.model_dump(include={"style_tags", "style_loras"})} if es.style_tags or es.style_loras else {}),
            **({"mono": prompts.colour_words()[0]} if prompts.colour_mode(p, es) == "monochrome" else {}),
            **({"expand": es.expand.model_dump()} if es.expand else {}),
            **({"hint": hint} if hint else {}),
        })
    return _hash({
        "v": HASH_VERSION,
        "pipeline": "t2i.anima",
        "model": ANIMA,
        "prompt": r.prompt,
        "size": render_size(p),
        "settings": RENDER,
        **({"style": es.model_dump(include={"style_tags", "style_loras"})} if es.style_tags or es.style_loras else {}),
        **({"cfg_end": es.cfg_end} if es.cfg_end != 1.0 else {}),
        **({"loras": r.loras} if r.loras else {}),
        **({"mono": prompts.colour_words()[0]} if prompts.colour_mode(p, es) == "monochrome" else {}),
        **({"expand": es.expand.model_dump()} if es.expand else {}),
        **({"continues": _link(p, sc, es, ps)} if p.continues_from is not None else {}),
        **({"pose": p.pose.model_dump()} if p.pose != PanelPose() else {}),
        **({"controls": [c.model_dump() for c in p.controls]} if p.controls else {}),
        **({"hint": hint} if hint else {}),
    })


def picture_leads(p: Panel, sc: Script, ps: list[Page]) -> list[int]:
    """The panel's leads in its scene's staging (right to left, staging.of), then any it does not
    stage in the panel's own order."""
    scene = next((s for s in sc.scenes if s.id == p.scene_id), None)
    order = staging.of(scene, scene_panels(ps, scene.id)) if scene is not None else []
    staged = [int(r[5:]) for r in order if r.startswith("lead:") and int(r[5:]) in p.leads]
    return list(dict.fromkeys([*staged, *p.leads]))


def picture_lead(p: Panel, sc: Script, ps: list[Page]) -> int | None:
    """The lead a MOSS panel draws from its reference (Picture 1): the first of picture_leads;
    None with no lead. Only one: the other people of the panel are drawn from their tags. An Anima
    panel (plan 24) draws the first PICTURES of them."""
    return next(iter(picture_leads(p, sc, ps)), None)


def pictures(store: Store, p: Panel, sc: Script, ps: list[Page]) -> list[dict]:
    """Plan 24: the Anima panel's first PICTURES staged leads, each with its first reference (None
    without one), right to left as staged."""
    return [{"lead": lead, "artifact_id": picture(store, lead)} for lead in picture_leads(p, sc, ps)[:PICTURES]]


def snapref_images(shown: list[dict]) -> list[int]:
    """The references a SnapRef render stitches, left to right: staging runs right to left, so the
    lead staged right is drawn from the right half."""
    return [x["artifact_id"] for x in reversed(shown) if x["artifact_id"] is not None]


def page_with(ps: list[Page], p: Panel) -> Page:
    return next(page for page in ps if any(q.id == p.id for q in page.panels))


def page_layout(page: Page, sc: Script, es: EpisodeSettings, ps: list[Page]) -> pagelayout.Layout:
    return pagelayout.cached(page, sc, mono_panels(page, es), ps, style_tags=es.style_tags)


def page_lead(page: Page, sc: Script, ps: list[Page]) -> int | None:
    """MOSS 4: the lead a page draws from its reference: the picture_lead of its first panel with a lead."""
    return next((lead for p in page.in_order() if (lead := picture_lead(p, sc, ps)) is not None), None)


def page_image(lay: pagelayout.Layout) -> dict:
    """The page's t2i.moss request (seed and reference aside): the compiled layout at the canvas."""
    w, h = lay.t.width, lay.t.height
    return {**PAGE_RENDER, "prompt": lay.prompt, "ratios": [f"{w}:{h}"], "megapixels": w * h / 1024**2}


def page_frames(page: Page, t: pagelayout.Transform) -> list[list[list[float]]]:
    """The page's frame polygons on the canvas, in reading order: what comic.page_scaffold draws."""
    return [[list(t.to_canvas(x * pagelayout.W, y * pagelayout.H)) for x, y in q.polygon] for q in page.in_order()]


def page_input_hash(page: Page, sc: Script, es: EpisodeSettings, ps: list[Page]) -> str:
    """What every panel of a `moss_page` page hashes: the page's compiled layout, its scaffold's frame
    polygons (the layout holds only their boxes), its canvas, the settings and the lead whose
    reference is Picture 1. Stored balloon boxes and sound positions are not in it (pagelayout.key),
    so writing a render's boxes back stales nothing."""
    lay = page_layout(page, sc, es, ps)
    return _hash({"v": HASH_VERSION, "pipeline": PAGE_STEPS[0], "model": MOSS_BASE, "prompt": lay.prompt,
                  "frames": page_frames(page, lay.t), "canvas": [lay.t.width, lay.t.height], "settings": PAGE_RENDER,
                  "picture": page_lead(page, sc, ps),
                  **({"style": es.model_dump(include={"style_tags", "style_loras"})} if es.style_tags or es.style_loras else {})})  # fmt: skip


def picture(store: Store, lead: int | None) -> int | None:
    """That lead's first reference, read from its live sheet when the render is queued (the
    episode's sheet copies hold tags and LoRAs, no pictures); None without one."""
    row = store.get(Character, lead) if lead is not None else None
    return next(iter(row.references), None) if row is not None else None


def _positions(ps: list[Page]) -> dict[str, tuple[tuple[int, int], Panel]]:
    """Panel id -> (its place in reading order: page index, order) and the panel."""
    return {str(q.id): ((page.index, q.order), q) for page in ps for q in page.panels}


def _link(p: Panel, sc: Script, es: EpisodeSettings, ps: list[Page]) -> dict:
    """What a continuing panel's render takes from the panel it continues from: that panel's image
    and its own input hash (so an edit upstream stales the chain), whether the two share a scene,
    shot and angle (source's rule: another scene with the same tags resolves the same prompt), the
    strength and where the crop centres. Only an earlier panel is followed, so a link forward or
    round in a circle never recurses (source refuses it)."""
    # ponytail: rehashes the chain for each panel of it (quadratic in its length); memoise if chains ever get long
    at = _positions(ps)
    here, there = at.get(str(p.id)), at.get(str(p.continues_from))
    earlier = here is not None and there is not None and there[0] < here[0]
    return {
        "from": str(p.continues_from),
        "image": there[1].image_id if there else None,
        # (phase 19.5) drawn from its mirrored copy (art_id): the same image, flipped, stales the chain
        **({"mirror": True} if there and there[1].mirror else {}),
        "of": input_hash(there[1], sc, es, ps) if earlier else None,
        "fits": there is not None and (there[1].scene_id, there[1].shot, there[1].angle) == (p.scene_id, p.shot, p.angle),
        "strength": p.continuation_strength,
        "focus": p.continuation_focus and list(p.continuation_focus),
    }


def _where(pos: tuple[int, int]) -> str:
    return f"page {pos[0] + 1}, panel {pos[1] + 1}"


def source(ps: list[Page], st: dict, sc: Script, es: EpisodeSettings, p: Panel) -> tuple[Panel, int] | None:
    """The panel p continues from and the image its render is drawn from, checked as it renders
    (Invalid, naming what to do): a panel of the episode, read earlier, of the same scene, shot and
    angle, not rendering now, with an image made for what it now is (its kept image, detailed when
    it has one) and not about to get another (source_stale). None when p continues from none: a
    render from its prompt. Never a quiet t2i, except on MOSS, which skips it openly (ANIMA_ONLY)."""
    if p.continues_from is None or moss(es):
        return None
    at = _positions(ps)
    here = at[str(p.id)][0]
    if (there := at.get(str(p.continues_from))) is None:
        raise Invalid(f"{_where(here)} continues from a panel the episode no longer has: pick another or none")
    pos, t = there
    if pos >= here:
        raise Invalid(f"{_where(here)} continues from {_where(pos)}, which is not read before it: a panel continues only from an earlier one")
    if (t.scene_id, t.shot, t.angle) != (p.scene_id, p.shot, p.angle):
        raise Invalid(f"{_where(here)} continues from {_where(pos)}, which has another scene, shot or angle: "
                      "a panel continues only from one of the same scene, shot and angle")  # fmt: skip
    run = _current_run(st, str(t.id))
    if run is not None and run["status"] == "running":
        raise Invalid(f"{_where(pos)} is rendering: {_where(here)} continues from its image, so wait for it")
    if t.image_id is None:
        raise Invalid(f"render {_where(pos)} first: {_where(here)} continues from its image")
    made = next((r["input_hash"] for r in st["runs"].values() if t.image_id in r["outputs"]), None)
    if made is not None and made != input_hash(t, sc, es, ps):
        raise Invalid(f"{_where(pos)} changed since its image was made: render it again before {_where(here)}, which continues from it")
    if image_detail_stale(st, es, t):
        raise Invalid(f"detail {_where(pos)} again first: its face detail is not the episode's setting now, "
                      f"and {_where(here)} continues from its image")  # fmt: skip
    if source_stale(ps, st, es, t):
        raise Invalid(f"{_where(pos)} is to be rendered again once the panel it continues from is detailed again: "
                      f"{_where(here)} continues from its image")  # fmt: skip
    if t.mirror and art_id(t, st) == t.image_id:
        raise Invalid(f"mirror {_where(pos)} again first: its mirrored copy is of an older image, and {_where(here)} continues from it")
    return t, art_id(t, st)


def art_id(p: Panel, st: dict) -> int | None:
    """The panel's art (phase 19.5): its mirrored copy while `mirror` is on and the copy is of the
    image it holds, else its image. Every stage after the render reads this, never image_id."""
    m = st.get("mirror", {}).get(str(p.id))
    return m["copy_id"] if p.mirror and m and m["source_id"] == p.image_id else p.image_id


def _show(ps: list[Page], p: Panel, image: int | None, seed: int | None, size) -> None:
    """A new image as p's. A mirror of the image it held ends, and what is stored as a fraction of
    the art is flipped back with it (_flip), so it sits on the new image as shown, unmirrored."""
    if p.mirror and image != p.image_id:
        p.mirror = False
        _flip(ps, p)
    p.image_id, p.seed, p.render_size = image, seed, size


def source_stale(ps: list[Page], st: dict, es: EpisodeSettings, p: Panel) -> bool:
    """Whether the (earlier) panel p continues from is to get another image with no edit of its
    own: the image it holds has a stale face detail (image_detail_stale), or it waits on its own
    source the same way. Such a p is not rendered or accepted meanwhile; once a current image
    replaces the source's, it stales p through the input hash (_link). On MOSS p draws from no source."""
    if p.continues_from is None or moss(es):
        return False
    at = _positions(ps)
    here, there = at.get(str(p.id)), at.get(str(p.continues_from))
    if here is None or there is None or there[0] >= here[0]:
        return False
    return image_detail_stale(st, es, there[1]) or source_stale(ps, st, es, there[1])


def image_detail_stale(st: dict, es: EpisodeSettings, p: Panel) -> bool:
    """detail_stale's rule on the image p holds, not on its latest run: a replacement queued,
    running, failed or cancelled leaves p's image, and so its staleness, as it was. The image is
    matched to the candidate that made it (as its detail, or its raw image; the panel's current
    run first, then the latest). An image no candidate made (an import, a run before phase 13) has
    no detail to go stale."""
    if p.image_id is None:
        return False
    current = _current_run(st, str(p.id))
    for run in [*([current] if current else []), *reversed(st["runs"].values())]:
        for c in group_of(run).model_dump()["items"] if run.get("candidates") else []:
            d = c.get("detail")
            if d and d["artifact_id"] == p.image_id:
                return d["hash"] != detail_hash(es)
            if c.get("raw_artifact_id") == p.image_id:
                if d is None:
                    return detailing(es)
                return d["status"] != "no_faces" and (d["status"] == "done" or d["hash"] != detail_hash(es))
    return False


def fit_box(size: tuple[int, int], target: tuple[int, int]) -> list[int]:
    """The largest rectangle of the target's aspect centred in an image of `size` (x0, y0, x1, y1):
    what a continuation keeps of its source before it is scaled to its own render size."""
    (sw, sh), (tw, th) = size, target
    if sw * th > sh * tw:  # the source is wider: its sides go
        w = min(sw, max(1, round(sh * tw / th)))
        x0 = (sw - w) // 2
        return [x0, 0, x0 + w, sh]
    h = min(sh, max(1, round(sw * th / tw)))
    y0 = (sh - h) // 2
    return [0, y0, sw, y0 + h]


# Room kept around faces in a continuation's crop, in heights of the largest face: above it for
# the hair a face box leaves out, below it for the chin and neck.
HEADROOM, CHINROOM = 0.5, 0.25


def crop_box(size: tuple[int, int], target: tuple[int, int], faces: Sequence[Sequence[float]] = (),
             focus: Sequence[float] | None = None) -> tuple[list[int], str]:
    """Where a continuation's crop (fit_box's rectangle) sits in its source, and how it was placed:
    - "focus": centred on the user's point (fractions of the source), as far as the source allows;
    - "faces": around the faces (detect.FaceDetector's boxes, largest first). The largest and every
      other that fits with it are kept whole with HEADROOM and CHINROOM, their centre on the upper
      third line where that room allows (the eye line of a manga panel), centred across;
    - "centre": neither, as fit_box.
    A portrait source continued by a wide panel therefore keeps the head, not the middle."""
    sw, sh = size
    x0, y0, x1, y1 = fit_box(size, target)
    w, h = x1 - x0, y1 - y0
    if focus is not None:
        left, top, placed = focus[0] * sw - w / 2, focus[1] * sh - h / 2, "focus"
    elif faces:
        fh = faces[0][3] - faces[0][1]
        above, below = HEADROOM * fh, CHINROOM * fh

        def union(bs):
            return min(b[0] for b in bs), min(b[1] for b in bs), max(b[2] for b in bs), max(b[3] for b in bs)

        group = [faces[0]]
        for f in faces[1:]:
            u = union([*group, f])
            if u[2] - u[0] <= w and u[3] - u[1] + above + below <= h:
                group.append(f)
        ux0, uy0, ux1, uy1 = union(group)
        left = (ux0 + ux1) / 2 - w / 2
        # The upper third, moved as little as keeps the room: above first, since a cut head reads worse.
        top = min(max((uy0 + uy1) / 2 - h / 3, uy1 + below - h), uy0 - above)
        placed = "faces"
    else:
        return [x0, y0, x1, y1], "centre"
    left = min(max(round(left), 0), sw - w)
    top = min(max(round(top), 0), sh - h)
    return [left, top, left + w, top + h], placed


def detail_hash(es: EpisodeSettings) -> str:
    """The face detail setting a kept image is detailed with (models.Detail.hash)."""
    return _hash({"detail": {**DETAIL, "strength": es.detail_strength} if detailing(es) else None})


def _detail(p: Panel, r: prompts.Resolved, mode: str, es: EpisodeSettings) -> dict | None:
    """The detail.face request a render runs on its kept candidate, without its source and seed;
    None with detail off. With one character or none, the render's own prompt (`prompt` None: the
    render's as sent, expanded or not) and LoRAs. With more, a generic face prompt with the scene's
    tags, episode style and only style/location LoRAs: detection finds faces, not whose they are, so no one's
    identity is drawn onto a face picked by its size (per-character prompts wait for manual face
    anchors)."""
    if not detailing(es):
        return None
    knobs = {"engine": 2, "batch": 1, "strength": es.detail_strength, **DETAIL, "none_ok": True}
    if len(p.leads) + len(p.extras) <= 1:
        return {**knobs, "prompt": None, "loras": r.loras}
    scene = [r.location.tags if r.location else "", *((r.scene.lighting_tags, r.scene.time_tags) if r.scene else ())]
    face = prompts.finalise(prompts.join(GENERIC_FACE, es.style_tags, *scene), mode, "face")
    return {**knobs, "prompt": face.positive,
            "loras": prompts.merge([ref.model_dump() for ref in es.style_loras], r.location.loras if r.location else [])}


def render_hint(p: Panel, sc: Script, es: EpisodeSettings, ps: list[Page]) -> tuple[str | None, str | None]:
    """The panel's render hint (phase 19.5, staging.hint) from its scene's effective staging, in its
    colour mode: (sentence, None), (None, why it has none) or (None, None) below two staged people."""
    scene = next((s for s in sc.scenes if s.id == p.scene_id), None)
    if scene is None:
        return None, None
    order = staging.of(scene, scene_panels(ps, scene.id))
    return staging.hint(p, order, staging.cast_tags(p, sc), staging.names(sc), prompts.colour_mode(p, es) == "monochrome")


def resolved(p: Panel, sc: Script, es: EpisodeSettings, ps: list[Page]) -> tuple[prompts.Resolved, prompts.Final]:
    """The panel's request as a render would send it: its sheets, scene and LoRAs, and the prompt
    finalised in its colour mode, ending with its render hint (Invalid when it cannot be sent)."""
    try:
        r = prompts.resolve(p, sc, es)
        fin = prompts.finalise(r.prompt, prompts.colour_mode(p, es), "render", render_hint(p, sc, es, ps)[0])
    except prompts.Unbound as e:
        raise Invalid(str(e))
    except prompts.Syntax as e:
        raise Invalid(f"panel {p.order + 1}: {e}; monochrome needs to know which tags a weight holds")
    if not r.prompt.strip():
        raise Invalid(f"panel {p.order + 1} has no prompt, and its leads and scene bring no tags")
    if len(r.loras) > MAX_LORAS:
        names = ", ".join([*(["episode style LoRAs"] if es.style_loras else []),
                           *(s.name for s in (*r.leads, *([r.location] if r.location else [])))])
        raise Invalid(f"panel {p.order + 1}: {names} bring the LoRAs to {len(r.loras)}; a render takes at most {MAX_LORAS}")
    return r, fin


def _idea(p: Panel, r: prompts.Resolved) -> str:
    """What an expanding render asks the LLM to expand: the panel's own prompt (its action and
    composition), or the resolved tags when it has none."""
    return (p.prompt.strip() or r.prompt.strip())[:2000]


def _snapshot(r: prompts.Resolved, fin: prompts.Final, concrete: dict, expand: dict | None, p: Panel,
              group: PanelCandidates, detail: dict | None, cont: dict | None, pose: dict | None) -> dict:
    """What a run rendered: the sheet copies and scene it resolved, the concrete request, (phase 8)
    its colour mode, what monochrome removed and the expansion, (phase 10) the frame it was
    requested for, the size it renders at, whether that ratio was clamped, and the crop then,
    (phase 13) its candidates' seeds and (phase 14) the face detail it runs (its `prompt` None: the
    render's) and the continuation: the source panel, its image, the crop's size and focus (its box
    and placement once made), the crop's
    image once made (record_crop) and the strength, and (phase 16) the pose it took (poses.plan,
    its map drawn, without the points; None for a run carried from before phase 16). An expanding run's prompt is the locked tags
    until its job has expanded them (record_expansion)."""
    snap = {
        "geometry": {
            "polygon": [list(v) for v in p.polygon],
            "render_size": list(render_size(p)),
            "clamped": clamped(p),
            "crop": p.crop.model_dump(mode="json"),
        },
        "version": SNAPSHOT_VERSION,
        "leads": [s.model_dump() for s in r.leads],
        "location": r.location.model_dump() if r.location else None,
        "scene": r.scene.model_dump(mode="json") if r.scene else None,
        "extras": [e.model_dump(mode="json") for e in r.extras],
        "prompt": concrete["prompt"],
        "negative_prompt": concrete.get("negative_prompt"),
        "loras": concrete.get("loras", []),
        "seed": concrete["seed"],
        "controls": concrete.get("controls", []),
        "pose": pose,
        "source_id": cont["source"] if cont else None,
        "continuation": cont,  # its crop id: a resumed group's carried crop, else None until record_crop
        "detail": detail,
        "characters": concrete.get("characters", []),
        "colour_mode": fin.mode,
        "mono": fin.mono(),
        "expand": expand,
        "expanded": False,
        "candidates": {"count": group.count, "base_seed": group.base_seed, "seeds": [c.seed for c in group.items]},
        **({"hint": fin.hint} if fin.hint else {}),  # phase 19.5: the staging sentence ending the prompt
    }
    return {**snap, "hash": _hash(snap)}


def record_expansion(store: Store, episode_id: str, run_id: str, prompt: str, removed: list[str],
                     request_hashes: dict[int, str]) -> None:
    """An expanding render's final prompt, from its job before the image steps (so a recovered run
    shows it too): the snapshot's prompt, what monochrome took out of the expansion, and each
    candidate step's request hash (candidate index -> hash) with the expanded prompt."""
    ep = store.get(Episode, episode_id)
    if ep is None:
        return
    st = state(ep)
    run = st["runs"].get(run_id)
    if run is None or run["status"] != "running":
        return
    snap = {k: v for k, v in run["snapshot"].items() if k != "hash"}
    snap["prompt"], snap["expanded"] = prompt, True
    snap["mono"] = {**snap["mono"], "removed_tags": [*snap["mono"]["removed_tags"], *removed]}
    run["snapshot"] = {**snap, "hash": _hash(snap)}
    for step in run["steps"]:
        step["request_hash"] = request_hashes.get(step.get("candidate", 0), step["request_hash"])
    _update(store, ep.id, ep.revision, stage_state_json=json.dumps(st))  # the event loop


def record_crop(store: Store, episode_id: str, run_id: str, crop_id: int, request_hashes: dict[int, str]) -> None:
    """A continuation's crop of its source, from its job before the candidates are drawn from it:
    the snapshot's crop id with the box comic.crop chose and how (its artifact's request, which
    reproduces it), and each candidate step's parent and request hash with it."""
    if (found := _running(store, episode_id, run_id)) is None:
        return
    ep, st, run = found
    made = json.loads(store.get(Artifact, crop_id).request_json)
    snap = {k: v for k, v in run["snapshot"].items() if k != "hash"}
    crop = {**snap["continuation"]["crop"], "box": made["box"], "placed": made["placed"]}
    snap["continuation"] = {**snap["continuation"], "crop": crop, "crop_artifact_id": crop_id}
    run["snapshot"] = {**snap, "hash": _hash(snap)}
    for step in run["steps"]:
        step["parents"] = [crop_id]
        step["request_hash"] = request_hashes.get(step["candidate"], step["request_hash"])
    _update(store, ep.id, ep.revision, stage_state_json=json.dumps(st))  # the event loop


def record_phase(store: Store, episode_id: str, run_id: str, phase: str) -> None:
    """What a running render is doing: rendering, scoring or detailing (the editor's status line)."""
    if (found := _running(store, episode_id, run_id)) is None:
        return
    ep, st, run = found
    run["phase"] = phase
    _update(store, ep.id, ep.revision, stage_state_json=json.dumps(st))


def _current_run(st: dict, panel_id: str) -> dict | None:
    return st["runs"].get(st["panels"].get(panel_id, {}).get("run_id") or "")


def resumable(st: dict, panel_id: str, h: str) -> tuple[dict, PanelCandidates] | None:
    """The panel's interrupted candidate group, while the panel still hashes as it was rendered
    for: its run (cancelled or failed, with candidates) and the group to carry over. None otherwise."""
    run = _current_run(st, panel_id)
    if run is None or not run.get("candidates") or run["status"] not in ("cancelled", "failed") or run["input_hash"] != h:
        return None
    return run, group_of(run)


HELD = ("identity", "strength")  # plan 24's candidate fields, which the PR-base PanelCandidate forbids
CHECKS = "identity_checks"  # the stage-state key _candidate_storage holds plan 24's extension under


def group_of(run: dict) -> PanelCandidates:
    """A run's candidate group, its plan 24 extension included (state merged it: _candidate_give)."""
    return PanelCandidates.model_validate(run["candidates"])


def put_group(run: dict, group: PanelCandidates) -> None:
    run["candidates"] = group.model_dump()


def _candidate_storage(st: dict) -> None:
    """Keep every render run readable, recoverable and rewritable by the PR base (before plan 24),
    whose PanelCandidate forbids `identity` and `strength`, knows no `dropped` status, and whose
    recovery looks up every pending step's candidate in the stored group. The base sees each group
    as it was before its identity check: its own `count` candidates, their steps, and a selection
    among them (a dropped one as rendered or scored). Held under st[CHECKS]: `checks`, each rendered
    candidate's check, retry strength and drop by its image (raw_artifact_id), so a group the base
    carries into a new run (keep, resume) keeps them and an entry whose image is gone is ignored;
    `runs`, per run, the retry candidates (index >= count), their steps and a selection among them.
    Idempotent: a state stored as is merges its holdings first (_candidate_give)."""
    _candidate_give(st)
    checks, runs = {}, {}
    for rid, run in st.get("runs", {}).items():
        raw = run.get("candidates")
        if not raw:
            continue
        count, base, held = raw["count"], [], {}
        for c in raw["items"]:
            if c["index"] >= count:
                held.setdefault("items", []).append(c)
                continue
            d = {k: v for k, v in c.items() if k not in HELD}
            own = {k: c[k] for k in HELD if c.get(k) is not None}
            if c["status"] == "dropped":
                own["dropped"], d["status"] = True, "scored" if c.get("score") is not None else "rendered"
            if own and c.get("raw_artifact_id") is not None:
                checks[str(c["raw_artifact_id"])] = own
            base.append(d)
        if steps := [s for s in run["steps"] if s.get("candidate", -1) >= count]:
            held["steps"] = steps
            run["steps"] = [s for s in run["steps"] if s.get("candidate", -1) < count]
        run["candidates"] = {**raw, "items": base}
        if raw.get("selected_index") is not None and raw["selected_index"] >= count:
            held["selected"] = [raw["selected_index"], raw["selected_by"]]
            run["candidates"].update(selected_index=None, selected_by=None)
        if held:
            runs[rid] = held
    if checks or runs:
        st[CHECKS] = {"checks": checks, "runs": runs}
    else:
        st.pop(CHECKS, None)


def _candidate_give(st: dict) -> None:
    """What _candidate_storage held, back on each run: the checks by image (never over a value the
    run has), its retry candidates, steps and selection. A run the PR base carried a group into
    (keep, resume: `resumed_from`, the same base seed) and stored without them takes the retry
    candidates of the run it came from."""
    held = st.pop(CHECKS, None) or {}
    checks, kept, runs, done = held.get("checks", {}), held.get("runs", {}), st.get("runs", {}), set()

    def give(rid: str) -> None:
        if rid in done:
            return
        done.add(rid)
        run, raw = runs[rid], runs[rid].get("candidates")
        if not raw:
            return
        own = kept.get(rid)
        src = run.get("resumed_from")
        if own is None and src in runs and (runs[src].get("candidates") or {}).get("base_seed") == raw["base_seed"]:
            give(src)
            own = {"items": [dict(c) for c in runs[src]["candidates"]["items"] if c["index"] >= raw["count"]]}
        own = own or {}
        for c in raw["items"]:
            check = checks.get(str(c.get("raw_artifact_id")), {}) if c["index"] < raw["count"] else {}
            for k in HELD:
                if c.get(k) is None and check.get(k) is not None:
                    c[k] = check[k]
            if check.get("dropped") and c["status"] in ("rendered", "scored"):
                c["status"] = "dropped"
        have = {c["index"] for c in raw["items"]}
        raw["items"] += [c for c in own.get("items", []) if c["index"] not in have]
        planned = {s.get("candidate") for s in run["steps"]}
        run["steps"] += [s for s in own.get("steps", []) if s["candidate"] not in planned]
        if own.get("selected") and raw.get("selected_index") is None:
            raw["selected_index"], raw["selected_by"] = own["selected"]

    for rid in runs:
        give(rid)


def _to_render(c: PanelCandidate) -> dict:
    return {"index": c.index, "seed": c.seed, **({"strength": c.strength} if c.strength is not None else {})}


def strengthened(image: dict, strength: float | None) -> dict:
    """The request an identity retry (plan 24) renders: its SnapRef at `strength`; as is for None."""
    if strength is None or "snapref" not in image:
        return image
    return {**image, "snapref": {**image["snapref"], "strength": strength}}


def candidate_step(image: dict, cont: dict | None, source: int | None, seed: int, t2i: str = PIPELINE["anima"]) -> tuple[str, dict]:
    """The step one candidate renders by: t2i from the prompt (`t2i`: the renderer's pipeline), or
    for a continuation (phase 14, Anima only) i2i from `source` (the source panel's image, or its
    crop) at the continuation's strength, at the source's size, which is the panel's render size."""
    if cont is None:
        return t2i, {**image, "seed": seed}
    i2i = {k: v for k, v in image.items() if k not in T2I_ONLY}
    return "i2i.anima", {**i2i, "source": source, "strength": cont["strength"], "seed": seed}


def start_render(store: Store, submit: Callable[[str, dict], Job], ep: Episode, revision: int, request_id: str,
                 panel_id: str, count: int | None = None, resume: bool = False, scorer_missing: str | None = None,
                 keep: int | None = None, draw: Callable[[dict], int] | None = None) -> dict:
    """Queue comic.render for one panel: `count` candidates (None: the episode's setting) from a
    new base seed, or with `resume` the panel's interrupted group, only its missing candidates
    rendered, or with `keep` (phase 14, from keep) the current group with that candidate kept,
    nothing rendered, only its face detail. More than one needs the scorer (`scorer_missing`:
    scoring.missing, why it cannot score; Invalid before anything is queued) unless nothing is to
    be scored. A panel that continues from another renders by i2i from that panel's image (source;
    Invalid when it cannot), cropped first when the sizes differ. Phase 16: the pose (poses.plan)
    is drawn at the render size by `draw` (poses.draw) and sent as a control with the panel's picked
    maps, to t2i and a continuation's i2i alike; a pinned pose gone or changed, or more controls than
    a render takes, is Invalid before anything is drawn or queued. A resumed or kept group keeps the
    controls its candidates were drawn with. `submit` is the queue's
    (pydantic.ValidationError for a request a step refuses, a removed LoRA among them). The request
    is resolved here, once, from the episode's sheet copies, and sent with no `characters`. Submit
    and the stage write happen with no await between them, so the run and its planned steps are
    stored before the worker can start the job. MOSS 3: on MOSS the candidates are t2i.moss with the
    picture_lead's first reference, and the snapshot records the picture and what the panel skips
    (`skipped`: ANIMA_ONLY's stages that would have run on Anima, each with its reason)."""
    st = state(ep)
    if request_id in st["requests"]:
        run = st["runs"][st["requests"][request_id]]
        return {"run_id": run["id"], "job_id": run["job_id"], "revision": ep.revision}
    if ep.revision != revision:
        raise Conflict(f"the episode changed since revision {revision}; reload it")
    ps, sc, es = pages(ep), script(ep), settings(ep)
    if paged(es):  # MOSS 4: the panel's whole page, at once
        return start_page_render(store, submit, ep, revision, request_id, panel_id)
    p = panel(ps, panel_id)
    if p is None:
        raise Invalid(f"no panel {panel_id} in this episode")
    r, fin = resolved(p, sc, es, ps)
    link = source(ps, st, sc, es, p)
    run_id, h = str(uuid.uuid4()), input_hash(p, sc, es, ps)
    # An expansion expands the prompt without its render hint, which the job appends after it.
    prompt = fin.locked if es.expand else fin.positive
    image = {**RENDER, "prompt": prompt, "loras": r.loras, "ratios": [_ratio(p)], "cfg_end": es.cfg_end}
    if moss(es):  # t2i.moss adds CharRef's prefix once when there is a picture
        image = {**MOSS_RENDER, "prompt": prompt, "ratios": [_ratio(p)]}
    expand = {**es.expand.model_dump(), "idea": _idea(p, r)} if es.expand else None
    prev = None
    if resume or keep is not None:
        if keep is not None:  # keep checked the run and the candidate
            prev = _current_run(st, panel_id)
            group = group_of(prev).model_copy(update={"timing": {}})
            if group.selected_index != keep:
                group.selected_index, group.selected_by = keep, "manual"
                group.selections.append(Selection(index=keep, by="manual", at=now().isoformat()))
        else:
            found = resumable(st, panel_id, h)
            if found is None:
                raise Invalid("this panel has no interrupted candidates to resume, or it changed since they were made; render it")
            prev, group = found
            group = group.model_copy(update={"score_error": None, "timing": {}})
        if prev["snapshot"].get("expanded"):  # the candidates it rendered share one expansion: so do the rest
            image["prompt"], expand = prev["snapshot"]["prompt"], None
    else:
        n = count or es.candidates
        base = secrets.randbelow(2**32)
        group = PanelCandidates(count=n, base_seed=base, items=[PanelCandidate(index=i, seed=s) for i, s in enumerate(seeds(base, n))])
    if group.count > 1 and scorer_missing and keep is None:
        raise Invalid(scorer_missing)
    skipped, shown = [], None  # MOSS: what it skips (ANIMA_ONLY) and its Picture 1
    if moss(es):
        lead = picture_lead(p, sc, ps)
        drew = (prev or {}).get("snapshot", {}).get("picture")  # carried candidates keep the picture they were drawn from
        ref = drew["artifact_id"] if drew and drew["lead"] == lead else picture(store, lead)
        if ref is not None:
            image["reference"] = ref
        shown = {"lead": lead, "artifact_id": ref}
        skipped = _skips(store, p, r, es)
        pose, controls = None, []
    elif prev is not None:
        pose, controls = prev["snapshot"].get("pose"), prev["snapshot"].get("controls", [])
    else:
        pose = poses.plan(store, p, render_size(p))
        if pose["status"] == "error":
            raise Invalid(f"panel {p.order + 1}: {pose['reason']}")
        if why := poses.overflow(pose, p):
            raise Invalid(f"panel {p.order + 1}: {why}")
        if pose["status"] == "applied":
            pose["control_artifact_id"] = draw(pose)
        controls = poses.controls(pose, p)
        pose = {k: v for k, v in pose.items() if k != "keypoints"}
    image.pop("controls", None)
    if controls:  # none: the request is as it was before poses
        image["controls"] = controls
    shown_refs = []  # plan 24: an Anima panel's staged leads and their references; a continuation keeps its source's people
    if not moss(es) and link is None:
        shown_refs = prev["snapshot"].get("pictures", []) if prev is not None else pictures(store, p, sc, ps)
        if images := snapref_images(shown_refs):
            image["snapref"] = {"images": images}
    cont = None
    if link is not None:
        t, src = link
        art = store.get(Artifact, src)
        if art is None:
            raise Invalid(f"the image #{src} this panel continues from is gone: render the panel it continues from again")
        size = render_size(p)
        # The crop is placed by its step (comic.crop runs the face detector); record_crop adds the box.
        focus = p.continuation_focus and list(p.continuation_focus)
        crop = None if (art.width, art.height) == size else {"size": list(size), "focus": focus}
        cont = {"panel_id": str(t.id), "source": src, "crop": crop, "crop_artifact_id": None, "strength": p.continuation_strength}
        held = (prev or {}).get("snapshot", {}).get("continuation")
        if crop and held and held["source"] == src and held["crop"] and held["crop_artifact_id"] is not None \
                and {k: held["crop"].get(k) for k in crop} == crop:  # the crop the carried candidates were drawn from
            cont["crop"], cont["crop_artifact_id"] = held["crop"], held["crop_artifact_id"]
    todo = group.missing() if keep is None else []
    job = submit("comic.render", {
        "episode_id": ep.id, "panel_id": panel_id, "run_id": run_id, "input_hash": h,
        "image": {**image, "seed": group.base_seed}, "expand": expand, "colour_mode": fin.mode, "hint": fin.hint or None,
        "count": group.count, "candidates": [_to_render(c) for c in todo],
        "continuation": cont, "detail": _detail(p, r, fin.mode, es), "keep": keep, "renderer": es.renderer,
        "identity": None if moss(es) else [s.tags for s in r.leads],
    })  # fmt: skip
    sent = json.loads(job.request_json)
    concrete = sent["image"]  # as t2i stores it, with its defaults
    drawn = cont and (cont["source"] if not cont["crop"] else cont["crop_artifact_id"])  # None: the crop is still to make
    steps = []
    parent = drawn or concrete.get("reference")  # i2i's source, or MOSS's Picture 1
    for c in todo:
        name, request = candidate_step(strengthened(concrete, c.strength), cont, drawn, c.seed, PIPELINE[es.renderer])
        steps.append({"target": panel_id, "pipeline": name, "request_hash": _hash(request), "seed": c.seed,
                      "parents": [parent] if parent else [], "outputs": None, "candidate": c.index})  # fmt: skip
    snap = _snapshot(r, fin, concrete, expand, p, group, sent["detail"], cont, pose)
    if moss(es):
        snap = {k: v for k, v in snap.items() if k != "hash"} | {"renderer": "moss", "picture": shown, "skipped": skipped}
        snap["hash"] = _hash(snap)
    elif shown_refs:
        snap = {k: v for k, v in snap.items() if k != "hash"} | {"pictures": shown_refs}
        snap["hash"] = _hash(snap)
    if prev is not None and expand is None and es.expand:  # the carried expansion, as the run it resumes recorded it
        snap = {k: v for k, v in snap.items() if k != "hash"} | {k: prev["snapshot"][k] for k in ("expand", "expanded", "mono")}
        snap["hash"] = _hash(snap)
    st["runs"][run_id] = {
        "id": run_id, "stage": "render", "targets": [panel_id], "request_id": request_id, "input_hash": h,
        "job_id": job.id, "status": "running", "outputs": [], "error": None, "steps": steps, "attention": None,
        "snapshot": snap, "resumed_from": prev and prev["id"],
        "keep": keep, "detail_hash": detail_hash(es), "phase": "rendering" if keep is None else "detailing",
        "checks_identity": bool(sent["identity"]),  # plan 24: its candidates are checked before any is chosen
    }  # fmt: skip
    put_group(st["runs"][run_id], group)  # a carried group keeps its identity checks and retry
    st["requests"][request_id] = run_id
    st["panels"][panel_id] = {**st["panels"].get(panel_id, {}), "run_id": run_id}
    ep = _write(store, ep, revision, stage_state_json=json.dumps(st))
    return {"run_id": run_id, "job_id": job.id, "revision": ep.revision}


def _skips(store: Store, p: Panel, r: prompts.Resolved, es: EpisodeSettings) -> list[dict]:
    """What a MOSS panel skips that would have run on Anima, each with its reason (ANIMA_ONLY)."""
    posed = poses.plan(store, p, render_size(p))["status"] in ("applied", "error") or bool(p.controls)
    would = {"loras": bool(r.loras), "pose": posed, "continuation": p.continues_from is not None,
             "detail": es.detail_faces, "unify": es.unify.enabled and p.scene_id is not None}
    return [{"stage": k, "reason": ANIMA_ONLY[k]} for k, on in would.items() if on]


# --- MOSS 4: a page at once -----------------------------------------------------------------------


def start_page_render(store: Store, submit: Callable[[str, dict], Job], ep: Episode, revision: int, request_id: str,
                      panel_id: str) -> dict:
    """Queue comic.page_render for the page holding `panel_id` (module docstring, MOSS 4): the page
    run, and a render run of one candidate for each of its panels, stored with the job. Invalid while
    a panel of the page renders. Returns the named panel's run."""
    st = state(ep)
    ps, sc, es = pages(ep), script(ep), settings(ep)
    p = panel(ps, panel_id)
    if p is None:
        raise Invalid(f"no panel {panel_id} in this episode")
    page = page_with(ps, p)
    for q in page.panels:
        if (run := _current_run(st, str(q.id))) is not None and run["status"] == "running":
            raise Invalid(f"page {page.index + 1}, panel {q.order + 1} is rendering: the page is drawn at once, so wait for it")
    lay = page_layout(page, sc, es, ps)
    # Every panel resolves before the job is queued: one that cannot (Invalid) leaves no page render behind.
    prepared = {}
    for q in page.in_order():
        r, fin = resolved(q, sc, es, ps)
        matched = es.colour_match and q.scene_id is not None and prompts.colour_mode(q, es) == "colour"
        prepared[str(q.id)] = r, fin, _skips(store, q, r, es) + ([{"stage": "colour", "reason": PAGE_SKIPS["colour"]}] if matched else [])
    lead = page_lead(page, sc, ps)
    ref = picture(store, lead)
    seed = secrets.randbelow(2**32)
    t = lay.t
    image = {**page_image(lay), "seed": seed, **({"reference": ref} if ref is not None else {})}
    cuts = {str(q.id): list(t.cut(pagelayout.frame_box(q))) for q in page.in_order()}
    runs = {pid: str(uuid.uuid4()) for pid in cuts}
    page_run = str(uuid.uuid4())
    upscale = {"scale": t.scaled[1] / t.height, "max_resolution": UPSCALE_MAX, "seed": seed}
    job = submit(PAGE_STEPS[0], {"episode_id": ep.id, "run_id": page_run, "image": image, "cuts": cuts, "frames": page_frames(page, t),
                                 "scaled": list(t.scaled), "upscale": upscale})  # fmt: skip
    concrete = json.loads(job.request_json)["image"]
    h = page_input_hash(page, sc, es, ps)
    shown = {"lead": lead, "artifact_id": ref}
    for q in page.in_order():
        pid = str(q.id)
        r, fin, skipped = prepared[pid]
        group = PanelCandidates(count=1, base_seed=seed, items=[PanelCandidate(index=0, seed=seed)])
        snap = {k: v for k, v in _snapshot(r, fin, concrete, None, q, group, None, None, None).items() if k != "hash"}
        x0, y0, x1, y1 = cuts[pid]
        snap["geometry"] |= {"render_size": [x1 - x0, y1 - y0], "clamped": False}
        snap |= {"renderer": "moss_page", "page_run": page_run, "picture": shown, "skipped": skipped}
        snap["hash"] = _hash(snap)
        # A cut is saved with no seed, so recovery matches none: a page cut short is rendered again.
        steps = [{"target": pid, "pipeline": "comic.page_cut", "request_hash": _hash({"page_run": page_run, "panel": pid}),
                  "seed": seed, "parents": [], "outputs": None, "candidate": 0}]  # fmt: skip
        st["runs"][runs[pid]] = {
            "id": runs[pid], "stage": "render", "targets": [pid], "request_id": f"{request_id}:{pid}", "input_hash": h,
            "job_id": job.id, "status": "running", "outputs": [], "error": None, "steps": steps, "attention": None,
            "snapshot": snap, "resumed_from": None, "keep": None,
            "detail_hash": detail_hash(es), "phase": "rendering",
        }  # fmt: skip
        put_group(st["runs"][runs[pid]], group)
        st["panels"][pid] = {**st["panels"].get(pid, {}), "run_id": runs[pid]}
    st["runs"][page_run] = {
        "id": page_run, "stage": "page", "targets": list(cuts), "request_id": request_id, "input_hash": h, "job_id": job.id,
        "status": "running", "outputs": [], "error": None, "attention": None, "steps": [], "page_id": str(page.id),
        "panel_runs": runs, "canvas": [t.width, t.height], "prompt": lay.prompt,
        "picture": shown, "raw": None, "upscale": None, "notice": None, "timing": {},
    }  # fmt: skip
    st["requests"][request_id] = runs[panel_id]
    st.setdefault("page_runs", {})[str(page.id)] = page_run
    ep = _write(store, ep, revision, stage_state_json=json.dumps(st))
    return {"run_id": runs[panel_id], "job_id": job.id, "revision": ep.revision}


def _page_running(store: Store, episode_id: str, run_id: str):
    """The episode, its state, the page run, the pages, script and settings, the run's page and that
    page's layout as it is now; None once the run is not running or a cancel was asked."""
    if (found := _running(store, episode_id, run_id)) is None or found[2].get("cancel_requested"):
        return None
    ep, st, run = found
    ps, sc, es = pages(ep), script(ep), settings(ep)
    page = next((x for x in ps if str(x.id) == run["page_id"]), None)
    if page is None:
        return None
    return ep, st, run, ps, sc, es, page, page_layout(page, sc, es, ps)


def page_rendered(store: Store, episode_id: str, run_id: str, cuts: dict[str, int], made: dict) -> None:
    """A page render's end: each panel's cut joins its run as the one candidate, selected, and the run
    settles (_settle: the panel shows it while it still hashes as queued). When every panel settled
    current, each sound takes its layout place, locked: the model drew it there.
    `made`: what the job made (raw, upscaled, notice, timing), recorded on the page run."""
    if (got := _page_running(store, episode_id, run_id)) is None:
        return
    ep, st, run, ps, sc, es, page, lay = got
    run.update(status="done", outputs=list(cuts.values()), raw=made.get("raw"), upscale=made.get("upscaled"),
               notice=made.get("notice"), timing=made.get("timing", {}))  # fmt: skip
    settled = []
    for pid, rid in run["panel_runs"].items():
        pr = st["runs"].get(rid)
        if pr is None or pr["status"] != "running" or pid not in cuts:
            continue
        group = group_of(pr)
        item = group.items[0]
        item.raw_artifact_id, item.status, item.seconds = cuts[pid], "rendered", run["timing"].get("total")
        _select(group)
        group.timing = run["timing"]
        item.detail = Detail(hash=pr["detail_hash"], status="disabled")
        put_group(pr, group)
        pr["steps"][0]["outputs"] = [cuts[pid]]
        _settle(ps, sc, es, st, pr)
        settled.append(pr["status"] == "review")
    if len(settled) == len(page.panels) and all(settled):
        sounds = {s.id: s for s in lay.placed.sfx}
        page.sfx[:] = [sounds[s.id].model_copy(update={"position_locked": True}) if s.id in sounds else s for s in page.sfx]
    _write(store, ep, ep.revision, pages_json=_dump(ps), stage_state_json=json.dumps(st))


def page_failed(store: Store, episode_id: str, run_id: str, error: str) -> None:
    """A page render that raised: its panels' runs fail with it (a retry renders the page again)."""
    if (found := _running(store, episode_id, run_id)) is None:
        return
    ep, st, run = found
    run.update(status="failed", error=error)
    for rid in run["panel_runs"].values():
        if (pr := st["runs"].get(rid)) is not None and pr["status"] == "running":
            group = group_of(pr)
            group.items[0].status, group.items[0].error = "failed", error
            pr.update(status="failed", error=error)
            put_group(pr, group)
    _update(store, ep.id, ep.revision, stage_state_json=json.dumps(st))


def page_estimate(st: dict) -> dict | None:
    """What one page's render has taken in this episode (MOSS 4), as render_estimate does for candidates."""
    times = [r["timing"]["total"] for r in st["runs"].values()
             if r["stage"] == "page" and r["status"] == "done" and r["timing"].get("total")]  # fmt: skip
    recent = times[-ESTIMATE_SAMPLES:]
    return {"low": min(recent), "high": max(recent), "samples": len(recent)} if recent else None


def _item(run: dict, index: int) -> tuple[PanelCandidates, PanelCandidate]:
    group = group_of(run)
    return group, next(c for c in group.items if c.index == index)


def _running(store: Store, episode_id: str, run_id: str) -> tuple[Episode, dict, dict] | None:
    """The episode, its stage state and the run, while the run is still running; else None."""
    ep = store.get(Episode, episode_id)
    if ep is None:
        return None
    st = state(ep)
    run = st["runs"].get(run_id)
    return None if run is None or run["status"] != "running" else (ep, st, run)


def candidate_rendered(store: Store, episode_id: str, run_id: str, index: int, ids: list[int], seconds: float) -> None:
    """A candidate's images, from its job as soon as its step saved them: the first is the raw
    candidate. Only a running run takes it."""
    if (found := _running(store, episode_id, run_id)) is None:
        return
    ep, st, run = found
    group, item = _item(run, index)
    item.raw_artifact_id, item.status, item.error, item.seconds = ids[0], "rendered", None, round(seconds, 2)
    put_group(run, group)
    for step in run["steps"]:
        if step.get("candidate") == index:
            step["outputs"] = ids
    _update(store, ep.id, ep.revision, stage_state_json=json.dumps(st))  # the event loop


def candidate_failed(store: Store, episode_id: str, run_id: str, index: int, error: str) -> None:
    """A candidate whose render raised; the job fails with it and a resume renders it again."""
    if (found := _running(store, episode_id, run_id)) is None:
        return
    ep, st, run = found
    group, item = _item(run, index)
    item.status, item.error = "failed", error
    put_group(run, group)
    _update(store, ep.id, ep.revision, stage_state_json=json.dumps(st))


def record_identity(store: Store, episode_id: str, run_id: str, checked: dict[int, dict], dropped: list[int]) -> None:
    """Plan 24: each candidate's identity check (index -> models.Identity), and those it dropped
    before scoring."""
    if (found := _running(store, episode_id, run_id)) is None:
        return
    ep, st, run = found
    group = group_of(run)
    for c in group.items:
        if c.index in checked:
            c.identity = Identity.model_validate(checked[c.index])
        if c.index in dropped:
            c.status = "dropped"
    put_group(run, group)
    _update(store, ep.id, ep.revision, stage_state_json=json.dumps(st))


def plan_retry(store: Store, episode_id: str, run_id: str, image: dict, cont: dict | None, drawn: int | None,
               pipeline: str, strength: float) -> list[dict]:
    """Plan 24: the identity retry of a panel none of whose candidates agreed: as many more
    candidates as the group has (indices count..2*count-1, below MAX_INDEX), seeds going on from the
    base, each at `strength`; planned as steps first, as start_render plans its own. Returns them to
    render. Once per group: a group that already holds retry candidates (a resumed run, its retry
    carried over and rendered by the resume) gets none."""
    if (found := _running(store, episode_id, run_id)) is None:
        return []
    ep, st, run = found
    group = group_of(run)
    if any(c.strength is not None for c in group.items):
        return []
    start = len(group.items)
    new = [PanelCandidate(index=i, seed=s, strength=strength)
           for i, s in list(enumerate(seeds(group.base_seed, start + group.count)))[start:]]  # fmt: skip
    group.items += new
    for c in new:
        name, request = candidate_step(strengthened(image, strength), cont, drawn, c.seed, pipeline)
        run["steps"].append({"target": run["targets"][0], "pipeline": name, "request_hash": _hash(request), "seed": c.seed,
                             "parents": [drawn] if drawn else [], "outputs": None, "candidate": c.index})  # fmt: skip
    put_group(run, group)
    _update(store, ep.id, ep.revision, stage_state_json=json.dumps(st))
    return [_to_render(c) for c in new]


def candidate_files(store: Store, episode_id: str, run_id: str) -> dict[int, str]:
    """Each rendered candidate's image, index -> its path under the data dir, for scoring."""
    if (found := _running(store, episode_id, run_id)) is None:
        return {}
    group = group_of(found[2])
    return {c.index: store.get(Artifact, c.raw_artifact_id).path for c in group.items if c.raw_artifact_id is not None}


def _select(group: PanelCandidates) -> None:
    """The group's automatic choice among the candidates the identity check (plan 24) did not drop:
    the only one left (`single`), or the highest score (the lower index on a tie). None when it
    dropped them all, or nothing was scored: the user keeps one, a dropped one included. Recorded
    in its selections."""
    pool = [c for c in group.items if c.status != "dropped" and c.raw_artifact_id is not None]
    if len(pool) == 1:
        index, by = pool[0].index, "single"
    else:
        scored = [c for c in pool if c.score is not None]
        best = max(scored, key=lambda c: (c.score.value, -c.index), default=None)
        index, by = (best.index, "score") if best else (None, None)
    group.selected_index, group.selected_by = index, by
    if index is not None:
        group.selections.append(Selection(index=index, by=by, at=now().isoformat()))


def image_of(c: PanelCandidate) -> int | None:
    """What a kept candidate puts on its panel: its face detail when one was drawn, else its raw image."""
    return c.detail.artifact_id if c.detail and c.detail.status == "done" else c.raw_artifact_id


def _chosen(run: dict) -> tuple[int | None, int | None, list[int]]:
    """A finished run's image and seed for its panel, and every image it made: the selected
    candidate's (none selected: None), detailed when it was (phase 14), or before phase 13 its last
    step's last output. The detailed images are among those it made, after the raw ones."""
    if run.get("candidates"):
        group = group_of(run)
        made = [c.raw_artifact_id for c in group.items if c.raw_artifact_id is not None]
        made += [c.detail.artifact_id for c in group.items if c.detail and c.detail.artifact_id is not None]
        kept = next((c for c in group.items if c.index == group.selected_index), None)
        return (image_of(kept), kept.seed, made) if kept else (None, None, made)
    last = run["steps"][-1]
    ids = last["outputs"] or []
    return (ids[-1] if ids else None), last["seed"], ids


def _render_size(run: dict) -> tuple[int, int] | None:
    size = (run.get("snapshot") or {}).get("geometry", {}).get("render_size")  # none before phase 10
    return tuple(size) if size else None


def _settle(ps: list[Page], sc: Script, es: EpisodeSettings, st: dict, run: dict) -> None:
    """A run whose images are all made: its chosen image (_chosen) becomes its panel's while it is
    the panel's current run and the panel still hashes as it did when queued; otherwise the run
    keeps its images as late results (`stale`). With no candidate selected the panel keeps the
    image it had, and the run waits in review for the user to keep one."""
    image, seed, made = _chosen(run)
    pid = run["targets"][0]
    p = panel(ps, pid)
    current = (
        p is not None and bool(made) and st["panels"].get(pid, {}).get("run_id") == run["id"]
        and input_hash(p, sc, es, ps) == run["input_hash"]
    )  # fmt: skip
    run.update(status="review" if current else "stale", outputs=made)
    if current and image is not None:
        _show(ps, p, image, seed, _render_size(run))


def select(store: Store, episode_id: str, run_id: str, scores: dict[int, dict] | None = None,
           score_error: str | None = None) -> dict | None:
    """A render's choice, from its recipe once every candidate is rendered: their scores (index ->
    models.Score; none for a single candidate) or why there are none, then the group selects one
    (_select). A keep run (start_render's `keep`) was chosen by the user and is scored no more.
    Returns the kept candidate to detail, {index, raw, seed}, or None: none selected, or the run no
    longer running (a repeated call, one reconcile recovered, a deleted episode)."""
    if (found := _running(store, episode_id, run_id)) is None:
        return None
    ep, st, run = found
    group = group_of(run)
    if run.get("keep") is None:
        for c in group.items:
            if scores and c.index in scores:
                c.score, c.status = Score.model_validate(scores[c.index]), "scored"
        group.score_error = score_error
        _select(group)
    put_group(run, group)
    _update(store, ep.id, ep.revision, stage_state_json=json.dumps(st))  # the event loop
    kept = next((c for c in group.items if c.index == group.selected_index), None)
    return {"index": kept.index, "raw": kept.raw_artifact_id, "seed": kept.seed} if kept else None


def complete(store: Store, episode_id: str, run_id: str, detail: dict | None = None,
             timing: dict[str, float] | None = None) -> None:
    """A render's end, from its recipe once its selection (select) was detailed: `detail`
    ({status done|no_faces, artifact_id, seconds}; None: detail off, or none selected) joins the
    kept candidate with the setting the run was queued with, and the run settles. Only a run still
    running takes it: a repeated completion, or one reconcile already recovered, changes nothing.
    Nothing is written for a deleted episode."""
    if (found := _running(store, episode_id, run_id)) is None:
        return
    ep, st, run = found
    ps = pages(ep)
    group = group_of(run)
    group.timing = timing or {}
    kept = next((c for c in group.items if c.index == group.selected_index), None)
    if kept is not None and "detail_hash" in run:
        kept.detail = Detail(hash=run["detail_hash"], **(detail or {"status": "disabled"}))
    put_group(run, group)
    _settle(ps, script(ep), settings(ep), st, run)
    _write(store, ep, ep.revision, pages_json=_dump(ps), stage_state_json=json.dumps(st))  # the event loop: nothing wrote in between


def _recover(store: Store, ps: list[Page], sc: Script, es: EpisodeSettings, run: dict, job: Job | None, st: dict) -> None:
    """A run whose job ended without completing it: the process died, or the job failed or was
    cancelled after a step had saved. Each planned step is matched against what the job saved
    (its pipeline, seed and parents). A step found exactly is taken, once; a step with nothing
    saved leaves the run failed or cancelled, to be run again; more than one candidate is
    ambiguous and waits for the user. Nothing is ever submitted again from here."""
    if run.get("candidates"):
        return _recover_candidates(store, ps, sc, es, run, job, st)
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
    _settle(ps, sc, es, st, run)
    run["attention"] = f"recovered from job #{job.id}, which ended {job.status}" + (f" ({job.error})" if job.error else "")


def _recover_candidates(store: Store, ps: list[Page], sc: Script, es: EpisodeSettings, run: dict, job: Job | None, st: dict) -> None:
    """_recover for a candidate group: every candidate step with nothing recorded is matched
    against what the job saved (pipeline, seed and parents; each candidate has its own seed), and
    one found exactly joins the group. A single candidate, once rendered and identity-checked when
    the run asked for it, settles; a group of more ends as its job did (a crash: failed), keeping
    what it rendered, to resume: it was never scored.
    More than one match is ambiguous and attaches nothing for that candidate."""
    group = group_of(run)
    saved = store.job_artifacts(job.id) if job is not None else []
    taken = {c.raw_artifact_id for c in group.items}
    ambiguous = []
    for step in run["steps"]:
        if step["outputs"] is not None:
            continue
        found = [
            a.id for a in saved
            if a.id not in taken and a.pipeline == step["pipeline"] and a.seed == step["seed"]
            and json.loads(a.parent_ids)[: len(step["parents"])] == step["parents"]
        ]  # fmt: skip
        if len(found) == 1:
            step["outputs"] = found
            item = next(c for c in group.items if c.index == step["candidate"])
            item.raw_artifact_id, item.status, item.error = found[0], "rendered", None
            taken.add(found[0])
        elif found:
            ambiguous.append((step["candidate"], found))
    put_group(run, group)
    how = f"job #{job.id}, which ended {job.status}" + (f" ({job.error})" if job.error else "") if job is not None else "a job that is gone"
    # A single rendered candidate, or a keep run (its choice made at submit): settled without the
    # face detail it may not have finished, which the panel then offers to run again. Not one whose
    # identity check (plan 24) has not run on every rendered candidate: it ends as a group does, and
    # its resume checks them before choosing.
    unchecked = run.get("checks_identity") and any(c.identity is None for c in group.items if c.raw_artifact_id is not None)
    if run.get("keep") is not None or (group.count == 1 and not group.missing() and not unchecked):
        if run.get("keep") is None:
            _select(group)
        put_group(run, group)
        _settle(ps, sc, es, st, run)
        run["attention"] = f"recovered from {how}"
        return
    ended = job.status if job is not None and job.status != "done" else "failed"
    run.update(status="failed" if ambiguous else ended,
               error=(job.error or ended) if job is not None else "the job is gone",
               outputs=[c.raw_artifact_id for c in group.items if c.raw_artifact_id is not None])  # fmt: skip
    if ambiguous:
        run["attention"] = "; ".join(
            f"job #{job.id} saved {len(ids)} images that could each be candidate {i + 1} (#{', #'.join(map(str, ids))}); none was attached"
            for i, ids in ambiguous
        ) + ". Resume renders it again, or import the one to keep"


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
    sc = script(ep)
    for run, job in ended:
        if run["stage"] == "render":
            _recover(store, ps, sc, settings(ep), run, job, st)
        # A script job saves nothing to match: it completed, or it ended without its result. A colour
        # or unify job recorded each image as it saved it; the panels it did not reach stay to run again.
        # ponytail: an image saved just before a crash is not adopted; the panel is matched or passed again.
        else:
            cancelled = job is not None and job.status == "cancelled"
            run.update(status="cancelled" if cancelled else "failed",
                       error=None if cancelled else (job.error or job.status) if job is not None else "the job is gone")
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


def accept(store: Store, ep: Episode, revision: int, stage: str, run_id: str | None, input_hash_: str,
           replace: list[str] = (), layouts_: list[dict] = ()) -> Episode:
    """Accept a run's output for its panel. Only the panel's current run, in review, whose inputs
    still hash as the client and the server both read them; a failed or cancelled run never is.
    Accepting an accepted run again changes nothing. A script stage accepts the document itself,
    as the client read it (`input_hash_`: its beats_hash or split_hash), generated or written by
    hand; the split's `replace` names the edited pages it may remove (_accept_split). The layout
    stage accepts the answers `layouts_` names ({page_id, question_hash}; accept_layouts)."""
    if stage == "layout":
        return accept_layouts(store, ep, revision, list(layouts_))
    if stage in DOCS:
        return _accept_script(store, ep, revision, stage, input_hash_, list(replace))
    st, ps = state(ep), pages(ep)
    run = st["runs"].get(run_id or "")
    if run is None or run["stage"] != stage:
        raise Invalid(f"no {stage} run {run_id} in this episode")
    pid = run["targets"][0]
    p = panel(ps, pid)
    if p is None:
        raise Invalid(f"the panel run {run_id} rendered was deleted")
    if st["panels"].get(pid, {}).get("run_id") != run_id:
        raise Conflict("a newer run replaced this one; reload it")
    if input_hash_ != run["input_hash"] or input_hash(p, script(ep), settings(ep), ps) != run["input_hash"]:
        raise Conflict("the panel changed since this image was made; render it again")
    if run["status"] == "accepted":
        return ep
    if run["status"] != "review":
        raise Invalid(f"a {run['status']} run cannot be accepted")
    image = _chosen(run)[0]
    if image is None:
        raise Invalid("no candidate could be scored: keep one first")
    if detail_stale(run, settings(ep)):
        raise Invalid("the kept image's face detail is not the episode's setting now: detail it again, then accept")
    if source_stale(ps, st, settings(ep), p):
        raise Invalid("the panel this continues from is to be detailed again, which gives it a new image: "
                      "detail it, render this panel again, then accept")  # fmt: skip
    if ep.revision != revision:
        raise Conflict(f"the episode changed since revision {revision}; reload it")
    run["status"] = "accepted"
    st["panels"][pid]["accepted"] = {"run_id": run_id, "image_id": image, "revision": revision + 1}
    return _write(store, ep, revision, stage_state_json=json.dumps(st))


def detail_stale(run: dict, es: EpisodeSettings) -> bool:
    """Whether the kept candidate's face detail is not what the episode's setting makes now: made
    at another setting, or never made while detail is on (a run from before phase 14). A running
    render or detail run is not stale: its detail is still to come. Nor is an image with no face:
    it is used as rendered at any setting (turning detail on again finds none, off uses it raw)."""
    if not run.get("candidates") or run["status"] == "running":
        return False
    group = group_of(run)
    kept = next((c for c in group.items if c.index == group.selected_index), None)
    if kept is None or (kept.detail is not None and kept.detail.status == "no_faces"):
        return False
    return detailing(es) if kept.detail is None else kept.detail.hash != detail_hash(es)


def keep(store: Store, submit: Callable[[str, dict], Job], ep: Episode, revision: int, panel_id: str, index: int) -> Episode:
    """The user's choice among the panel's current candidates, recorded as a manual selection. The
    run must have finished (review or accepted) and the panel still hash as it did. With face detail
    on, a candidate not detailed at the current setting is detailed first: a new run carries the
    group over (start_render's `keep`) and the panel takes the image when it ends. Otherwise its
    image (detailed, or raw) is the panel's at once, and keeping another one than an accepted run's
    sends it back to review. What was made from the old choice goes stale with the image (exports,
    and the panels continuing from this one). Every candidate stays an episode asset. Keeping the
    kept one again changes nothing, unless its detail is stale: that details it again."""
    st, ps, sc, es = state(ep), pages(ep), script(ep), settings(ep)
    p = panel(ps, panel_id)
    if p is None:
        raise Invalid(f"no panel {panel_id} in this episode")
    run = _current_run(st, panel_id)
    if run is None or not run.get("candidates"):
        raise Invalid("this panel has no candidates to keep from")
    if run["status"] not in ("review", "accepted"):
        raise Invalid(f"the render is {run['status']}: resume it or render again before keeping a candidate")
    if input_hash(p, sc, es, ps) != run["input_hash"]:
        raise Conflict("the panel changed since these candidates were made; render it again")
    group = group_of(run)
    item = next((c for c in group.items if c.index == index), None)
    if item is None or item.raw_artifact_id is None:
        raise Invalid(f"candidate {index + 1} has no image")
    current = item.detail is not None and item.detail.hash == detail_hash(es)
    if group.selected_index == index and current and p.image_id == image_of(item):
        return ep
    if ep.revision != revision:
        raise Conflict(f"the episode changed since revision {revision}; reload it")
    if detailing(es) and not current:
        start_render(store, submit, ep, revision, str(uuid.uuid4()), panel_id, keep=index)
        return store.get(Episode, ep.id)
    if not current:  # detail is off
        item.detail = Detail(status="disabled", hash=detail_hash(es))
    if group.selected_index != index:
        group.selected_index, group.selected_by = index, "manual"
        group.selections.append(Selection(index=index, by="manual", at=now().isoformat()))
    put_group(run, group)
    if run["status"] == "accepted":
        run["status"] = "review"
    _show(ps, p, image_of(item), item.seed, _render_size(run))
    return _write(store, ep, revision, pages_json=_dump(ps), stage_state_json=json.dumps(st))


def set_image(store: Store, ep: Episode, revision: int, panel_id: str, artifact_id: int) -> Episode:
    """An imported image as the panel's. Only an asset of this episode may be used."""
    art = next((a for a in store.episode_artifacts(ep.id) if a.id == artifact_id), None)
    if art is None:
        raise Invalid(f"image #{artifact_id} does not belong to this episode")
    ps = pages(ep)
    p = panel(ps, panel_id)
    if p is None:
        raise Invalid(f"no panel {panel_id} in this episode")
    _show(ps, p, artifact_id, None, (art.width, art.height))
    st = state(ep)
    st["panels"].pop(panel_id, None)  # no render owns it now
    return _write(store, ep, revision, pages_json=_dump(ps), stage_state_json=json.dumps(st))


# --- scene colour matching (phase 17)

COLOUR_STEP = "comic.colour_match"


def scene_panels(ps: list[Page], scene_id: uuid.UUID) -> list[Panel]:
    """The scene's panels in reading order."""
    return [p for page in ps for p in page.in_order() if p.scene_id == scene_id]


def matchable(p: Panel, es: EpisodeSettings) -> bool:
    """Whether p's art is colour-matched in its scene: it has art and a scene, is drawn in colour
    and the user did not exclude it."""
    return (p.image_id is not None and p.scene_id is not None and prompts.colour_mode(p, es) == "colour"
            and p.id not in es.colour_of(p.scene_id).excluded and not paged(es))  # fmt: skip


def accepted_now(ps: list[Page], st: dict, sc: Script, es: EpisodeSettings, p: Panel) -> bool:
    """Whether p shows the image of an accepted render that is still current."""
    run, acc = _current_run(st, str(p.id)), st["panels"].get(str(p.id), {}).get("accepted")
    return (run is not None and run["status"] == "accepted" and acc is not None and acc["image_id"] == p.image_id
            and input_hash(p, sc, es, ps) == run["input_hash"] and not source_stale(ps, st, es, p))  # fmt: skip


def colour_reference(ps: list[Page], st: dict, sc: Script, es: EpisodeSettings, scene_id: uuid.UUID) -> tuple[Panel | None, str | None, str | None]:
    """The panel a scene's panels are matched to, how it was chosen (`user`, `accepted`: the first
    accepted panel in reading order, `only`: the scene's one matchable panel) and why there is none."""
    members, col = scene_panels(ps, scene_id), es.colour_of(scene_id)
    at = {q.id: _where(pos) for pos, q in _positions(ps).values()}
    if col.reference_panel_id is not None:
        p = next((q for q in members if q.id == col.reference_panel_id), None)
        if p is None:
            return None, "user", "the reference you picked is no longer in this scene: pick another, or Auto"
        if p.image_id is None:
            return None, "user", f"the reference, {at[p.id]}, has no image: render it, or pick another"
        return p, "user", None
    can = [q for q in members if matchable(q, es)]
    if len(can) == 1:
        return can[0], "only", None
    p = next((q for q in can if accepted_now(ps, st, sc, es, q)), None)
    if p is None:
        return None, "accepted", "no panel of this scene is accepted yet: accept one, or pick the reference"
    return p, "accepted", None


def colour_plan(p: Panel, ref: Panel | None, es: EpisodeSettings, st: dict) -> dict | None:
    """What a colour match of p does now, with its hash (a stored result is current while it
    carries the same one): None for a panel with no art or no scene. `status` None: it needs the
    reference, which cannot be chosen. Only what the result depends on is in it, so a new reference
    or strength stales the matched panels, not the ones left as rendered. Both arts are art_id's:
    a mirror stales the match."""
    if p.image_id is None or p.scene_id is None:
        return None
    col = es.colour_of(p.scene_id)
    plan: dict = {"v": colour.VERSION, "scene_id": str(p.scene_id), "source_id": art_id(p, st)}
    if prompts.colour_mode(p, es) == "monochrome":
        plan["status"] = "skipped_mono"
    elif p.id in col.excluded:
        plan["status"] = "excluded"
    elif paged(es):  # MOSS 4: left as rendered (PAGE_SKIPS)
        plan |= {"status": "identity", "page": True}
    elif ref is not None and ref.id == p.id:
        plan |= {"status": "identity", "reference_panel_id": str(p.id)}
    elif col.strength == 0:  # needs no reference: nothing moves
        plan |= {"status": "identity", "strength": 0.0}
    elif ref is None:
        plan["status"] = None
    else:
        plan |= {"status": "done", "reference_panel_id": str(ref.id), "reference_id": art_id(ref, st), "strength": col.strength}
    return {**plan, "hash": _hash(plan)}


def colour_view(ps: list[Page], st: dict, sc: Script, es: EpisodeSettings) -> tuple[dict, dict]:
    """Per scene: its reference (the panel, its image, how chosen, or why none), strength and latest
    colour run. Per panel with art in a scene: its stored result, whether that is `current`,
    what a run would do now (`planned`), whether the page needs a current match (`required`:
    colour matching on and the panel matched, not left as rendered) and the image the page shows
    (`shown_id`: the match while it is current, else the panel's own art). A stale match is never
    shown. `far`: a current match whose gap passes colour.GAP, judged here rather than stored, so a
    new threshold applies to matches already made."""
    scenes, panels_ = {}, {}
    held = st.get("colour", {})
    for s in sc.scenes:
        ref, how, why = colour_reference(ps, st, sc, es, s.id)
        entry = held.get(str(s.id), {})
        run = st["runs"].get(entry.get("run_id") or "")
        plans = {}
        for p in scene_panels(ps, s.id):
            if (plan := colour_plan(p, ref, es, st)) is None:
                continue
            plans[str(p.id)] = plan
            rec = entry.get("panels", {}).get(str(p.id))
            current = rec is not None and rec["hash"] == plan["hash"]
            panels_[str(p.id)] = {
                "result": rec, "current": current, "planned": plan["status"],
                "required": es.colour_match and plan["status"] in ("done", None),
                "shown_id": rec["matched_id"] if current and es.colour_match and rec["status"] == "done" else plan["source_id"],
                "far": current and rec["status"] == "done" and (rec.get("transform") or {}).get("gap", 0) > colour.GAP,
            }  # fmt: skip
        scenes[str(s.id)] = {
            "reference_panel_id": ref and str(ref.id), "reference_artifact_id": ref and art_id(ref, st), "reference_by": how,
            "error": why if any(pl["status"] is None for pl in plans.values()) else None,
            "strength": es.colour_of(s.id).strength,
            "run": run and {"id": run["id"], "job_id": run["job_id"], "status": run["status"], "error": run["error"],
                            "cancelling": run["status"] == "running" and run.get("cancel_requested", False)},
        }  # fmt: skip
    return scenes, panels_


def showing(page: Page, panels_: dict, st: dict, es: EpisodeSettings | None = None) -> Page:
    """The page as it is drawn: each panel's art as `panels_` shows it (post_view's passes: a
    current pass, else a current match, in place of the art it was made from), else its art_id."""
    # MOSS 4: a sound in a panel whose image is a page render's cut is in its art already, so it is not
    # lettered again (read before the art below replaces image_id with a mirror or a pass made from it).
    drawn = {p.id for p in page.panels if page_drawn(st, p)}
    shown = page.model_copy(deep=True)
    for p in shown.panels:
        p.image_id = v["shown_id"] if (v := panels_.get(str(p.id))) is not None else art_id(p, st)
    if drawn:
        shown.sfx = [s for s in shown.sfx if (h := bubbles.home(shown, s)) is None or h.id not in drawn]
    sync_balloon_art(shown, settings_=es)
    return shown


def page_drawn(st: dict, p: Panel) -> bool:
    """Whether the image p holds is a page render's cut (MOSS 4), whatever its latest run: a page
    render queued, failed or cancelled over an Anima image leaves that image, and its sounds, vector."""
    return p.image_id is not None and any(r["stage"] == "page" and p.image_id in r["outputs"] for r in st["runs"].values())


def colour_unfinished(page: Page, panels_: dict, sc: Script) -> str | None:
    """Why the page cannot be exported for its colour match, or None: a matched panel whose match
    is missing or stale (it is never exported as if current)."""
    number = {s.id: i + 1 for i, s in enumerate(sc.scenes)}
    for p in page.in_order():
        v = panels_.get(str(p.id))
        if v and v["required"] and not v["current"]:
            what = "is stale" if v["result"] else "was never run"
            return (f"page {page.index + 1}, panel {p.order + 1}: its scene colour match {what}; run Colour match for "
                    f"scene {number.get(p.scene_id, '?')}, exclude the panel, or turn colour matching off")  # fmt: skip
    return None


def start_colour(store: Store, submit: Callable[[str, dict], Job], ep: Episode, revision: int, request_id: str,
                 scene_ids: list[str]) -> dict:
    """Queue comic.colour for the named scenes: each matched panel whose stored match is not current
    gets a comic.colour_match step from its own art (never an earlier match) toward the reference's
    art. Panels left as rendered (the reference itself, strength 0, monochrome, excluded) are
    recorded here, with no pixels; when no panel needs a step, no job is queued at all (`job_id`
    None). Invalid when colour matching is off, a scene is unknown or already matching, or its
    reference cannot be chosen. Submit and the stage write happen with no await between them."""
    st = state(ep)
    if request_id in st["requests"]:
        run = st["runs"][st["requests"][request_id]]
        return {"run_id": run["id"], "job_id": run["job_id"], "revision": ep.revision}
    if ep.revision != revision:
        raise Conflict(f"the episode changed since revision {revision}; reload it")
    ps, sc, es = pages(ep), script(ep), settings(ep)
    if not es.colour_match:
        raise Invalid("colour matching is off for this episode: turn it on under Renders")
    number = {str(s.id): i + 1 for i, s in enumerate(sc.scenes)}
    held = st.setdefault("colour", {})
    run_id, items, plans, kept = str(uuid.uuid4()), [], {}, {}
    for sid in dict.fromkeys(scene_ids):
        if sid not in number:
            raise Invalid(f"no scene {sid} in this episode")
        running = st["runs"].get(held.get(sid, {}).get("run_id") or "")
        if running is not None and running["status"] == "running":
            raise Invalid(f"scene {number[sid]} is being colour-matched; cancel that run first")
        ref, _, why = colour_reference(ps, st, sc, es, uuid.UUID(sid))
        entry = kept[sid] = dict(held.get(sid, {}).get("panels", {}))
        for p in scene_panels(ps, uuid.UUID(sid)):
            plan = colour_plan(p, ref, es, st)
            if plan is None or entry.get(str(p.id), {}).get("hash") == plan["hash"]:
                continue  # no art, or already current: nothing to redo
            if plan["status"] is None:
                raise Invalid(f"scene {number[sid]}: {why}")
            plans[str(p.id)] = plan
            if plan["status"] == "done":
                items.append({"panel_id": str(p.id), "source": plan["source_id"], "reference": plan["reference_id"], "strength": plan["strength"]})
            else:
                entry[str(p.id)] = _colour_record(plan, run_id)
    job = submit("comic.colour", {"episode_id": ep.id, "run_id": run_id, "items": items}) if items else None
    st["runs"][run_id] = {
        "id": run_id, "stage": "colour", "targets": list(dict.fromkeys(scene_ids)), "request_id": request_id,
        "input_hash": _hash(plans), "job_id": job and job.id, "status": "running" if job else "review", "outputs": [],
        "error": None, "attention": None, "plans": plans,
        "steps": [{"target": i["panel_id"], "pipeline": COLOUR_STEP, "request_hash": _hash({k: i[k] for k in ("source", "reference", "strength")}),
                   "seed": None, "parents": [i["source"], i["reference"]], "outputs": None} for i in items],
    }  # fmt: skip
    st["requests"][request_id] = run_id
    for sid, entry in kept.items():
        held[sid] = {"run_id": run_id, "panels": entry}
    ep = _write(store, ep, revision, stage_state_json=json.dumps(st))
    return {"run_id": run_id, "job_id": job and job.id, "revision": ep.revision}


def _colour_record(plan: dict, run_id: str, matched: Artifact | None = None) -> dict:
    """The stored result (models.PanelColour) of carrying out `plan`; `matched`: the step's image."""
    transform = json.loads(matched.request_json)["transform"] if matched is not None else None
    ref = plan.get("reference_panel_id")
    return PanelColour(
        status=plan["status"], source_id=plan["source_id"], reference_id=plan.get("reference_id"),
        reference_panel_id=ref and uuid.UUID(ref), matched_id=matched and matched.id, strength=plan.get("strength"),
        transform=transform, hash=plan["hash"], run_id=run_id,
    ).model_dump(mode="json")  # fmt: skip


def colour_matched(store: Store, episode_id: str, run_id: str, panel_id: str, matched_id: int) -> None:
    """A panel's match, from its job as soon as its step saved it: stored on its scene while this
    run is still the scene's current colour run (a newer run's results are never overwritten; the
    image stays an episode asset either way), and only while the panel's plan is still the one the
    run was given: settings saved while it worked (another strength, reference or exclusion) make
    the result obsolete on arrival, and the record it would replace may be current again later."""
    if (found := _running(store, episode_id, run_id)) is None:
        return
    ep, st, run = found
    plan = run["plans"][panel_id]
    for step in run["steps"]:
        if step["target"] == panel_id:
            step["outputs"] = [matched_id]
    run["outputs"].append(matched_id)
    entry = st.get("colour", {}).get(plan["scene_id"])
    ps, sc, es = pages(ep), script(ep), settings(ep)
    p = next((q for page in ps for q in page.panels if str(q.id) == panel_id), None)
    now = p and p.scene_id and colour_plan(p, colour_reference(ps, st, sc, es, p.scene_id)[0], es, st)
    if entry is not None and entry["run_id"] == run_id and now and now["hash"] == plan["hash"]:
        entry["panels"][panel_id] = _colour_record(plan, run_id, store.get(Artifact, matched_id))
    _update(store, ep.id, ep.revision, stage_state_json=json.dumps(st))  # the event loop


def finish_colour(store: Store, episode_id: str, run_id: str) -> None:
    """A colour run whose every step was recorded."""
    if (found := _running(store, episode_id, run_id)) is None:
        return
    ep, st, run = found
    run["status"] = "review"
    _update(store, ep.id, ep.revision, stage_state_json=json.dumps(st))


# --- the unifying pass (phase 18)

UNIFY_STEP = "i2i.anima"
UNIFY_VERSION = 1  # of the plan: a change here stales every pass


def unify_seed(p: Panel) -> int:
    """The panel's post seed: the same on every run of the pass, apart from its render seeds."""
    return int(_hash({"unify": str(p.id)})[:8], 16)


def unify_plan(ps: list[Page], st: dict, sc: Script, es: EpisodeSettings, p: Panel, tint: dict | None) -> dict | None:
    """What the unifying pass of p sends now, with its hash (a stored pass is current while it
    carries the same one): None for a panel with no art or no scene. The source is what the page
    shows before the pass (`tint`: colour_view's entry), so a current colour match, else the kept
    art; never an earlier pass. The prompt is the render's, resolved from the saved panel and its
    scene's lighting and time tags and finalised for its colour mode (no expansion), with the same
    LoRAs; the render's controls only with `retain_pose`; the panel's own post seed. `error`: why
    it cannot run (its colour match is not current, or its prompt cannot be sent)."""
    if p.image_id is None or p.scene_id is None or tint is None:
        return None
    if tint["required"] and not tint["current"]:
        return {"error": "its scene colour match is not current: match the scene's colours first", "hash": None}
    try:
        r, fin = resolved(p, sc, es, ps)
    except Invalid as e:
        return {"error": e.args[0], "hash": None}
    u = es.unify
    made = next((run for run in st["runs"].values() if run["stage"] == "render" and p.image_id in run["outputs"]), None)
    # A mirrored art (phase 19.5) is no longer the render's pose: its controls would pull it back.
    controls = (made.get("snapshot") or {}).get("controls", []) if u.retain_pose and made and art_id(p, st) == p.image_id else []
    request = {
        "prompt": prompts.finalise(r.prompt, fin.mode, "unify").positive, "loras": r.loras, "source": tint["shown_id"],
        "strength": u.strength, "steps": u.steps, "seed": unify_seed(p), "batch": 1, **({"controls": controls} if controls else {}),
    }  # fmt: skip
    plan = {"v": UNIFY_VERSION, "model": ANIMA, "request": request}
    return {**plan, "error": None, "hash": _hash(plan)}


def unify_view(ps: list[Page], st: dict, sc: Script, es: EpisodeSettings, tints: dict) -> dict:
    """Per panel with art in a scene: its stored pass, whether that is `current`, what a run would
    draw from now (`source_id`) or why it cannot (`error`), whether the page needs a current pass
    (`required`: the pass on and the panel not set to its original), `active` (the user's choice)
    and the image the page shows (`shown_id`: the pass while current and required, else what the
    page shows before it). A stale pass is never shown."""
    held, out = st.get("unify", {}), {}
    for page in ps:
        for p in page.in_order():
            if (plan := unify_plan(ps, st, sc, es, p, tints.get(str(p.id)))) is None:
                continue
            rec = held.get(str(p.id), {}).get("result")
            current = rec is not None and rec["hash"] == plan["hash"]
            original = p.id in es.unify.original
            required = unifying(es) and not original
            out[str(p.id)] = {
                "result": rec, "current": current, "required": required, "active": "original" if original else "unified",
                "source_id": plan["request"]["source"] if plan["error"] is None else None, "error": plan["error"],
                "shown_id": rec["unified_id"] if current and required else tints[str(p.id)]["shown_id"],
            }  # fmt: skip
    return out


def post_view(ps: list[Page], st: dict, sc: Script, es: EpisodeSettings) -> tuple[dict, dict, dict, dict]:
    """The post stages as the page draws them: colour_view's scenes and panels, unify_view's panels,
    then upscale_view's (phase 21), whose `shown_id` is what the page shows (showing, shown_ids)."""
    scenes, tints = colour_view(ps, st, sc, es)
    passes = unify_view(ps, st, sc, es, tints)
    return scenes, tints, passes, upscale_view(ps, st, es, tints, passes)


def unify_unfinished(page: Page, passes: dict) -> str | None:
    """Why the page cannot be exported for its unifying pass, or None: a panel that needs a pass
    whose pass is missing or stale."""
    for p in page.in_order():
        v = passes.get(str(p.id))
        if v and v["required"] and not v["current"]:
            what = v["error"] or ("its unifying pass is stale" if v["result"] else "its unifying pass was never run")
            return (f"page {page.index + 1}, panel {p.order + 1}: {what}; run Unify, use the panel's original, "
                    f"or turn the unifying pass off")  # fmt: skip
    return None


def unify_estimate(st: dict) -> dict | None:
    """What one panel's pass has taken in this episode (render_estimate's rule, apart from renders)."""
    times = [s for r in st["runs"].values() if r["stage"] == "unify" for s in r.get("seconds", {}).values()]
    recent = times[-ESTIMATE_SAMPLES:]
    return {"low": min(recent), "high": max(recent), "samples": len(recent)} if recent else None


def start_unify(store: Store, submit: Callable[[str, dict], Job], ep: Episode, revision: int, request_id: str,
                panel_ids: list[str]) -> dict:
    """Queue comic.unify for the named panels whose pass is not current, in reading order: an
    i2i.anima step each (unify_plan), checked at submit against the pipeline, its source and LoRAs,
    before anything runs. Invalid when the pass is off or running, a panel is unknown, rendering,
    has no art or scene, cannot be passed (its error) or nothing named needs a pass. Submit and the
    stage write happen with no await between them."""
    st = state(ep)
    if request_id in st["requests"]:
        run = st["runs"][st["requests"][request_id]]
        return {"run_id": run["id"], "job_id": run["job_id"], "revision": ep.revision}
    if ep.revision != revision:
        raise Conflict(f"the episode changed since revision {revision}; reload it")
    ps, sc, es = pages(ep), script(ep), settings(ep)
    if moss(es):
        raise Invalid(f"this episode renders with MOSS: {ANIMA_ONLY['unify']}")
    if not es.unify.enabled:
        raise Invalid("the unifying pass is off for this episode: turn it on under Renders")
    if (running := st["runs"].get(st.get("unify_run") or "")) is not None and running["status"] == "running":
        raise Invalid("the unifying pass is running; cancel it first")
    tints, held, at = colour_view(ps, st, sc, es)[1], st.setdefault("unify", {}), _positions(ps)
    items, plans = [], {}
    for pid in sorted(dict.fromkeys(panel_ids), key=lambda i: at[i][0] if i in at else (-1, -1)):
        if pid not in at:
            raise Invalid(f"no panel {pid} in this episode")
        pos, p = at[pid]
        if (run := _current_run(st, pid)) is not None and run["status"] == "running":
            raise Invalid(f"{_where(pos)} is rendering: unify it once its image is made")
        plan = unify_plan(ps, st, sc, es, p, tints.get(pid))
        if plan is None:
            raise Invalid(f"{_where(pos)} has no image or no scene: the pass unifies a scene's rendered panels")
        if plan["error"]:
            raise Invalid(f"{_where(pos)}: {plan['error']}")
        if (held.get(pid, {}).get("result") or {}).get("hash") == plan["hash"]:
            continue
        plans[pid] = plan
        items.append({"panel_id": pid, "request": plan["request"]})
    if not items:
        raise Invalid("every panel named is unified as it is now: nothing to run")
    run_id = str(uuid.uuid4())
    job = submit("comic.unify", {"episode_id": ep.id, "run_id": run_id, "items": items})
    sent = {it["panel_id"]: it["request"] for it in json.loads(job.request_json)["items"]}  # as i2i stores them
    st["runs"][run_id] = {
        "id": run_id, "stage": "unify", "targets": list(plans), "request_id": request_id, "input_hash": _hash(plans),
        "job_id": job.id, "status": "running", "outputs": [], "error": None, "attention": None, "plans": plans,
        "seconds": {}, "at": None,
        "steps": [{"target": pid, "pipeline": UNIFY_STEP, "request_hash": _hash(sent[pid]), "seed": sent[pid]["seed"],
                   "parents": [sent[pid]["source"]], "outputs": None} for pid in plans],
    }  # fmt: skip
    st["requests"][request_id] = run_id
    st["unify_run"] = run_id
    for pid in plans:
        held[pid] = {**held.get(pid, {}), "run_id": run_id}
    ep = _write(store, ep, revision, stage_state_json=json.dumps(st))
    return {"run_id": run_id, "job_id": job.id, "revision": ep.revision}


def unify_at(store: Store, episode_id: str, run_id: str, panel_id: str) -> None:
    """The panel a running pass is redrawing now (the editor's progress line)."""
    if (found := _running(store, episode_id, run_id)) is None:
        return
    ep, st, run = found
    run["at"] = panel_id
    _update(store, ep.id, ep.revision, stage_state_json=json.dumps(st))


def unified(store: Store, episode_id: str, run_id: str, panel_id: str, ids: list[int], seconds: float) -> None:
    """A panel's pass, from its job as soon as its step saved it: stored while this run is the
    panel's latest pass and its plan is still the one the run was given (colour_matched's rule);
    otherwise the image stays an episode asset only. A cancel after it keeps it: a rerun passes only
    the panels still missing."""
    if (found := _running(store, episode_id, run_id)) is None:
        return
    ep, st, run = found
    plan, step = run["plans"][panel_id], next(s for s in run["steps"] if s["target"] == panel_id)
    step["outputs"] = ids
    run["outputs"] += ids
    run["seconds"][panel_id] = round(seconds, 2)
    ps, sc, es = pages(ep), script(ep), settings(ep)
    p, entry = panel(ps, panel_id), st.get("unify", {}).get(panel_id)
    now = p and unify_plan(ps, st, sc, es, p, colour_view(ps, st, sc, es)[1].get(panel_id))
    if (art := store.get(Artifact, ids[0])) is not None:  # upscale_source_size: i2i may resize its source
        st.setdefault("sizes", {})[str(art.id)] = [art.width, art.height]
    if entry is not None and entry["run_id"] == run_id and now and now["hash"] == plan["hash"]:
        entry["result"] = PanelUnify(
            status="done", pre_unify_id=plan["request"]["source"], unified_id=ids[0], seed=step["seed"],
            request_hash=step["request_hash"], hash=plan["hash"], run_id=run_id, seconds=round(seconds, 2),
        ).model_dump(mode="json")  # fmt: skip
    _update(store, ep.id, ep.revision, stage_state_json=json.dumps(st))  # the event loop


def finish_unify(store: Store, episode_id: str, run_id: str) -> None:
    """A pass whose every step was recorded."""
    if (found := _running(store, episode_id, run_id)) is None:
        return
    ep, st, run = found
    run.update(status="review", at=None)
    _update(store, ep.id, ep.revision, stage_state_json=json.dumps(st))


def _unify_run_view(st: dict) -> dict | None:
    """The episode's latest pass: its state, how many of its panels are done and which one it is on."""
    run = st["runs"].get(st.get("unify_run") or "")
    if run is None:
        return None
    return {
        "id": run["id"], "job_id": run["job_id"], "status": run["status"], "error": run["error"],
        "cancelling": run["status"] == "running" and run.get("cancel_requested", False),
        "targets": run["targets"], "done": sum(s["outputs"] is not None for s in run["steps"]),
        "at": run.get("at") if run["status"] == "running" else None,
        "at_source": run["plans"][run["at"]]["request"]["source"] if run["status"] == "running" and run.get("at") else None,
        "settings": {k: run["plans"][run["targets"][0]]["request"][k] for k in ("strength", "steps")} if run["targets"] else None,
    }  # fmt: skip


# --- per-panel upscaling (phase 21)

UPSCALE_STEP = "upscale.seedvr2"
UPSCALE_VERSION = 1  # of the plan: a change here stales every upscale
UPSCALE_MAX = 2400  # px, an upscale's long side at most: the page is 2400 tall
UPSCALE_SCALE = (1.5, 4.0)  # what upscale.seedvr2 takes


def upscale_seed(p: Panel) -> int:
    """The panel's SeedVR2 seed: the same on every run."""
    return int(_hash({"upscale": str(p.id)})[:8], 16)


def upscale_target(p: Panel, size: tuple[int, int]) -> dict:
    """What an upscale of an image of `size` (px) in p's frame needs: the scale the frame draws it
    at (render.placement's, cover or contain), so the source pixels the frame shows cover their page
    pixels; within that `need`, a request `scale` of 1.5–4 and its long side capped at UPSCALE_MAX
    (the target), and the part of the need the cap leaves out (`shortfall`). `sufficient` when the
    source covers the frame already, or the cap leaves nothing to gain."""
    _, _, w, h = p.bounds
    iw, ih = size
    need = (max if p.crop.mode == "cover" else min)(w * render.W / iw, h * render.H / ih)
    scale = max(UPSCALE_SCALE[0], min(UPSCALE_SCALE[1], need))
    k = min(scale, UPSCALE_MAX / max(iw, ih))  # what the source is enlarged by
    sufficient = need <= 1 or k <= 1
    return {
        "need": round(need, 3), "sufficient": sufficient, "scale": None if sufficient else round(scale, 3),
        "target_size": (iw, ih) if sufficient else (round(iw * k), round(ih * k)),
        "shortfall": round(1 - max(k, 1) / need, 3) if need > max(k, 1) else None,
    }  # fmt: skip


def upscale_source_size(p: Panel, st: dict, source: int, before: dict | None) -> tuple[int, int]:
    """The pixels of an upscale's `source`: a unifying pass's own (its Artifact's, which unified
    records: i2i rounds a side to 16 within 256–2048), else the art's (render_size: a colour match
    or a mirror keeps it)."""
    base = tuple(p.render_size or (1024, 1024))  # ponytail: a panel stored without render_size
    if before is None or source != (before["result"] or {}).get("unified_id"):
        return base
    if held := st.get("sizes", {}).get(str(source)):
        return tuple(held)
    return tuple(min(max(round16(s), MIN_PX), MAX_PX) for s in base)  # a pass stored before sizes were: i2i's rule


def upscale_plan(p: Panel, source: int | None, size: tuple[int, int], waits: str | None) -> dict | None:
    """What an upscale of p sends now, with its hash (a stored upscale is current while it carries
    the same one): None for a panel with no art. The source is what the page shows after colour
    and unify (`source`, of `size` px), never an earlier upscale. `waits`: why the source is not
    final yet (a stale match or pass), an error."""
    if p.image_id is None or source is None:
        return None
    target = upscale_target(p, size)
    request = None if target["sufficient"] else {
        "source": source, "scale": target["scale"], "max_resolution": UPSCALE_MAX, "seed": upscale_seed(p)}
    plan = {"v": UPSCALE_VERSION, "model": "seedvr2_ema_3b_fp8_e4m3fn", "request": request}
    return {**target, "request": request, "error": waits, "hash": _hash(plan)}


def upscale_view(ps: list[Page], st: dict, es: EpisodeSettings, tints: dict, passes: dict) -> dict:
    """Per panel with art: models.PanelUpscale as the page stands now, with `enabled` (the episode's
    default or the panel's override), `current` (the stored upscale was made by the plan as it is
    now), `required` (on, not sufficient and not set to its source: an export needs it done and
    current), `waits` (why a run cannot start now: a stale colour match or pass, whatever the stored
    result), `result` (the stored one, current or not) and the image the page shows (`shown_id`:
    the upscale while done, current and active, else its source). A stale or failed upscale is never
    shown: the source stays the page's art."""
    held, out, u = st.get("upscale", {}), {}, es.upscale
    for page in ps:
        for p in page.in_order():
            pid, before, tint = str(p.id), passes.get(str(p.id)), tints.get(str(p.id))
            source = before["shown_id"] if before else art_id(p, st)
            waits = (f"its unifying pass is not current ({before['error'] or 'unify it first'})" if before and before["required"] and not before["current"]
                     else "its scene colour match is not current: match the scene's colours first" if tint and tint["required"] and not tint["current"]
                     else None)  # fmt: skip
            if source is None or (plan := upscale_plan(p, source, upscale_source_size(p, st, source, before), waits)) is None:
                continue
            rec = held.get(pid, {}).get("result")
            current = rec is not None and rec["hash"] == plan["hash"] and rec["source_id"] == source
            on, active = u.on(p.id), "source" if p.id in u.original else "upscaled"
            done = current and rec["status"] == "done"
            status = ("skipped_disabled" if not on else "skipped_sufficient" if plan["sufficient"]
                      else rec["status"] if current else None)  # fmt: skip
            view = PanelUpscale(
                enabled_override=u.panels.get(p.id), source_id=source, target_size=plan["target_size"], scale=plan["scale"],
                max_resolution=UPSCALE_MAX, output_id=rec["output_id"] if done else None,
                output_size=rec.get("output_size") if done else None, shortfall=plan["shortfall"], status=status, active=active,
                error=plan["error"] or (rec.get("error") if current else None), hash=plan["hash"],
                run_id=rec["run_id"] if rec else None, seconds=rec.get("seconds") if done else None,
            ).model_dump(mode="json")  # fmt: skip
            required = on and not plan["sufficient"] and active == "upscaled"
            out[pid] = {**view, "enabled": on, "current": current, "required": required, "waits": waits, "result": rec,
                        "shown_id": rec["output_id"] if required and done else source}  # fmt: skip
    return out


def upscale_unfinished(page: Page, ups: dict) -> str | None:
    """Why the page cannot be exported for its upscales, or None: a panel that needs one whose
    upscale failed, is stale or never ran. Showing the source or turning it off exports the source."""
    for p in page.in_order():
        v = ups.get(str(p.id))
        if v and v["required"] and v["status"] != "done":
            what = (f"its upscale failed ({v['error']})" if v["status"] == "failed"
                    else "its upscale is stale" if v["result"] else "its upscale was never run")  # fmt: skip
            return (f"page {page.index + 1}, panel {p.order + 1}: {what}; run Upscale, show the panel's source, "
                    f"or turn upscaling off for it")  # fmt: skip
    return None


def upscale_estimate(st: dict) -> dict | None:
    """What one panel's upscale has taken in this episode (render_estimate's rule)."""
    times = [s for r in st["runs"].values() if r["stage"] == "upscale" for s in r.get("seconds", {}).values()]
    recent = times[-ESTIMATE_SAMPLES:]
    return {"low": min(recent), "high": max(recent), "samples": len(recent)} if recent else None


def start_upscale(store: Store, submit: Callable[[str, dict], Job], ep: Episode, revision: int, request_id: str,
                  panel_ids: list[str], missing: str | None = None) -> dict:
    """Queue comic.upscale for the named panels whose upscale is on, needed and not done, in
    reading order: an upscale.seedvr2 step each, one at a time. Invalid when SeedVR2's files are
    `missing` (the preflight: nothing is queued, nothing loads), an upscale is running, a panel is
    unknown, rendering, has no art or waits on its colour match or pass, or nothing named needs one.
    Off, sufficient and source-shown panels are skipped, never sent. Submit and the stage write
    happen with no await between them."""
    st = state(ep)
    if request_id in st["requests"]:
        run = st["runs"][st["requests"][request_id]]
        return {"run_id": run["id"], "job_id": run["job_id"], "revision": ep.revision}
    if ep.revision != revision:
        raise Conflict(f"the episode changed since revision {revision}; reload it")
    if missing:
        raise Invalid(f"SeedVR2 cannot run: {missing}. The pages keep showing each panel's source")
    ps, sc, es = pages(ep), script(ep), settings(ep)
    if (running := st["runs"].get(st.get("upscale_run") or "")) is not None and running["status"] == "running":
        raise Invalid("an upscale is running; cancel it first")
    ups, held, at = post_view(ps, st, sc, es)[3], st.setdefault("upscale", {}), _positions(ps)
    items, plans = [], {}
    for pid in sorted(dict.fromkeys(panel_ids), key=lambda i: at[i][0] if i in at else (-1, -1)):
        if pid not in at:
            raise Invalid(f"no panel {pid} in this episode")
        pos, p = at[pid]
        if (run := _current_run(st, pid)) is not None and run["status"] == "running":
            raise Invalid(f"{_where(pos)} is rendering: upscale it once its image is made")
        if (v := ups.get(pid)) is None:
            raise Invalid(f"{_where(pos)} has no image to upscale")
        if not v["required"] or v["status"] == "done":
            continue
        if v["waits"]:  # a stage before it, whatever its own last result: a failure is retried only on a final source
            raise Invalid(f"{_where(pos)}: {v['waits']}")
        plans[pid] = {"hash": v["hash"], "source_id": v["source_id"], "target_size": v["target_size"], "scale": v["scale"],
                      "shortfall": v["shortfall"], "enabled_override": v["enabled_override"]}  # fmt: skip
        items.append({"panel_id": pid, "request": {"source": v["source_id"], "scale": v["scale"], "max_resolution": UPSCALE_MAX,
                                                   "seed": upscale_seed(p)}})  # fmt: skip
    if not items:
        raise Invalid("no panel named needs an upscale now: each is off, sufficient, set to its source or upscaled")
    run_id = str(uuid.uuid4())
    job = submit("comic.upscale", {"episode_id": ep.id, "run_id": run_id, "items": items})
    sent = {it["panel_id"]: it["request"] for it in json.loads(job.request_json)["items"]}  # as upscale.seedvr2 stores them
    st["runs"][run_id] = {
        "id": run_id, "stage": "upscale", "targets": list(plans), "request_id": request_id, "input_hash": _hash(plans),
        "job_id": job.id, "status": "running", "outputs": [], "error": None, "attention": None, "plans": plans,
        "seconds": {}, "at": None,
        "steps": [{"target": pid, "pipeline": UPSCALE_STEP, "request_hash": _hash(sent[pid]), "seed": sent[pid]["seed"],
                   "options": sent[pid], "parents": [sent[pid]["source"]], "outputs": None} for pid in plans],
    }  # fmt: skip
    st["requests"][request_id] = run_id
    st["upscale_run"] = run_id
    for pid in plans:
        held[pid] = {**held.get(pid, {}), "run_id": run_id}
    ep = _write(store, ep, revision, stage_state_json=json.dumps(st))
    return {"run_id": run_id, "job_id": job.id, "revision": ep.revision}


def upscale_at(store: Store, episode_id: str, run_id: str, panel_id: str) -> None:
    """The panel a running upscale is on now (the editor's progress line)."""
    if (found := _running(store, episode_id, run_id)) is None:
        return
    ep, st, run = found
    run["at"] = panel_id
    _update(store, ep.id, ep.revision, stage_state_json=json.dumps(st))


def _upscale_record(store: Store, episode_id: str, run_id: str, panel_id: str, ids: list[int] | None = None, **result) -> None:
    """A panel's upscale outcome, stored while this run is the panel's latest and the panel's plan
    is still the one the run was given (unified's rule); otherwise the image stays an episode asset."""
    if (found := _running(store, episode_id, run_id)) is None:
        return
    ep, st, run = found
    plan = run["plans"][panel_id]
    if ids:
        step = next(s for s in run["steps"] if s["target"] == panel_id)
        step["outputs"] = ids
        run["outputs"] += ids
        run["seconds"][panel_id] = result["seconds"]
    ps, sc, es = pages(ep), script(ep), settings(ep)
    entry, now = st.get("upscale", {}).get(panel_id), post_view(ps, st, sc, es)[3].get(panel_id)
    if entry is not None and entry["run_id"] == run_id and now and now["hash"] == plan["hash"] and now["source_id"] == plan["source_id"]:
        entry["result"] = PanelUpscale(**plan, max_resolution=UPSCALE_MAX, run_id=run_id, **result).model_dump(mode="json")
    _update(store, ep.id, ep.revision, stage_state_json=json.dumps(st))  # the event loop


def upscaled(store: Store, episode_id: str, run_id: str, panel_id: str, ids: list[int], seconds: float) -> None:
    """A panel's upscale, from its job as soon as its step saved it, with the saved Artifact's own
    pixels (never the estimate). A cancel after it keeps it: a rerun upscales only the rest."""
    art = store.get(Artifact, ids[0])
    _upscale_record(store, episode_id, run_id, panel_id, ids, status="done", output_id=ids[0],
                    output_size=(art.width, art.height) if art else None, seconds=round(seconds, 2))  # fmt: skip


def upscale_failed(store: Store, episode_id: str, run_id: str, panel_id: str, error: str) -> None:
    """A panel whose upscale failed (a missing model, the CLI's exit): recorded as failed, so it is
    never reported done; its source stays the page's art."""
    _upscale_record(store, episode_id, run_id, panel_id, status="failed", error=error[-500:])


def finish_upscale(store: Store, episode_id: str, run_id: str) -> None:
    """An upscale run whose every step was recorded."""
    if (found := _running(store, episode_id, run_id)) is None:
        return
    ep, st, run = found
    run.update(status="review", at=None)
    _update(store, ep.id, ep.revision, stage_state_json=json.dumps(st))


def _upscale_run_view(st: dict) -> dict | None:
    """The episode's latest upscale run: its state, how many of its panels are done, where it is."""
    run = st["runs"].get(st.get("upscale_run") or "")
    if run is None:
        return None
    return {
        "id": run["id"], "job_id": run["job_id"], "status": run["status"], "error": run["error"],
        "cancelling": run["status"] == "running" and run.get("cancel_requested", False),
        "targets": run["targets"], "done": sum(s["outputs"] is not None for s in run["steps"]),
        "at": run.get("at") if run["status"] == "running" else None,
    }  # fmt: skip


# --- balloon placement (phase 19)


def balloon_hash(b: Bubble, p: Panel, line: Line, source: int | None, es: EpisodeSettings | None = None) -> str:
    # Recording a detection cache must not invalidate an already protected ROI of the same source.
    mono = (p.colour_mode or (es or EpisodeSettings()).colour_mode) == "monochrome"
    return _hash({"v": 1, "source": source, "size": p.render_size, "frame": p.polygon,
                  "crop": p.crop.model_dump(), "box": b.box.model_dump(), "rotation": b.rotation,
                  "tail": b.tail, "emotion": line.emotion, "protected": [r.model_dump(mode="json") for r in p.protected],
                  "detector": bubbles.DETECT_VERSION,
                  "prompt": bubbles.balloon_prompt(line.emotion, mono)})


def sync_balloon_art(page: Page, settings_: EpisodeSettings | None = None, sources: dict | None = None) -> None:
    owners = {line.id: (p, line) for p in page.panels for line in p.lines}
    for b in page.bubbles:
        if b.generated is None or b.line_id not in owners:
            continue
        p, line = owners[b.line_id]
        source = sources.get(str(p.id)) if sources is not None else p.image_id
        if b.generated.hash != balloon_hash(b, p, line, source, settings_):
            b.generated = None
            continue
        if b.generated.interior_polygon:
            if b.generated.interior_detection is None:
                # Older documents retained the contour and confidence even during a fit fallback.
                b.generated.interior_detection = "manual" if b.generated.detection == "manual" or b.generated.confidence == 1 else "accepted"
            room = bubbles.generated_room(b.generated.interior_polygon)
            if lettering.fit_text(line.text, b.style_overrides.font_id or lettering.EMOTION_FONT[line.emotion], room, *lettering.text_px(p)) is None:
                b.generated.detection = "fallback_vector"
                b.generated.reason = "the line does not fit the stored interior at the minimum font size"
            else:
                b.generated.interior = room
                b.generated.detection = b.generated.interior_detection
                b.generated.reason = None


def start_balloon_art(store: Store, submit: Callable[[str, dict], Job], ep: Episode, revision: int,
                      request_id: str, bubble_ids: list[str]) -> dict:
    st = state(ep)
    if request_id in st["requests"]:
        run = st["runs"][st["requests"][request_id]]
        return {"run_id": run["id"], "job_id": run["job_id"], "revision": ep.revision}
    if ep.revision != revision:
        raise Conflict(f"the episode changed since revision {revision}; reload it")
    if any(r["stage"] == "balloon_art" and r["status"] == "running" for r in st["runs"].values()):
        raise Invalid("balloon artwork is running; cancel it first")
    ps, sc, es = pages(ep), script(ep), settings(ep)
    shown = shown_ids(ps, st, post_view(ps, st, sc, es)[3])
    recs = detections(st, shown)
    owned = {str(b.id): (b, p, line) for page in ps for b in page.bubbles
             for p in page.panels for line in p.lines if line.id == b.line_id}
    items = []
    for bid in dict.fromkeys(bubble_ids):
        if bid not in owned:
            raise Invalid(f"no bubble {bid} in this episode")
        b, p, line = owned[bid]
        source = shown[str(p.id)]
        art = store.get(Artifact, source) if source else None
        if b.mode != "generated" or art is None:
            raise Invalid("balloon artwork needs a Generated bubble and a panel image")
        if any(r["status"] == "running" and str(p.id) in r["targets"] for r in st["runs"].values()):
            raise Invalid("the panel is running another stage; wait for its clean source")
        try:
            geometry = bubbles.balloon_geometry(b, p, (art.width, art.height), recs[str(p.id)])
        except ValueError as e:
            raise Invalid(str(e)) from e
        items.append({"bubble_id": bid, "source": source, "geometry": geometry,
                      "detect": recs[str(p.id)] is None,
                      "seed": int(_hash({"balloon": bid, "request": request_id})[:8], 16), "hash": balloon_hash(b, p, line, source, es),
                      "prompt": bubbles.balloon_prompt(line.emotion, (p.colour_mode or es.colour_mode) == "monochrome")})
    run_id = str(uuid.uuid4())
    job = submit("comic.balloon_art", {"episode_id": ep.id, "run_id": run_id, "items": items})
    st["runs"][run_id] = {"id": run_id, "stage": "balloon_art", "targets": [it["bubble_id"] for it in items],
                           "request_id": request_id, "input_hash": _hash(items), "job_id": job.id, "status": "running",
                           "outputs": [], "error": None, "attention": None, "steps": [], "items": items}
    st["requests"][request_id] = run_id
    ep = _write(store, ep, revision, stage_state_json=json.dumps(st))
    return {"run_id": run_id, "job_id": job.id, "revision": ep.revision}


def balloon_painted(store: Store, episode_id: str, run_id: str, bubble_id: str, result: dict) -> None:
    if (found := _running(store, episode_id, run_id)) is None or found[2].get("cancel_requested"):
        return
    ep, st, run = found
    if run["stage"] != "balloon_art":
        return
    planned = next((it for it in run["items"] if it["bubble_id"] == bubble_id), None)
    if planned is None or (result["source_id"], result["hash"], result["seed"], result["prompt"]) != (
            planned["source"], planned["hash"], planned["seed"], planned["prompt"]):
        return
    if any((art := store.get(Artifact, id)) is None or art.job_id != run["job_id"]
           for id in (result["art_id"], result["mask_id"], result["crop"]["crop_id"], result["crop"]["inpaint_id"])):
        return
    ps, sc, es = pages(ep), script(ep), settings(ep)
    run["outputs"].append(result["art_id"])
    run.setdefault("results", {})[bubble_id] = result
    shown = shown_ids(ps, st, post_view(ps, st, sc, es)[3])
    for page in ps:
        for b in page.bubbles:
            if str(b.id) != bubble_id or b.mode != "generated":
                continue
            p, line = next((p, line) for p in page.panels for line in p.lines if line.id == b.line_id)
            if result["hash"] == balloon_hash(b, p, line, shown[str(p.id)], es):
                b.generated = GeneratedBalloon.model_validate(result)
                b.position_locked = True
                sync_balloon_art(page, es, shown)
    _write(store, ep, ep.revision, pages_json=_dump(ps), stage_state_json=json.dumps(st))


def finish_balloon_art(store: Store, episode_id: str, run_id: str) -> None:
    if (found := _running(store, episode_id, run_id)) is not None and not found[2].get("cancel_requested"):
        ep, st, run = found
        run["status"] = "review"
        _write(store, ep, ep.revision, stage_state_json=json.dumps(st))


def manual_interior(store: Store, ep: Episode, revision: int, bubble_id: str, polygon: list[tuple[float, float]], data_dir: Path) -> Episode:
    if not simple(polygon):
        raise Invalid("the interior polygon intersects itself or is degenerate")
    ps, st, sc, es = pages(ep), state(ep), script(ep), settings(ep)
    shown = shown_ids(ps, st, post_view(ps, st, sc, es)[3])
    for page in ps:
        for b in page.bubbles:
            if str(b.id) != bubble_id:
                continue
            p, line = next((p, line) for p in page.panels for line in p.lines if line.id == b.line_id)
            g = b.generated
            if b.mode != "generated" or g is None or g.hash != balloon_hash(b, p, line, shown[str(p.id)], es):
                raise Invalid("generate current balloon artwork before drawing its interior")
            art = store.get(Artifact, g.source_id)
            geometry = bubbles.balloon_geometry(b, p, (art.width, art.height), detections(st, shown)[str(p.id)])
            ax, ay, sx, sy = geometry["mapping"]
            native = [((x * render.W - ax) / sx, (y * render.H - ay) / sy) for x, y in polygon]
            x0, y0, x1, y1 = g.roi
            if any(not (x0 < x < x1 and y0 < y < y1) for x, y in native):
                raise Invalid("the interior polygon must stay inside the generated ROI")
            mask = np.zeros((art.height, art.width), np.uint8)
            cv2.fillPoly(mask, [np.round(native).astype(np.int32)], 255)
            if any(mask[max(0, math.floor(gy0)):min(art.height, math.ceil(gy1)),
                        max(0, math.floor(gx0)):min(art.width, math.ceil(gx1))].any()
                   for gx0, gy0, gx1, gy1 in (*geometry["protected"], *g.protected)):
                raise Invalid("the interior polygon collides with a protected region")
            frame = np.zeros_like(mask)
            cv2.fillPoly(frame, [np.round(geometry["frame"]).astype(np.int32)], 255)
            if not frame[mask > 0].all():
                raise Invalid("the interior polygon must stay inside the panel frame")
            saved_mask = artifact_bytes(store, data_dir, page)(g.mask_id)
            if saved_mask is None:
                raise Invalid("the generated artwork mask is missing; retry the artwork")
            with Image.open(io.BytesIO(saved_mask)) as im:
                if im.size != (art.width, art.height) or not np.asarray(im.convert("L"))[mask > 0].all():
                    raise Invalid("the interior polygon must stay inside the generated artwork mask")
            room = bubbles.generated_room(polygon)
            if lettering.fit_text(line.text, b.style_overrides.font_id or lettering.EMOTION_FONT[line.emotion], room, *lettering.text_px(p)) is None:
                raise Invalid("the line does not fit this interior at the minimum font size")
            g.interior_polygon, g.interior, g.detection, g.reason, g.confidence = polygon, room, "manual", None, 1
            g.interior_detection = "manual"
            return _write(store, ep, revision, pages_json=_dump(ps))
    raise Invalid(f"no bubble {bubble_id}")

DETECT_STEP = "comic.detect"


def shown_ids(ps: list[Page], st: dict, passes: dict) -> dict[str, int | None]:
    """Each panel's image as the page draws it (post_view's passes), its art (art_id) when it has no pass."""
    return {str(p.id): passes[str(p.id)]["shown_id"] if str(p.id) in passes else art_id(p, st) for page in ps for p in page.panels}


def detections(st: dict, shown: dict[str, int | None]) -> dict[str, dict | None]:
    """Each panel's detection of the image the page shows for it; None when it has none of that one."""
    held = st.get("occupancy", {})
    return {
        pid: rec if (rec := held.get(pid)) and image is not None and rec["image_id"] == image and rec["v"] == bubbles.DETECT_VERSION else None
        for pid, image in shown.items()
    }  # fmt: skip


def placement_hash(page: Page, shown: dict, recs: dict, checks: dict) -> str:
    """`checks`: staging_view's; each panel's staging check is a placement input (phase 19.5)."""
    stagings = {pid: {k: c[k] for k in ("status", "staging", "order")} for pid, c in checks.items() if c["status"] != "not_staged"}
    return _hash(bubbles.inputs(page, shown, recs, stagings))


def staging_view(ps: list[Page], sc: Script, es: EpisodeSettings, recs: dict) -> dict:
    """Per panel with art (phase 19.5): its PanelStaging (staging.check of its scene's effective
    staging, on the detection of the image the page shows, so a mirrored panel is checked on its
    mirrored art), `kept` (Keep as drawn, for the image it holds), `attention` (staging_reversed
    unless kept, staging_unverified once detected), `message` (the reason, placed), and, not for the
    API, `ids` (staging.identify's per face) and `proposals` (staging.proposals)."""
    who, out = staging.names(sc), {}
    staged = {s.id: staging.of(s, scene_panels(ps, s.id)) for s in sc.scenes}
    for page in ps:
        for p in page.in_order():
            if p.image_id is None:
                continue
            rec = recs.get(str(p.id))
            ids = staging.identify(p, rec, staging.cast_tags(p, sc), who, prompts.colour_mode(p, es) == "monochrome") if rec else []
            c = staging.check(p, staged.get(p.scene_id, []), rec, ids, who)
            kept = c["status"] == "reversed" and p.staging_kept == p.image_id
            attention = ("staging_reversed" if c["status"] == "reversed" and not kept
                         else "staging_unverified" if c["status"] == "unverified" and rec is not None else None)  # fmt: skip
            out[str(p.id)] = {
                **c, "kept": kept, "attention": attention, "ids": ids,
                "message": c["reason"] and f"Page {page.index + 1}, panel {p.order + 1}: {c['reason']}",
                "proposals": staging.proposals(p, c, rec, ids),
            }  # fmt: skip
    return out


def start_bubbles(store: Store, submit: Callable[[str, dict], Job], ep: Episode, revision: int, request_id: str,
                  page_ids: list[str]) -> dict:
    """Place the named pages' balloons (studio.comic.bubbles). Each panel whose shown image has no
    detection yet gets a comic.detect step of comic.bubbles, and the pages are placed once the job
    has them; when every panel is detected already (a text or anchor edit), they are placed here and
    no job is queued (`job_id` None). Invalid when a page is unknown or placement is running. Submit
    and the stage write happen with no await between them."""
    st = state(ep)
    if request_id in st["requests"]:
        run = st["runs"][st["requests"][request_id]]
        return {"run_id": run["id"], "job_id": run["job_id"], "revision": ep.revision}
    if ep.revision != revision:
        raise Conflict(f"the episode changed since revision {revision}; reload it")
    if (running := st["runs"].get(st.get("bubbles_run") or "")) is not None and running["status"] == "running":
        raise Invalid("balloons are being placed; cancel that run first")
    ps, sc, es = pages(ep), script(ep), settings(ep)
    known = {str(p.id) for p in ps}
    targets = list(dict.fromkeys(page_ids))
    if not targets or (bad := next((i for i in targets if i not in known), None)):
        raise Invalid(f"no page {bad} in this episode" if targets else "name the pages to place")
    shown = shown_ids(ps, st, post_view(ps, st, sc, es)[3])
    recs = detections(st, shown)
    # A panel is detected once per shown image, and again while its faces' tagging had failed.
    items = [{"panel_id": str(p.id), "source": shown[str(p.id)]}
             for page in ps if str(page.id) in targets for p in page.in_order()
             if shown[str(p.id)] is not None and (recs[str(p.id)] is None or recs[str(p.id)].get("tag_failed"))]  # fmt: skip
    run_id = str(uuid.uuid4())
    job = submit("comic.bubbles", {"episode_id": ep.id, "run_id": run_id, "items": items}) if items else None
    st["runs"][run_id] = {
        "id": run_id, "stage": "bubbles", "targets": targets, "request_id": request_id, "input_hash": None,
        "job_id": job and job.id, "status": "running", "outputs": [], "error": None, "attention": None,
        "steps": [{"target": i["panel_id"], "pipeline": DETECT_STEP, "request_hash": _hash({"source": i["source"], "v": bubbles.DETECT_VERSION}),
                   "seed": None, "parents": [i["source"]], "outputs": None} for i in items],
    }  # fmt: skip
    st["requests"][request_id] = run_id
    st["bubbles_run"] = run_id
    values = {"stage_state_json": json.dumps(st)}
    if job is None:
        _place(ps, st, sc, es, st["runs"][run_id])
        values = {"pages_json": _dump(ps), "stage_state_json": json.dumps(st)}
    ep = _write(store, ep, revision, **values)
    return {"run_id": run_id, "job_id": job and job.id, "revision": ep.revision}


def _place(ps: list[Page], st: dict, sc: Script, es: EpisodeSettings, run: dict) -> None:
    """Place the run's pages in `ps` as they are now, store each page's placement and settle the run."""
    shown = shown_ids(ps, st, post_view(ps, st, sc, es)[3])
    recs = detections(st, shown)
    checks = staging_view(ps, sc, es, recs)
    held = st.setdefault("bubbles", {})
    flagged = 0
    for i, page in enumerate(ps):
        if str(page.id) not in run["targets"]:
            continue
        prior = held.get(str(page.id), {}).get("placements", {})
        placed, records = bubbles.place(page, recs, prior, {pid: c["proposals"] for pid, c in checks.items()})
        sync_balloon_art(placed, es, shown)
        ps[i] = placed
        held[str(page.id)] = {"run_id": run["id"], "hash": placement_hash(placed, shown, recs, checks), "placements": records,
                              "v": bubbles.VERSION}  # fmt: skip
        flagged += sum(bool(r["attention"]) for r in records.values())
    # A target page deleted while its panels were detected is left out.
    run["input_hash"] = _hash({str(pg.id): held[str(pg.id)]["hash"] for pg in ps if str(pg.id) in run["targets"]})
    run.update(status="review", attention=f"{flagged} balloon{'s' if flagged != 1 else ''} need a look" if flagged else None)


def detected(store: Store, episode_id: str, run_id: str, panel_id: str, image_id: int, found: dict) -> None:
    """A panel's detection, from its job as soon as its step ran (bubbles.detect): kept for that
    image whichever run asks next; a later detection of the same image replaces it."""
    if (found_ := _running(store, episode_id, run_id)) is None:
        return
    ep, st, run = found_
    for step in run["steps"]:
        if step["target"] == panel_id:
            step["outputs"] = []
    st.setdefault("occupancy", {})[panel_id] = {"image_id": image_id, "v": bubbles.DETECT_VERSION, "run_id": run_id, **found}
    _update(store, ep.id, ep.revision, stage_state_json=json.dumps(st))  # the event loop


def finish_bubbles(store: Store, episode_id: str, run_id: str) -> None:
    """A placement run whose detections are recorded: its pages placed as the document is now,
    unless it was cancelled meanwhile (its job then ends cancelled, and reconcile settles it)."""
    if (found := _running(store, episode_id, run_id)) is None or found[2].get("cancel_requested"):
        return
    ep, st, run = found
    ps = pages(ep)
    _place(ps, st, script(ep), settings(ep), run)
    _write(store, ep, ep.revision, pages_json=_dump(ps), stage_state_json=json.dumps(st))


def bubbles_view(ps: list[Page], st: dict, sc: Script, es: EpisodeSettings, passes: dict) -> tuple[dict, dict, dict]:
    """Per page: its latest placement's run, records (bubble id -> bubbles.place's) and `status`:
    `none` (never placed), `current` (the page still hashes as placed) or `stale`, and `outdated`
    (placed by older rules than bubbles.VERSION: the editor places it again on open). Per panel with
    art: its detection of the image the page shows (None: not detected yet), each face with its
    identifying tags and who it is identified as (phase 19.5), whether it is `uncertain` and why,
    and `people` (the head count it expects). Then staging_view's checks."""
    shown = shown_ids(ps, st, passes)
    recs = detections(st, shown)
    checks = staging_view(ps, sc, es, recs)
    held = st.get("bubbles", {})
    out = {}
    for page in ps:
        entry = held.get(str(page.id))
        status = "none" if entry is None else "current" if entry["hash"] == placement_hash(page, shown, recs, checks) else "stale"
        out[str(page.id)] = {"status": status, "run_id": entry and entry["run_id"], "placements": entry["placements"] if entry else {},
                             "outdated": entry is not None and entry.get("v") != bubbles.VERSION}  # fmt: skip
    occ = {}
    for page in ps:
        for p in page.panels:
            rec, ids = recs[str(p.id)], checks.get(str(p.id), {}).get("ids", [])
            detected = rec and {k: rec[k] for k in ("size", "bodies", "errors")} | {"tag_error": rec.get("tag_error"), "tag_seconds": rec.get("tag_seconds", []),
                "faces": [{**f, "identified": i["identified"] if i else None} for f, i in zip(rec["faces"], ids or [None] * len(rec["faces"]))]}
            occ[str(p.id)] = {
                "image_id": shown[str(p.id)], "detected": detected,
                "uncertain": bubbles.occupancy(p, rec).uncertain, "people": poses.head_count(p),
            }  # fmt: skip
    return out, occ, checks


def _bubbles_run_view(st: dict) -> dict | None:
    run = st["runs"].get(st.get("bubbles_run") or "")
    if run is None:
        return None
    return {
        "id": run["id"], "job_id": run["job_id"], "status": run["status"], "error": run["error"], "attention": run["attention"],
        "cancelling": run["status"] == "running" and run.get("cancel_requested", False), "targets": run["targets"],
        "done": sum(s["outputs"] is not None for s in run["steps"]), "steps": len(run["steps"]),
    }  # fmt: skip


# --- the mirror (phase 19.5)

MIRROR_STEP = "comic.mirror"


def mirror_needs(ep: Episode, revision: int, request_id: str, panel_ids: list[str], on: bool) -> list[tuple[str, int]] | None:
    """The copies a mirror run makes before set_mirror: (panel id, image id) of each named panel to
    mirror whose copy is not of the image it holds. None for a repeated request (set_mirror returns
    its run). Invalid when a panel is unknown, has no image or is rendering."""
    st = state(ep)
    if request_id in st["requests"]:
        return None
    if ep.revision != revision:
        raise Conflict(f"the episode changed since revision {revision}; reload it")
    at, held, need = _positions(pages(ep)), st.get("mirror", {}), []
    for pid in dict.fromkeys(panel_ids):
        if pid not in at:
            raise Invalid(f"no panel {pid} in this episode")
        pos, p = at[pid]
        if p.image_id is None:
            raise Invalid(f"{_where(pos)} has no image to mirror")
        if (run := _current_run(st, pid)) is not None and run["status"] == "running":
            raise Invalid(f"{_where(pos)} is rendering: mirror it once its image is made")
        if on and held.get(pid, {}).get("source_id") != p.image_id:
            need.append((pid, p.image_id))
    return need


def _flip_x(x: float) -> float:
    # ponytail: rounded to 1e-6 so that twice is exactly the identity; a finer point moves by that once
    return round(1 - x, 6)


def _flip(ps: list[Page], p: Panel) -> None:
    """Everything stored as a fraction of p's art, mirrored with it (its own inverse, so off undoes
    on): each anchor's x (its source and confirmation kept: an anchor stays on its person's face),
    each protected rectangle, the crop's focal point and the focus of every panel continuing from p."""
    p.anchors = [a.model_copy(update={"point": (_flip_x(a.point[0]), a.point[1])}) for a in p.anchors]
    p.protected = [r.model_copy(update={"x": max(0.0, _flip_x(r.x + r.w))}) for r in p.protected]
    p.crop = p.crop.model_copy(update={"focal": (_flip_x(p.crop.focal[0]), p.crop.focal[1])})
    for page in ps:
        for q in page.panels:
            if q.continues_from == p.id and q.continuation_focus is not None:
                q.continuation_focus = (_flip_x(q.continuation_focus[0]), q.continuation_focus[1])


def set_mirror(store: Store, ep: Episode, revision: int, request_id: str, panel_ids: list[str], on: bool,
               copies: dict[str, int]) -> dict:
    """Turn the named panels' mirror on or off, recorded as a run (stage `mirror`, no job: the
    copies, `copies` panel id -> copy id of the image it holds, were made by the request, a
    comic.mirror artifact each). A panel whose mirror changes has what is stored as a fraction of
    its art flipped in the same write (_flip). Off shows the art at once and keeps the copy. A
    repeated request returns its run."""
    st = state(ep)
    if request_id in st["requests"]:
        run = st["runs"][st["requests"][request_id]]
        return {"run_id": run["id"], "job_id": None, "revision": ep.revision}
    if ep.revision != revision:
        raise Conflict(f"the episode changed since revision {revision}; reload it")
    ps, held, run_id = pages(ep), st.setdefault("mirror", {}), str(uuid.uuid4())
    targets = list(dict.fromkeys(panel_ids))
    for pid in targets:
        if (p := panel(ps, pid)) is None:
            raise Invalid(f"no panel {pid} in this episode")
        if pid in copies:
            held[pid] = {"copy_id": copies[pid], "source_id": p.image_id, "run_id": run_id}
        if on and held.get(pid, {}).get("source_id") != p.image_id:
            raise Invalid("a panel's image changed while it was mirrored: mirror it again")
        if p.mirror != on:
            p.mirror = on
            _flip(ps, p)
    st["runs"][run_id] = {
        "id": run_id, "stage": "mirror", "targets": targets, "request_id": request_id, "input_hash": None, "job_id": None,
        "status": "done", "outputs": list(copies.values()), "error": None, "attention": None, "mirror": on,
        "steps": [{"target": pid, "pipeline": MIRROR_STEP, "request_hash": _hash({"source": held[pid]["source_id"], "mirror": True}),
                   "seed": None, "parents": [held[pid]["source_id"]], "outputs": [c]} for pid, c in copies.items()],
    }  # fmt: skip
    st["requests"][request_id] = run_id
    ep = _write(store, ep, revision, pages_json=_dump(ps), stage_state_json=json.dumps(st))
    return {"run_id": run_id, "job_id": None, "revision": ep.revision}


# --- the script (phase 5: beats; phase 6: the page split; phase 7: the panel script)

# Each script stage: the Script field its document lives in, and the key its replaced entries
# keep that document under (the name the API returns them by).
DOCS = {"beats": ("beats", "beats"), "pages": ("page_split", "split"), "panels": ("panels", "panels")}
WHAT = {"beats": "beats", "pages": "page split", "panels": "panel script"}
PREV = {"pages": "beats", "panels": "pages"}  # the stage whose accepted document each one is made from


def doc_hash(doc) -> str | None:
    if doc is None:
        return None
    raw = doc.model_dump(mode="json")
    for s in raw.get("scenes", []):  # a scene with no staging hashes as before phase 19.5: accepted scripts stay so
        if not s["staging"]:
            del s["staging"]
    return _hash(raw)


beats_hash = doc_hash


def _doc(sc: Script, stage: str):
    return getattr(sc, DOCS[stage][0])


def _stage(st: dict, stage: str) -> dict:
    return st["script"].get(stage, {})


def _snapshot_of(ep: Episode, sc: Script, stage: str, raw: dict) -> dict | None:
    """What a run of `stage` with input `raw` would be shown now; None when it could not run."""
    if stage == "beats":
        return script_mod.snapshot(sc, script_mod.BeatsInput.model_validate(raw), settings(ep))
    if sc.beats is None:
        return None
    if stage == "pages":
        return script_mod.pages_snapshot(sc, script_mod.PagesInput.model_validate(raw))
    if sc.page_split is None:
        return None
    return script_mod.panels_snapshot(sc, settings(ep))


def leadless(sc: Script) -> bool:
    """Whether the stored beats name no character: nothing after them can keep a person the same."""
    return sc.beats is not None and not any(b.cast_refs for b in sc.beats.beats)


def status(st: dict, sc: Script, stage: str) -> str:
    """`empty`, `review` or `accepted`. The split (the panel script) is accepted only while the
    beats (the split) it was accepted from are still the accepted ones: an edit to them sends it
    back to review, and so everything after it."""
    h, acc = doc_hash(_doc(sc, stage)), _stage(st, stage).get("accepted") or {}
    if h is None:
        return "empty"
    if h != acc.get("hash"):
        return "review"
    if (prev := PREV.get(stage)) and (acc.get(prev) != doc_hash(_doc(sc, prev)) or status(st, sc, prev) != "accepted"):
        return "review"
    return "accepted"


def layout(ps: list[Page], split: PageSplit) -> list[dict]:
    """For each split page, the ids a panel script keeps (script.build_panels): the episode page
    with its id, its panels in reading order with their line ids, and its sounds."""
    by_id = {p.id: p for p in ps}
    return [
        {"panels": [{"id": str(q.id), "lines": [str(x.id) for x in q.lines]} for q in page.in_order()],
         "sfx": [str(x.id) for x in page.sfx]} if (page := by_id.get(sp.id)) else {"panels": [], "sfx": []}
        for sp in split.pages
    ]  # fmt: skip


def start_script(store: Store, submit: Callable[[str, dict], Job], ep: Episode, revision: int,
                 request_id: str, stage: str, raw: dict, local_context: int = Settings.local_context) -> dict:
    """Queue comic.beats, comic.pages or comic.panels. A beats run binds the sheets it names now,
    and its prompt is made from those copies; a split run needs accepted beats, a panel run an
    accepted split and a response budget its provider holds (script.budget; Invalid before
    anything is queued). Submit and the stage write happen with no await between them."""
    st = state(ep)
    if request_id in st["requests"]:
        run = st["runs"][st["requests"][request_id]]
        return {"run_id": run["id"], "job_id": run["job_id"], "revision": ep.revision}
    if ep.revision != revision:
        raise Conflict(f"the episode changed since revision {revision}; reload it")
    running = st["runs"].get(_stage(st, stage).get("run_id") or "")
    if running is not None and running["status"] == "running":
        raise Invalid(f"the {WHAT[stage]} is being generated; cancel that run first")
    sc, extra = script(ep), {}
    if stage == "beats":
        inp = script_mod.BeatsInput.model_validate(raw)
        if why := cast_stage.unfinished(ep):
            raise Invalid(why)
        if (ids := cast_stage.leads(ep)) is not None:
            inp.lead_ids = ids
        if not inp.lead_ids:
            raise Invalid(script_mod.NO_LEAD)
        _hold(store, sc, set(inp.lead_ids), set(inp.location_ids))
    elif stage == "pages":
        inp = script_mod.PagesInput.model_validate(raw)
        if status(st, sc, "beats") != "accepted":
            raise Invalid("accept the beats first: the page split is made from the accepted beats")
        extra = {"page_ids": [str(p.id) for p in pages(ep)]}
    else:
        inp = script_mod.PanelsInput.model_validate(raw)
        if status(st, sc, "pages") != "accepted":
            raise Invalid("accept the page split first: the panel script is written from it")
    if stage != "beats" and leadless(sc):
        raise Invalid(script_mod.NO_LEAD)
    snap = _snapshot_of(ep, sc, stage, inp.model_dump())
    if stage == "panels":
        try:
            spend = script_mod.budget(snap, inp.provider, local_context)
        except ValueError as e:
            raise Invalid(str(e)) from None
        extra = {"layout": layout(pages(ep), sc.page_split), "scene_ids": [str(s.id) for s in sc.scenes],
                 "context": local_context, "budget": spend}  # fmt: skip
    run_id, h = str(uuid.uuid4()), _hash(snap)
    job = submit(f"comic.{stage}", {"episode_id": ep.id, "run_id": run_id, "input_hash": h, "provider": inp.provider,
                                    "model": inp.model, "snapshot": snap, **extra})  # fmt: skip
    st["runs"][run_id] = {
        "id": run_id, "stage": stage, "targets": [stage], "request_id": request_id, "input_hash": h,
        "job_id": job.id, "status": "running", "outputs": [], "error": None, "steps": [], "attention": None,
        "input": inp.model_dump(), "base": doc_hash(_doc(sc, stage)), "result": None, "usage": None,
        "budget": extra.get("budget"),
    }  # fmt: skip
    st["requests"][request_id] = run_id
    st["script"][stage] = {**_stage(st, stage), "run_id": run_id}
    ep = _write(store, ep, revision, script_json=sc.model_dump_json(), stage_state_json=json.dumps(st))
    return {"run_id": run_id, "job_id": job.id, "revision": ep.revision}


def complete_script(store: Store, stage: str, episode_id: str, run_id: str, doc, usage: dict) -> None:
    """A script run's result, from its job (see the module docstring for when it replaces the
    document). Only a run still running takes it; nothing is written for a deleted episode."""
    ep = store.get(Episode, episode_id)
    if ep is None:
        return
    st, sc = state(ep), script(ep)
    run = st["runs"].get(run_id)
    if run is None or run["status"] != "running":
        return
    snap = _snapshot_of(ep, sc, stage, run["input"])
    current = (
        _stage(st, stage).get("run_id") == run_id
        and snap is not None and _hash(snap) == run["input_hash"]
        and doc_hash(_doc(sc, stage)) == run["base"]
    )  # fmt: skip
    run.update(status="review" if current else "stale", result=doc.model_dump(mode="json"), usage=usage)
    if current:
        if (old := _doc(sc, stage)) is not None:
            _keep_replaced(st, stage, old, run_id)
        setattr(sc, DOCS[stage][0], doc)
    _update(store, ep.id, ep.revision, script_json=sc.model_dump_json(), stage_state_json=json.dumps(st))  # the event loop


MAX_REPLACED = 10


def _generated(st: dict, stage: str) -> set[str]:
    """The hashes of every result of the stage's runs."""
    return {_hash(r["result"]) for r in st["runs"].values() if r.get("stage") == stage and r.get("result")}


def _keep_replaced(st: dict, stage: str, doc, run_id: str | None) -> None:
    """Keep a document about to be overwritten (by a generation, `run_id`, or by hand), newest
    first: hand edits, accepted documents and drafts are never lost, whatever runs came between.
    The same document kept twice moves to the front; the oldest past MAX_REPLACED is dropped."""
    entry_of = st["script"].setdefault(stage, {})
    h = doc_hash(doc)
    source = ("accepted" if (entry_of.get("accepted") or {}).get("hash") == h
              else "generated" if h in _generated(st, stage) else "written")  # fmt: skip
    kept = [e for e in entry_of.get("replaced", []) if e["hash"] != h]
    entry = {"hash": h, "source": source, "by_run": run_id, "at": now().isoformat(), DOCS[stage][1]: doc.model_dump(mode="json")}
    entry_of["replaced"] = [entry, *kept][:MAX_REPLACED]


def fail_run(store: Store, episode_id: str, run_id: str, error: str) -> None:
    """A script run that ended without a result, with the reason; what is stored stays."""
    ep = store.get(Episode, episode_id)
    if ep is None:
        return
    st = state(ep)
    run = st["runs"].get(run_id)
    if run is None or run["status"] != "running":
        return
    run.update(status="failed", error=error)
    _update(store, ep.id, ep.revision, stage_state_json=json.dumps(st))


def warn_run(store: Store, episode_id: str, run_id: str, warning: str) -> None:
    """Something the user should know about a script run whatever it ended as (the local model
    still holding the GPU); its status and result are left as they are."""
    ep = store.get(Episode, episode_id)
    if ep is None:
        return
    st = state(ep)
    run = st["runs"].get(run_id)
    if run is None:
        return
    run["warning"] = warning
    _update(store, ep.id, ep.revision, stage_state_json=json.dumps(st))


def _paths(lines: list[str]) -> list[dict]:
    """`path: message` lines (script.check) as a 422's detail, as pydantic reports field errors."""
    out = []
    for line in lines:
        path, _, msg = line.partition(": ")
        out.append({"loc": [int(x) if x.isdigit() else x for x in path.split(".")], "msg": msg, "type": "value_error"})
    return out


def panels_errors(sc: Script, limits: EpisodeSettings, ps: list[Page] | None = None) -> list[str]:
    """Why the stored panel script is not a complete, valid script of the stored split
    (script.check_panels, against the limits as they are now), or []; with the pages, also why it
    cannot be written into them (panels_plan)."""
    if sc.panels is None:
        return []
    if sc.page_split is None:
        return ["panels: there is no page split to follow"]
    errors = script_mod.check_panels(sc.panels, sc.page_split, limits, set(sc.sheets.characters))
    if ps is not None and not errors:
        errors = panels_plan(ps, sc)[2]["problems"]
    return errors


def split_errors(sc: Script) -> list[str]:
    """Why the stored split does not place the stored beats (script.check), or []."""
    if sc.page_split is None:
        return []
    if sc.beats is None:
        return ["pages: there are no beats to place"]
    return script_mod.check(sc.page_split, [b.id for b in sc.beats.beats])


def save_script(store: Store, ep: Episode, revision: int, stage: str, raw: dict | None) -> Episode:
    """A script document as edited by hand (pydantic.ValidationError with the field paths), or
    none. Beats: a lead they name that the episode holds no copy of is copied now (Invalid when it
    does not exist). A split is checked whole against the beats (Invalid with the field paths)."""
    sc, st = script(ep), state(ep)
    old = _doc(sc, stage)
    if stage == "beats":
        sc.beats = None if raw is None else Beats.model_validate(raw)
        _hold(store, sc, {i for b in (sc.beats.beats if sc.beats else ()) for i in b.cast_refs}, set())
    elif stage == "pages":
        sc.page_split = None if raw is None else PageSplit.model_validate(raw)
        if errors := split_errors(sc):
            raise Invalid(_paths(errors))
    else:
        sc.panels = None if raw is None else PanelsScript.model_validate(raw)
        doc = sc.panels.panels if sc.panels else ()
        _hold(store, sc, {int(r[5:]) for p in doc for r in p.cast_refs if r.startswith("lead:")},
              {s.location_id for s in (sc.panels.scenes if sc.panels else ()) if s.location_id is not None})
        if errors := panels_errors(sc, settings(ep)):
            raise Invalid(_paths(errors))
    new = _doc(sc, stage)
    # A generated draft overwritten by hand is kept like one a generation overwrote; the user's
    # own edits are not, so saving them never pushes older documents out.
    if old is not None and doc_hash(old) != doc_hash(new) and doc_hash(old) in _generated(st, stage):
        _keep_replaced(st, stage, old, None)
    return _write(store, ep, revision, script_json=sc.model_dump_json(), stage_state_json=json.dumps(st))


def worked(page: Page) -> bool:
    """Whether the page holds anything the app did not make. A new page (blank_page) has one empty
    line in its first panel, that line's bubble and one sound; an added panel or a scaffold has
    none. So more of any of them than that, the line in another panel, or an element differing
    from the one the app makes (ids and frames aside) is work: art, a prompt, a crop, an emotion
    on an empty line, a moved bubble, an added or restyled sound. Frames alone (their borders and
    bleed too), and deleting what the app made, are not."""
    new = blank_page(0)
    differs = lambda a, b, skip: a.model_dump(exclude=skip) != b.model_dump(exclude=skip)
    empty = Panel(polygon=rect(0, 0, 1, 1))
    lines = [(p.order, line) for p in page.panels for line in p.lines]
    return (
        len(page.bubbles) > 1  # one per line (Page checks it), so this counts the lines too
        or len(page.sfx) > 1
        or any(order != 0 for order, _ in lines)
        or any(differs(p, empty, {"id", "order", "polygon", "border", "bleed_edges", "lines"}) for p in page.panels)
        or any(differs(line, new.panels[0].lines[0], {"id"}) for _, line in lines)
        or any(differs(b, new.bubbles[0], {"id", "line_id"}) for b in page.bubbles)
        or any(differs(s, new.sfx[0], {"id"}) for s in page.sfx)
    )


def split_plan(ps: list[Page], split: PageSplit) -> tuple[list[Page], list[Page], dict]:
    """The pages accepting `split` gives: a page whose id the split keeps stays as it is, moved
    to its place, unless it holds no work and has another panel count than the split asks for;
    that one, and each page the split adds, is a scaffold with the split's panel count. The pages
    the split leaves out are removed. Returns (new pages, removed pages, what changes, 1-based)."""
    by_id = {p.id: p for p in ps}
    new, notes = [], {"added": [], "rebuilt": [], "removed": []}
    for sp in split.pages:
        old = by_id.get(sp.id)
        if old is not None and (worked(old) or len(old.panels) == sp.target_panel_count):
            new.append(old.model_copy(update={"index": sp.index, "side": sp.side}))
        else:
            new.append(scaffold(sp.id, sp.index, sp.target_panel_count))
            notes["added" if old is None else "rebuilt"].append(sp.index + 1)
    kept = {sp.id for sp in split.pages}
    removed = [p for p in ps if p.id not in kept]
    notes["removed"] = [{"page_id": str(p.id), "page": p.index + 1, "edited": worked(p)} for p in removed]
    return new, removed, notes


MAX_REMOVED = 5


def _accept_split(store: Store, ep: Episode, revision: int, st: dict, sc: Script, replace: list[str]) -> Episode:
    """The split's pages made (split_plan). A page holding work is removed only when `replace`
    names it, exactly the ones the client was shown (Conflict otherwise); its document is kept in
    the stage's `removed` list (newest first, up to MAX_REMOVED) to put back."""
    if status(st, sc, "beats") != "accepted":
        raise Invalid("accept the beats first: the page split is checked against the accepted beats")
    if errors := split_errors(sc):
        raise Invalid(_paths(errors))
    new, removed, _ = split_plan(pages(ep), sc.page_split)
    edited = [p for p in removed if worked(p)]
    if sorted(replace) != sorted(str(p.id) for p in edited):
        which = ", ".join(str(p.index + 1) for p in edited) or "none"
        raise Conflict(f"accepting removes the edited pages {which}; review what it replaces and accept again")
    Pages(pages=new)  # the same checks a save gets
    if edited:
        entry = st["script"]["pages"]
        kept = {"id": str(uuid.uuid4()), "at": now().isoformat(), "pages": [p.model_dump(mode="json") for p in edited]}
        entry["removed"] = [kept, *entry.get("removed", [])][:MAX_REMOVED]
    return _write(store, ep, revision, pages_json=_dump(new), stage_state_json=json.dumps(st))


def _accept_script(store: Store, ep: Episode, revision: int, stage: str, hash_: str, replace: list[str]) -> Episode:
    """Accept a script document as the client read it (`hash_`); the next stage may then run from
    it. An edit afterwards leaves it to accept again. Accepting the split also makes its pages."""
    sc, st = script(ep), state(ep)
    h = doc_hash(_doc(sc, stage))
    if h is None:
        raise Invalid(f"there is no {WHAT[stage]} to accept; generate or write it first")
    if hash_ != h:
        raise Conflict(f"the {WHAT[stage]} changed since you read it; reload it")
    if leadless(sc):  # beats naming nobody, and the split and panel script made or written from them
        raise Invalid(script_mod.NO_LEAD)
    if status(st, sc, stage) == "accepted":
        return ep
    if ep.revision != revision:
        raise Conflict(f"the episode changed since revision {revision}; reload it")
    entry = _stage(st, stage)
    basis = {prev: doc_hash(_doc(sc, prev))} if (prev := PREV.get(stage)) else {}
    st["script"][stage] = {**entry, "accepted": {"hash": h, "revision": revision + 1, **basis}}
    run = st["runs"].get(entry.get("run_id") or "")
    if run is not None and run["status"] == "review":
        run["status"] = "accepted"
    if stage == "pages":
        return _accept_split(store, ep, revision, st, sc, replace)
    if stage == "panels":
        return _accept_panels(store, ep, revision, st, sc)
    return _write(store, ep, revision, stage_state_json=json.dumps(st))


def _bubble(p: Panel, k: int, line: Line) -> Bubble:
    """A balloon for a panel's k-th line, as the editor adds one (doc.addLine): at the panel's top
    right, each further one lower. Phase 19 places them properly."""
    x, y, w, h = p.bounds
    bw, bh = min(0.3, w * 0.9), min(0.14, h * 0.5)
    bx, by = max(x, x + w - bw - 0.02), max(y, min(y + 0.02 + k * (bh + 0.01), y + h - bh - 0.01))
    return Bubble(line_id=line.id, box=Box(x=round(bx, 4), y=round(by, 4), w=round(bw, 4), h=round(bh, 4)))


def panels_plan(ps: list[Page], sc: Script, recs: dict[str, dict | None] | None = None) -> tuple[list[Page], Script, dict]:
    """The pages and script accepting the panel script gives. Each script panel is written into
    the page panel with its id: its prompt (the action, composition and visual tags), leads,
    extras, scene, shot, angle, the panel it continues from (phase 14) and lines. A line keeps the balloon that draws its id; a new line
    gets one at the panel's top right; balloons of lines the script dropped go. The sounds of a
    page it writes become the script's (text, size, anchor, turn hint), each keeping the style of
    the sound with its id, and its box when the user placed it (position_locked); the rest are
    placed in their panels around the balloons (bubbles.place_sounds; `recs`: panel id -> its
    detection of the image the page shows).
    Frames, crops, art and the panels the script does not name stay. The script's scenes and
    extras join the episode's by id. Returns (pages, script, {pages: written, 1-based; problems:
    why it cannot be written})."""
    doc, new, sc2 = sc.panels, [p.model_copy(deep=True) for p in ps], sc.model_copy(deep=True)
    at = {p.id: p for p in new}
    written, problems = [], []
    split = {p.id: p.index for p in sc.page_split.pages} if sc.page_split else {}
    for page_id in dict.fromkeys(p.page_id for p in doc.panels):
        mine = sorted((p for p in doc.panels if p.page_id == page_id), key=lambda p: p.order)
        page = at.get(page_id)
        if page is None:
            problems.append(f"panels: page {split.get(page_id, -1) + 1} of the split is not in the episode; accept the page split first")
            continue
        frames = {q.id: q for q in page.panels}
        # The page reads as the script does only when its frames, in reading order, are the script's panels.
        if [q.id for q in page.in_order()] != [p.id for p in mine]:
            problems.append(
                f"panels: page {page.index + 1} has {len(page.panels)} frame{'' if len(page.panels) == 1 else 's'} that do not "
                f"read as its {len(mine)} script panels; add, remove or reorder frames in Pages to match, then generate the "
                f"script again (a panel is written into the frame with its id, in the same reading order)"
            )
            continue
        sounds = {x.id: x for x in page.sfx}
        page.sfx = []
        for sp in mine:
            q = frames[sp.id]
            q.prompt = ", ".join(t for t in (sp.action_tags, sp.composition, sp.visual_tags) if t.strip())
            q.leads = [int(r[5:]) for r in sp.cast_refs if r.startswith("lead:")]
            q.extras = [uuid.UUID(r[6:]) for r in sp.cast_refs if r.startswith("extra:")]
            q.scene_id, q.shot, q.angle, q.continues_from = sp.scene_id, sp.shot, sp.angle, sp.continues_from
            q.lines = [line.model_copy() for line in sp.lines]
            ix, iy, iw, ih = lettering.inscribed(q)  # an unlocked sound starts in its panel; place_sounds moves it
            start = {"x": round((ix + iw / 2) / render.W, 4), "y": round((iy + ih / 2) / render.H, 4)}
            for fx in sp.sfx:
                script_ = {"text": fx.text, "size": fx.size, "anchor": fx.anchor, "rotation_hint": fx.rotation_hint}
                if (old := sounds.get(fx.id)) is not None:
                    page.sfx.append(old.model_copy(update=script_ | ({} if old.position_locked else start)))
                else:
                    page.sfx.append(Sfx(id=fx.id, **script_, **start))
        drawn = {b.line_id for b in page.bubbles}
        lines = {line.id for q in page.panels for line in q.lines}
        page.bubbles = [b for b in page.bubbles if b.line_id in lines]
        page.bubbles += [_bubble(q, k, line) for q in page.in_order() for k, line in enumerate(q.lines) if line.id not in drawn]
        page.sfx = bubbles.place_sounds(page, recs or {}).sfx
        written.append(page.index + 1)
    for mine, theirs in ((sc2.scenes, doc.scenes), (sc2.extras, doc.extras)):
        held = {x.id: i for i, x in enumerate(mine)}
        for x in theirs:
            if x.id in held:
                mine[held[x.id]] = x
            else:
                mine.append(x)
    if len(sc2.scenes) > MAX_SCENES:
        problems.append(f"scenes: the episode would hold {len(sc2.scenes)} scenes, past {MAX_SCENES}: delete unused ones in Pages")
    return new, sc2, {"pages": sorted(written), "problems": problems}


def _accept_panels(store: Store, ep: Episode, revision: int, st: dict, sc: Script) -> Episode:
    """The panel script written into the pages (panels_plan), checked as a save is. Renders whose
    inputs it changes read stale by their input hash; a change to the lines alone leaves them."""
    if status(st, sc, "pages") != "accepted":
        raise Invalid("accept the page split first: the panel script is checked against the accepted split")
    if errors := panels_errors(sc, settings(ep), pages(ep)):
        raise Invalid(_paths(errors))
    ps = pages(ep)
    new, sc2, _ = panels_plan(ps, sc, detections(st, shown_ids(ps, st, post_view(ps, st, sc, settings(ep))[3])))
    try:
        sc2 = Script.model_validate(sc2.model_dump(mode="json"))  # an extra named like another the episode holds
        Pages(pages=new)
    except ValueError as e:
        raise Invalid(str(e)) from None
    if (why := lettering.check(new, settings(ep))) is not None:
        raise Invalid(why)
    bind(store, sc2, new)
    return _write(store, ep, revision, pages_json=_dump(new), script_json=sc2.model_dump_json(), stage_state_json=json.dumps(st))


def restore_pages(store: Store, ep: Episode, revision: int, removed_id: str) -> Episode:
    """Put back pages an accepted split removed, after the last page, as they were. Checked as a
    save is (Invalid past MAX_PAGES or over the limits; an id in use again fails validation)."""
    st, ps = state(ep), pages(ep)
    entry = _stage(st, "pages")
    kept = next((e for e in entry.get("removed", []) if e["id"] == removed_id), None)
    if kept is None:
        raise Invalid(f"no removed pages {removed_id} in this episode")
    back = [Page.model_validate(p) for p in _page_data(kept["pages"], st)]
    if len(ps) + len(back) > MAX_PAGES:
        raise Invalid(f"an episode holds at most {MAX_PAGES} pages; delete {len(ps) + len(back) - MAX_PAGES} first")
    for i, p in enumerate(back, len(ps)):
        p.index, p.side = i, side(i)
    new = Pages.model_validate({"pages": [p.model_dump(mode="json") for p in (*ps, *back)]}).pages
    if (why := lettering.check(new, settings(ep))) is not None:
        raise Invalid(why)
    entry["removed"] = [e for e in entry["removed"] if e["id"] != removed_id]
    return _write(store, ep, revision, pages_json=_dump(new), stage_state_json=json.dumps(st))


# --- the layout Choice (phase 11)


def layout_questions(ep: Episode, page_ids: list[str], lib: layouts.Library) -> dict[str, dict]:
    """Each named page's question (choice.question) from its shortlist, or {error} when there is
    nothing to ask; Invalid for a page the episode does not have. Off the event loop: a shortlist
    ranks the whole library."""
    sc, out = script(ep), {}
    for pid in dict.fromkeys(page_ids):
        page = page_of(ep, pid)
        want, intent = layouts.intent(page, sc), choice.page_intent(page, sc)
        found, _ = layouts.shortlist(lib, want)
        if not found:
            n = want["count"]
            out[pid] = {"error": f"no library layout fits {n} panel{'s' if n > 1 else ''}: nothing to ask; use the generated layout"}
            continue
        try:
            out[pid] = choice.question(intent, found, layouts.fallback(want), choice.input_hash(want, intent, lib.manifest_hash))
        except choice.ChoiceError as e:
            out[pid] = {"error": str(e)}
    return out


def _layout_run(st: dict, page_id: str) -> dict | None:
    return st["runs"].get(st["layouts"].get(page_id, {}).get("run_id") or "")


def start_layout(store: Store, submit: Callable[[str, dict], Job], ep: Episode, revision: int,
                 request_id: str, asked: dict[str, dict], provider: str = choice.PROVIDER) -> dict:
    """Queue comic.layout for the pages `asked` holds (layout_questions), asked of `provider`. A page with nothing to
    ask is recorded failed with the reason; Invalid when no page has a question, or one is already
    being asked. Submit and the stage write happen with no await between them."""
    st = state(ep)
    if request_id in st["requests"]:
        run = st["runs"][st["requests"][request_id]]
        return {"run_id": run["id"], "job_id": run["job_id"], "revision": ep.revision}
    if ep.revision != revision:
        raise Conflict(f"the episode changed since revision {revision}; reload it")
    index = {str(p.id): p.index + 1 for p in pages(ep)}
    busy = [index[pid] for pid in asked if (run := _layout_run(st, pid)) is not None and run["status"] == "running"]
    if busy:
        raise Invalid(f"page {', '.join(map(str, busy))} is being laid out; cancel that run first")
    questions = {pid: q for pid, q in asked.items() if "error" not in q}
    if not questions:
        raise Invalid("; ".join(f"page {index[pid]}: {q['error']}" for pid, q in asked.items()))
    run_id = str(uuid.uuid4())
    job = submit("comic.layout", {"episode_id": ep.id, "run_id": run_id, "questions": questions, "provider": provider})
    st["runs"][run_id] = {
        "id": run_id, "stage": "layout", "provider": provider, "targets": list(asked), "request_id": request_id,
        "input_hash": _hash({pid: q["input_hash"] for pid, q in questions.items()}), "job_id": job.id,
        "status": "running", "outputs": [], "error": None, "steps": [], "attention": None,
        "questions": questions, "results": {pid: q for pid, q in asked.items() if "error" in q},
    }  # fmt: skip
    st["requests"][request_id] = run_id
    for pid in asked:
        st["layouts"][pid] = {**st["layouts"].get(pid, {}), "run_id": run_id}
    ep = _write(store, ep, revision, stage_state_json=json.dumps(st))
    return {"run_id": run_id, "job_id": job.id, "revision": ep.revision}


def complete_layout(store: Store, episode_id: str, run_id: str, page_id: str, result: dict) -> None:
    """One page's answer (or {error}), from the job as it comes; only a running run takes it."""
    ep = store.get(Episode, episode_id)
    if ep is None:
        return
    st = state(ep)
    run = st["runs"].get(run_id)
    if run is None or run["status"] != "running":
        return
    run["results"][page_id] = result
    _update(store, ep.id, ep.revision, stage_state_json=json.dumps(st))  # the event loop


def record_runtime(store: Store, episode_id: str, run_id: str, runtime: dict) -> None:
    """What the Mica helper measured for a layout run (mica.Helper.metrics), whatever its end."""
    ep = store.get(Episode, episode_id)
    if ep is None:
        return
    st = state(ep)
    if (run := st["runs"].get(run_id)) is not None:
        run["runtime"] = runtime
        _update(store, ep.id, ep.revision, stage_state_json=json.dumps(st))


def finish_layout(store: Store, episode_id: str, run_id: str) -> bool:
    """The run ended with every page asked: `review` when a page was answered, else `failed` with
    the first reason. Whether a page was answered."""
    ep = store.get(Episode, episode_id)
    if ep is None:
        return True
    st = state(ep)
    run = st["runs"].get(run_id)
    if run is None or run["status"] != "running":
        return True
    errors = [r["error"] for r in run["results"].values() if "error" in r]
    answered = len(errors) < len(run["results"])
    run.update(status="review" if answered else "failed", error=None if answered else errors[0])
    _update(store, ep.id, ep.revision, stage_state_json=json.dumps(st))
    return answered


def _layout_hashes(ep: Episode, ps: list[Page]) -> dict[str, str]:
    """Each page's question inputs as they are now (choice.input_hash). Loads the library the first
    time in a process (under a second)."""
    # ponytail: the first view after a restart loads it on the event loop; warm it at startup if that shows
    manifest, sc = layouts.library().manifest_hash, script(ep)
    return {str(p.id): choice.input_hash(layouts.intent(p, sc), choice.page_intent(p, sc), manifest) for p in ps}


def accept_layouts(store: Store, ep: Episode, revision: int, wanted: list[dict]) -> Episode:
    """Accept layout answers (Jev's or Mica's) for pages, each named with the question_hash the client read. Each must
    be its page's current answer from a finished run (Conflict: a newer one came; Invalid: the run
    is still asking, was cancelled or failed), still current for the page (Conflict:
    the page changed; ask again), and already applied: the page's layout_id is the answer's
    (Invalid; the client applies the frames and saves first). Accepting again changes nothing."""
    if not wanted:
        raise Invalid("name the pages whose layout to accept")
    st, ps = state(ep), pages(ep)
    by_id, now_ = {str(p.id): p for p in ps}, _layout_hashes(ep, ps)
    marks = {}
    for w in wanted:
        pid = w["page_id"]
        page = by_id.get(pid)
        if page is None:
            raise Invalid(f"no page {pid} in this episode")
        run = _layout_run(st, pid)
        res = (run or {}).get("results", {}).get(pid)
        if res is None or "error" in res:
            raise Invalid(f"page {page.index + 1} has no layout answer to accept")
        if run["status"] != "review":  # as for renders: a running, cancelled or failed run never is
            raise Invalid(f"page {page.index + 1}'s layout run is {run['status']}: accept once it has finished, or ask again")
        if res["question_hash"] != w["question_hash"]:
            raise Conflict(f"page {page.index + 1} has a newer layout answer; reload it")
        if res["input_hash"] != now_[pid]:
            raise Conflict(f"page {page.index + 1} changed since its layout was chosen; ask again")
        if page.layout_id != res["layout_id"]:
            raise Invalid(f"page {page.index + 1} is not laid out as {res['layout_id']}: apply the answer, save, then accept")
        marks[pid] = {"run_id": run["id"], "provider": res["provider"], "layout_id": res["layout_id"], "choice": res["choice"],
                      "question_hash": res["question_hash"]}  # fmt: skip
    held = {pid: {k: v for k, v in (st["layouts"][pid].get("accepted") or {}).items() if k != "revision"} for pid in marks}
    if held == marks:
        return ep
    if ep.revision != revision:
        raise Conflict(f"the episode changed since revision {revision}; reload it")
    for pid, m in marks.items():
        st["layouts"][pid]["accepted"] = {**m, "revision": revision + 1}
    return _write(store, ep, revision, stage_state_json=json.dumps(st))


def _layouts_view(ep: Episode, ps: list[Page], st: dict) -> dict:
    """Per page with a layout run or a layout: its answer's stage (`running`, `review`, `accepted`,
    `failed`, `cancelled`, `stale`, or None with no run), the answer, and `source`: the provider
    (`jev`, `mica`) while the page is laid out as the accepted answer, `manual` for any other
    layout, None for none. `provider` and `runtime` are the current run's (Mica's helper metrics)."""
    out, now_ = {}, None
    for page in ps:
        pid = str(page.id)
        entry, run = st["layouts"].get(pid, {}), _layout_run(st, pid)
        acc = entry.get("accepted")
        if run is None and page.layout_id is None and acc is None:
            continue
        res = (run or {}).get("results", {}).get(pid)
        status = error = None
        failed_here = res is not None and "error" in res
        if run is not None:
            if run["status"] != "review":  # still asking, or ended unfinished: nothing in it is accepted
                status, error = run["status"], res["error"] if failed_here else run["error"]
            elif res is None or failed_here:
                status, error = "failed", res["error"] if failed_here else run["error"]
            else:
                now_ = now_ or _layout_hashes(ep, ps)
                status = ("stale" if res["input_hash"] != now_[pid]
                          else "accepted" if acc and acc["run_id"] == run["id"] else "review")  # fmt: skip
        out[pid] = {
            "source": acc.get("provider", "jev") if acc and page.layout_id == acc["layout_id"] else "manual" if page.layout_id else None,
            "status": status, "run_id": run and run["id"], "job_id": run and run["job_id"], "result": None if failed_here else res, "error": error,
            "provider": run and run.get("provider", "jev"), "runtime": run and run.get("runtime"),
            "cancelling": bool(run) and run["status"] == "running" and run.get("cancel_requested", False),
            "accepted": acc,
        }  # fmt: skip
    return out


def chooser(store: Store, mica_missing: str | None) -> dict:
    """Who answers a layout Choice: `provider` unless the user names another (choice.current), and
    whether each can (`ready`, `why` not). `mica_missing`: mica.missing, which needs the data dir,
    so the API passes it to view."""
    provider = choice.current(store, None if mica_missing else mica.runtime_hash())
    jev_why = None if choice.key_set() else f"{choice.KEY} is not set: enter it in Settings and restart the backend"
    providers = {"jev": jev_why, "mica": mica_missing}
    return {
        "provider": provider, "model": choice.PROVIDERS[provider][1], "key_set": choice.key_set(),
        "providers": [{"id": p, "name": n, "model": m, "ready": providers[p] is None, "why": providers[p]}
                      for p, (n, m) in choice.PROVIDERS.items()],
    }  # fmt: skip


def _run_view(run: dict | None) -> dict | None:
    return None if run is None else {
        **{k: run[k] for k in ("id", "job_id", "status", "error", "input", "result", "usage")},
        "warning": run.get("warning"),
        "budget": run.get("budget"),  # a panel run: the worst case its submit checked
        "cancelling": run["status"] == "running" and run.get("cancel_requested", False),
    }  # fmt: skip


def craft_frames(ps: list[Page], lays: dict) -> dict[str, list[list[float]]]:
    """Per page with a layout, its frames' boxes in reading order for the craft report: the answer
    in review at the layout gate, else the page's own once a layout was applied (layout_id)."""
    box = lambda poly: [min(x for x, _ in poly), min(y for _, y in poly), max(x for x, _ in poly), max(y for _, y in poly)]
    out = {}
    for page in ps:
        lay = lays.get(str(page.id)) or {}
        if lay.get("status") == "review" and lay.get("result"):
            out[str(page.id)] = [box(f) for f in lay["result"]["frames"]]
        elif page.layout_id is not None:
            out[str(page.id)] = [box(p.polygon) for p in page.in_order()]
    return out


def _script_view(sc: Script, st: dict, ps: list[Page], limits: EpisodeSettings) -> dict:
    """Each script document (beats_*, split_*), where its stage stands (`empty`, `review` or
    `accepted`; `edited` once the accepted document, or for the split the beats it was accepted
    from, changed), its latest run and the overwritten documents kept to restore. For the split
    also: why it does not place the beats, what accepting it does to the pages, and the pages
    earlier accepts removed."""
    out = {}
    for stage, (attr, key) in DOCS.items():
        entry, doc, s = _stage(st, stage), getattr(sc, attr), status(st, sc, stage)
        prefix = key
        out |= {
            prefix: doc.model_dump(mode="json") if doc else None,
            f"{prefix}_hash": doc_hash(doc),
            f"{prefix}_status": s,
            f"{prefix}_edited": entry.get("accepted") is not None and doc is not None and s != "accepted",
            f"{prefix}_run": _run_view(st["runs"].get(entry.get("run_id") or "")),
            f"{prefix}_replaced": [{"source": e["source"], "at": e["at"], key: e[key]} for e in entry.get("replaced", [])],
        }
    errors = split_errors(sc)
    out["split_errors"] = errors
    out["split_plan"] = split_plan(ps, sc.page_split)[2] if sc.page_split and not errors else None
    out["panels_errors"] = errors = panels_errors(sc, limits, ps)
    out["panels_plan"] = panels_plan(ps, sc)[2]["pages"] if sc.panels and not errors else None
    out["split_removed"] = [
        {"id": e["id"], "at": e["at"],
         "pages": [{"page": p["index"] + 1, "panels": len(p["panels"]),
                    "images": sum(q.get("image_id") is not None for q in p["panels"])} for p in e["pages"]]}
        for e in _stage(st, "pages").get("removed", [])
    ]  # fmt: skip
    return out


def mono_panels(page: Page, es: EpisodeSettings) -> set:
    """The ids of the page's panels drawn in monochrome: their art is greyscaled on the page."""
    return {p.id for p in page.panels if prompts.colour_mode(p, es) == "monochrome"}


def page_hash(page: Page, es: EpisodeSettings) -> str:
    """What an export of the page shows: its art, frames and lettering, and which panels are
    greyscaled (a page with none hashes as before phase 8). A panel's continuation is how its art
    is made, not what the page shows (and an export from before phase 14 stays current); so are its
    pose and picked maps (phase 16), and so are its speaker anchors, protected rectangles and whether
    a balloon is locked (phase 19): where balloons are placed from, not what is drawn. Pass the page
    as drawn (showing): a colour match is its art."""
    mono = sorted(str(i) for i in mono_panels(page, es))
    # Phase 19.5: a mirror shows through the image id (showing); a kept staging draws nothing.
    how = {"continues_from", "continuation_strength", "continuation_focus", "pose", "controls", "anchors", "protected",
           "mirror", "staging_kept"}  # fmt: skip
    doc = page.model_dump(mode="json", exclude={"panels": {"__all__": how}, "bubbles": {"__all__": {"position_locked", "generated"}}})
    for b, drawn in zip(page.bubbles, doc["bubbles"]):
        if b.mode == "generated" and b.generated and b.generated.detection != "fallback_vector":
            drawn["generated"] = {"art_id": b.generated.art_id, "mask_id": b.generated.mask_id,
                                  "interior_polygon": b.generated.interior_polygon}
    return _hash({"page": doc, "mono": mono} if mono else doc)


def view(store: Store, ep: Episode, mica_missing: str | None = "Mica's files were not checked",
         scorer_missing: str | None = None) -> dict:
    """The document as the API returns it (reconcile it first). A panel's stage is its current
    run's, `stale` once the panel no longer hashes as the run did (`run_status` keeps the run's
    own). `image_hash` is the input hash of the render that made the panel's image (None for an
    import), so the image reads stale after a failed or cancelled rerun too; the editor compares
    both hashes with the draft's (the preview's `input_hashes`). An export is stale once its page changed.
    A panel's stage also carries its run's candidates and, for an interrupted group still current,
    what a resume renders; `render_estimate` one candidate's time so far (on `moss_page` one page's,
    page_estimate, since a draw there is the page's one unscored candidate); `scorer_missing`
    (scoring.missing, passed in by the API) why more than one candidate cannot render now. Phase
    14: `images` (the kept candidate's raw and detailed ids and the detail's status), whether that
    detail is stale, whether the panel it continues from is to be detailed again (`source_stale`,
    which reads as `stale` too), the run's continuation and what a running render is doing (`phase`).
    Phase 16: the pose the run took (`pose`, its snapshot's). Phase 17: each scene's colour match and
    each panel's (colour_view); an export's page hash is of the page as drawn (showing). Phase 18:
    each panel's unifying pass (unify_view), the latest unify run and one pass's time so far. Phase
    19: each page's balloon placement and each panel's detection (bubbles_view), the latest placement run.
    Phase 19.5: each drawn panel's staging check (staging_view) and each panel's mirrored copy,
    `current` while it is of the panel's image."""
    ps, st, sc, es = pages(ep), state(ep), script(ep), settings(ep)
    made = {i: r["input_hash"] for r in st["runs"].values() for i in r["outputs"]}  # image id -> its render's hash
    stages, attention = {}, []
    for page in ps:
        for p in page.in_order():
            run = st["runs"].get(st["panels"].get(str(p.id), {}).get("run_id") or "")
            if run is None:
                continue
            status, h, waits = run["status"], input_hash(p, sc, es, ps), source_stale(ps, st, es, p)
            if status in ("review", "accepted") and (h != run["input_hash"] or waits):
                status = "stale"
            image_hash = made.get(p.image_id) if p.image_id is not None else None
            stages[str(p.id)] = {
                "status": status, "run_status": run["status"], "run_id": run["id"], "job_id": run["job_id"],
                "input_hash": run["input_hash"], "outputs": run["outputs"], "error": run["error"],
                "image_hash": image_hash, "image_stale": image_hash is not None and image_hash != h,
                "cancelling": run["status"] == "running" and run.get("cancel_requested", False),
                "snapshot": run.get("snapshot"),  # None for a run queued before phase 4
                "candidates": group_of(run).model_dump() if run.get("candidates") else None,  # None before phase 13
                "resume": [c.index for c in found[1].missing()] if (found := resumable(st, str(p.id), h)) else None,
                "images": _images(run),
                "detail_stale": detail_stale(run, es),
                "source_stale": waits,
                "continuation": (run.get("snapshot") or {}).get("continuation"),
                "pose": (run.get("snapshot") or {}).get("pose"),
                "phase": run.get("phase") if run["status"] == "running" else None,
            }  # fmt: skip
            if run["attention"] and status in ("review", "failed"):
                attention.append({"target": str(p.id), "message": f"Page {page.index + 1}, panel {p.order + 1}: {run['attention']}"})
    colour_scenes, colour_panels, passes, ups = post_view(ps, st, sc, es)
    placed, occupancy, checks = bubbles_view(ps, st, sc, es, ups)
    hashes = {str(p.id): page_hash(showing(p, ups, st, es), es) for p in ps}
    lays = _layouts_view(ep, ps, st)
    exports = [
        {**{k: e[k] for k in ("id", "format", "status", "page_ids", "bytes", "error", "created_at")},
         "stale": any(hashes.get(pid) != h for pid, h in e["page_hashes"].items())}
        for e in map(export_entry, st["exports"].values())
    ]  # fmt: skip
    return {
        "id": ep.id,
        "title": ep.title,
        "revision": ep.revision,
        "created_at": ep.created_at,
        "updated_at": ep.updated_at,
        "settings": es.model_dump(),
        "pages": [p.model_dump(mode="json") for p in ps],
        "scenes": [s.model_dump(mode="json") for s in sc.scenes],
        "cast": None if cast_stage.read(ep) is None else [s.model_dump(mode="json") for s in cast_stage.read(ep)],
        "sheets": [
            {**s.model_dump(), "kind": kind, "live": _live(store, Model, s)}
            for kind, Model, held in (("character", Character, sc.sheets.characters), ("location", Location, sc.sheets.locations))
            for s in held.values()
        ],
        "panels": stages,
        "script": {**_script_view(sc, st, ps, es), "craft": script_mod.craft_report(sc.panels, sc.page_split, es, craft_frames(ps, lays))},
        "attention": attention,
        "exports": exports,
        "layouts": lays,
        "layout_chooser": chooser(store, mica_missing),
        "render_estimate": page_estimate(st) if paged(es) else render_estimate(st),  # MOSS 4: one draw is a page
        "scorer_missing": scorer_missing,
        "colour_scenes": colour_scenes,
        "colour": colour_panels,
        "unify": passes,
        "unify_run": _unify_run_view(st),
        "unify_estimate": unify_estimate(st),
        "upscale": ups,
        "upscale_run": _upscale_run_view(st),
        "upscale_estimate": upscale_estimate(st),
        "balloon_art_run": next(({"id": r["id"], "job_id": r["job_id"], "status": r["status"], "error": r["error"],
                                   "targets": r["targets"], "done": len(r.get("results", {})), "cancelling": r["status"] == "running" and r.get("cancel_requested", False)}
                                  for r in reversed(list(st["runs"].values())) if r["stage"] == "balloon_art"), None),
        "bubbles": placed,
        "bubbles_run": _bubbles_run_view(st),
        "occupancy": occupancy,
        "staging": {pid: {k: v for k, v in c.items() if k not in ("ids", "proposals")} for pid, c in checks.items()},
        "mirror": {pid: {"copy_id": m["copy_id"], "current": m["source_id"] == (p.image_id if (p := panel(ps, pid)) else None)}
                   for pid, m in st.get("mirror", {}).items()},
    }


def _images(run: dict) -> dict | None:
    """The kept candidate's images, apart (the plan's PanelImages): its raw image, its face detail's
    image and how that detail went; None while nothing is kept."""
    if not run.get("candidates"):
        return None
    group = group_of(run)
    kept = next((c for c in group.items if c.index == group.selected_index), None)
    if kept is None:
        return None
    d = kept.detail
    return {"selected_raw_id": kept.raw_artifact_id, "detailed_id": d and d.artifact_id,
            "detail_status": d and d.status, "detail_seconds": d and d.seconds}  # fmt: skip


def render_estimate(st: dict) -> dict | None:
    """What one candidate's render has taken in this episode: the fastest and slowest of the latest
    ESTIMATE_SAMPLES (a cold start, loading Anima, among them shows as the slow end), or None
    before any. The editor multiplies it by the candidates a render makes."""
    times = [c.seconds for r in st["runs"].values() if r.get("candidates") and r["snapshot"].get("renderer") != "moss_page"
             for c in group_of(r).items if c.seconds is not None]  # fmt: skip
    recent = times[-ESTIMATE_SAMPLES:]
    return {"low": min(recent), "high": max(recent), "samples": len(recent)} if recent else None


def _live(store: Store, Model, copy) -> str:
    """How the live sheet stands against the episode's copy: `same`, `changed` (what a render
    reads, or its name) or `deleted`."""
    row = store.get(Model, copy.id)
    if row is None:
        return "deleted"
    now_ = prompts.sheet(row)
    return "same" if (now_.hash, now_.name) == (copy.hash, copy.name) else "changed"


def refresh_sheets(store: Store, ep: Episode, revision: int, scene_ids: list[str] | None,
                   lead_ids: list[int] | None, apply: bool, warn: Callable[[dict], list[str]],
                   review: str | None = None) -> dict:
    """The episode's copies of its sheets replaced by the sheets as they are now: the named leads
    and the locations of the named scenes, or every copy when neither is named. Without `apply`
    nothing is written: the answer says which copies would change, what is wrong with the live
    sheets (`warn`: a LoRA file gone), which panels would go stale, and `review`, a digest of the
    copies it would write. A deleted sheet keeps its copy. With `apply`, the copies are replaced
    at `revision` and only if they are still the ones reviewed (`review`; Conflict otherwise: a
    sheet edited after the review is never applied unseen); the panels named read stale, their
    images kept, until they render again."""
    ps, old, es = pages(ep), script(ep), settings(ep)
    everything = scene_ids is None and lead_ids is None
    chars = set(old.sheets.characters) if everything else set(lead_ids or ())
    locs = set(old.sheets.locations) if everything else {
        s.location_id for s in old.scenes if str(s.id) in set(scene_ids or ()) and s.location_id is not None
    }
    new = old.model_copy(deep=True)
    changes, warnings, written = [], [], []
    for kind, Model, ids, held in (("character", Character, chars, new.sheets.characters),
                                   ("location", Location, locs, new.sheets.locations)):
        for id in sorted(ids):
            if id not in held:
                raise Invalid(f"{kind} #{id} is not bound to this episode")
            row = store.get(Model, id)
            if row is None:
                warnings.append(f"{kind.capitalize()} {held[id].name} (#{id}) was deleted: the episode keeps its copy")
                continue
            warnings += [f"{kind.capitalize()} {row.name}: {w}" for w in warn(row.loras or {})]
            copy = prompts.sheet(row)
            if (copy.hash, copy.name) != (held[id].hash, held[id].name):
                changes.append({"kind": kind, "id": id, "name": copy.name, "renders": copy.hash != held[id].hash})
                written.append([kind, id, copy.name, copy.hash])
                held[id] = copy
    affected = [
        {"panel_id": str(p.id), "page": page.index + 1, "panel": p.order + 1}
        for page in ps for p in page.in_order() if input_hash(p, old, es, ps) != input_hash(p, new, es, ps)
    ]  # fmt: skip
    digest = prompts.digest(written)
    if apply:
        if ep.revision != revision:
            raise Conflict(f"the episode changed since revision {revision}; reload it")
        if review != digest:
            raise Conflict("a sheet changed after the review; review the refresh again")
        if changes:
            ep = _write(store, ep, revision, script_json=new.model_dump_json())
    return {"changes": changes, "warnings": warnings, "affected": affected, "revision": ep.revision, "review": digest}


def artifact_bytes(store: Store, data_dir: Path, *ps: Page) -> Callable[[int], bytes | None]:
    """The panel images of `ps` for render.page_svg: paths looked up here, on the event loop;
    the files read by whichever thread renders."""
    paths = {}
    for page in ps:
        for b in page.bubbles:
            if b.generated:
                for id in (b.generated.art_id, b.generated.mask_id):
                    if (art := store.get(Artifact, id)) is not None:
                        paths[id] = data_dir / art.path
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
                f"{lettering.text_px(panel_)[0]} px; shorten it, add a break or make the balloon larger"
            )
    return None


def exports_dir(data_dir: Path, ep_id: str) -> Path:
    return data_dir / "comics" / ep_id


def export_entry(e: dict) -> dict:
    """An export's manifest entry in phase 22's shape (studio.comic.export): an entry from before
    it is one page's PNG, ready."""
    if "status" in e:
        return e
    return {
        "id": e["id"], "format": "png", "request_id": None, "status": "ready", "revision": e.get("revision"),
        "page_ids": [e["page_id"]], "page_hashes": {e["page_id"]: e["page_hash"]}, "overrides": [], "document_hash": None,
        "files": [{"path": e["path"], "name": None, "page_id": e["page_id"], "sha256": None, "bytes": None}],
        "bytes": None, "error": None, "created_at": e["created_at"], "finished_at": e["created_at"],
    }  # fmt: skip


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
            h = input_hash(p, Script(), EpisodeSettings(), ps)  # phase 1's hash of the same inputs; phase 1 had no scenes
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
        snapshots = [p for entry in state(ep).get("script", {}).get("pages", {}).get("removed", []) for p in entry["pages"]]
        if any("generated" in b or b.get("mode", "vector") != "vector"
               for p in [*json.loads(ep.pages_json), *snapshots] for b in p["bubbles"]):
            ep = _write(store, ep, ep.revision, pages_json=_dump(pages(ep)))
        if state(ep).get("balloon_art"):
            full = _dump(pages(ep))
            stored = _page_storage(json.loads(full), state(ep))
            if json.loads(stored["stage_state_json"]) != state(ep):
                ep = _write(store, ep, ep.revision, pages_json=full)
        reconcile(store, ep)
