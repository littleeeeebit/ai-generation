"""MOSS 3: an episode's panel renderer. The renderer setting and its storage, the t2i.moss request a
MOSS panel is rendered with (Picture 1: its first staged character's first reference), and the
Anima-only stages a MOSS panel skips, each recorded with its reason. Fake t2i, i2i, detail and
t2i.moss (behind its real request); synthetic sheets, prompts and images."""

import json
import uuid

import pytest
from conftest import wait_for
from fastapi.testclient import TestClient
from test_characters import upload
from test_comic import (
    FakeDetail,
    FakeI2I,
    FakeMoss,
    FakeT2I,
    get,
    new_episode,
    render_panel,
    save,
)
from test_comic_candidates import (  # noqa: F401 - an autouse fixture
    Scorer,
    install_scorer,
    synthetic_sizes,
)
from test_comic_prompts import ColourExpander

from studio.api.app import create_app
from studio.comic import models, service
from studio.engine.registry import ModelRegistry
from studio.jobs.store import Episode
from studio.pipelines.base import registry
from studio.pipelines.t2i_moss import CHARREF, PREFIX
from studio.recipes.comic import ComicCrop, ComicRender

MINA, HANA = "mina, 1girl, long hair, black hair", "hana, 1girl, short hair, blonde hair"


@pytest.fixture
def w(settings, fake):
    install_scorer(settings)
    settings.loras_dir.mkdir(parents=True, exist_ok=True)
    (settings.loras_dir / CHARREF).write_bytes(b"charref")  # t2i.moss's request checks it is there

    class World:
        t2i, moss, i2i, detail, scorer = FakeT2I(), FakeMoss(), FakeI2I(), FakeDetail(faces=1), Scorer()

    world = World()
    world.render = ComicRender(None, None, settings, world.scorer)  # a test may give it an expander
    pipelines = registry(world.render, world.t2i, world.moss, world.i2i, world.detail,
                         ComicCrop(), fake)  # fmt: skip
    with TestClient(create_app(settings, pipelines, ModelRegistry({})), base_url="http://127.0.0.1") as c:
        world.c = c
        yield world


def character(c, name, tags, references=()):
    r = c.post("/characters", json={"name": name, "tags": tags, "references": list(references)})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def say(text, ref):
    return {"id": str(uuid.uuid4()), "text": text, "speaker_ref": ref}


def two_leads(c, renderer="moss", second=None, **settings):
    """Page 1: one scene; panel 1 draws Hana and Mina (leads in that order), Mina speaking first, so the
    derived staging stands Mina first; `second`: fields of a panel 2 below it. Each lead has two references."""
    refs = {n: [upload(c), upload(c)] for n in ("mina", "hana")}
    mina, hana = character(c, "Mina", MINA, refs["mina"]), character(c, "Hana", HANA, refs["hana"])
    ep = new_episode(c, page_count=1)
    sid = str(uuid.uuid4())
    page = ep["pages"][0]
    first = page["panels"][0]
    lines = [say("안녕, 하나야.", f"lead:{mina}"), say("미나구나!", f"lead:{hana}")]
    first.update(prompt="2girls, park, bench", leads=[hana, mina], scene_id=sid, shot="cowboy", lines=lines,
                 polygon=models.rect(0.05, 0.05, 0.9, 0.4))  # fmt: skip
    page["bubbles"] = [{"line_id": x["id"], "box": {"x": 0.1, "y": 0.1, "w": 0.2, "h": 0.1}} for x in lines]
    if second is not None:
        page["panels"].append({"id": str(uuid.uuid4()), "order": 1, "polygon": models.rect(0.05, 0.5, 0.9, 0.45), "scene_id": sid,
                               "shot": "cowboy", **second})  # fmt: skip
    r = save(c, ep, scenes=[{"id": sid, "lighting_tags": "sunlight", "time_tags": "day"}],
             settings={**ep["settings"], "renderer": renderer, **settings})  # fmt: skip
    assert r.status_code == 200, r.text
    return r.json(), mina, hana, refs


def rendered(c, ep, panel=None, count=1):
    r = render_panel(c, get(c, ep), panel=panel, count=count)
    assert r.status_code == 202, r.text
    job = wait_for(c, r.json()["job_id"], "done", "failed", "cancelled")
    assert job["status"] == "done", job
    return get(c, ep)


def stored(c, ep) -> Episode:
    return c.app.state.store.get(Episode, ep["id"])


# --- the setting -------------------------------------------------------------------------------------


