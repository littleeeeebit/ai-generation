"""Phase 20 storage must still start the actual PR-base application."""

import io
import json
import os
import subprocess
import sys
import tarfile
import uuid
from pathlib import Path

import pytest
from test_comic import get, new_episode, save
from test_comic_bubbles import balloon_run, generated_app, generated_episode
from test_comic_script import TWO, accept_panels, finished, panels_answer, put_panels, ready, run_panels, servers, world  # noqa: F401
from studio.comic import service
from studio.jobs.store import Episode

BASE = "e256ff53c4ac608784142d631ea5e1703c1e12e2"  # frozen phase 19.5 reader


def checkout(tmp_path_factory, commit: str) -> Path:
    """The backend as it was at `commit`, to start as a frozen reader (start_reader)."""
    into = tmp_path_factory.mktemp(f"base-{commit[:7]}")
    archive = subprocess.check_output(["git", "archive", commit, "backend", "assets"], cwd=Path(__file__).resolve().parents[2])
    with tarfile.open(fileobj=io.BytesIO(archive)) as tree:
        tree.extractall(into, filter="data")
    return into / "backend"


@pytest.fixture(scope="module")
def base_backend(tmp_path_factory):
    return checkout(tmp_path_factory, BASE)


@pytest.fixture(scope='module')
def wardrobe_base_backend(tmp_path_factory):
    return checkout(tmp_path_factory, '52d22d7058bc')


@pytest.mark.parametrize('writer', ['page', 'state'])
@pytest.mark.parametrize('legacy', [False, True], ids=['current-extension', 'legacy-extension'])
def test_wardrobes_survive_base_writes_in_all_six_document_locations(generated_app, settings, wardrobe_base_backend, writer, legacy):
    from studio.comic.models import PanelsScript, PanelScript, Scene
    c,_=generated_app;ep=new_episode(c,page_count=1)
    lead=c.post('/characters',json={'name':'Synthetic lead','tags':'blue sweater'}).json()['id']
    ep['pages'][0]['panels'][0]['leads']=[lead];ep=save(c,ep).json()
    store=c.app.state.store;row=store.get(Episode,ep['id']);st=service.state(row)
    pages=[p.model_dump(mode='json') for p in service.pages(row)];sc=service.script(row).model_dump(mode='json')
    scene=Scene();doc=PanelsScript(scenes=[scene],panels=[PanelScript(page_id=pages[0]['id'],scene_id=scene.id,
        order=0,shot='wide',angle='eye_level',cast_refs=[f'lead:{lead}'])]).model_dump(mode='json')
    sc['panels']=json.loads(json.dumps(doc))
    for i in range(2):
        rid=str(uuid.uuid4());st['runs'][rid]={'id':rid,'stage':'panels','targets':[],'request_id':str(uuid.uuid4()),
            'input_hash':'synthetic','job_id':i+1,'status':'review','outputs':[],'error':None,'steps':[],
            'result':json.loads(json.dumps(doc)),'attention':None,'input':{},'usage':{}}
    st['script']['panels']={'run_id':rid,'replaced':[{'hash':'synthetic','source':'accepted','at':'2026-11-15T00:00:00Z','panels':json.loads(json.dumps(doc))}]}
    st['script']['pages']={'removed':[{'id':str(uuid.uuid4()),'at':'2026-11-15T00:00:00Z','pages':json.loads(json.dumps(pages))}]}
    docs=service._text_docs(pages,st,sc)
    assert len(docs)==7 and docs['script'] is not None
    expected={}
    for i,(name,doc) in enumerate(docs.items()):
        if name=='script':continue
        panel=doc['panels'][0];panel['outfits']={f'lead:{lead}':f'red jacket, black pants, {"white" if i%2 else "brown"} shoes'}
        expected[name]=json.loads(json.dumps(panel['outfits']))
    row=service._write(store,row,row.revision,pages_json=json.dumps(pages),script_json=json.dumps(sc),stage_state_json=json.dumps(st))
    if legacy:
        raw=json.loads(row.stage_state_json)
        if 'outfits' in raw:
            raw['sfx']['outfits']=raw.pop('outfits')['documents']
            store.update(Episode,row.id,stage_state_json=json.dumps(raw))
        service.recover(store)
    row=store.get(Episode,row.id);revision=row.revision
    service.recover(store)
    assert store.get(Episode,row.id).revision==revision
    result=start_reader(wardrobe_base_backend,settings,row.id,
                        edit=writer=='page',write_state=writer=='state')
    assert result.returncode==0,result.stderr
    fresh=store.get(Episode,row.id)
    docs=service._text_docs([p.model_dump(mode='json') for p in service.pages(fresh)],service.state(fresh),service.script(fresh).model_dump(mode='json'))
    assert {name:doc['panels'][0]['outfits'] for name,doc in docs.items() if name!='script'}==expected
    if writer=='page':assert get(c,ep)['pages'][0]['panels'][0]['lines'][0]['text']=='네.'
    raw=json.loads(fresh.stage_state_json)
    assert raw['outfits']['version']==1 and 'outfits' not in raw['sfx']
    cleared=get(c,ep);cleared['pages'][0]['panels'][0]['outfits']={}
    cleared=save(c,cleared).json()
    assert get(c,cleared)['pages'][0]['panels'][0]['outfits']=={}
    assert service.state(store.get(Episode,row.id))['script']['pages']['removed'][0]['pages'][0]['panels'][0]['outfits']==expected['removed']


