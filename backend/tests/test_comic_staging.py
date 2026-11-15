"""Phase 19.5: speaker staging. The staging (derived, validated, from the script), identification
with a stub tagger, the check and its flags, staging proposals, and the mirror through the app:
imported synthetic art, fake detectors and tagger, the real comic.bubbles recipe."""

import asyncio
import io
import json
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from pydantic import ValidationError
from test_comic import get, new_episode, save
from test_comic_bubbles import FRAME, SIZE, Bodies, Faces, page_of, placed_ep, rec, say
from test_comic_script import (  # noqa: F401 - servers and world are fixtures
    SCENES,
    TWO,
    accept_panels,
    build_panels,
    finished,
    panels_answer,
    panels_refused,
    psnap,
    ready,
    run_panels,
    servers,
    world,
)

from studio import storage
from studio.api import comic
from studio.api.app import create_app
from studio.comic import bubbles, prompts, script, service, staging
from studio.comic.models import (
    MAX_STAGED,
    Box,
    Bubble,
    Crop,
    EpisodeSettings,
    Extra,
    Page,
    Panel,
    PanelsScript,
    Region,
    Scene,
    Script,
    Sheet,
    Sheets,
    SpeakerAnchor,
    rect,
)
from studio.engine.registry import ModelRegistry
from studio.engine.tagger import Tag
from studio.engine.tags import CHARACTER, GENERAL
from studio.jobs.store import Artifact
from studio.pipelines.base import registry
from studio.recipes.comic import ComicBubbles

MINA = "1girl, blonde hair, long hair, blue eyes"
HANA = "1girl, black hair, short hair, red eyes"
LEFT, RIGHT = (0.22, 0.3, 0.38, 0.55), (0.62, 0.3, 0.78, 0.55)  # two faces, each the other's mirror


def sheet(i, name, tags):
    return Sheet(id=i, name=name, tags=tags, loras=[], hash="h")


def two_leads(mina=MINA, hana=HANA, staging=()):
    """A script with Mina (lead 1) and Hana (lead 2) in one scene, and its one panel: Mina speaks first."""
    scene = Scene(staging=list(staging))
    sc = Script(scenes=[scene], sheets=Sheets(characters={1: sheet(1, "Mina", mina), 2: sheet(2, "Hana", hana)}))
    p = Panel(polygon=rect(*FRAME), leads=[1, 2], scene_id=scene.id, image_id=10, render_size=tuple(SIZE),
              lines=[say("안녕.", "lead:1"), say("응, 안녕.", "lead:2")])  # fmt: skip
    return sc, p


def page_with(*panels):
    """A page of `panels`, each line drawn by a balloon."""
    return Page(index=0, side="left", panels=list(panels),
                bubbles=[Bubble(line_id=x.id, box=Box(x=0.1, y=0.1, w=0.2, h=0.1)) for p in panels for x in p.lines])  # fmt: skip


def faces(*tagged):
    """A detection whose faces (box, tags) carry their identifying tags."""
    r = rec(faces=[b for b, _ in tagged])
    for f, (_, t) in zip(r["faces"], tagged):
        f["tags"] = {x: 0.9 for x in t}
    return r


def ids(sc, p, r, mono=False):
    return staging.identify(p, r, staging.cast_tags(p, sc), staging.names(sc), mono)


def checked(sc, p, r, mono=False):
    return staging.check(p, staging.of(sc.scenes[0], [p]), r, ids(sc, p, r, mono) if r else [], staging.names(sc))


def flipped(box):
    x0, y0, x1, y1 = box
    return 1 - x1, y0, 1 - x0, y1


# --- the staging


def test_the_derived_staging_stands_the_first_speaker_right_and_leaves_silent_extras_out():
    extra = uuid.uuid4()
    s = Scene()
    a = Panel(polygon=rect(*FRAME), leads=[1, 2, 3], extras=[extra], scene_id=s.id, lines=[say("누구야?", "lead:2")])
    b = Panel(polygon=rect(*FRAME), leads=[1, 2], scene_id=s.id, lines=[say("나야.", "lead:1"), say("또 너야?", "lead:2")])
    assert staging.of(s, [a, b]) == ["lead:2", "lead:1", "lead:3"]  # speakers first, then silent leads
    assert staging.of(s.model_copy(update={"staging": ["lead:1", "lead:2"]}), [a, b]) == ["lead:1", "lead:2"]
    assert staging.of(None, [a]) == []


def test_a_hybrid_page_hashes_the_same_staging_for_draw_and_for_its_status_when_its_scene_spans_pages():
    # One scene with a derived staging over two pages: Mina speaks first on page 1, Hana on page 2.
    from studio.comic import hybrid_service

    sc, _ = two_leads()
    scene = sc.scenes[0]
    prose = "Two girls face each other across a cafe table in the warm afternoon light. " * 7
    first = Panel(polygon=rect(*FRAME), leads=[1, 2], scene_id=scene.id, prose=prose, lines=[say("안녕.", "lead:1")])
    second = Panel(polygon=rect(*FRAME), leads=[1, 2], scene_id=scene.id, prose=prose,
                   lines=[say("응, 안녕.", "lead:2"), say("잘 지냈어?", "lead:1")])  # fmt: skip
    ps = [page_with(first), page_with(second).model_copy(update={"index": 1, "side": "right"})]
    es = EpisodeSettings(renderer="hybrid")
    # Page 2 alone would stand Hana right, so a hash made from it alone differs from the episode's.
    assert staging.of(scene, [second]) != staging.of(scene, [first, second])
    assert hybrid_service.input_hash(ps[1], sc, es, [ps[1]]) != hybrid_service.input_hash(ps[1], sc, es, ps)
    # Every panel's status hash is the hash its page's Draw records, so a drawn page never reads stale.
    for page in ps:
        for p in page.panels:
            assert service.input_hash(p, sc, es, ps) == hybrid_service.input_hash(page, sc, es, ps)


