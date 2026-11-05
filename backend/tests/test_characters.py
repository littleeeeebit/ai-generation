"""Phase 11: character sheets — the CRUD, resolution at run time, and what the results store.
Synthetic sheets, LoRAs and images only."""

import io
import json
from types import SimpleNamespace

import pytest
from conftest import FakePipeline, wait_for
from fastapi.testclient import TestClient
from PIL import Image
from test_lora import kohya, write
from test_video_wan import wan_lora

from studio.api.app import create_app
from studio.engine.registry import ModelRegistry
from studio.engine.tagger import Tag
from studio.engine.tags import CHARACTER, GENERAL, RATING
from studio.jobs.store import Artifact
from studio.pipelines import cast
from studio.pipelines.base import Output, registry
from studio.pipelines.detail_face import DetailFaceRequest
from studio.pipelines.h3 import Ref2VARequest
from studio.pipelines.i2v_wan22 import I2VRequest
from studio.pipelines.t2i_anima import T2IAnimaRequest


class Echo:
    """Runs nothing: stores the request it was given, as a pipeline stores its params."""

    def __init__(self, name, Request):
        self.name, self.Request = name, Request

    def run(self, req, ctx):
        return [Output(image=Image.new("RGB", (8, 8)), seed=None, params=req.model_dump())]


@pytest.fixture
def blocker():
    return FakePipeline("block")


@pytest.fixture
def c(settings, blocker):
    for n in "abcdefghi":
        write(settings.loras_dir / f"{n}.safetensors", kohya(40))
    wan_lora(settings.loras_dir / "w_high.safetensors")
    wan_lora(settings.loras_dir / "w_low.safetensors")
    pipes = registry(
        blocker, Echo("t2i", T2IAnimaRequest), Echo("wan", I2VRequest), Echo("ref2va", Ref2VARequest),
        Echo("detail", DetailFaceRequest),
    )
    with TestClient(create_app(settings, pipes, ModelRegistry({})), base_url="http://127.0.0.1") as client:
        yield client


def upload(c, kind="image") -> int:
    buf = io.BytesIO()
    Image.new("L" if kind == "mask" else "RGB", (64, 64)).save(buf, format="PNG")
    r = c.post("/uploads", files={"file": ("a.png", buf.getvalue(), "image/png")}, data={"kind": kind})
    return r.json()["artifact"]["id"]


def run(c, pipeline, request, status="done") -> dict:
    """Submit, wait, and return the job (with the stored params of its one result)."""
    r = c.post("/jobs", json={"pipeline": pipeline, "request": request})
    assert r.status_code == 200, r.text
    job = wait_for(c, r.json()["id"], "done", "failed")
    assert job["status"] == status, job
    arts = c.get(f"/jobs/{job['id']}/artifacts").json()
    return {**job, "params": json.loads(arts[0]["request_json"]) if arts else None}


# --- CRUD ------------------------------------------------------------------------------------------


