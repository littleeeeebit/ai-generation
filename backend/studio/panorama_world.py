"""Static World assets and ray intersections in right-handed glTF coordinates."""

import hashlib
import io
import json
import math
import os
import tempfile
import zipfile
from pathlib import Path

import numpy as np
from PIL import Image

from studio import panorama as pano

LIMIT = 128 << 20
FORMATS = {".glb", ".gltf", ".obj", ".stl", ".ply", ".splat", ".ksplat", ".spz", ".npz"}
FLIP = np.array([1, 1, -1], np.float32)


def asset_path(root, name):
    path = root / "panorama-world" / name
    if not path.is_file():
        raise ValueError(f"Missing World asset {name}")
    return path


def store_asset(root, suffix, data, *, info=None):
    if suffix not in FORMATS:
        raise ValueError(
            "Use GLB, embedded glTF, OBJ, STL, Gaussian PLY/SPLAT/KSPLAT/SPZ or a depth grid NPZ"
        )
    if not 0 < len(data) <= LIMIT:
        raise ValueError("World asset must be between 1 byte and 128 MiB")
    content = load_asset(suffix, data)
    if info is not None and hasattr(content, "clips"):
        info["animations"] = {clip.name: clip.duration for clip in content.clips.clips}
    folder = root / "panorama-world"
    folder.mkdir(parents=True, exist_ok=True)
    name = hashlib.sha256(data).hexdigest() + suffix
    if (folder / name).is_file():
        return name
    with tempfile.NamedTemporaryFile(dir=folder, delete=False) as handle:
        tmp = Path(handle.name)
        try:
            handle.write(data)
            handle.close()
            os.replace(tmp, folder / name)
        finally:
            tmp.unlink(missing_ok=True)
    return name


def depth_arrays(data):
    from numpy.lib import format

    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        entries = archive.infolist()
        if len(entries) > 12 or sum(e.file_size for e in entries) > LIMIT:
            raise ValueError("Depth grid exceeds the unpacked asset limit")
        for entry in entries:
            with archive.open(entry) as stream:
                version = format.read_magic(stream)
                if version not in ((1, 0), (2, 0)):
                    raise ValueError("Unsupported depth array header")
                reader = (
                    format.read_array_header_1_0
                    if version == (1, 0)
                    else format.read_array_header_2_0
                )
                shape, _, dtype = reader(stream)
                if (
                    dtype.hasobject
                    or math.prod(shape) * dtype.itemsize
                    != entry.file_size - stream.tell()
                ):
                    raise ValueError(
                        "Depth array dimensions disagree with its stored bytes"
                    )
    with np.load(io.BytesIO(data), allow_pickle=False) as archive:
        return {key: archive[key] for key in archive.files}


def import_geometry(root, suffix, data):
    if suffix == ".npz":
        grid = depth_arrays(data)
        rgb = grid.get("image")
        if rgb is not None and rgb.ndim == 4 and len(rgb) > 1 and str(grid.get("mode", "mono" if "points" in grid and "extrinsics" not in grid else "multiview")) == "mono":
            if len(rgb) > 10_001 or "extrinsics" in grid:
                raise ValueError("Invalid mono depth sequence")
            names = []
            for index in range(len(rgb)):
                frame = {}
                for key, values in grid.items():
                    if key in {"mode", "projection"}:
                        frame[key] = values
                        continue
                    if values.shape[:2] == (1, len(rgb)):
                        values = values[0]
                    if values.shape[:1] != (len(rgb),):
                        raise ValueError(f"{key} must contain one array per depth frame")
                    frame[key] = values[index]
                buffer = io.BytesIO()
                np.savez(buffer, **frame)
                names.append(store_asset(root, suffix, buffer.getvalue()))
            return {"geometry": names[0], "depth_frames": names[1:]}
    info = {}
    info["geometry"] = store_asset(root, suffix, data, info=info)
    return info


