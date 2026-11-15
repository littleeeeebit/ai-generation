"""The episode document: pages, panels, bubbles and SFX, every id a stable UUID.

Coordinates are fractions of the trim rectangle (x of its width, y of its height); the page is
render.W × render.H pixels. Reading runs right to left and the first page is a left page, so page
i is on the left when i is even. `image_id` and `seed` on a panel are the server's: a render or an
import sets them, and a save keeps the stored ones whatever the client sends.

A panel's frame is a simple polygon of 3–8 vertices, clockwise on the page (phase 10: a new frame is
still a rectangle, its corners clockwise from the top left). Its `order` is the reading order, kept
as written, never re-derived from where the panel sits. Its border is a stroke only; a bleed side
is a page edge one of its edges lies on, drawn without the stroke there and clipped by the page
(the trim: no extra print area). Frames on a page may share borders but not overlap (`overlaps`,
checked on save, not on load: a page saved before phase 10 still opens).

A panel owns its lines (what is said: speaker, emotion, text); exactly one bubble on the page
draws each line (where and how: box, tail, rotation, style overrides). The episode's limits (characters per
line, lines per panel) are settings, checked when a document is saved (lettering.check); the
models hold only the widest limits any setting allows. Phase 19 places the balloons (studio.comic.bubbles):
a panel's speaker anchors say where each speaker is in its art, its protected rectangles what the
detectors missed, and a bubble the user moved is `position_locked`, kept where it is.
Phase 19.5 stages the speakers (studio.comic.staging): a scene lists who stands where, right to
left (`Scene.staging`, empty meaning the speaking order), a panel can be shown mirrored (`mirror`,
the server's, set by a run) and a panel drawn against its scene's staging can be kept as drawn
(`staging_kept`: the image it was kept for, so any new image lifts it).

A panel names up to three leads (character sheets) and a scene of the episode; a scene names a
location sheet and its lighting and time-of-day tags (phase 4). An accepted panel script (phase
7) also gives it a shot size, a camera angle and up to three of the episode's extras. The episode keeps a copy of every
sheet it binds (`Script.sheets`), taken when a save first names it and replaced only by an explicit
refresh: renders resolve from that copy, never from the live sheet (studio.comic.prompts).
"""

import re
import unicodedata
import uuid
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from studio.settings import MODELS, Provider
from studio.comic import outfits

MAX_PAGES = 16
DEFAULT_PAGES = 4
MAX_PANELS = 8
MAX_CHARS = 200  # the most characters per line a setting allows
MAX_LINES = 8  # the most lines per panel a setting allows
# What MOSS reads of a panel besides its tags (the person's rule, 2026-11-05): a scene's place
# described once in English, the same words for every panel of it, so the background holds; and each
# panel's moment in 500 to 700 characters of English prose (people, outfits with their colours,
# heights, camera and depth). Empty in a script written before them.
SETTING = 400
PROSE = (500, 700)
# The longest prose an answer may hold before it is cut to PROSE[1]: a fifth over it. Live answers
# overran 700 by under a hundred; twice PROSE[1] would put an 18-panel local script at 35815 tokens,
# over the local model's 32768 (script.budget).
PROSE_CEILING = PROSE[1] + PROSE[1] // 5
MAX_BREAKS = 10  # explicit line breaks in one line
MAX_SFX = 8
MAX_LEADS = 3  # pipelines.cast.MAX_CHARACTERS: the lead sheets one panel draws
MAX_SCENES = 32
MAX_EXTRAS = 12  # the episode's extras (phase 7)
MAX_PANEL_EXTRAS = 3  # extras one panel draws, beside its leads
MIN_SIDE = 0.02  # of the page: a narrower frame is degenerate (34 px wide)
MAX_VERTICES = 8
# The one panel a new page starts with.
PANEL_BOX = (0.06, 0.05, 0.88, 0.9)
SERVER_FIELDS = ("image_id", "seed", "render_size", "mirror")  # mirror: phase 19.5
SCHEMA_VERSION = 3  # Base page storage; Generated and perimeter extensions live in episode stage metadata.

Emotion = Literal["normal", "shout", "thought", "whisper", "narration"]
# The closed camera fields a panel script writes (phase 7); prompts.SHOTS and prompts.ANGLES map
# each to its Danbooru tags. Size and angle are separate: a close-up may be from below.
Shot = Literal["close_up", "bust", "cowboy", "full_body", "wide"]
Angle = Literal["eye_level", "above", "below", "dutch"]
FontId = Literal["noto-sans-kr", "black-han-sans", "gaegu", "gowun-dodum"]
ColourMode = Literal["colour", "monochrome"]  # phase 8: prompts.finalise
Colour = Annotated[str, StringConstraints(pattern=r"^#[0-9a-f]{6}$")]  # nothing else reaches an attribute

# Anything XML 1.0 cannot carry, and every other control character; a line break is layout.
_BAD = re.compile(r"[\x00-\x09\x0b-\x1f\x7f￾￿]")


def _text(v: str) -> str:
    v = unicodedata.normalize("NFC", v.replace("\r\n", "\n"))
    if _BAD.search(v):
        raise ValueError("text holds a control character")
    return v


def length(text: str) -> int:
    """What a line counts against its limit: NFC code points, spaces and punctuation included,
    explicit line breaks aside (they are layout)."""
    return len(unicodedata.normalize("NFC", text).replace("\n", ""))


def _bounded(v: str) -> str:
    if length(v) > MAX_CHARS or v.count("\n") > MAX_BREAKS:
        raise ValueError(f"a line holds at most {MAX_CHARS} characters and {MAX_BREAKS} line breaks")
    return v


def _one_line(v: str) -> str:
    if "\n" in v:
        raise ValueError("a sound effect is one line")
    return v


Text = Annotated[str, AfterValidator(_text)]
Tags = Annotated[Text, Field(max_length=500)]
Frac = Annotated[float, Field(ge=0, le=1)]
Point = tuple[Frac, Frac]
# One spelling per sheet (no leading zero): refs are compared as strings, and a lead is written as int(id).
CastRef = Annotated[str, StringConstraints(pattern=r"^(lead:[1-9][0-9]*|extra:[0-9a-f-]{36})$")]
OutfitTags = Annotated[Text, Field(max_length=outfits.MAX_TAGS), AfterValidator(outfits.validate)]
Outfits = Annotated[dict[CastRef, OutfitTags], Field(max_length=MAX_LEADS + MAX_PANEL_EXTRAS)]
SfxSize = Literal["small", "medium", "large"]  # a sound's loudness: its rung on lettering's size ladder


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


