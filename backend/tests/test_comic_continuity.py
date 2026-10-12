"""Phase 14: face detail on the kept candidate and previous-panel continuity. Fake t2i, i2i and
detail.face; the real comic.crop and service rules."""

import io
import json
import time
import uuid

import pytest
from conftest import wait_for
from fastapi.testclient import TestClient
from PIL import Image
from test_comic import (
    FakeDetail,
    FakeI2I,
    FakeT2I,
    get,
    new_episode,
    render_panel,
    save,
)
from test_comic_candidates import (  # noqa: F401 - an autouse fixture
    Scorer,
    install_scorer,
    keep,
    synthetic_sizes,
)

from studio.api.app import create_app
from studio.comic import models, service
from studio.engine.registry import ModelRegistry
from studio.pipelines.base import registry
from studio.recipes.comic import ComicCrop, ComicRender


class FakeFaces:
    """detect.FaceDetector's surface: `found` for every image, largest first; each call's size kept."""

    def __init__(self):
        self.found, self.calls = [], []

    def boxes(self, image):
        self.calls.append(image.size)
        return self.found


@pytest.fixture
def w(settings, fake):
    """The app with every step a comic render takes; `detail.faces`: what the fake detail finds,
    `faces.found`: the face boxes comic.crop's detector finds (none: a centred crop)."""
    install_scorer(settings)

    class World:
        t2i, i2i, detail, scorer, faces = FakeT2I(), FakeI2I(), FakeDetail(faces=1), Scorer(), FakeFaces()

    world = World()
    pipelines = registry(ComicRender(None, None, settings, world.scorer), world.t2i, world.i2i, world.detail,
                         ComicCrop(world.faces), fake)  # fmt: skip
    with TestClient(create_app(settings, pipelines, ModelRegistry({})), base_url="http://127.0.0.1") as c:
        world.c = c
        yield world


def one_panel(c, prompt="1girl, cafe, holding cup", **settings):
    ep = new_episode(c, page_count=1)
    ep["pages"][0]["panels"][0]["prompt"] = prompt
    body = {"settings": {**ep["settings"], **settings}} if settings else {}
    r = save(c, ep, **body)
    assert r.status_code == 200, r.text
    return r.json()


def two_panels(c, second_box=(0.05, 0.5, 0.9, 0.45), link=True, **panel):
    """Page 1: panel 1 on top, panel 2 below it continuing from it (same scene, shot and angle)."""
    ep = new_episode(c, page_count=1)
    page = ep["pages"][0]
    first = page["panels"][0]
    first.update(prompt="1girl, cafe", polygon=models.rect(0.05, 0.05, 0.9, 0.4), shot="bust")
    page["panels"].append({"id": str(uuid.uuid4()), "order": 1, "polygon": models.rect(*second_box), "prompt": "1girl, cafe, smile",
                           "shot": "bust", "continues_from": first["id"] if link else None, **panel})  # fmt: skip
    r = save(c, ep)
    assert r.status_code == 200, r.text
    return r.json()


def panels(ep):
    return sorted(ep["pages"][0]["panels"], key=lambda p: p["order"])


def rendered(c, ep, panel=None, count=1, **more):
    r = render_panel(c, get(c, ep), panel=panel, count=count, **more)
    assert r.status_code == 202, r.text
    job = wait_for(c, r.json()["job_id"], "done", "failed", "cancelled")
    assert job["status"] == "done", job
    return get(c, ep)


def artifact(c, id):
    r = c.get(f"/artifacts/{id}")
    assert r.status_code == 200, r.text
    return r.json()


# --- face detail ---------------------------------------------------------------------------------


