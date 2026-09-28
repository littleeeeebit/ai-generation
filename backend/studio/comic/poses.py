"""The comic's pose library (phase 16): poses captured from generated comic images, tagged by shot,
action and head count, and chosen for a panel's render.

Capture. The source is an image an episode's render made, picked by the user; never an import and
never a folder scan. The extractor is the one the phase 15 benchmark selected (EXTRACTOR: RTMW, in
assisted mode, so every capture is previewed and corrected before it is saved). The points are
control.extract's keypoints (fractions of the source); a saved entry needs every person to show at
least MIN_JOINTS body joints, and as many people as its head count says. Its control map is drawn
as control.extract draws a pose, and kept under a comic.pose_capture job (out of the gallery). A
correction is a new revision with a new map; the old map stays, as do the renders that used it.

Selection. `auto`: the entries with exactly the panel's head count and a shot within one step of
its own (SHOTS order), ranked by how many of their action tags the panel's prompt holds, then an
exact shot, then the entry id. None fits: the render goes without a pose and says why (no_match).
`pinned`: the named entry at its pinned revision, whatever it shows. `off`: none. The chosen pose's
points are fitted into the render's size (contain: the source's whole frame, centred; cover:
filling it), one scale for both axes so the body keeps its proportions, and drawn as a map under a
comic.pose_map job of the episode. A render snapshots that map and the transform.
"""

import json
import re
import uuid
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from studio import storage
from studio.comic.models import MAX_CONTROLS, Panel, Script, Shot
from studio.engine.preprocess import MIN_SCORE, RTMW_THRESHOLD, draw_pose
from studio.jobs.store import Artifact, Job, PoseEntry, Store, now
from studio.pipelines.control_extract import Person

# What the phase 15 benchmark selected (report 487ffd61, rule 2): RTMW with 66.2% usable poses on
# the frozen anime test set, under the 70% bar for unattended use, so assisted: always corrected.
EXTRACTOR = {"id": "rtmw", "mode": "assisted", "report_hash": "487ffd61", "usable_recall": 0.662,
             "threshold": RTMW_THRESHOLD}  # fmt: skip
MANUAL = {"id": "manual", "mode": "manual"}
MIN_JOINTS = 4  # visible body joints a saved person needs: fewer is no usable pose
MAX_PEOPLE = 8
SHOTS = ("close_up", "bust", "cowboy", "full_body", "wide")
PEOPLE_TAG = re.compile(r"^(\d)\+?(girl|boy|other)s?$")  # 1girl, 2boys, 6+girls


class Invalid(ValueError):
    """A capture or change the library cannot take (422)."""


class Conflict(Exception):
    """The entry changed since the client read it (409)."""


class Tags(BaseModel):
    """What a pose is found by: its shot, its action tags and how many people it shows."""

    model_config = ConfigDict(extra="forbid")
    shot: Shot
    action_tags: list[str] = Field([], max_length=16)
    head_count: int = Field(ge=1, le=MAX_PEOPLE)


def tag(t: str) -> str:
    """A tag as the library compares it: lower case, spaces for underscores, no weight."""
    t = re.sub(r"^\(+|(:[-\d.]+)?\)+$", "", t.strip().lower()).replace("_", " ")
    return " ".join(t.split())


def tags(text: str | list[str]) -> list[str]:
    """Tags from a prompt (comma separated) or a list, compared form, each once, in order."""
    parts = text.split(",") if isinstance(text, str) else text
    return list(dict.fromkeys(t for t in map(tag, parts) if t and len(t) <= 64))


def head_count(p: Panel) -> int:
    """The people a panel draws: its leads and extras, or, with neither, its prompt's 1girl-style
    count tags. Not capped: past MAX_PEOPLE no library pose fits."""
    if p.leads or p.extras:
        return len(p.leads) + len(p.extras)
    return sum(int(m[1]) for t in tags(p.prompt) if (m := PEOPLE_TAG.match(t)))