def test_the_renderer_is_stored_with_the_episode_and_an_episode_without_it_reads_anima(w):
    ep = new_episode(w.c, page_count=1)
    assert ep["settings"]["renderer"] == "anima"
    assert save(w.c, ep, settings={**ep["settings"], "renderer": "dall-e"}).status_code == 422
    ep = save(w.c, ep, settings={**ep["settings"], "renderer": "moss"}).json()
    assert ep["settings"]["renderer"] == "moss" and get(w.c, ep)["settings"]["renderer"] == "moss"
    # Held in the stage state, like phase 21's upscale settings: the settings an older reader takes stay as they were.
    row = stored(w.c, ep)
    assert "renderer" not in json.loads(row.settings_json) and json.loads(row.stage_state_json)["renderer"] == "moss"
    ep = save(w.c, ep, settings={**ep["settings"], "renderer": "anima"}).json()
    assert ep["settings"]["renderer"] == "anima" and "renderer" not in json.loads(stored(w.c, ep).stage_state_json)


def test_switching_the_renderer_stales_a_render_and_an_anima_panel_hashes_as_before(w):
    ep, *_ = two_leads(w.c, renderer="anima")
    p = ep["pages"][0]["panels"][0]
    ps, sc, es = service.pages(stored(w.c, ep)), service.script(stored(w.c, ep)), service.settings(stored(w.c, ep))
    panel = service.panel(ps, p["id"])
    anima = service.input_hash(panel, sc, es, ps)
    assert service.input_hash(panel, sc, es.model_copy(update={"renderer": "moss"}), ps) != anima
    ep = rendered(w.c, ep)
    assert ep["panels"][p["id"]]["status"] == "review"
    ep = save(w.c, ep, settings={**ep["settings"], "renderer": "moss"}).json()
    assert get(w.c, ep)["panels"][p["id"]]["status"] == "stale"


# --- the request ---------------------------------------------------------------------------------------


def test_a_moss_panel_is_t2i_moss_with_its_first_staged_characters_first_reference(w):
    ep, mina, _, refs = two_leads(w.c, renderer="anima")
    pid = ep["pages"][0]["panels"][0]["id"]
    ep = rendered(w.c, ep)
    [anima], [detailed] = w.t2i.requests, w.detail.requests  # Anima's render details its kept candidate
    w.scorer.values = [0.2, 0.9]
    ep = rendered(w.c, save(w.c, ep, settings={**ep["settings"], "renderer": "moss"}).json(), count=2)
    assert w.t2i.requests == [anima] and w.i2i.requests == [] and w.detail.requests == [detailed]
    first, second = w.moss.requests
    # Mina speaks first, so she stands first in the staging, though Hana is the panel's first lead.
    assert first["reference"] == refs["mina"][0] and first["variant"] == "base" and first["reference_strength"] == 1.0
    # The comic's tag assembly as Anima gets it; CharRef's prefix is t2i.moss's to add, once.
    assert first["prompt"] == anima["prompt"] and PREFIX not in first["prompt"]
    assert (first["steps"], first["cfg"], first["megapixels"], first["ratios"]) == (50, 3.0, 1.0, anima["ratios"])
    assert "loras" not in first and first["characters"] == [] and first["seed"] != second["seed"]
    stage = get(w.c, ep)["panels"][pid]
    snap = stage["snapshot"]
    assert snap["renderer"] == "moss" and snap["picture"] == {"lead": mina, "artifact_id": refs["mina"][0]}
    assert snap["detail"] is None and snap["pose"] is None and snap["controls"] == []
    # Two candidates, scored and one kept, used as rendered (no face detail on MOSS).
    items = stage["candidates"]["items"]
    assert len(w.scorer.calls) == 1 and stage["images"]["detail_status"] == "disabled"
    assert ep["pages"][0]["panels"][0]["image_id"] in {i["raw_artifact_id"] for i in items}
    run = service._current_run(service.state(stored(w.c, ep)), pid)
    assert {s["pipeline"] for s in run["steps"]} == {"t2i.moss"} and all(s["parents"] == [refs["mina"][0]] for s in run["steps"])
    assert {w.c.get(f"/artifacts/{i['raw_artifact_id']}").json()["pipeline"] for i in items} == {"t2i.moss"}


