"""The script's three calls through stubbed Gemini and Ollama transports: situation and leads to
beats (phase 5), beats to a page split (phase 6), the split to the panel script (phase 7); the
repair retry, failures, manual editing and each gate."""

import json
import threading
import time
import uuid
from pathlib import Path
from typing import get_args

import pytest
from conftest import wait_for
from fastapi.testclient import TestClient
from pydantic import ValidationError
from studio.api.app import create_app
from studio.comic import bubbles, lettering, models, script, service
from studio.comic.models import (
    Angle,
    Beats,
    EpisodeSettings,
    Line,
    Page,
    Panel,
    PanelScript,
    Script,
    Sfx,
    blank_page,
    rect,
    scaffold,
)
from studio.engine.llm import Expander
from studio.engine.registry import ModelRegistry
from studio.jobs.store import Episode
from studio.pipelines.base import registry
from studio.recipes.comic import (
    ComicBeats,
    ComicCrop,
    ComicPages,
    ComicPanels,
    ComicRender,
)
from studio.settings import LOCAL_MODELS, Settings
from test_comic import FakeDetail, FakeI2I, FakeT2I, get, new_episode, save
from test_expand import FakeServer, completion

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


def spoken(body) -> bool:
    """Whether a provider call is the dialogue pass (script.SpokenDraft): the fakes answer it with
    nothing rewritten unless a test queues an answer."""
    return script.SPOKEN[:20] in str((body or {}).get("messages", [{}])[0].get("content", ""))


def scripted(calls) -> list:
    """The recorded provider calls of the scripts themselves: the dialogue pass aside."""
    return [c for c in calls if not spoken(c[1])]


@pytest.fixture
def world(tmp_path, monkeypatch, servers):
    """An app whose Gemini answers `gemini_answers` in turn and whose Ollama answers `local_answers`
    (status, content) in turn; both record their calls."""
    monkeypatch.setenv("GEMINI_API_KEY", "sk-test-secret-123")
    w = type("World", (), {})()
    w.gemini_answers, w.local_answers, w.spoken_answers = [], [], []
    w.loaded = []  # what Ollama's /api/ps reports, whatever it is asked to unload

    w.gate = threading.Event()
    w.gate.set()

    def gemini(path, body):
        w.gate.wait(10)
        if spoken(body):
            reply = w.spoken_answers.pop(0) if w.spoken_answers else '{"lines": []}'
            return 200, completion(reply(body) if callable(reply) else reply)
        status, content = w.gemini_answers.pop(0)
        return status, completion(content) if status == 200 else {"error": {"message": content}}

    def ollama(path, body):
        if path == "/api/tags":
            return 200, {"models": [{"name": LOCAL_MODELS[0]}]}
        if path == "/api/ps":
            return 200, {"models": w.loaded}
        if path == "/api/generate":  # an unload request
            return 200, {}
        if spoken(body):
            return 200, {"message": {"content": '{"lines": []}'}, "prompt_eval_count": 1, "eval_count": 2}
        status, content = w.local_answers.pop(0)
        return status, {"message": {"content": content}, "prompt_eval_count": 1, "eval_count": 2}

    w.gemini, w.ollama = servers(gemini), servers(ollama)
    settings = Settings(data_dir=tmp_path / "data", local_llm_url=w.ollama.url)
    expander = Expander(settings, gemini_url=w.gemini.url + "/")
    expander.unload_timeout = 1.0
    pipelines = registry(ComicRender(), ComicBeats(expander), ComicPages(expander), ComicPanels(expander), FakeT2I(),
                         FakeI2I(), FakeDetail(), ComicCrop())  # fmt: skip
    app = create_app(settings, pipelines, ModelRegistry({}), expander)
    with TestClient(app, base_url="http://127.0.0.1") as c:
        w.c = c
        yield w


def character(c, name, tags):
    r = c.post("/characters", json={"name": name, "tags": tags})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def a_lead(c):
    """One character for runs that name none: an episode must have one (script.NO_LEAD)."""
    if not hasattr(c, "lead"):
        c.lead = character(c, "하나", "1girl, long hair")
    return c.lead


def run_beats(c, ep, request_id=None, **inp):
    inp.setdefault("lead_ids", [a_lead(c)])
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

    # An answer that fails the schema was billed too: its call keeps the tokens beside the reasons
    world.gemini_answers += [(200, "{not json"), (200, answer(5))]
    ep = finished(world, ep, run_beats(c, ep, lead_ids=[lead]))
    first, second = ep["script"]["beats_run"]["usage"]["calls"]
    assert first["refused"] and first["tokens_in"] is not None and second["tokens_in"] is not None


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
    service.complete_script(store, "beats", ep["id"], run_id, beats, {})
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
        service._keep_replaced(st, "beats", b, f"run-{i}")
    kept = st["script"]["beats"]["replaced"]
    assert len(kept) == service.MAX_REPLACED and kept[0]["beats"]["beats"][0]["summary"] == f"비트 {service.MAX_REPLACED + 1}"
    assert all(k["source"] == "written" for k in kept)


def test_scripts_without_beats_still_load():
    sc = Script.model_validate_json('{"scenes": [], "sheets": {"characters": {}, "locations": {}}}')
    assert sc.beats is None and sc.page_split is None


# --- the page split (phase 6)


def page(n, beats, continued=(), panels=4, hook=None):
    return {"page": n, "side": "left" if n % 2 else "right", "beat_ids": list(beats),
            "continued_beat_ids": list(continued), "summary": f"{n}쪽: 수아가 민호를 기다린다.",
            "target_panel_count": panels, "emphasis_hint": "창밖의 비", "turn_hook": hook}  # fmt: skip


def split_answer(*pages):
    return json.dumps({"pages": list(pages)}, ensure_ascii=False)


FOUR = (page(1, ["b1", "b2"], hook="문이 열린다."), page(2, ["b2", "b3"], continued=["b2"], panels=5),
        page(3, ["b4"], hook="민호가 무언가를 꺼낸다."), page(4, ["b5"], panels=3))  # fmt: skip


def snap_of(n_beats, page_count):
    return {"page_count": page_count, "beats": [{"id": str(uuid.uuid4())} for _ in range(n_beats)], "leads": [], "locations": []}


def build_split(snap, *pages):
    return script.build_split(script.SplitDraft.model_validate_json(split_answer(*pages)), snap, [])


def refused(snap, *pages) -> str:
    with pytest.raises(ValueError) as e:
        build_split(snap, *pages)
    return "\n".join(e.value.args[0])


def test_split_places_every_beat_once_in_order():
    s = build_split(snap_of(5, 4), *FOUR)
    assert [(p.index, p.side, p.target_panel_count) for p in s.pages] == [(0, "left", 4), (1, "right", 5), (2, "left", 4), (3, "right", 3)]
    assert s.pages[1].beat_ids[0] == s.pages[0].beat_ids[-1] == s.pages[1].continued_beat_ids[0]
    one = build_split(snap_of(1, 1), page(1, ["b1"]))  # the final page asks no turn hook
    assert one.pages[0].turn_hook is None
    sixteen = build_split(snap_of(15, 16), *(page(i, [f"b{min(i, 15)}"], continued=["b15"] if i == 16 else []) for i in range(1, 17)))
    assert len(sixteen.pages) == 16 and sixteen.pages[15].side == "right"
    # A big moment over three pages: each page after the first marks it continued.
    run = build_split(snap_of(2, 4), page(1, ["b1"]), page(2, ["b1"], continued=["b1"]), page(3, ["b1"], continued=["b1"]), page(4, ["b2"]))
    assert [bool(p.continued_beat_ids) for p in run.pages] == [False, True, True, False]
    assert "b1 is on pages 1 and 3" in refused(snap_of(2, 3), page(1, ["b1"]), page(2, ["b1"], continued=["b1"]), page(3, ["b1", "b2"]))

    snap = snap_of(5, 4)
    assert "pages: 3 pages; write exactly 4" in refused(snap, *FOUR[:3])
    assert "pages: 5 pages; write exactly 4" in refused(snap, *FOUR, page(5, ["b5"]))
    assert "page 2 is a right page" in refused(snap, FOUR[0], {**FOUR[1], "side": "left"}, *FOUR[2:])
    assert "'b9' is not a listed beat key" in refused(snap, FOUR[0], FOUR[1], page(3, ["b4", "b9"]), FOUR[3])
    assert "b5 is on no page" in refused(snap, *FOUR[:3], page(4, ["b4"], continued=["b4"]))
    assert "b2 is on pages 1 and 2" in refused(snap, FOUR[0], page(2, ["b2", "b3"]), *FOUR[2:])  # not marked continued
    nonadjacent = refused(snap, page(1, ["b1", "b2"]), page(2, ["b3"]), page(3, ["b2", "b4"], continued=["b2"]), FOUR[3])
    assert "b2 does not end page 2 and start page 3" in nonadjacent
    assert "b2 comes after b3" in refused(snap, page(1, ["b1", "b3"]), page(2, ["b2"]), *FOUR[2:])
    assert "target_panel_count" in refused(snap, FOUR[0], {**FOUR[1], "target_panel_count": 9}, *FOUR[2:])
    assert "target_panel_count" in refused(snap, {**FOUR[0], "target_panel_count": 0}, *FOUR[1:])
    assert "ends before no page turn" in refused(snap, FOUR[0], {**FOUR[1], "turn_hook": "넘겨!"}, *FOUR[2:])
    assert "ends before no page turn" in refused(snap, *FOUR[:3], {**FOUR[3], "turn_hook": "끝?"})


def test_work_is_anything_the_app_did_not_make():
    fresh = blank_page(0)
    assert not service.worked(fresh) and not service.worked(scaffold(uuid.uuid4(), 0, 3))
    framed = fresh.model_copy(deep=True)
    framed.panels[0].polygon = rect(0.1, 0.1, 0.5, 0.5)  # frames alone
    framed.sfx = []  # and deleting what the app made
    framed.panels.append(Panel(order=1, polygon=rect(0.1, 0.6, 0.5, 0.3)))  # an added empty frame
    assert not service.worked(framed)

    def added_line(p):  # as the app would draw it, but a second one
        line = Line()
        p.panels[0].lines.append(line)
        p.bubbles.append(p.bubbles[0].model_copy(update={"id": uuid.uuid4(), "line_id": line.id}))

    def line_to_second_panel(p):
        p.panels.append(Panel(order=1, polygon=rect(0.1, 0.6, 0.5, 0.3), lines=p.panels[0].lines))
        p.panels[0].lines = []

    for change in (
        lambda p: p.sfx.append(Sfx(x=0.3, y=0.82)),  # an added sound, left as the app makes it
        added_line,
        line_to_second_panel,
        lambda p: setattr(p.bubbles[0].box, "x", 0.4),  # a blank line's bubble moved
        lambda p: setattr(p.bubbles[0], "rotation", 5),
        lambda p: setattr(p.sfx[0], "y", 0.5),  # a blank sound moved
        lambda p: setattr(p.panels[0].lines[0], "emotion", "shout"),
        lambda p: setattr(p.panels[0].crop, "mode", "contain"),
        lambda p: setattr(p.panels[0], "seed", 7),
        lambda p: setattr(p.panels[0], "prompt", "1girl"),
    ):
        page = fresh.model_copy(deep=True)
        change(page)
        assert service.worked(page)


