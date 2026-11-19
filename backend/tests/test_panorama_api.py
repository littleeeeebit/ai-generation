import io
import json

import numpy as np
import pytest
from PIL import Image

from studio.jobs.store import PanoramaScene, Store


def upload(client, color="red", size=(64, 32)):
    data = io.BytesIO()
    Image.new("RGBA", size, color).save(data, format="PNG")
    response = client.post("/panoramas/assets", files={"file": ("synthetic.png", data.getvalue(), "image/png")})
    assert response.status_code == 200, response.text
    return response.json()


def test_legacy_import_binds_uploaded_assets_and_reopens_capture_geometry(client, settings):
    asset = upload(client)
    source = {'version': 1, 'assets': {'external': {'filename': 'outside.png'}},
              'stickers': [{'id': 'old', 'asset_id': 'external', 'hFOV_deg': 80, 'vFOV_deg': 30, 'z_index': 9}],
              'shots': [{'yaw_deg': 179, 'pitch_deg': 85, 'roll_deg': 31, 'hFOV_deg': 90, 'vFOV_deg': 60}]}
    body = {'state': source, 'bindings': {'external': asset['id']}, 'background': asset['id'],
            'coverage': 180, 'width': 64, 'megapixels': .03}
    response = client.post('/panoramas/import', json=body)
    assert response.status_code == 200, response.text
    created = response.json()
    id = created['id']
    shot = client.post(f'/panoramas/{id}/capture?revision=1')
    assert shot.status_code == 200, shot.text
    capture = shot.json()
    result = client.post(f'/panoramas/{id}/reinsert', json={'revision': 1, 'capture': capture['id'], 'asset': capture['image']})
    assert result.status_code == 200, result.text
    reopened = client.get(f'/panoramas/{id}').json()['scene']
    assert reopened['legacy']['source'] == source
    assert reopened['stickers'][-1]['camera']['vfov'] == 60
    assert reopened['stickers'][-1]['order'] == 10
    assert client.post('/panoramas/import', json={**body, 'bindings': {}}).status_code == 422
    assert client.post('/panoramas/import', json={**body, 'bindings': {'external': 99999}}).status_code == 422


def test_capture_reopen_reinsert_preserves_saved_geometry_and_history(client, settings):
    background = upload(client)
    scene = {"width": 64, "background": background["id"], "camera": {"yaw": 179, "pitch": 80, "roll": 37, "width": 64, "height": 32}}
    created = client.post("/panoramas", json=scene).json()
    id = created["id"]
    response = client.post(f"/panoramas/{id}/capture?revision=1")
    assert response.status_code == 200, response.text
    capture = response.json()
    created["scene"]["camera"]["yaw"] = -40
    changed = client.put(f"/panoramas/{id}", json={"revision": 1, "scene": created["scene"]})
    assert changed.status_code == 200, changed.text
    returned = client.post(f"/panoramas/{id}/reinsert", json={"revision": 2, "capture": capture["id"], "asset": capture["image"]})
    assert returned.status_code == 200, returned.text
    result = returned.json()
    assert result["scene"]["camera"]["yaw"] == -40
    assert result["scene"]["stickers"][0]["camera"] == json.loads(capture["camera"])
    reopened = Store(settings.db_path)
    try:
        saved = reopened.get(PanoramaScene, id)
        assert saved.revision == 3
        assert reopened.read_panorama(saved, id).model_dump(mode="json") == result["scene"]
        assert len(reopened.panorama_history(id)) == 3
        assert reopened.panorama_captures(id)[0].image == capture["image"]
    finally:
        reopened.close()
    assert client.put(f"/panoramas/{id}", json={"revision": 1, "scene": created["scene"]}).status_code == 409
    exported = client.post(f"/panoramas/{id}/export?revision=3").json()
    with Image.open(settings.data_dir / exported["path"]) as image:
        assert image.size == (64, 32)


