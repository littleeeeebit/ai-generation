"""Episode-owned cast slots; images and sheets remain ordinary studio assets."""

import json
import random
import secrets
import uuid
from typing import Annotated, Literal

from pydantic import Field, model_validator

from studio.comic import prompts
from studio.comic.models import Doc, EpisodeSettings, Text
from studio.jobs.store import Artifact, Character, Episode, Job

MAX_SLOTS = 8
MAX_REDRAWS = 4
# A reference shows the whole figure: MOSS CharRef and Anima SnapRef draw from it, and a bust left
# every panel's body to guess (cut off, or redrawn as a close-up). No age word: the sheet's own tags
# and the situation decide how old someone looks (`adult` made a petite heroine look mature).
REFERENCE = "solo, full body, standing, looking at viewer, white background, simple background"
GENDER = {"male": "1boy, male focus", "female": "1girl"}
# A candidate's random look, a word per row. Hair styles are per gender: the shared row drew three
# long-haired boys a style already draws androgynous (live).
HAIRSTYLES = {"male": ("short hair", "messy hair", "spiked hair", "undercut", "medium hair"),
              "female": ("short hair", "long hair", "bob cut", "ponytail", "braid")}


def words(gender: str) -> tuple[tuple[str, ...], ...]:
    return (("black hair", "brown hair", "blonde hair", "red hair", "silver hair"), HAIRSTYLES[gender],
            ("brown eyes", "blue eyes", "green eyes", "red eyes", "purple eyes"),
            ("white shirt", "black jacket", "blue sweater", "hoodie", "cardigan"))
TagText = Annotated[Text, Field(max_length=500)]


class Groups(Doc):
    hair: TagText = ""
    eyes: TagText = ""
    outfit: TagText = ""
    body: TagText = ""

    def tags(self) -> str:
        return ", ".join(t.strip() for t in self.model_dump().values() if t.strip())

    @model_validator(mode="after")
    def _length(self):
        if len(self.tags()) > 2000:
            raise ValueError("the joined appearance groups hold at most 2000 characters")
        return self


class Candidate(Doc):
    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    job_id: int = Field(gt=0)
    seed: int = Field(ge=0, lt=2**32)
    tags: Annotated[Text, Field(max_length=2000)]
    artifact_id: int | None = Field(None, gt=0)
    status: Literal["queued", "running", "done", "failed", "cancelled"] = "queued"
    error: str | None = None


class Redraw(Candidate):
    candidate_id: uuid.UUID
    groups: Groups
    retagged: bool = False


class Slot(Doc):
    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    gender: Literal["male", "female"]
    name: Annotated[Text, Field(max_length=100)] = ""
    candidate_count: int = Field(1, ge=1, le=8)
    candidates: list[Candidate] = Field([], max_length=8)
    chosen_id: uuid.UUID | None = None
    groups: Groups = Field(default_factory=Groups)
    sheet_id: int | None = Field(None, gt=0)
    redraws: list[Redraw] = Field([], max_length=MAX_REDRAWS)
    request_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def _chosen(self):
        if len({c.id for c in self.candidates}) != len(self.candidates):
            raise ValueError("a candidate id is used twice")
        if self.chosen_id is not None and not any(c.id == self.chosen_id and c.artifact_id is not None for c in self.candidates):
            raise ValueError("chosen candidate must be a finished candidate of this slot")
        if self.sheet_id is not None and (self.chosen_id is None or not self.name.strip()):
            raise ValueError("a saved slot needs a name and a chosen picture")
        return self


def read(ep: Episode) -> list[Slot] | None:
    raw = json.loads(ep.stage_state_json).get("cast")
    if raw is None:
        return None  # existing sheet selection remains available on episodes without a cast stage
    slots = [Slot.model_validate(s) for s in raw]
    if len(slots) > MAX_SLOTS or len({s.id for s in slots}) != len(slots):
        raise ValueError("the cast holds at most eight unique slots")
    ids = [s.sheet_id for s in slots if s.sheet_id is not None]
    if len(set(ids)) != len(ids):
        raise ValueError("a sheet is bound to two cast slots")
    return slots


def leads(ep: Episode) -> list[int] | None:
    slots = read(ep)
    return None if slots is None else [s.sheet_id for s in slots if s.sheet_id is not None]


def unfinished(ep: Episode) -> str | None:
    pending = [f"인물 {i + 1}{' (' + s.name + ')' if s.name else ''}: "
               + ("후보를 고르고 시트로 저장하세요" if s.chosen_id is None else "시트로 저장하세요")
               for i, s in enumerate(read(ep) or []) if s.sheet_id is None]
    if pending:
        return " · ".join(pending)
    return None


def input_of(ep: Episode, raw: dict | None) -> dict | None:
    ids = leads(ep)
    return {**raw, "lead_ids": ids} if raw is not None and ids is not None else raw