def accept_beats(w, ep, beats=None):
    c = w.c
    beats = beats or {"beats": [{"summary": f"비트 {i}", "cast_refs": [a_lead(c)]} for i in range(1, 6)]}
    ep = c.put(f"/comics/{ep['id']}/beats", json={"expected_revision": ep["revision"], "beats": beats}).json()
    return c.post(f"/comics/{ep['id']}/stages/beats/accept",
                  json={"expected_revision": ep["revision"], "input_hash": ep["script"]["beats_hash"]}).json()  # fmt: skip


def run_pages(c, ep, **inp):
    body = {"expected_revision": ep["revision"], "request_id": str(uuid.uuid4()), "stage": "pages", "input": {"page_count": 4, **inp}}
    return c.post(f"/comics/{ep['id']}/runs", json=body)


def accept_split(c, ep, replace=()):
    body = {"expected_revision": ep["revision"], "input_hash": ep["script"]["split_hash"], "replace": list(replace)}
    return c.post(f"/comics/{ep['id']}/stages/pages/accept", json=body)


def test_gemini_split_keeps_page_ids_and_accept_makes_scaffolds(world):
    c = world.c
    ep = new_episode(c)
    assert run_pages(c, ep).status_code == 422  # no accepted beats yet
    ep = accept_beats(world, ep)
    ids = [p["id"] for p in ep["pages"]]
    world.gemini_answers.append((200, split_answer(*FOUR)))
    ep = finished(world, ep, run_pages(c, ep))
    s = ep["script"]
    assert s["split_status"] == "review" and s["split_run"]["status"] == "review" and s["split_errors"] == []
    assert [p["id"] for p in s["split"]["pages"]] == ids  # page i keeps page i's document
    assert s["split"]["pages"][2]["turn_hook"] == "민호가 무언가를 꺼낸다." and s["split"]["pages"][0]["summary"] == "1쪽: 수아가 민호를 기다린다."
    [(_, body)] = world.gemini.calls
    sent = body["messages"][1]["content"]
    assert "b1: 비트 1" in sent and "Page 1: left, ends before a page turn" in sent and "Page 4: right, the last page" in sent
    assert "Page 2: right, turn_hook null" in sent  # a small local model hooked page 2 when this was left unsaid
    assert s["split_plan"] == {"added": [], "rebuilt": [1, 2, 3, 4], "removed": []}

    ep = accept_split(c, ep).json()
    assert ep["script"]["split_status"] == "accepted" and ep["script"]["split_run"]["status"] == "accepted"
    assert [p["id"] for p in ep["pages"]] == ids and [len(p["panels"]) for p in ep["pages"]] == [4, 5, 4, 3]
    assert [p["side"] for p in ep["pages"]] == ["left", "right", "left", "right"]
    first = ep["pages"][0]["panels"]
    assert first[0]["polygon"][1][0] > first[1]["polygon"][1][0]  # panel 1 on the right: read right to left
    assert get(c, ep)["script"]["split_status"] == "accepted"  # reload


def test_repair_keeps_the_requested_length(world):
    c = world.c
    ep = accept_beats(world, new_episode(c))
    world.gemini_answers += [(200, split_answer(*FOUR, page(5, ["b5"]))), (200, split_answer(*FOUR))]
    ep = finished(world, ep, run_pages(c, ep))
    assert len(world.gemini.calls) == 2 and "write exactly 4" in world.gemini.calls[1][1]["messages"][-1]["content"]
    assert len(ep["script"]["split"]["pages"]) == 4
    ep = accept_split(c, ep).json()
    accepted = ep["script"]["split"]
    world.gemini_answers += [(200, split_answer(*FOUR[:3]))] * 2
    ep = finished(world, ep, run_pages(c, ep))
    run = ep["script"]["split_run"]
    assert run["status"] == "failed" and "gave no valid page split after one repair" in run["error"]
    assert ep["script"]["split"] == accepted and ep["script"]["split_status"] == "accepted"


def test_split_edits_and_beats_edits_send_it_back_to_review(world):
    c = world.c
    ep = accept_beats(world, new_episode(c, page_count=1))
    beats = [b["id"] for b in ep["script"]["beats"]["beats"]]

    def put(ep, split):
        return c.put(f"/comics/{ep['id']}/page-split", json={"expected_revision": ep["revision"], "split": split})

    one = {"pages": [{"index": 0, "side": "left", "beat_ids": beats[:4], "summary": "한 쪽", "target_panel_count": 3}]}
    r = put(ep, one)  # beat 5 is on no page
    assert r.status_code == 422 and r.json()["detail"] == [
        {"loc": ["pages"], "msg": "beat 5 is on no page", "type": "value_error"}]
    r = put(ep, {"pages": [{**one["pages"][0], "side": "right"}]})
    assert r.status_code == 422 and "page 1 is a left page" in r.text
    r = put(ep, {"pages": [{**one["pages"][0], "beat_ids": [*beats[:4], str(uuid.uuid4())]}]})
    assert r.status_code == 422 and r.json()["detail"][0]["loc"] == ["pages", 0, "beat_ids"]
    ep = put(ep, {"pages": [{**one["pages"][0], "beat_ids": beats}]}).json()
    assert ep["script"]["split_status"] == "review" and ep["script"]["split"]["pages"][0]["turn_hook"] is None
    ep = accept_split(c, ep).json()
    assert ep["script"]["split_status"] == "accepted" and len(ep["pages"][0]["panels"]) == 3

    before = {k: ep[k] for k in ("settings", "pages", "scenes", "title")}
    split = ep["script"]["split"]
    split["pages"][0]["summary"] = "고친 요약"
    ep = put(ep, split).json()
    assert ep["script"]["split_status"] == "review" and ep["script"]["split_edited"]
    assert {k: ep[k] for k in before} == before and ep["script"]["beats_status"] == "accepted"
    ep = accept_split(c, ep).json()
    assert ep["script"]["split_status"] == "accepted"
    # An edit to the accepted beats sends the split back too; one that drops a beat it names
    # leaves it unable to accept until it is fixed.
    b = ep["script"]["beats"]
    ep = c.put(f"/comics/{ep['id']}/beats", json={"expected_revision": ep["revision"], "beats": {**b, "beats": b["beats"][:4]}}).json()
    s = ep["script"]
    assert s["split_status"] == "review" and s["split_edited"] and s["split_plan"] is None
    assert any("is not one of the episode's beats" in e for e in s["split_errors"])
    assert accept_split(c, ep).status_code == 422  # and the beats are not accepted either


def test_accept_removes_edited_pages_only_when_named_and_puts_them_back(world):
    c = world.c
    ep = accept_beats(world, new_episode(c))
    ep["pages"][3]["panels"][0]["prompt"] = "1girl, rain"
    ep = c.patch(f"/comics/{ep['id']}", json={"expected_revision": ep["revision"], "pages": ep["pages"]}).json()
    fourth = ep["pages"][3]
    world.gemini_answers.append((200, split_answer(FOUR[0], FOUR[1], page(3, ["b4", "b5"]))))
    ep = finished(world, ep, run_pages(c, ep, page_count=3))
    assert ep["script"]["split_plan"]["removed"] == [{"page_id": fourth["id"], "page": 4, "edited": True}]
    assert accept_split(c, ep).status_code == 409  # not named: nothing changes
    assert get(c, ep)["pages"] == ep["pages"]
    ep = accept_split(c, ep, [fourth["id"]]).json()
    assert len(ep["pages"]) == 3
    [removed] = ep["script"]["split_removed"]
    assert removed["pages"] == [{"page": 4, "panels": 1, "images": 0}]
    r = c.post(f"/comics/{ep['id']}/removed-pages/{removed['id']}/restore", json={"expected_revision": ep["revision"]})
    ep = r.json()
    assert r.status_code == 200 and ep["pages"][3]["id"] == fourth["id"] and ep["pages"][3]["panels"][0]["prompt"] == "1girl, rain"
    assert ep["script"]["split_removed"] == []

    # A page count of 5: the new page gets a new id; a page with work keeps its panels.
    ep["pages"][0]["panels"][0]["prompt"] = "1boy, umbrella"
    ep = c.patch(f"/comics/{ep['id']}", json={"expected_revision": ep["revision"], "pages": ep["pages"]}).json()
    five = (FOUR[0], FOUR[1], FOUR[2], page(4, ["b5"]), page(5, ["b5"], continued=["b5"], panels=2))
    world.gemini_answers.append((200, split_answer(*five)))
    ep = finished(world, ep, run_pages(c, ep, page_count=5))
    ids = [p["id"] for p in ep["script"]["split"]["pages"]]
    assert ids[:4] == [p["id"] for p in ep["pages"]] and ids[4] not in ids[:4]
    assert ep["script"]["split_plan"]["added"] == [5]
    kept = ep["pages"][0]
    ep = accept_split(c, ep).json()
    assert ep["pages"][0] == kept and len(ep["pages"]) == 5 and len(ep["pages"][4]["panels"]) == 2


def test_a_split_result_after_the_beats_changed_is_stale(world):
    c = world.c
    ep = accept_beats(world, new_episode(c))
    world.gate.clear()
    world.gemini_answers.append((200, split_answer(*FOUR)))
    r = run_pages(c, ep)
    wait_for(c, r.json()["job_id"], "running")
    while not world.gemini.calls:
        time.sleep(0.02)
    ep = get(c, ep)
    b = ep["script"]["beats"]
    b["beats"][0]["summary"] = "바뀐 첫 비트"
    ep = accept_beats(world, ep, b)
    world.gate.set()
    ep = finished(world, ep, r)
    assert ep["script"]["split_run"]["status"] == "stale" and ep["script"]["split"] is None
    assert len(ep["script"]["split_run"]["result"]["pages"]) == 4


# --- the panel script (phase 7)


# A panel's prose as a model writes it, PROSE[0] characters at least (models.PROSE).
PROSE = ("Seen from the doorway at eye level, the cafe floor runs back in clean perspective to the rain-streaked "
         "window. In the middle ground the short girl sits at the round table on the right, both hands around a white "
         "cup, smiling up. She wears a cream knit cardigan over a navy dress, her head level with the chair's back. The "
         "boy stands at the counter on the left, taller by a head, in a grey hoodie and black trousers. Warm lamplight "
         "falls across the table; the background window shows the blurred street in blue afternoon rain.")


def pnl(key, page, scene="s1", cast=("c1",), shot="wide", angle="eye_level", lines=None, sfx=(), cont=None, emphasis=0.5):
    return {"key": key, "page": page, "scene": scene, "cast": list(cast), "shot": shot, "angle": angle,
            "action_tags": "sitting, holding cup, smile", "composition": "character on the right",
            "visual_tags": "cafe, window, rain", "prose": PROSE, "emphasis": emphasis, "continues_from": cont,
            "outfits": {key: 'white shirt' for key in cast},
            "lines": [{"speaker": "c1", "emotion": "normal", "text": "오랜만이야."}] if lines is None else lines,
            "sfx": [{"text": t, "rotation": 10} for t in sfx]}  # fmt: skip


