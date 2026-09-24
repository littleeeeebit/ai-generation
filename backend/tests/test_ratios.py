import pytest
from conftest import wait_for
from fastapi.testclient import TestClient
from PIL import Image
from pydantic import ValidationError
from studio.api.app import create_app
from studio.engine.registry import ModelRegistry
from studio.pipelines.base import Output, registry
from studio.pipelines.t2i_anima import T2IAnima, T2IAnimaRequest, size

PRESETS = ["1:1", "4:5", "5:4", "3:4", "4:3", "2:3", "3:2", "9:16", "16:9", "21:9"]
CTX = {"loras_dir": None}  # no LoRAs in these requests; the context only has to exist


def req(**kw) -> T2IAnimaRequest:
    return T2IAnimaRequest.model_validate({"prompt": "x", **kw}, context=CTX)


def sized(r: T2IAnimaRequest) -> tuple[int, int]:
    [ratio] = r.ratios
    return size(ratio, r.megapixels)


@pytest.mark.parametrize("ratio", PRESETS)
def test_presets_at_one_megapixel(ratio):
    w, h = size(ratio, 1.0)
    assert w % 16 == 0 and h % 16 == 0
    assert abs(w * h / 1024**2 - 1) < 0.03


def test_exact_sizes_and_legacy_requests():
    assert size("832:1216", 832 * 1216 / 1024**2) == (832, 1216)
    assert sized(req(width=896, height=1152)) == (896, 1152)
    assert sized(req(width=896)) == (896, 1024)
    assert sized(req(height=896)) == (1024, 896)
    # Fields the input carries win over the copied pair.
    r = req(width=896, height=1152, ratios=["16:9"])
    assert (r.ratios, r.megapixels) == (["16:9"], 896 * 1152 / 1024**2)
    r = req(width=896, height=1152, megapixels=2.0)
    assert (r.ratios, r.megapixels) == (["896:1152"], 2.0)


@pytest.mark.parametrize("width", [None, [], 896.5, "wide", 1000, 2048])
def test_malformed_legacy_size_is_a_validation_error(width):
    # Phase 1 refused these as a 422; a TypeError here would be a 500, and 896.5 must not truncate.
    with pytest.raises(ValidationError):
        req(width=width, height=1152)


def test_out_of_bounds_ratio_is_named():
    with pytest.raises(ValidationError, match="21:4"):
        req(ratios=["1:1", "21:4"], megapixels=2.0)
    with pytest.raises(ValidationError):
        req(ratios=["16x9"])


def test_shuffle_bag_draws_each_ratio_once_per_round():
    p = T2IAnima()
    pool = ["2:3", "3:2", "1:1"]
    draws = [p.draw(pool) for _ in range(6)]
    assert sorted(draws[:3]) == sorted(pool) and sorted(draws[3:]) == sorted(pool)
    assert p.draw(["4:5"]) == "4:5"


class SizedFake:
    """t2i.anima's request and size math, painting a blank image instead of running a model."""

    name = "t2i.anima"
    Request = T2IAnimaRequest

    def run(self, r, ctx):
        ratio = r.ratios[0]
        img = Image.new("RGB", size(ratio, r.megapixels))
        params = r.model_copy(update={"ratios": [ratio]}).model_dump()
        return [Output(image=img, seed=r.seed, params=params)]


def test_copied_phase1_params_reproduce_the_size(settings):
    phase1 = {
        "prompt": "a cat",
        "negative_prompt": "bad",
        "width": 896,
        "height": 1152,
        "steps": 30,
        "cfg": 4.5,
        "sampler": "euler",
        "scheduler": "sgm_uniform",
        "shift": 3.0,
        "seed": 5,
        "batch": 1,
    }
    app = create_app(settings, registry(SizedFake()), ModelRegistry({}))
    with TestClient(app, base_url="http://127.0.0.1") as c:
        job = c.post("/jobs", json={"pipeline": "t2i.anima", "request": phase1}).json()
        assert wait_for(c, job["id"], "done", "failed")["status"] == "done"
        [art] = c.get("/artifacts").json()["items"]
        bad = {**phase1, "width": None}
        assert c.post("/jobs", json={"pipeline": "t2i.anima", "request": bad}).status_code == 422
    assert (art["width"], art["height"]) == (896, 1152)
