"""Characters in a request: the `characters` field every image and video request carries, and
their resolution into the request at run time (phase 11).

The validator checks that the ids exist and that the request, resolved as it would be now, is
valid, so a submit the run would refuse is a 422. The job queue resolves them when the job starts,
before its own validation, so a job queued before an edit uses the sheet as it is then, and the
pipeline sees an ordinary request: the tags in the prompt, the sheets' LoRAs among its own, their
references before its own. What it stores is that request with `characters: []` and `cast` as a
label, so a copy reproduces the result with no sheet involved.
"""

from typing import ClassVar

from annotated_types import MaxLen
from pydantic import BaseModel, ConfigDict, Field, ValidationError, ValidationInfo, model_validator

from studio.engine import prompt, tags
from studio.engine.tags import CHARACTER, GENERAL

MAX_CHARACTERS = 3

# The tagger's tags a sheet made from an image keeps: general tags with one of these words in their name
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
# Of those, the words of who a character is; a sheet tag with any other (or a hair ornament) is
# what it wears, which an expanded idea may replace (sheet_tags).
BODY = frozenset(
    """hair bangs sidelocks ponytail twintails braid braids bun ahoge eyes eyebrows eyelashes pupils
    heterochromia skin tan freckles mole ears tail horns wings halo fang fangs teeth lips breasts
    muscular abs body""".split()
)
CLOTHING = APPEARANCE - BODY | {"ornament"}
# The words a lasting trait joins to a BODY word: colour, length, size, shape, kind. A sheet tag
# of only these and BODY words is who a character is; any other word (clenched, licking, wet,
# glowing) may make it a state, which an expanded idea may replace (sheet_tags). A trait missing
# here is replaceable and still copied unless the idea changes it.
TRAIT = frozenset(
    """black white blonde brown red blue green purple pink orange yellow grey gray silver aqua light
    dark pale multicolored two tone gradient streaked colored very long short medium absurdly large
    small huge gigantic flat pointy animal cat fox dog wolf rabbit side blunt swept between sharp
    thick single double""".split()
)
DROP = frozenset(
    """closed open half-closed one looking holding hand hands grabbing adjusting pulling lifting
    touching tucking playing covering blowing wind upper lower full cowboy shot parted""".split()
)


def clean(tags: str) -> str:
    """A sheet's tags without the separators and whitespace around them; empty means none. The
    one test for "has tags", at submit and at run alike; str.strip's whitespace, as the prompt's."""
    while (t := tags.strip().strip(",")) != tags:
        tags = t
    return tags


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
        # Resolve as the run will and validate that, so whatever the run would refuse (a cap, a
        # blank prompt the sheets leave blank, a removed LoRA, a deleted reference) is refused
        # here. The pipelines' own rules let a request with characters through; this decides.
        # The resolved request has no characters, so this does not recurse.
        Request = type(self)
        try:
            Request.model_validate(apply(self.model_dump(), Request, sheets), context=info.context)
        except ValidationError as e:
            names = ", ".join(s.name for s in sheets)
            raise ValueError(f"characters {names}: {e.errors()[0]['msg'].removeprefix('Value error, ')}") from None
        return self

    def subject(self) -> str | None:
        """The characters' tags, for an LLM that writes a video prompt."""
        return ", ".join(t for c in self.cast if (t := clean(c.tags))) or None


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
    tags = ", ".join(t for s in sheets if (t := clean(s.tags)))
    prompt = str(request.get("prompt") or "").strip().rstrip(",")
    # An image: after the locked tags; an expanded Anima image leaves them to the expander, which
    # reads them from `cast` (anima_base.expand). A video: after a typed prompt; with only an idea,
    # the prompt writer gets them as the subject (`cast`); with neither, they are it.
    expand = request.get("expand") is not None
    if tags and (not expand or family == "moss" or (prompt and family != "anima")):
        out["prompt"] = f"{prompt}, {tags}" if prompt else tags

    if "loras" in Request.model_fields:  # MOSS takes none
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
        out["references"] = refs

    # MOSS Base takes one reference picture: the first character's first one, unless the request
    # names its own. SFT has no reference (CharRef is a Base LoRA), so its characters bring tags only.
    if "reference" in Request.model_fields and request.get("reference") is None and request.get("variant", "base") == "base":
        first = next((r for s in sheets for r in s.references), None)
        if first is not None:
            out["reference"] = first
    return out