SCENES = [{"key": "s1", "location": None, "lighting_tags": "window light", "time_tags": "rain, afternoon",
           "setting": "A small cafe with a wooden floor, round white tables and a tall rain-streaked window."},
          {"key": "s2", "location": None, "lighting_tags": "street lamp", "time_tags": "night",
           "setting": "A narrow wet street lined with shuttered shops under one orange street lamp."}]  # fmt: skip
CLERK = {"key": "x1", "name": "점원", "tags": "1boy, apron, short hair"}
TWO = (pnl("p1", 1, sfx=["쏴아"]), pnl("p2", 1, cast=("c1", "x1"), cont="p1"),
       pnl("p3", 2, scene="s2", shot="wide", lines=[]), pnl("p4", 2, scene="s2", shot="close_up", angle="below"))  # fmt: skip


def panels_answer(*panels, extras=(CLERK,), scenes=SCENES):
    return json.dumps({"scenes": list(scenes), "extras": list(extras), "panels": list(panels or TWO)}, ensure_ascii=False)


def psnap(counts=(2, 2), max_chars=40, bubbles=3, extras=()):
    return {"beats": [], "leads": [{"id": 7, "name": "수아", "tags": "1girl"}], "locations": [], "extras": list(extras),
            "pages": [{"id": str(uuid.uuid4()), "beats": [1], "summary": "요약", "panels": n, "emphasis": "", "turn_hook": None}
                      for n in counts],
            "limits": {"max_chars": max_chars, "bubbles_per_panel": bubbles}}  # fmt: skip


def build_panels(snap, *panels, extras=(CLERK,), layout=(), scenes=SCENES):
    draft = script.PanelsDraft.model_validate_json(panels_answer(*panels, extras=extras, scenes=scenes))
    return script.build_panels(draft, snap, list(layout), [])


def panels_refused(snap, *panels, **kw) -> str:
    with pytest.raises(ValueError) as e:
        build_panels(snap, *panels, **kw)
    return "\n".join(e.value.args[0])


def test_generated_outfits_are_bound_to_cast_ids_and_missing_or_foreign_bindings_are_refused():
    assert "exactly this panel's outfits tags and base colours, including any deliberate change" in script.PANEL_INSTRUCTIONS
    changed = {**TWO[1], 'outfits': {'c1': 'red jacket, black pants', 'x1': 'white apron'}}
    doc = build_panels(psnap(), TWO[0], changed, *TWO[2:])
    assert doc.panels[0].outfits == {'lead:7': 'white shirt'}
    assert doc.panels[1].outfits == {'lead:7': 'red jacket, black pants', f'extra:{doc.extras[0].id}': 'white apron'}
    assert doc.panels[2].outfits == {'lead:7': 'white shirt'}
    for binding in ({}, {'c1': 'red jacket', 'c9': 'white apron'}):
        assert 'outfits' in panels_refused(psnap(), TWO[0], {**changed, 'outfits': binding}, *TWO[2:])


def line(text, speaker="c1"):
    return {"speaker": speaker, "emotion": "normal", "text": text}


def test_a_panel_without_its_prose_or_a_scene_without_its_setting_goes_back_to_the_model():
    short = {**pnl("p1", 1), "prose": PROSE[:models.PROSE[0] - 1]}
    why = panels_refused(psnap(), short, *TWO[1:], scenes=[{**SCENES[0], "setting": ""}, SCENES[1]])
    assert f"panels.0.prose: {models.PROSE[0] - 1} characters; write {models.PROSE[0]} to {models.PROSE[1]}" in why
    assert "scenes.0.setting: empty" in why and "panels.1.prose" not in why
    # An overlong prose goes back too, and the repaired answer's is cut at its last full sentence.
    long = {**pnl("p1", 1), "prose": (PROSE + " " + PROSE)[:models.PROSE_CEILING]}
    assert f"panels.0.prose: {len(long['prose'])} characters" in panels_refused(psnap(), long, *TWO[1:])
    draft = script.PanelsDraft.model_validate_json(panels_answer(long, *TWO[1:]))
    cut = script.build_panels(draft, psnap(), [], [], settle=True).panels[0].prose
    assert len(cut) <= models.PROSE[1] and cut.endswith(".") and long["prose"].startswith(cut)


def test_panel_script_rules():
    snap = psnap()
    doc = build_panels(snap, *TWO)
    [clerk] = doc.extras
    p1, p2, p3, _ = doc.panels
    assert [(p.order, p.shot, p.angle) for p in doc.panels] == [(0, "wide", "eye_level"), (1, "wide", "eye_level"),
                                                                 (0, "wide", "eye_level"), (1, "close_up", "below")]  # fmt: skip
    assert p2.cast_refs == ["lead:7", f"extra:{clerk.id}"] and p2.continues_from == p1.id and p1.scene_id != p3.scene_id
    assert p1.lines[0].text == "오랜만이야." and p1.lines[0].speaker_ref == "lead:7" and p1.sfx[0].text == "쏴아"
    # Page panels, lines and sounds keep the episode's ids by position; a listed extra keeps its own.
    layout = [{"panels": [{"id": str(uuid.uuid4()), "lines": [str(uuid.uuid4())]}, {"id": str(uuid.uuid4()), "lines": []}],
               "sfx": [str(uuid.uuid4())]}]  # fmt: skip
    kept = build_panels(psnap(extras=[clerk.model_dump(mode="json")]), *TWO, extras=(), layout=layout)
    assert [str(p.id) for p in kept.panels[:2]] == [x["id"] for x in layout[0]["panels"]]
    assert str(kept.panels[0].lines[0].id) == layout[0]["panels"][0]["lines"][0] and str(kept.panels[0].sfx[0].id) == layout[0]["sfx"][0]
    assert kept.extras == [clerk]

    # The line limits: 40 characters and 3 lines by default, 41 and a fourth refused; both editable.
    long = pnl("p1", 1, lines=[line("가" * 41)])
    assert "panels.0.lines.0.text: 41 characters; a line holds at most 40" in panels_refused(snap, long, *TWO[1:])
    four = pnl("p1", 1, lines=[line("응.")] * 4)
    assert "panels.0.lines: 4 lines; a panel holds at most 3" in panels_refused(snap, four, *TWO[1:])
    assert build_panels(psnap(max_chars=41, bubbles=4), long, *TWO[1:]) and build_panels(psnap(bubbles=4), four, *TWO[1:])
    assert build_panels(snap, pnl("p1", 1, lines=[line("가" * 39 + "\n가")]), *TWO[1:])  # a break is layout, not a character

    # Speakers are known and in the panel; the pages hold exactly their panel counts.
    assert "'c2' is not in the panel's cast" in panels_refused(snap, pnl("p1", 1, lines=[line("누구?", "c2")]), *TWO[1:])
    assert "'x1' is not in the panel's cast" in panels_refused(snap, pnl("p1", 1, lines=[line("어서 오세요.", "x1")]), *TWO[1:])
    assert "'c9' is not a listed character or extra key (c1, x1; anyone else drawn is declared under extras with a new x key)" in panels_refused(snap, pnl("p1", 1, cast=("c9",), lines=[]), *TWO[1:])
    assert "page 2 has 1 panel; its split asks for 2" in panels_refused(snap, *TWO[:3])
    assert "page 1 has 3 panels; its split asks for 2" in panels_refused(snap, *TWO[:2], pnl("p5", 1), *TWO[2:])
    # The camera's closed values are the answer schema's own enums: another one fails the answer itself.
    for field, value in (("shot", "closeup"), ("angle", "low_angle")):
        with pytest.raises(ValidationError, match=field):
            script.PanelsDraft.model_validate_json(panels_answer(pnl("p1", 1, **{field: value}), *TWO[1:]))
    assert script.PanelsDraft.model_json_schema()["$defs"]["DraftPanel"]["properties"]["angle"]["enum"] == list(get_args(Angle))
    # An answer lists only the scenes its panels are in, so it holds no more scenes than the budget counts.
    spare = [*SCENES, {"key": "s3", "location": None, "lighting_tags": "neon", "time_tags": "night"}]
    assert "scenes.2: 's3' is in no panel" in panels_refused(snap, *TWO, scenes=spare)

    # A sound's size class and its maker: a cast key of its panel becomes their ref, "action" (or null) none.
    loud = pnl("p2", 1, cast=("c1", "x1"), sfx=["쾅", "톡"])
    loud["sfx"] = [{"text": "쾅", "size": "large", "anchor": "x1", "rotation": None}, {"text": "톡", "size": "small", "anchor": None}]
    first = pnl("p1", 1)
    first["sfx"] = [{"text": "쏴아", "anchor": "action"}]
    doc = build_panels(snap, first, loud, *TWO[2:])
    [rain], [bang, tap] = doc.panels[0].sfx, doc.panels[1].sfx
    assert (rain.size, rain.anchor) == ("medium", None)
    assert (bang.size, bang.anchor, tap.size, tap.anchor) == ("large", f"extra:{doc.extras[0].id}", "small", None)
    bad = pnl("p1", 1)
    bad["sfx"] = [{"text": "쾅", "size": "huge", "anchor": "x1"}]
    why = panels_refused(snap, bad, *TWO[1:])
    assert "panels.0.sfx.0.size: 'huge'; one of small, medium, large" in why
    assert "panels.0.sfx.0.anchor: 'x1' is neither 'action' nor in the panel's cast" in why
    edited = doc.model_copy(deep=True)
    edited.panels[0].sfx[0].anchor = "lead:7"  # a lead the panel does not draw, written by hand
    edited.panels[0].cast_refs = []
    edited.panels[0].lines = []
    assert "panels.0.sfx.0.anchor: lead:7 is not in the panel's cast_refs" in script.check_panels(edited, script.frame(snap), EpisodeSettings(), {7})
    with pytest.raises(ValueError, match="at most 3 leads"):
        PanelScript(page_id=uuid.uuid4(), order=0, scene_id=uuid.uuid4(), shot="bust", angle="above",
                    cast_refs=[f"lead:{i}" for i in range(1, 5)])  # fmt: skip

    # Continuation: earlier, the same scene, shot and angle; so no future link and no cycle.
    assert "'p9' is not a panel key" in panels_refused(snap, TWO[0], pnl("p2", 1, cont="p9"), *TWO[2:])
    future = panels_refused(snap, pnl("p1", 1, cont="p2"), *TWO[1:])
    assert "panels.0.continues_from: page 1, panel 2 is not read before this one" in future
    assert "is not read before this one" in panels_refused(snap, pnl("p1", 1, cont="p2"), pnl("p2", 1, cont="p1"), *TWO[2:])
    cross = panels_refused(snap, *TWO[:2], TWO[2], pnl("p4", 2, scene="s2", cont="p2"))  # the same shot, another scene
    assert "panels.3.continues_from: page 1, panel 2 has another scene, shot or angle" in cross
    assert "has another scene, shot or angle" in panels_refused(snap, TWO[0], pnl("p2", 1, shot="bust", cont="p1"), *TWO[2:])

    # An extra is defined once: no second extra of the same name, no new extra over a listed key.
    twice = panels_refused(snap, *TWO, extras=(CLERK, {**CLERK, "key": "x2", "tags": "1girl, apron"}))
    assert "an extra is defined twice" in twice
    listed = psnap(extras=[clerk.model_dump(mode="json")])
    assert "'x1' is already listed" in panels_refused(listed, *TWO, extras=({**CLERK, "tags": "1girl"},))


