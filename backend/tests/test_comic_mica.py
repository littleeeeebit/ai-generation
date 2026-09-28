"""Phase 12: local Mica through a stub helper process (tests/mica_stub.py: the helper's arguments,
token and wire format, no model) and the Jev/Mica comparison: start, health, timeout, cancel,
port collision, fit, reaping and release, a refused long question and a malformed answer; the 85%
threshold at exactly 169 and 170 of 200 with failures among them; blind labels; and the whole
comparison, adoption and a Mica layout run through the app."""

import json
import socket
import sys
import threading
import time
import types
import uuid
from pathlib import Path

import httpx2
import psutil
import pytest
from conftest import wait_for
from fastapi.testclient import TestClient
from test_comic_choice import ask, two_panels
from test_comic_layouts import SIDE, STACK, THREE, small_library

from studio.api.app import create_app
from studio.comic import choice, mica
from studio.comic import layouts as L
from studio.engine.registry import ModelRegistry
from studio.jobs.store import ChoiceComparison, Store
from studio.pipelines.base import Cancelled, registry
from studio.recipes import comic as comic_recipes
from studio.recipes.comic import ComicCompare, ComicLayout
from studio.settings import Settings

STUB = [sys.executable, str(Path(__file__).with_name("mica_stub.py"))]
KEY = "ts-test-secret-4242"
CORPUS = [it["id"] for it in choice.corpus("v1")["items"]]
LAST = choice.corpus("v1")["items"][-1]


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def settings(tmp_path):
    return Settings(data_dir=tmp_path / "data", mica_port=free_port())


@pytest.fixture(autouse=True)
def quick_release(monkeypatch):
    monkeypatch.setattr(mica, "RELEASE_TIMEOUT", 0.5)
    monkeypatch.setattr(mica, "SAMPLE_SECONDS", 0.05)


def helper(settings, cancel=None, *, busy=3000, stays=False, total=10240, **kw):
    """A Helper on the stub. The card reads 1000 MiB used, `busy` more while the stub runs (and
    after, when it `stays`)."""
    h = mica.Helper(settings, cancel or threading.Event(), cmd=STUB, gguf_bytes=3_512_029_568, **kw)
    seen = {"up": False}

    def gpu():
        alive = h.proc is not None and h.proc.poll() is None
        seen["up"] |= alive
        return 1000 + (busy if alive or (stays and seen["up"]) else 0), total

    h.gpu = gpu
    return h


def gone(pid: int) -> bool:
    try:
        return psutil.Process(pid).status() == psutil.STATUS_ZOMBIE
    except psutil.NoSuchProcess:
        return True


def question():
    lib = L.Library()
    want = {"count": 2, "shots": ["wide", "wide"], "lines": [1, 0], "emphasis": [0.5, 0.5]}
    intent = {"side": "left", "turn_hook": None, "emphasis_hint": None,
              "panels": [{"panel": i + 1, "shot": "wide", "angle": None, "action": "", "line_lengths": [5], "emphasis": 0.5} for i in range(2)]}  # fmt: skip
    found, _ = L.shortlist(lib, want)
    return choice.question(intent, found, L.fallback(want), "h")


def test_the_helper_starts_answers_through_the_same_client_and_is_reaped(settings):
    h = helper(settings)
    with h:
        pid = h.proc.pid
        assert httpx2.get(f"{h.url}/health").status_code == 401  # no token, no answer
        with h.client() as client:
            got = choice.ask(client, question(), "mica")
    assert gone(pid)
    assert (got["provider"], got["model"], got["model_requested"], got["choice"]) == ("mica", choice.MICA_MODEL, choice.MICA_MODEL, "L01")
    m = h.metrics
    assert m["fits"] and m["released"] and m["baseline_mib"] == 1000 and m["peak_mib"] == 4000 and m["after_mib"] == 1000
    assert m["estimate_mib"] == mica.estimate_mib(3_512_029_568) and m["load_seconds"] >= 0


def test_a_card_that_stays_full_is_not_released(settings):
    h = helper(settings, stays=True)
    with h:
        pass
    assert h.metrics["released"] is False and h.metrics["after_mib"] == 4000


