"""The short/full BlazeFace detectors and 478-point face mesh used by Face Swap."""

import numpy as np
import torch
import torch.nn.functional as F
from PIL import Image, ImageDraw
from safetensors.torch import load_file
from torchvision.ops import box_iou

from studio.engine.qwen2509 import paths

NAME = "freefield-mediapipe_face_fp32"


class Network:
    def __init__(self, weights, name):
        self.weights = {k.removeprefix(name + "."): v for k, v in weights.items() if k.startswith(name + ".")}

    def conv(self, x, layer, stride=1, padding=0, depthwise=False):
        return F.conv2d(x, self.weights[layer + ".weight"], self.weights[layer + ".bias"], stride, padding,
                        groups=x.shape[1] if depthwise else 1)

    def blaze(self, x, layer, stride, mesh):
        skip = F.max_pool2d(x, 2) if stride == 2 else x
        # TensorFlow SAME pads the trailing edge of the even-sized input on a stride-two block.
        padded = F.pad(x, (0, 1, 0, 1)) if stride == 2 else F.pad(x, (1, 1, 1, 1))
        y = self.conv(padded, layer + ".depthwise", stride, depthwise=True)
        if mesh:
            y = F.prelu(y, self.weights[layer + ".prelu_dwise.weight"])
        y = self.conv(y, layer + ".pointwise")
        y += F.pad(skip, (0, 0, 0, 0, 0, y.shape[1] - skip.shape[1]))
        return F.prelu(y, self.weights[layer + ".prelu_out.weight"]) if mesh else y.relu()

    def short(self, pixels):
        x = self.conv(F.pad(pixels, (1, 2, 1, 2)), "stem", 2).relu()
        heads = []
        for i in range(16):
            x = self.blaze(x, f"blocks.{i}", 2 if i in (2, 5, 11) else 1, False)
            if i in (10, 15):
                grid = x.shape[-1]
                scores = self.conv(x, f"cls_{grid}").permute(0, 2, 3, 1)
                coords = self.conv(x, f"reg_{grid}").permute(0, 2, 3, 1)
                heads.append((grid, scores.reshape(-1), coords.reshape(-1, 16)))
        return heads

    def bottleneck(self, x, name, stride=1):
        y = self.conv(x, name + ".dw1", stride, 1, depthwise=True)
        y = self.conv(y, name + ".pw1").relu()
        y = self.conv(y, name + ".dw2", padding=1, depthwise=True)
        y = self.conv(y, name + ".pw2")
        return (x + y).relu() if x.shape == y.shape else y.relu()

    def full(self, pixels):
        x = self.conv(pixels, "stem", 2, 1).relu()
        taps = []
        for i in range(15):
            x = self.bottleneck(x, f"backbone.{i}", 2 if i in (2, 5, 8, 11) else 1)
            if i in (4, 7, 10):
                taps.append(x)
        x = self.conv(x, "top_conv").relu()
        for level, tap in enumerate(reversed(taps)):
            x = F.interpolate(x, size=tap.shape[-2:], mode="bilinear", align_corners=False)
            x += self.conv(tap, f"lateral_convs.{2-level}").relu()
            for i in range(2 if level < 2 else 1):
                x = self.bottleneck(x, f"decoder_levels.{level}.{i}")
            if level < 2:
                x = self.conv(x, f"decoder_reduce_convs.{level}").relu()
        def head(name, channels):
            y = self.conv(self.conv(x, name + "_conv"), name + "_dw", 2, 1, depthwise=True)
            # TF depth-to-space orders channels by subpixel and then feature.
            return y.reshape(2, 2, channels, 24, 24).permute(3, 0, 4, 1, 2).reshape(-1, channels)
        return [(48, head("cls", 1).flatten(), head("reg", 16))]

    def landmarks(self, crop):
        x = F.prelu(self.conv(F.pad(crop, (0, 1, 0, 1)), "stem", 2), self.weights["prelu_stem.weight"])
        for i in range(17):
            x = self.blaze(x, f"blocks.{i}", 2 if i in (2, 5, 8, 11, 14) else 1, True)
        x = F.prelu(self.conv(x, "head_reduce"), self.weights["prelu_head_reduce.weight"])
        x = self.blaze(x, "head_block", 1, True)
        return self.conv(x, "head_landmarks").reshape(478, 3)[:, :2]


