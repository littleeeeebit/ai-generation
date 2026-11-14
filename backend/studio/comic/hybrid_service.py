"""Durable ownership and step receipts for the unified comic page recipe."""

import copy
import json
import secrets
import uuid

from studio.comic import hybrid, pagelayout, prompts, service
from studio.comic.models import Detail, PanelCandidate, PanelCandidates
from studio.jobs.store import Artifact


def adopt(ep):
    """Project the next workflow without changing stored artwork or historical requests. The stored
    stage state is edited as stored: service.state() hands the held fields back to their documents
    (service._sfx_storage), and a copy without them would read its pages and script without them."""
    st = json.loads(ep.stage_state_json)
    st['renderer'] = 'hybrid'
    return ep.model_copy(update={'stage_state_json': json.dumps(st)})


def specification(page, sc, es, ps):
    """The page's actors and panels as the hybrid recipe draws them. `ps`: every page of the episode,
    whose scene panels give a scene's derived staging. It is required: a scene spanning pages derives
    another staging from one page alone, and a hash made so would stale a finished page."""
    actors, panels = {}, []
    extras = {str(e.id): e for e in sc.extras}
    for p in page.in_order():
        resolved = prompts.resolve(p, sc, es)
        for key in p.cast():
            if key.startswith("lead:"):
                sheet = sc.sheets.characters[int(key[5:])]
                actors[key] = {"name": sheet.name, "tags": sheet.tags, "reference": None,
                               "loras": prompts.merge([r.model_dump() for r in es.style_loras], sheet.loras)}
            else:
                extra = extras[key[6:]]
                actors[key] = {"name": extra.name, "tags": extra.tags, "reference": None, "loras": []}
        scene = prompts.join(p.prompt, p.shot or "", p.angle or "", resolved.location.tags if resolved.location else "",
                             resolved.scene.lighting_tags if resolved.scene else "", resolved.scene.time_tags if resolved.scene else "")
        if prompts.colour_mode(p, es) == "monochrome":
            scene = "monochrome, greyscale, " + scene
        panel = {"id": str(p.id), "description": scene, "cast": p.cast(),
                 "loras": resolved.location.loras if resolved.location else []}
        if p.outfits:
            panel['outfits'] = p.outfits
        # A panel scripted with prose is drawn from its tags, its scene's setting, its prose and the
        # staging sentence the Anima path ends with (hybrid.scene_prompt); one without hashes as before.
        if p.prose:
            hint = service.render_hint(p, sc, es, ps)[0] if p.scene_id is not None else None
            panel["prose"] = " ".join(t for t in (resolved.scene.setting if resolved.scene else "", p.prose, hint) if t)
        panels.append(panel)
    return actors, panels


def cramped(page) -> list[str]:
    """Why a fresh composition of the page would be refused: each frame too narrow for its people
    (layouts.narrow) and each frame smaller than the renderer finds (layouts.undrawn), named as the
    composition prompt names it. The run's preflight lists the same."""
    from studio.comic import layouts

    found, small = layouts.cramped(page), layouts.undrawn(page)
    if not found and not small:
        return []
    try:
        labels = [label.lower() for label in hybrid.frame_structure(page)[1]]
    except hybrid.Review:  # the composition refuses this page on its own; name frames by number
        labels = [f"panel {i + 1}" for i in range(len(page.panels))]
    return [f"Page {page.index + 1}: the {labels[c['panel']]} (panel {c['panel'] + 1}) is {c['ratio']:.2f} wide to tall, "
            f"too narrow for its {c['people']} people side by side, which need at least {c['needs']:.2f}. "
            "Choose another layout in This page › Choose layout, then Draw." for c in found] + [
        f"Page {page.index + 1}: the {labels[c['panel']]} (panel {c['panel'] + 1}) is {c['width']:.0%} of the page wide "
        f"and {c['height']:.0%} high, smaller than the {layouts.DRAWN[0]:.0%} by {layouts.DRAWN[1]:.0%} a drawn frame "
        "is found at. Choose another layout in This page › Choose layout, then Draw." for c in small]  # fmt: skip


