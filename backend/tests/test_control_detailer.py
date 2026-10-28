"""Phase 6: composition controls, control maps, the face detailer."""

import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import torch
from conftest import wait_for
from fastapi.testclient import TestClient
from PIL import Image
from pydantic import ValidationError
from safetensors.torch import save_file
from studio.api.app import create_app
from studio.engine import lllite, preprocess
from studio.engine.registry import ANIMA, ModelRegistry
from studio.pipelines.base import ArtifactRef, registry
from studio.pipelines.control_extract import ControlExtract
from studio.pipelines.detail_face import (
    DetailFace,
    DetailFaceRequest,
    FaceDetailer,
    crop_region,
    ellipse,
    paste,
    work_size,
)
from studio.pipelines.i2i_anima import I2IAnima
from studio.pipelines.inpaint_anima import InpaintAnima
from studio.pipelines.t2i_anima import T2IAnima, T2IAnimaRequest
from test_image_editing import (
    BLOCK_MAP,
    META,
    D,
    FakePipe,
    encoded,
    toy_transformer,
    upload,
)

# --- the controls field ------------------------------------------------------------------------


def refs(tmp_path) -> dict:
    p = tmp_path / "a.png"
    p.touch()
    return {1: ArtifactRef("image", p, 512, 512), 2: ArtifactRef("control", p, 512, 512)}


def t2i(tmp_path, **kw):
    ctx = {"loras_dir": None, "artifacts": refs(tmp_path).get}
    return T2IAnimaRequest.model_validate({"prompt": "x", "engine": 2, **kw}, context=ctx)


def test_controls_are_checked(tmp_path):
    r = t2i(tmp_path, controls=[{"type": "pose", "map": 2}, {"type": "depth", "map": 2, "start": 0.2}])
    assert [(c.strength, c.start, c.end) for c in r.controls] == [(1.5, 0.0, 1.0), (1.0, 0.2, 1.0)]
    assert r.model_dump()["controls"][0]["strength"] == 1.5  # stored as it ran
    for bad, match in [
        ([{"type": "lineart", "map": 2}], "type"),
        ([{"type": "pose", "map": 1}], "is a image, not a control"),
        ([{"type": "pose", "map": 9}], "#9 not found"),
        ([{"type": "any", "map": 2}] * 4, "at most 3"),
        ([{"type": "any", "map": 2, "start": 0.6, "end": 0.4}], "start 0.6 is after end 0.4"),
        ([{"type": "any", "map": 2, "strength": 2.5}], "less than or equal to 2"),
    ]:
        with pytest.raises(ValidationError, match=match):
            t2i(tmp_path, controls=bad)


# --- pose drawing, depth -------------------------------------------------------------------------


def person(**points) -> dict:
    """A person with every point missing except `points`: body index -> (x, y, score)."""
    body = [[0.0, 0.0, 0.0]] * 18
    for i, p in points.items():
        body[int(i[1:])] = list(p)
    return {"body": body, "face": [], "hands": []}


def test_pose_limbs_take_dwposes_palette_and_missing_points_draw_nothing():
    # Neck (1) to right shoulder (2) is limb 0, red; right elbow (3) is under 0.3, so limb 2
    # (shoulder to elbow) is not drawn, nor is its point.
    p = person(b1=(0.5, 0.25, 0.9), b2=(0.25, 0.25, 0.9), b3=(0.25, 0.75, 0.29))
    a = np.asarray(preprocess.draw_pose([p], (512, 512)))  # the detection size: no resize
    assert tuple(a[128, 192]) == (153, 0, 0)  # limb 0's midpoint, at 0.6 of (255, 0, 0)
    assert tuple(a[128, 256]) == preprocess.COLORS[1]  # the neck point, at full colour
    assert tuple(a[256, 128]) == (0, 0, 0) and tuple(a[384, 128]) == (0, 0, 0)
    face = [[0.75, 0.75, 0.9]] + [[0.0, 0.0, 0.0]] * 67
    a = np.asarray(preprocess.draw_pose([{**person(), "face": face}], (512, 512)))
    assert tuple(a[384, 384]) == (255, 255, 255)
    assert np.count_nonzero(a.any(-1)) < 40  # one dot of radius 3, nothing for the rest