def depth_meshes(data):
    """Read numeric MoGe point maps and mono or calibrated multiview DA3 grids."""
    grid = depth_arrays(data)
    image = grid["image"]
    if image.ndim == 3:
        image = image[None]
    if image.ndim != 4 or image.shape[-1] != 3:
        raise ValueError("Depth grid requires RGB images")
    views, h, w, _ = image.shape
    if not views or min(h, w) < 2 or views * h * w > 4_194_304:
        raise ValueError("Depth grid must be at most 4 megapixels across views")
    if (
        np.issubdtype(image.dtype, np.floating)
        and np.isfinite(image).all()
        and image.min() >= 0
        and image.max() <= 1
    ):
        image = np.rint(image * 255).astype(np.uint8)
    if image.dtype != np.uint8:
        raise ValueError("Use uint8 RGB or RGB floats in [0, 1]")
    mode = str(grid.get("mode", "multiview" if views > 1 else "mono"))
    if mode not in ("mono", "multiview") or (
        mode == "mono" and (views != 1 or "extrinsics" in grid)
    ):
        raise ValueError("Mono input requires one frame without extrinsics")
    if mode == "multiview" and not {"intrinsics", "extrinsics"} <= grid.keys():
        raise ValueError(
            "Multiview depth requires intrinsics and extrinsics for each view"
        )

    def per_view(key, shape):
        array = grid[key]
        if array.shape not in (
            shape,
            (views, *shape),
            (1, views, *shape),
        ) or array.size != views * math.prod(shape):
            raise ValueError(f"{key} dimensions disagree with the image")
        return array.reshape(views, *shape)

    y, x = np.indices((h, w), dtype=np.float32)
    pins = per_view("intrinsics", (3, 3)) if "intrinsics" in grid else None
    if mode == "multiview" and np.all(pins == np.eye(3)):
        raise ValueError("Multiview depth has no estimated camera calibration")
    meshes = []
    for i in range(views):
        spherical = (
            "points" in grid
            and pins is None
            and (grid["points"].ndim == 4 or str(grid.get("projection")) == "panorama")
        )
        if "points" in grid:
            points = per_view("points", (h, w, 3))[i]
            z = np.linalg.norm(points, axis=-1) if spherical else points[..., 2]
        else:
            z = per_view("depth", (h, w))[i]
            k = (
                pins[i]
                if pins is not None
                else np.array(
                    [[0.7 * w, 0, (w - 1) / 2], [0, 0.7 * w, (h - 1) / 2], [0, 0, 1]]
                )
            )
            if not np.isfinite(k).all() or min(k[0, 0], k[1, 1]) <= 0:
                raise ValueError("Invalid depth camera intrinsics")
            points = (
                np.stack(
                    [(x - k[0, 2]) / k[0, 0], (y - k[1, 2]) / k[1, 1], np.ones_like(x)],
                    -1,
                )
                * z[..., None]
            )
        valid = np.isfinite(points).all(-1) & (z > 0)
        if "mask" in grid:
            valid &= per_view("mask", (h, w))[i].astype(bool)
        if "sky" in grid:
            valid &= per_view("sky", (h, w))[i] < 0.5
        if "confidence" in grid:
            confidence = per_view("confidence", (h, w))[i]
            valid &= confidence >= confidence.min() + 0.1 * np.ptp(confidence)
        pose = None
        if "extrinsics" in grid:
            shape = grid["extrinsics"].shape[-2:]
            if shape not in ((3, 4), (4, 4)):
                raise ValueError("Extrinsics require a 3×4 or 4×4 matrix")
            pose = np.eye(4)
            pose[: shape[0]] = per_view("extrinsics", shape)[i]
            if not np.isfinite(pose).all():
                raise ValueError("Non-finite extrinsics")
        edge_depth = np.where(
            np.isfinite(points).all(-1) if "points" in grid else valid, z, 0
        )
        mesh = grid_surface(points, edge_depth, valid, image[i], spherical, pose)
        if mesh is not None:
            meshes.append(mesh)
    if not meshes:
        raise ValueError("Depth grid has no connected valid surface")
    return meshes


def grid_surface(points, depth, valid, image, spherical, pose):
    import trimesh
    from scipy.ndimage import maximum_filter, minimum_filter

    valid &= maximum_filter(depth, 3) - minimum_filter(depth, 3) <= 0.04 * np.maximum(
        depth, 1e-6
    )
    vertices = points[valid]
    if pose is not None:
        vertices = trimesh.transform_points(vertices, np.linalg.inv(pose))
    vertices = vertices[:, [1, 2, 0]] if spherical else vertices * [1, -1, -1]
    indices = np.cumsum(valid).reshape(valid.shape) - 1
    a, b, c, d = indices[:-1, :-1], indices[:-1, 1:], indices[1:, 1:], indices[1:, :-1]
    quad = valid[:-1, :-1] & valid[:-1, 1:] & valid[1:, :-1] & valid[1:, 1:]
    if not quad.any():
        return None
    faces = np.concatenate(
        [np.stack([a, c, b], -1)[quad], np.stack([a, d, c], -1)[quad]]
    )
    if spherical:
        faces = faces[:, [0, 2, 1]]
    mesh = trimesh.Trimesh(vertices=vertices, faces=faces, process=False)
    h, w = valid.shape
    y, x = np.nonzero(valid)
    mesh.metadata["grid_uv"] = np.stack((x / (w - 1), y / (h - 1)), axis=-1)
    rgb = image.astype(np.float32) / 255
    mesh.metadata["grid_linear"] = np.where(
        rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4
    )
    return mesh


