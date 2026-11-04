"""Phase 11: a page's layout as a typed Choice asked of hosted Jev, through a stubbed TypeSafe
transport (recorded synthetic response shapes, no network): the one question builder, the
stored answer and its provenance, each failure, stale answers and the accept gate."""

import json
import threading
import time
import uuid

import httpx2
import pytest
from conftest import wait_for
from fastapi.testclient import TestClient
from test_comic import get, new_episode, save
from test_comic_layouts import SIDE, STACK, THREE, scripted, small_library

from studio.api.app import create_app
from studio.comic import choice, service
from studio.comic import layouts as L
from studio.engine.registry import ModelRegistry
from studio.jobs.store import Episode, Job
from studio.pipelines.base import registry
from studio.recipes.comic import ComicLayout

KEY = "ts-test-secret-4242"


def reply(choice_="L01", probabilities=None, confidence=0.7, model="jev-2026-09-01"):
    probabilities = probabilities if probabilities is not None else {choice_: confidence, "NONE": 1 - confidence}
    return 200, {"model": model, "usage": {"input_tokens": 900, "output_tokens": 3},
                 "answers": {"layout": {"type": "choice", "choice": choice_, "confidence": confidence, "probabilities": probabilities}}}  # fmt: skip


class Jev:
    """The TypeSafe API: answers `replies` in turn ((status, json) or an exception to raise) and
    records each request."""

    def __init__(self):
        self.replies, self.calls = [], []
        self.gate = threading.Event()  # cleared: each call after the first `free` waits for it, as a slow answer would
        self.gate.set()
        self.free = 0
        self.transport = httpx2.MockTransport(self.handle)

    def handle(self, request):
        self.calls.append({"path": request.url.path, "auth": request.headers.get("authorization"), "body": json.loads(request.content)})
        if len(self.calls) > self.free:
            self.gate.wait(10)
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        status, body = r
        headers = {"retry-after-ms": "0"}  # a retried 429 waits no time here
        return httpx2.Response(status, content=body if isinstance(body, bytes) else json.dumps(body).encode(), headers=headers)


@pytest.fixture
def jev():
    return Jev()


@pytest.fixture
def lib(tmp_path, monkeypatch):
    lib = small_library(tmp_path, SIDE, STACK, THREE)
    monkeypatch.setattr(L, "library", lambda: lib)
    return lib


@pytest.fixture
def client(settings, jev, lib, monkeypatch):
    monkeypatch.setenv(choice.KEY, KEY)
    app = create_app(settings, registry(ComicLayout(jev.transport)), ModelRegistry({}))
    with TestClient(app, base_url="http://127.0.0.1") as c:
        yield c


def ask(client, ep, page_ids=None):
    body = {"expected_revision": ep["revision"], "request_id": str(uuid.uuid4()), "stage": "layout",
            "page_ids": page_ids or [ep["pages"][0]["id"]]}  # fmt: skip
    return client.post(f"/comics/{ep['id']}/runs", json=body)


def asked(client, ep, page_ids=None):
    r = ask(client, ep, page_ids)
    assert r.status_code == 202, r.text
    wait_for(client, r.json()["job_id"], "done", "failed", "cancelled")
    return get(client, ep)


def two_panels(client):
    return scripted(client, new_episode(client, page_count=1), ["wide", "wide"], [1, 0])


def apply(ep, result):
    """What the editor's applyLayout does to the frames, enough for the server's checks."""
    page = ep["pages"][0]
    page["layout_id"] = result["layout_id"]
    panels = sorted(page["panels"], key=lambda p: p["order"])
    for p, polygon in zip(panels, result["frames"]):
        p["polygon"] = polygon
    return ep


def accept(client, ep, stage):
    body = {"expected_revision": ep["revision"], "layouts": [{"page_id": ep["pages"][0]["id"], "question_hash": stage["result"]["question_hash"]}]}
    return client.post(f"/comics/{ep['id']}/stages/layout/accept", json=body)


