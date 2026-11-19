"""Read and edit a scratch database through both generations of the Panorama API."""

import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import zipfile

from PIL import Image


def test_still_release_can_list_open_edit_and_return_a_world_capture(client, settings, tmp_path):
    flat = client.post("/panoramas", json={"title": "Flat"}).json()
    data = io.BytesIO()
    Image.new("RGB", (32, 32), "green").save(data, "PNG")
    image = client.post("/panoramas/assets", files={"file": ("plane.png", data.getvalue())}).json()["id"]
    camera = {"width": 32, "height": 32, "position": [1, 0, 0], "curve": 0.4, "hfov": 210}
    scene = {"camera": camera, "world": [{"id": "plane", "image": image}],
             "stickers": [{"id": "sky", "asset": image, "camera": camera}], "legacy": {"shots": [camera]}}
    parent = client.post("/panoramas", json=scene).json()
    path = "/panoramas/" + parent["id"]
    child = client.post(path + "/fork?revision=1").json()
    capture = client.post(path + "/capture?revision=1").json()
    root = Path(__file__).resolve().parents[2]
    archive = subprocess.check_output(["git", "archive", "--format=zip", "db1f27998003", "backend/studio"], cwd=root)
    with zipfile.ZipFile(io.BytesIO(archive)) as checkout:
        checkout.extractall(tmp_path / "still")
    probe = """
import sys
from pathlib import Path
from fastapi.testclient import TestClient
from studio.api.app import create_app
from studio.engine.registry import ModelRegistry
from studio.settings import Settings
data, parent, child, flat, capture, image = sys.argv[1:]
app = create_app(Settings(data_dir=Path(data)), {}, ModelRegistry({}))
with TestClient(app, base_url="http://127.0.0.1") as api:
    assert {row["id"] for row in api.get("/panoramas").json()} == {parent, child, flat}
    for key in (parent, child, flat):
        assert api.get("/panoramas/" + key).json()["id"] == key
        assert len(api.get("/panoramas/" + key + "/history").json()) == 1
    path = "/panoramas/" + parent
    saved = api.get(path).json()
    assert saved["scene"]["camera"]["hfov"] == 179
    saved["scene"]["title"] = "Edited on the still release"
    assert api.put(path, json={"revision": 1, "scene": saved["scene"]}).json()["revision"] == 2
    assert api.post(path + "/reinsert", json={"revision": 2, "capture": capture, "asset": int(image)}).json()["revision"] == 3
"""
    env = dict(os.environ, PYTHONPATH=str(tmp_path / "still/backend"), STUDIO_ENV_FILE=str(tmp_path / "scratch.env"))
    subprocess.run([sys.executable, "-c", probe, str(settings.data_dir), parent["id"], child["id"],
                    flat["id"], capture["id"], str(image)], cwd=tmp_path, env=env, check=True)
    reopened = client.get(path).json()["scene"]
    assert reopened["title"] == "Edited on the still release"
    assert reopened["world"] == parent["scene"]["world"]
    for actual in (reopened["camera"], reopened["stickers"][0]["camera"], reopened["legacy"]["shots"][0]):
        assert all(actual[k] == v for k, v in camera.items())
    assert len(reopened["stickers"]) == 2
    assert all(row["scene"]["world"] == reopened["world"] for row in client.get(path + "/history").json())
    assert client.get("/panoramas/" + child["id"]).json()["scene"]["world"] == reopened["world"]
    restored, = client.get(path + "/captures").json()
    assert json.loads(restored["camera"]) == json.loads(capture["camera"])


def test_early_world_documents_survive_storage_upgrade_and_explicit_clear(client, settings):
    from studio.jobs.store import Store

    saved = client.post("/panoramas", json={"camera": {"position": [1, 2, 3], "width": 32, "height": 32}}).json()
    path = "/panoramas/" + saved["id"]
    capture = client.post(path + "/capture?revision=1").json()
    with sqlite3.connect(settings.db_path) as db:
        db.execute("DELETE FROM panorama_world_state")
        for table in ("panorama_scene", "panorama_revision"):
            db.execute(f"UPDATE {table} SET document=?", (json.dumps(saved["scene"]),))
        db.execute("UPDATE panorama_capture SET camera=?", (capture["camera"],))
    Store(settings.db_path).close()
    with sqlite3.connect(settings.db_path) as db:
        for table in ("panorama_scene", "panorama_revision"):
            doc = json.loads(db.execute(f"SELECT document FROM {table}").fetchone()[0])
            assert "world" not in doc and "position" not in doc["camera"]
        assert "position" not in json.loads(db.execute("SELECT camera FROM panorama_capture").fetchone()[0])
    assert client.get(path).json() == saved
    assert json.loads(client.get(path + "/captures").json()[0]["camera"]) == json.loads(capture["camera"])
    updated = client.put(path, json={"revision": 1, "scene": {}}).json()
    assert updated["scene"]["camera"]["position"] == [0, 0, 0]
    assert [row["scene"]["camera"]["position"] for row in client.get(path + "/history").json()] == [[1, 2, 3], [0, 0, 0]]
