"""Bounded legacy state rendering; external paths are metadata, never file inputs."""

import copy
import base64
import io
import json
import math

import numpy as np
from PIL import Image

from studio import panorama as pano
from studio.panorama_paint import layer


def validate_document(value):
    remaining = 200_000

    def visit(item, depth=0):
        nonlocal remaining
        remaining -= 1
        if remaining < 0 or depth > 32:
            raise ValueError("Legacy document exceeds the structure limit")
        if isinstance(item, dict):
            for key, child in item.items():
                if not isinstance(key, str):
                    raise ValueError("Legacy object keys must be text")
                visit(child, depth + 1)
        elif isinstance(item, list):
            for child in item:
                visit(child, depth + 1)
        elif isinstance(item, (int, float)) and not isinstance(item, bool):
            if abs(item) > 1e15 or not math.isfinite(item):
                raise ValueError("Legacy numbers must be finite and bounded")
        elif item is not None and not isinstance(item, (str, bool)):
            raise ValueError("Legacy document must contain JSON values")

    visit(value)
    if len(json.dumps(value, ensure_ascii=False).encode('utf-8')) > 8_388_608:
        raise ValueError("Legacy document exceeds 8 MiB")


def number(value, default, low, high):
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError("Legacy numeric controls must be finite numbers")
    return max(low, min(high, value))


def validate_painting(value):
    validate_document(value)
    if not isinstance(value, dict):
        raise ValueError("Legacy painting must be an object")
    result = copy.deepcopy(value)
    points = 0
    count = 0
    for target in ('paint', 'mask'):
        if target in result and not isinstance(result[target], dict):
            raise ValueError("Legacy paint layers must be objects")
        strokes = result.setdefault(target, {}).setdefault('strokes', [])
        if not isinstance(strokes, list):
            raise ValueError("Legacy strokes must be a list")
        count += len(strokes)
        for stroke in strokes:
            if not isinstance(stroke, dict) or not isinstance(stroke.get('targetSpace'), dict) or stroke['targetSpace'].get('kind') != 'ERP_GLOBAL':
                raise ValueError("Legacy strokes must use ERP_GLOBAL coordinates")
            if stroke.get('layerKind') != target or stroke.get('toolKind') not in ('pen', 'marker', 'brush', 'eraser', 'lasso_fill'):
                raise ValueError("Invalid legacy stroke layer or tool")
            if stroke.get('actionGroupId') is not None and not isinstance(stroke['actionGroupId'], str):
                raise ValueError("Legacy stroke group identity must be text")
            geometry = stroke.get('geometry', {})
            if not isinstance(geometry, dict) or geometry.get('geometryKind') not in ('freehand_open', 'freehand_closed', 'lasso_fill'):
                raise ValueError("Invalid legacy stroke geometry")
            for key in ('points', 'rawPoints', 'processedPoints'):
                if key != 'points' and not geometry.get(key):
                    continue
                values = geometry.get(key)
                minimum = 3 if geometry['geometryKind'] == 'lasso_fill' else 1
                if not isinstance(values, list) or len(values) < minimum:
                    raise ValueError("Legacy stroke has no usable points")
                points += len(values)
                for point in values:
                    if not isinstance(point, dict) or 'u' not in point or 'v' not in point:
                        raise ValueError("Legacy brush points need u and v")
                    point['u'] = number(point['u'], 0, -1e6, 1e6) % 1
                    point['v'] = number(point['v'], 0, 0, 1)
            for key, default, low, high in (
                ('size', 1, 1, 4096), ('radiusValue', 0, 0, .5), ('opacity', 1, 0, 1),
                ('hardness', .9, 0, 1), ('flow', 1, 0, 1), ('aspect', 1, .1, 10),
            ):
                stroke[key] = number(stroke.get(key), default, low, high)
            if stroke.get('spacing') is None or number(stroke['spacing'], 0, -1e6, 1e6) <= 0:
                stroke.pop('spacing', None)
            else:
                stroke['spacing'] = number(stroke['spacing'], .2, 0, 1e6)
            if stroke.get('color') is not None:
                if not isinstance(stroke['color'], dict):
                    raise ValueError("Legacy brush color must be an object")
                stroke['color'] = {k: number(stroke['color'].get(k), 1 if k == 'a' else 0, 0, 1) for k in 'rgba'}
            angle = stroke.get('angle') or {}
            if not isinstance(angle, dict):
                raise ValueError("Legacy brush angle must be an object")
            stroke['angle'] = {'kind': angle.get('kind', 'fixed'), 'value': number(angle.get('value'), 0, -1e6, 1e6)}
    if count > 512 or points > 49_152:
        raise ValueError("Legacy painting exceeds the stroke or point limit")
    groups = result.setdefault('groups', [])
    rasters = result.setdefault('raster_objects', [])
    if not isinstance(groups, list) or len(groups) > 512 or not isinstance(rasters, list) or len(rasters) > 128:
        raise ValueError("Legacy painting exceeds the layer limit")
    for index, group in enumerate(groups):
        identity = (group.get('actionGroupId') or group.get('id')) if isinstance(group, dict) else None
        if not isinstance(identity, str) or not identity or len(identity) > 256:
            raise ValueError("Legacy paint group requires an identity")
        group['z_index'] = math.floor(number(group.get('z_index', group.get('zIndex')), index, 0, 1e9) + .5)
    raster_pixels = 0
    for raster in rasters:
        if not isinstance(raster, dict) or raster.get('layerKind', 'paint') not in ('paint', 'mask'):
            raise ValueError("Invalid legacy raster layer")
        image = raster_image(raster)
        raster_pixels += image.width * image.height
        bbox = raster.get('bbox', {})
        if not isinstance(bbox, dict) or not isinstance(raster.get('transform', {}), dict):
            raise ValueError("Legacy raster box and transform must be objects")
        for key in ('u0', 'v0', 'u1', 'v1'):
            if key not in bbox:
                raise ValueError("Legacy raster requires a bounding box")
            bbox[key] = number(bbox[key], 0, -1e6, 1e6)
        if not 0 < bbox['u1'] - bbox['u0'] <= 1 or not 0 < bbox['v1'] - bbox['v0'] <= 1:
            raise ValueError("Legacy raster box must have positive size within one panorama")
        transform = raster.setdefault('transform', {})
        for key, default, low, high in (('du', 0, -1e6, 1e6), ('dv', 0, -1e6, 1e6), ('rot_deg', 0, -1e6, 1e6), ('scale', 1, .01, 100)):
            transform[key] = number(transform.get(key), default, low, high)
        raster['z_index'] = number(raster.get('z_index', raster.get('zIndex')), 0, 0, 1e9)
    if raster_pixels > 16_777_216:
        raise ValueError("Legacy paint rasters exceed 16 megapixels")
    return result


