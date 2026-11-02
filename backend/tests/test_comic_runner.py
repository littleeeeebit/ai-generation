"""Phase 23: Run to end. The real app's stages driven by the runner over fake transports (Gemini,
Jev) and fake pipelines (t2i, i2i, face detail, scorer, detectors): the whole finite sequence, review
pauses against to_end, defaults and disabled optional stages, NONE fallback, score and mono skips,
stale edits, restart, cancellation, one failed step and its resume, no repeated GPU work for current
hashes, no nested queue submission, and 1/4/16-page exports with synthetic art."""

import asyncio
import io
import json
import threading
import time
import uuid
import zipfile

import pytest
from conftest import PATIENCE, deadline
from fastapi.testclient import TestClient
from PIL import Image
from pypdf import PdfReader
from test_characters import upload
from test_comic import FakeDetail, FakeI2I, FakeMoss, FakeT2I, get, new_episode, save
from test_comic_bubbles import BalloonInpaint, Bodies, Faces
from test_comic_candidates import Scorer, install_scorer
from test_comic_choice import KEY, Jev, reply
from test_comic_layouts import SIDE, STACK, small_library
from test_comic_script import SCENES, SITUATION, answer, character, pnl, split_answer
from test_comic_script import page as split_page
from test_expand import FakeServer, completion

from studio.api.app import create_app
from studio.comic import choice, export, runner, scoring, service
from studio.comic import layouts as L
from studio.comic.models import turns
from studio.engine.llm import Expander
from studio.engine.registry import ModelRegistry
from studio.jobs.store import Episode, Job
from studio.pipelines.base import registry
from studio.recipes.comic import (
    ComicBalloonArt,
    ComicBalloonComposite,
    ComicBalloonCrop,
    ComicBeats,
    ComicBubbles,
    ComicColour,
    ComicColourMatch,
    ComicCrop,
    ComicLayout,
    ComicPageCut,
    ComicPageRender,
    ComicPageScaffold,
    ComicPages,
    ComicPanels,
    ComicRender,
    ComicUnify,
)
from studio.settings import GEMINI_MODELS, Settings

GEMINI_KEY = "sk-test-secret-123"
ALL = ["png", "layered", "pdf", "cbz"]


class T2I(FakeT2I):
    """FakeT2I that can fail (`fail_at`: the request index raising a CUDA OOM once) or hold
    (`hold_at`: the request index waiting for `held` before its image), recording each run's thread."""

    def __init__(self):
        super().__init__()
        self.fail_at = self.hold_at = None
        self.held, self.threads = threading.Event(), set()

    def run(self, req, ctx):
        self.threads.add(threading.get_ident())
        n = len(self.requests)
        if n == self.fail_at:
            self.requests.append(req.model_dump())
            raise RuntimeError("CUDA out of memory. Tried to allocate 2.00 GiB")
        if n == self.hold_at:
            self.requests.append(req.model_dump())
            self.held.wait(10)
            ctx.check_cancel()
            self.requests.pop()  # counted once, by the run below
        yield from super().run(req, ctx)


class HeldFaces(Faces):
    """Faces that wait for `gate` (set unless a test clears it), saying so through `entered`."""

    def __init__(self, found):
        super().__init__(found)
        self.gate, self.entered = threading.Event(), threading.Event()
        self.gate.set()

    def detect(self, image):
        self.entered.set()
        self.gate.wait(10)
        return super().detect(image)


class AnyJev(Jev):
    """Jev answering L01 (the first offered layout) unless `replies` says otherwise."""

    def handle(self, request):
        if not self.replies:
            self.replies.append(reply("L01"))
        return super().handle(request)


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", GEMINI_KEY)
    monkeypatch.setenv(choice.KEY, KEY)
    monkeypatch.setattr(scoring, "SIZES", dict.fromkeys(scoring.SIZES, 0))  # install_scorer's files are empty
    monkeypatch.setattr(runner, "POLL", 0.02)
    lib = small_library(tmp_path, SIDE, STACK)
    monkeypatch.setattr(L, "library", lambda: lib)
    w = type("World", (), {})()
    w.answers = []  # Gemini's contents, in turn

    def gemini(path, body):
        if not w.answers:
            return 500, {"error": {"message": "no answer queued"}}
        return 200, completion(w.answers.pop(0))

    w.gemini = FakeServer(gemini)
    w.jev, w.t2i, w.i2i, w.detail, w.scorer, w.paint = AnyJev(), T2I(), FakeI2I(), FakeDetail(), Scorer(), BalloonInpaint()
    w.moss = FakeMoss()
    w.scorer.values = [0.3, 0.8]  # the second candidate is kept
    w.settings = Settings(data_dir=tmp_path / "data")
    install_scorer(w.settings)
    expander = Expander(w.settings, gemini_url=w.gemini.url + "/")
    faces, bodies = HeldFaces([((0.62, 0.3, 0.78, 0.55), 0.9)]), Bodies([((0.55, 0.25, 0.85, 1.0), 0.9)])
    w.faces = faces
    w.app = lambda: create_app(w.settings, registry(
        ComicBeats(expander), ComicPages(expander), ComicPanels(expander), ComicLayout(w.jev.transport),
        ComicRender(None, None, w.settings, w.scorer), ComicCrop(), w.t2i, w.moss, w.i2i, w.detail, ComicColour(), ComicColourMatch(),
        ComicUnify(), ComicBubbles(faces, bodies), ComicBalloonArt(w.settings.data_dir), ComicBalloonCrop(), ComicBalloonComposite(),
        ComicPageRender(), ComicPageCut(), ComicPageScaffold(), w.paint), ModelRegistry({}), expander)  # fmt: skip
    try:
        with TestClient(w.app(), base_url="http://127.0.0.1") as c:
            w.c = c
            yield w
    finally:
        w.gemini.close()


