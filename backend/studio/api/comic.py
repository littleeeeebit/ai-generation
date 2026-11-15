"""/comics: episodes, their render runs, imports, preview SVGs, exports (PNG, layered, PDF, CBZ) and
the layered package's import (studio.comic);
/locations: the location sheets their scenes bind (phase 4); /comic-layouts: the page layout
library (phase 9); /comic-poses: the pose library (phase 16)."""

import asyncio
import io
import json
import shutil
import uuid
from collections import Counter
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse
from PIL import Image, ImageOps
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    ValidationInfo,
    model_validator,
)
from sqlalchemy.exc import IntegrityError

from studio import storage
from studio.comic import (
    cast_stage,
    choice,
    export,
    layouts,
    lettering,
    mica,
    pose_benchmark,
    poses,
    prompts,
    render,
    runner,
    scoring,
    service,
)
from studio.comic.models import (
    DEFAULT_PAGES,
    LEGACY_EXPORT_SCHEMA,
    MAX_CANDIDATES,
    MAX_INDEX,
    MAX_PAGES,
    MAX_PANELS,
    MAX_SCENES,
    Beats,
    EpisodeSettings,
    ExportFormat,
    ExportManifest,
    GeneratedBalloon,
    Page,
    PageSplit,
    PanelCandidates,
    PanelColour,
    PanelsScript,
    PanelUnify,
    PanelUpscale,
    Point,
    Scene,
    Script,
    Text,
    overlaps,
)
from studio.comic.script import BeatsInput, PagesInput, PanelsInput
from studio.jobs.store import Artifact, Episode, Job, Location, PoseEntry, Store, now
from studio.pipelines import cast
from studio.pipelines.anima_base import AnimaRequest, LoraRef, artifact
from studio.pipelines.base import Output
from studio.pipelines.control_extract import ControlExtractRequest
from studio.pipelines.upscale_seedvr2 import missing as seedvr2_missing
from studio.settings import Settings

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
MAX_LOCATION_REFERENCES = 9


class LocationLoras(BaseModel):
    model_config = ConfigDict(extra="forbid")
    anima: list[LoraRef] = Field([], max_length=cast.max_length(AnimaRequest, "loras"))


class LocationPatch(BaseModel):
    """A location sheet's fields, validated as a character sheet's are (api.app.CharacterPatch)."""

    model_config = ConfigDict(extra="forbid")
    name: Title | None = None
    tags: str | None = Field(None, max_length=2000)
    loras: LocationLoras | None = None
    references: list[int] | None = Field(None, max_length=MAX_LOCATION_REFERENCES)  # for the person, never a render
    note: str | None = Field(None, max_length=2000)

    @model_validator(mode="after")
    def _references(self, info: ValidationInfo):
        for i, id in enumerate(self.references or ()):
            artifact(info, id, "image", f"references[{i}]")
        return self


class LocationIn(LocationPatch):
    name: Title


class LocationInfo(BaseModel):
    id: int
    name: str
    tags: str
    loras: dict[str, list[dict]]
    references: list[int]
    note: str
    created_at: datetime
    updated_at: datetime
    warnings: list[str]  # what no longer validates since it was saved: a LoRA file removed, a reference deleted


def lora_warnings(loras: dict, context: dict) -> list[str]:
    """A sheet's Anima LoRAs that no longer validate (a file removed since it was saved)."""
    out = []
    for ref in loras.get("anima", []):
        try:
            LoraRef.model_validate(ref, context=context)
        except ValidationError as e:
            out.append(f"Anima LoRA {ref.get('name')!r}: {e.errors()[0]['msg'].removeprefix('Value error, ')}")
    return out


class EpisodeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Title
    page_count: int = Field(DEFAULT_PAGES, ge=1, le=MAX_PAGES)


class EpisodePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int
    pages: list[dict[str, Any]]
    title: Title | None = None
    settings: EpisodeSettings | None = None  # the lettering limits (the pages are checked against these) and render defaults
    scenes: list[dict[str, Any]] | None = None  # models.Scene; absent keeps the stored ones


class EpisodeStamp(BaseModel):
    stamp: str


class EpisodeSummary(BaseModel):
    id: str
    title: str
    revision: int
    page_count: int
    updated_at: datetime


class CastRevision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int


class CastCounts(CastRevision):
    male: int = Field(ge=0, le=8)
    female: int = Field(ge=0, le=8)


class CastEdit(CastRevision):
    name: Annotated[Text, Field(max_length=100)]
    candidate_count: int = Field(ge=1, le=8)


class CastGenerate(CastRevision):
    request_id: uuid.UUID


class CastPick(CastRevision):
    candidate_id: uuid.UUID
    groups: cast_stage.Groups


class CastRedraw(CastGenerate):
    groups: cast_stage.Groups


class PanelImages(BaseModel):
    """The kept candidate's images, apart (phase 14)."""

    selected_raw_id: int | None
    detailed_id: int | None  # the face detail's image; None when none was drawn
    detail_status: Literal["done", "no_faces", "disabled"] | None  # None: not detailed yet (a run from before phase 14)
    detail_seconds: float | None


class SourceCrop(BaseModel):
    size: list[int]  # the render size it is scaled to
    focus: list[float] | None = None  # the user's point it centres on; None: around the faces
    box: list[int] | None = None  # x0, y0, x1, y1 in the source, once comic.crop chose it
    placed: Literal["focus", "faces", "centre"] | None = None  # how it was chosen (service.crop_box)


class StageContinuation(BaseModel):
    """What a continuing run was drawn from (phase 14; the snapshot's `continuation`)."""

    panel_id: str
    source: int  # the source panel's kept image, detailed when it was
    crop: SourceCrop | None  # None: the source was already the render size
    crop_artifact_id: int | None  # comic.crop's image, once the job made it
    strength: float


class PanelStage(BaseModel):
    status: str  # running | review | accepted | failed | cancelled | stale, as the saved panel reads it
    run_status: str  # the run's own: review or accepted where `status` says the panel changed since
    run_id: str
    job_id: int
    input_hash: str  # what the run rendered
    outputs: list[int]
    error: str | None
    image_hash: str | None  # what the panel's image was rendered from; None for an import
    image_stale: bool  # the saved panel no longer hashes as its image did
    cancelling: bool  # cancel asked; the job stops at its next step
    snapshot: dict | None  # what the run rendered: sheet copies, scene, prompt, LoRAs, seed (service._snapshot)
    candidates: PanelCandidates | None  # phase 13: the run's candidates, scores and the kept one; None before
    resume: list[int] | None  # an interrupted group still current: the candidate indices a resume renders ([]: only scoring)
    images: PanelImages | None  # phase 14: the kept candidate's raw and detailed images; None while nothing is kept
    detail_stale: bool  # the kept image's face detail is not the episode's setting now: Keep it again to redo it
    source_stale: bool  # the panel it continues from is to be detailed again (service.source_stale): wait, then render
    continuation: StageContinuation | None  # what the run drew from; None for a render from its prompt
    phase: Literal["rendering", "scoring", "detailing"] | None  # what a running render is doing
    pose: dict[str, Any] | None  # phase 16: the pose the run took (poses.plan: status, reason, entry, map, transform); None before


class RenderEstimate(BaseModel):
    """What one candidate's render took in this episode, over its latest `samples` (seconds)."""

    low: float
    high: float
    samples: int


class KeepIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int
    candidate_index: int = Field(ge=0, lt=MAX_INDEX)


class Attention(BaseModel):
    target: str  # a panel id
    message: str


class ExportEntry(BaseModel):
    id: str
    format: str
    status: Literal["running", "ready", "failed", "cancelled"]
    page_ids: list[str]  # in sequence
    bytes: int | None  # every file together, once ready (None for a PNG from before phase 22)
    error: str | None
    created_at: datetime
    stale: bool  # a page it holds changed since (another image, frame or line)


class BoundSheet(BaseModel):
    """The episode's copy of a sheet, which its renders resolve from."""

    kind: Literal["character", "location"]
    id: int
    name: str
    tags: str
    loras: list[dict]
    hash: str
    live: Literal["same", "changed", "deleted"]  # the sheet as it is now against the copy


class BeatsRun(BaseModel):
    """The beats stage's latest run (service.start_script)."""

    id: str
    job_id: int
    status: str  # running | review | accepted | stale | failed | cancelled
    error: str | None  # a failed run's reason: the provider's error, or the last refused answer's
    input: BeatsInput  # what it was asked; the form opens with it
    result: Beats | None  # what it returned; on a stale run, not applied
    usage: dict | None  # provider, model and each answered call's seconds and tokens
    warning: str | None  # the local model still held the GPU when the run ended
    cancelling: bool


class ReplacedBeats(BaseModel):
    """Overwritten beats, kept to restore by hand (service._keep_replaced)."""

    source: Literal["written", "generated", "accepted"]  # what they were when overwritten
    at: datetime
    beats: Beats


class SplitRun(BeatsRun):
    """The page split stage's latest run."""

    input: PagesInput
    result: PageSplit | None


class ReplacedSplit(BaseModel):
    source: Literal["written", "generated", "accepted"]
    at: datetime
    split: PageSplit


class PanelsRun(BeatsRun):
    """The panel script stage's latest run."""

    input: PanelsInput
    result: PanelsScript | None
    budget: dict | None  # script.budget: prompt and worst-case answer tokens, and what the provider holds


class ReplacedPanels(BaseModel):
    source: Literal["written", "generated", "accepted"]
    at: datetime
    panels: PanelsScript


class RemovedPage(BaseModel):
    page: int  # its number when it was removed
    panels: int
    images: int


class RemovedPages(BaseModel):
    """Edited pages an accepted split removed, kept to put back (service._accept_split)."""

    id: str
    at: datetime
    pages: list[RemovedPage]


class PlanRemoved(BaseModel):
    page_id: str
    page: int
    edited: bool  # holds work: Accept must name it in `replace`


class SplitPlan(BaseModel):
    """What accepting the split does to the pages (service.split_plan); page numbers 1-based."""

    added: list[int]  # new scaffolds
    rebuilt: list[int]  # pages with no work, remade with the split's panel count
    removed: list[PlanRemoved]


class CraftRow(BaseModel):
    """One manga-craft checklist row of a page (script.craft_report)."""

    rule: Literal["panels", "shots", "opens_wide", "dominant", "close_ups", "sfx", "lines", "tiers", "order", "dominant_area"]
    status: Literal["pass", "fail", "na"]  # na: not judgeable (no scene opens here, under 3 panels, no layout yet)
    value: float | int | list[str] | None  # what was measured
    limit: float | int | list[int] | list[str] | None  # what passes
    refuses: bool  # a failing row refuses the script (check_panels); otherwise a notice


class PageCraft(BaseModel):
    page_id: str
    page: int  # 1-based
    rows: list[CraftRow]


class ScriptView(BaseModel):
    beats: Beats | None
    beats_hash: str | None  # what Accept sends back
    beats_status: Literal["empty", "review", "accepted"]  # accepted: the page split may run from them
    beats_edited: bool  # accepted once, changed since: accept again
    beats_run: BeatsRun | None
    beats_replaced: list[ReplacedBeats]  # newest first, up to service.MAX_REPLACED
    split: PageSplit | None
    split_hash: str | None
    split_status: Literal["empty", "review", "accepted"]  # accepted: the panel script may run from it
    split_edited: bool  # accepted once; it or the beats changed since: accept again
    split_run: SplitRun | None
    split_replaced: list[ReplacedSplit]
    split_errors: list[str]  # why it does not place the beats as they are now (`path: message`)
    split_plan: SplitPlan | None  # None while there is no valid split
    split_removed: list[RemovedPages]  # newest first, up to service.MAX_REMOVED
    panels: PanelsScript | None
    panels_hash: str | None
    panels_status: Literal["empty", "review", "accepted"]  # accepted: written into the pages
    panels_edited: bool  # accepted once; it or the split changed since: accept again
    panels_run: PanelsRun | None
    panels_replaced: list[ReplacedPanels]
    panels_errors: list[str]  # why it cannot be accepted as the split, sheets, limits and pages are now
    panels_plan: list[int] | None  # the pages (1-based) accepting it writes; None while it cannot be
    craft: list[PageCraft]  # the panel script's manga-craft report per split page; [] without both


