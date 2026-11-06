"""The comic: episode store, render runs, gallery exclusion and the page PNG (phase 1); multi-panel
pages, stage acceptance, reconciliation and restart recovery (phase 2)."""

import io
import json
import threading
import time
import uuid

import numpy as np
import pytest
from conftest import deadline, wait_for, scenery_hybrid_pipelines
from fastapi.testclient import TestClient
from PIL import Image
from pydantic import BaseModel, ConfigDict

from studio.api.app import create_app
from studio.comic import lettering, models, render
from studio.engine.registry import ModelRegistry
from studio.jobs.store import Episode
from studio.pipelines.anima_base import CFG_END
from studio.pipelines.base import Output, registry
from studio.pipelines.t2i_moss import T2IMossRequest
from studio.recipes.comic import ComicRender


class FakeT2IRequest(BaseModel):
    model_config = ConfigDict(extra="allow")
    prompt: str
    seed: int = 1234


class FakeT2I:
    """Stands in for t2i.anima: one flat blue image. Clear `gate` to hold it before the image,
    `after` to hold it once the image is saved (a step with work left, as a face detail)."""

    name = "t2i.anima"
    Request = FakeT2IRequest

    def __init__(self):
        self.gate, self.after = threading.Event(), threading.Event()
        self.entered = threading.Event()
        self.gate.set()
        self.after.set()
        self.requests = []

    def run(self, req, ctx):
        self.requests.append(req.model_dump())
        self.entered.set()
        self.gate.wait(10)
        ctx.check_cancel()
        yield Output(image=Image.new("RGB", (64, 90), (30, 90, 220)), seed=req.seed, params=req.model_dump())
        self.after.wait(10)
        ctx.check_cancel()


class FakeI2I(FakeT2I):
    """Stands in for i2i.anima (phase 14): a green image made from its source; `after` as t2i's."""

    name = "i2i.anima"

    def run(self, req, ctx):
        self.requests.append(req.model_dump())
        ctx.check_cancel()
        yield Output(image=Image.new("RGB", (64, 90), (40, 200, 90)), seed=req.seed, params=req.model_dump(), parents=[req.source])
        self.after.wait(10)
        ctx.check_cancel()


class FakeMoss(FakeT2I):
    """Stands in for t2i.moss (MOSS 3) behind its real request, so a reference needs the CharRef file
    and an image artifact: an orange image whose parent is the reference, as the real run's."""

    name = "t2i.moss"
    Request = T2IMossRequest

    def run(self, req, ctx):
        self.requests.append(req.model_dump())
        ctx.check_cancel()
        yield Output(image=Image.new("RGB", (64, 90), (240, 140, 30)), seed=req.seed, params=req.model_dump(),
                     parents=[req.reference] if req.reference is not None else [])  # fmt: skip


class FakeDetailRequest(BaseModel):
    model_config = ConfigDict(extra="allow")
    source: int
    prompt: str
    seed: int = 1234
    none_ok: bool = False


class FakeDetail:
    """Stands in for detail.face (phase 14): `faces` found in every image. None: the step saves
    nothing (a comic's none_ok) or fails as the real one does; otherwise a red image made from the
    source; `error`: raised instead, as a step that fails; clear `gate` to hold it."""

    name = "detail.face"
    Request = FakeDetailRequest

    def __init__(self, faces=0):
        self.faces, self.requests, self.error, self.gate = faces, [], None, threading.Event()
        self.gate.set()

    def run(self, req, ctx):
        self.requests.append(req.model_dump())
        self.gate.wait(10)
        ctx.check_cancel()
        if self.error:
            raise RuntimeError(self.error)
        if not self.faces:
            if not req.none_ok:
                raise ValueError(f"no face found in #{req.source}")
            return
        yield Output(image=Image.new("RGB", (64, 90), (220, 40, 40)), seed=req.seed, params=req.model_dump(), parents=[req.source])


@pytest.fixture
def t2i():
    return FakeT2I()


@pytest.fixture
def client(settings, t2i, fake, comic_hybrid_models):
    app = create_app(settings, registry(*scenery_hybrid_pipelines(settings, t2i), t2i, fake), ModelRegistry({}))
    with TestClient(app, base_url="http://127.0.0.1") as c:
        yield c


def new_episode(client, **body):
    r = client.post("/comics", json={"title": "Scratch episode", **body})
    assert r.status_code == 201, r.text
    return r.json()


def save(client, ep, **extra):
    return client.patch(f"/comics/{ep['id']}", json={"expected_revision": ep["revision"], "pages": ep["pages"], **extra})


def render_panel(client, ep, request_id=None, panel=None, count=1, **more):
    """One candidate unless `count` says otherwise (None: the episode's setting)."""
    panel = panel or ep["pages"][0]["panels"][0]["id"]
    body = {"expected_revision": ep["revision"], "request_id": request_id or str(uuid.uuid4()), "stage": "render", "panel_ids": [panel],
            "candidate_count": count, **more}  # fmt: skip
    return client.post(f"/comics/{ep['id']}/runs", json=body)


def get(client, ep):
    return client.get(f"/comics/{ep['id']}").json()


def wait_export(client, ep_id, export_id):
    end = deadline()
    while (st := client.get(f"/comics/{ep_id}/exports/{export_id}").json())["status"] == "running":
        assert time.monotonic() < end, f"test timeout: export {export_id} still running"
        time.sleep(0.02)
    return st


def export_page(client, ep, page_ids=None, fmt="png", override=True):
    """Start an export (the first page's PNG by default) and, when it started, wait for it to end.
    Past the attention flags unless `override` is off: these tests check what blocks."""
    body = {"expected_revision": ep["revision"], "request_id": str(uuid.uuid4()), "format": fmt, "override_attention": override,
            "page_ids": [ep["pages"][0]["id"]] if page_ids is None else page_ids}  # fmt: skip
    r = client.post(f"/comics/{ep['id']}/exports", json=body)
    if r.status_code == 202:
        assert wait_export(client, ep["id"], r.json()["export_id"])["status"] == "ready"
    return r


def export_file(client, ep, r, k=0):
    """The k-th file of the export `r` started."""
    st = client.get(f"/comics/{ep['id']}/exports/{r.json()['export_id']}").json()
    return client.get(st["files"][k]["download_url"]).content


def with_prompt(client, ep, prompt="empty cafe, cup on table"):
    ep["pages"][0]["panels"][0]["prompt"] = prompt
    r = save(client, ep)
    assert r.status_code == 200, r.text
    return r.json()


def test_create_reopen_and_page_limits(client):
    ep = new_episode(client)
    assert len(ep["pages"]) == 4 and ep["revision"] == 1
    assert [p["side"] for p in ep["pages"]] == ["left", "right", "left", "right"]
    assert client.get(f"/comics/{ep['id']}").json()["pages"] == ep["pages"]
    assert [e["id"] for e in client.get("/comics").json()] == [ep["id"]]
    for n in (0, 17):
        assert client.post("/comics", json={"title": "x", "page_count": n}).status_code == 422
    assert len(new_episode(client, page_count=16)["pages"]) == 16


