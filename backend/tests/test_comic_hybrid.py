"""Shared hybrid geometry and mask safeguards, without page-specific production fixtures."""

import numpy as np
import pytest
from PIL import Image, ImageDraw

from studio.comic import hybrid


def page(size, rows):
    image = Image.new("RGB", size, "white");draw = ImageDraw.Draw(image)
    w, h = size;gap = max(4, w // 100);row_h = (h - gap * (len(rows) - 1)) // len(rows)
    for y, count in enumerate(rows):
        cell = (w - gap * (count - 1)) // count
        for x in range(count):
            box = x * (cell + gap), y * (row_h + gap), (x + 1) * cell + x * gap - 1, min(h - 1, (y + 1) * row_h + y * gap - 1)
            draw.rectangle(box, fill=(160, 180, 190), outline="black", width=2)
    return image


@pytest.mark.parametrize("size,rows", [((512, 720), [1, 2, 1]), ((1024, 1440), [2, 1, 3]), ((640, 960), [1, 1]), ((512, 720), [1])])
def test_frames_come_from_rendered_gutters_at_each_size(size, rows):
    found = hybrid.frames(page(size, rows), sum(rows))
    assert len(found) == sum(rows)
    at = 0
    for count in rows:
        tier = found[at:at + count]
        assert all(tier[i][0] > tier[i + 1][0] for i in range(count - 1))
        assert len({b[1] for b in tier}) == 1
        at += count


def test_frame_count_mismatch_never_invents_missing_frames():
    with pytest.raises(hybrid.Review, match="readable frames"):
        hybrid.frames(page((512, 720), [1, 2, 1]), 5)


def test_a_shared_border_line_splits_frames_only_where_a_frame_was_requested():
    # Live (page 5): two columns, each two frames against one black line with no white gutter
    # between them; under them a full-width frame crossed by a dark shelf edge.
    image = page((1024, 1440), [2, 1])
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 420, 1023, 427), fill="black")  # the tier border, across both columns
    draw.rectangle((0, 428, 300, 700), fill="black")  # a black shirt running into it on the right
    draw.rectangle((600, 730, 606, 1439), fill="black")  # the shelf edge in the bottom frame
    rect = lambda a, b, c, d: [(a, b), (c, b), (c, d), (a, d)]
    requested = [rect(512, 0, 1023, 400), rect(0, 0, 507, 400), rect(512, 440, 1023, 715), rect(0, 440, 507, 715),
                 rect(0, 727, 1023, 1439)]
    found = hybrid.frames(image, 5, requested)
    assert [(b[1], b[3]) for b in found[:4]] == [(0, 420), (0, 420), (428, 715), (428, 715)]
    assert found[0][0] > found[1][0] and found[2][0] > found[3][0]  # each tier right to left
    assert len(hybrid.frame_polygons(image,5,requested))==5
    with pytest.raises(hybrid.Review, match="readable frames"):  # no requested edge near the shelf
        hybrid.frames(image, 6, requested)
    with pytest.raises(hybrid.Review, match="readable frames"):  # nothing requested: nothing split
        hybrid.frames(image, 5)


def test_an_empty_strip_panel_drawn_against_a_frame_is_cut_off_but_a_white_sky_stays():
    # Live (page 1): MOSS drew a thin empty strip with its own border above a frame; the frame's cut
    # carried a white band and a second border line.
    image = page((1024, 1440), [1, 1])
    before = hybrid.frames(image, 2)
    (a, top, c, _), (_, sky, _, _) = before[1], before[0]
    draw = ImageDraw.Draw(image)
    draw.rectangle((a + 2, top + 2, c - 2, top + 32), fill="white")  # the strip: blank...
    draw.rectangle((a, top + 33, c, top + 36), fill="black")  # ...closed by its own line, then the art
    draw.rectangle((a + 2, sky + 2, c - 2, sky + 40), fill="white")  # the frame above: a white sky, no line
    found = hybrid.frames(image, 2)
    assert found[1] == (a, top + 33, c, before[1][3]) and found[0] == before[0]


def test_slanted_gutters_keep_the_actual_polygons_and_read_right_to_left():
    from studio.comic.models import Page, Panel, overlaps
    from studio.comic import hybrid_service
    image = Image.new('RGB', (512,720), 'white');draw = ImageDraw.Draw(image)
    regions = [[(10,10),(235,10),(250,350),(10,350)],[(247,10),(502,10),(502,350),(262,350)],
               [(10,365),(502,365),(502,710),(10,710)]]
    for poly in regions:draw.polygon(poly, fill=(150,180,160), outline='black', width=3)
    found = hybrid.frame_polygons(image,3)
    assert len(found) == 3 and min(x for x,y in found[0]) > min(x for x,y in found[1])
    assert len({x for x,y in found[0]}) > 2
    frames = [(min(x for x,y in p),min(y for x,y in p),max(x for x,y in p),max(y for x,y in p)) for p in found]
    source = Page(index=0,side='left',panels=[Panel(order=i,polygon=[(x/512,y/720) for x,y in p])
                                          for i,p in enumerate([regions[1], regions[0], regions[2]])])
    prompt = hybrid.composition_prompt(source, [{'description': f'scene {i}', 'cast': []} for i in range(3)], {}, '')
    assert 'TOP RIGHT PANEL: scene 0.' in prompt and 'TOP LEFT PANEL: scene 1.' in prompt
    rendered = hybrid_service.build_page(source,frames,[1,2,3],[[],[],[]],found)
    assert overlaps(rendered) is None
    assert rendered.panels[0].polygon == [(x/1024,y/1440) for x,y in found[0]]
    # A fragment (hands only) is no protected head (its detection's `fragments` make it a body);
    # it anchors only a speaker it can only be.
    fragment = lambda cast: [{'cast': cast, 'head': [10, 20, 60, 80], 'source': 'fragment'}]
    rendered = hybrid_service.build_page(source,frames,[1,2,3],[fragment('extra:1'),fragment(None),[]],found)
    first, second = rendered.in_order()[:2]
    assert [a.speaker_ref for a in first.anchors] == ['extra:1'] and first.protected == []
    assert second.anchors == [] and second.protected == []


def test_frame_gutters_allow_a_small_head_intrusion_but_not_white_scenery():
    image = page((512, 720), [1, 2, 1]);draw = ImageDraw.Draw(image)
    draw.rectangle((300, 220, 335, 255), fill='black')
    draw.rectangle((0, 477, 511, 481), fill=(245, 247, 249))
    draw.rectangle((25, 70, 490, 90), fill='white')
    found = hybrid.frames(image, 4)
    assert len(found) == 4 and found[0][3] < found[1][1] and found[1][0] > found[2][0]


@pytest.mark.parametrize('turn',range(4))
@pytest.mark.parametrize('bridge',[False,True])
@pytest.mark.parametrize('halo',[0,3])
def test_an_intrusion_may_enter_a_gutter_but_cannot_join_people_across_it(monkeypatch,turn,bridge,halo):
    image=page((512,720),[1,1]);first,second=hybrid.frames(image,2)
    end=second[1]+15 if bridge else first[3]+2
    ImageDraw.Draw(image).rectangle((180,first[3]-20,210,end),fill='blue')
    image=image.rotate(turn*90,expand=True)
    if halo:
        boxes=[(a+halo,b+halo,c-halo,d-halo) for a,b,c,d in hybrid.frames(image,2)]
        monkeypatch.setattr(hybrid,'frames',lambda *args:boxes)
    if bridge:
        with pytest.raises(hybrid.Review,match='head and clothing'):
            hybrid.frame_polygons(image,2)
    else:
        assert len(hybrid.frame_polygons(image,2))==2


def test_composition_preserves_monochrome_and_never_sends_dialogue_to_moss():
    from studio.comic.models import Page, Panel, Line, Bubble, Box, rect

    line = Line(text='PRIVATE FIXTURE DIALOGUE')
    doc = Page(index=0, side='left', panels=[Panel(order=0, polygon=rect(0, 0, 1, 1), lines=[line])],
               bubbles=[Bubble(line_id=line.id, box=Box(x=.1, y=.1, w=.2, h=.1))])
    prompt = hybrid.composition_prompt(doc, [{'description': 'monochrome, greyscale, empty park', 'cast': []}], {}, 'ink drawing')
    assert 'black-and-white Japanese manga' in prompt and 'full-colour' not in prompt
    assert 'PRIVATE FIXTURE DIALOGUE' not in prompt and 'ink drawing' in prompt
    assert 'numbered' not in prompt and 'PANEL 1' not in prompt
    assert 'SINGLE FULL-WIDTH PANEL' in prompt


@pytest.mark.parametrize('boxes,labels,structure', [
    ([(.52, 0, 1, .48), (.52, .52, 1, 1), (0, 0, .48, 1)],
     ['RIGHT TOP PANEL', 'RIGHT BOTTOM PANEL', 'LEFT FULL-HEIGHT PANEL'],
     'two columns from right to left (right: two rows from top to bottom'),
    ([(.52, 0, 1, 1), (0, 0, .48, .48), (0, .52, .48, 1)],
     ['RIGHT FULL-HEIGHT PANEL', 'LEFT TOP PANEL', 'LEFT BOTTOM PANEL'],
     'left: two rows from top to bottom'),
    ([(0, 0, 1, .3), (.52, .34, 1, .65), (.52, .69, 1, 1), (0, .34, .48, 1)],
     ['TOP FULL-WIDTH PANEL', 'BOTTOM RIGHT TOP PANEL', 'BOTTOM RIGHT BOTTOM PANEL', 'BOTTOM LEFT PANEL'],
     'bottom: two columns from right to left (right: two rows from top to bottom'),
    ([(.52, 0, 1, .48), (0, 0, .48, .48), (0, .52, 1, 1)],
     ['TOP RIGHT PANEL', 'TOP LEFT PANEL', 'BOTTOM FULL-WIDTH PANEL'],
     'two rows from top to bottom (top: two columns from right to left'),
])
def test_composition_preserves_recursive_geometry_and_scene_order(boxes, labels, structure):
    from studio.comic.models import Page, Panel, rect
    from studio.comic import hybrid_service

    panels = [Panel(order=i, polygon=rect(a, b, c-a, d-b)) for i, (a, b, c, d) in enumerate(boxes)]
    doc = Page(index=0, side='left', panels=list(reversed(panels)))
    before = doc.model_dump()
    scenes = [{'description': f'scene {i}', 'cast': []} for i in range(len(boxes))]
    prompt = hybrid.composition_prompt(doc, scenes, {}, '')
    assert structure in prompt
    for i, label in enumerate(labels):
        assert f'{label}: scene {i}.' in prompt
    assert doc.model_dump() == before
    image = Image.new('RGB', hybrid.CANVAS, 'white')
    draw = ImageDraw.Draw(image)
    for a, b, c, d in boxes:
        draw.rectangle((round(a*1024), round(b*1440), round(c*1024)-1, round(d*1440)-1),
                       fill=(150, 170, 180), outline='black', width=3)
    polygons = hybrid.frame_polygons(image, len(boxes))
    frames = [(min(x for x,y in p), min(y for x,y in p), max(x for x,y in p), max(y for x,y in p))
              for p in polygons]
    rendered = hybrid_service.build_page(doc, frames, list(range(1, len(boxes)+1)), [[] for _ in boxes], polygons)
    assert [p.id for p in rendered.in_order()] == [p.id for p in panels]
    for p, (a, b, c, d) in zip(rendered.in_order(), boxes, strict=True):
        assert p.bounds == pytest.approx((a, b, c-a, d-b), abs=.006)