def suggested(p: Panel, sc: Script) -> dict:
    """A capture's tags as the panel that made the image has them: its shot, the action tags its
    script panel wrote (else its own prompt's, count tags aside), its head count. The user confirms."""
    written = next((sp.action_tags for sp in (sc.panels.panels if sc.panels else ()) if sp.id == p.id), None)
    action = [t for t in tags(written if written is not None else p.prompt) if not PEOPLE_TAG.match(t)]
    return {"shot": p.shot or "full_body", "action_tags": action[:16], "head_count": min(MAX_PEOPLE, max(1, head_count(p)))}


def compatible(entry_shot: str, shot: str | None) -> bool:
    """A shot within one step of the panel's; any, when the panel has none."""
    return shot is None or abs(SHOTS.index(entry_shot) - SHOTS.index(shot)) <= 1


def select(entries: list[PoseEntry], count: int, shot: str | None, want: set[str]) -> PoseEntry | None:
    """The best entry for a panel: exact head count, compatible shot; most action tags in common,
    then the exact shot, then the lowest id."""
    fits = [e for e in entries if e.head_count == count and compatible(e.shot, shot)]
    return min(fits, key=lambda e: (-len(want & set(e.action_tags)), e.shot != shot, e.id), default=None)


def transform(people: list[dict], src: tuple[int, int], dst: tuple[int, int], fit: str) -> tuple[list[dict], dict]:
    """The points (fractions of `src`) as fractions of `dst`: the source's frame scaled by one
    factor to fit inside (contain) or fill (cover) the destination, centred."""
    (sw, sh), (tw, th) = src, dst
    s = (min if fit == "contain" else max)(tw / sw, th / sh)
    ox, oy = (tw - sw * s) / 2, (th - sh * s) / 2

    def move(pts):
        return [[(x * sw * s + ox) / tw, (y * sh * s + oy) / th, c] for x, y, c in pts]

    out = [{"body": move(p["body"]), "face": move(p["face"]), "hands": [move(h) for h in p["hands"]]} for p in people]
    return out, {"fit": fit, "source_size": [sw, sh], "size": [tw, th], "scale": s, "offset": [ox, oy]}


def people(raw: list, count: int) -> list[dict]:
    """Keypoints a saved pose may hold: control.extract's shape (finite, in range, whole face and
    hands or none), 1 to MAX_PEOPLE people each showing MIN_JOINTS body joints, as many as `count`."""
    if not raw:
        raise Invalid("the pose has no one in it: add a person and place their joints")
    if len(raw) > MAX_PEOPLE:
        raise Invalid(f"a pose holds at most {MAX_PEOPLE} people")
    out = [Person.model_validate(p).model_dump(mode="json") for p in raw]
    for i, p in enumerate(out):
        seen = sum(c >= MIN_SCORE for _, _, c in p["body"])
        if seen < MIN_JOINTS:
            raise Invalid(f"person {i + 1} shows {seen} body joints; a saved pose needs at least {MIN_JOINTS} each")
    if len(out) != count:
        raise Invalid(f"the pose draws {len(out)} {'person' if len(out) == 1 else 'people'} and its tag says {count}: "
                      "add or remove a person, or change the head count")  # fmt: skip
    return out


def store_map(store: Store, data_dir: Path, job_request: dict, pipeline: str, params: dict, keypoints: list[dict],
              size: tuple[int, int], parents: list[int]) -> int:
    """A pose drawn as control.extract draws one, at `size`, stored as a control artifact of a
    finished job (`job_request`: its comic.* job's; an episode_id makes it an episode asset)."""
    image = draw_pose(keypoints, size)
    job = store.add(Job(pipeline=job_request["pipeline"], request_json=json.dumps(job_request["request"]),
                        status="done", progress=1.0, finished_at=now()))  # fmt: skip
    data = storage.encode_png(image, {"pipeline": pipeline, "request": params})
    row = Artifact(job_id=job.id, kind="control", parent_ids=json.dumps(parents), pipeline=pipeline,
                   request_json=json.dumps(params), width=size[0], height=size[1])  # fmt: skip
    return store.add_artifact(row, lambda id: storage.write_png(data_dir, id, data)).id


