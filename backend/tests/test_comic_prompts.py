"""Comic phase 4: location sheets, scenes, the episode's sheet copies and the resolved render
request; phase 8: monochrome. Synthetic sheets, LoRAs, prompts and images only."""

import io
import re
import uuid
from typing import get_args

import numpy as np
import pytest
from conftest import wait_for
from fastapi.testclient import TestClient
from PIL import Image
from pydantic import BaseModel, ConfigDict
from test_characters import upload
from test_comic import FakeDetail, FakeT2I, get, new_episode, render_panel, save
from test_lora import kohya, write

from studio.api.app import create_app
from studio.comic import prompts, render
from studio.comic.models import Panel, Scene, Script, Sheet, rect
from studio.engine.llm import Variant
from studio.engine.prompt import parse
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
    with TestClient(create_app(settings, registry(ComicRender(), t2i, fake, FakeDetail()), ModelRegistry({})), base_url="http://127.0.0.1") as client:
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


# --- monochrome (phase 8) --------------------------------------------------------------------------

MONO = "monochrome, greyscale, screentone"


def leaf_weights(text: str) -> dict[str, set[float]]:
    """Each tag or clause and the weights the engine's parser gives it."""
    out: dict[str, set[float]] = {}
    for segment, w in parse(text):
        for leaf in re.split(r",|\.(?:\s|$)", segment):
            if leaf.strip():
                out.setdefault(leaf.strip(), set()).add(round(w, 6))
    return out


@pytest.mark.parametrize("given, positive, removed", [
    ("1girl, blue hair, smile", f"{MONO}, 1girl, smile", ["blue hair"]),
    # weighted: the group keeps its weight and loses only its colour tags, or goes whole
    ("(smile, blue hair:1.2), cafe", f"{MONO}, (smile:1.2), cafe", ["blue hair"]),
    ("((red eyes)), (blue_hair:0.8), cafe", f"{MONO}, cafe", ["red eyes", "blue_hair"]),
    ("(1girl, (smile, (silver hair:1.1)):1.3), cafe", f"{MONO}, (1girl, (smile):1.3), cafe", ["silver hair"]),
    # a group without a weight whose kept text ends in ":1.2" still holds that text at ×1.1
    ("(smile:1.2, blue hair), cafe", f"{MONO}, (smile:1.2,), cafe", ["blue hair"]),
    ("((smile:1.2, blue hair)), cafe", f"{MONO}, ((smile:1.2,)), cafe", ["blue hair"]),  # ×1.21, not an absolute 1.1
    # the studio has no schedule syntax: a bracketed schedule is one tag's text
    ("[blue hair:red hair:0.5], cafe", f"{MONO}, cafe", ["[blue hair:red hair:0.5]"]),
    # multiword, underscores, hyphens and the listed compounds
    ("light_blue_hair, two-tone hair, multicolored hair, gradient hair, red-eyes, cafe", f"{MONO}, cafe",
     ["light_blue_hair", "two-tone hair", "multicolored hair", "gradient hair", "red-eyes"]),
    # whole words only: substrings and unrelated words stay
    ("bored, hundred, shredded paper, goldfish, whiteboard, credits, tired", f"{MONO}, bored, hundred, shredded paper, goldfish, whiteboard, credits, tired", []),
    # Unicode: NFKC and case folding (full-width letters, an ideographic space, capitals)
    ("ＢＬＵＥ　ＨＡＩＲ, Red Eyes, cafe", f"{MONO}, cafe", ["ＢＬＵＥ　ＨＡＩＲ", "Red Eyes"]),
    # escaped parentheses are text
    (r"orange \(fruit\), rem \(re:zero\)", rf"{MONO}, rem \(re:zero\)", [r"orange \(fruit\)"]),
    # as the engine, a backslash escapes only a parenthesis: `\,` is still a comma, `\\(` a literal (
    (r"1girl, smile\, blue hair, cafe", rf"{MONO}, 1girl, smile\, cafe", ["blue hair"]),
    (r"a \\(b, blue hair", rf"{MONO}, a \\(b", ["blue hair"]),
    (r"(a\\), blue hair), cafe", rf"{MONO}, (a\\)), cafe", ["blue hair"]),
    # an expansion's caption: a clause naming a colour goes, its sentence end stays
    ("1girl, cafe. A girl with red hair sits, smiling.", f"{MONO}, 1girl, cafe. smiling.", ["A girl with red hair sits"]),
    ("1girl, blue sky. A girl sits.", f"{MONO}, 1girl. A girl sits.", ["blue sky"]),
    # the mono tags once
    ("monochrome, blue sky, screentone", "greyscale, monochrome, screentone", ["blue sky"]),
    ("blue hair", MONO, ["blue hair"]),
])
def test_monochrome_removes_every_colour_tag_and_keeps_the_syntax(given, positive, removed):
    fin = prompts.finalise(given, "monochrome", "render")
    assert (fin.positive, fin.removed) == (positive, removed)
    before, after = leaf_weights(given), leaf_weights(fin.positive)
    assert all(after[t] <= before.get(t, set()) for t in after if t not in prompts.MONO_TAGS), (before, after)
    assert prompts.finalise(given, "colour", "render").positive == given  # colour sends it as given
    left = prompts.split(fin.positive)
    assert not any(prompts.names_colour(t) for t in left if "(" not in t)


