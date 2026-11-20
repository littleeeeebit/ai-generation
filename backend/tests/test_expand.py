"""Phase 3: tag module, expand request, pipeline order, LLM adapter (fake servers), .env, GET /llm."""

import json
import logging
import re
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest
from conftest import wait_for
from fastapi.testclient import TestClient
from PIL import Image
from pydantic import ValidationError
from studio import settings as settings_mod
from studio.api.app import create_app
from studio.engine import tags
from studio.engine.llm import (
    LOCAL_MODELS,
    Expander,
    ExpandError,
    Subject,
    Variant,
)
from studio.engine.registry import ModelRegistry
from studio.pipelines import anima_base
from studio.pipelines.base import RunContext, registry
from studio.pipelines.cast import CastMember, sheet_tags
from studio.pipelines.t2i_anima import T2IAnima, T2IAnimaRequest
from studio.settings import DEEPSEEK_MODELS, DEEPSEEK_OUTPUT, GEMINI_MODELS, Settings

REPO = settings_mod.REPO_ROOT  # the real root, captured before conftest patches it per test
CTX = {"loras_dir": None}
DICT = {
    "long_hair": 0, "1girl": 0, "2girls": 0, "no_humans": 0, "smile": 0, "^_^": 0,
    "outdoors": 0, "hatsune_miku": 4, "rem_(re:zero)": 4, "vocaloid": 3, "highres": 5,
    "old_tag": 6, "some_artist": 1,
    "1boy": 0, "aqua_hair": 0, "aqua_eyes": 0, "twintails": 0, "school_uniform": 0, "necktie": 0,
    "maid": 0, "black_hair": 0, "suit": 0, "waving": 0, "standing": 0, "from_above": 0, "city": 0,
    "night": 0, "blue_eyes": 0, "bikini": 0, "sitting": 0, "indoors": 0,
    "open_eyes": 0, "crossed_arms": 0,
}


def dictionary() -> tags.Dictionary:
    return tags.Dictionary(dict(DICT))


def variant(*general, caption="", kind="description", **subject) -> Variant:
    """A fake model's answer: a count tag opens one subject holding the rest as appearance (and
    `subject`'s slots); with none, the rest is the setting."""
    counts = [t for t in general if tags.COUNT.match(tags.normalise(t))]
    rest = [t for t in general if t not in counts]
    subjects = [Subject(**{"character": None, "series": None, "clothing": [], "expression_pose": [], **subject,
                           "count": counts[0], "appearance": rest})] if counts else []
    return Variant(rating="safe", kind=kind, subjects=subjects, composition=[], setting=[] if counts else rest,
                   lighting=[], caption=caption)


def write_csv(path):
    path.write_text(
        "name,type,count\n" + "".join(f"{n},{t},100\n" for n, t in DICT.items()),
        encoding="utf-8",
    )
    return path


# --- tags


def test_normalise_and_render():
    assert tags.normalise(" Rem (Re:Zero) ") == "rem_(re:zero)"
    assert tags.render("rem_(re:zero)") == "rem (re:zero)"
    assert tags.render("^_^") == "^_^" and tags.render("o_o") == "o_o"
    assert tags.render("long_hair") == "long hair"


def test_check_fixes_drops_and_places_by_dictionary_type():
    c = tags.check(
        dictionary(),
        ["long hair", "lnog hair", "zzqx", "old tag", "some artist", "Hatsune Miku"],
    )
    assert c.by_type == {0: ["long hair", "long hair"], 4: ["hatsune miku"]}
    assert c.fixed == [("lnog hair", "long hair")]
    assert c.dropped == [("zzqx", "unknown"), ("old tag", "deprecated"), ("some artist", "artist")]


def test_fixer_prefers_the_most_used_near_match_repairs_apply_after_it_and_rare_tags_are_flagged():
    d = tags.Dictionary(
        {"hand_on_railing": 0, "hands_on_railing": 0, "hand_on_railings": 6, "on_rooftop": 0, "sitting": 0,
         "rooftop_x": 6, "saber": 6, "saber_(fate)": 4, "clouds": 6, "cloud": 0},
        {"hand_on_railing": 900_000, "hands_on_railing": 60, "hand_on_railings": 9_000_000, "on_rooftop": 5000,
         "sitting": 99})
    # Both are plurals away; hand_on_railing has the posts. A heavily used deprecated alias is never a fix
    c = tags.check(d, ["hands on railings", "sitting on rooftop edge", "zzqx", "sitting", "clouds", "saber"],
                   repairs={"sitting_on_rooftop_edge": "on_rooftop", "zzqx": "not_in_dictionary"})
    assert c.fixed == [("hands on railings", "hand on railing"), ("clouds", "cloud")]  # a deprecated spelling's live form
    assert c.repaired == [("sitting on rooftop edge", "on rooftop")]
    # a repair naming no dictionary tag is ignored
    assert c.dropped == [("zzqx", "unknown"), ("saber", "deprecated")]
    assert c.rare == [("sitting", 99)]
    # Offers: unknown or deprecated after the fixer, once, by word overlap from any first letter;
    # deprecated names are never offered
    assert tags.offers(d, ["hands on railings", "Sitting On Rooftop Edge", "sitting on rooftop edge", "zzqx", "saber"]) == {
        "sitting_on_rooftop_edge": ["on_rooftop", "sitting", "hand_on_railing", "hands_on_railing"],
        "saber": ["saber_(fate)"]}
    assert tags.check(d, ["saber"], {"saber": "saber_(fate)"}).by_type == {4: ["saber (fate)"]}
    # A fix keeps every word, however used the near name with other words is, and a plural beats
    # another inflection with more posts
    w = tags.Dictionary({"pants": 0, "plant": 0, "wrinkled_feet": 0, "doggystyle": 0, "sandwich": 0, "sandwiched": 0},
                        {"pants": 900_000, "plant": 90_000, "wrinkled_feet": 500, "doggystyle": 9000,
                         "sandwich": 6972, "sandwiched": 13068})
    assert tags.check(w, ["plants", "wrinkled sheets", "doggy style", "sandwiches"]).fixed == [
        ("plants", "plant"), ("doggy style", "doggystyle"), ("sandwiches", "sandwich")]
    assert tags.closeness("tiled_wall", "tile_wall") == 1 and tags.closeness("lnog_hair", "long_hair") == 0
    # Every match over the cutoff is ranked, not difflib's top five: seven equally close spellings
    names = {f"{h}_on_{r}_with_{f}" for h in ("hand", "hands") for r in ("railing", "railings")
             for f in ("flower", "flowers")} - {"hands_on_railings_with_flowers"}
    many = tags.Dictionary(dict.fromkeys(names, 0),
                           {n: 1_000_000 if n == "hand_on_railing_with_flower" else 100 for n in names})
    assert tags.check(many, ["hands on railings with flowers"]).fixed == [
        ("hands on railings with flowers", "hand on railing with flower")]
    # A face has no word to keep: a near miss of one is dropped, never fixed, and never raises
    # Candidates tied on overlap, words and posts come in name order, not in the process's set order
    tied = tags.Dictionary({"snowy_owl": 0, "mountain_lion": 0, "mountain": 0}, {"snowy_owl": 5, "mountain_lion": 5})
    assert tied.candidates("snowy_mountain") == ["mountain", "mountain_lion", "snowy_owl"]
    faces = tags.Dictionary({"^_^": 0})
    assert tags.check(faces, ["^__^"]).dropped == [("^__^", "unknown")] and tags.offers(faces, ["^__^"]) == {}
    assert tags.closeness("spiky_hair", "spiked_hair") == 1 and tags.closeness("cherries", "cherry") == 0
    for a, b in [("man", "mane"), ("sitting_on_root", "sitting_on_roof"), ("seashore", "seahorse"),
                 ("moody", "moodyz"), ("tree_shadow", "tree_shade"), ("hair_blowing", "hair_ornament")]:
        assert tags.closeness(a, b) is None, (a, b)
    # The model card's composition words stay, though no dictionary has them, and are never offered
    assert tags.check(d, ["Dynamic Angle", "cinematic composition"]).by_type == {
        0: ["dynamic angle", "cinematic composition"]}
    assert tags.offers(d, ["dynamic angle"]) == {}


