"""SQLite index over jobs and artifacts.

Lifecycle: one Store per running app, created and closed by the app lifespan. Only the event loop
thread touches it (the GPU thread reports progress through call_soon_threadsafe).
"""

from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import update
from sqlmodel import Field, Session, SQLModel, create_engine, select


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


class Store:
    def __init__(self, db_path: Path):
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self._engine = create_engine(
            f"sqlite:///{db_path}", connect_args={"check_same_thread": False}
        )
        SQLModel.metadata.create_all(self._engine)

    def close(self) -> None:
        self._engine.dispose()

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

    def get(self, model: type[SQLModel], id: int):
        with Session(self._engine) as s:
            return s.get(model, id)

    def update(self, model: type[SQLModel], id: int, **values):
        with Session(self._engine, expire_on_commit=False) as s:
            row = s.get(model, id)
            row.sqlmodel_update(values)
            s.add(row)
            s.commit()
            return row

    def jobs(self, status: str) -> list[Job]:
        with Session(self._engine) as s:
            return list(
                s.exec(select(Job).where(Job.status == status).order_by(Job.id))
            )

    def fail_interrupted(self) -> None:
        with Session(self._engine) as s:
            s.exec(
                update(Job)
                .where(Job.status == "running")
                .values(status="failed", error="interrupted", finished_at=now())
            )
            s.commit()

    def artifacts(self, cursor: int | None, limit: int) -> list[Artifact]:
        q = select(Artifact).order_by(Artifact.id.desc()).limit(limit)
        if cursor is not None:
            q = q.where(Artifact.id < cursor)
        with Session(self._engine) as s:
            return list(s.exec(q))
