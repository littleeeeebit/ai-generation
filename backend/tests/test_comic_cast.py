"""Cast slots use synthetic images and a fake tagger; no GPU or provider calls."""

import json
import uuid

import pytest
from conftest import wait_for
from fastapi.testclient import TestClient
from pydantic import ValidationError
from test_comic import FakeMoss, FakeT2I, get, new_episode, save
from test_lora import kohya, write

from studio.api.app import create_app
from studio.comic import cast_stage as cast, service
from studio.comic.models import Beats
from studio.engine.registry import ModelRegistry
from studio.engine.tagger import Tag
from studio.engine.tags import GENERAL
from studio.jobs.store import Episode
from studio.pipelines.base import registry
from studio.pipelines.t2i_anima import T2IAnimaRequest
from studio.recipes.comic import ComicBeatsRequest


class Images(FakeT2I):
    Request = T2IAnimaRequest


class Tags:
    available = True
    last_seconds = None

    def tag(self, image):
        return [Tag(t, GENERAL, 0.99) for t in ("black_hair", "brown_eyes", "white_shirt", "smile")]

    def vocabulary(self):
        return frozenset(("black_hair", "brown_eyes", "white_shirt", "smile"))


class BeatsJob:
    name = "comic.beats"
    Request = ComicBeatsRequest

    def run(self, req, ctx):
        return []  # request construction only; script generation is covered by test_comic_script


@pytest.fixture
def c(settings):
    app = create_app(settings, registry(Images(), FakeMoss(), BeatsJob()), ModelRegistry({}), tagger=Tags())
    with TestClient(app, base_url="http://127.0.0.1") as client:
        yield client


def counts(c, ep, male=1, female=1):
    r = c.patch(f"/comics/{ep['id']}/cast", json={"expected_revision": ep["revision"], "male": male, "female": female})
    assert r.status_code == 200, r.text
    return r.json()


def action(c, ep, action, index=0, status=200, **body):
    r = c.post(f"/comics/{ep['id']}/cast/{ep['cast'][index]['id']}/{action}",
               json={"expected_revision": ep["revision"], **body})
    assert r.status_code == status, r.text
    return r.json() if status == 200 else r


def edit(c, ep, name="Cast Hana", count=1, index=0):
    r = c.patch(f"/comics/{ep['id']}/cast/{ep['cast'][index]['id']}", json={
        "expected_revision": ep["revision"], "name": name, "candidate_count": count})
    assert r.status_code == 200, r.text
    return r.json()


def finished(c, ep):
    for s in ep["cast"]:
        for candidate in [*s["candidates"], *s["redraws"]]:
            wait_for(c, candidate["job_id"], "done")
    return get(c, ep)


def picked(c, ep, index=0, candidate=0):
    s = ep["cast"][index]
    item = s["candidates"][candidate]
    r = c.get(f"/artifacts/{item['artifact_id']}/appearance")
    assert r.status_code == 200 and "black hair" in r.json()["tags"]
    return action(c, ep, "pick", index=index, candidate_id=item["id"], groups={"hair": "black hair", "eyes": "brown eyes", "outfit": "white shirt"})


def saved_sheet(c, ep, index=0):
    s = ep["cast"][index]
    item = next(x for x in s["candidates"] if x["id"] == s["chosen_id"])
    r = c.post("/characters", json={"name": s["name"], "tags": cast.Groups.model_validate(s["groups"]).tags(), "references": [item["artifact_id"]]})
    assert r.status_code == 201, r.text
    return action(c, ep, "bind", index=index, sheet_id=r.json()["id"])


def test_slots_persist_and_validate_without_changing_legacy_episodes(c):
    ep = new_episode(c, page_count=1)
    assert ep["cast"] is None
    ep = counts(c, ep)
    assert [s["gender"] for s in ep["cast"]] == ["male", "female"]
    assert len({s["id"] for s in ep["cast"]}) == 2
    ep = edit(c, ep, " Hana ", 8)
    assert get(c, ep)["cast"] == ep["cast"] and ep["cast"][0]["name"] == "Hana"
    for body in ({"male": 8, "female": 1}, {"male": -1, "female": 0}):
        assert c.patch(f"/comics/{ep['id']}/cast", json={"expected_revision": ep["revision"], **body}).status_code == 422
    for body in ({"name": "x" * 101, "candidate_count": 1}, {"name": "Hana", "candidate_count": 9}, {"name": "Hana", "candidate_count": 0}):
        assert c.patch(f"/comics/{ep['id']}/cast/{ep['cast'][0]['id']}", json={"expected_revision": ep["revision"], **body}).status_code == 422
    assert c.patch(f"/comics/{ep['id']}/cast", json={"expected_revision": 1, "male": 0, "female": 0}).status_code == 409
    assert get(c, ep)["revision"] == ep["revision"]
    slot = cast.Slot(gender="male").model_dump(mode="json")
    with pytest.raises(ValidationError):
        cast.Slot.model_validate({**slot, "chosen_id": str(uuid.uuid4())})
    with pytest.raises(ValidationError, match="joined appearance groups"):
        cast.Groups(hair="h" * 500, eyes="e" * 500, outfit="o" * 500, body="b" * 500)
    with pytest.raises(ValueError, match="unique slots"):
        cast.read(Episode(id="x", title="x", stage_state_json=json.dumps({"cast": [slot, slot]})))
    assert save(c, ep).json()["cast"] == ep["cast"]


