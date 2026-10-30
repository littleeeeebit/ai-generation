"""tools/eval_expand.py: the committed eval set and the offline scorer, on a synthetic run."""

import importlib.util
import json

import pytest
from studio.engine import tags
from studio.engine.llm import Expander, Variants, expand_messages, has_hangul
from studio.settings import REPO_ROOT, Settings
from test_expand import FakeServer, completion, variant as fake_variant

spec = importlib.util.spec_from_file_location("eval_expand", REPO_ROOT / "tools" / "eval_expand.py")
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)


def test_the_committed_set_covers_what_it_is_for():
    ideas = tool.ideas()
    assert len(ideas) >= 20 and len({i["id"] for i in ideas}) == len(ideas)
    assert {i["rating"] for i in ideas} == set(tags.RATINGS)
    assert sum(len(i["characters"]) == 1 for i in ideas) >= 8
    assert sum(len(i["characters"]) > 1 for i in ideas) >= 4
    assert all(i["series"] for i in ideas if i["characters"])
    assert sum(has_hangul(i["idea"]) for i in ideas) >= 5


def test_score_counts_tags_characters_and_the_repair_round():
    d = tags.Dictionary({"hatsune_miku": 4, "vocaloid": 3, "1girl": 0, "cloud": 0, "clouds": 6},
                        {"hatsune_miku": 150_000, "vocaloid": 200_000, "1girl": 9_000_000, "cloud": 400_000})
    items = {"miku": {"rating": "safe", "characters": ["hatsune miku"], "series": ["vocaloid"]},
             "sky": {"rating": "safe", "characters": [], "series": []}}

    def variant(chars, general, rating="safe"):
        # one 1girl subject per character, or the general tags as the setting
        subjects = [{"count": "1girl", "character": c, "series": "vocaloid", "appearance": [], "clothing": [],
                     "expression_pose": []} for c in chars]
        return {"rating": rating, "kind": "description", "subjects": subjects, "composition": [],
                "setting": [] if chars else general, "lighting": [], "caption": ""}

    call = {"seconds": 2.0, "usage": {"tokens_in": 1000, "tokens_out": 500}, "error": None}
    run = {"provider": "deepseek", "model": "deepseek-flash", "n": 2, "rows": [
        {"id": "miku", "calls": [call], "variants": [variant(["hatsune miku"], ["1girl"]),
                                                     variant(["miku hatsune"], ["1girl"], "sensitive")],
         "offers": {"miku_hatsune": ["hatsune_miku"]}, "picks": {"miku_hatsune": "hatsune_miku"},
         "repair": {"seconds": 1.0, "usage": {"tokens_in": 100, "tokens_out": 10}}},
        # The first answer did not validate: schema fails, the retry's answer is scored
        {"id": "sky", "calls": [{"seconds": 1.0, "usage": None, "error": "invalid"}, call],
         "variants": [variant([], ["clouds", "zzqx"]), variant([], ["cloud"])], "offers": {}, "picks": {},
         "repair": None,
         # A Korean idea: its translation ran first, on the translator's own model
         "translation": {"seconds": 0.6, "usage": {"model": "gemini-3.5-flash-lite", "tokens_in": 2000, "tokens_out": 0},
                         "error": None}},
    ]}
    plain, repaired = (tool.score_run(d, run, items, r) for r in (False, True))
    # 9 tags: miku hatsune unknown until repaired, clouds fixed, zzqx unknown
    assert plain["hit / fixed / repaired / unknown"] == "66.7 / 11.1 / 0.0 / 22.2 %"
    assert repaired["hit / fixed / repaired / unknown"] == "66.7 / 11.1 / 11.1 / 11.1 %"
    assert (plain["schema"], plain["rating"]) == ("50.0 %", "75.0 %")
    assert (plain["char + series"], repaired["char + series"]) == ("50.0 %", "100.0 %")
    # Seconds: each idea's first call (2 and 1 s) and the translation (0.6 s); the repair row adds
    # the repair's 1 s, over both ideas
    assert (plain["s / call"], repaired["s / call"]) == ("1.8", "2.3")
    # Dollars: two answered calls of $0.0009 at the peak price and the translation's $0.0006 at
    # Gemini's, plus the repair's $0.000042, per idea
    assert (plain["$ / 1k ideas"], repaired["$ / 1k ideas"]) == ("1.20", "1.22")