def test_upload_preserves_alpha_and_scene_refuses_missing_assets(client, settings):
    asset = upload(client, (255, 0, 0, 64), (32, 32))
    with Image.open(settings.data_dir / asset["path"]) as image:
        assert image.getpixel((0, 0)) == (255, 0, 0, 64)
    assert client.post("/panoramas", json={"background": asset["id"]}).status_code == 422
    assert client.post("/panoramas", json={"background": 999999}).status_code == 422
    assert client.post("/panoramas", json={"coverage": 180, "background": asset["id"]}).status_code == 200
    assert client.post("/panoramas/assets", files={"file": ("bad.png", b"not an image")}).status_code == 422


def test_capture_identity_and_returned_aspect_are_checked(client):
    first = client.post("/panoramas", json={"width": 64, "camera": {"width": 32, "height": 32}}).json()
    second = client.post("/panoramas", json={"width": 64}).json()
    capture = client.post(f"/panoramas/{first['id']}/capture?revision=1").json()
    wrong_aspect = upload(client)
    request = {"revision": 1, "capture": capture["id"], "asset": wrong_aspect["id"]}
    assert client.post(f"/panoramas/{first['id']}/reinsert", json=request).status_code == 422
    request["asset"] = capture["image"]
    assert client.post(f"/panoramas/{second['id']}/reinsert", json=request).status_code == 422
    assert client.post(f"/panoramas/{first['id']}/capture?revision=2").status_code == 409


def test_saved_paint_mask_preview_and_seam_outputs(client, settings):
    scene = {"width": 64, "strokes": [{"points": [{"yaw": 0, "pitch": 0}], "radius": 20, "target": "mask"}]}
    created = client.post("/panoramas", json=scene).json()
    id = created["id"]
    preview = client.post(f"/panoramas/{id}/preview?frame=false&mask=true", json={"revision": 1, "scene": created["scene"]})
    assert preview.status_code == 200
    mask = np.asarray(Image.open(io.BytesIO(preview.content)))
    assert mask.max() == 255 and mask.min() == 0
    seam = client.post(f"/panoramas/{id}/seam", json={"revision": 1, "width": 5}).json()
    assert [a["kind"] for a in seam] == ["image", "mask", "mask"]
    with Image.open(settings.data_dir / seam[1]["path"]) as image:
        assert (np.asarray(image)[0] == 255).sum() == 5
    assert client.get(f"/panoramas/{id}/history").json()[0]["scene"]["strokes"] == created["scene"]["strokes"]


def test_native_aligned_return_uses_capture_geometry_only_for_its_own_result(client):
    from studio.jobs.store import Artifact

    scene = client.post('/panoramas', json={'width': 64, 'camera': {'width': 72, 'height': 104, 'roll': 37}}).json()
    base = f"/panoramas/{scene['id']}"
    capture = client.post(base + '/capture?revision=1').json()
    result = upload(client, size=(64, 96))
    payload = {'revision': 1, 'capture': capture['id'], 'asset': result['id']}
    assert client.post(base + '/reinsert', json=payload).status_code == 422
    store = client.app.state.store
    store.update(Artifact, result['id'], pipeline='panorama.edit',
                 request_json=json.dumps({'capture_id': 'another', 'source': capture['image']}))
    assert client.post(base + '/reinsert', json=payload).status_code == 422
    store.update(Artifact, result['id'], request_json=json.dumps({'capture_id': capture['id'], 'source': capture['image']}))
    response = client.post(base + '/reinsert', json=payload)
    assert response.status_code == 200, response.text
    assert response.json()['scene']['stickers'][0]['camera'] == json.loads(capture['camera'])