def test_the_kept_candidate_alone_is_detailed_and_its_images_stay_apart(w):
    w.scorer.values = [0.2, 0.9]
    ep = rendered(w.c, one_panel(w.c), count=2)
    p = ep["pages"][0]["panels"][0]
    stage = ep["panels"][p["id"]]
    raw0, raw1 = (i["raw_artifact_id"] for i in stage["candidates"]["items"])
    # Scored on the raw images, then only the kept one detailed, with the render's own prompt.
    assert len(w.scorer.calls) == 1 and len(w.scorer.calls[0]) == 2
    [d] = w.detail.requests
    assert (d["source"], d["seed"], d["prompt"]) == (raw1, stage["candidates"]["items"][1]["seed"], stage["snapshot"]["prompt"])
    assert (d["strength"], d["crop_factor"], d["steps"], d["max_faces"], d["none_ok"]) == (0.4, 2.5, 20, 4, True)
    images = stage["images"]
    assert images["selected_raw_id"] == raw1 and images["detail_status"] == "done"
    detailed = images["detailed_id"]
    assert detailed not in (raw0, raw1) and p["image_id"] == detailed
    # Grouped by candidate: the detail is the kept candidate's, never a third candidate.
    assert len(stage["candidates"]["items"]) == 2 and stage["candidates"]["items"][1]["detail"]["artifact_id"] == detailed
    assert stage["outputs"] == [raw0, raw1, detailed]
    assert artifact(w.c, detailed)["pipeline"] == "detail.face" and json.loads(artifact(w.c, detailed)["parent_ids"]) == [raw1]
    assert {artifact(w.c, i)["pipeline"] for i in (raw0, raw1)} == {"t2i.anima"}
    assert stage["candidates"]["timing"]["detail"] >= 0 and not stage["detail_stale"] and not stage["image_stale"]
    assert stage["snapshot"]["detail"]["prompt"] is None  # the render's
    accept = {"expected_revision": ep["revision"], "run_id": stage["run_id"], "input_hash": stage["input_hash"]}
    assert w.c.post(f"/comics/{ep['id']}/stages/render/accept", json=accept).status_code == 200


def test_a_panel_without_a_face_keeps_its_raw_image(w):
    w.detail.faces = 0
    ep = rendered(w.c, one_panel(w.c, "scenery, no humans, street, rain"))
    p = ep["pages"][0]["panels"][0]
    stage = ep["panels"][p["id"]]
    raw = stage["candidates"]["items"][0]["raw_artifact_id"]
    assert stage["status"] == "review" and len(w.detail.requests) == 1
    assert stage["images"] == {"selected_raw_id": raw, "detailed_id": None, "detail_status": "no_faces",
                               "detail_seconds": stage["images"]["detail_seconds"]}  # fmt: skip
    assert p["image_id"] == raw and stage["outputs"] == [raw] and not stage["detail_stale"]
    # No face at any setting: another strength or detail off leaves it current.
    for change in ({"detail_strength": 0.7}, {"detail_faces": False}):
        ep = save(w.c, ep, settings={**ep["settings"], **change}).json()
        assert not ep["panels"][p["id"]]["detail_stale"]


def test_detail_off_runs_none(w):
    ep = rendered(w.c, one_panel(w.c, detail_faces=False))
    p = ep["pages"][0]["panels"][0]
    stage = ep["panels"][p["id"]]
    assert w.detail.requests == [] and stage["images"]["detail_status"] == "disabled" and stage["snapshot"]["detail"] is None
    assert p["image_id"] == stage["images"]["selected_raw_id"]


def test_switching_candidates_details_only_the_new_one_and_reuses_a_done_detail(w):
    w.scorer.values = [0.2, 0.9]
    ep = rendered(w.c, one_panel(w.c), count=2)
    pid = ep["pages"][0]["panels"][0]["id"]
    raw0, raw1 = (i["raw_artifact_id"] for i in ep["panels"][pid]["candidates"]["items"])
    first_detail = ep["panels"][pid]["images"]["detailed_id"]
    ep = keep(w.c, ep, pid, 0)
    stage = ep["panels"][pid]
    assert len(w.t2i.requests) == 2 and w.scorer.calls and len(w.scorer.calls) == 1  # nothing rendered or scored again
    assert [d["source"] for d in w.detail.requests] == [raw1, raw0]
    assert stage["run_status"] == "review" and stage["images"]["selected_raw_id"] == raw0
    assert ep["pages"][0]["panels"][0]["image_id"] == stage["images"]["detailed_id"] not in (first_detail, raw0)
    assert [s["by"] for s in stage["candidates"]["selections"]] == ["score", "manual"]
    # Back to the first: its detail is current, so it is used as it is, at once.
    back = w.c.post(f"/comics/{ep['id']}/panels/{pid}/keep", json={"expected_revision": ep["revision"], "candidate_index": 1})
    assert back.status_code == 200 and back.json()["panels"][pid]["status"] == "review"
    assert back.json()["pages"][0]["panels"][0]["image_id"] == first_detail and len(w.detail.requests) == 2


