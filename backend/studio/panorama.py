"""Still-image panorama geometry, in Studio's managed artifact coordinate system.

Camera axes and pixel centres follow Panorama Stickers 6db991a7ef077170ce51a2f32e29737678285183.
Images are sampled with premultiplied alpha so transparent sticker borders do not bleed.
"""

import math
from typing import Annotated, Literal

import numpy as np
from PIL import Image
from pydantic import BaseModel, ConfigDict, Field, model_validator


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


Vector = tuple[float, float, float]


class Camera(Model):
    projection: Literal["perspective", "erp"] = "perspective"
    erp_range: Literal[180, 360] = 360
    position: Vector = (0, 0, 0)
    yaw: float = Field(0, ge=-180, le=180)
    pitch: float = Field(0, ge=-90, le=90)
    roll: float = Field(0, ge=-180, le=180)
    hfov: float = Field(90, ge=.1, le=360)
    curve: float = Field(1, ge=0, le=1)
    vfov: float | None = Field(None, ge=.1, le=179)
    sampling: Literal["modern", "legacy"] = "modern"
    width: int = Field(768, ge=16, le=4096)
    height: int = Field(512, ge=16, le=4096)

    @model_validator(mode="after")
    def pixels(self):
        if self.hfov * self.curve > 179 or (self.curve != 1 and self.sampling == "legacy"):
            raise ValueError("The camera field of view exceeds its lens range or conflicts with legacy framing")
        if any(abs(v) > 1e6 for v in self.position):
            raise ValueError("Camera position exceeds the World coordinate range")
        if self.width * self.height > 8_388_608:
            raise ValueError("A camera frame must be at most 8 megapixels")
        return self


class Crop(Model):
    x0: float = Field(0, ge=0, le=1)
    y0: float = Field(0, ge=0, le=1)
    x1: float = Field(1, ge=0, le=1)
    y1: float = Field(1, ge=0, le=1)

    @model_validator(mode="after")
    def area(self):
        if self.x0 >= self.x1 or self.y0 >= self.y1:
            raise ValueError("Crop must have positive width and height")
        return self


class Sticker(Model):
    id: str = Field(min_length=1, max_length=64)
    asset: int = Field(gt=0)
    camera: Camera = Field(default_factory=Camera)
    opacity: float = Field(1, ge=0, le=1)
    visible: bool = True
    capture: str | None = Field(None, max_length=64)
    crop: Crop = Field(default_factory=Crop)
    order: int = 0


class Lens(Model):
    hfov: float = Field(90, ge=.1, le=360)
    curve: float = Field(1, ge=0, le=1)

    @model_validator(mode="after")
    def range(self):
        if self.hfov * self.curve > 179:
            raise ValueError("The field of view exceeds the lens range")
        return self


class WorldObject(Model):
    id: str = Field(min_length=1, max_length=64)
    image: int | None = Field(None, gt=0)
    geometry: str | None = Field(None, pattern=r"^[0-9a-f]{64}\.(glb|gltf|obj|stl|ply|splat|spz|ksplat|npz)$")
    depth_frames: list[Annotated[str, Field(pattern=r"^[0-9a-f]{64}\.npz$")]] = Field(default_factory=list, max_length=10_000)
    depth_times: list[Annotated[float, Field(ge=0)]] = Field(default_factory=list, max_length=10_001)
    depth_fps: float | None = Field(None, gt=0, le=1000)
    animation_clip: str | None = Field(None, min_length=1, max_length=256)
    animation_speed: float = Field(1, ge=.01, le=16)
    position: Vector = (0, 0, 0)
    rotation: Vector = (0, 0, 0)
    scale: float = Field(1, gt=0, le=1e6)
    opacity: float = Field(1, ge=0, le=1)
    visible: bool = True
    crop: Crop = Field(default_factory=Crop)
    lens: Lens | None = None

    @model_validator(mode="after")
    def source(self):
        if (self.image is None) == (self.geometry is None):
            raise ValueError("A World object requires one image or geometry asset")
        if self.lens and not self.image:
            raise ValueError("A World lens requires an image")
        if self.depth_frames and (not self.geometry or not self.geometry.endswith(".npz")):
            raise ValueError("A depth sequence must start with a depth grid")
        if self.animation_clip and (not self.geometry or not self.geometry.endswith((".glb", ".gltf"))):
            raise ValueError("Animation clips require glTF geometry")
        if self.depth_times and (len(self.depth_times) != 1 + len(self.depth_frames) or not self.depth_fps
                                 or self.depth_times != sorted(set(self.depth_times)) or self.depth_times[0] != 0):
            raise ValueError("Depth timestamps require one ordered presentation time per frame, starting at zero")
        if any(abs(v) > 1e6 for v in self.position):
            raise ValueError("Object position exceeds the World coordinate range")
        if any(abs(v) > limit for v, limit in zip(self.rotation, (180, 90, 180))):
            raise ValueError("World rotation exceeds the yaw, pitch or roll range")
        return self


