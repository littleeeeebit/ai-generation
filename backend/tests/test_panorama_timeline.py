import io
import base64
import json
from contextlib import ExitStack

import numpy as np
import pytest
from PIL import Image
from video_footage import FOOTAGE, waveform

from studio import panorama as pano, panorama_world as world, storage
from studio.panorama_media import SceneFrames, VideoReader
from studio.panorama_timeline import at_frame
from studio.pipelines.base import ArtifactRef, RunContext
from studio.pipelines.panorama_video import PanoramaVideo, VideoRequest
from studio.jobs.store import Artifact, Store


def test_position_handles_shortest_turn_and_trim_use_one_material_clock():
    a = {"yaw_deg": 170, "pitch_deg": 0, "roll_deg": 0}
    b = {**a, "yaw_deg": -170}
    scene = pano.Scene.model_validate({
        "stickers": [{"id": "s", "asset": 1}], "timeline": {"length": 11, "tracks": {
            "camera": {"lanes": {"rotation": [{"frame": 0, "value": a}, {"frame": 10, "value": b}],
                                 "position": [{"frame": 0, "value": [0,0,0], "handles": {"out": [0,2,0]}},
                                              {"frame": 10, "value": [2,0,0]}]}},
            "sky:s": {"clip": {"start": 3, "trim": 2, "duration": 4}, "lanes": {
                "opacity": [{"frame": 2, "value": 0, "easing": "hold"}, {"frame": 4, "value": 1}]}}}}})
    middle = at_frame(scene, 5)
    assert abs(abs(middle.camera.yaw) - 180) < 1e-4
    assert middle.camera.position[1] > .7
    assert not at_frame(scene,2).stickers and not at_frame(scene,7).stickers
    assert at_frame(scene,4).stickers[0].opacity == 0 and middle.stickers[0].opacity == 1
    assert scene.camera.yaw == 0 and scene.stickers[0].opacity == 1


@pytest.mark.parametrize("delayed", [False, True])
def test_depth_sequence_keeps_its_rgb_and_surface_together(tmp_path, delayed):
    with ExitStack() as stack:
        clip = VideoReader(FOOTAGE, stack)
        rgb = np.stack([np.asarray(clip.sample(t).resize((8, 8))) for t in (0, 1, 2)])
    buf = io.BytesIO()
    np.savez(buf, mode="mono", image=rgb, depth=np.broadcast_to(np.arange(1,4)[:, None, None], (3,8,8)))
    sequence = world.import_geometry(tmp_path, ".npz", buf.getvalue())
    if delayed:
        sequence.update(depth_times=[.25,.5,.75], depth_fps=4)
    scene = pano.Scene(world=[pano.WorldObject(id="depth", **sequence)],
                       camera=pano.Camera(width=32, height=32), timeline=pano.Timeline(length=5,fps=4))
    expected = []
    for index, geometry in enumerate([sequence["geometry"], *sequence["depth_frames"]]):
        with np.load(world.asset_path(tmp_path, geometry)) as grid:
            np.testing.assert_array_equal(grid["image"], rgb[index])
            assert (grid["depth"] == index + 1).all()
        still = scene.model_copy(update={"world": [pano.WorldObject(id="depth", geometry=geometry)]})
        with SceneFrames(still, tmp_path, ({}, {})) as renderer:
            expected.append(np.asarray(renderer.render(0)[0]))
    assert len({frame.tobytes() for frame in expected}) == 3
    with SceneFrames(scene, tmp_path, ({}, {})) as renderer:
        for i in (3, 0, 1, 2, 4):
            image, _ = renderer.render(i)
            c = np.asarray(image)[16,16,:3]
            index = i - int(delayed)
            if 0 <= index < 3:
                np.testing.assert_array_equal(np.asarray(image), expected[index])
                assert len(renderer.geometry) == 1
            else:
                assert c.tolist() == [32,32,32]


