"""Phase 13: panel candidates and the provisional scorer. Fake t2i and fake scores; the scorer's
label mapping and probability are checked on synthetic tensors and a synthetic config."""

import hashlib
import importlib.util
import json
import math
from pathlib import Path

import pytest
import torch
from conftest import wait_for
from fastapi.testclient import TestClient
from test_comic import (
    FakeDetail,
    FakeT2I,
    get,
    new_episode,
    render_panel,
    save,
    wait_for_asset,
    with_prompt,
)
from test_comic_prompts import ColourExpander

from studio.api.app import create_app
from studio.comic import scoring
from studio.comic.models import Score, seeds
from studio.engine.registry import ModelRegistry
from studio.pipelines.base import registry
from studio.recipes.comic import ComicRender


class Scorer:
    """Stands in for scoring.score_images: `values` in order, or raises `fail`. Records its calls."""

    def __init__(self):
        self.values: list[float] = []
        self.fail: Exception | None = None
        self.calls: list[list] = []

    def __call__(self, paths, manifest):
        self.calls.append(list(paths))
        assert all(p.is_file() for p in paths) and manifest["scorer"] == scoring.SCORER
        if self.fail:
            raise self.fail
        return [Score(value=v, scorer=manifest["scorer"], version=manifest["version"], preprocess=manifest["preprocess"])
                for v in self.values[: len(paths)]]  # fmt: skip


SIZES = dict(scoring.SIZES)  # the real pins, before synthetic_sizes patches them


@pytest.fixture(autouse=True)
def synthetic_sizes(monkeypatch):
    """install_scorer's files are empty; their pinned sizes are 0 here unless a test restores SIZES."""
    monkeypatch.setattr(scoring, "SIZES", dict.fromkeys(SIZES, 0))


def install_scorer(settings):
    """A scorer folder whose manifest names the pins; its files are empty (the fake never reads them)."""
    d = scoring.model_dir(settings)
    d.mkdir(parents=True)
    for f in (scoring.WEIGHTS, *scoring.KEPT):
        (d / f).write_bytes(b"")
    (d / scoring.MANIFEST).write_text(json.dumps({"pins": scoring.pins()}), encoding="utf-8")


@pytest.fixture
def t2i():
    return FakeT2I()


@pytest.fixture
def scorer():
    return Scorer()


def app_client(settings, t2i, fake, scorer, expander=None, tags=None):
    app = create_app(settings, registry(ComicRender(expander, tags, settings, scorer), t2i, fake, FakeDetail()), ModelRegistry({}))
    return TestClient(app, base_url="http://127.0.0.1")


@pytest.fixture
def c(settings, t2i, fake, scorer):
    install_scorer(settings)
    with app_client(settings, t2i, fake, scorer) as client:
        yield client


@pytest.fixture
def bare(settings, t2i, fake, scorer):
    """No scorer installed."""
    with app_client(settings, t2i, fake, scorer) as client:
        yield client


def stage_of(client, ep):
    doc = get(client, ep)
    pid = doc["pages"][0]["panels"][0]["id"]
    return doc, doc["panels"][pid], doc["pages"][0]["panels"][0]


def rendered(client, ep, count=None, **more):
    r = render_panel(client, ep, count=count, **more)
    assert r.status_code == 202, r.text
    job = wait_for(client, r.json()["job_id"], "done", "failed", "cancelled")
    return job, *stage_of(client, ep)


def keep(client, doc, panel_id, index, revision=None):
    """Keep a candidate; with face detail on (phase 14) a run details it first: waited for here."""
    r = client.post(f"/comics/{doc['id']}/panels/{panel_id}/keep",
                    json={"expected_revision": doc["revision"] if revision is None else revision, "candidate_index": index})
    assert r.status_code == 200, r.text
    after = r.json()
    if after["panels"][panel_id]["status"] == "running":
        wait_for(client, after["panels"][panel_id]["job_id"], "done")
        after = get(client, after)
    return after