@pytest.mark.parametrize(("group", "status"), [
    ("runs", "running"), ("orchestrations", "running"), ("exports", "running"),
    ("runs", "review"), ("orchestrations", "paused"), ("exports", "ready"),
    ("runs", "cancelled"), ("orchestrations", "cancelled"), ("exports", "cancelled"),
])
def test_delete_checks_all_episode_runs_and_preserves_refused_data(client, settings, group, status):
    ep = new_episode(client, page_count=1)
    store = client.app.state.store
    row = store.get(Episode, ep["id"])
    st = json.loads(row.stage_state_json)
    st[group] = {"older": {"status": status}, "latest": {"status": "ready" if group == "exports" else "done"}}
    store.update(Episode, row.id, stage_state_json=json.dumps(st))
    folder = settings.data_dir / "comics" / row.id
    folder.mkdir(parents=True)
    marker = folder / "export.txt"
    marker.write_text("synthetic export", encoding="utf-8")

    response = client.delete(f"/comics/{row.id}")
    if status == "running":
        assert response.status_code == 409
        assert response.json()["detail"] == "실행 중인 작업이 있어 에피소드를 삭제할 수 없습니다. 작업이 끝나거나 취소된 후 다시 시도하세요."
        assert json.loads(store.get(Episode, row.id).stage_state_json) == st
        assert marker.read_text(encoding="utf-8") == "synthetic export"
        assert [e["id"] for e in client.get("/comics").json()] == [row.id]
    else:
        assert response.status_code == 204 and response.content == b""
        assert store.get(Episode, row.id) is None and not folder.exists()
        assert client.get("/comics").json() == []
        assert client.delete(f"/comics/{row.id}").status_code == 404


def test_delete_refuses_a_real_running_render_then_allows_idle(client, t2i):
    ep = with_prompt(client, new_episode(client, page_count=1))
    t2i.gate.clear()
    try:
        run = render_panel(client, ep).json()
        assert client.delete(f"/comics/{ep['id']}").status_code == 409
        assert get(client, ep)["id"] == ep["id"]
    finally:
        t2i.gate.set()
    wait_for(client, run["job_id"], "done")
    assert client.delete(f"/comics/{ep['id']}").status_code == 204
    assert client.get("/artifacts").json()["items"] == []


def test_the_episode_stamp_changes_with_its_view_and_only_then(client):
    from studio.comic import service
    from studio.jobs.store import Job, now

    ep = new_episode(client)
    stamp = lambda: client.get(f"/comics/{ep['id']}/stamp").json()["stamp"]
    first = stamp()
    assert stamp() == first
    ep = save(client, ep).json()
    assert stamp() != first  # a save adds a revision
    store, second = client.app.state.store, stamp()
    st = json.loads(store.get(Episode, ep["id"]).stage_state_json)
    service.put_state(store, ep["id"], {**st, "probe": 1})
    assert stamp() != second  # a run's bookkeeping writes the stage state without a revision
    third = stamp()
    job = store.add(Job(pipeline="t2i.anima", request_json="{}", status="running"))
    assert stamp() != third
    fourth = stamp()
    store.update(Job, job.id, status="done", finished_at=now())
    assert stamp() != fourth  # an ended job is what the view reconciles
    assert client.get("/comics/nope/stamp").status_code == 404


def test_stale_revision_is_409_and_text_is_validated(client):
    ep = new_episode(client)
    ep["pages"][0]["panels"][0]["lines"][0]["text"] = "커피 한 잔\n주세요!"
    saved = save(client, ep)
    assert saved.status_code == 200 and saved.json()["revision"] == 2
    assert save(client, ep).status_code == 409  # still names revision 1
    ep = saved.json()
    ep["pages"][0]["panels"][0]["lines"][0]["text"] = "가" * 41
    assert save(client, ep).status_code == 422
    ep["pages"][0]["panels"][0]["lines"][0]["text"] = "ok"
    ep["pages"][1]["id"] = ep["pages"][0]["id"]
    assert save(client, ep).status_code == 422  # an id used twice


def test_a_save_never_sets_a_panel_image(client):
    ep = new_episode(client)
    ep["pages"][0]["panels"][0]["image_id"] = 99
    assert save(client, ep).json()["pages"][0]["panels"][0]["image_id"] is None


def test_render_commits_the_image_and_keeps_it_out_of_the_gallery(client, t2i, fake):
    ep = with_prompt(client, new_episode(client))
    run = render_panel(client, ep)
    assert run.status_code == 202, run.text
    job = wait_for(client, run.json()["job_id"], "done", "failed")
    assert job["status"] == "done", job
    assert t2i.requests[0]["steps"] == 50 and t2i.requests[0]["cfg"] == 3 and t2i.requests[0]["batch"] == 1
    ep = client.get(f"/comics/{ep['id']}").json()
    panel = ep["pages"][0]["panels"][0]
    assets = client.get(f"/comics/{ep['id']}/assets").json()
    assert panel['image_id'] in [a['id'] for a in assets]
    assert {a['pipeline'] for a in assets} == {'comic.page_scaffold', 't2i.moss', 'comic.hybrid_composite', 'comic.page_cut'}
    stage = ep["panels"][panel["id"]]
    assert panel["seed"] == t2i.requests[0]["seed"] == stage["candidates"]["base_seed"] and stage["status"] == "review"
    # An ordinary job whose artifact has the same pipeline name stays in the gallery.
    plain = client.post("/jobs", json={"pipeline": "fake", "request": {"prompt": "x"}}).json()
    wait_for(client, plain["id"], "done")
    listed = [a["id"] for a in client.get("/artifacts").json()["items"]]
    assert panel["image_id"] not in listed and len(listed) == 1
    assert client.get(f"/artifacts/{panel['image_id']}").status_code == 200  # direct lookup kept


def test_a_repeated_run_request_returns_the_same_run(client, t2i):
    ep = with_prompt(client, new_episode(client))
    rid = str(uuid.uuid4())
    first = render_panel(client, ep, rid).json()
    again = render_panel(client, ep, rid).json()  # the same stale expected_revision
    assert again["run_id"] == first["run_id"] and again["job_id"] == first["job_id"]
    wait_for(client, first["job_id"], "done")
    assert len(t2i.requests) == 1


def test_a_result_for_an_edited_prompt_stays_an_asset_only(client, t2i):
    ep = with_prompt(client, new_episode(client))
    t2i.gate.clear()
    run = render_panel(client, ep).json()
    assert t2i.entered.wait(10), 'the queued composition did not enter its source pipeline'
    ep = client.get(f"/comics/{ep['id']}").json()
    ep = with_prompt(client, ep, "1boy, rain")  # edited while the render runs
    t2i.gate.set()
    wait_for(client, run["job_id"], "cancelled")
    ep = client.get(f"/comics/{ep['id']}").json()
    panel = ep["pages"][0]["panels"][0]
    assert panel["image_id"] is None and panel["prompt"] == "1boy, rain"
    assert ep["panels"][panel["id"]]["status"] == "cancelled"
    assert sorted(a['pipeline'] for a in client.get(f"/comics/{ep['id']}/assets").json()) == ['comic.page_scaffold', 't2i.moss']


