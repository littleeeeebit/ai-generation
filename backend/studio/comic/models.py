"""The episode document: pages, panels, bubbles and SFX, every id a stable UUID.

Coordinates are fractions of the trim rectangle (x of its width, y of its height); the page is
render.W × render.H pixels. Reading runs right to left and the first page is a left page, so page
i is on the left when i is even. `image_id` and `seed` on a panel are the server's: a render or an
import sets them, and a save keeps the stored ones whatever the client sends.

A panel's frame is a polygon; until phase 10 edits vertices it is an axis-aligned rectangle, its
corners clockwise from the top left. Its `order` is the reading order, kept as written, never
re-derived from where the panel sits.
"""

import re
import unicodedata
import uuid
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

MAX_PAGES = 16
DEFAULT_PAGES = 4
MAX_PANELS = 8
MAX_LINE = 40  # characters per bubble (decision log); phase 3 makes it a setting
BUBBLES_PER_PANEL = 3  # the decision log's limit; phase 3 makes it a setting
MIN_SIDE = 0.02  # of the page: a narrower frame is degenerate (34 px wide)
# The one panel a new page starts with.
PANEL_BOX = (0.06, 0.05, 0.88, 0.9)
SERVER_FIELDS = ("image_id", "seed")
SCHEMA_VERSION = 2  # 1: phase 1, where a panel's frame was a `box`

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
Point = tuple[Frac, Frac]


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
    tail: Point | None = None  # the tip; none, or a tip inside the ellipse, draws no tail


class Sfx(Doc):
    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    text: Annotated[Text, Field(max_length=12)] = ""
    x: Frac  # the text's centre
    y: Frac
    size: int = Field(120, ge=24, le=400)  # output pixels
    rotation: float = Field(-12, ge=-180, le=180)  # degrees, clockwise


class Crop(Doc):
    """How the art fills its frame: `cover` fills it and cuts, `contain` shows all of it. The
    focal point (a fraction of the image) sits as near the frame's centre as the fit allows."""

    mode: Literal["cover", "contain"] = "cover"
    focal: Point = (0.5, 0.5)


def rect(x: float, y: float, w: float, h: float) -> list[tuple[float, float]]:
    return [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]


class Panel(Doc):
    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    order: int = Field(0, ge=0, lt=MAX_PANELS)
    polygon: list[Point] = Field(min_length=4, max_length=4)
    crop: Crop = Crop()
    prompt: Annotated[Text, Field(max_length=2000)] = ""
    image_id: int | None = None
    seed: int | None = None

    @model_validator(mode="after")
    def _rectangle(self):
        xs, ys = [p[0] for p in self.polygon], [p[1] for p in self.polygon]
        x0, y0, x1, y1 = min(xs), min(ys), max(xs), max(ys)
        # 1e-9: corners at 4 decimals, as the editor sends them, differ by 0.02 minus an ulp.
        if x1 - x0 < MIN_SIDE - 1e-9 or y1 - y0 < MIN_SIDE - 1e-9:
            raise ValueError(f"a panel frame is at least {MIN_SIDE} of the page on each side")
        if self.polygon != [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]:
            raise ValueError("a panel frame is a rectangle, its corners clockwise from the top left")
        return self

    @property
    def bounds(self) -> tuple[float, float, float, float]:
        """x, y, w, h of the frame's bounding box."""
        xs, ys = [p[0] for p in self.polygon], [p[1] for p in self.polygon]
        return min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)


class Page(Doc):
    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    index: int = Field(ge=0, lt=MAX_PAGES)
    side: Literal["left", "right"]
    panels: list[Panel] = Field(min_length=1, max_length=MAX_PANELS)
    bubbles: list[Bubble] = Field([], max_length=BUBBLES_PER_PANEL * MAX_PANELS)
    sfx: list[Sfx] = Field([], max_length=8)

    @model_validator(mode="after")
    def _panels(self):
        if sorted(p.order for p in self.panels) != list(range(len(self.panels))):
            raise ValueError(f"page {self.index + 1}: the panels' reading orders must be 1–{len(self.panels)}, each once")
        if len(self.bubbles) > BUBBLES_PER_PANEL * len(self.panels):
            raise ValueError(f"page {self.index + 1}: at most {BUBBLES_PER_PANEL} lines per panel")
        return self

    def in_order(self) -> list[Panel]:
        return sorted(self.panels, key=lambda p: p.order)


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
        panels=[Panel(polygon=rect(x, y, w, h))],
        bubbles=[Bubble(box=Box(x=0.58, y=0.08, w=0.3, h=0.14))],
        sfx=[Sfx(x=0.3, y=0.82)],
    )