def raster_image(raster):
    url = raster.get('rasterDataUrl', '')
    if not isinstance(url, str) or not url.startswith('data:image/png;base64,'):
        raise ValueError("Legacy paint rasters require an inline PNG")
    try:
        with Image.open(io.BytesIO(base64.b64decode(url.split(',', 1)[1], validate=True))) as image:
            if image.format != 'PNG' or image.width * image.height > 4_194_304:
                raise ValueError("Legacy paint raster exceeds 4 megapixels")
            return image.convert('RGBA')
    except (OSError, ValueError, Image.DecompressionBombError):
        raise ValueError("Invalid or oversized legacy paint PNG") from None


def raster_layer(item, width, height):
    source = pano.rgba(raster_image(item))
    bbox, transform = item['bbox'], item['transform']
    bw, bh = max(1, (bbox['u1'] - bbox['u0']) * width), max(1, (bbox['v1'] - bbox['v0']) * height)
    cx = (bbox['u0'] * width + bw / 2 + transform['du'] * width) % width
    cy = bbox['v0'] * height + bh / 2 + transform['dv'] * height
    angle = math.radians(transform['rot_deg'])
    cosine, sine = math.cos(angle), math.sin(angle)
    aspect = height * 2 / width
    result = np.zeros((height, width, 4), dtype=np.float32)
    for start in range(0, height, 64):
        stop = min(start + 64, height)
        dy = np.arange(start, stop)[:, None] + .5 - cy
        for turn in (-width, 0, width):
            dx = np.arange(width)[None, :] + .5 - cx - turn
            u = (cosine * dx + sine / aspect * dy) / transform['scale'] / bw + .5
            v = (-sine * aspect * dx + cosine * dy) / transform['scale'] / bh + .5
            patch = pano.sample(source, u * source.shape[1] - .5, v * source.shape[0] - .5)
            patch *= ((u >= 0) & (u <= 1) & (v >= 0) & (v <= 1))[..., None]
            result[start:stop] *= 1 - patch[..., 3:4]
            result[start:stop] += patch
    return result