def test_a_cancelled_render_shows_cancelled(client, t2i):
    ep = with_prompt(client, new_episode(client))
    t2i.gate.clear()
    run = render_panel(client, ep).json()
    client.delete(f"/jobs/{run['job_id']}")
    t2i.gate.set()
    wait_for(client, run["job_id"], "cancelled", "failed")
    ep = client.get(f"/comics/{ep['id']}").json()
    assert ep["panels"][ep["pages"][0]["panels"][0]["id"]]["status"] == "cancelled"


def test_imports_stay_in_the_episode(client):
    ep = new_episode(client)
    buf = io.BytesIO()
    Image.new("RGB", (200, 280), (10, 160, 60)).save(buf, "PNG")
    panel = ep["pages"][1]["panels"][0]["id"]
    r = client.post(f"/comics/{ep['id']}/imports", files={"file": ("a.png", buf.getvalue(), "image/png")},
                    data={"panel_id": panel, "expected_revision": str(ep["revision"])})  # fmt: skip
    assert r.status_code == 200, r.text
    image = r.json()["pages"][1]["panels"][0]["image_id"]
    assert client.get("/artifacts").json()["items"] == []
    other = new_episode(client)
    assert client.get(f"/comics/{other['id']}/assets").json() == []
    assert [a["id"] for a in client.get(f"/comics/{ep['id']}/assets").json()] == [image]


def test_export_png_size_and_unfinished_pages(client, settings):
    ep = with_prompt(client, new_episode(client, page_count=2))
    ep["pages"][0]["panels"][0]["lines"][0]["text"] = "안녕"
    ep["pages"][0]["panels"][0]["lines"][0]["emotion"] = "narration"
    ep = save(client, ep).json()
    pages = [p["id"] for p in ep["pages"]]
    r = export_page(client, ep, pages)
    assert r.status_code == 422 and "page 1 is unfinished" in r.json()["detail"]
    run = render_panel(client, ep).json()
    wait_for(client, run["job_id"], "done")
    ep = client.get(f"/comics/{ep['id']}").json()
    assert ep['panels'][ep['pages'][0]['panels'][0]['id']]['status'] == 'review', {k:v['error'] for k,v in ep['panels'].items()}
    stale = export_page(client, {**ep, "revision": 1}, pages[:1])
    assert stale.status_code == 409
    r = export_page(client, ep, pages[:1])
    assert r.status_code == 202, r.text
    out = client.get(f"/comics/{ep['id']}/exports/{r.json()['export_id']}").json()
    png = client.get(out["download_url"])
    assert png.status_code == 200 and png.headers["content-type"] == "image/png"
    assert "Scratch%20episode-p1.png" in png.headers["content-disposition"]
    assert Image.open(io.BytesIO(png.content)).size == (1702, 2400)
    assert client.get(f"/comics/{ep['id']}/exports/../../studio.db").status_code == 404
    assert client.get(f"{out['download_url']}?file=1").status_code == 404
    client.delete(f"/comics/{ep['id']}")
    assert client.get(f"/comics/{ep['id']}").status_code == 404
    assert not (settings.data_dir / "comics" / ep["id"]).exists()


def test_an_export_keeps_a_run_started_while_it_rendered(client, monkeypatch):
    ep = with_prompt(client, new_episode(client, page_count=1))
    wait_for(client, render_panel(client, ep).json()["job_id"], "done")
    ep = client.get(f"/comics/{ep['id']}").json()
    store, page_png = client.app.state.store, render.page_png

    def meanwhile(svg):  # another tab starts a render while this page is drawn
        row = store.get(Episode, ep["id"])
        st = json.loads(row.stage_state_json)
        st["runs"]["other-tab"] = {"run_id": "r", "job_id": 99, "panel_id": "p"}
        assert store.update_episode(row.id, row.revision, stage_state_json=json.dumps(st))
        return page_png(svg)

    monkeypatch.setattr(render, "page_png", meanwhile)
    body = {"expected_revision": ep["revision"], "request_id": "x", "format": "png", "page_ids": [ep["pages"][0]["id"]]}
    out = client.post(f"/comics/{ep['id']}/exports", json=body).json()
    end = deadline()
    while (st := json.loads(store.get(Episode, ep["id"]).stage_state_json))["exports"][out["export_id"]]["status"] == "running":
        assert time.monotonic() < end
        time.sleep(0.02)
    assert "other-tab" in st["runs"] and st["exports"][out["export_id"]]["status"] == "ready"


# --- render ------------------------------------------------------------------------------------------


def coloured_page():
    page = models.blank_page(0)
    page.panels[0].image_id = 1
    page.panels[0].lines[0].text = "커피 한 잔\n주세요! <&>"
    page.sfx[0].text = "쾅"
    buf = io.BytesIO()
    Image.new("RGB", (64, 90), (200, 30, 30)).save(buf, "PNG")
    return page, buf.getvalue()


def test_page_svg_is_self_contained_and_escaped():
    page, png = coloured_page()
    svg = render.page_svg(page, lambda id: png)
    hrefs = [h for h in svg.split('href="')[1:]]
    assert hrefs and all(h.startswith("data:image/png;base64,") for h in hrefs)
    assert "url(data:font/otf;base64," in svg and "http://" not in svg.replace('xmlns="http://www.w3.org/2000/svg"', "")
    assert "주세요! &lt;&amp;&gt;" in svg


def test_page_png_size_clipping_and_korean_text():
    page, png = coloured_page()
    im = Image.open(io.BytesIO(render.page_png(render.page_svg(page, lambda id: png)))).convert("RGB")
    assert im.size == (render.W, render.H)
    x, y, w, h = page.panels[0].bounds
    x0, y0 = round(x * render.W), round(y * render.H)
    x1, y1 = round((x + w) * render.W), round((y + h) * render.H)
    assert im.getpixel((x0 + 40, y1 - 40)) == (200, 30, 30)  # art inside the frame
    assert im.getpixel((x0 - 20, y0 + 200)) == (255, 255, 255)  # clipped at the frame
    assert im.getpixel((x1 + 20, y1 - 200)) == (255, 255, 255)
    b = page.bubbles[0].box
    inside = im.crop((round(b.x * render.W), round(b.y * render.H), round((b.x + b.w) * render.W), round((b.y + b.h) * render.H)))
    dark = int((np.asarray(inside).max(axis=2) < 80).sum())
    assert dark > 500  # the lines were drawn with the bundled font (no system fallback exists)


def test_bundled_fonts_match_their_pinned_manifest():
    import hashlib

    manifest = json.loads((render.FONTS_DIR / "manifest.json").read_text(encoding="utf-8"))
    assert set(manifest["fonts"]) == {"noto-sans-kr", "black-han-sans", "gaegu", "gowun-dodum"}
    for entry in manifest["fonts"].values():
        for name, sha in ((entry["file"], entry["sha256"]), (entry["licence_file"], entry["licence_sha256"])):
            assert hashlib.sha256((render.FONTS_DIR / name).read_bytes()).hexdigest() == sha, name


