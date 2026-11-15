"""The normal comic API uses one shared recipe; GPU output is synthetic only in these offline tests."""

import json
import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from conftest import wait_for
from test_comic import FakeMoss, new_episode, save, render_panel, get
from test_characters import upload
from test_comic_moss import character

from studio.api.app import create_app
from studio.comic import hybrid, service
from studio.engine.catalogue import ENTRIES
from studio.engine.registry import ModelRegistry
from studio.pipelines.base import Output, registry
from studio.pipelines.hybrid import HybridCrop, HybridMask, HybridComposite
from studio.pipelines.inpaint_anima import InpaintAnima
from studio.pipelines.sam_mask import SamMask
from studio.recipes.comic import ComicPageCut, ComicPageScaffold
from studio.recipes.hybrid import ComicHybrid


class Scenery(FakeMoss):
    def run(self, req, ctx):
        self.requests.append(req.model_dump())
        return [Output(image=Image.new('RGB', (1024, 1440), (140, 160, 180)), seed=req.seed, params=req.model_dump())]


@pytest.fixture
def world(settings, comic_hybrid_models):
    moss = Scenery();sam = SimpleNamespace(release=lambda: None)
    recipe = ComicHybrid(settings, SimpleNamespace(detect=lambda im: []), SimpleNamespace(persons=lambda im: []), sam, None)
    pipelines = registry(moss, recipe, HybridCrop(), HybridMask(), HybridComposite(), SamMask(sam),
                         InpaintAnima(lllite_path=settings.lllite_inpaint_path), ComicPageCut(), ComicPageScaffold())
    with TestClient(create_app(settings, pipelines, ModelRegistry({})), base_url='http://127.0.0.1') as c:
        yield SimpleNamespace(c=c, moss=moss, settings=settings)


def scenery_episode(c, renderer=None):
    ep = new_episode(c, page_count=1)
    ep['pages'][0]['panels'][0]['prompt'] = 'empty street, sunlight'
    patch = {'settings': {**ep['settings'], 'renderer': renderer}} if renderer else {}
    response = save(c, ep, **patch)
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize('historical_renderer', [None, 'anima', 'moss', 'moss_page'])
def test_new_draws_use_hybrid_even_when_a_legacy_document_names_another_renderer(world, historical_renderer):
    c = world.c;ep = scenery_episode(c, historical_renderer)
    if historical_renderer is None:assert ep['settings']['renderer'] == 'hybrid'
    r = render_panel(c, ep)
    assert r.status_code == 202, r.text
    job = wait_for(c, r.json()['job_id'], 'done', 'failed')
    assert job['status'] == 'done', job['error']
    assert job['pipeline'] == 'comic.hybrid'
    doc = get(c, ep);panel = doc['pages'][0]['panels'][0]
    assert doc['settings']['renderer'] == 'hybrid'
    assert doc['panels'][panel['id']]['status'] == 'review'
    assert doc['bubbles'][doc['pages'][0]['id']]['status'] == 'current'
    assert c.get(f"/artifacts/{panel['image_id']}").json()['pipeline'] == 'comic.page_cut'
    # The composition starts from the page's own frames, so MOSS keeps the layout's proportions.
    [composition] = world.moss.requests
    assert composition['strength'] == service.PAGE_RENDER['strength']
    scaffold = c.get(f"/artifacts/{composition['init']}").json()
    assert scaffold['pipeline'] == 'comic.page_scaffold'
    laid = ep['pages'][0]['panels'][0]['polygon']
    assert json.loads(scaffold['request_json'])['frames'] == [[[x * 1024, y * 1440] for x, y in laid]]
    for pipeline in ('comic.render', 'comic.page_render', 'comic.unify'):
        assert pipeline not in c.app.state.queue.pipelines
        assert c.post('/jobs', json={'pipeline': pipeline, 'request': {}}).status_code == 404