def resize(data, width, height):
    return np.stack([np.asarray(Image.fromarray(data[..., i]).resize((width, height), Image.Resampling.BILINEAR))
                     for i in range(data.shape[-1])], axis=-1)


class Import(pano.Model):
    state: dict
    bindings: dict[str, int] = pano.Field(default_factory=dict)
    geometry_bindings: dict[str, str] = pano.Field(default_factory=dict, max_length=64)
    depth_bindings: dict[str, list[str]] = pano.Field(default_factory=dict, max_length=64)
    background: int | None = pano.Field(None, gt=0)
    coverage: int = pano.Field(360)
    width: int = pano.Field(2048, ge=32, le=8192)
    megapixels: float = pano.Field(1, ge=.001, le=8)
    title: str = pano.Field('Imported panorama', min_length=1, max_length=100)


def import_scene(body, sizes=None):
    state = body.state
    validate_document(state)
    if state.get('version') == 2:
        return import_studio_scene(body)
    if state.get('version', 1) != 1:
        raise ValueError("This importer requires a legacy version 1 still-image state")
    if state.get('projection_model', 'pinhole_rectilinear') != 'pinhole_rectilinear':
        raise ValueError("Unsupported legacy projection")
    if any(not isinstance(v, int) or isinstance(v, bool) or v <= 0 for v in body.bindings.values()):
        raise ValueError("Legacy asset bindings must name managed image IDs")
    for key in ('stickers', 'shots'):
        value = state.get(key, [])
        if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
            raise ValueError(f"Legacy {key} must be a list of objects")
    for key in ('assets', 'pose', 'painting_layer'):
        if state.get(key) is not None and not isinstance(state[key], dict):
            raise ValueError(f"Legacy {key} must be an object")
    payload = state.get('painting_layer') or {}
    cached_groups = payload.get('groups', [])
    if not isinstance(cached_groups, list) or any(not isinstance(group, dict) for group in cached_groups):
        raise ValueError("Legacy cached groups must be a list of objects")
    if any(group.get('image') and (not isinstance(group.get('actionGroupId'), str) or not group['actionGroupId'])
           for group in cached_groups):
        raise ValueError("Legacy cached group requires a text identity")

    def camera(item, shot=False):
        hfov = number(item.get('hFOV_deg'), 90 if shot else 30, .1, 179)
        vfov = number(item.get('vFOV_deg'), 60 if shot else 30, .1, 179)
        aspect = math.tan(math.radians(hfov) / 2) / math.tan(math.radians(vfov) / 2)
        height = math.sqrt(body.megapixels * 1_000_000 / aspect)
        width = height * aspect
        return pano.Camera(yaw=(number(item.get('yaw_deg'), 0, -1e9, 1e9) + 180) % 360 - 180,
                           pitch=number(item.get('pitch_deg'), 0, -90, 90),
                           roll=(number(item.get('roll_deg' if shot else 'rot_deg'), 0, -1e9, 1e9) + 180) % 360 - 180,
                           hfov=hfov, vfov=vfov, sampling='legacy',
                           width=max(16, min(4096, round(width / 8) * 8)),
                           height=max(16, min(4096, round(height / 8) * 8)))

    if state.get('kind') == 'pano_sticker_state':
        if 'sticker_image' not in body.bindings:
            raise ValueError("Upload and bind sticker_image for the saved capture geometry")
        pose = dict(state.get('pose') or {})
        size = (sizes or {}).get(body.bindings['sticker_image'], (1, 1))
        aspect = number(state.get('source_aspect'), size[0] / size[1], .001, 1000)
        hfov = number(pose.get('hFOV_deg'), 30, .1, 179)
        pose['vFOV_deg'] = math.degrees(2 * math.atan(math.tan(math.radians(hfov) / 2) / aspect))
        pose['rot_deg'] = pose.get('roll_deg', 0)
        return pano.Scene(title=body.title, coverage=body.coverage, width=body.width, background=body.background,
                          stickers=[pano.Sticker(id='legacy-capture', asset=body.bindings['sticker_image'], camera=camera(pose))],
                          legacy=pano.Legacy(source=state))
    if state.get('kind'):
        raise ValueError("Unknown legacy state kind")

    asset_ids = set(state.get('assets') or {})
    asset_ids.update(str(item.get('asset_id', '')) for item in state.get('stickers', [])
                     if item.get('source_kind') != 'external_image')
    stickers = []
    for index, item in enumerate(state.get('stickers', [])):
        if item.get('space', 'sky') != 'sky' or item.get('keyframes'):
            raise ValueError("World-space and animated stickers are outside the still-image importer")
        external = item.get('source_kind') == 'external_image'
        slot = str(item.get('slot_key') or '').strip() or '1'
        key = f'sticker_image_{slot}' if external else str(item.get('asset_id', ''))
        if external and key in asset_ids:
            raise ValueError("Legacy external image binding collides with an asset ID")
        if key not in body.bindings:
            raise ValueError(f"Upload and bind legacy asset {key!r}")
        if external:
            size = (sizes or {}).get(body.bindings[key])
            if not size:
                raise ValueError("Legacy external images require bound image dimensions")
            hfov = number(item.get('hFOV_deg'), 30, .1, 179)
            item = {**item, 'vFOV_deg': math.degrees(2 * math.atan(math.tan(math.radians(hfov) / 2) * size[1] / size[0]))}
        stickers.append(pano.Sticker(id=str(item.get('id', f'legacy-{index}')), asset=body.bindings[key],
                                     camera=camera(item), crop=pano.Crop.model_validate(item.get('crop') or {}),
                                     visible=item.get('visible', True), opacity=number(item.get('opacity'), 1, 0, 1),
                                     order=int(number(item.get('z_index'), 0, -1e9, 1e9))))
    shots = [camera(shot, True) for shot in state.get('shots', [])]
    layers = {}
    required = [key for key in ('paint', 'mask') if payload.get(key)]
    required += ['group:' + group['actionGroupId'] for group in cached_groups if group.get('image')]
    for key in required:
        binding = 'painting:' + key
        if binding in asset_ids:
            raise ValueError("Legacy paint binding collides with an asset ID")
        if binding not in body.bindings:
            raise ValueError(f"Upload and bind {binding}")
        layers[key] = body.bindings[binding]
    legacy = pano.Legacy(source=state, painting=state.get('painting') or {}, shots=shots, layers=layers)
    color = str(state.get('bg_color', '#00ff00')).removeprefix('#')
    if len(color) == 3:
        color = ''.join(c * 2 for c in color)
    return pano.Scene(title=body.title, coverage=body.coverage, width=body.width, background=body.background,
                      background_color='#' + color, stickers=stickers, legacy=legacy,
                      camera=shots[0] if shots else pano.Camera())