class Point(Model):
    yaw: float = Field(ge=-180, le=180)
    pitch: float = Field(ge=-90, le=90)


class Stroke(Model):
    points: list[Point] = Field(min_length=1, max_length=2048)
    radius: float = Field(2, ge=0.05, le=45)
    color: str = Field("#ffffff", pattern=r"^#[0-9a-fA-F]{6}$")
    opacity: float = Field(1, ge=0, le=1)
    target: Literal["paint", "mask"] = "paint"
    erase: bool = False


class SeamSettings(Model):
    width: int = Field(64, ge=1, le=2048)
    offset: int = Field(0, ge=-8192, le=8192)
    blur: int = Field(10, ge=0, le=256)


class SceneInput(Model):
    id: str = Field(min_length=1, max_length=64)
    revision: int = Field(ge=1)
    snapshot: dict

    @model_validator(mode="after")
    def flat_snapshot(self):
        if self.snapshot.get("upstream") is not None:
            raise ValueError("An input snapshot must be resolved, without another input")
        self.snapshot = Scene.model_validate(self.snapshot).model_dump()
        return self


class Legacy(Model):
    node: Literal["stickers", "cutout", "studio"] = "stickers"
    source: dict = Field(default_factory=dict)
    painting: dict = Field(default_factory=dict)
    shots: list[Camera] = Field(default_factory=list, max_length=128)
    layers: dict[str, int] = Field(default_factory=dict)

    @model_validator(mode="after")
    def bounded(self):
        from studio.panorama_legacy import validate_painting, validate_document
        validate_document(self.source)
        self.painting = validate_painting(self.painting)
        if len(self.layers) > 514 or any(len(key) > 256 for key in self.layers):
            raise ValueError("Legacy cached layers exceed the binding limit")
        if any(isinstance(v, bool) or v <= 0 for v in self.layers.values()):
            raise ValueError("Legacy layers require managed image IDs")
        return self


class Keyframe(Model):
    frame: int = Field(ge=-10_000_000, le=10_000_000)
    value: float | Vector | dict[str, float]
    easing: Literal["auto", "hold"] | tuple[float, float, float, float] = (.42, 0, .58, 1)
    handles: dict[Literal["in", "out"], Vector] = Field(default_factory=dict)


class Clip(Model):
    start: int = Field(0, ge=-10_000_000, le=10_000_000)
    trim: int = Field(0, ge=0, le=10_000_000)
    duration: int | None = Field(None, ge=1, le=10_000_000)


class Track(Model):
    clip: Clip = Field(default_factory=Clip)
    lanes: dict[str, list[Keyframe]] = Field(default_factory=dict, max_length=6)