def test_one_builder_gives_the_same_question_and_jev_is_sent_exactly_it(client, jev, lib, settings):
    ep = two_panels(client)
    stored = service.pages(client.app.state.store.get(Episode, ep["id"]))
    a = service.layout_questions(client.app.state.store.get(Episode, ep["id"]), [ep["pages"][0]["id"]], lib)
    b = service.layout_questions(client.app.state.store.get(Episode, ep["id"]), [ep["pages"][0]["id"]], lib)
    [q] = a.values()
    assert a == b and json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)
    assert list(q["criteria"]) == ["L01", "L02", "NONE"] and q["mapping"]["NONE"].startswith("gen-")
    assert q["mapping"]["L01"] == L.shortlist(lib, L.intent(stored[0], service.script(client.app.state.store.get(Episode, ep["id"]))))[0][0]["layout_id"]
    assert q["level"] == 0 and q["tokens"] <= choice.BUDGET
    jev.replies.append(reply("L02"))
    ep = asked(client, ep)
    [call] = jev.calls
    state, questions = choice.body(q)
    assert call["path"] == "/v1/systemone" and call["body"] == {"model": "jev-latest", "state": state, "questions": questions}
    assert call["auth"] == f"Bearer {KEY}"
    stage = ep["layouts"][ep["pages"][0]["id"]]
    res = stage["result"]
    assert stage["status"] == "review" and stage["source"] is None and stage["error"] is None
    assert (res["choice"], res["layout_id"], res["question_hash"]) == ("L02", q["mapping"]["L02"], q["hash"])
    assert (res["model_requested"], res["model"], res["provider"]) == ("jev-latest", "jev-2026-09-01", "jev")
    assert res["confidence"] == 0.7 and res["tokens"] == {"input": 900, "output": 3} and res["seconds"] >= 0


def test_the_question_names_each_panel_of_people_and_a_layout_too_narrow_for_them(lib):
    # The chooser read frames as coordinates and descriptions only, and picked a 0.4 column for a
    # two-person wide shot: the question now says what width each such panel needs.
    want = {"count": 2, "shots": ["wide", None], "lines": [0, 0], "emphasis": [0.5, 0.5], "people": [2, 0]}
    intent = {"side": "left", "turn_hook": None, "emphasis_hint": None,
              "panels": [{"panel": i + 1, "shot": s, "angle": None, "action": "", "line_lengths": [], "emphasis": 0.5, "people": n}
                         for i, (s, n) in enumerate([("wide", 2), (None, 0)])]}  # fmt: skip
    found, _ = L.shortlist(lib, want)
    q = choice.question(intent, found, L.fallback(want), "h")
    assert q["instructions"].startswith(choice.INSTRUCTIONS)
    assert q["instructions"].endswith("need a frame at least this wide to tall: panel 1, 2 people, 0.90.")
    assert q["state"]["page_intent"]["panels"][0]["people"] == 2
    stack, side = found  # the stacked wide frames first, the two columns after
    assert stack["parts"]["people"] == 0.0 and side["parts"]["people"] == 1.0
    assert q["criteria"]["L01"] == stack["template"]["description"]
    assert q["criteria"]["L02"] == side["template"]["description"] + " Too narrow for panel 1's 2 people."
    alone = {**intent, "panels": [p | {"people": 1} for p in intent["panels"]]}
    assert choice.question(alone, found, L.fallback(want), "h")["instructions"] == choice.INSTRUCTIONS


def test_nothing_private_enters_the_stored_question(client, jev, settings):
    lead = client.post("/characters", json={"name": "수아", "tags": "1girl, secret_sheet_tag"}).json()["id"]
    ep = two_panels(client)
    ep["pages"][0]["panels"][0] |= {"leads": [lead], "prompt": "secret_prompt_tag, cafe"}
    ep = save(client, ep).json()
    jev.replies.append(reply())
    ep = asked(client, ep)
    job = client.app.state.store.get(Job, ep["layouts"][ep["pages"][0]["id"]]["job_id"])
    run = next(r for r in service.state(client.app.state.store.get(Episode, ep["id"]))["runs"].values() if r["stage"] == "layout")
    stored = json.dumps([run["questions"], run["results"]], ensure_ascii=False)
    for text in (job.request_json, stored, json.dumps(jev.calls[0]["body"], ensure_ascii=False)):
        for secret in (KEY, "secret_sheet_tag", "secret_prompt_tag", "대사", "수아", ".png", "outputs/"):
            assert secret not in text, secret
    [q] = json.loads(job.request_json)["questions"].values()
    assert q["state"]["page_intent"]["panels"][0]["line_lengths"] == [4]  # "대사 0": its length, never its text