def input_hash(page, sc, es, ps):
    # Perimeter markings belong to final cleanup, so changing them can reuse the saved drawing.
    actors, panels = specification(page, sc, es, ps)
    return service._hash({"version": hybrid.VERSION, "pipeline": "comic.hybrid", "actors": actors, "panels": panels,
                          "geometry": [p.polygon for p in page.in_order()], "style": es.style_tags,
                          "correction": hybrid.CORRECTION, "canvas": hybrid.CANVAS, "adapter": "v2a-pre2"})


def edge_current(panel, st):
    """A saved marking changes final crops, while the generation hash stays resumable."""
    producer=next((r for r in reversed(st['runs'].values()) if r.get('stage')=='render'
                   and panel.image_id in r.get('outputs',[]) and (r.get('snapshot') or {}).get('renderer')=='hybrid'),None)
    return producer is None or producer['snapshot'].get('edge_marking',{'edge_intent':'unclassified','edge_source':None}) == {
        'edge_intent':panel.edge_intent,'edge_source':panel.edge_source}


def edge_problem(page, st):
    """A crop that predates the user's perimeter decision cannot be exported as that decision."""
    for panel in page.in_order():
        if not edge_current(panel,st):
            return (f'page {page.index+1}, panel {panel.order+1}: perimeter artwork changed; '
                    'use saved-stage processing to apply the current marking before export')
    return None


