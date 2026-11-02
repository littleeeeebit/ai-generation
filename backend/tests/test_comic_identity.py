"""Comic plan 24: an Anima panel draws its staged leads from their first references (SnapRef), the
identity check picks among candidates before aesthetics, and a sheet's reference is drawn on Anima.
Fake t2i, scorer and tagger; synthetic sheets, dictionary and images."""

import pytest
from conftest import wait_for
from fastapi.testclient import TestClient
from test_comic import FakeDetail, FakeI2I, FakeT2I, get, render_panel
from test_comic_candidates import (  # noqa: F401 - an autouse fixture
    Scorer,
    install_scorer,
    keep,
    synthetic_sizes,
)
from test_comic_moss import rendered, stored, two_leads
from test_comic_rollback import checkout, start_reader

from studio.api.app import create_app
from studio.comic import identity, runner, service
from studio.engine import tags
from studio.engine.registry import ModelRegistry
from studio.engine.tagger import Tag
from studio.pipelines.base import registry
from studio.recipes.character import POSE, CharacterReference
from studio.recipes.comic import ComicCrop, ComicRender

GENERAL = ["1girl", "short_hair", "long_hair", "black_hair", "blonde_hair", "bob_cut", "school_uniform", "red_ribbon",
           "cardigan", "green_eyes", "ponytail", "closed_eyes", "smile", "park", "bench"]  # fmt: skip


MINA = ["long_hair", "black_hair"]  # test_comic_moss's sheets: "mina, 1girl, long hair, black hair"
HANA = ["short_hair", "blonde_hair"]


class StubTagger:
    """Stands in for the PixAI tagger: each call answers with the next of `answers` (tag names, or an
    exception it raises), then with both leads' tags."""

    available = True

    def __init__(self):
        self.answers: list[list[str]] = []
        self.calls = 0

    def vocabulary(self):
        return frozenset(GENERAL)

    def tag(self, image):
        self.calls += 1
        answer = self.answers.pop(0) if self.answers else MINA + HANA
        if isinstance(answer, Exception):
            raise answer
        return [Tag(n, 0, 0.9) for n in answer]


@pytest.fixture
def w(settings, fake, tmp_path):
    install_scorer(settings)
    dictionary = tmp_path / "tags.csv"
    dictionary.write_text("name,type,count\n" + "".join(f"{n},0,9\n" for n in GENERAL), encoding="utf-8")

    class World:
        t2i, i2i, detail, scorer, tagger = FakeT2I(), FakeI2I(), FakeDetail(faces=1), Scorer(), StubTagger()

    world = World()
    world.render = ComicRender(None, dictionary, settings, world.scorer, tagger=world.tagger)
    pipelines = registry(world.render, world.t2i, world.i2i, world.detail, ComicCrop(), CharacterReference(), fake)
    with TestClient(create_app(settings, pipelines, ModelRegistry({})), base_url="http://127.0.0.1") as c:
        world.c = c
        yield world


def stage(w, ep):
    return get(w.c, ep)["panels"][ep["pages"][0]["panels"][0]["id"]]


# --- the references -------------------------------------------------------------------------------------


def test_an_anima_panel_stitches_its_staged_leads_references_the_right_one_on_the_right(w):
    ep, mina, hana, refs = two_leads(w.c, renderer="anima")
    ep = rendered(w.c, ep)
    [req] = w.t2i.requests
    # Mina speaks first, so she stands on the right (staging runs right to left): her picture is the right half.
    assert req["snapref"] == {"images": [refs["hana"][0], refs["mina"][0]]}
    assert "on the right" in req["prompt"] and "on the left" in req["prompt"]  # the render hint names the sides
    assert stage(w, ep)["snapshot"]["pictures"] == [{"lead": mina, "artifact_id": refs["mina"][0]},
                                                   {"lead": hana, "artifact_id": refs["hana"][0]}]  # fmt: skip


def test_a_lead_without_a_reference_is_drawn_from_tags_with_a_notice(w):
    ep, _, hana, refs = two_leads(w.c, renderer="anima")
    w.c.patch(f"/characters/{hana}", json={"references": []})
    ep = rendered(w.c, ep)
    assert w.t2i.requests[0]["snapref"] == {"images": [refs["mina"][0]]}
    found = [n["message"] for n in runner.notices(stored(w.c, ep)) if n["stage"] == "render"]
    assert "Page 1, panel 1: Hana has no reference picture, so is drawn from tags" in found


def test_no_reference_at_all_sends_no_snapref(w):
    ep, mina, hana, _ = two_leads(w.c, renderer="anima")
    for lead in (mina, hana):
        w.c.patch(f"/characters/{lead}", json={"references": []})
    rendered(w.c, ep)
    assert "snapref" not in w.t2i.requests[0]