@pytest.mark.parametrize("renderer", ["anima", "moss", "moss_page"])
def test_requests_use_episode_renderer_style_and_seeds(c, settings, renderer):
    write(settings.loras_dir / "style.safetensors", kohya(40))
    ep = counts(c, new_episode(c, page_count=1), 0, 1)
    ep = save(c, ep, settings={**ep["settings"], "renderer": renderer, "style_tags": "watercolor, ink", "style_loras": [{"name": "style.safetensors", "strength_model": 0.6, "strength_te": 0.8}]}).json()
    ep = edit(c, ep, count=2)
    request_id = str(uuid.uuid4())
    ep = action(c, ep, "generate", request_id=request_id)
    assert action(c, ep, "generate", request_id=request_id)["cast"] == ep["cast"]
    ep = finished(c, ep)
    assert len(ep["cast"][0]["candidates"]) == 2
    for item in ep["cast"][0]["candidates"]:
        job = c.get(f"/jobs/{item['job_id']}").json()
        r = json.loads(job["request_json"])
        assert job["pipeline"] == ("t2i.anima" if renderer == "anima" else "t2i.moss")
        assert r["prompt"].startswith("watercolor, ink, 1girl") and cast.PORTRAIT in r["prompt"]
        assert item["tags"] in r["prompt"] and item["seed"] == r["seed"]
        assert r["ratios"] == ["2:3"] and r["batch"] == 1 and r["megapixels"] == 1
        if renderer == "anima":
            assert r["loras"] == [{"name": "style.safetensors", "strength_model": 0.6, "strength_te": 0.8}]
        else:
            assert "loras" not in r and r["reference"] is None and r["variant"] == "base"
    ep = picked(c, ep)
    ep = saved_sheet(c, ep)
    sheet = c.get("/characters").json()[0]
    assert sheet["references"] == [ep["cast"][0]["candidates"][0]["artifact_id"]]


def test_redraw_keeps_seed_retags_and_cap_survives_candidate_picks(c):
    ep = edit(c, counts(c, new_episode(c, page_count=1), 1, 0), count=2)
    ep = picked(c, finished(c, action(c, ep, "generate", request_id=str(uuid.uuid4()))))
    for i in range(4):
        candidate = next(x for x in ep["cast"][0]["candidates"] if x["id"] == ep["cast"][0]["chosen_id"])
        old_artifact, seed = candidate["artifact_id"], candidate["seed"]
        request_id = str(uuid.uuid4())
        ep = action(c, ep, "redraw", request_id=request_id, groups={"hair": "silver hair", "outfit": "blue sweater"})
        ep = finished(c, ep)
        redraw = ep["cast"][0]["redraws"][-1]
        r = json.loads(c.get(f"/jobs/{redraw['job_id']}").json()["request_json"])
        assert r["seed"] == seed and "silver hair, blue sweater" in r["prompt"]
        assert redraw["artifact_id"] != old_artifact
        assert c.get(f"/artifacts/{redraw['artifact_id']}/appearance").json()["tags"]
        assert action(c, ep, "redraw", request_id=request_id, groups={})["revision"] == ep["revision"]
        ep = picked(c, ep, candidate=i % 2)
    r = action(c, ep, "redraw", status=422, request_id=str(uuid.uuid4()), groups={"hair": "red hair"})
    assert "4" in r.text and len(get(c, ep)["cast"][0]["redraws"]) == 4
    assert c.get(f"/artifacts/{old_artifact}").status_code == 200
    ep = picked(c, finished(c, action(c, ep, "generate", request_id=str(uuid.uuid4()))))
    action(c, ep, "redraw", status=422, request_id=str(uuid.uuid4()), groups={"outfit": "jacket"})


def test_sheet_binding_order_duplicate_name_and_removal_keep_sheets(c):
    ep = counts(c, new_episode(c, page_count=1))
    for index in (1, 0):
        ep = edit(c, ep, name=f"Cast {index}", index=index)
        ep = picked(c, finished(c, action(c, ep, "generate", index=index, request_id=str(uuid.uuid4()))), index=index)
        action(c, ep, "bind", index=index, status=422, sheet_id=999)
        ep = saved_sheet(c, ep, index=index)
    ids = [s["sheet_id"] for s in ep["cast"]]
    row = c.app.state.store.get(Episode, ep["id"])
    assert cast.leads(row) == ids and cast.input_of(row, {"lead_ids": list(reversed(ids))})["lead_ids"] == ids
    assert cast.unfinished(row) is None
    assert c.post("/characters", json={"name": "Cast 0"}).status_code == 409
    ep = action(c, ep, "remove")
    assert cast.leads(c.app.state.store.get(Episode, ep["id"])) == [ids[1]]
    assert len(c.get("/characters").json()) == 2
    ep = action(c, ep, "remove")
    assert ep["cast"] == [] and cast.leads(c.app.state.store.get(Episode, ep["id"])) == []