def test_crud_round_trip_and_refusals(c):
    ref = upload(c)
    body = {
        "name": " Aoi ",
        "tags": "aoi \\(character\\), (blue hair:1.2), red eyes",
        "loras": {"anima": [{"name": "a.safetensors", "strength_model": 0.8}], "wan": [{"name": "w_low.safetensors"}]},
        "references": [ref],
        "note": "outfit: school",
    }
    r = c.post("/characters", json=body)
    assert r.status_code == 201, r.text
    ch = r.json()
    assert ch["name"] == "Aoi" and ch["references"] == [ref] and ch["warnings"] == []
    assert ch["loras"]["anima"] == [{"name": "a.safetensors", "strength_model": 0.8, "strength_te": 1.0}]
    assert ch["loras"]["h3"] == []

    # The editor shows each refusal's text as it comes, so each is Korean.
    def refused(status, json, detail):
        r = c.post("/characters", json=json)
        assert (r.status_code, r.json()["detail"]) == (status, detail)

    refused(409, {**body, "name": "Aoi"}, "같은 이름의 캐릭터가 이미 있음")
    mask = upload(c, "mask")
    refused(422, {**body, "name": "B", "references": [mask]}, f"참고 그림 1: 그림 #{mask}이 없거나 그림이 아님")
    refused(422, {**body, "name": "B", "references": [ref] * 10}, "참고 그림: 9개까지만 받음")
    refused(422, {**body, "name": "B", "references": [999]}, "참고 그림 1: 그림 #999이 없거나 그림이 아님")
    refused(422, {"name": "x" * 101}, "이름: 100자까지만 받음")
    # A LoRA of the wrong family, under the family it is filed as
    refused(422, {"name": "B", "loras": {"anima": [{"name": "w_high.safetensors"}]}},
            "Anima 칸: LoRA 'w_high.safetensors': Wan LoRA라 Anima에 쓸 수 없음")
    refused(422, {"name": "  "}, "이름: 비어 있으면 안 됨")
    assert c.patch("/characters/12345", json={"name": "Z"}).json()["detail"] == "이미 지워진 캐릭터"

    other = c.post("/characters", json={"name": "Ren"}).json()
    assert c.patch(f"/characters/{other['id']}", json={"name": "Aoi"}).status_code == 409
    p = c.patch(f"/characters/{ch['id']}", json={"tags": "green hair"})
    assert p.status_code == 200 and p.json()["tags"] == "green hair" and p.json()["note"] == "outfit: school"
    assert [x["name"] for x in c.get("/characters").json()] == ["Aoi", "Ren"]

    assert c.delete(f"/characters/{ch['id']}").status_code == 204
    assert c.delete(f"/characters/{ch['id']}").status_code == 404
    assert c.get(f"/artifacts/{ref}").status_code == 200  # the sheet's reference stays


def test_a_removed_lora_is_a_warning_not_a_failure(c, settings):
    ch = c.post("/characters", json={"name": "A", "loras": {"anima": [{"name": "i.safetensors"}]}}).json()
    (settings.loras_dir / "i.safetensors").unlink()
    [listed] = c.get("/characters").json()
    assert listed["id"] == ch["id"] and listed["warnings"] == ["Anima 칸 — LoRA 폴더에 없는 파일: 'i.safetensors'"]


# --- resolution (pure) -----------------------------------------------------------------------------


def sheet(id, name, tags="", loras=None, references=()):
    return SimpleNamespace(id=id, name=name, tags=tags, loras=loras or {}, references=list(references))


def test_tags_follow_the_locked_tags_and_loras_merge_by_family():
    a = sheet(1, "A", "a \\(x\\), blue hair", {"anima": [{"name": "a", "strength_model": 0.5}], "wan": [{"name": "w"}]})
    b = sheet(2, "B", " red eyes, ", {"anima": [{"name": "b"}, {"name": "a", "strength_model": 0.1}]})
    req = {"prompt": "masterpiece, 1girl,", "loras": [{"name": "b", "strength_model": 0.9}], "characters": [1, 2]}
    out = cast.apply(req, T2IAnimaRequest, [a, b])
    assert out["prompt"] == "masterpiece, 1girl, a \\(x\\), blue hair, red eyes"
    # the request's own strength on a duplicate; the first sheet's on a duplicate between sheets
    assert out["loras"] == [{"name": "b", "strength_model": 0.9}, {"name": "a", "strength_model": 0.5}]
    assert out["characters"] == [] and [m["name"] for m in out["cast"]] == ["A", "B"]
    assert "references" not in out
    # Expanded, an Anima image leaves the sheets to the expander (from cast), not to the locked tags
    expanded = cast.apply({**req, "expand": {"idea": "rain"}}, T2IAnimaRequest, [a, b])
    assert expanded["prompt"] == "masterpiece, 1girl," and expanded["cast"][0]["tags"] == a.tags

    wan = cast.apply({"prompt": "", "expand": {}, "loras": [], "characters": [1, 2]}, I2VRequest, [a, b])
    assert wan["loras"] == [{"name": "w"}]
    assert wan["prompt"] == ""  # only an idea: the tags go to the prompt writer as the subject
    typed = cast.apply({"prompt": "she waves", "loras": [], "characters": [1]}, I2VRequest, [a])
    assert typed["prompt"] == "she waves, a \\(x\\), blue hair"
    # A prompt of characters alone, for an image and for a clip with nothing to expand
    assert cast.apply({"prompt": "", "characters": [2]}, T2IAnimaRequest, [b])["prompt"] == "red eyes"
    assert cast.apply({"prompt": "", "characters": [2]}, I2VRequest, [b])["prompt"] == "red eyes"


