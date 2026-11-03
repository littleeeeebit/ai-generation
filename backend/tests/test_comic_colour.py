"""Phase 17: scene colour matching. The LAB transform on synthetic images, and the colour stage
through the app: fake t2i, imported synthetic art, the real comic.colour recipe and step."""

import io
import json
import threading
import uuid

import numpy as np
import pytest
from conftest import PATIENCE, wait_for
from fastapi.testclient import TestClient
from PIL import Image
from test_comic import FakeDetail, FakeT2I, accept, export_page, get, new_episode, render_panel, save

from studio.api.app import create_app
from studio.comic import colour, models, service
from studio.jobs.store import Episode, Job
from studio.engine.registry import ModelRegistry
from studio.pipelines.base import registry
from studio.recipes.comic import ComicColour, ComicColourMatch, ComicRender

# --- the transform


def ramp(size=(96, 64), base=(120, 90, 60), spread=80):
    """An ordinary image: a colour with a diagonal ramp across it."""
    w, h = size
    t = (np.add.outer(np.arange(h), np.arange(w)) / (w + h))[..., None]
    return Image.fromarray(np.clip(np.array(base) + spread * (t - 0.5), 0, 255).astype(np.uint8), "RGB")


SYNTHETIC = {
    "constant": Image.new("RGB", (80, 60), (128, 128, 128)),
    "black": Image.new("RGB", (80, 60), (0, 0, 0)),
    "white": Image.new("RGB", (80, 60), (255, 255, 255)),
    "saturated": Image.new("RGB", (80, 60), (255, 0, 0)),
    "ordinary": ramp(),
}


@pytest.mark.parametrize("src", SYNTHETIC)
@pytest.mark.parametrize("ref", SYNTHETIC)
def test_every_synthetic_pair_gives_a_finite_clamped_transform(src, ref):
    out, t = colour.match(SYNTHETIC[src], SYNTHETIC[ref], 0.5)
    assert out.size == SYNTHETIC[src].size and out.mode == "RGB"
    for k, n in {"mean_src": 3, "std_src": 3, "mean_ref": 3, "std_ref": 3, "scale": 2, "levels_src": 3, "levels_ref": 3}.items():
        assert len(t[k]) == n and all(np.isfinite(t[k])), (k, t[k])
    for s in [*t["scale"], t["span"], t["gamma"], t["chroma_gain"]]:
        assert colour.SCALE[0] <= s <= colour.SCALE[1], t
    assert t["blend"] == 0.5 and t["version"] == colour.VERSION and np.isfinite(t["gap"])


def test_a_flat_source_never_divides_by_zero_and_a_flat_reference_clamps_low():
    _, t = colour.match(SYNTHETIC["constant"], ramp(), 1.0)
    assert max(t["std_src"]) < 0.01 and t["scale"] == [2.0, 2.0]  # float32 noise at most
    _, t = colour.match(ramp(), SYNTHETIC["constant"], 1.0)
    assert t["scale"] == [0.5, 0.5] and t["span"] == 0.5


def measure(im):
    lab = colour._lab(im)[0]
    return colour.levels(lab), colour.chroma(lab, colour._retained(lab, None))


def test_zero_strength_is_the_source_and_full_strength_takes_the_reference_levels_and_chroma():
    src, ref = ramp(), ramp(base=(40, 90, 200), spread=60)
    out, _ = colour.match(src, ref, 0)
    assert np.array_equal(np.asarray(out), np.asarray(src))
    out, t = colour.match(src, ref, 1.0)
    lv, c = measure(out)
    assert np.allclose(lv, t["levels_ref"], atol=1.5) and abs(c - t["chroma_ref"]) < 1, (lv, c, t)
    half, _ = colour.match(src, ref, 0.5)
    lv, c = measure(half)
    assert np.allclose(lv, (np.array(t["levels_src"]) + t["levels_ref"]) / 2, atol=1.5), lv
    assert abs(c - (t["chroma_src"] + t["chroma_ref"]) / 2) < 1, c


