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


@lru_cache(maxsize=1)
def analyzer():
    # Lazy CPU-only model; no text cache, downloads, or competing GPU allocation.
    from kiwipiepy import Kiwi

    return Kiwi(num_workers=1, model_type="cong")


def words(text, kiwi):
    matches = list(CONTRACTED.finditer(text))
    if matches:
        # The two best readings must agree on the pronoun and particle, in both spellings.
        # Otherwise e.g. a verb meaning "flying" could be shortened into "I".
        for tokens, _ in kiwi.analyze(text, top_n=2):
            for match in matches:
                actual = tuple((t.form, t.tag) for t in tokens if match.start() <= t.start < match.end())
                if actual != FORMS[match.group()][1]:
                    return None
    return " ".join(CONTRACTED.sub(lambda m: FORMS[m.group()][0], text).split())


def surface_edits(sources: dict[str, str], candidates: dict[str, str]) -> set[str]:
    """BM25 retrieves the source; ordered grammar and verified surface forms authorize the edit.

    shortcut: only four pronoun contractions and whitespace runs are accepted; broader Korean
    paraphrases keep their originals until an independently verified edit rule is available.
    """
    if not candidates:
        return set()
    from rank_bm25 import BM25Plus

    kiwi = analyzer()
    originals = {key: canonical for key, text in sources.items() if (canonical := words(text, kiwi)) is not None}
    forms = {key: tuple((t.form, t.tag) for t in kiwi.tokenize(text)) for key, text in originals.items()}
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
        canonical = words(text, kiwi)
        if canonical is None:
            continue
        form = tuple((t.form, t.tag) for t in kiwi.tokenize(canonical))
        terms = keywords(form)
        if not terms:
            continue
        scores = index.get_scores(terms)
        if scores[positions[key]] < max(scores):
            continue
        # Even identical keyword bags can exchange subject and object or offer/request endings.
        if form == forms[key] and canonical == originals[key]:
            allowed.add(key)
    return allowed