def start(store, submit, ep, revision, request_id, panel_id, resume=False):
    ep = adopt(ep)
    st = service.state(ep)
    if request_id in st['requests']:
        run = st['runs'][st['requests'][request_id]]
        return {"run_id": run['id'], "job_id": run['job_id'], "revision": ep.revision}
    if ep.revision != revision:
        raise service.Conflict("the episode changed; reload it before rendering")
    ps, sc, es = service.pages(ep), service.script(ep), service.settings(ep)
    target = service.panel(ps, panel_id)
    if target is None:
        raise service.Invalid("the panel is not in this episode")
    page = service.page_with(ps, target)
    for p in page.in_order():
        service.resolved(p, sc, es, ps)
    h = input_hash(page, sc, es, ps)
    if any((r := service._current_run(st, str(p.id))) and r['status'] == 'running' for p in page.panels):
        raise service.Invalid("this page is already rendering")
    # A resume keeps the composition already drawn, so only a fresh one is refused.
    if not resume and (why := cramped(page)):
        raise service.Invalid(" ".join(why))
    old = next((r for r in reversed(list(st['runs'].values()))
                if r.get('page_id') == str(page.id) and r.get('hybrid') and r.get('input_hash') == h), {}) if resume else {}
    carry = copy.deepcopy(old.get('hybrid', {}))
    if resume and not carry:
        raise service.Invalid('no saved hybrid attempt matches this page; use Draw to start a fresh composition')
    resumed_from = old.get('id') if carry else None
    if carry:
        request = copy.deepcopy(carry['request'])
        if 'segmentation' not in carry and old['status'] == 'done' and carry.get('analysis'):
            carry['segmentation'] = {'v': 1, 'analysis': copy.deepcopy(carry['analysis'])}
    else:
        actors, panels = specification(page, sc, es, ps)
        from studio.comic import cast_stage

        # A lead the cast stage made keeps its slot's count tag, so a boy is never taken for a girl lead.
        genders = {s.sheet_id: s.gender for s in cast_stage.read(ep) or [] if s.sheet_id is not None}
        for key, actor in actors.items():
            if key.startswith('lead:'):
                actor['reference'] = service.picture(store, int(key[5:]))
                if actor['reference'] is None:
                    raise service.Invalid(f"{actor['name']} needs a saved character reference before hybrid rendering")
                if (gender := genders.get(int(key[5:]))) is not None:
                    actor['count'] = cast_stage.GENDER[gender].split(',')[0]
        candidates = [key for key, actor in actors.items() if actor['reference'] is not None]
        lead = max(candidates, key=lambda key: ('faceless' not in actors[key]['tags'], sum(key in p['cast'] for p in panels))) if candidates else None
        seed = secrets.randbelow(2**32)
        try:
            composition = hybrid.composition_prompt(page, panels, actors, es.style_tags)
        except hybrid.Review as e:
            raise service.Invalid(str(e)) from e
        # MOSS 4's negative: started from the scaffold, MOSS splits a large frame into panels of its own
        image = {"prompt": composition, "negative_prompt": pagelayout.NEGATIVE,
                 "variant": "base", "reference_strength": 1, "ratios": ["1024:1440"], "megapixels": 1.40625,
                 "steps": 50, "cfg": 3, "shift": 5, "uncond_skip_layer": 22, "seed": seed, "batch": 1}
        if lead is not None:image['reference'] = actors[lead]['reference']
        frames = [[(x * hybrid.CANVAS[0], y * hybrid.CANVAS[1]) for x, y in p.polygon] for p in page.in_order()]
        request = {"image": image, "actors": actors, "panels": panels, "style": es.style_tags, "frames": frames}
    rid = str(uuid.uuid4());request |= {"episode_id": ep.id, "run_id": rid}
    job = submit('comic.hybrid', request)
    concrete = json.loads(job.request_json)
    panel_runs = {str(p.id): str(uuid.uuid4()) for p in page.panels};seed = concrete['image']['seed']
    for p in page.in_order():
        pid = str(p.id);r = prompts.resolve(p, sc, es);fin = prompts.finalise(r.prompt, prompts.colour_mode(p, es), 'render')
        group = PanelCandidates(count=1, base_seed=seed, items=[PanelCandidate(index=0, seed=seed)])
        snap = service._snapshot(r, fin, concrete['image'], None, p, group, None, None, None)
        snap |= {"renderer": "hybrid", "page_run": rid, "picture": {"lead": None, "artifact_id": concrete['image'].get('reference')},
                 "skipped": [], "hybrid_version": hybrid.VERSION}
        pr = {"id": panel_runs[pid], "stage": "render", "targets": [pid], "request_id": f"{request_id}:{pid}",
              "input_hash": h, "job_id": job.id, "status": "running", "outputs": [], "error": None, "steps": [],
              "attention": None, "snapshot": snap, "resumed_from": resumed_from,
              "keep": None, "detail_hash": service.detail_hash(es), "phase": "rendering"}
        service.put_group(pr, group);st['runs'][pr['id']] = pr;st['panels'][pid] = {**st['panels'].get(pid, {}), "run_id": pr['id']}
    carry.update(request=concrete, phase='queued', review=None)
    carry.setdefault('source_page', page.model_dump(mode='json'))
    st['runs'][rid] = {"id": rid, "stage": "page", "page_id": str(page.id), "targets": list(panel_runs), "panel_runs": panel_runs,
                       "input_hash": h, "job_id": job.id, "status": "running", "outputs": [], "error": None, "attention": None,
                       "steps": [], "request_id": request_id, "hybrid": carry, "timing": {},
                       "resumed_from": resumed_from}
    st.setdefault('hybrid_pages', {})[str(page.id)] = rid;st['requests'][request_id] = panel_runs[panel_id]
    ep = service._write(store, ep, revision, stage_state_json=json.dumps(st))
    return {"run_id": panel_runs[panel_id], "job_id": job.id, "revision": ep.revision}


def active(store, episode_id, run_id):
    got = service._running(store, episode_id, run_id)
    if got is None:return None
    ep, st, run = got
    page = next((p for p in service.pages(ep) if str(p.id) == run['page_id']), None)
    if page is None or run.get('cancel_requested') or input_hash(page, service.script(ep), service.settings(ep), service.pages(ep)) != run['input_hash']:
        return None
    return ep, st, run, page