@pytest.mark.parametrize(("mode", "timeout", "why"), [
    ("never", 1.5, "did not become ready within 2 s"),
    ("exit", 30, "exited with code 7 while loading: stub: loading\nstub: no CUDA device found"),
])  # fmt: skip
def test_a_helper_that_never_gets_ready_is_reaped(settings, monkeypatch, mode, timeout, why):
    monkeypatch.setenv("MICA_STUB", mode)
    h = helper(settings, load_timeout=timeout)
    procs = []
    real = mica.subprocess.Popen

    def spy(*a, **kw):
        procs.append(real(*a, **kw))
        return procs[-1]

    monkeypatch.setattr(mica.subprocess, "Popen", spy)
    with pytest.raises(choice.ChoiceError, match=why):
        h.__enter__()
    assert gone(procs[0].pid) and h.proc is None


def test_a_sampler_that_cannot_start_still_reaps_the_helper(settings, monkeypatch):
    procs = []
    real = mica.subprocess.Popen
    monkeypatch.setattr(mica.subprocess, "Popen", lambda *a, **kw: procs.append(real(*a, **kw)) or procs[-1])

    class NoThread(threading.Thread):
        def start(self):
            raise RuntimeError("can't start new thread")

    monkeypatch.setattr(mica, "threading", types.SimpleNamespace(Thread=NoThread, Event=threading.Event))
    h = helper(settings)
    with pytest.raises(RuntimeError, match="can't start new thread"):
        h.__enter__()
    assert h.proc is None and gone(procs[0].pid)


def test_a_card_not_measured_after_the_helper_is_not_released(settings):
    h = helper(settings)
    base = h.gpu
    h.gpu = lambda: None if "exit_code" in h.metrics else base()  # telemetry gone once the helper is killed
    with h:
        pass
    assert h.metrics["released"] is False and "after_mib" not in h.metrics


def test_a_card_that_cannot_be_read_starts_nothing(settings, monkeypatch):
    monkeypatch.setattr(mica.subprocess, "Popen", lambda *a, **kw: pytest.fail("launched"))
    h = helper(settings)
    h.gpu = lambda: None  # nvidia-smi failed or timed out
    with pytest.raises(choice.ChoiceError, match="could not read the card's memory"):
        h.__enter__()
    assert "fits" not in h.metrics


def test_cancel_while_loading_kills_the_helper(settings, monkeypatch):
    monkeypatch.setenv("MICA_STUB", "never")
    cancel = threading.Event()
    h = helper(settings, cancel)
    threading.Timer(0.5, cancel.set).start()
    start = time.monotonic()
    with pytest.raises(Cancelled):
        h.__enter__()
    assert time.monotonic() - start < 5 and h.proc is None


def test_a_port_in_use_starts_nothing(settings, monkeypatch):
    monkeypatch.setattr(mica.subprocess, "Popen", lambda *a, **kw: pytest.fail("launched"))
    with socket.socket() as s:
        s.bind(("127.0.0.1", settings.mica_port))
        s.listen()
        with pytest.raises(choice.ChoiceError, match=f"port {settings.mica_port} is in use"):
            helper(settings).__enter__()


def test_what_does_not_fit_is_recorded_and_never_started(settings, monkeypatch):
    monkeypatch.setattr(mica.subprocess, "Popen", lambda *a, **kw: pytest.fail("launched"))
    h = helper(settings, total=6000)  # 5000 MiB free: the estimate and the headroom need more
    with pytest.raises(choice.ChoiceError, match="Mica does not fit"):
        h.__enter__()
    assert h.metrics["fits"] is False and h.metrics["estimate_mib"] + mica.HEADROOM_MIB > 5000


@pytest.mark.parametrize(("mode", "why"), [("overflow", "longer than Mica's context"), ("malformed", "Mica chose 'L99', which was not offered")])
def test_a_refused_or_malformed_answer_is_a_visible_failure(settings, monkeypatch, mode, why):
    monkeypatch.setenv("MICA_STUB", mode)
    with helper(settings) as h, h.client() as client, pytest.raises(choice.ChoiceError, match=why):
        choice.ask(client, question(), "mica")


