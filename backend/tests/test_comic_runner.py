"""Run to end over the real hybrid recipe and synthetic model/provider transports: gates,
stale edits, cancellation, restart, step recovery and 1/4/16-page exports."""

import asyncio
import io
import json
import threading
import time
import uuid
import zipfile
from types import SimpleNamespace

import pytest
from conftest import PATIENCE, deadline, person_hybrid_pipelines, wait_for
from fastapi.testclient import TestClient
from PIL import Image
from pypdf import PdfReader
from test_characters import upload
from test_comic import FakeDetail, FakeI2I, FakeT2I, get, new_episode, render_panel, save
from test_comic_bubbles import BalloonInpaint, Bodies, Faces
from test_comic_candidates import Scorer, install_scorer
from test_comic_choice import KEY, Jev, reply
from test_comic_layouts import SIDE, STACK, small_library
from test_comic_script import PROSE, SCENES, SITUATION, answer, character, pnl, split_answer
from test_comic_script import page as split_page
from test_expand import FakeServer, completion

from studio.api.app import create_app
from studio.comic import choice, export, hybrid, runner, scoring, script
from studio.comic import layouts as L
from studio.comic.models import turns
from studio.engine.llm import Expander
from studio.engine.registry import ModelRegistry
from studio.jobs.store import Episode, Job
from studio.pipelines.base import Output, registry
from studio.recipes.comic import (
    ComicBalloonArt,
    ComicBalloonComposite,
    ComicBalloonCrop,
    ComicBeats,
    ComicBubbles,
    ComicColour,
    ComicColourMatch,
    ComicLayout,
    ComicPages,
    ComicPanels,
    ComicUnify,
)
from studio.settings import GEMINI_MODELS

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


class HybridPaint(BalloonInpaint):
    def __init__(self):
        super().__init__()
        self.reference_requests = []

    def run(self, req, ctx):
        if req.snapref is not None:
            self.reference_requests.append(req.model_dump())
            ctx.check_cancel()
            with Image.open(req._source.path) as im:image=im.convert('RGB')
            return [Output(image=image,seed=req.seed,params=req.model_dump(),parents=[req.source,req.mask])]
        return super().run(req,ctx)