class RenderExpand(Doc):
    """An LLM expanding each panel's prompt as it renders (phase 8): the panel's own prompt is the
    idea, the resolved tags are locked; None in the request picks the provider's default model."""

    provider: Provider = "gemini"
    model: str | None = None

    @model_validator(mode="after")
    def _known_model(self):
        allowed = MODELS[self.provider]
        if self.model not in (None, *allowed):
            raise ValueError(f"{self.provider} model must be one of {', '.join(allowed)}")
        return self


MAX_CANDIDATES = 8
# Plan 24: a group and its one identity retry, as many again; retry candidates are held outside the
# stored group (service._candidate_storage), whose indices a reader before plan 24 bounds at 8.
MAX_INDEX = 2 * MAX_CANDIDATES


class SceneColour(Doc):
    """How a scene's panels are colour-matched (phase 17; studio.comic.colour): to the reference
    panel's art, the user's pick or, None, the scene's first accepted panel in reading order, at
    `strength` (0: as rendered). `excluded`: panels of the scene left as rendered (their light is
    meant to differ). Kept in the settings, not on the scene: the scene is part of the accepted
    panel script's document, which a new field would send back to review."""

    reference_panel_id: uuid.UUID | None = None
    strength: float = Field(0.5, ge=0.0, le=1.0)
    excluded: list[uuid.UUID] = Field([], max_length=MAX_PAGES * MAX_PANELS)


class UnifySettings(Doc):
    """The unifying pass (phase 18; service.unify_plan): each scene panel's art redrawn by a light
    i2i (decision log: on by default, strength 0.2–0.35). `retain_pose`: send the render's pose and
    picked maps again (off: a light pass is not held to them). `original`: panels that show the art
    before the pass, their unified image kept (Use original)."""

    enabled: bool = True
    strength: float = Field(0.25, ge=0.2, le=0.35)
    steps: int = Field(30, ge=1, le=100)
    retain_pose: bool = False
    original: list[uuid.UUID] = Field([], max_length=MAX_PAGES * MAX_PANELS)


class UpscaleSettings(Doc):
    """Per-panel SeedVR2 (phase 21; service.upscale_view): off by default, so a default export never
    loads SeedVR2. `panels`: a panel's override of `enabled` (panel id -> on or off). `original`:
    panels that show their source, the upscaled image kept (the before/after choice). Stored in the
    stage metadata, not the settings column, so the phase 19.5 base still reads it (service._settings_storage)."""

    enabled: bool = False
    panels: dict[uuid.UUID, bool] = Field({}, max_length=MAX_PAGES * MAX_PANELS)
    original: list[uuid.UUID] = Field([], max_length=MAX_PAGES * MAX_PANELS)

    def on(self, panel_id: uuid.UUID) -> bool:
        return self.panels.get(panel_id, self.enabled)


class StyleLora(Doc):
    """A stored Anima ref; the API checks the file when chosen, the queue again when rendered."""

    name: str
    strength_model: float = Field(1.0, ge=-4.0, le=4.0)
    strength_te: float = Field(1.0, ge=-4.0, le=4.0)


# A cast candidate's default baseline (cast_stage.image_request): the whole figure, since MOSS CharRef and
# Anima SnapRef draw from it and a bust left every panel's body to guess. No age word: the sheet's own
# tags and the situation decide how old someone looks (`adult` made a petite heroine look mature).
REFERENCE = "solo, full body, standing, looking at viewer, white background, simple background"


class EpisodeSettings(Doc):
    """The episode's lettering limits (decision log: 40 and 3, both the user's to change) and its
    render defaults (phase 8): colour or monochrome, which a panel may override, and expansion;
    (phase 13) how many candidates a render makes, 1 meaning unscored; (phase 14) whether the kept
    candidate's faces are redrawn, and at what denoise (within detail.face's limits); (phase 17)
    whether scenes are colour-matched, and each scene's reference and strength (scene id -> ...);
    (phase 18) the unifying pass; (phase 21) per-panel upscaling; (MOSS 3) the panel renderer:
    Anima, or MOSS Base with CharRef (docs/plans/moss/3-comic-renderer.md) per panel or, `moss_page`
    (MOSS 4), a whole page at once (docs/plans/moss/4-page-layout.md); (speed 2) the fraction
    of an Anima render's steps CFG runs on: 1 for an episode without it, the image default for a
    new one (service.create). The episode's style tags and Anima LoRAs join every render,
    face detail and unifying pass; MOSS keeps the tags and reports the LoRAs as skipped. Each gender's
    baseline joins only that gender's cast candidates and redraws, never a panel."""

    max_chars: int = Field(40, ge=1, le=MAX_CHARS)
    bubbles_per_panel: int = Field(3, ge=1, le=MAX_LINES)
    colour_mode: ColourMode = "colour"
    style_tags: Tags = ""
    style_loras: list[StyleLora] = Field([], max_length=8)
    male_baseline: Tags = REFERENCE
    female_baseline: Tags = REFERENCE
    expand: RenderExpand | None = None
    candidates: int = Field(2, ge=1, le=MAX_CANDIDATES)
    detail_faces: bool = True
    detail_strength: float = Field(0.4, ge=0.05, le=1.0)
    colour_match: bool = True
    scene_colour: dict[uuid.UUID, SceneColour] = Field({}, max_length=MAX_SCENES)
    unify: UnifySettings = UnifySettings()
    upscale: UpscaleSettings = UpscaleSettings()
    renderer: Literal["anima", "moss", "moss_page", "hybrid"] = "anima"
    cfg_end: float = Field(1.0, ge=0.5, le=1.0)

    def colour_of(self, scene_id: uuid.UUID) -> SceneColour:
        return self.scene_colour.get(scene_id) or SceneColour()


class Score(Doc):
    """A candidate's provisional score (studio.comic.scoring): not a calibrated quality claim."""

    value: float = Field(ge=0, le=1)
    scorer: str
    version: str
    preprocess: str