def import_studio_scene(body):
    state = body.state
    tracks = {}

    def import_track(target, item, names):
        lanes = {}
        for name in names:
            lane_data = item.get(name) or {}
            keys = lane_data.get("keyframes") if isinstance(lane_data, dict) else None
            if keys:
                lanes[name] = [pano.Keyframe.model_validate(key) for key in keys]
        clip = item.get("clip") or {}
        if lanes or any(clip.get(k) for k in ("start", "in", "duration")):
            tracks[target] = pano.Track(lanes=lanes, clip=pano.Clip(start=clip.get("start", 0),
                                        trim=clip.get("in", 0), duration=clip.get("duration")))

    def lane(item, key, default):
        track = item.get(key) or {}
        keys = track.get("keyframes", [])
        return keys[0]["value"] if keys else track.get("value", default)

    def rotation(item, field="rotation"):
        angles = lane(item, field, {})
        return tuple((angles.get(k, 0) + 180) % 360 - 180 for k in ("yaw_deg", "pitch_deg", "roll_deg"))

    cam = state.get("camera") or {}
    import_track("camera", cam, ("position", "rotation", "fov", "curve"))
    import_track("background", state.get("background") or {}, ())
    projection = cam.get("projection", "perspective" if cam else "erp")
    erp_range = cam.get("erp_range", 360)
    aspect = erp_range / 180 if projection == "erp" else number(cam.get("aspect"), 1, 1/2048, 2048)
    # Panorama Studio counts a megapixel as 1024² and rounds the ERP height first.
    h = math.sqrt(body.megapixels * 1024**2 / aspect)
    height = max(8, round(h / 8) * 8)
    width = height * int(aspect) if projection == "erp" else max(8, round(h * aspect / 8) * 8)
    yaw, pitch, roll = rotation(cam)
    camera = pano.Camera(position=lane(cam, "position", [0,0,0]), yaw=yaw, pitch=pitch, roll=roll,
                         projection=projection, erp_range=erp_range, hfov=lane(cam, "fov", 90), curve=lane(cam, "curve", 1),
                         width=width, height=height)
    sky, world = [], []
    if state.get("upstream"):
        raise ValueError("Bind the upstream scene through a linked Studio scene")
    items = state.get("stickers") or []
    if "scene" in body.geometry_bindings:
        items = [{"placement": "world", **(state.get("scene") or {}), "id": "scene"}, *items]
    for item in items:
        key = item["id"]
        common = dict(id=key, visible=item.get("visible", True), opacity=lane(item, "opacity", 1),
                      crop=pano.Crop.model_validate(item.get("crop") or {}))
        if item.get("placement") == "world":
            import_track("world:" + key, item, ("position", "rotation", "scale", "opacity", "lens"))
            lens = item.get("lens")
            if lens and ("keyframes" in lens or "value" in lens):
                lens = lane(item, "lens", None)
            animation = item.get("animation") or {}
            world.append(pano.WorldObject(**common, position=lane(item, "position", [0,0,0]), rotation=rotation(item),
                                          scale=lane(item, "scale", 1), geometry=body.geometry_bindings.get(key),
                                          depth_frames=body.depth_bindings.get(key, []),
                                          image=body.bindings.get(key),
                                          animation_clip=animation.get("clip"), animation_speed=animation.get("speed", 1),
                                          lens=pano.Lens(hfov=lens["hFOV_deg"], curve=lens["curve"]) if lens else None))
        else:
            import_track("sky:" + key, item, ("direction", "size", "roll", "curve", "opacity"))
            angles = rotation(item, "direction")
            size = lane(item, "size", {})
            sticker = pano.Camera(yaw=angles[0], pitch=angles[1], roll=lane(item, "roll", 0),
                                  hfov=size.get("hFOV_deg", 30), vfov=size.get("vFOV_deg", 30), curve=lane(item, "curve", 1))
            sky.append(pano.Sticker(**common, asset=body.bindings[key], camera=sticker, order=item.get("z_index", 0)))
    paint = state.get("painting") if state.get("painting_visible", True) else None
    layers = {k.removeprefix("painting:"): v for k, v in body.bindings.items() if k.startswith("painting:")}
    timing = state.get("timeline") or {}
    ends = [1]
    for track in tracks.values():
        offset = track.clip.start - track.clip.trim
        ends.extend(offset + key.frame + 1 for keys in track.lanes.values() for key in keys)
        if track.clip.duration:
            ends.append(track.clip.start + track.clip.duration)
    timeline = pano.Timeline(fps=timing.get("fps", 24), length=timing.get("length") or max(ends), tracks=tracks)
    return pano.Scene(title=body.title, coverage=body.coverage, width=body.width, background=body.background,
                      camera=camera, stickers=sorted(sky, key=lambda s: s.order), world=world, timeline=timeline,
                      legacy=pano.Legacy(source=state, painting=paint or {}, layers=layers) if paint or layers else None)