def test_accept_needs_the_answer_applied_then_a_hand_pick_reads_manual(client, jev):
    ep = two_panels(client)
    jev.replies.append(reply("L02"))
    ep = asked(client, ep)
    pid = ep["pages"][0]["id"]
    stage = ep["layouts"][pid]
    r = accept(client, ep, stage)
    assert r.status_code == 422 and "apply the answer" in r.json()["detail"]
    ep = save(client, apply(ep, stage["result"])).json()
    assert ep["layouts"][pid]["status"] == "review"  # applying the frames changes no question input
    ep = accept(client, ep, stage).json()
    got = ep["layouts"][pid]
    assert got["status"] == "accepted" and got["source"] == "jev" and got["accepted"]["layout_id"] == stage["result"]["layout_id"]
    assert accept(client, ep, stage).json()["revision"] == ep["revision"]  # again: nothing changes
    # Another candidate picked by hand: provenance manual; the accepted answer stays on record.
    other = next(v for k, v in json.loads(client.app.state.store.get(Job, got["job_id"]).request_json)["questions"][pid]["mapping"].items() if k == "L01")
    ep["pages"][0]["layout_id"] = other
    ep = save(client, ep).json()
    got = ep["layouts"][pid]
    assert got["source"] == "manual" and got["accepted"]["choice"] == "L02" and got["result"]["layout_id"] != other
    # Asked again, the same question may get another answer: it waits for review, not "accepted".
    jev.replies.append(reply("L01"))
    got = asked(client, ep)["layouts"][pid]
    assert got["status"] == "review" and got["result"]["choice"] == "L01" and got["accepted"]["choice"] == "L02"


def test_an_answer_that_arrives_after_cancel_is_dropped(client, jev):
    ep = two_panels(client)
    pid = ep["pages"][0]["id"]
    jev.gate.clear()
    jev.replies.append(reply("L02"))
    r = ask(client, ep)
    while not jev.calls:  # the question is out
        time.sleep(0.02)
    got = client.post(f"/comics/{ep['id']}/runs/{r.json()['run_id']}/cancel").json()["layouts"][pid]
    assert got["status"] == "running" and got["cancelling"]
    jev.gate.set()
    wait_for(client, r.json()["job_id"], "cancelled")
    got = get(client, ep)["layouts"][pid]
    assert got["status"] == "cancelled" and got["result"] is None and got["error"] is None


def test_an_answer_from_an_unfinished_run_is_never_accepted(client, jev):
    ep = scripted(client, new_episode(client, page_count=2), ["wide", "wide"], [1, 0])
    one, two = ep["pages"]
    two["panels"] = [p | {"id": str(uuid.uuid4()), "lines": []} for p in one["panels"]]
    two["bubbles"] = []
    ep = save(client, ep).json()
    jev.gate.clear()
    jev.free = 1  # page 1 answers; page 2's call waits
    jev.replies += [reply("L02"), reply("L01")]
    r = ask(client, ep, [one["id"], two["id"]])
    while len(jev.calls) < 2:
        time.sleep(0.02)
    got = get(client, ep)["layouts"][one["id"]]
    assert got["status"] == "running" and got["result"]["choice"] == "L02"  # answered, the run still asking
    ep = save(client, apply(get(client, ep), got["result"])).json()
    assert accept(client, ep, got).status_code == 422
    client.post(f"/comics/{ep['id']}/runs/{r.json()['run_id']}/cancel")
    jev.gate.set()
    wait_for(client, r.json()["job_id"], "cancelled")
    ep = get(client, ep)
    got = ep["layouts"][one["id"]]
    assert got["status"] == "cancelled" and got["result"]["choice"] == "L02"
    r = accept(client, ep, got)
    assert r.status_code == 422 and "is cancelled" in r.json()["detail"]


