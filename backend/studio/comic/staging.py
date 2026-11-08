"""Speaker staging (phase 19.5): who stands where in a scene, who each face of a panel's art is,
and whether the art follows the staging. The spec is docs/knowledge/manga-craft.md §5 (in a
conversation each character keeps their side; the stronger side stands right) and §6 (a balloon
goes beside its speaker's head, and tails do not cross).

Staging. A scene lists its people right to left, the first standing stage right (上手). Left empty,
it is derived (`of`): the scene's cast in the order they first speak, in reading order, so the
first speaker stands right and reads first; then its leads who never speak. Extras who never speak
are left out. Placement never guesses who is who: the staging comes from the script, reviewed there.

Identification. comic.bubbles tags each detected face with the tagger (`face_tags`: a crop of the
face box grown by CROP_GROW of its size a side) and keeps its identifying tags (`kind`): hair length,
and a hair or eye colour (the colour dictionary's words). Only a distinguishing tag is evidence: an
identifying tag of one cast member of the panel (their sheet's, or an extra's tags) that no other
cast member holds; `long_hair` on both identifies no one. A face is `identified` as r when it shows
one of r's distinguishing tags and none of anyone else's, and no other face of the panel is r by the
same rule (two faces claiming r are both no one). A monochrome panel matches on hair length only.

The check. The staged people a panel draws, read left to right on the art the page shows, are the
staging reversed (`staged`), exactly its mirror (`reversed`), or cannot be told (`unverified`: faces
missing, unidentified, or standing in neither order); fewer than two staged people drawn is
`not_staged`. Only a `staged` panel gets anchors proposed from it, and only once identification was
measured to agree with the eye (VERIFIED).

The render hint. The benchmark found that a render keeps two people on their staged sides, and each
with their own hair, when the prompt ends with a sentence saying so (`hint`); it is appended after
any expansion (prompts.finalise), so it is part of the render request and its input hash.
"""

import logging
import re
from collections import Counter

from studio.comic import bubbles
from studio.comic.models import Panel, Scene, Script
from studio.comic.prompts import names_colour, split
from studio.engine import tags
from studio.engine.tags import GENERAL

LENGTHS = frozenset({"very_short_hair", "short_hair", "medium_hair", "long_hair", "very_long_hair", "absurdly_long_hair"})
CROP_GROW = 0.3  # of the face box's width and height, added on each side before tagging
# Whether identification may propose anchors: set by item 2's measurement (it agreed with the eye
# check on at least 95% of faces: 85 of 85), docs/plans/comic/19.5-speaker-staging.md, Outcome.
VERIFIED = True
log = logging.getLogger(__name__)
_WEIGHT = re.compile(r"^\(+|(:[\d.]+)?\)+$")


def kind(tag: str) -> str | None:
    """`length` for a hair length, `colour` for a hair or eye colour, None for anything else."""
    t = tags.normalise(tag)
    if t in LENGTHS:
        return "length"
    for part in ("_hair", "_eyes"):
        if t.endswith(part) and len(t) > len(part) and names_colour(t[: -len(part)]):
            return "colour"
    return None


def marks(text: str, mono: bool) -> set[str]:
    """The identifying tags of a sheet's (or an extra's) tags; hair lengths only in monochrome."""
    out = set()
    for t in split(text):
        t = tags.normalise(_WEIGHT.sub("", t))
        if (k := kind(t)) == "length" or (k == "colour" and not mono):
            out.add(t)
    return out


def of(scene: Scene | None, panels: list[Panel]) -> list[str]:
    """The scene's effective staging, right to left: its own list, of the people its panels draw
    (`panels`: the scene's, in reading order), or the derived one."""
    if scene is None:
        return []
    cast = list(dict.fromkeys(r for p in panels for r in p.cast()))
    if scene.staging:
        return [r for r in scene.staging if r in cast]
    spoken = list(dict.fromkeys(r for p in panels for r in bubbles.speakers(p) if r in p.cast()))
    return spoken + [r for r in cast if r.startswith("lead:") and r not in spoken]


def problems(scene: Scene, panels: list[Panel], label: str) -> list[str]:
    """Why a scene's own staging cannot be saved with its panels: someone in none of their casts."""
    cast = {r for p in panels for r in p.cast()}
    return [f"{label} stages {r}, who is in none of its panels: take them out of the staging, or reset it to the speaking order"
            for r in scene.staging if r not in cast]  # fmt: skip


def names(sc: Script) -> dict[str, str]:
    """Each cast ref's name, as the user knows them."""
    return {**{f"lead:{i}": s.name for i, s in sc.sheets.characters.items()}, **{f"extra:{e.id}": e.name for e in sc.extras}}