def progress(store, episode_id, run_id, phase, **values):
    got = active(store, episode_id, run_id)
    if got is None:return False
    ep, st, run, _ = got;run['hybrid'].update(phase=phase, **values)
    analysis = run['hybrid'].get('analysis', {})
    for pid, rid in run['panel_runs'].items():
        panel = next((p for p in analysis.get('panels', []) if p['id'] == pid), {})
        st['runs'][rid]['snapshot']['hybrid'] = {
            'phase': phase, 'raw': analysis.get('raw'), 'composite': run['hybrid'].get('composite'),
            'people': panel.get('people', []), 'attempts': panel.get('attempts', []),
            'init_source': panel.get('init_source'), 'review': None}
    service.put_state(store, ep.id, st)
    return True


def checkpoint(store, episode_id, run_id, key, request_hash, outputs):
    got = active(store, episode_id, run_id)
    if got is None:return False
    ep, st, run, _ = got
    run['hybrid'].setdefault('checkpoints', {}).setdefault(key, []).append({"hash": request_hash, "outputs": outputs})
    service.put_state(store, ep.id, st)
    return True


def begin_step(store, episode_id, run_id, key, request_hash, pipeline, count):
    got = active(store, episode_id, run_id)
    if got is None:return False
    ep, st, run, _ = got
    made = store.job_artifacts(run['job_id'])
    run['hybrid'].setdefault('pending', {})[key] = {
        'hash': request_hash, 'pipeline': pipeline, 'count': count,
        'job_id': run['job_id'], 'after': max((a.id for a in made), default=0)}
    service.put_state(store, ep.id, st)
    return True


def saved(store, episode_id, run_id, key, request_hash, data_dir):
    got = active(store, episode_id, run_id)
    if got is None:return None
    checkpoints = got[2]['hybrid'].get('checkpoints', {}).get(key, [])
    match = next((c for c in reversed(checkpoints) if c['hash'] == request_hash), None)
    if match is None:
        # The queue saves each yielded image before a generator can finish or be cancelled.
        pending = got[2]['hybrid'].get('pending', {}).get(key)
        if pending is None or pending['hash'] != request_hash:return []
        made = [a for a in store.job_artifacts(pending['job_id']) if a.id > pending['after']]
        if not made:return []
        if any(a.pipeline != pending['pipeline'] for a in made) or len(made) > pending['count']:
            raise hybrid.Review(f'saved hybrid step {key} has ambiguous outputs; inspect it before restarting')
        if len(made) < pending['count']:
            if pending['pipeline'] == 'comic.page_cut':return []  # deterministic cuts can safely finish again
            raise hybrid.Review(f'saved hybrid step {key} is incomplete; inspect it before restarting')
        match = {'hash': request_hash, 'outputs': [a.id for a in made]}
    for id in match['outputs']:
        art = store.get(Artifact, id)
        if art is None or not (data_dir / art.path).is_file():
            raise hybrid.Review(f"saved hybrid step {key} has a missing artifact; inspect it before restarting")
    if not any(c == match for c in checkpoints):
        checkpoint(store, episode_id, run_id, key, request_hash, match['outputs'])
    return match['outputs']


def review(store, episode_id, run_id, message):
    got = active(store, episode_id, run_id)
    if got is None:return
    ep, st, run, _ = got
    run['hybrid'].update(phase='review', review=message)
    run.update(status='failed', error=message, attention=message)
    for rid in run['panel_runs'].values():
        pr = st['runs'][rid];pr.update(status='failed', error=message, attention=message)
        pr['snapshot'].setdefault('hybrid', {}).update(phase='review', review=message)
        group = service.group_of(pr);group.items[0].status='failed';group.items[0].error=message;service.put_group(pr,group)
    service._write(store, ep, ep.revision, stage_state_json=json.dumps(st))


