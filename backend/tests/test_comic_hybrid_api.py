"""The normal comic API uses one shared recipe; GPU output is synthetic only in these offline tests."""

import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from conftest import wait_for
from test_comic import FakeMoss, new_episode, save, render_panel, get

from studio.api.app import create_app
from studio.engine.catalogue import ENTRIES
from studio.engine.registry import ModelRegistry
from studio.pipelines.base import Output, registry
from studio.pipelines.hybrid import HybridCrop, HybridMask, HybridComposite
from studio.pipelines.inpaint_anima import InpaintAnima
from studio.pipelines.sam_mask import SamMask
from studio.recipes.comic import ComicPageCut
from studio.recipes.hybrid import ComicHybrid


class Scenery(FakeMoss):
    def run(self, req, ctx):
        self.requests.append(req.model_dump())
        return [Output(image=Image.new('RGB', (1024, 1440), (140, 160, 180)), seed=req.seed, params=req.model_dump())]


@pytest.fixture
def world(settings, comic_hybrid_models):
    moss = Scenery();sam = SimpleNamespace(release=lambda: None)
    recipe = ComicHybrid(settings, SimpleNamespace(detect=lambda im: []), SimpleNamespace(persons=lambda im: []), sam, None)
    pipelines = registry(moss, recipe, HybridCrop(), HybridMask(), HybridComposite(), SamMask(sam),
                         InpaintAnima(lllite_path=settings.lllite_inpaint_path), ComicPageCut())
    with TestClient(create_app(settings, pipelines, ModelRegistry({})), base_url='http://127.0.0.1') as c:
        yield SimpleNamespace(c=c, moss=moss, settings=settings)


def scenery_episode(c, renderer=None):
    ep = new_episode(c, page_count=1)
    ep['pages'][0]['panels'][0]['prompt'] = 'empty street, sunlight'
    patch = {'settings': {**ep['settings'], 'renderer': renderer}} if renderer else {}
    response = save(c, ep, **patch)
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize('historical_renderer', [None, 'anima', 'moss', 'moss_page'])
def test_new_draws_use_hybrid_even_when_a_legacy_document_names_another_renderer(world, historical_renderer):
    c = world.c;ep = scenery_episode(c, historical_renderer)
    if historical_renderer is None:assert ep['settings']['renderer'] == 'hybrid'
    r = render_panel(c, ep)
    assert r.status_code == 202, r.text
    job = wait_for(c, r.json()['job_id'], 'done', 'failed')
    assert job['status'] == 'done', job['error']
    assert job['pipeline'] == 'comic.hybrid'
    doc = get(c, ep);panel = doc['pages'][0]['panels'][0]
    assert doc['settings']['renderer'] == 'hybrid'
    assert doc['panels'][panel['id']]['status'] == 'review'
    assert doc['bubbles'][doc['pages'][0]['id']]['status'] == 'current'
    assert c.get(f"/artifacts/{panel['image_id']}").json()['pipeline'] == 'comic.page_cut'
    assert len(world.moss.requests) == 1 and world.moss.requests[0]['init'] is None
    for pipeline in ('comic.render', 'comic.page_render', 'comic.unify'):
        assert pipeline not in c.app.state.queue.pipelines
        assert c.post('/jobs', json={'pipeline': pipeline, 'request': {}}).status_code == 404


@pytest.mark.parametrize('dependency', ['moss-charref', 'sam2.1-hiera-large', 'snapref-v2a-pre2'])
def test_readiness_render_and_direct_job_refuse_the_same_missing_file_without_queueing(world, dependency):
    c = world.c;ep = scenery_episode(c, 'anima')
    entry = ENTRIES[dependency]
    file = next(f for f in entry.files if f.endswith(('.safetensors', '.pt')))
    (world.settings.models_dir / entry.dir / entry.saved(file)).unlink()
    readiness = c.get('/comic-dependencies').json()
    assert not readiness['ready'] and not next(d for d in readiness['dependencies'] if d['name'] == dependency)['ready']
    before = len(c.app.state.store.jobs('queued', 'running', 'done', 'failed', 'cancelled'))
    r = render_panel(c, ep)
    assert r.status_code == 422 and dependency in r.text
    request = {'episode_id': ep['id'], 'run_id': str(uuid.uuid4()), 'image': {'prompt': 'empty park'},
               'actors': {}, 'panels': [{'id': 'panel', 'description': 'empty park', 'cast': []}]}
    r = c.post('/jobs', json={'pipeline': 'comic.hybrid', 'request': request})
    assert r.status_code == 422 and dependency in r.text
    assert len(c.app.state.store.jobs('queued', 'running', 'done', 'failed', 'cancelled')) == before
    assert get(c, ep)['settings']['renderer'] == 'anima'