def test_blank_bubbles_and_sfx_draw_nothing():
    page = models.blank_page(0)
    svg = render.page_svg(page, lambda id: None)
    assert "<text" not in svg and "<ellipse" not in svg and "@font-face" not in svg


def test_pages_reject_bad_order_and_non_finite_numbers():
    page = models.blank_page(1).model_dump(mode="json")
    with pytest.raises(ValueError, match="reading order"):
        models.Pages.model_validate({"pages": [page]})
    page = models.blank_page(0).model_dump(mode="json")
    page["sfx"][0]["x"] = float("nan")
    with pytest.raises(ValueError):
        models.Pages.model_validate({"pages": [page]})
    assert json.loads(json.dumps(models.blank_page(0).model_dump(mode="json")))["side"] == "left"


# --- phase 2: multi-panel pages, stages, recovery ----------------------------------------------------


def two_panels(client, ep, prompts=("empty cafe", "window, sunlight")):
    """Page 1 as two rows, the top panel read first; both prompted."""
    page = ep["pages"][0]
    first = page["panels"][0]
    first.update(prompt=prompts[0], polygon=models.rect(0.05, 0.05, 0.9, 0.4))
    page["panels"].append({"id": str(uuid.uuid4()), "order": 1, "polygon": models.rect(0.05, 0.5, 0.9, 0.45), "prompt": prompts[1]})
    r = save(client, ep)
    assert r.status_code == 200, r.text
    return r.json()


def accept(client, ep, run_id, input_hash, revision=None):
    body = {"expected_revision": revision or ep["revision"], "run_id": run_id, "input_hash": input_hash}
    return client.post(f"/comics/{ep['id']}/stages/render/accept", json=body)


def test_page_documents_reject_degenerate_frames_orders_and_extra_lines(client):
    ep = new_episode(client, page_count=1)
    panel = ep["pages"][0]["panels"][0]
    for polygon in (
        models.rect(0.1, 0.1, 0.01, 0.5),  # a sliver
        [[0.1, 0.1], [0.9, 0.9], [0.9, 0.1], [0.1, 0.9]],  # crosses itself (a bow tie)
        [[0.1, 0.1], [0.1, 0.9], [0.9, 0.9], [0.9, 0.1]],  # counter-clockwise
    ):
        panel["polygon"] = polygon
        assert save(client, ep).status_code == 422, polygon
    panel["polygon"] = models.rect(0.1, 0.1, 0.8, 0.8)
    panel["order"] = 1  # a page's orders are 0..n-1
    assert save(client, ep).status_code == 422
    panel["order"] = 0
    box = {"x": 0.1, "y": 0.1, "w": 0.2, "h": 0.1}
    panel["lines"] = [{"id": str(uuid.uuid4()), "text": ""} for _ in range(4)]
    ep["pages"][0]["bubbles"] = [{"id": str(uuid.uuid4()), "line_id": ln["id"], "box": box} for ln in panel["lines"]]
    assert save(client, ep).status_code == 422  # 3 lines per panel
    panel["lines"] = panel["lines"][:3]
    ep["pages"][0]["bubbles"] = ep["pages"][0]["bubbles"][:3]
    ep["pages"][0]["bubbles"][0]["tail"] = [0.2, 1.5]  # off the page
    assert save(client, ep).status_code == 422
    with pytest.raises(ValueError):
        models.Crop(focal=(float("nan"), 0.5))
    ep["pages"][0]["bubbles"][0]["tail"] = [0.2, 0.4]
    assert save(client, ep).status_code == 200
    # The narrowest frame the editor makes: 2 %, corners at 4 decimals (0.0203 - 0.0003 < 0.02).
    panel["polygon"] = [[0.0003, 0.1], [0.0203, 0.1], [0.0203, 0.6], [0.0003, 0.6]]
    assert save(client, get(client, ep) | {"pages": ep["pages"]}).status_code == 200


def test_pages_add_move_and_delete_keep_their_ids(client):
    ep = new_episode(client, page_count=3)
    ids = [p["id"] for p in ep["pages"]]
    moved = [ep["pages"][2], ep["pages"][0]]  # page 2 deleted, page 3 moved first
    for i, p in enumerate(moved):
        p.update(index=i, side="left" if i % 2 == 0 else "right")
    ep["pages"] = moved
    out = save(client, ep).json()
    assert [p["id"] for p in out["pages"]] == [ids[2], ids[0]]
    assert [p["side"] for p in out["pages"]] == ["left", "right"]


def test_an_unrelated_edit_during_a_render_keeps_the_image(client, t2i):
    ep = two_panels(client, new_episode(client, page_count=2))
    t2i.gate.clear()
    run = render_panel(client, ep).json()
    ep = get(client, ep)
    ep["pages"][0]["panels"][0]["lines"][0]["text"] = "어서 오세요"
    ep["pages"][0]["panels"][0]["lines"][0]["emotion"] = "narration"
    ep["pages"][0]["panels"][0]["crop"] = {"mode": "contain", "focal": [0.2, 0.8]}  # composition only
    ep["pages"][1]["panels"][0]["prompt"] = "1boy, rain"  # another page's inputs
    ep = save(client, ep).json()
    t2i.gate.set()
    wait_for(client, run["job_id"], "done")
    ep = get(client, ep)
    first = ep["pages"][0]["panels"][0]
    assert first["image_id"] is not None and ep["panels"][first["id"]]["status"] == "review", {k:v['error'] for k,v in ep['panels'].items()}
    assert ep["pages"][0]["panels"][0]["lines"][0]["text"] == "어서 오세요"


def rendered_second(client):
    """Two panels on one page, the second rendered and accepted."""
    ep = two_panels(client, new_episode(client, page_count=1))
    pid = ep["pages"][0]["panels"][1]["id"]
    run = render_panel(client, ep, panel=pid).json()
    wait_for(client, run["job_id"], "done")
    ep = get(client, ep)
    ep = accept(client, ep, run["run_id"], ep["panels"][pid]["input_hash"]).json()
    return ep, pid


def test_a_panel_an_undo_brings_back_after_a_save_keeps_its_image(client, t2i):
    ep, pid = rendered_second(client)
    page = ep["pages"][0]
    first, second = page["panels"]
    held = {k: second[k] for k in models.SERVER_FIELDS}
    assert held["image_id"] is not None and ep["panels"][pid]["status"] == "accepted"
    page["panels"] = [first]
    ep = save(client, ep).json()
    assert [p["id"] for p in ep["pages"][0]["panels"]] == [first["id"]]
    # The undo, before it is saved: the preview draws the panel's art again.
    back = {**ep["pages"][0], "panels": [first, {**second, "image_id": None, "seed": None, "render_size": None}]}
    svg = client.post(f"/comics/{ep['id']}/preview", json={"page": back}).json()["svg"]
    assert svg.count("<image") == 2  # the shared page draw gives both panels art
    ep["pages"][0] = back  # the client's image fields are never taken: the server's come back
    ep = save(client, ep).json()
    again = ep["pages"][0]["panels"][1]
    assert {k: again[k] for k in models.SERVER_FIELDS} == held and ep["panels"][pid]["status"] == "accepted"
    # Removed and brought back once more, it comes back again.
    ep["pages"][0]["panels"] = [first]
    ep = save(client, ep).json()
    ep["pages"][0]["panels"] = [first, again]
    assert save(client, ep).json()["pages"][0]["panels"][1]["image_id"] == held["image_id"]


