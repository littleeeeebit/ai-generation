"""SQLite index over jobs and artifacts.

Lifecycle: one Store per running app, created and closed by the app lifespan. Only the event loop
thread touches it (the GPU thread reports progress through call_soon_threadsafe).
"""

import json
import sqlite3
import zlib
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import JSON, Column, and_, delete, func, or_, text, update
from sqlalchemy.dialects import sqlite
from sqlalchemy.schema import CreateTable
from sqlmodel import Field, Session, SQLModel, create_engine, select

from studio.engine.tagger import adherence


def now() -> datetime:
    return datetime.now(timezone.utc)


class Job(SQLModel, table=True):
    __tablename__ = "jobs"
    id: int | None = Field(default=None, primary_key=True)
    pipeline: str
    request_json: str
    status: str = "queued"  # queued -> running -> done | failed | cancelled
    progress: float = 0.0
    error: str | None = None
    created_at: datetime = Field(default_factory=now)
    finished_at: datetime | None = None
    # Where the job's time went (engine.timing.Recorder.summary), written when it ends; None
    # before then, and for jobs that ended before timings existed.
    timings: dict | None = Field(None, sa_column=Column(JSON))


class Artifact(SQLModel, table=True):
    __tablename__ = "artifacts"
    id: int | None = Field(default=None, primary_key=True)
    job_id: int = Field(index=True)
    kind: str = "image"
    path: str = ""  # relative to data_dir, posix
    parent_ids: str = "[]"
    pipeline: str
    request_json: str
    seed: int | None = None
    width: int
    height: int
    created_at: datetime = Field(default_factory=now)
    # An expanded image's requested tags as the tagger saw them (engine.tagger.adherence), written
    # with its tags; None before that or for an image with no request to compare.
    adherence: dict | None = Field(None, sa_column=Column(JSON))


class LoraMeta(SQLModel, table=True):
    """What the user adds to a LoRA file. Keyed by its name under loras_dir; a rename orphans it."""

    __tablename__ = "lora_meta"
    name: str = Field(primary_key=True)
    favourite: bool = False
    trigger_words: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    preview_artifact_id: int | None = None


class ArtifactTag(SQLModel, table=True):
    """Tagger output per image (phase 5: uploads; phase 10 searches it). The tag is the raw
    Danbooru name; the rating is stored too, so a tagged image always has a row."""

    __tablename__ = "artifact_tag"
    artifact_id: int = Field(primary_key=True)
    tag: str = Field(primary_key=True, index=True)
    category: int  # engine/tags.py: Gelbooru's types, STYLE and RATING
    score: float


class Character(SQLModel, table=True):
    """A character sheet (phase 11): what a request's `characters` resolve into at run time."""

    __tablename__ = "character"
    # Ids are never reused: an episode keeps a copy of a sheet by its id (comic phase 4), and a new
    # sheet taking a deleted one's id would pass for it.
    __table_args__ = {"sqlite_autoincrement": True}
    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(unique=True)
    tags: str = ""  # the user's own syntax, weights allowed
    # family -> the refs a request of that family takes: {"anima": [LoraRef], "wan": [...], "h3": [...]}
    loras: dict[str, list[dict]] = Field(default_factory=dict, sa_column=Column(JSON))
    references: list[int] = Field(default_factory=list, sa_column=Column(JSON))  # image artifacts, in order
    note: str = ""
    created_at: datetime = Field(default_factory=now)
    updated_at: datetime = Field(default_factory=now)


class Location(SQLModel, table=True):
    """A location sheet (comic phase 4): tags and Anima LoRAs a scene's panels render with. The
    references are for the person; no render reads them."""

    __tablename__ = "location"
    __table_args__ = {"sqlite_autoincrement": True}  # as Character's
    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(unique=True)
    tags: str = ""
    loras: dict[str, list[dict]] = Field(default_factory=dict, sa_column=Column(JSON))  # {"anima": [LoraRef]}
    references: list[int] = Field(default_factory=list, sa_column=Column(JSON))  # image artifacts, in order
    note: str = ""
    created_at: datetime = Field(default_factory=now)
    updated_at: datetime = Field(default_factory=now)


