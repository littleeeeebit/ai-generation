"""The episode document: pages, panels, bubbles and SFX, every id a stable UUID.

Coordinates are fractions of the trim rectangle (x of its width, y of its height); the page is
render.W × render.H pixels. Reading runs right to left and the first page is a left page, so page
i is on the left when i is even. `image_id` and `seed` on a panel are the server's: a render or an
import sets them, and a save keeps the stored ones whatever the client sends.
"""

import re
import unicodedata
import uuid
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

MAX_PAGES = 16
DEFAULT_PAGES = 4
MAX_LINE = 40  # characters per bubble (decision log); phase 3 makes it a setting
# A fixed inset rectangle: phase 1 has one panel per page.
PANEL_BOX = (0.06, 0.05, 0.88, 0.9)
SERVER_FIELDS = ("image_id", "seed")

# Anything XML 1.0 cannot carry, and every other control character; a line break is layout.
_BAD = re.compile(r"[\x00-\x09\x0b-\x1f\x7f￾￿]")


def _text(v: str) -> str:
    v = unicodedata.normalize("NFC", v.replace("\r\n", "\n"))
    if _BAD.search(v):
        raise ValueError("text holds a control character")
    return v


def _line(v: str) -> str:
    if len(v.replace("\n", "")) > MAX_LINE:
        raise ValueError(f"a bubble holds at most {MAX_LINE} characters")
    return v


Text = Annotated[str, AfterValidator(_text)]
Frac = Annotated[float, Field(ge=0, le=1)]


class Doc(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Box(Doc):
    x: Frac
    y: Frac
    w: Annotated[float, Field(gt=0, le=1)]
    h: Annotated[float, Field(gt=0, le=1)]

    @model_validator(mode="after")
    def _inside(self):
        if self.x + self.w > 1 + 1e-9 or self.y + self.h > 1 + 1e-9:
            raise ValueError("a box must stay inside the page")
        return self


class Bubble(Doc):
    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    # Manual line breaks until phase 3 wraps at eojeol boundaries.
    text: Annotated[Text, AfterValidator(_line)] = ""
    box: Box


class Sfx(Doc):
    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    text: Annotated[Text, Field(max_length=12)] = ""
    x: Frac  # the text's centre
    y: Frac
    size: int = Field(120, ge=24, le=400)  # output pixels
    rotation: float = Field(-12, ge=-180, le=180)  # degrees, clockwise


class Panel(Doc):
    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    box: Box
    prompt: Annotated[Text, Field(max_length=2000)] = ""
    image_id: int | None = None
    seed: int | None = None


class Page(Doc):
    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    index: int = Field(ge=0, lt=MAX_PAGES)
    side: Literal["left", "right"]
    panels: list[Panel] = Field(min_length=1, max_length=8)
    bubbles: list[Bubble] = Field([], max_length=3)
    sfx: list[Sfx] = Field([], max_length=8)


def side(index: int) -> Literal["left", "right"]:
    return "left" if index % 2 == 0 else "right"


class Pages(Doc):
    """The whole page list, checked as one: reading order, sides and unique ids."""

    pages: list[Page] = Field(min_length=1, max_length=MAX_PAGES)

    @model_validator(mode="after")
    def _order(self):
        for i, p in enumerate(self.pages):
            if p.index != i:
                raise ValueError(f"page {i + 1} has index {p.index}; pages are in reading order")
            if p.side != side(i):
                raise ValueError(f"page {i + 1} is a {side(i)} page")
        ids = [o.id for p in self.pages for o in (p, *p.panels, *p.bubbles, *p.sfx)]
        if len(ids) != len(set(ids)):
            raise ValueError("an id is used twice")
        return self


def blank_page(index: int) -> Page:
    """One panel, one empty bubble at the top right (read first) and one SFX."""
    x, y, w, h = PANEL_BOX
    return Page(
        index=index,
        side=side(index),
        panels=[Panel(box=Box(x=x, y=y, w=w, h=h))],
        bubbles=[Bubble(box=Box(x=0.58, y=0.08, w=0.3, h=0.14))],
        sfx=[Sfx(x=0.3, y=0.82)],
    )