def test_split_escapes_only_parentheses_as_the_engine_does():
    assert prompts.split(r"a\, b, c \(d, e\), (f, g)") == ["a\\", "b", r"c \(d", r"e\)", "(f, g)"]


@pytest.mark.parametrize("purpose", get_args(prompts.Purpose))
def test_every_prompt_purpose_is_finalised_alike(purpose):
    fin = prompts.finalise("1girl, (red eyes:1.2), cafe", "monochrome", purpose)
    assert fin.positive == f"{MONO}, 1girl, cafe"
    assert fin.mono() == {"enabled": True, "dictionary_version": prompts.colour_words()[0], "purpose": purpose, "removed_tags": ["red eyes"]}


def test_unbalanced_parentheses_are_refused_in_monochrome_only():
    for bad in ("1girl, (blue hair", "1girl), blue hair"):
        with pytest.raises(prompts.Syntax):
            prompts.finalise(bad, "monochrome", "render")
        assert prompts.finalise(bad, "colour", "render").positive == bad


def test_the_dictionary_is_versioned_and_keeps_greyscale_out():
    version, words, phrases = prompts.colour_words()
    assert isinstance(version, int) and {"red", "grey", "gray", "blonde", "colorful", "multicolored"} <= words
    assert ("two", "tone") in phrases
    assert not any(prompts.names_colour(t) for t in prompts.MONO_TAGS)


def mono_scene(c, ep, aoi, loc, extras=()):
    """Panel 1 with a blue-haired lead, a red-light location, a green-jacket extra; saved in the
    episode's monochrome with one Korean line."""
    scene = {"id": str(uuid.uuid4()), "location_id": loc, "lighting_tags": "red light, (golden hour:1.1)", "time_tags": "night"}
    p = ep["pages"][0]["panels"][0]
    p.update(prompt="1girl, (smile, blue eyes:1.2), holding cup", leads=[aoi], scene_id=scene["id"], extras=list(extras))
    p["lines"][0]["text"] = "빨간 불빛 아래에서"
    r = save(c, ep, scenes=[scene], settings={"max_chars": 40, "bubbles_per_panel": 3, "colour_mode": "monochrome"})
    assert r.status_code == 200, r.text
    return r.json()


def test_a_monochrome_render_sends_no_colour_and_keeps_the_sources(c, t2i):
    aoi = character(c, "Aoi", "aoi, blue hair, red eyes, school uniform")
    loc = location(c, tags="cafe, indoors, neon sign, pink lights")["id"]
    ep = mono_scene(c, new_episode(c), aoi, loc)
    doc, req = rendered(c, t2i, ep)
    assert req["prompt"] == f"{MONO}, 1girl, (smile:1.2), holding cup, aoi, school uniform, cafe, indoors, neon sign, night"
    assert req["characters"] == [] and req.get("expand") is None
    snap = doc["panels"][ep["pages"][0]["panels"][0]["id"]]["snapshot"]
    assert snap["colour_mode"] == "monochrome" and snap["prompt"] == req["prompt"] and snap["expand"] is None
    assert snap["mono"]["removed_tags"] == ["blue eyes", "blue hair", "red eyes", "pink lights", "red light", "golden hour"]
    # the sources stay as written
    assert {s["name"]: s["tags"] for s in doc["sheets"]} == {"Aoi": "aoi, blue hair, red eyes, school uniform", "Scratch café": "cafe, indoors, neon sign, pink lights"}
    assert next(x for x in c.get("/characters").json() if x["id"] == aoi)["tags"] == "aoi, blue hair, red eyes, school uniform"
    assert doc["scenes"][0]["lighting_tags"] == "red light, (golden hour:1.1)"
    panel = doc["pages"][0]["panels"][0]
    assert panel["prompt"] == "1girl, (smile, blue eyes:1.2), holding cup" and panel["lines"][0]["text"] == "빨간 불빛 아래에서"