class Episode(SQLModel, table=True):
    """A comic episode (studio.comic). The id is a UUID, never reused, so the jobs that name it
    in their request (`comic.*`, `episode_id`) stay its own and no later episode inherits them."""

    __tablename__ = "episode"
    id: str = Field(primary_key=True)
    title: str
    revision: int = 1  # every stored change adds one; a write names the one it read (409)
    schema_version: int = 1
    script_json: str = "{}"
    settings_json: str = "{}"
    stage_state_json: str = "{}"
    pages_json: str = "[]"
    created_at: datetime = Field(default_factory=now)
    updated_at: datetime = Field(default_factory=now)


class PanoramaScene(SQLModel, table=True):
    __tablename__ = "panorama_scene"
    id: str = Field(primary_key=True)
    title: str
    revision: int = 1
    document: str
    updated_at: datetime = Field(default_factory=now)


class PanoramaRevision(SQLModel, table=True):
    __tablename__ = "panorama_revision"
    scene_id: str = Field(primary_key=True)
    revision: int = Field(primary_key=True)
    document: str


class PanoramaCapture(SQLModel, table=True):
    __tablename__ = "panorama_capture"
    id: str = Field(primary_key=True)
    scene_id: str = Field(index=True)
    revision: int
    camera: str
    image: int
    mask: int
    created_at: datetime = Field(default_factory=now)


class PanoramaWorldState(SQLModel, table=True):
    __tablename__ = "panorama_world_state"
    owner: str = Field(primary_key=True)
    revision: int = Field(primary_key=True)
    fields: str


class ChoiceComparison(SQLModel, table=True):
    """One run of the layout Choice comparison (comic phase 12): the frozen corpus asked of Jev and
    of local Mica, both raw answers per item, the metrics, the user's blind judgments and, once
    adopted, the adoption (studio.comic.choice, `report_json`)."""

    __tablename__ = "choice_comparison"
    id: str = Field(primary_key=True)
    corpus_id: str
    job_id: int | None = None
    status: str = "running"  # running | needs_review | adopted | retained_jev | failed
    report_json: str = "{}"
    created_at: datetime = Field(default_factory=now)
    updated_at: datetime = Field(default_factory=now)


class PoseBenchmark(SQLModel, table=True):
    """The anime pose benchmark (comic phase 15): its samples, their hand annotations and, once
    frozen, the split and the hashes a run measures against (studio.comic.pose_benchmark,
    `data_json`)."""

    __tablename__ = "pose_benchmark"
    id: str = Field(primary_key=True)
    corpus_id: str
    revision: int = 1  # every stored change adds one; freeze names the one it read (409)
    data_json: str = "{}"
    created_at: datetime = Field(default_factory=now)
    updated_at: datetime = Field(default_factory=now)


class PoseRun(SQLModel, table=True):
    """One candidate extractor measured on a frozen benchmark: its predictions per sample, the
    threshold it calibrated and its metrics (`result_json`)."""

    __tablename__ = "pose_run"
    id: str = Field(primary_key=True)
    benchmark_id: str = Field(index=True)
    candidate_id: str
    job_id: int | None = None
    status: str = "running"  # running | done | excluded | failed | cancelled
    result_json: str = "{}"  # the summary the report reads
    samples_json: str = "{}"  # sample id -> predictions and their scoring, read only for one run's failures
    created_at: datetime = Field(default_factory=now)


