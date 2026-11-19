"""Bind the pinned glTF clip evaluator to Studio's material-bearing Trimesh primitives."""

import base64

import numpy as np

from studio import panorama_gltf_animation as animation


def accessor(header, buffers, index):
    desc = header["accessors"][index]
    types = {5120:"i1", 5121:"u1", 5122:"<i2", 5123:"<u2", 5125:"<u4", 5126:"<f4"}
    columns = {"SCALAR":1, "VEC2":2, "VEC3":3, "VEC4":4, "MAT4":16}[desc["type"]]
    dtype = np.dtype(types[desc["componentType"]])
    count = desc["count"]
    if not 0 < count <= 4_194_304 or count * columns * dtype.itemsize > 128 << 20:
        raise ValueError("Animation accessor exceeds the geometry budget")

    def values(entry, n, width, typ):
        view = header["bufferViews"][entry["bufferView"]]
        start = view.get("byteOffset", 0)
        offset = entry.get("byteOffset", 0)
        stride = view.get("byteStride", width * typ.itemsize)
        end = offset + (n-1) * stride + width * typ.itemsize
        if min(start, offset) < 0 or stride < width * typ.itemsize or end > view["byteLength"]:
            raise ValueError("Animation accessor exceeds its buffer view")
        return np.ndarray((n,width), dtype=typ, buffer=buffers[view["buffer"]], offset=start+offset,
                          strides=(stride, typ.itemsize))

    if "bufferView" in desc:
        result = values(desc, count, columns, dtype)
    else:
        result = np.zeros((count, columns), dtype)
    if sparse := desc.get("sparse"):
        n = sparse["count"]
        if not 0 < n <= count or sparse["indices"]["componentType"] not in (5121,5123,5125):
            raise ValueError("Invalid sparse animation accessor")
        indices = values(sparse["indices"], n, 1, np.dtype(types[sparse["indices"]["componentType"]])).ravel()
        result = result.copy()
        result[indices] = values(sparse["values"], n, columns, dtype)
    if not np.isfinite(result).all():
        raise ValueError("Non-finite animated geometry")
    return result, desc.get("normalized", False)


class AnimatedMeshes:
    def __init__(self, header, binary, meshes):
        buffers = []
        for entry in header.get("buffers", []):
            uri = entry.get("uri")
            if uri is None:
                data = binary
            elif uri.startswith("data:") and ";base64," in uri:
                data = base64.b64decode(uri.split(",",1)[1], validate=True)
            else:
                raise ValueError("Animated glTF needs embedded buffers")
            if len(data) < entry["byteLength"]:
                raise ValueError("Truncated glTF animation buffer")
            buffers.append(data)
        if len(header.get("nodes", [])) > 4096:
            raise ValueError("Animated glTF exceeds 4096 nodes")
        prims = [{"positions": mesh.vertices, "normals": None, "tangents": None} for mesh in meshes]
        self.clips = animation.read_animation(header, buffers, prims, accessor)
        if not self.clips.clips:
            raise ValueError("No readable glTF animation clip")
        self.data = animation.upload(self.clips, "cpu")
        self.meshes = meshes

    def sample(self, name, speed, seconds):
        index = self.clips.clip_index(name)
        if index is None:
            raise ValueError(f"Unknown animation clip {name}")
        time = animation.clip_time(seconds, speed, self.clips.clips[index].duration)
        pose = animation.evaluate(self.clips, index, time)
        vertices, _, _ = animation.deform(self.clips, self.data, pose)
        meshes = []
        for source, (_, _, start, end) in zip(self.meshes, self.clips.primitives, strict=True):
            mesh = source.copy()
            mesh.vertices = vertices[start:end].numpy()
            meshes.append(mesh)
        return meshes