def render_erp(scene, images):
    width, height = scene.width, scene.width // 2
    painting = scene.legacy.painting
    def cached(key):
        asset = scene.legacy.layers.get(key)
        if asset is None:
            return None
        return pano.rgba(images[asset].resize((width, height), Image.Resampling.BILINEAR))
    strokes = painting['paint']['strokes']
    groups = painting['groups']
    overlay = np.zeros((height, width, 4), dtype=np.float32)
    entries = [(s.order, 'sticker', s) for s in scene.stickers]
    entries += [(g['z_index'], 'group', g) for g in groups]
    entries += [(r['z_index'], 'raster', r) for r in painting['raster_objects'] if r.get('layerKind', 'paint') == 'paint']
    for _, kind, item in sorted(entries, key=lambda entry: entry[0]):
        if kind == 'sticker':
            if not item.visible:
                continue
            source = (np.asarray(images[item.asset].convert('RGBA'), dtype=np.float32) / 255
                      if item.camera.sampling == 'legacy' else pano.rgba(images[item.asset]))
            for start in range(0, height, 64):
                stop = min(start + 64, height)
                rays = pano.erp_rays(width, height, 360, start, stop)
                patch = pano.project_sticker(source, rays, item.camera, item.crop) * item.opacity
                overlay[start:stop] *= 1 - patch[..., 3:4]
                overlay[start:stop] += patch
        else:
            if kind == 'raster':
                patch = raster_layer(item, width, height)
                overlay *= 1 - patch[..., 3:4]
                overlay += patch
                continue
            identity = item.get('actionGroupId') or item['id']
            selected = [s for s in strokes if s.get('actionGroupId') == identity or
                        (s['toolKind'] == 'eraser' and not s.get('actionGroupId'))]
            patch = cached('group:' + identity)
            if patch is None:
                patch = layer(selected, width, height)
            overlay *= 1 - patch[..., 3:4]
            overlay += patch
    identities = {g.get('actionGroupId') or g['id'] for g in groups}
    patch = cached('paint') if not entries else None
    if patch is None:
        patch = layer([s for s in strokes if s.get('actionGroupId') not in identities], width, height)
    overlay *= 1 - patch[..., 3:4]
    overlay += patch
    mask = np.zeros((height, width, 1), dtype=np.float32)
    mask_rasters = iter(sorted((r for r in painting['raster_objects'] if r.get('layerKind') == 'mask'), key=lambda r: r['z_index']))
    pending = next(mask_rasters, None)
    group_orders = {g.get('actionGroupId') or g['id']: g['z_index'] for g in groups}

    def mask_raster(item):
        alpha = raster_layer(item, width, height)[..., 3:4]
        mask[:] *= 1 - alpha
        mask[:] += alpha

    for index, stroke in enumerate(painting['mask']['strokes'], start=len(strokes)):
        order = group_orders.get(stroke.get('actionGroupId'), index)
        while pending is not None and pending['z_index'] < order:
            mask_raster(pending)
            pending = next(mask_rasters, None)
        layer([stroke], width, height, mask=True, initial=mask)
    while pending is not None:
        mask_raster(pending)
        pending = next(mask_rasters, None)
    cached_mask = cached('mask')
    if cached_mask is not None:
        mask = cached_mask[..., 3:4]
    if scene.coverage == 180:
        straight = overlay[:, width // 4:width * 3 // 4].copy()
        straight[..., :3] = np.divide(straight[..., :3], straight[..., 3:4], out=np.zeros_like(straight[..., :3]), where=straight[..., 3:4] > 0)
        overlay = pano.rgba(Image.fromarray((np.clip(straight, 0, 1) * 255).astype(np.uint8)).resize((width, scene.height), Image.Resampling.BILINEAR))
        mask_image = Image.fromarray((np.clip(mask[:, width // 4:width * 3 // 4, 0], 0, 1) * 255).astype(np.uint8))
        mask = np.asarray(mask_image.resize((width, scene.height), Image.Resampling.BILINEAR), dtype=np.float32)[..., None] / 255
    base = np.ones((scene.height, width, 4), dtype=np.float32)
    base[..., :3] = pano.color(scene.background_color)
    if scene.background:
        source = pano.rgba(images[scene.background])
        source = resize(source, width, scene.height)
        base *= 1 - source[..., 3:4]
        base += source
    base *= 1 - overlay[..., 3:4]
    base += overlay
    return (Image.fromarray(np.rint(np.clip(base, 0, 1) * 255).astype(np.uint8)),
            Image.fromarray(np.rint(np.clip(mask[..., 0], 0, 1) * 255).astype(np.uint8)))