class LayoutChoice(BaseModel):
    """Jev's or Mica's answer to a page's layout question (studio.comic.choice): what was asked
    (its hashes), what it chose and how sure it was. Confidence and probabilities are the model's
    own, not a measure of the layout's quality."""

    provider: Literal["jev", "mica"]
    question_version: int
    question_hash: str  # of what was sent and the label mapping
    input_hash: str  # of what the question was made from: the page stales the answer when it changes
    choice: str  # L01…L12 or NONE
    layout_id: str  # the library template the label stood for; NONE: the generated layout (gen-…)
    frames: list[list[tuple[float, float]]]  # its frames' polygons in reading order, to apply
    model_requested: str  # the alias asked
    model: str  # the concrete model that answered
    confidence: float
    probabilities: dict[str, float]
    seconds: float
    tokens: dict[str, int | None]


class LayoutAccepted(BaseModel):
    run_id: str
    provider: Literal["jev", "mica"] = "jev"  # absent before phase 12: Jev
    layout_id: str
    choice: str
    question_hash: str
    revision: int


class LayoutStage(BaseModel):
    """A page's layout Choice (service._layouts_view)."""

    source: Literal["jev", "mica", "manual"] | None  # the provider: laid out as its accepted answer; manual: any other layout
    status: Literal["running", "review", "accepted", "failed", "cancelled", "stale"] | None  # None: never asked
    run_id: str | None
    job_id: int | None
    result: LayoutChoice | None
    error: str | None  # why the page has no answer: no key, the provider's failure, nothing to ask
    cancelling: bool
    accepted: LayoutAccepted | None
    provider: Literal["jev", "mica"] | None  # who the current run asks
    runtime: dict[str, Any] | None  # Mica's helper: estimate_mib, baseline_mib, peak_mib, load_seconds, released, …


class ChooserProvider(BaseModel):
    id: Literal["jev", "mica"]
    name: str
    model: str  # the alias asked (Jev) or the pinned build (Mica)
    ready: bool
    why: str | None  # why it cannot be asked: no key, Mica not fetched


class LayoutChooser(BaseModel):
    provider: Literal["jev", "mica"]  # asked unless a run names another: Mica once a comparison adopted it
    model: str
    key_set: bool  # the running backend has TYPESAFE_API_KEY
    providers: list[ChooserProvider]


class ColourRun(BaseModel):
    id: str
    job_id: int | None  # None: nothing to compute, every panel was left as rendered
    status: str  # running | review | failed | cancelled
    error: str | None
    cancelling: bool


class SceneColourView(BaseModel):
    """A scene's colour match (phase 17; service.colour_view)."""

    reference_panel_id: str | None  # the panel its panels are matched to; None: none can be chosen (`error`)
    reference_artifact_id: int | None  # that panel's art now
    reference_by: Literal["user", "accepted", "only"] | None  # picked, the first accepted in reading order, or the only one
    error: str | None  # why a run would refuse: no reference
    strength: float
    run: ColourRun | None  # the scene's latest colour run


class PanelColourView(BaseModel):
    """A panel's colour match (phase 17): what is stored and whether the page may show it."""

    result: PanelColour | None  # the stored match; None: never run
    current: bool  # made for the panel's art, reference and strength as they are now
    planned: Literal["done", "identity", "skipped_mono", "excluded"] | None  # what a run would do now; None: no reference
    required: bool  # colour matching is on and the panel is matched: an export needs it current
    shown_id: int | None  # the image the page draws: the match while current, else the panel's art
    far: bool  # a current match further from its reference than drift (colour.GAP): the editor says so


class PanelUnifyView(BaseModel):
    """A panel's unifying pass (phase 18; service.unify_view)."""

    result: PanelUnify | None  # the stored pass; None: never run
    current: bool  # made from what the page shows before the pass, with the prompt and settings as they are now
    required: bool  # the pass is on and the panel not set to its original: an export needs it current
    active: Literal["unified", "original"]  # the user's choice (settings.unify.original)
    source_id: int | None  # what a run would redraw now: its current colour match, else its art
    error: str | None  # why a run cannot pass it now
    shown_id: int | None  # the image the page draws


class UnifyRun(BaseModel):
    """The episode's latest unifying run and where it is."""

    id: str
    job_id: int
    status: str  # running | review | failed | cancelled
    error: str | None
    cancelling: bool
    targets: list[str]  # its panels, in reading order
    done: int  # of them, passed so far
    at: str | None  # the panel it is redrawing now
    at_source: int | None  # that panel's source image
    settings: dict[str, float] | None  # strength and steps it runs at


class PanelUpscaleView(PanelUpscale):
    """A panel's upscale (phase 21; service.upscale_view): models.PanelUpscale as the page stands now."""

    enabled: bool  # the episode's default, or the panel's override
    current: bool  # the stored upscale was made from this source at this target
    required: bool  # on, needed and not set to its source: an export needs it done
    waits: str | None  # why a run cannot start now: its colour match or pass is not current
    result: PanelUpscale | None  # the stored upscale, current or not
    shown_id: int | None  # the image the page draws: the upscale while done, current and active, else the source


class UpscaleRun(BaseModel):
    """The episode's latest upscale run and where it is."""

    id: str
    job_id: int
    status: str  # running | review | failed | cancelled
    error: str | None
    cancelling: bool
    targets: list[str]  # its panels, in reading order
    done: int  # of them, upscaled so far
    at: str | None  # the panel it is upscaling now


class BalloonArtRun(BaseModel):
    id: str
    job_id: int
    status: str
    error: str | None
    targets: list[str]
    done: int
    cancelling: bool


class Detection(BaseModel):
    box: tuple[float, float, float, float]  # x0, y0, x1, y1 as fractions of the image
    score: float
    # Phase 19.5, faces only: the tagger's identifying tags (staging.face_tags) with their
    # probabilities, and the cast ref the face is identified as (staging.identify), or None.
    tags: dict[str, float] = {}
    identified: str | None = None


class Detected(BaseModel):
    size: tuple[int, int]  # the image's pixels
    faces: list[Detection]
    bodies: list[Detection]
    errors: dict[str, str]  # faces | bodies -> why that detector could not run
    tag_error: str | None = None  # why no face could be identified (no tagger, or it failed)
    tag_seconds: list[float] = []  # what tagging each face took (Tagger.last_seconds)


class PanelOccupancy(BaseModel):
    """What balloons avoid in a panel (phase 19; service.bubbles_view)."""

    image_id: int | None  # the image the page shows for it
    detected: Detected | None  # its detection of that image; None: not detected yet
    uncertain: str | None  # why the detection may miss something (bubbles.occupancy); None: complete
    people: int  # who the panel names (poses.head_count)


class PanelStaging(BaseModel):
    """Whether a panel's art follows its scene's staging (phase 19.5; service.staging_view)."""

    status: Literal["not_staged", "staged", "reversed", "unverified"]
    staging: list[str]  # the staged people it draws, right to left
    order: list[str | None]  # its shown faces, left to right: who each is identified as
    reason: str | None  # why it reads reversed or unverified
    message: str | None  # the reason, with its page and panel
    kept: bool  # Keep as drawn, for the image it holds
    attention: Literal["staging_reversed", "staging_unverified"] | None  # a notice, never blocking


class PanelMirror(BaseModel):
    copy_id: int  # the mirrored copy of the panel's image (a comic.mirror artifact)
    current: bool  # the copy is of the image the panel holds now; else mirroring again makes one


class Placement(BaseModel):
    """A balloon's latest placement (bubbles.place)."""

    cost: float
    attention: list[Literal["unknown_speaker", "collision", "overflow", "uncertain_detection"]]
    explain: dict[str, Any]  # the energy's terms (face, body, bubble, tail, reading), cost, px, fits, clean, speaker, detection
    px: float  # the font size it was sized at
    anchor: list[float] | None  # its tail's anchor on the page (px); None: no tail
    locked: bool  # kept where the user put it


class PagePlacement(BaseModel):
    status: Literal["none", "current", "stale"]  # stale: the page no longer hashes as it was placed
    run_id: str | None
    placements: dict[str, Placement]  # bubble or sound id -> its record; empty lines and sounds left out
    outdated: bool = False  # placed under older rules (bubbles.VERSION): the editor places it again on open


class BubblesRun(BaseModel):
    """The episode's latest placement run."""

    id: str
    job_id: int | None  # None: placed on the request, nothing to detect
    status: str  # running | review | failed | cancelled
    error: str | None
    attention: str | None  # how many balloons it flagged
    cancelling: bool
    targets: list[str]  # its pages
    done: int  # detections made
    steps: int  # detections planned


class EpisodeDoc(BaseModel):
    id: str
    title: str
    revision: int
    created_at: datetime
    updated_at: datetime
    settings: EpisodeSettings
    pages: list[dict[str, Any]]  # studio.comic.models.Page
    scenes: list[Scene]
    cast: list[cast_stage.Slot] | None  # None: the episode still uses the existing sheet picker
    sheets: list[BoundSheet]
    panels: dict[str, PanelStage]  # panel id -> its current render run
    script: ScriptView
    attention: list[Attention]  # what reconciling found that the user should decide or know
    exports: list[ExportEntry]
    layouts: dict[str, LayoutStage]  # page id -> its layout Choice and provenance; pages with neither left out
    layout_chooser: LayoutChooser
    render_estimate: RenderEstimate | None  # one candidate's render time so far (on moss_page one page's); None before any
    scorer_missing: str | None  # why more than one candidate cannot be rendered (no scorer), or None
    colour_scenes: dict[str, SceneColourView]  # scene id -> its colour match
    colour: dict[str, PanelColourView]  # panel id -> its colour match; panels with no art or no scene left out
    unify: dict[str, PanelUnifyView]  # panel id -> its unifying pass; the same panels as `colour`
    unify_run: UnifyRun | None
    balloon_art_run: BalloonArtRun | None
    unify_estimate: RenderEstimate | None  # one panel's pass so far; None before any
    upscale: dict[str, PanelUpscaleView]  # panel id -> its upscale (phase 21); panels with no art left out
    upscale_run: UpscaleRun | None
    upscale_estimate: RenderEstimate | None  # one panel's upscale so far; None before any
    bubbles: dict[str, PagePlacement]  # page id -> its balloon placement (phase 19)
    bubbles_run: BubblesRun | None
    occupancy: dict[str, PanelOccupancy]  # panel id -> what was detected in the image the page shows
    staging: dict[str, PanelStaging]  # panel id -> its staging check (phase 19.5); panels with no art left out
    mirror: dict[str, PanelMirror]  # panel id -> its mirrored copy; panels never mirrored left out
    run: "EpisodeRun | None"  # phase 23: the episode's latest run to the end (or through its gates)


class ComparisonIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    corpus_id: str = "v1"


class JudgmentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    judgment: Literal["better_a", "better_b", "equal", "neither"]


class JudgmentsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[JudgmentIn] = Field(min_length=1, max_length=1000)


class AdoptIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    report_hash: str


class ComparisonSide(BaseModel):
    choice: str | None  # the label it chose; None: no answer (a failure, whose text stays hidden)
    frames: list[list[tuple[float, float]]] | None  # the chosen layout's frames, reading order


class ComparisonItem(BaseModel):
    """A disagreeing corpus item, blind: A and B are Jev and Mica in an order drawn per item."""

    id: str
    kind: str  # dialogue, action, quiet, reveal, against (written against every usual layout)
    panels: int
    page_intent: dict[str, Any]  # exactly what both were sent about the page
    a: ComparisonSide
    b: ComparisonSide
    judgment: Literal["better_a", "better_b", "equal", "neither"] | None
    a_provider: Literal["jev", "mica"] | None = None  # only once every disagreement is judged
    b_provider: Literal["jev", "mica"] | None = None


