"""MOSS 4: the `moss_page` renderer. A page drawn once by t2i.moss from its JSON layout, started from
a scaffold of its frames, cut into its panels, its sounds written back locked, its balloons left
vector for the bubble stage, its cuts left as drawn by the colour match. A fake t2i.moss behind its
real request; no SeedVR2."""

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from test_comic import FakeMoss, get, save
from test_comic_moss import rendered, stored, two_leads

from studio.api.app import create_app
from studio.comic import pagelayout, service
from studio.engine.registry import ModelRegistry
from studio.pipelines import t2i_moss
from studio.pipelines.base import Output, registry
from studio.recipes.comic import ComicPageCut, ComicPageRender, ComicPageScaffold, ComicRender


class PageMoss(FakeMoss):
    """t2i.moss as a grey page at the request's size."""

    def run(self, req, ctx):
        self.requests.append(req.model_dump())
        im = Image.new("RGB", t2i_moss.size(req.ratios[0], req.megapixels), (150, 150, 160))
        yield Output(image=im, seed=req.seed, params=req.model_dump(), parents=[req.reference] if req.reference is not None else [])


@pytest.fixture
def pw(settings, fake):
    settings.loras_dir.mkdir(parents=True, exist_ok=True)
    (settings.loras_dir / t2i_moss.CHARREF).write_bytes(b"charref")

    class World:
        moss = PageMoss()

    world = World()
    pipelines = registry(ComicRender(None, None, settings), world.moss, ComicPageRender(), ComicPageCut(), ComicPageScaffold(), fake)
    with TestClient(create_app(settings, pipelines, ModelRegistry({})), base_url="http://127.0.0.1") as c:
        world.c, world.data = c, settings.data_dir
        yield world


def page_episode(c):
    """two_leads on moss_page: panel 1 (Hana and Mina, two lines) over panel 2 (Mina), a sound in panel 2."""
    ep, mina, _, refs = two_leads(c, renderer="moss_page", second={"prompt": "1girl, rain", "leads": []})
    page = ep["pages"][0]
    next(p for p in page["panels"] if p["order"] == 1)["leads"] = [mina]
    page["sfx"] = [{"text": "쏴아", "x": 0.5, "y": 0.75}]
    r = save(c, ep)
    assert r.status_code == 200, r.text
    return r.json(), mina, refs


def layout_now(c, ep):
    row = stored(c, ep)
    ps, sc, es = service.pages(row), service.script(row), service.settings(row)
    return ps, service.page_layout(ps[0], sc, es, ps)


def page_run(c, ep) -> dict:
    st = service.state(stored(c, ep))
    return st["runs"][st["page_runs"][ep["pages"][0]["id"]]]


def test_a_moss_page_is_one_t2i_moss_render_of_its_layout_from_its_frames_cut_into_its_panels(pw):
    ep, mina, refs = page_episode(pw.c)
    ps, lay = layout_now(pw.c, ep)
    second = next(p for p in ep["pages"][0]["panels"] if p["order"] == 1)["id"]
    ep = rendered(pw.c, ep, panel=second)  # either panel renders the whole page
    [req] = pw.moss.requests
    assert req["ratios"] == ["1024:1440"] and t2i_moss.size(req["ratios"][0], req["megapixels"]) == (1024, 1440)
    assert req["prompt"] == lay.prompt and req["negative_prompt"] == pagelayout.NEGATIVE
    assert req["reference"] == refs["mina"][0] and (req["steps"], req["cfg"], req["strength"]) == (50, 3.0, 0.9)
    # Started from the layout's scaffold: grey inside each frame, white in the gutters.
    scaffold = pw.c.get(f"/artifacts/{req['init']}").json()
    assert scaffold["pipeline"] == "comic.page_scaffold" and (scaffold["width"], scaffold["height"]) == (1024, 1440)
    with Image.open(pw.data / scaffold["path"]) as im:
        for p in ps[0].panels:
            x0, y0, x1, y1 = lay.t.box_to_canvas(pagelayout.frame_box(p))
            assert im.getpixel((int((x0 + x1) / 2), int((y0 + y1) / 2))) == ComicPageScaffold.FILL
        assert im.getpixel((2, 2)) == (255, 255, 255)
    doc = get(pw.c, ep)
    page = doc["pages"][0]
    for p in page["panels"]:
        stage = doc["panels"][p["id"]]
        assert stage["status"] == "review" and stage["snapshot"]["renderer"] == "moss_page"
        assert stage["snapshot"]["picture"] == {"lead": mina, "artifact_id": refs["mina"][0]}
        assert [s["stage"] for s in stage["snapshot"]["skipped"]] == ["detail", "unify", "colour"]
        art = pw.c.get(f"/artifacts/{p['image_id']}").json()
        x0, y0, x1, y1 = lay.t.cut(pagelayout.frame_box(service.panel(ps, p["id"])))
        assert art["pipeline"] == "comic.page_cut" and (art["width"], art["height"]) == (x1 - x0, y1 - y0)
    # The page run: no SeedVR2 here, so the page was resized and said so.
    run = page_run(pw.c, ep)
    assert run["status"] == "done" and run["upscale"] is None and "SeedVR2 cannot run" in run["notice"] and run["timing"]["total"] > 0
    # The sound took its layout place, locked (the model drew it, so it is not lettered again); the
    # balloons stay vector and unlocked for the bubble stage. Nothing stales.
    assert all(s["position_locked"] for s in page["sfx"])
    assert not any(b["position_locked"] or b["mode"] != "vector" for b in page["bubbles"])
    assert {doc["panels"][p["id"]]["status"] for p in page["panels"]} == {"review"}
    svg = pw.c.post(f"/comics/{ep['id']}/preview", json={"page": page}).json()["svg"]
    assert page["sfx"][0]["id"] not in svg and page["bubbles"][0]["id"] in svg


def test_the_colour_match_leaves_the_cuts_of_a_page_as_drawn(pw):
    ep, *_ = page_episode(pw.c)
    ep = rendered(pw.c, ep, panel=ep["pages"][0]["panels"][0]["id"])
    row = stored(pw.c, ep)
    ps, sc, es = service.pages(row), service.script(row), service.settings(row)
    assert es.colour_match
    _, panels = service.colour_view(ps, service.state(row), sc, es)
    assert len(panels) == 2 and {(v["planned"], v["required"]) for v in panels.values()} == {("identity", False)}
