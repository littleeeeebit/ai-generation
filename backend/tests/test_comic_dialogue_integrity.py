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


@pytest.mark.parametrize("source, candidate, recipient", [
    pytest.param("제가 상자를 들고 있는 중입니다.", "제가 상자를 들고 있습니다.", None, id="formal_progressive"),
    pytest.param("제가 상자를 들고 있는 중이에요.", "제가 상자를 들고 있어요.", None, id="polite_progressive"),
    pytest.param("나는 네 상자를 들어 줄 수가 없어.", "난 네 상자 들어 줄 수 없어.", "lead:8", id="live_modal_chain"),
    pytest.param("나는 네 짐을 들어 주고 있는 중이었어.", "난 네 짐 들어 주고 있었어.", "lead:8", id="live_progressive_chain"),
])
def test_formal_and_actual_model_reductions_preserve_the_line_metadata(source, candidate, recipient):
    snap = psnap()
    snap["leads"].append({"id": 8, "name": "준", "tags": "1boy"})
    doc = build_panels(snap, pnl("p1", 1, cast=("c1", "c2"), lines=[line(source)]), *TWO[1:])
    intended = {"actor": "lead:7", "recipient": recipient, "speech_act": "statement"}
    fake = Scripted(spoken=[json.dumps({"lines": [spoken_line("L1", candidate, source, intended)]}, ensure_ascii=False)])
    before = doc.panels[0].lines[0].model_dump()
    result = script.speak(fake, doc, snap, "gemini", "m", lambda: None, None)
    assert doc.panels[0].lines[0].model_dump() == {**before, "text": candidate}
    assert result["rewritten"] == 1 and len(fake.sent) == 1


@pytest.mark.parametrize("source, candidate", [
    pytest.param("내가 네 짐을 들어 줄까?", "네가 내 짐 들어 줄까?", id="reversed_roles"),
    pytest.param("내가 네 짐을 들어 줄까?", "내가 네 짐 들어 줄래?", id="request_for_offer"),
    pytest.param("내가 네 짐을 들어 줄까?", "내가 네 짐 들까?", id="lost_beneficiary"),
    pytest.param("내가 네 짐을 들어 줄까?", "네 짐 들어 줄까?", id="lost_actor"),
    pytest.param("네 짐을 들어 줄까?", "네 짐 들어 줄까?", id="implicit_actor"),
    pytest.param("내가 네 짐을 들면 준이 웃어.", "내가 네 짐 들면 준이 웃어.", id="multiple_clauses"),
    pytest.param("나는 네 짐을 들어 줄 수가 없어.", "난 네 짐을 들어 줄 수 있어.", id="lost_negation"),
    pytest.param("나는 네 짐을 들어 줄 수도 있어.", "난 네 짐을 들어 줄 수 있어.", id="lost_additive"),
    pytest.param("나는 네 짐을 들어 줄 수만 있어.", "난 네 짐을 들어 줄 수 있어.", id="lost_restriction"),
    pytest.param("내가 네 짐을 들어 줄 수밖에 없어.", "내가 네 짐을 들어 줄 수 있어.", id="lost_obligation"),
    pytest.param("제가 상자를 들고 있는 중이었습니다.", "제가 상자를 들고 있습니다.", id="lost_past"),
    pytest.param("제가 상자를 들고 있는 중입니다.", "제가 상자를 들고 있어.", id="lost_register"),
    pytest.param("내가 네 짐을 들어 주고 있는 중이야.", "내가 네 짐을 들어 주려고 해.", id="progressive_to_intention"),
    pytest.param("내가 네 짐을 들어 주는 것이 사실이야.", "내가 네 짐을 들어 줘.", id="assertion_frame"),
    pytest.param("내가 '너를' 적는다.", "내가 '너' 적는다.", id="quoted_literal_object"),
])
def test_particle_and_predicate_reduction_cannot_remove_required_meaning(source, candidate):
    assert dialogue.surface_edits({"L1": source}, {"L1": candidate}) == set()


@pytest.mark.parametrize("source, candidate", [
    ("그가 기다리고 있는 중이다.", "그가 기다리고 있다."),
    ("그가 일하고 있는 중이야.", "그가 일하고 있어."),
    ("그가 쉬고 있는 중이에요.", "그가 쉬고 있어요."),
    ("그가 공부하고 있는 중입니다.", "그가 공부하고 있습니다."),
    ("그가 달리고 있는 중이었다.", "그가 달리고 있었다."),
    ("그가 걷고 있는 중이었어.", "그가 걷고 있었어."),
    ("그가 먹고 있는 중이었어요.", "그가 먹고 있었어요."),
    ("그가 청소하고 있는 중이었습니다.", "그가 청소하고 있었습니다."),
])
def test_progressive_reductions_keep_tense_and_register_for_unfamiliar_actions(source, candidate):
    assert dialogue.surface_edits({"L1": source}, {"L1": candidate}) == {"L1"}


CONVERSATION = {"speaker": "lead:7", "cast": ["lead:7", "lead:8"], "emotion": "normal"}