def test_reopened_masked_return_only_covers_selected_pixels(client, settings):
    from studio.jobs.store import Artifact

    scene = {"width": 256, "background_color": "#0000ff", "camera": {"width": 128, "height": 64, "yaw": 180},
             "strokes": [{"points": [{"yaw": 180, "pitch": 0}], "radius": 9, "opacity": .5, "target": "mask"}]}
    saved = client.post("/panoramas", json=scene).json()
    base = f"/panoramas/{saved['id']}"
    shot = client.post(base + "/capture?revision=1").json()
    mask = client.get(f"/artifacts/{shot['mask']}/file").content
    with Image.open(io.BytesIO(mask)) as selection:
        original = Image.new("RGB", selection.size, "blue")
        edited = Image.composite(Image.new("RGB", selection.size, "red"), original, selection.convert("L"))
    data = io.BytesIO()
    edited.save(data, format="PNG")
    result = client.post("/panoramas/assets", files={"file": ("edit.png", data.getvalue(), "image/png")}).json()
    params = {"capture_id": shot["id"], "source": shot["image"], "mask": shot["mask"]}
    client.app.state.store.update(Artifact, result["id"], pipeline="panorama.edit", request_json=json.dumps(params))
    # A changed background makes opaque pixels from the old capture observable anywhere in the export.
    saved["scene"]["background_color"] = "#00ff00"
    assert client.put(base, json={"revision": 1, "scene": saved["scene"]}).status_code == 200
    assert client.post(base + "/reinsert", json={"revision": 2, "capture": shot["id"], "asset": result["id"]}).status_code == 200
    returned = client.post(base + "/export?revision=3").json()
    with Image.open(settings.data_dir / returned["path"]) as image:
        rgb = np.asarray(image.convert("RGB"))
    assert tuple(rgb[64, 0]) == tuple(rgb[64, -1]) == (128, 0, 127)
    assert (rgb[:, 12:-12] == [0, 255, 0]).all()
    with Image.open(settings.data_dir / result["path"]) as retained:
        assert np.array_equal(edited, retained.convert("RGB"))


def test_cold_native_validation_does_not_block_health(client, monkeypatch):
    import threading
    from concurrent.futures import ThreadPoolExecutor
    from studio.api.panorama import EditRequest

    scene = client.post('/panoramas', json={'width': 64, 'camera': {'width': 64, 'height': 64}}).json()
    base = f"/panoramas/{scene['id']}"
    capture = client.post(base + '/capture?revision=1').json()
    entered, release = threading.Event(), threading.Event()
    original = EditRequest.model_validate
    def slow(*args, **kwargs):
        entered.set()
        assert release.wait(10)
        return original(*args, **kwargs)
    monkeypatch.setattr(EditRequest, 'model_validate', slow)
    with ThreadPoolExecutor(max_workers=2) as pool:
        pending = pool.submit(client.post, base + '/generate', json={'revision': 1, 'capture': capture['id'], 'prompt': 'synthetic'})
        try:
            assert entered.wait(10)
            assert pool.submit(client.get, '/health').result(timeout=5).status_code == 200
        finally:
            release.set()
        assert pending.result(timeout=10).status_code == 422


@pytest.mark.parametrize("mode", ["seam", "outpaint"])
@pytest.mark.parametrize(("width", "cache", "prompt", "reason"), [
    (128, False, "synthetic", "Missing pinned"),
    (128, False, " ", "Describe the edit"),
    (3072, False, "synthetic", "4 megapixels"),
    (2560, True, "synthetic", "2 megapixels"),
])
def test_rejected_generation_preserves_storage(client, settings, mode, width, cache, prompt, reason):
    from sqlmodel import Session, select
    from studio.jobs.store import Artifact, Job

    scene = client.post("/panoramas", json={"width": width}).json()
    def snapshot():
        with Session(client.app.state.store._engine) as session:
            return (session.exec(select(Artifact.id)).all(), session.exec(select(Job.id)).all(),
                    sorted(p.relative_to(settings.data_dir) for p in settings.outputs_dir.rglob("*") if p.is_file()))

    before = snapshot()
    for use_mask in (False, True):
        response = client.post(f"/panoramas/{scene['id']}/generate", json={
            "revision": 1, "mode": mode, "prompt": prompt, "cache": cache, "use_mask": use_mask})
        assert response.status_code == 422 and reason in response.text, response.text
        assert snapshot() == before