def test_a_staging_names_each_person_once_and_only_the_scenes_cast():
    with pytest.raises(ValidationError, match="stages someone twice"):
        Scene(staging=["lead:1", "lead:1"])
    with pytest.raises(ValidationError):
        Scene(staging=[f"lead:{i}" for i in range(1, MAX_STAGED + 2)])
    with pytest.raises(ValidationError):
        Scene(staging=["Mina"])  # a cast ref, never a name
    s = Scene(staging=["lead:1", "lead:9"])
    assert staging.problems(s, [Panel(polygon=rect(*FRAME), leads=[1, 2], scene_id=s.id)], "Scene 1") == [
        "Scene 1 stages lead:9, who is in none of its panels: take them out of the staging, or reset it to the speaking order"]


def test_saving_refuses_a_staging_of_someone_the_scene_does_not_draw(client):
    ep = new_episode(client)
    sid = str(uuid.uuid4())
    ep["pages"][0]["panels"][0]["scene_id"] = sid
    r = save(client, ep, scenes=[{"id": sid, "staging": ["lead:3"]}])
    assert r.status_code == 422 and "Scene 1 stages lead:3" in r.text
    r = save(client, ep, scenes=[{"id": sid, "staging": []}])
    assert r.status_code == 200 and r.json()["scenes"][0]["staging"] == []


def test_the_panel_script_asks_for_a_staging_and_checks_it():
    assert script.STAGING_RULE in script.PANEL_INSTRUCTIONS
    assert "for each scene, list who stands on the right first; the first to speak stands right" in script.STAGING_RULE
    snap = psnap()
    doc = build_panels(snap, *TWO, scenes=[{**SCENES[0], "staging": ["x1", "c1"]}, SCENES[1]])
    [clerk] = doc.extras
    assert doc.scenes[0].staging == [f"extra:{clerk.id}", "lead:7"] and doc.scenes[1].staging == []
    assert "scenes.0.staging: 'c9' is not a listed character or extra key" in panels_refused(
        snap, *TWO, scenes=[{**SCENES[0], "staging": ["c9"]}, SCENES[1]])
    # The clerk is drawn only in scene 1: staging him in scene 2 is refused.
    assert "scenes.1.staging: extra:" in panels_refused(snap, *TWO, scenes=[SCENES[0], {**SCENES[1], "staging": ["x1"]}])
    assert "stages someone twice" in panels_refused(snap, *TWO, scenes=[{**SCENES[0], "staging": ["c1", "c1"]}, SCENES[1]])


def test_an_old_script_loads_with_an_empty_staging_and_keeps_its_hash():
    old = {"scenes": [{"id": str(uuid.uuid4()), "location_id": None, "lighting_tags": "", "time_tags": "night"}],
           "extras": [], "panels": [], "source_snapshot_hash": None, "version": 1}  # fmt: skip
    sc = Script.model_validate_json(json.dumps({"scenes": old["scenes"]}))
    assert sc.scenes[0].staging == []
    doc = PanelsScript.model_construct(**{**old, "scenes": [Scene.model_validate(s) for s in old["scenes"]]})
    assert service.doc_hash(doc) == service._hash(old), "an accepted panel script stays accepted"
    # So does one written before the panel prose and scene setting.
    panel = {"id": str(uuid.uuid4()), "page_id": str(uuid.uuid4()), "order": 0, "scene_id": old["scenes"][0]["id"],
             "cast_refs": ["lead:1"], "shot": "wide", "angle": "eye_level", "action_tags": "", "composition": "", "visual_tags": "",
             "emphasis": 0.5, "continues_from": None, "lines": [], "sfx": []}  # fmt: skip
    legacy_hash = service._hash({**old, "panels": [panel]})
    for empty_fields in ({}, {"prose": ""}, {"outfits": {}}, {"prose": "", "outfits": {}}):
        doc = PanelsScript.model_validate({**old, "panels": [{**panel, **empty_fields}]})
        assert doc.panels[0].prose == "" and doc.panels[0].outfits == {}
        assert service.doc_hash(doc) == legacy_hash, "empty extensions preserve the legacy document hash"
    doc.panels[0].outfits = {"lead:1": "red jacket"}
    assert service.doc_hash(doc) != legacy_hash, "an intentional outfit change must change the hash"


def test_accepting_the_panel_script_writes_the_staging(world):  # noqa: F811
    c = world.c
    ep, lead = ready(world)
    world.gemini_answers.append((200, panels_answer(scenes=[{**SCENES[0], "staging": ["x1", "c1"]}, SCENES[1]])))
    ep = finished(world, ep, run_panels(c, ep))
    ep = accept_panels(c, ep).json()
    [clerk] = ep["script"]["panels"]["extras"]
    assert ep["scenes"][0]["staging"] == [f"extra:{clerk['id']}", f"lead:{lead}"] and ep["scenes"][1]["staging"] == []


# --- identification


