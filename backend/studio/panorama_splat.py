"""Readers for static 3DGS assets and anisotropic Gaussian ray compositing."""

import gzip
import io
import math
import re
import struct

import numpy as np
from scipy.spatial import cKDTree
from scipy.spatial.transform import Rotation

MAX_POINTS = 1_000_000
C0 = 0.28209479177387814


def spz(data):
    with gzip.GzipFile(fileobj=io.BytesIO(data)) as stream:
        header = stream.read(16)
        magic, version, n, degree, fraction, _, _ = struct.unpack("<4sIIBBBB", header)
        if (
            magic != b"NGSP"
            or version not in (1, 2, 3)
            or not 0 < n <= MAX_POINTS
            or degree > 3
            or fraction > 24
        ):
            raise ValueError("Unsupported SPZ header")

        def read(dtype, cols):
            count = n * cols * np.dtype(dtype).itemsize
            raw = stream.read(count)
            if len(raw) != count:
                raise ValueError("Truncated SPZ")
            return np.frombuffer(raw, dtype).reshape(n, cols)

        if version == 1:
            xyz = read("<f2", 3)
        else:
            byte = read("u1", 9).reshape(n, 3, 3).astype(np.int32)
            fixed = (byte[..., 2] << 16) | (byte[..., 1] << 8) | byte[..., 0]
            xyz = ((fixed ^ 0x800000) - 0x800000) / (1 << fraction)
        alpha = read("u1", 1) / 255
        rgb = (read("u1", 3) / 255 - 0.5) * (C0 / 0.15) + 0.5
        scale = np.exp(read("u1", 3).astype(np.float32) / 16 - 10)
        if version == 3:
            bits = read("<u4", 1).ravel()
            largest = bits >> 30
            q = np.zeros((n, 4))
            for index in reversed(range(4)):
                used = largest != index
                q[used, index] = ((bits[used] & 511) / (511 * math.sqrt(2))) * np.where(
                    bits[used] & 512, -1, 1
                )
                bits = np.where(used, bits >> 10, bits)
            q[np.arange(n), largest] = np.sqrt(np.maximum(0, 1 - (q * q).sum(1)))
        else:
            vector = read("u1", 3) / 127.5 - 1
            q = np.column_stack(
                [vector, np.sqrt(np.maximum(0, 1 - (vector * vector).sum(1)))]
            )
        read("u1", 3 * ((degree + 1) ** 2 - 1))
        if stream.read(1):
            raise ValueError("Unsupported SPZ trailing data")
        return xyz, scale, q[:, [3, 0, 1, 2]], np.column_stack([rgb, alpha]), None


def ksplat(data):
    if len(data) < 4096 or data[0] != 0:
        raise ValueError("Invalid KSPLAT header")
    (sections,) = struct.unpack_from("<I", data, 4)
    (level,) = struct.unpack_from("<H", data, 20)
    start = 4096 + sections * 1024
    if not 0 < sections <= 4096 or start > len(data) or level > 2:
        raise ValueError("Unsupported KSPLAT compression or section table")
    parts = []
    total = 0
    for i in range(sections):
        pos = 4096 + 1024 * i
        n, maximum, per_bucket, buckets, block, stride = struct.unpack_from(
            "<4IfH", data, pos
        )
        quant, _, full, partial, degree = struct.unpack_from("<4IH", data, pos + 24)
        total += n
        if total > MAX_POINTS or n > maximum or degree > 3:
            raise ValueError("Invalid KSPLAT section count or SH degree")
        scalar = "<f2" if level else "<f4"
        record = np.dtype(
            [
                ("xyz", "<u2" if level else "<f4", 3),
                ("scale", scalar, 3),
                ("q", scalar, 4),
                ("rgba", "u1", 4),
                ("sh", "u1" if level == 2 else scalar, 3 * ((degree + 1) ** 2 - 1)),
            ]
        )
        table = start + 4 * partial
        records = table + stride * buckets
        end = records + record.itemsize * maximum
        if end > len(data):
            raise ValueError("Truncated KSPLAT section")
        items = np.frombuffer(data, record, n, records)
        xyz = items["xyz"].astype(np.float32)
        if level and n:
            if (
                full + partial != buckets
                or not per_bucket
                or stride != 12
                or buckets > MAX_POINTS
            ):
                raise ValueError("Invalid KSPLAT position buckets")
            lengths = np.frombuffer(data, "<u4", partial, start)
            cumulative = np.cumsum(np.r_[np.full(full, per_bucket), lengths])
            if not len(cumulative) or cumulative[-1] < n:
                raise ValueError("Missing KSPLAT bucket positions")
            centers = np.frombuffer(data, "<f4", 3 * buckets, table).reshape(-1, 3)
            quant = quant or 32767
            xyz = centers[np.searchsorted(cumulative, np.arange(n), side="right")] + (
                xyz - quant
            ) * (block / (2 * quant))
        parts.append((xyz, items["scale"], items["q"], items["rgba"] / 255))
        start = end
    return (*[np.concatenate(column) for column in zip(*parts)], None)