def subject(count, character=None, series=None, appearance=(), clothing=(), expression_pose=()) -> Subject:
    return Subject(count=count, character=character, series=series, appearance=list(appearance),
                   clothing=list(clothing), expression_pose=list(expression_pose))


def test_assemble_writes_the_slots_in_a_fixed_order_per_subject():
    v = Variant(
        rating="safe", kind="description",
        subjects=[subject("1girl", "hatsune miku", "vocaloid", ["twintails", "aqua hair"], ["school uniform"], ["smile"]),
                  subject("1boy", None, None, ["black hair", "blue eyes"], ["suit"], ["standing"])],
        composition=["from above"], setting=["city"], lighting=["night"], caption=" They meet. ")
    prompt, c = tags.assemble(dictionary(), "masterpiece, score_7,", v.rating, anima_base.blocks(dictionary(), v, []),
                              v.caption)
    assert prompt == ("masterpiece, score_7, safe, 1girl, 1boy, hatsune miku, vocaloid, twintails, aqua hair, "
                      "school uniform, smile, black hair, blue eyes, suit, standing, from above, city, night. They meet.")
    assert c.dropped == []
    # Each subject's tags sit in one run of the prompt, from its first tag to the next block's
    written = prompt.split(". ")[0].split(", ")
    girl = written[written.index("hatsune miku"):written.index("black hair")]
    boy = written[written.index("black hair"):written.index("from above")]
    assert set(girl) == {t for slot in v.subjects[0].slots() for t in slot}
    assert set(boy) == {t for slot in v.subjects[1].slots() for t in slot}


def test_assemble_edges():
    d = dictionary()
    # A rating the user locked wins over the LLM's; no locked tags and no caption.
    assert tags.assemble(d, "explicit", "safe", [["no humans"]], "")[0] == "explicit, no humans"
    assert tags.assemble(d, "", "sensitive", [["2girls"]], "")[0] == "sensitive, 2girls"
    # Count tags summed per kind; no humans goes once a person is counted
    assert tags.counts(["1girl", "1boy", "1girl", "no humans"]) == ["2girls", "1boy"]
    assert tags.counts(["1girl"] * 7) == ["6+girls"] and tags.counts(["no humans", "no humans"]) == ["no humans"]


def test_locked_and_sheet_tags_are_never_written_twice():
    # Split with the dictionary's types, as the pipeline splits it
    who, wear = sheet_tags("hatsune miku, vocaloid, aqua hair, school uniform", lambda t: DICT.get(tags.normalise(t)))
    assert (who, wear) == (["hatsune miku", "vocaloid", "aqua hair"], ["school uniform"])
    v = Variant(rating="safe", kind="description",
                subjects=[subject("1girl", "hatsune miku", "vocaloid", ["aqua hair", "smile"], ["school uniform"], ["smile"])],
                composition=["smile"], setting=["outdoors"], lighting=[], caption="")
    prompt, _ = tags.assemble(dictionary(), "smile", "safe", anima_base.blocks(dictionary(), v, [(who, wear)]), "",
                              own=who + wear)
    assert prompt == "smile, safe, 1girl, hatsune miku, vocaloid, aqua hair, school uniform, outdoors"


# --- request


def req(**kw) -> T2IAnimaRequest:
    return T2IAnimaRequest.model_validate(kw, context=CTX)