def start_reader(base_backend, settings, episode_id, edit=False, restore_id=None, mutation=None, write_state=False):
    code = """
import json, sys
from pathlib import Path
from fastapi.testclient import TestClient
from studio.api.app import create_app
from studio.engine.registry import ModelRegistry
from studio.pipelines.base import registry
from studio.settings import Settings
import studio.comic.models
assert Path(studio.comic.models.__file__).resolve() == Path(sys.argv[1]) / 'studio/comic/models.py'
settings = Settings(data_dir=Path(sys.argv[2]), env_path=Path(sys.argv[2]) / 'scratch.env')
with TestClient(create_app(settings, registry(), ModelRegistry({})), base_url='http://127.0.0.1') as client:
    path = '/comics/' + sys.argv[3]
    response = client.get(path)
    assert response.status_code == 200, response.text
    episode = response.json()
    if sys.argv[4] == 'state':
        from studio.comic import service
        from studio.jobs.store import Episode
        row = client.app.state.store.get(Episode, sys.argv[3])
        service.put_state(client.app.state.store, row.id, service.state(row))
    if sys.argv[4] == 'edit' or sys.argv[4].startswith('mutate:'):
        change = sys.argv[4].split(':')[-1]
        panel = episode['pages'][0]['panels'][0]
        bubble = episode['pages'][0]['bubbles'][0]
        episode['pages'][0]['panels'][0]['lines'][0]['text'] = '네.'
        if change == 'box':
            bubble['box']['x'] += .02
        elif change == 'crop':
            panel['crop']['focal'] = [.3, .4]
        elif change == 'frame':
            panel['polygon'][1][0] = .95
        elif change == 'emotion':
            panel['lines'][0]['emotion'] = 'shout'
        elif change == 'overflow':
            panel['lines'][0]['text'] = '가' * 200
        elif change == 'source':
            import io
            from PIL import Image
            image = io.BytesIO()
            Image.new('RGB', (1702,2400), '#7298a8').save(image, 'PNG')
            response = client.post(path + '/imports', files={'file': ('new-source.png', image.getvalue(), 'image/png')},
                                   data={'panel_id': panel['id'], 'expected_revision': str(episode['revision'])})
            assert response.status_code == 200, response.text
            episode = response.json()
        response = client.patch(path, json={'expected_revision': episode['revision'], 'pages': episode['pages']})
        assert response.status_code == 200, response.text
        episode = response.json()
    if sys.argv[4].startswith('restore:'):
        response = client.post(path + '/removed-pages/' + sys.argv[4].split(':')[1] + '/restore',
                               json={'expected_revision': episode['revision']})
        assert response.status_code == 200, response.text
        episode = response.json()
    print(json.dumps({'status': response.status_code, 'pages': episode['pages']}))
"""
    return subprocess.run([sys.executable, "-c", code, str(base_backend), str(settings.data_dir), episode_id,
                           "restore:" + restore_id if restore_id else "mutate:" + mutation if mutation else "state" if write_state else "edit" if edit else "read"], env={**os.environ, "PYTHONPATH": str(base_backend)},
                          capture_output=True, text=True, encoding="utf-8", timeout=120)  # a cold start on a busy machine