# A page of four within the craft rules: opens wide, no shot runs three times, panel 1 dominates by
# exactly the margin, the close-up with lines follows a bust.
ONE = SCENES[:1]
GOOD4 = (pnl("p1", 1, emphasis=0.8), pnl("p2", 1, shot="bust"), pnl("p3", 1, shot="close_up"), pnl("p4", 1, shot="bust", angle="above"))


def test_craft_rules_refuse_with_paths_the_repair_can_act_on():
    snap = psnap(counts=(4,))
    ok = lambda *ps: build_panels(snap, *ps, scenes=ONE)
    no = lambda *ps: panels_refused(snap, *ps, scenes=ONE)
    assert ok(*GOOD4)
    # Shot variety: the same shot and angle three panels running in a page; another angle breaks the run.
    why = no(GOOD4[0], *(pnl(f"p{i}", 1, shot="bust") for i in (2, 3, 4)))
    assert "panels.3.shot: shot variety: page 1, panels 2–4 are all bust at eye_level" in why
    assert ok(GOOD4[0], *(pnl(f"p{i}", 1, shot="bust", angle=a) for i, a in ((2, "eye_level"), (3, "eye_level"), (4, "below"))))
    # Opens wide: a scene's first panel in reading order is wide or full_body, on whatever page it opens.
    assert "panels.0.shot: opens wide: page 1, panel 1 opens its scene as bust" in no(pnl("p1", 1, shot="bust", emphasis=0.8), *GOOD4[1:])
    assert "panels.2.shot: opens wide: page 1, panel 3 opens its scene as close_up" in panels_refused(
        snap, *GOOD4[:2], pnl("p3", 1, scene="s2", shot="close_up"), GOOD4[3])
    assert ok(pnl("p1", 1, shot="full_body", emphasis=0.8), *GOOD4[1:])
    # Dominant panel: on a page of 3+, the top emphasis at least 0.3 above the median.
    flat = no(pnl("p1", 1), *GOOD4[1:])
    assert "panels.0.emphasis: dominant panel: page 1's highest emphasis 0.5 (panel 1) is 0 above the median 0.5" in flat
    assert "dominant panel" in no(pnl("p1", 1, emphasis=0.79), *GOOD4[1:])
    assert build_panels(psnap(), *TWO)  # pages of 2: no hierarchy to ask for
    # Close-up run: two close_up panels in a row that both carry lines; one without lines passes.
    why = no(*GOOD4[:2], pnl("p3", 1, shot="close_up"), pnl("p4", 1, shot="close_up", angle="below"))
    assert "panels.3.shot: close-up run: page 1, panels 3 and 4 are both close_up with lines" in why
    assert ok(*GOOD4[:2], pnl("p3", 1, shot="close_up"), pnl("p4", 1, shot="close_up", angle="below", lines=[]))
    # ...a page turn included: page 1's last panel and page 2's first are read one after the other.
    turn = panels_refused(psnap(), pnl("a", 1), pnl("b", 1, shot="close_up"), pnl("c", 2, shot="close_up"), pnl("d", 2, shot="bust"), scenes=ONE)
    assert "panels.2.shot: close-up run: page 2, page 1's last panel and panel 1 are both close_up with lines" in turn


def answers(usage):
    """The usage entries of the panel script's own answers: the lengthening and dialogue passes aside."""
    return [u for u in usage if not {"lengthened", "spoken"} & u.keys()]


class Scripted:
    """An expander answering from a list, recording what each call was sent. A call lengthening
    proses (script.MoreDraft) answers from `more`, else with nothing to append; the dialogue pass
    (script.SpokenDraft) from `spoken`, else with nothing rewritten."""

    def __init__(self, *answers, more=(), spoken=()):
        self.answers, self.more, self.spoken, self.sent = list(answers), list(more), list(spoken), []

    def generate_structured(self, messages, provider, model, schema, context):
        self.sent.append(messages)
        if schema is script.MoreDraft:
            return schema.model_validate_json(self.more.pop(0) if self.more else '{"panels": []}'), {"tokens_out": 1}
        if schema is script.SpokenDraft:
            return schema.model_validate_json(self.spoken.pop(0) if self.spoken else '{"lines": []}'), {"tokens_out": 1}
        return schema.model_validate_json(self.answers.pop(0)), {"tokens_out": 1}


def test_a_craft_refusal_goes_back_once_with_its_rule_then_is_put_right():
    snap = psnap(counts=(4,))
    same = panels_answer(GOOD4[0], *(pnl(f"p{i}", 1, shot="bust") for i in (2, 3, 4)), scenes=ONE)
    fake = Scripted(same, panels_answer(*GOOD4, scenes=ONE))
    doc, usage = script.generate_panels(fake, snap, [], [], "gemini", "m", lambda: None, None)
    assert [p.shot for p in doc.panels] == ["wide", "bust", "close_up", "bust"]
    assert any("panels.3.shot: shot variety" in r for r in usage[0]["refused"])
    assert "panels.3.shot: shot variety" in fake.sent[1][-1]["content"]
    # The repaired answer repeats the slip: the run's third panel takes another angle, nothing else moves.
    doc, usage = script.generate_panels(Scripted(same, same), snap, [], [], "gemini", "m", lambda: None, None)
    assert [(p.shot, p.angle) for p in doc.panels] == [("wide", "eye_level"), ("bust", "eye_level"), ("bust", "eye_level"), ("bust", "above")]
    assert len(answers(usage)) == 2 and "refused" not in usage[1]
    assert [(c.page, c.panel, c.field, c.rule) for c in doc.settled] == [(1, 4, "angle", "shots")]


CUT_SHORT = "A girl sits by the window. " + "rain " * 140  # over PROSE[1], its only sentence end early


@pytest.mark.parametrize("form,panel,scenes,reason", [
    ("missing prose", {k: v for k, v in pnl("p1", 1).items() if k != "prose"}, SCENES, "panels.0.prose: 0 characters"),
    ("prose one under the minimum", {**pnl("p1", 1), "prose": PROSE[:models.PROSE[0] - 1]}, SCENES,
     f"panels.0.prose: {models.PROSE[0] - 1} characters as kept"),
    ("prose the cut keeps short", {**pnl("p1", 1), "prose": CUT_SHORT}, SCENES, "panels.0.prose: 26 characters as kept"),
    ("empty setting", pnl("p1", 1), [{**SCENES[0], "setting": ""}, SCENES[1]], "scenes.0.setting: empty"),
])  # fmt: skip
def test_a_repaired_panel_script_still_needs_every_prose_and_setting_as_it_is_stored(form, panel, scenes, reason):
    # Both answers break the format the same way: the repair is refused too, never stored without them.
    answer = panels_answer(panel, *TWO[1:], scenes=scenes)
    with pytest.raises(script.Rejected, match=reason):
        script.generate_panels(Scripted(answer, answer), psnap(), [], [], "gemini", "m", lambda: None, None)
    # Repaired to exactly the minimum, the answer is stored as written.
    kept = PROSE[:models.PROSE[0]]
    repaired = panels_answer({**pnl("p1", 1), "prose": kept}, *TWO[1:])
    doc, usage = script.generate_panels(Scripted(answer, repaired), psnap(), [], [], "gemini", "m", lambda: None, None)
    assert len(answers(usage)) == 2 and doc.panels[0].prose == kept and all(s.setting for s in doc.scenes)


def test_short_proses_are_lengthened_by_appended_sentences_before_the_answer_is_judged():
    short = PROSE[:200]
    answer = panels_answer({**pnl("p1", 1), "prose": short}, {**TWO[1], "prose": PROSE[:450]}, *TWO[2:])
    more = lambda *xs: json.dumps({"panels": [{"key": k, "sentences": s} for k, s in xs]})
    add = " The rain runs down the tall window behind them in thin silver lines."  # 69 characters
    fake = Scripted(answer, more=[
        more(("p1", add * 2), ("p2", add)),  # p2 reaches PROSE[0]; p1 stays short
        "not json",  # a refused answer spends the pass
        more(("p1", add * 9), ("p9", add)),  # past PROSE[1]: cut at a sentence end; an unknown key is ignored
    ])
    doc, usage = script.generate_panels(fake, psnap(), [], [], "gemini", "m", lambda: None, None)
    assert len(fake.sent) == 1 + script.PROSE_PASSES + 1  # no repair: the lengthened answer passed (then the dialogue pass)
    first = doc.panels[0].prose
    assert first.startswith(short + add) and models.PROSE[0] <= len(first) <= models.PROSE[1] and first.endswith(".")
    assert doc.panels[1].prose == f"{PROSE[:450]}{add}"
    assert [u.get("lengthened") for u in usage[:-1]] == [None, 2, 1, 1] and "refused" in usage[2]
    # Each call is sent only the proses still short, with how far short each is.
    asked = [[json.loads(x)["key"] for x in s[1]["content"].splitlines()] for s in fake.sent[1:-1]]
    assert asked == [["p1", "p2"], ["p1"], ["p1"]]
    assert json.loads(fake.sent[1][1]["content"].splitlines()[0])["too short by"] == models.PROSE[0] - 200
    assert json.loads(fake.sent[1][1]['content'].splitlines()[0])['outfits'] == {'c1': 'white shirt'}
    assert 'Use the listed outfits exactly' in fake.sent[1][0]['content']


DIALOGUE_CASES = json.loads((Path(__file__).parent / "fixtures" / "dialogue_roles.json").read_text(encoding="utf-8"))
def spoken_line(key, text, source="오랜만이야.", meaning=None, rewritten_meaning=None):
    out = {"key": key, "text": text, "source_text": source}
    if meaning is not None:  # obsolete self-certificates must never authorize a changed meaning
        out.update(source_meaning=meaning, rewritten_meaning=meaning if rewritten_meaning is None else rewritten_meaning)
    return out


@pytest.mark.parametrize("case", DIALOGUE_CASES, ids=lambda c: c["id"])
def test_an_inaccurate_equal_certificate_cannot_authorize_a_meaning_change(case):
    """A candidate must not change roles or intent merely because its writer approves it."""
    snap = psnap()
    snap["leads"].append({"id": 8, "name": "준", "tags": "1boy"})
    speaker = None if case["speaker"] is None else "c1" if case["speaker"] == "lead:7" else "c2"
    doc = build_panels(snap, pnl("p1", 1, cast=("c1", "c2"), lines=[
        {"speaker": speaker, "emotion": case.get("emotion", "normal"), "text": case["source"]}]), *TWO[1:])
    before = doc.model_dump(mode="json")
    candidate = spoken_line("L1", case["reversal"], case["source"], case["meaning"])
    fake = Scripted(spoken=[json.dumps({"lines": [candidate]}, ensure_ascii=False)])
    usage = script.speak(fake, doc, snap, "gemini", "m", lambda: None, None)
    assert doc.model_dump(mode="json") == before
    assert usage["rewritten"] == 0 and len(fake.sent) == 1


