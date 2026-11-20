"""Resolve managed media and sample geometry and textures at a common timeline time."""

import json
from bisect import bisect_right
from contextlib import ExitStack

import cv2
from PIL import Image

from studio import panorama, panorama_world as world
from studio.jobs.store import Artifact
from studio.panorama_timeline import at_frame, local_frame


def validate_geometry(root, scene):
    primary = {obj.geometry for obj in scene.world if obj.geometry}
    if sum(world.asset_path(root, name).stat().st_size for name in primary) > 4 * world.LIMIT:
        raise ValueError("Scene geometry exceeds 512 MiB")
    for name in {name for obj in scene.world for name in obj.depth_frames}:
        world.asset_path(root, name)


def sources(store, root, scene):
    def lookup(asset):
        row = store.get(Artifact, asset)
        if row is None or row.kind not in {"image", "video", "mask"}:
            raise ValueError(f"Media artifact {asset} is unavailable")
        path = (root / row.path).resolve()
        if not path.is_relative_to(root.resolve() / "outputs") or not path.is_file():
            raise ValueError(f"Media artifact {asset} is missing")
        return row, path

    rows = {asset: lookup(asset) for asset in scene.assets()}
    selections = {}
    for sticker in scene.stickers:
        row, _ = rows[sticker.asset]
        if sticker.capture and row.pipeline == "panorama.edit":
            params = json.loads(row.request_json)
            if params.get("capture_id") == sticker.capture and params.get("mask") is not None:
                selections[sticker.id] = lookup(params["mask"])[1]
    return rows, selections


class VideoReader:
    """Hold only the current and following presentation frames of one placed video."""

    def __init__(self, path, stack):
        self.capture = cv2.VideoCapture(str(path), cv2.CAP_FFMPEG, [cv2.CAP_PROP_N_THREADS, 1])
        stack.callback(self.capture.release)
        self.rate = self.capture.get(cv2.CAP_PROP_FPS)
        if not self.capture.isOpened() or self.rate <= 0:
            raise ValueError("The video decoder could not open the source")
        self.current = None
        self.following = self.read()
        if self.following is None:
            raise ValueError("The video contains no readable frames")

    def read(self):
        ok, pixels = self.capture.read()
        if ok:
            return self.capture.get(cv2.CAP_PROP_POS_MSEC) / 1000, Image.fromarray(cv2.cvtColor(pixels, cv2.COLOR_BGR2RGB))
        return None

    def sample(self, seconds):
        if seconds < 0:
            return None
        last = self.current[0] if self.current else 0
        if seconds < last or seconds - last > 2 and self.following is not None:
            # Start before the requested PTS, including clips with gaps between frames.
            margin = 1.0
            while True:
                start = max(0, seconds - margin)
                if not self.capture.set(cv2.CAP_PROP_POS_MSEC, start * 1000):
                    raise ValueError("Video decoder could not seek to the requested frame")
                self.current, self.following = None, self.read()
                if not start or self.following is not None and self.following[0] <= seconds:
                    break
                margin *= 2
        while self.following is not None and self.following[0] <= seconds + 1e-7:
            self.current, self.following = self.following, self.read()
        if self.current is None or (self.following is None and seconds >= self.current[0] + 1 / self.rate - 1e-7):
            return None
        return self.current[1]


class SceneFrames(ExitStack):
    def __init__(self, scene, root, assets):
        super().__init__()
        self.scene, self.root = scene, root
        self.rows, self.selections = assets
        self.stills, self.readers, self.geometry = {}, {}, {}

    def image(self, asset, target, frame, selection=None):
        row, path = self.rows[asset]
        if row.kind == "video":
            if target not in self.readers:
                self.readers[target] = VideoReader(path, self)
            local = local_frame(self.scene.timeline, target, frame)
            return self.readers[target].sample(local / self.scene.timeline.fps)
        key = (asset, selection)
        if key not in self.stills:
            with Image.open(path) as image:
                result = image.convert("RGBA")
            if selection:
                with Image.open(selection) as mask:
                    support = mask.convert("L").resize(result.size, Image.Resampling.BILINEAR)
                result.paste((0, 0, 0, 0), mask=support.point(lambda v: 255 if v == 0 else 0))
            self.stills[key] = result
        return self.stills[key]

    def render(self, frame, camera_view=True, preview=False, strip_rows=64):
        scene = at_frame(self.scene, frame)
        images = {}
        def bind(asset, target, selection=None):
            if asset is None:
                return None
            image = self.image(asset, target, frame, selection)
            if image is None:
                return None
            # Independently trimmed instances of the same video can show different frames.
            key = -len(images) - 2
            images[key] = image
            return key

        background = bind(scene.background, "background")
        stickers, objects = [], []
        for obj in scene.stickers:
            asset = bind(obj.asset, "sky:" + obj.id, self.selections.get(obj.id))
            if asset is not None:
                stickers.append(obj.model_copy(update={"asset": asset}))
        used_geometry, posed_geometry = {}, {}
        for obj in scene.world:
            if not obj.visible:
                continue
            if obj.image:
                image = bind(obj.image, "world:" + obj.id)
                if image is None:
                    continue
                obj = obj.model_copy(update={"image": image})
            elif obj.geometry:
                name = obj.geometry
                if obj.depth_frames or obj.depth_times:
                    index = local_frame(scene.timeline, "world:" + obj.id, frame)
                    if obj.depth_times:
                        seconds = index / scene.timeline.fps
                        if seconds >= obj.depth_times[-1] + 1 / obj.depth_fps - 1e-7:
                            continue
                        index = bisect_right(obj.depth_times, seconds + 1e-7) - 1
                    if index < 0 or index > len(obj.depth_frames):
                        continue
                    if index:
                        name = obj.depth_frames[index - 1]
                        obj = obj.model_copy(update={"geometry": name})
                if name not in used_geometry:
                    if name not in self.geometry:
                        path = world.asset_path(self.root, name)
                        self.geometry[name] = world.load_asset(path.suffix, path.read_bytes())
                    used_geometry[name] = self.geometry[name]
                geometry = used_geometry[name]
                if hasattr(geometry, "sample"):
                    key = name + ":" + obj.id
                    seconds = local_frame(scene.timeline, "world:" + obj.id, frame) / scene.timeline.fps
                    posed_geometry[key] = geometry.sample(obj.animation_clip, obj.animation_speed, seconds)
                    obj = obj.model_copy(update={"geometry": key})
                else:
                    posed_geometry[name] = geometry
            objects.append(obj)
        self.geometry = used_geometry
        if scene.legacy:
            for asset in scene.legacy.layers.values():
                images[asset] = self.image(asset, "painting", frame)
        scene = scene.model_copy(update={"background": background, "stickers": stickers, "world": objects})
        camera = scene.camera if camera_view else None
        if preview:
            scene.width = min(scene.width, 1024)
            if camera:
                scale = min(1, 768 / max(camera.width, camera.height))
                camera = camera.model_copy(update={"width": round(camera.width * scale), "height": round(camera.height * scale)})
        return panorama.render(scene, images, camera, geometry=posed_geometry, strip_rows=strip_rows)
