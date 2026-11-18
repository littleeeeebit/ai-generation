import base64
import io

import numpy as np
import pytest
from PIL import Image

from studio.panorama import Scene, Legacy, render
from studio.panorama_legacy import Import, import_scene, validate_painting


def test_import_preserves_assets_crop_independent_fovs_and_all_shots():
    state = {'assets': {'a': {'filename': 'unread.png', 'subfolder': 'external'}},
             'stickers': [{'id': 's', 'asset_id': 'a', 'yaw_deg': 179, 'pitch_deg': 85, 'rot_deg': 31,
                           'hFOV_deg': 110, 'vFOV_deg': 30, 'crop': {'x0': .1, 'x1': .9}}],
             'shots': [{'hFOV_deg': 90, 'vFOV_deg': 60}, {'yaw_deg': -90, 'roll_deg': 37}]}
    scene = import_scene(Import(state=state, bindings={'a': 7}, width=64, megapixels=.03))
    restored = Scene.model_validate_json(scene.model_dump_json())
    sticker = restored.stickers[0]
    assert sticker.asset == 7 and sticker.camera.vfov == 30 and sticker.crop.x0 == .1
    assert sticker.camera.roll == 31 and sticker.camera.sampling == 'legacy'
    assert restored.camera.width == 224 and restored.camera.height == 128
    assert len(restored.legacy.shots) == 2 and restored.legacy.shots[1].roll == 37
    assert restored.legacy.source == state
    with pytest.raises(ValueError, match='Upload and bind'):
        import_scene(Import(state=state))


@pytest.mark.parametrize('painting', [
    {'paint': []}, {'paint': {'strokes': [None]}}, {'paint': {'strokes': [{'targetSpace': None}]}},
    {'raster_objects': [{'rasterDataUrl': 'file:///outside.png'}]}, {'groups': [{}]},
    {'groups': [{'actionGroupId': ['unhashable']}]},
    {'paint': {'strokes': [{'actionGroupId': [], 'targetSpace': {'kind': 'ERP_GLOBAL'},
                           'layerKind': 'paint', 'toolKind': 'pen',
                           'geometry': {'geometryKind': 'freehand_open', 'points': [{'u': .5, 'v': .5}]}}]}},
])
def test_invalid_legacy_payloads_refuse_before_rendering(painting):
    with pytest.raises(ValueError):
        validate_painting(painting)


def test_inline_raster_wraps_across_seam_and_mask_survives_reopen():
    buffer = io.BytesIO()
    Image.new('RGBA', (16, 16), (255, 0, 0, 128)).save(buffer, format='PNG')
    raster = {'id': 'r', 'type': 'raster_frozen', 'layerKind': 'paint',
              'rasterDataUrl': 'data:image/png;base64,' + base64.b64encode(buffer.getvalue()).decode(),
              'bbox': {'u0': .9, 'u1': 1, 'v0': .25, 'v1': .75}, 'transform': {'du': .05}}
    scene = Scene(width=128, background_color='#000000', legacy=Legacy(painting={'raster_objects': [raster, {**raster, 'id': 'm', 'layerKind': 'mask'}]}))
    image, mask = render(Scene.model_validate_json(scene.model_dump_json()), {})
    pixels, selected = np.asarray(image), np.asarray(mask)
    assert pixels[32, 0, 0] == pixels[32, -1, 0] == 128
    assert selected[32, 0] == selected[32, -1] == 128
    assert pixels[32, 64, :3].max() == selected[32, 64] == 0


def test_document_and_brush_limits_refuse_before_large_allocation():
    with pytest.raises(ValueError, match='finite'):
        Legacy(source={'size': float('inf')})
    with pytest.raises(ValueError, match='layer limit'):
        Legacy(painting={'groups': [{}] * 513})


def test_external_capture_state_uses_saved_aspect_and_cached_paint_uses_managed_images():
    state = {'kind': 'pano_sticker_state', 'version': 1, 'source_aspect': 2,
             'pose': {'yaw_deg': 170, 'pitch_deg': 20, 'roll_deg': 30, 'hFOV_deg': 90}}
    scene = import_scene(Import(state=state, bindings={'sticker_image': 4}, width=64))
    assert scene.stickers[0].camera.vfov == pytest.approx(53.130102354)
    assert scene.stickers[0].camera.roll == 30 and scene.legacy.source == state
    cached = {'painting_layer': {'paint': {'filename': 'unread.png'}, 'mask': {'filename': 'unread-mask.png'}}}
    scene = import_scene(Import(state=cached, bindings={'painting:paint': 7, 'painting:mask': 8}, width=64))
    image, mask = render(scene, {7: Image.new('RGBA', (64, 32), (255, 0, 0, 255)),
                                 8: Image.new('RGBA', (64, 32), (0, 0, 0, 123))})
    assert image.getpixel((32, 16)) == (255, 0, 0, 255) and mask.getpixel((32, 16)) == 123
    assert scene.assets() == {7, 8}
    with pytest.raises(ValueError, match='Upload and bind'):
        import_scene(Import(state=cached))


def test_saved_external_image_slot_uses_bound_image_aspect_and_keeps_original_pose():
    state = {'stickers': [{'id': 'held', 'source_kind': 'external_image', 'slot_key': '2',
                           'yaw_deg': 178, 'rot_deg': 25, 'hFOV_deg': 90, 'vFOV_deg': 10}]}
    body = Import(state=state, bindings={'sticker_image_2': 9}, width=64)
    restored = import_scene(body, {9: (128, 64)})
    assert restored.stickers[0].camera.vfov == pytest.approx(53.130102354)
    assert restored.stickers[0].camera.roll == 25 and restored.legacy.source == state
    state['assets'] = {'sticker_image_2': {'filename': 'unused.png'}}
    with pytest.raises(ValueError, match='collides'):
        import_scene(Import(state=state, bindings=body.bindings), {9: (128, 64)})