def cast_tags(p: Panel, sc: Script) -> dict[str, str]:
    """The tags each of the panel's cast is drawn with: a lead's sheet copy, an extra's own."""
    held = {f"extra:{e.id}": e.tags for e in sc.extras}
    sheets = sc.sheets.characters
    return {r: sheets[int(r[5:])].tags if r.startswith("lead:") and int(r[5:]) in sheets else held.get(r, "") for r in p.cast()}


def face_tags(image, box, tagger) -> dict[str, float]:
    """The identifying tags the tagger gives a face (`box`: fractions of `image`), with their
    probabilities: a crop of the box grown by CROP_GROW a side, kept inside the image."""
    w, h = image.size
    x0, y0, x1, y1 = box
    dx, dy = (x1 - x0) * CROP_GROW, (y1 - y0) * CROP_GROW
    crop = image.crop((round(max(0.0, x0 - dx) * w), round(max(0.0, y0 - dy) * h),
                       round(min(1.0, x1 + dx) * w), round(min(1.0, y1 + dy) * h)))  # fmt: skip
    return {t.name: round(t.score, 4) for t in tagger.tag(crop) if t.category == GENERAL and kind(t.name)}


def tag_faces(image, found: dict, tagger) -> None:
    """Each face bubbles.detect found in `image` gets its identifying tags (face_tags); `tag_seconds`
    holds what each took (Tagger.last_seconds), `tag_error` why there are none: no tagger, or it
    could not run (its faces then identify no one; the detection itself stands). A tagger that
    could not run sets `tag_failed` too, so the next placement detects that panel again (the
    weights may have been fetched since)."""
    if tagger is None:
        found["tag_error"] = "this server has no tagger to tell faces apart"
        return
    took = []
    try:
        for f in found["faces"]:
            f["tags"] = face_tags(image, f["box"], tagger)
            took.append(round(tagger.last_seconds or 0.0, 3))
    except Exception as e:  # noqa: BLE001 - files missing, or it failed: no one is identified, nothing else is lost
        log.warning("comic.bubbles: the tagger failed: %s", e)
        found["tag_error"], found["tag_failed"] = f"the tagger could not run: {e}", True
    found["tag_seconds"] = took


def identify(p: Panel, rec: dict, cast: dict[str, str], who: dict[str, str], mono: bool) -> list[dict]:
    """Each face of `rec` (in its order): {identified: cast ref or None, why: None or why not,
    shown: whether the frame shows it}. `cast`: cast_tags; `who`: names."""
    own = {r: marks(t, mono) for r, t in cast.items()}
    only = {r: m - set().union(*(own[s] for s in own if s != r)) for r, m in own.items()}
    shown = bubbles.shown_faces(p, rec)
    name = lambda r: who.get(r, r)
    out = []
    for f, on in zip(rec["faces"], shown):
        got = {tags.normalise(t) for t in f.get("tags", {})}
        mine = [r for r in only if got & only[r]]
        if not on:
            why = "the frame cuts it off"
        elif rec.get("tag_error"):
            why = rec["tag_error"]
        elif len(mine) > 1:
            why = f"it shows what tells apart both {' and '.join(map(name, mine))}"
        elif not mine:
            shows = ", ".join(sorted(got)) or "no hair or eye tag"
            why = f"it shows nothing that tells {' and '.join(map(name, own)) or 'the cast'} apart ({shows})"
        else:
            why = None
        out.append({"identified": mine[0] if on and why is None else None, "why": why, "shown": on})
    twice = Counter(x["identified"] for x in out if x["identified"])
    for x in out:
        if twice[x["identified"]] > 1:
            x["why"], x["identified"] = f"two faces look like {name(x['identified'])}", None
    return out


def _nth(k: int) -> str:
    return ("first", "second", "third", "fourth", "fifth", "sixth")[k] if k < 6 else f"{k + 1}th"