def test_pose_is_drawn_at_the_detection_size_and_resized():
    assert preprocess.detect_size(1000, 600) == (832, 512)  # 853.3 rounds to 13 × 64
    im = preprocess.draw_pose([person(b1=(0.5, 0.5, 1.0))], (1000, 600))
    assert im.size == (1000, 600) and im.mode == "RGB"


def test_dwpose_output_becomes_openpose_order():
    """to_people: the neck from both shoulders, COCO indices moved to OpenPose ones."""
    kp = np.zeros((1, 133, 2))
    score = np.zeros((1, 133))
    kp[0, 5], kp[0, 6], score[0, [5, 6]] = (100, 50), (60, 50), 0.9  # COCO left, right shoulder
    kp[0, 0], score[0, 0] = (80, 20), 0.8  # nose
    [p] = preprocess.to_people(kp, score, 200, 100)
    assert p["body"][0] == [0.4, 0.2, 0.8]  # nose stays first
    assert p["body"][1] == [0.4, 0.5, 1.0]  # neck: mean of the shoulders, both seen
    assert p["body"][2] == [0.3, 0.5, 0.9] and p["body"][5] == [0.5, 0.5, 0.9]  # R, L shoulder
    assert len(p["face"]) == 68 and [len(h) for h in p["hands"]] == [21, 21]


def test_rtmw_scores_land_on_the_drawing_threshold(monkeypatch):
    """RTMW scores run about 1-8: its calibrated threshold becomes MIN_SCORE, so a point at it is
    drawn and one under it is not, and the neck follows the scaled shoulders."""
    m = preprocess.Rtmw(Path("unused"))
    kp = np.full((1, 133, 2), 10.0)
    score = np.full((1, 133), 4.0)
    score[0, 0] = preprocess.RTMW_THRESHOLD * 0.99  # the nose just under
    score[0, 9] = preprocess.RTMW_THRESHOLD  # COCO's left wrist exactly at it
    monkeypatch.setattr(m, "raw", lambda image, boxes=None: (kp, score, None))
    [p] = m(Image.new("RGB", (100, 50)))
    drawn = [pt[2] >= preprocess.MIN_SCORE for pt in p["body"]]
    assert drawn == [False] + [True] * 17 and p["body"][7] == [0.1, 0.2, 0.3]  # OpenPose's left wrist
    assert p["body"][1][2] == 1.0 and p["hands"][0][0][2] == round(4.0 / preprocess.RTMW_THRESHOLD * 0.3, 5)


def test_rtmw_not_fetched_names_its_fetch_command(tmp_path):
    with pytest.raises(preprocess.ModelMissing, match="fetch_pose_candidates.py rtmw"):
        preprocess.Rtmw(tmp_path)(Image.new("RGB", (64, 64)))


def test_depth_is_normalised_near_white():
    ramp = np.linspace(0.3, 7.0, 256).reshape(1, 256).repeat(4, 0)  # larger = nearer
    a = np.asarray(preprocess.normalise_depth(ramp))
    assert a.dtype == np.uint8 and a[0, -1] == 255 and a[0, 0] == 0
    assert (np.diff(a[0].astype(int)) >= 0).all()
    assert not np.asarray(preprocess.normalise_depth(np.full((4, 4), 2.0))).any()


# --- face crop geometry --------------------------------------------------------------------------


def test_crop_regions_stay_inside_the_image():
    size = (1000, 600)
    assert crop_region((400, 200, 500, 300), 2.5, size) == (325, 125, 575, 375)
    assert crop_region((0, 0, 60, 80), 2.5, size) == (0, 0, 150, 200)  # moved in, not cut
    assert crop_region((950, 520, 1000, 600), 3.0, size) == (850, 360, 1000, 600)
    assert crop_region((0, 0, 900, 500), 2.5, size) == (0, 0, 1000, 600)  # larger: cut to it


@pytest.mark.parametrize("wh", [(250, 250), (120, 300), (37, 41), (1500, 1200)])
def test_crop_work_size_is_16_aligned_near_one_megapixel(wh):
    w, h = work_size(*wh)
    assert w % 16 == 0 and h % 16 == 0
    if wh[0] * wh[1] < 1024**2:
        assert abs(w * h / 1024**2 - 1) < 0.05 and abs(w / h - wh[0] / wh[1]) < 0.05
    else:
        assert (w, h) == (1504, 1200)  # never shrunk