def test_an_imported_image_comes_back_with_its_panel(client):
    ep = two_panels(client, new_episode(client, page_count=1))
    first, second = ep["pages"][0]["panels"]
    buf = io.BytesIO()
    Image.new("RGB", (64, 90), (200, 120, 60)).save(buf, "PNG")
    r = client.post(f"/comics/{ep['id']}/imports", files={"file": ("a.png", buf.getvalue(), "image/png")},
                    data={"panel_id": first["id"], "expected_revision": str(ep["revision"])})  # fmt: skip
    assert r.status_code == 200, r.text
    ep = r.json()
    held = {k: ep["pages"][0]["panels"][0][k] for k in models.SERVER_FIELDS}
    assert held["image_id"] is not None and held["render_size"] == [64, 90] and first["id"] not in ep["panels"]  # no render owns it
    bubbles = ep["pages"][0]["bubbles"]
    ep["pages"][0] |= {"panels": [second | {"order": 0}], "bubbles": []}  # its line's bubble goes with it
    r = save(client, ep)
    assert r.status_code == 200, r.text
    ep = r.json()
    ep["pages"][0] |= {"panels": [first, ep["pages"][0]["panels"][0] | {"order": 1}], "bubbles": bubbles}  # the undo
    r = save(client, ep)
    assert r.status_code == 200, r.text
    ep = r.json()
    back = next(p for p in ep["pages"][0]["panels"] if p["id"] == first["id"])
    assert {k: back[k] for k in models.SERVER_FIELDS} == held


def test_a_panel_brought_back_before_images_were_kept_takes_its_accepted_render(client, t2i):
    ep, pid = rendered_second(client)
    image = ep["pages"][0]["panels"][1]["image_id"]
    store = client.app.state.store
    row = store.get(Episode, ep["id"])  # as a save before this fix left it: no image, the render accepted
    ps = json.loads(row.pages_json)
    ps[0]["panels"][1].update(image_id=None, seed=None, render_size=None)
    assert store.update_episode(row.id, row.revision, pages_json=json.dumps(ps))
    ep = get(client, ep)
    assert ep["pages"][0]["panels"][1]["image_id"] is None
    ep = save(client, ep).json()
    assert ep["pages"][0]["panels"][1]["image_id"] == image and ep["panels"][pid]["status"] == "accepted"


def test_a_geometry_edit_stales_the_whole_hybrid_page_and_undo_restores_it(client):
    ep = two_panels(client, new_episode(client, page_count=1))
    a, b = (p["id"] for p in ep["pages"][0]["panels"])
    for pid in (a, b):
        wait_for(client, render_panel(client, get(client, ep), panel=pid).json()["job_id"], "done")
    ep = get(client, ep)
    polygon = ep['pages'][0]['panels'][0]['polygon']
    before = {p["id"]: p["image_id"] for p in ep["pages"][0]["panels"]}
    ep["pages"][0]["panels"][0]["polygon"] = models.rect(0.05, 0.05, 0.6, 0.4)  # another shape
    ep = save(client, ep).json()
    assert ep["panels"][a]["status"] == ep["panels"][b]["status"] == "stale"
    assert {p["id"]: p["image_id"] for p in ep["pages"][0]["panels"]} == before  # kept, badged
    ep["pages"][0]["panels"][0]["polygon"] = polygon
    assert save(client, ep).json()["panels"][a]["status"] == "review"


def test_a_cancelled_rerun_shows_cancelling_then_keeps_the_old_image_stale(client, t2i):
    ep = with_prompt(client, new_episode(client))
    first = render_panel(client, ep).json()
    wait_for(client, first["job_id"], "done")
    ep = get(client, ep)
    pid = ep["pages"][0]["panels"][0]["id"]
    image = ep["pages"][0]["panels"][0]["image_id"]
    polygon = ep['pages'][0]['panels'][0]['polygon']
    assert ep["panels"][pid]["image_hash"] == ep["panels"][pid]["input_hash"] and not ep["panels"][pid]["image_stale"]
    ep["pages"][0]["panels"][0]["polygon"] = models.rect(0.06, 0.05, 0.88, 0.4)  # another generated size
    ep = save(client, ep).json()
    t2i.gate.clear()
    run = render_panel(client, ep).json()
    wait_for(client, run["job_id"], "running")
    asked = client.post(f"/comics/{ep['id']}/runs/{run['run_id']}/cancel").json()["panels"][pid]
    assert (asked["status"], asked["cancelling"]) == ("running", True)
    assert get(client, ep)["panels"][pid]["cancelling"]  # stored: a reload still shows it
    t2i.gate.set()
    wait_for(client, run["job_id"], "cancelled")
    ep = get(client, ep)
    stage = ep["panels"][pid]
    assert (stage["status"], stage["cancelling"], stage["image_stale"]) == ("cancelled", False, True)
    assert ep["pages"][0]["panels"][0]["image_id"] == image  # kept, and badged as stale
    ep["pages"][0]["panels"][0]["polygon"] = polygon
    assert not save(client, ep).json()["panels"][pid]["image_stale"]


def test_preview_gives_the_drafts_hashes_and_stores_nothing(client):
    ep = with_prompt(client, new_episode(client))
    wait_for(client, render_panel(client, ep).json()["job_id"], "done")
    ep = get(client, ep)
    page = json.loads(json.dumps(ep["pages"][0]))  # a draft copy
    pid = page["panels"][0]["id"]
    same = client.post(f"/comics/{ep['id']}/preview", json={"page": page}).json()
    assert same["svg"].startswith("<svg") and same["input_hashes"] == {pid: ep["panels"][pid]["input_hash"]}
    page["panels"][0]["crop"] = {"mode": "contain", "focal": [0.1, 0.9]}  # composition only
    assert client.post(f"/comics/{ep['id']}/preview", json={"page": page}).json()["input_hashes"] == same["input_hashes"]
    page["panels"][0]["prompt"] = "1girl, night"
    assert client.post(f"/comics/{ep['id']}/preview", json={"page": page}).json()["input_hashes"][pid] != same["input_hashes"][pid]
    assert get(client, ep) == ep


