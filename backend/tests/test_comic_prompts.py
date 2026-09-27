"""Comic phase 4: location sheets, scenes, the episode's sheet copies and the resolved render
request. Synthetic sheets, LoRAs and images only."""

import uuid

import pytest
from conftest import wait_for
from fastapi.testclient import TestClient
from pydantic import BaseModel, ConfigDict
from test_characters import upload
from test_comic import FakeT2I, get, new_episode, render_panel, save
from test_lora import kohya, write

from studio.api.app import create_app
from studio.comic import prompts
from studio.comic.models import Panel, Scene, Script, Sheet, rect
from studio.engine.registry import ModelRegistry
from studio.pipelines.anima_base import LoraRef
from studio.pipelines.base import registry
from studio.recipes.comic import ComicRender


class LoraT2IRequest(BaseModel):
    """t2i.anima's LoRA and character fields, validated as the real request does."""

    model_config = ConfigDict(extra="allow")
    prompt: str
    seed: int = 1234
    loras: list[LoraRef] = []
    characters: list[int] = []


class LoraT2I(FakeT2I):
    Request = LoraT2IRequest


@pytest.fixture
def t2i():
    return LoraT2I()


@pytest.fixture
def c(settings, t2i, fake):
    for n in "abcdefghi":
        write(settings.loras_dir / f"{n}.safetensors", kohya(40))
    with TestClient(create_app(settings, registry(ComicRender(), t2i, fake), ModelRegistry({})), base_url="http://127.0.0.1") as client:
        yield client


def lora(n, s=1.0):
    return {"name": f"{n}.safetensors", "strength_model": s, "strength_te": 1.0}


def character(c, name, tags="", anima=(), **extra):
    r = c.post("/characters", json={"name": name, "tags": tags, "loras": {"anima": list(anima), **extra}})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def location(c, name="Scratch café", tags="cafe, indoors, table", anima=(), references=()):
    r = c.post("/locations", json={"name": name, "tags": tags, "loras": {"anima": list(anima)}, "references": list(references)})
    assert r.status_code == 201, r.text
    return r.json()


def bound(c, ep, leads=(), loc=None, lighting="window light", time="afternoon", prompt="1girl, sitting"):
    """The first panel given a prompt, the leads and one scene at the location; saved."""
    scene = {"id": str(uuid.uuid4()), "location_id": loc, "lighting_tags": lighting, "time_tags": time}
    p = ep["pages"][0]["panels"][0]
    p.update(prompt=prompt, leads=list(leads), scene_id=scene["id"])
    r = save(c, ep, scenes=[scene])
    assert r.status_code == 200, r.text
    return r.json()


def rendered(c, t2i, ep):
    r = render_panel(c, ep)
    assert r.status_code == 202, r.text
    assert wait_for(c, r.json()["job_id"], "done", "failed")["status"] == "done"
    return get(c, ep), t2i.requests[-1]


# --- the resolver ----------------------------------------------------------------------------------


def sheet(id, tags="", loras=()):
    return Sheet(id=id, name=f"s{id}", tags=tags, loras=list(loras), hash="h")


def test_layers_join_in_order_each_tag_once_and_weights_stay_whole():
    scene = Scene(location_id=7, lighting_tags="Window light, (warm:1.2)", time_tags="afternoon, indoors")
    sc = Script(scenes=[scene], sheets={"characters": {1: sheet(1, "aoi, blue hair, (school uniform, red ribbon:1.1)"), 2: sheet(2, "ren, blue_hair")},
                                        "locations": {7: sheet(7, "cafe, indoors, window light")}})
    p = Panel(polygon=rect(0, 0, 1, 1), prompt="1girl, (smile:1.2), Aoi,", leads=[1, 2], scene_id=scene.id)
    r = prompts.resolve(p, sc)
    assert r.prompt == "1girl, (smile:1.2), Aoi, blue hair, (school uniform, red ribbon:1.1), ren, cafe, indoors, window light, (warm:1.2), afternoon"
    items = [prompts.tags.normalise(t) for t in prompts.split(r.prompt)]
    assert len(items) == len(set(items))


