import io
import struct

import numpy as np
import pytest
from PIL import Image

from studio.panorama import (
    Camera,
    Scene,
    Sticker,
    WorldObject,
    frame_rays,
    project_sticker,
    render,
    rgba,
)
from studio.panorama_world import load_asset


def test_translation_resolves_depth_before_compositing_over_directional_sky():
    images = {
        i: Image.new("RGBA", (32, 32), c)
        for i, c in enumerate(("red", "lime", "blue"), 1)
    }
    camera = Camera(width=128, height=64)
    near = WorldObject(id="near", image=1, position=(0, 0, -2), scale=0.75)
    far = WorldObject(id="far", image=2, position=(0, 0, -4), scale=3)
    sky = Sticker(id="sky", asset=3, camera=Camera(yaw=36, hfov=8, width=32, height=32))
    scene = Scene(world=[near, far], stickers=[sky], camera=camera)
    for offset in (0, 0.5):
        shot, _ = render(
            scene, images, camera.model_copy(update={"position": (offset, 0, 0)})
        )
        pixels = np.array(shot)
        for channel, z in [(0, 2), (1, 4), (2, None)]:
            x = np.where(pixels[32, :, channel] == 255)[0]
            if z is None:
                if offset == 0:
                    original = x
                else:
                    np.testing.assert_array_equal(x, original)
            else:
                expected = 63.5 - offset * 64 / z
                assert (x.min() + x.max()) / 2 == pytest.approx(expected, abs=0.5)
        assert tuple(pixels[32, int(64 - offset * 32), :3]) == (255, 0, 0)


def test_mesh_and_gaussian_are_drawn_at_their_world_depth_and_survive_reopen(
    client, settings
):
    files = [
        ("triangle.obj", b"v -1 -1 -3\nv 1 -1 -3\nv 0 1 -3\nf 1 2 3\n"),
        (
            "amber.splat",
            struct.pack(
                "<6f8B",
                0,
                0,
                2,
                0.15,
                0.25,
                0.15,
                255,
                180,
                32,
                255,
                255,
                128,
                128,
                128,
            ),
        ),
    ]
    objects = []
    for filename, data in files:
        r = client.post("/panoramas/world-assets", files={"file": (filename, data)})
        assert r.status_code == 200, r.text
        objects.append({"id": filename, **r.json()})
        stored = settings.data_dir / "panorama-world" / r.json()["geometry"]
        stamp = stored.stat().st_mtime_ns
        with stored.open("rb") as reader:
            repeat = client.post("/panoramas/world-assets", files={"file": (filename, reader)})
            assert repeat.json() == r.json() and stored.stat().st_mtime_ns == stamp
    camera = {"width": 96, "height": 64}
    saved = client.post("/panoramas", json={"camera": camera, "world": objects}).json()
    base = "/panoramas/" + saved["id"]
    child = client.post(base + "/fork", params={"revision": 1}).json()
    assert [o["geometry"] for o in child["scene"]["world"]] == [
        o["geometry"] for o in objects
    ]
    first = client.post(base + "/preview", json=saved_payload(saved))
    assert first.status_code == 200, first.text
    with Image.open(io.BytesIO(first.content)) as image:
        assert image.getpixel((48, 32))[0] > image.getpixel((48, 32))[2] + 100
    saved["scene"]["world"][1]["position"] = [1, 0, 0]
    assert client.put(base, json=saved_payload(saved)).status_code == 200
    inherited = client.get("/panoramas/" + child["id"]).json()
    assert inherited["scene"]["world"][1]["position"] == [1, 0, 0]
    (settings.data_dir / "panorama-world" / objects[0]["geometry"]).unlink()
    r = client.post(base + "/capture", params={"revision": 2})
    assert r.status_code == 422 and "Missing World asset" in r.text
    bad = client.post(
        "/panoramas/world-assets", files={"file": ("bad.fbx", b"unsupported")}
    )
    assert bad.status_code == 422


def saved_payload(saved):
    return {"scene": saved["scene"], "revision": saved["revision"]}