@pytest.mark.parametrize("source, candidate", [
    pytest.param("나는 아이를 학교 앞까지 데려다줄게.", "나는 아이 학교 앞까지 데려다줄게.", id="destination_phrase"),
    pytest.param("나는 동생을 병원 앞까지 데려다줄게.", "나는 동생 병원 앞까지 데려다줄게.", id="other_recipient"),
    pytest.param("나는 책을 도서관 앞까지 가져다줄게.", "나는 책 도서관 앞까지 가져다줄게.", id="other_object"),
    pytest.param("나는 아이를 빨리 학교 앞까지 데려다줄게.", "나는 아이 빨리 학교 앞까지 데려다줄게.", id="adverb_before_noun"),
    pytest.param("나는 아이를 그 학교까지 데려다줄게.", "나는 아이 그 학교까지 데려다줄게.", id="modified_destination"),
    pytest.param("나는 책을 아이에게 건넬게.", "나는 책 아이에게 건넬게.", id="recipient_phrase"),
    pytest.param("내가 너를 학교 앞에서 도와줄게.", "내가 너 학교 앞에서 도와줄게.", id="personal_object"),
])
@pytest.mark.parametrize("context", [None, CONVERSATION], ids=["unbound", "bound"])
def test_object_particle_deletion_cannot_join_an_object_to_a_later_noun_phrase(source, candidate, context):
    """A case boundary stays when a later nominal phrase could absorb the bare object."""
    assert dialogue.surface_edits({"L1": source}, {"L1": candidate}, {"L1": context}) == set()


@pytest.mark.parametrize("source, candidate", [
    pytest.param("나는 아이를 데려다줄게.", "나는 아이 데려다줄게.", id="direct_predicate"),
    pytest.param("나는 네 짐을 좀 들어 줄게.", "나는 네 짐 좀 들어 줄게.", id="adverbial_predicate"),
])
def test_object_particle_reduction_still_accepts_direct_or_adverbial_predicates(source, candidate):
    assert dialogue.surface_edits({"L1": source}, {"L1": candidate}) == {"L1"}


@pytest.mark.parametrize("source, candidate", [
    pytest.param("내가 너를 도와줄까?", "도와줄까?", id="speaker_offer"),
    pytest.param("네가 나를 도와줄래?", "도와줄래?", id="listener_request"),
    pytest.param("나는 짐을 들어 줄 수가 없어.", "짐 들어 줄 수 없어.", id="speaker_inability"),
    pytest.param("나는 짐을 들어 주고 있는 중이었어.", "짐 들어 주고 있었어.", id="speaker_past_progressive"),
    pytest.param("짐을 내가 들어 줄까?", "짐 들어 줄까?", id="object_before_subject"),
    pytest.param("내가 너를 학교 앞에서 도와줄게.", "학교 앞에서 도와줄게.", id="whole_personal_object"),
])
@pytest.mark.parametrize("speaker", ["lead:7", "lead:8"], ids=["first_speaker", "exchanged_speaker"])
def test_korean_ellipsis_preserves_the_contextual_speaker_and_listener(source, candidate, speaker):
    context = {"L1": {**CONVERSATION, "speaker": speaker}}
    assert dialogue.surface_edits({"L1": source}, {"L1": candidate}, context) == {"L1"}


@pytest.mark.parametrize("source, candidate", [
    pytest.param("내가 너를 도와줄까?", "도와줄래?", id="offer_to_request"),
    pytest.param("네가 나를 도와줄래?", "도와줄까?", id="request_to_offer"),
    pytest.param("내가 너를 도와줄까?", "네가 도와줄까?", id="contradictory_actor"),
    pytest.param("나는 짐을 들어 줄 수가 없어.", "짐 들어 줄 수 있어.", id="lost_negation"),
    pytest.param("나는 짐을 들어 주고 있었어.", "짐 들어 주고 있어.", id="lost_past"),
    pytest.param("민수가 너를 도와줄까?", "도와줄까?", id="third_party_actor"),
    pytest.param("나만 너를 도와줄까?", "도와줄까?", id="contrastive_actor"),
    pytest.param("내가 민수를 도와줄까?", "도와줄까?", id="third_party_recipient"),
    pytest.param("내가 네 동생을 도와줄까?", "동생 도와줄까?", id="meaningful_possessor"),
    pytest.param("내가 너를 들어 줄까?", "들까?", id="lost_helping_relation"),
    pytest.param("도와줄까?", "내가 도와줄까?", id="added_redundant_subject"),
    pytest.param("내가 너를 도와줄 거야?", "도와줄 거야?", id="future_question_actor"),
    pytest.param("내가 너를 도와주고 있어?", "도와주고 있어?", id="present_question_actor"),
    pytest.param("내가 너를 도와줄 거야？", "도와줄 거야？", id="fullwidth_question_actor"),
    pytest.param("내가 너를 도와주고 있니.", "도와주고 있니.", id="interrogative_ending_without_mark"),
    pytest.param("내가 너를 도와준대.", "도와준대.", id="reported_actor"),
    pytest.param("내가 너를 도와줘.", "도와줘.", id="statement_to_imperative"),
    pytest.param("제가 너를 도와줘요.", "도와줘요.", id="polite_statement_to_imperative"),
    pytest.param("내가 너를 도와주고 있어.", "도와주고 있어.", id="progressive_to_instruction"),
])
def test_keyword_filter_keeps_role_and_meaning_changes_out_after_ellipsis(source, candidate):
    assert dialogue.surface_edits({"L1": source}, {"L1": candidate}, {"L1": CONVERSATION}) == set()


@pytest.mark.parametrize("context", [
    pytest.param(None, id="missing_context"),
    pytest.param({**CONVERSATION, "cast": ["lead:7"]}, id="missing_listener"),
    pytest.param({**CONVERSATION, "cast": ["lead:7", "lead:8", "lead:9"]}, id="ambiguous_listener"),
    pytest.param({**CONVERSATION, "speaker": None, "emotion": "narration"}, id="narration_viewpoint"),
])
def test_pronouns_are_retained_when_the_dialogue_context_cannot_bind_them(context):
    assert dialogue.surface_edits({"L1": "내가 너를 도와줄까?"}, {"L1": "도와줄까?"}, {"L1": context}) == set()
