"""Phase 18: the unifying pass through the app: imported synthetic art, fake i2i, the real
comic.unify recipe and the real colour stage before it. Phase 21: per-panel SeedVR2 after them."""

import io
import json
import re
import sys
import threading
import uuid
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from conftest import PATIENCE, wait_for
from fastapi.testclient import TestClient
from PIL import Image
from test_comic import FakeDetail, FakeI2I, FakeT2I, export_file, get, save
from test_comic_bubbles import Bodies, Faces, placed_ep, two_speakers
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
from studio.comic.models import Crop, Panel, PanelUnify, rect
from studio.jobs.store import Artifact, Episode, Job
from studio.engine.registry import ModelRegistry
from studio.pipelines.base import registry
from studio.pipelines.upscale_seedvr2 import DIT, VAE, UpscaleSeedVR2
from studio.recipes.comic import ComicBubbles, ComicColour, ComicColourMatch, ComicRender, ComicUnify, ComicUpscale


class HeldI2I(FakeI2I):
    """i2i that holds every call after the first until `hold` is set; `started` tells the second began."""

    def __init__(self):
        super().__init__()
        self.hold, self.started = threading.Event(), threading.Event()
        self.hold.set()

    def run(self, req, ctx):
        if self.requests:
            self.started.set()
            assert self.hold.wait(PATIENCE), "hold was never released"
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


def saved_unify(c, ep, panel_ids):
    """Saved pre-hybrid post images remain readable; no retired generation entry point is invoked."""
    store = c.app.state.store;row = store.get(Episode, ep['id'])
    ps, sc, es, st = service.pages(row), service.script(row), service.settings(row), service.state(row)
    tints = service.colour_view(ps, st, sc, es)[1];rid = str(uuid.uuid4());plans = {}
    job = store.add(Job(pipeline='comic.unify', request_json=json.dumps({'episode_id': ep['id']}), status='done'))
    outputs, steps = [], []
    for pid in panel_ids:
        p = service.panel(ps, pid);plan = service.unify_plan(ps, st, sc, es, p, tints[pid])
        assert plan and not plan['error'], plan
        request = plan['request'];plans[pid] = plan
        path = f'historical-pass-{uuid.uuid4()}.png';Image.new('RGB', (64, 90), (40, 200, 90)).save(c.app.state.queue.data_dir / path)
        art = store.add(Artifact(job_id=job.id, pipeline='i2i.anima', path=path, width=64, height=90,
                                 request_json=json.dumps(request), parent_ids=json.dumps([request['source']]), seed=request['seed']))
        request_hash = service._hash(request)
        rec = PanelUnify(status='done', pre_unify_id=request['source'], unified_id=art.id, seed=request['seed'],
                         request_hash=request_hash, hash=plan['hash'], run_id=rid, seconds=1).model_dump(mode='json')
        st.setdefault('unify', {})[pid] = {'run_id': rid, 'result': rec}
        st.setdefault('sizes', {})[str(art.id)] = [64, 90];outputs.append(art.id)
        steps.append({'target': pid, 'pipeline': 'i2i.anima', 'request_hash': request_hash,
                      'seed': request['seed'], 'parents': [request['source']], 'outputs': [art.id]})
    st['runs'][rid] = {'id': rid, 'stage': 'unify', 'targets': panel_ids, 'request_id': rid,
                      'input_hash': service._hash(plans), 'job_id': job.id, 'status': 'review', 'outputs': outputs,
                      'error': None, 'attention': None, 'plans': plans, 'steps': steps, 'seconds': dict.fromkeys(panel_ids, 1), 'at': None}
    st['unify_run'] = rid;service.put_state(store, row.id, st)
    return get(c, ep)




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
    ep = saved_unify(c, ep, [a, b])
    first = ep["unify"][b]["result"]
    ep = unify_settings(c, ep, strength=0.3)
    view = get(c, ep)["unify"][b]
    assert not view["current"] and view["shown_id"] == first["pre_unify_id"]  # a stale pass is never drawn
    assert "unifying pass is stale" in export(c, ep).json()["detail"]
    ep = saved_unify(c, ep, [a, b])
    second = ep["unify"][b]["result"]
    assert second["unified_id"] != first["unified_id"] and json.loads(artifact(c, ep, second["unified_id"])["request_json"])["source"] == first["pre_unify_id"]
    assert json.loads(artifact(c, ep, second["unified_id"])["request_json"])["strength"] == 0.3
    # Colour matching again draws from the art, never from the pass.
    ep = pick(c, ep, s, strength=0.8)
    _, ep = run_colour(c, ep, [s])
    assert ep["colour"][b]["result"]["source_id"] == art(c, ep, 1)
    assert ep["unify"][b]["source_id"] == ep["colour"][b]["result"]["matched_id"] and not ep["unify"][b]["current"]