def answers(disagree: int, failed: int) -> dict:
    """Both providers over the v1 corpus: every item agrees on L01 except the first `disagree`,
    where Mica says NONE, and of those the first `failed`, which Mica failed."""
    jev = {i: {"choice": "L01", "model": "jev-1.13.0", "seconds": 0.3} for i in CORPUS}
    mica_ = {i: {"choice": "L01", "model": choice.MICA_MODEL, "seconds": 0.08} for i in CORPUS}
    for i in CORPUS[:disagree]:
        mica_[i] = {"choice": "NONE", "model": choice.MICA_MODEL, "seconds": 0.09}
    for i in CORPUS[:failed]:
        mica_[i] = {"error": "Mica's helper stopped answering"}
    return {"jev": jev, "mica": mica_}


def report(disagree: int, failed: int, memory=None) -> dict:
    rep = {"corpus_id": "v1", "corpus_hash": choice.CORPORA["v1"], "question_version": 1, "count": 200, "jev_model": "jev-latest",
           "mica_model": choice.MICA_MODEL, "mica_revision": mica.WEIGHT_REVISION, "quant": "Q5_K_M", "runtime_hash": mica.runtime_hash(),
           "status": "running", "error": None, "created_at": "2026-09-28T00:00:00+00:00", "answers": answers(disagree, failed),
           "memory": {}, "metrics": None, "judgments": {}, "adoption": None}  # fmt: skip
    choice.finish(rep, memory or {"fits": True, "released": True})
    choice.settle(rep, mica.runtime_hash())
    return rep


@pytest.mark.parametrize(("disagree", "status"), [(30, "adopted"), (31, "retained_jev")])
def test_170_of_200_adopts_and_169_retains_jev_failures_counting_as_disagreement(disagree, status):
    rep = report(disagree, failed=5)
    m = rep["metrics"]
    assert (m["agreements"], m["needed"], m["failures"]) == (200 - disagree, 170, {"jev": 0, "mica": 5})
    assert m["agreement_rate"] == (200 - disagree) / 200 and m["latency"]["jev"] == {"p50": 0.3, "p95": 0.3}
    assert rep["status"] == "needs_review" and "still to judge" in choice.why_not(rep, mica.runtime_hash())[-1]
    with pytest.raises(choice.ChoiceError, match="still to judge"):
        choice.adopt(rep, choice.report_hash(rep), mica.runtime_hash(), "t")
    choice.judge(rep, [{"id": i, "judgment": "equal"} for i in CORPUS[:disagree]], mica.runtime_hash())
    if status == "adopted":
        assert rep["status"] == "needs_review" and choice.why_not(rep, mica.runtime_hash()) == []
        choice.adopt(rep, choice.report_hash(rep), mica.runtime_hash(), "t")
        assert rep["status"] == "adopted" and rep["adoption"]["model"] == choice.MICA_MODEL
    else:
        assert rep["status"] == "retained_jev"
        assert choice.why_not(rep, mica.runtime_hash())[-1] == "169 of 200 agree; adopting needs 170 (85%)"


@pytest.mark.parametrize(("memory", "installed", "why"), [
    ({"fits": True, "released": False}, "same", "not seen released"),
    ({"fits": False}, "same", "did not fit"),
    ({"fits": True, "released": True}, None, "not the one compared"),
])  # fmt: skip
def test_adoption_also_needs_the_runtime_checks(memory, installed, why):
    rep = report(0, 0, memory)
    assert rep["metrics"]["agreements"] == 200
    installed = mica.runtime_hash() if installed else None
    assert any(why in r for r in choice.why_not(rep, installed))
    with pytest.raises(choice.ChoiceError, match=why):
        choice.adopt(rep, choice.report_hash(rep), installed, "t")


def test_a_stale_report_hash_is_refused():
    rep = report(0, 0)
    seen = choice.report_hash(rep)
    rep["judgments"]["x"] = "equal"
    with pytest.raises(choice.ChoiceError, match="changed since it was read"):
        choice.adopt(rep, seen, mica.runtime_hash(), "t")


