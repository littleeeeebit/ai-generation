"""Historical page compatibility and retained crop geometry helpers."""

import json

from fastapi.testclient import TestClient
from test_comic import get, save
from test_comic_candidates import saved_candidates

from studio.api.app import create_app
from studio.comic import models, service
from studio.engine.registry import ModelRegistry
from studio.jobs.store import Episode
from studio.pipelines.base import registry


def test_saved_legacy_detail_remains_readable_and_stales_without_starting_a_job(settings, fake):
    with TestClient(create_app(settings, registry(fake), ModelRegistry({})), base_url='http://127.0.0.1') as c:
        ep = saved_candidates(c)
        ep = save(c, ep, settings={**ep['settings'], 'detail_faces': True}).json()
        store = c.app.state.store;row = store.get(Episode, ep['id'])
        st, ps, es = service.state(row), service.pages(row), service.settings(row)
        pid = str(ps[0].panels[0].id);run = service._current_run(st, pid);group = service.group_of(run)
        raw, detailed = [item.raw_artifact_id for item in group.items]
        group.items[0].detail = models.Detail(status='done', artifact_id=detailed, hash=service.detail_hash(es), seconds=.2)
        service.put_group(run, group);ps[0].panels[0].image_id = detailed
        service._write(store, row, row.revision, pages_json=service._dump(ps), stage_state_json=json.dumps(st))
        ep = get(c, ep);before = len(store.jobs('done', 'running', 'queued', 'failed', 'cancelled'))
        assert ep['panels'][pid]['images']['selected_raw_id'] == raw
        assert ep['panels'][pid]['images']['detailed_id'] == detailed and not ep['panels'][pid]['detail_stale']
        ep = save(c, ep, settings={**ep['settings'], 'detail_strength': .7}).json()
        assert ep['panels'][pid]['detail_stale'] and ep['pages'][0]['panels'][0]['image_id'] == detailed
        assert ep['panels'][pid]['images']['detailed_id'] == detailed
        assert len(store.jobs('done', 'running', 'queued', 'failed', 'cancelled')) == before


def test_legacy_continuation_waits_on_stale_saved_detail_but_hybrid_has_no_source_dependency():
    a = models.Panel(polygon=models.rect(.05,.05,.9,.4), image_id=1)
    b = models.Panel(order=1, polygon=models.rect(.05,.5,.9,.4), image_id=2, continues_from=a.id)
    page = models.Page(index=0, side='left', panels=[a,b])
    es = models.EpisodeSettings(renderer='anima', detail_faces=True, detail_strength=.4)
    group = models.PanelCandidates(count=1, base_seed=7, selected_index=0, selected_by='single',
        items=[models.PanelCandidate(index=0, seed=7, status='rendered', raw_artifact_id=3,
            detail=models.Detail(status='done', artifact_id=1, hash=service.detail_hash(es)))])
    st = {'runs': {'old': {'candidates': group.model_dump(mode='json')}}, 'panels': {str(a.id): {'run_id':'old'}}}
    assert not service.source_stale([page], st, es, b)
    changed = es.model_copy(update={'detail_strength': .7})
    assert service.source_stale([page], st, changed, b)
    assert not service.source_stale([page], st, changed.model_copy(update={'renderer':'hybrid'}), b)


def test_crop_box_places_the_cut_around_faces():
    wide = (1232, 848)
    # A portrait source cut wide (window 864 × 595): the face's centre on the upper third, its hair kept.
    box, placed = service.crop_box((864, 1232), wide, [(350.0, 300.0, 600.0, 550.0)])
    assert placed == "faces" and box[2] - box[0] == 864 and box[3] - box[1] == 595
    assert box[1] <= 300 - service.HEADROOM * 250 and box[3] >= 550 + service.CHINROOM * 250
    # Two faces that fit together are both kept; one far below the window's reach is left out.
    box, _ = service.crop_box((864, 1232), wide, [(100.0, 200.0, 300.0, 400.0), (500.0, 300.0, 650.0, 450.0)])
    assert box[1] <= 200 - 100 and box[3] >= 450
    box, _ = service.crop_box((864, 1232), wide, [(100.0, 100.0, 300.0, 300.0), (500.0, 1000.0, 600.0, 1100.0)])
    assert box[1] <= 0 + 1 and box[3] < 1000
    # A wide source cut tall: centred across on the face, the whole height kept.
    box, _ = service.crop_box((1232, 848), (848, 1232), [(900.0, 100.0, 1100.0, 300.0)])
    assert box == [1232 - 584, 0, 1232, 848]
    # A face at the very edge: the cut stays inside the source.
    box, _ = service.crop_box((864, 1232), wide, [(0.0, 1100.0, 100.0, 1232.0)])
    assert box == [0, 1232 - 595, 864, 1232]
    # The user's point, and neither: centred.
    assert service.crop_box((864, 1232), wide, [(350.0, 300.0, 600.0, 550.0)], (0.5, 0.0)) == ([0, 0, 864, 595], "focus")
    assert service.crop_box((864, 1232), wide) == (service.fit_box((864, 1232), wide), "centre")


def test_an_export_from_before_phase_14_stays_current():
    page = models.blank_page(0)
    # A page before phase 14 had none of these fields (nor phase 16's pose and controls, nor phase
    # 19's anchors, protected rectangles and locks, nor phase 19.5's mirror and kept staging,
    # nor phase 20's generated artwork metadata).
    later = {"continues_from", "continuation_strength", "continuation_focus", "pose", "controls", "anchors", "protected",
             "mirror", "staging_kept"}
    old = page.model_dump(mode="json", exclude={"panels": {"__all__": later}, "bubbles": {"__all__": {"position_locked", "generated"}}})
    assert service.page_hash(page, models.EpisodeSettings()) == service._hash(old)


def test_fit_box_centres_the_largest_rectangle_of_the_target_shape():
    assert service.fit_box((64, 90), (1232, 848)) == [0, 23, 64, 67]  # a wide target: rows cut
    assert service.fit_box((1000, 500), (500, 500)) == [250, 0, 750, 500]  # a square of a wide source
    assert service.fit_box((848, 1232), (848, 1232)) == [0, 0, 848, 1232]
    for size, target in (((64, 90), (256, 2048)), ((2048, 256), (512, 512)), ((7, 5), (5, 7))):
        x0, y0, x1, y1 = service.fit_box(size, target)
        assert 0 <= x0 < x1 <= size[0] and 0 <= y0 < y1 <= size[1]
        assert abs((x1 - x0) / (y1 - y0) - target[0] / target[1]) < max(1 / (y1 - y0), 1 / (x1 - x0)) * 2