@pytest.mark.parametrize('route', ['composition', 'frame-redraw', 'assembled'])
def test_final_crops_keep_requested_geometry_across_rendering_routes(world, monkeypatch, route):
    import copy
    import io
    import numpy as np
    from PIL import ImageDraw
    from studio.comic.models import rect
    from studio.jobs.store import Episode
    from studio.pipelines.t2i_moss import size

    calls=[]
    def draw(req, ctx):
        calls.append(req.prompt)
        image=Image.new('RGB',size(req.ratios[0],req.megapixels),(140,160,180))
        if 'Exactly ' in req.prompt:
            # A composition whose margins drifted to the edge, with just one readable frame.
            image=Image.new('RGB',image.size,'white')
            ImageDraw.Draw(image).rectangle((4,4,image.width-5,image.height-5),
                                             fill=(140,160,180),outline='black',width=3)
            if route=='frame-redraw':
                ImageDraw.Draw(image).line((4,image.height//2,image.width-5,image.height//2),fill='black',width=3)
        return [Output(image=image,seed=req.seed,params=req.model_dump())]
    monkeypatch.setattr(world.moss,'run',draw)
    recipe=world.c.app.state.queue.pipelines['comic.hybrid']
    if route=='frame-redraw':
        checked=[]
        def people(image):
            checked.append(image.size)
            return [((20,20,400,700),.9)] if len(checked)==1 else []
        monkeypatch.setattr(recipe.bodies,'persons',people)
    c=world.c;ep=scenery_episode(c);template=ep['pages'][0]['panels'][0]
    boxes=[(.09,.07,.82,.86)] if route!='assembled' else [(.09,.07,.82,.24),(.09,.36,.82,.24),(.09,.65,.82,.28)]
    ep['pages'][0]['panels']=[{**copy.deepcopy(template),'id':str(uuid.uuid4()),'order':i,'polygon':rect(*b),'lines':[]}
                             for i,b in enumerate(boxes)]
    ep['pages'][0]['bubbles']=[]
    saved=save(c,ep);assert saved.status_code==200,saved.text
    ep=saved.json();requested=copy.deepcopy(ep['pages'][0])
    ticket=render_panel(c,ep);assert ticket.status_code==202,ticket.text
    job=wait_for(c,ticket.json()['job_id'],'done','failed');assert job['status']=='done',job['error']
    doc=get(c,ep)
    if any(p['image_id'] is None for p in doc['pages'][0]['panels']):
        ep=mark_perimeters(c,doc)
        ticket=render_panel(c,ep,resume=True,count=None);assert ticket.status_code==202,ticket.text
        job=wait_for(c,ticket.json()['job_id'],'done','failed');assert job['status']=='done',job['error']
    doc=get(c,ep);page=doc['pages'][0]
    assert [p['polygon'] for p in page['panels']]==[p['polygon'] for p in requested['panels']]
    state=service.state(c.app.state.store.get(Episode,ep['id']))
    run=state['runs'][state['hybrid_pages'][page['id']]]
    assert run['status']=='done',run['hybrid'].get('review')
    analysis=run['hybrid']['analysis'];geometry=analysis['geometry']
    assert geometry['resolution']==[1702,2400]
    assert geometry['outer_frame_margins']==pytest.approx([.09*1702,.07*2400,.09*1702,.07*2400])
    assert bool(analysis.get('assembled'))==(route=='assembled')
    assert sum('Exactly ' in prompt for prompt in calls)==(hybrid.PAGE_REDRAWS+1 if route=='assembled' else 1)
    assert sum('Exactly ' not in prompt for prompt in calls)=={'composition':0,'frame-redraw':1,'assembled':3}[route]
    if route=='frame-redraw':
        source=analysis['panels'][0]['source']
        redrawn=Image.open(io.BytesIO(c.get(f'/artifacts/{source}/file').content)).convert('RGB')
        assert np.all(np.asarray(redrawn.crop(analysis['frames'][0]))==[140,160,180])
    for panel in page['panels']:
        assert panel['border']==requested['panels'][panel['order']]['border']
        pixels=np.asarray(Image.open(io.BytesIO(c.get(f"/artifacts/{panel['image_id']}/file").content)).convert('RGB'))
        assert np.all(pixels==[140,160,180])


def mark_perimeters(c,doc,intent='raster'):
    from studio.jobs.store import Episode

    state=service.state(c.app.state.store.get(Episode,doc['id']))
    run=state['runs'][state['hybrid_pages'][doc['pages'][0]['id']]]
    assert run['status']=='failed' and 'perimeter artwork is unclassified' in run['hybrid']['review']
    assert 'cuts' not in run['hybrid'].get('checkpoints',{})
    for panel in doc['pages'][0]['panels']:
        panel.update(edge_intent=intent,edge_source=run['hybrid']['composite'])
    saved=save(c,doc);assert saved.status_code==200,saved.text
    reopened=get(c,doc)
    assert all(p['edge_intent']==intent and p['edge_source']==run['hybrid']['composite'] for p in reopened['pages'][0]['panels'])
    return reopened


@pytest.mark.parametrize('whole_document', [False, True])
@pytest.mark.parametrize('wardrobe', ['omitted', 'replaced', 'cleared'])
def test_preview_and_save_resolve_the_same_wardrobe_for_old_and_current_clients(world, whole_document, wardrobe):
    c = world.c
    lead = character(c, 'Synthetic lead', 'short hair, blue sweater', [upload(c)])
    ep = new_episode(c, page_count=1)
    panel = ep['pages'][0]['panels'][0]
    panel.update(leads=[lead], outfits={f'lead:{lead}': 'red jacket, black pants'})
    ep = save(c, ep).json()
    assert get(c, ep)['pages'][0]['panels'][0]['outfits'] == panel['outfits']
    preview = c.post(f"/comics/{ep['id']}/preview", json={'page': ep['pages'][0]})
    assert preview.status_code == 200, preview.text
    [correction] = preview.json()['resolved'][panel['id']]['hybrid']['corrections']
    assert 'red jacket' in correction['prompt'] and 'blue sweater' not in correction['prompt']
    old_client = get(c, ep)
    current = old_client['pages'][0]['panels'][0]
    expected = {'omitted': panel['outfits'], 'replaced': {f'lead:{lead}': 'green cardigan'}, 'cleared': {}}[wardrobe]
    if wardrobe == 'omitted':
        current.pop('outfits')
    else:
        current['outfits'] = expected
    old_client['pages'][0]['panels'][0]['prompt'] = 'walking'
    body = {'page': old_client['pages'][0], **({'pages': old_client['pages']} if whole_document else {})}
    before = c.post(f"/comics/{ep['id']}/preview", json=body)
    assert before.status_code == 200, before.text
    prompt = before.json()['resolved'][panel['id']]['hybrid']['corrections'][0]['prompt']
    assert {'omitted': 'red jacket', 'replaced': 'green cardigan', 'cleared': 'blue sweater'}[wardrobe] in prompt
    ep = save(c, old_client).json()
    assert ep['pages'][0]['panels'][0]['outfits'] == expected
    after = c.post(f"/comics/{ep['id']}/preview", json={'page': ep['pages'][0]}).json()
    assert before.json()['input_hashes'] == after['input_hashes']
    assert before.json()['resolved'] == after['resolved']
    ep['pages'][0]['panels'][0]['outfits'] = {}
    ep = save(c, ep).json()
    assert get(c, ep)['pages'][0]['panels'][0]['outfits'] == {}
    # The base document remains readable without the extension; snapshots keep the sheet intact.
    from studio.jobs.store import Episode
    row = c.app.state.store.get(Episode, ep['id'])
    assert '"outfits"' not in row.pages_json
    assert service.script(row).sheets.characters[lead].tags == 'short hair, blue sweater'


@pytest.mark.parametrize('inset', [0, 2])
@pytest.mark.parametrize('gutter', [0,6])
def test_marked_scene_detail_survives_saved_stage_recovery(world, monkeypatch, inset, gutter):
    import io
    import numpy as np
    from PIL import ImageDraw
    from studio.jobs.store import Episode

    scene=Image.new('RGB',hybrid.CANVAS,'white')
    frame=(gutter,gutter,scene.width-gutter,scene.height-gutter)
    ImageDraw.Draw(scene).rectangle((frame[0],frame[1],frame[2]-1,frame[3]-1),fill=(140,160,180))
    ImageDraw.Draw(scene).rectangle((gutter+inset,gutter+inset,scene.width-1-gutter-inset,scene.height-1-gutter-inset),outline='black',width=3)
    def draw(req,ctx):
        return [Output(image=scene.copy(),seed=req.seed,params=req.model_dump())]
    monkeypatch.setattr(world.moss,'run',draw)
    c=world.c;ep=scenery_episode(c)
    ticket=render_panel(c,ep);assert ticket.status_code==202,ticket.text
    job=wait_for(c,ticket.json()['job_id'],'done','failed');assert job['status']=='done',job['error']
    ep=mark_perimeters(c,get(c,ep),'scene')
    def no_drawing(*args,**kwargs):raise AssertionError('Marking edges must reuse saved drawing and segmentation')
    monkeypatch.setattr(world.moss,'run',no_drawing)
    monkeypatch.setattr(c.app.state.queue.pipelines['comic.hybrid'].bodies,'persons',no_drawing)
    ticket=render_panel(c,ep,resume=True,count=None);assert ticket.status_code==202,ticket.text
    job=wait_for(c,ticket.json()['job_id'],'done','failed');assert job['status']=='done',job['error']
    doc=get(c,ep);panel=doc['pages'][0]['panels'][0]
    pixels=np.asarray(Image.open(io.BytesIO(c.get(f"/artifacts/{panel['image_id']}/file").content)).convert('RGB'))
    assert np.array_equal(pixels,np.asarray(scene.crop(frame)))
    state=service.state(c.app.state.store.get(Episode,ep['id']))
    analysis=state['runs'][state['hybrid_pages'][doc['pages'][0]['id']]]['hybrid']['analysis']
    assert analysis['geometry']['content_boxes']==[list(frame)]
    assert panel['polygon']==ep['pages'][0]['panels'][0]['polygon']


@pytest.mark.parametrize('intent', ['raster','scene'])
def test_perimeter_reclassification_cannot_export_until_saved_crops_are_reprocessed(world, monkeypatch, intent):
    import io
    import numpy as np
    from PIL import ImageDraw
    from test_comic import accept, wait_export
    from studio.comic import export, runner
    from studio.jobs.store import Episode

    scene=Image.new('RGB',hybrid.CANVAS,(140,160,180))
    ImageDraw.Draw(scene).rectangle((0,0,scene.width-1,scene.height-1),outline='black',width=3)
    calls=[]
    def draw(req,ctx):
        calls.append(req.seed)
        return [Output(image=scene.copy(),seed=req.seed,params=req.model_dump())]
    monkeypatch.setattr(world.moss,'run',draw)
    c=world.c;ep=scenery_episode(c)
    def process(doc,resume=False):
        ticket=render_panel(c,doc,resume=resume,count=None);assert ticket.status_code==202,ticket.text
        job=wait_for(c,ticket.json()['job_id'],'done','failed');assert job['status']=='done',job['error']
        return get(c,doc)
    ep=process(ep)
    ep=process(mark_perimeters(c,ep,intent),resume=True)
    panel=ep['pages'][0]['panels'][0];view=ep['panels'][panel['id']]
    accepted=accept(c,ep,view['run_id'],view['input_hash']);assert accepted.status_code==200,accepted.text
    ep=accepted.json();panel=ep['pages'][0]['panels'][0]
    old_image=panel['image_id'];source=panel['edge_source']
    panel['edge_intent']='scene' if intent=='raster' else 'raster'
    saved=save(c,ep);assert saved.status_code==200,saved.text
    ep=get(c,ep);page_id=ep['pages'][0]['id'];store=c.app.state.store
    for fmt in ('png','pdf','cbz','layered'):
        pre=c.post(f"/comics/{ep['id']}/exports/preflight",json={'format':fmt}).json()
        assert any('perimeter artwork' in why for why in pre['blocking'])
        for override in (False,True):
            result=c.post(f"/comics/{ep['id']}/exports",json={'expected_revision':ep['revision'],
                          'request_id':str(uuid.uuid4()),'format':fmt,'override_attention':override})
            assert result.status_code==422 and 'perimeter artwork' in result.json()['detail']
        for cached in (False,True):
            with monkeypatch.context() as patch:
                patch.setattr(export,'reusable',lambda *args: {'id':'existing-export'} if cached else None)
                with pytest.raises(service.Invalid,match='perimeter artwork'):
                    c.portal.call(lambda:export.begin(store,store.get(Episode,ep['id']),world.settings.data_dir,
                                  fmt,[page_id],pre['attention'],str(uuid.uuid4())))
    row=store.get(Episode,ep['id'])
    assert service.state(row)['exports']=={} and ep['pages'][0]['panels'][0]['image_id']==old_image
    assert runner.render_todo(row)==[(panel['id'],'resume')]
    def no_generation(*args,**kwargs):raise AssertionError('Intent-only recovery must reuse drawing and segmentation')
    monkeypatch.setattr(world.moss,'run',no_generation)
    monkeypatch.setattr(c.app.state.queue.pipelines['comic.hybrid'].bodies,'persons',no_generation)
    ep=process(ep,resume=True);panel=ep['pages'][0]['panels'][0]
    assert len(calls)==1 and panel['edge_source']==source and panel['image_id']!=old_image
    pixels=np.asarray(Image.open(io.BytesIO(c.get(f"/artifacts/{panel['image_id']}/file").content)).convert('RGB'))
    assert np.array_equal(pixels,np.asarray(scene)) if panel['edge_intent']=='scene' else np.all(pixels==[140,160,180])
    assert runner.render_todo(store.get(Episode,ep['id']))==[]
    ready=c.post(f"/comics/{ep['id']}/exports",json={'expected_revision':ep['revision'],
                 'request_id':str(uuid.uuid4()),'format':'png','override_attention':True})
    assert ready.status_code==202,ready.text
    result=wait_export(c,ep['id'],ready.json()['export_id']);assert result['status']=='ready',result
    assert c.get(f"/comics/{ep['id']}/exports/{ready.json()['export_id']}/download").status_code==200


@pytest.mark.parametrize('intent', ['raster','scene'])
def test_a_fresh_drawing_cannot_reuse_an_earlier_perimeter_marking(world, monkeypatch, intent):
    from PIL import ImageDraw
    from studio.jobs.store import Episode

    scene=Image.new('RGB',hybrid.CANVAS,(140,160,180))
    ImageDraw.Draw(scene).rectangle((0,0,scene.width-1,scene.height-1),outline='black',width=3)
    calls=[]
    def draw(req,ctx):
        calls.append(req.seed)
        return [Output(image=scene.copy(),seed=req.seed,params=req.model_dump())]
    monkeypatch.setattr(world.moss,'run',draw)
    c=world.c;ep=scenery_episode(c)
    def run(doc,resume=False):
        ticket=render_panel(c,doc,resume=resume,count=None);assert ticket.status_code==202,ticket.text
        job=wait_for(c,ticket.json()['job_id'],'done','failed');assert job['status']=='done',job['error']
        return get(c,doc)
    ep=run(ep)
    ep=run(mark_perimeters(c,ep,intent),resume=True)
    old=ep['pages'][0]['panels'][0]
    assert old['image_id'] is not None and len(calls)==1
    from test_comic import accept
    old['edge_intent']='scene' if intent=='raster' else 'raster'
    saved=save(c,ep);assert saved.status_code==200,saved.text
    changed=get(c,ep);view=changed['panels'][old['id']]
    assert view['status']=='stale' and view['image_stale']
    assert accept(c,changed,view['run_id'],view['input_hash']).status_code==409
    export=c.post(f"/comics/{ep['id']}/exports",json={'expected_revision':changed['revision'],
                  'request_id':str(uuid.uuid4()),'format':'png'})
    assert export.status_code==422 and 'perimeter artwork' in export.json()['detail']
    old['edge_intent']=intent
    ep['revision']=changed['revision']
    restored=save(c,ep);assert restored.status_code==200,restored.text
    ep=get(c,ep)
    assert ep['panels'][old['id']]['status']=='review'
    ep=run(ep)
    state=service.state(c.app.state.store.get(Episode,ep['id']))
    latest=state['runs'][state['hybrid_pages'][ep['pages'][0]['id']]]
    assert latest['status']=='failed' and 'perimeter artwork is unclassified' in latest['hybrid']['review']
    assert latest['hybrid']['composite']!=old['edge_source'] and len(calls)==2
    assert ep['pages'][0]['panels'][0]['image_id']==old['image_id']
    assert 'cuts' not in latest['hybrid'].get('checkpoints',{})


@pytest.mark.parametrize('side', ['left', 'top', 'right', 'bottom'])
@pytest.mark.parametrize('contact', ['border', 'padding', 'inside'])
@pytest.mark.parametrize('resumed', [False, True], ids=['fresh', 'recovered'])
def test_recognized_fragments_are_preserved_or_pause_before_final_crops(world, monkeypatch, side, contact, resumed):
    """Recognized body parts cannot lose pixels to final cleanup, fresh or from saved segmentation."""
    import io
    import numpy as np
    from PIL import ImageDraw
    from studio.jobs.store import Episode

    offset={'border':1,'padding':3,'inside':8}[contact]+(.25 if resumed else 0)
    def bounds(size):
        w,h=size
        return {'left':(offset,h//5,w//2,h*4//5), 'right':(w//2,h//5,w-offset,h*4//5),
                'top':(w//5,offset,w*4//5,h*3//5), 'bottom':(w//5,h*2//5,w*4//5,h-offset)}[side]
    blue=(20,80,230)
    origin=(20,30)  # Exterior gutters establish the raster frame for fresh and recovered attempts.
    frame=Image.new('RGB',(hybrid.CANVAS[0]-2*origin[0],hybrid.CANVAS[1]-2*origin[1]),(140,160,180));draw=ImageDraw.Draw(frame)
    draw.rectangle((0,0,frame.width-1,frame.height-1),outline='black',width=3)
    a,b,c,d=bounds(frame.size);mx,my=(a+c)//2,(b+d)//2
    draw.rectangle((a+20,b+20,c-21,d-21),fill=blue)
    tip={'left':(a,my-12,a+22,my+12), 'right':(c-23,my-12,c-1,my+12),
         'top':(mx-12,b,mx+12,b+22), 'bottom':(mx-12,d-23,mx+12,d-1)}[side]
    draw.rectangle(tip,fill=blue)
    source=Image.new('RGB',hybrid.CANVAS,'white');source.paste(frame,origin)
    calls=[]
    def drawing(req,ctx):
        calls.append(req.prompt)
        return [Output(image=source.copy(),seed=req.seed,params=req.model_dump())]
    monkeypatch.setattr(world.moss,'run',drawing)
    recipe=world.c.app.state.queue.pipelines['comic.hybrid']
    monkeypatch.setattr(recipe.bodies,'persons',lambda image:[(bounds(image.size),.95)])
    monkeypatch.setattr(recipe.bodies,'raw',lambda image,boxes:(np.zeros((1,133,2)),np.zeros((1,133)),np.asarray(boxes)),raising=False)
    c=world.c
    lead=character(c,'Synthetic lead','short hair',[upload(c)])
    ep=new_episode(c,page_count=1)
    ep['pages'][0]['panels'][0].update(prompt='close_up, hands, feet',leads=[lead],lines=[])
    ep['pages'][0]['bubbles']=[]
    saved=save(c,ep);assert saved.status_code==200,saved.text
    ep=saved.json()
    def run(doc,**kwargs):
        ticket=render_panel(c,doc,**kwargs);assert ticket.status_code==202,ticket.text
        job=wait_for(c,ticket.json()['job_id'],'done','failed');assert job['status']=='done',job['error']
        row=c.app.state.store.get(Episode,ep['id']);state=service.state(row)
        result=state['runs'][state['hybrid_pages'][doc['pages'][0]['id']]]
        record=result['hybrid']['analysis']['panels'][0]
        assert record['fragments']==1 and record['people']==[] and record['fragment_boxes']
        assert not any(a.pipeline in ('sam.mask','inpaint.anima') for a in c.app.state.store.job_artifacts(ticket.json()['job_id']))
        return get(c,ep),result
    doc,result=run(ep)
    ep=mark_perimeters(c,doc)
    doc,result=run(ep,resume=True,count=None)
    if resumed:
        def no_detection(*args,**kwargs):raise AssertionError('Saved segmentation must not redetect or redraw the fragment')
        monkeypatch.setattr(recipe.bodies,'persons',no_detection)
        monkeypatch.setattr(recipe.bodies,'raw',no_detection)
        monkeypatch.setattr(world.moss,'run',no_detection)
        doc,result=run(doc,resume=True,count=None)
    assert len(calls)==1
    if contact=='border':
        assert result['status']=='failed' and 'protected artwork' in result['hybrid']['review']
        assert doc['pages'][0]['panels'][0]['image_id'] is None
        assert 'cuts' not in result['hybrid'].get('checkpoints',{})
    else:
        assert result['status']=='done',result['hybrid'].get('review')
        panel=doc['pages'][0]['panels'][0]
        pixels=np.asarray(Image.open(io.BytesIO(c.get(f"/artifacts/{panel['image_id']}/file").content)).convert('RGB'))
        assert np.count_nonzero(np.all(pixels==blue,axis=2))==np.count_nonzero(np.all(np.asarray(source)==blue,axis=2))
        fragment=result['hybrid']['detections'][panel['id']]['fragments'][0]
        assert all(0<=v<=1 for v in fragment)


@pytest.mark.parametrize('dependency', ['moss-charref', 'sam2.1-hiera-large', 'snapref-v2a-pre2'])
def test_readiness_render_and_direct_job_refuse_the_same_missing_file_without_queueing(world, dependency):
    c = world.c;ep = scenery_episode(c, 'anima')
    entry = ENTRIES[dependency]
    file = next(f for f in entry.files if f.endswith(('.safetensors', '.pt')))
    (world.settings.models_dir / entry.dir / entry.saved(file)).unlink()
    readiness = c.get('/comic-dependencies').json()
    assert not readiness['ready'] and not next(d for d in readiness['dependencies'] if d['name'] == dependency)['ready']
    before = len(c.app.state.store.jobs('queued', 'running', 'done', 'failed', 'cancelled'))
    r = render_panel(c, ep)
    assert r.status_code == 422 and dependency in r.text
    request = {'episode_id': ep['id'], 'run_id': str(uuid.uuid4()), 'image': {'prompt': 'empty park'},
               'actors': {}, 'panels': [{'id': 'panel', 'description': 'empty park', 'cast': []}]}
    r = c.post('/jobs', json={'pipeline': 'comic.hybrid', 'request': request})
    assert r.status_code == 422 and dependency in r.text
    assert len(c.app.state.store.jobs('queued', 'running', 'done', 'failed', 'cancelled')) == before
    assert get(c, ep)['settings']['renderer'] == 'anima'


def test_preview_describes_the_shared_page_request_and_refuses_invalid_monochrome_syntax(world):
    c = world.c;ep = scenery_episode(c, 'anima')
    settings = {**ep['settings'], 'colour_mode': 'monochrome', 'style_tags': r'@wagashi \(dagashiya\)'}
    response = c.post(f"/comics/{ep['id']}/preview", json={'page': ep['pages'][0], 'settings': settings})
    assert response.status_code == 200, response.text
    resolved = response.json()['resolved'][ep['pages'][0]['panels'][0]['id']]
    assert resolved['error'] is None
    assert resolved['hybrid']['size'] == [1024, 1440]
    assert 'black-and-white Japanese manga' in resolved['hybrid']['prompt']
    assert settings['style_tags'] in resolved['hybrid']['prompt']
    assert resolved['source_id'] is None and resolved['pose']['status'] == 'off' and not resolved['expand']
    assert get(c, ep)['settings']['renderer'] == 'anima'
    settings['style_tags'] = '(broken'
    response = c.post(f"/comics/{ep['id']}/preview", json={'page': ep['pages'][0], 'settings': settings})
    assert response.status_code == 200, response.text
    assert response.json()['resolved'][ep['pages'][0]['panels'][0]['id']]['error']


def test_an_unresolved_panel_refuses_the_whole_page_before_queueing(world):
    c = world.c;ep = new_episode(c, page_count=1)
    before = len(c.app.state.store.jobs('queued', 'running', 'done', 'failed', 'cancelled'))
    r = render_panel(c, ep)
    assert r.status_code == 422 and 'no prompt' in r.text
    assert len(c.app.state.store.jobs('queued', 'running', 'done', 'failed', 'cancelled')) == before
    assert world.moss.requests == []


def test_layout_preview_and_queue_preserve_stacks_and_refuse_conflicting_order(world):
    import copy
    from studio.comic.models import rect

    c = world.c;ep = scenery_episode(c)
    first = ep['pages'][0]['panels'][0]
    boxes = [(.52, 0, .48, .48), (.52, .52, .48, .48), (0, 0, .48, 1)]
    panels = [{**copy.deepcopy(first), 'id': str(uuid.uuid4()), 'order': i,
               'polygon': rect(*box), 'prompt': f'empty scenery {i}', 'lines': []} for i, box in enumerate(boxes)]
    ep['pages'][0]['panels'] = panels
    ep['pages'][0]['bubbles'] = []
    response = c.post(f"/comics/{ep['id']}/preview", json={'page': ep['pages'][0]})
    assert response.status_code == 200, response.text
    previews = response.json()['resolved']
    assert all(p['error'] is None for p in previews.values())
    prompt = previews[panels[0]['id']]['hybrid']['prompt']
    assert 'right: two rows from top to bottom' in prompt
    assert 'RIGHT BOTTOM PANEL: empty scenery 1.' in prompt
    panels[0]['order'], panels[2]['order'] = 2, 0
    response = c.post(f"/comics/{ep['id']}/preview", json={'page': ep['pages'][0]})
    assert response.status_code == 200, response.text
    assert all('reading path' in p['error'] for p in response.json()['resolved'].values())
    saved = save(c, ep)
    assert saved.status_code == 200, saved.text
    ep = saved.json()
    before = len(c.app.state.store.jobs('queued', 'running', 'done', 'failed', 'cancelled'))
    response = render_panel(c, ep)
    assert response.status_code == 422 and 'reading path' in response.text
    assert len(c.app.state.store.jobs('queued', 'running', 'done', 'failed', 'cancelled')) == before


@pytest.mark.parametrize('status', ['failed', 'cancelled', 'done'])
@pytest.mark.parametrize('receipt', ['checkpoint', 'pending'])
def test_pre_recursive_compiler_receipts_cannot_resume_or_commit(world, status, receipt):
    import copy
    import json
    from studio.comic import hybrid, hybrid_service as hs, runner, service
    from studio.comic.models import rect
    from studio.jobs.store import Artifact, Episode, Job

    c = world.c;ep = scenery_episode(c)
    template = ep['pages'][0]['panels'][0]
    boxes = [(.52, 0, .48, .48), (.52, .52, .48, .48), (0, 0, .48, 1)]
    ep['pages'][0]['panels'] = [{**copy.deepcopy(template), 'id': str(uuid.uuid4()), 'order': i,
                               'polygon': rect(*box), 'prompt': f'empty scenery {i}', 'lines': []}
                              for i, box in enumerate(boxes)]
    ep['pages'][0]['bubbles'] = []
    response = save(c, ep)
    assert response.status_code == 200, response.text
    ep = response.json();store = c.app.state.store
    row = store.get(Episode, ep['id'])
    def submit(name, request):
        return store.add(Job(pipeline=name, request_json=json.dumps(request), status='cancelled'))
    ticket = hs.start(store, submit, row, row.revision, 'saved-attempt', ep['pages'][0]['panels'][0]['id'])
    row = store.get(Episode, ep['id']);state = service.state(row)
    page = service.pages(row)[0];sc = service.script(row);es = service.settings(row)
    actors, panels = hs.specification(page, sc, es, service.pages(row))
    # Frozen be88caa contract: do not derive an old hash from the running compiler's version.
    legacy_hash = service._hash({'version': 3, 'pipeline': 'comic.hybrid', 'actors': actors, 'panels': panels,
                                'geometry': [p.polygon for p in page.in_order()], 'style': es.style_tags,
                                'correction': hybrid.CORRECTION, 'canvas': hybrid.CANVAS, 'adapter': 'v2a-pre2'})
    rid = state['hybrid_pages'][str(page.id)];run = state['runs'][rid]
    run.update(status=status, input_hash=legacy_hash)
    run['hybrid']['request']['image']['prompt'] = (
        'A full-colour Japanese manga page. Exactly THREE panels: one panel in the top row, '
        'then one panel in the middle row, then one panel in the bottom row.')
    for pr in run['panel_runs'].values():
        state['runs'][pr].update(status='review' if status == 'done' else status, input_hash=legacy_hash)
        state['runs'][pr]['snapshot']['hybrid_version'] = 3
    source = world.settings.data_dir / 'saved-composition.png'
    Image.new('RGB', hybrid.CANVAS, (140, 160, 180)).save(source)
    art = store.add(Artifact(job_id=ticket['job_id'], pipeline='t2i.moss', request_json='{}',
                             path=source.name, width=1024, height=1440))
    request_hash = service._hash({'pipeline': 't2i.moss', 'request': run['hybrid']['request']['image']})
    if receipt == 'checkpoint':
        run['hybrid']['checkpoints'] = {'composition': [{'hash': request_hash, 'outputs': [art.id]}]}
    else:
        run['hybrid']['pending'] = {'composition': {'hash': request_hash, 'pipeline': 't2i.moss',
                                                   'count': 1, 'job_id': ticket['job_id'], 'after': 0}}
    service.put_state(store, row.id, state)
    before = store.get(Episode, row.id).model_dump()
    before_bytes = source.read_bytes()
    jobs = len(store.jobs('queued', 'running', 'done', 'failed', 'cancelled'))
    ep = get(c, ep)
    response = render_panel(c, ep, resume=True, count=None)
    assert response.status_code == 422 and 'use Draw to start a fresh composition' in response.text
    assert len(store.jobs('queued', 'running', 'done', 'failed', 'cancelled')) == jobs
    assert store.get(Episode, row.id).model_dump() == before
    assert source.read_bytes() == before_bytes and store.get(Artifact, art.id) is not None
    assert world.moss.requests == []
    assert {action for _, action in runner.render_todo(store.get(Episode, row.id))} == {'render'}
    # An old in-flight worker must also lose write ownership, not only explicit Resume.
    run['status'] = 'running';service.put_state(store, row.id, state)
    assert hs.active(store, row.id, rid) is None
    assert hs.saved(store, row.id, rid, 'composition', request_hash, world.settings.data_dir) is None
    assert not hs.progress(store, row.id, rid, 'correct')
    assert not hs.checkpoint(store, row.id, rid, 'late', request_hash, [art.id])
    assert not hs.finish(store, row.id, rid, [], [], [], {}, None, {}, {}, 'old-page-ticket')


@pytest.mark.parametrize('phase', ['initial', 'corrected', 'resumed'])
def test_single_person_identity_failure_stops_before_acceptance(settings, comic_hybrid_models, phase):
    from conftest import person_hybrid_pipelines
    from studio.comic import service
    from studio.engine.tagger import Tag
    from studio.jobs.store import Episode

    source = Scenery()
    pipelines = person_hybrid_pipelines(settings, source)
    recipe = next(p for p in pipelines if p.name == 'comic.hybrid')
    tagged = []
    def tag(image):
        tagged.append(image.size)
        valid = phase == 'resumed' or (phase == 'corrected' and len(tagged) == 1)
        return [Tag('short_hair' if valid else 'smile', 0, .9)]
    recipe.tagger.tag = tag
    with TestClient(create_app(settings, registry(*pipelines), ModelRegistry({})), base_url='http://127.0.0.1') as c:
        lead = character(c, 'Synthetic lead', 'short hair', [upload(c)])
        ep = new_episode(c, page_count=1)
        ep['pages'][0]['panels'][0].update(prompt='standing, park', leads=[lead])
        saved = save(c, ep)
        assert saved.status_code == 200, saved.text
        ep = saved.json();ticket = render_panel(c, ep)
        assert ticket.status_code == 202, ticket.text
        job = wait_for(c, ticket.json()['job_id'], 'done', 'failed')
        assert job['status'] == 'done', job['error']
        store = c.app.state.store;ep = get(c, ep)
        if phase == 'resumed':
            row = store.get(Episode, ep['id']);state = service.state(row)
            rid = state['hybrid_pages'][ep['pages'][0]['id']]
            state['runs'][rid]['hybrid']['segmentation']['analysis']['panels'][0]['people'][0]['tags'] = []
            service.put_state(store, row.id, state)
            def no_tag(image):raise AssertionError('unsafe saved identity must pause before correction or retagging')
            recipe.tagger.tag = no_tag
            ticket = render_panel(c, ep, resume=True, count=None)
            assert ticket.status_code == 202, ticket.text
            job = wait_for(c, ticket.json()['job_id'], 'done', 'failed')
            assert job['status'] == 'done', job['error']
        row = store.get(Episode, ep['id']);state = service.state(row)
        run = state['runs'][state['hybrid_pages'][ep['pages'][0]['id']]]
        assert run['hybrid']['phase'] == 'review' and 'uniquely identify' in run['hybrid']['review']
        assert run['status'] == 'failed'
        artifacts = store.job_artifacts(ticket.json()['job_id'])
        if phase != 'resumed':
            assert sum(a.pipeline == 'inpaint.anima' for a in artifacts) == (phase == 'corrected')
            # An unidentified composed person redraws its frame (one resize cut each) first.
            assert sum(a.pipeline == 'comic.page_cut' for a in artifacts) == (hybrid.FRAME_REDRAWS if phase == 'initial' else 0)
            assert (f'after {hybrid.FRAME_REDRAWS} frame redraws' in run['hybrid']['review']) == (phase == 'initial')
            assert get(c, ep)['pages'][0]['panels'][0]['image_id'] is None
        else:
            assert artifacts == []
            assert get(c, ep)['pages'][0]['panels'][0]['image_id'] == ep['pages'][0]['panels'][0]['image_id']


def test_a_cast_stage_lead_is_identified_with_its_slot_count_tag_outside_the_prompt(world):
    # Live: a boy shared "long_sleeves, ahoge" with the heroine, whose sheet named no gender.
    from studio.comic import service
    from studio.jobs.store import Episode, Job

    c = world.c;art = upload(c)
    lead = character(c, 'Hana', 'brown hair, long hair', [art])
    ep = new_episode(c, page_count=1)
    ep['pages'][0]['panels'][0].update(prompt='standing, park', leads=[lead])
    ep = save(c, ep).json()
    store = c.app.state.store;row = store.get(Episode, ep['id']);state = service.state(row)
    state['cast'] = [{'gender': 'female', 'name': 'Hana', 'sheet_id': lead, 'chosen_id': '00000000-0000-0000-0000-000000000001',
                      'candidates': [{'id': '00000000-0000-0000-0000-000000000001', 'job_id': 1, 'seed': 1, 'tags': '',
                                      'artifact_id': art, 'status': 'done'}]}]
    service.put_state(store, row.id, state)
    ticket = render_panel(c, get(c, ep))
    assert ticket.status_code == 202, ticket.text
    request = json.loads(store.get(Job, ticket.json()['job_id']).request_json)
    assert request['actors'][f'lead:{lead}']['count'] == '1girl'
    assert '1girl' not in request['image']['prompt']


@pytest.mark.parametrize('failure', ['missing_file', 'wrong_pipeline', 'extra_output'])
def test_unfinished_step_recovery_refuses_missing_or_ambiguous_saved_outputs(world, monkeypatch, failure):
    from studio.comic import hybrid, hybrid_service as hs, service
    from studio.jobs.store import Artifact, Job

    store = world.c.app.state.store
    job = store.add(Job(pipeline='comic.hybrid', request_json='{}', status='cancelled'))
    run = {'job_id': job.id, 'hybrid': {}}
    ep = SimpleNamespace(id='synthetic-recovery')
    monkeypatch.setattr(hs, 'active', lambda *args: (ep, {}, run, None))
    monkeypatch.setattr(service, 'put_state', lambda *args: None)
    assert hs.begin_step(store, ep.id, 'run', 'composition', 'request-hash', 't2i.moss', 1)
    count = 2 if failure == 'extra_output' else 1
    for i in range(count):
        path = world.settings.data_dir / f'recovered-{i}.png'
        if failure != 'missing_file':Image.new('RGB', (16,16)).save(path)
        store.add(Artifact(job_id=job.id, pipeline='inpaint.anima' if failure == 'wrong_pipeline' else 't2i.moss',
                           request_json='{}', path=path.name, width=16, height=16))
    with pytest.raises(hybrid.Review, match='missing artifact|ambiguous outputs'):
        hs.saved(store, ep.id, 'run', 'composition', 'request-hash', world.settings.data_dir)
    assert run['hybrid'].get('checkpoints', {}) == {}


def two_people_in_a_column(c):
    """Page 1: two full-height columns; the right one (panel 1) draws two leads side by side at
    0.35 wide to tall, the left one scenery. Both leads have a saved reference picture."""
    import copy

    from studio.comic.models import rect

    leads =[character(c, name, tags, [upload(c)]) for name, tags in (('Mina', 'mina, 1girl'), ('Hana', 'hana, 1girl'))]
    ep = new_episode(c, page_count=1)
    first = ep['pages'][0]['panels'][0]
    ep['pages'][0]['panels'] = [
        {**copy.deepcopy(first), 'id': str(uuid.uuid4()), 'order': 0, 'polygon': rect(.5, .05, .45, .9),
         'prompt': '2girls, wide shot, park', 'shot': 'wide', 'leads': leads, 'lines': []},
        {**copy.deepcopy(first), 'id': str(uuid.uuid4()), 'order': 1, 'polygon': rect(.05, .05, .43, .9),
         'prompt': 'empty park, trees', 'lines': []},
    ]
    ep['pages'][0]['bubbles'] = []
    r = save(c, ep)
    assert r.status_code == 200, r.text
    return r.json()


def test_draw_refuses_people_in_a_too_narrow_frame_and_the_preflight_lists_it(world, monkeypatch):
    # A MOSS page put two people in a 0.4 column and drew one out of its frame, after four GPU
    # minutes. Draw refuses before queueing, naming the frame, and Run to end shows the same reason.
    from studio.comic import runner

    c = world.c;ep = two_people_in_a_column(c)
    store = c.app.state.store
    before = len(store.jobs('queued', 'running', 'done', 'failed', 'cancelled'))
    r = render_panel(c, ep, count=None)
    assert r.status_code == 422, r.text
    why = r.json()['detail']
    assert ('Page 1: the right full-height panel (panel 1) is 0.35 wide to tall, too narrow for its 2 people '
            'side by side, which need at least 0.90. Choose another layout in This page › Choose layout') in why
    assert len(store.jobs('queued', 'running', 'done', 'failed', 'cancelled')) == before and world.moss.requests == []
    # The preflight, with the panel script accepted and the layout settled (neither is this test's subject).
    monkeypatch.setattr(runner, 'script_todo', lambda ep, stage: 'accepted')
    monkeypatch.setattr(runner, 'layout_todo', lambda ep: {'ask': [], 'review': [], 'wait': []})
    pf = c.post(f"/comics/{ep['id']}/run-to-end/preflight", json={'formats': ['png']}).json()
    assert why in pf['blocking']


def test_draw_refuses_a_frame_too_small_to_find_and_the_preflight_lists_it(world, monkeypatch):
    # Live: a template's 4.5%-high strip was never drawn as a frame of its own, after four GPU minutes.
    import copy

    from studio.comic import runner
    from studio.comic.models import rect

    c = world.c;ep = new_episode(c, page_count=1)
    first = ep['pages'][0]['panels'][0]
    ep['pages'][0]['panels'] = [
        {**copy.deepcopy(first), 'id': str(uuid.uuid4()), 'order': 0, 'polygon': rect(.05, .05, .9, .8), 'prompt': 'empty park', 'lines': []},
        {**copy.deepcopy(first), 'id': str(uuid.uuid4()), 'order': 1, 'polygon': rect(.05, .88, .9, .05), 'prompt': 'trees', 'lines': []},
    ]
    ep['pages'][0]['bubbles'] = []
    r = save(c, ep)
    assert r.status_code == 200, r.text
    ep = r.json();store = c.app.state.store
    before = len(store.jobs('queued', 'running', 'done', 'failed', 'cancelled'))
    r = render_panel(c, ep, count=None)
    assert r.status_code == 422, r.text
    why = r.json()['detail']
    assert ('Page 1: the bottom full-width panel (panel 2) is 90% of the page wide and 5% high, smaller than the '
            '12% by 8% a drawn frame is found at. Choose another layout in This page › Choose layout') in why
    assert len(store.jobs('queued', 'running', 'done', 'failed', 'cancelled')) == before and world.moss.requests == []
    monkeypatch.setattr(runner, 'script_todo', lambda ep, stage: 'accepted')
    monkeypatch.setattr(runner, 'layout_todo', lambda ep: {'ask': [], 'review': [], 'wait': []})
    pf = c.post(f"/comics/{ep['id']}/run-to-end/preflight", json={'formats': ['png']}).json()
    assert why in pf['blocking']


def test_resume_of_a_retained_attempt_on_a_too_narrow_frame_is_accepted(world, monkeypatch):
    # A page drawn before the guard keeps its saved composition: Resume never redraws it, so it is not refused.
    import json

    from studio.comic import hybrid_service as hs
    from studio.comic import service
    from studio.jobs.store import Episode, Job

    c = world.c;ep = two_people_in_a_column(c)
    store = c.app.state.store
    row = store.get(Episode, ep['id'])
    with monkeypatch.context() as m:
        m.setattr(hs, 'cramped', lambda page: [])
        hs.start(store, lambda name, request: store.add(Job(pipeline=name, request_json=json.dumps(request), status='failed')),
                 row, row.revision, 'before-the-guard', ep['pages'][0]['panels'][0]['id'])
    row = store.get(Episode, ep['id']);state = service.state(row)
    for run in state['runs'].values():
        run['status'] = 'failed'
    service.put_state(store, row.id, state)
    ep = get(c, ep)
    assert render_panel(c, ep, count=None).status_code == 422  # a fresh Draw still is
    r = render_panel(c, ep, resume=True, count=None)
    assert r.status_code == 202, r.text
    wait_for(c, r.json()['job_id'], 'done', 'failed')