def test_a_new_detail_setting_stales_the_detail_until_it_runs_again(w):
    ep = rendered(w.c, one_panel(w.c))
    pid = ep["pages"][0]["panels"][0]["id"]
    before = ep["panels"][pid]["images"]
    ep = save(w.c, ep, settings={**ep["settings"], "detail_strength": 0.6}).json()
    stage = ep["panels"][pid]
    assert stage["detail_stale"] and stage["status"] == "review" and not stage["image_stale"]  # the render stands
    accept = {"expected_revision": ep["revision"], "run_id": stage["run_id"], "input_hash": stage["input_hash"]}
    r = w.c.post(f"/comics/{ep['id']}/stages/render/accept", json=accept)
    assert r.status_code == 422 and "detail it again" in r.text
    # The kept one again: its detail is redone by a run that only details, and is not stale meanwhile.
    r = w.c.post(f"/comics/{ep['id']}/panels/{pid}/keep", json={"expected_revision": ep["revision"], "candidate_index": 0})
    assert r.status_code == 200, r.text
    stage = r.json()["panels"][pid]
    assert stage["status"] == "running" and stage["phase"] == "detailing" and not stage["detail_stale"]
    wait_for(w.c, stage["job_id"], "done")
    ep = get(w.c, ep)
    stage = ep["panels"][pid]
    assert not stage["detail_stale"] and w.detail.requests[-1]["strength"] == 0.6 and len(w.t2i.requests) == 1
    assert stage["images"]["selected_raw_id"] == before["selected_raw_id"] and stage["images"]["detailed_id"] != before["detailed_id"]
    # Detail off: the raw image at once, no job.
    ep = save(w.c, ep, settings={**ep["settings"], "detail_faces": False}).json()
    assert ep["panels"][pid]["detail_stale"]
    r = w.c.post(f"/comics/{ep['id']}/panels/{pid}/keep", json={"expected_revision": ep["revision"], "candidate_index": 0})
    assert r.status_code == 200 and r.json()["pages"][0]["panels"][0]["image_id"] == before["selected_raw_id"]
    assert r.json()["panels"][pid]["images"]["detail_status"] == "disabled" and len(w.detail.requests) == 2


def character(c, name, tags):
    r = c.post("/characters", json={"name": name, "tags": tags})
    assert r.status_code in (200, 201), r.text
    return r.json()["id"]


def test_no_identity_is_drawn_onto_a_face_of_a_crowded_panel(w):
    aoi, ren = character(w.c, "Aoi", "aoi, blue hair, red eyes"), character(w.c, "Ren", "ren, black hair")
    ep = new_episode(w.c, page_count=1)
    scene = {"id": str(uuid.uuid4()), "location_id": None, "lighting_tags": "window light", "time_tags": "rain"}
    ep["pages"][0]["panels"][0].update(prompt="2people, talking", leads=[aoi, ren], scene_id=scene["id"])
    ep = save(w.c, ep, scenes=[scene]).json()
    ep = rendered(w.c, ep)
    [d] = w.detail.requests
    prompt = ep["panels"][ep["pages"][0]["panels"][0]["id"]]["snapshot"]["prompt"]
    assert "blue hair" in prompt and "black hair" in prompt  # the render draws both
    assert d["prompt"] == f"{service.GENERIC_FACE}, window light, rain" and d["loras"] == []
    # One lead: the render's own prompt, identity and all.
    ep["pages"][0]["panels"][0]["leads"] = [aoi]
    ep = save(w.c, ep).json()
    rendered(w.c, ep)
    assert "blue hair" in w.detail.requests[-1]["prompt"] and "black hair" not in w.detail.requests[-1]["prompt"]


# --- continuation --------------------------------------------------------------------------------