@pytest.mark.parametrize("case", DIALOGUE_CASES, ids=lambda c: c["id"])
@pytest.mark.parametrize("reversed_roles", [False, True], ids=["preserved", "reversed"])
def test_dialogue_meaning_survives_generation_save_and_reopen(world, case, reversed_roles):
    c = world.c
    ep, _ = ready(world)
    first = pnl("p1", 1, cast=("c1", "x1"), lines=[
        {"speaker": None if case["speaker"] is None else "c1" if case["speaker"] == "lead:7" else "x1",
         "emotion": case.get("emotion", "normal"), "text": case["source"]}])
    first["prose"] = PROSE + " " + case["context"]
    world.gemini_answers.append((200, panels_answer(first, *TWO[1:])))
    candidate = case["reversal"] if reversed_roles else case["expected"]

    world.spoken_answers.append(json.dumps({"lines": [spoken_line("L1", candidate, case["source"])]}, ensure_ascii=False))
    ep = finished(world, ep, run_panels(c, ep))
    assert ep["script"]["panels_status"] == "review"
    doc = ep["script"]["panels"]
    actual = doc["panels"][0]["lines"][0]
    # Only verified reductions may replace the source; broad paraphrases still retain it.
    expected = case["expected"] if not reversed_roles and case.get("accept_expected") else case["source"]
    assert actual["text"] == expected
    assert actual["emotion"] == case.get("emotion", "normal")
    assert actual["speaker_ref"] == (None if case["speaker"] is None else doc["panels"][0]["cast_refs"][
        0 if case["speaker"] == "lead:7" else 1])
    ep = accept_panels(c, ep).json()
    reopened = get(c, ep)
    assert reopened["script"]["panels"] == doc
    assert reopened["pages"][0]["panels"][0]["lines"][0] == actual
    assert len([call for call in world.gemini.calls if spoken(call[1])]) == 1
    primary = scripted(world.gemini.calls)[0][1]["messages"][0]["content"]
    assert primary.startswith(script.KOREAN_DIALOGUE)  # native dialogue is written before image instructions


@pytest.mark.parametrize("source, candidate", [
    pytest.param("나는 아이를 학교 앞까지 데려다줄게.", "나는 아이 학교 앞까지 데려다줄게.", id="nominal_object"),
    pytest.param("내가 너를 학교 앞에서 도와줄게.", "내가 너 학교 앞에서 도와줄게.", id="personal_object"),
])
def test_object_boundaries_survive_generation_save_and_reopen(world, source, candidate):
    c = world.c
    ep, _ = ready(world)
    first = pnl("p1", 1, cast=("c1", "x1"), lines=[line(source)])
    world.gemini_answers.append((200, panels_answer(first, *TWO[1:])))
    world.spoken_answers.append(json.dumps({"lines": [spoken_line("L1", candidate, source)]}, ensure_ascii=False))
    ep = finished(world, ep, run_panels(c, ep))
    assert ep["script"]["panels_status"] == "review"
    doc = ep["script"]["panels"]
    assert doc["panels"][0]["lines"][0]["text"] == source
    usage = ep["script"]["panels_run"]["usage"]["calls"][-1]
    assert usage["rewritten"] == 0 and usage["retained"] == [{"key": "L1", "reason": "surface"}]
    ep = accept_panels(c, ep).json()
    reopened = get(c, ep)
    assert reopened["script"]["panels"] == doc
    assert reopened["pages"][0]["panels"][0]["lines"] == doc["panels"][0]["lines"]
    assert len([call for call in world.gemini.calls if spoken(call[1])]) == 1


def test_a_lost_cause_or_beneficiary_in_the_actual_live_candidate_keeps_the_source():
    snap = psnap()
    snap["leads"].append({"id": 8, "name": "준", "tags": "1boy"})
    source = "나도 내 상자가 무거워서 못 들어 줘."
    doc = build_panels(snap, pnl("p1", 1, lines=[line(source)]), *TWO[1:])
    meaning = {"actor": "lead:7", "recipient": "lead:8", "action": "상자를 들어 주다", "speech_act": "statement",
               "qualifiers": "내 상자가 무거워서 상대의 상자를 더 들 수 없음", "tense": "present", "negated": True, "register_level": "informal"}
    candidate = spoken_line("L1", "상자가 무거워서 못 들어.", source, meaning)
    fake = Scripted(spoken=[json.dumps({"lines": [candidate]}, ensure_ascii=False)])
    result = script.speak(fake, doc, snap, "gemini", "m", lambda: None, None)
    assert doc.panels[0].lines[0].text == source and result["rewritten"] == 0
    assert result["retained"] == [{"key": "L1", "reason": "surface"}]


def test_the_live_narration_candidate_cannot_change_past_tense_to_present():
    snap = psnap()
    case = DIALOGUE_CASES[7]
    doc = build_panels(snap, pnl("p1", 1, lines=[{"speaker": None, "emotion": "narration", "text": case["source"]}]), *TWO[1:])
    # The actual model labelled both readings past, even though its candidate was present tense.
    candidate = spoken_line("L1", "비가 내린다.", case["source"], case["meaning"])
    fake = Scripted(spoken=[json.dumps({"lines": [candidate]}, ensure_ascii=False)])
    result = script.speak(fake, doc, snap, "gemini", "m", lambda: None, None)
    assert doc.panels[0].lines[0].text == case["source"] and result["rewritten"] == 0
    assert result["retained"] == [{"key": "L1", "reason": "surface"}]


@pytest.mark.parametrize("problem", ["duplicate", "wrong_source", "punctuation", "blank", "over_limit"])
def test_untrusted_dialogue_answers_keep_the_original_without_retry(problem):
    snap = psnap()
    doc = build_panels(snap, *TWO)
    before = doc.model_dump(mode="json")
    item = spoken_line("L1", "오랜만.")
    if problem == "wrong_source":
        item["source_text"] = "다른 원문."
    elif problem == "punctuation":
        item["text"] = "오랜만?"
    elif problem == "blank":
        item["text"] = " "
    elif problem == "over_limit":
        item["text"] = "가" * 41 + "."
    fake = Scripted(spoken=[json.dumps({"lines": [item, item] if problem == "duplicate" else [item]})])
    usage = script.speak(fake, doc, snap, "gemini", "m", lambda: None, None)
    assert doc.model_dump(mode="json") == before and usage["rewritten"] == 0
    assert len(fake.sent) == 1


def test_a_dialogue_pass_that_cannot_fit_keeps_the_source_without_extra_calls():
    snap = psnap()
    doc = build_panels(snap, *TWO)
    before = doc.model_dump(mode="json")
    fake = Scripted()
    usage = script.speak(fake, doc, snap, "local", "m", lambda: None, 512)
    assert usage["rewritten"] == 0 and "token budget" in usage["refused"][0]
    assert not fake.sent and doc.model_dump(mode="json") == before


def test_the_lines_are_rewritten_as_spoken_korean_within_the_limits_in_one_more_call():
    # Fifth run, 2026-11-09: the person found the lines translationese. One call instructed in
    # Korean (script.SPOKEN) rewrites them; who speaks, how, the order and the limits stay.
    snap = psnap()
    answer = panels_answer(pnl("p1", 1, lines=[line("나는 네 짐을 들어 줄게.")]), *TWO[1:])
    first = script.generate_panels(Scripted(answer), snap, [], [], "gemini", "m", lambda: None, None)[0]
    before = [(x.speaker_ref, x.emotion, x.text) for p in first.panels for x in p.lines]
    over = "가" * (snap["limits"]["max_chars"] + 1) + "."
    said = json.dumps({"lines": [spoken_line("L1", " 난 네 짐을 들어 줄게. ", before[0][2]),
                                 spoken_line("L2", over, before[1][2]), spoken_line("L9", "없는 키")]}, ensure_ascii=False)
    fake = Scripted(answer, spoken=[said])
    doc, usage = script.generate_panels(fake, snap, [], [], "gemini", "m", lambda: None, None)
    after = [(x.speaker_ref, x.emotion, x.text) for p in doc.panels for x in p.lines]
    assert after[0] == (*before[0][:2], "난 네 짐을 들어 줄게.") and after[1:] == before[1:]  # over the limit or unknown: kept
    assert usage[-1] == {"tokens_out": 1, "spoken": len(before), "rewritten": 1,
                         "retained": [{"key": "L2", "reason": "format"}]}
    system, user = fake.sent[-1]
    assert system["content"] == script.SPOKEN.format(max_chars=snap["limits"]["max_chars"])
    listed = [json.loads(x) for x in user["content"].splitlines() if x.startswith("{") and "key" in json.loads(x)]
    assert [x["key"] for x in listed] == [f"L{i}" for i in range(1, len(before) + 1)] and listed[0]["text"] == before[0][2]
    context = next(json.loads(x) for x in user["content"].splitlines() if x.startswith('{"panel"'))
    assert context["prose"] == first.panels[0].prose and context["action"] == first.panels[0].action_tags
    assert context["composition"] == first.panels[0].composition and listed[0]["speaker"] == before[0][0]
    # A refused answer keeps every line, and the script still comes back.
    refused = Scripted(answer, spoken=["not json"])
    doc, usage = script.generate_panels(refused, snap, [], [], "gemini", "m", lambda: None, None)
    assert [(x.speaker_ref, x.emotion, x.text) for p in doc.panels for x in p.lines] == before and "refused" in usage[-1]


def test_settling_puts_every_refused_craft_rule_right_and_drops_a_broken_continuation():
    snap = psnap(counts=(4, 4))
    answer = panels_answer(pnl("a", 1, shot="bust"), pnl("b", 1, shot="bust", cont="a"), pnl("c", 1, shot="close_up"),
                           pnl("d", 1, shot="close_up"), pnl("e", 2, scene="s2", shot="close_up"), pnl("f", 2, scene="s2", shot="bust"),
                           pnl("g", 2, scene="s2", shot="bust"), pnl("h", 2, scene="s2", shot="bust"))
    draft = script.PanelsDraft.model_validate_json(answer)
    with pytest.raises(ValueError) as refused:
        script.build_panels(draft, snap, [], [])
    assert {"opens wide", "shot variety", "dominant panel", "close-up run"} <= {r.split(": ")[1] for r in refused.value.args[0]}
    good = script.build_panels(draft, snap, [], [], settle=True)
    assert script.craft_errors(good, script.frame(snap)) == []
    assert good.panels[0].shot == "wide" and good.panels[4].shot == "wide"  # each scene opens wide
    assert good.panels[1].continues_from is None  # its source was widened: no longer the same shot
    assert good.panels[3].shot == "bust"  # the second talking close-up widens
    assert good.panels[7].angle != "eye_level"  # the third bust running on page 2 turns its angle
    # Every change is recorded with the script, in reading order, from its first value to its last.
    # Page 2's opener widens, turns bust for the talking close-up across the page turn, then widens
    # again; meanwhile its bust run reached panel 3, which turned too.
    assert [(c.page, c.panel, c.field, c.before, c.after, c.rule) for c in good.settled] == [
        (1, 1, "shot", "bust", "wide", "opens_wide"),
        (1, 1, "emphasis", 0.5, 0.8, "dominant"),
        (1, 2, "continues_from", str(good.panels[0].id), None, "continuation"),
        (1, 4, "shot", "close_up", "bust", "close_ups"),
        (2, 1, "shot", "close_up", "wide", "opens_wide"),
        (2, 1, "emphasis", 0.5, 0.8, "dominant"),
        (2, 3, "angle", "eye_level", "above", "shots"),
        (2, 4, "angle", "eye_level", "above", "shots"),
    ]
    assert [c.panel_id for c in good.settled][:4] == [good.panels[i].id for i in (0, 0, 1, 3)]
    # The person may still change a settled shot: the record stays as written and refuses nothing.
    edited = good.model_copy(deep=True)
    edited.panels[3].shot = "cowboy"
    edited = models.PanelsScript.model_validate(edited.model_dump(mode="json"))
    assert script.check_panels(edited, script.frame(snap), EpisodeSettings(), {7}) == [] and edited.settled == good.settled
    # A script needing no repair records none, settled or not.
    tidy = script.PanelsDraft.model_validate_json(panels_answer(*GOOD4, scenes=ONE))
    assert script.build_panels(tidy, psnap(counts=(4,)), [], [], settle=True).settled == []
    # The prompts teach the rules the checks refuse on.
    assert "never the same shot and angle three panels running" in script.PANEL_INSTRUCTIONS
    assert "4 to 6 by default" in script.PAGE_INSTRUCTIONS and "dominant panel" in script.PAGE_INSTRUCTIONS


