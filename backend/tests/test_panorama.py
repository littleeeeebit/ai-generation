import math

import numpy as np
import pytest
from PIL import Image
from pydantic import ValidationError

from studio.panorama import (
    Camera, Point, Scene, Sticker, Stroke, basis, erp_rays, frame_rays,
    project_erp, project_sticker, render, rgba, seam_prepare, brush_hit,
)


@pytest.mark.parametrize("camera,right,up,forward", [
    (Camera(), [1, 0, 0], [0, 1, 0], [0, 0, 1]),
    (Camera(yaw=90), [0, 0, -1], [0, 1, 0], [1, 0, 0]),
    (Camera(pitch=90), [1, 0, 0], [0, 0, -1], [0, 1, 0]),
    (Camera(roll=90), [0, 1, 0], [-1, 0, 0], [0, 0, 1]),
])
def test_camera_axes_follow_the_pinned_yaw_pitch_and_roll_convention(camera, right, up, forward):
    np.testing.assert_allclose(basis(camera), np.array([right, up, forward]).T, atol=1e-6)


@pytest.mark.parametrize("yaw,pitch,roll,width,height", [
    (179, 0, 37, 160, 90), (-179, 0, -42, 90, 160),
    (70, 90, 80, 128, 128), (-60, -90, -110, 160, 90), (0, 30, 0, 90, 160),
])
def test_capture_geometry_reinserts_each_pixel_at_its_original_ray(yaw, pitch, roll, width, height):
    camera = Camera(yaw=yaw, pitch=pitch, roll=roll, width=width, height=height)
    y, x = np.mgrid[:height, :width]
    source = np.stack((x / width, y / height, np.ones_like(x), np.ones_like(x)), axis=-1).astype(np.float32)
    rays = frame_rays(camera, 0, height)
    returned = project_sticker(source, rays, camera)
    # Coordinate-coded pixels measure drift, not only a visually similar uniform patch.
    drift = (returned[..., :2] - source[..., :2]) * [width, height]
    assert np.sqrt(np.mean(drift ** 2)) < .001
    np.testing.assert_allclose(returned[..., 3], 1)
    np.testing.assert_allclose(basis(camera).T @ basis(camera), np.eye(3), atol=1e-6)


def test_half_sphere_does_not_repeat_its_edges_behind_the_camera():
    data = rgba(Image.new("RGBA", (64, 64), (240, 30, 10, 255)))
    front = project_erp(data, frame_rays(Camera(width=32, height=32), 0, 32), 180)
    back = project_erp(data, frame_rays(Camera(yaw=180, width=32, height=32), 0, 32), 180)
    assert front[..., 3].min() == 1
    assert back.max() == 0
    scene = Scene(width=64, coverage=180, background=1)
    image, _ = render(scene, {1: Image.new("RGB", (64, 64), "red")})
    assert image.size == (64, 64)


def test_erp_pixel_centres_and_wrapped_seam_are_continuous():
    width, height = 128, 64
    rays = erp_rays(width, height, 360, 0, height)
    source = np.concatenate(((rays + 1) / 2, np.ones((height, width, 1))), axis=-1)
    np.testing.assert_allclose(project_erp(source, rays, 360), source, atol=2e-6)
    camera = Camera(yaw=180, width=64, height=32, hfov=40)
    result = project_erp(source, frame_rays(camera, 0, camera.height), 360)
    assert np.max(np.abs(np.diff(result[..., :3], axis=1))) < .02


def test_transparent_edges_and_sticker_order_preserve_alpha_compositing():
    source = Image.fromarray(np.array([[(255, 0, 0, 255), (0, 0, 255, 0)]], dtype=np.uint8))
    camera = Camera(width=32, height=32)
    centre = np.array([[[0, 0, 1]]], dtype=np.float32)
    sampled = project_sticker(rgba(source), centre, camera)[0, 0]
    np.testing.assert_allclose(sampled, [.5, 0, 0, .5])
    scene = Scene(width=64, background_color="#000000", stickers=[
        Sticker(id="red", asset=1, camera=camera),
        Sticker(id="green", asset=2, camera=camera, opacity=.5),
    ])
    images = {1: Image.new("RGBA", (32, 32), "red"), 2: Image.new("RGBA", (32, 32), "lime")}
    composed, _ = render(scene, images, camera)
    np.testing.assert_allclose(np.asarray(composed)[16, 16], [128, 128, 0, 255], atol=1)
    scene.stickers.reverse()
    composed, _ = render(scene, images, camera)
    assert composed.getpixel((16, 16)) == (255, 0, 0, 255)


def test_paint_and_mask_cross_seam_and_cover_pole_with_independent_erase():
    scene = Scene(width=128, background_color="#000000", strokes=[
        Stroke(points=[Point(yaw=180, pitch=0)], radius=12, color="#ff0000"),
        Stroke(points=[Point(yaw=0, pitch=90)], radius=12, target="mask"),
    ])
    painted, mask = render(scene, {})
    assert painted.getpixel((0, 32)) == painted.getpixel((127, 32)) == (255, 0, 0, 255)
    assert np.asarray(mask)[0].min() == 255
    scene.strokes.append(Stroke(points=[Point(yaw=180, pitch=0)], radius=12, erase=True))
    erased, kept_mask = render(scene, {})
    assert erased.getpixel((0, 32)) == (0, 0, 0, 255)
    np.testing.assert_array_equal(mask, kept_mask)


@pytest.mark.parametrize("points,centre,outside", [
    ([Point(yaw=170, pitch=0), Point(yaw=-170, pitch=0)], [-0., 0., -1.], [0., 0., 1.]),
    ([Point(yaw=0, pitch=80), Point(yaw=180, pitch=80)], [0., 1., 0.], [0., -1., 0.]),
])
def test_sparse_brush_segments_join_across_seam_and_pole(points, centre, outside):
    rays = np.array([[centre, outside]], dtype=np.float32)
    np.testing.assert_array_equal(brush_hit(rays, Stroke(points=points, radius=2)), [[True, False]])


@pytest.mark.parametrize("image_width,band_width,offset", [(32, 5, 0), (33, 6, 0), (33, 5, 100), (32, 5, -100), (33, 33, 10)])
def test_seam_preparation_is_reversible_and_mask_matches_shift(image_width, band_width, offset):
    original = Image.fromarray(np.broadcast_to(np.arange(image_width, dtype=np.uint8), (16, image_width)).copy())
    prepared, mask, blurred, shift = seam_prepare(original, band_width, offset, 3)
    np.testing.assert_array_equal(np.roll(np.asarray(prepared), -shift, axis=1), original)
    assert (np.asarray(mask)[0] == 255).sum() == band_width
    assert np.asarray(mask)[0, shift % image_width] == 255
    assert np.asarray(blurred).min() >= 0
    assert np.asarray(blurred).max() <= 255
    if band_width < image_width:
        assert np.any((np.asarray(blurred) > 0) & (np.asarray(blurred) < 255))


@pytest.mark.parametrize("payload", [
    {"camera": {"yaw": math.nan}}, {"width": 33}, {"coverage": 180, "width": 8192},
    {"stickers": [{"id": "same", "asset": 1}, {"id": "same", "asset": 2}]},
    {"camera": {"width": 4096, "height": 4096}}, {"background_color": "red"},
])
def test_scene_refuses_invalid_geometry_and_unbounded_output(payload):
    with pytest.raises(ValidationError):
        Scene.model_validate(payload)