@pytest.mark.parametrize("operation", ["create-vector", "save-vector", "generated"])
def test_base_startup_reads_current_episode(generated_app, settings, base_backend, operation):
    client, _ = generated_app
    if operation == "generated":
        episode = balloon_run(client, generated_episode(client))
    else:
        episode = new_episode(client, page_count=1)
        if operation == "save-vector":
            episode["pages"][0]["panels"][0]["lines"][0]["text"] = "다시 시작"
            episode = save(client, episode).json()
    result = start_reader(base_backend, settings, episode["id"])
    assert result.returncode == 0, result.stderr
    old = json.loads(result.stdout)
    assert old["status"] == 200
    assert old["pages"][0]["panels"][0]["lines"] == episode["pages"][0]["panels"][0]["lines"]
    assert all(b["mode"] == "vector" and "generated" not in b for p in old["pages"] for b in p["bubbles"])


@pytest.mark.parametrize('intent', ['unclassified', 'raster', 'scene'])
def test_perimeter_markings_survive_base_save_and_removed_page_restore(generated_app, settings, base_backend, intent):
    from studio.comic.models import blank_page

    c, _ = generated_app
    ep = new_episode(c, page_count=1)
    panel = ep['pages'][0]['panels'][0]
    lead=c.post('/characters',json={'name':'Synthetic lead','tags':'blue sweater'}).json()['id']
    panel.update(leads=[lead],outfits={f'lead:{lead}':'red jacket'})
    panel.update(edge_intent=intent, edge_source=17 if intent != 'unclassified' else None)
    ep = save(c, ep).json()
    store = c.app.state.store
    def compatible(row):
        st = json.loads(row.stage_state_json)
        stored = [*json.loads(row.pages_json), *(p for e in st.get('script', {}).get('pages', {}).get('removed', []) for p in e['pages'])]
        assert all('edge_intent' not in p and 'edge_source' not in p for page in stored for p in page['panels'])
        assert row.schema_version == 3
    compatible(store.get(Episode, ep['id']))
    result = start_reader(base_backend, settings, ep['id'], edit=True)
    assert result.returncode == 0, result.stderr
    fresh = get(c, ep)
    assert fresh['pages'][0]['panels'][0]['lines'][0]['text'] == '네.'
    assert [(p['edge_intent'], p['edge_source']) for p in fresh['pages'][0]['panels']] == [(intent, panel['edge_source'])]
    assert fresh['pages'][0]['panels'][0]['outfits']==panel['outfits']
    row = store.get(Episode, ep['id']);st = service.state(row);removed_id = str(uuid.uuid4())
    st['script']['pages'] = {'removed': [{'id': removed_id, 'at': '2026-11-14T00:00:00Z', 'pages': fresh['pages']}]}
    row = service._write(store, row, row.revision, pages_json=service._dump([blank_page(0)]), stage_state_json=json.dumps(st))
    compatible(row)
    result = start_reader(base_backend, settings, row.id, restore_id=removed_id)
    assert result.returncode == 0, result.stderr
    service.put_state(store, row.id, service.state(store.get(Episode, row.id)))
    restored = get(c, ep)['pages'][1]['panels'][0]
    assert (restored['edge_intent'], restored['edge_source']) == (intent, panel['edge_source'])
    assert restored['outfits']==panel['outfits']
    compatible(store.get(Episode, row.id))