def _blank(doc, field):
    """`doc`'s JSON with one later-added field left empty, as a generation can store it."""
    raw = doc.model_dump(mode="json")
    if field == "settled":
        raw["settled"] = []
    elif field == "staging":
        raw["scenes"][0]["staging"] = []
    elif field == "setting":
        raw["scenes"][0]["setting"] = ""
    elif field == "prose":
        raw["panels"][0]["prose"] = ""
    elif field == 'outfits':
        raw['panels'][0].pop('outfits')
    return raw


@pytest.mark.parametrize("field", ["as generated", "settled", "staging", "setting", "prose", "outfits"])  # as generated: no staging
@pytest.mark.parametrize("settled", [False, True], ids=["no change recorded", "changes recorded"])
def test_a_stored_generation_hashes_as_its_document_so_an_edit_keeps_it_as_generated(field, settled):
    # Property: a panel run's stored result and the same document loaded hash alike, whichever
    # later-added field is empty, so the first hand edit keeps the draft labelled as generated.
    snap = psnap(counts=(4, 4))
    if settled:
        answer = panels_answer(pnl("a", 1, shot="bust"), *(pnl(k, 1, shot=s) for k, s in (("b", "bust"), ("c", "wide"), ("d", "bust"))),
                               *(pnl(k, 2, scene="s2", shot=s, emphasis=e) for k, s, e in (("e", "wide", 0.8), ("f", "bust", 0.5), ("g", "wide", 0.5), ("h", "bust", 0.5))))
        doc = script.build_panels(script.PanelsDraft.model_validate_json(answer), snap, [], [], settle=True)
        assert doc.settled
    else:
        doc = build_panels(psnap(), *TWO)
        assert doc.settled == []
    result = _blank(doc, field)
    loaded = models.PanelsScript.model_validate(result)
    st = {"runs": {"r1": {"stage": "panels", "result": result}}, "script": {}}
    assert service.doc_hash(loaded) in service._generated(st, "panels")
    service._keep_replaced(st, "panels", loaded, None)
    assert st["script"]["panels"]["replaced"][0]["source"] == "generated"


def test_craft_report_lists_every_judgeable_row_per_page():
    snap = psnap(counts=(4, 2))
    doc = build_panels(snap, *GOOD4, pnl("p5", 2, scene="s2", lines=[]), pnl("p6", 2, scene="s2", shot="close_up", angle="below"))
    split = script.frame(snap)
    tiers = [[0, 0, 1, 0.5], [0.67, 0.52, 1, 1], [0.34, 0.52, 0.66, 1], [0, 0.52, 0.33, 1]]  # a wide lead over three
    stack = [[0, 0, 1, 0.49], [0, 0.51, 1, 1]]  # two equal frames: no lead
    report = script.craft_report(doc, split, EpisodeSettings(), {str(split.pages[0].id): tiers, str(split.pages[1].id): stack})
    rows = [{r["rule"]: (r["status"], r["value"], r["refuses"]) for r in p["rows"]} for p in report]
    assert [p["page"] for p in report] == [1, 2]
    assert rows[0] == {"panels": ("pass", 4, False), "shots": ("pass", 1, True), "opens_wide": ("pass", ["wide"], True),
                       "dominant": ("pass", 0.3, True), "close_ups": ("pass", 0, True), "sfx": ("pass", 0, True),
                       "lines": ("pass", 1, True), "tiers": ("pass", 0, False), "order": ("pass", 0, False),
                       "dominant_area": ("pass", 0, False)}  # fmt: skip
    # Two panels: the count is a notice, no hierarchy can be judged, the equal frames fail as a notice.
    assert rows[1]["panels"] == ("fail", 2, False) and rows[1]["dominant"] == ("na", None, True)
    assert rows[1]["opens_wide"] == ("pass", ["wide"], True) and rows[1]["dominant_area"] == ("fail", 1.0, False)
    # Talking close-ups across the turn count on the page of the second one.
    turn = doc.model_copy(deep=True)
    turn.panels[2].shot, turn.panels[3].shot, turn.panels[4].shot, turn.panels[4].lines = "cowboy", "close_up", "close_up", turn.panels[5].lines
    turn.panels[5].shot = "bust"
    ups = [{r["rule"]: (r["status"], r["value"]) for r in p["rows"]}["close_ups"] for p in script.craft_report(turn, split, EpisodeSettings(), {})]
    assert ups == [("pass", 0), ("fail", 1)]
    # Without a layout the layout rows are not judgeable; without a script there is no report.
    bare = script.craft_report(doc, split, EpisodeSettings(), {})
    assert {r["rule"]: r["status"] for r in bare[0]["rows"]}["tiers"] == "na"
    assert script.craft_report(None, split, EpisodeSettings(), {}) == []


def test_craft_frames_read_the_answer_in_review_else_an_applied_layout():
    blank, laid, asked = (scaffold(uuid.uuid4(), i, 2) for i in range(3))
    laid.layout_id = "gen-1"
    frames = [[[0.5, 0], [1, 0], [1, 1], [0.5, 1]], [[0, 0], [0.5, 0], [0.5, 1], [0, 1]]]
    lays = {str(asked.id): {"status": "review", "result": {"frames": frames}}, str(blank.id): {"status": "failed", "result": None}}
    out = service.craft_frames([blank, laid, asked], lays)
    assert str(blank.id) not in out and out[str(asked.id)] == [[0.5, 0, 1, 1], [0, 0, 0.5, 1]]
    assert len(out[str(laid.id)]) == 2


def test_a_null_speaker_is_narration_and_no_lead_means_no_character_keys():
    # A speaker written as the string null, none or empty is narration, as JSON null is.
    # Whatever emotion it was given: as speech it would be a tail-less balloon that stops a run.
    for spoken in ("null", "None", " "):
        doc = build_panels(psnap(), pnl("p1", 1, lines=[line("비가 그치지 않는다.", spoken)]), *TWO[1:])
        assert (doc.panels[0].lines[0].speaker_ref, doc.panels[0].lines[0].emotion) == (None, "narration")

    # With no lead listed the prompt never names a character key; with one it does.
    none, one = psnap(), psnap()
    none["leads"] = []
    (sys0, user0), (sys1, user1) = (script.panel_messages(x) for x in (none, one))
    assert sys0["content"] != sys1["content"]
    assert "no characters are listed, so every person drawn is an extra with an x key" in sys0["content"]
    assert "staging: the keys of the extras of the scene's panels" in sys0["content"]
    assert "c1" not in sys0["content"] and "c1" not in user0["content"] and "Characters: none listed" in user0["content"]
    assert "the listed character keys only (never a c key the list does not hold)" in sys1["content"] and "c1: 수아 (1girl)" in user1["content"]
    assert sys1["content"] == script.PANEL_INSTRUCTIONS and script.STAGING_RULE in sys0["content"]


def test_panel_budget_is_checked_before_anything_is_sent():
    small = psnap(counts=(3, 3, 3, 3))
    spent = script.budget(small, "local", 32768)
    assert spent["panels"] == 12 and spent["prompt"] + spent["output"] <= 32768
    with pytest.raises(ValueError, match='lower the pages'):
        script.budget(psnap(counts=(4, 5, 4, 5)), 'local', 32768)
    assert script.budget(small, "gemini", 32768)["output_limit"] == 65536
    ds = script.budget(small, "deepseek", 32768)  # DeepSeek's own limits, not the local num_ctx
    assert (ds["context"], ds["output_limit"]) == (1_000_000, 393_216)
    full = psnap(counts=(8,) * 16)
    for provider in ("local", "gemini"):  # 16 × 8 is a schema ceiling, not something either writes at once
        with pytest.raises(ValueError, match="lower the pages' panel counts or the line limits"):
            script.budget(full, provider, 32768)
    assert script.budget(full, "deepseek", 32768)["output"] > 65536  # holds what Gemini's answer cannot
    with pytest.raises(ValueError, match="or write with Gemini or DeepSeek"):
        script.budget(psnap(counts=(8,) * 5), "local", 32768)
    with pytest.raises(ValueError, match='lower the pages'):
        script.budget(psnap(counts=(8,) * 5), 'gemini', 32768)  # Full wardrobes count against the existing output limit.
    assert script.budget(psnap(counts=(3, 3, 3, 3), max_chars=20, bubbles=1), "local", 32768)["output"] < spent["output"]

    # The answer counted bounds the largest valid one: every field at its bound, keys of 12
    # characters, a scene per panel, every free extra, 8 lines a panel with 10 CRLF breaks, indented.
    snap = psnap(counts=(2, 2), bubbles=8)
    def k(head, i):
        return head + str(i).rjust(11, "0")

    extras = [{"key": k("x", i), "name": "가" * 63 + chr(0xAC00 + i), "tags": "x" * 300} for i in range(1, 13)]
    scenes = [{"key": k("s", i), "location": None, "lighting_tags": "x" * 200, "time_tags": "x" * 200,
               "setting": "x" * models.SETTING} for i in range(1, 5)]
    panels = [{"key": k("p", i), "page": 1 + i // 2, "scene": k("s", i + 1), "cast": ["c1", *(k("x", 3 * i + j) for j in (1, 2, 3))],
               "outfits": {key: 'x' * 194 + ' shirt' for key in ['c1', *(k('x', 3 * i + j) for j in (1, 2, 3))]},
               "shot": "full_body", "angle": "eye_level", "action_tags": "x" * 200, "composition": "x" * 200,
               "visual_tags": "x" * 300, "prose": "x" * models.PROSE_CEILING, "emphasis": 0.12345678901234567, "continues_from": None,
               "lines": [{"speaker": k("x", 3 * i + 1), "emotion": "narration", "text": ("가" * 4 + "\r\n") * 10}] * 8,
               "sfx": [{"text": "가" * 12, "size": "medium", "anchor": k("x", 3 * i + 1), "rotation": -44.12345678901234}] * 2}
              for i in range(4)]  # fmt: skip
    largest = json.dumps({"scenes": scenes, "extras": extras, "panels": panels}, indent=2, ensure_ascii=False)
    assert script.build_panels(script.PanelsDraft.model_validate_json(largest), snap, [], [], settle=True)  # it is valid
    assert script.tokens(largest) <= script.budget(snap, "gemini", 0)["output"]
    with pytest.raises(ValidationError):  # a longer key is not an answer the budget has to hold
        script.PanelsDraft.model_validate_json(largest.replace(k("p", 0), k("p", 0) + "0"))
    # Nor is Korean where English is asked: it costs a token a character, not a third of one.
    for field in ('"action_tags": "x', '"time_tags": "x', '"tags": "x', f'"key": "{k("s", 1)[:-1]}'):
        korean = largest.replace(field, field[:-1] + "가", 1)
        assert korean != largest
        with pytest.raises(ValidationError, match="English only"):
            script.PanelsDraft.model_validate_json(korean)

    # The prompt counted is the repair call's: a repair sends at most 8 reasons of 240 characters.
    sent = script.repair([f"panels.{i}.lines.0.text: " + "가" * 300 for i in range(20)])
    reasons = [x for x in sent.splitlines() if x.startswith("- ")]
    assert len(reasons) == 9 and reasons[-1] == "- and more of the same kind"
    assert all(len(x) <= 2 + script.REPAIR_CHARS for x in reasons)
    first = sum(script.tokens(m["content"]) + 8 for m in script.panel_messages(small))
    assert spent["prompt"] >= first + script.tokens(sent) + 8
    with pytest.raises(ValueError):  # a context that holds the first call but not the repair
        script.budget(small, "local", spent["prompt"] + spent["output"] - 1)


