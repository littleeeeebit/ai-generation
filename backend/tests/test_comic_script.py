"""The script's first call (phase 5): situation and leads to beats, through stubbed Gemini and
Ollama transports; the repair retry, failures, manual editing and the beats gate."""

import json
import threading
import time
import uuid

import pytest
from conftest import wait_for
from fastapi.testclient import TestClient
from test_comic import FakeT2I, get, new_episode
from test_expand import FakeServer, completion

from studio.api.app import create_app
from studio.comic import script, service
from studio.comic.models import Beats, Script
from studio.engine.llm import Expander
from studio.engine.registry import ModelRegistry
from studio.jobs.store import Episode
from studio.pipelines.base import registry
from studio.recipes.comic import ComicBeats, ComicRender
from studio.settings import LOCAL_MODELS, Settings

SITUATION = "비 오는 카페에서 두 친구가 오랜만에 만난다."


def beat(key, cast=("c1",), summary="수아가 창가 자리에서 민호를 기다린다."):
    return {"key": key, "summary": summary, "scene_hint": "비 오는 오후, 카페", "purpose": "도입", "cast": list(cast)}


def answer(n=5, **kw):
    return json.dumps({"beats": [beat(f"b{i}", **kw) for i in range(1, n + 1)]}, ensure_ascii=False)


@pytest.fixture
def servers():
    made = []
    yield lambda reply: made.append(FakeServer(reply)) or made[-1]
    for s in made:
        s.close()


@pytest.fixture
def world(tmp_path, monkeypatch, servers):
    """An app whose Gemini answers `gemini_answers` in turn and whose Ollama answers `local_answers`
    (status, content) in turn; both record their calls."""
    monkeypatch.setenv("GEMINI_API_KEY", "sk-test-secret-123")
    w = type("World", (), {})()
    w.gemini_answers, w.local_answers = [], []
    w.loaded = []  # what Ollama's /api/ps reports, whatever it is asked to unload

    w.gate = threading.Event()
    w.gate.set()

    def gemini(path, body):
        w.gate.wait(10)
        status, content = w.gemini_answers.pop(0)
        return status, completion(content) if status == 200 else {"error": {"message": content}}

    def ollama(path, body):
        if path == "/api/tags":
            return 200, {"models": [{"name": LOCAL_MODELS[0]}]}
        if path == "/api/ps":
            return 200, {"models": w.loaded}
        if path == "/api/generate":  # an unload request
            return 200, {}
        status, content = w.local_answers.pop(0)
        return status, {"message": {"content": content}, "prompt_eval_count": 1, "eval_count": 2}

    w.gemini, w.ollama = servers(gemini), servers(ollama)
    settings = Settings(data_dir=tmp_path / "data", local_llm_url=w.ollama.url)
    expander = Expander(settings, gemini_url=w.gemini.url + "/")
    expander.unload_timeout = 1.0
    app = create_app(settings, registry(ComicRender(), ComicBeats(expander), FakeT2I()), ModelRegistry({}), expander)
    with TestClient(app, base_url="http://127.0.0.1") as c:
        w.c = c
        yield w


def character(c, name, tags):
    r = c.post("/characters", json={"name": name, "tags": tags})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def run_beats(c, ep, request_id=None, **inp):
    body = {"expected_revision": ep["revision"], "request_id": request_id or str(uuid.uuid4()), "stage": "beats",
            "input": {"situation": SITUATION, "page_count": 4, **inp}}  # fmt: skip
    return c.post(f"/comics/{ep['id']}/runs", json=body)


def finished(w, ep, r):
    assert r.status_code == 202, r.text
    wait_for(w.c, r.json()["job_id"], "done", "failed", "cancelled")
    return get(w.c, ep)


def test_build_checks_every_rule_and_maps_keys():
    snap = {"leads": [{"id": 7, "name": "수아", "tags": ""}, {"id": 9, "name": "민호", "tags": ""}], "locations": []}
    beats = script.build(script.Draft.model_validate_json(answer(5, cast=("c2", "c1", "c2"))), snap)
    assert len(beats.beats) == 5 and len({b.id for b in beats.beats}) == 5
    assert beats.beats[0].cast_refs == [9, 7] and beats.source_snapshot_hash
    bad = {"beats": [beat("b1"), beat("b1"), beat(""), beat("b4", cast=("c3",))]}
    with pytest.raises(ValueError) as e:
        script.build(script.Draft.model_validate(bad), snap)
    reasons = "\n".join(e.value.args[0])
    for part in ("4 beats; write 5 to 15", "'b1' is used twice", "beats[2].key: empty", "'c3' is not a listed character key"):
        assert part in reasons
    with pytest.raises(ValueError, match="summary"):
        script.build(script.Draft.model_validate_json(answer(5, summary="   ")), snap)
    with pytest.raises(ValueError, match="write 5 to 15"):
        script.build(script.Draft.model_validate_json(answer(16)), snap)