def load_asset(suffix, data):
    import trimesh

    try:
        if suffix in {".splat", ".ply", ".ksplat", ".spz"}:
            from studio.panorama_splat import decode

            return decode(suffix, data)
        if suffix == ".npz":
            return depth_meshes(data)
        if suffix in {".glb", ".gltf"}:
            doc = (
                data
                if suffix == ".gltf"
                else data[20 : 20 + int.from_bytes(data[12:16], "little")]
            )
            header = json.loads(doc)
            for entry in [*header.get("buffers", []), *header.get("images", [])]:
                if "uri" in entry and not entry["uri"].startswith("data:"):
                    raise ValueError(
                        "Embed glTF buffers and images in the uploaded asset"
                    )
            if set(header.get("extensionsUsed", [])) & {
                "KHR_draco_mesh_compression",
                "EXT_meshopt_compression",
                "KHR_texture_basisu",
            }:
                raise ValueError("Compressed glTF geometry or textures are unsupported")
        scene = trimesh.load_scene(
            io.BytesIO(data),
            file_type=suffix[1:],
            resolver={},
            allow_remote=False,
            process=False,
        )
        nodes = scene.graph.nodes_geometry
        if (
            len(nodes) > 4096
            or sum(len(scene.geometry[scene.graph[node][1]].faces) for node in nodes)
            > 4_194_304
        ):
            raise ValueError(
                "World mesh instances exceed 4096 nodes or 4 million triangles"
            )
        meshes = scene.dump()
        if not meshes or sum(len(m.faces) for m in meshes) > 4_194_304:
            raise ValueError(
                "A mesh must have surfaces and at most 4 million triangles"
            )
        for mesh in meshes:
            if (
                not len(mesh.faces)
                or not np.isfinite(mesh.vertices).all()
                or mesh.faces.min() < 0
                or mesh.faces.max() >= len(mesh.vertices)
            ):
                raise ValueError("Invalid mesh face or vertex")
        if suffix in {".glb", ".gltf"} and header.get("animations"):
            from studio.panorama_gltf import AnimatedMeshes
            return AnimatedMeshes(header, data[28 + len(doc):] if suffix == ".glb" else b"", meshes)
        return meshes
    except (
        KeyError,
        IndexError,
        TypeError,
        AttributeError,
        OverflowError,
        OSError,
        zipfile.BadZipFile,
        np.linalg.LinAlgError,
    ) as err:
        raise ValueError(f"Invalid {suffix} World asset: {err}") from None


def plane_hits(texture, origins, rays, obj):
    crop = obj.crop
    span = np.array([crop.x1 - crop.x0, crop.y1 - crop.y0])
    aspect = texture.shape[0] * span[1] / (texture.shape[1] * span[0])
    if obj.lens:
        half = math.radians(obj.lens.hfov / 2)
        k = obj.lens.curve
        half_width = math.tan(k * half) / k if k else half
        radius = 0.5 / half_width
        offset = origins - [0, 0, radius]
        b = rays @ offset
        disc = b * b - (offset @ offset - radius * radius)
        root = np.sqrt(np.maximum(disc, 0))
        depth = np.full(rays.shape[:2], np.inf)
        uv = np.zeros((*depth.shape, 2))
        for distance in (-b - root, -b + root):
            point = offset + distance[..., None] * rays
            lateral = np.hypot(point[..., 0], point[..., 1])
            theta = np.arctan2(lateral, -point[..., 2])
            mapped = np.tan(k * theta) / k if k else theta
            scale = np.divide(
                mapped, lateral, out=np.zeros_like(lateral), where=lateral > 1e-12
            )
            coords = 0.5 + point[..., :2] * scale[..., None] / [
                2 * half_width,
                -2 * half_width * aspect,
            ]
            inside = (
                (disc >= 0)
                & (distance > 0)
                & (distance < depth)
                & (theta * k < math.pi / 2)
                & ((coords >= 0) & (coords <= 1)).all(-1)
            )
            uv[inside], depth[inside] = coords[inside], distance[inside]
        valid = np.isfinite(depth)
    else:
        depth = np.divide(
            -origins[2],
            rays[..., 2],
            out=np.full(rays.shape[:2], np.inf),
            where=np.abs(rays[..., 2]) > 1e-9,
        )
        hit = (
            origins[:2]
            + rays[..., :2] * np.where(np.isfinite(depth), depth, 0)[..., None]
        )
        uv = hit / [1, -aspect] + 0.5
        valid = (depth > 0) & np.isfinite(depth) & ((uv >= 0) & (uv <= 1)).all(-1)
    uv = uv * span + [crop.x0, crop.y0]
    return pano.sample(
        texture,
        uv[..., 0] * (texture.shape[1] - 1),
        uv[..., 1] * (texture.shape[0] - 1),
    ) * valid[..., None], depth


