"""comic.render: one panel's art, t2i.anima run as a step, committed to its episode.

The image is saved as the step's artifact under this outer job, which is what keeps it out of the
gallery and ties it to the episode (`episode_id` in the job's request). The recipe returns no
outputs of its own. With the episode's expansion on (phase 8) it expands the prompt once, as t2i
would, finalises the result in the panel's colour mode again (monochrome filters the expansion's
tags too) and sends t2i the final prompt with no `expand`. comic.import is not a pipeline: it
names the job an imported file is stored under (api/comic.py), so imports never pass through the
gallery's uploads.

comic.beats: the script's first call (phase 5), a JSON-only job. It runs in the queue so a local
model never shares the GPU with Anima, stores its result through ctx.with_store and saves nothing.
comic.pages, the second call (phase 6), and comic.panels, the third (phase 7), are the same job
with another prompt and document.

comic.layout (phase 11) asks each named page's layout Choice of hosted Jev and stores the answers.
"""

import logging
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationInfo, model_validator

from studio.comic import choice, prompts, script, service
from studio.comic.models import ColourMode
from studio.engine.llm import ExpandError
from studio.pipelines import anima_base
from studio.pipelines.anima_base import Expand
from studio.pipelines.base import Output, RunContext
from studio.recipes.base import check_step

log = logging.getLogger(__name__)


class ComicRenderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    episode_id: str
    panel_id: str
    run_id: str
    input_hash: str
    image: dict  # a t2i.anima request, checked and stored with its drawn seed; its prompt final unless expanding
    expand: Expand | None = None  # the episode's expansion with the panel's idea; the image's prompt is locked
    colour_mode: ColourMode = "colour"  # what the expanded prompt is finalised in

    @model_validator(mode="after")
    def _step(self, info: ValidationInfo):
        self.image = check_step(info, "t2i.anima", {**self.image, "batch": 1})
        return self


class ComicRender:
    name = "comic.render"
    Request = ComicRenderRequest

    def __init__(self, expander=None, tags_path: Path | None = None):
        self.expander, self.tags_path = expander, tags_path

    def run(self, req: ComicRenderRequest, ctx: RunContext) -> list[Output]:
        image = req.image
        if req.expand is not None:
            [expanded], [origin] = anima_base.expand(self.expander, self.tags_path, image["prompt"], req.expand, 1, True, ctx)
            fin = prompts.finalise(expanded, req.colour_mode, "render")  # locked tags that balanced, escaped tags
            image = {**image, "prompt": fin.positive, "origin": origin.model_dump()}
            request_hash = service._hash(image)
            ctx.with_store(lambda store: service.record_expansion(store, req.episode_id, req.run_id, fin.positive, fin.removed, request_hash))
        # The run and its planned step were stored at submit (service.start_render); a job that
        # ends between this step's save and the completion is recovered from them.
        ids = ctx.step("t2i.anima", image)
        ctx.with_store(lambda store: service.complete(store, req.episode_id, req.run_id, ids))
        return []


class ComicBeatsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    episode_id: str
    run_id: str
    input_hash: str
    provider: Literal["gemini", "local"]
    model: str | None  # checked against the allowlist at submit (script.BeatsInput)
    snapshot: dict  # script.snapshot: all the prompt is made from