def test_use_original_and_off_keep_both_images_and_run_nothing(c):
    ep, _, [a, b] = setup(c)
    ep = saved_unify(c, ep, [a, b])
    rec, ran = ep["unify"][b]["result"], ep["unify_run"]["id"]
    ep = unify_settings(c, ep, original=[b])
    view = ep["unify"][b]
    assert view["active"] == "original" and not view["required"] and view["shown_id"] == rec["pre_unify_id"]
    assert view["result"] == rec and view["current"]  # kept, not deleted
    assert export(c, ep).status_code == 202
    ep = unify_settings(c, ep, original=[])
    assert ep["unify"][b]["shown_id"] == rec["unified_id"]
    ep = unify_settings(c, ep, enabled=False)
    assert all(not ep["unify"][p]["required"] and ep["unify"][p]["shown_id"] == ep["colour"][p]["shown_id"] for p in (a, b))
    r, _ = run_unify(c, ep, [a])
    assert r.status_code == 422 and "MOSS" in r.json()["detail"] and "Anima" in r.json()["detail"]
    assert export(c, ep).status_code == 202
    ep = unify_settings(c, ep, enabled=True)
    assert all(ep["unify"][p]["current"] for p in (a, b)) and ep["unify"][b]["shown_id"] == rec["unified_id"]
    assert ep["unify_run"]["id"] == ran  # no pass ran for any of it
    # Every parent is kept: the art, the match and the pass.
    assert art(c, ep, 1) == ep["colour"][b]["result"]["source_id"] and json.loads(artifact(c, ep, rec["unified_id"])["parent_ids"]) == [rec["pre_unify_id"]]


def test_a_lighting_change_stales_the_pass_not_the_colour_match(c):
    ep, s, [a, b] = setup(c)
    ep = saved_unify(c, ep, [a, b])
    ep = lit(c, ep, "night, moonlight")
    assert ep["colour"][b]["current"]  # the match reads no prompt
    assert not ep["unify"][b]["current"] and not ep["unify"][a]["current"]
    # A stale colour match holds the pass until it is matched again.
    ep = pick(c, ep, s, strength=0.7)
    assert ep["unify"][b]["error"].startswith("its scene colour match is not current")
    r, _ = run_unify(c, ep, [b])
    assert r.status_code == 422 and "MOSS" in r.json()["detail"] and "Anima" in r.json()["detail"]


def test_monochrome_is_passed_with_its_mono_prompt_and_drawn_grey(c, i2i):
    ep, _, [a, b] = setup(c, colour=False)
    ep = lit(c, ep, "sunset, blue sky")
    ep = with_settings(c, ep, colour_mode="monochrome")
    ep = saved_unify(c, ep, [a, b])
    q = json.loads(artifact(c, ep, ep["unify"][b]["result"]["unified_id"])["request_json"])
    assert q["prompt"].startswith("monochrome, greyscale, screentone") and "blue sky" not in q["prompt"]
    assert q["source"] == art(c, ep, 1)  # colour matching skips monochrome
    r = export(c, ep)
    assert r.status_code == 202, r.text
    png = export_file(c, ep, r)
    px = np.asarray(Image.open(io.BytesIO(png)).convert("RGB"))
    x, y = render.W // 2, round(render.H * 0.25)  # inside panel 1 (the pass made it green)
    assert px[y, x, 0] == px[y, x, 1] == px[y, x, 2]




def test_a_deleted_panel_leaves_use_original(c):
    ep, _, [_, b] = setup(c, colour=False)
    ep = unify_settings(c, ep, original=[b])
    page = ep["pages"][0]
    page["panels"] = [p for p in page["panels"] if p["id"] != b]
    r = save(c, ep)
    assert r.status_code == 200, r.text
    assert r.json()["settings"]["unify"]["original"] == []




