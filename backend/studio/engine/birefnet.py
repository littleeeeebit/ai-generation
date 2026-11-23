"""BiRefNet inference for Freefield's pinned Swin-L foreground-matte workflow."""

from collections import OrderedDict

import torch
from torch import nn
from torch.nn import functional as F
from torchvision.models.swin_transformer import PatchMerging, SwinTransformerBlock
from torchvision.ops import deform_conv2d
from safetensors.torch import load_file

from studio.engine.catalogue import ENTRIES
from studio.engine.comic_dependencies import valid


NAME = "freefield-birefnet"


def checkpoint(models):
    entry = ENTRIES[NAME]
    path = models / entry.dir / entry.files[0]
    if not valid(path, entry.sha256):
        raise ValueError(f"Missing or invalid BiRefNet checkpoint; run python tools/fetch_models.py {NAME}")
    return path


class Backbone(nn.Module):
    def __init__(self):
        super().__init__()
        self.patch_embed = nn.ModuleDict({"proj": nn.Conv2d(3, 192, 4, 4), "norm": nn.LayerNorm(192)})
        self.layers = nn.ModuleList()
        for i, depth in enumerate((2, 2, 18, 2)):
            dim = 192 * 2**i
            layer = nn.ModuleDict({"blocks": nn.Sequential(*[
                SwinTransformerBlock(dim, dim // 32, [12, 12], [6 * (j % 2)] * 2) for j in range(depth)
            ])})
            if i < 3:
                layer["downsample"] = PatchMerging(dim)
            self.layers.append(layer)
            self.add_module(f"norm{i}", nn.LayerNorm(dim))

    def forward(self, x):
        x = self.patch_embed["norm"](self.patch_embed["proj"](x).permute(0, 2, 3, 1))
        features = []
        for i, layer in enumerate(self.layers):
            x = layer["blocks"](x)
            features.append(getattr(self, f"norm{i}")(x).permute(0, 3, 1, 2))
            if "downsample" in layer:
                x = layer["downsample"](x)
        return features


class DeformConv(nn.Module):
    def __init__(self, kernel):
        super().__init__()
        padding = kernel // 2
        self.offset_conv = nn.Conv2d(64, 2 * kernel**2, kernel, padding=padding)
        self.modulator_conv = nn.Conv2d(64, kernel**2, kernel, padding=padding)
        self.regular_conv = nn.Conv2d(64, 256, kernel, padding=padding, bias=False)

    def forward(self, x):
        return deform_conv2d(x, self.offset_conv(x), self.regular_conv.weight,
                             padding=self.regular_conv.padding, mask=2 * self.modulator_conv(x).sigmoid())


def branch(kernel):
    return nn.Sequential(OrderedDict(atrous_conv=DeformConv(kernel), bn=nn.BatchNorm2d(256), relu=nn.ReLU()))


def resize(x, size):
    return F.interpolate(x, size=size, mode="bilinear", align_corners=True)


class Pyramid(nn.Module):
    def __init__(self):
        super().__init__()
        self.aspp1 = branch(1)
        self.aspp_deforms = nn.ModuleList(branch(k) for k in (1, 3, 7))
        self.global_avg_pool = nn.Sequential(nn.AdaptiveAvgPool2d(1), nn.Conv2d(64, 256, 1, bias=False),
                                             nn.BatchNorm2d(256), nn.ReLU())
        self.conv1 = nn.Conv2d(5 * 256, 64, 1, bias=False)
        self.bn1 = nn.BatchNorm2d(64)

    def forward(self, x):
        features = [self.aspp1(x), *(layer(x) for layer in self.aspp_deforms),
                    resize(self.global_avg_pool(x), x.shape[-2:])]
        return self.bn1(self.conv1(torch.cat(features, dim=1))).relu()


def decoder_block(channels, out):
    return nn.Sequential(OrderedDict(conv_in=nn.Conv2d(channels, 64, 3, padding=1), bn_in=nn.BatchNorm2d(64),
                                     relu_in=nn.ReLU(), dec_att=Pyramid(), conv_out=nn.Conv2d(64, out, 3, padding=1),
                                     bn_out=nn.BatchNorm2d(out)))


class Decoder(nn.Module):
    def __init__(self):
        super().__init__()
        for i, (grid, out) in enumerate(zip((1, 4, 8, 16, 32), (48, 96, 192, 384, 384)), 1):
            self.add_module(f"ipt_blk{i}", nn.Sequential(OrderedDict(
                conv1=nn.Conv2d(3 * grid**2, 64, 3, padding=1), conv_out=nn.Conv2d(64, out, 3, padding=1))))
        for i, (channels, out) in enumerate(zip((480, 960, 1920, 3456), (192, 384, 768, 1536)), 1):
            self.add_module(f"decoder_block{i}", decoder_block(channels, out))
            if i >= 2:
                self.add_module(f"lateral_block{i}", nn.Sequential(OrderedDict(conv=nn.Conv2d(out, out, 1))))
                self.add_module(f"gdt_convs_{i}", nn.Sequential(nn.Conv2d(out, 16, 3, padding=1),
                                                               nn.BatchNorm2d(16), nn.ReLU()))
                self.add_module(f"gdt_convs_attn_{i}", nn.Sequential(nn.Conv2d(16, 1, 1)))
        self.conv_out1 = nn.Sequential(nn.Conv2d(240, 1, 1))

    def inject(self, i, rgb, x):
        b, c, h, w = rgb.shape
        height, width = x.shape[-2:]
        # The pinned decoder packs patches column first, then row, then RGB.
        patches = rgb.reshape(b, c, h // height, height, w // width, width)
        patches = patches.permute(0, 4, 2, 1, 3, 5).reshape(b, -1, height, width)
        return torch.cat((x, getattr(self, f"ipt_blk{i}")(patches)), dim=1)

    def forward(self, rgb, features):
        x = features[-1]
        for i in (4, 3, 2, 1):
            x = getattr(self, f"decoder_block{i}")(self.inject(i + 1, rgb, x))
            if i > 1:
                guide = getattr(self, f"gdt_convs_{i}")(x)
                x = x * getattr(self, f"gdt_convs_attn_{i}")(guide).sigmoid()
                lateral = getattr(self, f"lateral_block{i}")(features[i - 2])
                x = resize(x, lateral.shape[-2:]) + lateral
        return self.conv_out1(self.inject(1, rgb, resize(x, rgb.shape[-2:])))


class BiRefNet(nn.Module):
    def __init__(self):
        super().__init__()
        self.bb = Backbone()
        self.squeeze_module = nn.Sequential(decoder_block(5760, 3072))
        self.decoder = Decoder()

    def forward(self, x):
        features = self.bb(x)
        small = self.bb(resize(x, (x.shape[-2] // 2, x.shape[-1] // 2)))
        features = [torch.cat((a, resize(b, a.shape[-2:])), dim=1) for a, b in zip(features, small)]
        size = features[-1].shape[-2:]
        features[-1] = self.squeeze_module(torch.cat([resize(f, size) for f in features[:-1]] + [features[-1]], dim=1))
        return self.decoder(x, features)


def load(models):
    path = checkpoint(models)
    with torch.device("meta"):
        model = BiRefNet()
    weights = {}
    for key, value in load_file(str(path)).items():
        if key.startswith(("decoder.conv_ms_spvn_", "decoder.gdt_convs_pred_")):
            continue  # Supervision heads are used only during training.
        key = key.replace(".mlp.fc1.", ".mlp.0.").replace(".mlp.fc2.", ".mlp.3.")
        if key.endswith("relative_position_index"):
            value = value.flatten().long()
        weights[key] = value
    model.load_state_dict(weights, strict=True, assign=True)
    return model.eval().requires_grad_(False).to(device="cuda", dtype=torch.float32)