def test_a_face_is_identified_only_by_what_tells_the_cast_apart():
    sc, p = two_leads()
    r = faces((RIGHT, {"blonde_hair", "long_hair"}), (LEFT, {"black_hair", "short_hair", "red_eyes"}))
    assert [x["identified"] for x in ids(sc, p, r)] == ["lead:1", "lead:2"]
    # Long hair on both sheets tells no one apart.
    sc, p = two_leads(hana="1girl, black hair, long hair")
    r = faces((RIGHT, {"long_hair"}), (LEFT, {"long_hair", "blue_eyes"}))
    got = ids(sc, p, r)
    assert got[0]["identified"] is None and got[0]["why"].startswith("it shows nothing that tells Mina and Hana apart (long_hair)")
    assert got[1]["identified"] == "lead:1", "blue eyes are Mina's alone"
    # A face showing what tells apart both is neither.
    sc, p = two_leads()
    [x] = ids(sc, p, faces((RIGHT, {"blonde_hair", "black_hair"})))
    assert x["identified"] is None and x["why"] == "it shows what tells apart both Mina and Hana"


def test_two_faces_claiming_one_person_are_both_no_one():
    sc, p = two_leads()
    got = ids(sc, p, faces((RIGHT, {"blonde_hair"}), (LEFT, {"blonde_hair", "long_hair"})))
    assert [x["identified"] for x in got] == [None, None] and got[0]["why"] == "two faces look like Mina"


def test_monochrome_matches_on_hair_length_only():
    sc, p = two_leads()
    r = faces((RIGHT, {"black_hair", "long_hair"}), (LEFT, {"blonde_hair", "short_hair"}))
    assert [x["identified"] for x in ids(sc, p, r, mono=True)] == ["lead:1", "lead:2"], "the colours are ignored"
    assert [x["identified"] for x in ids(sc, p, r)] == [None, None], "in colour they contradict the lengths"
    sc, p = two_leads(hana="1girl, black hair, long hair")
    assert [x["identified"] for x in ids(sc, p, r, mono=True)] == [None, None]


def test_the_tagger_sees_each_face_grown_by_a_third_and_keeps_identifying_tags():
    seen = []

    class Tagger:
        last_seconds = 0.25

        def tag(self, image):
            seen.append(image.size)
            return [Tag("long_hair", GENERAL, 0.8), Tag("smile", GENERAL, 0.9), Tag("blonde_hair", GENERAL, 0.7), Tag("mina", CHARACTER, 0.9)]

    found = rec(faces=[(0.25, 0.25, 0.75, 0.75), (0.0, 0.0, 0.1, 0.1)], size=(1000, 800))
    staging.tag_faces(Image.new("RGB", (1000, 800)), found, Tagger())
    assert seen == [(800, 640), (130, 104)], "grown 30% a side, clamped to the image"
    assert found["faces"][0]["tags"] == {"long_hair": 0.8, "blonde_hair": 0.7} and found["tag_seconds"] == [0.25, 0.25]
    found = rec(faces=[LEFT])
    staging.tag_faces(Image.new("RGB", (100, 100)), found, None)
    assert found["tag_error"] == "this server has no tagger to tell faces apart" and "tags" not in found["faces"][0]


def test_detect_version_3_detects_every_panel_again():
    """Version 3: the faces' tags are PixAI's, not the WD tagger's."""
    assert bubbles.DETECT_VERSION == 3
    st = {"occupancy": {"a": {"image_id": 5, "v": 2, **rec()}, "b": {"image_id": 5, "v": 3, **rec()}}}
    assert service.detections(st, {"a": 5, "b": 5}) == {"a": None, "b": st["occupancy"]["b"]}


# --- the check, proposals and flags


def test_the_check_reads_staged_reversed_unverified_and_not_staged():
    sc, p = two_leads()  # derived: Mina speaks first, so she stands right
    mina, hana = {"blonde_hair"}, {"black_hair"}
    assert checked(sc, p, faces((RIGHT, mina), (LEFT, hana)))["status"] == "staged"
    got = checked(sc, p, faces((RIGHT, hana), (LEFT, mina)))
    assert got["status"] == "reversed" and got["order"] == ["lead:1", "lead:2"]
    assert got["reason"] == "Mina stands left and Hana right, but the scene stages Mina right"
    mirrored = faces((flipped(RIGHT), hana), (flipped(LEFT), mina))  # the reversed art's mirror: detected again
    assert checked(sc, p, mirrored)["status"] == "staged"
    got = checked(sc, p, faces((RIGHT, mina), (LEFT, set())))
    assert got["status"] == "unverified"
    assert got["reason"] == "the first face from the left is no one's: it shows nothing that tells Mina and Hana apart (no hair or eye tag)"
    got = checked(sc, p, faces((RIGHT, mina)))
    assert got["status"] == "unverified" and got["reason"] == "1 face found for 2 people"
    # Fifth run, page 3: a close-up may show one of its people (bubbles.UNSEEN_SHOTS), so it has no order to stand in.
    p.shot = "close_up"
    assert checked(sc, p, faces((RIGHT, mina)))["status"] == checked(sc, p, rec())["status"] == "not_staged"
    assert checked(sc, p, faces((RIGHT, hana), (LEFT, mina)))["status"] == "reversed"  # both shown: still checked
    p.shot = None
    assert checked(sc, p, None)["status"] == "unverified"
    sc, p = two_leads(staging=["lead:2", "lead:1"])  # the scene's own staging wins over the speaking order
    assert checked(sc, p, faces((RIGHT, hana), (LEFT, mina)))["status"] == "staged"
    p.leads = [1]
    p.lines = p.lines[:1]
    assert checked(sc, p, faces((RIGHT, mina)))["status"] == "not_staged"