def test_a_panel_with_nothing_bound_keeps_its_prompt_verbatim():
    p = Panel(polygon=rect(0, 0, 1, 1), prompt="1girl, cafe,  ")
    assert prompts.resolve(p, Script()).prompt == "1girl, cafe,  "
    assert prompts.split(r"a \(b, c\), (d, e)") == [r"a \(b", r"c\)", "(d, e)"]


def test_loras_merge_leads_in_order_then_the_location_first_name_wins():
    scene = Scene(location_id=9)
    sc = Script(scenes=[scene], sheets={"characters": {1: sheet(1, loras=[lora("a", 0.5), lora("b")]), 2: sheet(2, loras=[lora("a", 0.9), lora("c")])},
                                        "locations": {9: sheet(9, loras=[lora("c", 0.1), lora("d")])}})
    r = prompts.resolve(Panel(polygon=rect(0, 0, 1, 1), prompt="x", leads=[1, 2], scene_id=scene.id), sc)
    assert [(x["name"][0], x["strength_model"]) for x in r.loras] == [("a", 0.5), ("b", 1.0), ("c", 1.0), ("d", 1.0)]


# --- location sheets -------------------------------------------------------------------------------


def test_location_crud_names_references_and_warnings(c, settings):
    ref = upload(c)
    made = location(c, name="  Scratch café  ", anima=[{"name": "a.safetensors"}], references=[ref])
    assert made["name"] == "Scratch café" and made["loras"]["anima"][0]["strength_te"] == 1.0 and made["warnings"] == []
    assert c.post("/locations", json={"name": "Scratch café"}).status_code == 409
    assert c.post("/locations", json={"name": "B", "references": [ref] * 10}).status_code == 422
    assert c.post("/locations", json={"name": "B", "references": [upload(c, "mask")]}).status_code == 422
    assert c.post("/locations", json={"name": "B", "references": [9999]}).status_code == 422
    assert c.post("/locations", json={"name": "B", "loras": {"anima": [{"name": "nope.safetensors"}]}}).status_code == 422
    patched = c.patch(f"/locations/{made['id']}", json={"tags": "cafe, night"}).json()
    assert patched["tags"] == "cafe, night" and patched["references"] == [ref]
    (settings.loras_dir / "a.safetensors").unlink()
    c.delete(f"/artifacts/{ref}")
    [listed] = c.get("/locations").json()
    assert any("a.safetensors" in w for w in listed["warnings"])
    assert c.delete(f"/locations/{made['id']}").status_code == 204
    assert c.get("/locations").json() == [] and c.delete(f"/locations/{made['id']}").status_code == 404


# --- binding, rendering, refreshing ----------------------------------------------------------------


def test_the_render_request_is_resolved_once_with_no_characters_and_no_reference(c, t2i):
    ref = upload(c)
    aoi = character(c, "Aoi", "aoi, blue hair, sitting", [lora("a", 0.7)])
    loc = location(c, anima=[lora("a", 0.2), lora("b")], references=[ref])["id"]
    ep = bound(c, new_episode(c), leads=[aoi], loc=loc)
    doc, req = rendered(c, t2i, ep)
    assert req["prompt"] == "1girl, sitting, aoi, blue hair, cafe, indoors, table, window light, afternoon"
    assert req["characters"] == [] and not {"references", "source", "controls"} & req.keys()
    assert [(x["name"], x["strength_model"]) for x in req["loras"]] == [("a.safetensors", 0.7), ("b.safetensors", 1.0)]
    stage = doc["panels"][ep["pages"][0]["panels"][0]["id"]]
    snap = stage["snapshot"]
    assert stage["status"] == "review" and snap["prompt"] == req["prompt"] and snap["seed"] == req["seed"]
    assert [s["id"] for s in snap["leads"]] == [aoi] and snap["location"]["id"] == loc and snap["extras"] == []
    assert "references" not in snap["location"]  # the person's aid only
    assert {s["kind"]: s["live"] for s in doc["sheets"]} == {"character": "same", "location": "same"}


