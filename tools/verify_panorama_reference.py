"""Compare native pixels with pinned public synthetic PNGs, without executing upstream code.

The gradient fixture is specified by Panorama Stickers' tools/bake_legacy_goldens.py at
6db991a7ef077170ce51a2f32e29737678285183 (MIT). This covers both camera samplers,
stickers, crops, alpha overlap, painting, masks, display order and legacy 180-degree output.
"""

import json
from pathlib import Path
import numpy as np
from PIL import Image
from studio.panorama import Scene, Camera, Sticker, Crop, Legacy, render

root = Path('artifacts/lab/upstream/panorama-stickers@6db991a7ef07/tests/fixtures/legacy_goldens')
u, v = np.meshgrid((np.arange(512, dtype=np.float32) + .5) / 512, (np.arange(256, dtype=np.float32) + .5) / 256)
rgb = np.stack([.1 + .7*u, .1 + .7*(1-v), .45 + .2*np.sin(u*10*np.pi)], -1)
rgb[np.mod(u*24, 1) < .06] = (1, .9, .2)
rgb[np.mod(v*12, 1) < .06] = (.1, .9, 1)
rgb[np.abs(v-.5) < .004] = 1
rgb[(u < .01) | (u > .99)] = (1, 0, 0)
rgb[v < .03] = 0
source = Image.fromarray(np.round(np.clip(rgb, 0, 1)*255).astype(np.uint8))
scene = Scene(width=512, background=1)
quadrants = np.ones((48, 64, 4), dtype=np.float32)
quadrants[:24, :32, :3], quadrants[:24, 32:, :3] = (1, .2, .2), (.2, 1, .2)
quadrants[24:, :32, :3], quadrants[24:, 32:, :3] = (.2, .2, 1), (1, 1, .2)
ys, xs = np.mgrid[:48, :64]
quadrants[np.abs(xs * 48 - ys * 64) < 64, :3] = 0
ys, xs = np.mgrid[:48, :48].astype(np.float32)
disc = np.zeros((48, 48, 4), dtype=np.float32)
disc[..., :3] = (.9, .1, .8)
disc[..., 3] = np.clip(1.2 - np.hypot(xs - 23.5, ys - 23.5) / 24, 0, 1)
images = {1: source, 2: Image.fromarray(np.rint(quadrants * 255).astype(np.uint8)),
          3: Image.fromarray(np.rint(disc * 255).astype(np.uint8))}
def sticker(id, asset, yaw, pitch, hfov, vfov, roll=0, **extra):
    return Sticker(id=id, asset=asset, camera=Camera(yaw=yaw, pitch=pitch, hfov=hfov, vfov=vfov, roll=roll, sampling='legacy'), **extra)

cutout_size = Image.open(root / 'cutout_single_shot.image.png').size
cases = [
    ('stickers_background_only', scene, None),
    ('studio_camera_single_shot', scene, Camera(yaw=30, pitch=10, roll=15, hfov=90, width=224, height=128)),
    ('cutout_single_shot', scene, Camera(yaw=30, pitch=10, roll=15, hfov=90, vfov=60, width=cutout_size[0], height=cutout_size[1], sampling='legacy')),
    ('stickers_sky_rotation', scene.model_copy(update={'stickers': [sticker('rotated', 2, 172, 20, 50, 38, 30)]}), None),
    ('stickers_sky_crop', scene.model_copy(update={'stickers': [sticker('cropped', 2, -60, -10, 60, 40, crop=Crop(x0=.2, y0=.1, x1=.8, y1=.7))]}), None),
    ('stickers_sky_overlap', scene.model_copy(update={'stickers': [sticker('back', 2, 25, 0, 50, 38, -15), sticker('front', 3, 40, 10, 40, 40)]}), None),
]
results = {}
def stroke(id, target, points, size, color=None):
    return dict(id=id, actionGroupId='ag_' + id, targetSpace={'kind': 'ERP_GLOBAL'}, layerKind=target,
                toolKind='pen', color=color, size=size, opacity=1,
                geometry={'geometryKind': 'freehand_open', 'points': [dict(u=u, v=v) for u, v in points]})

def painted(paint=(), mask=(), groups=(), **changes):
    return scene.model_copy(update={**changes, 'legacy': Legacy(painting={
        'paint': {'strokes': list(paint)}, 'mask': {'strokes': list(mask)}, 'groups': list(groups)})})

cases += [
    ('stickers_paint', painted(paint=[
        stroke('red', 'paint', [(.1,.3),(.25,.35),(.4,.3)], 10, dict(r=1,g=.1,b=.1,a=1)),
        stroke('blue', 'paint', [(.6,.7),(.7,.55),(.9,.6)], 6, dict(r=.1,g=.2,b=1,a=.7)),
    ]), None),
    ('stickers_paint_mask', painted(mask=[stroke('mask','mask',[(.3,.5),(.5,.45),(.7,.5)],20)]), None),
    ('stickers_paint_interleaved', painted(paint=[
        stroke('under','paint',[(.35,.45),(.5,.5),(.65,.55)],14,dict(r=1,g=.1,b=.1,a=1)),
        stroke('over','paint',[(.35,.55),(.5,.5),(.65,.45)],8,dict(r=.1,g=.2,b=1,a=.8)),
    ], groups=[dict(id='under',actionGroupId='ag_under',z_index=0),dict(id='over',actionGroupId='ag_over',z_index=2)],
       stickers=[sticker('middle',2,0,0,60,45,order=1)]), None),
    ('stickers_coverage_180', painted(coverage=180,stickers=[sticker('front',2,45,15,40,30,10)]), None),
]
for name, current, camera in cases:
    output, mask = render(current, images, camera)
    reference = Image.open(root / (name + '.image.png')).convert('RGB')
    delta = np.abs(np.asarray(output.convert('RGB')).astype(float) - np.asarray(reference))
    results[name] = {'mean': float(delta.mean()), 'max': float(delta.max()), 'over_one': float((delta > 1).mean())}
    output.save(Path('artifacts/panorama') / (name + '-native.png'))
    assert delta.max() <= 1, (name, results[name])
    if name == 'stickers_paint_mask':
        reference_mask = np.asarray(Image.open(root / (name + '.mask.png'))).astype(float)
        if reference_mask.max() > 255:
            reference_mask /= 257
        difference = np.abs(np.asarray(mask).astype(float) - reference_mask)
        results[name]['mask_max'] = float(difference.max())
        assert difference.max() <= 1, results[name]
Path('artifacts/panorama/reference-comparison.json').write_text(json.dumps(results, indent=2) + '\n', encoding='utf-8')
print(json.dumps(results))
