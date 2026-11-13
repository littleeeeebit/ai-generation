"""Conservative Korean surface edits; keyword similarity never proves equivalent meaning."""

import re
import unicodedata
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


def words(text, kiwi, actor=None):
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
    canonical = reduce_grammar(canonical, kiwi, actor is not None)
    omitted = 0
    if actor is not None:
        readings = [ellipsis_edits(ts, actor) for ts, _ in kiwi.analyze(canonical, top_n=2)]
        common = {(start, end) for start, end in readings[0] if all((start, end) in r for r in readings[1:])}
        omitted = len(common)
        for start, end in sorted(common, reverse=True):
            canonical = canonical[:start] + canonical[end:]
    return " ".join(canonical.split()), safe, tuple(m.group() for m in matches), omitted


def auxiliary(tokens, i):
    t = tokens[i]
    if i and t.form in ("주", "드리", "있") and tokens[i - 1].tag == "EC" and tokens[i - 1].form in ("아", "어", "고"):
        return True
    end = i - 1
    if end >= 0 and (tokens[end].form, tokens[end].tag) == ("가", "JKS"):
        end -= 1
    return (t.form in ("있", "없") and end >= 1
            and [(x.form, x.tag) for x in tokens[end - 1:end + 1]] == [("ᆯ", "ETM"), ("수", "NNB")])


def grammar_edits(text, tokens, particles, contextual_actor=False):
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
        if (len(verbs) == 1 and (len(subjects) == 1 or not subjects and contextual_actor)
                and not any(x.tag.startswith("E") for x in clause[:verbs[0]])):
            for i, x in enumerate(clause):
                if x.tag == "JKO" and i < verbs[0] and (contextual_actor or subjects[0] < i):
                    tail = clause[i + 1:verbs[0]]
                    if contextual_actor and subjects and i < subjects[0]:
                        tail = [t for j, t in enumerate(clause[i + 1:verbs[0]], i + 1)
                                if j not in (subjects[0] - 1, subjects[0])]
                    # A following noun phrase could absorb the bare object as its possessor.
                    if all(t.tag == "MAG" for t in tail):
                        edits[x.start, x.end] = ""
        start = end + 1
    return edits


def reduce_grammar(text, kiwi, contextual_actor=False):
    # Reduce predicates first so combined edits analyze the same intermediate wording.
    for particles in (False, True):
        readings = [grammar_edits(text, ts, particles, contextual_actor) for ts, _ in kiwi.analyze(text, top_n=2)]
        if readings:
            common = {(start, end): replacement for (start, end), replacement in readings[0].items()
                      if all(r.get((start, end)) == replacement for r in readings[1:])}
            for (start, end), replacement in sorted(common.items(), reverse=True):
                text = text[:start] + replacement + text[end:]
    return text


def subject(tokens, i):
    t = tokens[i]
    if t.tag == "JKS" and i + 1 < len(tokens) and auxiliary(tokens, i + 1):
        return None  # the particle in an ability expression is not a second actor
    if t.tag == "JKS" or t.tag == "JX" and t.form in ("은", "는"):
        return tokens[i - 1].form if i and tokens[i - 1].tag == "NP" else "other"
    return None


def discourse_actor(text, kiwi, context):
    """Bind simple spoken help to the known speaker/listener, not a model certificate."""
    if (not context or context.get("speaker") not in context.get("cast", [])
            or len(set(context["cast"])) != 2 or context.get("emotion") == "narration"):
        return None
    actors = []
    for tokens, _ in kiwi.analyze(text, top_n=2):
        verbs = [i for i, t in enumerate(tokens) if t.tag.startswith(("VV", "VA")) and not auxiliary(tokens, i)]
        endings = [t.form for t in tokens if t.tag == "EF"]
        helping = any(t.tag.startswith("V") and (t.form in ("돕", "도와주", "도와드리") or t.form in ("주", "드리") and auxiliary(tokens, i))
                      for i, t in enumerate(tokens))
        if len(verbs) != 1 or len(endings) != 1 or not helping or any(t.tag in ("SSO", "SSC") for t in tokens):
            return None
        question = any("QUESTION" in unicodedata.name(c, "") or "INTERROBANG" in unicodedata.name(c, "") for c in text)
        asking = endings[0] in ("ᆯ래", "ᆯ래요") and question
        past = any(t.tag == "EP" and t.form in ("었", "았", "였") for t in tokens)
        ability = any(t.form in ("있", "없") and auxiliary(tokens, i)
                      and i and tokens[i - 1].tag in ("NNB", "JKS") for i, t in enumerate(tokens))
        if asking and context.get("emotion") == "thought":
            return None
        if asking:
            actor = "너"
        elif endings[0] in ("ᆯ까", "ᆯ까요", "ᆯ게", "ᆯ게요") or not question and (
            endings[0] in ("다", "ᆫ다", "는다", "습니다", "ᆸ니다")
            or (past or ability) and endings[0] in ("어", "어요", "지", "죠", "네", "네요", "는데", "는데요")
        ):
            actor = "나"
        else:
            return None  # bare present endings can become imperatives when their subject disappears
        explicit = [p for i in range(len(tokens)) if (p := subject(tokens, i)) is not None]
        if len(explicit) > 1 or any(("나" if p == "저" else p) != actor for p in explicit):
            return None
        actors.append(actor)
    return actors[0] if actors and len(set(actors)) == 1 else None


def ellipsis_edits(tokens, actor):
    if any(t.tag in ("SSO", "SSC") for t in tokens):
        return set()
    explicit = [p for i in range(len(tokens)) if (p := subject(tokens, i)) is not None]
    if len(explicit) > 1 or any(("나" if p == "저" else p) != actor for p in explicit):
        return set()
    recipient = "너" if actor == "나" else "나"
    verbs = [i for i, t in enumerate(tokens) if t.tag.startswith(("VV", "VA")) and not auxiliary(tokens, i)]
    if len(verbs) != 1:
        return set()
    edits = set()
    for i, t in enumerate(tokens[:verbs[0]]):
        if t.tag != "NP" or i + 1 >= len(tokens):
            continue
        person = "나" if t.form == "저" else t.form
        following = tokens[i + 1]
        if person == actor and subject(tokens, i + 1) == t.form:
            edits.add((t.start, following.end))
        elif person == recipient:
            if following.tag == "JKO":
                edits.add((t.start, following.end))
            elif all(x.tag == "MAG" for x in tokens[i + 1:verbs[0]]):
                edits.add((t.start, t.end))
    return edits


def surface_edits(sources: dict[str, str], candidates: dict[str, str], contexts: dict | None = None) -> set[str]:
    """BM25 retrieves the source; ordered grammar and verified surface forms authorize the edit.

    shortcut: contextual ellipsis is verified only for simple two-person help; other
    paraphrases need an independently verified grammar rule rather than a similarity threshold.
    """
    if not candidates:
        return set()
    from rank_bm25 import BM25Plus

    kiwi = analyzer()
    actors = {key: discourse_actor(text, kiwi, (contexts or {}).get(key)) for key, text in sources.items()}
    originals = {key: words(text, kiwi, actors[key]) for key, text in sources.items()}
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
        canonical, safe, pronouns, omitted = words(text, kiwi, actors[key])
        original, original_safe, original_pronouns, original_omitted = originals[key]
        if omitted > original_omitted:
            continue  # do not add redundant subjects to an already concise source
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