def test_an_extras_colour_tags_go_too(c, t2i):
    ep = new_episode(c)
    extra = {"id": str(uuid.uuid4()), "name": "Barista", "tags": "1boy, green apron, apron"}
    ep["pages"][0]["panels"][0].update(prompt="cafe", extras=[extra["id"]])
    sc = Script(extras=[extra])
    p = Panel.model_validate(ep["pages"][0]["panels"][0])
    fin = prompts.finalise(prompts.resolve(p, sc).prompt, "monochrome", "render")
    assert fin.positive == f"{MONO}, cafe, 1boy, apron" and fin.removed == ["green apron"]


def test_switching_the_mode_stales_only_the_panels_it_changes(c, t2i):
    ep = new_episode(c)
    ep["pages"][0]["panels"][0]["prompt"] = "1girl, cafe"  # no colour tag: monochrome still changes it
    ep = save(c, ep).json()
    ep["pages"][0]["panels"].append({**ep["pages"][0]["panels"][0], "id": str(uuid.uuid4()), "order": 1, "lines": [],
                                     "polygon": [[0.1, 0.1], [0.3, 0.1], [0.3, 0.3], [0.1, 0.3]], "prompt": "1boy, window"})
    ep["pages"][0]["panels"][0]["polygon"] = [[0.5, 0.5], [0.9, 0.5], [0.9, 0.9], [0.5, 0.9]]
    ep = save(c, ep).json()
    one, two = (p["id"] for p in ep["pages"][0]["panels"])
    for pid in (one, two):
        r = render_panel(c, ep, panel=pid)
        wait_for(c, r.json()["job_id"], "done")
        ep = get(c, ep)
    before = c.post(f"/comics/{ep['id']}/exports", json={"expected_revision": ep["revision"], "format": "png", "page_ids": [ep["pages"][0]["id"]]})
    assert before.status_code == 200, before.text
    # the second panel keeps colour by an explicit override; the episode turns monochrome
    ep["pages"][0]["panels"][1]["colour_mode"] = "colour"
    colour_hashes = {pid: get(c, ep)["panels"][pid]["input_hash"] for pid in (one, two)}
    ep = save(c, ep, settings={"max_chars": 40, "bubbles_per_panel": 3, "colour_mode": "monochrome"}).json()
    assert ep["panels"][one]["status"] == "stale" and ep["panels"][two]["status"] == "review"
    assert ep["pages"][0]["panels"][0]["image_id"] is not None  # the old image stays until a rerender
    assert ep["exports"][0]["stale"]
    # back to colour: the renders read current again, as they were made
    ep = save(c, ep, settings={"max_chars": 40, "bubbles_per_panel": 3, "colour_mode": "colour"}).json()
    assert {pid: ep["panels"][pid]["status"] for pid in (one, two)} == {one: "review", two: "review"}
    assert {pid: ep["panels"][pid]["input_hash"] for pid in (one, two)} == colour_hashes


def test_the_preview_resolves_the_draft_mode_with_what_it_removes(c):
    aoi = character(c, "Aoi", "aoi, blue hair")
    ep = bound(c, new_episode(c), leads=[aoi])
    page = ep["pages"][0]
    body = {"page": page, "settings": {**ep["settings"], "colour_mode": "monochrome"}}
    r = c.post(f"/comics/{ep['id']}/preview", json=body).json()
    res = r["resolved"][page["panels"][0]["id"]]
    assert res["colour_mode"] == "monochrome" and res["removed_tags"] == ["blue hair"] and res["expand"] is False
    assert res["prompt"].startswith(MONO) and "blue" not in res["prompt"]
    stored = c.post(f"/comics/{ep['id']}/preview", json={"page": page}).json()
    assert stored["resolved"][page["panels"][0]["id"]]["colour_mode"] == "colour"
    assert stored["input_hashes"] != r["input_hashes"]
    page["panels"][0]["prompt"] = "1girl, (blue hair"
    bad = c.post(f"/comics/{ep['id']}/preview", json=body).json()["resolved"][page["panels"][0]["id"]]
    assert bad["prompt"] is None and "never closed" in bad["error"]