def test_accept_takes_only_the_current_unchanged_review(client, t2i):
    ep = with_prompt(client, new_episode(client))
    run = render_panel(client, ep).json()
    wait_for(client, run["job_id"], "done")
    ep = get(client, ep)
    pid = ep["pages"][0]["panels"][0]["id"]
    h = ep["panels"][pid]["input_hash"]
    assert accept(client, ep, run["run_id"], "0" * 64).status_code == 409  # not what the client read
    assert accept(client, ep, run["run_id"], h, revision=ep["revision"] - 1).status_code == 409
    done = accept(client, ep, run["run_id"], h)
    assert done.status_code == 200 and done.json()["panels"][pid]["status"] == "accepted"
    assert accept(client, ep, run["run_id"], h).json()["revision"] == done.json()["revision"]  # idempotent
    ep = with_prompt(client, done.json(), "1girl, night")
    assert ep["panels"][pid]["status"] == "stale" and ep["pages"][0]["panels"][0]["image_id"] is not None
    assert accept(client, ep, run["run_id"], h).status_code == 409  # a stale accept
    t2i.gate.clear()
    run2 = render_panel(client, ep).json()
    client.post(f"/comics/{ep['id']}/runs/{run2['run_id']}/cancel")
    t2i.gate.set()
    wait_for(client, run2["job_id"], "cancelled")
    ep = get(client, ep)
    assert ep["panels"][pid]["status"] == "cancelled"
    assert accept(client, ep, run2["run_id"], ep["panels"][pid]["input_hash"]).status_code == 422


def test_cancel_is_idempotent(client, t2i):
    ep = with_prompt(client, new_episode(client))
    t2i.gate.clear()
    run = render_panel(client, ep).json()
    assert render_panel(client, get(client, ep)).status_code == 422  # one active page job
    ep = get(client, ep)
    pid = ep["pages"][0]["panels"][0]["id"]
    queued = ep["panels"][pid]
    first = client.post(f"/comics/{ep['id']}/runs/{queued['run_id']}/cancel")
    assert first.status_code == 202 and first.json()["panels"][pid]["cancelling"]
    again = client.post(f"/comics/{ep['id']}/runs/{queued['run_id']}/cancel")
    assert again.status_code == 202 and again.json()["revision"] == first.json()["revision"]
    assert client.post(f"/comics/{ep['id']}/runs/nope/cancel").status_code == 422
    t2i.gate.set()
    wait_for(client, run["job_id"], "cancelled")


def test_cancel_after_a_saved_raw_page_keeps_the_asset_without_attaching_unfinished_art(client, t2i):
    ep = with_prompt(client, new_episode(client))
    t2i.after.clear()
    run = render_panel(client, ep).json()
    wait_for_raw_page(client, ep)
    client.delete(f"/jobs/{run['job_id']}")
    t2i.after.set()
    wait_for(client, run["job_id"], "cancelled")
    ep = get(client, ep)
    panel = ep["pages"][0]["panels"][0]
    arts = client.get(f"/comics/{ep['id']}/assets").json()
    assert panel["image_id"] is None and ep["panels"][panel["id"]]["status"] == "cancelled"
    assert sorted(a['pipeline'] for a in arts) == ['comic.page_scaffold', 't2i.moss']  # the frames it was drawn from, and the page
    assert get(client, ep)["revision"] == ep["revision"]  # reconciliation does not repeat writes


def test_a_duplicated_completion_changes_nothing(client):
    from studio.comic import service

    ep = with_prompt(client, new_episode(client))
    run = render_panel(client, ep).json()
    wait_for(client, run["job_id"], "done")
    ep = get(client, ep)
    store = client.app.state.store
    service.select(store, ep["id"], run["run_id"], {0: {"value": 0.1, "scorer": "x", "version": "x", "preprocess": "x"}})
    service.complete(store, ep["id"], run["run_id"], {"status": "done", "artifact_id": 1, "seconds": 1.0})
    assert get(client, ep) == ep


def wait_for_raw_page(client, ep):
    end = deadline()
    while 't2i.moss' not in {a['pipeline'] for a in client.get(f"/comics/{ep['id']}/assets").json()}:
        assert time.monotonic() < end, "test timeout: the composition saved nothing"
        threading.Event().wait(0.02)


def historical_pending_render(client, ep, outputs=1, status='running'):
    """A saved pre-hybrid run, without offering its retired generation route."""
    from studio.comic import service
    from studio.jobs.store import Artifact, Job

    ep = save(client, ep, settings={**ep['settings'], 'renderer': 'anima'}).json()
    store = client.app.state.store
    row = store.get(Episode, ep['id']);page = service.pages(row)[0];panel = page.panels[0]
    st = service.state(row);rid = str(uuid.uuid4())
    job = store.add(Job(pipeline='comic.render', request_json=json.dumps({'episode_id': ep['id'], 'run_id': rid}), status=status))
    group = models.PanelCandidates(count=1, base_seed=7, items=[models.PanelCandidate(index=0, seed=7)])
    run = {'id': rid, 'stage': 'render', 'targets': [str(panel.id)], 'request_id': rid, 'job_id': job.id,
           'input_hash': service.input_hash(panel, service.script(row), service.settings(row), [page]),
           'status': 'running', 'outputs': [], 'error': None, 'attention': None, 'keep': None, 'snapshot': {},
           'detail_hash': service.detail_hash(service.settings(row)),
           'steps': [{'pipeline': 't2i.anima', 'seed': 7, 'parents': [], 'outputs': None, 'candidate': 0}]}
    service.put_group(run, group);st['runs'][rid] = run;st['panels'][str(panel.id)] = {'run_id': rid}
    st['requests'][rid] = rid
    service.put_state(store, row.id, st)
    path = client.app.state.queue.data_dir / 'historical.png'
    Image.new('RGB', (64, 90), 'blue').save(path)
    for _ in range(outputs):
        store.add(Artifact(job_id=job.id, pipeline='t2i.anima', seed=7, path=path.name, request_json='{}', width=64, height=90))
    return {'run_id': rid, 'job_id': job.id}


def test_a_restart_recovers_a_historical_step_saved_before_the_process_stopped(settings, t2i, fake):
    app = lambda: create_app(settings, registry(t2i, fake), ModelRegistry({}))
    with TestClient(app(), base_url='http://127.0.0.1') as c:
        ep = with_prompt(c, new_episode(c))
        run = historical_pending_render(c, ep)
    with TestClient(app(), base_url='http://127.0.0.1') as c:
        row = c.app.state.store.get(Episode, ep['id'])
        st = json.loads(row.stage_state_json)
        assert st['runs'][run['run_id']]['status'] == 'review'
        panel = json.loads(row.pages_json)[0]['panels'][0]
        assert panel['image_id'] == c.get(f"/comics/{ep['id']}/assets").json()[0]['id']
        assert c.get(f"/jobs/{run['job_id']}").json()['error'] == 'interrupted'


def test_ambiguous_historical_recovery_attaches_nothing(client):
    from studio.comic import service

    ep = with_prompt(client, new_episode(client))
    historical_pending_render(client, ep, outputs=2, status='cancelled')
    ep = get(client, ep)
    panel = ep['pages'][0]['panels'][0]
    assert panel['image_id'] is None and ep['panels'][panel['id']]['status'] == 'failed'
    assert 'none was attached' in ep['attention'][0]['message']
    store = client.app.state.store
    assert service.reconcile(store, store.get(Episode, ep['id'])).revision == ep['revision']


