"""tags.backfill: tag the images and videos made before tagging ran in the queue (phase 10), or,
with `retag`, tag every tagged one again, replacing its rows (a new tagger's vocabulary).

Oldest first, in batches of BATCH; each artifact's rows are replaced as soon as it is tagged, so a
cancel keeps what was done. Makes no artifacts.
"""

import logging
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from studio.engine import tagger as tagger_mod
from studio.jobs.queue import load_still
from studio.pipelines.base import Output, RunContext

log = logging.getLogger(__name__)

BATCH = 32


class BackfillRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    retag: bool = Field(False, description="every image and video, its stored tags replaced")


class TagBackfill:
    name = "tags.backfill"
    Request = BackfillRequest

    def __init__(self, tagger, data_dir: Path):
        self.tagger, self.data_dir = tagger, data_dir

    def run(self, req: BackfillRequest, ctx: RunContext) -> list[Output]:
        if not self.tagger.available:
            raise RuntimeError(f"the tagger is not installed; run `{tagger_mod.FETCH}`")
        ctx.engine.lend_to_smalls()  # the GPU for the tagger, whatever the last job left on it
        total = ctx.with_store(lambda s: s.count_untagged(req.retag))
        done, after = 0, 0
        # with_store runs each call before it returns, so the loop variables are bound as read.
        while batch := ctx.with_store(lambda s: s.untagged(after, BATCH, req.retag)):  # noqa: B023
            for art in batch:
                ctx.check_cancel()
                try:
                    found = self.tagger.tag(load_still(self.data_dir / art.path))
                    ctx.with_store(lambda s: s.set_tags(art.id, found))  # noqa: B023
                except Exception:  # a missing or unreadable file: skipped, the rest go on
                    log.exception("tagging artifact %s failed", art.id)
                done += 1
                ctx.progress(min(done / max(total, 1), 1.0))
            after = batch[-1].id
        return []