# --- per-panel upscaling (phase 21): SeedVR2's CLI stubbed (fake_seedvr2.py), the real pipeline and comic.upscale


class HeldUpscaler(UpscaleSeedVR2):
    """The real upscale.seedvr2 over the fake CLI, recording each request and the colours of the
    image it was given; every call after the first waits for `hold` (cancellable) once it is cleared."""

    def __init__(self, weights):
        super().__init__([sys.executable, str(Path(__file__).parent / "fake_seedvr2.py")], weights, sage=False)
        self.calls, self.inputs = [], []
        self.hold, self.started = threading.Event(), threading.Event()
        self.hold.set()

    def run(self, req, ctx):
        self.calls.append(req.model_dump())
        with Image.open(req._source.path) as im:
            self.inputs.append(im.convert("RGB").getcolors(1 << 16))
        if len(self.calls) > 1:
            self.started.set()
            while not self.hold.wait(0.05):
                ctx.check_cancel()
        return super().run(req, ctx)


@pytest.fixture
def weights(tmp_path):
    d = tmp_path / "seedvr2"
    d.mkdir()
    for f in (DIT, VAE):
        (d / f).write_bytes(b"\0")
    return d


@pytest.fixture
def upscaler(weights):
    return HeldUpscaler(weights)


@pytest.fixture
def faces():
    return Faces([((0.62, 0.3, 0.78, 0.55), 0.9), ((0.22, 0.3, 0.38, 0.55), 0.8)])


@pytest.fixture
def uc(settings, fake, i2i, detail, upscaler, faces):
    bodies = Bodies([((0.55, 0.25, 0.85, 1.0), 0.9), ((0.15, 0.25, 0.45, 1.0), 0.9)])
    pipelines = registry(ComicRender(), FakeT2I(), i2i, detail, ComicColour(), ComicColourMatch(), ComicUnify(), ComicUpscale(),
                         upscaler, ComicBubbles(faces, bodies), fake)  # fmt: skip
    with TestClient(create_app(settings, pipelines, ModelRegistry({})), base_url="http://127.0.0.1") as client:
        yield client


def upscale_settings(c, ep, **values):
    return with_settings(c, ep, upscale={**ep["settings"]["upscale"], **values})


def run_upscale(c, ep, panel_ids, done="done"):
    r = c.post(f"/comics/{ep['id']}/runs", json={"expected_revision": ep["revision"], "request_id": str(uuid.uuid4()),
                                                 "stage": "upscale", "panel_ids": panel_ids})  # fmt: skip
    if r.status_code == 202 and done:
        wait_for(c, r.json()["job_id"], done)
    return r, get(c, ep)


def panel_image(c, ep, page_id) -> str:
    """The first panel's <image> placement on the stored page's SVG (x, y, width and height)."""
    svg = c.get(f"/comics/{ep['id']}/pages/{page_id}/svg").text
    return re.search(r'<image (x="[^"]+" y="[^"]+" width="[^"]+" height="[^"]+")', svg)[1]


def boxed(ep):
    return [(b["box"], b["tail"]) for b in ep["pages"][0]["bubbles"]]


def frame(*bounds, mode="cover"):
    return Panel(polygon=rect(*bounds), crop=Crop(mode=mode))


def test_the_target_is_what_the_frame_draws_within_the_scale_bounds_and_the_cap():
    # A half page (851 × 1200 px) of 800 × 1000 art needs 1.2: raised to SeedVR2's lowest 1.5.
    t = service.upscale_target(frame(0, 0, 0.5, 0.5), (800, 1000))
    assert t["need"] == 1.2 and t["scale"] == 1.5 and t["target_size"] == (1200, 1500) and t["shortfall"] is None
    # Tiny art on a whole page needs 17: SeedVR2's highest 4, the rest recorded as a shortfall.
    t = service.upscale_target(frame(0, 0, 1, 1), (100, 140))
    assert t["scale"] == 4 and t["target_size"] == (400, 560) and t["shortfall"] == pytest.approx(1 - 4 / t["need"], abs=1e-3)
    # A wide frame needing 4 is capped at a 2400-pixel long side; the cap's loss is a shortfall too.
    t = service.upscale_target(frame(0, 0, 1, 0.5), (1000, 300))
    assert t["scale"] == 4 and t["target_size"] == (2400, 720) and t["shortfall"] == 0.4
    # Art covering its frame is sufficient; contain fits it inside, so it needs less than cover.
    assert service.upscale_target(frame(0, 0, 1, 1), (1702, 2400))["sufficient"]
    assert service.upscale_target(frame(0, 0, 0.5, 0.5, mode="contain"), (2000, 1000))["sufficient"]
    assert not service.upscale_target(frame(0, 0, 0.5, 0.5), (2000, 1000))["sufficient"]
    # Art already 2400 long gains nothing under the cap: no request, the shortfall still said.
    t = service.upscale_target(frame(0, 0, 1, 0.5), (2400, 600))
    assert t["sufficient"] and t["scale"] is None and t["shortfall"] == 0.5