def test_embedded_gltf_clip_moves_the_same_triangle_on_the_material_clock(tmp_path):
    positions = np.array([[-1,-1,-2], [1,-1,-2], [0,1,-2]], "<f4")
    times = np.array([0,1], "<f4")
    shifts = np.array([[0,0,0], [2,0,0]], "<f4")
    binary = positions.tobytes() + times.tobytes() + shifts.tobytes()
    header = {"asset":{"version":"2.0"}, "scene":0, "scenes":[{"nodes":[0]}], "nodes":[{"mesh":0}],
              "meshes":[{"primitives":[{"attributes":{"POSITION":0}}]}],
              "buffers":[{"byteLength":len(binary), "uri":"data:application/octet-stream;base64," + base64.b64encode(binary).decode()}],
              "bufferViews":[{"buffer":0,"byteOffset":offset,"byteLength":size} for offset,size in [(0,36),(36,8),(44,24)]],
              "accessors":[{"componentType":5126,"bufferView":i,"count":n,"type":t}
                           for i,(n,t) in enumerate([(3,"VEC3"),(2,"SCALAR"),(2,"VEC3")])],
              "animations":[{"name":"slide","channels":[{"sampler":0,"target":{"node":0,"path":"translation"}}],
                             "samplers":[{"input":1,"output":2}]}]}
    data = json.dumps(header).encode()
    result = world.import_geometry(tmp_path, ".gltf", data)
    assert result["animations"] == {"slide": 1}
    meshes = world.load_asset(".gltf", data)
    np.testing.assert_allclose(meshes.sample("slide", 2, .25)[0].vertices, positions + [1,0,0])


def test_export_keeps_audio_and_samples_the_preview_at_every_frame(tmp_path):
    store = Store(tmp_path / "test.db")
    outputs = tmp_path / "outputs"
    outputs.mkdir()
    video = outputs / "source.mp4"
    storage.ffmpeg("-i", FOOTAGE, "-t", "1", "-vf", "fps=8,scale=128:64", "-c:a", "aac", video)
    try:
        row = store.add(Artifact(job_id=1, kind="video", path="outputs/source.mp4", pipeline="upload",
                                 width=128, height=64, request_json="{}"))
        req = VideoRequest.model_validate({"scene_id": "clip", "revision": 1, "scene": {"background": row.id,
            "camera": {"width": 128, "height": 64, "projection": "erp"}, "timeline": {"length": 8, "fps": 8,
            "tracks": {"background": {"clip": {"start": 1, "trim": 3, "duration": 4}}}}}},
            context={"models_dir": tmp_path/"models", "artifacts": lambda _: ArtifactRef("video", video, 128, 64)})
        ctx = RunContext(None, lambda _: None, scratch=tmp_path, with_store=lambda fn: fn(store))
        art, = PanoramaVideo().run(req, ctx)
        assert art.parents == [row.id] and storage.probe(art.file)["audio_codec"] == "aac"
        source_audio, rendered = waveform(video)[0], waveform(art.file)[0]
        # Trimming three frames and delaying one at 8 fps aligns these interior samples at 32 kHz.
        assert np.corrcoef(source_audio[13000:27000], rendered[5000:19000])[0, 1] > .95
        assert np.abs(rendered[:3000]).max() < .001
        with ExitStack() as stack:
            source = VideoReader(video, stack)
            result = VideoReader(art.file, stack)
            first = np.asarray(result.sample(0)).copy()
            for i in range(8):
                image = result.sample(i / 8)
                assert image and image.size == (128,64)
                expected = source.sample((i+2) / 8) if 1 <= i <= 4 else Image.new("RGB", image.size, "#202020")
                assert np.abs(np.asarray(image, dtype=float) - np.asarray(expected)).mean() < 7
            assert result.sample(1) is None
            assert np.array_equal(result.sample(0), first)
    finally:
        store.close()