class Timeline(Model):
    fps: float = Field(24, ge=1, le=1000)
    length: int = Field(1, ge=1, le=10_000_000)
    frame: int = Field(0, ge=0)
    tracks: dict[str, Track] = Field(default_factory=dict, max_length=194)

    @model_validator(mode="after")
    def bounds(self):
        if self.frame >= self.length:
            raise ValueError("Playhead must be inside the timeline")
        if sum(len(keys) for track in self.tracks.values() for keys in track.lanes.values()) > 16_384:
            raise ValueError("Timeline exceeds 16384 keyframes")
        return self


class Scene(Model):
    title: str = Field("Panorama", min_length=1, max_length=100)
    coverage: Literal[180, 360] = 360
    width: int = Field(2048, ge=32, le=8192)
    background: int | None = Field(None, gt=0)
    background_color: str = Field("#202020", pattern=r"^#[0-9a-fA-F]{6}$")
    camera: Camera = Field(default_factory=Camera)
    stickers: list[Sticker] = Field(default_factory=list, max_length=128)
    world: list[WorldObject] = Field(default_factory=list, max_length=64)
    strokes: list[Stroke] = Field(default_factory=list, max_length=512)
    seam: SeamSettings = Field(default_factory=SeamSettings)
    upstream: SceneInput | None = None
    legacy: Legacy | None = None
    timeline: Timeline = Field(default_factory=Timeline)

    @property
    def height(self):
        return self.width // 2 if self.coverage == 360 else self.width

    @model_validator(mode="after")
    def dimensions(self):
        if self.width % 2 or self.width * self.height > 33_554_432:
            raise ValueError("Use an even width and at most 32 megapixels")
        if len({s.id for s in self.stickers}) != len(self.stickers):
            raise ValueError("Sticker IDs must be unique")
        if len({s.id for s in self.world}) != len(self.world):
            raise ValueError("World object IDs must be unique")
        if sum(len(s.points) for s in self.strokes) > 16_384:
            raise ValueError("A scene may contain at most 16384 brush points")
        from studio.panorama_timeline import validate_tracks
        validate_tracks(self)
        return self

    def assets(self):
        return (({self.background} if self.background else set()) | {s.asset for s in self.stickers}
                | {s.image for s in self.world if s.image}
                | (set(self.legacy.layers.values()) if self.legacy else set()))


def split_camera(camera):
    """Keep the still release's camera readable in its existing database column."""
    extras = {}
    for key, default in (("projection", "perspective"), ("erp_range", 360),
                         ("position", [0, 0, 0]), ("curve", 1)):
        value = camera.pop(key, default)
        if value != default:
            extras[key] = value
    if camera.get("hfov", 90) > 179:
        extras["hfov"], camera["hfov"] = camera["hfov"], 179
    return extras


def split_scene(document):
    extras = {}
    timeline = document.pop("timeline", None)
    if timeline and timeline != Timeline().model_dump(mode="json"):
        extras["timeline"] = timeline
    if world := document.pop("world", []):
        for obj in world:
            animation = {}
            for key, default in (("depth_frames", []), ("depth_times", []), ("depth_fps", None),
                                 ("animation_clip", None), ("animation_speed", 1)):
                value = obj.pop(key, default)
                if value != default:
                    animation[key] = value
            if animation:
                extras.setdefault("world_animation", {})[obj["id"]] = animation
        extras["world"] = world
    if fields := split_camera(document["camera"]):
        extras["camera"] = fields
    for sticker in document["stickers"]:
        if fields := split_camera(sticker["camera"]):
            extras.setdefault("stickers", {})[sticker["id"]] = fields
    for index, shot in enumerate((document.get("legacy") or {}).get("shots", [])):
        if fields := split_camera(shot):
            extras.setdefault("shots", {})[str(index)] = fields
    if source := document.get("upstream"):
        if fields := split_scene(source["snapshot"]):
            extras["upstream"] = {source["id"]: fields}
    return extras


def restore_camera(camera, fields):
    # The still editor can change the projected lens while World support is rolled back.
    if "hfov" in fields and camera.get("hfov") != 179:
        fields = {k: v for k, v in fields.items() if k != "hfov"}
    if camera.get("sampling") == "legacy":
        fields = {k: v for k, v in fields.items() if k not in ("curve", "hfov")}
    camera.update(fields)