def test_one_candidate_never_loads_the_scorer(bare, t2i, scorer):
    ep = with_prompt(bare, new_episode(bare))
    job, doc, stage, panel = rendered(bare, ep, count=1)
    assert job["status"] == "done" and scorer.calls == []
    group = stage["candidates"]
    assert group["count"] == 1 and group["selected_by"] == "single" and group["items"][0]["score"] is None
    assert panel["image_id"] == group["items"][0]["raw_artifact_id"] and len(t2i.requests) == 1
    assert doc["scorer_missing"] and "fetch_comic_scorer.py" in doc["scorer_missing"]


def test_more_than_one_needs_the_scorer_before_any_render(bare, t2i, settings):
    ep = with_prompt(bare, new_episode(bare))
    r = render_panel(bare, ep, count=None)  # the episode's default, 2
    assert r.status_code == 422 and "fetch_comic_scorer.py" in r.text and "Models screen" in r.text
    assert t2i.requests == []
    # Files gone between submit and run: the run fails with the reason, nothing rendered.
    install_scorer(settings)
    t2i.gate.clear()
    r = render_panel(bare, ep, count=2)
    assert r.status_code == 202, r.text
    (scoring.model_dir(settings) / scoring.MANIFEST).unlink()
    t2i.gate.set()
    wait_for(bare, r.json()["job_id"], "failed")
    _, stage, _ = stage_of(bare, ep)
    assert stage["status"] == "failed" and "provisional scorer" in stage["error"] and t2i.requests == []


def test_default_two_candidates_are_seeded_saved_scored_and_the_best_kept(c, t2i, scorer):
    scorer.values = [0.2, 0.9]
    ep = with_prompt(c, new_episode(c))
    assert ep["settings"]["candidates"] == 2
    job, doc, stage, panel = rendered(c, ep)
    assert job["status"] == "done"
    group = stage["candidates"]
    base = group["base_seed"]
    assert [q["seed"] for q in t2i.requests] == [c_["seed"] for c_ in group["items"]] == seeds(base, 2) == [base, (base + 1) % 2**32]
    assert all(q["batch"] == 1 for q in t2i.requests) and stage["snapshot"]["candidates"]["seeds"] == seeds(base, 2)
    assert [i["status"] for i in group["items"]] == ["scored", "scored"]
    assert [i["score"]["value"] for i in group["items"]] == [0.2, 0.9] and group["items"][1]["score"]["version"] == scoring.REVISION
    assert group["selected_index"] == 1 and group["selected_by"] == "score"
    assert panel["image_id"] == group["items"][1]["raw_artifact_id"] and panel["seed"] == base + 1
    assert len(scorer.calls) == 1 and len(scorer.calls[0]) == 2  # scored once, both raw images
    assert set(stage["outputs"]) == {i["raw_artifact_id"] for i in group["items"]}
    assert {"render", "score", "total"} <= group["timing"].keys()
    assert doc["render_estimate"]["samples"] == 2 and doc["render_estimate"]["low"] <= doc["render_estimate"]["high"]


def test_a_tie_keeps_the_lower_index(c, scorer):
    scorer.values = [0.5, 0.5, 0.5]
    ep = with_prompt(c, new_episode(c))
    _, _, stage, _ = rendered(c, ep, count=3)
    assert stage["candidates"]["selected_index"] == 0


@pytest.mark.parametrize("fail", [scoring.ScoreError("the scorer gave [[nan, 0.1]], not 2 finite logits"),
                                  scoring.ScoreError("the scorer does not load as pinned: size mismatch")])
