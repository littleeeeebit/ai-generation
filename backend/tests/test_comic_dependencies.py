"""Readiness and installation use isolated stores and synthetic pinned bytes, without a GPU."""

import threading
import time
import uuid

import pytest
from conftest import deadline
from test_comic import get, new_episode, save
from test_comic_cast import action, c, counts, edit, finished, picked, saved_sheet  # noqa: F401

from studio.engine import comic_dependencies as deps
from studio.engine.catalogue import ENTRIES, report
from studio.jobs.store import Episode
from studio.comic import cast_stage


def terminal(c):
    end = deadline()
    while time.monotonic() < end:
        r = c.get('/comic-dependencies').json()
        if r['installation']['status'] in ('ready', 'failed'):
            return r
        time.sleep(0.02)
    raise AssertionError('installation did not finish')


def install(c, instance=None, **extra):
    return c.post('/comic-dependencies/charref/install', json={
        'instance_id': instance or c.get('/comic-dependencies').json()['instance_id'], **extra})


def test_only_pinned_entry_and_current_backend_are_accepted(c):
    for field, value in [('url', 'https://example.com/model'), ('destination', 'outside/model'), ('command', 'fetch')]:
        assert install(c, **{field: value}).status_code == 422
    assert install(c, instance='old-backend').status_code == 409
    assert c.get('/comic-dependencies').json()['installation']['status'] == 'idle'


def test_download_finishing_during_readiness_scan_does_not_stop_polling_with_an_old_missing_result(c, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor

    scanning, completed = threading.Event(), threading.Event()
    def scan(*args, **kwargs):
        ready = completed.is_set()
        scanning.set();assert completed.wait(10)
        return [{'name': 'moss-charref', 'ready': ready, 'destination': 'synthetic', 'installable': True}]
    monkeypatch.setattr(deps, 'hybrid_dependencies', scan)
    monkeypatch.setattr(deps.Installer, 'state', lambda self: {
        'status': 'ready' if completed.is_set() else 'downloading', 'downloaded': 0, 'total': None, 'error': None})
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(c.get, '/comic-dependencies')
        try:
            assert scanning.wait(10)
        finally:
            completed.set()
        first = pending.result().json()
    assert not first['ready'] and first['installation']['status'] == 'downloading'
    assert c.get('/comic-dependencies').json()['ready']


def test_partial_failure_duplicate_clicks_and_retry_preserve_valid_files(c, settings, comic_moss_models, monkeypatch, tmp_path):
    e = ENTRIES['moss-charref']
    dest = settings.loras_dir / e.files[0]
    dest.unlink()
    other = tmp_path / 'other-data' / 'models' / e.dir / e.files[0]
    other.parent.mkdir(parents=True)
    other.write_bytes(b'charref')
    assert not c.get('/comic-dependencies').json()['ready']
    entered, release = threading.Event(), threading.Event()
    calls = []

    def download(repo, filename, **kw):
        calls.append((repo, filename, kw['revision']))
        p = kw['local_dir'] / filename
        p.parent.mkdir(parents=True, exist_ok=True)
        entered.set()
        assert release.wait(10)
        p.write_bytes(b'partial' if len(calls) == 1 else b'charref')
        if len(calls) == 1:
            raise OSError('interrupted transfer')
        return str(p)

    monkeypatch.setattr(deps, 'hf_hub_download', download)
    install(c)
    assert entered.wait(10)
    try:
        for _ in range(3):
            assert install(c).status_code == 200
        assert len(calls) == 1 and not c.get('/comic-dependencies').json()['ready']
    finally:
        release.set()
    failed = terminal(c)
    assert failed['installation']['status'] == 'failed' and not failed['ready'] and not dest.exists()
    assert install(c).status_code == 200
    assert terminal(c)['ready'] and len(calls) == 2
    stamp = dest.stat().st_mtime_ns
    install(c)
    assert terminal(c)['ready'] and len(calls) == 2 and dest.stat().st_mtime_ns == stamp
    assert calls == [(e.repo, e.files[0], e.revision)] * 2
    dest.write_bytes(b'broken')
    assert not c.get('/comic-dependencies').json()['ready']
    model = next(m for m in report(settings, {}, None) if m['name'] == 'moss-charref')
    assert not model['present']


def test_completed_download_is_verified_and_reports_progress_even_without_a_terminal(c, settings, comic_moss_models, monkeypatch):
    e = ENTRIES['moss-charref']
    dest = settings.loras_dir / e.files[0]
    dest.unlink()
    observed = []
    original = deps.Installer._update

    def update(self, **values):
        observed.append(values)
        original(self, **values)

    def download(repo, filename, **kw):
        with kw['tqdm_class'](total=10, disable=True) as progress:
            progress.update(3)
            progress.update(7)
        p = kw['local_dir'] / filename
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b'wrong completed bytes')
        return str(p)

    monkeypatch.setattr(deps.Installer, '_update', update)
    monkeypatch.setattr(deps, 'hf_hub_download', download)
    install(c)
    assert terminal(c)['installation']['status'] == 'failed'
    assert not dest.exists() and not c.get('/comic-dependencies').json()['ready']
    assert {'downloaded': 3, 'total': 10} in observed and {'downloaded': 10, 'total': 10} in observed


