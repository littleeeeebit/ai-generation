"""A character's current wardrobe survives prompt boundaries without changing its identity."""

import copy
import uuid

import pytest
from pydantic import ValidationError

from studio.comic import hybrid, hybrid_service, outfits, service
from studio.comic.models import EpisodeSettings, Page, Panel, PanelScript, Script, Sheet, Sheets, rect


def test_outfit_replaces_clothes_inside_weighted_groups_without_replacing_identity():
    sheet = '(short black hair, (white shirt:1.1):1.2), green eyes, black pants, hair ribbon'
    assert outfits.wearing(sheet, None) == sheet
    assert outfits.wearing(sheet, 'red dress, brown boots') == '(short black hair:1.2), green eyes, red dress, brown boots'
    assert outfits.validate('(red dress, (brown boots:1.1):1.2), open jacket')


@pytest.mark.parametrize('wardrobe', ['', 'blue eyes', 'smile', 'holding shirt', 'shirt, red hair', 'shirt, walking',
                                      '(shirt', 'black ' * 40 + 'shirt'])
def test_outfit_cannot_smuggle_identity_acting_or_invalid_tags_into_a_correction(wardrobe):
    with pytest.raises(ValueError):
        Panel(polygon=rect(0, 0, 1, 1), leads=[1], outfits={'lead:1': wardrobe})


@pytest.mark.parametrize('Model', [Panel, PanelScript])
def test_outfit_belongs_only_to_a_drawn_character(Model):
    data = {'polygon': rect(0, 0, 1, 1), 'leads': [1]} if Model is Panel else {
        'page_id': uuid.uuid4(), 'order': 0, 'scene_id': uuid.uuid4(), 'shot': 'wide', 'angle': 'eye_level', 'cast_refs': ['lead:1']}
    with pytest.raises(ValidationError, match='panel cast'):
        Model(**data, outfits={'lead:2': 'red dress'})
    assert Model(**data).outfits == {}


def test_each_frame_and_correction_use_the_current_outfit_without_the_other_persons_clothes():
    from studio.recipes.hybrid import Actor

    actors = {'lead:1': {'name': 'Boy', 'tags': '1boy, short hair, green eyes, blue sweater, black pants'},
              'lead:2': {'name': 'Girl', 'tags': '1girl, long hair, brown eyes, yellow dress'}}
    original = copy.deepcopy(actors)
    panels = [{'description': 'sitting, holding cup, smile, warm lighting, yellow dress',
               'cast': ['lead:1', 'lead:2'], 'outfits': {'lead:1': 'red jacket, white shirt, black pants'}},
              {'description': 'walking, cool lighting', 'cast': ['lead:2']}]
    page = Page(index=0, side='left', panels=[Panel(order=i, polygon=rect(0, i / 2, 1, .48)) for i in range(2)])
    prompt = hybrid.composition_prompt(page, panels, actors, 'ink')
    first, second = prompt.split('TOP FULL-WIDTH PANEL:')[1].split('BOTTOM FULL-WIDTH PANEL:')
    assert 'Boy: 1boy, short hair, green eyes, red jacket, white shirt, black pants.' in first
    assert 'Girl: 1girl, long hair, brown eyes, yellow dress.' in first
    assert 'Boy:' not in second and 'red jacket' not in second
    assert 'blue sweater' not in prompt
    correction = hybrid.correction_prompt('ink', actors['lead:1'], panels[0]['description'], actors,
                                          ['open mouth'], panels[0]['outfits']['lead:1'])
    assert all(tag in correction for tag in ('short hair', 'green eyes', 'red jacket', 'white shirt', 'black pants',
                                             'sitting', 'holding cup', 'smile', 'open mouth', 'warm lighting'))
    assert all(tag not in correction for tag in ('blue sweater', 'yellow dress', 'long hair', 'brown eyes'))
    assert 'blue sweater' not in Actor(**actors['lead:1']).identity(panels[0]['outfits']['lead:1'])
    mono = hybrid.correction_prompt('', actors['lead:1'], 'monochrome, greyscale, sitting', actors,
                                   outfit=panels[0]['outfits']['lead:1'])
    assert 'monochrome' in mono and 'red jacket' not in mono and 'white shirt' not in mono
    assert actors == original


def test_outfit_edits_change_the_shared_page_hash_and_do_not_change_sheet_copies():
    sheet = Sheet(id=1, name='Boy', tags='short hair, blue sweater', hash='sheet', loras=[])
    sc = Script(sheets=Sheets(characters={1: sheet}))
    page = Page(index=0, side='left', panels=[Panel(polygon=rect(0, 0, 1, 1), leads=[1])])
    es = EpisodeSettings()
    before = hybrid_service.input_hash(page, sc, es, [page])
    page.panels[0].outfits = {'lead:1': 'red jacket'}
    actors, panels = hybrid_service.specification(page, sc, es, [page])
    assert panels[0]['outfits'] == {'lead:1': 'red jacket'}
    assert actors['lead:1']['tags'] == sheet.tags == 'short hair, blue sweater'
    assert hybrid_service.input_hash(page, sc, es, [page]) != before
    assert service.raw_hash({'panels': [{'id': 'p'}]}) == service.raw_hash({'panels': [{'id': 'p', 'outfits': {}}]})