def test_blind_labels_are_stable_and_nothing_names_a_provider_until_all_are_judged():
    rep = report(12, failed=3)
    a, b = choice.view("cmp-1", rep, mica.runtime_hash()), choice.view("cmp-1", rep, mica.runtime_hash())
    assert a == b and len(a["items"]) == 12 and not a["revealed"]
    sides = {it["id"]: choice.a_is_jev("cmp-1", it["id"]) for it in a["items"]}
    assert len(set(sides.values())) == 2  # both orders occur
    for it in a["items"]:
        assert "a_provider" not in it and "b_provider" not in it
        mica_side = it["b"] if sides[it["id"]] else it["a"]
        assert mica_side["choice"] in ("NONE", None)
    text = json.dumps(a)
    for secret in ("helper stopped", "jev-1.13.0", '"jev"', '"mica"'):
        assert secret not in json.dumps(a["items"]), secret
    assert "helper stopped" not in text
    # A per-provider failure count would name the side that shows "no answer".
    assert a["metrics"]["failures"] is None and a["metrics"]["failed"] == 3
    choice.judge(rep, [{"id": it["id"], "judgment": "better_a"} for it in a["items"][:11]], mica.runtime_hash())
    assert not choice.view("cmp-1", rep, mica.runtime_hash())["revealed"]
    choice.judge(rep, [{"id": a["items"][11]["id"], "judgment": "neither"}], mica.runtime_hash())
    after = choice.view("cmp-1", rep, mica.runtime_hash())
    assert after["revealed"] and all({it["a_provider"], it["b_provider"]} == {"jev", "mica"} for it in after["items"])
    assert after["metrics"]["failures"] == {"jev": 0, "mica": 3}
    assert [it["a_provider"] == "jev" for it in after["items"]] == [sides[it["id"]] for it in after["items"]]
    with pytest.raises(choice.ChoiceError, match="not a disagreement"):
        choice.judge(rep, [{"id": CORPUS[-1], "judgment": "equal"}], mica.runtime_hash())


@pytest.mark.parametrize("memory", [{"fits": True, "released": True}, {"fits": False}])
def test_a_side_that_answered_nothing_cannot_be_judged_blind_so_it_is_shown(memory):
    rep = report(200, failed=200, memory=memory)  # Mica failed every item: every "no answer" is Mica's
    assert rep["status"] == ("failed" if memory["fits"] else "retained_jev")
    v = choice.view("cmp-1", rep, mica.runtime_hash())
    assert not v["judgeable"] and v["revealed"] and len(v["items"]) == 200
    assert all(it[("b" if it["a_provider"] == "jev" else "a")]["choice"] is None for it in v["items"])
    with pytest.raises(choice.ChoiceError, match="nothing to judge"):
        choice.judge(rep, [{"id": v["items"][0]["id"], "judgment": "equal"}], mica.runtime_hash())


# --- through the app


def jev_transport(pick):
    """Jev on the wire: answers pick(page_intent) for each question."""

    def handle(request):
        body = json.loads(request.content)
        label = pick(body["state"]["page_intent"])
        probs = {k: 0.8 if k == label else 0.2 / (len(body["questions"]["layout"]["criteria"]) - 1) for k in body["questions"]["layout"]["criteria"]}
        return httpx2.Response(200, json={"model": "jev-1.13.0", "usage": {"input_tokens": 900, "output_tokens": 3},
                                          "answers": {"layout": {"type": "choice", "choice": label, "confidence": 0.8, "probabilities": probs}}})  # fmt: skip

    return httpx2.MockTransport(handle)


def installed_files(settings):
    for d, pins in ((mica.code_dir(settings), mica.CODE_FILES), (mica.weights_dir(settings), mica.WEIGHT_FILES),
                    (mica.runtime_dir(settings), mica.RUNTIME_ZIPS)):  # fmt: skip
        d.mkdir(parents=True, exist_ok=True)
        (d / mica.MANIFEST).write_text(json.dumps({"pins": pins}))


@pytest.fixture
def app_client(settings, monkeypatch, tmp_path):
    monkeypatch.setenv(choice.KEY, KEY)
    lib = small_library(tmp_path, SIDE, STACK, THREE)
    monkeypatch.setattr(L, "library", lambda: lib)
    installed_files(settings)
    helpers = []

    def make(cancel):
        helpers.append(helper(settings, cancel))
        return helpers[-1]

    # Jev picks NONE on 8-panel pages (22 of the corpus), L01 elsewhere; the stub Mica always L01.
    transport = jev_transport(lambda intent: "NONE" if len(intent["panels"]) == 8 else "L01")
    app = create_app(settings, registry(ComicLayout(transport, settings, make), ComicCompare(transport, settings, make)), ModelRegistry({}))
    with TestClient(app, base_url="http://127.0.0.1") as c:
        c.helpers = helpers
        yield c


