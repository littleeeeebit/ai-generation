"""Pose and material time for an output frame, shared by preview, capture and video."""

from studio.panorama_interpolation import evaluate_lane


def validate_tracks(scene):
    owners = {"background": set(), "camera": {"position", "rotation", "fov", "curve"}}
    owners.update({"sky:" + obj.id: {"direction", "roll", "size", "curve", "opacity"} for obj in scene.stickers})
    owners.update({"world:" + obj.id: {"position", "rotation", "scale", "opacity"} |
                   ({"lens"} if obj.lens else set()) for obj in scene.world})
    fields = {"direction": {"yaw_deg", "pitch_deg"}, "rotation": {"yaw_deg", "pitch_deg", "roll_deg"},
              "size": {"hFOV_deg", "vFOV_deg"}, "lens": {"hFOV_deg", "curve"}}
    for target, track in scene.timeline.tracks.items():
        if target not in owners or track.lanes.keys() - owners[target]:
            raise ValueError(f"Unknown timeline target or lane on {target}")
        for name, keys in track.lanes.items():
            frames = [key.frame for key in keys]
            if frames != sorted(set(frames)):
                raise ValueError("Keyframes must be unique and in ascending order")
            for key in keys:
                value = key.value
                if name in fields:
                    if not isinstance(value, dict) or value.keys() != fields[name]:
                        raise ValueError(f"Invalid {name} keyframe fields")
                elif name == "position":
                    if not isinstance(value, tuple):
                        raise ValueError("Position keyframes require three coordinates")
                elif not isinstance(value, float):
                    raise ValueError(f"{name} requires a scalar")
                numbers = value.values() if isinstance(value, dict) else value if isinstance(value, tuple) else (value,)
                if any(abs(n) > 1e6 for n in numbers) or any(abs(n) > 1e6 for v in key.handles.values() for n in v):
                    raise ValueError("Keyframe exceeds the coordinate range")
                if name in ("rotation", "direction") and abs(value["pitch_deg"]) > 90:
                    raise ValueError("Keyframe pitch exceeds 90 degrees")
                if name in ("opacity", "curve") and not 0 <= value <= 1:
                    raise ValueError(f"{name} requires a value in [0, 1]")
                if name == "scale" and value <= 0:
                    raise ValueError("Scale must be positive")
                if isinstance(key.easing, tuple) and any(not 0 <= n <= 1 for n in key.easing):
                    raise ValueError("Bezier easing coordinates must be in [0, 1]")
                if key.handles and name != "position":
                    raise ValueError("Only a position keyframe accepts spatial handles")


def local_frame(timeline, target, frame):
    track = timeline.tracks.get(target)
    if not track or target == "camera":
        return frame
    clip = track.clip
    if frame < clip.start or (clip.duration is not None and frame >= clip.start + clip.duration):
        return None
    return frame - clip.start + clip.trim


def values(timeline, target, frame):
    track = timeline.tracks.get(target)
    if not track:
        return {}
    lanes = {name: {"keyframes": [key.model_dump() for key in keys]} for name, keys in track.lanes.items() if keys}
    return {name: evaluate_lane(lanes, name, frame) for name in lanes}


def angles(value):
    return tuple((value.get(axis, 0) + 180) % 360 - 180 for axis in ("yaw_deg", "pitch_deg", "roll_deg"))


def camera_pose(camera, pose):
    yaw, pitch, roll = angles(pose.get("rotation", pose.get("direction", {})))
    size = pose.get("size", {})
    curve = min(1, max(0, pose.get("curve", camera.curve)))
    limit = min(360, 179 / curve) if curve else 360
    return camera.model_copy(update={
        "position": pose.get("position", camera.position),
        "yaw": yaw if "rotation" in pose or "direction" in pose else camera.yaw,
        "pitch": pitch if "rotation" in pose or "direction" in pose else camera.pitch,
        "roll": roll if "rotation" in pose else pose.get("roll", camera.roll),
        "curve": curve, "hfov": min(limit, max(.1, pose.get("fov", size.get("hFOV_deg", camera.hfov)))),
        "vfov": min(179, max(.1, size["vFOV_deg"])) if "vFOV_deg" in size else camera.vfov,
    })


def at_frame(scene, frame):
    timeline = scene.timeline
    if not timeline.tracks:
        return scene
    stickers, world = [], []
    for prefix, objects, result in (("sky:", scene.stickers, stickers), ("world:", scene.world, world)):
        for obj in objects:
            target = prefix + obj.id
            local = local_frame(timeline, target, frame)
            if local is None:
                continue
            pose = values(timeline, target, local)
            patch = {"opacity": min(1, max(0, pose.get("opacity", obj.opacity)))}
            if prefix == "sky:":
                patch["camera"] = camera_pose(obj.camera, pose)
            else:
                patch.update(position=pose.get("position", obj.position), scale=max(.000001, pose.get("scale", obj.scale)))
                if "rotation" in pose:
                    patch["rotation"] = angles(pose["rotation"])
                if "lens" in pose:
                    lens = pose["lens"]
                    curve = min(1, max(0, lens["curve"]))
                    patch["lens"] = obj.lens.model_copy(update={"curve": curve, "hfov": min(max(.1, lens["hFOV_deg"]), 179 / curve if curve else 360)})
            result.append(obj.model_copy(update=patch))
    return scene.model_copy(update={"camera": camera_pose(scene.camera, values(timeline, "camera", frame)),
                                    "background": scene.background if local_frame(timeline, "background", frame) is not None else None,
                                    "stickers": stickers, "world": world})
