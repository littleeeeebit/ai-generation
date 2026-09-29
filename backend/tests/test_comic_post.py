"""Phase 18: the unifying pass through the app: imported synthetic art, fake i2i, the real
comic.unify recipe and the real colour stage before it."""

import io
import json
import threading
import uuid
from types import SimpleNamespace

import numpy as np
import pytest
from conftest import wait_for
from fastapi.testclient import TestClient
from PIL import Image
from test_comic import FakeDetail, FakeI2I, FakeT2I, get, save
from test_comic_colour import (
    art,
    artifact,
    episode,
    export,
    pick,
    run_colour,
    with_settings,
)

from studio.api.app import create_app
from studio.comic import render, service
from studio.engine.registry import ModelRegistry
from studio.pipelines.base import registry
from studio.recipes.comic import ComicColour, ComicColourMatch, ComicRender, ComicUnify


class HeldI2I(FakeI2I):
    """i2i that holds every call after the first until `hold` is set; `started` tells the second began."""

    def __init__(self):
        super().__init__()
        self.hold, self.started = threading.Event(), threading.Event()
        self.hold.set()

    def run(self, req, ctx):
        if self.requests:
            self.started.set()
            assert self.hold.wait(20), "hold was never released"
        yield from super().run(req, ctx)


@pytest.fixture
def i2i():
    return HeldI2I()


@pytest.fixture
def detail():
    return FakeDetail(faces=1)


@pytest.fixture
def c(settings, fake, i2i, detail):
    pipelines = registry(ComicRender(), FakeT2I(), i2i, detail, ComicColour(), ComicColourMatch(), ComicUnify(), fake)
    with TestClient(create_app(settings, pipelines, ModelRegistry({})), base_url="http://127.0.0.1") as client:
        yield client


def lit(c, ep, light="sunset, orange sky"):
    """The episode's one scene with lighting tags, so the pass's prompt has something to share."""
    ep["scenes"][0]["lighting_tags"] = light
    r = save(c, ep, scenes=ep["scenes"])
    assert r.status_code == 200, r.text
    return r.json()


def setup(c, colour=True):
    """Two panels of one lit scene, the pass on; with `colour`, matched to the first panel."""
    ep, [s], ids = episode(c, unify=True)
    ep = lit(c, ep)
    if colour:
        ep = pick(c, ep, s, reference_panel_id=ids[0])
        _, ep = run_colour(c, ep, [s])
    else:
        ep = with_settings(c, ep, colour_match=False)
    return ep, s, ids


def run_unify(c, ep, panel_ids, done=True):
    r = c.post(f"/comics/{ep['id']}/runs", json={"expected_revision": ep["revision"], "request_id": str(uuid.uuid4()),
                                                 "stage": "unify", "panel_ids": panel_ids})  # fmt: skip
    if r.status_code != 202:
        return r, ep
    if done:
        wait_for(c, r.json()["job_id"], "done")
    return r, get(c, ep)


def unify_settings(c, ep, **values):
    return with_settings(c, ep, unify={**ep["settings"]["unify"], **values})