def restore_scene(document, fields):
    if "timeline" in fields:
        document["timeline"] = fields["timeline"]
    if "world" in fields:
        document["world"] = fields["world"]
        for obj in document["world"]:
            obj.update(fields.get("world_animation", {}).get(obj["id"], {}))
    restore_camera(document["camera"], fields.get("camera", {}))
    for sticker in document["stickers"]:
        restore_camera(sticker["camera"], fields.get("stickers", {}).get(sticker["id"], {}))
    for index, shot in enumerate((document.get("legacy") or {}).get("shots", [])):
        restore_camera(shot, fields.get("shots", {}).get(str(index), {}))
    if source := document.get("upstream"):
        restore_scene(source["snapshot"], fields.get("upstream", {}).get(source["id"], {}))
    return document


def inherit(base, local, upstream):
    """Apply local field overrides to a newer input; sticker identity survives reordering."""
    if local == base:
        return upstream
    if isinstance(base, dict) and isinstance(local, dict) and isinstance(upstream, dict):
        return {key: inherit(base.get(key), value, upstream.get(key)) if key in upstream else value
                for key, value in local.items()}
    if all(isinstance(value, list) for value in (base, local, upstream)):
        if all(isinstance(item, dict) and 'id' in item for value in (base, local, upstream) for item in value):
            before, ours, theirs = ({item['id']: item for item in value} for value in (base, local, upstream))
            order = list(theirs) if list(ours) == list(before) else list(ours)
            order += [key for key in theirs if key not in order and key not in before]
            order += [key for key in ours if key not in order and key not in before]
            return [inherit(before[key], ours[key], theirs[key]) if key in before and key in theirs else ours.get(key, theirs.get(key))
                    for key in order if key not in before or (key in ours and key in theirs)]
        if local[:len(base)] == base:
            return upstream + local[len(base):]
    return local


def basis(camera: Camera) -> np.ndarray:
    """Columns are right, up, forward; positive roll is clockwise in the image."""
    yaw, pitch, roll = np.radians([camera.yaw, camera.pitch, camera.roll])
    cy, sy, cp, sp, cr, sr = np.cos(yaw), np.sin(yaw), np.cos(pitch), np.sin(pitch), np.cos(roll), np.sin(roll)
    return np.array([[cy * cr - sy * sp * sr, -cy * sr - sy * sp * cr, sy * cp],
                     [cp * sr, cp * cr, sp],
                     [-sy * cr - cy * sp * sr, sy * sr - cy * sp * cr, cy * cp]], dtype=np.float32)


def frame_rays(camera: Camera, start: int, stop: int) -> np.ndarray:
    if camera.projection == "erp":
        return erp_rays(camera.width, camera.height, camera.erp_range, start, stop) @ basis(camera).T
    if camera.curve != 1:
        half = math.radians(camera.hfov) / 2
        focal = camera.width / (2 * (math.tan(camera.curve * half) / camera.curve if camera.curve else half))
        vhalf = math.radians(camera.vfov) / 2 if camera.vfov else None
        fy = camera.height / (2 * (math.tan(camera.curve*vhalf)/camera.curve if camera.curve else vhalf)) if vhalf else focal
        x, y = np.meshgrid((np.arange(camera.width) + .5 - camera.width / 2) / focal,
                           (camera.height / 2 - np.arange(start, stop) - .5) / fy)
        radius = np.hypot(x, y)
        theta = np.arctan(camera.curve * radius) / camera.curve if camera.curve else radius
        factor = np.divide(np.sin(theta), radius, out=np.ones_like(radius), where=radius > 0)
        rays = np.stack((x * factor, y * factor, np.cos(theta)), axis=-1).astype(np.float32)
        rays[theta > math.pi] = 0
        return rays @ basis(camera).T
    tangent = math.tan(math.radians(camera.hfov) / 2)
    vertical = math.tan(math.radians(camera.vfov) / 2) if camera.vfov is not None else tangent * camera.height / camera.width
    x = (2 * (np.arange(camera.width, dtype=np.float32) + .5) / camera.width - 1) * tangent
    y = (1 - 2 * (np.arange(start, stop, dtype=np.float32) + .5) / camera.height) * vertical
    xx, yy = np.broadcast_arrays(x[None, :], y[:, None])
    rays = np.stack((xx, yy, np.ones_like(xx)), axis=-1)
    rays /= np.linalg.norm(rays, axis=-1, keepdims=True)
    return rays @ basis(camera).T