class PanelColour(Doc):
    """A panel's scene colour match (phase 17): `done` made `matched_id` from `source_id` (its kept
    art, never an earlier match) toward `reference_id`; `identity` uses the source as it is (the
    reference panel itself, or strength 0: no pixels saved); `skipped_mono` and `excluded` use it
    too. `hash`: the plan it carried out (service.colour_plan); another plan now reads it stale."""

    status: Literal["done", "identity", "skipped_mono", "excluded"]
    source_id: int
    reference_id: int | None = None
    reference_panel_id: uuid.UUID | None = None
    matched_id: int | None = None
    strength: float | None = None
    transform: dict | None = None  # colour.match's, with the source's and reference's sha256
    hash: str
    run_id: str


class PanelUnify(Doc):
    """A panel's unifying pass (phase 18): `unified_id` redrawn from `pre_unify_id` (its current
    colour match, else its kept art; never an earlier pass) by the i2i request `request_hash` names,
    at the panel's own post seed. `hash`: the plan it carried out (service.unify_plan); another plan
    reads it stale. Both images stay: which one the page shows is the settings' (Use original)."""

    status: Literal["done"]
    pre_unify_id: int
    unified_id: int
    seed: int
    request_hash: str
    hash: str
    run_id: str
    seconds: float | None = None


class PanelUpscale(Doc):
    """A panel's SeedVR2 upscale (phase 21). Stored by a run as `done` (`output_id` made from
    `source_id`, what the page shows after colour and unify) or `failed` (`error`; the source stays
    shown); the view adds `skipped_disabled` and `skipped_sufficient` (the source already covers
    `target_size`), and None for a panel still to run. `target_size` is the estimate from the frame
    and crop, `output_size` the saved Artifact's pixels; `shortfall`: the part of the needed scale
    the 2400-pixel cap leaves out. `hash`: the plan it carried out (service.upscale_plan)."""

    enabled_override: bool | None = None
    source_id: int
    target_size: tuple[int, int]
    scale: float | None = None  # the request's (1.5–4); None when nothing is upscaled
    max_resolution: int = 2400
    output_id: int | None = None
    output_size: tuple[int, int] | None = None
    shortfall: float | None = None
    status: Literal["done", "skipped_disabled", "skipped_sufficient", "failed"] | None = None
    active: Literal["source", "upscaled"] = "upscaled"
    error: str | None = None
    hash: str | None = None
    run_id: str | None = None
    seconds: float | None = None


class Detail(Doc):
    """A kept candidate's face detail (phase 14): `done` made `artifact_id` from the raw image,
    `no_faces` found none to redraw (the raw image is used), `disabled` ran none. `hash`: the
    settings it ran with (service.detail_hash); another value means it is to run again."""

    status: Literal["done", "no_faces", "disabled"]
    artifact_id: int | None = None
    hash: str
    seconds: float | None = None


class Identity(Doc):
    """A candidate's identity check (comic plan 24): the leads' identity tags the tagger found on it
    and missed (comic.identity); `agreement` found / (found + missed), None with none countable."""

    agreement: float | None = Field(None, ge=0, le=1)
    found: list[str] = []
    missed: list[str] = []


class PanelCandidate(Doc):
    """One image of a panel's candidate group: its render seed, the raw image it made (before any
    later pass such as a face detail) and its score. `pending`: not rendered yet, `failed`: its
    render failed (`error`); both are what a resume renders. `detail`: its face detail once it was
    kept (phase 14), an image of its own, never another candidate. Plan 24's `identity`,
    `strength` and `dropped` are stored apart from the group (service._candidate_storage)."""

    index: int = Field(ge=0, lt=MAX_INDEX)
    seed: int = Field(ge=0, lt=2**32)
    raw_artifact_id: int | None = None
    score: Score | None = None
    # dropped (plan 24): under the identity threshold, so never scored or kept automatically
    status: Literal["pending", "rendered", "scored", "failed", "dropped"] = "pending"
    error: str | None = None
    seconds: float | None = None  # its render, as measured in the job
    detail: Detail | None = None
    identity: Identity | None = None
    strength: float | None = None  # plan 24: the SnapRef strength of an identity retry; None: the request's


class Selection(Doc):
    index: int
    by: Literal["score", "manual", "single"]
    at: str


class PanelCandidates(Doc):
    """A render run's candidates (phase 13), kept on the run: `count` images from seeds base_seed +
    index, each saved as it comes. The kept one is `selected_index`, by the highest score (lower
    index on a tie), by the user, or the only one; None when no candidate could be scored (the user
    keeps one). `selections`: every choice, oldest first. `score_error`: why none was scored."""

    count: int = Field(ge=1, le=MAX_CANDIDATES)
    base_seed: int = Field(ge=0, lt=2**32)
    items: list[PanelCandidate]
    selected_index: int | None = None
    selected_by: Literal["score", "manual", "single"] | None = None
    selections: list[Selection] = []
    score_error: str | None = None
    timing: dict[str, float] = {}  # seconds: render (the candidates this run made), score, detail, total

    def missing(self) -> list[PanelCandidate]:
        """The candidates a resume renders: pending or failed."""
        return [c for c in self.items if c.raw_artifact_id is None]


def seeds(base: int, count: int) -> list[int]:
    """Each candidate's seed: distinct and reproducible from the base seed and its index."""
    return [(base + i) % 2**32 for i in range(count)]


class Line(Doc):
    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    speaker_ref: Annotated[Text, Field(max_length=64), AfterValidator(_one_line)] | None = None
    emotion: Emotion = "normal"
    text: Annotated[Text, AfterValidator(_bounded)] = ""  # explicit breaks kept; wrapped at eojeol


class Style(Doc):
    """What a bubble changes from its line's emotion default; None keeps the default."""

    font_id: FontId | None = None


class BalloonCrop(Doc):
    rect: tuple[int, int, int, int]
    scale: tuple[float, float]
    crop_id: int
    inpaint_id: int


class BalloonGeometry(Doc):
    roi: tuple[int, int, int, int]
    protected: list[tuple[float, float, float, float]] = Field(max_length=256)
    frame: list[tuple[float, float]] = Field(min_length=3, max_length=8)
    mapping: tuple[float, float, float, float]


class GeneratedBalloon(Doc):
    source_id: int
    mask_id: int
    art_id: int
    size: tuple[int, int] | None = None  # full-resolution art, including rounded post-stage sizes
    roi: tuple[int, int, int, int]
    protected: list[tuple[float, float, float, float]] = Field([], max_length=256)
    crop: BalloonCrop
    interior_polygon: list[Point] = Field([], max_length=512)  # fractions of the page
    interior: tuple[float, float, float, float] | None = None  # page pixels
    confidence: float = Field(0, ge=0, le=1)
    seed: int = Field(ge=0, lt=2**32)
    detection: Literal["accepted", "manual", "fallback_vector"]
    interior_detection: Literal["accepted", "manual"] | None = None
    reason: str | None = None
    hash: str
    prompt: str
    seconds: float | None = None
    peak_mib: float | None = None