@pytest.mark.parametrize('intent', ['unclassified', 'raster', 'scene'])
@pytest.mark.parametrize('retained', [False, True], ids=['current', 'retained'])
def test_inline_perimeter_storage_normalizes_once_without_changing_artwork(generated_app, settings, base_backend, intent, retained):
    from studio.comic.models import Page, blank_page

    c, _ = generated_app
    ep = new_episode(c, page_count=1);panel = ep['pages'][0]['panels'][0]
    panel.update(edge_intent=intent, edge_source=17 if intent != 'unclassified' else None)
    store = c.app.state.store;row = store.get(Episode, ep['id'])
    st = service.state(row);st.pop('perimeter', None)
    raw = ep['pages']
    if retained:
        st['script']['pages'] = {'removed': [{'id': str(uuid.uuid4()), 'at': '2026-11-14T00:00:00Z', 'pages': raw}]}
        raw = [blank_page(0).model_dump(mode='json')]
    row = store.update_episode(row.id, row.revision, pages_json=json.dumps(raw), stage_state_json=json.dumps(st))
    service.recover(store)
    normalized = store.get(Episode, row.id)
    assert [p.model_dump(mode='json') for p in service.pages(normalized)] == raw
    if retained:
        st = service.state(normalized)
        restored = service._page_data(st['script']['pages']['removed'][0]['pages'], st)
        assert [Page.model_validate(p).model_dump(mode='json') for p in restored] == ep['pages']
    assert all('edge_intent' not in p and 'edge_source' not in p for page in json.loads(normalized.pages_json) for p in page['panels'])
    service.recover(store)
    assert store.get(Episode, row.id).revision == normalized.revision
    result = start_reader(base_backend, settings, row.id)
    assert result.returncode == 0, result.stderr


def test_perimeter_extension_resets_prunes_and_rejects_stale_saves(generated_app):
    from studio.comic.models import blank_page

    c, _ = generated_app
    ep = new_episode(c, page_count=1);panel = ep['pages'][0]['panels'][0]
    panel.update(edge_intent='raster', edge_source=17)
    ep = save(c, ep).json();stale = json.loads(json.dumps(ep))
    ep['pages'][0]['panels'][0].update(edge_intent='unclassified', edge_source=None)
    ep = save(c, ep).json();store = c.app.state.store
    assert 'perimeter' not in service.state(store.get(Episode, ep['id']))
    assert save(c, stale).status_code == 409
    assert get(c, ep)['pages'] == ep['pages']
    ep['pages'][0]['panels'][0].update(edge_intent='scene', edge_source=17)
    ep = save(c, ep).json();row = store.get(Episode, ep['id'])
    assert service.state(row)['perimeter']['panels']
    row = service._write(store, row, row.revision, pages_json=service._dump([blank_page(0)]))
    assert 'perimeter' not in service.state(row)


@pytest.mark.parametrize("repaired", [False, True], ids=["no change recorded", "changes recorded"])
def test_a_panel_scripts_settled_record_is_held_from_the_base_and_comes_back(world, tmp_path, base_backend, repaired):
    """The base's PanelsScript forbids `settled`: no stored panel script carries it, empty or not, the
    base opens and saves the episode, and the record reads back as written."""
    c = world.c
    ep, _ = ready(world)
    answer = panels_answer(dict(TWO[0], shot="bust"), *TWO[1:]) if repaired else panels_answer()  # a bust opener, twice: settled
    world.gemini_answers.extend([(200, answer)] * (2 if repaired else 1))
    ep = finished(world, ep, run_panels(c, ep))
    recorded = ep["script"]["panels"]["settled"]
    assert [(x["page"], x["panel"], x["field"], x["rule"]) for x in recorded] == ([(1, 1, "shot", "opens_wide")] if repaired else [])
    ep = accept_panels(c, ep).json()  # the base's edit changes a line the accepted script put on the page
    world.gemini_answers.append((200, panels_answer(dict(TWO[0], emphasis=0.6), *TWO[1:], extras=())))  # the first is kept
    ep = finished(world, ep, run_panels(c, ep))
    row = c.app.state.store.get(Episode, ep["id"])
    st = json.loads(row.stage_state_json)
    stored = [json.loads(row.script_json)["panels"], *(r["result"] for r in st["runs"].values() if r["stage"] == "panels"),
              *(e["panels"] for e in st["script"]["panels"]["replaced"])]
    assert len(stored) == 4 and not any("settled" in d for d in stored)

    result = start_reader(base_backend, type("S", (), {"data_dir": tmp_path / "data"}), ep["id"], edit=True)
    assert result.returncode == 0, result.stderr
    s = get(c, ep)["script"]
    [first] = s["panels_replaced"]
    assert first["source"] == "accepted" and first["panels"]["settled"] == recorded
    assert s["panels"]["settled"] == [] == s["panels_run"]["result"]["settled"]