def test_the_default_pass_redraws_what_the_page_shows_at_low_strength(c, i2i, detail):
    ep, _, [a, b] = setup(c)
    assert "unifying pass was never run" in export(c, ep).json()["detail"]
    matched = ep["colour"][b]["result"]["matched_id"]
    assert ep["unify"][b]["source_id"] == matched and ep["unify"][a]["source_id"] == art(c, ep, 0)  # identity: the art
    r, ep = run_unify(c, ep, [b, a])  # run in reading order whatever the order named
    assert r.status_code == 202, r.text
    sent = i2i.requests
    assert [q["source"] for q in sent] == [art(c, ep, 0), matched]
    for q, pid in zip(sent, (a, b)):
        assert q["strength"] == 0.25 and q["steps"] == 30 and q["batch"] == 1 and q["detail_faces"] is None
        assert q["seed"] == service.unify_seed(SimpleNamespace(id=uuid.UUID(pid)))
        assert "sunset" in q["prompt"] and not q.get("controls")  # the scene's light; no pose unless retained
    assert detail.requests == []  # no face detail inside the pass
    view = ep["unify"][b]
    rec = view["result"]
    assert view["current"] and view["shown_id"] == rec["unified_id"] and rec["pre_unify_id"] == matched
    made = artifact(c, ep, rec["unified_id"])
    assert made["pipeline"] == "i2i.anima" and json.loads(made["parent_ids"]) == [matched]
    assert c.get("/artifacts").json()["items"] == []  # an episode asset, never the gallery's
    kept = json.loads(c.get(f"/jobs/{r.json()['job_id']}").json()["request_json"])["items"]
    assert [it["request"]["prompt"] for it in kept] == [q["prompt"] for q in sent]  # the exact prompts, in the job
    assert ep["unify_run"]["status"] == "review" and ep["unify_run"]["done"] == 2 and ep["unify_estimate"]["samples"] == 2
    assert export(c, ep).status_code == 200
    # Nothing changed: nothing to run.
    r, _ = run_unify(c, ep, [a, b])
    assert r.status_code == 422 and "nothing to run" in r.json()["detail"]


def test_the_seed_is_the_panels_own_and_stable():
    p, q = SimpleNamespace(id=uuid.uuid4()), SimpleNamespace(id=uuid.uuid4())  # unify_seed reads only the id
    assert service.unify_seed(p) == service.unify_seed(p) != service.unify_seed(q)
    assert 0 <= service.unify_seed(p) < 2**32


def test_strength_stays_within_the_light_range(c):
    ep, _, _ = setup(c, colour=False)
    for bad in (0.19, 0.36):
        r = save(c, ep, settings={**ep["settings"], "unify": {**ep["settings"]["unify"], "strength": bad}})
        assert r.status_code == 422, bad
    ep = unify_settings(c, ep, strength=0.35)
    assert ep["settings"]["unify"]["strength"] == 0.35


def test_a_rerun_draws_from_the_pre_unify_image_never_from_a_pass(c, i2i):
    ep, s, [a, b] = setup(c)
    _, ep = run_unify(c, ep, [a, b])
    first = ep["unify"][b]["result"]
    ep = unify_settings(c, ep, strength=0.3)
    view = get(c, ep)["unify"][b]
    assert not view["current"] and view["shown_id"] == first["pre_unify_id"]  # a stale pass is never drawn
    assert "unifying pass is stale" in export(c, ep).json()["detail"]
    _, ep = run_unify(c, ep, [a, b])
    second = ep["unify"][b]["result"]
    assert second["unified_id"] != first["unified_id"] and i2i.requests[-1]["source"] == first["pre_unify_id"]
    assert i2i.requests[-1]["strength"] == 0.3
    # Colour matching again draws from the art, never from the pass.
    ep = pick(c, ep, s, strength=0.8)
    _, ep = run_colour(c, ep, [s])
    assert ep["colour"][b]["result"]["source_id"] == art(c, ep, 1)
    assert ep["unify"][b]["source_id"] == ep["colour"][b]["result"]["matched_id"] and not ep["unify"][b]["current"]


def test_use_original_and_off_keep_both_images_and_run_nothing(c):
    ep, _, [a, b] = setup(c)
    _, ep = run_unify(c, ep, [a, b])
    rec, ran = ep["unify"][b]["result"], ep["unify_run"]["id"]
    ep = unify_settings(c, ep, original=[b])
    view = ep["unify"][b]
    assert view["active"] == "original" and not view["required"] and view["shown_id"] == rec["pre_unify_id"]
    assert view["result"] == rec and view["current"]  # kept, not deleted
    assert export(c, ep).status_code == 200
    ep = unify_settings(c, ep, original=[])
    assert ep["unify"][b]["shown_id"] == rec["unified_id"]
    ep = unify_settings(c, ep, enabled=False)
    assert all(not ep["unify"][p]["required"] and ep["unify"][p]["shown_id"] == ep["colour"][p]["shown_id"] for p in (a, b))
    r, _ = run_unify(c, ep, [a])
    assert r.status_code == 422 and "off" in r.json()["detail"]
    assert export(c, ep).status_code == 200
    ep = unify_settings(c, ep, enabled=True)
    assert all(ep["unify"][p]["current"] for p in (a, b)) and ep["unify"][b]["shown_id"] == rec["unified_id"]
    assert ep["unify_run"]["id"] == ran  # no pass ran for any of it
    # Every parent is kept: the art, the match and the pass.
    assert art(c, ep, 1) == ep["colour"][b]["result"]["source_id"] and json.loads(artifact(c, ep, rec["unified_id"])["parent_ids"]) == [rec["pre_unify_id"]]