def erp_rays(width: int, height: int, coverage: int, start: int, stop: int) -> np.ndarray:
    longitude = ((np.arange(width, dtype=np.float32) + .5) / width - .5) * math.radians(coverage)
    latitude = (.5 - (np.arange(start, stop, dtype=np.float32) + .5) / height) * math.pi
    lon, lat = np.broadcast_arrays(longitude[None, :], latitude[:, None])
    return np.stack((np.sin(lon) * np.cos(lat), np.sin(lat), np.cos(lon) * np.cos(lat)), axis=-1)


def rgba(image: Image.Image) -> np.ndarray:
    data = np.asarray(image.convert("RGBA"), dtype=np.float32) / 255
    data[..., :3] *= data[..., 3:4]
    return data


def sample(data: np.ndarray, x: np.ndarray, y: np.ndarray, wrap=False) -> np.ndarray:
    h, w = data.shape[:2]
    x = np.mod(x.astype(np.float64), w) if wrap else np.clip(x, 0, w - 1)
    if wrap:
        x = np.where(x >= w, 0, x)  # A negative subpixel epsilon can round its remainder to w.
    y = np.clip(y, 0, h - 1)
    x0, y0 = np.floor(x).astype(int), np.floor(y).astype(int)
    x1 = (x0 + 1) % w if wrap else np.minimum(x0 + 1, w - 1)
    y1 = np.minimum(y0 + 1, h - 1)
    fx, fy = (x - x0)[..., None], (y - y0)[..., None]
    return (data[y0, x0] * (1 - fx) + data[y0, x1] * fx) * (1 - fy) + (data[y1, x0] * (1 - fx) + data[y1, x1] * fx) * fy


def project_erp(data: np.ndarray, rays: np.ndarray, coverage: int, offset: float = -.5) -> np.ndarray:
    lon, lat = np.arctan2(rays[..., 0], rays[..., 2]), np.arcsin(np.clip(rays[..., 1], -1, 1))
    x = (lon / math.radians(coverage) + .5) * data.shape[1] + offset
    y = (.5 - lat / math.pi) * data.shape[0] + offset
    result = sample(data, x, y, wrap=coverage == 360)
    if coverage == 180:
        result *= (np.abs(lon) <= math.pi / 2)[..., None]
    return result