def test_ref2va_takes_the_characters_references_first_and_caps_them():
    a, b = sheet(1, "A", references=[11, 12]), sheet(2, "B", references=[21])
    out = cast.apply({"prompt": "x", "references": [5], "characters": [2, 1]}, Ref2VARequest, [b, a])
    assert out["references"] == [21, 11, 12, 5]
    with pytest.raises(ValueError, match="characters B, A .* at most 9"):
        cast.apply({"prompt": "x", "references": list(range(7)), "characters": [2, 1]}, Ref2VARequest, [b, a])


FOUND = [Tag("rating:g", RATING, 0.9), Tag("1girl", GENERAL, 0.99), Tag("aoi_(x)", CHARACTER, 0.9),
         Tag("long_hair", GENERAL, 0.9), Tag("blue_eyes", GENERAL, 0.8), Tag("closed_eyes", GENERAL, 0.7),
         Tag("hand_in_own_hair", GENERAL, 0.6), Tag("school_uniform", GENERAL, 0.8), Tag("sitting", GENERAL, 0.9),
         Tag("outdoors", GENERAL, 0.9), Tag("hair_ribbon", GENERAL, 0.5), Tag("upper_body", GENERAL, 0.9),
         Tag("parted_lips", GENERAL, 0.6)]  # fmt: skip


def test_appearance_keeps_the_character_and_its_look():
    assert cast.appearance(FOUND) == "aoi \\(x\\), long hair, blue eyes, school uniform, hair ribbon"


def test_a_sheet_keeps_one_hair_and_one_eye_colour_unless_the_picture_mixes_them():
    # Live: `red hair, pink hair` on one sheet, and every correction drew the hair halfway between.
    found = [Tag("pink_hair", GENERAL, .41), Tag("red_hair", GENERAL, .93), Tag("green_eyes", GENERAL, .9),
             Tag("blue_eyes", GENERAL, .36), Tag("braid", GENERAL, .8), Tag("black_jacket", GENERAL, .7)]
    assert cast.appearance(found) == "red hair, green eyes, braid, black jacket"
    mixed = [*found, Tag("two-tone_hair", GENERAL, .6), Tag("heterochromia", GENERAL, .5)]
    assert cast.appearance(mixed) == "pink hair, red hair, green eyes, blue eyes, braid, black jacket, two-tone hair, heterochromia"


def test_a_garment_found_without_a_colour_keeps_the_taggers_likeliest_colour_of_it():
    # Live: `hoodie` 0.88 with black hoodie at 0.08 (a two-tone hoodie), and the redraws drew it black or blue.
    found = [Tag("black_hair", GENERAL, .98), Tag("shorts", GENERAL, .95), Tag("hoodie", GENERAL, .88),
             Tag("black_shorts", GENERAL, .43), Tag("hood_down", GENERAL, .32)]
    vocabulary = {"black_hoodie", "grey_hoodie", "black_shorts", "grey_shorts", "hoodie", "shorts"}
    assert cast.uncoloured(found, vocabulary) == {"hoodie"}
    scored = [*found, Tag("black_hoodie", GENERAL, .082), Tag("grey_hoodie", GENERAL, .049),
              Tag("grey_shorts", GENERAL, .14), Tag("two-tone_hoodie", GENERAL, .029)]
    assert cast.appearance(found, scored) == "black hair, shorts, hoodie, black hoodie, black shorts, hood down"
    # A garment whose colour was found, or a picture with no garment to colour, asks for nothing more.
    assert cast.uncoloured([Tag("shorts", GENERAL, .9), Tag("black_shorts", GENERAL, .4)], vocabulary) == set()
    assert cast.appearance(found) == "black hair, shorts, hoodie, black shorts, hood down"