def test_a_lighting_change_stales_the_pass_not_the_colour_match(c):
    ep, s, [a, b] = setup(c)
    _, ep = run_unify(c, ep, [a, b])
    ep = lit(c, ep, "night, moonlight")
    assert ep["colour"][b]["current"]  # the match reads no prompt
    assert not ep["unify"][b]["current"] and not ep["unify"][a]["current"]
    # A stale colour match holds the pass until it is matched again.
    ep = pick(c, ep, s, strength=0.7)
    assert ep["unify"][b]["error"].startswith("its scene colour match is not current")
    r, _ = run_unify(c, ep, [b])
    assert r.status_code == 422 and "colour match" in r.json()["detail"]


def test_monochrome_is_passed_with_its_mono_prompt_and_drawn_grey(c, i2i):
    ep, _, [a, b] = setup(c, colour=False)
    ep = lit(c, ep, "sunset, blue sky")
    ep = with_settings(c, ep, colour_mode="monochrome")
    _, ep = run_unify(c, ep, [a, b])
    q = i2i.requests[-1]
    assert q["prompt"].startswith("monochrome, greyscale, screentone") and "blue sky" not in q["prompt"]
    assert q["source"] == art(c, ep, 1)  # colour matching skips monochrome
    r = export(c, ep)
    assert r.status_code == 200, r.text
    png = c.get(f"/comics/{ep['id']}/exports/{r.json()[0]['id']}").content
    px = np.asarray(Image.open(io.BytesIO(png)).convert("RGB"))
    x, y = render.W // 2, round(render.H * 0.25)  # inside panel 1 (the pass made it green)
    assert px[y, x, 0] == px[y, x, 1] == px[y, x, 2]


def test_a_cancel_keeps_the_passed_panel_and_a_rerun_passes_only_the_rest(c, i2i):
    ep, _, [a, b] = setup(c, colour=False)
    i2i.hold.clear()
    r, ep = run_unify(c, ep, [a, b], done=False)
    assert i2i.started.wait(10)
    ep = get(c, ep)
    assert ep["unify_run"]["at"] == b and ep["unify_run"]["done"] == 1 and ep["unify"][a]["current"]
    c.post(f"/comics/{ep['id']}/runs/{r.json()['run_id']}/cancel")
    i2i.hold.set()
    wait_for(c, r.json()["job_id"], "cancelled")
    ep = get(c, ep)
    assert ep["unify_run"]["status"] == "cancelled" and ep["unify"][a]["current"] and not ep["unify"][b]["current"]
    before = len(i2i.requests)
    r, ep = run_unify(c, ep, [a, b])
    assert r.status_code == 202 and len(i2i.requests) == before + 1 and i2i.requests[-1]["source"] == art(c, ep, 1)
    assert ep["unify"][a]["current"] and ep["unify"][b]["current"]


def test_a_deleted_panel_leaves_use_original(c):
    ep, _, [_, b] = setup(c, colour=False)
    ep = unify_settings(c, ep, original=[b])
    page = ep["pages"][0]
    page["panels"] = [p for p in page["panels"] if p["id"] != b]
    r = save(c, ep)
    assert r.status_code == 200, r.text
    assert r.json()["settings"]["unify"]["original"] == []


def test_a_render_run_names_one_panel(c):
    ep, _, [a, b] = setup(c, colour=False)
    r = c.post(f"/comics/{ep['id']}/runs", json={"expected_revision": ep["revision"], "request_id": "x", "stage": "render", "panel_ids": [a, b]})
    assert r.status_code == 422