def test_a_phase_1_episode_is_upgraded_at_startup(settings, t2i, fake):
    from studio.jobs.store import Store

    store = Store(settings.db_path)
    page = {
        "id": str(uuid.uuid4()), "index": 0, "side": "left",
        "panels": [{"id": str(uuid.uuid4()), "box": {"x": 0.06, "y": 0.05, "w": 0.88, "h": 0.9}, "prompt": "1girl", "image_id": None, "seed": None}],
        "bubbles": [{"id": str(uuid.uuid4()), "text": "안녕", "box": {"x": 0.58, "y": 0.08, "w": 0.3, "h": 0.14}}],
        "sfx": [],
    }  # fmt: skip
    store.add(Episode(id="old", title="Phase 1", pages_json=json.dumps([page]), stage_state_json=json.dumps({"exports": {}})))
    store.close()
    with TestClient(create_app(settings, registry(ComicRender(), t2i, fake, FakeDetail()), ModelRegistry({})), base_url="http://127.0.0.1") as c:
        ep = c.get("/comics/old").json()
    panel = ep["pages"][0]["panels"][0]
    assert panel["order"] == 0 and panel["crop"]["mode"] == "cover"
    assert [(ln["text"], ln["emotion"]) for ln in panel["lines"]] == [("안녕", "normal")]
    assert ep["pages"][0]["bubbles"][0]["line_id"] == panel["lines"][0]["id"]
    assert models.Panel.model_validate(panel).bounds == pytest.approx((0.06, 0.05, 0.88, 0.9))


def test_an_upgrade_the_new_rules_reject_never_stops_the_backend(settings, t2i, fake):
    """Phase 1 took a box 0.01 wide at the page's right edge, and a stage entry still running
    whose job row is gone; neither may abort startup (review round 1)."""
    from studio.jobs.store import Store

    store = Store(settings.db_path)
    pid = str(uuid.uuid4())
    page = {
        "id": str(uuid.uuid4()), "index": 0, "side": "left",
        "panels": [{"id": pid, "box": {"x": 0.99, "y": 0.05, "w": 0.01, "h": 0.9}, "prompt": "1girl", "image_id": None, "seed": None}],
        "bubbles": [], "sfx": [],
    }  # fmt: skip
    edge = {  # x + w passes 1 by less than phase 1's 1e-9
        "id": str(uuid.uuid4()), "index": 1, "side": "right",
        "panels": [{"id": str(uuid.uuid4()), "box": {"x": 0.3, "y": 0.05, "w": 0.7 + 5e-10, "h": 0.9}, "prompt": "", "image_id": None, "seed": None}],
        "bubbles": [], "sfx": [],
    }  # fmt: skip
    stage = {"panels": {pid: {"run_id": "r1", "job_id": 999, "status": "running", "input_hash": "x", "outputs": [], "error": None}},
             "runs": {"q1": {"run_id": "r1"}}, "exports": {}}  # fmt: skip
    store.add(Episode(id="old", title="Phase 1", pages_json=json.dumps([page, edge]), stage_state_json=json.dumps(stage)))
    store.close()
    with TestClient(create_app(settings, registry(ComicRender(), t2i, fake, FakeDetail()), ModelRegistry({})), base_url="http://127.0.0.1") as c:
        ep = c.get("/comics/old").json()
    x, _, w, _ = models.Panel.model_validate(ep["pages"][0]["panels"][0]).bounds
    assert w == pytest.approx(models.MIN_SIDE) and x + w <= 1  # widened to the minimum, inside the page
    x, _, w, _ = models.Panel.model_validate(ep["pages"][1]["panels"][0]).bounds
    assert x + w <= 1 and w == pytest.approx(0.7)
    assert (ep["panels"][pid]["status"], ep["panels"][pid]["error"]) == ("failed", "the job is gone")


def test_exports_show_stale_once_their_page_changes(client):
    ep = with_prompt(client, new_episode(client, page_count=1))
    wait_for(client, render_panel(client, ep).json()["job_id"], "done")
    ep = get(client, ep)
    assert export_page(client, ep).status_code == 202
    ep = get(client, ep)
    assert [e["stale"] for e in ep["exports"]] == [False]
    ep["pages"][0]["panels"][0]["crop"]["focal"] = [0.5, 0.1]
    assert [e["stale"] for e in save(client, ep).json()["exports"]] == [True]


def test_crop_placement_keeps_the_frame_covered():
    cover = models.Crop(mode="cover", focal=(0.0, 0.5))
    # A square image in a wide frame: scaled to the width, the focal row as central as it can be.
    assert render.placement((0, 0, 200, 100), (50, 50), cover) == (0, -50, 200, 200)
    assert render.placement((0, 0, 200, 100), (50, 50), models.Crop(focal=(0.5, 0.0))) == (0, 0, 200, 200)
    right = models.Crop(mode="cover", focal=(1.0, 0.5))  # the right end of a wide image
    assert render.placement((0, 0, 100, 100), (100, 50), right) == (-100, 0, 200, 100)
    # Contained: all of it shown; the focal point says where in the spare room it sits, and 0 / 1
    # move it the same way as for cover (the live run had a focal row of 0 put it at the bottom).
    assert render.placement((10, 0, 200, 100), (50, 50), models.Crop(mode="contain")) == (60, 0, 100, 100)
    assert render.placement((10, 0, 200, 100), (50, 50), models.Crop(mode="contain", focal=(1.0, 0.5))) == (110, 0, 100, 100)
    assert render.placement((0, 20, 100, 300), (50, 50), models.Crop(mode="contain", focal=(0.5, 0.0))) == (0, 20, 100, 100)
    assert render.placement((0, 20, 100, 300), (50, 50), models.Crop(mode="contain", focal=(0.5, 1.0))) == (0, 220, 100, 100)


def test_a_tail_joins_the_bubble_outline_and_panels_draw_in_reading_order():
    page = models.blank_page(0)
    page.panels[0].lines[0].text = "여기!"
    page.bubbles[0].tail = (0.5, 0.4)
    top = models.Panel(order=0, polygon=models.rect(0.1, 0.05, 0.8, 0.4), lines=page.panels[0].lines)
    page.panels = [models.Panel(order=1, polygon=models.rect(0.1, 0.5, 0.8, 0.4)), top]
    svg = render.page_svg(page, lambda id: None)
    assert " L851 960 Z" in svg  # the outline runs out to the tip and closes
    assert svg.index(f"clip-{top.id}") < svg.index(f"clip-{page.panels[0].id}")
    page.bubbles[0].tail = (0.73, 0.15)  # inside the ellipse: no tail, the outline is the ellipse alone
    assert render.page_svg(page, lambda id: None).count(" L") == 95


# --- phase 3: lettering ----------------------------------------------------------------------------