def test_request_prompt_rules():
    idea = {"idea": "a girl in the rain"}
    assert req(expand=idea).prompt == ""
    assert req(prompt="  ", expand=idea).expand.provider == "gemini"
    for bad in ({}, {"prompt": ""}, {"prompt": "  "}):
        with pytest.raises(ValidationError, match="prompt"):
            req(**bad)
    with pytest.raises(ValidationError, match="gemini model"):
        req(expand={**idea, "model": "gemini-2.5-pro"})
    for m in GEMINI_MODELS:
        assert req(expand={**idea, "model": m}).expand.model == m
    for m in LOCAL_MODELS:
        assert req(expand={**idea, "provider": "local", "model": m}).expand.model == m
    with pytest.raises(ValidationError, match="local model"):
        req(expand={**idea, "provider": "local", "model": "qwen2.5:7b-instruct-q5_K_M"})
    assert req(expand={**idea, "provider": "deepseek", "model": "deepseek-flash"}).expand.model == "deepseek-flash"
    with pytest.raises(ValidationError, match="deepseek model"):
        req(expand={**idea, "provider": "deepseek", "model": "gemini-3.5-flash-lite"})
    with pytest.raises(ValidationError):
        req(expand={"idea": "   "})


# --- pipeline, with a fake expander and a fake model


class FakePipe:
    def __init__(self):
        self.guider = SimpleNamespace(guidance_scale=None)
        self.studio_lora = SimpleNamespace(applied=())
        self.prompts = []

    def __call__(self, prompt, **kw):
        self.prompts.append(prompt)
        return [Image.new("RGB", (16, 16))]


class FakeEngine:
    loaded = None

    def __init__(self, log):
        self.log, self.pipe = log, FakePipe()

    def get(self, name):
        self.log.append("get")
        return self.pipe

    def offload(self):
        self.log.append("offload")


class FakeExpander:
    def __init__(self, log):
        self.log, self.seen = log, []

    def default_model(self, provider):
        return f"{provider}-default"

    def translate(self, idea):
        self.log.append("translate")
        return "a girl in the rain"

    def expand(self, locked, idea, n, provider, model, sheets=()):
        self.log.append("expand")
        self.seen.append(idea)
        self.sheets = sheets
        return [variant("1girl", ["smile", "outdoors", "^_^"][i % 3], "lnog hair", caption=f"Variant {i}.")
                for i in range(n)]


def run(tmp_path, request):
    log = []
    expander = FakeExpander(log)
    p = T2IAnima(expander, write_csv(tmp_path / "tags.csv"))
    engine = FakeEngine(log)
    outs = p.run(req(**request), RunContext(engine=engine, progress=lambda _: None))
    return outs, log, expander


def test_batch_gets_one_variant_per_image_and_params_reproduce(tmp_path):
    outs, _, _ = run(tmp_path, {"prompt": "score_7", "batch": 3, "expand": {"idea": "rain"}})
    prompts = [o.params["prompt"] for o in outs]
    assert len(set(prompts)) == 3 and all(p.startswith("score_7, safe, 1girl, ") for p in prompts)
    assert [o.params["origin"]["variant"] for o in outs] == [0, 1, 2]
    assert all(o.params["expand"] is None for o in outs)
    o = outs[0].params["origin"]
    assert (o["locked"], o["provider"], o["model"], o["idea_en"]) == (
        "score_7", "gemini", "gemini-default", None,
    )
    assert o["fixed"] == [("lnog hair", "long hair")]
    assert o["requested"] == ["1girl", "smile", "long_hair"]  # as kept, normalised: the tagger's spelling

    again, log2, expander = run(tmp_path, outs[1].params)
    assert again[0].params["prompt"] == prompts[1]
    assert again[0].params["origin"] == outs[1].params["origin"]
    assert "expand" not in log2 and expander.seen == []


class RepairExpander(FakeExpander):
    def __init__(self, log, fail=False):
        super().__init__(log)
        self.fail, self.offers = fail, []

    def expand(self, locked, idea, n, provider, model, sheets=()):
        self.log.append("expand")
        return [variant("1girl", "flowing long hair", "zzqx", caption="Hi.")] * n

    def repair(self, idea, offers, provider, model):
        self.log.append("repair")
        self.offers.append((idea, offers))
        if self.fail:
            raise ExpandError("deepseek request failed with HTTP 503")
        return {"flowing_long_hair": "long_hair"}, None


@pytest.mark.parametrize("fail", [False, True])
def test_unknown_tags_get_one_repair_call_per_job_and_a_failed_one_only_drops_them(tmp_path, fail):
    log = []
    expander = RepairExpander(log, fail)
    p = T2IAnima(expander, write_csv(tmp_path / "tags.csv"))
    outs = p.run(req(batch=2, expand={"idea": "비 오는 날", "provider": "local"}),
                 RunContext(engine=FakeEngine(log), progress=lambda _: None))
    assert log == ["translate", "offload", "expand", "repair", "get"]  # still before Anima comes back
    # The English idea, and each unknown tag once with what the dictionary offers for it
    assert expander.offers == [("a girl in the rain", {"flowing_long_hair": ["long_hair", "aqua_hair", "black_hair"]})]
    o = outs[1].params["origin"]
    if fail:
        assert o["repaired"] == [] and ("flowing long hair", "unknown") in o["dropped"]
        assert outs[1].params["prompt"] == "safe, 1girl. Hi."
    else:
        assert o["repaired"] == [("flowing long hair", "long hair")]
        assert o["dropped"] == [("zzqx", "unknown")]
        assert outs[1].params["prompt"] == "safe, 1girl, long hair. Hi."


@pytest.mark.parametrize(
    "request_, want",
    [
        ({"prompt": "x"}, ["get"]),
        ({"expand": {"idea": "rain"}}, ["expand", "get"]),  # gemini leaves Anima on the GPU
        ({"expand": {"idea": "rain", "provider": "local"}}, ["offload", "expand", "get"]),
    ],
)
def test_expansion_runs_before_anima_is_fetched(tmp_path, request_, want):
    assert run(tmp_path, request_)[1] == want


def test_offload_moves_the_model_out_and_get_brings_it_back():
    moves = []
    model = SimpleNamespace(to=moves.append)
    loads = []
    reg = ModelRegistry({"m": lambda: loads.append(1) or model})
    reg.offload()  # nothing resident: a no-op
    assert reg.get("m") is model and moves == []
    reg.offload()
    reg.offload()  # already off the GPU
    assert moves == ["cpu"] and reg.loaded == "m"
    assert reg.get("m") is model and moves == ["cpu", "cuda"]
    assert reg.get("m") is model and moves == ["cpu", "cuda"]  # resident: nothing moves
    assert loads == [1]  # never loaded twice