class Comparison(BaseModel):
    """A layout Choice comparison (studio.comic.choice): Jev and local Mica on the same frozen
    corpus. Agreement is exact top-1 equality over all `count` items, failures disagreeing."""

    id: str
    job_id: int | None
    corpus_id: str
    corpus_hash: str
    question_version: int
    count: int
    status: Literal["running", "needs_review", "adopted", "retained_jev", "failed"]
    error: str | None
    jev_model: str  # the alias asked; metrics.models has the concrete ones that answered
    mica_model: str
    mica_revision: str
    quant: str
    runtime_hash: str
    memory: dict[str, Any]  # Mica's helper: estimate_mib, baseline_mib, peak_mib, total_mib, fits, released, load_seconds
    adoption: dict[str, Any] | None  # {provider, model, report_hash, runtime_hash, at}
    created_at: str
    threshold: int  # percent
    metrics: dict[str, Any] | None  # count, needed, agreements, agreement_rate, failed, failures (null until revealed), latency, models
    judged: int
    revealed: bool  # every disagreement judged, or none can be (choice.judgeable)
    judgeable: bool
    items: list[ComparisonItem]  # the disagreements
    adoptable: bool
    why_not: list[str]
    report_hash: str  # what adopt names


class ComparisonSummary(BaseModel):
    id: str
    corpus_id: str
    status: str
    created_at: str
    count: int
    agreements: int | None
    error: str | None


class ComparisonsOut(BaseModel):
    current: Literal["jev", "mica"]  # the provider layout runs ask unless they name another
    corpora: list[str]
    comparisons: list[ComparisonSummary]
    mica: dict[str, Any]  # ready, why, model, revision, quant, runtime_hash
    jev: dict[str, Any]  # ready, model


class RunIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int
    request_id: str = Field(min_length=1, max_length=64)  # a client UUID: a repeat returns the same run
    stage: Literal["render", "beats", "pages", "panels", "layout", "colour", "unify", "upscale", "bubbles", "mirror", "balloon_art"]
    bubble_ids: list[str] | None = Field(None, min_length=1, max_length=MAX_PAGES * MAX_PANELS * 8)
    panel_ids: list[str] | None = Field(None, min_length=1, max_length=MAX_PAGES * MAX_PANELS)  # render: one panel per run; unify, upscale, mirror: the panels
    page_ids: list[str] | None = Field(None, min_length=1, max_length=MAX_PAGES)  # layout: the pages to ask about; bubbles: to place
    scene_ids: list[str] | None = Field(None, min_length=1, max_length=MAX_SCENES)  # colour: the scenes to match
    provider: Literal["jev", "mica"] | None = None  # layout: who to ask; None: the current one (LayoutChooser.provider)
    input: dict[str, Any] | None = None  # beats: script.BeatsInput; pages: script.PagesInput; panels: script.PanelsInput
    candidate_count: int | None = Field(None, ge=1, le=MAX_CANDIDATES)  # render: None takes the episode's setting
    resume: bool | None = None  # render: true finishes the panel's interrupted candidates instead of starting new ones
    mirror: bool | None = None  # mirror (phase 19.5): true shows the panels mirrored, false as drawn

    @model_validator(mode="after")
    def _stage(self):
        kind = {"render": "panel_ids", "unify": "panel_ids", "upscale": "panel_ids", "mirror": "panel_ids", "layout": "page_ids", "bubbles": "page_ids",
                "colour": "scene_ids", "balloon_art": "bubble_ids"}.get(self.stage, "input")  # fmt: skip
        if any((getattr(self, f) is not None) != (f == kind) for f in ("panel_ids", "page_ids", "scene_ids", "bubble_ids", "input")):
            raise ValueError("a render, unify, upscale or mirror run names panel_ids, a layout or bubbles run page_ids, a colour run scene_ids, "
                             "a script run its input, and none the others")  # fmt: skip
        if (self.mirror is None) != (self.stage != "mirror"):
            raise ValueError("a mirror run, and only it, says whether to mirror (mirror: true or false)")
        if self.stage == "render" and len(self.panel_ids) != 1:
            raise ValueError("a render run names one panel")
        if self.stage != "render" and (self.candidate_count is not None or self.resume):
            raise ValueError("only a render run takes candidate_count or resume")
        if self.resume and self.candidate_count is not None:
            raise ValueError("a resume renders the interrupted group's own candidates: no candidate_count")
        return self