@pytest.mark.parametrize('boxes', [
    [(0, 0, .48, 1), (.52, 0, 1, .48), (.52, .52, 1, 1)],
    [(0, 0, .65, .3), (.7, 0, 1, .65), (.35, .7, 1, 1), (0, .35, .3, 1)],
])
def test_composition_refuses_contradictory_or_unsliceable_reading_paths(boxes):
    from studio.comic.models import Page, Panel, rect

    doc = Page(index=0, side='left', panels=[Panel(order=i, polygon=rect(a, b, c-a, d-b))
                                         for i, (a, b, c, d) in enumerate(boxes)])
    with pytest.raises(hybrid.Review, match='reading|structure'):
        hybrid.composition_prompt(doc, [{'description': 'scenery', 'cast': []}] * len(boxes), {}, '')


def test_correction_preserves_artist_syntax_and_finalises_monochrome_after_identity_tags():
    actor = {'tags': '1girl, blue eyes, long hair, white shirt'}
    style = r'@wagashi \(dagashiya\)'
    colour = hybrid.correction_prompt(style, actor, 'smile', {'lead:1': actor})
    mono = hybrid.correction_prompt(style, actor, 'monochrome, greyscale, smile', {'lead:1': actor})
    assert style in colour and 'blue eyes' in colour and 'white shirt' in colour
    assert style in mono and 'blue eyes' not in mono and 'white shirt' not in mono
    assert 'monochrome' in mono and 'smile' in mono and 'long hair' in mono


def test_correction_keeps_the_composed_persons_expression_but_not_its_identity_or_other_tags():
    # Live: the reference redrew a composed smile as the sheet's flat look.
    actor = {'tags': '1girl, blush, brown hair'}
    found = ['1girl', 'smile', 'open_mouth', 'blush', 'brown_hair', 'orange_hair', 'hoodie', ':d']
    assert hybrid.expression(found, actor) == [':d', 'open mouth', 'smile']
    prompt = hybrid.correction_prompt('', actor, 'walking', {'lead:1': actor}, hybrid.expression(found, actor))
    assert 'smile' in prompt and 'open mouth' in prompt and 'orange hair' not in prompt


def test_one_actor_keeps_each_panels_location_loras_instead_of_the_last_locations():
    from studio.comic import hybrid_service, prompts
    from studio.comic.models import EpisodeSettings, Page, Panel, Scene, Script, Sheet, Sheets, rect

    character = Sheet(id=1, name='Synthetic lead', tags='short hair', hash='lead', loras=[{'name': 'lead', 'strength_model': .8}])
    locations = {i: Sheet(id=i, name=f'Location {i}', tags='street', hash=str(i),
                          loras=[{'name': f'location-{i}', 'strength_model': .4}]) for i in (2, 3)}
    scenes = [Scene(location_id=i) for i in locations]
    page = Page(index=0, side='left', panels=[Panel(order=i, polygon=rect(0, i/2, 1, .5),
                leads=[1], scene_id=scene.id, prompt='standing') for i, scene in enumerate(scenes)])
    sc = Script(scenes=scenes, sheets=Sheets(characters={1: character}, locations=locations))
    actors, panels = hybrid_service.specification(page, sc, EpisodeSettings(), [page])
    assert [r['name'] for r in actors['lead:1']['loras']] == ['lead']
    assert [[r['name'] for r in prompts.merge(actors['lead:1']['loras'], p['loras'])] for p in panels] == [
        ['lead', 'location-2'], ['lead', 'location-3']]


def test_a_prose_panel_ends_with_its_scenes_staging_so_the_drawing_keeps_each_side():
    from studio.comic import hybrid_service
    from studio.comic.models import EpisodeSettings, Page, Panel, Scene, Script, Sheet, Sheets, rect

    girl = Sheet(id=1, name='유나', tags='1girl, long hair, red hair', hash='g', loras=[])
    boy = Sheet(id=2, name='민준', tags='1boy, short hair, black hair', hash='b', loras=[])
    scene = Scene(staging=['lead:2', 'lead:1'], setting='A library aisle.')
    page = Page(index=0, side='left', panels=[Panel(order=0, polygon=rect(0, 0, 1, 1), leads=[1, 2], scene_id=scene.id,
                                                    prompt='standing', prose='The two stand in the aisle.')])
    sc = Script(scenes=[scene], sheets=Sheets(characters={1: girl, 2: boy}))
    [panel] = hybrid_service.specification(page, sc, EpisodeSettings(), [page])[1]
    assert panel['prose'].startswith('A library aisle. The two stand in the aisle. ')
    right, left = panel['prose'].split('. ', 2)[2].split('; ')
    assert 'black hair' in right and right.endswith('on the right') and 'red hair' in left and left.endswith('on the left.')


def test_distant_narrow_bystanders_do_not_count_as_a_second_foreground_lead():
    lead = ((20, 0, 480, 700), .94)
    distant = ((500, 180, 630, 580), .9)
    assert hybrid.foreground([distant, lead], 1, (1000, 750)) == [lead]
    # A cropped figure or a shorter companion can have little area but remains comparable.
    for companion in [((500, 350, 800, 550), .9), ((500, 200, 730, 600), .9)]:
        with pytest.raises(hybrid.Review, match='extra comparable'):
            hybrid.foreground([lead, companion], 1, (1000, 750))


def test_a_close_ups_weak_body_counts_when_it_alone_holds_a_detected_face():
    # Live, page 9: a two-shot whose boy's body lay below the frame scored .46, with a nested .36 box.
    girl, boy, nested = ((53, 240, 373, 449), .85), ((509, 200, 835, 448), .46), ((526, 222, 751, 322), .36)
    faces = [((512, 132, 762, 415), .86), ((113, 175, 352, 415), .93)]
    assert hybrid.foreground([girl, boy, nested], 2, (903, 454), faces) == [girl, boy]
    assert hybrid.face_owners([girl, boy], faces) == [[faces[1]], [faces[0]]]
    with pytest.raises(hybrid.Review, match='found 1'):  # without the face it is no person
        hybrid.foreground([girl, boy, nested], 2, (903, 454))
    with pytest.raises(hybrid.Review, match='found 1'):  # nor is a weak box whose face a confident body holds
        hybrid.foreground([girl, ((60, 250, 300, 449), .46)], 2, (903, 454), faces[1:])


def test_a_close_up_may_show_one_of_its_scripted_people_who_is_still_identified_among_them_all():
    # Live, page 9: both leads scripted as drawn in "close up on the boy's surprised face".
    close_up, two_shot = "surprised, close up on the boy's surprised face, close_up, eye_level", "walking, bust, eye_level"
    assert hybrid.least_people(close_up, 2) == 1 and hybrid.least_people(two_shot, 2) == 2
    assert hybrid.least_people(close_up, 0) == 0
    boy = ((10, 183, 508, 538), .86)
    assert hybrid.foreground([boy], 2, (520, 540), least=1) == [boy]
    with pytest.raises(hybrid.Review, match='found 1 foreground people for 2'):
        hybrid.foreground([boy], 2, (520, 540))
    with pytest.raises(hybrid.Review, match='found 0'):
        hybrid.foreground([], 2, (520, 540), least=1)
    leads = {"lead:3": "1boy, black hair, spiked hair, blue eyes, hoodie", "lead:4": "1girl, red hair, braid, green eyes"}
    assert hybrid.assign([{"1boy", "black_hair", "spiked_hair", "blue_eyes"}], leads, least=1) == ["lead:3"]
    with pytest.raises(hybrid.Review, match="count differs"):
        hybrid.assign([{"1boy", "black_hair", "spiked_hair", "blue_eyes"}], leads)
    with pytest.raises(hybrid.Review, match="uniquely"):  # whoever it shows is still told apart from the rest
        hybrid.assign([{"1boy", "shirt"}], leads, least=1)


def test_tiny_background_faces_do_not_turn_one_foreground_body_into_two_heads():
    bodies = [((200, 40, 650, 740), .95)]
    face = ((350, 90, 550, 300), .93)
    tiny = ((220, 250, 232, 262), .44)
    assert hybrid.face_owners(bodies, [face, tiny]) == [[face]]
    with pytest.raises(hybrid.Review, match='more faces'):
        hybrid.face_owners(bodies, [face, ((400, 100, 600, 300), .9)])
    with pytest.raises(hybrid.Review, match='duplicated heads'):
        hybrid.face_owners([*bodies, ((700, 0, 950, 700), .9)], [face, ((400, 100, 600, 300), .9)])