def test_a_sheet_edit_waits_for_an_explicit_refresh(c, t2i):
    aoi = character(c, "Aoi", "aoi, blue hair")
    loc = location(c)["id"]
    ep = bound(c, new_episode(c), leads=[aoi], loc=loc)
    pid = ep["pages"][0]["panels"][0]["id"]
    doc, first = rendered(c, t2i, ep)
    c.patch(f"/locations/{loc}", json={"tags": "cafe, rain, neon"})
    c.patch(f"/characters/{aoi}", json={"name": "Aoi Sora"})  # a name only: no render reads it
    doc = get(c, ep)
    assert doc["panels"][pid]["status"] == "review"  # the episode still holds its copies
    assert {s["kind"]: s["live"] for s in doc["sheets"]} == {"character": "changed", "location": "changed"}
    body = {"expected_revision": doc["revision"]}
    preview = c.post(f"/comics/{ep['id']}/refresh-sheets", json=body).json()
    assert {(x["kind"], x["renders"]) for x in preview["changes"]} == {("character", False), ("location", True)}
    assert [a["panel_id"] for a in preview["affected"]] == [pid] and preview["revision"] == doc["revision"]
    assert get(c, ep)["revision"] == doc["revision"]  # a preview writes nothing
    reviewed = {**body, "apply": True, "review": preview["review"]}
    assert c.post(f"/comics/{ep['id']}/refresh-sheets", json={**reviewed, "expected_revision": 1}).status_code == 409
    assert c.post(f"/comics/{ep['id']}/refresh-sheets", json={**body, "apply": True}).status_code == 409  # unreviewed
    c.patch(f"/locations/{loc}", json={"tags": "cafe, rain, neon, crowd"})  # edited after the review
    stale = c.post(f"/comics/{ep['id']}/refresh-sheets", json=reviewed)
    assert stale.status_code == 409 and "review the refresh again" in stale.json()["detail"]
    assert get(c, ep)["revision"] == doc["revision"]  # nothing applied unseen
    again = c.post(f"/comics/{ep['id']}/refresh-sheets", json=body).json()
    done = c.post(f"/comics/{ep['id']}/refresh-sheets", json={**reviewed, "review": again["review"]}).json()
    doc = get(c, ep)
    assert done["revision"] == doc["revision"] == body["expected_revision"] + 1
    assert doc["panels"][pid]["status"] == "stale" and doc["pages"][0]["panels"][0]["image_id"] is not None
    ep = doc
    _, second = rendered(c, t2i, ep)
    assert "rain, neon, crowd" in second["prompt"] and "rain" not in first["prompt"]


def test_a_refresh_by_scene_leaves_the_other_sheets(c, t2i):
    aoi, loc = character(c, "Aoi", "aoi"), location(c)["id"]
    ep = bound(c, new_episode(c), leads=[aoi], loc=loc)
    c.patch(f"/characters/{aoi}", json={"tags": "aoi, red eyes"})
    c.patch(f"/locations/{loc}", json={"tags": "park"})
    scene = ep["scenes"][0]["id"]
    body = {"expected_revision": ep["revision"], "scene_ids": [scene]}
    review = c.post(f"/comics/{ep['id']}/refresh-sheets", json=body).json()["review"]
    r = c.post(f"/comics/{ep['id']}/refresh-sheets", json={**body, "apply": True, "review": review}).json()
    assert [x["kind"] for x in r["changes"]] == ["location"]
    lives = {s["kind"]: s["live"] for s in get(c, ep)["sheets"]}
    assert lives == {"character": "changed", "location": "same"}