def chosen(slot: Slot) -> Candidate:
    return next(c for c in slot.candidates if c.id == slot.chosen_id)


def active(store, slot: Slot) -> bool:
    for candidate in [*slot.candidates, *slot.redraws]:
        job = store.get(Job, candidate.job_id)
        if job is not None and job.status in ("queued", "running"):
            return True
    return False


def image_request(es: EpisodeSettings, gender: str, tags: str, seed: int) -> tuple[str, dict]:
    prompt = prompts.join(es.style_tags, GENDER[gender], REFERENCE, tags)
    image = {"prompt": prompt, "seed": seed, "batch": 1, "ratios": ["2:3"], "megapixels": 1.0}
    return "t2i.anima", {**image, "engine": 2, "steps": 30, "cfg_end": es.cfg_end,
                         "loras": [r.model_dump() for r in es.style_loras]}


def state_values(ep: Episode, slots: list[Slot]) -> dict:
    from studio.comic import service

    st = service.state(ep)
    st["cast"] = [s.model_dump(mode="json") for s in slots]
    # Validate the complete stored shape before writing, including slot and sheet uniqueness.
    read(ep.model_copy(update={"stage_state_json": json.dumps(st)}))
    return {"stage_state_json": json.dumps(st)}


def write(store, ep: Episode, revision: int, slots: list[Slot]) -> Episode:
    from studio.comic import service

    return service._write(store, ep, revision, **state_values(ep, slots))


def editable(ep: Episode, revision: int) -> list[Slot]:
    from studio.comic import service

    if ep.revision != revision:
        raise service.Conflict("에피소드가 바뀌었습니다. 다시 불러오세요.")
    if service.status(service.state(ep), service.script(ep), "beats") == "accepted":
        raise service.Invalid("이야기 흐름을 확정한 뒤에는 인물 슬롯을 바꿀 수 없습니다.")
    if any(r.get("status") == "running" for key in ("runs", "orchestrations") for r in service.state(ep).get(key, {}).values()):
        raise service.Invalid("에피소드 실행을 끝내거나 취소한 뒤 인물을 바꾸세요.")
    return read(ep) or []


def slot_of(slots: list[Slot], slot_id: str, mutable=True) -> Slot:
    from studio.comic import service

    slot = next((s for s in slots if str(s.id) == slot_id), None)
    if slot is None:
        raise service.Invalid("인물 슬롯이 없습니다.")
    if mutable and slot.sheet_id is not None:
        raise service.Invalid("저장된 인물 시트는 캐릭터 화면에서 고치세요.")
    return slot


def counts(store, queue, ep: Episode, revision: int, male: int, female: int) -> Episode:
    from studio.comic import service

    slots = editable(ep, revision)
    if male + female > MAX_SLOTS:
        raise service.Invalid("인물은 모두 8명까지 만들 수 있습니다.")
    kept = []
    for gender, n in (("male", male), ("female", female)):
        old = [s for s in slots if s.gender == gender]
        kept += old[:n] + [Slot(gender=gender) for _ in range(max(0, n - len(old)))]
    removed = [s for s in slots if s.id not in {k.id for k in kept}]
    result = write(store, ep, revision, kept)
    for s in removed:
        for c in [*s.candidates, *s.redraws]:
            if c.status in ("queued", "running"):
                queue.cancel(c.job_id)
    return result


def update(store, ep: Episode, revision: int, slot_id: str, name: str, count: int) -> Episode:
    slots = editable(ep, revision)
    slot = slot_of(slots, slot_id)
    slot.name, slot.candidate_count = name.strip(), count
    return write(store, ep, revision, slots)


def remove(store, queue, ep: Episode, revision: int, slot_id: str) -> Episode:
    slots = editable(ep, revision)
    slot = slot_of(slots, slot_id, mutable=False)
    result = write(store, ep, revision, [s for s in slots if s.id != slot.id])
    for c in [*slot.candidates, *slot.redraws]:
        if c.status in ("queued", "running"):
            queue.cancel(c.job_id)
    return result