class Bubble(Doc):
    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    line_id: uuid.UUID  # a line of a panel on the same page
    mode: Literal["vector", "generated"] = "vector"
    generated: GeneratedBalloon | None = None
    box: Box
    tail: Point | None = None  # the tip; none, or a tip inside the balloon, draws no tail
    rotation: float = Field(0, ge=-180, le=180)  # degrees, clockwise, about the box centre
    style_overrides: Style = Style()
    # Phase 19: placed by the user (moved, resized, turned or its tail dragged): automatic placement
    # keeps its box and tail (only an anchor edit redraws its tail) until the user resets it.
    position_locked: bool = False


class SpeakerAnchor(Doc):
    """Where a speaker is in the panel's art (phase 19; studio.comic.bubbles): the point, a fraction
    of the art, their balloons' tails point at. `manual`: placed by the user (confirmed); `single_face`:
    proposed from the panel's only face while one person speaks, until the user confirms it;
    `staging` (phase 19.5): proposed at the face identified as the speaker while the art follows the
    scene's staging (studio.comic.staging)."""

    speaker_ref: Annotated[Text, Field(max_length=64), AfterValidator(_one_line)]
    point: Point
    source: Literal["manual", "single_face", "staging"] = "manual"
    confirmed: bool = True


class Region(Box):
    """A rectangle of the panel's art (fractions of it) balloons stay off: a body or a face the
    detectors missed (phase 19)."""

    id: uuid.UUID = Field(default_factory=uuid.uuid4)


class Sfx(Doc):
    """A sound effect. Placement (studio.comic.bubbles) sets its centre, font size and turn from
    its panel's geometry: `size` its rung on the size ladder, `anchor` who makes it (a cast ref of
    the panel it sits in; None: the panel's action), `rotation_hint` the script's turn, which wins
    over the bearing from its anchor. `position_locked`: placed by the user, so placement keeps it."""

    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    text: Annotated[Text, Field(max_length=12), AfterValidator(_one_line)] = ""
    x: Frac  # the text's centre
    y: Frac
    rotation: float = Field(-12, ge=-180, le=180)  # degrees, clockwise
    size: SfxSize = "medium"
    anchor: CastRef | None = None
    rotation_hint: float | None = Field(None, ge=-45, le=45)
    position_locked: bool = False
    font_id: FontId = "black-han-sans"
    font_px: int = Field(120, ge=24, le=400)  # output pixels
    fill: Colour = "#ffffff"
    stroke: Colour = "#000000"
    stroke_px: float = Field(17, ge=0, le=60)
    behind_bubbles: bool = False  # drawn under the balloons instead of over them; list order otherwise


class Crop(Doc):
    """How the art fills its frame: `cover` fills it and cuts, `contain` shows all of it. The
    focal point (a fraction of the image) sits as near the frame's centre as the fit allows."""

    mode: Literal["cover", "contain"] = "cover"
    focal: Point = (0.5, 0.5)


class PanelPose(Doc):
    """How a panel's render takes a pose from the library (phase 16; studio.comic.poses). `auto`
    picks the best entry for its head count, shot and action at render time (none fits: it renders
    without one and says so); `pinned` uses the named entry at the revision pinned; `off` uses none.
    The pose's skeleton is fitted into the render (`contain`: whole, centred; `cover`: filling it).
    Strength and window are an LLLite pose control's, within Anima's request limits."""

    mode: Literal["auto", "pinned", "off"] = "auto"
    pose_id: Annotated[str, Field(max_length=64)] | None = None
    pose_revision: int | None = Field(None, ge=1)
    strength: float = Field(0.7, ge=0.0, le=2.0)
    start: float = Field(0.0, ge=0.0, le=1.0)
    end: float = Field(0.8, ge=0.0, le=1.0)
    fit: Literal["contain", "cover"] = "contain"

    @model_validator(mode="after")
    def _pinned(self):
        if self.start > self.end:
            raise ValueError(f"the pose starts at {self.start}, after it ends at {self.end}")
        if (self.mode == "pinned") != (self.pose_id is not None and self.pose_revision is not None):
            raise ValueError("a pinned pose names its entry and revision, and only a pinned one does")
        return self


class PanelControl(Doc):
    """A depth or line (any-test) map the user picked for the panel (phase 16), sent beside its pose."""

    type: Literal["depth", "any"]
    map: int
    strength: float = Field(1.0, ge=0.0, le=2.0)
    start: float = Field(0.0, ge=0.0, le=1.0)
    end: float = Field(1.0, ge=0.0, le=1.0)

    @model_validator(mode="after")
    def _window(self):
        if self.start > self.end:
            raise ValueError(f"a control starts at {self.start}, after it ends at {self.end}")
        return self


MAX_CONTROLS = 3  # AnimaRequest.controls: the pose and the picked maps together
MAX_ANCHORS = MAX_LINES  # a speaker anchor per line at most
MAX_REGIONS = 8  # protected rectangles per panel


def rect(x: float, y: float, w: float, h: float) -> list[tuple[float, float]]:
    return [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]


class Border(Doc):
    """The frame's stroke; off draws the art to the frame's edge with no line (borderless)."""

    enabled: bool = True
    width: float = Field(6, ge=1, le=40)  # output pixels


Side = Literal["top", "right", "bottom", "left"]
# Each page side as (axis, coordinate): the line a bleeding edge lies on.
SIDES: dict[str, tuple[int, float]] = {"top": (1, 0.0), "right": (0, 1.0), "bottom": (1, 1.0), "left": (0, 0.0)}


def edges(polygon) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    return list(zip(polygon, [*polygon[1:], polygon[0]]))


def on_side(a, b, side: str) -> bool:
    axis, v = SIDES[side]
    return abs(a[axis] - v) < 1e-9 and abs(b[axis] - v) < 1e-9