# --- the identity check ---------------------------------------------------------------------------------


def test_the_identity_tags_are_hair_eyes_and_outfit_the_prompt_asks_for():
    d = tags.Dictionary({n: 0 for n in GENERAL})
    sheet = "1girl, short black hair, bob cut, school uniform, red ribbon, closed eyes, smile"
    prompt = "1girl, short black hair, bob cut, school uniform, red ribbon, closed eyes, smile, park"
    assert identity.tags_of([sheet], prompt, d) == ["short_hair", "black_hair", "bob_cut", "school_uniform", "red_ribbon"]
    # Monochrome asks for no colour; an outfit the prompt dropped is not asked of the picture.
    assert identity.tags_of([sheet], prompt.replace(", school uniform", ""), d, monochrome=True) == ["short_hair", "bob_cut"]


def test_candidates_under_the_threshold_are_dropped_before_scoring(w):
    ep, *_ = two_leads(w.c, renderer="anima")
    w.tagger.answers = [MINA + HANA, ["long_hair"]]  # the second shows a quarter of the four
    ep = rendered(w.c, ep, count=2)
    group = stage(w, ep)["candidates"]
    first, second = group["items"]
    # in the panel's lead order: Hana, then Mina
    assert first["identity"] == {"agreement": 1.0, "found": HANA + MINA, "missed": []}
    assert second["status"] == "dropped" and second["identity"] == {"agreement": 0.25, "found": ["long_hair"], "missed": [*HANA, "black_hair"]}
    assert group["selected_index"] == 0 and group["selected_by"] == "single" and w.scorer.calls == []
    assert "identity" in group["timing"]


@pytest.mark.parametrize("count", [1, 5, 8])
def test_a_panel_none_of_whose_candidates_agree_renders_as_many_again_at_a_higher_strength(w, count):
    ep, *_ = two_leads(w.c, renderer="anima")
    w.tagger.answers = [[]] * count  # the first `count` agree with nothing; the retry's all agree
    w.scorer.values = [0.5] * count
    ep = rendered(w.c, ep, count=count)
    group = stage(w, ep)["candidates"]
    assert [r.get("snapref", {}).get("strength") for r in w.t2i.requests] == [None] * count + [1.0] * count
    assert [c["index"] for c in group["items"]] == list(range(2 * count))
    assert [c["status"] for c in group["items"]] == ["dropped"] * count + ["scored" if count > 1 else "rendered"] * count
    assert [c["strength"] for c in group["items"]] == [None] * count + [1.0] * count
    assert [c["seed"] for c in group["items"]] == [group["base_seed"] + i for i in range(2 * count)]
    assert [len(p) for p in w.scorer.calls] == ([count] if count > 1 else [])  # only those that agree are scored
    assert group["selected_index"] == count and group["selected_by"] == ("score" if count > 1 else "single")
    run = service._current_run(service.state(stored(w.c, ep)), ep["pages"][0]["panels"][0]["id"])
    assert [s["candidate"] for s in run["steps"]] == list(range(2 * count)) and all(s["outputs"] for s in run["steps"])


# Forms of a group none of whose candidates ever agrees: (count, references kept, tagger answers).
NONE_AGREE = {
    "one candidate without references (no retry)": (1, False, [[]]),
    "two candidates and their retry": (2, True, [[], [], ["long_hair"], ["long_hair", "black_hair"]]),
}


@pytest.mark.parametrize("form", NONE_AGREE)
def test_with_none_agreeing_none_is_selected_and_the_user_keeps_one(w, form):
    count, references, answers = NONE_AGREE[form]
    ep, mina, hana, _ = two_leads(w.c, renderer="anima")
    if not references:
        for lead in (mina, hana):
            w.c.patch(f"/characters/{lead}", json={"references": []})
    w.tagger.answers = list(answers)
    ep = rendered(w.c, ep, count=count)
    st, pid = stage(w, ep), ep["pages"][0]["panels"][0]["id"]
    group = st["candidates"]
    assert [c["status"] for c in group["items"]] == ["dropped"] * len(answers) and w.scorer.calls == []
    assert group["selected_index"] is None and group["selected_by"] is None and group["selections"] == []
    assert "identity" in group["score_error"] and st["run_status"] == "review"
    assert get(w.c, ep)["pages"][0]["panels"][0]["image_id"] is None  # nothing kept for the panel by itself
    last = len(answers) - 1
    doc = keep(w.c, get(w.c, ep), pid, last)  # a dropped one, kept by hand
    group = doc["panels"][pid]["candidates"]
    assert group["selected_index"] == last and group["selected_by"] == "manual"
    assert doc["pages"][0]["panels"][0]["image_id"] is not None