def test_a_failed_score_invents_nothing_and_the_user_keeps_one(c, scorer, fail):
    scorer.fail = fail
    ep = with_prompt(c, new_episode(c))
    job, doc, stage, panel = rendered(c, ep)
    group = stage["candidates"]
    assert job["status"] == "done" and stage["status"] == "review"
    assert group["selected_index"] is None and group["score_error"] == str(fail)
    assert all(i["score"] is None and i["status"] == "rendered" for i in group["items"])
    assert panel["image_id"] is None  # nothing chosen for it
    accept = {"expected_revision": doc["revision"], "run_id": stage["run_id"], "input_hash": stage["input_hash"]}
    r = c.post(f"/comics/{doc['id']}/stages/render/accept", json=accept)
    assert r.status_code == 422 and "keep one" in r.text
    doc = keep(c, doc, panel["id"], 1)
    group = doc["panels"][panel["id"]]["candidates"]
    assert doc["pages"][0]["panels"][0]["image_id"] == group["items"][1]["raw_artifact_id"]
    assert group["selected_by"] == "manual" and [s["by"] for s in group["selections"]] == ["manual"]
    accept |= {"expected_revision": doc["revision"], "run_id": doc["panels"][panel["id"]]["run_id"]}  # the run that detailed it
    assert c.post(f"/comics/{doc['id']}/stages/render/accept", json=accept).status_code == 200


def test_keeping_another_candidate_keeps_every_image(c, scorer):
    scorer.values = [0.9, 0.1]
    ep = with_prompt(c, new_episode(c))
    _, doc, stage, panel = rendered(c, ep)
    first, second = (i["raw_artifact_id"] for i in stage["candidates"]["items"])
    assert panel["image_id"] == first
    accept = {"expected_revision": doc["revision"], "run_id": stage["run_id"], "input_hash": stage["input_hash"]}
    doc = c.post(f"/comics/{doc['id']}/stages/render/accept", json=accept).json()
    export = c.post(f"/comics/{doc['id']}/exports", json={"expected_revision": doc["revision"], "format": "png", "page_ids": [doc["pages"][0]["id"]]})
    assert export.status_code == 200, export.text
    assert not get(c, doc)["exports"][0]["stale"]
    doc = keep(c, doc, panel["id"], 1)
    stage = doc["panels"][panel["id"]]
    assert doc["pages"][0]["panels"][0]["image_id"] == second and doc["pages"][0]["panels"][0]["seed"] == stage["candidates"]["items"][1]["seed"]
    assert stage["run_status"] == "review"  # another image than the accepted one: to review again
    assert [s["by"] for s in stage["candidates"]["selections"]] == ["score", "manual"]
    assert not doc["panels"][panel["id"]]["image_stale"]
    assert [e["stale"] for e in doc["exports"]] == [True]  # the page shows another image now
    assets = {a["id"] for a in c.get(f"/comics/{doc['id']}/assets").json()}
    assert {first, second} <= assets and c.get(f"/artifacts/{first}").status_code == 200
    assert c.get("/artifacts").json()["items"] == []  # still out of the gallery
    again = c.post(f"/comics/{doc['id']}/panels/{panel['id']}/keep", json={"candidate_index": 1, "expected_revision": 1})
    assert again.status_code == 200 and again.json()["revision"] == doc["revision"]  # the kept one: nothing changes
    reopened = get(c, doc)
    assert reopened["pages"][0]["panels"][0]["image_id"] == second
    # A panel edited since cannot keep from candidates made for what it was.
    reopened["pages"][0]["panels"][0]["prompt"] = "1boy, rain"
    doc = save(c, reopened).json()
    r = c.post(f"/comics/{doc['id']}/panels/{panel['id']}/keep", json={"expected_revision": doc["revision"], "candidate_index": 0})
    assert r.status_code == 409