def test_staging_proposals_need_a_staged_panel_and_the_identification_gate(monkeypatch):
    sc, p = two_leads()
    r = faces((RIGHT, {"blonde_hair"}), (LEFT, {"black_hair"}))
    staged = checked(sc, p, r)
    assert staging.VERIFIED, "the benchmark's eye check agreed on 85 of 85 faces"
    assert staging.proposals(p, staged, r, ids(sc, p, r)) == {"lead:1": (0.7, 0.425), "lead:2": (0.3, 0.425)}
    monkeypatch.setattr(staging, "VERIFIED", False)
    assert staging.proposals(p, staged, r, ids(sc, p, r)) == {}, "gate off: only checked"
    monkeypatch.setattr(staging, "VERIFIED", True)
    back = faces((RIGHT, {"black_hair"}), (LEFT, {"blonde_hair"}))
    assert staging.proposals(p, checked(sc, p, back), back, ids(sc, p, back)) == {}, "reversed: no proposals"


def test_a_staging_proposal_gets_a_tail_but_a_user_anchor_wins():
    page = page_of(say("안녕.", "lead:1"), say("응, 안녕.", "lead:2"))
    p = page.panels[0]
    r = faces((RIGHT, set()), (LEFT, set()))
    out, records = bubbles.place(page, {str(p.id): r}, {}, {str(p.id): {"lead:1": (0.7, 0.425), "lead:2": (0.3, 0.425)}})
    assert [(a.speaker_ref, a.source, a.confirmed) for a in out.panels[0].anchors] == [("lead:1", "staging", False), ("lead:2", "staging", False)]
    assert all(rr["anchor"] is not None and rr["attention"] == [] for rr in records.values())
    # A new proposal replaces an unconfirmed one; a confirmed one stays where the user put it.
    q = out.panels[0]
    q.anchors[1] = SpeakerAnchor(speaker_ref="lead:2", point=(0.25, 0.4))
    again, _ = bubbles.place(out, {str(p.id): r}, {}, {str(p.id): {"lead:1": (0.72, 0.43), "lead:2": (0.3, 0.425)}})
    assert {a.speaker_ref: (a.point, a.source) for a in again.panels[0].anchors} == {
        "lead:1": ((0.72, 0.43), "staging"), "lead:2": ((0.25, 0.4), "manual")}
    # With no proposals (reversed or unverified) the unconfirmed ones go: phase 19's rules apply.
    none, records = bubbles.place(again, {str(p.id): r}, {}, {})
    assert [a.speaker_ref for a in none.panels[0].anchors] == ["lead:2"]
    assert "unknown_speaker" in records[str(page.bubbles[0].id)]["attention"] and records[str(page.bubbles[1].id)]["anchor"]


def test_reversed_and_unverified_panels_are_flagged_and_keep_as_drawn_silences_only_this_image():
    sc, p = two_leads()
    ps = [page_with(p)]
    back = faces((RIGHT, {"black_hair"}), (LEFT, {"blonde_hair"}))
    view = service.staging_view(ps, sc, EpisodeSettings(), {str(p.id): back})[str(p.id)]
    assert view["attention"] == "staging_reversed" and not view["kept"]
    assert view["message"] == "Page 1, panel 1: Mina stands left and Hana right, but the scene stages Mina right"
    p.staging_kept = p.image_id
    view = service.staging_view(ps, sc, EpisodeSettings(), {str(p.id): back})[str(p.id)]
    assert view["kept"] and view["attention"] is None
    p.image_id = 11  # a new render or import: kept no longer
    view = service.staging_view(ps, sc, EpisodeSettings(), {str(p.id): back})[str(p.id)]
    assert view["attention"] == "staging_reversed"
    vague = faces((RIGHT, set()), (LEFT, {"black_hair"}))
    view = service.staging_view(ps, sc, EpisodeSettings(), {str(p.id): vague})[str(p.id)]
    assert view["attention"] == "staging_unverified" and "the second face from the left is no one's" in view["message"]
    view = service.staging_view(ps, sc, EpisodeSettings(), {str(p.id): None})[str(p.id)]
    assert view["status"] == "unverified" and view["attention"] is None, "not detected yet: nothing to flag"


# --- the mirror: art_id for every stage after the render


def mirrored_state(p):
    return {"runs": {}, "panels": {}, "mirror": {str(p.id): {"copy_id": 11, "source_id": 10, "run_id": "r"}}}