@pytest.mark.parametrize("provider", ["gemini", "deepseek", "local"])
def test_a_korean_idea_is_translated_first_for_every_provider(tmp_path, provider):
    outs, log, ex = run(tmp_path, {"expand": {"idea": "비 오는 날의 소녀", "provider": provider}})
    assert log[0] == "translate" and "expand" in log
    assert ex.seen == ["a girl in the rain"]  # what the expander read
    o = outs[0].params["origin"]
    assert (o["idea"], o["idea_en"], o["kind"]) == ("비 오는 날의 소녀", "a girl in the rain", "description")

    outs, log, ex = run(tmp_path, {"expand": {"idea": "a girl", "provider": provider}})
    assert "translate" not in log and outs[0].params["origin"]["idea_en"] is None and ex.seen == ["a girl"]


class BlockedTranslator(FakeExpander):
    def translate(self, idea):
        self.log.append("translate")
        raise ExpandError("gemini blocked the translation (None)")


@pytest.mark.parametrize("provider", ["gemini", "deepseek", "local"])
def test_a_failed_translation_leaves_a_hosted_expander_the_korean_and_fails_a_local_job(tmp_path, provider):
    log = []
    ex = BlockedTranslator(log)
    p = T2IAnima(ex, write_csv(tmp_path / "tags.csv"))
    r = req(expand={"idea": "비 오는 날의 소녀", "provider": provider})
    if provider == "local":
        with pytest.raises(ExpandError, match="blocked the translation"):
            p.run(r, RunContext(engine=FakeEngine(log), progress=lambda _: None))
        assert "expand" not in log
        return
    [out] = p.run(r, RunContext(engine=FakeEngine(log), progress=lambda _: None))
    assert ex.seen == ["비 오는 날의 소녀"] and out.params["origin"]["idea_en"] is None


class KindExpander(FakeExpander):
    def expand(self, locked, idea, n, provider, model, sheets=()):
        long = "She wears a random outfit, a maid dress this time; she smiles. The city glows. It is late. Rain falls."
        return [variant("1girl", kind="instruction", caption=long), variant("1girl", kind="description", caption=long)]


def test_an_instruction_keeps_one_clause_and_a_description_up_to_three_sentences(tmp_path):
    p = T2IAnima(KindExpander([]), write_csv(tmp_path / "tags.csv"))
    outs = p.run(req(batch=2, expand={"idea": "random outfit"}), RunContext(engine=FakeEngine([]), progress=lambda _: None))
    instruction, description = (o.params for o in outs)
    assert instruction["origin"]["kind"] == "instruction" and description["origin"]["kind"] == "description"
    assert instruction["prompt"] == "safe, 1girl. She wears a random outfit."
    assert description["prompt"] == ("safe, 1girl. She wears a random outfit, a maid dress this time; she smiles. "
                                     "The city glows. It is late.")


class OutfitExpander(FakeExpander):
    """Answers a random-outfit idea as the instructions ask: the sheet's subject in new clothes,
    its identity left to code."""

    def expand(self, locked, idea, n, provider, model, sheets=()):
        super().expand(locked, idea, n, provider, model, sheets)
        return [Variant(rating="safe", kind="instruction",
                        subjects=[subject("1girl", "hatsune miku", None, [], ["maid"], ["waving"])],
                        composition=[], setting=["city"], lighting=[], caption="A random outfit.")]


def test_a_sheet_is_context_its_identity_stays_and_an_instruction_replaces_its_outfit(tmp_path):
    miku = CastMember(id=1, name="Miku", tags="hatsune miku, vocaloid, twintails, aqua hair, aqua eyes, school uniform, necktie")
    log = []
    ex = OutfitExpander(log)
    p = T2IAnima(ex, write_csv(tmp_path / "tags.csv"))
    [out] = p.run(req(expand={"idea": "랜덤 의상으로 그려줘"}, cast=[miku]),
                  RunContext(engine=FakeEngine(log), progress=lambda _: None))
    # The expander got the sheet, split into what stays and what an idea may replace
    assert ex.sheets == [("Miku", ["hatsune miku", "vocaloid", "twintails", "aqua hair", "aqua eyes"],
                          ["school uniform", "necktie"])]
    general = out.params["prompt"].split(". ")[0].split(", ")
    assert not {"school uniform", "necktie"} & set(general)
    assert {"hatsune miku", "vocaloid", "twintails", "aqua hair", "aqua eyes"} <= set(general)
    assert general == ["safe", "1girl", "hatsune miku", "vocaloid", "twintails", "aqua hair", "aqua eyes", "maid",
                       "waving", "city"]


class BeachExpander(FakeExpander):
    """Answers 'open eyes, crossed arms, a smile, a bikini, sitting, indoors' for a sheet whose expression,
    pose, clothing and setting differ."""

    def expand(self, locked, idea, n, provider, model, sheets=()):
        super().expand(locked, idea, n, provider, model, sheets)
        pose = ["open eyes", "crossed arms", "smile", "sitting"]
        return [Variant(rating="safe", kind="instruction", subjects=[subject("1girl", None, None, [], ["bikini"], pose)],
                        composition=[], setting=["indoors"], lighting=[], caption="")]


def test_a_sheets_clothing_pose_and_setting_are_replaceable_and_an_unknown_name_is_identity(tmp_path):
    wear = ["closed eyes", "hand in own hair", "clenched teeth", "licking lips", "suit", "standing", "outdoors"]
    oc = CastMember(id=2, name="Aoi", tags="aoi \\(oc\\), black hair, blue eyes, " + ", ".join(wear))
    ex = BeachExpander([])
    p = T2IAnima(ex, write_csv(tmp_path / "tags.csv"))
    [out] = p.run(req(expand={"idea": "eyes open, arms crossed, smiling, in a bikini, sitting, indoors"}, cast=[oc]),
                  RunContext(engine=FakeEngine([]), progress=lambda _: None))
    # The name no dictionary knows and the lasting traits stay; the expressions and pose (body words
    # though they hold), suit, standing and outdoors may be replaced
    assert ex.sheets == [("Aoi", ["aoi \\(oc\\)", "black hair", "blue eyes"], wear)]
    assert out.params["prompt"] == ("safe, 1girl, aoi \\(oc\\), black hair, blue eyes, bikini, open eyes, crossed arms, "
                                    "smile, sitting, indoors")