def test_pinhole_depth_mask_marks_newly_unseen_pixels_after_camera_translation():
    h, w = 48, 64
    ys, xs = np.indices((h, w))
    photo = np.stack((xs * 3, ys * 4, xs + ys), axis=-1).astype(np.uint8)
    buf = io.BytesIO()
    np.savez(
        buf,
        image=photo,
        depth=np.full((h, w), 2),
        intrinsics=[[32, 0, 31.5], [0, 32, 23.5], [0, 0, 1]],
    )
    name = "0" * 64 + ".npz"
    scene = Scene(
        camera=Camera(width=w, height=h),
        world=[WorldObject(id="surface", geometry=name)],
    )
    geometry = {name: load_asset(".npz", buf.getvalue())}
    image, mask = render(scene, {}, scene.camera, geometry=geometry)
    np.testing.assert_allclose(
        np.array(image)[2:-2, 2:-2, :3], photo[2:-2, 2:-2], atol=1
    )
    assert np.max(np.asarray(mask)[2:-2, 2:-2]) == 0
    image, mask = render(
        scene,
        {},
        scene.camera.model_copy(update={"position": (0.5, 0, 0)}),
        geometry=geometry,
    )
    assert np.min(np.array(mask)[:, -7:]) == 255
    np.testing.assert_allclose(
        np.array(image)[2:-2, 2:-10, :3], photo[2:-2, 10:-2], atol=1
    )


def test_lens_reshoot_uses_the_same_rays_for_capture_and_sky_return():
    camera = Camera(
        width=96, height=64, hfov=86.9, curve=0.23, yaw=25.5, pitch=26.8, roll=-6.5
    )
    y, x = np.indices((64, 96))
    source = rgba(Image.fromarray(np.stack((x, y, x + y), -1).astype(np.uint8)))
    np.testing.assert_allclose(
        project_sticker(source, frame_rays(camera, 0, 64), camera), source, atol=1e-5
    )