def test_an_expanded_moss_panel_renders_the_expansion_and_keeps_its_origin_out_of_the_request(w, tmp_path):
    tags = tmp_path / "tags.csv"
    tags.write_text("name,type,count\n1girl,0,9\nred_eyes,0,9\nsmile,0,9\nblue_sky,0,9\n", encoding="utf-8")
    w.render.expander, w.render.tags_path = ColourExpander(), tags
    ep, _, _, refs = two_leads(w.c, expand={"provider": "gemini", "model": None})
    pid = ep["pages"][0]["panels"][0]["id"]
    w.scorer.values = [0.2, 0.9]
    stage = rendered(w.c, ep, count=2)["panels"][pid]
    first, second = w.moss.requests
    # MOSS draws the expansion; its origin (the tag record an Anima image keeps) is no t2i.moss field.
    assert "red eyes" in first["prompt"] and first["prompt"] == second["prompt"] == stage["snapshot"]["prompt"]
    assert "origin" not in first and first["reference"] == refs["mina"][0]
    assert stage["snapshot"]["expanded"] and stage["status"] == "review"
    run = service._current_run(service.state(stored(w.c, ep)), pid)
    assert {s["pipeline"] for s in run["steps"]} == {"t2i.moss"} and len(w.render.expander.locked) == 1


def test_a_panel_whose_lead_has_no_reference_renders_moss_without_a_picture(w):
    ep, mina, *_ = two_leads(w.c)
    w.c.patch(f"/characters/{mina}", json={"references": []})
    ep = rendered(w.c, ep)
    [req] = w.moss.requests
    assert req["reference"] is None
    snap = get(w.c, ep)["panels"][ep["pages"][0]["panels"][0]["id"]]["snapshot"]
    assert snap["picture"] == {"lead": mina, "artifact_id": None}


# --- what MOSS skips ------------------------------------------------------------------------------------


def test_anima_only_stages_are_skipped_on_moss_and_recorded_with_their_reasons(w):
    def second(ep):
        return next(p for p in ep["pages"][0]["panels"] if p["order"] == 1)["id"]

    ep, *_ = two_leads(w.c, second={"prompt": "1girl, smile", "leads": []})
    page = ep["pages"][0]
    next(p for p in page["panels"] if p["order"] == 1).update(
        continues_from=next(p for p in page["panels"] if p["order"] == 0)["id"], controls=[{"type": "depth", "map": upload(w.c)}])
    r = save(w.c, ep)
    assert r.status_code == 200, r.text
    ep = r.json()
    # Panel 2 continues from panel 1, which has no image yet: on Anima that is refused, on MOSS it
    # renders from its prompt, its picked map unsent.
    ep = rendered(w.c, ep, panel=second(ep))
    [req] = w.moss.requests
    assert "source" not in req and "controls" not in req and req["reference"] is None and w.i2i.requests == []
    snap = get(w.c, ep)["panels"][second(ep)]["snapshot"]
    assert snap["continuation"] is None and snap["source_id"] is None
    assert [s["stage"] for s in snap["skipped"]] == ["pose", "continuation", "detail", "unify"]
    assert all(s["reason"] == service.ANIMA_ONLY[s["stage"]] for s in snap["skipped"])
    # Back on Anima the same panel is refused until the panel it continues from has an image.
    anima = save(w.c, ep, settings={**ep["settings"], "renderer": "anima"}).json()
    r = render_panel(w.c, anima, panel=second(anima))
    assert r.status_code == 422 and "continues from its image" in r.text


def test_the_unifying_pass_and_the_face_detail_are_off_on_moss(w):
    ep, *_ = two_leads(w.c)
    pid = ep["pages"][0]["panels"][0]["id"]
    ep = rendered(w.c, ep)
    es = service.settings(stored(w.c, ep))
    assert es.unify.enabled and es.detail_faces and not service.unifying(es) and not service.detailing(es)
    doc = get(w.c, ep)
    assert not doc["unify"][pid]["required"] and not doc["panels"][pid]["detail_stale"]
    body = {"expected_revision": doc["revision"], "request_id": str(uuid.uuid4()), "stage": "unify", "panel_ids": [pid]}
    r = w.c.post(f"/comics/{ep['id']}/runs", json=body)
    assert r.status_code == 422 and "MOSS" in r.text
    # Keeping the kept candidate again starts no detail run.
    before = len(w.c.app.state.store.jobs("queued", "running", "done", "failed", "cancelled"))
    r = w.c.post(f"/comics/{ep['id']}/panels/{pid}/keep", json={"expected_revision": doc["revision"], "candidate_index": 0})
    assert r.status_code == 200, r.text
    assert len(w.c.app.state.store.jobs("queued", "running", "done", "failed", "cancelled")) == before and w.detail.requests == []