@pytest.mark.parametrize("feather", [0, 3])
def test_paste_back_leaves_everything_outside_the_ellipse_alone(feather):
    rng = np.random.default_rng(0)
    image = Image.fromarray(rng.integers(0, 256, (120, 160, 3), dtype=np.uint8))
    region = (40, 20, 120, 100)
    alpha = ellipse((80, 80), (20, 20, 60, 60), 4)
    out = paste(image, Image.new("RGB", (80, 80), (255, 0, 255)), region, alpha, feather)
    a, b, inside = np.asarray(out), np.asarray(image), np.zeros((120, 160), bool)
    inside[20:100, 40:120] = np.asarray(alpha) > 0
    assert (a[~inside] == b[~inside]).all()
    assert tuple(a[60, 80]) == (255, 0, 255)


# --- stacked LLLites -----------------------------------------------------------------------------


def write_control(tmp_path: Path, name: str, seed: int) -> Path:
    """A 3-channel (control) LLLite on self_attn_q_proj of all 28 blocks."""
    torch.manual_seed(seed)
    meta = {**META, "lllite.cond_in_channels": "3", "lllite.inpaint_masked_input": "false"}
    a = lllite.arch(meta)
    sd = {f"lllite_conditioning1.{k}": torch.randn_like(v) * 0.1
          for k, v in lllite._Conditioning1(a).state_dict().items()}
    for b in range(28):
        for k, v in lllite.Module(D, a.cond_emb_dim, a.mlp_dim).state_dict().items():
            sd[f"lllite_dit_blocks_{b}_self_attn_q_proj.{k}"] = torch.randn_like(v)
    path = tmp_path / f"{name}.safetensors"
    save_file(sd, path, metadata=meta)
    (tmp_path / "block_map.json").write_text(json.dumps(BLOCK_MAP))
    return path


def test_three_stacked_controls_each_add_their_correction(tmp_path):
    pipe = toy_transformer()
    lllite.install(pipe, tmp_path / "block_map.json")
    q = pipe.transformer.transformer_blocks[BLOCK_MAP[5]].attn1.to_q
    name = f"blocks.{BLOCK_MAP[5]}.self_attn.q_proj"
    x = torch.randn(1, 4, D)
    controls = [
        lllite.Control(write_control(tmp_path, f"c{i}", i), torch.rand(1, 3, 32, 32), strength=0.5 + i)
        for i in range(3)
    ]
    with torch.no_grad():
        lllite.apply(pipe, controls, 3.0)
        state = pipe.studio_lllite
        assert len(state.cache) == 3  # all three kept, none reloaded for the next job
        lllite.at_sigma(state, 0.5)
        assert len(q.lllite) == 3
        want = x
        for c in state.controls:  # in order, each seeing the input the one before corrected
            want = want + c.modules[name](want, c.cond, c.strength)
        want = torch.nn.functional.linear(want, q.weight, q.bias)
        assert torch.allclose(q(x), want, atol=1e-6)
        corrections = [c.modules[name](x, c.cond, c.strength) for c in state.controls]
        assert all(c.abs().sum() > 0 for c in corrections)
        first = state.controls[0].modules
        lllite.apply(pipe, controls[:1], 3.0)
        assert len(state.cache) == 3  # nothing evicted: the same module objects come back
        assert state.controls[0].modules is first


# --- pipelines with fakes -----------------------------------------------------------------------


class FakeDetector:
    def __init__(self, boxes):
        self.found = boxes

    def boxes(self, image):
        return list(self.found)


class FakeDWPose:
    def __call__(self, image):
        p = person(b1=(0.5, 0.25, 0.9), b2=(0.25, 0.25, 0.9))
        return [{**p, "face": [[0.5, 0.1, 0.9]] * 68, "hands": [[[0.1, 0.1, 0.9]] * 21] * 2}]


class FakeTagger:
    available = True

    def vocabulary(self):
        return frozenset()

    def tag(self, image):
        from studio.engine.tagger import Tag
        from studio.engine.tags import GENERAL, RATING

        return [Tag("rating:g", RATING, 0.9), Tag("1girl", GENERAL, 0.99)]