def test_line_limits_are_the_episodes_settings(client):
    ep = new_episode(client, page_count=1)
    assert ep["settings"] == {"max_chars": 40, "bubbles_per_panel": 3, "colour_mode": "colour", "expand": None, "candidates": 1,
                              "style_tags": "", "style_loras": [],
                              "male_baseline": models.REFERENCE, "female_baseline": models.REFERENCE,
                              "detail_faces": False, "detail_strength": 0.4, "colour_match": False, "scene_colour": {},
                              "unify": {"enabled": False, "strength": 0.25, "steps": 30, "retain_pose": False, "original": []},
                              "upscale": {"enabled": False, "panels": {}, "original": []}, "renderer": "hybrid",
                              "cfg_end": CFG_END}  # fmt: skip
    ep["pages"][0]["panels"][0]["lines"][0]["text"] = "가" * 41
    r = save(client, ep)
    assert r.status_code == 422 and "the limit is 40" in r.json()["detail"]
    r = save(client, ep, settings={"max_chars": 41, "bubbles_per_panel": 3})
    assert r.status_code == 200 and r.json()["settings"]["max_chars"] == 41
    ep = r.json()
    assert save(client, ep, settings={"max_chars": 40, "bubbles_per_panel": 3}).status_code == 422  # the line would break it
    assert get(client, ep)["settings"]["max_chars"] == 41
    assert save(client, ep, settings={"max_chars": 201, "bubbles_per_panel": 3}).status_code == 422


def test_preview_letters_the_draft_as_the_export_will(client):
    ep = new_episode(client, page_count=1)
    page = ep["pages"][0]
    page["panels"][0]["lines"][0].update(text="정말? 믿을 수 없어!", emotion="shout")
    page["sfx"][0]["text"] = "쾅"
    body = client.post(f"/comics/{ep['id']}/preview", json={"page": page}).json()
    objects = {o["kind"]: o for o in body["objects"]}
    bubble, sfx = objects["bubble"], objects["sfx"]
    assert bubble["id"] == page["bubbles"][0]["id"] and bubble["font_id"] == "black-han-sans"
    lo, hi = lettering.text_px(models.Panel.model_validate(page["panels"][0]))  # the panel's range: it fills the page
    assert not bubble["overflow"] and lo <= bubble["font_px"] <= hi and bubble["line_boxes"]
    x, y, w, h = bubble["interior"]
    assert all(x <= lx and lx + lw <= x + w and y <= ly and ly + lh <= y + h for lx, ly, lw, lh in bubble["line_boxes"])
    assert sfx["id"] == page["sfx"][0]["id"] and sfx["font_px"] == 120
    assert len(body["font_manifest_hash"]) == 64
    assert get(client, ep)["revision"] == ep["revision"]  # nothing stored


def test_an_overflowing_line_blocks_the_export(client):
    ep = with_prompt(client, new_episode(client, page_count=1))
    wait_for(client, render_panel(client, ep).json()["job_id"], "done")
    ep = get(client, ep)
    ep["pages"][0]["panels"][0]["lines"][0]["text"] = "가" * 40  # one eojeol
    ep["pages"][0]["bubbles"][0]["box"] = {"x": 0.5, "y": 0.1, "w": 0.05, "h": 0.03}
    ep["pages"][0]["panels"][0]["polygon"] = models.rect(0.45, 0.05, 0.2, 0.1)
    ep = save(client, ep).json()  # an overflow is saved (it is the user's to fix), never exported
    r = export_page(client, ep)
    assert r.status_code == 422 and "does not fit its balloon" in r.json()["detail"]


def test_every_phase_2_bubble_text_becomes_a_valid_line():
    # Phase 2: at most 40 characters besides breaks, breaks unbounded (review rounds 1 and 2).
    from studio.comic.service import _v3_text

    exactly_ten = "\n".join("가" * 11)
    texts = [
        "가" + "\n" * 210, "\n" * 500, "가" * 40 + "\n" * 300, "\n".join("가" * 40), " \n" * 40,
        "\n\n".join(["가나 다"] * 10), "\n" * 5 + "가" + "\n" * 5 + "나" + "\n" * 100 + "다", exactly_ten,
    ]  # fmt: skip
    for text in texts:
        line = models.Line(text=_v3_text(text))
        assert "".join(line.text.split()) == "".join(text.split())  # no dialogue lost
    assert _v3_text(exactly_ten) == exactly_ten


def test_a_phase_2_episode_is_upgraded_at_startup(settings, t2i, fake):
    from studio.jobs.store import Store

    store = Store(settings.db_path)
    top, bottom = str(uuid.uuid4()), str(uuid.uuid4())
    box = {"x": 0.1, "y": 0.1, "w": 0.2, "h": 0.1}  # all four in the top panel, which takes three
    page = {
        "id": str(uuid.uuid4()), "index": 0, "side": "left",
        "panels": [
            {"id": top, "order": 0, "polygon": models.rect(0.05, 0.05, 0.9, 0.4), "prompt": "", "image_id": None, "seed": None},
            {"id": bottom, "order": 1, "polygon": models.rect(0.05, 0.5, 0.9, 0.4), "prompt": "", "image_id": None, "seed": None},
        ],
        # Phase 2 limited characters, not breaks: eleven breaks, and a break in an SFX, were valid.
        "bubbles": [{"id": str(uuid.uuid4()), "text": t, "box": box, "tail": None} for t in ("하나", "둘", "셋 😀", "넷", "\n".join("가" * 12), "\n".join("가" * 40))],
        "sfx": [
            {"id": str(uuid.uuid4()), "text": "쾅", "x": 0.3, "y": 0.8, "size": 100, "rotation": -12},
            {"id": str(uuid.uuid4()), "text": "쾅\n쾅!", "x": 0.6, "y": 0.8, "size": 400, "rotation": 0},
        ],
    }  # fmt: skip
    store.add(Episode(id="old", title="Phase 2", pages_json=json.dumps([page]), schema_version=2))
    store.close()
    with TestClient(create_app(settings, registry(ComicRender(), t2i, fake, FakeDetail()), ModelRegistry({})), base_url="http://127.0.0.1") as c:
        ep = c.get("/comics/old").json()
    panels = {p["id"]: p for p in ep["pages"][0]["panels"]}
    assert [ln["text"] for ln in panels[top]["lines"]] == ["하나", "둘", "셋 😀"]  # no font draws 😀: kept, saves
    # Breaks past MAX_BREAKS become spaces: every character kept.
    forty = "\n".join("가" * 10) + "\n" + " ".join("가" * 30)
    assert [ln["text"] for ln in panels[bottom]["lines"]] == ["넷", "\n".join("가" * 10) + "\n가 가", forty]
    # Its joining spaces make it 69 characters: the limit rises with it, so the episode still saves.
    assert ep["settings"]["max_chars"] == models.length(forty) == 69
    lines = [ln["id"] for p in (panels[top], panels[bottom]) for ln in p["lines"]]
    assert [b["line_id"] for b in ep["pages"][0]["bubbles"]] == lines
    sfx, big = ep["pages"][0]["sfx"]
    assert (sfx["font_px"], sfx["stroke_px"], sfx["font_id"]) == (100, 14, "black-han-sans")
    assert (big["text"], big["font_px"], big["stroke_px"]) == ("쾅 쾅!", 400, 56)
    with TestClient(create_app(settings, registry(ComicRender(), t2i, fake, FakeDetail()), ModelRegistry({})), base_url="http://127.0.0.1") as c:
        assert save(c, ep, title="Phase 2, saved").status_code == 200