def test_a_sheet_locks_only_lasting_traits_never_an_expression_pose_or_framing_with_a_body_word():
    general = lambda _: GENERAL  # noqa: E731
    traits = ("black hair, aqua hair, very long hair, blue eyes, dark skin, large breasts, pointy ears, cat ears, "
              "fox tail, twintails, ahoge, freckles").split(", ")
    assert cast.sheet_tags(", ".join(traits), general) == (traits, [])
    # Closed eyes or a hand in the hair name a body part but are not who she is: replaceable
    assert cast.sheet_tags("black hair, blue eyes, closed eyes, hand in own hair, half-closed eyes, parted lips, "
                           "upper body, full body", general) == (
        ["black hair", "blue eyes"], ["closed eyes", "hand in own hair", "half-closed eyes", "parted lips", "upper body", "full body"])
    # So are states whose words no list in cast.py names, and any made-up word beside a body noun
    states = ("clenched teeth, licking lips, wet hair, messy hair, glowing eyes, tail wagging, sparkling eyes, "
              "biting lip, zzq eyes, zzq hair, zzq skin, zzq tail").split(", ")
    assert cast.sheet_tags(", ".join(states), general) == ([], states)
    # An unknown tag is a name unless it holds a body word: then it is a trait only by the same test
    assert cast.sheet_tags("aoi \\(oc\\), zzq eyes, blue eyes", lambda _: None) == (["aoi \\(oc\\)", "blue eyes"], ["zzq eyes"])
    # The line appearance() draws: of the tagger's tags, a sheet locks only body tags appearance() keeps
    general = [t.name.replace("_", " ") for t in FOUND if t.category == GENERAL]
    who, _ = cast.sheet_tags(", ".join(general), lambda _: GENERAL)
    assert who == ["long hair", "blue eyes"] and set(who) <= set(cast.appearance(FOUND).split(", "))


def test_appearance_endpoint_reads_the_stored_tags(c):
    art = upload(c)
    c.app.state.store.set_tags(art, [Tag("aoi_(x)", CHARACTER, 0.9), Tag("sitting", GENERAL, 0.9), Tag("red_scarf", GENERAL, 0.8)])
    assert c.get(f"/artifacts/{art}/appearance").json() == {"tags": "aoi \\(x\\), red scarf"}


# --- through the queue -----------------------------------------------------------------------------


def test_stored_params_are_resolved_and_reproduce_without_the_sheet(c):
    ch = c.post("/characters", json={"name": "A", "tags": "blue hair", "loras": {"anima": [{"name": "a.safetensors"}]}}).json()
    job = run(c, "t2i", {"prompt": "1girl", "characters": [ch["id"]], "seed": 3})
    params = job["params"]
    assert params["prompt"] == "1girl, blue hair" and params["characters"] == []
    assert params["cast"] == [{"id": ch["id"], "name": "A", "tags": "blue hair"}]
    assert [r["name"] for r in params["loras"]] == ["a.safetensors"]
    # The job keeps what was asked; the result what ran.
    assert json.loads(c.get(f"/jobs/{job['id']}").json()["request_json"])["characters"] == [ch["id"]]

    c.delete(f"/characters/{ch['id']}")
    again = run(c, "t2i", params)["params"]
    assert again == params