def test_gemini_beats_keep_korean_and_enter_review(world):
    c = world.c
    aoi, min_ = character(c, "수아", "1girl, short hair"), character(c, "민호", "1boy, glasses")
    ep = new_episode(c)
    world.gemini_answers.append((200, answer(6, cast=("c1", "c2"))))
    ep = finished(world, ep, run_beats(c, ep, lead_ids=[aoi, min_]))
    s = ep["script"]
    assert s["beats_status"] == "review" and s["beats_run"]["status"] == "review"
    assert [b["summary"] for b in s["beats"]["beats"]] == ["수아가 창가 자리에서 민호를 기다린다."] * 6
    assert s["beats"]["beats"][0]["cast_refs"] == [aoi, min_]
    usage = s["beats_run"]["usage"]
    assert (usage["provider"], usage["model"]) == ("gemini", "gemini-3.5-flash-lite") and len(usage["calls"]) == 1
    [(path, body)] = world.gemini.calls  # one call, no translation
    assert path == "/chat/completions"
    sent = body["messages"][1]["content"]
    assert SITUATION in sent and "c1: 수아 (1girl, short hair)" in sent and "c2: 민호 (1boy, glasses)" in sent
    assert {s["name"] for s in ep["sheets"]} == {"수아", "민호"}  # bound: the prompt came from the copies
    assert world.ollama.calls == []


def test_one_repair_then_the_prior_beats_stay(world):
    c = world.c
    lead = character(c, "수아", "1girl")
    ep = new_episode(c)
    world.gemini_answers += [(200, answer(4)), (200, answer(5))]
    ep = finished(world, ep, run_beats(c, ep, lead_ids=[lead]))
    assert ep["script"]["beats_status"] == "review" and len(world.gemini.calls) == 2
    repair = world.gemini.calls[1][1]["messages"][-1]["content"]
    assert "4 beats; write 5 to 15" in repair
    first, second = ep["script"]["beats_run"]["usage"]["calls"]
    assert first["refused"] == ["beats: 4 beats; write 5 to 15"] and "refused" not in second
    ep = c.post(f"/comics/{ep['id']}/stages/beats/accept",
                json={"expected_revision": ep["revision"], "input_hash": ep["script"]["beats_hash"]}).json()
    accepted = ep["script"]["beats"]
    assert ep["script"]["beats_status"] == "accepted"

    world.gemini_answers += [(200, answer(3)), (200, "{not json")]
    ep = finished(world, ep, run_beats(c, ep, lead_ids=[lead]))
    assert len(world.gemini.calls) == 4  # the refused answer and its one repair, nothing more
    run = ep["script"]["beats_run"]
    assert run["status"] == "failed" and "gave no valid beats after one repair" in run["error"]
    assert ep["script"]["beats"] == accepted and ep["script"]["beats_status"] == "accepted"


def test_unknown_lead_and_bad_input_are_refused(world):
    c = world.c
    ep = new_episode(c)
    assert run_beats(c, ep, lead_ids=[999]).status_code == 422
    assert run_beats(c, ep, situation=" ").status_code == 422
    assert run_beats(c, ep, situation="가" * 2001).status_code == 422
    assert run_beats(c, ep, provider="local", model="stock-model:7b").status_code == 422
    body = {"expected_revision": ep["revision"], "request_id": "x", "stage": "beats", "panel_ids": ["p"]}
    assert c.post(f"/comics/{ep['id']}/runs", json=body).status_code == 422
    assert world.gemini.calls == []


def test_provider_error_fails_the_run_with_no_fallback(world):
    c = world.c
    ep = new_episode(c)
    world.gemini_answers += [(500, "backend overloaded")] * 3  # the client itself retries a 500 twice
    ep = finished(world, ep, run_beats(c, ep))
    run = ep["script"]["beats_run"]
    assert run["status"] == "failed" and "HTTP 500" in run["error"] and "sk-test" not in run["error"]
    assert ep["script"]["beats"] is None and world.ollama.calls == []
    # Retry is a new run with the same input.
    world.gemini_answers.append((200, answer(5, cast=())))
    ep = finished(world, ep, run_beats(c, ep, **{k: v for k, v in run["input"].items() if k != "situation"}))
    assert ep["script"]["beats_status"] == "review"