def test_the_comparison_runs_through_the_app_is_judged_blind_then_adopted(app_client):
    c = app_client
    assert c.get("/comic-choice-comparisons").json()["current"] == "jev"
    got = c.post("/comic-choice-comparisons", json={"corpus_id": "v1"})
    assert got.status_code == 202, got.text
    cid, job = got.json()["id"], got.json()["job_id"]
    assert c.post("/comic-choice-comparisons", json={"corpus_id": "v1"}).status_code == 409  # one at a time
    wait_for(c, job, "done", timeout=60)
    view = c.get(f"/comic-choice-comparisons/{cid}").json()
    m = view["metrics"]
    assert view["status"] == "needs_review" and (m["agreements"], m["needed"], m["count"]) == (178, 170, 200)
    assert m["models"] == {"jev": ["jev-1.13.0"], "mica": [choice.MICA_MODEL]} and (m["failures"], m["failed"]) == (None, 0)
    assert view["memory"]["fits"] and view["memory"]["released"] and c.helpers[0].proc is None
    assert len(view["items"]) == 22 and not view["revealed"] and not view["adoptable"]
    assert all(it["a_provider"] is None is it["b_provider"] for it in view["items"])
    r = c.post(f"/comic-choice-comparisons/{cid}/adopt", json={"report_hash": view["report_hash"]})
    assert r.status_code == 422 and "22 disagreements still to judge" in r.json()["detail"]
    agreed = next(i for i in CORPUS if i not in {it["id"] for it in view["items"]})
    r = c.post(f"/comic-choice-comparisons/{cid}/judgments", json={"items": [{"id": agreed, "judgment": "equal"}]})
    assert r.status_code == 422 and "not a disagreement" in r.json()["detail"]
    view = c.post(f"/comic-choice-comparisons/{cid}/judgments",
                  json={"items": [{"id": it["id"], "judgment": "better_b"} for it in view["items"]]}).json()  # fmt: skip
    assert view["revealed"] and view["adoptable"] and view["judged"] == 22
    assert c.post(f"/comic-choice-comparisons/{cid}/adopt", json={"report_hash": "0" * 64}).status_code == 409
    view = c.post(f"/comic-choice-comparisons/{cid}/adopt", json={"report_hash": view["report_hash"]}).json()
    assert view["status"] == "adopted" and view["adoption"]["model"] == choice.MICA_MODEL
    assert c.get("/comic-choice-comparisons").json()["current"] == "mica"
    # A layout run now asks Mica unless it names Jev; the helper is started, measured and released.
    ep = two_panels(c)
    assert ep["layout_chooser"]["provider"] == "mica" and all(p["ready"] for p in ep["layout_chooser"]["providers"])
    r = ask(c, ep)
    wait_for(c, r.json()["job_id"], "done", timeout=30)
    stage = c.get(f"/comics/{ep['id']}").json()["layouts"][ep["pages"][0]["id"]]
    assert stage["provider"] == "mica" and stage["result"]["provider"] == "mica" and stage["runtime"]["released"]
    assert stage["status"] == "review" and stage["result"]["choice"] == "L01"


@pytest.mark.parametrize("when", ["Jev's last answer", "the last answer", "closing the helper", "saving Mica's answers"])
def test_a_cancel_after_the_last_question_still_fails_the_comparison(app_client, monkeypatch, when):
    c = app_client
    job = {}

    def cancel():
        assert c.delete(f"/jobs/{job['id']}").status_code == 200  # the user presses Cancel now

    if when == "saving Mica's answers":  # on the event loop, as DELETE /jobs/{id} runs: between the save and the report
        record = choice.record_answers

        def record_then_cancel(store, cid, provider, answers):
            record(store, cid, provider, answers)
            if provider == "mica":
                c.app.state.queue.cancel(job["id"])

        monkeypatch.setattr(choice, "record_answers", record_then_cancel)
    elif when in ("Jev's last answer", "the last answer"):
        real = comic_recipes._ask
        asked = "jev" if when == "Jev's last answer" else "mica"

        def ask_last(client, q, provider):
            got = real(client, q, provider)
            if provider == asked and q["hash"] == LAST["question"]["hash"]:
                cancel()
            return got

        monkeypatch.setattr(comic_recipes, "_ask", ask_last)
    else:
        close = mica.Helper.close
        monkeypatch.setattr(mica.Helper, "close", lambda self: (self.proc is not None and cancel(), close(self))[1])
    got = c.post("/comic-choice-comparisons", json={"corpus_id": "v1"}).json()
    job["id"] = got["job_id"]
    wait_for(c, got["job_id"], "cancelled", timeout=60)
    view = c.get(f"/comic-choice-comparisons/{got['id']}").json()
    assert view["status"] == "failed" and view["error"] == "cancelled" and not view["adoptable"]
    assert c.post(f"/comic-choice-comparisons/{got['id']}/adopt", json={"report_hash": view["report_hash"]}).status_code == 422
    assert bool(c.helpers) == (when != "Jev's last answer")  # cancelled during Jev: Mica is never started