def test_a_continuation_waits_for_its_source_then_draws_from_its_crop(w):
    ep = two_panels(w.c)
    first, second = panels(ep)
    r = render_panel(w.c, ep, panel=second["id"])
    assert r.status_code == 422 and "render page 1, panel 1 first" in r.text and w.t2i.requests == []
    ep = rendered(w.c, ep, first["id"])
    source = panels(ep)[0]["image_id"]
    assert source == ep["panels"][first["id"]]["images"]["detailed_id"]  # its detailed image
    w.scorer.values = [0.4, 0.6]
    ep = rendered(w.c, ep, second["id"], count=2)
    stage = ep["panels"][second["id"]]
    cont = stage["continuation"]
    # Cut to the second panel's render size first: never stretched, never the source's ratio.
    target = service.render_size(models.Panel.model_validate(panels(ep)[1]))
    crop = artifact(w.c, cont["crop_artifact_id"])
    assert crop["pipeline"] == "comic.crop" and json.loads(crop["parent_ids"]) == [source]
    assert (crop["width"], crop["height"]) == target
    # No face found in the source: centred, and the crop's params say where it was cut and why.
    made = json.loads(crop["request_json"])
    assert (made["box"], made["placed"], made["focus"]) == (service.fit_box((64, 90), target), "centre", None)
    assert w.faces.calls == [(64, 90)]
    assert cont == {"panel_id": first["id"], "source": source, "crop_artifact_id": crop["id"], "strength": 0.45,
                    "crop": {"size": list(target), "focus": None, "box": made["box"], "placed": "centre"}}  # fmt: skip
    assert stage["snapshot"]["source_id"] == source and stage["snapshot"]["continuation"] == cont
    # Each candidate is i2i from the same crop with its own seed; the kept one is detailed.
    assert len(w.t2i.requests) == 1 and [(r["source"], r["strength"]) for r in w.i2i.requests] == [(crop["id"], 0.45)] * 2
    assert [r["seed"] for r in w.i2i.requests] == [c["seed"] for c in stage["candidates"]["items"]]
    assert all(s["pipeline"] == "i2i.anima" and s["parents"] == [crop["id"]] for s in get_steps(w, ep, second["id"]))
    raws = [c["raw_artifact_id"] for c in stage["candidates"]["items"]]
    assert all(json.loads(artifact(w.c, i)["parent_ids"]) == [crop["id"]] for i in raws)
    assert w.detail.requests[-1]["source"] == raws[1] and panels(ep)[1]["image_id"] == stage["images"]["detailed_id"]


def test_the_crop_keeps_the_faces_or_the_users_focus(w):
    ep = two_panels(w.c)
    first, second = panels(ep)
    ep = rendered(w.c, ep, first["id"])
    # A face near the top of the 64 × 90 source: a centred cut (rows 22–67) would take its head off.
    _, y0, _, y1 = service.fit_box((64, 90), service.render_size(models.Panel.model_validate(second)))
    h = y1 - y0
    assert y0 > 5
    w.faces.found = [(20.0, 5.0, 44.0, 25.0)]
    ep = rendered(w.c, ep, second["id"])
    crop = ep["panels"][second["id"]]["continuation"]["crop"]
    assert (crop["box"], crop["placed"]) == ([0, 0, 64, h], "faces")
    assert json.loads(artifact(w.c, ep["panels"][second["id"]]["continuation"]["crop_artifact_id"])["request_json"])["box"] == [0, 0, 64, h]
    # The user's point instead: a render input, so the panel goes stale; the detector is not asked.
    ep["pages"][0]["panels"] = [{**p, "continuation_focus": [0.5, 1.0]} if p["id"] == second["id"] else p for p in ep["pages"][0]["panels"]]
    ep = save(w.c, ep).json()
    assert ep["panels"][second["id"]]["status"] == "stale"
    calls = len(w.faces.calls)
    ep = rendered(w.c, ep, second["id"])
    crop = ep["panels"][second["id"]]["continuation"]["crop"]
    assert (crop["box"], crop["placed"], crop["focus"]) == ([0, 90 - h, 64, 90], "focus", [0.5, 1.0]) and len(w.faces.calls) == calls
    ep["pages"][0]["panels"] = [{**p, "continuation_focus": [0.5, 1.5]} if p["id"] == second["id"] else p for p in ep["pages"][0]["panels"]]
    assert save(w.c, ep).status_code == 422  # a fraction of the source


def test_a_resumed_continuation_draws_from_the_crop_it_made(w):
    ep = two_panels(w.c)
    first, second = panels(ep)
    ep = rendered(w.c, ep, first["id"])
    w.faces.found, w.scorer.values = [(20.0, 5.0, 44.0, 25.0)], [0.4, 0.6]
    w.i2i.after.clear()  # the first candidate's image is saved; its step is not done
    run = render_panel(w.c, ep, panel=second["id"], count=2).json()
    wait = time.monotonic() + 10
    while not any(a["pipeline"] == "i2i.anima" for a in w.c.get(f"/comics/{ep['id']}/assets").json()) and time.monotonic() < wait:
        time.sleep(0.05)
    w.c.delete(f"/jobs/{run['job_id']}")
    w.i2i.after.set()
    wait_for(w.c, run["job_id"], "cancelled")
    made = get(w.c, ep)["panels"][second["id"]]["continuation"]
    ep = rendered(w.c, get(w.c, ep), second["id"], count=None, resume=True)
    cont = ep["panels"][second["id"]]["continuation"]
    # The carried candidate and the one rendered now share the crop; nothing is cut or detected again.
    assert cont == made and cont["crop"]["placed"] == "faces" and len(w.faces.calls) == 1
    assert [r["source"] for r in w.i2i.requests] == [made["crop_artifact_id"]] * 2
    assert sum(a["pipeline"] == "comic.crop" for a in w.c.get(f"/comics/{ep['id']}/assets").json()) == 1