def test_local_run_stays_local_and_releases_the_gpu_even_on_error(world):
    c = world.c
    ep = new_episode(c)
    world.local_answers.append((500, "out of memory"))
    ep = finished(world, ep, run_beats(c, ep, provider="local"))
    assert ep["script"]["beats_run"]["status"] == "failed" and "HTTP 500" in ep["script"]["beats_run"]["error"]
    paths = [p for p, _ in world.ollama.calls]
    assert "/api/chat" in paths and paths[-1] == "/api/ps"  # asked whether the model left the GPU
    assert world.gemini.calls == []  # no silent switch to Gemini, and no translation of the Korean
    chat = next(b for p, b in world.ollama.calls if p == "/api/chat")
    assert SITUATION in chat["messages"][1]["content"] and chat["keep_alive"] == 0

    world.local_answers.append((200, answer(5, cast=())))
    ep = finished(world, ep, run_beats(c, ep, provider="local"))
    assert ep["script"]["beats_status"] == "review"
    assert ep["script"]["beats_run"]["usage"]["model"] == LOCAL_MODELS[0]
    assert ep["script"]["beats_run"]["warning"] is None


def test_a_local_model_that_keeps_the_gpu_warns_but_keeps_the_beats(world):
    c = world.c
    ep = new_episode(c)
    world.loaded = [{"name": LOCAL_MODELS[0], "size_vram": 1}]
    world.local_answers.append((200, answer(5, cast=())))
    ep = finished(world, ep, run_beats(c, ep, provider="local"))
    run = ep["script"]["beats_run"]
    assert run["status"] == "review" and ep["script"]["beats_status"] == "review"
    assert "still holds the GPU" in run["warning"] and "after its last answer" in run["warning"]
    assert ("/api/generate", {"model": LOCAL_MODELS[0], "keep_alive": 0}) in world.ollama.calls  # asked to unload
    # A failed run warns the same way; its reason stays the provider's.
    world.local_answers.append((500, "out of memory"))
    ep = finished(world, ep, run_beats(c, ep, provider="local"))
    run = ep["script"]["beats_run"]
    assert run["status"] == "failed" and "HTTP 500" in run["error"] and "still holds the GPU" in run["warning"]


def test_a_cancelled_run_applies_nothing(world):
    c = world.c
    ep = new_episode(c)
    world.gate.clear()
    world.gemini_answers.append((200, answer(5, cast=())))
    r = run_beats(c, ep)
    wait_for(c, r.json()["job_id"], "running")
    while not world.gemini.calls:  # the call is out
        time.sleep(0.02)
    assert run_beats(c, get(c, ep)).status_code == 422  # one beats run at a time
    run_id = r.json()["run_id"]
    assert c.post(f"/comics/{ep['id']}/runs/{run_id}/cancel").json()["script"]["beats_run"]["cancelling"]
    world.gate.set()
    ep = finished(world, ep, r)
    assert ep["script"]["beats_run"]["status"] == "cancelled" and ep["script"]["beats"] is None


def test_repeated_request_and_late_result(world):
    c = world.c
    ep = new_episode(c)
    world.gemini_answers.append((200, answer(5, cast=())))
    rid = str(uuid.uuid4())
    first = run_beats(c, ep, request_id=rid)
    assert run_beats(c, ep, request_id=rid).json() == first.json()
    ep = finished(world, ep, first)
    assert len(world.gemini.calls) == 1

    # Beats edited by hand while a run is out: its result stays on the run, not applied.
    store = c.app.state.store
    ep_row = store.get(Episode, ep["id"])
    st = service.state(ep_row)
    run_id = st["script"]["beats"]["run_id"]
    st["runs"][run_id]["status"] = "running"  # as if still out
    st["runs"][run_id]["base"] = "an older document"
    store.update(Episode, ep["id"], stage_state_json=json.dumps(st))
    beats = script.build(script.Draft.model_validate_json(answer(7, cast=())), {"leads": [], "locations": []})
    service.complete_beats(store, ep["id"], run_id, beats, {})
    ep = get(c, ep)
    assert ep["script"]["beats_run"]["status"] == "stale" and len(ep["script"]["beats_run"]["result"]["beats"]) == 7
    assert len(ep["script"]["beats"]["beats"]) == 5