def test_an_upscale_is_off_by_default_shown_in_place_and_reversible(uc, upscaler, faces):
    ep = two_speakers(uc)
    ep["pages"][0]["sfx"] = [{"text": "쾅", "x": 0.5, "y": 0.3}]
    r = save(uc, ep)
    assert r.status_code == 200, r.text
    ep = r.json()
    page_id, pid = ep["pages"][0]["id"], ep["pages"][0]["panels"][0]["id"]
    art_id = ep["pages"][0]["panels"][0]["image_id"]
    _, ep = placed_ep(uc, ep)
    before, placed = panel_image(uc, ep, page_id), boxed(ep)
    first = export(uc, ep)
    assert first.status_code == 202, first.text
    view = ep["upscale"][pid]
    # Off by default: the estimate is there, nothing runs and SeedVR2 is never called.
    assert ep["settings"]["upscale"] == {"enabled": False, "panels": {}, "original": []}
    assert view["status"] == "skipped_disabled" and not view["required"] and view["shown_id"] == art_id
    assert view["target_size"] == [2016, 1152] and view["scale"] == 1.5 and view["max_resolution"] == 2400  # 1.25 needed: the 1.5 floor
    r, _ = run_upscale(uc, ep, [pid])
    assert r.status_code == 422 and "needs an upscale" in r.json()["detail"]
    assert upscaler.calls == []

    ep = upscale_settings(uc, ep, panels={pid: True})  # the panel's override
    assert ep["upscale"][pid]["enabled_override"] is True and ep["upscale"][pid]["status"] is None
    assert "upscale was never run" in export(uc, ep).json()["detail"]
    r, ep = run_upscale(uc, ep, [pid])
    assert r.status_code == 202, r.text
    [sent] = upscaler.calls
    assert sent["source"] == art_id and sent["scale"] == 1.5 and sent["max_resolution"] == 2400 and sent["batch_size"] == 1
    assert upscaler.inputs == [[(1344 * 768, (90, 120, 160))]]  # the bare art: no balloon, no lettering, no SFX
    view = ep["upscale"][pid]
    out = artifact(uc, ep, view["output_id"])
    assert view["status"] == "done" and view["current"] and view["shown_id"] == view["output_id"]
    assert view["output_size"] == [out["width"], out["height"]] == [2016, 1152]  # the Artifact's own pixels
    assert out["pipeline"] == "upscale.seedvr2" and json.loads(out["parent_ids"]) == [art_id]
    assert json.loads(out["request_json"])["scale"] == 1.5  # its concrete options
    assert ep["upscale_run"]["status"] == "review" and ep["upscale_estimate"]["samples"] == 1
    # The base art keeps its id; what reads the shown image is invalidated: detection, placement, export.
    assert ep["pages"][0]["panels"][0]["image_id"] == art_id
    assert ep["occupancy"][pid]["image_id"] == view["output_id"] and ep["occupancy"][pid]["detected"] is None
    assert ep["bubbles"][page_id]["status"] == "stale"
    assert next(e for e in ep["exports"] if e["id"] == first.json()["export_id"])["stale"]
    # Placed from normalized coordinates: the art sits where it did, the balloons go where they went.
    assert panel_image(uc, ep, page_id) == before
    _, ep = placed_ep(uc, ep)
    assert faces.calls == 2 and boxed(ep) == placed
    r = export(uc, ep)
    assert r.status_code == 202, r.text
    png = Image.open(io.BytesIO(export_file(uc, ep, r)))
    assert png.size == (render.W, render.H) == (1702, 2400)
    # Turned off: the source returns and the export made from it reads current again; the upscale is
    # kept. A detection is of the image shown, so placing again detects the source again, to the same boxes.
    ep = upscale_settings(uc, ep, panels={pid: False})
    view = ep["upscale"][pid]
    assert view["status"] == "skipped_disabled" and view["shown_id"] == art_id and view["result"]["output_id"] == out["id"]
    assert not next(e for e in ep["exports"] if e["id"] == first.json()["export_id"])["stale"]
    assert ep["occupancy"][pid]["image_id"] == art_id and ep["bubbles"][page_id]["status"] == "stale"
    _, ep = placed_ep(uc, ep)
    assert faces.calls == 3 and boxed(ep) == placed and panel_image(uc, ep, page_id) == before
    assert export(uc, ep).status_code == 202 and len(upscaler.calls) == 1