def _cross(o, a, b) -> float:
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def _touch(p, q, r, s) -> bool:
    """Whether segments pq and rs share any point."""
    d1, d2, d3, d4 = _cross(r, s, p), _cross(r, s, q), _cross(p, q, r), _cross(p, q, s)
    if ((d1 > 0) != (d2 > 0) and d1 * d2 != 0) and ((d3 > 0) != (d4 > 0) and d3 * d4 != 0):
        return True

    def on(a, b, c, d):  # c on segment ab, given collinear
        return d == 0 and min(a[0], b[0]) <= c[0] <= max(a[0], b[0]) and min(a[1], b[1]) <= c[1] <= max(a[1], b[1])

    return on(r, s, p, d1) or on(r, s, q, d2) or on(p, q, r, d3) or on(p, q, s, d4)


def area(polygon) -> float:
    """Signed area in page fractions; positive when the vertices run clockwise on the page (y down)."""
    return sum(a[0] * b[1] - b[0] * a[1] for a, b in edges(polygon)) / 2


def simple(polygon) -> bool:
    """No edge crosses or touches another, except adjacent edges at their shared vertex, and no
    edge folds back along the one before."""
    es = edges(polygon)
    n = len(es)
    for i, (p, q) in enumerate(es):
        if p == q:
            return False
        for j in range(i + 1, n):
            r, s = es[j]
            if j == i + 1 or (i == 0 and j == n - 1):  # adjacent: they share one vertex
                a, b, c = (p, q, s) if j == i + 1 else (r, p, q)  # b is the shared vertex
                if _cross(a, b, c) == 0 and (c[0] - b[0]) * (a[0] - b[0]) + (c[1] - b[1]) * (a[1] - b[1]) > 0:
                    return False  # a spike back along the edge
                continue
            if _touch(p, q, r, s):
                return False
    return True


class Panel(Doc):
    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    order: int = Field(0, ge=0, lt=MAX_PANELS)
    polygon: list[Point] = Field(min_length=3, max_length=MAX_VERTICES)
    border: Border = Border()
    bleed_edges: list[Side] = Field([], max_length=4)  # page sides it bleeds to, in SIDES order
    edge_intent: Literal['unclassified', 'raster', 'scene'] = 'unclassified'
    edge_source: int | None = Field(None, gt=0)  # the inspected hybrid composite; a new drawing needs a new marking
    crop: Crop = Crop()
    prompt: Annotated[Text, Field(max_length=2000)] = ""
    prose: Annotated[Text, Field(max_length=PROSE[1])] = ""  # the accepted panel script's (PanelScript.prose)
    outfits: Outfits = Field(default_factory=dict)
    lines: list[Line] = Field([], max_length=MAX_LINES)  # in the order they are read
    leads: list[int] = Field([], max_length=MAX_LEADS)  # character sheet ids, in the order their tags join
    scene_id: uuid.UUID | None = None  # a scene of the episode (Script.scenes)
    shot: Shot | None = None  # phase 7: written by an accepted panel script
    angle: Angle | None = None
    extras: list[uuid.UUID] = Field([], max_length=MAX_PANEL_EXTRAS)  # extras of the episode (Script.extras)
    colour_mode: ColourMode | None = None  # phase 8: set only by the user; None follows the episode
    # Phase 14: an earlier panel of the same scene, shot and angle whose kept image this one is
    # redrawn from (i2i at the strength), checked when it renders; None renders from the prompt.
    continues_from: uuid.UUID | None = None
    continuation_strength: float = Field(0.45, ge=0.2, le=0.8)
    # Where the source is cut when its shape is not this panel's: the point (a fraction of the
    # source) the crop centres on. None places it around the source's faces (service.crop_box).
    continuation_focus: Point | None = None
    pose: PanelPose = PanelPose()  # phase 16: the library pose its render takes
    controls: list[PanelControl] = Field([], max_length=MAX_CONTROLS)  # phase 16: picked depth and line maps
    anchors: list[SpeakerAnchor] = Field([], max_length=MAX_ANCHORS)  # phase 19: one per speaker at most
    protected: list[Region] = Field([], max_length=MAX_REGIONS)  # phase 19: art balloons stay off
    # Phase 19.5: the page shows the art mirrored (service.art_id). Only the mirror stage turns it,
    # in the write that flips everything stored as a fraction of the art (service.set_mirror).
    mirror: bool = False
    # Phase 19.5: "Keep as drawn": the image (image_id) whose reversed staging the user accepted.
    # Any other image, a new render or import, reads as not kept, so it needs no clearing.
    staging_kept: int | None = None
    image_id: int | None = None
    seed: int | None = None
    render_size: tuple[int, int] | None = None  # the server's: the art's pixels, set with image_id

    @model_validator(mode="after")
    def _frame(self):
        if (self.edge_intent == 'unclassified') != (self.edge_source is None):
            raise ValueError('classified perimeter artwork needs its inspected source; unclassified artwork has none')
        xs, ys = [p[0] for p in self.polygon], [p[1] for p in self.polygon]
        x0, y0, x1, y1 = min(xs), min(ys), max(xs), max(ys)
        # 1e-9: corners at 4 decimals, as the editor sends them, differ by 0.02 minus an ulp.
        if x1 - x0 < MIN_SIDE - 1e-9 or y1 - y0 < MIN_SIDE - 1e-9:
            raise ValueError(f"a panel frame is at least {MIN_SIDE} of the page on each side")
        if not simple(self.polygon):
            raise ValueError("a panel frame must not cross or touch itself")
        if area(self.polygon) <= 0:
            raise ValueError("a panel frame's corners run clockwise")
        if len(set(self.bleed_edges)) != len(self.bleed_edges):
            raise ValueError("a panel bleeds to a side twice")
        for side in self.bleed_edges:
            if not any(on_side(a, b, side) for a, b in edges(self.polygon)):
                raise ValueError(f"a panel bleeding {side} has an edge on the page's {side} edge")
        self.bleed_edges = [s for s in SIDES if s in self.bleed_edges]
        if len(set(self.leads)) != len(self.leads) or len(set(self.extras)) != len(self.extras):
            raise ValueError("a panel names a lead or an extra twice")
        if self.outfits.keys() - set(self.cast()):
            raise ValueError('an outfit must belong to someone in the panel cast')
        if self.continues_from == self.id:
            raise ValueError("a panel cannot continue from itself")
        speakers = [a.speaker_ref for a in self.anchors]
        if len(set(speakers)) != len(speakers):
            raise ValueError("a panel anchors a speaker twice")
        return self

    def cast(self) -> list[str]:
        """Who the panel draws, as a line's speaker_ref names them (models.CastRef)."""
        return [f"lead:{i}" for i in self.leads] + [f"extra:{e}" for e in self.extras]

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
    bubbles: list[Bubble] = Field([], max_length=MAX_LINES * MAX_PANELS)
    sfx: list[Sfx] = Field([], max_length=MAX_SFX)  # in drawing order
    # The library template (studio.comic.layouts) its frames were last set from; the frames may
    # have been edited since. None: laid out by hand or by a split.
    layout_id: Annotated[str, Field(max_length=64)] | None = None

    @model_validator(mode="after")
    def _panels(self):
        if sorted(p.order for p in self.panels) != list(range(len(self.panels))):
            raise ValueError(f"page {self.index + 1}: the panels' reading orders must be 1–{len(self.panels)}, each once")
        lines = {line.id for p in self.panels for line in p.lines}
        drawn = [b.line_id for b in self.bubbles]
        if not set(drawn) <= lines:
            raise ValueError(f"page {self.index + 1}: a bubble draws a line no panel of the page has")
        if len(drawn) != len(set(drawn)):
            raise ValueError(f"page {self.index + 1}: a line is drawn by two bubbles")
        if lines - set(drawn):  # the export would leave it out
            raise ValueError(f"page {self.index + 1}: a line no bubble draws")
        return self

    def in_order(self) -> list[Panel]:
        return sorted(self.panels, key=lambda p: p.order)

    def owners(self) -> dict[uuid.UUID, tuple[Panel, Line]]:
        """Line id -> the panel that owns it and the line."""
        return {line.id: (p, line) for p in self.panels for line in p.lines}