def test_crop_box_places_the_cut_around_faces():
    wide = (1232, 848)
    # A portrait source cut wide (window 864 × 595): the face's centre on the upper third, its hair kept.
    box, placed = service.crop_box((864, 1232), wide, [(350.0, 300.0, 600.0, 550.0)])
    assert placed == "faces" and box[2] - box[0] == 864 and box[3] - box[1] == 595
    assert box[1] <= 300 - service.HEADROOM * 250 and box[3] >= 550 + service.CHINROOM * 250
    # Two faces that fit together are both kept; one far below the window's reach is left out.
    box, _ = service.crop_box((864, 1232), wide, [(100.0, 200.0, 300.0, 400.0), (500.0, 300.0, 650.0, 450.0)])
    assert box[1] <= 200 - 100 and box[3] >= 450
    box, _ = service.crop_box((864, 1232), wide, [(100.0, 100.0, 300.0, 300.0), (500.0, 1000.0, 600.0, 1100.0)])
    assert box[1] <= 0 + 1 and box[3] < 1000
    # A wide source cut tall: centred across on the face, the whole height kept.
    box, _ = service.crop_box((1232, 848), (848, 1232), [(900.0, 100.0, 1100.0, 300.0)])
    assert box == [1232 - 584, 0, 1232, 848]
    # A face at the very edge: the cut stays inside the source.
    box, _ = service.crop_box((864, 1232), wide, [(0.0, 1100.0, 100.0, 1232.0)])
    assert box == [0, 1232 - 595, 864, 1232]
    # The user's point, and neither: centred.
    assert service.crop_box((864, 1232), wide, [(350.0, 300.0, 600.0, 550.0)], (0.5, 0.0)) == ([0, 0, 864, 595], "focus")
    assert service.crop_box((864, 1232), wide) == (service.fit_box((864, 1232), wide), "centre")


def get_steps(w, ep, panel_id):
    from studio.jobs.store import Episode

    st = service.state(w.c.app.state.store.get(Episode, ep["id"]))
    return st["runs"][st["panels"][panel_id]["run_id"]]["steps"]


def test_a_source_of_the_same_size_is_drawn_from_as_it_is(w):
    ep = two_panels(w.c, second_box=(0.05, 0.5, 0.9, 0.4))  # the same frame: the same render size
    first, second = panels(ep)
    size = service.render_size(models.Panel.model_validate(first))
    buf = io.BytesIO()
    Image.new("RGB", size, (10, 160, 60)).save(buf, "PNG")
    r = w.c.post(f"/comics/{ep['id']}/imports", files={"file": ("a.png", buf.getvalue(), "image/png")},
                 data={"panel_id": first["id"], "expected_revision": str(ep["revision"])})  # fmt: skip
    assert r.status_code == 200, r.text
    imported = panels(r.json())[0]["image_id"]
    ep = rendered(w.c, r.json(), second["id"])
    cont = ep["panels"][second["id"]]["continuation"]
    assert cont["source"] == imported and cont["crop"] is None and cont["crop_artifact_id"] is None
    assert [r["source"] for r in w.i2i.requests] == [imported]


def test_the_links_a_render_refuses(w):
    ep = two_panels(w.c)
    first, second = panels(ep)
    ep = rendered(w.c, ep, first["id"])
    # Another shot: refused at render time, the link kept as written.
    ep["pages"][0]["panels"] = [{**p, "shot": "close_up"} if p["id"] == second["id"] else p for p in ep["pages"][0]["panels"]]
    ep = save(w.c, ep).json()
    r = render_panel(w.c, ep, panel=second["id"])
    assert r.status_code == 422 and "another scene, shot or angle" in r.text
    # Round in a circle: the link forward is refused, the one back renders (no recursion either way).
    ep["pages"][0]["panels"] = [
        {**p, "shot": "bust", "continues_from": second["id"]} if p["id"] == first["id"] else {**p, "shot": "bust"}
        for p in ep["pages"][0]["panels"]
    ]  # fmt: skip
    ep = save(w.c, ep).json()
    assert ep["panels"][first["id"]]["status"] == "stale"  # its link is a render input
    r = render_panel(w.c, ep, panel=first["id"])
    assert r.status_code == 422 and "not read before it" in r.text
    ep["pages"][0]["panels"] = [{**p, "continues_from": None} if p["id"] == first["id"] else p for p in ep["pages"][0]["panels"]]
    ep = rendered(w.c, save(w.c, ep).json(), first["id"])
    ep = rendered(w.c, ep, second["id"])
    assert ep["panels"][second["id"]]["status"] == "review"
    # A link to a panel the episode no longer has.
    ep["pages"][0]["panels"] = [{**p, "continues_from": str(uuid.uuid4())} if p["id"] == second["id"] else p for p in ep["pages"][0]["panels"]]
    ep = save(w.c, ep).json()
    r = render_panel(w.c, ep, panel=second["id"])
    assert r.status_code == 422 and "no longer has" in r.text
    # A panel cannot continue from itself; the strength stays within 0.2–0.8.
    for bad in ({"continues_from": second["id"]}, {"continuation_strength": 0.1}):
        ep["pages"][0]["panels"] = [{**p, **bad} if p["id"] == second["id"] else p for p in ep["pages"][0]["panels"]]
        assert save(w.c, ep).status_code == 422