def test_the_source_is_the_pass_and_a_cancel_keeps_the_upscaled_panel(uc, upscaler):
    ep, _, [a, b] = setup(uc)  # colour matched
    ep = upscale_settings(uc, ep, enabled=True)
    assert "unifying pass is not current" in ep["upscale"][a]["error"]  # waits for the pass before it
    ep = saved_unify(uc, ep, [a, b])
    assert [ep["upscale"][p]["source_id"] for p in (a, b)] == [ep["unify"][p]["result"]["unified_id"] for p in (a, b)]
    upscaler.hold.clear()
    r, ep = run_upscale(uc, ep, [b, a], done=None)  # in reading order whatever the order named
    assert r.status_code == 202, r.text
    assert upscaler.started.wait(PATIENCE)
    ep = get(uc, ep)
    assert ep["upscale_run"]["at"] == b and ep["upscale_run"]["done"] == 1 and ep["upscale"][a]["status"] == "done"
    uc.post(f"/comics/{ep['id']}/runs/{r.json()['run_id']}/cancel")
    wait_for(uc, r.json()["job_id"], "cancelled")
    upscaler.hold.set()
    ep = get(uc, ep)
    assert ep["upscale_run"]["status"] == "cancelled" and ep["upscale"][a]["status"] == "done" and ep["upscale"][b]["status"] is None
    assert ep["upscale"][b]["shown_id"] == ep["unify"][b]["result"]["unified_id"]  # never a half-made upscale
    # A rerun upscales only the panel still missing; a pass's Use original then makes the source stale.
    r, ep = run_upscale(uc, ep, [a, b])
    assert r.status_code == 202 and [q["source"] for q in upscaler.calls] == [ep["upscale"][p]["source_id"] for p in (a, b, b)]
    assert all(ep["upscale"][p]["status"] == "done" for p in (a, b))
    ep = unify_settings(uc, ep, original=[b])
    view = ep["upscale"][b]
    assert view["source_id"] == ep["unify"][b]["result"]["pre_unify_id"] and not view["current"] and view["shown_id"] == view["source_id"]
    assert "upscale is stale" in export(uc, ep).json()["detail"]


def test_a_failed_or_missing_model_keeps_the_source_usable_and_never_reports_success(uc, upscaler, weights, monkeypatch):
    ep, _, [a, b] = episode(uc)
    r, _ = run_upscale(uc, upscale_settings(uc, ep, enabled=True), [a])
    assert r.status_code == 422 and "colour match is not current" in r.json()["detail"]  # waits for the stage before it
    ep = with_settings(uc, get(uc, ep), colour_match=False)
    arts = [art(uc, ep, 0), art(uc, ep, 1)]
    monkeypatch.setenv("FAKE_SEEDVR2", "fail")
    r, ep = run_upscale(uc, ep, [a], done="failed")
    assert r.status_code == 202, r.text
    view = ep["upscale"][a]
    assert view["status"] == "failed" and "exited with code 3" in view["error"] and view["output_id"] is None
    assert view["shown_id"] == arts[0] and [art(uc, ep, 0), art(uc, ep, 1)] == arts and ep["upscale_run"]["status"] == "failed"
    assert "upscale failed" in export(uc, ep).json()["detail"]
    # A pass turned on after the failure, not run: the retry waits for it, never sent the pre-unify image.
    ep = unify_settings(uc, ep, enabled=True)
    view = ep["upscale"][a]
    assert view["status"] == "failed" and "unifying pass is not current" in view["waits"]
    r, ep = run_upscale(uc, ep, [a])
    assert r.status_code == 422 and "unifying pass is not current" in r.json()["detail"] and len(upscaler.calls) == 1
    ep = unify_settings(uc, ep, enabled=False)
    assert ep["upscale"][a]["waits"] is None and ep["upscale"][a]["status"] == "failed"
    # Skipping explicitly exports the source: showing it, or turning the panels off.
    ep = upscale_settings(uc, ep, original=[a], panels={b: False})
    assert ep["upscale"][a]["active"] == "source" and export(uc, ep).status_code == 202
    # The preflight: with a weight gone nothing is queued, and the source stays shown.
    (weights / DIT).unlink()
    ep = upscale_settings(uc, ep, original=[])
    calls = len(upscaler.calls)
    r, ep = run_upscale(uc, ep, [a])
    assert r.status_code == 422 and "weights are missing" in r.json()["detail"] and len(upscaler.calls) == calls
    assert ep["upscale"][a]["shown_id"] == arts[0]