def test_opposite_lighting_keeps_its_blacks_and_saturation_and_reads_far():
    """Version 1's failure, measured live: blue hour moved halfway to sunset came out grey (chroma
    under both panels') with lifted blacks."""
    night, sunset = ramp(base=(10, 40, 110), spread=60), ramp(base=(240, 150, 50), spread=400)
    out, t = colour.match(night, sunset, 0.5)
    lv, c = measure(out)
    # 40 against 47: the gain wanted 2.65 and is capped at SCALE's 2; version 1 gave 20
    assert c >= 0.8 * min(t["chroma_src"], t["chroma_ref"]), (c, t)
    # the black points' midpoint is 11; sRGB gamut clipping lifts dark saturated pixels (17); version 1: 28
    assert lv[0] <= (t["levels_src"][0] + t["levels_ref"][0]) / 2 + 8, (lv, t)
    assert t["gap"] > colour.GAP
    assert colour.match(ramp(), ramp(base=(130, 95, 60)), 0.5)[1]["gap"] < colour.GAP  # ordinary drift


def test_luminance_ends_are_left_out_unless_too_few_pixels_remain():
    big = ramp((200, 200))
    _, t = colour.match(big, big, 0.5)
    assert colour.MIN_SAMPLE <= t["sample_src"] < 200 * 200
    small = ramp((20, 20))  # 400 pixels: under MIN_SAMPLE, so every one counts
    _, t = colour.match(small, small, 0.5)
    assert t["sample_src"] == 400


def test_alpha_is_kept_and_transparent_pixels_do_not_count():
    src = ramp((100, 100)).convert("RGBA")
    a = np.full((100, 100), 255, np.uint8)
    a[:, :50] = 0
    px = np.asarray(src).copy()
    px[:, :50, :3] = (255, 0, 255)  # hidden magenta: it must not steer the statistics
    px[..., 3] = a
    src = Image.fromarray(px, "RGBA")
    out, t = colour.match(src, SYNTHETIC["saturated"], 0.5)
    assert out.mode == "RGBA" and np.array_equal(np.asarray(out)[..., 3], a)
    opaque = colour.stats(colour._lab(ramp((100, 100)).crop((50, 0, 100, 100)))[0])[0]
    assert np.allclose(t["mean_src"], opaque, atol=0.01)


# --- the stage, through the app


@pytest.fixture
def c(settings, fake):
    pipelines = registry(ComicRender(), FakeT2I(), FakeDetail(), ComicColour(), ComicColourMatch(), fake)
    with TestClient(create_app(settings, pipelines, ModelRegistry({})), base_url="http://127.0.0.1") as client:
        yield client


def png(rgb, size=(64, 90)):
    buf = io.BytesIO()
    ramp(size, base=rgb).save(buf, "PNG")
    return buf.getvalue()


def imported(c, ep, panel_id, rgb):
    r = c.post(f"/comics/{ep['id']}/imports", files={"file": ("a.png", png(rgb), "image/png")},
               data={"panel_id": panel_id, "expected_revision": str(ep["revision"])})  # fmt: skip
    assert r.status_code == 200, r.text
    return r.json()


def scene(**tags):
    return {"id": str(uuid.uuid4()), "location_id": None, "lighting_tags": tags.get("light", ""), "time_tags": ""}