def test_missing_dictionary_fails_before_any_llm_call(tmp_path):
    log = []
    p = T2IAnima(FakeExpander(log), tmp_path / "missing.csv")
    with pytest.raises(RuntimeError, match="fetch_gelbooru_tags"):
        p.run(req(expand={"idea": "rain"}), RunContext(engine=FakeEngine(log), progress=print))
    assert log == []


# --- LLM adapter against fake servers


class FakeServer:
    """Answers every request with `reply(path, body) -> (status, json)` and records (path, body)."""

    def __init__(self, reply):
        self.calls = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def _answer(self):
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n)) if n else None
                outer.calls.append((self.path, body))
                status, data = reply(self.path, body)
                raw = json.dumps(data).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            do_GET = do_POST = _answer

            def log_message(self, *a):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.httpd.server_port}"

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


@pytest.fixture
def server():
    made = []

    def make(reply):
        made.append(FakeServer(reply))
        return made[-1]

    yield make
    for s in made:
        s.close()


def closed_port_url() -> str:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return f"http://127.0.0.1:{port}"


def variants_json(n: int) -> str:
    v = variant("1girl", caption="Hi.").model_dump()
    return json.dumps({"variants": [v] * n})


def completion(content, finish="stop"):
    return {
        "id": "x", "object": "chat.completion", "created": 0, "model": "m",
        "choices": [{"index": 0, "finish_reason": finish,
                     "message": {"role": "assistant", "content": content}}],
        "usage": {"prompt_tokens": 3, "completion_tokens": 5, "total_tokens": 8},
    }


def test_local_request_body(tmp_path, server):
    ollama = server(lambda path, body: (200, {"message": {"content": variants_json(2)},
                                              "prompt_eval_count": 1, "eval_count": 2}))
    ex = Expander(Settings(tmp_path, local_llm_url=ollama.url))
    assert len(ex.expand("score_7", "rain", 2, "local", "qwen:tag")) == 2
    [(path, body)] = ollama.calls  # the GPU handoff is ModelRegistry's, via free_gpu
    assert path == "/api/chat"
    assert body["model"] == "qwen:tag" and body["stream"] is False
    assert body["format"]["properties"].keys() == {"variants"}
    assert (body["think"], body["keep_alive"]) == (False, 0)
    assert "options" not in body  # the local model runs on the GPU, never pinned to the CPU


def test_local_errors_name_the_fix(tmp_path, server):
    missing = server(lambda path, body: (404, {"error": "model not found"}))
    ex = Expander(Settings(tmp_path, local_llm_url=missing.url))
    with pytest.raises(ExpandError, match="ollama pull qwen:tag"):
        ex.expand("", "rain", 1, "local", "qwen:tag")
    down = closed_port_url()
    with pytest.raises(ExpandError, match=re.escape(down) + ".*is Ollama running"):
        Expander(Settings(tmp_path, local_llm_url=down)).expand("", "rain", 1, "local", "m")


@pytest.fixture
def key(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "sk-test-secret-123")
    return "sk-test-secret-123"


def test_gemini_variants_and_retry(tmp_path, server, key):
    answers = iter([variants_json(3), variants_json(2)])
    gemini = server(lambda path, body: (200, completion(next(answers))))
    ex = Expander(Settings(tmp_path), gemini_url=gemini.url + "/")
    assert len(ex.expand("", "rain", 2, "gemini", "gemini-3.1-flash-lite")) == 2
    assert len(gemini.calls) == 2  # the wrong count was retried once
    path, body = gemini.calls[0]
    assert path == "/chat/completions" and body["model"] == "gemini-3.1-flash-lite"
    assert body["reasoning_effort"] == "low"
    assert "safety_settings" not in json.dumps(body)  # the real endpoint answers 400 to it

    bad = server(lambda path, body: (200, completion("{not json")))
    ex = Expander(Settings(tmp_path), gemini_url=bad.url + "/")
    with pytest.raises(ExpandError, match="gemini model m did not return 1 valid"):
        ex.expand("", "rain", 1, "gemini", "m")
    assert len(bad.calls) == 2
    # The answer failed the schema, but its billed tokens were read before the parse
    assert (ex.last_usage["tokens_in"], ex.last_usage["tokens_out"]) == (3, 5)

    # A silent block can come as a choice with no message at all, which the SDK's parser trips on
    silent = server(lambda path, body: (200, {**completion(None, None), "choices": [
        {"index": 0, "finish_reason": None, "message": None}]}))
    ex = Expander(Settings(tmp_path), gemini_url=silent.url + "/")
    with pytest.raises(ExpandError, match="did not return 1 valid.*another provider"):
        ex.expand("", "rain", 1, "gemini", "m")