def test_sound_placement_fields_survive_the_base_and_a_sound_it_moves_or_adds_is_kept(world, tmp_path, base_backend):
    """The base's Sfx and ScriptSfx forbid size, anchor, rotation_hint and position_locked: they are held in
    the stage state for the pages, the script, the panel run's result and the kept panel scripts."""
    c = world.c
    ep, lead = ready(world)
    first = dict(TWO[0], sfx=[{"text": "쏴아", "rotation": 10, "size": "large", "anchor": "c1"}])
    world.gemini_answers.append((200, panels_answer(first, *TWO[1:])))
    ep = finished(world, ep, run_panels(c, ep))
    doc = ep["script"]["panels"]
    doc["panels"][0]["sfx"][0]["size"] = "small"
    ep = accept_panels(c, put_panels(c, ep, doc).json()).json()
    sound = ep["pages"][0]["sfx"][0]
    world.gemini_answers.append((200, panels_answer(extras=())))  # a second run: the accepted script is kept to restore
    ep = finished(world, ep, run_panels(c, ep))
    assert ep["script"]["panels_run"]["status"] == "review", ep["script"]["panels_run"]
    assert (sound["size"], sound["anchor"], sound["rotation_hint"], sound["position_locked"]) == ("small", f"lead:{lead}", 10, False)
    row = c.app.state.store.get(Episode, ep["id"])
    st = json.loads(row.stage_state_json)
    on_pages = [s for p in json.loads(row.pages_json) for s in p["sfx"]]
    in_scripts = [*(s for p in json.loads(row.script_json)["panels"]["panels"] for s in p["sfx"]),
                  *(s for r in st["runs"].values() if r["stage"] == "panels" for p in r["result"]["panels"] for s in p["sfx"]),
                  *(s for e in st["script"]["panels"]["replaced"] for p in e["panels"]["panels"] for s in p["sfx"])]
    assert len(on_pages) == 1 and not any(k in s for s in on_pages for k in service.PAGE_SFX_HELD)
    # the script, both runs' results, and two kept: the generated draft the hand edit overwrote, the accepted one
    assert len(in_scripts) == 5 and not any(k in s for s in in_scripts for k in service.SCRIPT_SFX_HELD)

    result = start_reader(base_backend, type("S", (), {"data_dir": tmp_path / "data"}), ep["id"], edit=True)
    assert result.returncode == 0, result.stderr
    fresh = get(c, ep)
    assert fresh["pages"][0]["panels"][0]["lines"][0]["text"] == "네." and fresh["pages"][0]["sfx"][0] == sound
    s = fresh["script"]
    assert s["panels"]["panels"][0]["sfx"][0]["size"] == "medium" == s["panels_run"]["result"]["panels"][0]["sfx"][0]["size"]
    kept = s["panels_replaced"][0]["panels"]["panels"][0]["sfx"][0]
    assert (kept["size"], kept["anchor"]) == ("small", f"lead:{lead}")

    # The base moves one sound and adds another by hand: both stay where it put them.
    store, row = c.app.state.store, c.app.state.store.get(Episode, ep["id"])
    raw = json.loads(row.pages_json)
    raw[0]["sfx"][0]["x"] = 0.2
    raw[0]["sfx"].append({**raw[0]["sfx"][0], "id": str(uuid.uuid4()), "text": "쾅", "y": 0.3})
    store.update_episode(row.id, row.revision, pages_json=json.dumps(raw))
    service.put_state(store, row.id, service.state(store.get(Episode, row.id)))  # bookkeeping between: the move still shows
    moved, added = get(c, ep)["pages"][0]["sfx"]
    assert (moved["size"], moved["position_locked"], moved["x"]) == ("small", True, 0.2)
    assert (added["size"], added["anchor"], added["position_locked"]) == ("medium", None, True)


def test_upscale_settings_stay_out_of_the_base_settings_and_survive_its_save(generated_app, settings, base_backend):
    """Phase 21: the base's settings forbid unknown fields, so upscaling is held in the stage metadata."""
    client, _ = generated_app
    episode = new_episode(client, page_count=1)
    pid = episode["pages"][0]["panels"][0]["id"]
    upscale = {"enabled": True, "panels": {pid: False}, "original": [pid]}
    episode = save(client, episode, settings={**episode["settings"], "upscale": upscale}).json()
    row = client.app.state.store.get(Episode, episode["id"])
    assert "upscale" not in json.loads(row.settings_json) and json.loads(row.stage_state_json)["upscale_settings"] == upscale
    result = start_reader(base_backend, settings, episode["id"], edit=True)
    assert result.returncode == 0, result.stderr
    fresh = client.get(f"/comics/{episode['id']}").json()
    assert fresh["pages"][0]["panels"][0]["lines"][0]["text"] == "네." and fresh["settings"]["upscale"] == upscale
    episode = save(client, fresh, settings={**fresh["settings"], "upscale": {"enabled": False, "panels": {}, "original": []}}).json()
    assert "upscale_settings" not in json.loads(client.app.state.store.get(Episode, episode["id"]).stage_state_json)  # the default: nothing held