def build_page(page, frames, cuts, annotations, polygons=None, *, keep_layout=False):
    from studio.comic.models import Region, SpeakerAnchor

    page=page.model_copy(deep=True)
    for i, (p, box, art, people) in enumerate(zip(page.in_order(), frames, cuts, annotations, strict=True)):
        x0,y0,x1,y1=box
        if not keep_layout:
            p.polygon=[(x0/1024,y0/1440),(x1/1024,y0/1440),(x1/1024,y1/1440),(x0/1024,y1/1440)]
            if polygons is not None:p.polygon=[(x/1024,y/1440) for x,y in polygons[i]]
            p.border.enabled=False
        service._show([page],p,art,None,(x1-x0,y1-y0) if keep_layout else
                      (round(x1*1702/1024)-round(x0*1702/1024),round(y1*2400/1440)-round(y0*2400/1440)))
        p.crop.mode='contain';p.anchors=[];p.protected=[]
        for person in people:
            a,b,c,d=person['head'];w,h=x1-x0,y1-y0
            if person['cast'] is not None:p.anchors.append(SpeakerAnchor(speaker_ref=person['cast'],point=((a+c)/2/w,(b+d)/2/h),source='staging',confirmed=True))
            if person.get('source')=='fragment':continue  # a body, not a head: its detection's `fragments`
            p.protected.append(Region(x=max(0,a/w),y=max(0,b/h),w=min(1,c/w)-max(0,a/w),h=min(1,d/h)-max(0,b/h)))
    for b in page.bubbles:
        b.position_locked=False;b.tail=None;b.mode='vector';b.generated=None
    return page


def finish(store, episode_id, run_id, frames, cuts, annotations, timing, placed, records, detections, page_ticket):
    got = active(store, episode_id, run_id)
    if got is None:return False
    ep, st, run, before = got
    if service._hash(before.model_dump(mode='json')) != page_ticket:
        raise hybrid.Review("the page changed during final placement; resume to place its current dialogue")
    ps=service.pages(ep);page=placed
    if page.id != before.id or [p.id for p in page.in_order()] != [p.id for p in before.in_order()]:
        raise ValueError("the hybrid result does not belong to the queued page")
    ps=[page if p.id==page.id else p for p in ps]
    h = input_hash(page, service.script(ep), service.settings(ep), ps)
    for p, art in zip(page.in_order(),cuts,strict=True):
        pr=st['runs'][run['panel_runs'][str(p.id)]];group=service.group_of(pr);item=group.items[0]
        item.raw_artifact_id=art;item.status='rendered';item.seconds=timing['total'];item.detail=Detail(hash=pr['detail_hash'],status='disabled')
        service._select(group);group.timing=timing;service.put_group(pr,group)
        pr.update(input_hash=h,status='review',outputs=[art],phase='done')
        pr['snapshot'].setdefault('hybrid', {}).update(phase='done', review=None)
        pr['snapshot']['edge_marking']={'edge_intent':p.edge_intent,'edge_source':p.edge_source}
        p.seed=item.seed
        pr['snapshot']['geometry'].update(polygon=[list(v) for v in p.polygon],render_size=list(p.render_size),clamped=False,crop=p.crop.model_dump(mode='json'))
    run.update(input_hash=h,status='done',outputs=cuts,timing=timing)
    run['hybrid'].update(phase='done',frames=frames,annotations=annotations,placement=records,detections=detections)
    for p, art in zip(page.in_order(), cuts, strict=True):
        st.setdefault('occupancy', {})[str(p.id)] = {
            'image_id': art, 'v': service.bubbles.DETECT_VERSION, 'run_id': run_id, **detections[str(p.id)]}
    shown = service.shown_ids(ps, st, service.post_view(ps, st, service.script(ep), service.settings(ep))[3])
    recs = service.detections(st, shown)
    checks = service.staging_view(ps, service.script(ep), service.settings(ep), recs)
    st.setdefault('bubbles', {})[str(page.id)] = {
        'run_id': run_id, 'hash': service.placement_hash(page, shown, recs, checks),
        'placements': records, 'v': service.bubbles.VERSION}
    service._write(store,ep,ep.revision,pages_json=service._dump(ps),stage_state_json=json.dumps(st))
    return True