def test_gemini_block_and_errors_never_carry_the_key(tmp_path, server, key, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    blocked = server(lambda path, body: (200, completion(None, "content_filter")))
    ex = Expander(Settings(tmp_path), gemini_url=blocked.url + "/")
    with pytest.raises(ExpandError, match="gemini blocked.*local") as e1:
        ex.expand("", "rain", 1, "gemini", "m")
    with pytest.raises(ExpandError, match="English") as e2:
        ex.translate("비")
    assert (ex.last_usage["tokens_in"], ex.last_usage["tokens_out"]) == (3, 5)  # the blocked call was billed and logged
    # A silent block, a choice with no message, is a block too, not a crash
    silent = server(lambda path, body: (200, {**completion(None, None), "choices": [
        {"index": 0, "finish_reason": None, "message": None}]}))
    with pytest.raises(ExpandError, match="gemini blocked the translation"):
        Expander(Settings(tmp_path), gemini_url=silent.url + "/").translate("비")

    echo =server(lambda path, body: (400, {"error": {"message": f"bad key {key}", "code": 400}}))
    ex = Expander(Settings(tmp_path), gemini_url=echo.url + "/")
    with pytest.raises(ExpandError, match="HTTP 400") as e3:
        ex.expand("", "rain", 1, "gemini", "m")

    for e in (e1, e2, e3):
        assert key not in str(e.value) and key not in repr(e.value)
    assert all(key not in r.getMessage() for r in caplog.records)

    monkeypatch.delenv("GEMINI_API_KEY")
    with pytest.raises(ExpandError, match="GEMINI_API_KEY"):
        Expander(Settings(tmp_path)).expand("", "rain", 1, "gemini", "m")
    with pytest.raises(ExpandError, match="GEMINI_API_KEY.*Korean"):
        Expander(Settings(tmp_path)).translate("비 오는 날")


def test_translate(tmp_path, server, key):
    gemini = server(lambda path, body: (200, completion(" a girl in the rain \n")))
    ex = Expander(Settings(tmp_path, gemini_model="gemini-3.5-flash-lite"), gemini.url + "/")
    assert ex.translate("비 오는 날의 소녀") == "a girl in the rain"
    [(_, body)] = gemini.calls
    assert body["model"] == "gemini-3.5-flash-lite"
    assert body["messages"][1]["content"] == "비 오는 날의 소녀"


@pytest.fixture
def ds_key(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-ds-secret-456")
    return "sk-ds-secret-456"


def test_deepseek_json_mode_retry_and_one_client(tmp_path, server, ds_key):
    # A cut answer, then an empty one (DeepSeek documents both in JSON mode), then the right count.
    answers = iter(['{"variants": [', "", variants_json(2), variants_json(1)])
    ds = server(lambda path, body: (200, completion(next(answers))))
    ex = Expander(Settings(tmp_path), deepseek_url=ds.url)
    with pytest.raises(ExpandError, match="deepseek model deepseek-flash did not return 2 valid.*another provider"):
        ex.expand("", "비 오는 날", 2, "deepseek", "deepseek-flash")
    client = ex._clients["deepseek"]
    assert len(ex.expand("", "비 오는 날", 2, "deepseek", "deepseek-flash")) == 2
    assert ex._clients["deepseek"] is client  # made once, kept for the process
    assert client.timeout == 300  # a long panel script outlasts Gemini's 60 s
    path, body = ds.calls[0]
    assert path == "/chat/completions" and body["model"] == "deepseek-flash"
    assert body["response_format"] == {"type": "json_object"}  # json_schema is refused with HTTP 400
    assert body["max_tokens"] == DEEPSEEK_OUTPUT and body["thinking"] == {"type": "disabled"}
    system, rule, user = body["messages"]
    assert system["role"] == rule["role"] == "system" and '"variants"' in rule["content"] and "JSON" in rule["content"]
    assert "비 오는 날" in user["content"]  # the adapter sends the idea it is given; the pipeline translates before it
    assert ex.default_model("deepseek") == DEEPSEEK_MODELS[0]


def test_repair_keeps_only_picks_among_the_offered_candidates(tmp_path, server, ds_key):
    picks = {"picks": [{"tag": "Flowing Long Hair", "pick": "long hair"}, {"tag": "neon city", "pick": "neon_genesis"},
                       {"tag": "zz", "pick": None}]}
    answers = iter([json.dumps(picks), "{not json"])
    ds = server(lambda path, body: (200, completion(next(answers))))
    ex = Expander(Settings(tmp_path), deepseek_url=ds.url)
    offers = {"flowing_long_hair": ["long_hair", "hair"], "neon_city": ["city", "neon"], "zz": ["z"]}
    got, usage = ex.repair("rain", offers, "deepseek", "deepseek-flash")
    assert got == {"flowing_long_hair": "long_hair"} and usage["tokens_out"] == 5
    user = ds.calls[0][1]["messages"][-1]["content"]
    assert "Idea: rain" in user and "- flowing long hair: long hair, hair" in user  # one call, shown with spaces
    # An invalid answer repairs nothing, and its billed usage still comes back
    got, usage = ex.repair("rain", offers, "deepseek", "deepseek-flash")
    assert got == {} and (usage["tokens_in"], usage["tokens_out"]) == (3, 5)


def test_deepseek_errors_name_the_fix_and_never_carry_the_key(tmp_path, server, ds_key, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    errs = []
    for status, data, want in [
        (200, completion(None, "content_filter"), "deepseek blocked the idea.*another provider"),
        (200, completion("{", "insufficient_system_resource"), "lack of capacity"),
        (401, {"error": {"message": f"bad key {ds_key}"}}, "HTTP 401.*check DEEPSEEK_API_KEY in Settings"),
        (402, {"error": {"message": "Insufficient Balance"}}, "HTTP 402.*no balance"),
    ]:
        s = server(lambda path, body, st=status, d=data: (st, d))
        with pytest.raises(ExpandError, match=want) as e:
            Expander(Settings(tmp_path), deepseek_url=s.url).video_prompt("wan", None, None, "run", "deepseek", "deepseek-flash")
        errs.append(e)
    with pytest.raises(ExpandError, match="cannot reach DeepSeek"):
        Expander(Settings(tmp_path), deepseek_url=closed_port_url()).expand("", "rain", 1, "deepseek", "deepseek-flash")
    for e in errs:
        assert ds_key not in str(e.value) and ds_key not in repr(e.value)
    assert all(ds_key not in r.getMessage() for r in caplog.records)
    monkeypatch.delenv("DEEPSEEK_API_KEY")
    with pytest.raises(ExpandError, match="DEEPSEEK_API_KEY is not set; set it in Settings"):
        Expander(Settings(tmp_path)).expand("", "rain", 1, "deepseek", "deepseek-flash")
    with pytest.raises(ExpandError, match="DEEPSEEK_API_KEY.*a Korean idea needs DeepSeek"):
        Expander(Settings(tmp_path, translate_provider="deepseek")).translate("비")


def test_translate_with_deepseek_when_set(tmp_path, server, ds_key):
    ds = server(lambda path, body: (200, completion("she says, [[Q1]] in the rain")))
    ex = Expander(Settings(tmp_path, translate_provider="deepseek"), deepseek_url=ds.url)
    assert ex.translate('비 속에서 "안녕" 이라고 말한다') == 'she says, "안녕" in the rain'
    [(_, body)] = ds.calls
    assert body["model"] == "deepseek-flash" and body["thinking"] == {"type": "disabled"}
    assert "response_format" not in body


@pytest.mark.parametrize("provider", ["deepseek", "gemini"])
@pytest.mark.parametrize("finish", ["insufficient_system_resource", "length"])
def test_translation_cut_short_fails_instead_of_dropping_part_of_the_idea(tmp_path, server, key, ds_key, provider, finish):
    s = server(lambda path, body: (200, completion("a girl", finish)))
    ex = Expander(Settings(tmp_path, translate_provider=provider), gemini_url=s.url + "/", deepseek_url=s.url)
    with pytest.raises(ExpandError, match=f"{provider} stopped the translation before it finished \\({finish}\\).*English"):
        ex.translate("비 오는 날 우산을 든 소녀")


# --- .env


def test_dotenv(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    root.mkdir()
    monkeypatch.setenv("STUDIO_DATA_DIR", str(tmp_path / "data"))
    for var in ("STUDIO_LOCAL_MODEL", "STUDIO_GEMINI_MODEL", "STUDIO_TEST_QUOTED"):
        monkeypatch.setenv(var, "")  # recorded, so what load() sets is undone after the test
        monkeypatch.delenv(var)
    assert settings_mod.load().local_model == Settings.local_model  # no file: still works

    (root / ".env").write_text(
        "# a comment\nSTUDIO_LOCAL_MODEL=from-file\nSTUDIO_GEMINI_MODEL=file-loses\n"
        'STUDIO_TEST_QUOTED="two words"\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("STUDIO_GEMINI_MODEL", "real-env-wins")
    s = settings_mod.load()
    assert (s.local_model, s.gemini_model) == ("from-file", "real-env-wins")
    import os

    assert os.environ["STUDIO_TEST_QUOTED"] == "two words"


def literal_environment_reads(source):
    return set(re.findall(r"os\.(?:environ(?:\.get)?\s*[\[(]|getenv\s*\()\s*[\"'](\w+)[\"']\s*[\]),]", source))


@pytest.mark.parametrize("source,expected", [
    ('os.environ["APPLICATION_OPTION"]', {"APPLICATION_OPTION"}),
    ("os.environ ['APPLICATION_OPTION']", {"APPLICATION_OPTION"}),
    ('os.environ.get("APPLICATION_OPTION")', {"APPLICATION_OPTION"}),
    ("os.environ.get ('APPLICATION_OPTION', 'fallback')", {"APPLICATION_OPTION"}),
    ('os.getenv("APPLICATION_OPTION")', {"APPLICATION_OPTION"}),
    ("os.getenv ('APPLICATION_OPTION', 'fallback')", {"APPLICATION_OPTION"}),
    ('os.environ["APPLICATION_OPTION"] + suffix', {"APPLICATION_OPTION"}),
    ('os.environ["APPLICATION_" + suffix]', set()),
    ('os.environ.get("APPLICATION_" + suffix, "fallback")', set()),
    ('os.getenv("APPLICATION_" + suffix)', set()),
    ("os.environ[name]", set()),
    ("os.getenv(name)", set()),
])
def test_environment_inventory_matches_complete_literal_keys_only(source, expected):
    assert literal_environment_reads(source) == expected


def test_env_example_lists_every_variable_the_code_reads():
    example = (REPO / ".env.example").read_text(encoding="utf-8")
    listed = set(re.findall(r"^(?:# )?(\w+)=$", example, re.MULTILINE))
    editable = set(re.findall(r"^(\w+)=", example, re.MULTILINE))
    host = {"WIKI_VERIFICATION_" + name for name in ("HEAD", "ENVIRONMENT", "SCOPE", "BROWSER", "ARTIFACTS")}
    host.update({"STUDIO_WORLD_COHORT", "STUDIO_WORLD_SCENES", "STUDIO_H3_PIN_ARENA"})
    read = set()
    for folder in ("backend/studio", "tools"):
        for f in (REPO / folder).rglob("*.py"):
            read |= literal_environment_reads(f.read_text("utf-8"))
    read.discard("STUDIO_ENV_FILE")  # names the file itself: the real environment only
    assert read and read <= listed, read - listed
    assert editable == set(settings_mod.KNOWN)  # the settings screen shows only installation settings
    assert listed == editable | host and host.isdisjoint(editable)


# --- API


def test_llm_status_without_key_or_ollama(tmp_path, monkeypatch, fake):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    settings = Settings(tmp_path / "data", local_llm_url=closed_port_url())
    app = create_app(settings, registry(fake), FakeEngine([]), Expander(settings))
    with TestClient(app, base_url="http://127.0.0.1") as c:
        body = c.get("/llm").json()
        assert not body["gemini"]["ready"] and "GEMINI_API_KEY" in body["gemini"]["reason"]
        assert not body["deepseek"]["ready"] and "DEEPSEEK_API_KEY" in body["deepseek"]["reason"]
        assert not body["local"]["ready"] and "not reachable" in body["local"]["reason"]
        monkeypatch.setenv("GEMINI_API_KEY", "sk-test-secret-123")
        monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-ds-secret-456")
        r = c.get("/llm")
        assert r.json()["gemini"]["ready"] and r.json()["deepseek"]["ready"]
        assert "sk-test-secret-123" not in r.text and "sk-ds-secret-456" not in r.text


def test_default_local_model_resolves_to_an_installed_one(tmp_path, server):
    # Review round 1: the configured default is not installed but another allowed model is.
    ollama = server(lambda path, body: (200, {"models": [{"name": LOCAL_MODELS[1]}]}))
    ex = Expander(Settings(tmp_path, local_model=LOCAL_MODELS[0], local_llm_url=ollama.url))
    assert ex.default_model("local") == LOCAL_MODELS[1]
    status = ex.status()["local"]
    assert status["ready"] and status["default_model"] == LOCAL_MODELS[1]

    installed = server(lambda path, body: (200, {"models": [{"name": m} for m in LOCAL_MODELS]}))
    ex = Expander(Settings(tmp_path, local_model=LOCAL_MODELS[2], local_llm_url=installed.url))
    assert ex.default_model("local") == LOCAL_MODELS[2]  # installed: the configured one wins


def test_free_gpu_unloads_our_models_and_confirms(tmp_path, server):
    # Review rounds 1–2: Anima goes back only once Ollama confirms our models are gone.
    ps = [(500, {}), (200, {"models": [{"name": LOCAL_MODELS[0]}, {"name": "someone:else"}]}),
          (200, {"models": [{"name": "someone:else"}]})]

    def reply(path, body):
        if path == "/api/ps":
            return ps.pop(0) if ps else (200, {"models": []})
        return 200, {}  # /api/generate: the unload request

    ollama = server(reply)
    Expander(Settings(tmp_path, local_llm_url=ollama.url)).free_gpu()
    assert [p for p, _ in ollama.calls] == ["/api/ps", "/api/ps", "/api/generate", "/api/ps"]
    unload = ollama.calls[2][1]
    assert unload == {"model": LOCAL_MODELS[0], "keep_alive": 0}  # ours only; others left alone


def test_free_gpu_refuses_while_another_ollama_model_holds_vram(tmp_path, server):
    # Review round 3 (user's choice): someone else's model is never unloaded, but the move is
    # refused while it holds VRAM. One loaded on the CPU only does not count.
    ps = {"models": [{"name": "someone:else", "size_vram": 5_000_000_000},
                     {"name": "cpu:only", "size_vram": 0}]}
    other = server(lambda path, body: (200, ps))
    with pytest.raises(ExpandError, match="someone:else.*ollama stop someone:else"):
        Expander(Settings(tmp_path, local_llm_url=other.url)).free_gpu()
    assert [p for p, _ in other.calls] == ["/api/ps"]  # refused at once, nothing unloaded

    ps["models"] = ps["models"][1:]
    Expander(Settings(tmp_path, local_llm_url=other.url)).free_gpu()


def test_free_gpu_fails_when_unload_is_not_confirmed(tmp_path, server):
    stuck = server(lambda path, body: (200, {"models": [{"name": LOCAL_MODELS[1]}]}))
    ex = Expander(Settings(tmp_path, local_llm_url=stuck.url))
    ex.unload_timeout = 0.5
    with pytest.raises(ExpandError, match="still holds the GPU"):
        ex.free_gpu()

    # Nothing listening: no Ollama process, so nothing of ours holds VRAM.
    Expander(Settings(tmp_path, local_llm_url=closed_port_url())).free_gpu()


def test_registry_checks_the_gpu_before_every_move_back_or_load():
    moves, checks = [], []
    free = [False, True]

    def before_gpu():
        checks.append(1)
        if not free.pop(0):
            raise ExpandError("still holds the GPU")

    reg = ModelRegistry({"m": lambda: SimpleNamespace(to=moves.append)}, before_gpu=lambda: None)
    reg.get("m")
    reg.before_gpu = before_gpu
    reg.offload()
    with pytest.raises(ExpandError):
        reg.get("m")  # a job right after a failed handoff
    assert moves == ["cpu"]  # Anima stayed in RAM
    reg.get("m")
    assert moves == ["cpu", "cuda"] and len(checks) == 2
    reg.get("m")  # resident: no check, no move
    assert len(checks) == 2


def test_llm_status_lists_only_the_allowed_models(tmp_path, server):
    installed = [LOCAL_MODELS[2], "qwen2.5:7b-instruct-q5_K_M", LOCAL_MODELS[0]]
    ollama = server(lambda path, body: (200, {"models": [{"name": n} for n in installed]}))
    status = Expander(Settings(tmp_path, local_llm_url=ollama.url)).status()
    assert status["local"]["models"] == [LOCAL_MODELS[0], LOCAL_MODELS[2]]  # allowlist order
    assert status["local"]["ready"] and status["gemini"]["models"] == list(GEMINI_MODELS)
    assert status["deepseek"]["models"] == ["deepseek-flash"] == [status["deepseek"]["default_model"]]

    none = server(lambda path, body: (200, {"models": [{"name": "qwen2.5:7b-instruct-q5_K_M"}]}))
    status = Expander(Settings(tmp_path, local_llm_url=none.url)).status()
    assert not status["local"]["ready"] and "ollama pull" in status["local"]["reason"]


def test_idea_only_body_from_the_bar_runs(tmp_path):
    # What toRequest builds from prompt '' and an expand object: no prompt key at all.
    body = {"expand": {"idea": "rain", "provider": "gemini"}, "batch": 2, "steps": 1}
    log = []
    p = T2IAnima(FakeExpander(log), write_csv(tmp_path / "tags.csv"))
    app = create_app(Settings(tmp_path / "data"), registry(p), FakeEngine(log))
    with TestClient(app, base_url="http://127.0.0.1") as c:
        job = c.post("/jobs", json={"pipeline": "t2i.anima", "request": body}).json()
        assert wait_for(c, job["id"], "done", "failed")["status"] == "done"
        items = c.get("/artifacts").json()["items"]
        assert len(items) == 2
        assert all(json.loads(a["request_json"])["origin"]["idea"] == "rain" for a in items)
        no_expand = {k: v for k, v in body.items() if k != "expand"}
        r = c.post("/jobs", json={"pipeline": "t2i.anima", "request": no_expand})
        assert r.status_code == 422 and "prompt" in r.text