def test_a_source_rendering_or_changed_is_not_drawn_from(w):
    ep = two_panels(w.c)
    first, second = panels(ep)
    ep = rendered(w.c, ep, first["id"])
    w.t2i.gate.clear()
    run = render_panel(w.c, ep, panel=first["id"]).json()
    r = render_panel(w.c, get(w.c, ep), panel=second["id"])
    assert r.status_code == 422 and "is rendering" in r.text
    w.c.delete(f"/jobs/{run['job_id']}")
    w.t2i.gate.set()
    wait_for(w.c, run["job_id"], "cancelled")
    ep = get(w.c, ep)
    ep["pages"][0]["panels"] = [{**p, "prompt": "1girl, cafe, rain"} if p["id"] == first["id"] else p for p in ep["pages"][0]["panels"]]
    ep = save(w.c, ep).json()
    r = render_panel(w.c, ep, panel=second["id"])
    assert r.status_code == 422 and "changed since its image was made" in r.text


def test_a_new_source_image_or_strength_stales_the_chain(w):
    w.scorer.values = [0.9, 0.1]
    ep = new_episode(w.c, page_count=1)
    page = ep["pages"][0]
    a = page["panels"][0]
    a.update(prompt="1girl, cafe", polygon=models.rect(0.05, 0.05, 0.9, 0.28), shot="bust")
    b = {"id": str(uuid.uuid4()), "order": 1, "polygon": models.rect(0.05, 0.36, 0.9, 0.28), "prompt": "1girl, cafe", "shot": "bust",
         "continues_from": a["id"]}  # fmt: skip
    c3 = {**b, "id": str(uuid.uuid4()), "order": 2, "polygon": models.rect(0.05, 0.67, 0.9, 0.28), "continues_from": b["id"]}
    page["panels"] += [b, c3]
    ep = save(w.c, ep).json()
    ep = rendered(w.c, ep, a["id"], count=2)
    ep = rendered(w.c, ep, b["id"])
    ep = rendered(w.c, ep, c3["id"])
    assert [ep["panels"][p["id"]]["status"] for p in (a, b, c3)] == ["review"] * 3
    # Keeping A's other candidate gives A another image: B, drawn from the old one, and C after it go stale.
    ep = keep(w.c, ep, a["id"], 1)
    assert [ep["panels"][p["id"]]["status"] for p in (a, b, c3)] == ["review", "stale", "stale"]
    assert all(ep["panels"][p["id"]]["image_stale"] for p in (b, c3))
    # B rendered again from A's new image: C still continues from B's old one.
    ep = rendered(w.c, ep, b["id"])
    assert ep["panels"][b["id"]]["continuation"]["source"] == panels(ep)[0]["image_id"]
    assert [ep["panels"][p["id"]]["status"] for p in (b, c3)] == ["review", "stale"]
    # The strength is a render input.
    ep = rendered(w.c, ep, c3["id"])
    ep["pages"][0]["panels"] = [{**p, "continuation_strength": 0.6} if p["id"] == c3["id"] else p for p in ep["pages"][0]["panels"]]
    ep = save(w.c, ep).json()
    assert ep["panels"][c3["id"]]["status"] == "stale"
    ep = rendered(w.c, ep, c3["id"])
    assert w.i2i.requests[-1]["strength"] == 0.6


def edit(ep, panel_id, **change):
    ep["pages"][0]["panels"] = [{**p, **change} if p["id"] == panel_id else p for p in ep["pages"][0]["panels"]]
    return ep