# The steps of comic.render that draw a panel's artwork. Not comic.import, and not comic.crop: a
# continuation's crop only rescales its source, which may be an import.
RENDERED = ("t2i.anima", "i2i.anima", "detail.face")


def source_of(store: Store, episode_id: str, artifact_id: int) -> Artifact:
    """The capture source: an image an episode's render drew."""
    art = next((a for a in store.episode_artifacts(episode_id) if a.id == artifact_id), None)
    if art is None or art.kind != "image" or art.pipeline not in RENDERED:
        raise Invalid(f"image #{artifact_id} is not an image this episode's renders made; a pose is captured only from those")
    return art


def capture(store: Store, data_dir: Path, episode_id: str, source: Artifact, extract: dict, raw: list, tags_: Tags,
            extraction: dict | None) -> PoseEntry:
    """A new entry: the checked points drawn into a map. `extract`: control.extract's request for
    them, as the queue validated it (its params on the map). `extraction`: the preview's request
    the points came from (None: placed by hand), which says whether they were corrected."""
    pts = people(raw, tags_.head_count)
    control = _map(store, data_dir, episode_id, source, extract, pts)
    found = extraction and extraction.get("keypoints")
    return store.add(PoseEntry(
        id=str(uuid.uuid4()), episode_id=episode_id, source_artifact_id=source.id,
        extractor={**EXTRACTOR, "extraction_id": extraction["id"]} if extraction else MANUAL,
        keypoints=pts, shot=tags_.shot, action_tags=tags(tags_.action_tags), head_count=tags_.head_count,
        control_artifact_id=control, corrected=found is None or found != pts,
    ))  # fmt: skip


def _map(store: Store, data_dir: Path, episode_id: str, source: Artifact, extract: dict, pts: list[dict]) -> int:
    params = {**extract, "keypoints": pts}
    request = {"pipeline": "comic.pose_capture", "request": {"episode_id": episode_id, "source": source.id}}
    return store_map(store, data_dir, request, "control.extract", params, pts, (source.width, source.height), [source.id])


def change(store: Store, data_dir: Path, entry: PoseEntry, revision: int, extract: dict | None, raw: list | None,
           tags_: Tags | None) -> PoseEntry:
    """A correction: new points (a new map; the old one stays) and/or new tags, as a new revision."""
    if entry.revision != revision:
        raise Conflict(f"the pose changed since revision {revision}; reload it")
    t = tags_ or Tags(shot=entry.shot, action_tags=entry.action_tags, head_count=entry.head_count)
    values = {"shot": t.shot, "action_tags": tags(t.action_tags), "head_count": t.head_count}
    if raw is not None:
        pts = people(raw, t.head_count)
        source = store.get(Artifact, entry.source_artifact_id)
        values |= {"keypoints": pts, "corrected": True, "control_artifact_id": _map(store, data_dir, entry.episode_id, source, extract, pts)}
    else:
        people(entry.keypoints, t.head_count)  # a new head count must still match the points
    row = store.update_pose_entry(entry.id, revision, **values)
    if row is None:
        raise Conflict(f"the pose changed since revision {revision}; reload it")
    return row