class InteriorIn(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    expected_revision: int
    polygon: list[Point] = Field(min_length=3, max_length=512)


class BeatsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int
    beats: dict[str, Any] | None  # studio.comic.models.Beats; null removes them


class SplitIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int
    split: dict[str, Any] | None  # studio.comic.models.PageSplit; null removes it


class PanelsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int
    panels: dict[str, Any] | None  # studio.comic.models.PanelsScript; null removes it


class RestoreIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int


class RunOut(BaseModel):
    run_id: str
    job_id: int | None  # None: nothing to compute (a colour run leaving every panel as rendered, a placement with every panel detected)
    revision: int


# --- the episode run (phase 23, studio.comic.runner)

ALL_FORMATS: list[ExportFormat] = ["png", "layered", "pdf", "cbz"]


class RunPreflightIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    formats: list[ExportFormat] = Field(default_factory=lambda: list(ALL_FORMATS), min_length=1, max_length=4)
    input: BeatsInput | None = None  # the situation, leads and locations; None: the latest beats run's
    layout_provider: Literal["jev", "mica"] | None = None  # None: the adopted one (LayoutChooser.provider)

    @model_validator(mode="after")
    def _formats(self):
        if len(set(self.formats)) != len(self.formats):
            raise ValueError("a format is named twice")
        return self


class RunToEndIn(RunPreflightIn):
    expected_revision: int
    request_id: str = Field(min_length=1, max_length=64)  # a client UUID: a repeat returns the same run
    mode: Literal["review", "to_end"] = "review"  # review pauses at each gate in review; to_end accepts them
    target: Literal["export"] = "export"


class RunRevisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int


class RunEstimate(BaseModel):
    """Seconds, as a range: the sum of `parts` (stage -> [low, high])."""

    low: float
    high: float
    parts: dict[str, list[float]]


class StageRun(BaseModel):
    stage: str
    status: Literal["pending", "running", "review", "done", "skipped", "stopped", "cancelled", "interrupted"]
    run_ids: list[str]  # the stage runs it started, in order (each in the episode's runs)
    job_ids: list[int]
    attempts: int
    seconds: float
    note: str | None
    started_at: datetime | None
    finished_at: datetime | None
    exports: dict[str, str]  # export: format -> export id


class RunAttention(BaseModel):
    stage: str
    target: str | None  # a panel or page id
    message: str
    blocking: bool  # true: the run stopped here until it is repaired; false: a notice


class EpisodeRun(BaseModel):
    id: str
    request_id: str
    mode: Literal["review", "to_end"]
    target: str
    formats: list[str]
    input: dict[str, Any] | None
    layout_provider: str | None
    status: Literal["running", "paused", "stopped", "done", "cancelled", "interrupted"]
    current_stage: str | None
    stage_runs: list[StageRun]
    attention: list[RunAttention]
    estimate: RunEstimate
    actual_metrics: dict[str, Any]  # seconds, wall_seconds, per-stage seconds and every job it queued
    passed: list[str]  # the gates passed in this run
    start_revision: int
    resumed_revision: int | None
    created_at: datetime
    updated_at: datetime
    finished_at: datetime | None
    error: str | None
    cancelling: bool


class RunPreflightOut(BaseModel):
    blocking: list[str]  # what stops a run from starting
    notices: list[str]  # what it runs with and what it lists without stopping
    counts: dict[str, int]
    defaults: dict[str, Any]
    providers: dict[str, str]  # script, layout
    estimate: RunEstimate
    disk: dict[str, int]  # free_bytes, need_bytes


class RunToEndOut(BaseModel):
    run_id: str
    status: str
    current_stage: str | None
    estimate: RunEstimate


EpisodeDoc.model_rebuild()


class LayoutAcceptItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    page_id: str
    question_hash: str  # the answer's, as read: a newer answer is not accepted unseen


class AcceptIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int
    run_id: str | None = None  # render: the run; beats, pages, panels, layout: unused
    input_hash: str = ""  # render: the run's input hash; a script stage: the beats_hash, split_hash or panels_hash read; layout: unused
    replace: list[str] = Field([], max_length=MAX_PAGES)  # pages: the edited pages it may remove (split_plan)
    layouts: list[LayoutAcceptItem] = Field([], max_length=MAX_PAGES)  # layout: the answers to accept, already applied and saved


class PreviewIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    page: dict[str, Any]  # a draft page; its panels' images are the stored ones
    pages: list[dict[str, Any]] | None = None  # every draft page (a derived staging reads them all); absent: the stored ones
    scenes: list[dict[str, Any]] | None = None  # the draft scenes; absent: the stored ones
    settings: EpisodeSettings | None = None  # the draft settings (colour mode, expansion); absent: the stored ones


class HybridCorrectionPreview(BaseModel):
    name: str
    prompt: str
    loras: list[dict]


class HybridPreview(BaseModel):
    prompt: str
    size: tuple[int, int]
    corrections: list[HybridCorrectionPreview]


class Resolved(BaseModel):
    """A draft panel's render request as a render would send it (service.resolved)."""

    prompt: str | None  # None with an error; with expansion, the locked tags the LLM expands after
    loras: list[dict]
    error: str | None  # why it cannot render as it stands (no prompt, over the LoRA cap, a missing sheet)
    colour_mode: Literal["colour", "monochrome"]  # the panel's own when set, else the episode's
    removed_tags: list[str]  # the colour tags monochrome takes out; an expansion's are known after its render
    expand: bool  # an LLM expands the prompt as the job runs; monochrome filters that again
    render_size: tuple[int, int]  # the pixels a render makes for the frame's bounding box (service.render_size)
    ratio_clamped: bool  # the box is past 4:1 (1:4): the render is that, and the frame shows a crop of it
    source_id: int | None  # phase 14: the image a continuation is drawn from (service.source); None renders from the prompt
    source_error: str | None  # why the panel it continues from cannot be drawn from now (a render refuses it)
    # Phase 16: the pose a render would take now (poses.plan; `keypoints`: each person's body, fitted
    # to the render size), and why a render refuses it (a pinned entry gone or changed, too many controls).
    pose: dict[str, Any]
    pose_error: str | None
    # Phase 19.5: the staging sentence ending the prompt (after any expansion), and why a panel
    # drawing two staged people has none (their hair tags cannot tell them apart).
    hint: str | None = None
    hint_note: str | None = None
    hybrid: HybridPreview | None = None


class RefreshIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int
    scene_ids: list[str] | None = None  # the locations of these scenes
    lead_ids: list[int] | None = None  # these characters; neither given: every sheet the episode holds
    apply: bool = False  # False: only say what would change
    review: str | None = None  # with apply: the `review` the preview returned; 409 when a sheet changed since


class SheetChange(BaseModel):
    kind: Literal["character", "location"]
    id: int
    name: str
    renders: bool  # what a render reads changed (not only the name)


class Affected(BaseModel):
    panel_id: str
    page: int  # 1-based
    panel: int  # reading order, 1-based


class RefreshOut(BaseModel):
    changes: list[SheetChange]
    warnings: list[str]
    affected: list[Affected]  # panels that read stale once the refresh is applied
    revision: int
    review: str  # a digest of the copies this refresh writes; apply sends it back


class Lettered(BaseModel):
    """How a bubble or an SFX of the preview is lettered, in page pixels. Bubble geometry is in
    its unrotated frame; `rotation` turns it about the centre of `box`."""

    id: str
    kind: Literal["bubble", "sfx"]
    box: tuple[float, float, float, float]  # x, y, w, h as drawn: a bubble may have grown to fit
    rotation: float
    interior: tuple[float, float, float, float] | None  # where a bubble's text may go
    line_boxes: list[tuple[float, float, float, float]]  # each line's 1 em box
    font_id: str
    font_px: float
    overflow: bool  # fits at no size down to lettering.MIN_PX: an export refuses the page
    grown: bool  # drawn larger than its stored box, within its panel, to fit


class PreviewOut(BaseModel):
    svg: str
    balloon_art: dict[str, GeneratedBalloon | None]  # bubble id -> artwork validated for this draft
    input_hashes: dict[str, str]  # panel id -> the draft panel's input hash, as service.input_hash
    resolved: dict[str, Resolved]  # panel id -> its request as a render would send it
    objects: list[Lettered]  # every bubble and SFX that draws text
    font_manifest_hash: str  # the bundled fonts the SVG was lettered with
    problems: list[str]  # what a save would refuse about the frames (overlaps); the SVG draws them anyway


class ExportIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int
    request_id: Annotated[str, StringConstraints(min_length=1, max_length=100)]  # a repeat returns its export
    format: ExportFormat
    page_ids: list[str] | None = Field(None, min_length=1, max_length=MAX_PAGES)  # None: every page
    # Export past the attention flags preflight lists (recorded in the manifest); never past a blocking reason.
    override_attention: bool = False


class ExportStarted(BaseModel):
    export_id: str
    status: Literal["running", "ready", "failed", "cancelled"]
    revision: int


class ExportFileOut(BaseModel):
    name: str | None  # what it downloads as
    page_id: str | None  # a PNG's page
    bytes: int | None
    sha256: str | None
    download_url: str


class ExportStatus(ExportEntry):
    download_url: str | None  # the one file; None while running, or for several pages' PNGs (each file has its own)
    files: list[ExportFileOut]
    overrides: list[str]
    manifest: ExportManifest | None  # None while running, and for a PNG from before phase 22


class PreflightIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    format: ExportFormat
    page_ids: list[str] | None = Field(None, min_length=1, max_length=MAX_PAGES)


class PreflightOut(BaseModel):
    blocking: list[str]  # what stops the export
    attention: list[str]  # what an export goes past only with override_attention
    estimate_bytes: int | None  # a layered package's size, about; None for the other formats


class ImportOut(BaseModel):
    episode_id: str
    revision: int
    warnings: list[str]


class LayoutSource(BaseModel):
    dataset: str
    revision: str
    row: int  # in the pinned annotations.json
    half: int  # 0: the row's first width1 pixels, 1: the rest


class LayoutPanel(BaseModel):
    order: int  # reading order, as the dataset lists the frames
    polygon: list[tuple[float, float]]  # a rectangle, clockwise from the top left, page fractions
    area_rank: int  # 1: the largest
    area: float  # share of the panels' area
    ratio: float  # w/h in page pixels
    text_capacity: int  # default balloons it holds (layouts.BALLOON, TEXT_SHARE)


class LayoutFeatures(BaseModel):
    count: int
    rows: list[int]  # frames per row, in reading order
    emphasis_index: float  # the largest panel's share of the panels' area
    main: int  # the largest panel's order
    main_shape: Literal["wide", "square", "tall"]
    text_capacity: int
    order: Literal["rtl", "review"]  # review: only column reading explains the dataset's order


class LayoutTemplate(BaseModel):
    """A page layout of the library (studio.comic.layouts): geometry derived from MangaZero's
    frame boxes by their envelope, never the source page's own margins."""

    id: str
    version: int
    source: LayoutSource
    duplicates: list[tuple[int, int]]  # [row, half] of every other half with this geometry
    normalization: Literal["frame-envelope"]
    border: bool
    bleed: bool
    panels: list[LayoutPanel]
    features: LayoutFeatures
    description: str


class CandidatesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    page_id: str
    expected_revision: int  # the ranking reads the stored page: save first


class Candidate(BaseModel):
    layout_id: str
    score: float  # lower is better: the parts weighted by layouts.WEIGHTS (layouts.score)
    parts: dict[str, float]  # each mismatch, 0–1
    template: LayoutTemplate


class GeneratedLayout(BaseModel):
    """A layout made for the page from its intent (layouts.fallback), never a library id."""

    id: str  # gen-…
    provenance: Literal["generated"]
    border: bool
    bleed: bool
    panels: list[LayoutPanel]
    features: LayoutFeatures
    description: str


class CandidatesOut(BaseModel):
    question_hash: str  # the page intent, the library and the shortlist: what a layout Choice is asked
    manifest_hash: str  # "" when nothing was imported
    intent: dict[str, Any]  # count, shots, written lines, emphasis and people per panel, in reading order
    matching: int  # templates passing the filter; the shortlist is the best of them
    candidates: list[Candidate]  # at most layouts.SHORTLIST, by score then id
    fallback: GeneratedLayout


class LayoutPage(BaseModel):
    items: list[LayoutTemplate]
    total: int  # matching the filters
    manifest_hash: str  # "" when nothing was imported
    import_counts: dict[str, Any] | None  # rows, halves, retained, dropped by reason, layouts
    source: dict[str, Any] | None  # the pinned file: dataset, revision, sha256, licence


class PoseBucket(BaseModel):
    id: str
    label: str
    shot: str
    persons: int  # how many the prompts ask for; the annotation records who is actually there


class PoseSample(BaseModel):
    id: str  # <bucket>-<nn>
    bucket: str
    index: int
    prompt: str
    seed: int
    ratio: str
    artifact_id: int | None  # None until generated
    width: int | None
    height: int | None
    annotation: pose_benchmark.Annotation | None
    annotation_version: int  # a save names the one it read (409)
    reviewed: bool
    review: bool  # in the fixed sample checked by eye before freezing
    split: Literal["calibration", "test"] | None  # None until frozen


class PoseJob(BaseModel):
    job_id: int
    status: str
    progress: float
    error: str | None


class PoseCounts(BaseModel):
    samples: int
    generated: int
    annotated: int
    persons: int
    reviewed: int
    review: int


class PoseFrozen(BaseModel):
    at: str
    corpus_hash: str  # of every sample's prompt, seed, ratio and image sha256
    annotations_version: str  # of every annotation


class PoseCandidateInfo(BaseModel):
    id: str
    name: str
    fetch: str | None
    missing: str | None  # why it cannot run now (not fetched, or excluded with its evidence)
    excluded: bool  # excluded by the inventory, whatever is installed


class PoseCandidateRow(BaseModel):
    """A candidate in the report, from its latest run on the frozen hashes."""

    id: str
    name: str
    status: Literal["done", "running", "excluded", "failed", "cancelled", "not_run"]
    run_id: str | None
    exclusion_reason: str | None
    error: str | None
    threshold: float | None  # calibrated on the calibration images, frozen with the run
    person_recall: float | None
    pck: float | None
    usable_recall: float | None
    usable: int | None
    persons: int | None
    false_persons: int | None
    invisible_drawn: float | None
    keypoint_only: dict[str, Any] | None  # pck, usable_recall … reading the ground-truth boxes
    bucket_metrics: dict[str, dict[str, Any]] | None
    p50: float | None  # seconds per image
    p95: float | None
    load_seconds: float | None
    peak_ram_mib: int | None  # above the process's baseline
    peak_vram_mib: int | None  # None: CPU only
    hashes: dict[str, str] | None  # each file's sha256 as the run read it
    manifest: dict[str, Any]  # source, licence, preprocess, pins
    fits: bool | None  # within the memory and latency limits (done runs only)


class PoseReport(BaseModel):
    rule_version: int
    corpus_hash: str
    annotations_version: str
    split: dict[str, int]
    selected_id: str
    mode: Literal["automatic", "assisted", "unqualified"]
    reason: str
    limits: dict[str, float]
    candidates: list[PoseCandidateRow]
    report_hash: str


class PoseBenchmarkOut(BaseModel):
    """The anime pose benchmark (studio.comic.pose_benchmark)."""

    id: str
    corpus_id: str
    revision: int  # freeze names the one it read (409)
    created_at: datetime
    status: Literal["collecting", "frozen"]
    buckets: list[PoseBucket]
    samples: list[PoseSample]
    generation: PoseJob | None  # the latest comic.pose_samples job
    runs_job: PoseJob | None  # the latest comic.pose_bench job
    counts: PoseCounts
    blockers: list[str]  # what stops a freeze
    frozen: PoseFrozen | None
    candidates: list[PoseCandidateInfo]
    report: PoseReport | None  # None until frozen


class PoseBenchmarkSummary(BaseModel):
    id: str
    corpus_id: str
    status: Literal["collecting", "frozen"]
    created_at: datetime


class PoseBenchmarkIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    corpus_id: str = "v1"


class PoseAnnotationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int
    annotation: dict[str, Any]  # pose_benchmark.Annotation; 422 names each error


class PoseReviewIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reviewed: bool
    expected_version: int  # the annotation version that was checked; 409 when it changed since


class PoseFreezeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int


class PoseRunsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    candidate_ids: list[str] = Field(min_length=1, max_length=len(pose_benchmark.CANDIDATES))


class PoseRunDetail(BaseModel):
    """One run's per-sample predictions (OpenPose body, fractions) and their scoring."""

    id: str
    candidate_id: str
    status: str
    summary: dict[str, Any]
    samples: dict[str, Any]  # sample id -> {people, given, seconds, eval, eval_given}


class PoseExtractIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    episode_id: str
    source_artifact_id: int
    panel_id: str | None = None  # the panel the image is of: its tags are suggested


class PoseExtractOut(BaseModel):
    job_id: int  # comic.pose_capture; its control artifact holds the points found
    extractor: dict[str, Any]  # poses.EXTRACTOR: mode assisted means the points are always previewed and corrected
    suggested: poses.Tags | None  # the panel's shot, action tags and head count, to confirm


class PoseCaptureIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    episode_id: str
    source_artifact_id: int
    extraction_id: int | None = None  # the preview's map the points came from; None: placed by hand
    keypoints: list[dict[str, Any]] = Field(max_length=poses.MAX_PEOPLE)  # control.extract's people
    tags: poses.Tags


class PoseChangeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int
    keypoints: list[dict[str, Any]] | None = Field(None, max_length=poses.MAX_PEOPLE)  # corrected points: a new map
    tags: poses.Tags | None = None


class PoseEntryOut(BaseModel):
    """An entry of the pose library (studio.comic.poses)."""

    id: str
    revision: int  # a change names the one it read (409)
    episode_id: str
    source_artifact_id: int
    extractor: dict[str, Any]  # poses.EXTRACTOR with the extraction's map id, or {id: manual}
    keypoints: list[dict[str, Any]]  # control.extract's people, fractions of the source
    shot: str
    action_tags: list[str]
    head_count: int
    control_artifact_id: int  # this revision's map; an older revision's stays with the renders that used it
    corrected: bool
    width: int  # the source's pixels
    height: int
    created_at: datetime
    updated_at: datetime


def _422(e: ValidationError) -> HTTPException:
    return HTTPException(422, json.loads(e.json(include_url=False)))


def _mirrored(path) -> Image.Image:
    """The image at `path`, mirrored left to right (phase 19.5)."""
    with Image.open(path) as im:
        return ImageOps.mirror(im.convert("RGB"))


def router(settings: Settings) -> APIRouter:
    r = APIRouter(prefix="/comics", tags=["comics"])
    episode_writers: Counter[str] = Counter()

    async def writing_episode(id: str):
        # Request-based writers must be visible before their first await, until they finish or fail.
        episode_writers[id] += 1
        try:
            yield
        finally:
            episode_writers[id] -= 1
            if not episode_writers[id]:
                del episode_writers[id]

    def store(request: Request) -> Store:
        return request.app.state.store

    def episode(request: Request, id: str) -> Episode:
        ep = store(request).get(Episode, id)
        if ep is None:
            raise HTTPException(404, "episode not found")
        return ep

    def view(request: Request, ep: Episode) -> dict:
        return {**service.view(store(request), ep, mica.missing(settings), scoring.missing(settings)), "run": run_view(runner.latest(ep))}

    def run_view(run: dict | None) -> dict | None:
        return run and {**run, "cancelling": run["status"] == "running" and run.get("cancel_requested", False)}

    def runs_of(request: Request) -> runner.Runner:
        return request.app.state.runner

    def call(fn, *a):
        try:
            return fn(*a)
        except service.Conflict as e:
            raise HTTPException(409, str(e))
        except service.Invalid as e:
            raise HTTPException(422, e.args[0])  # a message, or field errors (service._paths)
        except ValidationError as e:
            raise _422(e)

    @r.get("", response_model=list[EpisodeSummary])
    async def list_episodes(request: Request):
        return [
            {**e.model_dump(), "page_count": len(json.loads(e.pages_json))} for e in store(request).episodes()
        ]

    @r.post("", response_model=EpisodeDoc, status_code=201)
    async def create_episode(body: EpisodeIn, request: Request):
        ep = service.create(store(request), body.title, body.page_count)
        return view(request, ep)

    @r.post("/import", response_model=ImportOut, status_code=201)
    async def import_episode(request: Request, file: UploadFile):
        """A layered package (an export) as a new episode: the archive and the import itself are
        checked whole before anything is stored (export.rehearse); its images become the new
        episode's assets, their ids remapped. An import that fails once storing began takes back
        what it stored: the images, their files and their jobs."""
        if file.size is not None and file.size > export.MAX_ARCHIVE_BYTES:
            raise HTTPException(413, f"the archive is over {export.MAX_ARCHIVE_BYTES // 1024**3} GB")
        try:
            pkg = await asyncio.to_thread(export.read_package, file.file)
            export.rehearse(store(request), pkg)
        except export.Rejected as e:
            raise HTTPException(422, str(e))
        new_id, ids = str(uuid.uuid4()), {}
        try:
            for old, a in sorted(pkg.episode.assets.items()):
                image = await asyncio.to_thread(lambda name=a["path"]: Image.open(io.BytesIO(pkg.read(name))))
                params = {"filename": a["path"].rsplit("/", 1)[-1], "kind": a.get("kind", "image")}
                art, _ = await request.app.state.queue.upload(
                    Output(image=image, seed=None, params=params, kind=a.get("kind", "image")),
                    pipeline="comic.import", request={**params, "episode_id": new_id, "package": pkg.manifest.document_hash}, tag=False,
                )  # fmt: skip
                ids[old] = art.id
            ep, warnings = call(export.build, store(request), new_id, pkg, ids)
        except BaseException:
            unimport(store(request), new_id)
            raise
        return {"episode_id": ep.id, "revision": ep.revision, "warnings": warnings}

    def unimport(s: Store, episode_id: str) -> None:
        """Take back what a failed import stored: each comic.import job naming its episode, the
        image the job saved and that image's file."""
        for job in s.jobs("queued", "running", "done", "failed", "cancelled"):
            if job.pipeline == "comic.import" and json.loads(job.request_json).get("episode_id") == episode_id:
                for art in s.job_artifacts(job.id):
                    (settings.data_dir / art.path).unlink(missing_ok=True)
                    s.delete(Artifact, art.id)
                s.delete(Job, job.id)

    @r.get("/{id}", response_model=EpisodeDoc)
    async def get_episode(id: str, request: Request):
        """The episode with its ended runs reconciled against their jobs and saved images."""
        return view(request, service.reconcile(store(request), cast_stage.reconcile(store(request), episode(request, id))))

    @r.get("/{id}/stamp", response_model=EpisodeStamp)
    def episode_stamp(id: str, request: Request):
        """A cheap token that changes whenever the episode's view can (Store.episode_stamp): a running
        run or cast draw polls this and reads the whole episode, seconds of work, only on a change."""
        stamp = store(request).episode_stamp(id)
        if stamp is None:
            raise HTTPException(404, "episode not found")
        return {"stamp": stamp}

    @r.patch("/{id}/cast", response_model=EpisodeDoc)
    async def cast_counts(id: str, body: CastCounts, request: Request):
        return view(request, call(cast_stage.counts, store(request), request.app.state.queue, episode(request, id),
                                  body.expected_revision, body.male, body.female))

    @r.patch("/{id}/cast/{slot_id}", response_model=EpisodeDoc)
    async def cast_edit(id: str, slot_id: str, body: CastEdit, request: Request):
        return view(request, call(cast_stage.update, store(request), episode(request, id), body.expected_revision,
                                  slot_id, body.name, body.candidate_count))

    @r.post("/{id}/cast/{slot_id}/remove", response_model=EpisodeDoc)
    async def cast_remove(id: str, slot_id: str, body: CastRevision, request: Request):
        return view(request, call(cast_stage.remove, store(request), request.app.state.queue, episode(request, id),
                                  body.expected_revision, slot_id))

    @r.post("/{id}/cast/{slot_id}/generate", response_model=EpisodeDoc)
    async def cast_generate(id: str, slot_id: str, body: CastGenerate, request: Request):
        return view(request, call(cast_stage.generate, store(request), request.app.state.queue, episode(request, id),
                                  body.expected_revision, slot_id, body.request_id))

    @r.post("/{id}/cast/{slot_id}/pick", response_model=EpisodeDoc)
    async def cast_pick(id: str, slot_id: str, body: CastPick, request: Request):
        return view(request, call(cast_stage.pick, store(request), episode(request, id), body.expected_revision,
                                  slot_id, body.candidate_id, body.groups))

    @r.post("/{id}/cast/{slot_id}/redraw", response_model=EpisodeDoc)
    async def cast_redraw(id: str, slot_id: str, body: CastRedraw, request: Request):
        return view(request, call(cast_stage.generate, store(request), request.app.state.queue, episode(request, id),
                                  body.expected_revision, slot_id, body.request_id, body.groups))

    @r.patch("/{id}", response_model=EpisodeDoc)
    async def patch_episode(id: str, body: EpisodePatch, request: Request):
        if body.settings is not None:
            for ref in body.settings.style_loras:
                try:
                    LoraRef.model_validate(ref.model_dump(), context=request.app.state.queue.context)
                except ValidationError as e:
                    raise _422(e)
        ep = call(service.save, store(request), episode(request, id), body.expected_revision, body.pages, body.title,
                  body.settings, body.scenes)  # fmt: skip
        return view(request, ep)

    @r.delete("/{id}", status_code=204)
    async def delete_episode(id: str, request: Request):
        """The episode and its exports. The images its jobs made stay (hidden from the gallery;
        cleaning them up is not part of phase 1)."""
        ep = episode(request, id)
        st = service.state(ep)
        if episode_writers[id] or any(cast_stage.active(store(request), s) for s in cast_stage.read(ep) or []) or any(run.get("status") == "running"
               for group in ("runs", "orchestrations", "exports") for run in st.get(group, {}).values()):
            raise HTTPException(409, "실행 중인 작업이 있어 에피소드를 삭제할 수 없습니다. 작업이 끝나거나 취소된 후 다시 시도하세요.")
        store(request).delete(Episode, id)
        shutil.rmtree(service.exports_dir(settings.data_dir, id), ignore_errors=True)

    @r.post("/{id}/bubbles/{bubble_id}/interior", response_model=EpisodeDoc)
    async def interior(id: str, bubble_id: str, body: InteriorIn, request: Request):
        ep = call(service.manual_interior, store(request), episode(request, id), body.expected_revision, bubble_id, body.polygon, settings.data_dir)
        return view(request, ep)

    @r.post("/{id}/runs", response_model=RunOut, status_code=202, dependencies=[Depends(writing_episode)])
    async def start_run(id: str, body: RunIn, request: Request):
        submit = request.app.state.queue.submit
        if body.stage == "layout":
            chooser = service.chooser(store(request), mica.missing(settings))
            provider = body.provider or chooser["provider"]
            ready = {p["id"]: p for p in chooser["providers"]}[provider]
            if not ready["ready"]:
                raise HTTPException(422, ready["why"])  # never another provider in its place
            lib = await asyncio.to_thread(layouts.library)
            asked = await asyncio.to_thread(call, service.layout_questions, episode(request, id), body.page_ids, lib)
            return call(service.start_layout, store(request), submit, episode(request, id), body.expected_revision,
                        body.request_id, asked, provider)  # fmt: skip
        if body.stage == "colour":
            return call(service.start_colour, store(request), submit, episode(request, id), body.expected_revision,
                        body.request_id, body.scene_ids)  # fmt: skip
        if body.stage == "unify":
            raise HTTPException(422, '만화는 MOSS 구성과 Anima 인물 보정으로 처리합니다. 별도의 톤 통일은 제공하지 않습니다.')
        if body.stage == "upscale":
            # The preflight (phase 21): SeedVR2's weights, read from the pipeline the queue runs.
            up = request.app.state.queue.pipelines.get("upscale.seedvr2")
            why = seedvr2_missing(up.weights_dir) if up is not None else "upscale.seedvr2 is not installed on this server"
            return call(service.start_upscale, store(request), submit, episode(request, id), body.expected_revision,
                        body.request_id, body.panel_ids, why)  # fmt: skip
        if body.stage == "bubbles":
            # ponytail: with nothing to detect the pages are placed here, on the event loop (~0.2 s a page)
            return call(service.start_bubbles, store(request), submit, episode(request, id), body.expected_revision,
                        body.request_id, body.page_ids)  # fmt: skip
        if body.stage == "balloon_art":
            return call(service.start_balloon_art, store(request), submit, episode(request, id), body.expected_revision,
                        body.request_id, body.bubble_ids)
        if body.stage == "mirror":
            return await mirror(id, body, request)
        if body.stage != "render":
            return call(service.start_script, store(request), submit, episode(request, id), body.expected_revision,
                        body.request_id, body.stage, body.input, settings.local_context)  # fmt: skip
        def draw(pl: dict) -> int:
            return poses.draw(store(request), settings.data_dir, id, pl)

        if 'comic.hybrid' not in request.app.state.queue.pipelines:
            raise HTTPException(422, 'this server does not run the hybrid comic workflow')
        return call(service.start_render, store(request), submit, episode(request, id), body.expected_revision,
                    body.request_id, body.panel_ids[0], body.candidate_count, bool(body.resume), scoring.missing(settings),
                    None, draw)  # fmt: skip

    async def mirror(id: str, body: RunIn, request: Request) -> dict:
        """A mirror run (phase 19.5), on the request: each panel to mirror whose copy is not of its
        image gets one first (flipped off the loop, well under a second, stored as a comic.mirror
        artifact of the episode: never the gallery, never tagged), then the mirror is set."""
        need = call(service.mirror_needs, episode(request, id), body.expected_revision, body.request_id, body.panel_ids, body.mirror)
        copies = {}
        for pid, image_id in need or ():
            src = store(request).get(Artifact, image_id)
            path = settings.data_dir / src.path if src is not None else None
            if path is None or not path.is_file():
                raise HTTPException(422, f"image #{image_id} is gone: render the panel again")
            flipped = await asyncio.to_thread(_mirrored, path)
            art, _ = await request.app.state.queue.upload(
                Output(image=flipped, seed=None, params={"source": image_id, "transform": {"mirror": True}}, parents=[image_id]),
                pipeline=service.MIRROR_STEP, request={"episode_id": id, "panel_id": pid, "source": image_id}, tag=False,
            )  # fmt: skip
            copies[pid] = art.id
        return call(service.set_mirror, store(request), episode(request, id), body.expected_revision, body.request_id,
                    body.panel_ids, body.mirror, copies)  # fmt: skip

    @r.post("/{id}/panels/{panel_id}/keep", response_model=EpisodeDoc)
    async def keep_candidate(id: str, panel_id: str, body: KeepIn, request: Request):
        """Select saved candidate artwork without starting another generation or detail job."""
        ep = call(service.keep, store(request), request.app.state.queue.submit, episode(request, id), body.expected_revision,
                  panel_id, body.candidate_index)  # fmt: skip
        return view(request, ep)

    @r.post("/{id}/runs/{run_id}/cancel", response_model=EpisodeDoc, status_code=202)
    async def cancel_run(id: str, run_id: str, request: Request):
        """Idempotent: a run that already ended stays as it is. A running job stops at its next
        step, so the run may still read `running` in this response. An episode run (phase 23)
        cancels the stage job it waits on; what its finished stages made stays."""
        ep = episode(request, id)
        if run_id in runner.runs(ep):
            call(runs_of(request).cancel, ep, run_id)
            return view(request, episode(request, id))
        ep = call(service.cancel, store(request), request.app.state.queue.cancel, ep, run_id)
        return view(request, ep)

    # --- the episode run (phase 23)

    def run_call(fn, *a):
        try:
            return call(fn, *a)
        except runner.Refused as e:
            raise HTTPException(422, str(e)) from None

    def started(run: dict) -> dict:
        return {"run_id": run["id"], "status": run["status"], "current_stage": run["current_stage"], "estimate": run["estimate"]}

    @r.post("/{id}/run-to-end/preflight", response_model=RunPreflightOut)
    async def run_preflight(id: str, body: RunPreflightIn, request: Request):
        """What a run would do and what stops it: checks, counts, defaults and a time range. Nothing is changed."""
        ep = episode(request, id)
        return runs_of(request).preflight(ep, body.formats, body.input and body.input.model_dump(), body.layout_provider)

    @r.post("/{id}/run-to-end", response_model=RunToEndOut, status_code=202)
    async def run_to_end(id: str, body: RunToEndIn, request: Request):
        """Run the episode from where it stands through the selected exports: `review` pauses at each
        gate in review, `to_end` accepts them. 422 with the preflight's first blocking reason; 409
        while another run is active or the episode changed; a repeated request_id returns its run."""
        run = run_call(runs_of(request).start, episode(request, id), body.expected_revision, body.request_id, body.mode,
                       list(body.formats), body.input and body.input.model_dump(), body.layout_provider)  # fmt: skip
        return started(run)

    @r.post("/{id}/runs/{run_id}/resume", response_model=RunToEndOut, status_code=202)
    async def resume_run(id: str, run_id: str, body: RunRevisionIn, request: Request):
        """Continue a paused run (its gate's outputs accepted as they stand) or resume a stopped,
        cancelled or interrupted one: only missing or stale work is submitted."""
        return started(run_call(runs_of(request).resume, episode(request, id), run_id, body.expected_revision))

    @r.post("/{id}/runs/{run_id}/stages/{stage}/reopen", response_model=EpisodeDoc)
    async def reopen_stage(id: str, run_id: str, stage: Literal["beats", "pages", "panels", "layout", "render", "bubbles"],
                           body: RunRevisionIn, request: Request):  # fmt: skip
        """Send a gate's accepted output back to review and pause the run there."""
        return view(request, run_call(runs_of(request).reopen, episode(request, id), run_id, stage, body.expected_revision))

    @r.post("/{id}/runs/{run_id}/stages/{stage}/reset", response_model=EpisodeDoc)
    async def reset_stage(id: str, run_id: str, stage: str, body: RunRevisionIn, request: Request):
        """Put a stage's previous output back (a script document's earlier version, the frames a
        layout replaced, each panel's previous render); 422 where the stage keeps none."""
        return view(request, run_call(runs_of(request).reset, episode(request, id), run_id, stage, body.expected_revision))

    @r.post("/{id}/stages/{stage}/accept", response_model=EpisodeDoc)
    async def accept_stage(id: str, stage: Literal["render", "beats", "pages", "panels", "layout"], body: AcceptIn, request: Request):
        """Accepting the page split also makes its pages; 409 when it would remove edited pages
        other than `replace` names. Accepting the panel script writes it into the pages. Accepting
        layouts marks Jev's answers the pages were already laid out and saved with."""
        ep = call(service.accept, store(request), episode(request, id), body.expected_revision, stage, body.run_id,
                  body.input_hash, body.replace, [x.model_dump() for x in body.layouts])  # fmt: skip
        return view(request, ep)

    @r.put("/{id}/beats", response_model=EpisodeDoc)
    async def put_beats(id: str, body: BeatsIn, request: Request):
        """The beats as edited or written by hand; 422 names the field path of each error."""
        ep = call(service.save_script, store(request), episode(request, id), body.expected_revision, "beats", body.beats)
        return view(request, ep)

    @r.put("/{id}/page-split", response_model=EpisodeDoc)
    async def put_split(id: str, body: SplitIn, request: Request):
        """The page split as edited or written by hand, checked whole against the beats; 422 names
        the field path of each error."""
        ep = call(service.save_script, store(request), episode(request, id), body.expected_revision, "pages", body.split)
        return view(request, ep)

    @r.put("/{id}/panel-script", response_model=EpisodeDoc)
    async def put_panels(id: str, body: PanelsIn, request: Request):
        """The panel script as edited or written by hand, checked whole against the split, the
        sheets and the line limits; 422 names the field path of each error."""
        ep = call(service.save_script, store(request), episode(request, id), body.expected_revision, "panels", body.panels)
        return view(request, ep)

    @r.post("/{id}/removed-pages/{removed_id}/restore", response_model=EpisodeDoc)
    async def restore_pages(id: str, removed_id: str, body: RestoreIn, request: Request):
        """Pages an accepted split removed, put back after the last page."""
        ep = call(service.restore_pages, store(request), episode(request, id), body.expected_revision, removed_id)
        return view(request, ep)

    @r.get("/{id}/assets", response_model=list[Artifact])
    async def episode_assets(id: str, request: Request):
        """Every image the episode's renders and imports made, the ones no panel uses included."""
        episode(request, id)
        return store(request).episode_artifacts(id)

    @r.post("/{id}/imports", response_model=EpisodeDoc, dependencies=[Depends(writing_episode)])
    async def import_image(id: str, request: Request, file: UploadFile, panel_id: str = Form(), expected_revision: int = Form()):
        """An image file as a panel's art, stored under a comic.import job (never the gallery)."""
        ep = episode(request, id)
        if ep.revision != expected_revision:
            raise HTTPException(409, f"the episode changed since revision {expected_revision}; reload it")
        if service.panel(service.pages(ep), panel_id) is None:
            raise HTTPException(422, f"no panel {panel_id} in this episode")
        data = await file.read(storage.UPLOAD_BYTES + 1)
        if len(data) > storage.UPLOAD_BYTES:
            raise HTTPException(422, f"file over {storage.UPLOAD_BYTES // 1024**2} MB")
        try:
            image = await asyncio.to_thread(storage.read_upload, data, "image")
        except ValueError as e:
            raise HTTPException(422, str(e))
        params = {"filename": (file.filename or "")[:255], "kind": "image"}
        art, _ = await request.app.state.queue.upload(
            Output(image=image, seed=None, params=params),
            pipeline="comic.import",
            request={**params, "episode_id": id, "panel_id": panel_id},
        )
        ep = call(service.set_image, store(request), episode(request, id), expected_revision, panel_id, art.id)
        return view(request, ep)

    @r.get("/{id}/pages/{page_id}/svg")
    async def page_svg(id: str, page_id: str, request: Request):
        """The stored page as its canonical SVG."""
        ep = episode(request, id)
        page = call(service.page_of, ep, page_id)
        st = service.state(ep)
        shown = service.post_view(service.pages(ep), st, service.script(ep), service.settings(ep))[3]
        page = service.showing(page, shown, st, service.settings(ep))
        read = service.artifact_bytes(store(request), settings.data_dir, page)
        grey = service.mono_panels(page, service.settings(ep))
        return Response(await asyncio.to_thread(render.page_svg, page, read, None, grey), media_type="image/svg+xml")

    @r.post("/{id}/preview", response_model=PreviewOut)
    async def preview(id: str, body: PreviewIn, request: Request):
        """A draft page as the SVG a save and export would give, with each panel's input hash so
        the editor shows what an unsaved edit makes stale, and how each line and sound is lettered
        (the same layout the export draws); nothing is stored. Limits are checked on save, not here."""
        ep = episode(request, id)
        call(service.page_of, ep, str(body.page.get("id")))  # a page of this episode
        try:
            draft = Page.model_validate(body.page)
            # The episode's pages as the draft has them, this page in its place: a continuation reads
            # its source there, and a derived staging who speaks first; the hashes are the save's.
            ps = [draft if str(q.get("id")) == str(draft.id) else Page.model_validate(q) for q in body.pages] if body.pages else None
        except ValidationError as e:
            raise _422(e)
        if ps is None or all(q is not draft for q in ps):
            ps = [draft if q.id == draft.id else q for q in service.pages(ep)]
        service.inherit_outfits(service.pages(ep), ps)
        es = body.settings or service.settings(ep)
        service.server_fields(service.pages(ep), service.state(ep), ps)  # a panel an undo brought back included
        # The draft scenes with the episode's sheet copies, and a copy of each sheet a save would
        # bind now (nothing is stored): the hashes are the ones the save will give.
        sc = service.script(ep)
        if body.scenes is not None:
            sc = call(Script.model_validate, {**sc.model_dump(mode="json"), "scenes": body.scenes})
        call(service.bind, store(request), sc, ps)  # every page it reads: a continuation's source hashes its own cast
        st = service.state(ep)
        resolved = {}
        from studio.comic import hybrid, hybrid_service
        try:
            actors, panel_specs = hybrid_service.specification(draft, sc, es, ps)
            composition = hybrid.composition_prompt(draft, panel_specs, actors, es.style_tags)
            hybrid_error = None
        except (service.Invalid, prompts.Unbound, prompts.Syntax, hybrid.Review) as e:
            actors, panel_specs, composition, hybrid_error = {}, [], '', str(e)
        for p in draft.panels:
            spec = next((item for item in panel_specs if item['id'] == str(p.id)), None)
            common = {"colour_mode": prompts.colour_mode(p, es), "expand": False,
                      "render_size": hybrid.CANVAS, "ratio_clamped": False,
                      'source_id': None, 'source_error': None, 'pose': {'status': 'off'}, 'pose_error': None}
            try:
                r, _ = service.resolved(p, sc, es, ps)
                fin = prompts.finalise(r.prompt, prompts.colour_mode(p, es), 'render')
                common['hybrid'] = {'prompt': composition, 'size': hybrid.CANVAS, 'corrections': [
                    {'name': actors[key]['name'], 'prompt': hybrid.correction_prompt(es.style_tags, actors[key], spec['description'], actors,
                                                                                   outfit=spec.get('outfits', {}).get(key)),
                     'loras': prompts.merge(actors[key]['loras'], spec.get('loras', []))} for key in spec['cast']]} if spec else None
                resolved[str(p.id)] = {"prompt": fin.positive, "loras": r.loras, "error": hybrid_error, "removed_tags": fin.removed,
                                       "hint": None, "hint_note": None, **common}  # fmt: skip
            except (service.Invalid, prompts.Unbound, prompts.Syntax) as e:
                resolved[str(p.id)] = {"prompt": None, "loras": [], "error": str(e), "removed_tags": [], **common}
        # Drawn as the draft settings show it: a colour match or a pass only while it is current for them.
        drawn = service.showing(draft, service.post_view(ps, st, sc, es)[3], st, es)
        read = service.artifact_bytes(store(request), settings.data_dir, drawn)

        def make():
            layouts = lettering.page(drawn)
            return render.page_svg(drawn, read, layouts, service.mono_panels(draft, es)), layouts, overlaps(draft)

        svg, layouts, overlap = await asyncio.to_thread(make)
        kinds = {str(b.id): "bubble" for b in draft.bubbles}
        return {
            "svg": svg,
            "balloon_art": {str(b.id): b.generated for b in drawn.bubbles},
            "input_hashes": {str(p.id): service.input_hash(p, sc, es, ps) for p in draft.panels},
            "resolved": resolved,
            "objects": [
                {"id": k, "kind": kinds.get(k, "sfx"), "box": v.box, "rotation": v.rotation, "interior": v.interior,
                 "line_boxes": v.line_boxes, "font_id": v.font_id, "font_px": v.font_px, "overflow": v.overflow,
                 "grown": v.grown}
                for k, v in layouts.items()
            ],
            "font_manifest_hash": lettering.manifest_hash(),
            "problems": [overlap] if overlap else [],
        }

    @r.post("/{id}/layout-candidates", response_model=CandidatesOut)
    async def layout_candidates(id: str, body: CandidatesIn, request: Request):
        """The library templates that fit the stored page (its panel count, right-to-left order),
        ranked against its shots, lines and emphasis; and a generated layout that
        always fits. Nothing is stored: the editor applies a choice and saves."""
        ep = episode(request, id)
        if ep.revision != body.expected_revision:
            raise HTTPException(409, f"the episode changed since revision {body.expected_revision}; save or reload first")
        want = layouts.intent(call(service.page_of, ep, body.page_id), service.script(ep))
        lib = await asyncio.to_thread(layouts.library)
        found, matching = await asyncio.to_thread(layouts.shortlist, lib, want)
        question = {"v": layouts.RANK_VERSION, "intent": want, "library": lib.manifest_hash, "candidates": [c["layout_id"] for c in found]}
        return {
            "question_hash": prompts.digest(question),
            "manifest_hash": lib.manifest_hash,
            "intent": want,
            "matching": matching,
            "candidates": found,
            "fallback": layouts.fallback(want),
        }

    @r.post("/{id}/refresh-sheets", response_model=RefreshOut)
    async def refresh_sheets(id: str, body: RefreshIn, request: Request):
        """Replace the episode's sheet copies with the sheets as they are now; without `apply`,
        only what would change and which panels would read stale. Never done on open."""
        context = request.app.state.queue.context
        return call(service.refresh_sheets, store(request), episode(request, id), body.expected_revision,
                    body.scene_ids, body.lead_ids, body.apply, lambda loras: lora_warnings(loras, context),
                    body.review)  # fmt: skip

    # --- exports (phase 22, studio.comic.export) ---
    def export_pages(ep: Episode, fmt: str, page_ids: list[str] | None) -> list[str]:
        every = [str(p.id) for p in service.pages(ep)]
        if fmt == "layered" and page_ids is not None and sorted(page_ids) != sorted(every):
            raise HTTPException(422, "a layered package holds the whole episode: leave out page_ids")
        if page_ids is not None:
            for pid in page_ids:
                call(service.page_of, ep, pid)
            if len(set(page_ids)) != len(page_ids):
                raise HTTPException(422, "a page is named twice")
            return sorted(page_ids, key=every.index)  # the reading sequence, whatever order they were named in
        return every

    def export_status(ep: Episode, e: dict) -> dict:
        e = service.export_entry(e)
        st, es = service.state(ep), service.settings(ep)
        ps = service.pages(ep)
        shown = service.post_view(ps, st, service.script(ep), es)[3]
        hashes = {str(p.id): service.page_hash(service.showing(p, shown, st, es), es) for p in ps}
        index = {str(p.id): p.index for p in ps}
        ready = e["status"] == "ready"
        files = [
            {"name": f["name"] or f"{export.filename(ep.title)}-p{index.get(f['page_id'], -1) + 1}.png", "page_id": f["page_id"],
             "bytes": f["bytes"], "sha256": f["sha256"], "download_url": f"/comics/{ep.id}/exports/{e['id']}/download?file={k}"}
            for k, f in enumerate(e["files"])
        ] if ready else []  # fmt: skip
        manifest = None
        if ready and e["document_hash"]:
            manifest = ExportManifest(schema_version=e.get('schema_version', LEGACY_EXPORT_SCHEMA), episode_revision=e["revision"], document_hash=e["document_hash"],
                                      format=e["format"], overrides=e["overrides"],
                                      files=[{"path": f["path"].rsplit("/", 1)[-1], "sha256": f["sha256"], "bytes": f["bytes"]} for f in e["files"]])  # fmt: skip
        return {
            **{k: e[k] for k in ("id", "format", "status", "page_ids", "bytes", "error", "created_at", "overrides")},
            "stale": any(hashes.get(pid) != h for pid, h in e["page_hashes"].items()),
            "download_url": files[0]["download_url"].split("?")[0] if len(files) == 1 else None,
            "files": files, "manifest": manifest,
        }  # fmt: skip

    @r.post("/{id}/exports/preflight", response_model=PreflightOut)
    async def export_preflight(id: str, body: PreflightIn, request: Request):
        """What an export of the pages would refuse, what it asks the user's say on, and how large
        a layered package would be. Nothing is written."""
        ep = episode(request, id)
        page_ids = export_pages(ep, body.format, body.page_ids)
        blocking, attention = call(export.preflight, store(request), ep, page_ids, settings.data_dir)
        size = await asyncio.to_thread(export.estimate, store(request), ep, settings.data_dir) if body.format == "layered" else None
        return {"blocking": blocking, "attention": attention, "estimate_bytes": size}

    @r.post("/{id}/exports", response_model=ExportStarted, status_code=202)
    async def start_export(id: str, body: ExportIn, request: Request):
        """Export the pages (every page by default) as the revision read: checked and frozen now,
        written by a thread one page bitmap at a time; poll GET .../exports/{export_id}. A repeated
        request_id returns its export; the same request at the same revision reuses a ready one."""
        ep = episode(request, id)
        st = service.state(ep)
        if (seen := next((e for e in st["exports"].values() if e.get("request_id") == body.request_id), None)) is not None:
            return {"export_id": seen["id"], "status": seen["status"], "revision": ep.revision}
        if ep.revision != body.expected_revision:
            raise HTTPException(409, f"the episode changed since revision {body.expected_revision}; save or reload first")
        page_ids = export_pages(ep, body.format, body.page_ids)
        blocking, attention = call(export.preflight, store(request), ep, page_ids, settings.data_dir)
        if blocking:
            raise HTTPException(422, blocking[0])
        if attention and not body.override_attention:
            raise HTTPException(422, {"message": "the pages need attention: export anyway to record it in the manifest",
                                      "attention": attention})  # fmt: skip
        return call(export.begin, store(request), ep, settings.data_dir, body.format, page_ids, attention, body.request_id)

    def export_of(request: Request, id: str, export_id: str) -> tuple[Episode, dict]:
        ep = episode(request, id)
        e = service.state(ep)["exports"].get(export_id)
        if e is None:
            raise HTTPException(404, "export not found")
        return ep, e

    @r.get("/{id}/exports/{export_id}", response_model=ExportStatus)
    async def export_info(id: str, export_id: str, request: Request):
        return export_status(*export_of(request, id, export_id))

    @r.post("/{id}/exports/{export_id}/cancel", response_model=ExportStatus)
    async def cancel_export(id: str, export_id: str, request: Request):
        """Stop a running export at its next page or file; its temporary folder is removed. An ended
        export is left as it is."""
        export_of(request, id, export_id)
        if (job := export.RUNNING.get(export_id)) is not None:
            job.cancel.set()
            await asyncio.wait({job.task})
        return export_status(*export_of(request, id, export_id))

    @r.get("/{id}/exports/{export_id}/download")
    async def download_export(id: str, export_id: str, request: Request, file: int = Query(0, ge=0)):
        """An export's file (`file`: its index, for one page of several pages' PNGs), from below the
        episode's export folder only."""
        ep, e = export_of(request, id, export_id)
        st = export_status(ep, e)
        if st["status"] != "ready":
            raise HTTPException(409, f"the export is {st['status']}")
        if file >= len(st["files"]):
            raise HTTPException(404, "no such file in the export")
        try:
            path = export.confined(service.exports_dir(settings.data_dir, id), settings.data_dir / service.export_entry(e)["files"][file]["path"])
        except ValueError:
            raise HTTPException(404, "export file not found")
        if not path.is_file():
            raise HTTPException(404, "the export's file is gone; export again")
        return FileResponse(path, media_type=export.MIME[st["format"]], filename=st["files"][file]["name"])

    loc = APIRouter(prefix="/locations", tags=["locations"])

    def location_info(row: Location, context: dict) -> dict:
        warnings = lora_warnings(row.loras, context)
        warnings += [f"reference #{i} was deleted" for i in row.references if context["artifacts"](i) is None]
        return {**row.model_dump(), "warnings": warnings}

    def location_values(body: dict, Model: type[LocationPatch], request: Request) -> dict:
        try:
            checked = Model.model_validate(body, context=request.app.state.queue.context)
        except ValidationError as e:
            raise _422(e)
        return {k: v for k, v in checked.model_dump().items() if k in checked.model_fields_set and v is not None}

    def save_location(write) -> Location:
        try:
            return write()
        except IntegrityError:
            raise HTTPException(409, "a location with this name already exists")

    @loc.get("", response_model=list[LocationInfo])
    async def list_locations(request: Request):
        context, rows = request.app.state.queue.context, store(request).locations()
        return await asyncio.to_thread(lambda: [location_info(r, context) for r in rows])

    @loc.post("", response_model=LocationInfo, status_code=201)
    async def create_location(body: dict[str, Any], request: Request):
        values = location_values(body, LocationIn, request)
        row = save_location(lambda: store(request).add(Location(**values)))
        return location_info(row, request.app.state.queue.context)

    @loc.patch("/{lid}", response_model=LocationInfo)
    async def patch_location(lid: int, body: dict[str, Any], request: Request):
        if store(request).get(Location, lid) is None:
            raise HTTPException(404, "location not found")
        values = location_values(body, LocationPatch, request)
        row = save_location(lambda: store(request).update(Location, lid, **values, updated_at=now()))
        return location_info(row, request.app.state.queue.context)

    @loc.delete("/{lid}", status_code=204)
    async def delete_location(lid: int, request: Request):
        """The sheet only: its references, and every episode's copy of it, stay."""
        if not store(request).delete(Location, lid):
            raise HTTPException(404, "location not found")

    lay = APIRouter(prefix="/comic-layouts", tags=["comics"])

    @lay.get("", response_model=LayoutPage)
    async def list_layouts(panel_count: Annotated[int | None, Query(ge=1, le=MAX_PANELS)] = None,
                           main_shape: Literal["wide", "square", "tall"] | None = None,
                           order: Literal["rtl", "review"] | None = None,
                           offset: Annotated[int, Query(ge=0)] = 0, limit: Annotated[int, Query(ge=1, le=200)] = 48):  # fmt: skip
        """The imported templates matching the filters in the library's browse order (layouts.
        browse_order); geometry only. Empty with no manifest when nothing was imported."""
        lib = await asyncio.to_thread(layouts.library)
        found = lib.select(panel_count, main_shape, order)
        return {
            "items": [lib.template(t) for t in found[offset : offset + limit]],
            "total": len(found),
            "manifest_hash": lib.manifest_hash,
            "import_counts": lib.manifest.get("counts"),
            "source": lib.manifest.get("source"),
        }

    @lay.get("/{layout_id}", response_model=LayoutTemplate)
    async def get_layout(layout_id: str):
        lib = await asyncio.to_thread(layouts.library)
        if (t := lib.by_id.get(layout_id)) is None:
            raise HTTPException(404, "layout not found")
        return lib.template(t)

    cmp = APIRouter(prefix="/comic-choice-comparisons", tags=["comics"])

    def installed() -> str | None:
        return mica.runtime_hash() if mica.missing(settings) is None else None

    def comparison(request: Request, cid: str) -> dict:
        try:
            row, report = choice.comparison(store(request), cid)
        except KeyError:
            raise HTTPException(404, "comparison not found") from None
        return {**choice.view(row.id, report, installed()), "job_id": row.job_id}

    def change(request: Request, cid: str, fn) -> dict:
        comparison(request, cid)  # 404, and a dead run failed first
        try:
            choice.update_comparison(store(request), cid, fn)
        except choice.ChoiceError as e:
            raise HTTPException(409 if "changed since" in str(e) else 422, str(e)) from None
        return comparison(request, cid)

    @cmp.get("", response_model=ComparisonsOut)
    async def list_comparisons(request: Request):
        """Every comparison, newest first; the provider layout runs use; whether Mica is installed."""
        rows = [choice.reconcile(store(request), row) for row in store(request).comparisons()]
        summaries = []
        for row in rows:
            rep = json.loads(row.report_json)
            m = rep.get("metrics") or {}
            summaries.append({"id": row.id, "corpus_id": row.corpus_id, "status": row.status, "created_at": rep["created_at"],
                              "count": rep["count"], "agreements": m.get("agreements"), "error": rep.get("error")})  # fmt: skip
        why = mica.missing(settings)
        return {"current": choice.current(store(request), installed()), "corpora": list(choice.CORPORA), "comparisons": summaries,
                "mica": {"ready": why is None, "why": why, "model": choice.MICA_MODEL, "revision": mica.WEIGHT_REVISION,
                         "quant": mica.QUANT, "runtime_hash": mica.runtime_hash()},
                "jev": {"ready": choice.key_set(), "model": choice.MODEL}}  # fmt: skip

    @cmp.post("", response_model=Comparison, status_code=202)
    async def start_comparison(body: ComparisonIn, request: Request):
        """Queue the corpus for both providers (comic.compare). 422 without Jev's key or Mica's
        files, or for a corpus that is not the frozen one; 409 while another runs."""
        if not choice.key_set():
            raise HTTPException(422, f"{choice.KEY} is not set: enter it in Settings and restart the backend")
        if (why := mica.missing(settings)) is not None:
            raise HTTPException(422, why)
        pins = {"mica_model": choice.MICA_MODEL, "mica_revision": mica.WEIGHT_REVISION, "quant": mica.QUANT,
                "runtime_hash": mica.runtime_hash()}  # fmt: skip
        try:
            row = choice.start_comparison(store(request), request.app.state.queue.submit, body.corpus_id, pins)
        except choice.ChoiceError as e:
            raise HTTPException(409 if "already running" in str(e) else 422, str(e)) from None
        return comparison(request, row.id)

    @cmp.get("/{cid}", response_model=Comparison)
    async def get_comparison(cid: str, request: Request):
        """Blind until every disagreement is judged: an item shows A and B, never whose is whose."""
        return comparison(request, cid)

    @cmp.post("/{cid}/judgments", response_model=Comparison)
    async def judge(cid: str, body: JudgmentsIn, request: Request):
        """Save blind judgments of disagreeing items (any number at a time; one may be changed)."""
        items = [x.model_dump() for x in body.items]
        return change(request, cid, lambda rep: choice.judge(rep, items, installed()))

    @cmp.post("/{cid}/adopt", response_model=Comparison)
    async def adopt(cid: str, body: AdoptIn, request: Request):
        """Adopt Mica as the layout provider from the report the user read (its report_hash): 409
        when it changed since, 422 while it cannot (choice.why_not)."""
        at = datetime.now().astimezone().isoformat(timespec="seconds")
        return change(request, cid, lambda rep: choice.adopt(rep, body.report_hash, installed(), at))

    pose = APIRouter(prefix="/comic-pose-benchmarks", tags=["comics"])

    def pose_call(request: Request, bid: str, fn, *a):
        """fn(store, bid, *a), then the benchmark as it stands; 404, 409 and 422 from its errors."""
        try:
            fn(store(request), bid, *a)
            row = pose_benchmark.benchmark(store(request), bid)
        except KeyError:
            raise HTTPException(404, "benchmark or run not found") from None
        except pose_benchmark.Conflict as e:
            raise HTTPException(409, str(e)) from None
        except pose_benchmark.BenchError as e:
            raise HTTPException(422, str(e)) from None
        except ValidationError as e:
            raise _422(e) from None
        return pose_benchmark.view(store(request), row, settings)

    @pose.get("", response_model=list[PoseBenchmarkSummary])
    async def list_pose_benchmarks(request: Request):
        return [{"id": b.id, "corpus_id": b.corpus_id, "created_at": b.created_at,
                 "status": "frozen" if pose_benchmark.data(b)["frozen"] else "collecting"}
                for b in store(request).pose_benchmarks()]  # fmt: skip

    @pose.post("", response_model=PoseBenchmarkOut, status_code=201)
    async def create_pose_benchmark(body: PoseBenchmarkIn, request: Request):
        """A benchmark with the corpus's 120 samples, none generated yet."""
        try:
            row = pose_benchmark.create(store(request), body.corpus_id)
        except pose_benchmark.BenchError as e:
            raise HTTPException(422, str(e)) from None
        return pose_benchmark.view(store(request), row, settings)

    @pose.get("/{bid}", response_model=PoseBenchmarkOut)
    async def get_pose_benchmark(bid: str, request: Request):
        return pose_call(request, bid, lambda s, b: None)

    @pose.post("/{bid}/samples/generate", response_model=PoseBenchmarkOut, status_code=202)
    async def generate_pose_samples(bid: str, request: Request):
        """Queue comic.pose_samples for every sample without an image (409 while one runs)."""
        return pose_call(request, bid, pose_benchmark.start_generation, request.app.state.queue.submit)

    @pose.put("/{bid}/samples/{sid}/annotation", response_model=PoseBenchmarkOut)
    async def put_pose_annotation(bid: str, sid: str, body: PoseAnnotationIn, request: Request):
        """A sample's persons, boxes and joints as annotated; 409 once frozen or when the sample
        changed since `expected_version`."""
        return pose_call(request, bid, pose_benchmark.save_annotation, sid, body.expected_version, body.annotation)

    @pose.post("/{bid}/samples/{sid}/review", response_model=PoseBenchmarkOut)
    async def review_pose_sample(bid: str, sid: str, body: PoseReviewIn, request: Request):
        """Mark a sample of the fixed review sample checked by eye (or not)."""
        return pose_call(request, bid, pose_benchmark.set_reviewed, sid, body.reviewed, body.expected_version)

    @pose.post("/{bid}/freeze", response_model=PoseBenchmarkOut)
    async def freeze_pose_benchmark(bid: str, body: PoseFreezeIn, request: Request):
        """Draw the calibration/test split and hash the images and annotations, which then lock."""
        return pose_call(request, bid, lambda s, b: pose_benchmark.freeze(s, b, body.expected_revision, settings.data_dir))

    @pose.post("/{bid}/runs", response_model=PoseBenchmarkOut, status_code=202)
    async def start_pose_runs(bid: str, body: PoseRunsIn, request: Request):
        """Measure the named candidates on the frozen benchmark in one comic.pose_bench job; a
        candidate not fetched at its pins is recorded excluded, never scored zero."""
        return pose_call(request, bid, pose_benchmark.start_runs, request.app.state.queue.submit, body.candidate_ids)

    @pose.get("/{bid}/runs/{rid}", response_model=PoseRunDetail)
    async def pose_run(bid: str, rid: str, request: Request):
        try:
            return pose_benchmark.run_detail(store(request), bid, rid)
        except KeyError:
            raise HTTPException(404, "run not found") from None

    library = APIRouter(prefix="/comic-poses", tags=["comics"])

    def entry_out(request: Request, e: PoseEntry) -> dict:
        m = store(request).get(Artifact, e.control_artifact_id)
        return {**e.model_dump(), "width": m.width, "height": m.height}

    def entry(request: Request, pid: str) -> PoseEntry:
        e = store(request).get(PoseEntry, pid)
        if e is None:
            raise HTTPException(404, "pose not found")
        return e

    def pose_errors(fn, *a):
        try:
            return fn(*a)
        except poses.Conflict as e:
            raise HTTPException(409, str(e)) from None
        except poses.Invalid as e:
            raise HTTPException(422, str(e)) from None
        except ValidationError as e:  # without the input: a NaN point would not encode
            raise HTTPException(422, json.loads(e.json(include_url=False, include_input=False))) from None

    def extract_request(request: Request, source: int, people: list | None) -> dict:
        """control.extract's request for these points, as the queue validates it (422 names each error)."""
        body = {"source": source, "type": "pose", "extractor": poses.EXTRACTOR["id"], "keypoints": people}
        return ControlExtractRequest.model_validate(body, context=request.app.state.queue.context).model_dump(mode="json")

    @library.get("", response_model=list[PoseEntryOut])
    async def list_poses(request: Request, shot: Literal["close_up", "bust", "cowboy", "full_body", "wide"] | None = None,
                         head_count: Annotated[int | None, Query(ge=1, le=poses.MAX_PEOPLE)] = None):  # fmt: skip
        """The library by id, or the entries with exactly this shot and head count."""
        return [entry_out(request, e) for e in store(request).pose_entries()
                if shot in (None, e.shot) and head_count in (None, e.head_count)]  # fmt: skip

    @library.get("/{pid}", response_model=PoseEntryOut)
    async def get_pose(pid: str, request: Request):
        return entry_out(request, entry(request, pid))

    @library.post("/extract", response_model=PoseExtractOut, status_code=202)
    async def extract_pose(body: PoseExtractIn, request: Request):
        """Queue the benchmark's extractor on an image the episode's renders made (comic.pose_capture);
        its map holds the points to preview and correct. Nothing joins the library yet."""
        ep = episode(request, body.episode_id)
        src = pose_errors(poses.source_of, store(request), ep.id, body.source_artifact_id)
        p = service.panel(service.pages(ep), body.panel_id) if body.panel_id else None
        if body.panel_id and p is None:
            raise HTTPException(422, f"no panel {body.panel_id} in this episode")
        job = pose_errors(request.app.state.queue.submit, "comic.pose_capture",
                          {"episode_id": ep.id, "source": src.id, "extract": {"source": src.id, "type": "pose", "extractor": poses.EXTRACTOR["id"]}})  # fmt: skip
        return {"job_id": job.id, "extractor": poses.EXTRACTOR, "suggested": p and poses.suggested(p, service.script(ep))}

    @library.post("/capture", response_model=PoseEntryOut, status_code=201)
    async def capture_pose(body: PoseCaptureIn, request: Request):
        """Save corrected points with their confirmed tags as a new entry; the map is drawn as
        control.extract draws a pose. 422: no one in it, a person with too few joints, a head
        count the points do not show, or a source that is not the episode's render."""
        ep = episode(request, body.episode_id)
        src = pose_errors(poses.source_of, store(request), ep.id, body.source_artifact_id)
        extraction = None
        if body.extraction_id is not None:
            art = store(request).get(Artifact, body.extraction_id)
            job = art and store(request).get(Job, art.job_id)
            made = json.loads(art.request_json) if art else {}
            if job is None or job.pipeline != "comic.pose_capture" or json.loads(job.request_json).get("episode_id") != ep.id \
                    or made.get("source") != src.id:  # fmt: skip
                raise HTTPException(422, f"map #{body.extraction_id} is not this image's pose extraction")
            extraction = {"id": art.id, "keypoints": made.get("keypoints")}
        e = pose_errors(lambda: poses.capture(store(request), settings.data_dir, ep.id, src,
                                              extract_request(request, src.id, body.keypoints), body.keypoints, body.tags, extraction))  # fmt: skip
        return entry_out(request, e)

    @library.put("/{pid}", response_model=PoseEntryOut)
    async def change_pose(pid: str, body: PoseChangeIn, request: Request):
        """A correction as a new revision: new points (a new map) and/or new tags. 409 when it changed
        since `expected_revision`; panels pinned to the old revision say so until pinned again."""
        e = entry(request, pid)
        extract = None if body.keypoints is None else pose_errors(extract_request, request, e.source_artifact_id, body.keypoints)
        return entry_out(request, pose_errors(poses.change, store(request), settings.data_dir, e, body.expected_revision,
                                              extract, body.keypoints, body.tags))  # fmt: skip

    @library.delete("/{pid}", status_code=204)
    async def delete_pose(pid: str, request: Request, expected_revision: int):
        """The entry only: its maps stay, with every render that used one. 409 when it changed since."""
        entry(request, pid)
        if not store(request).delete_pose_entry(pid, expected_revision):
            raise HTTPException(409, f"the pose changed since revision {expected_revision}; reload it")

    both = APIRouter()
    both.include_router(r)
    both.include_router(loc)
    both.include_router(lay)
    both.include_router(cmp)
    both.include_router(pose)
    both.include_router(library)
    return both