def side(index: int) -> Literal["left", "right"]:
    return "left" if index % 2 == 0 else "right"


OVERLAP_PX = 4  # output pixels each frame may reach into another: a shared border drawn by hand


def overlaps(page: Page) -> str | None:
    """Why two frames of the page overlap beyond a shared border, or None. Each frame is filled at
    half the output size and shrunk by OVERLAP_PX; any pixel two shrunk frames share is an overlap."""
    # ponytail: raster test, blind to overlaps under about 2 × OVERLAP_PX wide; exact polygon clipping if that ever matters.
    import cv2
    import numpy as np

    from studio.comic.render import H, W

    k = 0.5
    size = (round(H * k), round(W * k))
    masks = []
    for p in page.in_order():
        m = np.zeros(size, np.uint8)
        pts = np.array([[round(x * W * k * 16), round(y * H * k * 16)] for x, y in p.polygon], np.int32)
        cv2.fillPoly(m, [pts], 1, shift=4)
        masks.append(cv2.erode(m, np.ones((3, 3), np.uint8), iterations=round(OVERLAP_PX * k)))
    for i, a in enumerate(masks):
        for j in range(i + 1, len(masks)):
            if (a & masks[j]).any():
                return f"page {page.index + 1}: panels {i + 1} and {j + 1} overlap; frames may share a border, not cover each other"
    return None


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
        ids = [
            o.id for p in self.pages
            for o in (p, *p.panels, *(line for q in p.panels for line in q.lines), *p.bubbles, *p.sfx)
        ]  # fmt: skip
        if len(ids) != len(set(ids)):
            raise ValueError("an id is used twice")
        return self


def blank_page(index: int) -> Page:
    """One panel with one empty line, its bubble at the top right (read first), and one SFX."""
    x, y, w, h = PANEL_BOX
    line = Line()
    return Page(
        index=index,
        side=side(index),
        panels=[Panel(polygon=rect(x, y, w, h), lines=[line])],
        bubbles=[Bubble(line_id=line.id, box=Box(x=0.58, y=0.08, w=0.3, h=0.14))],
        sfx=[Sfx(x=0.3, y=0.82)],
    )


# Gutters (docs/knowledge/manga-craft.md §2): narrow between panels in a tier, twice that in
# pixels between tiers, so a tier reads as one line. Shogakukan's 4–6 mm and 8–10 mm on a B4
# manuscript's 220 × 310 mm page come to about 2% of its width and 3% of its height.
GUTTER = 0.02  # between panels in a tier, of the page's width (34 px)
TIER_GUTTER = 0.0284  # between tiers, of the page's height: 2 × GUTTER in pixels at 1702 × 2400