def mesh_hits(mesh, origin, rays):
    import trimesh

    direction = rays.reshape(-1, 3)
    if "grid_uv" in mesh.metadata:
        from embreex.rtcore_scene import EmbreeScene
        from embreex.mesh_construction import TriangleMesh

        # Keep the optical origin at zero. Bounding-box normalization loses foreground
        # precision on a depth grid that also reaches a distant sky or coastline.
        tree = mesh._cache["grid_intersector"]
        if tree is None:
            triangles = mesh.triangles
            expanded = triangles + 0.0003 * (
                triangles - triangles.mean(axis=1, keepdims=True)
            )
            tree = EmbreeScene()
            TriangleMesh(
                tree,
                expanded.reshape(-1, 3).astype(np.float32),
                np.arange(expanded.size // 3, dtype=np.int32).reshape(-1, 3),
            )
            mesh._cache["grid_intersector"] = tree
        face = tree.run(
            np.broadcast_to(origin, direction.shape).astype(np.float32),
            direction.astype(np.float32),
        )
        ray = np.flatnonzero(face >= 0)
        face = face[ray]
        tri_points = mesh.triangles[face]
        normals = np.cross(
            tri_points[:, 1] - tri_points[:, 0], tri_points[:, 2] - tri_points[:, 0]
        )
        distance = np.einsum(
            "ij,ij->i", tri_points[:, 0] - origin, normals
        ) / np.einsum("ij,ij->i", direction[ray], normals)
        pos = origin + direction[ray] * distance[:, None]
    else:
        pos, ray, face = mesh.ray.intersects_location(
            np.broadcast_to(origin, direction.shape), direction, multiple_hits=False
        )
    color = np.zeros((len(direction), 4), np.float32)
    depth = np.full(len(direction), np.inf, np.float32)
    if len(pos):
        depth[ray] = np.linalg.norm(pos - origin, axis=1)
        tri = mesh.faces[face]
        weights = trimesh.triangles.points_to_barycentric(mesh.vertices[tri], pos)[
            ..., None
        ]
        visual = mesh.visual
        if "grid_uv" in mesh.metadata:
            weights = weights.clip(0, 1)
            weights /= weights.sum(axis=1, keepdims=True)
            uv = (mesh.metadata["grid_uv"][tri] * weights).sum(axis=1)
            texture = mesh.metadata["grid_linear"]
            h, w = texture.shape[:2]
            linear = pano.sample(texture, uv[:, 0] * w - 0.5, uv[:, 1] * h - 0.5)
            rgb = np.where(
                linear <= 0.0031308, linear * 12.92, 1.055 * linear**0.41666 - 0.055
            )
            color[ray, :3], color[ray, 3] = rgb, 1
            return color.reshape(*rays.shape[:2], 4), depth.reshape(rays.shape[:2])
        if visual.kind == "texture" and visual.uv is None:
            pixels = visual.material.main_color
        elif visual.kind == "texture":
            uv = (visual.uv[tri] * weights).sum(1)
            pixels = visual.material.to_color(uv)
        elif visual.kind == "vertex":
            pixels = (visual.vertex_colors[tri] * weights).sum(1)
        else:
            pixels = visual.face_colors[face]
        color[ray] = pixels / 255
        color[ray, :3] *= color[ray, 3:4]
    return color.reshape(*rays.shape[:2], 4), depth.reshape(rays.shape[:2])


def _fragments(layers, rays):
    from studio.panorama_splat import fragments

    for source, eye, rotation, obj in layers:
        local = rays @ rotation
        if isinstance(source, dict):
            for indices, distance, color in fragments(source, eye, local):
                yield indices, distance * obj.scale, color * obj.opacity
        else:
            if obj.image:
                color, distance = plane_hits(source, eye, local, obj)
            else:
                color, distance = mesh_hits(source, eye, local)
            color = color.reshape(-1, 4)
            hit = np.flatnonzero(color[:, 3] > 0)
            if hit.size:
                yield hit, distance.ravel()[hit] * obj.scale, color[hit] * obj.opacity


def _over(layers, rays, dst, coverage):
    parts = []
    samples = 0
    for part in _fragments(layers, rays):
        samples += len(part[0])
        if samples > 262144 and len(dst) > 1:
            # Subdivide by actual overdraw, so a dense cloud cannot exhaust a strip's memory.
            parts.clear()
            mid = len(dst) // 2
            for s in (slice(None, mid), slice(mid, None)):
                _over(layers, rays[s], dst[s], coverage[s])
            return
        parts.append(part)
    if not parts:
        return
    pixels, depth, color = (np.concatenate(values) for values in zip(*parts))
    # At equal depth the later scene layer is on top, as for directional stickers.
    order = np.lexsort((-np.arange(len(pixels)), depth, pixels))
    pixels, color = pixels[order], color[order]
    starts = np.r_[0, np.flatnonzero(np.diff(pixels)) + 1]
    counts = np.diff(np.r_[starts, len(color)])
    indices = np.arange(len(color))
    # An opaque sample contributes its color and ends that ray.
    last = np.minimum.reduceat(np.where(color[:, 3] >= 1, indices, len(color)), starts)
    visible = indices <= np.repeat(last, counts)
    color, pixels = color[visible], pixels[visible]
    starts = np.r_[0, np.flatnonzero(np.diff(pixels)) + 1]
    counts = np.diff(np.r_[starts, len(color)])
    alpha = color[:, 3]
    # Exclusive per-ray product of the transparency of nearer fragments.
    log_trans = np.log1p(-np.where(alpha >= 1, 0, alpha).astype(np.float64))
    prefix = np.r_[0., np.cumsum(log_trans)[:-1]]
    weight = np.exp(prefix - np.repeat(prefix[starts], counts))
    blended = np.add.reduceat(color * weight[:, None], starts, axis=0)
    hit = pixels[starts]
    coverage[hit] = blended[:, 3].clip(0, 1)
    dst[hit] = blended + dst[hit] * (1 - coverage[hit, None])


def composite(scene, images, geometry, camera, sky, painted, strip_rows=64):
    camera_pose = camera or scene.camera
    origin = np.asarray(camera_pose.position)
    width, height = sky.size
    output, mask = np.array(sky), np.array(painted)
    layers = []
    has_depth = False
    for obj in scene.world:
        if not obj.visible or obj.opacity == 0:
            continue
        angles = pano.Camera(
            yaw=obj.rotation[0], pitch=obj.rotation[1], roll=obj.rotation[2]
        )
        rotation = FLIP[:, None] * pano.basis(angles) * FLIP
        eye = (origin - obj.position) @ rotation / obj.scale
        if obj.image:
            sources = [pano.rgba(images[obj.image])]
        else:
            sources = geometry[obj.geometry]
            has_depth |= obj.geometry.endswith(".npz")
        for source in sources:
            layers.append((source, eye, rotation, obj))
    # Keep per-pixel depth ordering bounded even in a scene with many overlapping objects.
    rows = max(1, min(strip_rows, 262144 // (max(1, len(layers)) * width)))
    for start in range(0, height, rows):
        stop = min(start + rows, height)
        rays = (
            pano.frame_rays(camera, start, stop)
            if camera
            else pano.erp_rays(width, height, scene.coverage, start, stop)
        ) * FLIP
        if layers:
            dst = output[start:stop] / 255
            coverage = np.zeros(dst.shape[:2])
            _over(layers, rays.reshape(-1, 1, 3), dst.reshape(-1, 4), coverage.ravel())
            output[start:stop] = np.rint(np.clip(dst, 0, 1) * 255)
            if has_depth:
                mask[start:stop] = np.maximum(
                    mask[start:stop], np.rint((1 - coverage) * 255)
                )
            if camera and camera.curve != 1:
                outside = ~rays.any(axis=-1)
                output[start:stop][outside] = np.asarray(sky)[start:stop][outside]
                mask[start:stop][outside] = 0
    return Image.fromarray(output), Image.fromarray(mask)