def test_generated_extension_survives_base_save_and_current_restart(generated_app, settings, base_backend):
    client, paint = generated_app
    episode = balloon_run(client, generated_episode(client))
    original = episode["pages"][0]["bubbles"][0]["generated"]
    result = start_reader(base_backend, settings, episode["id"], edit=True)
    assert result.returncode == 0, result.stderr
    fresh = client.get(f"/comics/{episode['id']}").json()
    assert fresh["pages"][0]["panels"][0]["lines"][0]["text"] == "네."
    assert fresh["pages"][0]["bubbles"][0]["mode"] == "generated"
    assert fresh["pages"][0]["bubbles"][0]["generated"] == original
    assert len(paint.requests) == 1
    store = client.app.state.store
    restart = start_reader(Path(service.__file__).resolve().parents[2], settings, episode["id"])
    assert restart.returncode == 0, restart.stderr
    assert json.loads(restart.stdout)["pages"] == fresh["pages"]
    assert store.get(Episode, episode["id"]).revision == fresh["revision"]


def test_base_capacity_edits_reletter_on_read_without_regeneration(generated_app, settings, base_backend):
    client, paint = generated_app
    episode = balloon_run(client, generated_episode(client))
    original = episode["pages"][0]["bubbles"][0]["generated"]
    result = start_reader(base_backend, settings, episode["id"], mutation="overflow")
    assert result.returncode == 0, result.stderr
    first = client.get(f"/comics/{episode['id']}").json()
    g = first["pages"][0]["bubbles"][0]["generated"]
    assert g["detection"] == "fallback_vector" and "minimum" in g["reason"]
    assert g["art_id"] == original["art_id"]
    result = start_reader(base_backend, settings, episode["id"], edit=True)
    assert result.returncode == 0, result.stderr
    restored = client.get(f"/comics/{episode['id']}").json()["pages"][0]["bubbles"][0]["generated"]
    assert restored == original and len(paint.requests) == 1


def test_page_read_validates_against_the_displayed_source(generated_app, settings):
    from PIL import Image

    client, paint = generated_app
    episode = balloon_run(client, generated_episode(client))
    original = episode["pages"][0]["bubbles"][0]["generated"]
    panel_id = episode["pages"][0]["panels"][0]["id"]
    buf = io.BytesIO()
    Image.new("RGB", (1702, 2400), "#7298a8").save(buf, "PNG")
    response = client.post(f"/comics/{episode['id']}/imports", files={"file": ("alternate-source.png", buf.getvalue(), "image/png")},
                           data={"panel_id": panel_id, "expected_revision": str(episode["revision"])})
    assert response.status_code == 200, response.text
    store = client.app.state.store
    row = store.get(Episode, episode["id"])
    raw, st = json.loads(row.pages_json), service.state(row)
    panel = raw[0]["panels"][0]
    assert panel["image_id"] != original["source_id"]
    panel["mirror"] = True
    st["mirror"] = {panel_id: {"source_id": panel["image_id"], "copy_id": original["source_id"], "run_id": "scratch-mirror"}}
    store.update_episode(row.id, row.revision, pages_json=json.dumps(raw), stage_state_json=json.dumps(st))
    fresh = client.get(f"/comics/{row.id}").json()
    assert fresh["pages"][0]["bubbles"][0]["generated"] == original
    row = store.get(Episode, row.id)
    page = service.pages(row)[0]
    shown = service.showing(page, {}, service.state(row), service.settings(row))
    assert shown.panels[0].image_id == original["source_id"]
    assert shown.bubbles[0].generated.art_id == original["art_id"] and len(paint.requests) == 1
    store = client.app.state.store
    restart = start_reader(Path(service.__file__).resolve().parents[2], settings, episode["id"])
    assert restart.returncode == 0, restart.stderr
    assert json.loads(restart.stdout)["pages"] == fresh["pages"]
    assert store.get(Episode, episode["id"]).revision == fresh["revision"]