@pytest.mark.parametrize(("operation", "failed_write", "expected"), [
    ("capture", 2, 2), ("seam", 2, 3), ("seam", 3, 3),
])
def test_partial_image_batch_leaves_nothing_and_retries_once(client, settings, monkeypatch, operation, failed_write, expected):
    from sqlmodel import select
    from studio import storage
    from studio.jobs.store import Artifact, Job, PanoramaCapture

    background = upload(client)
    scene = client.post("/panoramas", json={"width": 128, "background": background["id"],
                                           "camera": {"width": 64, "height": 64}}).json()
    base = f"/panoramas/{scene['id']}"
    def submit():
        if operation == "capture":
            return client.post(base + "/capture?revision=1")
        return client.post(base + "/seam", json={"revision": 1, "width": 32})

    def snapshot():
        with client.app.state.store.transaction() as session:
            return tuple(session.exec(select(model.id)).all() for model in (Job, Artifact, PanoramaCapture)) + (
                sorted(settings.outputs_dir.rglob("*.png")),)

    before = snapshot()
    write, calls = storage.write_png, []
    def interrupted(*args):
        calls.append(args[1])
        if len(calls) == failed_write:
            raise OSError("interrupted write")
        return write(*args)

    with monkeypatch.context() as m:
        m.setattr(storage, "write_png", interrupted)
        with pytest.raises(OSError, match="interrupted write"):
            submit()
    assert snapshot() == before
    assert submit().status_code == 200
    after = snapshot()
    assert tuple(len(after[i]) - len(old) for i, old in enumerate(before)) == (
        expected, expected, int(operation == "capture"), expected)


@pytest.mark.parametrize("mode", ["capture", "outpaint", "seam"])
def test_missing_panorama_tagger_refuses_submission_with_recovery(client, monkeypatch, mode):
    from studio.engine import qwen21
    from studio.pipelines.panorama_edit import PanoramaEdit

    queue = client.app.state.queue
    monkeypatch.setitem(queue.pipelines, "panorama.edit", PanoramaEdit())
    monkeypatch.setattr(qwen21, "missing", lambda *args: [])
    scene = client.post("/panoramas", json={"width": 128, "camera": {"width": 64, "height": 64}}).json()
    base = f"/panoramas/{scene['id']}"
    capture = client.post(base + "/capture?revision=1").json()
    before = [j.id for j in queue.store.jobs()]
    response = client.post(base + "/generate", json=dict(revision=1, capture=capture["id"], prompt="station", mode=mode))
    assert response.status_code == 422 and "pixai-tagger-v1.0" in response.text
    direct = client.post("/jobs", json={"pipeline": "panorama.edit", "request": {
        "source": capture["image"], "scene_id": scene["id"], "scene_revision": 1, "prompt": "station", "mode": mode}})
    assert direct.status_code == 422 and "pixai-tagger-v1.0" in direct.text
    assert [j.id for j in queue.store.jobs()] == before


def test_prepared_edit_commits_files_with_job_or_rolls_back(client, settings, fake, monkeypatch):
    from studio import storage
    from studio.engine import qwen21
    from studio.jobs.store import Job
    from studio.pipelines.panorama_edit import EditRequest

    scene = client.post("/panoramas", json={"width": 128}).json()
    uri = f"/panoramas/{scene['id']}/generate"
    data = dict(revision=1, mode="seam", prompt="synthetic")
    monkeypatch.setattr(qwen21, "missing", lambda *args: [])
    monkeypatch.setitem(client.app.state.queue.context, "tagger_available", lambda: True)
    monkeypatch.setattr(fake, "Request", EditRequest)
    monkeypatch.setitem(client.app.state.queue.pipelines, "panorama.edit", fake)
    write = storage.write_png
    writes = []
    def interrupted(*args):
        if writes:
            raise OSError("interrupted write")
        writes.append(write(*args))
        return writes[0]

    store = client.app.state.store
    with monkeypatch.context() as m:
        availability = iter(([], ["synthetic-model"]))
        m.setattr(qwen21, "missing", lambda *args: next(availability))
        rejected = client.post(uri, json=data)
        assert rejected.status_code == 422 and "synthetic-model" in rejected.text
    assert store.jobs() == [] and not list(settings.outputs_dir.rglob("*.png"))
    with monkeypatch.context() as m:
        m.setattr(storage, "write_png", interrupted)
        with pytest.raises(OSError, match="interrupted write"):
            client.post(uri, json=data)
    assert store.jobs() == [] and not list(settings.outputs_dir.rglob("*.png"))
    result = client.post(uri, json=data)
    assert result.status_code == 200, result.text
    job = store.get(Job, result.json()["id"])
    request = json.loads(job.request_json)
    assert request["seam_shift"] == 64
    for key, mode in (("source", "RGBA"), ("mask", "L")):
        with Image.open(io.BytesIO(client.get(f"/artifacts/{request[key]}/file").content)) as im:
            assert im.size == (128, 64) and im.mode == mode


