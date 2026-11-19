"""Native rendering of durable legacy ERP brush strokes.

Equations and stamp placement follow Panorama Stickers 6db991a7 (nomadoor, MIT).
This module has no upstream or ComfyUI runtime dependency.
"""

import math

import numpy as np
from PIL import Image, ImageDraw


def direction(u, v):
    lon, lat = (u - .5) * math.tau, (.5 - v) * math.pi
    return np.array([math.cos(lat) * math.sin(lon), math.sin(lat), math.cos(lat) * math.cos(lon)])


def short(delta):
    while delta > .5:
        delta -= 1
    while delta < -.5:
        delta += 1
    return delta


def path(points, radius, width, height):
    continuous = []
    for p in points:
        u = p['u'] if not continuous else continuous[-1][0] + short(p['u'] - continuous[-1][0] % 1)
        continuous.append((u, p['v']))
    result = continuous[:1]

    def midpoint(a, b, depth=0):
        if depth >= 16 or math.hypot((b[0] - a[0]) * width, (b[1] - a[1]) * height) < 1:
            return
        da, db = direction(*a), direction(*b)
        if np.linalg.norm(da - db) < 1e-12 or abs(float(da @ db) + 1) < 1e-12:
            return
        g = (da + db) / np.linalg.norm(da + db)
        u, v = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
        dm = direction(u, v)
        if math.atan2(np.linalg.norm(np.cross(dm, g)), dm @ g) <= radius / height * math.pi / 2:
            return
        lat = math.asin(np.clip(g[1], -1, 1))
        if abs(lat) < math.pi / 2 - 1e-9:
            u += short(math.atan2(g[0], g[2]) / math.tau + .5 - u % 1)
        point = (u, .5 - lat / math.pi)
        midpoint(a, point, depth + 1)
        if len(result) >= 65536:
            raise ValueError("Legacy stroke exceeds the path point limit")
        result.append(point)
        midpoint(point, b, depth + 1)

    for a, b in zip(continuous, continuous[1:]):
        midpoint(a, b)
        result.append(b)
    return result


def alpha(stroke, width, height):
    diameter = (stroke['radiusValue'] * 2 * width if stroke.get('radiusValue') else
                max(1, stroke.get('size', 1)) * max(1, min(width, height) / 512))
    radius = max(.5, max(1, round(diameter)) / 2)
    geometry = stroke['geometry']
    points = geometry.get('processedPoints') or geometry['points']
    closed = geometry['geometryKind'] == 'lasso_fill' and len(points) >= 3
    coords = path(points + ([points[0]] if closed else []), radius, width, height)
    if closed:
        image = Image.new('L', (width, height))
        draw = ImageDraw.Draw(image)
        for shift in (0, -1, 1):
            draw.polygon([((u + shift) * width, v * height) for u, v in coords[:-1]], fill=255)
        return np.asarray(image, dtype=np.float32) / 255
    result = np.zeros((height, width), dtype=np.float32)
    spacing = max(1, stroke.get('spacing', .15 if stroke['toolKind'] in ('brush', 'eraser') else .2) * radius * 2)
    positions = [(coords[0][0] * width, coords[0][1] * height)] if coords else []
    carried = 0
    for a, b in zip(coords, coords[1:]):
        ax, ay, bx, by = a[0] * width, a[1] * height, b[0] * width, b[1] * height
        distance = math.hypot(bx - ax, by - ay)
        if distance < 1e-6:
            continue
        step = spacing - carried
        while step <= distance + 1e-6:
            if len(positions) >= 200000:
                raise ValueError("Legacy stroke exceeds the brush stamp limit")
            positions.append((ax + (bx - ax) * step / distance, ay + (by - ay) * step / distance))
            step += spacing
        carried = distance - (step - spacing)
    chisel = stroke.get('stampKind') == 'chisel'
    aspect = max(1 if chisel else .1, stroke.get('aspect', 1))
    hardness, flow = stroke.get('hardness', .9), stroke.get('flow', 1)
    angle = stroke.get('angle', {})
    theta = angle.get('value', 0) if angle.get('kind', 'fixed') == 'fixed' else 0
    rx, ry = max(1, radius * aspect), max(1, radius)
    stamps = {}
    for x, y in positions:
        across, cosine = radius * aspect, math.cos((.5 - y / height) * math.pi)
        reach = width / 2 if across >= cosine * width / 2 else across / cosine
        stretch = max(.5, round(max(1, across) * reach / across * 2) / 2) / max(1, across)
        key = round(stretch, 4)
        if key not in stamps:
            hw = math.ceil((rx if abs(theta) <= 1e-6 else max(rx, ry)) * stretch + 1)
            hh = math.ceil((ry if abs(theta) <= 1e-6 else max(rx, ry)) + 1)
            if (2 * hw + 1) * (2 * hh + 1) > 4_194_304:
                raise ValueError("Legacy brush stamp exceeds the memory limit")
            yy, xx = np.mgrid[-hh:hh + 1, -hw:hw + 1].astype(np.float32)
            xx /= np.float32(stretch)
            xr, yr = xx * math.cos(theta) + yy * math.sin(theta), -xx * math.sin(theta) + yy * math.cos(theta)
            distance = (np.hypot(np.maximum(np.abs(xr) - max(0, rx - ry), 0), np.abs(yr)) / ry if chisel
                        else np.sqrt((xr / rx) ** 2 + (yr / ry) ** 2))
            stamps[key] = np.clip(np.where(distance <= hardness, 1, (1 - distance) / max(1e-6, 1 - hardness)), 0, 1) * flow
        stamp = stamps[key]
        top, left = math.floor(y) - stamp.shape[0] // 2, math.floor(x) - stamp.shape[1] // 2
        for offset in (0, -width, width):
            sx = left + offset
            x0, x1, y0, y1 = max(0, sx), min(width, sx + stamp.shape[1]), max(0, top), min(height, top + stamp.shape[0])
            if x0 < x1 and y0 < y1:
                patch = stamp[y0-top:y1-top, x0-sx:x1-sx]
                result[y0:y1, x0:x1] = patch + result[y0:y1, x0:x1] * (1 - patch)
        while len(stamps) > 128 or sum(value.nbytes for value in stamps.values()) > 16_777_216:
            stamps.pop(next(iter(stamps)))
    return result


def layer(strokes, width, height, mask=False, initial=None):
    result = np.zeros((height, width, 1 if mask else 4), dtype=np.float32) if initial is None else initial
    for stroke in strokes:
        coverage = alpha(stroke, width, height)[..., None]
        if stroke['toolKind'] == 'eraser':
            if mask:
                result *= 1 - coverage
            else:
                result[..., :3] *= (1 - coverage) ** 2  # Legacy erasure reduced straight RGB and alpha.
                result[..., 3:4] *= 1 - coverage
        else:
            color = stroke.get('color') or {}
            coverage *= stroke.get('opacity', 1) * (1 if mask else color.get('a', 1))
            result *= 1 - coverage
            if mask:
                result += coverage
            else:
                result[..., :3] += coverage * np.array([color.get(k, 0) for k in ('r', 'g', 'b')], dtype=np.float32)
                result[..., 3:4] += coverage
    return result
