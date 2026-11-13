"""Conservative Korean surface edits; keyword similarity never proves equivalent meaning."""

import re
from functools import lru_cache

# Only whole-word pronoun/particle contractions, verified by Kiwi in their actual context.
CONTRACTIONS = {
    "난": ("나는", (("나", "NP"), ("ᆫ", "JX"))),
    "넌": ("너는", (("너", "NP"), ("ᆫ", "JX"))),
    "날": ("나를", (("나", "NP"), ("ᆯ", "JKO"))),
    "널": ("너를", (("너", "NP"), ("ᆯ", "JKO"))),
}
EXPANDED = {full: (full, ((parts[0][0], "NP"), ("는" if short in ("난", "넌") else "를", parts[1][1])))
            for short, (full, parts) in CONTRACTIONS.items()}
FORMS = CONTRACTIONS | EXPANDED
CONTRACTED = re.compile(r"(?<!\w)(?:" + "|".join(FORMS) + r")(?!\w)")
PROGRESSIVE = {
    "있는 중이다": "있다", "있는 중이야": "있어", "있는 중이에요": "있어요", "있는 중입니다": "있습니다",
    "있는 중이었다": "있었다", "있는 중이었어": "있었어", "있는 중이었어요": "있었어요", "있는 중이었습니다": "있었습니다",
}


@lru_cache(maxsize=1)
def analyzer():
    # Lazy CPU-only model; no text cache, downloads, or competing GPU allocation.
    from kiwipiepy import Kiwi

    return Kiwi(num_workers=1, model_type="cong")


def words(text, kiwi):
    text = " ".join(text.split())
    matches = list(CONTRACTED.finditer(text))
    safe = True
    if matches:
        # The two best readings must agree on the pronoun and particle, in both spellings.
        # Otherwise e.g. a verb meaning "flying" could be shortened into "I".
        for tokens, _ in kiwi.analyze(text, top_n=2):
            if any(t.tag in ("SSO", "SSC") for t in tokens):
                safe = False
            for match in matches:
                actual = tuple((t.form, t.tag) for t in tokens if match.start() <= t.start < match.end())
                if actual != FORMS[match.group()][1]:
                    safe = False
    canonical = CONTRACTED.sub(lambda m: FORMS[m.group()][0], text) if safe else text
    return reduce_grammar(canonical, kiwi), safe, tuple(m.group() for m in matches)


def auxiliary(tokens, i):
    t = tokens[i]
    if i and t.form in ("주", "드리", "있") and tokens[i - 1].tag == "EC" and tokens[i - 1].form in ("아", "어", "고"):
        return True
    end = i - 1
    if end >= 0 and (tokens[end].form, tokens[end].tag) == ("가", "JKS"):
        end -= 1
    return (t.form in ("있", "없") and end >= 1
            and [(x.form, x.tag) for x in tokens[end - 1:end + 1]] == [("ᆯ", "ETM"), ("수", "NNB")])


def grammar_edits(text, tokens, particles):
    """Return only bounded deletions/reductions, never a replacement of the main action."""
    edits = {}
    if any(t.tag in ("SSO", "SSC") for t in tokens):
        return edits  # quoted words may name their literal spelling
    for i, t in enumerate(tokens):
        if (particles and (t.form, t.tag) == ("가", "JKS") and i >= 2 and i + 1 < len(tokens)
                and [(x.form, x.tag) for x in tokens[i - 2:i]] == [("ᆯ", "ETM"), ("수", "NNB")]
                and tokens[i + 1].form in ("있", "없") and tokens[i + 1].tag.startswith(("VA", "VX"))):
            edits[t.start, t.end] = ""
        if not particles and [(x.form, x.tag) for x in tokens[i:i + 5]] == [("고", "EC"), ("있", "VX"), ("는", "ETM"), ("중", "NNB"), ("이", "VCP")]:
            start = tokens[i + 1].start
            for source, reduced in PROGRESSIVE.items():
                end = start + len(source)
                if (text.startswith(source, start) and not text[end:end + 1].isalnum()
                        and any(x.tag == "EF" and x.end == end for x in tokens[i + 5:])):
                    edits[start, end] = reduced
    if not particles:
        return edits
    # Elide an object marker only in a simple sentence with one explicit subject and action.
    # Subject, possessive, recipient and contrast markers are never treated as stopwords.
    start = 0
    for end, t in enumerate([*tokens, None]):
        if t is not None and t.tag != "SF":
            continue
        clause = tokens[start:end]
        subjects = [i for i, x in enumerate(clause) if (
            x.tag == "JKS" and (x.start, x.end) not in edits
            or x.tag == "JX" and x.form in ("은", "는") and i and clause[i - 1].tag == "NP")]
        # Kiwi can tag a retained auxiliary as VV/VA in its alternate reading.
        verbs = [i for i, x in enumerate(clause) if x.tag.startswith(("VV", "VA")) and not auxiliary(clause, i)]
        if len(subjects) == len(verbs) == 1 and not any(x.tag.startswith("E") for x in clause[:verbs[0]]):
            for i, x in enumerate(clause):
                if x.tag == "JKO" and subjects[0] < i < verbs[0]:
                    edits[x.start, x.end] = ""
        start = end + 1
    return edits


def reduce_grammar(text, kiwi):
    # Reduce predicates first so combined edits analyze the same intermediate wording.
    for particles in (False, True):
        readings = [grammar_edits(text, ts, particles) for ts, _ in kiwi.analyze(text, top_n=2)]
        if readings:
            common = {(start, end): replacement for (start, end), replacement in readings[0].items()
                      if all(r.get((start, end)) == replacement for r in readings[1:])}
            for (start, end), replacement in sorted(common.items(), reverse=True):
                text = text[:start] + replacement + text[end:]
    return text


def surface_edits(sources: dict[str, str], candidates: dict[str, str]) -> set[str]:
    """BM25 retrieves the source; ordered grammar and verified surface forms authorize the edit.

    shortcut: only verified contractions, particle elision and redundant progressive frames
    are accepted; broader paraphrases need an independently verified grammar rule.
    """
    if not candidates:
        return set()
    from rank_bm25 import BM25Plus

    kiwi = analyzer()
    originals = {key: words(text, kiwi) for key, text in sources.items()}
    forms = {key: tuple((t.form, t.tag) for t in kiwi.tokenize(value[0])) for key, value in originals.items()}
    # Keep nouns, pronouns, verbs, adjectives, adverbs and foreign words; particles/endings
    # remain in the separate ordered check, never discarded as semantic stopwords.
    keywords = lambda form: [f"{word}/{tag}" for word, tag in form if tag.startswith(("N", "V", "M", "SL", "SH", "SN"))]
    corpus = {key: terms for key, form in forms.items() if (terms := keywords(form))}
    if not corpus:
        return set()
    index = BM25Plus(list(corpus.values()))
    positions = {key: i for i, key in enumerate(corpus)}
    allowed = set()
    for key, text in candidates.items():
        if key not in positions:
            continue
        canonical, safe, pronouns = words(text, kiwi)
        original, original_safe, original_pronouns = originals[key]
        if pronouns != original_pronouns and not (safe and original_safe):
            continue
        form = tuple((t.form, t.tag) for t in kiwi.tokenize(canonical))
        terms = keywords(form)
        if not terms:
            continue
        scores = index.get_scores(terms)
        if scores[positions[key]] < max(scores):
            continue
        # Even identical keyword bags can exchange subject and object or offer/request endings.
        if form == forms[key] and canonical == original:
            allowed.add(key)
    return allowed