def generate(store, queue, ep: Episode, revision: int, slot_id: str, request_id: uuid.UUID,
             groups: Groups | None = None) -> Episode:
    from studio.comic import service

    # Retrying the current batch or a recorded redraw does not queue duplicate work.
    prior = slot_of(read(ep) or [], slot_id, mutable=False)
    if prior.request_id == request_id or any(r.id == request_id for r in prior.redraws):
        return ep
    slots = editable(ep, revision)
    slot = slot_of(slots, slot_id)
    if active(store, slot):
        raise service.Invalid("후보를 그리고 있습니다. 끝난 뒤 다시 시도하세요.")
    if groups is not None and (slot.chosen_id is None or len(slot.redraws) >= MAX_REDRAWS):
        raise service.Invalid("후보를 먼저 고르세요. 다시 그리기는 인물당 4회까지입니다.")
    es = service.settings(ep)
    from studio.engine.comic_dependencies import require_hybrid
    try:
        require_hybrid(queue.context)
    except ValueError as e:
        raise service.Invalid(str(e)) from e
    planned = []
    for _ in range(1 if groups is not None else slot.candidate_count):
        tags = groups.tags() if groups is not None else ", ".join(random.choice(row) for row in words(slot.gender))
        seed = chosen(slot).seed if groups is not None else secrets.randbelow(2**32)
        pipeline, image = image_request(es, slot.gender, tags, seed)
        if pipeline not in queue.pipelines:
            raise service.Invalid(f"이 서버에 {pipeline} 파이프라인이 없습니다.")
        # Validate every image before submitting the first one; a bad style cannot queue a partial batch.
        queue.pipelines[pipeline].Request.model_validate(image, context=queue.context)
        planned.append((pipeline, image, tags, seed))
    candidates = []
    for pipeline, image, tags, seed in planned:
        job = queue.submit(pipeline, image)
        candidates.append(Candidate(job_id=job.id, seed=seed, tags=tags))
    if groups is None:
        slot.candidates, slot.chosen_id, slot.groups, slot.request_id = candidates, None, Groups(), request_id
    else:
        slot.redraws.append(Redraw(**candidates[0].model_dump(exclude={"id"}), id=request_id,
                                  candidate_id=slot.chosen_id, groups=groups))
    return write(store, ep, revision, slots)


def pick(store, ep: Episode, revision: int, slot_id: str, candidate_id: uuid.UUID, groups: Groups) -> Episode:
    from studio.comic import service

    slots = editable(ep, revision)
    slot = slot_of(slots, slot_id)
    if active(store, slot) or not any(c.id == candidate_id and c.artifact_id is not None and c.status == "done" for c in slot.candidates):
        raise service.Invalid("이 슬롯에서 완성된 후보를 고르세요.")
    slot.chosen_id, slot.groups = candidate_id, groups
    for r in slot.redraws:
        if r.artifact_id == chosen(slot).artifact_id:
            r.retagged = True
    return write(store, ep, revision, slots)


def create_sheet(store, ep: Episode, revision: int, slot_id: str, values: dict) -> Character:
    from studio.comic import service

    slots = read(ep) or []
    slot = slot_of(slots, slot_id, mutable=False)
    # A terminal redraw still needs its picture adopted and re-tagged before the sheet is saved.
    if slot.chosen_id is None or active(store, slot) \
            or any(r.status in ("queued", "running") for r in slot.redraws) \
            or any(r.artifact_id == chosen(slot).artifact_id and r.status == "done" and not r.retagged for r in slot.redraws):
        raise service.Invalid("완성된 후보를 먼저 고르세요.")
    if store.get(Artifact, chosen(slot).artifact_id) is None \
            or values.get("name") != slot.name.strip() or values.get("tags", "") != slot.groups.tags() \
            or values.get("references") != [chosen(slot).artifact_id]:
        raise service.Invalid("인물 시트의 이름, 태그와 첫 참고 그림이 고른 후보와 다릅니다.")
    # A lost response may be retried with the original revision after the slot was already saved.
    if slot.sheet_id is not None:
        sheet = store.get(Character, slot.sheet_id)
        if sheet is None:
            raise service.Invalid("저장된 인물 시트가 없습니다.")
        return sheet
    editable(ep, revision)

    def bound_values(sheet_id):
        slot.sheet_id = sheet_id
        return service._sfx_storage(state_values(ep, slots), ep)

    sheet = store.add_episode_character(Character(**values), ep.id, revision, bound_values)
    if sheet is None:
        raise service.Conflict("에피소드가 바뀌었습니다. 다시 불러오세요.")
    return sheet


def reconcile(store, ep: Episode) -> Episode:
    slots, changed = read(ep), False
    for slot in slots or []:
        for c in [*slot.candidates, *slot.redraws]:
            if c.status not in ("queued", "running"):
                continue
            job = store.get(Job, c.job_id)
            status = job.status if job else "failed"
            error = job.error if job else "후보 작업이 없습니다."
            if status == "done":
                arts = store.job_artifacts(c.job_id)
                art = next((a for a in arts if a.kind == "image" and a.seed == c.seed), None)
                if art is None:
                    status, error = "failed", "후보 그림을 찾을 수 없습니다."
                else:
                    c.artifact_id = art.id
                    if isinstance(c, Redraw):
                        target = next((x for x in slot.candidates if x.id == c.candidate_id), None)
                        if target is not None:
                            target.artifact_id, target.tags = art.id, c.tags
                            if slot.chosen_id == c.candidate_id:
                                slot.groups = c.groups
            if c.status != status or c.error != error:
                c.status, c.error, changed = status, error, True
    return write(store, ep, ep.revision, slots) if changed else ep