def test_inline_head_document_is_normalized_once_before_rollback(generated_app, settings, base_backend):
    client, _ = generated_app
    episode = balloon_run(client, generated_episode(client))
    store = client.app.state.store
    row = store.get(Episode, episode["id"])
    st = service.state(row)
    st.pop("balloon_art", None)
    store.update_episode(row.id, row.revision, pages_json=json.dumps(episode["pages"]), stage_state_json=json.dumps(st))
    restart = start_reader(Path(service.__file__).resolve().parents[2], settings, episode["id"])
    assert restart.returncode == 0, restart.stderr
    normalized = store.get(Episode, row.id)
    assert service.pages(normalized)[0].bubbles[0].generated.art_id == episode["pages"][0]["bubbles"][0]["generated"]["art_id"]
    assert "generated" not in json.loads(normalized.pages_json)[0]["bubbles"][0]
    assert normalized.schema_version == 3
    service.recover(store)
    assert store.get(Episode, row.id).revision == normalized.revision
    result = start_reader(base_backend, settings, row.id)
    assert result.returncode == 0, result.stderr


def test_vector_storage_keeps_reusable_artwork_and_prunes_removed_bubbles(generated_app):
    client, _ = generated_app
    episode = balloon_run(client, generated_episode(client))
    art = episode["pages"][0]["bubbles"][0]["generated"]
    stale = json.loads(json.dumps(episode))
    episode["pages"][0]["bubbles"][0]["mode"] = "vector"
    episode = save(client, episode).json()
    assert episode["pages"][0]["bubbles"][0]["generated"] == art
    assert save(client, stale).status_code == 409
    assert client.get(f"/comics/{episode['id']}").json()["pages"] == episode["pages"]
    episode["pages"][0]["bubbles"][0]["mode"] = "generated"
    episode = save(client, episode).json()
    assert episode["pages"][0]["bubbles"][0]["generated"] == art
    episode["pages"][0]["bubbles"] = []
    episode["pages"][0]["panels"][0]["lines"] = []
    episode = save(client, episode).json()
    row = client.app.state.store.get(Episode, episode["id"])
    assert "balloon_art" not in service.state(row)


def test_base_can_restore_removed_generated_pages_without_losing_the_extension(generated_app, settings, base_backend):
    from studio.comic.models import blank_page

    client, _ = generated_app
    episode = balloon_run(client, generated_episode(client))
    original = episode["pages"][0]
    store = client.app.state.store
    row = store.get(Episode, episode["id"])
    st = service.state(row)
    removed_id = str(uuid.uuid4())
    st["script"]["pages"] = {"removed": [{"id": removed_id, "at": "2026-10-13T00:00:00Z", "pages": [original]}]}
    row = service._write(store, row, row.revision, pages_json=service._dump([blank_page(0)]), stage_state_json=json.dumps(st))
    saved = service.state(row)["script"]["pages"]["removed"][0]["pages"][0]["bubbles"][0]
    assert saved["mode"] == "vector" and "generated" not in saved
    result = start_reader(base_backend, settings, row.id, restore_id=removed_id)
    assert result.returncode == 0, result.stderr
    restored = client.get(f"/comics/{row.id}").json()["pages"][1]
    assert restored["bubbles"][0]["mode"] == "generated"
    assert restored["bubbles"][0]["generated"] == original["bubbles"][0]["generated"]