def crop(pixels, center, basis, size, padding):
    h, w = pixels.shape[-2:]
    axis = torch.arange(size) / size - .5
    y, x = torch.meshgrid(axis, axis, indexing="ij")
    points = torch.stack([x, y], -1) @ basis.T + center
    grid = (2 * points + 1) / points.new_tensor([w, h]) - 1
    return F.grid_sample(pixels, grid[None], align_corners=False, padding_mode=padding)


def first_detection(heads, size):
    detections, scores = [], []
    for grid, logits, raw in heads:
        keep = logits >= 0  # score >= 0.5
        axis = (torch.arange(grid) + .5) / grid
        y, x = torch.meshgrid(axis, axis, indexing="ij")
        centers = torch.stack([x, y], -1).reshape(-1, 2).repeat_interleave(len(raw) // grid**2, dim=0)[keep]
        points = raw[keep].reshape(-1, 8, 2) / size
        midpoint, half = centers + points[:, 0], points[:, 1] / 2
        detections.append(torch.cat([(midpoint - half)[:, None], (midpoint + half)[:, None], points[:, 2:] + centers[:, None]], 1))
        scores.append(logits[keep].sigmoid())
    boxes, scores = torch.cat(detections), torch.cat(scores)
    valid = (boxes[:, 1] > boxes[:, 0]).all(dim=1)
    boxes, scores = boxes[valid], scores[valid]
    if not len(scores):
        return None
    best = scores.argmax()
    bounds = boxes[:, :2].reshape(-1, 4)
    same = box_iou(bounds[best][None], bounds)[0] > .5
    return (boxes[same] * scores[same, None, None]).sum(0) / scores[same].sum()


@torch.inference_mode()
def mask(image, folder):
    weights = load_file(str(paths(folder, [NAME], verify=True)[NAME]))
    pixels = torch.from_numpy(np.array(image)).permute(2, 0, 1)[None].float()
    side = max(image.size)
    origin = torch.tensor(image.size).float() / 2
    for variant, size in (("short", 128), ("full", 192)):
        model = Network(weights, "detector_" + variant)
        picture = crop(pixels, origin, torch.eye(2) * side, size, "zeros") / 127.5 - 1
        heads = model.short(picture) if variant == "short" else model.full(picture)
        detection = first_detection(heads, size)
        if detection is not None:
            break  # The node caps each detector at one face before resolving ties in favor of short.
    if detection is None:
        raise ValueError("MediaPipe found no face in the target image")
    corners = (detection - .5) * side + origin
    center = corners[:2].mean(0)
    dx, dy = corners[3] - corners[2]
    angle = torch.atan2(dy, dx)
    c, s = angle.cos(), angle.sin()
    basis = torch.stack([c, -s, s, c]).reshape(2, 2) * (1.5 * (corners[1] - corners[0]))
    points = Network(weights, "mesh").landmarks(crop(pixels / 255, center, basis, 192, "border"))
    points = (points / 192 - .5) @ basis.T + center
    edges = weights["topology.face_oval"].tolist()
    neighbors = {}
    for a, b in edges:
        neighbors.setdefault(a, []).append(b)
        neighbors.setdefault(b, []).append(a)
    ring = [edges[0][0]]
    while len(ring) < len(neighbors):
        ring.append(next(i for i in neighbors[ring[-1]] if i not in ring))
    output = Image.new("L", image.size)
    ImageDraw.Draw(output).polygon([tuple(p) for p in points[ring].tolist()], fill=255)
    if output.getbbox() is None:
        raise ValueError("MediaPipe face landmarks lie outside the target image")
    return torch.from_numpy(np.array(output)).float().div_(255)