def sheet_tags(tags_: str, kind=lambda t: None) -> tuple[list[str], list[str]]:
    """A sheet's tags as typed, split into identity (kept whatever the idea says) and the rest
    (clothing, expression, pose, setting: what an expanded idea may replace). Identity is a
    character or series tag, a trait (a BODY word and nothing but BODY and TRAIT words: blue eyes,
    very long hair, cat ears), or a tag the dictionary does not know with no BODY, CLOTHING or
    DROP word (an original character's name). Anything else is replaceable: a state the lists do
    not foresee (clenched teeth, zzq eyes) is replaceable rather than locked. `kind`: a tag's
    dictionary type, or None when it has none."""
    who, rest = [], []
    for t in filter(None, (p.strip() for p in clean(tags_).split(","))):
        words, k = set(tags.TOKEN.findall(t.lower())), kind(t)
        trait = bool(words & BODY) and words <= BODY | TRAIT
        name = k is None and not words & (BODY | CLOTHING | DROP)
        (who if k in (CHARACTER, tags.COPYRIGHT) or trait or name else rest).append(t)
    return who, rest


def _keep(name: str) -> bool:
    words = set(name.split("_"))
    return bool(words & APPEARANCE) and not words & DROP


def appearance(found, scored=()) -> str:
    """The tagger's tags (anything with name and category) a character sheet keeps, as a prompt:
    characters first, then the appearance tags, each in the order given; rendered and escaped as
    the tagger's own prompt is. `scored`: every tag the tagger scored on the picture, for the
    colour of a garment found without one (`uncoloured`), which follows its garment."""
    names = [t.name for t in found if t.category == CHARACTER]
    names += [t.name for t in found if t.category == GENERAL and _keep(t.name)]
    names = [n for n in names if n not in _lesser_colours(found)]
    best = {}
    for t in scored:
        if t.category == GENERAL and (g := _coloured(t.name)) and t.score > best.get(g, (None, -1))[1]:
            best[g] = (t.name, t.score)
    have = _has_colour(names)
    names = [m for n in names for m in (n, *([best[n][0]] if n in best and n not in have else []))]
    return ", ".join(prompt.escape(tags.render(n)) for n in names)


# Live: a sheet kept `hoodie` (0.88) but no colour of it (black hoodie 0.08 under the 0.17 threshold:
# the hoodie was two-tone), and each frame redraw drew it black or blue. A garment is drawn in some
# colour; the tagger's likeliest one is kept, so every drawing is told the same.
def _coloured(name: str) -> str | None:
    """The garment a `<colour>_<garment>` tag colours, else None."""
    from studio.comic.prompts import names_colour

    word, _, garment = name.partition("_")
    return garment if garment and names_colour(word) and not names_colour(garment) else None


def _has_colour(names) -> set[str]:
    return {g for n in names if (g := _coloured(n))}


def uncoloured(found, vocabulary) -> set[str]:
    """The garments appearance() keeps with no colour found, for which the tagger has colours."""
    names = {t.name for t in found if t.category == GENERAL and _keep(t.name)}
    can = {g for v in vocabulary if (g := _coloured(v))}
    return (names & can) - _has_colour(names)


# Live: a red-haired candidate's sheet kept `red hair, pink hair` and a grey-haired one's `grey hair,
# blue hair`, and every correction drew the hair halfway between. A picture shows one hair colour (and
# one eye colour) unless the tagger also says the hair or eyes are of several.
MIXED = {"_hair": {"multicolored_hair", "two-tone_hair", "gradient_hair", "streaked_hair", "colored_inner_hair",
                   "split-color_hair"},
         "_eyes": {"heterochromia", "multicolored_eyes"}}


def _lesser_colours(found) -> set[str]:
    """The hair and eye colour tags below the strongest of their part, unless that part is mixed."""
    from studio.comic import staging

    names = {t.name for t in found}
    out = set()
    for part, mixed in MIXED.items():
        colours = sorted((t for t in found if t.category == GENERAL and t.name.endswith(part) and staging.kind(t.name) == "colour"),
                         key=lambda t: -t.score)
        if not names & mixed:
            out |= {t.name for t in colours[1:]}
    return out