def test_static_v2_rebinds_geometry_and_curved_crop_without_following_source_paths(
    client,
):
    mesh = b"v -1 0 -2\nv 1 0 -2\nv 0 1 -2\nf 1 2 3\n"
    key = client.post(
        "/panoramas/world-assets", files={"file": ("triangle.obj", mesh)}
    ).json()["geometry"]
    png = io.BytesIO()
    Image.new("RGB", (64, 32), "red").save(png, "PNG")
    art = client.post(
        "/panoramas/assets", files={"file": ("panel.png", png.getvalue())}
    ).json()["id"]
    state = {
        "version": 2,
        "scene": {"scale": {"value": 2}},
        "camera": {"aspect": 2, "position": {"value": [0.1, 0, 0]}},
        "stickers": [
            {
                "id": "poster",
                "placement": "world",
                "source": {"kind": "file", "filename": "ignored.png"},
                "position": {"value": [0, 0, -2]},
                "crop": {"x0": 0.2},
                "lens": {"curve": 0.3, "hFOV_deg": 90},
            }
        ],
    }
    body = {
        "state": state,
        "geometry_bindings": {"scene": key},
        "bindings": {"poster": art},
        "megapixels": 0.01,
    }
    res = client.post("/panoramas/import", json=body)
    assert res.status_code == 200, res.text
    saved = res.json()
    assert (
        saved["scene"]["world"][0]["geometry"] == key
        and saved["scene"]["world"][0]["scale"] == 2
    )
    assert saved["scene"]["world"][1]["crop"]["x0"] == 0.2
    capture = client.post(
        "/panoramas/" + saved["id"] + "/capture", params={"revision": 1}
    ).json()
    image = Image.open(
        io.BytesIO(client.get(f"/artifacts/{capture['image']}/file").content)
    )
    assert image.getpixel((image.width // 2, image.height // 2))[:3] == (255, 0, 0)
    state["camera"]["position"]["keyframes"] = [{"frame": 5, "value": [0, 0, 0]}]
    assert client.post("/panoramas/import", json=body).status_code == 422


def test_multiview_depth_aligns_extrinsics_and_filters_sky_confidence():
    def load(**kwargs):
        data = io.BytesIO()
        np.savez(data, **kwargs)
        return load_asset(".npz", data.getvalue())

    image = np.ones((2, 8, 12, 3), np.float32)
    depth = np.ones((2, 8, 12), np.float32)
    k = np.array([[8, 0, 5.5], [0, 8, 3.5], [0, 0, 1]])
    poses = np.repeat(np.eye(4)[None], 2, axis=0)
    poses[1, 0, 3] = -2
    kwargs = dict(
        image=image,
        depth=depth,
        mode="multiview",
        intrinsics=np.stack([k, k])[None],
        extrinsics=poses[None, :, :3],
    )
    a, b = load(**kwargs)
    np.testing.assert_allclose(b.vertices[:, 0] - a.vertices[:, 0], 2)
    sky = np.zeros_like(depth)
    sky[0] = 1
    conf = np.ones_like(depth)
    conf[1, :, :6] = 0
    (filtered,) = load(**kwargs, sky=sky, confidence=conf)
    assert 0 < len(filtered.vertices) < len(b.vertices)
    assert len(load(image=image[:1], depth=depth[:1])) == 1
    del kwargs["extrinsics"]
    with pytest.raises(ValueError, match="extrinsics"):
        load(**kwargs)


@pytest.mark.parametrize("suffix", [".glb", ".gltf", ".stl"])
def test_supported_mesh_containers_and_external_resource_validation(suffix):
    import trimesh

    mesh = trimesh.creation.box()
    if suffix == ".gltf":
        import json

        glb = mesh.export(file_type="glb")
        size = int.from_bytes(glb[12:16], "little")
        header = json.loads(glb[20 : 20 + size])
        header["buffers"][0]["uri"] = "external.bin"
        with pytest.raises(ValueError, match="Embed"):
            load_asset(suffix, json.dumps(header).encode())
        import base64

        header["buffers"][0]["uri"] = (
            "data:application/octet-stream;base64,"
            + base64.b64encode(glb[28 + size :]).decode()
        )
        data = json.dumps(header).encode()
    else:
        data = mesh.export(file_type=suffix[1:])
    (result,) = load_asset(suffix, data)
    assert len(result.faces) == 12


def test_gaussian_file_encodings_retain_the_same_position_and_anisotropic_axes():
    import gzip

    floats = [0, 0, 2]
    fields = [
        "x",
        "y",
        "z",
        "f_dc_0",
        "f_dc_1",
        "f_dc_2",
        "opacity",
        "scale_0",
        "scale_1",
        "scale_2",
        "rot_0",
        "rot_1",
        "rot_2",
        "rot_3",
    ]
    ply = (
        "ply\nformat ascii 1.0\nelement vertex 1\n"
        + "".join(f"property float {f}\n" for f in fields)
        + "end_header\n0 0 2 1 0 0 5 -2 -3 -4 1 0 0 0\n"
    ).encode()
    ksplat = bytearray(5120)
    struct.pack_into("<I", ksplat, 4, 1)
    struct.pack_into("<II", ksplat, 4096, 1, 1)
    ksplat.extend(
        struct.pack("<10f4B", *floats, 0.1, 0.2, 0.3, 1, 0, 0, 0, 255, 127, 0, 255)
    )
    for version in (1, 2, 3):
        xyz = (
            np.array(floats, "<f2").tobytes()
            if version == 1
            else bytes([0, 0, 0, 0, 0, 0, 2, 0, 0])
        )
        rot = bytes([128, 128, 128]) if version != 3 else struct.pack("<I", 3 << 30)
        spz = gzip.compress(
            struct.pack("<4sIIBBBB", b"NGSP", version, 1, 0, 0, 0, 0)
            + xyz
            + bytes([255, 255, 127, 0, 112, 121, 130])
            + rot
        )
        for suffix, data in [(".spz", spz)] + (
            [(".ksplat", bytes(ksplat)), (".ply", ply)] if version == 1 else []
        ):
            (splat,) = load_asset(suffix, data)
            np.testing.assert_allclose(splat["xyz"][0], floats)
            assert np.ptp(np.linalg.svd(splat["transform"][0], compute_uv=False)) > 0.1