def script_answers(pages: int, per_page: int = 2) -> list[str]:
    """Gemini's beats, page split and panel script for `pages` pages of `per_page` panels: one beat
    per page (the last taking the rest; past 15 pages the last beat carries over), one lead, two
    scenes alternating by page, one Korean line a panel."""
    nb = min(max(5, pages), 15)
    split = []
    for k in range(pages):
        if pages <= nb:
            ids, cont = ([k] if k < pages - 1 else list(range(k, nb))), []
        else:
            ids, cont = [min(k, nb - 1)], ([nb - 1] if k >= nb else [])
        split.append(split_page(k + 1, [f"b{i + 1}" for i in ids], [f"b{i + 1}" for i in cont], per_page,
                                "문이 열린다." if turns(k, pages) else None))  # fmt: skip
    scenes = SCENES if pages > 1 else SCENES[:1]
    say = [{"speaker": "c1", "emotion": "normal", "text": "오랜만이야."}]
    # Within the craft rules: each page opens wide and leads with that panel, then bust and cowboy in turn.
    panels = [pnl(f"p{k}_{j}", k + 1, scene="s1" if k % 2 == 0 else "s2", lines=say, shot=("bust", "cowboy")[j % 2] if j else "wide",
                  emphasis=0.5 if j else 0.9) for k in range(pages) for j in range(per_page)]  # fmt: skip
    return [answer(nb), split_answer(*split), json.dumps({"scenes": scenes, "extras": [], "panels": panels}, ensure_ascii=False)]


def episode(w, pages=1, per_page=2, **settings):
    """A new episode of `pages` pages (one lead), Gemini's answers for it queued, `settings` set."""
    lead = character(w.c, "수아", "1girl, short hair")
    ep = new_episode(w.c, page_count=pages)
    if settings:
        ep = save(w.c, ep, settings={**ep["settings"], **settings}).json()
    w.answers += script_answers(pages, per_page)
    w.input = {"situation": SITUATION, "page_count": pages, "lead_ids": [lead]}
    return ep


def start(w, ep, mode="to_end", formats=("png",), request_id=None, given=True):
    body = {"expected_revision": ep["revision"], "request_id": request_id or str(uuid.uuid4()), "mode": mode, "formats": list(formats)}
    if given:
        body["input"] = w.input
    return w.c.post(f"/comics/{ep['id']}/run-to-end", json=body)


def settle(w, ep):
    """The episode once its run is no longer running."""
    end = deadline()
    while True:
        doc = get(w.c, ep)
        if doc["run"] and doc["run"]["status"] != "running":
            return doc
        if time.monotonic() > end:
            raise AssertionError(f"test timeout after {PATIENCE:g} s: the run never settled: {doc['run']}")
        time.sleep(0.05)


def run_to(w, ep, **kw):
    r = start(w, ep, **kw)
    assert r.status_code == 202, r.text
    return settle(w, ep)


def resume(w, ep):
    r = w.c.post(f"/comics/{ep['id']}/runs/{ep['run']['id']}/resume", json={"expected_revision": ep["revision"]})
    assert r.status_code == 202, r.text
    return settle(w, ep)


def statuses(ep) -> dict:
    return {s["stage"]: s["status"] for s in ep["run"]["stage_runs"]}


def jobs(w) -> list[Job]:
    return w.c.app.state.store.jobs("queued", "running", "done", "failed", "cancelled")


def export_of(w, ep, fmt) -> dict:
    eid = next(s for s in ep["run"]["stage_runs"] if s["stage"] == "export")["exports"][fmt]
    return w.c.get(f"/comics/{ep['id']}/exports/{eid}").json()


def fetch(w, st, k=0) -> bytes:
    r = w.c.get(st["files"][k]["download_url"])
    assert r.status_code == 200, r.text
    return r.content


# --- the whole sequence