def test_only_an_adoption_of_the_installed_runtime_makes_mica_current(settings):
    store = Store(settings.db_path)
    rep = report(0, 0)
    choice.adopt(rep, choice.report_hash(rep), mica.runtime_hash(), "t")
    store.add(ChoiceComparison(id="c1", corpus_id="v1", job_id=None, status="adopted", report_json=json.dumps(rep)))
    assert choice.current(store, mica.runtime_hash()) == "mica"
    assert choice.current(store, "another runtime") == choice.current(store, None) == "jev"
    store.close()


def test_a_helper_that_cannot_start_fails_the_comparison_and_it_cannot_adopt(app_client, monkeypatch):
    monkeypatch.setenv("MICA_STUB", "exit")
    c = app_client
    got = c.post("/comic-choice-comparisons", json={"corpus_id": "v1"}).json()
    wait_for(c, got["job_id"], "failed", timeout=60)
    view = c.get(f"/comic-choice-comparisons/{got['id']}").json()
    assert view["status"] == "failed" and "exited with code 7" in view["error"] and view["metrics"] is None
    r = c.post(f"/comic-choice-comparisons/{got['id']}/adopt", json={"report_hash": view["report_hash"]})
    assert r.status_code == 422 and "the comparison failed" in r.json()["detail"]
    assert c.get("/comic-choice-comparisons").json()["current"] == "jev"


def test_cancelling_a_mica_layout_run_while_it_loads_reaps_the_helper(app_client, monkeypatch):
    monkeypatch.setenv("MICA_STUB_LOAD", "30")
    c = app_client
    ep = two_panels(c)
    body = {"expected_revision": ep["revision"], "request_id": str(uuid.uuid4()), "stage": "layout",
            "page_ids": [ep["pages"][0]["id"]], "provider": "mica"}  # fmt: skip
    r = c.post(f"/comics/{ep['id']}/runs", json=body).json()
    while not c.helpers or c.helpers[0].proc is None:
        time.sleep(0.05)
    pid = c.helpers[0].proc.pid
    c.post(f"/comics/{ep['id']}/runs/{r['run_id']}/cancel")
    wait_for(c, r["job_id"], "cancelled", timeout=20)
    assert gone(pid)
    stage = c.get(f"/comics/{ep['id']}").json()["layouts"][ep["pages"][0]["id"]]
    assert stage["status"] == "cancelled" and stage["provider"] == "mica" and stage["runtime"]["released"]


def test_a_named_provider_that_is_not_ready_is_refused_never_replaced(app_client, settings):
    c = app_client
    (mica.weights_dir(settings) / mica.MANIFEST).unlink()
    ep = two_panels(c)
    r = ask(c, ep)
    assert r.status_code == 202  # Jev, the current provider
    body = {"expected_revision": c.get(f"/comics/{ep['id']}").json()["revision"], "request_id": str(uuid.uuid4()),
            "stage": "layout", "page_ids": [ep["pages"][0]["id"]], "provider": "mica"}  # fmt: skip
    r = c.post(f"/comics/{ep['id']}/runs", json=body)
    assert r.status_code == 422 and "tools/fetch_mica.py" in r.json()["detail"]


def test_a_comparison_left_running_by_a_dead_backend_reads_failed(settings):
    store = Store(settings.db_path)
    store.add(ChoiceComparison(id="c1", corpus_id="v1", job_id=None, report_json=json.dumps(report(0, 0) | {"status": "running"})))
    row, rep = choice.comparison(store, "c1")
    assert row.status == "failed" == rep["status"] and "ended before it finished" in rep["error"]
    store.close()