def accept(c, ep, panel_id):
    stage = ep["panels"][panel_id]
    return c.post(f"/comics/{ep['id']}/stages/render/accept",
                  json={"expected_revision": ep["revision"], "run_id": stage["run_id"], "input_hash": stage["input_hash"]})  # fmt: skip


def test_a_link_its_render_would_refuse_stales_the_panel(w):
    # Two scenes with the same tags: moving B to the other resolves the same prompt, but its link breaks.
    s1 = {"id": str(uuid.uuid4()), "location_id": None, "lighting_tags": "window light", "time_tags": "day"}
    s2 = {**s1, "id": str(uuid.uuid4())}
    ep = two_panels(w.c)
    first, second = panels(ep)
    for p in ep["pages"][0]["panels"]:
        p["scene_id"] = s1["id"]
    ep = rendered(w.c, save(w.c, ep, scenes=[s1, s2]).json(), first["id"])
    ep = rendered(w.c, ep, second["id"])
    assert ep["panels"][second["id"]]["status"] == "review"
    ep = save(w.c, edit(ep, second["id"], scene_id=s2["id"])).json()
    assert ep["panels"][second["id"]]["status"] == "stale"
    assert accept(w.c, ep, second["id"]).status_code == 409
    # Back in the source's scene: current again.
    ep = save(w.c, edit(ep, second["id"], scene_id=s1["id"])).json()
    assert ep["panels"][second["id"]]["status"] == "review" and accept(w.c, ep, second["id"]).status_code == 200


def test_a_source_whose_detail_is_stale_holds_its_chain(w):
    ep = new_episode(w.c, page_count=1)
    page = ep["pages"][0]
    a = page["panels"][0]
    a.update(prompt="1girl, cafe", polygon=models.rect(0.05, 0.05, 0.9, 0.28), shot="bust")
    b = {"id": str(uuid.uuid4()), "order": 1, "polygon": models.rect(0.05, 0.36, 0.9, 0.28), "prompt": "cafe", "shot": "bust",
         "continues_from": a["id"]}  # fmt: skip
    c3 = {**b, "id": str(uuid.uuid4()), "order": 2, "polygon": models.rect(0.05, 0.67, 0.9, 0.28), "continues_from": b["id"]}
    page["panels"] += [b, c3]
    ep = rendered(w.c, save(w.c, ep).json(), a["id"])
    w.detail.faces = 0  # B and C have no face: their own detail never goes stale
    ep = rendered(w.c, ep, b["id"])
    ep = rendered(w.c, ep, c3["id"])
    ep = save(w.c, ep, settings={**ep["settings"], "detail_strength": 0.6}).json()
    stages = [ep["panels"][p["id"]] for p in (a, b, c3)]
    assert [s["detail_stale"] for s in stages] == [True, False, False]
    # A's image is to be detailed again: B, drawn from it, and C after B wait for that, not accepted meanwhile.
    assert [s["status"] for s in stages] == ["review", "stale", "stale"] and all(s["source_stale"] for s in stages[1:])
    assert [accept(w.c, ep, p["id"]).status_code for p in (b, c3)] == [422, 422]
    r = render_panel(w.c, ep, panel=b["id"])
    assert r.status_code == 422 and "detail page 1, panel 1 again" in r.text
    # A detailed again: its new image stales B by itself.
    w.detail.faces = 1
    ep = keep(w.c, ep, a["id"], 0)
    assert [ep["panels"][p["id"]]["source_stale"] for p in (b, c3)] == [False, False]
    assert ep["panels"][b["id"]]["status"] == "stale" and ep["panels"][b["id"]]["image_stale"]
    ep = rendered(w.c, ep, b["id"])
    assert w.i2i.requests[-1]["source"] in (panels(ep)[0]["image_id"], ep["panels"][b["id"]]["continuation"]["crop_artifact_id"])