def test_the_job_uses_the_sheet_as_it_is_when_it_starts(c, blocker):
    ch = c.post("/characters", json={"name": "A", "tags": "blue hair"}).json()
    blocker.gate.clear()
    first = c.post("/jobs", json={"pipeline": "block", "request": {"prompt": "x"}}).json()
    queued = c.post("/jobs", json={"pipeline": "t2i", "request": {"prompt": "1girl", "characters": [ch["id"]]}}).json()
    c.patch(f"/characters/{ch['id']}", json={"tags": "green hair"})
    blocker.gate.set()
    wait_for(c, first["id"], "done")
    job = wait_for(c, queued["id"], "done")
    [art] = c.get(f"/jobs/{job['id']}/artifacts").json()
    assert json.loads(art["request_json"])["prompt"] == "1girl, green hair"


def test_a_sheet_deleted_before_the_run_fails_the_job(c, blocker):
    ch = c.post("/characters", json={"name": "A", "tags": "x"}).json()
    blocker.gate.clear()
    c.post("/jobs", json={"pipeline": "block", "request": {"prompt": "x"}})
    queued = c.post("/jobs", json={"pipeline": "t2i", "request": {"prompt": "1girl", "characters": [ch["id"]]}}).json()
    c.delete(f"/characters/{ch['id']}")
    blocker.gate.set()
    job = wait_for(c, queued["id"], "done", "failed")
    assert job["status"] == "failed" and f"character #{ch['id']} was deleted" in job["error"]


def test_unknown_characters_and_too_many_are_422(c):
    ids = [c.post("/characters", json={"name": n}).json()["id"] for n in "ABCD"]
    post = lambda chars: c.post("/jobs", json={"pipeline": "t2i", "request": {"prompt": "x", "characters": chars}})  # noqa: E731
    assert post([999]).status_code == 422
    assert post(ids).status_code == 422  # at most 3
    assert post(ids[:3]).status_code == 200


def test_a_blank_prompt_needs_a_character_with_tags(c):
    first = upload(c)
    bare = c.post("/characters", json={"name": "Bare", "references": [first]}).json()["id"]
    tagged = c.post("/characters", json={"name": "Aoi", "tags": "blue hair"}).json()["id"]
    post = lambda p, r: c.post("/jobs", json={"pipeline": p, "request": r})  # noqa: E731
    assert post("t2i", {"prompt": "", "characters": [bare]}).status_code == 422
    assert post("wan", {"source": first, "prompt": " ", "characters": [bare]}).status_code == 422
    # Whitespace is no tags, by the same test the prompt gets at run (str.strip's, Unicode too).
    for i, blank in enumerate(["\t", " ,\n, 　,"]):
        ws = c.post("/characters", json={"name": f"W{i}", "tags": blank}).json()["id"]
        assert post("t2i", {"prompt": "", "characters": [ws]}).status_code == 422
    assert cast.clean(" ,\tred eyes, (x:1.2),　") == "red eyes, (x:1.2)"
    assert run(c, "t2i", {"prompt": "", "characters": [bare, tagged]})["params"]["prompt"] == "blue hair"
    # A clip with the chip alone: the tags are the prompt.
    assert run(c, "wan", {"source": first, "prompt": "", "characters": [tagged]})["params"]["prompt"] == "blue hair"
    # Ref2VA's references likewise: a sheet without any does not stand in for them.
    assert post("ref2va", {"prompt": "x", "characters": [tagged]}).status_code == 422
    assert post("ref2va", {"prompt": "", "characters": [bare]}).status_code == 422  # references, no tags
    # A pipeline that fills a blank prompt itself keeps its rule: the face detailer tags the image.
    assert run(c, "detail", {"source": first, "prompt": "", "characters": [bare]})["params"]["prompt"] == ""


