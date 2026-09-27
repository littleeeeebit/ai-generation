"""comic.render: one panel's art, t2i.anima run as a step, committed to its episode.

The image is saved as the step's artifact under this outer job, which is what keeps it out of the
gallery and ties it to the episode (`episode_id` in the job's request). The recipe returns no
outputs of its own. comic.import is not a pipeline: it names the job an imported file is stored
under (api/comic.py), so imports never pass through the gallery's uploads.
"""

from pydantic import BaseModel, ConfigDict, ValidationInfo, model_validator

from studio.comic import service
from studio.pipelines.base import Output, RunContext
from studio.recipes.base import check_step


class ComicRenderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    episode_id: str
    panel_id: str
    run_id: str
    input_hash: str
    image: dict  # a t2i.anima request, checked and stored with its drawn seed

    @model_validator(mode="after")
    def _step(self, info: ValidationInfo):
        self.image = check_step(info, "t2i.anima", {**self.image, "batch": 1})
        return self


class ComicRender:
    name = "comic.render"
    Request = ComicRenderRequest

    def run(self, req: ComicRenderRequest, ctx: RunContext) -> list[Output]:
        # The run and its planned step were stored at submit (service.start_render); a job that
        # ends between this step's save and the completion is recovered from them.
        ids = ctx.step("t2i.anima", req.image)
        ctx.with_store(lambda store: service.complete(store, req.episode_id, req.run_id, ids))
        return []