def test_art_id_feeds_continuation_colour_unify_detection_and_export_but_not_the_render():
    sc, p = two_leads()
    p.prompt = "2girls, park"
    q = Panel(polygon=rect(0.06, 0.5, 0.88, 0.4), order=1, leads=[1, 2], scene_id=p.scene_id, continues_from=p.id,
              prompt="2girls, park", continuation_focus=(0.3, 0.5))  # fmt: skip
    lone = Panel(polygon=rect(0.06, 0.92, 0.3, 0.03), order=2, image_id=20)  # no scene: no colour or pass
    page = page_with(p, q, lone)
    ps, es = [page], EpisodeSettings()
    plain = {"runs": {}, "panels": {}}
    before = [service.input_hash(x, sc, es, ps) for x in (p, q)]
    st = mirrored_state(p)
    assert service.art_id(p, st) == 10, "mirror off: the art"
    p.mirror = True
    assert service.art_id(p, st) == 11 and service.art_id(p, plain) == 10
    assert service.input_hash(p, sc, es, ps) == before[0], "a mirror never stales its own render"
    assert service.input_hash(q, sc, es, ps) != before[1], "it stales every panel continuing from it"
    assert service.source(ps, st, sc, es, q) == (p, 11)
    _, tints, _, passes = service.post_view(ps, st, sc, es)
    assert tints[str(p.id)]["shown_id"] == 11 and service.colour_plan(p, None, es, st)["source_id"] == 11
    assert service.unify_plan(ps, st, sc, es, p, tints[str(p.id)])["request"]["source"] == 11
    assert service.shown_ids(ps, st, passes)[str(p.id)] == 11 and service.shown_ids(ps, st, passes)[str(lone.id)] == 20
    assert [x.image_id for x in service.showing(page, passes, st).panels] == [11, None, 20]
    unmirrored = service.showing(page, service.post_view(ps, plain, sc, es)[3], plain)
    assert service.page_hash(service.showing(page, passes, st), es) != service.page_hash(unmirrored, es)
    # A copy of an older image is not the art: the page shows the image, and a continuation waits.
    st["mirror"][str(p.id)]["source_id"] = 9
    assert service.art_id(p, st) == 10
    with pytest.raises(service.Invalid, match="mirror page 1, panel 1 again first"):
        service.source(ps, st, sc, es, q)


# --- the mirror through the app


class Tagger:
    """Hair by the colour under the face: yellow is Mina's (blonde, long), dark is Hana's (black, short)."""

    last_seconds = 0.01

    def tag(self, image):
        r, g, b = np.asarray(image.convert("RGB"), np.float32).reshape(-1, 3).mean(0)
        if r > 150 and g > 150 and b < 100:
            return [Tag("blonde_hair", GENERAL, 0.9), Tag("long_hair", GENERAL, 0.8)]
        return [Tag("black_hair", GENERAL, 0.9), Tag("short_hair", GENERAL, 0.8)]


@pytest.fixture
def app(settings):
    faces_ = Faces([(RIGHT, 0.9), (LEFT, 0.9)])
    bodies = Bodies([((0.55, 0.25, 0.85, 1.0), 0.9), ((0.15, 0.25, 0.45, 1.0), 0.9)])
    with TestClient(create_app(settings, registry(ComicBubbles(faces_, bodies, Tagger())), ModelRegistry({})),
                    base_url="http://127.0.0.1") as client:  # fmt: skip
        yield client