def episode(c, scenes=1, per_scene=2, colours=((200, 120, 60), (60, 120, 200), (90, 200, 90), (220, 220, 90)), unify=False):
    """One page of per_scene × scenes panels, one scene each run of them, each panel an imported
    ramp of its own colour. Returns the episode, the scene ids and the panel ids in reading order.
    The unifying pass (phase 18, on by default) is off unless `unify`: these exports check colour."""
    ep = new_episode(c, page_count=1)
    page = ep["pages"][0]
    n = scenes * per_scene
    ss = [scene() for _ in range(scenes)]
    page["panels"] = [{"id": str(uuid.uuid4()), "order": i, "polygon": models.rect(0.05, 0.05 + i * 0.9 / n, 0.9, 0.9 / n - 0.02),
                       "prompt": f"panel {i}", "scene_id": ss[i // per_scene]["id"]} for i in range(n)]  # fmt: skip
    page["bubbles"] = []
    r = save(c, ep, scenes=ss, settings={**ep["settings"], "renderer": "anima", "colour_match": True,
                                      "unify": {**ep["settings"]["unify"], "enabled": unify}})
    assert r.status_code == 200, r.text
    ep = r.json()
    ids = [p["id"] for p in ep["pages"][0]["panels"]]
    for i, pid in enumerate(ids):
        ep = imported(c, ep, pid, colours[i % len(colours)])
    return ep, [s["id"] for s in ss], ids


def accepted_import(c, ep, pid, status='accepted'):
    """Seed a saved legacy render for historical post-stage/export checks, without a retired route."""
    store = c.app.state.store;row = store.get(Episode, ep['id'])
    ps, sc, es, st = service.pages(row), service.script(row), service.settings(row), service.state(row)
    p = service.panel(ps, pid);rid = str(uuid.uuid4())
    job = store.add(Job(pipeline='comic.render', status='done', request_json=json.dumps({'episode_id': ep['id']})))
    st['runs'][rid] = {'id': rid, 'stage': 'render', 'targets': [pid], 'request_id': rid, 'job_id': job.id,
                      'input_hash': service.input_hash(p, sc, es, ps), 'status': status, 'outputs': [p.image_id],
                      'error': None, 'attention': None, 'snapshot': {}, 'steps': [], 'keep': None,
                      'detail_hash': service.detail_hash(es)}
    st['panels'][pid] = {'run_id': rid}
    if status == 'accepted':
        st['panels'][pid]['accepted'] = {'run_id': rid, 'image_id': p.image_id, 'revision': row.revision}
    service.put_state(store, row.id, st)
    return get(c, ep)


def with_settings(c, ep, **values):
    r = save(c, ep, settings={**ep["settings"], **values})
    assert r.status_code == 200, r.text
    return r.json()


def pick(c, ep, scene_id, **values):
    """The scene's colour settings with `values` changed."""
    cols = {**ep["settings"]["scene_colour"]}
    cols[scene_id] = {**cols.get(scene_id, {"reference_panel_id": None, "strength": 0.5, "excluded": []}), **values}
    return with_settings(c, ep, scene_colour=cols)


def run_colour(c, ep, scene_ids, done=True):
    r = c.post(f"/comics/{ep['id']}/runs", json={"expected_revision": ep["revision"], "request_id": str(uuid.uuid4()),
                                                 "stage": "colour", "scene_ids": scene_ids})  # fmt: skip
    assert r.status_code == 202, r.text
    out = r.json()
    if done and out["job_id"] is not None:
        wait_for(c, out["job_id"], "done")
    return out, get(c, ep)


def export(c, ep):
    return export_page(c, ep)


def art(c, ep, i):
    return ep["pages"][0]["panels"][i]["image_id"]


def artifact(c, ep, id):
    return next(a for a in c.get(f"/comics/{ep['id']}/assets").json() if a["id"] == id)


def test_a_scene_is_matched_to_its_reference_and_the_page_draws_the_match(c):
    ep, [s], [a, b] = episode(c)
    assert export(c, ep).status_code == 422  # colour matching on, nothing matched yet
    assert get(c, ep)["colour_scenes"][s]["error"].startswith("no panel of this scene is accepted")
    ep = pick(c, ep, s, reference_panel_id=a)
    out, ep = run_colour(c, ep, [s])
    assert out["job_id"] is not None
    ca, cb = ep["colour"][a], ep["colour"][b]
    assert ca["result"]["status"] == "identity" and ca["current"] and ca["shown_id"] == art(c, ep, 0)
    assert cb["result"]["status"] == "done" and cb["current"] and cb["required"]
    matched = cb["result"]["matched_id"]
    assert cb["shown_id"] == matched and cb["result"]["source_id"] == art(c, ep, 1) and cb["result"]["reference_id"] == art(c, ep, 0)
    made = artifact(c, ep, matched)
    assert made["pipeline"] == "comic.colour_match" and json.loads(made["parent_ids"]) == [art(c, ep, 1), art(c, ep, 0)]
    t = cb["result"]["transform"]
    assert t["blend"] == 0.5 and len(t["source_sha256"]) == 64 and len(t["reference_sha256"]) == 64
    assert c.get("/artifacts").json()["items"] == []  # an episode asset, never the gallery's
    assert export(c, ep).status_code == 202
    # A rerun with nothing changed computes nothing.
    again, _ = run_colour(c, ep, [s])
    assert again["job_id"] is None


def test_far_is_judged_on_view_so_a_new_threshold_reaches_stored_matches(c, monkeypatch):
    ep, [s], [a, b] = episode(c)
    ep = pick(c, ep, s, reference_panel_id=a)
    _, ep = run_colour(c, ep, [s])
    gap = ep["colour"][b]["result"]["transform"]["gap"]
    for threshold, far in ((gap - 0.1, True), (gap + 0.1, False)):
        monkeypatch.setattr(colour, "GAP", threshold)
        view = get(c, ep)["colour"]
        assert view[b]["far"] is far and view[a]["far"] is False  # the reference is identity, never far
    monkeypatch.setattr(colour, "GAP", gap - 0.1)
    ep = pick(c, ep, s, strength=0.8)
    assert get(c, ep)["colour"][b]["far"] is False  # a stale match is not shown, so not judged


class GatedMatch(ComicColourMatch):
    """comic.colour_match held until the test lets it finish."""

    def __init__(self):
        self.gate = threading.Event()
        self.gate.set()

    def run(self, req, ctx):
        assert self.gate.wait(PATIENCE), "the gate was never opened"
        return super().run(req, ctx)


def test_a_late_match_never_replaces_the_current_one(settings, fake):
    """Round 1's P0: a run started at 0.8 that finishes after the strength went back to 0.5 must not
    push out the 0.5 match that is current again; its image stays an episode asset."""
    gated = GatedMatch()
    pipelines = registry(ComicRender(), FakeT2I(), FakeDetail(), ComicColour(), gated, fake)
    with TestClient(create_app(settings, pipelines, ModelRegistry({})), base_url="http://127.0.0.1") as c:
        ep, [s], [a, b] = episode(c)
        ep = pick(c, ep, s, reference_panel_id=a)
        _, ep = run_colour(c, ep, [s])
        first = ep["colour"][b]["result"]["matched_id"]
        gated.gate.clear()
        ep = pick(c, ep, s, strength=0.8)
        out, ep = run_colour(c, ep, [s], done=False)
        ep = pick(c, ep, s, strength=0.5)
        assert get(c, ep)["colour"][b]["current"]
        gated.gate.set()
        wait_for(c, out["job_id"], "done")
        ep = get(c, ep)
        view = ep["colour"][b]
        assert view["current"] and view["result"]["matched_id"] == first and view["shown_id"] == first, view
        assert export(c, ep).status_code == 202
        # Round 2: nor may it replace a stale record. Run at 0.8, save 0.9 before it lands: the
        # 0.8 result is made for neither, so the 0.5 record stays and is current again at 0.5.
        gated.gate.clear()
        ep = pick(c, ep, s, strength=0.8)
        out, ep = run_colour(c, ep, [s], done=False)
        ep = pick(c, ep, s, strength=0.9)
        gated.gate.set()
        wait_for(c, out["job_id"], "done")
        ep = get(c, ep)
        assert ep["colour"][b]["result"]["matched_id"] == first and not ep["colour"][b]["current"]
        ep = pick(c, ep, s, strength=0.5)
        assert ep["colour"][b]["current"] and ep["colour"][b]["shown_id"] == first


def test_zero_strength_needs_no_reference(c):
    """Round 1: with Auto and nothing accepted there is no reference, and strength 0 asks for none."""
    ep, [s], [a, b] = episode(c)
    assert get(c, ep)["colour_scenes"][s]["error"]  # no reference yet
    ep = pick(c, ep, s, strength=0)
    assert get(c, ep)["colour_scenes"][s]["error"] is None
    out, ep = run_colour(c, ep, [s])
    assert out["job_id"] is None
    assert [ep["colour"][p]["result"]["status"] for p in (a, b)] == ["identity", "identity"]
    assert all(ep["colour"][p]["current"] and not ep["colour"][p]["required"] for p in (a, b))
    assert export(c, ep).status_code == 202


def test_a_rerun_draws_from_the_art_never_from_the_match(c):
    ep, [s], [a, b] = episode(c)
    ep = pick(c, ep, s, reference_panel_id=a)
    _, ep = run_colour(c, ep, [s])
    first = ep["colour"][b]["result"]["matched_id"]
    ep = pick(c, ep, s, strength=0.8)
    assert not get(c, ep)["colour"][b]["current"] and get(c, ep)["colour"][a]["current"]
    assert get(c, ep)["colour"][b]["shown_id"] == art(c, ep, 1)  # a stale match is never drawn
    assert "colour match is stale" in export(c, ep).json()["detail"]
    _, ep = run_colour(c, ep, [s])
    second = ep["colour"][b]["result"]
    assert second["matched_id"] != first and second["source_id"] == art(c, ep, 1) and second["strength"] == 0.8
    assert json.loads(artifact(c, ep, second["matched_id"])["request_json"])["source"] == art(c, ep, 1)
    assert art(c, ep, 1) not in (first, second["matched_id"])  # the panel's art was never replaced


def test_zero_strength_records_identity_without_a_job(c):
    ep, [s], [a, b] = episode(c)
    ep = pick(c, ep, s, reference_panel_id=a, strength=0)
    out, ep = run_colour(c, ep, [s])
    assert out["job_id"] is None and ep["colour_scenes"][s]["run"]["status"] == "review"
    cb = ep["colour"][b]
    assert cb["result"]["status"] == "identity" and cb["result"]["matched_id"] is None and cb["shown_id"] == art(c, ep, 1)
    assert not any(j["pipeline"] == "comic.colour" for j in c.get("/jobs").json())


def test_a_reference_change_stales_only_that_scene(c):
    ep, [s1, s2], [a, b, x, y] = episode(c, scenes=2)
    ep = pick(c, ep, s1, reference_panel_id=a)
    ep = pick(c, ep, s2, reference_panel_id=x)
    _, ep = run_colour(c, ep, [s1, s2])
    assert all(ep["colour"][p]["current"] for p in (a, b, x, y))
    ep = pick(c, ep, s1, reference_panel_id=b)
    now = get(c, ep)["colour"]
    assert not now[a]["current"] and not now[b]["current"] and now[x]["current"] and now[y]["current"]
    assert now[a]["planned"] == "done" and now[b]["planned"] == "identity"
    # A new image for a scene's reference stales that scene's matches the same way.
    _, ep = run_colour(c, ep, [s1])
    ep = imported(c, ep, x, (10, 10, 10))
    now = get(c, ep)["colour"]
    assert now[a]["current"] and now[b]["current"] and not now[x]["current"] and not now[y]["current"]


def test_the_default_reference_is_the_first_accepted_panel(c):
    ep, [s], [a, b] = episode(c)
    assert get(c, ep)["colour_scenes"][s]["reference_panel_id"] is None
    ep = accepted_import(c, ep, b)
    view = ep["colour_scenes"][s]
    assert view["reference_panel_id"] == b and view["reference_by"] == "accepted" and view["reference_artifact_id"] == art(c, ep, 1)
    assert ep["colour"][a]["planned"] == "done"


def test_monochrome_and_excluded_panels_schedule_no_lab_job(c):
    ep, [s], [a, b] = episode(c)
    ep = with_settings(c, ep, colour_mode="monochrome")
    assert get(c, ep)["colour"][b]["required"] is False
    out, ep = run_colour(c, ep, [s])
    assert out["job_id"] is None and not any(j["pipeline"] == "comic.colour" for j in c.get("/jobs").json())
    assert {ep["colour"][p]["result"]["status"] for p in (a, b)} == {"skipped_mono"}
    assert export(c, ep).status_code == 202
    ep = with_settings(c, ep, colour_mode="colour", scene_colour={s: {"reference_panel_id": a, "strength": 0.5, "excluded": [b]}})
    out, ep = run_colour(c, ep, [s])
    assert out["job_id"] is None and ep["colour"][b]["result"]["status"] == "excluded" and not ep["colour"][b]["required"]


def test_colour_matching_off_exports_the_art_and_refuses_a_run(c):
    ep, [s], _ = episode(c)
    ep = with_settings(c, ep, colour_match=False)
    assert export(c, ep).status_code == 202
    r = c.post(f"/comics/{ep['id']}/runs", json={"expected_revision": ep["revision"], "request_id": "x", "stage": "colour", "scene_ids": [s]})
    assert r.status_code == 422 and "off" in r.json()["detail"]


def test_a_deleted_scene_drops_its_colour_settings(c):
    ep, [s], _ = episode(c)
    ep = pick(c, ep, s, strength=0.3)
    for p in ep["pages"][0]["panels"]:
        p["scene_id"] = None
    r = save(c, ep, scenes=[], settings=ep["settings"])
    assert r.status_code == 200, r.text
    assert r.json()["settings"]["scene_colour"] == {}
    # Round 1: a save that carries the scenes but no settings prunes them too.
    ep, [s], _ = episode(c)
    ep = pick(c, ep, s, strength=0.3)
    for p in ep["pages"][0]["panels"]:
        p["scene_id"] = None
    r = save(c, ep, scenes=[])
    assert r.status_code == 200, r.text
    assert r.json()["settings"]["scene_colour"] == {}
