"""Historical renderer storage and hashes remain readable after hybrid adoption."""

import json
import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from test_characters import upload
from test_comic import get, new_episode, save

from studio.api.app import create_app
from studio.comic import models, service
from studio.engine.registry import ModelRegistry
from studio.jobs.store import Episode
from studio.pipelines.base import registry

MINA, HANA = "mina, 1girl, long hair, black hair", "hana, 1girl, short hair, blonde hair"


@pytest.fixture
def w(settings, fake):
    with TestClient(create_app(settings, registry(fake), ModelRegistry({})), base_url="http://127.0.0.1") as c:
        yield SimpleNamespace(c=c)


def character(c, name, tags, references=()):
    r = c.post("/characters", json={"name": name, "tags": tags, "references": list(references)})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def say(text, ref):
    return {"id": str(uuid.uuid4()), "text": text, "speaker_ref": ref}


def two_leads(c, renderer="moss", second=None, **settings):
    """Page 1: one scene; panel 1 draws Hana and Mina (leads in that order), Mina speaking first, so the
    derived staging stands Mina first; `second`: fields of a panel 2 below it. Each lead has two references."""
    refs = {n: [upload(c), upload(c)] for n in ("mina", "hana")}
    mina, hana = character(c, "Mina", MINA, refs["mina"]), character(c, "Hana", HANA, refs["hana"])
    ep = new_episode(c, page_count=1)
    sid = str(uuid.uuid4())
    page = ep["pages"][0]
    first = page["panels"][0]
    lines = [say("안녕, 하나야.", f"lead:{mina}"), say("미나구나!", f"lead:{hana}")]
    first.update(prompt="2girls, park, bench", leads=[hana, mina], scene_id=sid, shot="cowboy", lines=lines,
                 polygon=models.rect(0.05, 0.05, 0.9, 0.4))  # fmt: skip
    page["bubbles"] = [{"line_id": x["id"], "box": {"x": 0.1, "y": 0.1, "w": 0.2, "h": 0.1}} for x in lines]
    if second is not None:
        page["panels"].append({"id": str(uuid.uuid4()), "order": 1, "polygon": models.rect(0.05, 0.5, 0.9, 0.45), "scene_id": sid,
                               "shot": "cowboy", **second})  # fmt: skip
    r = save(c, ep, scenes=[{"id": sid, "lighting_tags": "sunlight", "time_tags": "day"}],
             settings={**ep["settings"], "renderer": renderer, **settings})  # fmt: skip
    assert r.status_code == 200, r.text
    return r.json(), mina, hana, refs


def stored(c, ep) -> Episode:
    return c.app.state.store.get(Episode, ep["id"])


# --- the setting -------------------------------------------------------------------------------------


def test_new_episodes_default_to_hybrid_and_historical_renderer_storage_remains_readable(w):
    ep = new_episode(w.c, page_count=1)
    assert ep["settings"]["renderer"] == "hybrid"
    assert save(w.c, ep, settings={**ep["settings"], "renderer": "dall-e"}).status_code == 422
    ep = save(w.c, ep, settings={**ep["settings"], "renderer": "moss"}).json()
    assert ep["settings"]["renderer"] == "moss" and get(w.c, ep)["settings"]["renderer"] == "moss"
    # Held in the stage state, like phase 21's upscale settings: the settings an older reader takes stay as they were.
    row = stored(w.c, ep)
    assert "renderer" not in json.loads(row.settings_json) and json.loads(row.stage_state_json)["renderer"] == "moss"
    ep = save(w.c, ep, settings={**ep["settings"], "renderer": "anima"}).json()
    assert ep["settings"]["renderer"] == "anima" and "renderer" not in json.loads(stored(w.c, ep).stage_state_json)


def test_switching_the_renderer_stales_a_render_and_an_anima_panel_hashes_as_before(w):
    from test_comic_colour import accepted_import, imported
    ep, *_ = two_leads(w.c, renderer="anima")
    p = ep["pages"][0]["panels"][0]
    ps, sc, es = service.pages(stored(w.c, ep)), service.script(stored(w.c, ep)), service.settings(stored(w.c, ep))
    panel = service.panel(ps, p["id"])
    anima = service.input_hash(panel, sc, es, ps)
    assert service.input_hash(panel, sc, es.model_copy(update={"renderer": "moss"}), ps) != anima
    ep = imported(w.c, ep, p['id'], (50, 100, 150))
    ep = accepted_import(w.c, ep, p['id'])
    assert ep["panels"][p["id"]]["status"] == "accepted"
    ep = save(w.c, ep, settings={**ep["settings"], "renderer": "moss"}).json()
    assert get(w.c, ep)["panels"][p["id"]]["status"] == "stale"