def scaffold(id: uuid.UUID, index: int, count: int) -> Page:
    """A page an accepted split makes (phase 6): `count` empty frames in rows of two, read right
    to left and top to bottom, an odd one last across the row. Phase 10 lays pages out properly."""
    x, y, w, h = PANEL_BOX
    rows = [2] * (count // 2) + [1] * (count % 2)
    rh = (h - TIER_GUTTER * (len(rows) - 1)) / len(rows)
    panels = []
    for r, cols in enumerate(rows):
        cw = (w - GUTTER * (cols - 1)) / cols
        for c in range(cols):  # the first of a row on the right
            px, py = round(x + w - (c + 1) * cw - c * GUTTER, 4), round(y + r * (rh + TIER_GUTTER), 4)
            panels.append(Panel(order=len(panels), polygon=rect(px, py, round(cw, 4), round(rh, 4))))
    return Page(id=id, index=index, side=side(index), panels=panels)


MAX_STAGED = MAX_LEADS + MAX_PANEL_EXTRAS


class Scene(Doc):
    """Where and when panels happen: a location sheet (optional) and the scene's own tags. `staging`
    (phase 19.5): who stands where, right to left, the first stage right; empty, it is derived
    (studio.comic.staging.of). Whether each is in the scene's cast is checked where the pages are
    known (staging.problems)."""

    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    location_id: int | None = None
    lighting_tags: Tags = ""
    time_tags: Tags = ""
    staging: list[CastRef] = Field([], max_length=MAX_STAGED)
    setting: Annotated[Text, Field(max_length=SETTING)] = ""

    @model_validator(mode="after")
    def _staged_once(self):
        if len(set(self.staging)) != len(self.staging):
            raise ValueError("a scene stages someone twice")
        return self


class Sheet(Doc):
    """A character or location sheet as the episode renders it: its content when it was bound or
    last refreshed. `hash` covers what a render reads (tags and Anima LoRAs), not the name."""

    id: int
    name: str
    tags: str
    loras: list[dict]  # its Anima LoRA refs, as the sheet stores them
    hash: str


class Sheets(Doc):
    characters: dict[int, Sheet] = {}
    locations: dict[int, Sheet] = {}


MAX_BEATS = 15
MAX_CAST = 8  # the leads one script may name; a panel still draws at most MAX_LEADS


def _written(v: str) -> str:
    if not v.strip():
        raise ValueError("must not be blank")
    return v


class Beat(Doc):
    """One story beat, in Korean. `cast_refs`: character sheet ids of the leads in it."""

    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    summary: Annotated[Text, Field(max_length=500), AfterValidator(_written)]
    scene_hint: Annotated[Text, Field(max_length=200)] = ""
    purpose: Annotated[Text, Field(max_length=200)] = ""
    cast_refs: list[int] = Field([], max_length=MAX_CAST)

    @model_validator(mode="after")
    def _cast(self):
        if len(set(self.cast_refs)) != len(self.cast_refs):
            raise ValueError("a beat names a lead twice")
        return self


class Beats(Doc):
    """The first script call's result (phase 5), editable. `source_snapshot_hash` is the input of
    the run that generated it; None for beats written by hand."""

    version: Literal[1] = 1
    beats: list[Beat] = Field(min_length=1, max_length=MAX_BEATS)
    source_snapshot_hash: str | None = None

    @model_validator(mode="after")
    def _unique(self):
        if len({b.id for b in self.beats}) != len(self.beats):
            raise ValueError("a beat id is used twice")
        return self


def turns(index: int, count: int) -> bool:
    """Whether page `index` of `count` ends before a page turn: a left page that is not the last."""
    return side(index) == "left" and index < count - 1


class SplitPage(Doc):
    """One page of the split (phase 6). Its id is the page document's: accepting the split keeps
    the document with this id, or makes a scaffold with it. `beat_ids` are the beats on the page,
    in beat order; `continued_beat_ids` those of them carried over from the page before."""

    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    index: int = Field(ge=0, lt=MAX_PAGES)
    side: Literal["left", "right"]
    beat_ids: list[uuid.UUID] = Field(min_length=1, max_length=MAX_BEATS)
    continued_beat_ids: list[uuid.UUID] = Field([], max_length=1)  # only the page before's last beat can carry over
    summary: Annotated[Text, Field(max_length=500), AfterValidator(_written)]
    target_panel_count: int = Field(ge=1, le=MAX_PANELS)
    emphasis_hint: Annotated[Text, Field(max_length=200)] = ""  # the moment the page gives the most room
    turn_hook: Annotated[Text, Field(max_length=200)] | None = None  # what pulls the reader over the turn

    @model_validator(mode="after")
    def _beats(self):
        if len(set(self.beat_ids)) != len(self.beat_ids):
            raise ValueError("a page names a beat twice")
        if not set(self.continued_beat_ids) <= set(self.beat_ids):
            raise ValueError("a continued beat must be one of the page's beat_ids")
        if self.turn_hook is not None and not self.turn_hook.strip():
            self.turn_hook = None
        return self


class PageSplit(Doc):
    """The second script call's result (phase 6), editable: the episode's pages in reading order,
    page 1 a left page. A turn hook belongs only to a page that ends before a turn. The beats it
    names are checked against the episode's beats where it is saved (studio.comic.script.check)."""

    version: Literal[1] = 1
    pages: list[SplitPage] = Field(min_length=1, max_length=MAX_PAGES)
    source_snapshot_hash: str | None = None

    @model_validator(mode="after")
    def _order(self):
        n = len(self.pages)
        for i, p in enumerate(self.pages):
            if p.index != i:
                raise ValueError(f"page {i + 1} has index {p.index}; pages are in reading order")
            if p.side != side(i):
                raise ValueError(f"page {i + 1} is a {side(i)} page")
            if p.turn_hook is not None and not turns(i, n):
                raise ValueError(f"page {i + 1} ends before no page turn; only a left page before the last has a turn_hook")
        if len({p.id for p in self.pages}) != n:
            raise ValueError("a page id is used twice")
        return self


class Extra(Doc):
    """Someone who is not a lead (phase 7): a name and the fixed tags every panel with them draws,
    the same within the episode. Not a character sheet: a panel draws up to MAX_PANEL_EXTRAS of
    them beside its leads."""

    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    name: Annotated[Text, Field(max_length=64), AfterValidator(_written), AfterValidator(_one_line)]
    tags: Annotated[Text, Field(max_length=300), AfterValidator(_written)]


def _unique_names(extras: list[Extra]) -> None:
    names = [" ".join(e.name.split()).casefold() for e in extras]
    if len({e.id for e in extras}) != len(extras) or len(set(names)) != len(names):
        raise ValueError("an extra is defined twice: each has one id, one name and one set of tags")


MAX_SCRIPT_PANELS = MAX_PAGES * MAX_PANELS  # a schema ceiling; the budget check decides what one call can write
MAX_PANEL_SFX = 2


class ScriptSfx(Doc):
    """A sound the panel makes; accepting places it in the panel (studio.comic.bubbles) at its
    `size` class, near its `anchor` (a cast ref of the panel; None: the panel's action), turned by
    the hint (degrees) when there is one."""

    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    text: Annotated[Text, Field(max_length=12), AfterValidator(_one_line), AfterValidator(_written)]
    rotation_hint: float | None = Field(None, ge=-45, le=45)
    size: SfxSize = "medium"
    anchor: CastRef | None = None


class PanelScript(Doc):
    """One panel of the panel script (phase 7). Its id is the page panel's: accepting writes it
    into the panel with this id on page `page_id`. `cast_refs`: `lead:<sheet id>` (at most
    MAX_LEADS) and `extra:<extra id>`, in the order their tags join; a line's `speaker_ref` is one
    of them, or none (narration). `continues_from`: an earlier panel of the same scene, shot and
    angle, which phase 14 draws this one from. The tags are English, the lines Korean."""

    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    page_id: uuid.UUID
    order: int = Field(ge=0, lt=MAX_PANELS)
    scene_id: uuid.UUID
    cast_refs: list[CastRef] = Field([], max_length=MAX_LEADS + MAX_PANEL_EXTRAS)
    shot: Shot
    angle: Angle
    action_tags: Annotated[Text, Field(max_length=200)] = ""
    composition: Annotated[Text, Field(max_length=200)] = ""
    visual_tags: Annotated[Text, Field(max_length=300)] = ""
    prose: Annotated[Text, Field(max_length=PROSE[1])] = ""
    outfits: Outfits = Field(default_factory=dict)
    emphasis: float = Field(0.5, ge=0, le=1)
    continues_from: uuid.UUID | None = None
    lines: list[Line] = Field([], max_length=MAX_LINES)
    sfx: list[ScriptSfx] = Field([], max_length=MAX_PANEL_SFX)

    @model_validator(mode="after")
    def _cast(self):
        if len(set(self.cast_refs)) != len(self.cast_refs):
            raise ValueError("a panel names someone twice")
        if self.outfits.keys() - set(self.cast_refs):
            raise ValueError('an outfit must belong to someone in the panel cast')
        if sum(r.startswith("lead:") for r in self.cast_refs) > MAX_LEADS:
            raise ValueError(f"a panel draws at most {MAX_LEADS} leads")
        if sum(r.startswith("extra:") for r in self.cast_refs) > MAX_PANEL_EXTRAS:
            raise ValueError(f"a panel draws at most {MAX_PANEL_EXTRAS} extras")
        if self.continues_from == self.id:
            raise ValueError("a panel cannot continue from itself")
        return self


class CraftChange(Doc):
    """One change script.settle_craft made to a repaired panel script, shown to the person: page
    `page`, panel `panel` (1-based, reading order) had `field` go from `before` to `after`, forced
    by `rule` (craft_report's rule names; `continuation`: its source's shot or angle moved)."""

    panel_id: uuid.UUID
    page: int = Field(ge=1, le=MAX_PAGES)
    panel: int = Field(ge=1, le=MAX_PANELS)
    field: Literal["shot", "angle", "emphasis", "continues_from"]
    before: str | float | None
    after: str | float | None
    rule: Literal["opens_wide", "shots", "close_ups", "dominant", "continuation"]


class PanelsScript(Doc):
    """The third script call's result (phase 7), editable: its scenes, the episode's extras and
    every panel of the split's pages. What it names across objects is checked where it is saved
    (studio.comic.script.check_panels); accepting writes it into the pages (service). `settled`:
    what settle_craft changed in the model's answer, a record the person reads, kept as written."""

    version: Literal[1] = 1
    scenes: list[Scene] = Field(min_length=1, max_length=MAX_SCENES)
    extras: list[Extra] = Field([], max_length=MAX_EXTRAS)
    panels: list[PanelScript] = Field(min_length=1, max_length=MAX_SCRIPT_PANELS)
    source_snapshot_hash: str | None = None
    settled: list[CraftChange] = Field([], max_length=4 * MAX_SCRIPT_PANELS)  # four fields a panel

    @model_validator(mode="after")
    def _unique(self):
        _unique_names(self.extras)
        ids = [o.id for o in (*self.scenes, *self.panels, *(x for p in self.panels for x in (*p.lines, *p.sfx)))]
        if len(ids) != len(set(ids)):
            raise ValueError("an id is used twice")
        return self


class Script(Doc):
    """`Episode.script_json`: the scenes and sheet copies (phase 4), the beats (phase 5), the page
    split (phase 6), the panel script and the extras it defined, once accepted (phase 7)."""

    scenes: list[Scene] = Field([], max_length=MAX_SCENES)
    extras: list[Extra] = Field([], max_length=MAX_EXTRAS)
    sheets: Sheets = Sheets()
    beats: Beats | None = None
    page_split: PageSplit | None = None
    panels: PanelsScript | None = None

    @model_validator(mode="after")
    def _unique(self):
        if len({s.id for s in self.scenes}) != len(self.scenes):
            raise ValueError("a scene id is used twice")
        _unique_names(self.extras)
        return self


# --- phase 22: exports ---------------------------------------------------------------------------

EXPORT_SCHEMA = 2  # Layered wardrobe fields; readers also accept the unchanged version-1 shape.
LEGACY_EXPORT_SCHEMA = 1
ExportFormat = Literal["png", "layered", "pdf", "cbz"]


class ExportFile(Doc):
    path: str  # relative: below the export's folder, or inside the layered archive
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    bytes: int = Field(ge=0)


class ExportManifest(Doc):
    """What an export holds: the episode revision and the hash of the document it was made from,
    and every file with its hash and size. Stored on the export; manifest.json of a layered package."""

    schema_version: int
    episode_revision: int
    document_hash: str
    format: ExportFormat
    files: list[ExportFile]
    overrides: list[str] = []  # attention flags the user exported past, as messages


class LayeredEpisode(Doc):
    """episode.json of a layered package: the episode's own documents (its pages are pages/NNNN.json),
    each artifact id they name with its packaged file (`assets`: id -> path, width, height), the
    stage results current at export (`state`, LayeredState's shape) and, per panel, the images kept
    for rolling back (`layers`: its candidates and every colour match, pass, upscale and mirrored
    copy recorded for it, current or not; export.history)."""

    schema_version: int
    title: str
    revision: int
    settings: dict
    script: dict
    pages: list[str] = Field(min_length=1, max_length=MAX_PAGES)
    assets: dict[int, dict]
    state: dict
    layers: dict[str, list[int]] = {}


class _Stored(BaseModel):
    """A stored record checked for the fields the app reads; the rest it keeps as written."""

    model_config = ConfigDict(extra="allow", allow_inf_nan=False)


class Detected(_Stored):
    """A panel's detection (service: occupancy): bubbles.detect's boxes for one image."""

    image_id: int
    v: int
    size: tuple[int, int]
    faces: list[dict]
    bodies: list[dict]
    errors: dict


class Placed(_Stored):
    """One balloon's placement record (bubbles.place)."""

    attention: list[str]
    explain: dict
    locked: bool


class LayeredColour(Doc):
    panels: dict[str, PanelColour]


class LayeredUnify(Doc):
    result: PanelUnify


class LayeredUpscale(Doc):
    result: PanelUpscale


class LayeredMirror(Doc):
    copy_id: int
    source_id: int


class LayeredPlacement(Doc):
    placements: dict[str, Placed]


class LayeredState(Doc):
    """episode.json's `state`, checked whole before an import stores anything: each stage's
    records in the shape the app writes them (export._package)."""

    colour: dict[str, LayeredColour] = {}
    unify: dict[str, LayeredUnify] = {}
    upscale: dict[str, LayeredUpscale] = {}
    mirror: dict[str, LayeredMirror] = {}
    sizes: dict[int, tuple[int, int]] = {}
    occupancy: dict[str, Detected] = {}
    bubbles: dict[str, LayeredPlacement] = {}
    colour_refs: dict[str, uuid.UUID] = {}
    script: dict[str, dict] = {}