@pytest.mark.parametrize("pages", [1, 4, 16])
def test_run_to_end_goes_from_the_situation_through_every_export(world, pages):
    w = world
    # 16 pages: schema, export and navigation with synthetic art, one unscored candidate a panel.
    bounded = {"candidates": 1, "unify": {"enabled": False}} if pages == 16 else {}
    ep = episode(w, pages, per_page=1 if pages == 16 else 2, **bounded)
    submitted = []
    queue = w.c.app.state.queue
    real = queue.submit
    queue.submit = lambda *a, **k: submitted.append(threading.get_ident()) or real(*a, **k)
    ep = run_to(w, ep, formats=ALL)
    run = ep["run"]
    assert run["status"] == "done", run
    assert statuses(ep) == {**dict.fromkeys(runner.STAGES, "done"), "upscale": "skipped", "balloon_art": "skipped",
                            **({"unify": "skipped"} if pages == 16 else {})}  # fmt: skip
    if pages == 16:  # a one-panel page has nothing to ask: it takes the generated layout, flagged, through the layout gate
        assert run["passed"] == ["beats", "pages", "panels", "layout", "render", "bubbles"]
        flags = [a for a in run["attention"] if a["stage"] == "layout"]
        assert len(flags) == 16 and not any(a["blocking"] for a in flags) and "jobs" not in statuses(ep)
        assert all(p["layout_id"].startswith("gen-") for p in ep["pages"])
    else:
        assert run["passed"] == ["beats", "pages", "panels", "layout", "render", "bubbles"]
    assert ep["script"]["beats_status"] == ep["script"]["split_status"] == ep["script"]["panels_status"] == "accepted"
    assert len(ep["pages"]) == pages and all(p["layout_id"] and p["panels"][0]["image_id"] for p in ep["pages"])
    # Every stage went through the queue as a top-level job, submitted from the event loop, never
    # from the GPU worker (no nested submission that would wait on itself).
    assert submitted and not set(submitted) & w.t2i.threads
    asked = () if pages == 16 else ("comic.layout",)
    assert {j.pipeline for j in jobs(w)} >= {"comic.beats", "comic.pages", "comic.panels", *asked, "comic.render", "comic.bubbles"}
    assert all(j.status == "done" for j in jobs(w))
    renders = len(w.t2i.requests)
    assert renders == pages * (1 if pages == 16 else 2) * (1 if pages == 16 else 2)
    if pages != 16:
        assert len(w.scorer.calls) == pages * 2  # every two-candidate render scored once
    # The exports: every page, in the reading order, each format.
    ids = [p["id"] for p in ep["pages"]]
    png = export_of(w, ep, "png")
    assert png["status"] == "ready" and [f["page_id"] for f in png["files"]] == ids
    assert Image.open(io.BytesIO(fetch(w, png, pages - 1))).size == (1702, 2400)
    assert len(PdfReader(io.BytesIO(fetch(w, export_of(w, ep, "pdf")))).pages) == pages
    names = zipfile.ZipFile(io.BytesIO(fetch(w, export_of(w, ep, "cbz")))).namelist()
    assert names == [f"{k:04d}.png" for k in range(1, pages + 1)] + ["ComicInfo.xml"]
    layered = zipfile.ZipFile(io.BytesIO(fetch(w, export_of(w, ep, "layered"))))
    assert json.loads(layered.read("episode.json"))["pages"] == [f"pages/{k:04d}.json" for k in range(1, pages + 1)]
    # A second run of the finished episode does no work: every hash is current, the exports are reused.
    before, made = len(jobs(w)), {f: export_of(w, ep, f)["id"] for f in ALL}
    again = run_to(w, get(w.c, ep), formats=ALL)
    assert again["run"]["status"] == "done" and again["run"]["id"] != run["id"]
    assert len(jobs(w)) == before and len(w.t2i.requests) == renders
    assert {f: export_of(w, again, f)["id"] for f in ALL} == made


def test_review_mode_pauses_at_each_gate_and_continue_takes_the_edit(world):
    w = world
    ep = run_to(w, episode(w, candidates=1), mode="review")
    paused = []
    while ep["run"]["status"] == "paused":
        stage = ep["run"]["current_stage"]
        paused.append(stage)
        assert statuses(ep)[stage] == "review"
        if stage == "beats":  # an edit at a gate is what Continue accepts
            beats = ep["script"]["beats"]
            beats["beats"][0]["summary"] = "수아가 우산을 접는다."
            ep = w.c.put(f"/comics/{ep['id']}/beats", json={"expected_revision": ep["revision"], "beats": beats}).json()
        if stage == "render":
            assert all(v["status"] == "review" for v in ep["panels"].values())
        ep = resume(w, ep)
    assert paused == ["beats", "pages", "panels", "layout", "render", "bubbles"]
    assert ep["run"]["status"] == "done", ep["run"]
    assert ep["script"]["beats"]["beats"][0]["summary"] == "수아가 우산을 접는다." and ep["script"]["beats_status"] == "accepted"
    assert all(v["status"] == "accepted" for v in ep["panels"].values())


def test_a_layout_picked_by_hand_at_the_gate_stays_manual(world):
    w = world
    ep = run_to(w, episode(w, candidates=1), mode="review")
    while ep["run"]["current_stage"] != "layout":
        ep = resume(w, ep)
    page = ep["pages"][0]
    assert ep["layouts"][page["id"]]["status"] == "review" and page["layout_id"] is None
    page["layout_id"] = "hand-picked"  # another layout than the answer, applied in the editor
    ep = save(w.c, ep).json()
    ep = resume(w, ep)
    assert ep["run"]["current_stage"] == "render", ep["run"]
    assert ep["pages"][0]["layout_id"] == "hand-picked" and ep["layouts"][page["id"]]["source"] == "manual"
    while ep["run"]["status"] == "paused":
        ep = resume(w, ep)
    assert ep["run"]["status"] == "done" and ep["pages"][0]["layout_id"] == "hand-picked"


