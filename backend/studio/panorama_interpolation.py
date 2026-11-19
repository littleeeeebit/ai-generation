"""Interpolation from Panorama Stickers 6db991a. See panorama-interpolation.LICENSE."""

import math
from bisect import bisect_right

import numpy as np

DEG2RAD = math.pi / 180
RAD2DEG = 180 / math.pi

def camera_basis(
    yaw_deg: float,
    pitch_deg: float,
    roll_deg: float = 0.0,
    dtype=np.float32,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Return ERP camera right, up, and forward axes.

    Camera-local axes are +X right, +Y up, and +Z forward. Orientation is
    ``Ry(yaw) @ Rx(-pitch) @ Rz(roll)``: positive yaw looks right, positive
    pitch looks up, and positive roll turns the image clockwise. The explicit
    angle construction stays continuous at the poles and must match the JS
    reference implementation in ``web_src/pano_camera_math.js``. The axes are
    float32 for the renderers; World conversions ask for float64.
    """
    yaw = float(yaw_deg) * DEG2RAD
    pitch = float(pitch_deg) * DEG2RAD
    roll = float(roll_deg) * DEG2RAD
    cy, sy = math.cos(yaw), math.sin(yaw)
    cp, sp = math.cos(pitch), math.sin(pitch)
    cr, sr = math.cos(roll), math.sin(roll)

    right = np.array([
        cy * cr - sy * sp * sr,
        cp * sr,
        -sy * cr - cy * sp * sr,
    ], dtype=dtype)
    up = np.array([
        -cy * sr - sy * sp * cr,
        cp * cr,
        sy * sr - cy * sp * cr,
    ], dtype=dtype)
    forward = np.array([
        sy * cp,
        sp,
        cy * cp,
    ], dtype=dtype)
    return right, up, forward


_FLIP_Z = np.array([1.0, 1.0, -1.0])


def pano_to_world(v) -> np.ndarray:
    """Convert panorama positions or directions (..., 3) to World."""
    return np.asarray(v, dtype=np.float64) * _FLIP_Z


def world_to_pano(v) -> np.ndarray:
    """Convert World positions or directions (..., 3) to the panorama convention."""
    return np.asarray(v, dtype=np.float64) * _FLIP_Z


def world_rotation(yaw_deg: float, pitch_deg: float, roll_deg: float = 0.0) -> np.ndarray:
    right, up, forward = camera_basis(yaw_deg, pitch_deg, roll_deg, dtype=np.float64)
    return np.stack([pano_to_world(right), pano_to_world(up), -pano_to_world(forward)], axis=1)


def panorama_angles(rotation) -> tuple[float, float, float]:
    """Inverse of ``world_rotation``. At the poles yaw and roll share an axis."""
    rotation = np.asarray(rotation, dtype=np.float64)
    right = world_to_pano(rotation[:, 0])
    up = world_to_pano(rotation[:, 1])
    forward = -world_to_pano(rotation[:, 2])
    # + 0.0 turns -0.0 into 0.0 so a camera looking straight up or down keeps yaw 0, not 180.
    yaw = math.atan2(forward[0] + 0.0, forward[2] + 0.0)
    pitch = math.atan2(forward[1], math.hypot(forward[0], forward[2]))
    # Undo yaw before reading roll so a noisy yaw near the poles is absorbed by roll.
    cy, sy = math.cos(yaw), math.sin(yaw)
    roll = math.atan2(sy * up[2] - cy * up[0], cy * right[0] - sy * right[2])
    return yaw * RAD2DEG, pitch * RAD2DEG, roll * RAD2DEG


def quaternion_to_rotation(quaternion) -> np.ndarray:
    """Rotation matrix from a quaternion in glTF ``[x, y, z, w]`` order."""
    x, y, z, w = np.asarray(quaternion, dtype=np.float64) / np.linalg.norm(quaternion)
    return np.array([
        [1.0 - 2.0 * (y * y + z * z), 2.0 * (x * y - z * w), 2.0 * (x * z + y * w)],
        [2.0 * (x * y + z * w), 1.0 - 2.0 * (x * x + z * z), 2.0 * (y * z - x * w)],
        [2.0 * (x * z - y * w), 2.0 * (y * z + x * w), 1.0 - 2.0 * (x * x + y * y)],
    ])


def rotation_to_quaternion(rotation) -> np.ndarray:
    """Quaternion ``[x, y, z, w]`` of a rotation matrix, as three.js setFromRotationMatrix."""
    (m11, m12, m13), (m21, m22, m23), (m31, m32, m33) = np.asarray(rotation, dtype=np.float64)
    trace = m11 + m22 + m33
    if trace > 0.0:
        s = 0.5 / math.sqrt(trace + 1.0)
        q = [(m32 - m23) * s, (m13 - m31) * s, (m21 - m12) * s, 0.25 / s]
    elif m11 > m22 and m11 > m33:
        s = 2.0 * math.sqrt(1.0 + m11 - m22 - m33)
        q = [0.25 * s, (m12 + m21) / s, (m13 + m31) / s, (m32 - m23) / s]
    elif m22 > m33:
        s = 2.0 * math.sqrt(1.0 + m22 - m11 - m33)
        q = [(m12 + m21) / s, 0.25 * s, (m23 + m32) / s, (m13 - m31) / s]
    else:
        s = 2.0 * math.sqrt(1.0 + m33 - m11 - m22)
        q = [(m13 + m31) / s, (m23 + m32) / s, 0.25 * s, (m21 - m12) / s]
    return np.array(q)

def _copy_value(value):
    if isinstance(value, (dict, list)):
        return value.copy()
    return value


# Fractional frames within this distance of a Keyframe or Clip range edge count as that frame, so a Cut
# lands on the output frame whose time (seconds x fps) misses the Keyframe only by float rounding.
FRAME_EPSILON = 1e-6


# Quaternion dot products within this of zero are exact half turns, whose direction a fixed rule picks.
# Directions this close to exactly opposite also are.
HALF_TURN_EPSILON = 1e-6
# A direction this close to a pole has no yaw of its own.
POLE_EPSILON = 1e-9


def _bezier(p0, p1, p2, p3, t):
    s = 1.0 - t
    return s * s * s * p0 + 3.0 * s * s * t * p1 + 3.0 * s * t * t * p2 + t * t * t * p3


def _ease(easing, u):
    """Segment progress for the segment time u in [0, 1], like CSS cubic-bezier."""
    if easing == "auto":
        return u
    x1, y1, x2, y2 = easing
    lo, hi = 0.0, 1.0
    # x(t) is monotonic because x1 and x2 are in [0, 1]; bisection never fails on flat or steep curves.
    for _ in range(50):
        mid = 0.5 * (lo + hi)
        if _bezier(0.0, x1, x2, 1.0, mid) < u:
            lo = mid
        else:
            hi = mid
    return _bezier(0.0, y1, y2, 1.0, 0.5 * (lo + hi))


def _smooth(keyframes, i):
    """Whether the auto spline passes through key i, so both of its segments share one velocity."""
    return 0 < i < len(keyframes) - 1 and keyframes[i - 1]["easing"] == "auto" and keyframes[i]["easing"] == "auto"


def _tangent(frames, i, back, ahead):
    """Velocity per frame at key i from the offsets to its neighbours (tuples of equal length).

    The slope of the parabola through the three keys, limited like Fritsch-Carlson: zero when the
    two sides turn back (negative dot product), and at most three times the slower side's slope, which
    is zero when a side does not move. A vector turning a right angle or less keeps moving.
    """
    dt0 = frames[i] - frames[i - 1]
    dt1 = frames[i + 1] - frames[i]
    s0 = [-c / dt0 for c in back]
    s1 = [c / dt1 for c in ahead]
    if sum(a * b for a, b in zip(s0, s1)) < 0.0:
        return [0.0] * len(back)
    m = [(a * dt1 + b * dt0) / (dt0 + dt1) for a, b in zip(s0, s1)]
    limit = 3.0 * min(math.sqrt(sum(c * c for c in s0)), math.sqrt(sum(c * c for c in s1)))
    norm = math.sqrt(sum(c * c for c in m))
    return m if norm <= limit else [c * limit / norm for c in m]


def _control_offsets(keyframes, frames, values, k):
    """Bezier control offsets out of key k and into key k + 1; values holds one tuple per key.

    Where the auto spline passes through a key, the offset is its velocity x dt / 3, so both
    segments meet with the same velocity. Elsewhere it is a third of the segment's own change.
    """
    v0, v1 = values[k], values[k + 1]
    dt = frames[k + 1] - frames[k]
    chord = [b - a for a, b in zip(v0, v1)]
    start = chord
    if _smooth(keyframes, k):
        start = [c * dt for c in _tangent(frames, k, [a - b for a, b in zip(values[k - 1], v0)], chord)]
    end = chord
    if _smooth(keyframes, k + 1):
        end = [c * dt for c in _tangent(frames, k + 1, [-c for c in chord], [a - b for a, b in zip(values[k + 2], v1)])]
    return [c / 3.0 for c in start], [-c / 3.0 for c in end]


def _scalar(keyframes, frames, values, k, p):
    (out_offset,), (in_offset,) = _control_offsets(keyframes, frames, [(v,) for v in values], k)
    return _bezier(values[k], values[k] + out_offset, values[k + 1] + in_offset, values[k + 1], p)


def _position(keyframes, frames, k, p):
    """Position as one vector, so the automatic path does not depend on the World axes; handles replace its offsets."""
    positions = [key["value"] for key in keyframes]
    out_offset, in_offset = _control_offsets(keyframes, frames, positions, k)
    out_offset = keyframes[k].get("handles", {}).get("out", out_offset)
    in_offset = keyframes[k + 1].get("handles", {}).get("in", in_offset)
    p0, p1 = positions[k], positions[k + 1]
    return [_bezier(p0[axis], p0[axis] + out_offset[axis], p1[axis] + in_offset[axis], p1[axis], p) for axis in range(3)]


def _qmul(a, b):
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return (
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx,
        aw * bz + ax * by - ay * bx + az * bw,
        aw * bw - ax * bx - ay * by - az * bz,
    )


def _qdot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2] + a[3] * b[3]


def _qneg(q):
    return (-q[0], -q[1], -q[2], -q[3])


def _qlog(q):
    x, y, z, w = q
    norm = math.sqrt(x * x + y * y + z * z)
    scale = math.atan2(norm, w) / norm if norm > 1e-12 else 1.0
    return (x * scale, y * scale, z * scale)


def _qexp(v):
    angle = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
    scale = math.sin(angle) / angle if angle > 1e-12 else 1.0
    return (v[0] * scale, v[1] * scale, v[2] * scale, math.cos(angle))


def _qdelta(a, b):
    """log(a^-1 b): the half-angle rotation vector from a to b in a's frame."""
    return _qlog(_qmul((-a[0], -a[1], -a[2], a[3]), b))


def _slerp(a, b, t):
    return _qmul(a, _qexp(tuple(t * c for c in _qdelta(a, b))))


def _shortest(earlier, later):
    """Whether `later` must be negated so earlier -> later is the shortest turn.

    An exact half turn has two shortest turns; it turns right, else up, else clockwise, read from the
    first rotation-vector component in earlier's glTF frame (-y, x, z) that is not zero.
    """
    dot = _qdot(earlier, later)
    if abs(dot) > HALF_TURN_EPSILON:
        return dot < 0.0
    x, y, z = _qdelta(earlier, later)
    for component in (-y, x, z):
        if abs(component) > HALF_TURN_EPSILON:
            return component < 0.0
    return False


def _quaternion(value):
    return tuple(float(c) for c in rotation_to_quaternion(world_rotation(value["yaw_deg"], value["pitch_deg"], value["roll_deg"])))


def _unwrap_near_blend(angle, a, b, p):
    """The turn of `angle` nearest to the stored angles a -> b blended by progress; a tie takes the lower one."""
    blend = a + (b - a) * p
    return angle + 360.0 * math.ceil((blend - 180.0 - 1e-6 - angle) / 360.0)


def _rotation(keyframes, frames, k, p):
    """SQUAD with time-aware tangents. Where the spline stops, the tangent is the segment's own, so it is a slerp."""
    q0 = _quaternion(keyframes[k]["value"])
    q1 = _quaternion(keyframes[k + 1]["value"])
    if _shortest(q0, q1):
        q1 = _qneg(q1)
    dt = frames[k + 1] - frames[k]
    chord = _qdelta(q0, q1)
    start = chord
    if _smooth(keyframes, k):
        prev = _quaternion(keyframes[k - 1]["value"])
        if _shortest(prev, q0):
            prev = _qneg(prev)
        start = tuple(c * dt for c in _tangent(frames, k, _qdelta(q0, prev), chord))
    end = chord
    if _smooth(keyframes, k + 1):
        nxt = _quaternion(keyframes[k + 2]["value"])
        if _shortest(q1, nxt):
            nxt = _qneg(nxt)
        end = tuple(c * dt for c in _tangent(frames, k + 1, _qdelta(q1, q0), _qdelta(q1, nxt)))
    a = _qmul(q0, _qexp(tuple(0.5 * (s - c) for s, c in zip(start, chord))))
    b = _qmul(q1, _qexp(tuple(0.5 * (c - e) for c, e in zip(chord, end))))
    q = _slerp(_slerp(q0, q1, p), _slerp(a, b, p), 2.0 * p * (1.0 - p))
    yaw, pitch, roll = panorama_angles(quaternion_to_rotation([q[0], q[1], q[2], q[3]]))
    # Output yaw and roll follow the stored numbers, so they do not wrap mid-segment and meet each key's own number at its ends.
    left, right = keyframes[k]["value"], keyframes[k + 1]["value"]
    return {
        "yaw_deg": _unwrap_near_blend(yaw, left["yaw_deg"], right["yaw_deg"], p),
        "pitch_deg": pitch,
        "roll_deg": _unwrap_near_blend(roll, left["roll_deg"], right["roll_deg"], p),
    }


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def _norm(v):
    return math.sqrt(_dot(v, v))


def _direction_vector(value):
    """The unit vector of a direction: x right, y up, z ahead at yaw 0."""
    yaw, pitch = math.radians(value["yaw_deg"]), math.radians(value["pitch_deg"])
    return [math.cos(pitch) * math.sin(yaw), math.sin(pitch), math.cos(pitch) * math.cos(yaw)]


def _sphere_log(a, b):
    """The tangent at a toward b along the great circle, as long as the angle. Exactly opposite points give zero."""
    dot = _dot(a, b)
    w = [y - dot * x for x, y in zip(a, b)]
    norm = _norm(w)
    scale = math.atan2(norm, dot) / norm if norm > 1e-12 else 1.0
    return [c * scale for c in w]


def _sphere_exp(a, v):
    angle = _norm(v)
    scale = math.sin(angle) / angle if angle > 1e-12 else 1.0
    return [math.cos(angle) * x + scale * c for x, c in zip(a, v)]


def _sphere_slerp(a, b, t):
    return _sphere_exp(a, [t * c for c in _sphere_log(a, b)])


def _great_circle(keyframes, k):
    """The velocity (per unit of progress) of the great circle from key k to key k + 1, at its start and at its end,
    and whether the two directions are exactly opposite.

    Exactly opposite directions turn right from key k: toward increasing yaw of its stored value, defined at a pole too.
    """
    a = _direction_vector(keyframes[k]["value"])
    b = _direction_vector(keyframes[k + 1]["value"])
    dot = _dot(a, b)
    opposite = dot < 0.0 and _norm([y - dot * x for x, y in zip(a, b)]) <= HALF_TURN_EPSILON
    if opposite:
        yaw = math.radians(keyframes[k]["value"]["yaw_deg"])
        start = [math.pi * math.cos(yaw), 0.0, -math.pi * math.sin(yaw)]
    else:
        start = _sphere_log(a, b)
    angle = _norm(start)
    return start, [math.cos(angle) * c - angle * math.sin(angle) * x for c, x in zip(start, a)], opposite


def _direction(keyframes, frames, k, p):
    """A sky Sticker's direction: a spherical Bezier (de Casteljau with slerps) from key k to key k + 1.

    The control points lie a third of the start and end velocities away, as for a position. Where the spline
    stops they are the great circle's own, so the segment is the great-circle slerp. A passing key's velocity
    follows the speed rule in its tangent plane, from the chord of the segment before it carried along its great
    circle to the key, and the chord of the segment after it.
    """
    a = _direction_vector(keyframes[k]["value"])
    b = _direction_vector(keyframes[k + 1]["value"])
    chord_start, chord_end, opposite = _great_circle(keyframes, k)
    start, end = chord_start, chord_end
    dt = frames[k + 1] - frames[k]
    if _smooth(keyframes, k):
        start = [c * dt for c in _tangent(frames, k, [-c for c in _great_circle(keyframes, k - 1)[1]], start)]
    if _smooth(keyframes, k + 1):
        end = [c * dt for c in _tangent(frames, k + 1, [-c for c in end], _great_circle(keyframes, k + 1)[0])]
    if opposite:
        # The control points of opposite keys can be opposite too, with no great circle between them, so the segment
        # runs along its own great circle: the arc length is a cubic Bezier in p with the end speeds along the circle.
        angle = math.pi
        arc = _bezier(0.0, _dot(start, chord_start) / angle / 3.0, angle - _dot(end, chord_end) / angle / 3.0, angle, p)
        x, y, z = _sphere_exp(a, [arc * c / angle for c in chord_start])
    else:
        middle = _sphere_slerp(_sphere_exp(a, [c / 3.0 for c in start]), _sphere_exp(b, [-c / 3.0 for c in end]), p)
        first = _sphere_slerp(_sphere_exp(a, [p * c / 3.0 for c in start]), middle, p)
        second = _sphere_slerp(middle, _sphere_exp(b, [-(1.0 - p) * c / 3.0 for c in end]), p)
        x, y, z = _sphere_slerp(first, second, p)
    horizontal = math.hypot(x, z)
    left, right = keyframes[k]["value"]["yaw_deg"], keyframes[k + 1]["value"]["yaw_deg"]
    # At a pole the yaw follows the stored numbers; elsewhere it is the turn nearest to them, like a rotation's.
    yaw = left + (right - left) * p if horizontal <= POLE_EPSILON else _unwrap_near_blend(math.degrees(math.atan2(x, z)), left, right, p)
    return {"yaw_deg": yaw, "pitch_deg": math.degrees(math.atan2(y, horizontal))}


def _size(keyframes, frames, k, p):
    return {field: _scalar(keyframes, frames, [key["value"][field] for key in keyframes], k, p) for field in ("hFOV_deg", "vFOV_deg")}


def _lens(keyframes, frames, k, p):
    return {field: _scalar(keyframes, frames, [key["value"][field] for key in keyframes], k, p) for field in ("curve", "hFOV_deg")}


def _scalar_lane(keyframes, frames, k, p):
    return _scalar(keyframes, frames, [key["value"] for key in keyframes], k, p)


# How each Lane interpolates inside a segment; the other Lanes (fov, roll, scale, opacity) are scalars.
INTERPOLATIONS = {"position": _position, "rotation": _rotation, "direction": _direction, "size": _size, "lens": _lens}


def _left_keyframe(frames, frame):
    """The index of the last of the sorted Keyframe `frames` at or before `frame` (within FRAME_EPSILON): the one
    that starts the segment `frame` is in."""
    return bisect_right(frames, frame + FRAME_EPSILON) - 1


def evaluate_lane(owner, name, frame):
    """The value of the Lane `name` of `owner` at a fractional frame of its own time base."""
    keyframes = owner[name]["keyframes"]
    if not keyframes:
        return _copy_value(owner[name]["value"])
    if frame <= keyframes[0]["frame"] + FRAME_EPSILON:
        return _copy_value(keyframes[0]["value"])
    if frame >= keyframes[-1]["frame"] - FRAME_EPSILON:
        return _copy_value(keyframes[-1]["value"])
    frames = [key["frame"] for key in keyframes]
    k = _left_keyframe(frames, frame)
    left = keyframes[k]
    if abs(frame - left["frame"]) <= FRAME_EPSILON or left["easing"] == "hold":
        return _copy_value(left["value"])
    p = _ease(left["easing"], (frame - frames[k]) / (frames[k + 1] - frames[k]))
    return INTERPOLATIONS.get(name, _scalar_lane)(keyframes, frames, k, p)