def test_an_episode_stored_before_the_sound_fields_keeps_its_sounds_unlocked_through_any_write(generated_app):
    """A main-branch row has no `sfx` in its stage state and none of the fields on its sounds: a write
    that leaves the pages alone must not read its sounds back as added by the base (locked)."""
    client, _ = generated_app
    episode = new_episode(client, page_count=1)
    store = client.app.state.store
    row = store.get(Episode, episode["id"])
    raw, st = json.loads(row.pages_json), json.loads(row.stage_state_json)
    raw[0]["sfx"][0]["text"] = "쾅"
    st.pop("sfx")
    row = store.update_episode(row.id, row.revision, pages_json=json.dumps(raw), stage_state_json=json.dumps(st))  # as main stored it
    assert service.pages(row)[0].sfx[0].position_locked is False
    service.put_state(store, row.id, service.state(row))  # bookkeeping: the stage state alone
    sound = service.pages(store.get(Episode, row.id))[0].sfx[0]
    assert (sound.size, sound.anchor, sound.position_locked) == ("medium", None, False)
    fresh = get(client, episode)
    r = client.post(f"/comics/{episode['id']}/runs", json={"expected_revision": fresh["revision"], "request_id": str(uuid.uuid4()),
                                                          "stage": "bubbles", "page_ids": [fresh["pages"][0]["id"]]})  # fmt: skip
    assert r.status_code == 202, r.text
    placed = get(client, episode)["pages"][0]["sfx"][0]
    assert (placed["x"], placed["y"], placed["font_px"]) != (sound.x, sound.y, sound.font_px) and not placed["position_locked"]


def test_a_page_the_base_restores_keeps_its_sound_fields_through_a_state_write(generated_app, settings, base_backend):
    from studio.comic.models import blank_page

    client, _ = generated_app
    episode = new_episode(client, page_count=1)
    page = episode["pages"][0]
    page["sfx"][0] |= {"text": "쾅", "size": "large", "anchor": "lead:1", "rotation_hint": 20}
    store = client.app.state.store
    row = store.get(Episode, episode["id"])
    st = service.state(row)
    removed_id = str(uuid.uuid4())
    st["script"]["pages"] = {"removed": [{"id": removed_id, "at": "2026-11-01T00:00:00Z", "pages": [page]}]}
    row = service._write(store, row, row.revision, pages_json=service._dump([blank_page(0)]), stage_state_json=json.dumps(st))
    result = start_reader(base_backend, settings, row.id, restore_id=removed_id)  # the base restores it: its snapshot goes
    assert result.returncode == 0, result.stderr
    want = ("large", "lead:1", 20, False)  # not locked either: the base restored it, it did not move it

    def restored():
        s = service.pages(store.get(Episode, row.id))[1].sfx[0]
        return s.size, s.anchor, s.rotation_hint, s.position_locked

    assert restored() == want
    service.put_state(store, row.id, service.state(store.get(Episode, row.id)))
    assert restored() == want


@pytest.mark.parametrize("mutation", ["box", "crop", "frame", "emotion", "source"])
def test_base_edits_invalidate_artwork_on_first_current_read_and_startup(generated_app, settings, base_backend, mutation):
    client, paint = generated_app
    episode = balloon_run(client, generated_episode(client))
    old = episode["pages"][0]["bubbles"][0]["generated"]
    old_art = old["art_id"]
    result = start_reader(base_backend, settings, episode["id"], mutation=mutation)
    assert result.returncode == 0, result.stderr
    first = client.get(f"/comics/{episode['id']}").json()
    assert first["pages"][0]["bubbles"][0]["mode"] == "generated"
    assert first["pages"][0]["bubbles"][0]["generated"] is None, (mutation, old_art, first["pages"][0]["bubbles"][0])
    preview = client.post(f"/comics/{episode['id']}/preview", json={"page": first["pages"][0]})
    assert preview.status_code == 200, preview.text
    assert "data-balloon-art" not in preview.json()["svg"]
    repair = client.post(f"/comics/{episode['id']}/bubbles/{first['pages'][0]['bubbles'][0]['id']}/interior",
                         json={"expected_revision": first["revision"], "polygon": old["interior_polygon"]})
    assert repair.status_code == 422 and "generate current" in repair.text
    assert client.app.state.store.get(Episode, episode["id"]).revision == first["revision"], "reads do not write"
    restart = start_reader(Path(service.__file__).resolve().parents[2], settings, episode["id"])
    assert restart.returncode == 0, restart.stderr
    assert json.loads(restart.stdout)["pages"] == first["pages"]
    row = client.app.state.store.get(Episode, episode["id"])
    assert row.revision == first["revision"] + 1
    assert service.state(row)["balloon_art"]["bubbles"][first["pages"][0]["bubbles"][0]["id"]]["generated"] is None
    service.recover(client.app.state.store)
    assert client.app.state.store.get(Episode, episode["id"]).revision == row.revision
    assert len(paint.requests) == 1