def plan(store: Store, p: Panel, size: tuple[int, int]) -> dict:
    """What a render of p takes from the library now, at its render size: `status` applied (with
    the entry, its points fitted to `size` and the transform), no_match, off, or error (a pinned
    entry gone or corrected since, which a render refuses). `reason` says why, as the editor shows it."""
    pp = p.pose
    out = {"mode": pp.mode, "strength": pp.strength, "start": pp.start, "end": pp.end, "fit": pp.fit, "entry_id": None,
           "revision": None, "control_artifact_id": None}  # fmt: skip
    if pp.mode == "off":
        return {**out, "status": "off", "reason": "Pose off for this panel"}
    if pp.mode == "pinned":
        e = store.get(PoseEntry, pp.pose_id)
        if e is None:
            return {**out, "status": "error", "reason": "The pinned pose was deleted from the library: pick another, or Auto"}
        if e.revision != pp.pose_revision:
            return {**out, "status": "error", "reason": f"The pinned pose was changed since it was pinned (revision {pp.pose_revision} "
                                                         f"→ {e.revision}): pin it again to use it as it is now"}  # fmt: skip
        reason = f"Pinned: {e.shot.replace('_', ' ')}, {e.head_count} {'person' if e.head_count == 1 else 'people'}"
    else:
        n, want = head_count(p), set(tags(p.prompt))
        e = select(store.pose_entries(), n, p.shot, want)
        if e is None:
            near = f" at a shot near {p.shot.replace('_', ' ')}" if p.shot else ""
            who = "names no one (no leads, extras or 1girl-style tag)" if n == 0 else f"shows {n} {'person' if n == 1 else 'people'}"
            why = f"No library pose fits: the panel {who}" if n == 0 else f"No library pose {who}{near}"
            return {**out, "status": "no_match", "reason": f"{why}. It renders without a pose; save one from a rendered panel with Save pose"}
        hit = sorted(want & set(e.action_tags))
        how = f"{len(hit)} of its {len(e.action_tags)} action tags ({', '.join(hit)})" if hit else f"none of its {len(e.action_tags)} action tags"
        exact = "the panel names none" if p.shot is None else "exact" if e.shot == p.shot else "near"
        reason = f"Auto: {how}; shot {e.shot.replace('_', ' ')} ({exact})"
    src = store.get(Artifact, e.control_artifact_id)
    pts, t = transform(e.keypoints, (src.width, src.height), size, pp.fit)
    return {**out, "status": "applied", "reason": reason, "entry_id": e.id, "revision": e.revision, "shot": e.shot,
            "head_count": e.head_count, "entry_control_id": e.control_artifact_id, "keypoints": pts, "transform": t}  # fmt: skip


def draw(store: Store, data_dir: Path, episode_id: str, pl: dict) -> int:
    """An applied plan's map at the render size, an asset of the episode (comic.pose_map)."""
    params = {"entry_id": pl["entry_id"], "revision": pl["revision"], "keypoints": pl["keypoints"], "transform": pl["transform"]}
    request = {"pipeline": "comic.pose_map", "request": {"episode_id": episode_id, "entry_id": pl["entry_id"], "revision": pl["revision"]}}
    return store_map(store, data_dir, request, "comic.pose_map", params, pl["keypoints"], tuple(pl["transform"]["size"]),
                     [pl["entry_control_id"]])  # fmt: skip


def controls(pl: dict | None, p: Panel) -> list[dict]:
    """The render's Anima controls: the pose, once drawn, then the panel's picked maps."""
    pose = [{"type": "pose", "map": pl["control_artifact_id"], "strength": pl["strength"], "start": pl["start"], "end": pl["end"]}] \
        if pl and pl.get("control_artifact_id") is not None else []
    return pose + [c.model_dump() for c in p.controls]


def overflow(pl: dict, p: Panel) -> str | None:
    """Why the pose and the picked maps are more controls than a render takes, or None."""
    n = (pl["status"] == "applied") + len(p.controls)
    if n <= MAX_CONTROLS:
        return None
    return (f"the pose and {len(p.controls)} picked map{'s' if len(p.controls) != 1 else ''} make {n} controls; a render takes "
            f"{MAX_CONTROLS}: remove a map or turn the pose off")  # fmt: skip