def test_overlapping_person_masks_never_depend_on_correction_order():
    occupied = Image.new('L', (100, 100));occupied.paste(255, (0, 0, 50, 100))
    mask = Image.new('L', (100, 100));mask.paste(255, (50, 0, 100, 100))
    hybrid.validate_separation(mask, occupied)
    mask.putpixel((49, 50), 255)
    with pytest.raises(hybrid.Review, match='masks overlap'):
        hybrid.validate_separation(mask, occupied)



def test_a_pixel_two_masks_claim_stays_with_the_mask_it_lies_deeper_in():
    # Live, page 10: the earlier girl's mask ran a long thin fringe over the boy's shirt.
    earlier = np.zeros((100, 120), bool);earlier[10:90, 10:56] = True
    later = np.zeros((100, 120), bool);later[10:90, 50:110] = True
    later_loses, earlier_loses = hybrid.split_overlap(later, earlier)
    assert not (later_loses & earlier_loses).any() and ((later_loses | earlier_loses) == (later & earlier)).all()
    # away from the corners each keeps the half of the shared strip nearer its own interior
    assert set(np.nonzero(later_loses[20:80])[1]) == {50, 51, 52} and set(np.nonzero(earlier_loses[20:80])[1]) == {53, 54, 55}
    kept = Image.new('L', (120, 100))
    ImageDraw.Draw(kept).polygon(hybrid.trim(Image.fromarray(earlier.astype(np.uint8) * 255),
                                             Image.fromarray(earlier_loses.astype(np.uint8) * 255))[0], fill=255)
    assert (np.asarray(kept)[20:80, 10:53] >= 128).all() and not (np.asarray(kept)[20:80, 53:] >= 128).any()
    with pytest.raises(hybrid.Review, match='masks overlap'):  # a mask giving up everything is refused
        hybrid.trim(Image.fromarray(earlier.astype(np.uint8) * 255), Image.fromarray(earlier.astype(np.uint8) * 255))


def test_recipe_planned_artifacts_keep_their_real_kind():
    from types import SimpleNamespace
    from pydantic import BaseModel, ValidationInfo, model_validator
    from studio.recipes.base import check_step
    from studio.pipelines.inpaint_anima import InpaintAnimaRequest

    class Recipe(BaseModel):
        image: dict

        @model_validator(mode='after')
        def validate_steps(self, info: ValidationInfo):
            self.image = check_step(info, 'inpaint', self.image, {'source': 'image', 'mask': 'mask'})
            return self

    context = {'pipelines': {'inpaint': SimpleNamespace(Request=InpaintAnimaRequest)}}
    checked = Recipe.model_validate({'image': {'prompt': 'synthetic'}}, context=context).image
    assert checked['prompt'] == 'synthetic' and 'source' not in checked and 'mask' not in checked


def test_only_tiny_background_people_are_discarded_and_boxes_are_clipped():
    found = [((-4, -2, 50, 100), .9), ((60, 10, 100, 100), .8), ((105, 25, 108, 33), .8)]
    assert [box for box, _ in hybrid.foreground(found, 2, (110, 100))] == [(0, 0, 50, 100), (60, 10, 100, 100)]
    with pytest.raises(hybrid.Review, match="comparable"):
        hybrid.foreground(found, 1, (110, 100))
    with pytest.raises(hybrid.Review, match="found 2"):
        hybrid.foreground(found, 3, (110, 100))


def test_assignment_uses_distinguishing_tags_instead_of_left_right_order():
    cast = {"lead:1": "black hair, short hair, hoodie", "lead:2": "black hair, long hair, denim jacket"}
    assert hybrid.assign([{"long_hair", "denim_jacket"}, {"short_hair"}], cast) == ["lead:2", "lead:1"]
    for found in [[{"black_hair"}, {"short_hair"}], [{"short_hair"}, {"short_hair"}], [{"long_hair", "short_hair"}, {"long_hair"}]]:
        with pytest.raises(hybrid.Review):
            hybrid.assign(found, cast)
    # Live: the heroine drawn into an extra boy's close-up shared only "shirt" with him.
    extra = {"extra:1": "1boy, black hair, short hair, shirt, casual clothes"}
    with pytest.raises(hybrid.Review, match="uniquely"):
        hybrid.assign([{"1girl", "brown_hair", "braid", "grey_shirt", "shirt"}], extra)
    assert hybrid.assign([{"1boy", "black_hair", "shirt"}], extra) == ["extra:1"]
    assert hybrid.assign([{"1boy", "1girl", "black_hair"}], extra) == ["extra:1"]  # a crop holding both
    # Live: the lead boy drawn girlish in a soft style, tagged 1girl, with three of his own marks.
    leads = {"lead:1": "1boy, black hair, short hair, green eyes, blue sweater",
             "lead:2": "1girl, grey hair, short hair, blue eyes, white shirt"}
    found = [{"1girl", "black_hair", "green_eyes", "blue_sweater", "short_hair"}, {"1girl", "grey_hair", "blue_eyes"}]
    assert hybrid.assign(found, leads) == ["lead:1", "lead:2"]
    with pytest.raises(hybrid.Review, match="uniquely"):  # two of his marks are not enough against 1girl
        hybrid.assign([{"1girl", "black_hair", "green_eyes"}, found[1]], leads)


@pytest.mark.parametrize('count', [1, 2])
@pytest.mark.parametrize('evidence,accepted', [
    (set(), False), ({'smile', 'standing'}, False), ({'short_hair'}, False),
    ({'long_hair'}, True), ({'denim_jacket'}, True), ({'long_hair', 'denim_jacket'}, True),
])
def test_every_person_requires_positive_identity_evidence(count, evidence, accepted):
    cast = {'lead:1': 'long_hair, denim_jacket'}
    found = [evidence]
    if count == 2:
        cast['lead:2'] = 'white hair, red eyes'
        found.append({'white_hair', 'red_eyes'})
    if accepted:
        assert hybrid.assign(found, cast) == list(cast)
    else:
        with pytest.raises(hybrid.Review, match='uniquely identify'):
            hybrid.assign(found, cast)


def test_incidental_clothing_tag_does_not_erase_clear_identity_but_close_evidence_still_pauses():
    cast = {'boy': 'short hair, grey hoodie, hoodie, blue pants',
            'girl': 'long hair, blue eyes, denim jacket, white shirt, green pants'}
    girl = {'long_hair', 'blue_eyes', 'denim_jacket', 'white_shirt'}
    boy = {'short_hair', 'grey_hoodie', 'hoodie', 'blue_pants', 'white_shirt'}
    assert hybrid.assign([boy, girl], cast) == ['boy', 'girl']
    with pytest.raises(hybrid.Review, match='uniquely identify'):
        hybrid.assign([{'short_hair', 'hoodie', 'white_shirt'}, girl], cast)


def test_a_prose_panel_reads_danbooru_tags_first_then_its_prose_and_every_moss_negative_starts_from_the_guides():
    from studio.comic import pagelayout

    actors = {'lead:1': {'name': '유나', 'tags': 'red hair', 'count': '1girl'}, 'lead:2': {'name': '민준', 'tags': 'black hair', 'count': '1boy'},
              'extra:x': {'name': '점원', 'tags': '1girl, apron'}, 'extra:y': {'name': '행인', 'tags': 'coat'}}
    panel = {'description': 'walking, sharing umbrella, wide, eye_level, campus walkway, rain, evening', 'cast': ['lead:2', 'lead:1', 'extra:x'],
             'prose': 'A wet brick walkway. The short girl walks on the right.'}
    assert hybrid.scene_prompt(panel, actors) == (
        '2girls, 1boy, walking, sharing umbrella, wide establishing view, eye-level camera, campus walkway, rain, evening. '
        'A wet brick walkway. The short girl walks on the right. '
        'Exactly three foreground people: 민준, 유나, 점원. Each appears once, with one head and one body.\n'
        'Character appearances for this frame (these outfits take precedence over sheet clothes and prose):\n'
        '민준: black hair.\n유나: red hair.\n점원: 1girl, apron.')
    assert hybrid.people_tags(['lead:1', 'extra:y'], actors) == [] and hybrid.people_tags([], actors) == ['no humans']
    # A panel scripted before prose is drawn from its tags as it was.
    assert hybrid.scene_prompt({**panel, 'prose': ''}, actors).startswith('walking, sharing umbrella, wide establishing view')
    # The MOSS-Image guide's tested negatives, without nsfw, lead the page's; repeats are dropped.
    assert pagelayout.NEGATIVE.startswith('worst quality, bad anatomy, watermark, jpeg artifact, ') and 'nsfw' not in pagelayout.NEGATIVE
    assert pagelayout.negative('a, b', ' b,c ,', '') == 'a, b, c'


def test_a_redraw_is_cut_back_where_its_faces_are_and_a_close_up_too_tall_keeps_its_eyes():
    # Live: a close-up drawn at 1536×640 for a 4.8:1 frame was cut at the centre, through the eyes.
    frame, drawn = (888, 185), (1536, 640)
    scaled, centred = hybrid.cover(drawn, frame)
    assert centred[1] == (scaled[1] - frame[1]) // 2
    # A face in the top of the drawing: the cut moves up just enough to hold it.
    _, box = hybrid.cover(drawn, frame, [(700, 60, 860, 200)])
    k = scaled[0] / drawn[0]
    assert box[1] <= 60 * k and box[3] >= 200 * k and box[3] - box[1] == frame[1]
    # A face taller than the cut keeps its top: brows and eyes.
    _, box = hybrid.cover(drawn, frame, [(600, 40, 1000, 620)])
    assert box[1] == int(40 * k)
    # Two faces wider than a too-narrow cut keep their middle.
    _, box = hybrid.cover((1024, 1024), (300, 1000), [(100, 100, 300, 300), (700, 100, 900, 300)])
    assert box[0] + 150 == round(500 * 1000 / 1024)


