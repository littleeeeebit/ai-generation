"""Episode style layers: synthetic LoRAs, prompts and images, no model execution."""

import json

import pytest
import torch
from test_comic import get, new_episode, render_panel, save
from test_comic_candidates import synthetic_sizes  # noqa: F401
from test_comic_prompts import bound, c, character, location, lora, sheet, t2i  # noqa: F401
from test_comic_rollback import base_backend, start_reader  # noqa: F401
from test_lora import kohya, write

from studio.comic import prompts, service
from studio.comic.models import EpisodeSettings, Page, Panel, Scene, Script, rect
from studio.jobs.store import Episode


def test_style_defaults_storage_and_old_reader_save(c, settings, base_backend):
    ep = new_episode(c, page_count=1)
    assert EpisodeSettings().style_tags == "" and EpisodeSettings().style_loras == []
    style = {"style_tags": "watercolor, soft lines", "style_loras": [lora("a", 0.6)]}
    ep = save(c, ep, settings={**ep["settings"], **style}).json()
    row = c.app.state.store.get(Episode, ep["id"])
    assert not style.keys() & json.loads(row.settings_json).keys()
    assert {k: json.loads(row.stage_state_json)[k] for k in style} == style
    result = start_reader(base_backend, settings, ep["id"], edit=True)
    assert result.returncode == 0, result.stderr
    ep = get(c, ep)
    assert {k: ep["settings"][k] for k in style} == style
    ep = save(c, ep, settings={**ep["settings"], "style_tags": "", "style_loras": []}).json()
    row = c.app.state.store.get(Episode, ep["id"])
    assert not style.keys() & json.loads(row.stage_state_json).keys()
    assert service.settings(row).style_loras == []


@pytest.mark.parametrize("style", [
    {"style_tags": "x" * 501}, {"style_loras": [{"name": "missing.safetensors"}]},
    {"style_loras": [lora("a", 5)]}, {"style_loras": [{**lora("a"), "strength_te": 5}]},
    {"style_loras": [lora(n) for n in "abcdefghi"]},
])
def test_invalid_style_is_refused_without_storing(c, style):
    ep = new_episode(c, page_count=1)
    assert save(c, ep, settings={**ep["settings"], **style}).status_code == 422
    assert get(c, ep)["revision"] == ep["revision"]


@pytest.mark.parametrize("key", ["diffusion_model.blocks.0.self_attn.q.lora_A.weight",
                                 "diffusion_model.blocks.0.attn.qkv_proj.lora_A.weight"])
def test_style_refuses_video_loras(c, settings, key):
    write(settings.loras_dir / "video.safetensors", {key: torch.zeros(1)})
    ep = new_episode(c, page_count=1)
    r = save(c, ep, settings={**ep["settings"], "style_loras": [lora("video")]})
    assert r.status_code == 422 and "Anima" in r.text
    assert get(c, ep)["settings"]["style_loras"] == []


def test_style_precedes_camera_and_sheets_with_tag_and_lora_dedupe():
    scene = Scene(location_id=7, lighting_tags="soft lines, sunlight")
    sc = Script(scenes=[scene], sheets={"characters": {
        1: sheet(1, "ink, long hair", [lora("a", 0.2), lora("b")]),
        2: sheet(2, "long_hair, smile", [lora("b", 0.3), lora("c")]),
    }, "locations": {7: sheet(7, "park, watercolor", [lora("a", 0.1), lora("d")])}})
    p = Panel(polygon=rect(0, 0, 1, 1), prompt="ink, sitting", shot="bust", angle="above", leads=[1, 2], scene_id=scene.id)
    chosen = {**lora("a", 0.7), "strength_te": 0.4}
    es = EpisodeSettings(style_tags="watercolor, soft lines, INK", style_loras=[chosen])
    r = prompts.resolve(p, sc, es)
    assert r.prompt == "ink, sitting, watercolor, soft lines, upper body, from above, long hair, smile, park, sunlight"
    assert r.loras == [chosen, lora("b"), lora("c"), lora("d")]


