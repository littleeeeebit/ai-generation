"""character.reference: a character sheet's reference picture drawn on Anima (comic plan 24).

The sheet's tags and Anima LoRAs on a plain white ground, the whole figure standing and facing the
viewer: what SnapRef reads a character from. The image becomes the sheet's first reference, which
is what a comic panel draws its lead from (comic.service.picture).
"""

from pydantic import BaseModel, ConfigDict, ValidationInfo, model_validator

from studio.jobs.store import Character, now
from studio.pipelines import cast
from studio.pipelines.base import Output, RunContext
from studio.pipelines.h3 import Ref2VARequest
from studio.recipes.base import check_step

POSE = "white background, simple background, full body, standing, looking at viewer"
RATIO = "2:3"  # a standing figure, whole
CAP = cast.max_length(Ref2VARequest, "references")  # the references a sheet holds (api CharacterPatch)


def image_request(row: Character) -> dict:
    """The t2i.anima request a sheet's reference is drawn with."""
    prompt = ", ".join(t for t in (cast.clean(row.tags), POSE) if t)
    return {"prompt": prompt, "loras": (row.loras or {}).get("anima", []), "ratios": [RATIO], "megapixels": 1.0,
            "engine": 2, "batch": 1}  # fmt: skip


class CharacterReferenceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    character_id: int
    image: dict  # image_request of the sheet at submit

    @model_validator(mode="after")
    def _step(self, info: ValidationInfo):
        self.image = check_step(info, "t2i.anima", {**self.image, "batch": 1})
        return self


def first_reference(store, character_id: int, artifact_id: int) -> None:
    """The image first among the sheet's references (the last past CAP goes); a sheet deleted
    meanwhile keeps nothing."""
    row = store.get(Character, character_id)
    if row is not None:
        refs = [artifact_id, *(r for r in row.references if r != artifact_id)][:CAP]
        store.update(Character, character_id, references=refs, updated_at=now())


class CharacterReference:
    name = "character.reference"
    Request = CharacterReferenceRequest

    def run(self, req: CharacterReferenceRequest, ctx: RunContext) -> list[Output]:
        made = ctx.step("t2i.anima", req.image, (0.0, 1.0))[0]
        ctx.with_store(lambda store: first_reference(store, req.character_id, made))
        return []