def test_an_interrupted_group_resumes_only_its_missing_candidates(c, t2i, scorer):
    scorer.values = [0.3, 0.8, 0.1]
    ep = with_prompt(c, new_episode(c))
    t2i.after.clear()  # the first candidate's image is saved; its step is not done
    run = render_panel(c, ep, count=3).json()
    [first] = wait_for_asset(c, ep)
    c.delete(f"/jobs/{run['job_id']}")
    t2i.after.set()
    wait_for(c, run["job_id"], "cancelled")
    doc, stage, panel = stage_of(c, ep)
    group = stage["candidates"]
    assert stage["status"] == "cancelled" and panel["image_id"] is None
    assert [i["status"] for i in group["items"]] == ["rendered", "pending", "pending"]
    assert group["items"][0]["raw_artifact_id"] == first["id"] and stage["resume"] == [1, 2]
    assert len(t2i.requests) == 1
    r = render_panel(c, doc, count=None, resume=True)
    assert r.status_code == 202, r.text
    wait_for(c, r.json()["job_id"], "done")
    doc, stage, panel = stage_of(c, ep)
    group2 = stage["candidates"]
    assert [q["seed"] for q in t2i.requests[1:]] == [i["seed"] for i in group["items"][1:]]  # only the missing two
    assert group2["base_seed"] == group["base_seed"] and group2["items"][0]["raw_artifact_id"] == first["id"]
    assert len(scorer.calls[-1]) == 3 and group2["selected_index"] == 1 and stage["resume"] is None
    assert panel["image_id"] == group2["items"][1]["raw_artifact_id"]
    assert len(c.get(f"/comics/{doc['id']}/assets").json()) == 3
    # Nothing left to resume, and a resume request says so.
    assert render_panel(c, doc, count=None, resume=True).status_code == 422
    assert render_panel(c, doc, count=2, resume=True).status_code == 422  # never both


def test_a_resume_after_every_render_only_scores(c, t2i, scorer):
    scorer.values = [0.1, 0.7]
    ep = with_prompt(c, new_episode(c))
    scorer.fail = RuntimeError("the process died while scoring")  # not a ScoreError: the job fails unscored
    r = render_panel(c, ep, count=2).json()
    wait_for(c, r["job_id"], "failed")
    doc, stage, _ = stage_of(c, ep)
    assert stage["status"] == "failed" and stage["resume"] == []
    scorer.fail = None
    n = len(t2i.requests)
    r = render_panel(c, doc, count=None, resume=True)
    wait_for(c, r.json()["job_id"], "done")
    _, stage, panel = stage_of(c, ep)
    assert len(t2i.requests) == n and stage["candidates"]["selected_index"] == 1 and panel["image_id"] is not None


def test_a_resume_keeps_the_expansion_its_candidates_share(settings, t2i, fake, scorer, tmp_path):
    install_scorer(settings)
    tags = tmp_path / "tags.csv"
    tags.write_text("name,type,count\n1girl,0,9\nred_eyes,0,9\nsmile,0,9\nblue_sky,0,9\n", encoding="utf-8")
    expander = ColourExpander()
    scorer.values = [0.4, 0.6]
    with app_client(settings, t2i, fake, scorer, expander, tags) as c:
        ep = new_episode(c)
        ep["pages"][0]["panels"][0]["prompt"] = "holding cup"
        ep = save(c, ep, settings={**ep["settings"], "expand": {"provider": "gemini", "model": None}}).json()
        t2i.after.clear()
        run = render_panel(c, ep, count=2).json()
        wait_for_asset(c, ep)
        c.delete(f"/jobs/{run['job_id']}")
        t2i.after.set()
        wait_for(c, run["job_id"], "cancelled")
        doc, stage, _ = stage_of(c, ep)
        r = render_panel(c, doc, count=None, resume=True)
        wait_for(c, r.json()["job_id"], "done")
        _, stage2, _ = stage_of(c, ep)
    assert len(expander.locked) == 1  # expanded once for the whole group
    assert t2i.requests[0]["prompt"] == t2i.requests[1]["prompt"] == stage2["snapshot"]["prompt"]
    assert stage2["snapshot"]["expanded"] and stage2["snapshot"]["expand"] == stage["snapshot"]["expand"]