class Died(RuntimeError):
    """Not a ScoreError: the job fails, to be resumed."""


# Where a run fails after its identity retry was planned: (first run's tagger answers, scorer failure).
AFTER_RETRY = {
    "tagging the retry": ([[], [], Died("tagger")], None),
    "scoring the retry": ([[], []], Died("scorer")),
}


@pytest.mark.parametrize("where", AFTER_RETRY)
def test_a_resumed_run_never_retries_its_group_again(w, where):
    answers, fail = AFTER_RETRY[where]
    ep, *_ = two_leads(w.c, renderer="anima")
    w.tagger.answers, w.scorer.fail = list(answers), fail
    r = render_panel(w.c, get(w.c, ep), count=2)
    assert wait_for(w.c, r.json()["job_id"], "done", "failed")["status"] == "failed"
    assert len(w.t2i.requests) == 4 and stage(w, ep)["resume"] == []
    w.tagger.answers, w.scorer.fail = [[]] * 4, None  # the resume finds none agreeing either
    r = render_panel(w.c, get(w.c, ep), count=None, resume=True)
    assert r.status_code == 202, r.text
    assert wait_for(w.c, r.json()["job_id"], "done")["status"] == "done"
    group = stage(w, ep)["candidates"]
    assert len(w.t2i.requests) == 4 and [c["index"] for c in group["items"]] == [0, 1, 2, 3]
    assert [c["strength"] for c in group["items"]] == [None, None, 1.0, 1.0]
    assert group["selected_index"] is None and [c["status"] for c in group["items"]] == ["dropped"] * 4
    run = service._current_run(service.state(stored(w.c, ep)), ep["pages"][0]["panels"][0]["id"])
    assert run["steps"] == []  # the resume planned nothing to render


PR_BASE = "962d721d39226bf163f15075fc9bf0844b195631"  # the reader this branch must roll back to


@pytest.fixture(scope="module")
def pr_base(tmp_path_factory):
    return checkout(tmp_path_factory, PR_BASE)


def test_a_checked_group_reads_and_edits_on_the_pr_base_and_keeps_its_checks(w, settings, pr_base):
    ep, *_ = two_leads(w.c, renderer="anima")
    w.tagger.answers = [[]] * 7 + [["long_hair"]]  # none of eight agree: a retry of eight, indices 8..15
    w.scorer.values = [0.1] * 7 + [0.9]
    ep = rendered(w.c, ep, count=8)
    before = stage(w, ep)["candidates"]
    assert before["selected_index"] == 15 and len(before["items"]) == 16
    run = service._current_run(service.state(stored(w.c, ep)), ep["pages"][0]["panels"][0]["id"])
    base_items = run["candidates"]["items"]  # what the PR base reads: its own fields and statuses only
    assert len(base_items) == 8 and not any(k in c for c in base_items for k in service.HELD)
    assert {c["status"] for c in base_items} <= {"pending", "rendered", "scored", "failed"}
    for edit in (False, True):
        result = start_reader(pr_base, settings, ep["id"], edit=edit)
        assert result.returncode == 0, result.stderr
        after = stage(w, ep)["candidates"]
        assert after["items"] == before["items"] and after["selected_index"] == 15 and after["selected_by"] == "score"


# --- the sheet's reference ------------------------------------------------------------------------------


def test_the_sheet_reference_is_drawn_on_anima_and_becomes_its_first_reference(w):
    from test_characters import upload

    old = upload(w.c)
    r = w.c.post("/characters", json={"name": "Hana", "tags": "1girl, short black hair, bob cut", "references": [old]})
    cid = r.json()["id"]
    r = w.c.post(f"/characters/{cid}/reference")
    assert r.status_code == 202, r.text
    assert wait_for(w.c, r.json()["id"], "done", "failed")["status"] == "done"
    [req] = w.t2i.requests
    assert req["prompt"] == f"1girl, short black hair, bob cut, {POSE}" and req["ratios"] == ["2:3"]
    refs = w.c.get("/characters").json()[0]["references"]
    assert len(refs) == 2 and refs[1] == old
    assert w.c.get(f"/artifacts/{refs[0]}").json()["pipeline"] == "t2i.anima"


def test_a_sheet_without_tags_draws_no_reference(w):
    cid = w.c.post("/characters", json={"name": "Nobody", "tags": ""}).json()["id"]
    assert w.c.post(f"/characters/{cid}/reference").status_code == 422
    assert w.c.post("/characters/999/reference").status_code == 404