def project_sticker(data: np.ndarray, rays: np.ndarray, camera: Camera, crop: Crop | None = None) -> np.ndarray:
    local = rays @ basis(camera)
    if camera.projection == "erp":
        return project_erp(data, local, camera.erp_range)
    half = math.radians(camera.hfov) / 2
    if camera.curve == 1:
        z = np.maximum(local[..., 2], 1e-8)
        tx = math.tan(half)
        u = local[..., 0] / z / tx
        ty = math.tan(math.radians(camera.vfov) / 2) if camera.vfov is not None else tx * camera.height / camera.width
        v = -local[..., 1] / z / ty
        valid = local[..., 2] > 0
    else:
        lateral = np.hypot(local[..., 0], local[..., 1])
        theta = np.arctan2(lateral, local[..., 2])
        valid = theta * camera.curve < math.pi / 2
        radius = np.tan(theta * camera.curve) / math.tan(half * camera.curve) if camera.curve else theta / half
        ratio = np.divide(radius, lateral, out=np.zeros_like(radius), where=lateral > 1e-8)
        aspect = camera.width / camera.height
        if camera.vfov:
            vertical = math.radians(camera.vfov)/2
            aspect = math.tan(half*camera.curve) / math.tan(vertical*camera.curve) if camera.curve else half/vertical
        u, v = local[..., 0] * ratio, -local[..., 1] * ratio * aspect
    valid &= (np.abs(u) <= 1) & (np.abs(v) <= 1)
    crop = crop or Crop()
    u = crop.x0 + (u + 1) * (crop.x1 - crop.x0) / 2
    v = crop.y0 + (v + 1) * (crop.y1 - crop.y0) / 2
    if camera.sampling == "legacy":
        # Legacy Stickers interpolated straight alpha between the endpoint texels.
        result = sample(data, u * (data.shape[1] - 1), v * (data.shape[0] - 1))
        result[..., :3] *= result[..., 3:4]
        return result * valid[..., None]
    return sample(data, u * data.shape[1] - .5, v * data.shape[0] - .5) * valid[..., None]


def color(value: str) -> np.ndarray:
    return np.array([int(value[i:i + 2], 16) / 255 for i in (1, 3, 5)], dtype=np.float32)


def brush_hit(rays: np.ndarray, stroke: Stroke) -> np.ndarray:
    angles = np.radians([[p.yaw, p.pitch] for p in stroke.points])
    yaw, pitch = angles.T
    axes = np.stack((np.sin(yaw) * np.cos(pitch), np.sin(pitch), np.cos(yaw) * np.cos(pitch)), axis=-1)
    hit = np.zeros(rays.shape[:2], dtype=bool)
    radius = math.radians(stroke.radius)
    for i, axis in enumerate(axes):
        hit |= rays @ axis >= math.cos(radius)
        if not i:
            continue
        previous = axes[i - 1]
        normal = np.cross(previous, axis)
        length = np.linalg.norm(normal)
        if length < 1e-8:
            continue
        normal /= length
        tangent = np.cross(normal, previous)
        along = np.arctan2(rays @ tangent, rays @ previous)
        arc = math.atan2(length, previous @ axis)
        hit |= (along >= 0) & (along <= arc) & (np.abs(rays @ normal) <= math.sin(radius))
    return hit