def test_the_label_mapping_is_rebuilt_from_id2label():
    raw = {"model_type": "beit", "id2label": {"0": "not_aesthetic", "1": "aesthetic"},
           "label2id": {"Afghan hound, Afghan": 160, "tench, Tinca tinca": 0}, "num_hidden_layers": 1}  # fmt: skip
    cfg = scoring.config(raw)
    assert cfg.num_labels == 2 and cfg.label2id == {"not_aesthetic": 0, "aesthetic": 1}
    assert cfg.id2label == {0: "not_aesthetic", 1: "aesthetic"}
    with pytest.raises(scoring.ScoreError):
        scoring.config({**raw, "id2label": {"0": "aesthetic", "1": "not_aesthetic"}})


def test_the_score_is_the_probability_of_label_one():
    p = scoring.probability(torch.tensor([[0.0, 2.0]]))
    assert math.isclose(p, 1 / (1 + math.exp(-2)), rel_tol=1e-9)
    assert scoring.probability(torch.tensor([[3.0, -1.0]])) < 0.5
    for bad in (torch.tensor([[float("nan"), 0.1]]), torch.tensor([[0.0, float("inf")]]), torch.tensor([[0.1, 0.2, 0.3]])):
        with pytest.raises(scoring.ScoreError):
            scoring.probability(bad)


def tiny_scorer(d, monkeypatch, tensors=None):
    """A one-layer 32 px BEiT in `d` (or `tensors` as its weights), pinned by monkeypatch to its own
    hashes, so load() and score_images run as they do on the real model. Returns its manifest."""
    from safetensors.torch import save_file
    from transformers import BeitForImageClassification

    raw = {"model_type": "beit", "id2label": {"0": "not_aesthetic", "1": "aesthetic"}, "num_hidden_layers": 1,
           "hidden_size": 32, "num_attention_heads": 2, "intermediate_size": 64, "image_size": 32, "patch_size": 16}  # fmt: skip
    pre = {"image_processor_type": "BeitImageProcessor", "size": {"height": 32, "width": 32}, "do_center_crop": False}
    (d / "config.json").write_text(json.dumps(raw), encoding="utf-8")
    (d / "preprocessor_config.json").write_text(json.dumps(pre), encoding="utf-8")
    torch.manual_seed(0)
    save_file(tensors or BeitForImageClassification(scoring.config(raw)).state_dict(), d / scoring.WEIGHTS)
    digest = {f: hashlib.sha256((d / f).read_bytes()).hexdigest() for f in ("config.json", "preprocessor_config.json")}
    monkeypatch.setattr(scoring, "SOURCE", {**scoring.SOURCE, **digest})
    monkeypatch.setattr(scoring, "WEIGHTS_SHA256", hashlib.sha256((d / scoring.WEIGHTS).read_bytes()).hexdigest())
    return {"dir": str(d), "scorer": scoring.SCORER, "version": scoring.REVISION, "preprocess": digest["preprocessor_config.json"]}


def test_a_misshapen_scorer_is_refused(tmp_path, monkeypatch):
    model = tiny_scorer(tmp_path, monkeypatch, {"classifier.weight": torch.zeros(3, 32)})
    with pytest.raises(scoring.ScoreError, match="does not load as pinned"):
        scoring.load(model)


@pytest.mark.parametrize("name", ["config.json", "preprocessor_config.json", scoring.WEIGHTS])
def test_the_scorer_loads_only_bytes_that_match_their_pins(tmp_path, monkeypatch, name):
    from PIL import Image

    model = tiny_scorer(tmp_path, monkeypatch)
    Image.new("RGB", (48, 40), (90, 120, 200)).save(tmp_path / "a.png")
    [score] = scoring.score_images([tmp_path / "a.png"], model)
    assert 0 <= score.value <= 1 and score.version == scoring.REVISION
    # Same size, one byte changed: refused before anything is built from it.
    data = bytearray((tmp_path / name).read_bytes())
    data[-2] ^= 1
    (tmp_path / name).write_bytes(bytes(data))
    with pytest.raises(scoring.ScoreError, match=f"{name} does not match its pin"):
        scoring.score_images([tmp_path / "a.png"], model)