class ComicBeats:
    name = "comic.beats"
    Request = ComicBeatsRequest
    stage = "beats"

    def __init__(self, expander):
        self.expander = expander

    def generate(self, req, model: str, ctx: RunContext):
        return script.generate_beats(self.expander, req.snapshot, req.provider, model, ctx.check_cancel)

    def meta(self, req) -> dict:
        return {}

    def run(self, req: ComicBeatsRequest, ctx: RunContext) -> list[Output]:
        model = req.model or self.expander.default_model(req.provider)
        local = req.provider == "local"
        try:
            if local:
                ctx.engine.offload()  # Anima waits in system RAM while the local model has the GPU
            doc, usage = self.generate(req, model, ctx)
        except ExpandError as e:
            # A transport failure or a refused answer: the run keeps the reason, the stored beats
            # stay; the user retries. Never another provider.
            error = str(e)
            ctx.with_store(lambda store: service.fail_run(store, req.episode_id, req.run_id, error))
            raise
        finally:
            if local:
                try:
                    self.expander.free_gpu()
                except ExpandError as e:
                    # The beats stand; the run says the GPU is still held, and the next GPU job
                    # asks again (ModelRegistry's before_gpu) and fails with the same reason.
                    log.warning("comic.beats: %s", e)
                    warning = str(e)
                    ctx.with_store(lambda store: service.warn_run(store, req.episode_id, req.run_id, warning))
        ctx.check_cancel()
        meta = {"provider": req.provider, "model": model, "calls": usage, **self.meta(req)}
        ctx.with_store(lambda store: service.complete_script(store, self.stage, req.episode_id, req.run_id, doc, meta))
        return []


class ComicPagesRequest(ComicBeatsRequest):
    page_ids: list[str]  # the episode's pages when it was queued: split page i keeps page i's id


class ComicPages(ComicBeats):
    """comic.pages: the script's second call (phase 6), accepted beats to a page split; run and
    stored exactly as comic.beats is."""

    name = "comic.pages"
    Request = ComicPagesRequest
    stage = "pages"

    def generate(self, req: ComicPagesRequest, model: str, ctx: RunContext):
        return script.generate_split(self.expander, req.snapshot, req.page_ids, req.provider, model, ctx.check_cancel)


class ComicPanelsRequest(ComicBeatsRequest):
    layout: list[dict]  # service.layout when it was queued: script panels keep those ids
    scene_ids: list[str]  # the episode's scenes then: script scene i keeps scene i's id
    context: int  # num_ctx for a local call (Settings.local_context)
    budget: dict  # script.budget: the worst case checked at submit, kept for measurement


class ComicPanels(ComicBeats):
    """comic.panels: the script's third call (phase 7), the accepted split to the whole episode's
    panel script in one answer (one repair); run and stored exactly as comic.beats is."""

    name = "comic.panels"
    Request = ComicPanelsRequest
    stage = "panels"

    def generate(self, req: ComicPanelsRequest, model: str, ctx: RunContext):
        return script.generate_panels(self.expander, req.snapshot, req.layout, req.scene_ids, req.provider, model,
                                      ctx.check_cancel, req.context if req.provider == "local" else None)  # fmt: skip

    def meta(self, req: ComicPanelsRequest) -> dict:
        return {"budget": req.budget}


class ComicLayoutRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    episode_id: str
    run_id: str
    questions: dict[str, dict]  # page id -> choice.question, built at submit (service.layout_questions)


class ComicLayout:
    """comic.layout (phase 11): each page's layout question asked of Jev in turn, each answer (or
    why there is none) stored as it comes. A network job: it runs in the queue like the script's
    calls, so phase 12 can send the same run to the local Mica, and holds no GPU."""

    name = "comic.layout"
    Request = ComicLayoutRequest

    def __init__(self, transport=None):
        self.transport = transport  # tests: an httpx2.MockTransport in place of the network

    def run(self, req: ComicLayoutRequest, ctx: RunContext) -> list[Output]:
        try:
            with choice.connect(self.transport) as client:
                for i, (page_id, q) in enumerate(req.questions.items()):
                    ctx.check_cancel()
                    try:
                        result = choice.ask(client, q)
                    except choice.ChoiceError as e:
                        result = {"error": str(e)}
                    ctx.check_cancel()  # cancelled while Jev answered: the answer is dropped
                    ctx.with_store(lambda store, p=page_id, r=result: service.complete_layout(store, req.episode_id, req.run_id, p, r))
                    ctx.progress((i + 1) / len(req.questions))
        except choice.ChoiceError as e:  # no key: nothing was asked
            error = str(e)
            ctx.with_store(lambda store: service.fail_run(store, req.episode_id, req.run_id, error))
            raise
        if not ctx.with_store(lambda store: service.finish_layout(store, req.episode_id, req.run_id)):
            raise choice.ChoiceError("Jev answered no page")
        return []
