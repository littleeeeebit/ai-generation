"""Characters in a request: the `characters` field every image and video request carries, and
their resolution into the request at run time (phase 11).

The validator only checks that the ids exist. The job queue resolves them when the job starts,
before its own validation, so a job queued before an edit uses the sheet as it is then, and the
pipeline sees an ordinary request: the tags in the prompt, the sheets' LoRAs among its own, their
references before its own. What it stores is that request with `characters: []` and `cast` as a
label, so a copy reproduces the result with no sheet involved.
"""

from typing import ClassVar

from annotated_types import MaxLen
from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, model_validator

from studio.engine import prompt, tags
from studio.engine.tagger import CHARACTER, GENERAL

MAX_CHARACTERS = 3

# The WD tags a sheet made from an image keeps: general tags with one of these words in their name
# (hair, eyes, skin, body, clothing, accessories), unless one of DROP is there too (a hand in the
# hair, closed eyes). Characters are kept whole; rating, counts, pose, background and composition go.
# ponytail: a fixed word list, a starting point the user edits; a tag-group table if it misfires.
APPEARANCE = frozenset(
    """hair bangs sidelocks ponytail twintails braid braids bun ahoge eyes eyebrows eyelashes pupils
    heterochromia skin tan freckles mole ears tail horns wings halo fang fangs teeth lips breasts
    muscular abs body shirt dress skirt jacket coat hoodie sweater cardigan blouse vest uniform
    serafuku shorts pants jeans kimono yukata bikini swimsuit leotard bodysuit thighhighs pantyhose
    socks kneehighs legwear boots shoes sandals footwear gloves sleeves sleeveless collar necktie
    bowtie ribbon bow hat cap beret hood cape scarf apron armor corset belt choker earrings necklace
    jewelry glasses eyewear hairband hairclip headband headwear bracelet piercing tattoo eyepatch
    crown tiara wristband""".split()
)
DROP = frozenset(
    """closed open half-closed one looking holding hand hands grabbing adjusting pulling lifting
    touching tucking playing covering blowing wind upper lower cowboy shot parted""".split()
)


class CastMember(BaseModel):
    """A character a result was made with: a label, like phase 3's `origin`."""

    id: int
    name: str
    tags: str = ""  # the sheet's tags when it ran; a video's prompt writer reads them as the subject


class WithCharacters(BaseModel):
    """The request fields. `family` picks the sheets' LoRAs this pipeline takes."""

    model_config = ConfigDict(extra="forbid")
    family: ClassVar[str]

    characters: list[int] = Field([], max_length=MAX_CHARACTERS, title="Characters")
    cast: list[CastMember] = []  # written at run time; ignored on input

    @model_validator(mode="after")
    def _characters_exist(self, info: ValidationInfo):
        if not self.characters:
            return self
        lookup = (info.context or {}).get("characters")
        if lookup is None:
            raise ValueError("characters cannot be validated without characters in the context")
        sheets = []
        for id in self.characters:
            if not (s := lookup(id)):
                raise ValueError(f"characters: character #{id} not found")
            sheets.append(s)
        # The pipelines let a blank prompt through when characters are set; only tags fill it.
        blank = not getattr(self, "prompt", "x").strip() and getattr(self, "expand", None) is None
        if blank and not any(s.tags.strip(" ,") for s in sheets):
            raise ValueError("prompt must not be blank unless expand is set or a character has tags")
        # Likewise Ref2VA's references: only the sheets' own fill an empty list.
        if getattr(self, "references", None) == [] and not any(s.references for s in sheets):
            raise ValueError("references: give at least one, or a character with references")
        return self

    def subject(self) -> str | None:
        """The characters' tags, for an LLM that writes a video prompt."""
        return ", ".join(c.tags for c in self.cast if c.tags.strip()) or None


def max_length(Request: type[BaseModel], field: str) -> int:
    return next(m.max_length for m in Request.model_fields[field].metadata if isinstance(m, MaxLen))


def apply(request: dict, Request: type[WithCharacters], sheets: list) -> dict:
    """`request` (as stored) with its characters resolved from `sheets` (store.Character rows, in
    chip order). Raises ValueError, naming the characters, when the merge passes a cap."""
    family = Request.family
    names = ", ".join(s.name for s in sheets)
    out = {
        **request,
        "characters": [],
        "cast": [{"id": s.id, "name": s.name, "tags": s.tags} for s in sheets],
    }
    tags = ", ".join(t for s in sheets if (t := s.tags.strip(" ,")))
    prompt = str(request.get("prompt") or "").strip().rstrip(",")
    # Anima: after the locked tags, so an expansion keeps them. A video: after a typed prompt; with
    # only an idea, the prompt writer gets them as the subject (`cast`); with neither, they are it.
    expand = request.get("expand") is not None
    if tags and (family == "anima" or prompt or not expand):
        out["prompt"] = f"{prompt}, {tags}" if prompt else tags
    if not str(out.get("prompt") or "").strip() and not expand:
        # passed submit on the sheets' tags, which were emptied before the job started
        raise ValueError(f"characters {names} have no tags, and the prompt is blank")

    loras = list(request.get("loras") or [])
    have = {r["name"] for r in loras}  # the request's own strengths win on a duplicate
    for s in sheets:
        for r in (s.loras or {}).get(family, []):
            if r["name"] not in have:
                loras.append(r)
                have.add(r["name"])
    cap = max_length(Request, "loras")
    if len(loras) > cap:
        raise ValueError(f"characters {names} bring the LoRAs to {len(loras)}; this pipeline takes at most {cap}")
    out["loras"] = loras

    if "references" in Request.model_fields:
        refs = [r for s in sheets for r in s.references] + list(request.get("references") or [])
        cap = max_length(Request, "references")
        if len(refs) > cap:
            raise ValueError(f"characters {names} bring the references to {len(refs)}; at most {cap}")
        if not refs:
            raise ValueError(f"characters {names} have no references, and the request gives none")
        out["references"] = refs
    return out


def appearance(found) -> str:
    """The tagger's tags (anything with name and category) a character sheet keeps, as a prompt:
    characters first, then the appearance tags, each in the order given; rendered and escaped as
    the tagger's own prompt is."""
    def keep(name: str) -> bool:
        words = set(name.split("_"))
        return bool(words & APPEARANCE) and not words & DROP

    names = [t.name for t in found if t.category == CHARACTER]
    names += [t.name for t in found if t.category == GENERAL and keep(t.name)]
    return ", ".join(prompt.escape(tags.render(n)) for n in names)