def test_preflight_shows_defaults_and_counts_and_refuses_without_reading_secrets(world, monkeypatch):
    w = world
    ep = episode(w, pages=4)
    r = w.c.post(f"/comics/{ep['id']}/run-to-end/preflight", json={"input": w.input})
    assert r.status_code == 200, r.text
    pf = r.json()
    assert pf["blocking"] == [] and GEMINI_KEY not in r.text and KEY not in r.text
    assert pf["defaults"] | {} == {"candidates": 2, "detail_faces": True, "colour_match": True, "unify": True, "upscale": False,
                                   "colour_mode": "colour", "renderer": "anima"}  # fmt: skip
    # Before the panel script, the stated range per page; the estimate covers both ends.
    assert (pf["counts"]["pages"], pf["counts"]["panels_low"], pf["counts"]["panels_high"]) == (4, 12, 24)
    assert 0 < pf["estimate"]["low"] < pf["estimate"]["high"] and pf["providers"] == {"script": "gemini", "layout": "jev"}
    # Mica named: refused as it stands, never answered by Jev in its place.
    r = w.c.post(f"/comics/{ep['id']}/run-to-end/preflight", json={"input": w.input, "layout_provider": "mica"})
    assert r.json()["providers"]["layout"] == "mica" and any("Mica" in b for b in r.json()["blocking"])
    # A known-not-fit configuration never starts: no key, two candidates and no scorer, no input.
    monkeypatch.delenv("GEMINI_API_KEY")
    r = start(w, ep)
    assert r.status_code == 422 and "GEMINI_API_KEY is not set" in r.json()["detail"]
    monkeypatch.setenv("GEMINI_API_KEY", GEMINI_KEY)
    # DeepSeek chosen: its own key is the one checked.
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    r = w.c.post(f"/comics/{ep['id']}/run-to-end/preflight", json={"input": {**w.input, "provider": "deepseek"}})
    assert r.json()["providers"]["script"] == "deepseek"
    assert any("DEEPSEEK_API_KEY is not set: the script stages ask DeepSeek" in b for b in r.json()["blocking"])
    (scoring.model_dir(w.settings) / scoring.MANIFEST).unlink()
    assert "2 candidates need the scorer" in start(w, ep).json()["detail"]
    assert "nothing to run from" in start(w, ep, given=False).json()["detail"]
    assert get(w.c, ep)["run"] is None and jobs(w) == []


def test_one_run_per_episode_and_a_repeated_request_returns_it(world):
    w = world
    ep = episode(w)
    w.jev.gate.clear()  # the layout question waits: the run is active there
    rid = str(uuid.uuid4())
    first = start(w, ep, request_id=rid)
    assert first.status_code == 202
    again = start(w, ep, request_id=rid)  # the same request, even against an older revision
    assert again.status_code == 202 and again.json()["run_id"] == first.json()["run_id"]
    other = start(w, get(w.c, ep))
    assert other.status_code == 409 and "is running" in other.json()["detail"]
    end = deadline()
    while not w.jev.calls:
        assert time.monotonic() < end
        time.sleep(0.05)
    run_id = first.json()["run_id"]
    r = w.c.post(f"/comics/{ep['id']}/runs/{run_id}/cancel")
    assert r.status_code == 202 and r.json()["run"]["cancelling"]
    w.jev.gate.set()
    ep = settle(w, ep)
    assert ep["run"]["status"] == "cancelled" and ep["run"]["id"] == run_id and statuses(ep)["layout"] == "cancelled"
    # The cancel reached the layout job; what the finished stages made stays: the accepted script.
    layout_job = w.c.app.state.store.get(Job, ep["run"]["stage_runs"][3]["job_ids"][0])
    assert layout_job.status == "cancelled" and ep["script"]["panels_status"] == "accepted"
    assert ep["layouts"][ep["pages"][0]["id"]]["status"] == "cancelled"
    assert start(w, ep).status_code == 202  # a new run once none is active


def test_a_one_page_mono_run_skips_scoring_and_colour(world):
    w = world
    ep = run_to(w, episode(w, candidates=1, colour_mode="monochrome"))
    assert ep["run"]["status"] == "done", ep["run"]
    colour = next(s for s in ep["run"]["stage_runs"] if s["stage"] == "colour")
    assert colour["status"] == "done" and colour["note"] == "2 monochrome panels left as drawn" and colour["job_ids"] == []
    assert w.scorer.calls == [] and len(w.t2i.requests) == 2
    assert "comic.colour_match" not in {j.pipeline for j in jobs(w)}


def test_optional_stages_off_are_skipped(world):
    w = world
    ep = run_to(w, episode(w, candidates=1, colour_match=False, unify={"enabled": False}))
    assert ep["run"]["status"] == "done"
    assert {k: v for k, v in statuses(ep).items() if v == "skipped"} == dict.fromkeys(("colour", "unify", "upscale", "balloon_art"), "skipped")
    assert w.i2i.requests == [] and not {"comic.colour_match", "comic.unify"} & {j.pipeline for j in jobs(w)}