def decode(suffix, data):
    try:
        if suffix == ".ply":
            from plyfile import PlyData, PlyParseError

            header, marker, _ = data[:65536].partition(b"end_header")
            counts = re.findall(rb"(?m)^element\s+(\w+)\s+(\d+)\s*$", header)
            if (
                not marker
                or len(counts) != 1
                or counts[0][0] != b"vertex"
                or not 0 < int(counts[0][1]) <= MAX_POINTS
            ):
                raise ValueError(
                    "Expected a Gaussian PLY vertex table of at most one million points"
                )
            if b"property list" in header:
                raise ValueError("Gaussian vertices require scalar fields")
            try:
                ply = PlyData.read(io.BytesIO(data))
            except PlyParseError as error:
                raise ValueError(f"Invalid Gaussian PLY: {error}") from None
            v = ply["vertex"].data

            def fields(names):
                return np.column_stack([v[key] for key in names]).astype(np.float32)

            xyz = fields("xyz")
            scale = np.exp(fields([f"scale_{i}" for i in range(3)]))
            q = fields([f"rot_{i}" for i in range(4)])
            dc = fields([f"f_dc_{i}" for i in range(3)])
            rest = sorted(
                (k for k in v.dtype.names if k.startswith("f_rest_")),
                key=lambda k: int(k[7:]),
            )
            if len(rest) not in (0, 9, 24, 45):
                raise ValueError("Unsupported Gaussian PLY harmonic degree")
            sh = fields(rest).reshape(len(v), 3, -1) if rest else None
            rgba = np.column_stack(
                [0.5 + C0 * dc, 1 / (1 + np.exp(-np.clip(v["opacity"], -80, 80)))]
            )
        elif suffix == ".spz":
            xyz, scale, q, rgba, sh = spz(data)
        elif suffix == ".ksplat":
            xyz, scale, q, rgba, sh = ksplat(data)
        else:
            if len(data) > MAX_POINTS * 32:
                raise ValueError("Gaussian asset exceeds one million points")
            records = np.frombuffer(
                data,
                np.dtype(
                    [
                        ("xyz", "<f4", 3),
                        ("scale", "<f4", 3),
                        ("rgba", "u1", 4),
                        ("q", "u1", 4),
                    ]
                ),
            )
            xyz, scale = records["xyz"], records["scale"]
            q, rgba, sh = (
                records["q"].astype(np.float32) - 128,
                records["rgba"] / 255,
                None,
            )
        if (
            not 0 < len(xyz) <= MAX_POINTS
            or not all(np.isfinite(a).all() for a in (xyz, scale, q, rgba))
            or np.any(scale <= 0)
        ):
            raise ValueError("Invalid Gaussian count, coordinates or scale")
        transform = (
            Rotation.from_quat(q, scalar_first=True).as_matrix() / scale[:, None, :]
        )
        return [
            dict(
                xyz=xyz,
                transform=transform,
                radius=3.5 * scale.max(1),
                rgba=rgba,
                sh=sh,
            )
        ]
    except (KeyError, IndexError, struct.error, EOFError, OSError) as error:
        raise ValueError(f"Invalid Gaussian {suffix}: {error}") from None


def harmonics(v):
    x, y, z = v.T
    return np.stack(
        [
            -0.488603 * y,
            0.488603 * z,
            -0.488603 * x,
            1.092548 * x * y,
            -1.092548 * y * z,
            0.315392 * (3 * z * z - 1),
            -1.092548 * x * z,
            0.546274 * (x * x - y * y),
            -0.590044 * y * (3 * x * x - y * y),
            2.890611 * x * y * z,
            -0.457046 * y * (5 * z * z - 1),
            0.373176 * z * (5 * z * z - 3),
            -0.457046 * x * (5 * z * z - 1),
            1.445306 * z * (x * x - y * y),
            -0.590044 * x * (x * x - 3 * y * y),
        ],
        axis=1,
    )


def hits(source, eye, rays):
    flip = np.array([1, -1, -1])
    direction = (rays * flip).reshape(-1, 3)
    offset = source["xyz"] - eye * flip
    length = np.linalg.norm(offset, axis=1)
    centers = offset / np.maximum(length[:, None], 1e-12)
    rgba = source["rgba"].copy()
    if source["sh"] is not None:
        terms = source["sh"]
        rgba[:, :3] += np.einsum(
            "nck,nk->nc", terms, harmonics(centers)[:, : terms.shape[2]]
        )
    rgba = np.clip(rgba, 0, 1)
    tree = cKDTree(direction)
    color = np.zeros((len(direction), 4), np.float32)
    depth = np.full(len(direction), np.inf, np.float32)
    # Select rays in the circumscribed cone, then evaluate the full oriented Gaussian along each ray.
    radius = source["radius"]
    angle = np.arcsin(np.minimum(1, radius / np.maximum(length, 1e-12)))
    reach = np.where(length <= radius, 2.01, 2 * np.sin(angle / 2) + 1e-6)
    candidates = tree.query_ball_point(centers, reach, return_length=True) > 0
    for i in np.flatnonzero(candidates)[np.argsort(-length[candidates], kind="stable")]:
        idx = np.asarray(tree.query_ball_point(centers[i], reach[i]))
        local = direction[idx] @ source["transform"][i]
        center = offset[i] @ source["transform"][i]
        t = (local @ center) / np.square(local).sum(1)
        d2 = np.square(t[:, None] * local - center).sum(1)
        alpha = np.where((t > 0) & (d2 <= 12.25), rgba[i, 3] * np.exp(-0.5 * d2), 0)
        color[idx] *= 1 - alpha[:, None]
        color[idx, :3] += alpha[:, None] * rgba[i, :3]
        color[idx, 3] += alpha
        depth[idx] = np.where(alpha > 0, np.minimum(depth[idx], t), depth[idx])
    return color.reshape(*rays.shape[:2], 4), depth.reshape(rays.shape[:2])