@pytest.fixture
def studio(settings, monkeypatch, tmp_path):
    pipe, applied = FakePipe(), []
    monkeypatch.setattr(
        "studio.pipelines.anima_base.encode",
        lambda p, im: torch.zeros(1, 16, 1, im.height // 8, im.width // 8),
    )
    monkeypatch.setattr(lllite, "apply", lambda p, controls, shift: applied.append(controls))
    monkeypatch.setattr(lllite, "clear", lambda p: applied.append("clear"))
    weights = {}
    for t in ("pose", "depth", "any", "inpaint"):
        weights[t] = tmp_path / f"{t}.safetensors"
        weights[t].touch()
    detector = FakeDetector([(96, 64, 160, 128)])
    detailer = FaceDetailer(detector, weights["inpaint"])
    anima = {"control_weights": {k: weights[k] for k in ("pose", "depth", "any")}}
    pipelines = registry(
        T2IAnima(**anima, detailer=detailer),
        I2IAnima(**anima, detailer=detailer),
        InpaintAnima(**anima, lllite_path=weights["inpaint"]),
        DetailFace(**anima, detailer=detailer, tagger=FakeTagger()),
        ControlExtract(FakeDWPose(), preprocess.Depth(tmp_path / "no-depth"), preprocess.Rtmw(tmp_path / "no-rtmw")),
    )
    app = create_app(settings, pipelines, ModelRegistry({ANIMA: lambda: pipe}))
    with TestClient(app, base_url="http://127.0.0.1") as c:
        yield SimpleNamespace(client=c, pipe=pipe, applied=applied, detector=detector, settings=settings)


def run(s, pipeline, **request):
    job = s.client.post("/jobs", json={"pipeline": pipeline, "request": request})
    assert job.status_code == 200, job.text
    return wait_for(s.client, job.json()["id"], "done", "failed")


def job_artifacts(s, job) -> list[dict]:
    return s.client.get(f"/jobs/{job['id']}/artifacts").json()


def source(s, size=(256, 256)) -> dict:
    return upload(s.client, encoded(Image.new("RGB", size, (200, 100, 50)))).json()["artifact"]


def test_extracted_maps_are_hidden_controls_with_their_points(studio):
    s = studio
    src = source(s)
    # RTMW is the default extractor; unfetched, it fails with its fetch command
    rtmw = run(s, "control.extract", source=src["id"], type="pose")
    assert rtmw["status"] == "failed" and "fetch_pose_candidates.py rtmw" in rtmw["error"]
    job = run(s, "control.extract", source=src["id"], type="pose", extractor="dwpose", detect_hands=False)
    assert job["status"] == "done", job
    [pose] = job_artifacts(s, job)
    req = json.loads(pose["request_json"])
    assert (pose["kind"], json.loads(pose["parent_ids"]), pose["width"]) == ("control", [src["id"]], 256)
    assert req["keypoints"][0]["hands"] == [] and len(req["keypoints"][0]["face"]) == 68
    [grey] = job_artifacts(s, run(s, "control.extract", source=src["id"], type="grey"))
    with Image.open(s.settings.data_dir / grey["path"]) as im:
        assert im.mode == "L" and im.getpixel((0, 0)) == 124  # the source's luminance, ITU-R 601
    # A redraw of edited points: nothing detected, the points stored as sent. DWPose's
    # confidences go past 1 and below 0, and a saved pose carries them back.
    edited = [person(b1=(0.5, 0.5, 1.14), b2=(0.2, 0.2, -1.0))]
    [redrawn] = job_artifacts(s, run(s, "control.extract", source=src["id"], type="pose", keypoints=edited))
    assert json.loads(redrawn["request_json"])["keypoints"][0]["body"][1] == [0.5, 0.5, 1.14]
    assert [a["id"] for a in s.client.get("/artifacts").json()["items"]] == [src["id"]]
    bad = s.client.post("/jobs", json={"pipeline": "control.extract",
                                       "request": {"source": src["id"], "type": "depth", "keypoints": edited}})
    assert bad.status_code == 422
    failed = run(s, "control.extract", source=src["id"], type="depth")  # not fetched
    assert failed["status"] == "failed" and "fetch_models.py depth-anything-v2" in failed["error"]


def test_a_sketch_upload_is_a_control(studio):
    s = studio
    src = source(s)
    r = upload(s.client, encoded(Image.new("RGB", (256, 256), "white")), kind="control", parent=str(src["id"]))
    art = r.json()["artifact"]
    assert (art["kind"], json.loads(art["request_json"])["type"]) == ("control", "sketch")
    assert upload(s.client, encoded(Image.new("RGB", (64, 64))), kind="image", parent=str(src["id"])).status_code == 422


def test_controls_reach_the_lllite_at_the_working_size_and_become_parents(studio):
    s = studio
    src = source(s)
    [pose] = job_artifacts(s, run(s, "control.extract", source=src["id"], type="pose", extractor="dwpose"))
    job = run(s, "t2i.anima", prompt="x", engine=2, ratios=["2:1"], megapixels=0.25,
              controls=[{"type": "pose", "map": pose["id"], "end": 0.5}])
    assert job["status"] == "done", job
    [art] = job_artifacts(s, job)
    assert json.loads(art["parent_ids"]) == [pose["id"]]
    [controls, cleared] = s.applied
    assert cleared == "clear"
    [c] = controls
    assert c.path.name == "pose.safetensors" and (c.strength, c.start, c.end) == (1.5, 0.0, 0.5)
    assert c.image.shape == (1, 3, art["height"], art["width"]) and c.mask is None
    # Inpainting stacks the controls on its own LLLite.
    s.applied.clear()
    mask = upload(s.client, encoded(Image.new("L", (256, 256), 255)), kind="mask", parent=str(src["id"])).json()
    job = run(s, "inpaint.anima", prompt="x", source=src["id"], mask=mask["artifact"]["id"],
              controls=[{"type": "pose", "map": pose["id"]}])
    assert job["status"] == "done", job
    [[inpainting, control], _] = s.applied
    assert inpainting.mask is not None and control.path.name == "pose.safetensors"


def test_detail_faces_adds_a_second_image_made_from_the_first(studio):
    s = studio
    job = run(s, "t2i.anima", prompt="x", engine=2, megapixels=0.25, detail_faces={"face_prompt": "blue eyes"})
    assert job["status"] == "done", job
    original, detailed = job_artifacts(s, job)
    assert json.loads(detailed["parent_ids"]) == [original["id"]]
    for a in (original, detailed):
        assert json.loads(a["request_json"])["detail_faces"]["faces"] == 1
    # Sampled once for the image, once for the face: the crop at ~1 MP with the face prompt.
    assert [c["width"] for c in s.pipe.calls] == [512, 1024]
    [[inpainting], _] = s.applied
    assert inpainting.mask.shape[-2:] == (1024, 1024)


def test_detail_faces_without_a_face_keeps_one_image_and_says_so(studio):
    s = studio
    s.detector.found = []
    src = source(s)
    job = run(s, "i2i.anima", prompt="x", source=src["id"], detail_faces={})
    assert job["status"] == "done", job
    [only] = job_artifacts(s, job)
    assert json.loads(only["request_json"])["detail_faces"]["faces"] == 0
    assert len(s.pipe.calls) == 1


def test_detail_face_action(studio):
    s = studio
    src = source(s)
    job = run(s, "detail.face", source=src["id"], seed=3)  # blank prompt: the tagger's
    assert job["status"] == "done", job
    [art] = job_artifacts(s, job)
    req = json.loads(art["request_json"])
    assert json.loads(art["parent_ids"]) == [src["id"]]
    assert (req["prompt"], req["steps"], req["strength"]) == ("safe, 1girl", 20, 0.4)
    with Image.open(s.settings.data_dir / art["path"]) as im:
        assert im.size == (256, 256)
        assert im.getpixel((0, 0)) == (200, 100, 50) and im.getpixel((128, 96)) == (9, 9, 9)
    s.detector.found = []
    failed = run(s, "detail.face", source=src["id"], prompt="x")
    assert failed["status"] == "failed" and "no face found" in failed["error"]
    assert len(s.pipe.calls) == 1  # the faceless image never reached the model
    # A comic's kept candidate (phase 14): no face saves nothing and the job succeeds.
    none = run(s, "detail.face", source=src["id"], prompt="x", none_ok=True)
    assert none["status"] == "done" and job_artifacts(s, none) == [] and len(s.pipe.calls) == 1
    assert "none_ok" not in DetailFaceRequest.model_json_schema()["properties"]  # not a form field


def test_detail_face_request_accepts_a_blank_prompt(tmp_path):
    ctx = {"loras_dir": None, "artifacts": refs(tmp_path).get}
    r = DetailFaceRequest.model_validate({"source": 1}, context=ctx)
    assert (r.prompt, r.steps, r.crop_factor, r.max_faces) == ("", 20, 2.5, 4)