def test_replay_survives_deleting_the_sheets(c, t2i):
    aoi, loc = character(c, "Aoi", "aoi, blue hair"), location(c)["id"]
    ep = bound(c, new_episode(c), leads=[aoi], loc=loc)
    doc, first = rendered(c, t2i, ep)
    c.delete(f"/characters/{aoi}")
    c.delete(f"/locations/{loc}")
    doc = get(c, ep)
    assert {s["live"] for s in doc["sheets"]} == {"deleted"}
    assert save(c, doc).status_code == 200  # the copies still bind the panel
    doc = get(c, ep)
    _, again = rendered(c, t2i, doc)
    assert again["prompt"] == first["prompt"] and again["loras"] == first["loras"]
    r = c.post(f"/comics/{ep['id']}/refresh-sheets", json={"expected_revision": get(c, ep)["revision"]}).json()
    assert r["changes"] == [] and r["affected"] == [] and len(r["warnings"]) == 2


def test_binding_refuses_missing_sheets_scenes_and_a_fourth_lead(c):
    ep = new_episode(c)
    p = ep["pages"][0]["panels"][0]
    p.update(prompt="x", leads=[999])
    r = save(c, ep)
    assert r.status_code == 422 and "character #999" in r.text
    ids = [character(c, n) for n in "ABCD"]
    p.update(leads=ids)
    assert save(c, ep).status_code == 422
    p.update(leads=[ids[0], ids[0]])
    assert save(c, ep).status_code == 422
    p.update(leads=[], scene_id=str(uuid.uuid4()))
    assert "scene" in save(c, ep).text
    p.update(scene_id=None)
    r = save(c, ep, scenes=[{"location_id": 999}])
    assert r.status_code == 422 and "location #999" in r.text


def test_merged_loras_past_eight_are_refused_before_the_queue(c):
    aoi = character(c, "Aoi", "aoi", [lora(n) for n in "abcde"])
    loc = location(c, anima=[lora(n) for n in "efghi"])["id"]
    ep = bound(c, new_episode(c), leads=[aoi], loc=loc)
    r = render_panel(c, ep)
    assert r.status_code == 422 and "Aoi, Scratch café bring the LoRAs to 9" in r.text
    preview = c.post(f"/comics/{ep['id']}/preview", json={"page": ep["pages"][0]}).json()
    assert "9" in preview["resolved"][ep["pages"][0]["panels"][0]["id"]]["error"]


def test_a_sheet_without_anima_loras_brings_none_and_a_removed_file_is_named(c, settings):
    aoi = character(c, "Aoi", "aoi", [lora("a")])
    loc = location(c, anima=[lora("b")])["id"]
    ep = bound(c, new_episode(c), leads=[aoi], loc=loc)
    (settings.loras_dir / "b.safetensors").unlink()
    r = render_panel(c, ep)
    assert r.status_code == 422 and "b.safetensors" in r.text
    warned = c.post(f"/comics/{ep['id']}/refresh-sheets", json={"expected_revision": ep["revision"]}).json()["warnings"]
    assert any("b.safetensors" in w for w in warned)
    sc = Script(sheets={"characters": {1: prompts.sheet(type("Row", (), {"id": 1, "name": "W", "tags": "w,", "loras": {"wan": [lora("x")]}})())}})
    assert sc.sheets.characters[1].loras == [] and sc.sheets.characters[1].tags == "w"


