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
receipt = root / 'episode-b.json'
assert not receipt.exists(), 'keep the existing episode'
c = httpx.Client(base_url='http://127.0.0.1:8765', timeout=90)


def api(method, path, body=None):
    r = c.request(method, path, json=body)
    if not r.is_success:
        print(r.text[:2500])
    r.raise_for_status()
    return r.json()


ep = api('POST', '/comics', {'title': 'Assembled style comparison B', 'page_count': 1})
eid = ep['id']


def put(path, key, value):
    global ep
    ep = api('PUT', f'/comics/{eid}/{path}', {'expected_revision': ep['revision'], key: value})


def accept(stage, key):
    global ep
    ep = api('POST', f"/comics/{eid}/stages/{stage}/accept", {'expected_revision': ep['revision'], 'input_hash': ep['script'][key]})


put('beats', 'beats', {'beats': [
    {'summary': 'They pause at the ledge and look through the glass.', 'scene_hint': 'Bookshop window', 'purpose': 'Shared view', 'cast_refs': [1]}]})
accept('beats', 'beats_hash')
put('page-split', 'split', {'pages': [
    {'id': ep['pages'][0]['id'], 'index': 0, 'side': ep['pages'][0]['side'], 'beat_ids': [ep['script']['beats']['beats'][0]['id']],
     'summary': 'Three brief reactions and a spacious shared view.', 'target_panel_count': 4}]})
accept('pages', 'split_hash')
jun = Extra(name='Jun', tags='1boy, short black hair, brown eyes, blue shirt, black pants')
girl, boy = 'lead:1', f'extra:{jun.id}'
cast = [girl, boy]
window = Scene(setting='A quiet bookshop window behind a waist-high stone ledge. The wooden door, '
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


# Page 3: the thin-tier page whose compositions were refused three times and assembled.
for j, (shot, moment) in enumerate(zip(('wide', 'bust', 'close_up', 'bust'), (
        'They notice that the wooden door is open.', 'Mira smiles and Jun glances toward the door.',
        'Their surprised faces look toward the warm interior.', 'They rest their hands on the ledge and look through the window together.'))):
    panel(0, j, cast, shot, 'above' if j == 3 else 'eye_level', moment,
          [Line(speaker_ref=girl, text='열려 있네.')] if j == 3 else [], .9 if j == 3 else .3)
put('panel-script', 'panels', PanelsScript(scenes=[window], extras=[jun], panels=panels).model_dump(mode='json'))
accept('panels', 'panels_hash')
layouts = [[(.06, .05, .88, .1106), (.06, .189, .88, .1202), (.06, .3376, .88, .0943), (.06, .4603, .88, .4897)]]
for page, layout in zip(ep['pages'], layouts, strict=True):
    for p, box in zip(sorted(page['panels'], key=lambda p: p['order']), layout, strict=True):
        p['polygon'] = rect(*box)
    page['layout_id'] = None
    assert hybrid_service.cramped(Page.model_validate(page)) == []
    hybrid.frame_structure(Page.model_validate(page))
ep = api('PATCH', f'/comics/{eid}', {'expected_revision': ep['revision'], 'pages': ep['pages']})
receipt.write_text(json.dumps(ep, indent=2, ensure_ascii=False), encoding='utf-8')
print(json.dumps({'episode': eid, 'panels': [len(p['panels']) for p in ep['pages']], 'paid_calls': 0}))