def test_unfinished_slots_block_beats_before_no_lead_and_refuse_foreign_pick(c):
    ep = counts(c, new_episode(c, page_count=1), 1, 0)
    r = c.post(f"/comics/{ep['id']}/runs", json={"stage": "beats", "expected_revision": ep["revision"], "request_id": str(uuid.uuid4()), "input": {"situation": "Two friends meet", "lead_ids": []}})
    assert r.status_code == 422 and "시트로 저장" in r.text
    p = c.post(f"/comics/{ep['id']}/run-to-end/preflight", json={"formats": ["png"], "input": {"situation": "Two friends meet"}}).json()
    assert any("시트로 저장" in b for b in p["blocking"])
    assert not any("인물을 하나 이상" in b for b in p["blocking"])
    action(c, ep, "pick", status=422, candidate_id=str(uuid.uuid4()), groups={})
    ep = action(c, ep, "remove")
    r = c.post(f"/comics/{ep['id']}/runs", json={"stage": "beats", "expected_revision": ep["revision"], "request_id": str(uuid.uuid4()), "input": {"situation": "Two friends meet", "lead_ids": [999]}})
    assert r.status_code == 422 and "인물을 하나 이상" in r.text


def test_accepted_beats_lock_cast_changes(c):
    ep = counts(c, new_episode(c, page_count=1))
    store = c.app.state.store
    row = store.get(Episode, ep["id"])
    sc = service.script(row)
    sc.beats = Beats(beats=[{"summary": "They meet", "cast_refs": [1]}])
    # Build the accepted state exactly as the service's status reader requires.
    st = service.state(row)
    st["script"]["beats"] = {"accepted": {"hash": service.doc_hash(sc.beats)}}
    store.update(Episode, row.id, script_json=sc.model_dump_json(), stage_state_json=json.dumps(st))
    action(c, ep, "remove", status=422)


def test_bound_slots_start_beats_with_canonical_leads(c):
    ep = edit(c, counts(c, new_episode(c, page_count=1), 1, 0))
    ep = saved_sheet(c, picked(c, finished(c, action(c, ep, "generate", request_id=str(uuid.uuid4())))))
    response = c.post(f"/comics/{ep['id']}/runs", json={"expected_revision": ep["revision"], "request_id": str(uuid.uuid4()), "stage": "beats",
        "input": {"situation": "Two adults meet at a cafe", "lead_ids": [999], "page_count": 1}})
    assert response.status_code == 202, response.text
    job = c.get(f"/jobs/{response.json()['job_id']}").json()
    snap = json.loads(job["request_json"])["snapshot"]
    assert [s["id"] for s in snap["leads"]] == [ep["cast"][0]["sheet_id"]]


def test_removing_an_active_slot_cancels_work_and_does_not_adopt_late_images(c):
    ep = counts(c, new_episode(c, page_count=1), 1, 0)
    images = c.app.state.queue.pipelines["t2i.anima"]
    images.gate.clear()
    try:
        ep = action(c, ep, "generate", request_id=str(uuid.uuid4()))
        job = ep["cast"][0]["candidates"][0]["job_id"]
        assert c.delete(f"/comics/{ep['id']}").status_code == 409
        ep = action(c, ep, "remove")
    finally:
        images.gate.set()
    wait_for(c, job, "cancelled")
    assert get(c, ep)["cast"] == []


def test_style_validation_queues_nothing_and_sheet_binding_checks_final_picture(c):
    ep = edit(c, counts(c, new_episode(c, page_count=1), 1, 0), count=8)
    store = c.app.state.store
    row = store.get(Episode, ep["id"])
    st = service.state(row)
    st["style_loras"] = [{"name": "missing.safetensors"}]
    store.update(Episode, row.id, stage_state_json=json.dumps(st))
    action(c, ep, "generate", status=422, request_id=str(uuid.uuid4()))
    assert c.get("/jobs").json() == []
    st.pop("style_loras")
    store.update(Episode, row.id, stage_state_json=json.dumps(st))
    ep = picked(c, finished(c, action(c, ep, "generate", request_id=str(uuid.uuid4()))))
    assert len(ep["cast"][0]["candidates"]) == 8
    wrong = c.post("/characters", json={"name": ep["cast"][0]["name"], "tags": "wrong tags"}).json()
    action(c, ep, "bind", status=422, sheet_id=wrong["id"])
