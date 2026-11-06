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
from studio.comic.models import REFERENCE, Beats
from studio.engine.registry import ModelRegistry
from studio.engine.tagger import Tag
from studio.engine.tags import GENERAL
from studio.jobs.store import Episode, Job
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
def c(settings, comic_hybrid_models):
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
    r = c.post("/characters", json=sheet_request(ep, index))
    assert r.status_code == 201, r.text
    return get(c, ep)


def sheet_request(ep, index=0):
    slot = ep["cast"][index]
    candidate = next(x for x in slot["candidates"] if x["id"] == slot["chosen_id"])
    return {"name": slot["name"], "tags": cast.Groups.model_validate(slot["groups"]).tags(),
            "references": [candidate["artifact_id"]],
            "cast_slot": {"episode_id": ep["id"], "slot_id": slot["id"], "expected_revision": ep["revision"]}}


def test_sheet_creation_binds_before_response_and_retries_return_the_same_sheet(c):
    ep = edit(c, counts(c, new_episode(c, page_count=1), 1, 0))
    ep = picked(c, finished(c, action(c, ep, "generate", request_id=str(uuid.uuid4()))))
    body = sheet_request(ep)
    made = c.post("/characters", json=body)
    assert made.status_code == 201, made.text
    reopened = get(c, ep)
    assert reopened["cast"][0]["sheet_id"] == made.json()["id"]
    revision = reopened["revision"]
    retry = c.post("/characters", json=body)
    assert retry.status_code == 201 and retry.json()["id"] == made.json()["id"]
    assert len(c.get("/characters").json()) == 1
    assert get(c, ep)["revision"] == revision


@pytest.mark.parametrize("kind", ["candidate", "redraw"])
@pytest.mark.parametrize("stored_status", ["queued", "running"])
@pytest.mark.parametrize("job_status", ["queued", "running", "done", "failed", "cancelled", None])
def test_delete_cast_uses_current_jobs_without_opening_the_episode(c, kind, stored_status, job_status):
    """Only currently queued or running work blocks deletion, for both cast job kinds."""
    ep = new_episode(c, page_count=1)
    store = c.app.state.store
    job = store.add(Job(pipeline="t2i.anima", request_json="{}", status=job_status or "done"))
    candidate = cast.Candidate(job_id=job.id, seed=12, tags="black hair", status=stored_status)
    slot = cast.Slot(gender="female")
    if kind == "candidate":
        slot.candidates = [candidate]
    else:
        slot.redraws = [cast.Redraw(**candidate.model_dump(), candidate_id=uuid.uuid4(), groups=cast.Groups())]
    store.update(Episode, ep["id"], stage_state_json=json.dumps({"cast": [slot.model_dump(mode="json")]}))
    if job_status is None:
        store.delete(Job, job.id)
    assert len(c.get("/comics").json()) == 1  # The list does not open or reconcile an episode.
    before = store.get(Episode, ep["id"])
    response = c.delete(f"/comics/{ep['id']}")
    active = job_status in ("queued", "running")
    assert response.status_code == (409 if active else 204), response.text
    assert (store.get(Episode, ep["id"]) is not None) == active
    if active:
        after = store.get(Episode, ep["id"])
        assert (after.revision, after.stage_state_json) == (before.revision, before.stage_state_json)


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


@pytest.mark.parametrize("renderer", ["anima", "moss", "moss_page", "hybrid"])
def test_portraits_always_use_anima_with_style_and_portrait_ratio_including_legacy_documents(c, settings, renderer):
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
        assert job["pipeline"] == "t2i.anima"
        assert r["prompt"].startswith("watercolor, ink, 1girl") and REFERENCE in r["prompt"] and "adult" not in r["prompt"]
        assert item["tags"] in r["prompt"] and item["seed"] == r["seed"]
        assert r["ratios"] == ["2:3"] and r["batch"] == 1 and r["megapixels"] == 1
        assert r["loras"] == [{"name": "style.safetensors", "strength_model": 0.6, "strength_te": 0.8}]
    ep = picked(c, ep)
    ep = saved_sheet(c, ep)
    sheet = c.get("/characters").json()[0]
    assert sheet["references"] == [ep["cast"][0]["candidates"][0]["artifact_id"]]