def test_a_moss_run_renders_every_panel_on_moss_and_reports_the_anima_only_steps_skipped(world, comic_moss_models):
    w = world
    ep = episode(w, renderer="moss")
    [lead] = w.input["lead_ids"]
    ref = upload(w.c)
    assert w.c.patch(f"/characters/{lead}", json={"references": [ref]}).status_code == 200
    ep = run_to(w, get(w.c, ep), formats=["png", "pdf", "cbz"])
    run = ep["run"]
    assert run["status"] == "done", run
    assert statuses(ep) == {**dict.fromkeys(runner.STAGES, "done"), "unify": "skipped", "upscale": "skipped", "balloon_art": "skipped"}
    stage = {s["stage"]: s for s in run["stage_runs"]}
    assert stage["unify"]["note"] == f"MOSS: {service.ANIMA_ONLY['unify']}"
    assert stage["render"]["note"] == "MOSS: 2 panels skipped Anima-only steps (listed below)"
    # Two panels, two candidates each, all on MOSS with the lead's reference; nothing on Anima.
    assert len(w.moss.requests) == 4 and {r["reference"] for r in w.moss.requests} == {ref}
    assert w.t2i.requests == w.i2i.requests == w.detail.requests == [] and len(w.scorer.calls) == 2
    skipped = [a for a in run["attention"] if "skipped on MOSS" in a["message"]]
    assert len(skipped) == 2 and not any(a["blocking"] for a in skipped)
    assert all(service.ANIMA_ONLY["detail"] in a["message"] and service.ANIMA_ONLY["unify"] in a["message"] for a in skipped)
    assert {export_of(w, ep, f)["status"] for f in ("png", "pdf", "cbz")} == {"ready"}


def test_a_moss_page_run_draws_each_page_at_once_and_runs_to_every_export(world, comic_moss_models):
    w = world
    ep = episode(w, pages=2, renderer="moss_page")
    [lead] = w.input["lead_ids"]
    ref = upload(w.c)
    assert w.c.patch(f"/characters/{lead}", json={"references": [ref]}).status_code == 200
    pre = w.c.post(f"/comics/{ep['id']}/run-to-end/preflight", json={"input": w.input, "formats": ["png"]}).json()
    assert pre["blocking"] == [] and pre["counts"]["renders"] == 2
    assert pre["estimate"]["parts"]["render"] == [2 * runner.PRIOR["moss_page"][0], 2 * runner.PRIOR["moss_page"][1]]
    assert any("MOSS page" in n for n in pre["notices"]) and any("SeedVR2 cannot run" in n for n in pre["notices"])
    ep = run_to(w, get(w.c, ep), formats=["png", "pdf"])
    run = ep["run"]
    assert run["status"] == "done", run
    assert statuses(ep) == {**dict.fromkeys(runner.STAGES, "done"), "unify": "skipped", "upscale": "skipped", "balloon_art": "skipped"}
    # One page render each, every request at the page canvas from its scaffold with the lead's reference.
    page_jobs = [j for j in jobs(w) if j.pipeline == "comic.page_render"]
    assert len(page_jobs) == 2 and len(w.moss.requests) == 2 and not [j for j in jobs(w) if j.pipeline == "comic.render"]
    assert {tuple(r["ratios"]) for r in w.moss.requests} == {("1024:1440",)} and {r["reference"] for r in w.moss.requests} == {ref}
    assert all(r["init"] is not None and r["strength"] == 0.9 for r in w.moss.requests)
    assert w.t2i.requests == w.i2i.requests == w.detail.requests == w.paint.requests == []
    # The balloons are vector, placed on the cuts by the bubble stage; each page says it was resized.
    assert all(b["mode"] == "vector" for p in ep["pages"] for b in p["bubbles"])
    messages = [a["message"] for a in run["attention"]]
    assert sum("SeedVR2 cannot run" in m for m in messages) == 2 and any("colour matching leaves them as drawn" in m for m in messages)
    assert {export_of(w, ep, f)["status"] for f in ("png", "pdf")} == {"ready"}
    # The next preflight times a page from this episode's own renders.
    assert service.page_estimate(service.state(w.c.app.state.store.get(Episode, ep["id"])))["samples"] == 2


def test_preflight_refuses_a_moss_run_without_charref(world):
    w = world
    ep = episode(w, renderer="moss")
    r = w.c.post(f"/comics/{ep['id']}/run-to-end/preflight", json={"input": w.input, "formats": ["png"]})
    assert r.status_code == 200, r.text
    assert any("moss-charref" in b and str(w.settings.loras_dir) in b for b in r.json()["blocking"])


@pytest.mark.parametrize("renderer", ["moss", "moss_page"])
def test_resume_refuses_removed_moss_dependencies_without_advancing_the_run(world, comic_moss_models, renderer):
    from studio.engine.catalogue import ENTRIES

    w = world
    ep = run_to(w, episode(w, renderer=renderer), mode="review")
    assert ep["run"]["status"] == "paused"
    (w.settings.loras_dir / ENTRIES["moss-charref"].files[0]).unlink()
    before = len(jobs(w))
    r = w.c.post(f"/comics/{ep['id']}/runs/{ep['run']['id']}/resume", json={"expected_revision": ep["revision"]})
    assert r.status_code == 422 and "moss-charref" in r.text
    assert len(jobs(w)) == before and get(w.c, ep)["run"]["status"] == "paused"