def test_crossview_reads_the_whole_reference_or_rejects_the_duration():
    from studio.pipelines.panorama_crossview import read_clip

    frames, meta = read_clip(FOOTAGE, (64, 64), 141, lambda: None)
    assert frames.shape == (124, 64, 64, 3)
    assert meta["fps"] == 24 and meta["audio_codec"] == "aac"
    with pytest.raises(ValueError, match="exceeds the requested target duration"):
        read_clip(FOOTAGE, (64, 64), 107, lambda: None)


def test_crossview_guide_shares_target_positions_and_reference_audio_stays_conditioned():
    import torch
    from diffusers.modular_pipelines.minimax_h3.references import MiniMaxH3VideoReference
    from studio.engine import h3

    visual = torch.empty(1, 24, 2, 4, 4)
    guide = torch.empty(1, 24, 2, 2, 4)
    audio = torch.empty(8, 32)
    ref = MiniMaxH3VideoReference(frames=[], audio=audio)
    (pos, tags, vi, ai, ti), ncv, nca = h3.guided_layout([1, 1], ref, visual, audio, guide, 22, (64, 32))
    assert (ncv, nca) == (12, 8)
    assert torch.equal(pos[vi[:4]], pos[vi[ncv:ncv + 4]])
    assert ai[0] == len(ti) + 4
    assert torch.all(tags[vi] == h3.VIDEO_TAG)
    assert torch.all(tags[ai] == h3.AUDIO_TAG)


@pytest.mark.parametrize("pipeline", ["crossview", "h3", "wan"])
def test_cancel_during_final_encoding_publishes_no_video(pipeline, tmp_path, monkeypatch):
    from contextlib import nullcontext
    from unittest.mock import MagicMock

    from diffusers.modular_pipelines.minimax_h3.encoders import MiniMaxH3Ref2VATextEncoderStep
    from studio.pipelines import h3, i2v_wan22, panorama_crossview as cross
    from studio.pipelines.base import Cancelled
    from video_footage import rgb_frames

    frames = rgb_frames(count=22)
    engine, req = MagicMock(), MagicMock()
    ctx = RunContext(engine, lambda _: None, scratch=tmp_path)
    encoded = []

    def finish_encoding(video, *args):
        assert video is frames
        encoded.append(True)
        ctx.cancel.set()

    monkeypatch.setattr(storage, "write_video", finish_encoding)
    if pipeline == "crossview":
        runner = cross.PanoramaCrossView()
        req.width = req.height = req._source.width = req._source.height = 64
        monkeypatch.setattr(cross, "read_clip", lambda *args: (frames, {}))
        monkeypatch.setattr(cross.lora, "h3_apply", lambda *args: None)
        monkeypatch.setattr(MiniMaxH3Ref2VATextEncoderStep, "_gather_vision_features", lambda *args: ([], [], [], []))
        monkeypatch.setattr(MiniMaxH3Ref2VATextEncoderStep, "_build_presentation", lambda *args: ([], []))
        monkeypatch.setattr(cross.h3, "encode", lambda *args: None)
        monkeypatch.setattr(cross, "on_gpu", lambda *_: nullcontext())
        monkeypatch.setattr(cross, "encode_clip", lambda *args: None)
        monkeypatch.setattr(cross.h3, "sample", lambda *args, **kwargs: (None, None))
        monkeypatch.setattr(cross.h3, "decode_video", lambda *args: frames)
        monkeypatch.setattr(cross.h3, "decode_audio", lambda *args: MagicMock())
    elif pipeline == "h3":
        runner = h3.T2VAH3()
        monkeypatch.setattr(runner, "write_prompt", lambda *args: ("", None))
        monkeypatch.setattr(runner, "_generate", lambda *args: (frames, None))
    else:
        runner = i2v_wan22.I2VWan22()
        req._last = None
        monkeypatch.setattr(i2v_wan22, "_image", lambda *args: None)
        monkeypatch.setattr(runner, "motion_prompt", lambda *args: ("", None))
        monkeypatch.setattr(runner, "_sample", lambda *args: frames)

    with pytest.raises(Cancelled):
        next(iter(runner.run(req, ctx)))
    assert encoded == [True]