def test_manual_beats_edit_accept_and_title(world):
    c = world.c
    lead = character(c, "수아", "1girl")
    ep = new_episode(c)
    def put(ep, beats):
        return c.put(f"/comics/{ep['id']}/beats", json={"expected_revision": ep["revision"], "beats": beats})

    def accept(ep, h=None):
        body = {"expected_revision": ep["revision"], "input_hash": h or ep["script"]["beats_hash"]}
        return c.post(f"/comics/{ep['id']}/stages/beats/accept", json=body)

    r = put(ep, {"beats": [{"summary": "", "cast_refs": [lead]}]})
    assert r.status_code == 422 and r.json()["detail"][0]["loc"][-3:] == ["beats", 0, "summary"]
    assert put(ep, {"beats": [{"summary": "혼자 쓴 비트", "cast_refs": [404]}]}).status_code == 422
    r = put(ep, {"beats": [{"summary": "혼자 쓴 비트", "cast_refs": [lead]}]})
    assert r.status_code == 200, r.text
    ep = r.json()
    assert ep["script"]["beats_status"] == "review" and ep["script"]["beats"]["source_snapshot_hash"] is None
    assert put({**ep, "revision": ep["revision"] - 1}, None).status_code == 409

    assert accept(ep, "not what was read").status_code == 409
    ep = accept(ep).json()
    assert ep["script"]["beats_status"] == "accepted"
    ep = c.patch(f"/comics/{ep['id']}", json={"expected_revision": ep["revision"], "pages": ep["pages"], "title": "새 제목"}).json()
    assert ep["script"]["beats_status"] == "accepted"  # a title changes nothing the script depends on
    beats = ep["script"]["beats"]
    beats["beats"][0]["purpose"] = "반전"
    ep = put(ep, beats).json()
    assert ep["script"]["beats_status"] == "review" and ep["script"]["beats_edited"]
    ep = accept(ep).json()
    assert ep["script"]["beats_status"] == "accepted"
    # Generations replace them; the stage keeps what each overwrote to restore, whatever runs follow.
    written = ep["script"]["beats"]
    world.gemini_answers.append((200, answer(5)))
    ep = finished(world, ep, run_beats(c, ep, lead_ids=[lead]))
    assert ep["script"]["beats_status"] == "review" and ep["script"]["beats_edited"]
    draft = ep["script"]["beats"]
    world.gemini_answers += [(500, "backend overloaded")] * 3
    ep = finished(world, ep, run_beats(c, ep, lead_ids=[lead]))  # a failed run between them hides nothing
    world.gemini_answers.append((200, answer(6)))
    ep = finished(world, ep, run_beats(c, ep, lead_ids=[lead]))
    kept = ep["script"]["beats_replaced"]
    assert [(k["source"], k["beats"]) for k in kept] == [("generated", draft), ("accepted", written)]
    # Restoring one is a hand save, which keeps the draft it overwrites; generating again keeps the
    # restored beats once, at the front.
    latest = ep["script"]["beats"]
    ep = put(ep, written).json()
    assert ep["script"]["beats_status"] == "accepted"  # the same document as accepted
    assert [k["beats"] for k in ep["script"]["beats_replaced"]] == [latest, draft, written]
    world.gemini_answers.append((200, answer(5)))
    ep = finished(world, ep, run_beats(c, ep, lead_ids=[lead]))
    assert [k["beats"] for k in ep["script"]["beats_replaced"]] == [written, latest, draft]
    # A hand edit of the user's own beats keeps nothing more.
    ep = put(ep, written).json()
    mine = {**written, "beats": [{**written["beats"][0], "purpose": "다시"}]}
    ep = put(ep, mine).json()
    assert len(ep["script"]["beats_replaced"]) == 4  # the draft the first save overwrote
    assert put(ep, None).json()["script"]["beats_status"] == "empty"


def test_replaced_beats_are_capped():
    st = {"script": {}, "runs": {}}
    docs = [Beats.model_validate({"beats": [{"summary": f"비트 {i}"}]}) for i in range(service.MAX_REPLACED + 2)]
    for i, b in enumerate(docs):
        service._keep_replaced(st, b, f"run-{i}")
    kept = st["script"]["beats"]["replaced"]
    assert len(kept) == service.MAX_REPLACED and kept[0]["beats"]["beats"][0]["summary"] == f"비트 {service.MAX_REPLACED + 1}"
    assert all(k["source"] == "written" for k in kept)


def test_scripts_without_beats_still_load():
    assert Script.model_validate_json('{"scenes": [], "sheets": {"characters": {}, "locations": {}}}').beats is None