def test_a_source_covering_its_frame_is_skipped_as_sufficient(uc, upscaler):
    ep, _, [a, b] = episode(uc)
    ep = with_settings(uc, ep, colour_match=False)
    buf = io.BytesIO()
    Image.new("RGB", (1600, 1100), (30, 60, 90)).save(buf, "PNG")  # its frame is 1532 × 1032 px
    r = uc.post(f"/comics/{ep['id']}/imports", files={"file": ("big.png", buf.getvalue(), "image/png")},
                data={"panel_id": a, "expected_revision": str(ep["revision"])})  # fmt: skip
    assert r.status_code == 200, r.text
    ep = upscale_settings(uc, r.json(), enabled=True, panels={b: False})
    view = ep["upscale"][a]
    assert view["status"] == "skipped_sufficient" and not view["required"] and view["scale"] is None
    r, _ = run_upscale(uc, ep, [a, b])
    assert r.status_code == 422 and upscaler.calls == []
    assert export(uc, ep).status_code == 202


def test_the_target_is_from_the_pass_s_own_pixels_not_the_art_it_was_drawn_from(uc, upscaler):
    ep, _, [a, b] = setup(uc, colour=False)
    buf = io.BytesIO()
    Image.new("RGB", (2400, 1600), (30, 60, 90)).save(buf, "PNG")  # covers its 1532 × 1032 px frame
    r = uc.post(f"/comics/{ep['id']}/imports", files={"file": ("big.png", buf.getvalue(), "image/png")},
                data={"panel_id": a, "expected_revision": str(ep["revision"])})  # fmt: skip
    assert r.status_code == 200, r.text
    ep = upscale_settings(uc, r.json(), enabled=True, panels={b: False})
    ep = saved_unify(uc, ep, [a])
    # The pass (the fake i2i's 64 × 90) is what an upscale enlarges: far short of the frame.
    view = ep["upscale"][a]
    assert view["source_id"] == ep["unify"][a]["result"]["unified_id"] and view["required"] and view["status"] is None
    assert view["scale"] == 4 and view["target_size"] == [256, 360] and view["shortfall"] > 0.8
    r, ep = run_upscale(uc, ep, [a])
    assert r.status_code == 202 and upscaler.calls[0]["scale"] == 4
    assert ep["upscale"][a]["output_size"] == [256, 360] and ep["upscale"][a]["status"] == "done"
    # A pass recorded before its size was: i2i's own rule, a side rounded to 16 within 256–2048.
    p = frame(0, 0, 1, 1)
    p.render_size = (3000, 1000)
    assert service.upscale_source_size(p, {}, 5, {"result": {"unified_id": 5}}) == (2048, 992)
    assert service.upscale_source_size(p, {"sizes": {"5": [64, 90]}}, 5, {"result": {"unified_id": 5}}) == (64, 90)
    assert service.upscale_source_size(p, {}, 4, {"result": {"unified_id": 5}}) == (3000, 1000)  # its original


def test_a_deleted_panel_leaves_its_upscale_settings(uc):
    ep, _, [_, b] = episode(uc)
    ep = upscale_settings(uc, ep, panels={b: True}, original=[b])
    page = ep["pages"][0]
    page["panels"] = [p for p in page["panels"] if p["id"] != b]
    r = save(uc, ep)
    assert r.status_code == 200, r.text
    assert r.json()["settings"]["upscale"] == {"enabled": False, "panels": {}, "original": []}
