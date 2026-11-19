"""Create reproducible public-test artwork; never reads the gallery or user assets."""

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw


def create(destination: Path):
    destination.mkdir(parents=True, exist_ok=True)
    width, height = 2048, 1024
    y = np.arange(height)[:, None, None] / height
    sky = np.broadcast_to(np.array([80, 155, 235]) * (1 - y) + np.array([200, 225, 240]) * y, (height, width, 3)).copy()
    sky[height // 2:] = [65, 140, 75]
    image = Image.fromarray(sky.astype(np.uint8))
    draw = ImageDraw.Draw(image)
    for centre in range(-128, width + 128, 256):
        draw.rectangle((centre - 60, 470, centre + 60, 580), fill=(230, 200, 160), outline=(65, 50, 35), width=4)
        draw.polygon([(centre - 75, 470), (centre, 410), (centre + 75, 470)], fill=(170, 50, 45))
        draw.rectangle((centre - 12, 525, centre + 12, 580), fill=(65, 50, 35))
        draw.rectangle((centre - 45, 495, centre - 20, 520), fill=(150, 210, 240), outline=(65, 50, 35), width=3)
    image.save(destination / 'village.png')
    sticker = Image.new('RGBA', (128, 128))
    pen = ImageDraw.Draw(sticker)
    pen.ellipse((8, 8, 120, 120), fill=(255, 190, 30, 160))
    pen.line((30, 64, 98, 64), fill=(255, 0, 100, 255), width=8)
    sticker.save(destination / 'sticker.png')
    image.crop((width // 4, 0, width * 3 // 4, height)).save(destination / 'half.png')


def lab_manifest(destination: Path, output: Path):
    root = Path(__file__).resolve().parents[1]
    assets = {name: {"path": (destination / f'{name}.png').resolve().relative_to(root).as_posix(),
                     "sha256": hashlib.sha256((destination / f'{name}.png').read_bytes()).hexdigest()}
              for name in ('village', 'sticker')}
    # Upstream MP uses 1024² pixels; Qwen rounds the multiple-8 camera capture to a multiple of 32.
    camera = {"yaw": 179, "pitch": 0, "roll": 20, "hfov": 90, "width": 1448, "height": 1448}
    scene = {"title": "Frozen synthetic panorama", "coverage": 360, "width": 2880, "background": "village",
             "camera": camera, "stickers": [{"id": "alpha", "asset": "sticker", "opacity": .75,
                       "camera": {**camera, "width": 128, "height": 128, "hfov": 30, "pitch": 30}}]}
    model_files = ['diffusion_models/qwen-image-2.1', 'taggers/pixai-tagger-v1.0', 'taggers/gelbooru.csv']
    workloads, cases = {}, []
    for mode, size, prompt, seed in (
        ('capture', [1440, 1440], 'Change the red roofs to blue. Keep the houses, sky, ground and circular sticker in exactly the same positions. Preserve the flat illustration style.', 123),
        ('outpaint', [2880, 1440], 'Fill the green areas to complete a seamless 360° equirectangular panorama. Continue the houses and meadow around the horizon in the same flat illustration style. Match both edges.', 1234),
        ('seam', [2880, 1440], 'Repair the vertical join in the centre. Preserve the village, meadow and sky in the same flat illustration style.', 123),
    ):
        workload = f'panorama-{mode}'
        current = json.loads(json.dumps(scene))
        if mode == 'outpaint':
            current.pop('background')
            current['background_color'] = '#00ff00'
            current['stickers'] = [{"id": "village", "asset": "village", "camera": {**camera, "yaw": 0, "roll": 0,
                                       "width": 2048, "height": 1024, "hfov": 100}}]
        workloads[workload] = {"pipeline": "panorama.edit", "panorama": {"assets": assets, "scene": current},
                              "request": {"prompt": prompt, "seed": seed, "steps": 25, "mode": mode, "cache": False},
                              "requires": {"files": model_files}, "contract": {"kind": "image", "count": 1, "size": size},
                              "explicit_offload": True, "stall_s": 300, "max_s": 2400}
        if mode == 'outpaint':
            workloads[workload]["contract"]["min_green_fill"] = 0.5
        if mode in ('outpaint', 'seam'):
            workloads[workload]["contract"]["continuous_wrap"] = True
        for cache in (False, True):
            cases.append({"id": f'{workload}-{"cache" if cache else "baseline"}', "workload": workload,
                          "role": "candidate" if cache else "baseline", "candidate": "qwen21-kv-cache" if cache else None,
                          "request": {"cache": cache}, "repeats": 2, "attempts": 1})
    output.write_text(json.dumps({"about": "Pinned Panorama still workflows on synthetic assets; 2 MP camera and 4 MP ERP. Baseline and KV-cache trials differ only in caching. Failures stay open.",
                                 "baseline_env": {"STUDIO_COMPILE": "0"}, "workloads": workloads, "cases": cases}, indent=1) + '\n', encoding='utf-8')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination', type=Path)
    parser.add_argument('--lab-manifest', type=Path)
    args = parser.parse_args()
    create(args.destination)
    if args.lab_manifest:
        lab_manifest(args.destination, args.lab_manifest)