def test_a_sheet_emptied_before_the_run_fails_the_job(c, blocker):
    ch = c.post("/characters", json={"name": "A", "tags": "blue hair"}).json()
    blocker.gate.clear()
    c.post("/jobs", json={"pipeline": "block", "request": {"prompt": "x"}})
    queued = c.post("/jobs", json={"pipeline": "t2i", "request": {"prompt": "", "characters": [ch["id"]]}}).json()
    c.patch(f"/characters/{ch['id']}", json={"tags": " , "})
    blocker.gate.set()
    job = wait_for(c, queued["id"], "done", "failed")
    assert job["status"] == "failed" and "unless expand is set or a character has tags" in job["error"]


def test_submit_refuses_what_the_run_would(c, settings):
    """Submit resolves the sheets as the run will; whatever that run would refuse is a 422."""
    post = lambda p, r: c.post("/jobs", json={"pipeline": p, "request": r})  # noqa: E731
    loras = [{"name": f"{n}.safetensors"} for n in "abcdefgh"]
    aoi = c.post("/characters", json={"name": "Aoi", "loras": {"anima": [{"name": "i.safetensors"}]}}).json()["id"]
    r = post("t2i", {"prompt": "x", "loras": loras, "characters": [aoi]})
    assert r.status_code == 422 and "characters Aoi bring the LoRAs to 9" in r.text

    refs = [upload(c) for _ in range(5)]
    ren = c.post("/characters", json={"name": "Ren", "tags": "x", "references": refs}).json()["id"]
    r = post("ref2va", {"prompt": "x", "references": refs, "characters": [ren]})
    assert r.status_code == 422 and "characters Ren bring the references to 10" in r.text

    # A sheet's LoRA file removed, a sheet's reference gone from the gallery
    (settings.loras_dir / "i.safetensors").unlink()
    assert post("t2i", {"prompt": "x", "characters": [aoi]}).status_code == 422
    c.app.state.store.delete(Artifact, refs[0])
    r = post("ref2va", {"prompt": "x", "characters": [ren]})
    assert r.status_code == 422 and "characters Ren" in r.text


def test_over_the_lora_cap_after_an_edit_fails_the_job_naming_the_characters(c, blocker):
    loras = [{"name": f"{n}.safetensors"} for n in "abcdefgh"]
    ch = c.post("/characters", json={"name": "Aoi"}).json()
    blocker.gate.clear()
    c.post("/jobs", json={"pipeline": "block", "request": {"prompt": "x"}})
    queued = c.post("/jobs", json={"pipeline": "t2i", "request": {"prompt": "x", "loras": loras, "characters": [ch["id"]]}})
    assert queued.status_code == 200, queued.text
    c.patch(f"/characters/{ch['id']}", json={"loras": {"anima": [{"name": "i.safetensors"}]}})
    blocker.gate.set()
    job = wait_for(c, queued.json()["id"], "done", "failed")
    assert job["status"] == "failed" and "characters Aoi bring the LoRAs to 9" in job["error"]


def test_wan_takes_only_the_wan_loras_and_ref2va_the_references(c):
    first, own, mine = upload(c), upload(c), upload(c)
    ch = c.post("/characters", json={
        "name": "A", "tags": "blue hair", "references": [mine],
        "loras": {"anima": [{"name": "a.safetensors"}], "wan": [{"name": "w_high.safetensors", "strength_low": 0.5}]},
    }).json()  # fmt: skip
    wan = run(c, "wan", {"source": first, "prompt": "she waves", "characters": [ch["id"]]})["params"]
    assert [(r["name"], r["strength_low"]) for r in wan["loras"]] == [("w_high.safetensors", 0.5)]
    assert wan["prompt"] == "she waves, blue hair"

    # No references of its own: the character's are enough.
    assert c.post("/jobs", json={"pipeline": "ref2va", "request": {"prompt": "x"}}).status_code == 422
    alone = run(c, "ref2va", {"prompt": "x", "characters": [ch["id"]]})["params"]
    assert alone["references"] == [mine]
    both = run(c, "ref2va", {"prompt": "x", "references": [own], "characters": [ch["id"]]})["params"]
    assert both["references"] == [mine, own] and both["loras"] == []