def test_none_takes_the_generated_layout(world):
    w = world
    w.jev.replies.append(reply("NONE"))
    ep = run_to(w, episode(w, candidates=1))
    assert ep["run"]["status"] == "done", ep["run"]
    assert ep["pages"][0]["layout_id"].startswith("gen-") and ep["layouts"][ep["pages"][0]["id"]]["status"] == "accepted"


# --- failures, cancel, restart


def test_a_failed_render_stops_at_its_panel_and_resume_renders_only_it(world):
    w = world
    w.t2i.fail_at = 2  # the second panel's first candidate: CUDA OOM
    ep = run_to(w, episode(w))
    run = ep["run"]
    second = sorted(ep["pages"][0]["panels"], key=lambda p: p["order"])[1]["id"]
    assert run["status"] == "stopped" and run["current_stage"] == "render"
    [stop] = [a for a in run["attention"] if a["blocking"]]
    assert stop["target"] == second and "page 1, panel 2 failed" in stop["message"] and "out of memory" in stop["message"]
    assert len(w.t2i.requests) == 3  # never tried again on its own
    ep = resume(w, ep)
    assert ep["run"]["status"] == "done", ep["run"]
    assert len(w.t2i.requests) == 5 and ep["run"]["attention"] == [a for a in ep["run"]["attention"] if not a["blocking"]]


def test_a_provider_failure_stops_at_its_stage_within_the_clients_retries(world):
    w = world
    ep = episode(w, candidates=1)
    w.answers.clear()  # Gemini answers 500 to every call
    ep = run_to(w, ep)
    assert ep["run"]["status"] == "stopped" and ep["run"]["current_stage"] == "beats"
    assert "the beats failed" in ep["run"]["error"]
    assert len(w.gemini.calls) == 3  # the client's two retries, none added by the runner
    w.answers += script_answers(1)
    ep = resume(w, ep)
    assert ep["run"]["status"] == "done", ep["run"]


def test_cancel_after_a_saved_candidate_and_resume_reuses_it(world):
    w = world
    w.t2i.after.clear()  # the first candidate is saved, then the job holds
    ep = episode(w)
    assert start(w, ep).status_code == 202
    end = deadline()
    while not w.c.get(f"/comics/{ep['id']}/assets").json():  # the first candidate saved
        assert time.monotonic() < end
        time.sleep(0.05)
    ep = get(w.c, ep)
    assert w.c.post(f"/comics/{ep['id']}/runs/{ep['run']['id']}/cancel").status_code == 202
    w.t2i.after.set()
    ep = settle(w, ep)
    assert ep["run"]["status"] == "cancelled" and statuses(ep)["render"] == "cancelled"
    assert len(w.t2i.requests) == 1
    ep = resume(w, ep)
    assert ep["run"]["status"] == "done", ep["run"]
    assert len(w.t2i.requests) == 4  # the saved candidate reused: one more for its panel, two for the next


def test_a_restart_marks_the_run_interrupted_and_resume_submits_only_what_is_missing(world):
    w = world
    w.t2i.hold_at = 2  # the second panel's first candidate waits
    ep = episode(w)
    assert start(w, ep).status_code == 202
    end = deadline()
    while len(w.t2i.requests) < 3:
        assert time.monotonic() < end
        time.sleep(0.05)
    threading.Timer(0.5, w.t2i.held.set).start()
    w.c.__exit__(None, None, None)  # the app stops under the run
    with TestClient(w.app(), base_url="http://127.0.0.1") as c:
        w.c = c
        ep = get(c, ep)
        assert ep["run"]["status"] == "interrupted" and statuses(ep)["render"] == "interrupted"
        first = min(ep["pages"][0]["panels"], key=lambda p: p["order"])["id"]
        assert ep["panels"][first]["status"] == "review"  # the completed panel stays
        w.t2i.hold_at = None
        ep = resume(w, ep)
        assert ep["run"]["status"] == "done", ep["run"]
        assert len(w.t2i.requests) == 5  # only the second panel's two candidates again


# --- edits between runs


def test_an_edit_reruns_only_what_it_staled_and_a_line_edit_reexports_with_no_job(world):
    w = world
    ep = run_to(w, episode(w, candidates=1), formats=["png", "cbz"])
    assert ep["run"]["status"] == "done"
    renders, before = len(w.t2i.requests), len(jobs(w))
    # A final line edited: the next run places and letters it again and exports, with no job.
    panel = sorted(ep["pages"][0]["panels"], key=lambda p: p["order"])[1]
    panel["lines"][0]["text"] = "다시 만나서 반가워."
    ep = save(w.c, ep).json()
    ep = run_to(w, ep, formats=["png", "cbz"])
    assert ep["run"]["status"] == "done", ep["run"]
    assert [j.pipeline for j in jobs(w)[before:]] == [] and len(w.t2i.requests) == renders
    assert ep["run"]["actual_metrics"]["jobs"] == []
    # A panel's prompt edited: only that panel renders again.
    panel = next(p for p in ep["pages"][0]["panels"] if p["id"] == panel["id"])
    panel["prompt"] += ", umbrella"
    ep = save(w.c, ep).json()
    ep = run_to(w, ep, formats=["png"])
    assert ep["run"]["status"] == "done", ep["run"]
    assert len(w.t2i.requests) == renders + 1 and w.t2i.requests[-1]["prompt"].count("umbrella") == 1


