"""Three agent-authored pages for the route comparison; generation is submitted through the editor.
Page 1 is an ordinary layout (composition), page 2 the layout whose strips needed frame redraws,
page 3 the thin-tier layout whose compositions could not be read (assembled fallback), with the
same script as the earlier assembled page so the two can be compared."""
import json
from pathlib import Path

import httpx

from studio.comic import hybrid, hybrid_service
from studio.comic.models import Extra, Line, Page, PanelScript, PanelsScript, Scene, rect

root = Path('artifacts/assembled-style')
receipt = root / 'episode.json'
assert not receipt.exists(), 'keep the existing episode'
c = httpx.Client(base_url='http://127.0.0.1:8765', timeout=90)


def api(method, path, body=None):
    r = c.request(method, path, json=body)
    if not r.is_success:
        print(r.text[:2500])
    r.raise_for_status()
    return r.json()


ep = api('POST', '/comics', {'title': 'Assembled style comparison', 'page_count': 3})
eid = ep['id']


def put(path, key, value):
    global ep
    ep = api('PUT', f'/comics/{eid}/{path}', {'expected_revision': ep['revision'], key: value})


def accept(stage, key):
    global ep
    ep = api('POST', f"/comics/{eid}/stages/{stage}/accept", {'expected_revision': ep['revision'], 'input_hash': ep['script'][key]})


put('beats', 'beats', {'beats': [
    {'summary': 'Mira and Jun arrive at the bookshop window.', 'scene_hint': 'Bookshop window', 'purpose': 'Establish', 'cast_refs': [1]},
    {'summary': 'They notice the open door and decide to enter.', 'scene_hint': 'Bookshop window', 'purpose': 'Reaction', 'cast_refs': [1]},
    {'summary': 'They pause at the ledge and look through the glass.', 'scene_hint': 'Bookshop window', 'purpose': 'Shared view', 'cast_refs': [1]}]})
accept('beats', 'beats_hash')
counts = [3, 4, 4]
put('page-split', 'split', {'pages': [
    {'id': page['id'], 'index': i, 'side': page['side'], 'beat_ids': [ep['script']['beats']['beats'][i]['id']],
     'summary': ('Arrival at the window.', 'The open door.', 'Three brief reactions and a spacious shared view.')[i],
     'target_panel_count': counts[i]} for i, page in enumerate(ep['pages'])]})
accept('pages', 'split_hash')
jun = Extra(name='Jun', tags='1boy, short black hair, brown eyes, blue shirt, black pants')
girl, boy = 'lead:1', f'extra:{jun.id}'
cast = [girl, boy]
window = Scene(setting='Mira and Jun pause behind the waist-high stone ledge of a quiet bookshop window. The wooden door, '
               'glass panes, bookshelves and potted plants remain in the same physical space. Soft morning light.',
               lighting_tags='daylight, soft light', time_tags='morning', staging=cast)
WHO = {girl: 'Mira, the red-haired woman in a red cardigan over a white shirt',
       boy: 'Jun, the black-haired man in a blue shirt'}
panels = []


def panel(page, j, who, shot, angle, moment, lines=(), emphasis=.4):
    pid = sorted(ep['pages'][page]['panels'], key=lambda p: p['order'])[j]['id']
    subjects = ' and '.join(WHO[k] for k in who) if who else 'The bookshop window'
    framing = {'wide': 'A wide view of the whole window, both people standing behind the ledge.',
               'bust': 'Framed from the waist up behind the broad stone ledge, heads, shoulders and hands in view.',
               'close_up': 'A close view of the face, from the shoulders up.',
               'cowboy': 'Framed from the thighs up beside the ledge.'}[shot]
    staging = ' They share one uninterrupted physical space, Mira on the right and Jun on the left.' if len(who) == 2 else ''
    panels.append(PanelScript(page_id=ep['pages'][page]['id'], id=pid, order=j, scene_id=window.id, cast_refs=list(who),
        shot=shot, angle=angle, action_tags='smile, looking at another' if len(who) == 2 else 'smile',
        visual_tags='bookstore, window, potted plant, daylight',
        composition='Mira on the right and Jun on the left.' if len(who) == 2 else 'One person in one view.',
        prose=f'{moment} {subjects}.{staging} {framing} Show natural adult facial proportions, relaxed gestures, the window '
              'mullions, books and leaves. Believable morning light. No separate portraits or extra figures.',
        lines=list(lines), emphasis=emphasis))


# Page 1: an ordinary three-panel page.
panel(0, 0, cast, 'wide', 'eye_level', 'They arrive at the bookshop window together.', [Line(speaker_ref=girl, text='여기야.')], .8)
panel(0, 1, [girl], 'bust', 'eye_level', 'Mira looks at the books behind the glass.')
panel(0, 2, [boy], 'bust', 'eye_level', 'Jun smiles at her.', [Line(speaker_ref=boy, text='좋은데.')])
# Page 2: two portraits over two full-width strips (its strips needed frame redraws before).
panel(1, 0, [girl], 'close_up', 'eye_level', 'Mira notices something.')
panel(1, 1, [boy], 'close_up', 'eye_level', 'Jun turns his head.')
panel(1, 2, cast, 'bust', 'eye_level', 'They notice the open door.',
      [Line(speaker_ref=girl, text='문이 열렸네.'), Line(speaker_ref=boy, text='들어가자.')])
panel(1, 3, cast, 'bust', 'above', 'They step toward the door.', emphasis=.8)
# Page 3: the thin-tier page whose compositions were refused three times and assembled.
for j, (shot, moment) in enumerate(zip(('wide', 'bust', 'close_up', 'bust'), (
        'They notice that the wooden door is open.', 'Mira smiles and Jun glances toward the door.',
        'Their surprised faces look toward the warm interior.', 'They rest their hands on the ledge and look through the window together.'))):
    panel(2, j, cast, shot, 'above' if j == 3 else 'eye_level', moment,
          [Line(speaker_ref=girl, text='열려 있네.')] if j == 3 else [], .9 if j == 3 else .3)
put('panel-script', 'panels', PanelsScript(scenes=[window], extras=[jun], panels=panels).model_dump(mode='json'))
accept('panels', 'panels_hash')
layouts = [[(.06, .05, .88, .44), (.52, .53, .42, .42), (.06, .53, .42, .42)],
           [(.55, .06, .39, .23), (.06, .06, .47, .23), (.06, .33, .88, .18), (.06, .55, .88, .39)],
           [(.06, .05, .88, .1106), (.06, .189, .88, .1202), (.06, .3376, .88, .0943), (.06, .4603, .88, .4897)]]
for page, layout in zip(ep['pages'], layouts, strict=True):
    for p, box in zip(sorted(page['panels'], key=lambda p: p['order']), layout, strict=True):
        p['polygon'] = rect(*box)
    page['layout_id'] = None
    assert hybrid_service.cramped(Page.model_validate(page)) == []
    hybrid.frame_structure(Page.model_validate(page))
ep = api('PATCH', f'/comics/{eid}', {'expected_revision': ep['revision'], 'pages': ep['pages']})
receipt.write_text(json.dumps(ep, indent=2, ensure_ascii=False), encoding='utf-8')
print(json.dumps({'episode': eid, 'panels': [len(p['panels']) for p in ep['pages']], 'paid_calls': 0}))