def test_a_chain_waits_until_a_current_image_replaces_the_stale_one(w):
    ep = two_panels(w.c)
    first, second = panels(ep)
    ep = rendered(w.c, ep, first["id"])
    w.detail.faces = 0  # B has no face: only its source can hold it back
    ep = rendered(w.c, ep, second["id"])
    w.detail.faces = 1
    ep = save(w.c, ep, settings={**ep["settings"], "detail_strength": 0.6}).json()
    assert ep["panels"][second["id"]]["source_stale"]

    def held(ep):
        ep = get(w.c, ep)
        assert ep["panels"][second["id"]]["source_stale"] and ep["panels"][second["id"]]["status"] == "stale"
        assert accept(w.c, ep, second["id"]).status_code == 422
        return ep

    # A detail run of A, held in its detail step: A still holds its old image.
    w.detail.gate.clear()
    r = w.c.post(f"/comics/{ep['id']}/panels/{first['id']}/keep", json={"expected_revision": ep["revision"], "candidate_index": 0})
    assert r.json()["panels"][first["id"]]["status"] == "running"
    ep = held(r.json())
    w.detail.gate.set()
    wait_for(w.c, r.json()["panels"][first["id"]]["job_id"], "done")
    # B drawn from A's 0.6 image; then 0.4, and a replacement render of A cancelled before its image.
    w.detail.faces = 0
    ep = rendered(w.c, ep, second["id"])
    w.detail.faces = 1
    ep = save(w.c, ep, settings={**ep["settings"], "detail_strength": 0.4}).json()
    assert ep["panels"][second["id"]]["source_stale"]
    w.t2i.gate.clear()
    run = render_panel(w.c, ep, panel=first["id"]).json()
    w.c.delete(f"/jobs/{run['job_id']}")
    w.t2i.gate.set()
    wait_for(w.c, run["job_id"], "cancelled")
    ep = held(ep)
    assert ep["panels"][first["id"]]["status"] == "cancelled"
    r = render_panel(w.c, ep, panel=second["id"])
    assert r.status_code == 422 and "detail page 1, panel 1 again" in r.text


def test_a_face_detail_that_fails_is_offered_again_not_hidden(w):
    w.detail.error = "synthetic detail failure"
    ep = one_panel(w.c)
    r = render_panel(w.c, ep, count=1)
    assert wait_for(w.c, r.json()["job_id"], "done", "failed")["status"] == "failed"
    ep = get(w.c, ep)
    pid = ep["pages"][0]["panels"][0]["id"]
    stage = ep["panels"][pid]
    # What the render saved is kept (as any step saved before its job failed); the detail it lacks
    # blocks Accept, and the failure is named where the panel shows it.
    assert stage["status"] == "review" and stage["images"]["detail_status"] is None and stage["detail_stale"]
    assert "synthetic detail failure" in ep["attention"][0]["message"] and accept(w.c, ep, pid).status_code == 422
    # A Keep whose detail fails the same way.
    r = w.c.post(f"/comics/{ep['id']}/panels/{pid}/keep", json={"expected_revision": ep["revision"], "candidate_index": 0})
    assert wait_for(w.c, r.json()["panels"][pid]["job_id"], "done", "failed")["status"] == "failed"
    ep = get(w.c, ep)
    assert ep["panels"][pid]["detail_stale"] and "synthetic detail failure" in ep["attention"][0]["message"]
    w.detail.error = None
    ep = keep(w.c, ep, pid, 0)
    assert not ep["panels"][pid]["detail_stale"] and accept(w.c, ep, pid).status_code == 200


def test_an_export_from_before_phase_14_stays_current():
    page = models.blank_page(0)
    # A page before phase 14 had none of these fields (nor phase 16's pose and controls, nor phase
    # 19's anchors, protected rectangles and locks, nor phase 19.5's mirror and kept staging,
    # nor phase 20's generated artwork metadata).
    later = {"continues_from", "continuation_strength", "continuation_focus", "pose", "controls", "anchors", "protected",
             "mirror", "staging_kept"}
    old = page.model_dump(mode="json", exclude={"panels": {"__all__": later}, "bubbles": {"__all__": {"position_locked", "generated"}}})
    assert service.page_hash(page, models.EpisodeSettings()) == service._hash(old)


def test_fit_box_centres_the_largest_rectangle_of_the_target_shape():
    assert service.fit_box((64, 90), (1232, 848)) == [0, 23, 64, 67]  # a wide target: rows cut
    assert service.fit_box((1000, 500), (500, 500)) == [250, 0, 750, 500]  # a square of a wide source
    assert service.fit_box((848, 1232), (848, 1232)) == [0, 0, 848, 1232]
    for size, target in (((64, 90), (256, 2048)), ((2048, 256), (512, 512)), ((7, 5), (5, 7))):
        x0, y0, x1, y1 = service.fit_box(size, target)
        assert 0 <= x0 < x1 <= size[0] and 0 <= y0 < y1 <= size[1]
        assert abs((x1 - x0) / (y1 - y0) - target[0] / target[1]) < max(1 / (y1 - y0), 1 / (x1 - x0)) * 2