@pytest.fixture
def world(tmp_path, monkeypatch, settings, comic_hybrid_models):
    monkeypatch.setenv("GEMINI_API_KEY", GEMINI_KEY)
    monkeypatch.setenv(choice.KEY, KEY)
    monkeypatch.setattr(scoring, "SIZES", dict.fromkeys(scoring.SIZES, 0))  # install_scorer's files are empty
    monkeypatch.setattr(runner, "POLL", 0.02)
    lib = small_library(tmp_path, SIDE, STACK)
    monkeypatch.setattr(L, "library", lambda: lib)
    w = type("World", (), {})()
    w.answers = []  # Gemini's contents, in turn

    def gemini(path, body):
        if script.SPOKEN[:20] in str(body["messages"][0]["content"]):  # the dialogue pass: nothing rewritten
            return 200, completion('{"lines": []}')
        if not w.answers:
            return 500, {"error": {"message": "no answer queued"}}
        return 200, completion(w.answers.pop(0))

    w.gemini = FakeServer(gemini)
    w.jev, w.t2i, w.i2i, w.detail, w.scorer, w.paint = AnyJev(), T2I(), FakeI2I(), FakeDetail(), Scorer(), HybridPaint()
    w.settings = settings
    install_scorer(w.settings)
    expander = Expander(w.settings, gemini_url=w.gemini.url + "/")
    faces, bodies = HeldFaces([((0.62, 0.3, 0.78, 0.55), 0.9)]), Bodies([((0.55, 0.25, 0.85, 1.0), 0.9)])
    w.faces = faces
    hybrid_pipelines = person_hybrid_pipelines(w.settings,w.t2i)
    w.hybrid_faces = HeldFaces([((.56,.1,.72,.27),.95)])
    next(p for p in hybrid_pipelines if p.name=='comic.hybrid').faces = w.hybrid_faces
    w.app = lambda: create_app(w.settings, registry(
        ComicBeats(expander), ComicPages(expander), ComicPanels(expander), ComicLayout(w.jev.transport),
        *(p for p in hybrid_pipelines if p.name!='inpaint.anima'), w.i2i, w.detail, ComicColour(), ComicColourMatch(),
        ComicUnify(), ComicBubbles(faces, bodies), ComicBalloonArt(w.settings.data_dir), ComicBalloonCrop(), ComicBalloonComposite(),
        w.paint), ModelRegistry({}), expander, tagger=SimpleNamespace(available=False))  # fmt: skip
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
    w.c.patch(f'/characters/{lead}',json={'references':[upload(w.c)]})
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
    # A serialized episode includes every page and four exports, not one background job. One PATIENCE
    # per two pages: alone, the run to the end took 31, 158 and 953 s for 1, 4 and 16 pages (main: 171 s
    # for 4), and in the full suite the 4-page run passed 300 s while still exporting.
    budget = PATIENCE * max(1, (len(ep['pages']) + 1) // 2)
    end = time.monotonic() + budget
    def current():
        return runner.latest(w.c.app.state.store.get(Episode,ep['id']))
    while True:
        run = w.c.portal.call(current)
        if run and run["status"] != "running":
            return get(w.c, ep)
        if time.monotonic() > end:
            raise AssertionError(f"test timeout after {budget:g} s: the run never settled: {run}")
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
    return [j for j in w.c.app.state.store.jobs("queued", "running", "done", "failed", "cancelled") if j.pipeline.startswith('comic.')]


def export_of(w, ep, fmt) -> dict:
    eid = next(s for s in ep["run"]["stage_runs"] if s["stage"] == "export")["exports"][fmt]
    return w.c.get(f"/comics/{ep['id']}/exports/{eid}").json()


def fetch(w, st, k=0) -> bytes:
    r = w.c.get(st["files"][k]["download_url"])
    assert r.status_code == 200, r.text
    return r.content


# --- the whole sequence


@pytest.mark.parametrize('pages',[1,4,16])
def test_waiting_for_a_stalled_episode_remains_bounded(monkeypatch,pages):
    clock=[0]
    def advance(_):clock[0]+=1
    monkeypatch.setattr(__name__+'.time',SimpleNamespace(monotonic=lambda:clock[0],sleep=advance))
    monkeypatch.setattr(__name__+'.PATIENCE',2)
    w=SimpleNamespace(c=SimpleNamespace(portal=SimpleNamespace(call=lambda fn:{'status':'running'})))
    with pytest.raises(AssertionError,match='the run never settled'):
        settle(w,{'id':'synthetic','pages':[{} for _ in range(pages)]})
    assert 2<=clock[0]<=pages*2+2


@pytest.mark.parametrize("pages", [1, 4, 16])
def test_run_to_end_goes_from_the_situation_through_every_export(world, pages, monkeypatch):
    w = world
    # 16 pages: schema, export and navigation with synthetic art, one unscored candidate a panel.
    bounded = {"candidates": 1, "unify": {"enabled": False}} if pages == 16 else {}
    ep = episode(w, pages, per_page=1 if pages == 16 else 2, **bounded)
    submitted = []
    queue = w.c.app.state.queue
    real = queue.submit
    queue.submit = lambda *a, **k: submitted.append(threading.get_ident()) or real(*a, **k)
    reads=[];read=get
    def read_episode(client, target):
        reads.append(target['id']);return read(client,target)
    monkeypatch.setattr(__name__+'.get',read_episode)
    ep = run_to(w, ep, formats=ALL)
    assert reads==[ep['id']], 'waiting must not repeatedly rebuild the complete editor document'
    run = ep["run"]
    assert run["status"] == "done", run
    assert statuses(ep) == {**dict.fromkeys(runner.STAGES, "done"),
                            **dict.fromkeys(('colour','unify','upscale','balloon_art'),'skipped')}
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
    assert {j.pipeline for j in jobs(w)} >= {"comic.beats", "comic.pages", "comic.panels", *asked, "comic.hybrid"}
    assert all(j.status == "done" for j in jobs(w))
    renders = len(w.t2i.requests)
    assert renders == pages and w.scorer.calls == []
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


@pytest.mark.parametrize('intent',['raster','scene'])
def test_run_to_end_reprocesses_accepted_perimeter_changes_without_generation(world,monkeypatch,intent):
    import numpy as np
    from PIL import ImageDraw
    from test_comic_hybrid_api import mark_perimeters

    w=world;moss=w.c.app.state.queue.pipelines['t2i.moss'];original=moss.run
    def outlined(req,ctx):
        for out in original(req,ctx):
            out.image=Image.new('RGB',out.image.size,(140,160,180))
            ImageDraw.Draw(out.image).rectangle((0,0,out.image.width-1,out.image.height-1),outline='black',width=3)
            yield out
    monkeypatch.setattr(moss,'run',outlined)
    ep=run_to(w,episode(w,pages=1,per_page=1),formats=('png',))
    assert ep['run']['status']=='stopped' and ep['run']['current_stage']=='render'
    ep=resume(w,mark_perimeters(w.c,ep,intent))
    assert ep['run']['status']=='done',ep['run']
    old=ep['pages'][0]['panels'][0]
    assert ep['panels'][old['id']]['status']=='accepted'
    source=old['edge_source'];old_image=old['image_id']
    old['edge_intent']='scene' if intent=='raster' else 'raster'
    ep=save(w.c,ep).json()
    assert runner.render_todo(w.c.app.state.store.get(Episode,ep['id']))==[(old['id'],'resume')]
    draws=len(w.t2i.requests);corrections=len(w.paint.reference_requests)
    def no_generation(*args,**kwargs):raise AssertionError('Reclassification must not redraw or correct retained artwork')
    monkeypatch.setattr(moss,'run',no_generation)
    monkeypatch.setattr(w.paint,'run',no_generation)
    ep=run_to(w,ep,formats=('png',))
    assert ep['run']['status']=='done',ep['run']
    panel=ep['pages'][0]['panels'][0]
    assert ep['panels'][panel['id']]['status']=='accepted'
    assert panel['edge_source']==source and panel['image_id']!=old_image
    assert len(w.t2i.requests)==draws==1 and len(w.paint.reference_requests)==corrections
    pixels=np.asarray(Image.open(io.BytesIO(w.c.get(f"/artifacts/{panel['image_id']}/file").content)).convert('RGB'))
    if panel['edge_intent']=='raster':
        assert np.all(pixels==[140,160,180])
    else:
        assert pixels.shape[:2]==(1440,1024) and np.all(pixels[0]==0) and np.all(pixels[:,-1]==0)
    assert runner.render_todo(w.c.app.state.store.get(Episode,ep['id']))==[]
    exported=export_of(w,ep,'png');assert exported['status']=='ready'
    assert Image.open(io.BytesIO(fetch(w,exported))).size==(1702,2400)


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
    assert pf["defaults"] | {} == {"candidates": 1, "detail_faces": False, "colour_match": False, "unify": False, "upscale": False,
                                   "colour_mode": "colour", "renderer": "hybrid"}  # fmt: skip
    # Before the panel script, the stated range per page; the estimate covers both ends.
    assert (pf["counts"]["pages"], pf["counts"]["panels_low"], pf["counts"]["panels_high"]) == (4, 12, 24)
    assert 0 < pf["estimate"]["low"] < pf["estimate"]["high"] and pf["providers"] == {"script": "gemini", "layout": "jev"}
    # Mica named: refused as it stands, never answered by Jev in its place.
    r = w.c.post(f"/comics/{ep['id']}/run-to-end/preflight", json={"input": w.input, "layout_provider": "mica"})
    assert r.json()["providers"]["layout"] == "mica" and any("Mica" in b for b in r.json()["blocking"])
    # Missing provider credentials and missing input never queue work.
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
    assert w.c.post(f"/comics/{ep['id']}/run-to-end/preflight", json={"input": w.input}).json()['blocking'] == []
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
    assert colour["status"] == "skipped" and 'shared background palette' in colour['note'] and colour["job_ids"] == []
    assert w.scorer.calls == [] and len(w.t2i.requests) == 1
    assert "comic.colour_match" not in {j.pipeline for j in jobs(w)}


def test_optional_stages_off_are_skipped(world):
    w = world
    ep = run_to(w, episode(w, candidates=1, colour_match=False, unify={"enabled": False}))
    assert ep["run"]["status"] == "done"
    assert {k: v for k, v in statuses(ep).items() if v == "skipped"} == dict.fromkeys(("colour", "unify", "upscale", "balloon_art"), "skipped")
    assert w.i2i.requests == [] and not {"comic.colour_match", "comic.unify"} & {j.pipeline for j in jobs(w)}


def test_preflight_refuses_a_moss_run_without_charref(world):
    from studio.engine.catalogue import ENTRIES
    w = world
    ep = episode(w, renderer="moss")
    (w.settings.loras_dir / ENTRIES['moss-charref'].files[0]).unlink()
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


def test_a_failed_composition_stops_at_its_page_and_resume_renders_only_it(world):
    w = world
    w.t2i.fail_at = 1  # the second page's composition: CUDA OOM
    ep = run_to(w, episode(w, pages=2))
    run = ep["run"]
    second = min(ep["pages"][1]["panels"], key=lambda p: p["order"])["id"]
    assert run["status"] == "stopped" and run["current_stage"] == "render"
    [stop] = [a for a in run["attention"] if a["blocking"]]
    # Redraws left: the runner's stop says what both buttons do now, then the failure's own reason.
    assert stop["target"] == second and stop["message"].startswith(
        "2쪽에서 멈췄습니다. '다시 시도'를 누르면 저장된 그림부터 이어서 그립니다. 인물이 맞지 않는 칸은 그 칸만 다시 그립니다. "
        "'다시 그리기'를 누르면 쪽 전체를 새로 그립니다. (") and "out of memory" in stop["message"]
    assert len(w.t2i.requests) == 2  # never tried again on its own
    ep = resume(w, ep)
    assert ep["run"]["status"] == "done", ep["run"]
    assert len(w.t2i.requests) == 3 and ep["run"]["attention"] == [a for a in ep["run"]["attention"] if not a["blocking"]]


def _stopped_page(people: int, width: float, height: float = .9):
    """A one-panel hybrid page whose frame is `width` by `height` of the page and draws `people` leads."""
    from studio.comic.models import Page, Panel, rect

    return Page(index=0, side="right", panels=[Panel(polygon=rect(.05, .05, width, height), leads=list(range(1, people + 1)))])


def _page_run(attempts: list[dict]) -> dict:
    return {"hybrid": {"analysis": {"panels": [{"id": "a", "attempts": attempts}]}}}


def test_hybrid_stop_with_redraws_left_says_retry_redraws_only_the_failed_frame():
    text = runner.hybrid_stop(_stopped_page(2, .9, .4), _page_run([{"attempt": 0, "review": "two people for one"}]))
    assert text == ("1쪽에서 멈췄습니다. '다시 시도'를 누르면 저장된 그림부터 이어서 그립니다. "
                    "인물이 맞지 않는 칸은 그 칸만 다시 그립니다. '다시 그리기'를 누르면 쪽 전체를 새로 그립니다.")


def test_hybrid_stop_with_frame_redraws_spent_says_retry_only_rechecks():
    spent = [{"attempt": i, "review": "two people for one"} for i in range(hybrid.FRAME_REDRAWS + 1)]
    text = runner.hybrid_stop(_stopped_page(2, .9, .4), _page_run(spent))
    assert text.startswith(f"1쪽에서 멈췄습니다. 1번째 칸을 {hybrid.FRAME_REDRAWS}번 다시 그렸습니다. 그래도 인물이 맞지 않습니다. ")
    assert "그 칸은 더 그리지 않습니다." in text and text.endswith("'다시 그리기'를 누르면 쪽 전체를 새로 그립니다.")
    # A frame that passed on its last redraw is not spent.
    passed = [*spent[:-1], {"attempt": hybrid.FRAME_REDRAWS}]
    assert "더 그리지 않습니다" not in runner.hybrid_stop(_stopped_page(2, .9, .4), _page_run(passed))


def test_hybrid_stop_on_a_too_narrow_frame_says_draw_is_refused_until_another_layout():
    page = _stopped_page(2, .3)
    assert L.cramped(page)  # the editor's Draw refuses it too
    spent = [{"attempt": i, "review": "x"} for i in range(hybrid.FRAME_REDRAWS + 1)]
    for page_run in (_page_run([]), _page_run(spent)):  # refusal comes first
        assert runner.hybrid_stop(page, page_run) == (
            "1쪽에서 멈췄습니다. 두 사람이 들어갈 칸이 너무 좁습니다. '다시 시도'를 누르면 저장된 그림부터 이어서 그립니다. "
            "'다시 그리기'는 지금 막혀 있습니다. 먼저 '이 쪽 › 레이아웃 고르기'에서 다른 레이아웃을 고르세요.")


def test_a_stopped_page_whose_draw_is_refused_says_choose_another_layout(world, monkeypatch):
    # The run's stop asks hybrid_service.cramped of the stopped page; the run's own preflight and Draw keep the real one.
    w = world
    asked = []
    monkeypatch.setattr(runner, "hybrid_service", SimpleNamespace(
        cramped=lambda page: asked.append(page.index) or [f"Page {page.index + 1}: too small"]))
    w.t2i.fail_at = 0  # the page's composition: CUDA OOM
    ep = run_to(w, episode(w))
    [stop] = [a for a in ep["run"]["attention"] if a["blocking"]]
    assert asked == [0]
    assert stop["message"].startswith(
        "1쪽에서 멈췄습니다. 그리기에는 칸이 너무 작습니다. '다시 시도'를 누르면 저장된 그림부터 이어서 그립니다. "
        "'다시 그리기'는 지금 막혀 있습니다. 먼저 '이 쪽 › 레이아웃 고르기'에서 다른 레이아웃을 고르세요. (")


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
    # The composition saved (its scaffold is saved before it)
    while not any(a["pipeline"] == "t2i.moss" for a in w.c.get(f"/comics/{ep['id']}/assets").json()):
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
    assert len(w.t2i.requests) == 1  # the saved composition is reused for both panels


def test_repeated_resume_keeps_validated_masks_and_never_repeats_reference_corrections(world, monkeypatch):
    w = world
    ep = run_to(w, episode(w))
    assert ep['run']['status'] == 'done', ep['run']
    images = [p['image_id'] for p in ep['pages'][0]['panels']]
    requests = len(w.paint.reference_requests)
    assert requests == 2
    recipe = w.c.app.state.queue.pipelines['comic.hybrid']
    def unstable_detection(*args, **kwargs):
        raise AssertionError('validated segmentation must survive numerical drift on a repeated detector call')
    monkeypatch.setattr(recipe.bodies, 'persons', unstable_detection)
    monkeypatch.setattr(recipe.bodies, 'raw', unstable_detection)
    for _ in range(2):
        r = render_panel(w.c, ep, count=None, resume=True)
        assert r.status_code == 202, r.text
        job = wait_for(w.c, r.json()['job_id'], 'done', 'failed', 'cancelled')
        assert job['status'] == 'done', job['error']
        ep = get(w.c, ep)
        assert [p['image_id'] for p in ep['pages'][0]['panels']] == images
    assert len(w.t2i.requests) == 1 and len(w.paint.reference_requests) == requests


def test_saved_segmentation_does_not_bypass_current_frame_safety(world,monkeypatch):
    w=world;ep=run_to(w,episode(w))
    assert ep['run']['status']=='done',ep['run']
    images=[p['image_id'] for p in ep['pages'][0]['panels']]
    corrections=len(w.paint.reference_requests)
    def unsafe(*args,**kwargs):
        raise hybrid.Review('artwork crosses a white gutter; its head and clothing cannot be corrected in one frame')
    monkeypatch.setattr(hybrid,'frame_polygons',unsafe)
    result=render_panel(w.c,ep,count=None,resume=True)
    assert result.status_code==202,result.text
    job=wait_for(w.c,result.json()['job_id'],'done','failed','cancelled')
    assert job['status']=='done',job['error']
    ep=get(w.c,ep)
    assert all(p['snapshot']['hybrid']['phase']=='review' for p in ep['panels'].values())
    assert 'head and clothing' in next(iter(ep['panels'].values()))['snapshot']['hybrid']['review']
    assert len(w.t2i.requests)==1+hybrid.PAGE_REDRAWS
    assert len(w.paint.reference_requests)==corrections
    assert all(w.c.get(f'/artifacts/{id}').status_code==200 for id in images)


def test_partial_segmentation_resume_keeps_the_saved_init_choice(world,monkeypatch):
    from studio.engine.tagger import Tag

    w=world;recipe=w.c.app.state.queue.pipelines['comic.hybrid']
    persons=recipe.bodies.persons;detections=[]
    def detect(im):
        detections.append(im.size);return [] if len(detections)==1 else persons(im)
    monkeypatch.setattr(recipe.bodies,'persons',detect)
    tag=recipe.tagger.tag;failing=[True]
    def identify(im):return [Tag('long_hair',0,.9)] if failing[0] else tag(im)
    monkeypatch.setattr(recipe.tagger,'tag',identify)
    ep=run_to(w,episode(w))
    # Every drawing whose people pass but are not identified is redrawn, then the page stops.
    assert ep['run']['status']=='stopped' and 'uniquely identify' in ep['run']['error']
    assert f"1번째 칸을 {hybrid.FRAME_REDRAWS}번 다시 그렸습니다." in ep['run']['error']  # read from the run's saved attempts
    assert len(w.t2i.requests)==1+hybrid.FRAME_REDRAWS and not w.paint.reference_requests
    first=min(ep['pages'][0]['panels'],key=lambda p:p['order'])['id']
    raw=ep['panels'][first]['snapshot']['hybrid']['raw']
    assert ep['panels'][first]['snapshot']['hybrid']['init_source']==raw
    attempts=ep['panels'][first]['snapshot']['hybrid']['attempts']
    assert all(a['failed']=='cast' for a in attempts[1:])
    seconds=attempts[1]['seconds']
    failing[0]=False
    ep=resume(w,ep)
    assert ep['run']['status']=='done',ep['run']
    assert len(w.t2i.requests)==1+hybrid.FRAME_REDRAWS
    assert ep['panels'][first]['snapshot']['hybrid']['init_source']==raw
    assert ep['panels'][first]['snapshot']['hybrid']['attempts'][1]['seconds']==seconds


@pytest.mark.parametrize('separator',['\n','\r\n','\n\n'])
def test_frame_redraw_keeps_the_complete_multiline_scene(world,monkeypatch,separator):
    w=world;recipe=w.c.app.state.queue.pipelines['comic.hybrid']
    persons=recipe.bodies.persons;calls=[]
    def detect(im):
        calls.append(im.size);return [] if len(calls)==1 else persons(im)
    monkeypatch.setattr(recipe.bodies,'persons',detect)
    ep=episode(w)
    script=json.loads(w.answers[-1])
    # A panel is drawn from its prose (hybrid.scene_prompt); its camera still comes from its tags.
    script['panels'][0]['visual_tags']='window, below'
    script['panels'][0]['prose']=f'window scene{separator}holding a cup. '+PROSE
    script['panels'][1]['prose']='garden scene with a bench. '+PROSE
    w.answers[-1]=json.dumps(script,ensure_ascii=False)
    ep=run_to(w,ep)
    assert ep['run']['status']=='done',ep['run']
    assert len(w.t2i.requests)==2
    composition,redraw=w.t2i.requests
    for request in (composition,redraw):
        normalized=separator.replace('\r\n','\n')
        assert f'window scene{normalized}holding a cup' in request['prompt']
        assert 'wide establishing view' in request['prompt'] and 'camera from below' in request['prompt']
    assert 'garden scene with a bench' not in redraw['prompt']
    assert 'waist-up view' not in redraw['prompt']


@pytest.mark.parametrize('route', ['composition', 'redraw', 'assembly'])
def test_current_outfits_reach_every_rendering_route_and_each_characters_correction(world, monkeypatch, route):
    w = world
    recipe = w.c.app.state.queue.pipelines['comic.hybrid']
    if route == 'redraw':
        detect = recipe.bodies.persons
        calls = []
        def people(image):
            calls.append(image.size)
            return [] if len(calls) == 1 else detect(image)
        monkeypatch.setattr(recipe.bodies, 'persons', people)
    if route == 'assembly':
        frames = hybrid.frame_polygons
        calls = []
        def readable(image, count, requested=None):
            calls.append(image.size)
            if len(calls) <= hybrid.PAGE_REDRAWS + 1:
                raise hybrid.Review('synthetic unreadable composition')
            return frames(image, count, requested)
        monkeypatch.setattr(hybrid, 'frame_polygons', readable)
    cut, cuts = hybrid.cover, []
    def cover(drawn, size, faces=(), shot=None):
        cuts.append(shot)
        return cut(drawn, size, faces, shot)
    monkeypatch.setattr(hybrid, 'cover', cover)
    ep = episode(w)
    lead = w.input['lead_ids'][0]
    assert w.c.patch(f'/characters/{lead}', json={'tags': 'short hair, blue sweater'}).status_code == 200
    draft = json.loads(w.answers[-1])
    for p, garment in zip(draft['panels'], ('blue sweater', 'red jacket'), strict=True):
        p['outfits'] = {'c1': garment}
    w.answers[-1] = json.dumps(draft, ensure_ascii=False)
    ep = run_to(w, ep)
    assert ep['run']['status'] == 'done', ep['run']
    assert [p['outfits'] for p in ep['pages'][0]['panels']] == [
        {f'lead:{lead}': 'blue sweater'}, {f'lead:{lead}': 'red jacket'}]
    correction = w.paint.reference_requests
    assert len(correction) == 2
    assert 'blue sweater' in correction[0]['prompt'] and 'red jacket' not in correction[0]['prompt']
    assert 'red jacket' in correction[1]['prompt'] and 'blue sweater' not in correction[1]['prompt']
    assert all('short hair' in p['prompt'] and 'smile' in p['prompt'] for p in correction)
    assert correction[0]['snapref']['images'] == correction[1]['snapref']['images']
    assert all(p['source'] != p['mask'] and p['strength'] == hybrid.CORRECTION['strength'] for p in correction)
    assert hybrid.FRAME_REDRAWS == 4
    if route == 'composition':
        assert len(w.t2i.requests) == 1
    else:
        redraws = [p for p in w.t2i.requests if 'One continuous anime illustration' in p['prompt']]
        assert len(redraws) == (1 if route == 'redraw' else 2)
        assert all(p['reference'] is None for p in redraws)
        assert 'blue sweater' in redraws[0]['prompt']
        # A frame drawn alone names the line-art style the page's reference set; the page's own request
        # is unchanged. Its cut is sized for its scripted shot: the wide frame is left to its perspective.
        assert all(hybrid.frame_style('') in p['prompt'] and hybrid.FRAME_STYLE_NEGATIVE in p['negative_prompt'] for p in redraws)
        assert 'painterly' not in w.t2i.requests[0]['negative_prompt'] and 'manga line art' not in w.t2i.requests[0]['prompt']
        assert cuts[0] is None
        if route == 'assembly':
            assert 'red jacket' in redraws[1]['prompt'] and 'blue sweater' not in redraws[1]['prompt']
            assert 'thigh-up view' in redraws[1]['prompt'] and cuts == [None, hybrid.shot_size('cowboy')]


@pytest.mark.parametrize('failure', ['missing', 'extra', 'heads', 'torso', 'pose_head'])
def test_failed_frame_redraws_once_and_continues_with_its_own_scene(world, monkeypatch, failure):
    from studio.comic import hybrid, service
    from studio.jobs.store import Episode
    from studio.pipelines.t2i_moss import size
    from studio.engine.preprocess import RTMW_THRESHOLD

    w=world;recipe=w.c.app.state.queue.pipelines['comic.hybrid']
    detector=recipe.faces if failure=='heads' else recipe.bodies
    name='detect' if failure=='heads' else 'raw' if failure in ('torso','pose_head') else 'persons'
    real=getattr(detector,name);calls=[]
    if failure=='pose_head':monkeypatch.setattr(recipe.faces,'detect',lambda im:[])
    def detect(im,*args,**kwargs):
        calls.append(im.size)
        if len(calls)==1:
            if failure=='missing':return []
            if failure in ('torso','pose_head'):
                points,scores,boxes=real(im,*args,**kwargs)
                scores[:,[5,6,11,12] if failure=='torso' else list(range(5))]=RTMW_THRESHOLD-.01
                return points,scores,boxes
            return real(im)*2
        return real(im,*args,**kwargs)
    monkeypatch.setattr(detector,name,detect)
    ep=run_to(w,episode(w))
    assert ep['run']['status']=='done',ep['run'].get('error')
    assert len(w.t2i.requests)==2
    composition,redraw=w.t2i.requests
    # The page's reference picture stays on the page: a frame redraw pasted it as a second person.
    assert composition['reference'] is not None and redraw['reference'] is None
    stream=2+int(service._hash({'frame':0,'prompt':redraw['prompt'],
                              'negative_prompt':redraw['negative_prompt']})[:8],16)%(2**32-4)
    assert redraw['seed']==(composition['seed']+stream+1)%2**32
    assert redraw['seed'] not in {(composition['seed']+i)%2**32 for i in (0,1,2)}
    assert redraw['prompt'].count('Episode style:')==1 and 'short hair' in redraw['prompt']
    assert 'wide establishing view' in redraw['prompt'] and 'waist-up view' not in redraw['prompt']
    assert 'Exactly TWO panels' not in redraw['prompt']
    assert 'One continuous anime illustration' in redraw['prompt']
    assert 'all scripted people together' in redraw['prompt']
    assert {'multiple panels','split screen','inset portrait','duplicate people'}<=set(redraw['negative_prompt'].split(', '))
    # Drawn at the SDXL size nearest the frame's shape, never at the frame's own shape stretched.
    width,height=size(redraw['ratios'][0],redraw['megapixels'])
    assert (width,height)==hybrid.buckets(calls[0])[0]
    st=service.state(w.c.app.state.store.get(Episode,ep['id']))
    run=next(r for r in st['runs'].values() if r['stage']=='page')
    checkpoints=run['hybrid']['checkpoints']
    assert [k for k in checkpoints if k.startswith('redraw:')]==['redraw:0:1']
    analysis=run['hybrid']['analysis'];first=analysis['panels'][0]
    assert [a['attempt'] for a in first['attempts']]==[0,1]
    assert all('detected_bodies' in a and 'detected_faces' in a for a in first['attempts'])
    assert first['attempts'][0]['artifact']==analysis['raw'] and first['attempts'][1]['artifact']!=analysis['raw']
    assert all(p['source']!=analysis['raw'] for p in first['people'])
    box=analysis['frames'][0];made={a.id:a for a in w.c.app.state.store.job_artifacts(run['job_id'])}
    # No saved drawing passed the people check: the redraw starts from noise, never from the failed
    # drawing, whose crop at the frame's box is what the redraw is composited over. The frame's
    # scaffold, a flat grey a reference-free redraw kept, is not its start either.
    assert redraw['init'] is None and redraw['strength']==1
    assert not any(a.pipeline=='comic.page_scaffold' and json.loads(a.request_json)['size']==[box[2]-box[0],box[3]-box[1]]
                   for a in made.values())
    assert any(a.pipeline=='comic.hybrid_crop' and json.loads(a.request_json).get('box')==box for a in made.values())
    # Rectangular redraws replace the complete detected frame; canonical vectors supply its border.
    composite=next(a for a in made.values() if a.pipeline=='comic.hybrid_composite')
    [piece]=json.loads(composite.request_json)['pieces']
    inside=piece['box']
    assert inside==box
    page=Image.open(io.BytesIO(w.c.get(f'/artifacts/{composite.id}/file').content)).convert('RGB')
    for point in ((box[0]+1,(box[1]+box[3])//2),((box[0]+box[2])//2,box[1]+1),
                  (box[2]-2,(box[1]+box[3])//2),((box[0]+box[2])//2,box[3]-2)):
        assert page.getpixel(point)==(30,90,220)


@pytest.mark.parametrize('failure',['count','pose'])
def test_people_failures_stop_after_the_frame_redraws_and_retry_never_resamples(world,monkeypatch,failure):
    w=world;recipe=w.c.app.state.queue.pipelines['comic.hybrid']
    if failure=='count':monkeypatch.setattr(recipe.bodies,'persons',lambda im:[])
    else:
        real=recipe.bodies.raw
        def raw(im,boxes):
            points,scores,found=real(im,boxes);return points,scores*0,found
        monkeypatch.setattr(recipe.bodies,'raw',raw)
    ep=run_to(w,episode(w))
    assert ep['run']['status']=='stopped',ep['run']
    reason='found 0 foreground people for 1 scripted people' if failure=='count' else 'pose detection found no reliable torso landmark'
    assert f'TOP FULL-WIDTH PANEL: {reason} after {hybrid.FRAME_REDRAWS} frame redraws' in ep['run']['error']
    assert len(w.t2i.requests)==1+hybrid.FRAME_REDRAWS
    assert len({r['seed'] for r in w.t2i.requests})==1+hybrid.FRAME_REDRAWS
    assert not w.paint.reference_requests
    def repeated(*args,**kwargs):raise AssertionError('saved frame detections and pose must be reused')
    monkeypatch.setattr(recipe.bodies,'persons',repeated)
    monkeypatch.setattr(recipe.bodies,'raw',repeated)
    ep=resume(w,ep)
    assert ep['run']['status']=='stopped' and len(w.t2i.requests)==1+hybrid.FRAME_REDRAWS


@pytest.mark.parametrize('unreadable',[1,1+hybrid.PAGE_REDRAWS])
def test_a_composition_whose_frames_cannot_be_read_is_redrawn_then_assembled_frame_by_frame(world,monkeypatch,unreadable):
    w=world;real=hybrid.frame_polygons;calls=[]
    def found(image,count,requested=None):
        calls.append(image.size)
        if len(calls)<=unreadable:raise hybrid.Review(f'found {count-1} readable frames for {count} scripted panels')
        return real(image,count,requested)
    monkeypatch.setattr(hybrid,'frame_polygons',found)
    from studio.comic import service
    from studio.jobs.store import Episode

    ep=run_to(w,episode(w))
    assert ep['run']['status']=='done',ep['run']
    drawn=min(unreadable+1,1+hybrid.PAGE_REDRAWS)
    pages=[r for r in w.t2i.requests if 'Exactly TWO panels' in r['prompt']]
    assert len(pages)==len({r['seed'] for r in pages})==drawn
    st=service.state(w.c.app.state.store.get(Episode,ep['id']))
    run=next(r for r in st['runs'].values() if r['stage']=='page')
    analysis=run['hybrid']['analysis'];made={a.id:a for a in w.c.app.state.store.job_artifacts(run['job_id'])}
    if unreadable>hybrid.PAGE_REDRAWS:
        # No drawing could be read: the scaffold is the page, and every frame is drawn into it from
        # text as a failed frame is redrawn, never from the scaffold's flat grey (live: it came back
        # grey); the empty frame is never checked.
        assert analysis['assembled'] and made[analysis['raw']].pipeline=='comic.page_scaffold'
        assert len(analysis['redrawn'])==1+hybrid.PAGE_REDRAWS and len(w.t2i.requests)==drawn+len(analysis['panels'])
        assert all(r['init'] is None and r['strength']==1 for r in w.t2i.requests[drawn:])
        for record in analysis['panels']:
            assert [a['attempt'] for a in record['attempts']]==[0,1] and 'source' not in record['attempts'][0]
            assert record['people'] and all(p['source']!=analysis['raw'] for p in record['people'])
    else:
        assert 'assembled' not in analysis and len(w.t2i.requests)==drawn


@pytest.mark.parametrize('saved_state',['pending','checkpoint'])
def test_cancel_after_saved_frame_redraw_and_resume_reuses_it(world,monkeypatch,saved_state):
    from studio.comic import hybrid_service,service
    from studio.jobs.store import Episode

    w=world;recipe=w.c.app.state.queue.pipelines['comic.hybrid']
    store=w.c.app.state.store
    loop_thread=w.c.portal.call(threading.get_ident)
    read_artifacts=store.job_artifacts
    def loop_artifacts(job_id):
        assert threading.get_ident()==loop_thread, 'live artifact reads must share the application event loop'
        return read_artifacts(job_id)
    monkeypatch.setattr(store,'job_artifacts',loop_artifacts)
    real=recipe.bodies.persons;calls=[]
    def detect(im):
        calls.append(im.size)
        return [] if len(calls)==1 else real(im)
    monkeypatch.setattr(recipe.bodies,'persons',detect)
    render=w.t2i.run
    def held(req,ctx):
        if req.reference is None:w.t2i.after.clear()  # a frame redraw: the page carries the reference
        yield from render(req,ctx)
    monkeypatch.setattr(w.t2i,'run',held)
    ep=episode(w)
    assert start(w,ep).status_code==202
    end=deadline()
    def saved_redraw():
        st=service.state(store.get(Episode,ep['id']))
        run=next((r for r in st['runs'].values() if r['stage']=='page'),None)
        return run,store.job_artifacts(run['job_id']) if run else []
    while True:
        page_run,artifacts=w.c.portal.call(saved_redraw)
        if len([a for a in artifacts if a.pipeline=='t2i.moss'])==2:break
        assert time.monotonic()<end
        time.sleep(.05)
    if saved_state=='checkpoint':
        pending=page_run['hybrid']['pending']['redraw:0:1']
        made=[a.id for a in artifacts if a.id>pending['after']]
        assert w.c.portal.call(hybrid_service.checkpoint,store,ep['id'],page_run['id'],'redraw:0:1',pending['hash'],made)
    ep=get(w.c,ep)
    assert w.c.post(f"/comics/{ep['id']}/runs/{ep['run']['id']}/cancel").status_code==202
    w.t2i.after.set()
    ep=settle(w,ep)
    assert ep['run']['status']=='cancelled' and len(w.t2i.requests)==2
    ep=resume(w,ep)
    assert ep['run']['status']=='done',ep['run']
    assert len(w.t2i.requests)==2
    first=min(ep['pages'][0]['panels'],key=lambda p:p['order'])['id']
    receipt=ep['panels'][first]['snapshot']['hybrid']['attempts'][1]
    assert 'seconds' not in receipt, 'recovered output with no saved timing must stay unknown'


def test_a_restart_marks_the_run_interrupted_and_resume_submits_only_what_is_missing(world):
    w = world
    w.t2i.hold_at = 1  # the second page's composition waits
    ep = episode(w, pages=2)
    assert start(w, ep).status_code == 202
    end = deadline()
    while len(w.t2i.requests) < 2:
        assert time.monotonic() < end
        time.sleep(0.05)
    threading.Timer(0.5, w.t2i.held.set).start()
    w.c.__exit__(None, None, None)  # the app stops under the run
    with TestClient(w.app(), base_url="http://127.0.0.1") as c:
        w.c = c
        ep = get(c, ep)
        assert ep["run"]["status"] == "interrupted" and statuses(ep)["render"] == "interrupted"
        first = min(ep["pages"][0]["panels"], key=lambda p: p["order"])["id"]
        assert ep["panels"][first]["status"] == "review"  # the completed page stays until the render gate
        w.t2i.hold_at = None
        ep = resume(w, ep)
        assert ep["run"]["status"] == "done", ep["run"]
        assert len(w.t2i.requests) == 3  # only the second page's interrupted composition again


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
    # A panel's prompt edited: its whole page renders again.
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


def test_an_edit_during_page_analysis_never_exports_the_stale_result(world):
    w = world
    w.hybrid_faces.gate.clear()
    ep = episode(w, candidates=1, colour_match=False, unify={"enabled": False})
    assert start(w, ep).status_code == 202
    assert w.hybrid_faces.entered.wait(PATIENCE)
    ep = get(w.c, ep)
    second_panel(ep)["prompt"] += ", umbrella"
    ep = save(w.c, ep).json()
    w.hybrid_faces.gate.set()
    ep = settle(w, ep)
    assert ep['run']['status'] == 'cancelled', ep['run']
    assert len(w.t2i.requests) == 1 and statuses(ep)['export'] == 'pending'
    ep = resume(w, ep)
    assert ep["run"]["status"] == "done", ep["run"]
    assert len(w.t2i.requests) == 2 and "umbrella" in w.t2i.requests[-1]["prompt"]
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
    p = ep['pages'][0]['panels'][0]
    head = p['protected'][0]
    x0, y0 = p['polygon'][0]
    width = max(x for x,y in p['polygon']) - x0
    height = max(y for x,y in p['polygon']) - y0
    b.update(box={'x':x0+head['x']*width, 'y':y0+head['y']*height,
                  'w':head['w']*width, 'h':head['h']*height}, position_locked=True)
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
    panel = next(p for p in ep['pages'][0]['panels'] if any(line['id']==b['line_id'] for line in p['lines']))
    # Preserve its permitted horizontal overhang and move above the face.
    top, bottom = min(y for _,y in panel['polygon']), max(y for _,y in panel['polygon'])
    y = max(top, b['box']['y']-0.01)
    if y == b['box']['y']:
        y = min(bottom-b['box']['h'], y+0.01)
    assert y != b['box']['y']
    b.update(box={**b["box"], "y": y}, position_locked=True)
    assert top <= b['box']['y'] and b['box']['y']+b['box']['h'] <= bottom
    ep = save(w.c, ep).json()
    w.paint.gate.set()
    ep = settle(w, ep)
    assert ep["run"]["status"] == "done", {'error':ep['run'].get('error'),'placement':ep['bubbles']}
    # The first artwork was dropped as stale; the balloon was drawn again where it is now.
    assert len(w.paint.requests) == 2 and ep["pages"][0]["bubbles"][0]["generated"] is not None
    assert not [a for a in ep["run"]["attention"] if "artwork failed" in a["message"]]