@pytest.mark.parametrize("renderer", ["anima", "moss", "moss_page", "hybrid"])
def test_style_changes_every_panels_render_hash(renderer):
    page = Page(index=0, side="left", panels=[Panel(polygon=rect(0, 0, 1, 0.45), prompt="park"),
                        Panel(order=1, polygon=rect(0, 0.5, 1, 0.45), prompt="cafe")])
    sc, es = Script(sheets={'characters': {1: sheet(1, 'long hair')}}), EpisodeSettings(renderer=renderer)
    for p in page.panels:p.leads = [1]
    before = [service.input_hash(p, sc, es, [page]) for p in page.panels]
    for style in ({"style_tags": "park"}, {"style_tags": "watercolor"}, {"style_loras": [lora("a")]},
                  {"style_loras": [lora("a", 0.5)]}, {"style_loras": [{**lora("a"), "strength_te": 0.5}]}):
        now = EpisodeSettings(renderer=renderer, **style)
        hashes = [service.input_hash(p, sc, now, [page]) for p in page.panels]
        assert all(a != b for a, b in zip(before, hashes))
        before = hashes


def test_style_loras_name_the_source_when_the_merged_list_overflows(c):
    lead = character(c, "Aoi", "aoi", [lora(n) for n in "abcd"])
    loc = location(c, anima=[lora(n) for n in "efgh"])["id"]
    ep = bound(c, new_episode(c), leads=[lead], loc=loc)
    ep = save(c, ep, settings={**ep["settings"], "style_loras": [lora("i")]}).json()
    r = render_panel(c, ep)
    assert r.status_code == 422 and "episode style LoRAs, Aoi, Scratch café bring the LoRAs to 9" in r.text


def test_hybrid_composition_and_individual_corrections_keep_style_and_both_strengths():
    from studio.comic import hybrid, hybrid_service
    scene = Scene(location_id=7)
    sc = Script(scenes=[scene], sheets={'characters': {1: sheet(1, 'long hair', [lora('a', .2), lora('b')])},
                                       'locations': {7: sheet(7, 'park', [lora('a', .1), lora('c')])}})
    page = Page(index=0, side='left', panels=[Panel(polygon=rect(0, 0, 1, 1), prompt='standing', leads=[1], scene_id=scene.id)])
    chosen = {**lora('a', .6), 'strength_te': .8}
    es = EpisodeSettings(renderer='hybrid', style_tags=r'@wagashi \(dagashiya\)', style_loras=[chosen])
    actors, panels = hybrid_service.specification(page, sc, es, [page])
    assert es.style_tags in hybrid.composition_prompt(page, panels, actors, es.style_tags)
    actor = actors['lead:1']
    assert es.style_tags in hybrid.correction_prompt(es.style_tags, actor, panels[0]['description'], actors)
    assert prompts.merge(actor['loras'], panels[0]['loras']) == [chosen, lora('b'), lora('c')]
    before = hybrid_service.input_hash(page, sc, es, [page])
    for field, value in [('strength_model', .7), ('strength_te', .9)]:
        changed = EpisodeSettings.model_validate({**es.model_dump(), 'style_loras': [{**chosen, field: value}]})
        assert hybrid_service.input_hash(page, sc, changed, [page]) != before


def test_generic_face_keeps_style_without_drawing_a_leads_identity():
    scene = Scene(location_id=7, lighting_tags="sunlight")
    sc = Script(scenes=[scene], sheets={"characters": {
        1: sheet(1, "aoi", [lora("b")]), 2: sheet(2, "ren")},
        "locations": {7: sheet(7, "park", [lora("a", 0.1), lora("c")])}})
    p = Panel(polygon=rect(0, 0, 1, 1), prompt="2girls", leads=[1, 2], scene_id=scene.id)
    es = EpisodeSettings(style_tags="watercolor, blue lines", style_loras=[lora("a", 0.6)])
    r = prompts.resolve(p, sc, es)
    face = service._detail(p, r, "colour", es)
    assert face["prompt"] == prompts.join(service.GENERIC_FACE, es.style_tags, "park", "sunlight")
    assert face["loras"] == [lora("a", 0.6), lora("c")]
    assert "blue lines" not in service._detail(p, r, "monochrome", es)["prompt"]