def ready(w, pages=2, counts=(2, 2)):
    """An episode with accepted beats (one lead in each) and an accepted split of `counts` panels."""
    c = w.c
    lead = character(c, "수아", "1girl, short hair")
    ep = new_episode(c, page_count=pages)
    ep = accept_beats(w, ep, {"beats": [{"summary": f"비트 {i}", "cast_refs": [lead]} for i in range(1, 6)]})
    ids = [b["id"] for b in ep["script"]["beats"]["beats"]]
    split = {"pages": [{"id": p["id"], "index": i, "side": p["side"], "beat_ids": ids if i == 0 else [ids[-1]],
                        "continued_beat_ids": [] if i == 0 else [ids[-1]], "summary": f"{i + 1}쪽", "target_panel_count": n}
                       for i, (p, n) in enumerate(zip(ep["pages"], counts, strict=True))]}  # fmt: skip
    ep = c.put(f"/comics/{ep['id']}/page-split", json={"expected_revision": ep["revision"], "split": split}).json()
    assert ep["script"]["split_errors"] == [], ep["script"]["split_errors"]
    return accept_split(c, ep).json(), lead


def test_an_episode_without_a_character_cannot_be_scripted(world):
    c = world.c
    ep = new_episode(c)
    r = run_beats(c, ep, lead_ids=[])
    assert r.status_code == 422 and r.json()["detail"] == script.NO_LEAD
    pre = c.post(f"/comics/{ep['id']}/run-to-end/preflight", json={"input": {"situation": SITUATION, "lead_ids": []}}).json()
    assert script.NO_LEAD in pre["blocking"]
    pre = c.post(f"/comics/{ep['id']}/run-to-end/preflight", json={"input": {"situation": SITUATION, "lead_ids": [a_lead(c)]}}).json()
    assert script.NO_LEAD not in pre["blocking"]
    # Beats written by hand with nobody in them are refused at accept, with the same message.
    blank = {"beats": [{"summary": f"비트 {i}"} for i in range(1, 6)]}
    ep = c.put(f"/comics/{ep['id']}/beats", json={"expected_revision": ep["revision"], "beats": blank}).json()
    r = c.post(f"/comics/{ep['id']}/stages/beats/accept", json={"expected_revision": ep["revision"], "input_hash": ep["script"]["beats_hash"]})
    assert r.status_code == 422 and r.json()["detail"] == script.NO_LEAD
    pre = c.post(f"/comics/{ep['id']}/run-to-end/preflight", json={}).json()
    assert script.NO_LEAD in pre["blocking"]
    assert world.gemini.calls == []
    # The frontend shows this exact text in both forms.
    assert script.NO_LEAD in (Path(__file__).parents[2] / "frontend/src/comic/doc.ts").read_text(encoding="utf-8")


def test_stored_episode_with_cast_less_beats_cannot_reach_the_panel_script(world, monkeypatch):
    """Episode ba5cd2a7 as stored: lead_ids [], 8 beats with empty casts, both accepted before
    leads were required, and a split of 3, 4, … panels. Gemini was asked for its panel script and
    invented c1/c2; now nothing past the beats runs from it."""
    c = world.c
    ep = new_episode(c, page_count=4)
    with monkeypatch.context() as m:  # the code that accepted it then
        m.setattr(service, "leadless", lambda sc: False)
        ep = accept_beats(world, ep, {"beats": [{"summary": f"비트 {i}", "scene_hint": "밤, 골목"} for i in range(1, 9)]})
        ids = [b["id"] for b in ep["script"]["beats"]["beats"]]
        split = {"pages": [{"id": p["id"], "index": i, "side": p["side"], "beat_ids": ids[2 * i:2 * i + 2], "summary": f"{i + 1}쪽",
                            "target_panel_count": n} for i, (p, n) in enumerate(zip(ep["pages"], (3, 4, 3, 4), strict=True))]}  # fmt: skip
        ep = c.put(f"/comics/{ep['id']}/page-split", json={"expected_revision": ep["revision"], "split": split}).json()
        ep = accept_split(c, ep).json()
    s = ep["script"]
    assert (s["beats_status"], s["split_status"]) == ("accepted", "accepted") and all(not b["cast_refs"] for b in s["beats"]["beats"])
    r = run_panels(c, ep)
    assert r.status_code == 422 and r.json()["detail"] == script.NO_LEAD
    assert run_pages(c, ep).json()["detail"] == script.NO_LEAD
    assert script.NO_LEAD in c.post(f"/comics/{ep['id']}/run-to-end/preflight", json={}).json()["blocking"]
    # Nor does a panel script written by hand: it saves as a draft but is not accepted.
    scene = str(uuid.uuid4())
    doc = {"scenes": [{"id": scene}], "panels": [
        {"id": q["id"], "page_id": p["id"], "order": q["order"], "scene_id": scene, "shot": ("wide", "bust", "cowboy", "bust")[q["order"]],
         "angle": "eye_level", "emphasis": 0.9 if q["order"] == 0 else 0.5}
        for p in ep["pages"] for q in p["panels"]]}  # fmt: skip
    ep = put_panels(c, ep, doc).json()
    assert ep["script"]["panels_status"] == "review" and ep["script"]["panels_errors"] == []
    r = accept_panels(c, ep)
    assert r.status_code == 422 and r.json()["detail"] == script.NO_LEAD
    assert get(c, ep)["script"]["panels_status"] == "review"
    # A split still in review is not accepted from cast-less beats either.
    ep = get(c, ep)
    split["pages"][0]["summary"] = "다시 쓴 1쪽"
    ep = c.put(f"/comics/{ep['id']}/page-split", json={"expected_revision": ep["revision"], "split": split}).json()
    assert ep["script"]["split_status"] == "review"
    r = accept_split(c, ep)
    assert r.status_code == 422 and r.json()["detail"] == script.NO_LEAD
    assert world.gemini.calls == []


def run_panels(c, ep, **inp):
    body = {"expected_revision": ep["revision"], "request_id": str(uuid.uuid4()), "stage": "panels", "input": inp}
    return c.post(f"/comics/{ep['id']}/runs", json=body)


def accept_panels(c, ep):
    body = {"expected_revision": ep["revision"], "input_hash": ep["script"]["panels_hash"]}
    return c.post(f"/comics/{ep['id']}/stages/panels/accept", json=body)


def put_panels(c, ep, doc):
    return c.put(f"/comics/{ep['id']}/panel-script", json={"expected_revision": ep["revision"], "panels": doc})