def test_reopen_pauses_at_the_gate_and_reset_puts_the_layout_back(world):
    w = world
    ep = run_to(w, episode(w, candidates=1))
    page = ep["pages"][0]
    run_id = ep["run"]["id"]
    reopened = w.c.post(f"/comics/{ep['id']}/runs/{run_id}/stages/layout/reopen", json={"expected_revision": ep["revision"]})
    assert reopened.status_code == 200, reopened.text
    ep = reopened.json()
    assert ep["run"]["status"] == "paused" and ep["run"]["current_stage"] == "layout"
    assert ep["layouts"][page["id"]]["status"] == "review"
    jobs_before = len(jobs(w))
    ep = resume(w, ep)
    assert ep["run"]["status"] == "done" and ep["layouts"][page["id"]]["status"] == "accepted"
    assert len(jobs(w)) == jobs_before  # nothing was stale: Continue only accepted again
    r = w.c.post(f"/comics/{ep['id']}/runs/{run_id}/stages/layout/reset", json={"expected_revision": ep["revision"]})
    assert r.status_code == 200, r.text
    assert r.json()["pages"][0]["layout_id"] != page["layout_id"]
    r = w.c.post(f"/comics/{ep['id']}/runs/{run_id}/stages/colour/reset", json={"expected_revision": r.json()["revision"]})
    assert r.status_code == 422


# --- edits while a run works, and the guards around it (review round 1)


def second_panel(ep) -> dict:
    return sorted(ep["pages"][0]["panels"], key=lambda p: p["order"])[1]


def test_an_edit_while_balloons_are_placed_renders_again_before_exporting(world):
    w = world
    w.faces.gate.clear()  # balloon placement waits in its detection
    ep = episode(w, candidates=1, colour_match=False, unify={"enabled": False})
    assert start(w, ep).status_code == 202
    assert w.faces.entered.wait(PATIENCE)
    ep = get(w.c, ep)
    second_panel(ep)["prompt"] += ", umbrella"
    ep = save(w.c, ep).json()
    w.faces.gate.set()
    ep = settle(w, ep)
    assert ep["run"]["status"] == "done", ep["run"]
    # The stale panel rendered again before anything was exported, and the export is of the episode as it ended.
    assert len(w.t2i.requests) == 3 and "umbrella" in w.t2i.requests[-1]["prompt"]
    assert all(v["status"] == "accepted" for v in ep["panels"].values())
    assert not export_of(w, ep, "png")["stale"]


def test_an_edit_while_exporting_exports_every_format_again_from_one_revision(world, monkeypatch):
    w = world
    entered, release, real = threading.Event(), threading.Event(), export.write

    async def held(store, data_dir, job):
        if not entered.is_set():  # the first format waits after its snapshot
            entered.set()
            await asyncio.to_thread(release.wait, 10)
        await real(store, data_dir, job)

    monkeypatch.setattr(export, "write", held)
    ep = episode(w, candidates=1)
    assert start(w, ep, formats=["png", "cbz"]).status_code == 202
    assert entered.wait(PATIENCE)
    ep = get(w.c, ep)
    second_panel(ep)["lines"][0]["text"] = "다시 만나서 반가워."
    ep = save(w.c, ep).json()
    release.set()
    ep = settle(w, ep)
    assert ep["run"]["status"] == "done", ep["run"]
    made = [export_of(w, ep, f) for f in ("png", "cbz")]  # both of the episode as it ended
    assert [(e["status"], e["stale"]) for e in made] == [("ready", False), ("ready", False)], made


def test_a_balloon_collision_stops_the_run_at_the_balloons_until_it_is_moved(world):
    w = world
    ep = run_to(w, episode(w, candidates=1), mode="review")
    while ep["run"]["current_stage"] != "bubbles":
        ep = resume(w, ep)
    b = ep["pages"][0]["bubbles"][0]
    b.update(box={**b["box"], "x": 0.3, "y": 0.0, "w": 0.2, "h": 0.04}, position_locked=True)  # above its frame, kept there
    ep = resume(w, save(w.c, ep).json())
    assert ep["run"]["status"] == "stopped" and ep["run"]["current_stage"] == "bubbles", ep["run"]
    [stop] = [a for a in ep["run"]["attention"] if a["blocking"]]
    assert "covers a face or another balloon" in stop["message"] and statuses(ep)["export"] == "pending"
    ep["pages"][0]["bubbles"][0]["position_locked"] = False  # placed again, freely
    ep = resume(w, save(w.c, ep).json())
    while ep["run"]["status"] == "paused":
        ep = resume(w, ep)
    assert ep["run"]["status"] == "done", ep["run"]


def test_a_changed_situation_is_refused_once_beats_exist(world):
    w = world
    ep = run_to(w, episode(w, candidates=1))
    assert ep["run"]["status"] == "done"
    w.input = {**w.input, "situation": "전혀 다른 이야기: 눈 오는 밤의 기차역."}
    r = start(w, get(w.c, ep))
    assert r.status_code == 422 and "differ from the ones these beats were written from" in r.json()["detail"]
    pf = w.c.post(f"/comics/{ep['id']}/run-to-end/preflight", json={"input": w.input}).json()
    assert any("differ" in b for b in pf["blocking"]) and get(w.c, ep)["run"]["id"] == ep["run"]["id"]