def test_each_genders_baseline_reaches_its_candidates_and_redraws_and_old_episodes_default(c):
    ep = counts(c, new_episode(c, page_count=1))
    row = c.app.state.store.get(Episode, ep["id"])
    assert "male_baseline" not in json.loads(row.stage_state_json) | json.loads(row.settings_json)
    assert (ep["settings"]["male_baseline"], ep["settings"]["female_baseline"]) == (REFERENCE, REFERENCE)
    baseline = "faceless male, solo, full body, standing, white background"
    ep = save(c, ep, settings={**ep["settings"], "male_baseline": baseline}).json()
    assert get(c, ep)["settings"]["male_baseline"] == baseline
    assert save(c, ep, settings={**ep["settings"], "female_baseline": "x" * 501}).status_code == 422
    ep = edit(c, edit(c, ep), name="Cast Mina", index=1)
    ep = action(c, ep, "generate", request_id=str(uuid.uuid4()))
    ep = finished(c, action(c, ep, "generate", index=1, request_id=str(uuid.uuid4())))
    ep = finished(c, action(c, picked(c, ep), "redraw", request_id=str(uuid.uuid4()), groups={"hair": "silver hair"}))
    prompt = lambda item: json.loads(c.get(f"/jobs/{item['job_id']}").json()["request_json"])["prompt"]
    male, female = ep["cast"]
    assert all(prompt(x).startswith(f"1boy, male focus, {baseline}, ") for x in [*male["candidates"], *male["redraws"]])
    assert male["redraws"][0]["seed"] == male["candidates"][0]["seed"]
    assert prompt(female["candidates"][0]).startswith(f"1girl, {REFERENCE}, ") and "faceless" not in prompt(female["candidates"][0])


def test_a_male_candidates_random_hair_style_is_never_a_long_or_tied_one():
    # Live: three long-haired boys from the shared hair row.
    assert not {"long hair", "ponytail", "braid", "bob cut"} & set(cast.words("male")[1])
    assert "long hair" in cast.words("female")[1]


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


def test_sheet_order_and_removal_keep_sheets(c):
    ep = counts(c, new_episode(c, page_count=1))
    for index in (1, 0):
        ep = edit(c, ep, name=f"Cast {index}", index=index)
        ep = picked(c, finished(c, action(c, ep, "generate", index=index, request_id=str(uuid.uuid4()))), index=index)
        ep = saved_sheet(c, ep, index=index)
    ids = [s["sheet_id"] for s in ep["cast"]]
    row = c.app.state.store.get(Episode, ep["id"])
    assert cast.leads(row) == ids and cast.input_of(row, {"lead_ids": list(reversed(ids))})["lead_ids"] == ids
    assert cast.unfinished(row) is None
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


def test_style_validation_queues_nothing_and_sheet_creation_checks_final_picture(c):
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
    body = sheet_request(ep)
    for difference in ({"name": "Other name"}, {"tags": "other tags"}, {"references": []}):
        assert c.post("/characters", json={**body, **difference}).status_code == 422
    assert c.get("/characters").json() == []


@pytest.mark.parametrize("failure", ["revision", "write"])
def test_sheet_and_binding_roll_back_together_when_the_episode_cannot_be_written(c, monkeypatch, failure):
    ep = edit(c, counts(c, new_episode(c, page_count=1), 1, 0))
    ep = picked(c, finished(c, action(c, ep, "generate", request_id=str(uuid.uuid4()))))
    store = c.app.state.store
    original = store.add_episode_character

    def interrupted(sheet, id, revision, values):
        if failure == "revision":
            store.update_episode(id, revision, title="Concurrent edit")
        else:
            def values(_sheet_id):
                raise RuntimeError("synthetic write failure")
        return original(sheet, id, revision, values)

    monkeypatch.setattr(store, "add_episode_character", interrupted)
    if failure == "revision":
        assert c.post("/characters", json=sheet_request(ep)).status_code == 409
    else:
        with pytest.raises(RuntimeError, match="synthetic write failure"):
            c.post("/characters", json=sheet_request(ep))
    assert c.get("/characters").json() == []
    assert get(c, ep)["cast"][0]["sheet_id"] is None
    monkeypatch.setattr(store, "add_episode_character", original)
    assert saved_sheet(c, get(c, ep))["cast"][0]["sheet_id"] is not None


def test_duplicate_cast_name_leaves_no_binding_and_can_be_corrected(c):
    ep = edit(c, counts(c, new_episode(c, page_count=1), 1, 0))
    ep = picked(c, finished(c, action(c, ep, "generate", request_id=str(uuid.uuid4()))))
    assert c.post("/characters", json={"name": ep["cast"][0]["name"]}).status_code == 201
    assert c.post("/characters", json=sheet_request(ep)).status_code == 409
    assert get(c, ep)["cast"][0]["sheet_id"] is None
    ep = saved_sheet(c, edit(c, ep, name="Distinct name"))
    assert ep["cast"][0]["sheet_id"] is not None and len(c.get("/characters").json()) == 2


def test_sheet_save_waits_for_completed_redraw_adoption_and_retagging(c):
    ep = edit(c, counts(c, new_episode(c, page_count=1), 1, 0))
    ep = picked(c, finished(c, action(c, ep, "generate", request_id=str(uuid.uuid4()))))
    ep = action(c, ep, "redraw", request_id=str(uuid.uuid4()), groups={"outfit": "red jacket"})
    wait_for(c, ep["cast"][0]["redraws"][0]["job_id"], "done")
    assert c.post("/characters", json=sheet_request(ep)).status_code == 422
    ep = get(c, ep)
    assert c.post("/characters", json=sheet_request(ep)).status_code == 422
    assert c.get("/characters").json() == []
    ep = saved_sheet(c, picked(c, ep))
    sheet = c.get("/characters").json()[0]
    assert sheet["references"] == [ep["cast"][0]["redraws"][0]["artifact_id"]]
