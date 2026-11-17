import io
import json

import numpy as np
from PIL import Image

from studio.jobs.store import PanoramaScene, Store


def upload(client, color="red", size=(64, 32)):
    data = io.BytesIO()
    Image.new("RGBA", size, color).save(data, format="PNG")
    response = client.post("/panoramas/assets", files={"file": ("synthetic.png", data.getvalue(), "image/png")})
    assert response.status_code == 200, response.text
    return response.json()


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
        assert json.loads(saved.document) == result["scene"]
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