@pytest.mark.parametrize('renderer', ['anima', 'moss', 'moss_page', 'hybrid'])
def test_missing_models_gate_generation_but_keep_cast_selection_and_saving_for_every_stored_renderer(c, settings, renderer):
    ep = edit(c, counts(c, new_episode(c, page_count=1), 1, 1))
    # Existing candidates are ordinary reference-free t2i work, made before the dependency is removed.
    for index in range(2):
        ep = finished(c, action(c, ep, 'generate', index=index, request_id=str(uuid.uuid4())))
    ep = save(c, ep, settings={**ep['settings'], 'renderer': renderer}).json()
    (settings.loras_dir / ENTRIES['moss-charref'].files[0]).unlink()
    assert not c.get('/comic-dependencies').json()['ready']
    jobs = len(c.app.state.store.jobs('queued', 'running', 'done', 'failed', 'cancelled'))
    for verb, body in [('generate', {}), ('redraw', {'groups': {'hair': 'blue hair'}})]:
        r = c.post(f"/comics/{ep['id']}/cast/{ep['cast'][0]['id']}/{verb}", json={
            'expected_revision': ep['revision'], 'request_id': str(uuid.uuid4()), **body})
        assert r.status_code == 422
    pf = c.post(f"/comics/{ep['id']}/run-to-end/preflight", json={'formats': ['png']}).json()
    assert any('moss-charref' in b for b in pf['blocking'])
    assert any('인물 1' in b and '인물 2' in b for b in pf['blocking'])
    r = c.post(f"/comics/{ep['id']}/run-to-end", json={
        'expected_revision': ep['revision'], 'request_id': str(uuid.uuid4()), 'mode': 'to_end', 'target': 'export', 'formats': ['png']})
    assert r.status_code == 422
    ep = picked(c, ep)
    row = c.app.state.store.get(Episode, ep['id'])
    assert '시트로 저장' in cast_stage.unfinished(row)
    ep = saved_sheet(c, ep)
    assert get(c, ep)['cast'][0]['sheet_id'] is not None
    assert '인물 1' not in cast_stage.unfinished(c.app.state.store.get(Episode, ep['id']))
    assert '인물 2' in cast_stage.unfinished(c.app.state.store.get(Episode, ep['id']))
    assert len(c.app.state.store.jobs('queued', 'running', 'done', 'failed', 'cancelled')) == jobs
    # Installing changes only dependency readiness, never unsaved cast slots.
    (settings.loras_dir / ENTRIES['moss-charref'].files[0]).write_bytes(b'charref')
    assert c.get('/comic-dependencies').json()['ready']
    assert cast_stage.unfinished(c.app.state.store.get(Episode, ep['id'])) is not None


def test_reference_free_moss_stays_usable_without_comic_dependencies(c, settings):
    (settings.loras_dir / ENTRIES['moss-charref'].files[0]).unlink()
    assert not c.get('/comic-dependencies').json()['ready']
    r = c.post('/jobs', json={'pipeline': 't2i.moss', 'request': {'prompt': 'adult portrait'}})
    assert r.status_code == 200, r.text