class PoseEntry(SQLModel, table=True):
    """A reusable pose of the comic's pose library (comic phase 16, studio.comic.poses): the people
    of a generated comic image as corrected, in control.extract's keypoint form, its tags and the
    control map drawn from them. A correction is a new revision of the same entry with a new map;
    the old map stays for the renders that used it."""

    __tablename__ = "pose_entry"
    id: str = Field(primary_key=True)
    revision: int = 1  # every stored change adds one; a change names the one it read (409)
    episode_id: str
    source_artifact_id: int
    extractor: dict = Field(default_factory=dict, sa_column=Column(JSON))  # what extracted it (poses.EXTRACTOR), or manual
    keypoints: list[dict] = Field(default_factory=list, sa_column=Column(JSON))
    shot: str
    action_tags: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    head_count: int
    control_artifact_id: int
    corrected: bool = False  # the points differ from what the extractor found
    created_at: datetime = Field(default_factory=now)
    updated_at: datetime = Field(default_factory=now)


# What the gallery shows: no artifact of a comic job. Recipe steps keep their own pipeline name
# on the artifact (t2i.anima), so the outer job decides, never the artifact's pipeline.
NOT_COMIC = "artifacts.job_id NOT IN (SELECT id FROM jobs WHERE pipeline LIKE 'comic.%')"


def _rebuild_sheet_tables(db_path: Path) -> None:
    """Sheet tables made before their ids were AUTOINCREMENT, made again with their rows (ids
    kept; from here on none is reused). One explicit transaction on a plain connection — pysqlite
    would commit each DDL statement on its own — so a failure anywhere leaves the old tables as
    they were, and the next start tries again."""
    con = sqlite3.connect(db_path, isolation_level=None)
    try:
        con.execute("BEGIN IMMEDIATE")
        for Model in (Character, Location):
            name = Model.__tablename__
            sql = con.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)).fetchone()
            if sql is None or "AUTOINCREMENT" in sql[0]:
                continue
            cols = ", ".join(f'"{col.name}"' for col in Model.__table__.columns)
            con.execute(f'ALTER TABLE "{name}" RENAME TO "{name}_old"')
            con.execute(str(CreateTable(Model.__table__).compile(dialect=sqlite.dialect())))
            con.execute(f'INSERT INTO "{name}" ({cols}) SELECT {cols} FROM "{name}_old"')
            con.execute(f'DROP TABLE "{name}_old"')
        con.execute("COMMIT")
    except BaseException:
        if con.in_transaction:
            con.execute("ROLLBACK")
        raise
    finally:
        con.close()