@pytest.mark.parametrize('shot', ['close_up', 'bust', 'cowboy', 'full_body'])
@pytest.mark.parametrize('faces', [
    [(600, 120, 640, 160)],  # one small figure
    [(560, 120, 640, 210), (760, 110, 860, 215)],  # a two-shot, the nearer face lower
    [(200, 300, 230, 330), (900, 100, 1000, 200)],  # a far small face low, a near one high
])
def test_a_frame_drawn_alone_is_cut_closer_only_while_every_figure_keeps_its_scripted_extent(shot, faces):
    # Property: the closer cut keeps, below each face's top, the shot's reach in that face's heights
    # (a full-body figure as tall as the proportion check accepts keeps its feet), and HEADROOM face
    # heights above the highest face. Live: a waist-up two-shot drawn at 1344×768 for a 518×295 frame
    # came back as small figures behind a potted plant, its nearest face 0.19 of the frame's height.
    drawn, frame = (1344, 768), (518, 295)
    size = hybrid.shot_size(f'1girl, {shot}, smile')
    assert size == (hybrid.SHOT_FACE[shot], hybrid.SHOT_REACH[shot])
    scaled, box = hybrid.cover(drawn, frame, faces, size)
    k = scaled[0] / drawn[0]
    assert box[3] - box[1] == frame[1] and k <= 1
    for x0, y0, x1, y1 in faces:
        assert box[0] <= x0 * k and x1 * k <= box[2]
        assert box[3] >= min((y0 + size[1] * (y1 - y0)) * k, scaled[1]) - 1
    tallest = max(f[3] - f[1] for f in faces)
    assert box[1] <= max(0, min(f[1] for f in faces) * k - hybrid.HEADROOM * tallest * k) + 1
    # The cut only ever moves closer than the plain cover, and never past the shot's share.
    assert k >= hybrid.cover(drawn, frame)[0][0] / drawn[0] - 1e-9
    assert tallest * k / frame[1] <= size[0] + .01


def test_a_full_body_figure_keeps_its_feet_and_a_bust_still_comes_closer():
    drawn, frame, face = (1344, 768), (518, 295), [(600, 120, 640, 160)]
    scaled, box = hybrid.cover(drawn, frame, face, hybrid.shot_size('full_body'))
    k = scaled[0] / drawn[0]
    assert box[3] / k >= 420  # feet 7.5 face heights below the face's top stay in the cut
    assert hybrid.SHOT_REACH['full_body'] == hybrid.HEADS_MAX
    # A waist-up two-shot still comes closer than the plain cover, as far as its waist allows.
    two = [(560, 120, 640, 210), (760, 110, 860, 215)]
    (sw, _), cut = hybrid.cover(drawn, frame, two, hybrid.shot_size('bust'))
    assert sw > hybrid.cover(drawn, frame, two)[0][0] * 1.5
    assert 105 * sw / drawn[0] / frame[1] == pytest.approx(1 / (hybrid.HEADROOM + hybrid.SHOT_REACH['bust']), abs=.01)
    # Never enlarged past the drawing's own pixels, nor so close that a face leaves the cut.
    big = hybrid.cover((1216, 832), (908, 623), [(300, 200, 360, 260)], hybrid.shot_size('close_up'))[0]
    assert big[0] <= 1216
    (aw, _), apart = hybrid.cover(drawn, frame, [(100, 300, 160, 360), (1180, 300, 1240, 360)], hybrid.shot_size('bust'))
    assert apart[0] <= 100 * aw / drawn[0] and 1240 * aw / drawn[0] <= apart[2]
    # A face already near the shot's size, a wide shot and a drawing without faces cut as before.
    near = [(560, 100, 700, 330)]
    assert hybrid.cover(drawn, frame, near, hybrid.shot_size('bust')) == hybrid.cover(drawn, frame, near)
    assert hybrid.shot_size('2girls, wide') is None
    assert hybrid.cover(drawn, frame, (), hybrid.shot_size('bust')) == hybrid.cover(drawn, frame)
    # A close-up is not mistaken for a tag that only contains its words.
    assert hybrid.shot_size('close_up_of_a_hand') is None and hybrid.shot_size('smile, close_up')[0] == 1 / 2


@pytest.mark.parametrize('shot', ['close_up', 'bust', 'cowboy'])
@pytest.mark.parametrize('tall', [40, 70, 110])
@pytest.mark.parametrize('face_top', [60, 300, 600])  # high in the drawing, mid, low (body runs off the bottom)
def test_a_lone_figure_drawn_alone_reaches_its_shots_face_size_unless_pixels_or_width_stop_it(shot, tall, face_top):
    # Property: below the face share, only the drawing's own pixels and the frame's width bound the
    # closer cut of one figure; the shot's body extent never stops it short (live: busts drawn alone
    # stayed at 0.22 to 0.25 of the frame against composed pages' 0.33 while the reach was longer).
    drawn, frame = (1344, 768), (518, 295)
    face = [(600, face_top, 600 + tall, face_top + tall)]
    share = hybrid.SHOT_FACE[shot]
    scaled, box = hybrid.cover(drawn, frame, face, hybrid.shot_size(shot))
    k, plain = scaled[0] / drawn[0], hybrid.cover(drawn, frame)[0][0] / drawn[0]
    expected = min(share * frame[1] / tall, 1.0, frame[0] / (2 * tall))
    assert k == pytest.approx(expected if expected > plain * hybrid.ZOOM_FROM else plain, abs=2 / drawn[0])
    assert box[1] <= face_top * k and (face_top + tall) * k <= box[3]


def test_a_frame_drawn_alone_names_the_pages_line_art_style_in_its_colour_mode():
    assert 'full-colour Japanese manga line art' in hybrid.frame_style('bust, smile')
    assert 'black-and-white Japanese manga line art' in hybrid.frame_style('monochrome, greyscale, bust')
    # Worded with "page" and "panels", a solo close-up came back with inset panels (live).
    assert 'page' not in hybrid.FRAME_STYLE and 'panel' not in hybrid.FRAME_STYLE
    assert {'painterly', 'photorealistic', 'blurry background'} <= set(hybrid.FRAME_STYLE_NEGATIVE.split(', '))


def test_a_redraw_start_repeats_the_inside_of_its_frames_ink_outline_not_the_outline():
    # Live: a scaffold frame's 6 px border, anti-aliased on its outer column, repeated into black
    # bars beside it; MOSS drew them as pillars and the cut kept them.
    frame = Image.new("RGB", (906, 436), (146, 146, 146))
    ImageDraw.Draw(frame).rectangle((0, 0, 905, 435), outline=(0, 0, 0), width=6)
    frame.paste((120, 120, 120), (905, 0, 906, 436))  # the soft outer column
    a = np.asarray(hybrid.pad(frame, (1536, 640))).mean(axis=2)
    assert a[:, :90].mean() > 140 and a[:, -90:].mean() > 140
    scaled, box = hybrid.cover((1536, 640), frame.size)
    back = np.asarray(Image.fromarray(a.astype(np.uint8)).resize(scaled).crop(box))
    assert back[:, :3].mean() < 60, "the outline itself stays where the cut takes the frame back"
    # A dark scene is not an outline: its edge is repeated as before.
    night = Image.new("RGB", (906, 436), (10, 10, 30))
    assert np.asarray(hybrid.pad(night, (1536, 640)))[:, :90].max() < 40


def test_crop_contains_associated_head_and_working_size_fits_budget():
    box = hybrid.crop_box((50, 80, 120, 300), [((62, 38, 108, 92), .9)], (180, 320))
    assert box[0] < 50 and box[1] < 38 and box[2] > 120 and box[3] > 300
    assert hybrid.working_size(box) in hybrid.BUCKETS