def art():
    """Mina (yellow) on the left, Hana (dark) on the right."""
    a = np.zeros((SIZE[1], SIZE[0], 3), np.uint8)
    a[:, : SIZE[0] // 2] = (230, 200, 40)
    a[:, SIZE[0] // 2 :] = (30, 30, 40)
    a[: SIZE[1] // 3, :, 2] = np.arange(SIZE[0]) % 256  # no two columns alike: a flip shows
    return a


def staged_episode(c):
    """One scene, Mina and Hana in its first panel, Mina speaking first (so the derived staging stands
    her right), imported art showing her on the left: the art is reversed."""
    mina = c.post("/characters", json={"name": "Mina", "tags": MINA}).json()["id"]
    hana = c.post("/characters", json={"name": "Hana", "tags": HANA}).json()["id"]
    ep = new_episode(c)
    sid = str(uuid.uuid4())
    p = ep["pages"][0]["panels"][0]
    p.update(polygon=[list(v) for v in rect(*FRAME)], leads=[mina, hana], scene_id=sid, prompt="2girls, park",
             crop={"mode": "cover", "focal": [0.4, 0.5]}, protected=[{"x": 0.1, "y": 0.1, "w": 0.2, "h": 0.1}])  # fmt: skip
    lines = [say("안녕, 하나야.", f"lead:{mina}"), say("미나구나!", f"lead:{hana}")]
    p["lines"] = [x.model_dump(mode="json") for x in lines]
    p["anchors"] = [{"speaker_ref": f"lead:{mina}", "point": [0.3, 0.4]}, {"speaker_ref": f"lead:{hana}", "point": [0.7, 0.4]}]
    ep["pages"][0]["bubbles"] = [{"line_id": str(x.id), "box": {"x": 0.1, "y": 0.1, "w": 0.2, "h": 0.1}} for x in lines]
    ep["pages"][0]["sfx"] = []
    r = save(c, ep, scenes=[{"id": sid}])
    assert r.status_code == 200, r.text
    ep = r.json()
    buf = io.BytesIO()
    Image.fromarray(art()).save(buf, "PNG")
    r = c.post(f"/comics/{ep['id']}/imports", files={"file": ("a.png", buf.getvalue(), "image/png")},
               data={"panel_id": p["id"], "expected_revision": str(ep["revision"])})  # fmt: skip
    assert r.status_code == 200, r.text
    return r.json(), mina, hana


def mirror(c, ep, on=True, request_id=None, panel=None):
    body = {"expected_revision": ep["revision"], "request_id": request_id or str(uuid.uuid4()), "stage": "mirror",
            "panel_ids": [panel or ep["pages"][0]["panels"][0]["id"]], "mirror": on}  # fmt: skip
    return c.post(f"/comics/{ep['id']}/runs", json=body)


@pytest.mark.parametrize("kind", ["mirror", "import"])
@pytest.mark.parametrize("checkpoint", ["prepare", "save"])
@pytest.mark.parametrize("fails", [False, True])
def test_episode_deletion_waits_for_request_writers_at_every_await(app, monkeypatch, kind, checkpoint, fails):
    """Every request that can still save episode data prevents deletion until it has unwound."""
    c = app
    ep, _, _ = staged_episode(c)
    entered, release = threading.Event(), threading.Event()
    queue = c.app.state.queue
    if checkpoint == "prepare":
        target = "studio.api.comic._mirrored" if kind == "mirror" else "studio.storage.read_upload"
        original = comic._mirrored if kind == "mirror" else storage.read_upload

        def held(*args, **kwargs):
            entered.set()
            assert release.wait(10)
            if fails:
                raise RuntimeError("synthetic writer failure")
            return original(*args, **kwargs)

        monkeypatch.setattr(target, held)
    else:
        original = queue._save

        async def held(*args, **kwargs):
            entered.set()
            while not release.is_set():
                await asyncio.sleep(0.01)
            if fails:
                raise RuntimeError("synthetic writer failure")
            return await original(*args, **kwargs)

        monkeypatch.setattr(queue, "_save", held)

    def write():
        if kind == "mirror":
            return mirror(c, ep)
        buf = io.BytesIO()
        Image.fromarray(art()).save(buf, "PNG")
        return c.post(f"/comics/{ep['id']}/imports", files={"file": ("synthetic.png", buf.getvalue(), "image/png")},
                      data={"panel_id": ep["pages"][0]["panels"][0]["id"], "expected_revision": ep["revision"]})

    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(write)
        try:
            assert entered.wait(10)
            before = get(c, ep)
            response = c.delete(f"/comics/{ep['id']}")
            assert response.status_code == 409
            assert "실행 중인 작업" in response.json()["detail"]
            assert get(c, ep)["pages"] == before["pages"]
            other = new_episode(c)
            assert c.delete(f"/comics/{other['id']}").status_code == 204
        finally:
            release.set()
        if fails:
            with pytest.raises(RuntimeError, match="synthetic writer failure"):
                pending.result(timeout=10)
        else:
            result = pending.result(timeout=10)
            assert result.status_code == (202 if kind == "mirror" else 200), result.text
    assert c.delete(f"/comics/{ep['id']}").status_code == 204


def test_episode_deletion_waits_for_every_overlapping_mirror_request(app, monkeypatch):
    c = app
    ep, _, _ = staged_episode(c)
    queue = c.app.state.queue
    original = queue._save
    entered = [threading.Event(), threading.Event()]
    release = [threading.Event(), threading.Event()]
    arrivals = []

    async def held(*args, **kwargs):
        slot = len(arrivals)
        arrivals.append(slot)
        entered[slot].set()
        while not release[slot].is_set():
            await asyncio.sleep(0.01)
        return await original(*args, **kwargs)

    monkeypatch.setattr(queue, "_save", held)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(mirror, c, ep)
        try:
            assert entered[0].wait(10)
            second = pool.submit(mirror, c, ep)
            assert entered[1].wait(10)
            assert c.delete(f"/comics/{ep['id']}").status_code == 409
            release[0].set()
            assert first.result(timeout=10).status_code == 202
            assert not second.done()
            assert c.delete(f"/comics/{ep['id']}").status_code == 409
        finally:
            for gate in release:
                gate.set()
        assert second.result(timeout=10).status_code == 409  # the first request changed the revision
    assert c.delete(f"/comics/{ep['id']}").status_code == 204


def test_a_reversed_panel_mirrored_reads_staged_and_its_anchors_follow_the_faces(app, settings):
    c = app
    ep, mina, hana = staged_episode(c)
    pid = ep["pages"][0]["panels"][0]["id"]
    _, ep = placed_ep(c, ep)
    got = ep["staging"][pid]
    assert got["status"] == "reversed" and got["attention"] == "staging_reversed", got
    assert got["message"] == "Page 1, panel 1: Mina stands left and Hana right, but the scene stages Mina right"
    faces_ = ep["occupancy"][pid]["detected"]["faces"]
    assert {f["identified"] for f in faces_} == {f"lead:{mina}", f"lead:{hana}"} and faces_[0]["tags"]
    original = ep["pages"][0]["panels"][0]["image_id"]

    r = mirror(c, ep)
    assert r.status_code == 202, r.text
    assert r.json()["job_id"] is None and mirror(c, ep, request_id=None).status_code == 409, "the revision moved on"
    ep = get(c, ep)
    p = ep["pages"][0]["panels"][0]
    copy = ep["mirror"][pid]
    assert p["mirror"] and p["image_id"] == original and copy["current"]
    # The copy: exactly the source flipped, an episode asset out of the gallery.
    art_ = c.app.state.store.get(Artifact, copy["copy_id"])
    with Image.open(settings.data_dir / art_.path) as im:
        assert np.array_equal(np.asarray(im.convert("RGB")), np.fliplr(art()))
    assert copy["copy_id"] in {a["id"] for a in c.get(f"/comics/{ep['id']}/assets").json()}
    assert copy["copy_id"] not in {a["id"] for a in c.get("/artifacts").json()["items"]}
    # Fractions of the art flip in the same write: a confirmed anchor stays on its person's face.
    assert {a["speaker_ref"]: a["point"] for a in p["anchors"]} == {f"lead:{mina}": [0.7, 0.4], f"lead:{hana}": [0.3, 0.4]}
    assert p["protected"][0]["x"] == 0.7 and p["crop"]["focal"] == [0.6, 0.5]
    assert ep["bubbles"][ep["pages"][0]["id"]]["status"] == "stale"

    _, ep = placed_ep(c, ep)  # the copy is a new image: detected again
    assert ep["occupancy"][pid]["image_id"] == copy["copy_id"]
    got = ep["staging"][pid]
    assert got["status"] == "staged" and got["attention"] is None and got["order"] == [f"lead:{hana}", f"lead:{mina}"]
    # Mina's line's tail points at her mirrored face, on the right.
    page = ep["pages"][0]
    first = next(b for b in page["bubbles"] if b["line_id"] == page["panels"][0]["lines"][0]["id"])
    anchor = ep["bubbles"][page["id"]]["placements"][first["id"]]["anchor"]
    x, _, w, _ = service.bubbles.art_rect(Panel.model_validate(page["panels"][0]), SIZE)
    assert anchor is not None and (anchor[0] - x) / w > 0.6, anchor


def test_mirror_off_undoes_on_exactly_and_a_repeated_request_is_the_same_run(app):
    c = app
    ep, _, _ = staged_episode(c)
    before = ep["pages"][0]["panels"][0]
    rid = str(uuid.uuid4())
    first = mirror(c, ep, request_id=rid).json()
    assert mirror(c, ep, request_id=rid).json() == first
    ep = get(c, ep)
    copy = ep["mirror"][before["id"]]["copy_id"]
    assert mirror(c, ep, on=False).status_code == 202
    ep = get(c, ep)
    after = ep["pages"][0]["panels"][0]
    assert not after["mirror"] and {k: after[k] for k in ("anchors", "protected", "crop")} == {k: before[k] for k in ("anchors", "protected", "crop")}
    assert ep["mirror"][before["id"]] == {"copy_id": copy, "current": True}, "the copy is kept"
    r = mirror(c, ep)  # on again reuses it
    assert r.status_code == 202 and get(c, ep)["mirror"][before["id"]]["copy_id"] == copy


def test_a_new_image_ends_the_mirror_and_flips_the_fractions_back(app):
    c = app
    ep, _, _ = staged_episode(c)
    before = ep["pages"][0]["panels"][0]
    assert mirror(c, ep).status_code == 202
    ep = get(c, ep)
    buf = io.BytesIO()
    Image.fromarray(np.fliplr(art())).save(buf, "PNG")
    r = c.post(f"/comics/{ep['id']}/imports", files={"file": ("b.png", buf.getvalue(), "image/png")},
               data={"panel_id": before["id"], "expected_revision": str(ep["revision"])})  # fmt: skip
    assert r.status_code == 200, r.text
    ep = get(c, r.json())
    p = ep["pages"][0]["panels"][0]
    assert not p["mirror"] and p["image_id"] != before["image_id"] and not ep["mirror"][p["id"]]["current"]
    # The coordinates sit on the new image as shown, unmirrored: as they were before the mirror.
    assert {k: p[k] for k in ("anchors", "protected", "crop")} == {k: before[k] for k in ("anchors", "protected", "crop")}


def test_a_mirror_needs_art_and_a_client_save_never_turns_it(app):
    c = app
    ep = new_episode(c)
    r = mirror(c, ep)
    assert r.status_code == 422 and "has no image to mirror" in r.text
    ep, _, _ = staged_episode(c)
    ep["pages"][0]["panels"][0]["mirror"] = True
    ep = save(c, ep).json()
    assert ep["pages"][0]["panels"][0]["mirror"] is False, "the server's field"


def test_flip_is_its_own_inverse_for_every_fraction():
    p = Panel(polygon=rect(*FRAME), anchors=[SpeakerAnchor(speaker_ref="lead:1", point=(0.1234, 0.5), source="staging", confirmed=False)],
              protected=[Region(x=0.0, y=0.1, w=0.35, h=0.2)], crop=Crop(focal=(0.9, 0.2)))  # fmt: skip
    q = Panel(polygon=rect(0.06, 0.5, 0.88, 0.4), order=1, continues_from=p.id, continuation_focus=(0.25, 0.75))
    ps = [Page(index=0, side="left", panels=[p, q])]
    was = [x.model_copy(deep=True) for x in (p, q)]
    service._flip(ps, p)
    assert p.anchors[0].point == (0.8766, 0.5) and (p.anchors[0].source, p.anchors[0].confirmed) == ("staging", False)
    assert p.protected[0].x == 0.65 and p.crop.focal == (0.1, 0.2) and q.continuation_focus == (0.75, 0.75)
    service._flip(ps, p)
    assert [p, q] == was


HINT = "The girl with long blonde hair stands on the right; the girl with short black hair stands on the left."


def test_the_render_hint_names_each_side_by_hair_never_by_name():
    sc, p = two_leads()
    cast, who = staging.cast_tags(p, sc), staging.names(sc)
    assert staging.hint(p, ["lead:1", "lead:2"], cast, who, False) == (HINT, None)  # the benchmark's variant C, word for word
    assert staging.hint(p, ["lead:2", "lead:1"], cast, who, True) == (
        "The girl with short hair stands on the right; the girl with long hair stands on the left.", None)  # monochrome: no colour word
    assert staging.hint(p, ["lead:1"], cast, who, False) == (None, None)
    alike, q = two_leads(hana="1girl, black hair, long hair, red eyes")
    assert staging.hint(q, ["lead:1", "lead:2"], staging.cast_tags(q, alike), who, True) == (
        None, "no render hint: no hair tag left in monochrome tells Mina and Hana apart")
    assert staging.describe("1boy, (short hair:1.2), brown_hair", False) == "the boy with short brown hair"
    assert staging.describe("solo, smile", False) is None


def test_finalise_ends_with_the_hint_after_monochrome_and_an_expansion_gets_the_prompt_without_it():
    h = "The girl with long hair stands on the right; the girl with short hair stands on the left."
    fin = prompts.finalise("1girl, blue eyes, cafe", "monochrome", "render", h)
    assert fin.positive == f"monochrome, greyscale, screentone, 1girl, cafe, {h}" and fin.hint == h
    assert fin.locked == "monochrome, greyscale, screentone, 1girl, cafe"
    assert prompts.finalise("cafe", "colour", "render").locked == "cafe"


def test_the_hint_is_a_render_input_only_for_a_panel_drawing_two_staged_people():
    sc, p = two_leads()  # Mina speaks first: she stands right
    ps, es = [page_with(p)], EpisodeSettings()
    _, fin = service.resolved(p, sc, es, ps)
    assert fin.positive.endswith(f", {HINT}")
    swapped = sc.model_copy(update={"scenes": [sc.scenes[0].model_copy(update={"staging": ["lead:2", "lead:1"]})]})
    assert service.input_hash(p, swapped, es, ps) != service.input_hash(p, sc, es, ps), "a staging edit stales a two-person render"
    alone = p.model_copy(update={"leads": [1], "lines": p.lines[:1]})
    one = [page_with(alone)]
    assert service.resolved(alone, sc, es, one)[1].hint == ""
    assert service.input_hash(alone, swapped, es, one) == service.input_hash(alone, sc, es, one)
    assert service.render_hint(alone, sc, es, one) == (None, None)


def test_hybrid_preview_does_not_invent_legacy_positions_from_draft_dialogue(app):
    c = app
    mina = c.post("/characters", json={"name": "Mina", "tags": MINA}).json()["id"]
    hana = c.post("/characters", json={"name": "Hana", "tags": HANA}).json()["id"]
    ep, sid = new_episode(c, page_count=2), str(uuid.uuid4())
    for page in ep["pages"]:
        page["panels"][0].update(leads=[mina, hana], scene_id=sid, prompt="2girls, park", lines=[])
        page["bubbles"], page["sfx"] = [], []
    first = ep["pages"][0]["panels"][0]
    first["lines"] = [x.model_dump(mode="json") for x in (say("안녕.", f"lead:{mina}"), say("응.", f"lead:{hana}"))]
    ep["pages"][0]["bubbles"] = [{"line_id": x["id"], "box": {"x": 0.1, "y": 0.1, "w": 0.2, "h": 0.1}} for x in first["lines"]]
    r = save(c, ep, scenes=[{"id": sid}])  # no staging set: Mina speaks first, so she stands right
    assert r.status_code == 200, r.text
    ep = r.json()

    def preview(pages=None):
        body = {"page": ep["pages"][1], **({"pages": pages} if pages is not None else {})}
        r = c.post(f"/comics/{ep['id']}/preview", json=body)
        assert r.status_code == 200, r.text
        pid = ep["pages"][1]["panels"][0]["id"]
        return r.json()["resolved"][pid]["hint"], r.json()["input_hashes"][pid]

    stored = preview()
    assert stored[0] is None and preview(ep["pages"]) == stored
    draft = json.loads(json.dumps(ep["pages"]))
    draft[0]["panels"][0]["lines"][0]["speaker_ref"] = f"lead:{hana}"  # unsaved: Hana speaks first on page 1
    hint, hashed = preview(draft)
    assert hint is None and hashed == stored[1]  # actual generated positions drive anchors, dialogue does not redraw art


def test_the_preview_binds_the_cast_of_every_draft_page_it_reads(app):
    c = app
    mina = c.post("/characters", json={"name": "Mina", "tags": MINA}).json()["id"]
    hana = c.post("/characters", json={"name": "Hana", "tags": HANA}).json()["id"]
    ep, sid = new_episode(c, page_count=2), str(uuid.uuid4())
    for page in ep["pages"]:
        page["panels"][0].update(leads=[mina], scene_id=sid, prompt="1girl, park", lines=[])
        page["bubbles"], page["sfx"] = [], []
    source = ep["pages"][0]["panels"][0]["id"]
    ep["pages"][1]["panels"][0]["continues_from"] = source
    ep = save(c, ep, scenes=[{"id": sid}]).json()
    buf = io.BytesIO()
    Image.fromarray(art()).save(buf, "PNG")
    r = c.post(f"/comics/{ep['id']}/imports", files={"file": ("a.png", buf.getvalue(), "image/png")},
               data={"panel_id": source, "expected_revision": str(ep["revision"])})  # fmt: skip
    ep = r.json()
    draft = json.loads(json.dumps(ep["pages"]))
    draft[0]["panels"][0]["leads"] = [mina, hana]  # unsaved: Hana, not yet bound, joins the source panel
    r = c.post(f"/comics/{ep['id']}/preview", json={"page": draft[1], "pages": draft})
    assert r.status_code == 200, r.text
    sheets = json.dumps(get(c, ep)["sheets"], ensure_ascii=False)
    assert "Mina" in sheets and "Hana" not in sheets, "a preview stores nothing"


def test_extras_are_identified_by_their_own_tags():
    e = Extra(name="점원", tags="1boy, brown hair, short hair")
    s = Scene()
    sc = Script(scenes=[s], extras=[e], sheets=Sheets(characters={1: sheet(1, "Mina", MINA)}))
    p = Panel(polygon=rect(*FRAME), leads=[1], extras=[e.id], scene_id=s.id, image_id=1, render_size=tuple(SIZE))
    got = ids(sc, p, faces((RIGHT, {"brown_hair"}), (LEFT, {"long_hair"})))
    assert [x["identified"] for x in got] == [f"extra:{e.id}", "lead:1"]
