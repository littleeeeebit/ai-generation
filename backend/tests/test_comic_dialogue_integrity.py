"""Rewrites preserve punctuation and symbols regardless of their Unicode category."""

import json

import pytest
from test_comic_script import DIALOGUE_CASES, Scripted, TWO, build_panels, line, pnl, psnap, spoken_line

from studio.comic import script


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
    source = form.format("나는 도와줄게.")
    candidate = "난 도와줄게." if removed else form.format("난 도와줄게.")
    doc = build_panels(snap, pnl("p1", 1, lines=[line(source)]), *TWO[1:])
    meaning = {**DIALOGUE_CASES[0]["meaning"], "action": "돕다"}
    fake = Scripted(spoken=[json.dumps({"lines": [spoken_line("L1", candidate, source, meaning)]}, ensure_ascii=False)])
    result = script.speak(fake, doc, snap, "gemini", "m", lambda: None, None)
    assert doc.panels[0].lines[0].text == (source if removed else candidate)
    assert result["rewritten"] == (0 if removed else 1)
    if removed:
        assert result["retained"] == [{"key": "L1", "reason": "punctuation"}]