def test_an_answer_that_fails_the_schema_is_still_charged(tmp_path, monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-test")
    valid = json.dumps({"variants": [fake_variant("1girl").model_dump()]})
    answers = iter(["{not json", valid])
    paid = {"prompt_tokens": 1000, "completion_tokens": 500, "total_tokens": 1500}
    server = FakeServer(lambda path, body: (200, {**completion(next(answers)), "usage": paid}))
    try:
        ex = Expander(Settings(tmp_path), deepseek_url=server.url)
        calls = [tool.timed(ex, expand_messages("", "rain", 1), "deepseek", "deepseek-flash", Variants)[1]
                 for _ in range(2)]
    finally:
        server.close()
    assert calls[0]["error"] == "invalid" and calls[0]["usage"]["tokens_in"] == 1000
    run = {"provider": "deepseek", "model": "deepseek-flash", "n": 1, "rows": [
        {"id": "sky", "calls": calls, "variants": json.loads(valid)["variants"], "offers": {}, "picks": {},
         "repair": None}]}
    d = tags.Dictionary({"1girl": 0})
    sky = {"sky": {"rating": "safe", "characters": [], "series": []}}
    assert tool.score_run(d, run, sky, False)["$ / 1k ideas"] == "1.80"  # both calls, not only the valid one


@pytest.mark.parametrize("finish", ["content_filter", "insufficient_system_resource"])
def test_a_refused_deepseek_answer_is_still_charged(tmp_path, monkeypatch, finish):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-test")
    paid = {"prompt_tokens": 1000, "completion_tokens": 0, "total_tokens": 1000}
    server = FakeServer(lambda path, body: (200, {**completion(None, finish), "usage": paid}))
    try:
        ex = Expander(Settings(tmp_path), deepseek_url=server.url)
        _, call = tool.timed(ex, expand_messages("", "rain", 1), "deepseek", "deepseek-flash", Variants)
    finally:
        server.close()
    assert call["error"] and tool.cost("deepseek-flash", call["usage"]) == pytest.approx(0.0003)


def test_a_stale_offer_marks_the_repair_row():
    d = tags.Dictionary({"long_hair": 0, "hair": 0}, {"long_hair": 900, "hair": 100})
    row = {"id": "x", "calls": [{"seconds": 1.0, "usage": None, "error": None}],
           "variants": [fake_variant("flowing long hair").model_dump()],
           "offers": {"flowing_long_hair": ["long_hair", "hair"]}, "picks": {"flowing_long_hair": "long_hair"},
           "repair": {"seconds": 1.0, "usage": None}}
    run = {"provider": "deepseek", "model": "deepseek-flash", "n": 1, "rows": [row]}
    x = {"x": {"rating": "safe", "characters": [], "series": []}}
    assert tool.stale_offers(d, row) == [] and "stale" not in tool.score_run(d, run, x, True)["row"]
    row["offers"] = {"flowing_long_hair": ["hair"]}  # what an earlier candidates() offered
    assert tool.stale_offers(d, row) == ["flowing_long_hair"]
    assert tool.score_run(d, run, x, True)["row"] == "deepseek-flash + repair (stale: 1 offers differ)"
    assert "stale" not in tool.score_run(d, run, x, False)["row"]  # the no-repair row follows the current module


def test_a_run_where_every_answer_failed_still_scores():
    blocked = {"seconds": 0.3, "usage": None, "error": "invalid"}
    run = {"provider": "gemini", "model": "gemini-3.5-flash-lite", "n": 4, "rows": [
        {"id": "x", "calls": [blocked, blocked], "variants": None, "offers": {}, "picks": {}, "repair": None}]}
    row = tool.score_run(tags.Dictionary({}), run, {"x": {"rating": "explicit", "characters": [], "series": []}}, True)
    assert (row["schema"], row["hit / fixed / repaired / unknown"], row["rare"]) == ("0.0 %", "—", "—")
    assert (row["s / call"], row["$ / 1k ideas"]) == ("0.3", "0.00")


def test_adherence_pools_found_over_the_vocabulary_and_counts_the_outside_apart(tmp_path, capsys):
    assert set(tool.SUBSET) <= {i["id"] for i in tool.ideas()}
    rows = [{"adherence": {"found": ["1girl", "smile"], "missed": ["red_scarf"], "outside": ["dynamic_angle"]}},
            {"adherence": {"found": ["1girl"], "missed": [], "outside": []}},
            {"adherence": None}]  # failed, or never tagged
    run = tmp_path / "render.json"
    run.write_text(json.dumps({"provider": "deepseek", "model": "deepseek-flash", "rows": rows}))
    tool.adherence(type("Args", (), {"runs": [run]}))
    assert capsys.readouterr().out.splitlines()[-1] == (
        "| deepseek-flash | 2 / 3 | 3 / 4 (75.0 %) | 83.3 % | 1 / 5 (20.0 %) |")