class Store:
    def __init__(self, db_path: Path):
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self._engine = create_engine(
            f"sqlite:///{db_path}", connect_args={"check_same_thread": False}
        )
        _rebuild_sheet_tables(db_path)
        SQLModel.metadata.create_all(self._engine)
        with self._engine.begin() as c:  # create_all adds no index or column to a table that exists
            c.execute(text("CREATE INDEX IF NOT EXISTS ix_artifact_tag_search ON artifact_tag (tag, artifact_id)"))
            for table, column in (("artifacts", "adherence"), ("jobs", "timings")):
                if column not in {r[1] for r in c.execute(text(f"PRAGMA table_info({table})"))}:
                    c.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} JSON"))
        self._split_world_documents()

    def _split_world_documents(self):
        """Upgrade early World saves, including immutable history, in one transaction."""
        from studio.panorama import split_camera, split_scene

        with Session(self._engine) as s:
            for model in (PanoramaRevision, PanoramaScene, PanoramaCapture):
                capture = model is PanoramaCapture
                column = model.camera if capture else model.document
                marker = "$.projection" if capture else "$.world"
                for row in s.exec(select(model).where(func.json_type(column, marker).is_not(None))):
                    if capture:
                        document = json.loads(row.camera)
                        fields = split_camera(document)
                        row.camera = json.dumps(document)
                        owner = "capture:" + row.id
                    else:
                        document = json.loads(row.document)
                        fields = split_scene(document)
                        row.document = json.dumps(document)
                        owner = row.scene_id if model is PanoramaRevision else row.id
                    s.merge(PanoramaWorldState(owner=owner, revision=row.revision, fields=json.dumps(fields)))
            s.commit()

    def close(self) -> None:
        self._engine.dispose()

    def panoramas(self) -> list[PanoramaScene]:
        with Session(self._engine) as s:
            return list(s.exec(select(PanoramaScene).order_by(PanoramaScene.updated_at.desc())))

    def panorama_captures(self, scene_id: str) -> list[PanoramaCapture]:
        with Session(self._engine) as s:
            return list(s.exec(select(PanoramaCapture).where(PanoramaCapture.scene_id == scene_id)
                               .order_by(PanoramaCapture.created_at)))

    def panorama_fields(self, owner: str, revision: int) -> dict:
        with Session(self._engine) as s:
            fields = s.exec(select(PanoramaWorldState.fields).where(
                PanoramaWorldState.owner == owner, PanoramaWorldState.revision <= revision
            ).order_by(PanoramaWorldState.revision.desc()).limit(1)).first()
            return json.loads(fields) if fields else {}

    def save_panorama(self, id: str, revision: int, scene) -> PanoramaScene | None:
        from studio.panorama import split_scene

        flat = scene.model_dump(mode="json")
        fields = split_scene(flat)
        document, title = json.dumps(flat), scene.title
        with Session(self._engine, expire_on_commit=False) as s:
            if revision == 0:
                row = PanoramaScene(id=id, document=document, title=title)
                s.add(row)
            else:
                result = s.exec(update(PanoramaScene).where(PanoramaScene.id == id, PanoramaScene.revision == revision)
                                .values(document=document, title=title, revision=revision + 1, updated_at=now()))
                if result.rowcount != 1:
                    return None
                row = s.get(PanoramaScene, id)
            s.add(PanoramaRevision(scene_id=id, revision=revision + 1, document=document))
            s.add(PanoramaWorldState(owner=id, revision=revision + 1, fields=json.dumps(fields)))
            s.commit()
            return row

    def read_panorama(self, row, id: str):
        from studio.panorama import Scene

        with Session(self._engine) as session:
            return Scene.model_validate(self._panorama_document(session, row, id, ()))

    def _panorama_document(self, session, row, id, parents):
        from studio.panorama import restore_scene

        document = json.loads(row.document)
        state = session.exec(select(PanoramaWorldState).where(
            PanoramaWorldState.owner == id, PanoramaWorldState.revision <= row.revision
        ).order_by(PanoramaWorldState.revision.desc()).limit(1)).first()
        fields = json.loads(state.fields) if state else {}
        if state is None or state.revision != row.revision:
            self._restore_rollback_stickers(session, id, row.revision, document, state, fields, parents)
        return restore_scene(document, fields) if fields else document

    def _restore_rollback_stickers(self, session, id, revision, document, state, fields, parents):
        """Recover new capture links in a revision written by the still release."""
        from studio.panorama import split_camera

        source = document.get("upstream")
        snapshot = source["snapshot"].get("stickers", []) if source else []
        returned = [st for st in document.get("stickers", []) if st.get("capture")]
        if not returned and not any(st.get("capture") for st in snapshot):
            return
        known = set()
        if state:
            previous = session.get(PanoramaRevision, (id, state.revision))
            known = {(st["id"], st.get("capture")) for st in json.loads(previous.document)["stickers"]}

        # A still-release fork copied the pinned input, including its sticker-specific edits.
        inherited = {}
        if source and source["id"] not in (*parents, id) and len(parents) < 16:
            parent = session.get(PanoramaRevision, (source["id"], source["revision"]))
            if parent:
                original = self._panorama_document(session, parent, source["id"], (*parents, id))
                cameras = {(st["id"], st["capture"]): split_camera(st["camera"].copy())
                           for st in original["stickers"] if st.get("capture")}
                for st in snapshot:
                    key = (st["id"], st.get("capture"))
                    if key in cameras:
                        snapshot_fields = fields.setdefault("upstream", {}).setdefault(source["id"], {})
                        snapshot_fields.setdefault("stickers", {})[st["id"]] = cameras[key]
                        inherited[key] = cameras[key]

        new = [st for st in returned if (st["id"], st["capture"]) not in known]
        captures = {st["capture"] for st in new}
        if captures:
            extras = session.exec(select(PanoramaCapture.id, PanoramaWorldState.fields).join(
                PanoramaWorldState, PanoramaWorldState.owner == "capture:" + PanoramaCapture.id
            ).where(PanoramaCapture.scene_id == id, PanoramaCapture.revision <= revision,
                    PanoramaWorldState.revision == PanoramaCapture.revision, PanoramaCapture.id.in_(captures)))
            capture_fields = {key: json.loads(value) for key, value in extras}
            for st in new:
                extra = inherited.get((st["id"], st["capture"]), capture_fields.get(st["capture"]))
                if extra is not None:
                    fields.setdefault("stickers", {})[st["id"]] = extra

    def panorama_history(self, id: str) -> list[PanoramaRevision]:
        with Session(self._engine) as s:
            return list(s.exec(select(PanoramaRevision).where(PanoramaRevision.scene_id == id)
                               .order_by(PanoramaRevision.revision)))

    def panorama_jobs(self, id: str) -> list[Job]:
        with Session(self._engine) as s:
            return list(s.exec(select(Job).where(Job.pipeline.in_(("panorama.edit", "panorama.reconstruct", "panorama.video", "panorama.crossview")), func.json_extract(Job.request_json, "$.scene_id") == id)
                               .order_by(Job.id)))

    def add(self, row: SQLModel) -> SQLModel:
        with Session(self._engine, expire_on_commit=False) as s:
            s.add(row)
            s.commit()
            s.refresh(row)
            return row

    def add_artifact(self, row: "Artifact", write: Callable[[int], str]) -> "Artifact":
        """Insert, write the file under the new id, commit — one transaction. A failed write
        rolls the row back; a crash before commit leaves at most an orphan file, never a row
        pointing at nothing."""
        with Session(self._engine, expire_on_commit=False) as s:
            s.add(row)
            s.flush()  # assigns row.id
            row.path = write(row.id)
            s.commit()
            return row

    def transaction(self):
        return Session(self._engine, expire_on_commit=False)

    def get(self, model: type[SQLModel], id: int):
        with Session(self._engine) as s:
            return s.get(model, id)

    def episode_stamp(self, id: str) -> str | None:
        """A token that changes whenever the episode's view can: its revision, its stage state (a run's
        bookkeeping writes it without a revision) and any job starting or ending (the view reconciles
        ended jobs). None when the episode is gone."""
        with self._engine.connect() as c:
            row = c.execute(text("SELECT revision, stage_state_json FROM episode WHERE id = :id"), {"id": id}).first()
            if row is None:
                return None
            jobs = c.execute(text("SELECT max(id), max(finished_at), sum(status IN ('queued', 'running')) FROM jobs")).first()
        return f"{row[0]}:{zlib.crc32(row[1].encode()):08x}:" + ":".join(map(str, jobs))

    def update(self, model: type[SQLModel], id: int, **values):
        with Session(self._engine, expire_on_commit=False) as s:
            row = s.get(model, id)
            row.sqlmodel_update(values)
            s.add(row)
            s.commit()
            return row

    def delete(self, model: type[SQLModel], id: int) -> bool:
        with Session(self._engine) as s:
            row = s.get(model, id)
            if row is not None:
                s.delete(row)
                s.commit()
            return row is not None

    def characters(self) -> list[Character]:
        with Session(self._engine) as s:
            return list(s.exec(select(Character).order_by(Character.name)))

    def locations(self) -> list[Location]:
        with Session(self._engine) as s:
            return list(s.exec(select(Location).order_by(Location.name)))

    def jobs(self, *statuses: str) -> list[Job]:
        """In submission order, which is the order the worker runs them."""
        with Session(self._engine) as s:
            return list(
                s.exec(select(Job).where(Job.status.in_(statuses)).order_by(Job.id))
            )

    def fail_interrupted(self) -> None:
        with Session(self._engine) as s:
            s.exec(
                update(Job)
                .where(Job.status == "running")
                .values(status="failed", error="interrupted", finished_at=now())
            )
            s.commit()

    def artifacts(
        self,
        cursor: int | None,
        limit: int,
        tags: list[str] = (),
        exclude: list[str] = (),
        min_score: float = 0.0,
    ) -> list[Artifact]:
        """The gallery: masks and control maps are inputs a request names, not pictures, and stay
        out of it. The drawer of an image that used one shows it among its parents. Search: every
        tag in `tags` at `min_score` or above, none in `exclude` (normalised names)."""
        q = (
            select(Artifact)
            .where(Artifact.kind.not_in(("mask", "control")), text(NOT_COMIC))
            .order_by(Artifact.id.desc())
            .limit(limit)
        )
        if cursor is not None:
            q = q.where(Artifact.id < cursor)
        def has(t: str):
            return select(ArtifactTag.artifact_id).where(ArtifactTag.artifact_id == Artifact.id, ArtifactTag.tag == t)

        for t in tags:
            q = q.where(has(t).where(ArtifactTag.score >= min_score).exists())
        for t in exclude:
            q = q.where(~has(t).exists())
        with Session(self._engine) as s:
            return list(s.exec(q))

    @staticmethod
    def _to_tag(every: bool):
        """The backfill's artifacts: images and videos outside a comic with no tag rows; with
        `every` (a re-tag), also every image and video holding rows, a comic's included."""
        tagged = select(ArtifactTag.artifact_id).where(ArtifactTag.artifact_id == Artifact.id).exists()
        todo = and_(~tagged, text(NOT_COMIC))
        return and_(Artifact.kind.in_(("image", "video")), or_(tagged, todo) if every else todo)

    def untagged(self, after: int, limit: int, every: bool = False) -> list[Artifact]:
        """The backfill's next batch past id `after`, oldest first (_to_tag)."""
        q = select(Artifact).where(self._to_tag(every), Artifact.id > after).order_by(Artifact.id).limit(limit)
        with Session(self._engine) as s:
            return list(s.exec(q))

    def count_untagged(self, every: bool = False) -> int:
        with Session(self._engine) as s:
            return s.exec(select(func.count()).where(self._to_tag(every))).one()

    def job_artifacts(self, job_id: int) -> list[Artifact]:
        """What one job made, masks and control maps included (the gallery leaves those out)."""
        q = select(Artifact).where(Artifact.job_id == job_id).order_by(Artifact.id)
        with Session(self._engine) as s:
            return list(s.exec(q))

    def episode_artifacts(self, episode_id: str) -> list[Artifact]:
        """What an episode's jobs made (renders and imports), oldest first."""
        q = (
            select(Artifact)
            .join(Job, Job.id == Artifact.job_id)
            .where(Job.pipeline.like("comic.%"), func.json_extract(Job.request_json, "$.episode_id") == episode_id)
            .order_by(Artifact.id)
        )
        with Session(self._engine) as s:
            return list(s.exec(q))

    def episodes(self) -> list[Episode]:
        with Session(self._engine) as s:
            return list(s.exec(select(Episode).order_by(Episode.updated_at.desc())))

    def comparisons(self) -> list[ChoiceComparison]:
        with Session(self._engine) as s:
            return list(s.exec(select(ChoiceComparison).order_by(ChoiceComparison.created_at.desc())))

    def pose_benchmarks(self) -> list[PoseBenchmark]:
        with Session(self._engine) as s:
            return list(s.exec(select(PoseBenchmark).order_by(PoseBenchmark.created_at.desc())))

    def pose_runs(self, benchmark_id: str) -> list[PoseRun]:
        """Oldest first."""
        with Session(self._engine) as s:
            q = select(PoseRun).where(PoseRun.benchmark_id == benchmark_id).order_by(PoseRun.created_at, PoseRun.id)
            return list(s.exec(q))

    def pose_entries(self) -> list[PoseEntry]:
        """By id: the stable order a tie in ranking falls back to."""
        with Session(self._engine) as s:
            return list(s.exec(select(PoseEntry).order_by(PoseEntry.id)))

    def update_pose_entry(self, id: str, revision: int, **values) -> PoseEntry | None:
        """update_episode's rule for a pose entry: None when it moved on or is gone."""
        with Session(self._engine, expire_on_commit=False) as s:
            done = s.exec(
                update(PoseEntry)
                .where(PoseEntry.id == id, PoseEntry.revision == revision)
                .values(**values, revision=revision + 1, updated_at=now())
            )
            s.commit()
            return s.get(PoseEntry, id) if done.rowcount == 1 else None

    def delete_pose_entry(self, id: str, revision: int) -> bool:
        """Only while it is still `revision`."""
        with Session(self._engine) as s:
            done = s.exec(delete(PoseEntry).where(PoseEntry.id == id, PoseEntry.revision == revision))
            s.commit()
            return done.rowcount == 1

    def update_episode(self, id: str, revision: int, **values) -> Episode | None:
        """Write `values` and add one to the revision, only while it is still `revision`; None when
        it is not (another write came first) or the episode is gone."""
        with Session(self._engine, expire_on_commit=False) as s:
            done = s.exec(
                update(Episode)
                .where(Episode.id == id, Episode.revision == revision)
                .values(**values, revision=revision + 1, updated_at=now())
            )
            s.commit()
            return s.get(Episode, id) if done.rowcount == 1 else None

    def add_episode_character(self, sheet: Character, id: str, revision: int,
                              values: Callable[[int], dict]) -> Character | None:
        """Create a sheet and bind it in the episode together; a failed revision check rolls both back."""
        with Session(self._engine, expire_on_commit=False) as s:
            s.add(sheet)
            s.flush()
            done = s.exec(update(Episode).where(Episode.id == id, Episode.revision == revision)
                          .values(**values(sheet.id), revision=revision + 1, updated_at=now()))
            if done.rowcount != 1:
                return None
            s.commit()
            return sheet

    def lora_metas(self) -> dict[str, LoraMeta]:
        with Session(self._engine) as s:
            return {m.name: m for m in s.exec(select(LoraMeta))}

    def patch_lora_meta(self, name: str, **values) -> LoraMeta:
        """The row appears on the first patch."""
        with Session(self._engine, expire_on_commit=False) as s:
            row = s.get(LoraMeta, name) or LoraMeta(name=name)
            row.sqlmodel_update(values)
            s.add(row)
            s.commit()
            return row

    def newest_artifact_per_lora(self) -> dict[str, int]:
        """LoRA name -> the newest artifact whose request used it: the preview when none is pinned."""
        q = text(
            "SELECT json_extract(l.value, '$.name'), max(artifacts.id) "
            "FROM artifacts, json_each(artifacts.request_json, '$.loras') l "
            f"WHERE {NOT_COMIC} GROUP BY 1"
        )
        with Session(self._engine) as s:
            return {name: id for name, id in s.execute(q) if name is not None}

    def tags(self, artifact_id: int) -> list[ArtifactTag]:
        q = select(ArtifactTag).where(ArtifactTag.artifact_id == artifact_id)
        with Session(self._engine) as s:
            return list(s.exec(q.order_by(ArtifactTag.category.desc(), ArtifactTag.score.desc())))

    def set_tags(self, artifact_id: int, tags, vocabulary: frozenset[str] = frozenset()) -> None:
        """`tags`: the tagger's (name, category, score) objects; they replace the stored ones. With
        the tagger's `vocabulary`, an expanded image's adherence is read from them too."""
        with Session(self._engine) as s:
            for old in s.exec(select(ArtifactTag).where(ArtifactTag.artifact_id == artifact_id)):
                s.delete(old)
            s.add_all(
                ArtifactTag(artifact_id=artifact_id, tag=t.name, category=t.category, score=t.score)
                for t in tags
            )
            art = s.get(Artifact, artifact_id)
            requested = vocabulary and art and (json.loads(art.request_json).get("origin") or {}).get("requested")
            if requested:
                art.adherence = adherence(requested, {t.name for t in tags}, vocabulary)
                s.add(art)
            s.commit()