def test_panel_script_generated_accepted_and_written_into_the_pages(world):
    c = world.c
    assert run_panels(c, new_episode(c, page_count=2)).status_code == 422  # no accepted split yet
    ep, lead = ready(world)
    frames = [q["id"] for p in ep["pages"] for q in sorted(p["panels"], key=lambda q: q["order"])]
    world.gemini_answers.append((200, panels_answer()))
    ep = finished(world, ep, run_panels(c, ep))
    s = ep["script"]
    assert s["panels_status"] == "review" and s["panels_errors"] == [] and s["panels_plan"] == [1, 2]
    # The craft report rides on the script: every row per page, no layout yet on scaffold pages.
    rows = {r["rule"]: r["status"] for r in s["craft"][0]["rows"]}
    assert list(rows) == ["panels", "shots", "opens_wide", "dominant", "close_ups", "sfx", "lines", "tiers", "order", "dominant_area"]
    assert (rows["panels"], rows["dominant"], rows["opens_wide"], rows["tiers"]) == ("fail", "na", "pass", "na")
    doc = s["panels"]
    assert [p["id"] for p in doc["panels"]] == frames  # each script panel is the frame it is written into
    assert doc["panels"][0]["lines"][0]["text"] == "오랜만이야." and doc["panels"][0]["sfx"][0]["text"] == "쏴아"
    run = s["panels_run"]
    assert run["budget"]["panels"] == 4 and run["usage"]["budget"] == run["budget"]
    [(_, body)] = scripted(world.gemini.calls)  # one call for the whole episode, nothing translated
    sent = body["messages"][1]["content"]
    assert "Page 1 (left, ends before a page turn): 2 panels. Beats b1, b2, b3, b4, b5. 1쪽" in sent
    assert "c1: 수아 (1girl, short hair)" in sent and "at most 40 characters a line, 3 lines a panel" in sent

    ep = accept_panels(c, ep).json()
    assert ep["script"]["panels_status"] == "accepted"
    [clerk] = ep["script"]["panels"]["extras"]
    first, second = sorted(ep["pages"][0]["panels"], key=lambda q: q["order"])
    assert first["prompt"] == "sitting, holding cup, smile, character on the right, cafe, window, rain"
    # The prose rides into the page's panel and the setting stays on the scene, both kept by the
    # stage state for the phase 19.5 base (service.TEXT_HELD), which never sees them.
    assert first["prose"] == PROSE and ep["scenes"][0]["setting"] == SCENES[0]["setting"]
    assert first['outfits'] == {f'lead:{lead}': 'white shirt'}
    assert second['outfits'] == {f'lead:{lead}': 'white shirt', f"extra:{clerk['id']}": 'white shirt'}
    row = world.c.app.state.store.get(Episode, ep["id"])
    assert '"prose"' not in row.pages_json and '"setting"' not in row.script_json and PROSE in row.stage_state_json
    assert '"outfits"' not in row.pages_json and '"outfits"' not in row.script_json
    assert (first["shot"], first["angle"], first["leads"]) == ("wide", "eye_level", [lead])
    assert second["extras"] == [clerk["id"]] and first["lines"][0]["text"] == "오랜만이야."
    page = ep["pages"][0]
    assert {b["line_id"] for b in page["bubbles"]} == {q["lines"][0]["id"] for q in (first, second)}
    assert [x["text"] for x in page["sfx"]] == ["쏴아"] and page["sfx"][0]["rotation"] == 10
    # Placed in its panel at its size class (bubbles.place_sounds), not stamped at a fixed spot.
    sound, frame = Sfx.model_validate(page["sfx"][0]), Panel.model_validate(first)
    assert (sound.size, sound.anchor, sound.rotation_hint) == ("medium", None, 10)
    assert sound.font_px == lettering.sfx_px(frame, "medium", "쏴아", sound.font_id)
    assert bubbles.home(Page.model_validate(page), sound).id == frame.id
    assert ep["pages"][1]["panels"][0]["lines"] == [] and len(ep["pages"][1]["bubbles"]) == 1
    assert len(ep["scenes"]) == 2 and first["scene_id"] == ep["scenes"][0]["id"]
    assert ep["scenes"][0]["time_tags"] == "rain, afternoon"

    # The script makes a concrete request for the existing render: shot, angle, lead, extra, scene.
    r = c.post(f"/comics/{ep['id']}/preview", json={"page": page})
    prompt = r.json()["resolved"][second["id"]]["prompt"]
    for tag in ("wide shot", "1girl, short hair", "1boy, apron", "window light", "afternoon"):
        assert tag in prompt, prompt
    # Historical links survive script acceptance; the shared page workflow does not consume i2i links.
    assert second["continues_from"] == first["id"]
    assert r.json()["resolved"][second["id"]]["source_error"] is None
    assert r.json()["resolved"][second["id"]]['hybrid'] is not None
    from test_comic_colour import accepted_import, imported
    for p in (first, second):
        ep = imported(c, ep, p['id'], (100, 150, 200))
        ep = accepted_import(c, ep, p['id'], status='review')
    stage = ep["panels"][second["id"]]
    assert stage["status"] == "review"

    # A dialogue or sound edit alone leaves the render current; a camera edit makes it stale.
    doc = ep["script"]["panels"]
    doc["panels"][1]["lines"][0]["text"] = "고친 대사야."
    doc["panels"][0]["sfx"][0]["text"] = "쏴아아"
    ep = put_panels(c, ep, doc).json()
    assert ep["script"]["panels_status"] == "review" and ep["script"]["panels_edited"]
    ep = accept_panels(c, ep).json()
    assert ep["panels"][second["id"]]["status"] == "review"
    assert ep["pages"][0]["sfx"][0]["text"] == "쏴아아" and ep["pages"][0]["sfx"][0]["id"] == page["sfx"][0]["id"]
    # A sound the user moved keeps its box when the script is accepted again.
    ep["pages"][0]["sfx"][0] |= {"x": 0.11, "y": 0.12, "font_px": 90, "rotation": 3, "position_locked": True}
    ep = save(c, ep).json()
    doc["panels"][0]["sfx"][0]["text"] = "쏴"
    ep = accept_panels(c, put_panels(c, ep, doc).json()).json()
    kept = ep["pages"][0]["sfx"][0]
    assert (kept["text"], kept["x"], kept["y"], kept["font_px"], kept["rotation"]) == ("쏴", 0.11, 0.12, 90, 3)
    doc["panels"][1]["angle"] = "above"
    doc["panels"][1]["continues_from"] = None
    ep = accept_panels(c, put_panels(c, ep, doc).json()).json()
    assert ep["panels"][second["id"]]["status"] == "stale"
    # A split edit sends the accepted script back to review.
    split = ep["script"]["split"]
    split["pages"][1]["summary"] = "고친 2쪽"
    ep = c.put(f"/comics/{ep['id']}/page-split", json={"expected_revision": ep["revision"], "split": split}).json()
    assert ep["script"]["panels_status"] == "review"


def test_hand_edits_are_checked_whole(world):
    c = world.c
    ep, _ = ready(world)
    world.gemini_answers.append((200, panels_answer()))
    ep = finished(world, ep, run_panels(c, ep))
    doc = ep["script"]["panels"]

    def refused(change):
        bad = json.loads(json.dumps(doc))
        change(bad)
        r = put_panels(c, ep, bad)
        assert r.status_code == 422, r.text
        return r.json()["detail"][0]

    assert refused(lambda d: d["panels"][3].update(continues_from=d["panels"][1]["id"]))["loc"] == ["panels", 3, "continues_from"]
    opens = refused(lambda d: d["panels"][2].update(shot="bust"))  # a craft rule, named in the refusal
    assert opens["loc"] == ["panels", 2, "shot"] and opens["msg"].startswith("opens wide: page 2, panel 1 opens its scene as bust")
    assert refused(lambda d: d["panels"][0]["lines"][0].update(speaker_ref="lead:999"))["loc"] == ["panels", 0, "lines", 0, "speaker_ref"]
    assert refused(lambda d: d["panels"][0]["lines"][0].update(text="가" * 41))["msg"] == "41 characters; a line holds at most 40"
    assert "an extra is defined twice" in refused(lambda d: d["extras"].append({**d["extras"][0], "id": str(uuid.uuid4())}))["msg"]
    padded = doc["panels"][0]["cast_refs"][0].replace("lead:", "lead:0")  # the same sheet spelled twice
    assert refused(lambda d: d["panels"][0]["cast_refs"].append(padded))["loc"] == ["panels", 0, "cast_refs", 1]
    assert get(c, ep)["script"]["panels"] == doc  # nothing refused was stored

    # Tighter limits make the stored script unacceptable until it is regenerated within them.
    ep = c.patch(f"/comics/{ep['id']}", json={"expected_revision": ep["revision"], "pages": ep["pages"],
                                              "settings": {"max_chars": 5, "bubbles_per_panel": 3}}).json()  # fmt: skip
    assert ep["script"]["panels_errors"] == [f"panels.{i}.lines.0.text: 6 characters; a line holds at most 5" for i in (0, 1, 3)]
    assert accept_panels(c, ep).status_code == 422
    short = [dict(p, lines=[line("응.")] if p["lines"] else []) for p in TWO]
    world.gemini_answers += [(200, panels_answer()), (200, panels_answer(*short))]
    ep = finished(world, ep, run_panels(c, ep))
    assert "at most 5 characters a line" in scripted(world.gemini.calls)[-1][1]["messages"][1]["content"]
    assert "a line holds at most 5" in scripted(world.gemini.calls)[-1][1]["messages"][-1]["content"]  # the repair names the limit
    assert "5자 이내" in world.gemini.calls[-1][1]["messages"][0]["content"]  # and the dialogue pass keeps it
    assert ep["script"]["panels_errors"] == [] and ep["script"]["panels"]["panels"][0]["lines"][0]["text"] == "응."


def test_a_page_whose_frames_no_longer_read_as_the_script_is_not_written(world):
    c = world.c
    ep, _ = ready(world)
    world.gemini_answers.append((200, panels_answer()))
    ep = finished(world, ep, run_panels(c, ep))
    assert ep["script"]["panels_errors"] == []
    original = ep["pages"]

    def swap(panels):
        panels[0]["order"], panels[1]["order"] = panels[1]["order"], panels[0]["order"]

    def third(panels):
        # In the top margin: frames may not overlap (phase 10).
        panels.append({**panels[1], "id": str(uuid.uuid4()), "order": 2, "lines": [], "polygon": [[0.1, 0.0], [0.4, 0.0], [0.4, 0.04], [0.1, 0.04]]})

    for change in (swap, third):
        pages = json.loads(json.dumps(original))
        change(pages[0]["panels"])
        ep = c.patch(f"/comics/{ep['id']}", json={"expected_revision": ep["revision"], "pages": pages}).json()
        [why] = ep["script"]["panels_errors"]
        assert why.startswith("panels: page 1 has") and "do not read as its 2 script panels" in why, why
        assert accept_panels(c, ep).status_code == 422
        assert get(c, ep)["script"]["panels_status"] == "review"  # nothing written
    ep = c.patch(f"/comics/{ep['id']}", json={"expected_revision": ep["revision"], "pages": original}).json()
    assert ep["script"]["panels_errors"] == [] and accept_panels(c, ep).status_code == 200


def test_two_invalid_panel_answers_keep_the_accepted_script(world):
    c = world.c
    ep, _ = ready(world)
    world.gemini_answers.append((200, panels_answer()))
    ep = accept_panels(c, finished(world, ep, run_panels(c, ep))).json()
    accepted = ep["script"]["panels"]
    world.gemini_answers += [(200, panels_answer(*TWO[:3]))] * 2
    ep = finished(world, ep, run_panels(c, ep))
    run = ep["script"]["panels_run"]
    assert run["status"] == "failed" and "gave no valid panel script after one repair" in run["error"]
    assert ep["script"]["panels"] == accepted and ep["script"]["panels_status"] == "accepted"
    assert ep["script"]["panels"]["panels"][0]["lines"][0]["text"] == "오랜만이야."


@pytest.mark.parametrize("source, rewrite, stored", [
    ("오랜만이야.", "가\n" * 11 + "나.", "오랜만이야."),  # within max_chars, over MAX_BREAKS
    ("오랜만이야.", "가\x07나.", "오랜만이야."),  # a control character
    ("나는 도와줄게.\n너는 좀 쉬어.", "난 도와줄게.\r\n넌 좀 쉬어.", "난 도와줄게.\n넌 좀 쉬어."),
], ids=["over_max_breaks", "control_character", "valid_crlf"])
def test_a_dialogue_rewrite_is_stored_only_as_a_valid_line_and_the_episode_reopens(world, source, rewrite, stored):
    # Review round 1: the dialogue pass assigned its rewrite past Line's validators, so a rewrite
    # within max_chars but over MAX_BREAKS was stored and every later read of the episode failed.
    c = world.c
    ep, _ = ready(world)
    world.gemini_answers.append((200, panels_answer(pnl("p1", 1, lines=[line(source)]), *TWO[1:])))
    world.spoken_answers.append(json.dumps({"lines": [spoken_line("L1", rewrite, source)]}, ensure_ascii=False))
    ep = finished(world, ep, run_panels(c, ep))
    assert ep["script"]["panels_status"] == "review" and ep["script"]["panels"]["panels"][0]["lines"][0]["text"] == stored
    reopened = c.get(f"/comics/{ep['id']}")  # read back from the store
    assert reopened.status_code == 200 and reopened.json()["script"]["panels"]["panels"][0]["lines"][0]["text"] == stored
    assert accept_panels(c, reopened.json()).status_code == 200


def test_an_oversized_panel_request_fails_before_the_model_is_called(world):
    c = world.c
    ep, _ = ready(world, pages=12, counts=(8,) * 12)
    r = run_panels(c, ep, provider="local")
    assert r.status_code == 422 and "96 panels needs up to" in r.text and "or write with Gemini" in r.text
    assert [p for p, _ in world.ollama.calls if p == "/api/chat"] == [] and world.gemini.calls == []
    assert ep["script"]["panels_run"] is None and get(c, ep)["revision"] == ep["revision"]


def test_a_local_panel_call_asks_for_the_configured_context(world):
    c = world.c
    ep, _ = ready(world)
    world.local_answers.append((200, panels_answer()))
    ep = finished(world, ep, run_panels(c, ep, provider="local"))
    assert ep["script"]["panels_status"] == "review"
    chat = next(b for p, b in world.ollama.calls if p == "/api/chat")
    assert chat["options"] == {"num_ctx": 32768} and chat["keep_alive"] == 0
    assert world.gemini.calls == []