def test_reopen_and_reset_of_an_earlier_run_wait_for_the_active_one(world):
    w = world
    ep = run_to(w, episode(w, candidates=1))
    first = ep["run"]["id"]
    ep = run_to(w, ep, mode="review")  # nothing left to do but the balloons gate
    assert ep["run"]["status"] == "paused" and ep["run"]["current_stage"] == "bubbles" and ep["run"]["id"] != first
    for action in ("reopen", "reset"):
        r = w.c.post(f"/comics/{ep['id']}/runs/{first}/stages/layout/{action}", json={"expected_revision": ep["revision"]})
        assert r.status_code == 409 and "paused" in r.json()["detail"], r.text
    assert w.c.post(f"/comics/{ep['id']}/runs/{ep['run']['id']}/cancel").status_code == 202
    ep = get(w.c, ep)
    r = w.c.post(f"/comics/{ep['id']}/runs/{first}/stages/layout/reopen", json={"expected_revision": ep["revision"]})
    assert r.status_code == 200, r.text
    assert r.json()["run"]["id"] == first and r.json()["run"]["status"] == "paused"  # the episode's run again


def test_a_generated_layout_pauses_at_the_layout_gate_in_review(world):
    w = world
    ep = run_to(w, episode(w, per_page=1, candidates=1), mode="review")
    paused = []
    while ep["run"]["status"] == "paused":
        paused.append(ep["run"]["current_stage"])
        if paused[-1] == "layout":  # its frames shown before any GPU work
            assert ep["pages"][0]["layout_id"].startswith("gen-") and w.t2i.requests == []
        ep = resume(w, ep)
    assert paused == ["beats", "pages", "panels", "layout", "render", "bubbles"]
    assert ep["run"]["status"] == "done", ep["run"]
    r = w.c.post(f"/comics/{ep['id']}/runs/{ep['run']['id']}/stages/layout/reset", json={"expected_revision": ep["revision"]})
    assert r.status_code == 200 and r.json()["pages"][0]["layout_id"] is None


# --- review round 2


@pytest.mark.parametrize("regenerated", ["written", "failed"])
def test_the_split_follows_the_input_the_current_beats_were_written_from(world, regenerated):
    """Beats generated again at the gate with four pages and another model: Continue splits four pages
    with that model. A regeneration that failed wrote nothing, so the split keeps the run's one page."""
    w = world
    ep = run_to(w, episode(w, candidates=1), mode="review")
    assert ep["run"]["current_stage"] == "beats"
    model = GEMINI_MODELS[-1]
    w.answers[:] = script_answers(4) if regenerated == "written" else []  # nothing to answer: the regeneration fails
    body = {"expected_revision": ep["revision"], "request_id": str(uuid.uuid4()), "stage": "beats",
            "input": {**w.input, "page_count": 4, "model": model}}  # fmt: skip
    r = w.c.post(f"/comics/{ep['id']}/runs", json=body)
    assert r.status_code == 202, r.text
    end = deadline()
    while get(w.c, ep)["script"]["beats_run"]["status"] == "running":
        assert time.monotonic() < end
        time.sleep(0.05)
    if regenerated == "failed":
        w.answers[:] = script_answers(1)[1:]
    ep = resume(w, get(w.c, ep))
    assert ep["run"]["status"] == "paused" and ep["run"]["current_stage"] == "pages", ep["run"]
    split_in = ep["script"]["split_run"]["input"]
    want = (4, model) if regenerated == "written" else (1, w.input.get("model"))
    assert (split_in["page_count"], split_in["model"]) == want and len(ep["script"]["split"]["pages"]) == want[0]


def test_a_balloon_moved_while_its_artwork_is_drawn_is_drawn_again_where_it_is(world):
    w = world
    ep = run_to(w, episode(w, candidates=1, colour_match=False, unify={"enabled": False}), mode="review")
    while ep["run"]["current_stage"] != "bubbles":
        ep = resume(w, ep)
    ep["pages"][0]["bubbles"][0]["mode"] = "generated"
    ep = save(w.c, ep).json()
    w.paint.gate.clear()  # the artwork waits in its inpaint
    r = w.c.post(f"/comics/{ep['id']}/runs/{ep['run']['id']}/resume", json={"expected_revision": ep["revision"]})
    assert r.status_code == 202, r.text
    assert w.paint.asked.wait(PATIENCE)
    ep = get(w.c, ep)
    b = ep["pages"][0]["bubbles"][0]
    b.update(box={**b["box"], "x": b["box"]["x"] + 0.01}, position_locked=True)  # moved by hand, still clear
    ep = save(w.c, ep).json()
    w.paint.gate.set()
    ep = settle(w, ep)
    assert ep["run"]["status"] == "done", ep["run"]
    # The first artwork was dropped as stale; the balloon was drawn again where it is now.
    assert len(w.paint.requests) == 2 and ep["pages"][0]["bubbles"][0]["generated"] is not None
    assert not [a for a in ep["run"]["attention"] if "artwork failed" in a["message"]]