def test_a_frame_or_person_is_drawn_at_the_nearest_sdxl_size_and_cut_to_its_shape_not_stretched():
    # A 3.6:1 strip frame (live: drawn at 976×272 and stretched) is drawn at 1536×640 and cut.
    frame = (976, 272)
    drawn = hybrid.buckets(frame)[0]
    assert drawn == (1536, 640)
    scaled, box = hybrid.cover(drawn, frame)
    assert abs(scaled[0] / scaled[1] - drawn[0] / drawn[1]) < 2 / scaled[1]
    assert (box[2] - box[0], box[3] - box[1]) == frame and 0 <= box[1] and box[3] <= scaled[1]
    # The init picture sits where the cut takes it back out: same content, margins its edges.
    strip = Image.new("RGB", frame, "white")
    strip.paste((200, 0, 0), (0, 0, frame[0] // 2, frame[1]))
    padded = hybrid.pad(strip, drawn)
    assert padded.size == drawn
    back = padded.resize(scaled).crop(box)
    assert back.getpixel((10, frame[1] // 2))[0] > 150 and back.getpixel((frame[0] - 10, frame[1] // 2)) == (255, 255, 255)
    # A 6.7:1 person crop (live: corrected at 304×2048) grows to 640×1536's shape, in its frame.
    person = (100, 50, 160, 452)
    grown = hybrid.bucket_box(person, (0, 0, 400, 600), (0, 0, 1024, 1440))
    assert grown[0] <= 100 and grown[1] <= 50 and grown[2] >= 160 and grown[3] >= 452
    assert grown[2] <= 400 and grown[3] <= 600
    assert abs((grown[2] - grown[0]) / (grown[3] - grown[1]) - 640 / 1536) < .01
    # Where the frame cannot hold that shape, the page does.
    wide = hybrid.bucket_box((0, 0, 1000, 200), (0, 0, 1000, 200), (0, 0, 1024, 1440))
    assert wide[3] - wide[1] >= 1000 * 640 // 1536 and wide[0] == 0


def test_overlapping_body_boxes_do_not_share_the_same_head():
    bodies = [((0, 0, 100, 200), .9), ((70, 0, 150, 200), .9)]
    face = ((75, 10, 140, 70), .9)
    assert hybrid.face_owners(bodies, [face]) == [[], [face]]
    with pytest.raises(hybrid.Review, match='extra or duplicated heads'):
        hybrid.face_owners(bodies, [face, ((20, 10, 55, 50), .9), ((85, 60, 125, 100), .8)])


def test_faceless_head_protection_comes_from_the_person_mask():
    mask = Image.new("L", (100, 300));ImageDraw.Draw(mask).rectangle((25, 20, 75, 290), fill=255)
    box, source = hybrid.head_region(mask, [])
    assert source == "person_mask" and box[0] == 25 and box[1] == 20 and box[3] > 90


def test_a_face_the_pose_outlines_is_protected_brows_to_jaw_leaving_its_hair_for_a_balloon():
    # live: a close-up's face box (with bangs and braids) filled its frame; the outline did not
    mask = Image.new('L', (338, 390));ImageDraw.Draw(mask).rectangle((40, 60, 338, 390), fill=255)
    face = ((48, 70, 334, 328), .93)
    pose = np.zeros((133, 2));scores = np.zeros(133)
    xs, ys = np.meshgrid(np.linspace(92, 282, 17), np.linspace(156, 286, 4))
    pose[hybrid.FACE_LANDMARKS] = np.c_[xs.ravel(), ys.ravel()];scores[hybrid.FACE_LANDMARKS] = 4.4
    box, source = hybrid.head_region(mask, [face], pose, scores)
    assert source == 'face' and box == (92, 156, 282, 286)
    scores[hybrid.FACE_LANDMARKS][:40] = 0  # a face turned away: too few points outline it
    assert hybrid.head_region(mask, [face], pose, scores) == ((48, 70, 334, 328), 'face')


def test_verified_head_landmarks_do_not_turn_a_cropped_faceless_torso_into_a_head():
    mask = Image.new('L', (120, 300));ImageDraw.Draw(mask).rectangle((10, 0, 110, 290), fill=255)
    pose = np.zeros((133, 2));scores = np.zeros(133)
    for k, point in enumerate([(60, 20), (50, 8), (70, 8), (40, 12), (80, 12)]):
        pose[k] = point;scores[k] = 4
    box, source = hybrid.head_region(mask, [], pose, scores)
    assert source == 'pose_head' and box[0] < 40 and box[2] > 80 and 45 < box[3] < 90
    scores[:] = 0
    assert hybrid.head_region(mask, [], pose, scores)[1] == 'person_mask'


def test_faceless_head_seed_tracks_the_pose_instead_of_the_body_centre():
    points = np.zeros((133, 2));scores = np.zeros(133)
    for k, xy in {0: (20, 12), 1: (15, 8), 2: (25, 8), 5: (30, 45), 6: (70, 45), 11: (30, 90), 12: (70, 90)}.items():
        points[k] = xy;scores[k] = 4
    positive, negative = hybrid.seeds((0, 0, 100, 100), [], points, scores, [], (0, 0, 100, 100))
    assert positive[1][0] == 20 and positive[1][1] < 12 and not negative
    assert positive[0] == (50, 45)  # the shoulders seed the torso; the hips a desk may hide do not
    scores[:5] = .9
    with pytest.raises(hybrid.Review, match='reliable head'):
        hybrid.seeds((0, 0, 100, 100), [], points, scores, [], (0, 0, 100, 100))
    scores[3] = 4  # seen from behind: one ear
    positive, _ = hybrid.seeds((0, 0, 100, 100), [], points, scores, [], (0, 0, 100, 100))
    assert positive == [(50, 45), tuple(points[3])]


def test_occluded_shoulders_can_use_one_verified_torso_point_and_a_detected_head():
    points = np.zeros((133, 2));scores = np.zeros(133)
    points[12] = (45, 90);scores[12] = 4
    positive, _ = hybrid.seeds((0, 0, 100, 100), [((30, 5, 65, 35), .9)], points, scores, [], (0, 0, 100, 100))
    assert positive == [(45, 90), (47.5, 20)]
    scores[:] = .9
    with pytest.raises(hybrid.Review, match='torso'):
        hybrid.seeds((0, 0, 100, 100), [], points, scores, [], (0, 0, 100, 100))


def test_a_close_up_cut_off_at_the_frame_edge_is_seeded_from_its_head_only():
    # Live: a close-up's shoulders lay below the frame; pose put them on the bottom border line,
    # and that seed pulled the mask to the border instead of the girl.
    points = np.zeros((133, 2));scores = np.zeros(133)
    points[5], points[6] = (30, 99), (70, 99);scores[5] = scores[6] = 4
    positive, _ = hybrid.seeds((0, 0, 100, 100), [((30, 20, 70, 60), .9)], points, scores, [], (0, 0, 100, 100))
    assert positive == [(50, 40)]
    with pytest.raises(hybrid.Review, match='torso'):  # with no head to seed it is still refused
        hybrid.seeds((0, 0, 100, 100), [], points, scores, [], (0, 0, 100, 100))


def test_a_crop_whose_mask_runs_off_a_side_inside_the_frame_grows_to_that_frame_edge():
    # Live, page 9: the body box stopped 124 px above the frame's bottom, his sweater ran on, and the
    # correction's blue ended in a seam at the crop's bottom edge.
    mask = np.zeros((594, 248), bool)
    mask[300:, 20:230] = True
    assert hybrid.reach(mask, [-6, 92, 242, 686], (237, 810)) == [-6, 92, 242, 810]
    # At the frame's own edge there is nothing more to show; a mask clear of the edges stays as it is.
    assert hybrid.reach(mask, [-6, 92, 242, 810], (237, 810)) == [-6, 92, 242, 810]
    inside = np.zeros((594, 248), bool)
    inside[100:500, 40:200] = True
    assert hybrid.reach(inside, [-6, 92, 242, 686], (237, 810)) == [-6, 92, 242, 686]
    # A sliver under MASK_REACH of the side (a stray strand) does not grow it.
    stray = np.zeros((594, 248), bool)
    stray[-1, :int(248 * hybrid.MASK_REACH) - 1] = True
    assert hybrid.reach(stray, [10, 92, 242, 686], (237, 810)) == [10, 92, 242, 686]


def test_a_frame_showing_only_the_top_of_a_head_is_refused_but_a_head_cut_at_the_top_is_not():
    size = (894, 205)
    # Live, page 10: only the boy's hair, its face box 360 by 60 at the frame's bottom.
    with pytest.raises(hybrid.Review, match='only the top of a head'):
        hybrid.cut_heads([((401, 145, 762, 205), .64)], size)
    hybrid.cut_heads([((450, 20, 700, 205), .64)], size)  # most of a face (0.74), at the bottom
    # Live, page 2: the boy's chin above the book he holds out, a scripted hand close-up.
    hybrid.cut_heads([((0, 0, 245, 64), .5)], (295, 359))
    hybrid.cut_heads([((100, 0, 700, 205), .9)], size)  # an eye strip: cut at the top and bottom
    hybrid.cut_heads([((0, 40, 60, 200), .9)], size)  # half a face at the side keeps an eye
    hybrid.cut_heads([((400, 60, 500, 160), .9)], size)  # uncut


def test_a_close_up_whose_body_reaches_below_the_frame_is_seeded_from_its_head():
    # Live, page 9: the boy's face filled a short wide frame, his shoulders below it scored unreliable.
    points = np.zeros((133, 2));scores = np.zeros(133)
    face = ((560, 38, 812, 335), .93)
    positive, _ = hybrid.seeds((550, 40, 900, 452), [face], points, scores, [], (500, 0, 903, 454))
    assert positive == [(686, 186.5)]
    with pytest.raises(hybrid.Review, match='torso'):  # a body ending inside the frame still needs one
        hybrid.seeds((550, 40, 900, 380), [face], points, scores, [], (500, 0, 903, 454))
    # Live, page 10: the face reached the frame's bottom while the weak body box stopped above the chin.
    chin = ((71, 19, 442, 346), .75)
    positive, _ = hybrid.seeds((92, 166, 459, 304), [chin], points, scores, [], (0, 0, 894, 351))
    assert positive == [(256.5, 182.5)]


def test_a_bust_meeting_the_frames_bottom_is_seeded_on_what_the_frame_shows_not_its_grown_crop():
    # Live, page 10: a bust in a 894×306 frame passed validation, then was refused ("no reliable
    # torso landmark") when seeded again on its correction crop, grown to 1344×768's shape past the
    # frame's bottom. The recipe seeds on the frame-bound crop (crop_box) both times.
    points = np.zeros((133, 2));scores = np.zeros(133)
    for k, (x, y) in {5: (532, 304), 6: (389, 304), 11: (507, 306), 12: (403, 306)}.items():
        points[k] = (x, y);scores[k] = 4  # reliable, but on the frame's bottom edge: not shown
    body, face, size, frame = (312, 165, 609, 302), ((324, 63, 603, 306), .92), (894, 306), (64, 346, 958, 652)
    shown = hybrid.crop_box(body, [face], size)
    positive, _ = hybrid.seeds(body, [face], points, scores, [], shown)
    assert positive == [(463.5, 184.5)]
    grown = hybrid.bucket_box([shown[0] + frame[0], shown[1] + frame[1], shown[2] + frame[0], shown[3] + frame[1]], frame, (0, 0, 1024, 1440))
    assert grown[3] > frame[3], "the correction crop runs past the frame, so it cannot judge what the frame shows"


def test_a_close_up_whose_edge_landmarks_lie_just_past_its_body_box_is_seeded_from_its_head():
    # Live, fresh page 3: a two-shot girl's shoulders scored just unreliable; her reliable hips lay
    # on the frame's bottom edge, 3 px below a body box that stopped 8 px short of it.
    points = np.zeros((133, 2));scores = np.zeros(133)
    points[11], points[12] = (342, 247), (172, 247);scores[11] = scores[12] = 3.5
    face = ((152, 2, 357, 178), .93)
    positive, _ = hybrid.seeds((24, 30, 497, 244), [face], points, scores, [], (0, 0, 554, 252))
    assert positive == [(254.5, 90)]
    points[11], points[12] = (342, 200), (172, 200)  # just past the box, but shown: not where the frame ends
    with pytest.raises(hybrid.Review, match='torso'):
        hybrid.seeds((24, 30, 497, 198), [face], points, scores, [], (0, 0, 554, 252))


def test_a_distant_figure_without_landmarks_is_seeded_from_its_body_box():
    # Live: a wide shot's girl, 73 × 187 px in a 935 px frame, had no reliable landmark or face.
    points, scores = np.zeros((133, 2)), np.zeros(133)
    body = (465, 656, 538, 843)
    assert hybrid.distant(body, (935, 935)) and not hybrid.distant((0, 0, 400, 700), (935, 935))
    positive, _ = hybrid.seeds(body, [], points, scores, [], (400, 600, 600, 900), far=True)
    assert positive == [(501.5, 749.5)]
    with pytest.raises(hybrid.Review, match='torso'):  # the same figure near the camera is still refused
        hybrid.seeds(body, [], points, scores, [], (400, 600, 600, 900))


def test_a_person_drawn_over_heads_max_tall_is_off_model_and_one_without_ankles_is_not_measured():
    # Fifth run, page 4's first frame: a boy with a broom, face box 91 px, his foot 785 px below its top.
    points, scores = np.zeros((133, 2)), np.zeros(133)
    face = [((470, 91, 560, 182), .9)]
    assert hybrid.heads_tall(face, points, scores, (900, 900)) is None  # no ankle: a bust or a seated figure
    points[15], scores[15] = (500, 860), 4
    points[20], scores[20] = (505, 876), 4  # a heel below the ankle is the lowest foot point
    assert hybrid.heads_tall(face, points, scores, (900, 900)) == pytest.approx(785 / 91)
    with pytest.raises(hybrid.Review, match='8.6 heads tall'):
        hybrid.proportion(face, points, scores, (900, 900))
    assert hybrid.heads_tall(face, points, scores, (900, 850)) is None  # the ankle past the frame is not shown
    assert hybrid.heads_tall([], points, scores, (900, 900)) is None
    points[15], points[20] = (500, 700), (505, 710)  # 6.8 face heights: the leads' usual standing figure
    hybrid.proportion(face, points, scores, (900, 900))


def test_a_near_body_part_close_up_is_a_fragment_left_out_of_assignment():
    # Live: a close-up of her feet on tiptoe, legs only, no face or torso landmark in the frame.
    points, scores = np.zeros((133, 2)), np.zeros(133)
    legs = (200, 0, 470, 330)
    assert hybrid.fragment(legs, [], points, scores)
    assert not hybrid.fragment(legs, [], points, scores, far=True)  # a distant figure is seeded instead
    assert not hybrid.fragment(legs, [((300, 10, 360, 70), .9)], points, scores)
    points[5], scores[5] = (300, 40), 5  # one reliable shoulder: a torso to seed, not a fragment
    assert not hybrid.fragment(legs, [], points, scores)
    cast = {'lead:1': 'brown hair, green eyes', 'lead:2': 'black hair, red eyes'}
    assert hybrid.assign([], {'lead:1': cast['lead:1']}, fragments=1) == []
    assert hybrid.assign([{'black_hair', 'red_eyes'}], cast, fragments=1) == ['lead:2']
    with pytest.raises(hybrid.Review, match='count'):
        hybrid.assign([], cast, fragments=1)


def test_staging_uses_verified_masked_people_when_a_faceless_lead_has_no_face_detection():
    from studio.comic import staging
    from studio.comic.models import Panel, rect

    panel = Panel(order=0, polygon=rect(0, 0, 1, 1), leads=[1, 2], image_id=1, render_size=(100, 100))
    rec = {'size': [100, 100], 'faces': [], 'bodies': [], 'errors': {}, 'identified_people': [
        {'identified': 'lead:1', 'box': [.1, .1, .3, .3]}, {'identified': 'lead:2', 'box': [.7, .1, .9, .3]}]}
    assert staging.check(panel, ['lead:2', 'lead:1'], rec, [], {})['status'] == 'staged'
    assert staging.check(panel, ['lead:1', 'lead:2'], rec, [], {})['status'] == 'reversed'
    rec['identified_people'][1]['identified'] = 'lead:1'
    assert staging.check(panel, ['lead:2', 'lead:1'], rec, [], {})['status'] == 'unverified'


def test_explicit_adapter_version_requires_its_managed_model_file(tmp_path):
    from pydantic import ValidationError
    from studio.pipelines.anima_base import SnapRef
    from studio.pipelines.base import ArtifactRef

    ref = tmp_path / "ref.png";Image.new("RGB", (64, 96)).save(ref)
    context = {"artifacts": lambda _: ArtifactRef("image", ref, 64, 96), "models_dir": tmp_path / "models"}
    request = {"images": [1], "version": "v2a-pre2"}
    with pytest.raises(ValidationError, match="missing"):
        SnapRef.model_validate(request, context=context)
    path = context['models_dir'] / 'controlnet/snapref-v2a-pre2/snapref_v2a_pre2.safetensors'
    path.parent.mkdir(parents=True);path.write_bytes(b"synthetic; engine checksum validation remains required")
    assert SnapRef.model_validate(request, context=context)._adapter == path
    with pytest.raises(ValidationError):
        SnapRef.model_validate({**request, "version": "../../arbitrary"}, context=context)


def test_mask_rejects_road_selection_missed_head_and_neighbour():
    mask = Image.new("L", (100, 100));ImageDraw.Draw(mask).rectangle((30, 10, 70, 95), fill=255)
    hybrid.validate_mask(mask, [(50, 20), (50, 80)], [(90, 50)])
    for positive, negative in [([(10, 20)], []), ([(50, 20)], [(40, 60)])]:
        with pytest.raises(hybrid.Review):hybrid.validate_mask(mask, positive, negative)
    with pytest.raises(hybrid.Review):hybrid.validate_mask(Image.new("L", (100, 100), 255), [(50, 50)], [])


def test_a_whole_figure_mask_is_the_largest_candidate_holding_the_points_within_the_cover():
    from studio.engine.sam import Point, pick_whole

    face, figure, page = (np.zeros((100, 100), bool) for _ in range(3))
    face[10:30, 40:60] = figure[10:95, 30:70] = page[:, :] = True
    page[95:, :] = False  # background swallowed with the figure, 95% of the image
    points = [Point(50, 20, True), Point(50, 25, True), Point(90, 50, False)]
    # SAM scores the pale face best; the whole figure is the one to keep.
    assert (pick_whole([face, figure, page], [.9, .2, .5], points, hybrid.MASK_COVER[1]) == figure).all()
    speckled = figure.copy();speckled[50:53, 5:8] = True  # a loose speck no seed is in goes
    assert (pick_whole([face, speckled], [.9, .2], points, hybrid.MASK_COVER[1]) == figure).all()
    # Without a fitting candidate the best-scored one goes to the caller's own checks.
    assert pick_whole([face, page], [.9, .5], [Point(50, 90, True)], hybrid.MASK_COVER[1]) is face


def balloon():
    image = Image.new("RGB", (400, 500), (160, 180, 190));draw = ImageDraw.Draw(image)
    draw.ellipse((25, 25, 180, 200), fill="white", outline="black", width=3)
    for y in (60, 90, 120):
        for x in (60, 90, 120):draw.rectangle((x, y, x + 10, y + 15), fill="black")
    draw.rectangle((250, 50, 370, 200), fill="white", outline="black", width=3)
    return image


def test_balloon_cleanup_detects_text_but_preserves_plain_white_window():
    mask = hybrid.balloon_mask(balloon(), Image.new("L", (400, 500)))
    assert mask.getpixel((100, 100)) == 255 and mask.getpixel((300, 100)) == 0
    assert mask.getpixel((25, 100)) == 255


def test_white_window_reflections_are_not_black_text_and_person_details_are_preserved():
    image = balloon();draw = ImageDraw.Draw(image)
    for y in range(70, 180, 20):draw.rectangle((270, y, 330, y + 5), fill=(210, 215, 220))
    protected = Image.new("L", image.size);ImageDraw.Draw(protected).rectangle((10, 10, 200, 220), fill=255)
    assert hybrid.balloon_mask(image, protected).getbbox() is None


def test_page_gutters_cut_off_by_a_bleeding_frame_are_not_a_balloon():
    # Live: the top frame bled to three edges; the lower tiers' white gutters and margin, framing
    # two panels with a person in each, were taken for one balloon touching both people.
    image = Image.new("RGB", (400, 500), "white");draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, 399, 360), fill=(160, 180, 190), outline="black", width=3)  # bleeds top, left, right
    protected = Image.new("L", image.size)
    for x0 in (20, 210):
        draw.rectangle((x0, 380, x0 + 170, 485), fill=(160, 180, 190), outline="black", width=3)
        for x in range(x0 + 30, x0 + 150, 12):draw.line((x, 395, x, 470), fill="black", width=3)  # drawn art
        ImageDraw.Draw(protected).rectangle((x0 + 20, 390, x0 + 150, 480), fill=255)
    assert hybrid.balloon_mask(image, protected).getbbox() is None
    draw.ellipse((60, 60, 200, 200), fill="white", outline="black", width=3)  # a balloon in the bled frame
    for x in (90, 120, 150):draw.rectangle((x, 120, x + 10, 140), fill="black")
    assert hybrid.balloon_mask(image, protected).getpixel((130, 100)) == 255


def test_cleanup_that_would_touch_a_person_requires_review():
    protected = Image.new("L", (400, 500));ImageDraw.Draw(protected).rectangle((100, 100, 200, 220), fill=255)
    with pytest.raises(hybrid.Review, match="protected person"):
        hybrid.balloon_mask(balloon(), protected)


def test_resampling_and_feather_stay_inside_original_page_mask():
    original = Image.new("RGB", (100, 100), "blue");mask = Image.new("L", (64, 80))
    ImageDraw.Draw(mask).ellipse((10, 10, 45, 65), fill=255)
    result = hybrid.paste(original, Image.new("RGB", (64, 80), "red"), mask, (20, 15, 70, 85))
    field = Image.new("L", original.size);field.paste(mask.resize((50, 70), Image.Resampling.NEAREST), (20, 15))
    off = np.asarray(field) == 0
    assert np.array_equal(np.asarray(original)[off], np.asarray(result)[off])
    assert not np.array_equal(np.asarray(original), np.asarray(result))


def test_managed_steps_validate_kinds_bounds_and_unchanged_background(tmp_path):
    from types import SimpleNamespace
    from pydantic import ValidationError
    from studio.pipelines.base import ArtifactRef
    from studio.pipelines.hybrid import CropRequest, MaskRequest, CompositeRequest, HybridCrop, HybridMask, HybridComposite

    refs = {}
    def keep(id, im, kind='image'):
        path = tmp_path / f'{id}.png';im.save(path)
        refs[id] = ArtifactRef(kind, path, *im.size)
    keep(1, Image.new('RGB', (100, 100), 'blue'))
    context = {'artifacts': refs.get}
    crop = CropRequest.model_validate({'source': 1, 'box': [10, 10, 90, 90], 'resize': False}, context=context)
    keep(2, HybridCrop().run(crop, None)[0].image)
    mask = MaskRequest.model_validate({'source': 2, 'polygons': [[(20, 20), (60, 20), (60, 60), (20, 60)]]}, context=context)
    keep(3, HybridMask().run(mask, None)[0].image, 'mask')
    corrected = Image.new('RGB', (80, 80), 'blue');corrected.paste('red', (20, 20, 61, 61));keep(4, corrected)
    body = {'source': 1, 'pieces': [{'before': 2, 'corrected': 4, 'mask': 3, 'box': [10, 10, 90, 90]}]}
    req = CompositeRequest.model_validate(body, context=context)
    ctx = SimpleNamespace(check_cancel=lambda: None)
    [out] = HybridComposite().run(req, ctx)
    assert out.parents == [1, 4, 3] and out.params['outside_masks_changed_pixels'] == 0
    assert out.image.getpixel((0, 0)) == (0, 0, 255)
    corrected.putpixel((0, 0), (255, 0, 0));keep(4, corrected)
    with pytest.raises(hybrid.Review, match='outside its mask'):
        HybridComposite().run(req, ctx)
    for body in ({'source': 3, 'box': [0, 0, 20, 20]}, {'source': 1, 'box': [-1, 0, 20, 20]}):
        with pytest.raises(ValidationError):CropRequest.model_validate(body, context=context)
    with pytest.raises(ValidationError):
        MaskRequest.model_validate({'source': 1, 'polygons': [[(0, 0), (100, 0), (0, 20)]]}, context=context)


def test_full_frame_redraw_composite_verifies_pixels_outside_the_frame(tmp_path,monkeypatch):
    from types import SimpleNamespace
    from studio.pipelines.base import ArtifactRef
    from studio.pipelines.hybrid import CompositeRequest,HybridComposite

    refs={}
    for id,im,kind in [(1,Image.new('RGB',(100,120),'blue'),'image'),
                       (2,Image.new('RGB',(40,50),'blue'),'image'),
                       (3,Image.new('RGB',(40,50),'red'),'image'),
                       (4,Image.new('L',(40,50),255),'mask')]:
        path=tmp_path/f'{id}.png';im.save(path)
        refs[id]=ArtifactRef(kind,path,*im.size)
    req=CompositeRequest.model_validate({'source':1,'pieces':[{'before':2,'corrected':3,'mask':4,'box':[30,40,70,90]}]},
                                        context={'artifacts':refs.get})
    ctx=SimpleNamespace(check_cancel=lambda:None)
    [out]=HybridComposite().run(req,ctx)
    assert out.image.getpixel((45,60))==(255,0,0)
    off=np.ones((120,100),dtype=bool);off[40:90,30:70]=False
    assert np.all(np.asarray(out.image)[off]==[0,0,255])
    assert out.params['outside_masks_changed_pixels']==0
    paste=hybrid.paste
    def changed(*args,**kwargs):
        page=paste(*args,**kwargs);page.putpixel((0,0),(255,0,0));return page
    monkeypatch.setattr(hybrid,'paste',changed)
    with pytest.raises(hybrid.Review,match='page composite changed pixels outside'):
        HybridComposite().run(req,ctx)


@pytest.mark.parametrize('page_seed',[0,7,2**32-1])
@pytest.mark.parametrize('candidate',['missing','valid','extra_heads','latest','not_the_cast'])
def test_changed_redraw_request_replaces_stale_attempt_receipts(monkeypatch,page_seed,candidate):
    from types import SimpleNamespace
    from studio.recipes.hybrid import Actor,ComicHybrid,HybridRequest,Panel

    detected=[((25,20,150,280),.9)]
    points=np.zeros((1,133,2));scores=np.zeros((1,133));pose_calls=[]
    for k,xy in {0:(75,30),1:(65,25),2:(85,25),5:(50,80),6:(120,80),11:(50,200),12:(120,200)}.items():
        points[0,k]=xy;scores[0,k]=4
    def raw(im,boxes):
        pose_calls.append(im.size);return points,scores,np.asarray(boxes)
    recipe=ComicHybrid(None,SimpleNamespace(detect=lambda im:[]),SimpleNamespace(persons=lambda im:detected,raw=raw),
                       SimpleNamespace(release=lambda:None),None)
    req=HybridRequest.model_construct(episode_id='synthetic',run_id='new-run',
        image={'prompt':'TOP RIGHT PANEL: classroom. Exactly one foreground person.','seed':page_seed},
        actors={'lead:1':Actor(name='Lead',tags='short hair')},
        panels=[Panel(id='p',cast=['lead:1'],description='classroom')],style='ink')
    record={'attempts':[{'attempt':0,'artifact':1,'source':1,'detected_bodies':[],'detected_faces':[]},
                        {'attempt':1,'artifact':99,'source':98,'seconds':999,'detected_bodies':[],
                         'detected_faces':[],'review':'stale failure'},
                        {'attempt':2,'artifact':97,'seconds':998}]}
    expected_init=1
    if candidate!='missing':record['attempts'][1]['detected_bodies']=detected
    if candidate=='extra_heads':record['attempts'][1]['detected_faces']=[((30,25,70,60),.9),((80,25,110,60),.9)]
    if candidate=='not_the_cast':record['attempts'][1]['failed']='cast'  # its people passed, then failed identification
    if candidate in ('valid','latest'):expected_init=98
    if candidate=='latest':
        record['attempts'][2].update(source=96,detected_bodies=detected,detected_faces=[]);expected_init=96
    steps=[]
    outputs={'comic.hybrid_crop':2,'t2i.moss':3,'comic.page_cut':4,'comic.hybrid_mask':5,'comic.hybrid_composite':6}
    def step(req,ctx,key,name,request,span=(0,1),duration=None):
        if duration is not None:duration['seconds']=12.5
        steps.append((key,request));return [outputs[name]]
    monkeypatch.setattr(recipe,'_step',step)
    monkeypatch.setattr(recipe,'_image',lambda ctx,id:Image.new('RGB',(300,400),'grey'))
    monkeypatch.setattr(recipe,'_progress',lambda *args,**kwargs:None)
    ctx=SimpleNamespace(engine=SimpleNamespace(lend_if_cheap=lambda:None))
    accept=lambda source,cut,bodies,owned,keypoints,scores:bodies
    source,bodies=recipe._frame_people(req,ctx,0,(20,30,220,330),1,{},record,accept)
    assert source==6 and len(bodies)==1 and len(record['attempts'])==2
    receipt=record['attempts'][1]
    assert receipt['artifact']==3 and receipt['source']==6 and receipt['seconds']==12.5
    assert receipt['detected_bodies']==detected and receipt['detected_faces']==[] and 'review' not in receipt
    assert [key for key,_ in steps if key.startswith('redraw:')]==['redraw:0:1']
    request=next(body for key,body in steps if key.startswith('redraw:'))
    assert record['init_source']==expected_init
    # A saved drawing (or, with no requested frames, the frame as drawn) is the redraw's start.
    assert request['init']==outputs['comic.hybrid_crop'] and request['strength']==hybrid.REDRAW_STRENGTH
    assert next(body for key,body in steps if key=='redraw-init:0')['source']==expected_init
    assert 0<=request['seed']<2**32
    assert request['seed'] not in {(page_seed+i)%2**32 for i in (0,1,2)}
    steps.clear()
    recipe._frame_people(req,ctx,0,(20,30,220,330),1,{},record,accept)
    assert next(body for key,body in steps if key.startswith('redraw:'))==request
    assert next(body for key,body in steps if key=='redraw-init:0')['source']==expected_init
    assert len(pose_calls)==1 and receipt['pose_scores']==scores.tolist()


def test_a_frame_whose_people_pass_but_are_not_the_cast_is_redrawn(monkeypatch):
    from types import SimpleNamespace
    from studio.recipes.hybrid import Actor,ComicHybrid,HybridRequest,Panel

    detected=[((25,20,150,280),.9)]
    points=np.zeros((1,133,2));scores=np.zeros((1,133))
    for k,xy in {0:(75,30),1:(65,25),2:(85,25),5:(50,80),6:(120,80),11:(50,200),12:(120,200)}.items():
        points[0,k]=xy;scores[0,k]=4
    recipe=ComicHybrid(None,SimpleNamespace(detect=lambda im:[]),
                       SimpleNamespace(persons=lambda im:detected,raw=lambda im,boxes:(points,scores,np.asarray(boxes))),
                       SimpleNamespace(release=lambda:None),None)
    req=HybridRequest.model_construct(episode_id='synthetic',run_id='run',image={'prompt':'TOP RIGHT PANEL: classroom.','seed':0},
        actors={'lead:1':Actor(name='Lead',tags='short hair')},
        panels=[Panel(id='p',cast=['lead:1'],description='classroom')],style='ink')
    outputs={'comic.hybrid_crop':2,'t2i.moss':3,'comic.page_cut':4,'comic.hybrid_mask':5,'comic.hybrid_composite':6}
    monkeypatch.setattr(recipe,'_step',lambda req,ctx,key,name,request,span=(0,1),duration=None:[outputs[name]])
    monkeypatch.setattr(recipe,'_image',lambda ctx,id:Image.new('RGB',(300,400),'grey'))
    monkeypatch.setattr(recipe,'_progress',lambda *args,**kwargs:None)
    ctx=SimpleNamespace(engine=SimpleNamespace(lend_if_cheap=lambda:None))
    tried=[]
    def accept(source,cut,bodies,owned,keypoints,scores):
        tried.append(source)
        if source==1:raise hybrid.Review("the masked person's tags do not uniquely identify one scripted character")
        return 'identified'
    record={}
    assert recipe._frame_people(req,ctx,0,(20,30,220,330),1,{},record,accept)==(6,'identified')
    assert tried==[1,6]
    first,second=record['attempts']
    assert first['failed']=='cast' and 'uniquely identify' in first['review']
    assert 'failed' not in second and 'review' not in second
    def never(*args):raise hybrid.Review('two detected people identify as the same character')
    with pytest.raises(hybrid.Review,match=f'TOP RIGHT PANEL: two detected people identify as the same character after {hybrid.FRAME_REDRAWS} frame redraws'):
        recipe._frame_people(req,ctx,0,(20,30,220,330),1,{},{},never)
    # Drawn nine face heights tall, the first drawing is off model: redrawn, and marked as one whose
    # people were not the cast, so it never starts a later redraw (the not_the_cast case above).
    recipe.faces=SimpleNamespace(detect=lambda im:[((60,20,90,50),.9)])
    feet=iter([290,200])
    def raw(im,boxes):
        posed=points.copy();posed[0,15]=(80,next(feet));scores[0,15]=4
        return posed,scores,np.asarray(boxes)
    recipe.bodies=SimpleNamespace(persons=lambda im:detected,raw=raw)
    tried.clear();record={}
    assert recipe._frame_people(req,ctx,0,(20,30,220,330),1,{},record,accept)==(6,'identified')
    first,second=record['attempts']
    assert tried==[6] and first['failed']=='cast' and '9.0 heads tall' in first['review']
    assert record['init_source']==1 and 'failed' not in second


def test_a_frame_drawn_as_two_pictures_with_its_people_apart_is_divided():
    image=Image.new('RGB',(400,200),'white')
    ImageDraw.Draw(image).rectangle((198,0,203,199),fill='black')
    with pytest.raises(hybrid.Review,match='inner border line at 50% of its width, with people on both sides'):
        hybrid.inner_border(image,[(20,10,180,190),(190,10,380,190)])  # an arm reaching past the line
    hybrid.inner_border(image,[(20,10,120,190),(60,10,190,190)])  # a shelf's edge beside both people
    image.putpixel((200,100),(255,255,255))
    ImageDraw.Draw(image).rectangle((198,80,203,90),fill='white')  # crossed by something: drawn art
    hybrid.inner_border(image,[(20,10,180,190),(210,10,380,190)])


def test_a_frame_drawn_alone_is_divided_only_by_a_line_crossing_its_whole_drawing():
    # A 600 x 300 drawing cut at 2x to a 1200 x 200 strip: the cut keeps drawing rows 100 to 200.
    drawing=Image.new('RGB',(600,300),'white')
    ImageDraw.Draw(drawing).rectangle((298,60,302,240),fill='black')  # a mullion ending at sill and ledge
    (sw,sh),box=hybrid.cover((600,300),(1200,200));k=sw/600
    assert (sw,sh)==(1200,600) and box==(0,200,1200,400)
    cut=drawing.resize((sw,sh)).crop(box)
    people=[(100,20,500,200),(700,20,1100,200)]  # in the strip, left and right of the mullion
    with pytest.raises(hybrid.Review,match='inner border'):
        hybrid.inner_border(cut,people)  # within the strip it runs unbroken
    hybrid.inner_border(cut,people,(drawing,k,box))
    ImageDraw.Draw(drawing).rectangle((298,0,302,299),fill='black')  # two pictures: divided edge to edge
    with pytest.raises(hybrid.Review,match='inner border line at 50% of its width'):
        hybrid.inner_border(cut,people,(drawing,k,box))


def test_hybrid_receipts_resume_without_replacing_newer_work(tmp_path):
    import json
    from studio.comic import hybrid_service as hs, service
    from studio.comic.models import EpisodeSettings, Page, Panel, Script, rect
    from studio.jobs.store import Store, Episode, Job, Artifact

    store = Store(tmp_path / 'test.db')
    try:
        page = Page(index=0, side='left', panels=[Panel(order=0, polygon=rect(0, 0, 1, 1), prompt='empty street')])
        ep = store.add(Episode(id='synthetic', title='Synthetic', pages_json=service._dump([page]),
                               stage_state_json=json.dumps({'renderer': 'hybrid'})))
        def submit(name, req):
            return store.add(Job(pipeline=name, request_json=json.dumps(req)))
        pid = str(page.panels[0].id)
        ticket = hs.start(store, submit, ep, ep.revision, 'first', pid)
        ep = store.get(Episode, ep.id)
        assert hs.start(store, submit, ep, ep.revision, 'first', pid) == ticket
        st = service.state(ep);rid = st['hybrid_pages'][str(page.id)]
        assert hs.saved(store, ep.id, rid, 'composition', 'a', tmp_path) == []
        file = tmp_path / 'raw.png';Image.new('RGB', (1024, 1440)).save(file)
        art = store.add(Artifact(job_id=ticket['job_id'], pipeline='t2i.moss', path='raw.png', request_json='{}', width=1024, height=1440))
        assert hs.checkpoint(store, ep.id, rid, 'composition', 'a', [art.id])
        hs.review(store, ep.id, rid, 'ambiguous person')
        ep = store.get(Episode, ep.id)
        assert service.pages(ep)[0].panels[0].image_id is None
        st = service.state(ep)
        assert st['runs'][rid]['resumed_from'] is None
        st['runs']['newer-unrelated'] = {**st['runs'][rid], 'id': 'newer-unrelated', 'input_hash': 'other-inputs'}
        st['hybrid_pages'][str(page.id)] = 'newer-unrelated'
        service.put_state(store, ep.id, st)
        ep = store.get(Episode, ep.id)
        edited = service.pages(ep);edited[0].panels[0].prompt = 'different composition'
        draft = ep.model_copy(update={'pages_json': service._dump(edited)})
        before = len(store.jobs('queued', 'running', 'done', 'failed', 'cancelled'))
        with pytest.raises(service.Invalid, match='no saved hybrid attempt matches'):
            hs.start(store, submit, draft, draft.revision, 'cannot-resume', pid, resume=True)
        assert len(store.jobs('queued', 'running', 'done', 'failed', 'cancelled')) == before
        retry = hs.start(store, submit, ep, ep.revision, 'retry', pid, resume=True)
        ep = store.get(Episode, ep.id);st = service.state(ep);next_id = st['hybrid_pages'][str(page.id)]
        assert retry['job_id'] != ticket['job_id']
        assert st['runs'][next_id]['resumed_from'] == rid
        assert hs.saved(store, ep.id, next_id, 'composition', 'a', tmp_path) == [art.id]
        assert hs.saved(store, ep.id, rid, 'composition', 'a', tmp_path) is None
        assert not hs.checkpoint(store, ep.id, rid, 'late', 'a', [art.id])
        frame = [(0, 0, 1024, 1440)]
        page = hs.build_page(service.pages(ep)[0], frame, [art.id], [[]])
        detections = {pid: {'size': [1024, 1440], 'faces': [], 'bodies': [], 'errors': {}}}
        page_ticket = service._hash(service.pages(ep)[0].model_dump(mode='json'))
        assert hs.finish(store, ep.id, next_id, frame, [art.id], [[]], {'total': 1.2}, page, {}, detections, page_ticket)
        ep = store.get(Episode, ep.id);st = service.state(ep)
        ps, sc, es = service.pages(ep), service.script(ep), service.settings(ep)
        assert service.input_hash(ps[0].panels[0], sc, es, ps) == st['runs'][retry['run_id']]['input_hash']
        view, _, _ = service.bubbles_view(ps, st, sc, es, {})
        assert view[str(page.id)]['status'] == 'current'
        assert not service.page_drawn(st, ps[0].panels[0])
    finally:
        store.close()


def test_hybrid_requires_the_complete_configured_installation(settings, comic_hybrid_models, tmp_path):
    from studio.engine.catalogue import ENTRIES
    from studio.engine.comic_dependencies import hybrid_dependencies, require_hybrid
    from studio.engine.registry import ANIMA_FOLDER

    assert all(d['ready'] for d in hybrid_dependencies(settings.models_dir))
    context = {'models_dir': settings.models_dir}
    require_hybrid(context)
    adapter = settings.models_dir / ENTRIES['snapref-v2a-pre2'].dir / 'snapref_v2a_pre2.safetensors'
    valid = adapter.read_bytes();adapter.write_bytes(b'partial')
    with pytest.raises(ValueError, match='snapref-v2a-pre2'):
        require_hybrid(context)
    adapter.write_bytes(valid);require_hybrid(context)
    config = settings.models_dir / ANIMA_FOLDER / 'tokenizer' / 'config.json'
    content = config.read_bytes();config.unlink()
    with pytest.raises(ValueError, match='anima-2.9b'):
        require_hybrid(context)
    config.write_bytes(content)
    charref = settings.models_dir / ENTRIES['moss-charref'].dir / ENTRIES['moss-charref'].files[0]
    elsewhere = tmp_path / 'wrong-data' / charref.name
    elsewhere.parent.mkdir();elsewhere.write_bytes(charref.read_bytes());charref.unlink()
    with pytest.raises(ValueError, match='moss-charref'):
        require_hybrid(context)


@pytest.mark.parametrize('failure', [None, RuntimeError('failed correction')])
def test_recipe_progress_never_rewinds_and_resources_are_released_on_error(failure):
    from types import SimpleNamespace
    from studio.recipes.hybrid import ComicHybrid

    freed, progress = [], []
    recipe = ComicHybrid(None, SimpleNamespace(_model=None), None, SimpleNamespace(release=lambda: freed.append('sam')), None)
    req = SimpleNamespace(episode_id='synthetic', run_id='run', model_dump=lambda **kw: {})
    ctx = SimpleNamespace(with_store=lambda fn: (None, None, {'hybrid': {'request': {}}}), progress=progress.append)
    original = ctx.progress
    def draw(*args):
        for value in (.5, .2, .8):ctx.progress(value)
        if failure:raise failure
    recipe._draw = draw
    if failure:
        with pytest.raises(RuntimeError):recipe.run(req, ctx)
    else:
        assert recipe.run(req, ctx) == []
    assert progress == [.5, .5, .8] and ctx.progress is original and freed == ['sam']
