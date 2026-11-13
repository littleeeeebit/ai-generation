"""Independent rewrite checks preserve surface meaning and all punctuation and symbols."""

import json

import pytest
from studio.comic import dialogue, script
from test_comic_script import (
    TWO,
    Scripted,
    build_panels,
    line,
    pnl,
    psnap,
    spoken_line,
)

MARKS = [
    pytest.param('"{}"', id="ascii_double_quotes"),
    pytest.param("'{}'", id="ascii_single_quotes"),
    pytest.param("“{}”", id="double_quotes"),
    pytest.param("‘{}’", id="single_quotes"),
    pytest.param("「{}」", id="corner_quotes"),
    pytest.param("『{}』", id="double_corner_quotes"),
    pytest.param("({})", id="parentheses"),
    pytest.param("（{}）", id="fullwidth_parentheses"),
    pytest.param("[{}]", id="brackets"),
    pytest.param("【{}】", id="lenticular_brackets"),
    pytest.param("—{}", id="dash"),
    pytest.param("–{}", id="short_dash"),
    pytest.param(":{}", id="colon"),
    pytest.param(";{}", id="semicolon"),
    pytest.param("/{}", id="slash"),
    pytest.param("_{}_", id="underscore"),
    pytest.param("※{}", id="reference_mark"),
    pytest.param("♫{}", id="music_mark"),
    pytest.param("+{}", id="plus_symbol"),
    pytest.param("`{}`", id="modifier_symbols"),
    pytest.param("₹{}", id="currency_symbol"),
    pytest.param("“[{}]”", id="nested_punctuation"),
]


@pytest.mark.parametrize("form", MARKS)
@pytest.mark.parametrize("removed", [True, False], ids=["removed", "preserved"])
def test_every_punctuation_or_symbol_is_preserved_in_the_accepted_rewrite(form, removed):
    snap = psnap()
    snap["leads"].append({"id": 8, "name": "준", "tags": "1boy"})
    source = form.format("나는  도와줄게.")
    candidate = "나는 도와줄게." if removed else form.format("나는 도와줄게.")
    doc = build_panels(snap, pnl("p1", 1, lines=[line(source)]), *TWO[1:])
    fake = Scripted(spoken=[json.dumps({"lines": [spoken_line("L1", candidate, source)]}, ensure_ascii=False)])
    result = script.speak(fake, doc, snap, "gemini", "m", lambda: None, None)
    assert doc.panels[0].lines[0].text == (source if removed else candidate)
    assert result["rewritten"] == (0 if removed else 1)
    if removed:
        assert result["retained"] == [{"key": "L1", "reason": "punctuation"}]


@pytest.mark.parametrize("source, candidate", [
    pytest.param("나는 네 짐을 들어 줄게.", "난 네 짐을 들어 줄게.", id="speaker_topic"),
    pytest.param("너는 내 짐을 들어 줄래?", "넌 내 짐을 들어 줄래?", id="listener_topic"),
    pytest.param("나를 도와줄래?", "날 도와줄래?", id="speaker_object"),
    pytest.param("너를 도와줄게.", "널 도와줄게.", id="listener_object"),
    pytest.param("나는  네 짐을 들어 줄게.", "난 네 짐을 들어 줄게.", id="whitespace"),
])
def test_verified_contractions_keep_the_same_action_roles_and_endings(source, candidate):
    assert dialogue.surface_edits({"L1": source}, {"L1": candidate}) == {"L1"}


@pytest.mark.parametrize("source, candidate", [
    pytest.param("나는 너를 도와준다.", "너는 나를 도와준다.", id="exchanged_roles"),
    pytest.param("내가 네 짐을 들어 줄까?", "네가 내 짐을 들어 줄까?", id="possessor"),
    pytest.param("내가 네 짐을 들어 줄까?", "내가 네 짐을 들어 줄래?", id="speech_act"),
    pytest.param("나는 도와줄게.", "나는 도와줄 거야.", id="ending"),
    pytest.param("나는 안 도와줄게.", "나는 도와줄게.", id="negation"),
    pytest.param("나는 너를 도와줄게.", "너를 도와줄게.", id="omitted_subject"),
    pytest.param("나를 도와줄래?", "나를 도와주실래요?", id="register"),
    pytest.param("비가 내렸다.", "비가 내린다.", id="past_to_present"),
    pytest.param("문이 닫혀 있다.", "문이 닫혀 있었다.", id="present_to_past"),
    pytest.param("곧 비가 오겠다.", "곧 비가 왔다.", id="future_to_past"),
    pytest.param("비 오는 오후.", "비가 오는 오후.", id="narration_fragment"),
    pytest.param("아버지가 방에 들어간다.", "아버지 가방에 들어간다.", id="changed_word_boundary"),
    pytest.param("“나는 도와줄게.”", "나는 “도와줄게.”", id="moved_quotation"),
    pytest.param('"나는 도와줄게."', '"난 도와줄게."', id="ambiguous_contracted_noun"),
    pytest.param("나는 새를 봤어.", "난 새를 봤어.", id="verb_homograph"),
])
def test_unverified_word_or_grammar_changes_keep_the_original(source, candidate):
    assert dialogue.surface_edits({"L1": source}, {"L1": candidate}) == set()


def test_identical_bm25_keyword_scores_cannot_authorize_exchanged_roles(monkeypatch):
    from rank_bm25 import BM25Plus

    seen = []

    class Measured(BM25Plus):
        def get_scores(self, query):
            scores = super().get_scores(query)
            seen.append(scores)
            return scores

    monkeypatch.setattr("rank_bm25.BM25Plus", Measured)
    source = "나는 너를 도와준다."
    reversed_roles = "너는 나를 도와준다."
    assert dialogue.surface_edits({"L1": source, "L2": reversed_roles}, {"L1": reversed_roles}) == set()
    assert len(seen) == 1 and seen[0][0] == seen[0][1] and seen[0][0] > 0