def test_linked_scene_inherits_changes_keeps_overrides_and_pins_capture(client, settings):
    asset = upload(client, size=(32, 32))
    parent = client.post('/panoramas', json={'width': 64, 'stickers': [
        {'id': 'one', 'asset': asset['id'], 'camera': {'width': 32, 'height': 32}}]}).json()
    child = client.post(f"/panoramas/{parent['id']}/fork?revision=1").json()
    def pixels(scene):
        art = client.post(f"/panoramas/{scene['id']}/export?revision={scene['revision']}").json()
        return np.asarray(Image.open(settings.data_dir / art['path']))
    assert np.array_equal(pixels(parent), pixels(child))
    child['scene']['stickers'][0]['camera']['roll'] = 25
    child = client.put(f"/panoramas/{child['id']}", json={'revision': 1, 'scene': child['scene']}).json()
    parent['scene']['stickers'][0]['camera']['yaw'] = 40
    parent['scene']['stickers'][0]['opacity'] = .4
    parent['scene']['stickers'].append({'id': 'two', 'asset': asset['id']})
    parent = client.put(f"/panoramas/{parent['id']}", json={'revision': 1, 'scene': parent['scene']}).json()
    reopened = client.get(f"/panoramas/{child['id']}").json()
    sticker = reopened['scene']['stickers'][0]
    assert (sticker['camera']['yaw'], sticker['camera']['roll'], sticker['opacity']) == (40, 25, .4)
    assert reopened['scene']['stickers'][1]['id'] == 'two'
    capture = client.post(f"/panoramas/{child['id']}/capture?revision=2").json()
    from studio.jobs.store import Artifact
    params = json.loads(client.app.state.store.get(Artifact, capture['image']).request_json)
    assert params['resolved_scene'] == reopened['scene']
    parent['scene']['upstream'] = {'id': child['id'], 'revision': 2, 'snapshot': {**reopened['scene'], 'upstream': None}}
    assert client.put(f"/panoramas/{parent['id']}", json={'revision': 2, 'scene': parent['scene']}).status_code == 422


def test_growing_scene_input_refuses_overflow_without_hiding_its_repair_source(client):
    asset = upload(client, size=(32, 32))
    parent = client.post('/panoramas', json={'stickers': [{'id': 'source', 'asset': asset['id']}]}).json()
    child = client.post(f"/panoramas/{parent['id']}/fork?revision=1").json()
    child['scene']['stickers'] += [{'id': f'local-{i}', 'asset': asset['id']} for i in range(127)]
    assert client.put(f"/panoramas/{child['id']}", json={'revision': 1, 'scene': child['scene']}).status_code == 200
    parent['scene']['stickers'].append({'id': 'new', 'asset': asset['id']})
    assert client.put(f"/panoramas/{parent['id']}", json={'revision': 1, 'scene': parent['scene']}).status_code == 200
    assert client.get(f"/panoramas/{child['id']}").status_code == 422
    assert client.get('/panoramas').status_code == 200
    assert client.get(f"/panoramas/{parent['id']}").status_code == 200
    parent['scene']['stickers'].pop()
    assert client.put(f"/panoramas/{parent['id']}", json={'revision': 2, 'scene': parent['scene']}).status_code == 200
    assert len(client.get(f"/panoramas/{child['id']}").json()['scene']['stickers']) == 128


@pytest.mark.parametrize('state', [
    {'stickers': None}, {'shots': [None]}, {'shots': {}}, {'assets': []},
    {'pose': []}, {'painting_layer': 'not an object'}, {'painting_layer': {'groups': {}}},
    {'painting_layer': {'groups': [None]}}, {'painting_layer': {'groups': [{'image': {'filename': 'unused.png'}}]}},
    {'painting_layer': {'groups': [{'image': {'filename': 'unused.png'}, 'actionGroupId': []}]}},
])
def test_malformed_import_returns_validation_error_without_saving_a_scene(client, state):
    response = client.post('/panoramas/import', json={'state': state, 'width': 64})
    assert response.status_code == 422, response.text
    assert client.get('/panoramas').json() == []