def test_greyscale_gives_equal_channels_the_same_every_time():
    im = Image.new("RGBA", (8, 8), (30, 90, 220, 128))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    once, again = render.greyscale(buf.getvalue()), render.greyscale(buf.getvalue())
    assert once == again
    grey = Image.open(io.BytesIO(once))
    assert grey.mode == "LA" and grey.getpixel((0, 0))[1] == 128


def test_a_monochrome_page_exports_grey_pixels_only(c, t2i):
    ep = new_episode(c, page_count=1)
    ep["pages"][0]["panels"][0]["prompt"] = "1girl, cafe"
    ep = save(c, ep, settings={"max_chars": 40, "bubbles_per_panel": 3, "colour_mode": "monochrome"}).json()
    run = render_panel(c, ep).json()
    wait_for(c, run["job_id"], "done")
    ep = get(c, ep)

    def export():
        [out] = c.post(f"/comics/{ep['id']}/exports", json={"expected_revision": ep["revision"], "format": "png", "page_ids": [ep["pages"][0]["id"]]}).json()
        return np.asarray(Image.open(io.BytesIO(c.get(f"/comics/{ep['id']}/exports/{out['id']}").content)).convert("RGB")).astype(int)

    px = export()  # the fake t2i draws flat blue (30, 90, 220)
    assert (px[..., 0] == px[..., 1]).all() and (px[..., 1] == px[..., 2]).all()
    assert (px[..., 0] < 255).any()  # the art is there, as grey
    # the panel overridden to colour keeps its blue
    ep["pages"][0]["panels"][0]["colour_mode"] = "colour"
    ep = save(c, ep).json()
    px = export()
    assert ((px[..., 2] - px[..., 0]) > 100).any()


class ColourExpander:
    """An LLM that answers in colour whatever it is locked to."""

    def __init__(self):
        self.locked = []

    def default_model(self, provider):
        return f"{provider}-default"

    def expand(self, locked, idea, n, provider, model):
        self.locked.append((locked, idea))
        return [Variant(rating="safe", characters=[], series=[], general=["1girl", "red eyes", "smile", "blue sky"],
                        caption="A girl with red eyes smiles, under a clear sky.")] * n


@pytest.fixture
def cx(settings, t2i, fake, tmp_path):
    csv = tmp_path / "tags.csv"
    csv.write_text("name,type,count\n1girl,0,9\nred_eyes,0,9\nsmile,0,9\nblue_sky,0,9\n", encoding="utf-8")
    expander = ColourExpander()
    app = create_app(settings, registry(ComicRender(expander, csv), t2i, fake, FakeDetail()), ModelRegistry({}))
    with TestClient(app, base_url="http://127.0.0.1") as client:
        client.expander = expander
        yield client


def test_an_expanded_render_is_expanded_once_then_filtered_again(cx, t2i):
    aoi = character(cx, "Aoi", "aoi, blue hair")
    ep = new_episode(cx)
    ep["pages"][0]["panels"][0].update(prompt="holding cup", leads=[aoi])
    settings = {"max_chars": 40, "bubbles_per_panel": 3, "colour_mode": "monochrome", "expand": {"provider": "gemini", "model": None}}
    ep = save(cx, ep, settings=settings).json()
    doc, req = rendered(cx, t2i, ep)
    [(locked, idea)] = cx.expander.locked
    assert locked == f"{MONO}, holding cup, aoi" and idea == "holding cup"  # locked tags already filtered
    assert req["prompt"] == f"{MONO}, holding cup, aoi, safe, 1girl, smile. under a clear sky." and req.get("expand") is None
    assert req["origin"]["provider"] == "gemini" and req["characters"] == []
    snap = doc["panels"][ep["pages"][0]["panels"][0]["id"]]["snapshot"]
    assert snap["expanded"] and snap["prompt"] == req["prompt"] and snap["expand"]["idea"] == "holding cup"
    assert snap["mono"]["removed_tags"] == ["blue hair", "red eyes", "blue sky", "A girl with red eyes smiles"]
    # expansion is part of what a render depends on
    assert doc["panels"][ep["pages"][0]["panels"][0]["id"]]["status"] == "review"
    settings["expand"] = None
    assert save(cx, doc, settings=settings).json()["panels"][ep["pages"][0]["panels"][0]["id"]]["status"] == "stale"