def test_none_takes_the_generated_layout(client, jev):
    ep = two_panels(client)
    jev.replies.append(reply("NONE"))
    ep = asked(client, ep)
    res = ep["layouts"][ep["pages"][0]["id"]]["result"]
    assert res["choice"] == "NONE" and res["layout_id"].startswith("gen-") and len(res["frames"]) == 2
    ep = save(client, apply(ep, res)).json()
    ep = accept(client, ep, ep["layouts"][ep["pages"][0]["id"]]).json()
    assert ep["layouts"][ep["pages"][0]["id"]]["source"] == "jev" and ep["pages"][0]["layout_id"] == res["layout_id"]


@pytest.mark.parametrize(("sent", "why"), [
    (reply("L07"), "which was not offered"),
    ((200, {"model": "jev-x", "usage": {"input_tokens": 1, "output_tokens": 1}, "answers": {}}), "holds no layout choice"),
    (reply("L01", {"L01": 1.5, "NONE": 0.1}), "probabilities are malformed"),
    (reply("L01", {"L01": 0.9, "L09": 0.1}), "probabilities are malformed"),
    ((200, b'{"model":"jev-x","usage":{"input_tokens":1,"output_tokens":1},"answers":{"layout":{"type":"choice","choice":"L01","confidence":NaN,"probabilities":{"L01":0.5}}}}'), "malformed"),
    ((200, {"model": "jev-x", "usage": {"input_tokens": 1, "output_tokens": 1}, "answers": {"layout": {"type": "choice", "choice": "L01"}}}), "malformed at"),
])  # fmt: skip
def test_a_bad_answer_is_a_visible_failure_never_a_choice(client, jev, sent, why):
    ep = two_panels(client)
    jev.replies.append(sent)
    ep = asked(client, ep)
    stage = ep["layouts"][ep["pages"][0]["id"]]
    assert stage["status"] == "failed" and why in stage["error"] and stage["result"] is None
    assert len(jev.calls) == 1  # a 200 is never retried
    assert client.get(f"/jobs/{stage['job_id']}").json()["status"] == "failed"


@pytest.mark.parametrize(("sent", "calls", "why"), [
    ([httpx2.ReadTimeout("slow")] * 3, 3, "did not answer within"),
    ([(429, {"error": "slow down"})] * 3, 3, "rate limiting"),
    ([httpx2.ConnectError("down")] * 3, 3, "could not be reached"),
    ([(401, {"error": "bad key"})], 1, "refused the key"),
    ([(503, {"error": "busy"}), reply("L01")], 2, None),
])  # fmt: skip
def test_transient_errors_retry_a_bounded_number_of_times(client, jev, sent, calls, why):
    ep = two_panels(client)
    jev.replies += sent
    ep = asked(client, ep)
    stage = ep["layouts"][ep["pages"][0]["id"]]
    assert len(jev.calls) == calls
    if why is None:
        assert stage["status"] == "review"
    else:
        assert stage["status"] == "failed" and why in stage["error"] and KEY not in stage["error"]
    # Asking again is a new run; the answer then lands.
    jev.replies.append(reply("L01"))
    assert asked(client, ep)["layouts"][ep["pages"][0]["id"]]["status"] == "review"


def test_without_a_key_nothing_is_asked(client, jev, monkeypatch):
    ep = two_panels(client)
    monkeypatch.delenv(choice.KEY)
    chooser = get(client, ep)["layout_chooser"]
    assert (chooser["provider"], chooser["model"], chooser["key_set"]) == ("jev", "jev-latest", False)
    assert chooser["providers"][0] | {"why": None} == {"id": "jev", "name": "Jev", "model": "jev-latest", "ready": False, "why": None}
    r = ask(client, ep)
    assert r.status_code == 422 and choice.KEY in r.json()["detail"]
    with pytest.raises(choice.ChoiceError, match="not set"):
        choice.connect()
    assert jev.calls == []
    row = next(s for s in client.get("/settings").json() if s["name"] == choice.KEY)
    assert row["kind"] == "secret" and row["value"] is None


