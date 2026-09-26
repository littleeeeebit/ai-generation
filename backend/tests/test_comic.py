"""Phase 1 of the comic: episode store, render runs, gallery exclusion and the page PNG."""

import io
import json
import threading
import uuid

import numpy as np
import pytest
from conftest import wait_for
from fastapi.testclient import TestClient
from PIL import Image
from pydantic import BaseModel, ConfigDict
from studio.api.app import create_app
from studio.comic import models, render
from studio.engine.registry import ModelRegistry
from studio.jobs.store import Episode
from studio.pipelines.base import Output, registry
from studio.recipes.comic import ComicRender


class FakeT2IRequest(BaseModel):
    model_config = ConfigDict(extra="allow")
    prompt: str
    seed: int = 1234


class FakeT2I:
    """Stands in for t2i.anima: one flat blue image. Clear `gate` to hold it."""

    name = "t2i.anima"
    Request = FakeT2IRequest

    def __init__(self):
        self.gate = threading.Event()
        self.gate.set()
        self.requests = []

    def run(self, req, ctx):
        self.requests.append(req.model_dump())
        self.gate.wait(10)
        ctx.check_cancel()
        return [Output(image=Image.new("RGB", (64, 90), (30, 90, 220)), seed=req.seed, params=req.model_dump())]


@pytest.fixture
def t2i():
    return FakeT2I()


@pytest.fixture
def client(settings, t2i, fake):
    app = create_app(settings, registry(ComicRender(), t2i, fake), ModelRegistry({}))
    with TestClient(app, base_url="http://127.0.0.1") as c:
        yield c


def new_episode(client, **body):
    r = client.post("/comics", json={"title": "Scratch episode", **body})
    assert r.status_code == 201, r.text
    return r.json()


def save(client, ep, **extra):
    return client.patch(f"/comics/{ep['id']}", json={"expected_revision": ep["revision"], "pages": ep["pages"], **extra})


def render_panel(client, ep, request_id=None):
    panel = ep["pages"][0]["panels"][0]["id"]
    body = {"expected_revision": ep["revision"], "request_id": request_id or str(uuid.uuid4()), "stage": "render", "panel_ids": [panel]}
    return client.post(f"/comics/{ep['id']}/runs", json=body)


def with_prompt(client, ep, prompt="1girl, cafe, holding cup"):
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


def test_stale_revision_is_409_and_text_is_validated(client):
    ep = new_episode(client)
    ep["pages"][0]["bubbles"][0]["text"] = "커피 한 잔\n주세요!"
    saved = save(client, ep)
    assert saved.status_code == 200 and saved.json()["revision"] == 2
    assert save(client, ep).status_code == 409  # still names revision 1
    ep = saved.json()
    ep["pages"][0]["bubbles"][0]["text"] = "가" * 41
    assert save(client, ep).status_code == 422
    ep["pages"][0]["bubbles"][0]["text"] = "ok"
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
    assert t2i.requests[0]["steps"] == 30 and t2i.requests[0]["engine"] == 2 and t2i.requests[0]["batch"] == 1
    ep = client.get(f"/comics/{ep['id']}").json()
    panel = ep["pages"][0]["panels"][0]
    assets = client.get(f"/comics/{ep['id']}/assets").json()
    assert [a["id"] for a in assets] == [panel["image_id"]] and assets[0]["pipeline"] == "t2i.anima"
    assert panel["seed"] == 1234 and ep["panels"][panel["id"]]["status"] == "review"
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
    ep = client.get(f"/comics/{ep['id']}").json()
    ep = with_prompt(client, ep, "1boy, rain")  # edited while the render runs
    t2i.gate.set()
    wait_for(client, run["job_id"], "done")
    ep = client.get(f"/comics/{ep['id']}").json()
    panel = ep["pages"][0]["panels"][0]
    assert panel["image_id"] is None and panel["prompt"] == "1boy, rain"
    assert ep["panels"][panel["id"]]["status"] == "stale"
    assert len(client.get(f"/comics/{ep['id']}/assets").json()) == 1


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
    ep["pages"][0]["bubbles"][0]["text"] = "안녕"
    ep = save(client, ep).json()
    pages = [p["id"] for p in ep["pages"]]
    r = client.post(f"/comics/{ep['id']}/exports", json={"expected_revision": ep["revision"], "format": "png", "page_ids": pages})
    assert r.status_code == 422 and "page 1 is unfinished" in r.json()["detail"]
    run = render_panel(client, ep).json()
    wait_for(client, run["job_id"], "done")
    ep = client.get(f"/comics/{ep['id']}").json()
    stale = client.post(f"/comics/{ep['id']}/exports", json={"expected_revision": 1, "format": "png", "page_ids": pages[:1]})
    assert stale.status_code == 409
    r = client.post(f"/comics/{ep['id']}/exports", json={"expected_revision": ep["revision"], "format": "png", "page_ids": pages[:1]})
    assert r.status_code == 200, r.text
    [out] = r.json()
    png = client.get(f"/comics/{ep['id']}/exports/{out['id']}")
    assert png.status_code == 200 and png.headers["content-type"] == "image/png"
    assert Image.open(io.BytesIO(png.content)).size == (1702, 2400)
    assert client.get(f"/comics/{ep['id']}/exports/../../studio.db").status_code == 404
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
    body = {"expected_revision": ep["revision"], "format": "png", "page_ids": [ep["pages"][0]["id"]]}
    [out] = client.post(f"/comics/{ep['id']}/exports", json=body).json()
    st = json.loads(store.get(Episode, ep["id"]).stage_state_json)
    assert "other-tab" in st["runs"] and out["id"] in st["exports"]


# --- render ------------------------------------------------------------------------------------------


def coloured_page():
    page = models.blank_page(0)
    page.panels[0].image_id = 1
    page.bubbles[0].text = "커피 한 잔\n주세요! <&>"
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
    box = page.panels[0].box
    x0, y0 = round(box.x * render.W), round(box.y * render.H)
    x1, y1 = round((box.x + box.w) * render.W), round((box.y + box.h) * render.H)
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
    for name, entry in manifest["files"].items():
        assert hashlib.sha256((render.FONTS_DIR / name).read_bytes()).hexdigest() == entry["sha256"], name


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