def render(scene: Scene, images: dict[int, Image.Image], camera: Camera | None = None,
           initial_mask: Image.Image | None = None, geometry=None, strip_rows=64) -> tuple[Image.Image, Image.Image]:
    """Render in bounded row strips; mask white means selected for editing."""
    if scene.world:
        from studio.panorama_world import composite
        sky, mask = render(scene.model_copy(update={"world": []}), images, camera, initial_mask, strip_rows=strip_rows)
        return composite(scene, images, geometry or {}, camera, sky, mask, strip_rows)
    if camera and camera.sampling == "legacy":
        erp, selected = render(scene, images, strip_rows=strip_rows)
        sources = [rgba(erp), np.asarray(selected, dtype=np.float32)[..., None] / 255]
        results = [np.empty((camera.height, camera.width, data.shape[-1]), dtype=np.uint8) for data in sources]
        for start in range(0, camera.height, strip_rows):
            stop = min(camera.height, start + strip_rows)
            rays = frame_rays(camera, start, stop)
            for data, result in zip(sources, results):
                result[start:stop] = np.rint(np.clip(project_erp(data, rays, scene.coverage, offset=0), 0, 1) * 255).astype(np.uint8)
        return Image.fromarray(results[0]), Image.fromarray(results[1][..., 0])
    if scene.legacy:
        from studio.panorama_legacy import render_erp
        erp, selected = render_erp(scene, images)
        flat = scene.model_copy(update={"legacy": None, "background": -1, "stickers": []})
        return render(flat, {-1: erp}, camera, initial_mask=selected, strip_rows=strip_rows)
    width, height = (camera.width, camera.height) if camera else (scene.width, scene.height)
    output = np.empty((height, width, 4), dtype=np.uint8)
    mask = np.zeros((height, width), dtype=np.uint8)
    initial = np.asarray(initial_mask, dtype=np.float32)[..., None] / 255 if initial_mask is not None else None
    sources = {id: rgba(image) for id, image in images.items()}
    legacy_sources = {s.asset: np.asarray(images[s.asset].convert("RGBA"), dtype=np.float32) / 255
                      for s in scene.stickers if s.camera.sampling == "legacy"}
    for start in range(0, height, strip_rows):
        stop = min(start + strip_rows, height)
        rays = frame_rays(camera, start, stop) if camera else erp_rays(width, height, scene.coverage, start, stop)
        dst = np.ones((*rays.shape[:2], 4), dtype=np.float32)
        dst[..., :3] = color(scene.background_color)
        if scene.background:
            src = project_erp(sources[scene.background], rays, scene.coverage)
            dst = src + dst * (1 - src[..., 3:4])
        selected = (project_erp(initial, rays, scene.coverage)[..., 0]
                    if initial is not None else np.zeros(rays.shape[:2], dtype=np.float32))
        for sticker in scene.stickers:
            if sticker.visible:
                source = legacy_sources[sticker.asset] if sticker.camera.sampling == "legacy" else sources[sticker.asset]
                src = project_sticker(source, rays, sticker.camera, sticker.crop) * sticker.opacity
                dst = src + dst * (1 - src[..., 3:4])
        paint = np.zeros_like(dst)
        for stroke in scene.strokes:
            hit = brush_hit(rays, stroke)
            alpha = hit.astype(np.float32) * stroke.opacity
            if stroke.target == "mask":
                selected = selected * (1 - alpha) if stroke.erase else alpha + selected * (1 - alpha)
            elif stroke.erase:
                paint *= 1 - alpha[..., None]
            else:
                paint *= 1 - alpha[..., None]
                paint[..., :3] += alpha[..., None] * color(stroke.color)
                paint[..., 3] += alpha
        dst = paint + dst * (1 - paint[..., 3:4])
        if camera and camera.curve != 1:
            outside = ~rays.any(axis=-1)
            dst[outside] = [*color(scene.background_color), 1]
            selected[outside] = 0
        output[start:stop] = np.rint(np.clip(dst, 0, 1) * 255).astype(np.uint8)
        mask[start:stop] = np.rint(selected * 255).astype(np.uint8)
    return Image.fromarray(output), Image.fromarray(mask)


def seam_prepare(image: Image.Image, width: int, offset: int, blur: int) -> tuple[Image.Image, Image.Image, Image.Image, int]:
    """Pinned upstream seam band and finite Gaussian kernel, including odd widths."""
    data = np.asarray(image)
    w, h = image.size
    if not 1 <= width <= w or not 0 <= blur <= 256:
        raise ValueError("Seam width must fit the image; blur must be between 0 and 256")
    offset = 0 if width == w else max(width // 2 - (w + 1) // 2, min(offset, w // 2 - (width + 1) // 2))
    shift = w - (w // 2 - offset)
    band = ((np.arange(w) >= shift - width // 2) & (np.arange(w) < shift + (width + 1) // 2)).astype(np.float32)
    if width == w:
        band[:] = 1
    blurred = band
    if blur:
        coords = np.arange(-blur, blur + 1, dtype=np.float32)
        kernel = np.exp(-coords ** 2 / (2 * max(.5, blur / 3) ** 2))
        blurred = np.convolve(np.pad(band, blur, mode="edge"), kernel / kernel.sum(), mode="valid")
    masks = [Image.fromarray(np.broadcast_to(np.rint(v * 255).astype(np.uint8), (h, w)).copy()) for v in (band, blurred)]
    return Image.fromarray(np.roll(data, shift, axis=1)), *masks, shift
