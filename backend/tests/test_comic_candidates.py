"""Phase 13: panel candidates and the provisional scorer. Fake t2i and fake scores; the scorer's
label mapping and probability are checked on synthetic tensors and a synthetic config."""

import hashlib
import importlib.util
import json
import math
from pathlib import Path

import pytest
import torch
from conftest import wait_for, scenery_hybrid_pipelines
from fastapi.testclient import TestClient
from test_comic import (
    FakeDetail,
    FakeT2I,
    export_page,
    get,
    new_episode,
    render_panel,
    save,
    wait_for_asset,
    with_prompt,
)

from studio.api.app import create_app
from studio.comic import scoring, service
from studio.comic.models import Score, seeds, PanelCandidate, PanelCandidates, Selection
from studio.jobs.store import Episode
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


def app_client(settings, t2i, fake):
    app = create_app(settings, registry(*scenery_hybrid_pipelines(settings, t2i), t2i, fake), ModelRegistry({}))
    return TestClient(app, base_url="http://127.0.0.1")


@pytest.fixture
def c(settings, t2i, fake, scorer, comic_hybrid_models):
    install_scorer(settings)
    with app_client(settings, t2i, fake) as client:
        yield client


@pytest.fixture
def bare(settings, t2i, fake, scorer, comic_hybrid_models):
    """No scorer installed."""
    with app_client(settings, t2i, fake) as client:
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


def saved_candidates(c, *, selected=0, error=None):
    """Two historical images, readable without starting a retired sampling/scoring recipe."""
    from test_comic_colour import accepted_import, imported
    ep = with_prompt(c, new_episode(c, page_count=1))
    ep = save(c, ep, settings={**ep['settings'], 'renderer': 'anima'}).json()
    pid = ep['pages'][0]['panels'][0]['id'];arts = []
    for colour in [(30, 90, 220), (220, 40, 40)]:
        ep = imported(c, ep, pid, colour);arts.append(ep['pages'][0]['panels'][0]['image_id'])
    ep = accepted_import(c, ep, pid, status='review')
    store = c.app.state.store;row = store.get(Episode, ep['id']);st = service.state(row);ps = service.pages(row)
    run = service._current_run(st, pid)
    group = PanelCandidates(count=2, base_seed=7, selected_index=selected, selected_by='score' if selected is not None else None,
        items=[PanelCandidate(index=i, seed=7+i, raw_artifact_id=art, status='rendered' if error else 'scored',
                              score=None if error else Score(value=.9-.8*i, scorer=scoring.SCORER, version=scoring.REVISION, preprocess='synthetic')) for i,art in enumerate(arts)],
        score_error=error, selections=[] if selected is None else [Selection(index=selected, by='score', at='2026-11-03T00:00:00Z')])
    service.put_group(run, group);run['outputs'] = arts
    ps[0].panels[0].image_id = arts[selected] if selected is not None else None
    service._write(store, row, row.revision, pages_json=service._dump(ps), stage_state_json=json.dumps(st))
    return get(c, ep)


def test_one_candidate_never_loads_the_scorer(bare, t2i, scorer):
    ep = with_prompt(bare, new_episode(bare))
    job, doc, stage, panel = rendered(bare, ep, count=1)
    assert job["status"] == "done" and scorer.calls == []
    group = stage["candidates"]
    assert group["count"] == 1 and group["selected_by"] == "single" and group["items"][0]["score"] is None
    assert panel["image_id"] == group["items"][0]["raw_artifact_id"] and len(t2i.requests) == 1
    assert doc["scorer_missing"] and "fetch_comic_scorer.py" in doc["scorer_missing"]


@pytest.mark.parametrize('legacy_count', [None, 2, 8])
def test_a_legacy_candidate_count_still_queues_only_one_shared_page(bare, t2i, scorer, legacy_count):
    ep = with_prompt(bare, new_episode(bare, page_count=1))
    job, doc, stage, panel = rendered(bare, ep, count=legacy_count)
    assert job['status'] == 'done' and job['pipeline'] == 'comic.hybrid'
    assert len(t2i.requests) == 1 and scorer.calls == []
    assert stage['candidates']['count'] == 1 and len(stage['candidates']['items']) == 1








@pytest.mark.parametrize("fail", [scoring.ScoreError("the scorer gave [[nan, 0.1]], not 2 finite logits"),
                                  scoring.ScoreError("the scorer does not load as pinned: size mismatch")])
def test_a_failed_score_invents_nothing_and_the_user_keeps_one(c, scorer, fail):
    ep = saved_candidates(c, selected=None, error=str(fail))
    doc, stage, panel = stage_of(c, ep)
    group = stage["candidates"]
    assert stage["status"] == "review"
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


def test_keeping_another_candidate_keeps_every_image_without_models_or_new_jobs(c, scorer, settings):
    ep = saved_candidates(c)
    doc, stage, panel = stage_of(c, ep)
    first, second = (i["raw_artifact_id"] for i in stage["candidates"]["items"])
    assert panel["image_id"] == first
    accept = {"expected_revision": doc["revision"], "run_id": stage["run_id"], "input_hash": stage["input_hash"]}
    doc = c.post(f"/comics/{doc['id']}/stages/render/accept", json=accept).json()
    export = export_page(c, doc)
    assert export.status_code == 202, export.text
    assert not get(c, doc)["exports"][0]["stale"]
    from studio.engine.catalogue import ENTRIES
    entry = ENTRIES['moss-charref']
    (settings.models_dir / entry.dir / entry.saved(entry.files[0])).unlink()
    jobs = len(c.app.state.store.jobs('queued', 'running', 'done', 'failed', 'cancelled'))
    doc = keep(c, doc, panel["id"], 1)
    assert len(c.app.state.store.jobs('queued', 'running', 'done', 'failed', 'cancelled')) == jobs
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