def test_the_fetch_tool_refetches_a_same_size_damaged_scorer(settings, monkeypatch, capsys):
    tools = Path(__file__).resolve().parents[2] / "tools"
    monkeypatch.syspath_prepend(str(tools))
    spec = importlib.util.spec_from_file_location("fetch_comic_scorer", tools / "fetch_comic_scorer.py")
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    d = scoring.model_dir(settings)
    d.mkdir(parents=True)
    tiny_scorer(d, monkeypatch)
    (d / "README.md").write_text("card", encoding="utf-8")
    monkeypatch.setattr(scoring, "SOURCE", {**scoring.SOURCE, "README.md": hashlib.sha256(b"card").hexdigest()})
    monkeypatch.setattr(scoring, "SIZES", {f: (d / f).stat().st_size for f in SIZES})
    (d / scoring.MANIFEST).write_text(json.dumps({"pins": scoring.pins()}), encoding="utf-8")

    def download(url, path, want):
        raise SystemExit(f"downloading {url}")

    monkeypatch.setattr(tool, "download", download)
    tool.fetch(settings)
    assert "present" in capsys.readouterr().out and scoring.unpinned(settings) is None
    data = bytearray((d / scoring.WEIGHTS).read_bytes())
    data[-2] ^= 1
    (d / scoring.WEIGHTS).write_bytes(bytes(data))
    assert scoring.missing(settings) is None  # the size is right: only the hash tells
    assert "does not match its pin" in scoring.unpinned(settings)
    with pytest.raises(SystemExit, match="downloading"):
        tool.fetch(settings)
    assert "replacing" in capsys.readouterr().out


def test_a_synthetic_model_under_the_real_pins_is_refused(tmp_path, monkeypatch):
    model = tiny_scorer(tmp_path, monkeypatch)
    monkeypatch.undo()  # the real pins again
    with pytest.raises(scoring.ScoreError, match="does not match its pin"):
        scoring.load(model)


def test_the_scorer_is_missing_until_its_manifest_names_the_pins(settings):
    assert scoring.missing(settings) is not None
    install_scorer(settings)
    assert scoring.missing(settings) is None
    m = scoring.model_dir(settings) / scoring.MANIFEST
    m.write_text(json.dumps({"pins": {**scoring.pins(), scoring.WEIGHTS: "0" * 64}}), encoding="utf-8")
    assert "pinned revision" in scoring.missing(settings)


def test_a_partial_install_is_missing(settings, monkeypatch):
    install_scorer(settings)
    monkeypatch.setattr(scoring, "SIZES", SIZES)  # the real sizes: every empty file is short
    assert "provisional scorer" in scoring.missing(settings)
    monkeypatch.setattr(scoring, "SIZES", {**dict.fromkeys(SIZES, 0), scoring.WEIGHTS: SIZES[scoring.WEIGHTS]})
    assert scoring.missing(settings) is not None  # only the weights short


@pytest.mark.parametrize("text", ["[]", '"pins"', "null", "3"])
def test_a_manifest_that_is_not_an_object_is_missing_and_episodes_still_open(bare, settings, text):
    ep = with_prompt(bare, new_episode(bare))
    install_scorer(settings)
    (scoring.model_dir(settings) / scoring.MANIFEST).write_text(text, encoding="utf-8")
    assert "provisional scorer" in scoring.missing(settings)
    doc = get(bare, ep)
    assert "fetch_comic_scorer.py" in doc["scorer_missing"]
    assert rendered(bare, ep, count=1)[0]["status"] == "done"  # one candidate needs no scorer