def test_an_edited_page_stales_the_answer_and_it_cannot_be_accepted(client, jev):
    ep = two_panels(client)
    jev.replies.append(reply("L01"))
    ep = asked(client, ep)
    pid = ep["pages"][0]["id"]
    stage = ep["layouts"][pid]
    ep = apply(ep, stage["result"])
    ep["pages"][0]["panels"][0]["shot"] = "close_up"  # a question input
    ep = save(client, ep).json()
    assert ep["layouts"][pid]["status"] == "stale"
    r = accept(client, ep, stage)
    assert r.status_code == 409 and "ask again" in r.json()["detail"]
    # A late answer to a run the page no longer follows is not taken.
    jev.replies.append(reply("L02"))
    ep = asked(client, ep)
    assert ep["layouts"][pid]["status"] == "review" and ep["layouts"][pid]["result"]["choice"] == "L02"
    r = accept(client, ep, stage)  # the old answer's hash
    assert r.status_code == 409 and "newer layout answer" in r.json()["detail"]


def test_a_page_with_nothing_to_ask_is_refused_alone_and_recorded_in_a_run(client, jev):
    ep = scripted(client, new_episode(client, page_count=2), ["wide"] * 5, [0] * 5)  # five panels: none in the library
    r = ask(client, ep)
    assert r.status_code == 422 and "nothing to ask; use the generated layout" in r.json()["detail"]
    one, two = ep["pages"]
    two["panels"] = [p | {"order": i, "polygon": [[0.06, y], [0.94, y], [0.94, y + 0.4], [0.06, y + 0.4]], "lines": []}
                     for i, (p, y) in enumerate(zip(one["panels"][:2], (0.05, 0.5)))]  # fmt: skip
    for p in two["panels"]:
        p["id"] = str(uuid.uuid4())
    two["bubbles"] = []
    ep = save(client, ep).json()
    jev.replies.append(reply("L01"))
    ep = asked(client, ep, [one["id"], two["id"]])
    assert len(jev.calls) == 1  # only page 2 was asked
    assert ep["layouts"][one["id"]]["status"] == "failed" and "nothing to ask" in ep["layouts"][one["id"]]["error"]
    assert ep["layouts"][two["id"]]["status"] == "review"


def test_every_panel_count_fits_the_budget_with_its_frame_positions():
    lib = L.Library()
    assert lib.records, "the bundled layout library must be present"
    for n in range(1, 9):
        want = {"count": n, "shots": ["wide"] * n, "lines": [3] * n, "emphasis": [0.5] * n}
        intent = {"side": "left", "turn_hook": "가" * 200, "emphasis_hint": "나" * 200,
                  "panels": [{"panel": i + 1, "shot": "wide", "angle": "eye_level", "action": "running, " * 22,
                              "line_lengths": [40] * 3, "emphasis": 0.5} for i in range(n)]}  # fmt: skip
        found, _ = L.shortlist(lib, want)
        q = choice.question(intent, found, L.fallback(want), "h")
        assert q["tokens"] <= choice.BUDGET and q["level"] < 4, (n, q["level"])


def test_the_question_shortens_step_by_step_to_fit(lib, monkeypatch):
    want = {"count": 2, "shots": ["wide", "wide"], "lines": [1, 0], "emphasis": [0.5, 0.5]}
    intent = {"side": "left", "turn_hook": "가" * 200, "emphasis_hint": "나" * 200,
              "panels": [{"panel": i + 1, "shot": "wide", "angle": None, "action": "running, " * 22, "line_lengths": [40], "emphasis": 0.5}
                         for i in range(2)]}  # fmt: skip
    found, _ = L.shortlist(lib, want)
    full = choice.question(intent, found, L.fallback(want), "h")
    assert full["level"] == 0
    short = full
    for level in (1, 2, 3, 4):
        monkeypatch.setattr(choice, "BUDGET", short["tokens"] - 1)
        short = choice.question(intent, found, L.fallback(want), "h")
        assert short["level"] == level and short["tokens"] <= choice.BUDGET
        frames = short["state"].get("layout_frames", {}).get("L01", "")
        assert ("x." in frames) == (level < 4) and ("%" in frames) == (level < 2)
    assert "turn_hook" not in short["state"]["page_intent"] and "action" not in short["state"]["page_intent"]["panels"][0]
    assert choice.question(intent, found, L.fallback(want), "h") == short  # deterministic
    monkeypatch.setattr(choice, "BUDGET", 10)
    with pytest.raises(choice.ChoiceError, match="even at its shortest"):
        choice.question(intent, found, L.fallback(want), "h")
