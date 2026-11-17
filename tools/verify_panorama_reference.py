"""Compare native pixels with pinned public synthetic PNGs, without executing upstream code.

The gradient fixture is specified by Panorama Stickers' tools/bake_legacy_goldens.py at
6db991a7ef077170ce51a2f32e29737678285183 (MIT). This check covers background and modern camera sampling.
"""

import json
from pathlib import Path
import numpy as np
from PIL import Image
from studio.panorama import Scene, Camera, render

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
results = {}
for name, camera in [('stickers_background_only', None), ('studio_camera_single_shot', Camera(yaw=30, pitch=10, roll=15, hfov=90, width=224, height=128))]:
    output, _ = render(scene, {1: source}, camera)
    reference = Image.open(root / (name + '.image.png')).convert('RGB')
    delta = np.abs(np.asarray(output.convert('RGB')).astype(float) - np.asarray(reference))
    results[name] = {'mean': float(delta.mean()), 'max': float(delta.max()), 'over_one': float((delta > 1).mean())}
    output.save(Path('artifacts/panorama') / (name + '-native.png'))
    assert delta.max() <= 1, (name, results[name])
Path('artifacts/panorama/reference-comparison.json').write_text(json.dumps(results, indent=2) + '\n', encoding='utf-8')
print(json.dumps(results))