def check(p: Panel, staging: list[str], rec: dict | None, ids: list[dict], who: dict[str, str]) -> dict:
    """The panel's PanelStaging: {status, staging (the staged people it draws, right to left),
    order (its shown faces left to right, each identified or None), reason}. `ids`: identify's."""
    name = lambda r: who.get(r, r)
    drawn = [r for r in staging if r in p.cast()]
    out = {"staging": drawn, "order": [], "reason": None}
    if len(drawn) < 2:
        return out | {"status": "not_staged"}
    if rec is None:
        return out | {"status": "unverified", "reason": "not detected on the image the page shows: Place balloons detects it"}
    faces = sorted((x for x in zip(rec["faces"], ids) if x[1]["shown"]), key=lambda x: x[0]["box"][0] + x[0]["box"][2])
    if (verified := rec.get('identified_people')) is not None:
        shown = bubbles.shown_faces(p, {**rec, 'faces': verified})
        faces = sorted(((person, {'identified': person['identified'] if person['identified'] in p.cast() else None,
                                  'why': 'the verified person is outside this panel cast', 'shown': on})
                        for person, on in zip(verified, shown, strict=True) if on),
                       key=lambda x: x[0]['box'][0] + x[0]['box'][2])
    order = out["order"] = [i["identified"] for _, i in faces]
    people = len(p.cast())
    if len(faces) < people:
        if p.shot in bubbles.UNSEEN_SHOTS and len(faces) < 2:  # it may show one of them: no order to stand in
            return out | {"status": "not_staged"}
        return out | {"status": "unverified", "reason": f"{len(faces)} face{'s' if len(faces) != 1 else ''} found for {people} people"}
    known = [person for person in order if person is not None]
    if len(set(known)) != len(known):
        return out | {'status': 'unverified', 'reason': 'multiple detected people identify as the same character'}
    if None in order:
        k = order.index(None)
        return out | {"status": "unverified", "reason": f"the {_nth(k)} face from the left is no one's: {faces[k][1]['why']}"}
    got = [r for r in order if r in drawn]
    if len(got) < len(drawn):
        missing = [name(r) for r in drawn if r not in got]
        return out | {"status": "unverified", "reason": f"no face is {' or '.join(missing)}'s"}
    if got == drawn[::-1]:
        return out | {"status": "staged"}
    if got == drawn:
        stands = (f"{name(got[0])} stands left and {name(got[1])} right" if len(got) == 2
                  else f"{', '.join(map(name, got))} stand left to right")  # fmt: skip
        return out | {"status": "reversed", "reason": f"{stands}, but the scene stages {name(drawn[0])} right"}
    return out | {"status": "unverified", "reason": "the faces stand in neither the staging's order nor its mirror"}


NOUNS = {"1girl": "girl", "1boy": "boy"}
PLACES = {2: ("on the right", "on the left"), 3: ("on the right", "in the middle", "on the left")}


def describe(text: str, mono: bool) -> str | None:
    """How the render hint names a person, by their tags and never their name: "the girl with long
    blonde hair" (hair length and colour; the length alone in monochrome). None without either."""
    have = [tags.normalise(_WEIGHT.sub("", t)) for t in split(text)]
    noun = next((NOUNS[t] for t in have if t in NOUNS), "person")
    length = next((t for t in have if t in LENGTHS), None)
    colour = None if mono else next((t for t in have if t.endswith("_hair") and kind(t) == "colour"), None)
    words = [t.removesuffix("_hair").replace("_", " ") for t in (length, colour) if t]
    return f"the {noun} with {' '.join(words)} hair" if words else None


def hint(p: Panel, staging: list[str], cast: dict[str, str], who: dict[str, str], mono: bool) -> tuple[str | None, str | None]:
    """The render hint (item 2 measured it: the caption variant C): one sentence putting the staged
    people the panel draws on their sides, the first on the right, as (sentence, None). (None, why)
    when their hair tags cannot tell them apart, or there are too many; (None, None) for fewer than
    two. `cast`: cast_tags; `who`: names."""
    drawn = [r for r in staging if r in p.cast()]
    if len(drawn) < 2:
        return None, None
    names = " and ".join(who.get(r, r) for r in drawn)
    if len(drawn) not in PLACES:  # ponytail: the benchmark measured two people; three is the most a side word says
        return None, f"no render hint: {names} are more than three to place by sides"
    said = [describe(cast.get(r, ""), mono) for r in drawn]
    if None in said or len(set(said)) < len(said):
        return None, f"no render hint: no hair tag{' left in monochrome' if mono else ''} tells {names} apart"
    s = "; ".join(f"{d} stands {w}" for d, w in zip(said, PLACES[len(drawn)])) + "."
    return s[0].upper() + s[1:], None


def proposals(p: Panel, result: dict, rec: dict | None, ids: list[dict]) -> dict[str, tuple[float, float]]:
    """Where a staged panel's speakers are (the centre of the face identified as each, a fraction of
    the art), for bubbles.propose; none unless the panel is `staged` and VERIFIED."""
    if not VERIFIED or result["status"] != "staged" or rec is None:
        return {}
    at = {i["identified"]: f["box"] for f, i in zip(rec["faces"], ids) if i["identified"]}
    return {r: (round((at[r][0] + at[r][2]) / 2, 5), round((at[r][1] + at[r][3]) / 2, 5)) for r in bubbles.speakers(p) if r in at}