def test_the_preview_resolves_draft_scenes_and_unsaved_leads_without_storing(c):
    aoi = character(c, "Aoi", "aoi, blue hair")
    ep = new_episode(c)
    page = ep["pages"][0]
    scene = {"id": str(uuid.uuid4()), "lighting_tags": "dusk"}
    page["panels"][0].update(prompt="1girl", leads=[aoi], scene_id=scene["id"])
    r = c.post(f"/comics/{ep['id']}/preview", json={"page": page, "scenes": [scene]})
    assert r.status_code == 200, r.text
    assert r.json()["resolved"][page["panels"][0]["id"]]["prompt"] == "1girl, aoi, blue hair, dusk"
    doc = get(c, ep)
    assert doc["revision"] == ep["revision"] and doc["sheets"] == [] and doc["scenes"] == []
    saved = save(c, ep, scenes=[scene]).json()
    assert r.json()["input_hashes"] == c.post(f"/comics/{ep['id']}/preview", json={"page": saved["pages"][0]}).json()["input_hashes"]


def test_a_deleted_sheets_id_is_never_reused(c):
    """An episode keeps copies by sheet id: a new sheet taking a deleted one's id would pass for it."""
    for path, make in (("/locations", lambda n: location(c, name=n)["id"]), ("/characters", lambda n: character(c, n))):
        make("one")
        second = make("two")
        c.delete(f"{path}/{second}")
        assert make("three") > second


def test_an_old_sheet_table_is_rebuilt_with_its_rows(tmp_path):
    import sqlite3

    from studio.jobs.store import Character, Store

    db = tmp_path / "old.db"
    con = sqlite3.connect(db)
    con.execute(
        "CREATE TABLE character (id INTEGER NOT NULL, name VARCHAR NOT NULL, tags VARCHAR NOT NULL, loras JSON, "
        "\"references\" JSON, note VARCHAR NOT NULL, created_at DATETIME NOT NULL, updated_at DATETIME NOT NULL, "
        "PRIMARY KEY (id), UNIQUE (name))"
    )
    con.execute("INSERT INTO character VALUES (1, 'Aoi', 'blue hair', '{}', '[]', '', '2026-01-01', '2026-01-01'), "
                "(2, 'Ren', '', '{}', '[]', '', '2026-01-01', '2026-01-01')")
    con.commit()
    con.close()
    store = Store(db)
    assert [(r.id, r.name, r.tags) for r in store.characters()] == [(1, "Aoi", "blue hair"), (2, "Ren", "")]
    store.delete(Character, 2)
    assert store.add(Character(name="Mio")).id == 3
    store.close()
    Store(db).close()  # a second start finds nothing to rebuild


def test_a_rebuild_that_fails_leaves_the_old_table_whole(tmp_path):
    """Rename, create, copy and drop are one transaction: a copy that fails renames nothing."""
    import sqlite3

    import pytest

    from studio.jobs.store import Store

    db = tmp_path / "old.db"
    con = sqlite3.connect(db)  # tags may be NULL here and not in the new table: the copy fails after the rename
    con.execute(
        "CREATE TABLE character (id INTEGER NOT NULL, name VARCHAR NOT NULL, tags VARCHAR, loras JSON, "
        "\"references\" JSON, note VARCHAR NOT NULL, created_at DATETIME NOT NULL, updated_at DATETIME NOT NULL, "
        "PRIMARY KEY (id), UNIQUE (name))"
    )
    con.execute("INSERT INTO character VALUES (1, 'Aoi', NULL, '{}', '[]', '', '2026-01-01', '2026-01-01')")
    con.commit()
    con.close()
    with pytest.raises(sqlite3.IntegrityError):
        Store(db)
    con = sqlite3.connect(db)
    tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
    assert "character_old" not in tables and con.execute("SELECT id, name FROM character").fetchall() == [(1, "Aoi")]
    con.close()


def test_a_scene_edit_stales_its_panels_and_nothing_else(c, t2i):
    ep = bound(c, new_episode(c), lighting="dawn")
    pid = ep["pages"][0]["panels"][0]["id"]
    doc, _ = rendered(c, t2i, ep)
    doc["scenes"][0]["time_tags"] = "evening"
    assert save(c, doc, scenes=doc["scenes"]).json()["panels"][pid]["status"] == "stale"