def test_preview_describes_the_shared_page_request_and_refuses_invalid_monochrome_syntax(world):
    c = world.c;ep = scenery_episode(c, 'anima')
    settings = {**ep['settings'], 'colour_mode': 'monochrome', 'style_tags': r'@wagashi \(dagashiya\)'}
    response = c.post(f"/comics/{ep['id']}/preview", json={'page': ep['pages'][0], 'settings': settings})
    assert response.status_code == 200, response.text
    resolved = response.json()['resolved'][ep['pages'][0]['panels'][0]['id']]
    assert resolved['error'] is None
    assert resolved['hybrid']['size'] == [1024, 1440]
    assert 'black-and-white Japanese manga' in resolved['hybrid']['prompt']
    assert settings['style_tags'] in resolved['hybrid']['prompt']
    assert resolved['source_id'] is None and resolved['pose']['status'] == 'off' and not resolved['expand']
    assert get(c, ep)['settings']['renderer'] == 'anima'
    settings['style_tags'] = '(broken'
    response = c.post(f"/comics/{ep['id']}/preview", json={'page': ep['pages'][0], 'settings': settings})
    assert response.status_code == 200, response.text
    assert response.json()['resolved'][ep['pages'][0]['panels'][0]['id']]['error']


def test_an_unresolved_panel_refuses_the_whole_page_before_queueing(world):
    c = world.c;ep = new_episode(c, page_count=1)
    before = len(c.app.state.store.jobs('queued', 'running', 'done', 'failed', 'cancelled'))
    r = render_panel(c, ep)
    assert r.status_code == 422 and 'no prompt' in r.text
    assert len(c.app.state.store.jobs('queued', 'running', 'done', 'failed', 'cancelled')) == before
    assert world.moss.requests == []


@pytest.mark.parametrize('failure', ['missing_file', 'wrong_pipeline', 'extra_output'])
def test_unfinished_step_recovery_refuses_missing_or_ambiguous_saved_outputs(world, monkeypatch, failure):
    from studio.comic import hybrid, hybrid_service as hs, service
    from studio.jobs.store import Artifact, Job

    store = world.c.app.state.store
    job = store.add(Job(pipeline='comic.hybrid', request_json='{}', status='cancelled'))
    run = {'job_id': job.id, 'hybrid': {}}
    ep = SimpleNamespace(id='synthetic-recovery')
    monkeypatch.setattr(hs, 'active', lambda *args: (ep, {}, run, None))
    monkeypatch.setattr(service, 'put_state', lambda *args: None)
    assert hs.begin_step(store, ep.id, 'run', 'composition', 'request-hash', 't2i.moss', 1)
    count = 2 if failure == 'extra_output' else 1
    for i in range(count):
        path = world.settings.data_dir / f'recovered-{i}.png'
        if failure != 'missing_file':Image.new('RGB', (16,16)).save(path)
        store.add(Artifact(job_id=job.id, pipeline='inpaint.anima' if failure == 'wrong_pipeline' else 't2i.moss',
                           request_json='{}', path=path.name, width=16, height=16))
    with pytest.raises(hybrid.Review, match='missing artifact|ambiguous outputs'):
        hs.saved(store, ep.id, 'run', 'composition', 'request-hash', world.settings.data_dir)
    assert run['hybrid'].get('checkpoints', {}) == {}
