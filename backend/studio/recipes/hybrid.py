"""The resumable production MOSS-page → masked Anima → Korean lettering recipe."""

import copy
import math
import time
from typing import Literal

import cv2
import numpy as np
from PIL import Image, ImageChops
from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, model_validator

from studio.comic import bubbles, hybrid, hybrid_service, lettering, pagelayout, prompts, service
from studio.comic import outfits
from studio.comic.models import Outfits
from studio.engine.comic_dependencies import require_hybrid
from studio.jobs.store import Artifact
from studio.pipelines.base import Cancelled
from studio.recipes.base import check_step


class Actor(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: str = Field(max_length=100)
    tags: str = Field(max_length=2000)
    reference: int | None = None
    loras: list[dict] = Field(default_factory=list, max_length=8)
    # The lead's count tag from the cast slot that made the sheet (a sheet's tags name no gender):
    # identification, and a prose panel's Danbooru count tags (hybrid.people_tags). Never in the
    # page's input hash: a slot's gender does not change once its sheet is made.
    count: Literal['1girl', '1boy'] | None = None

    def identity(self, outfit=None) -> str:
        return prompts.join(self.count or '', outfits.wearing(self.tags, outfit))


class Panel(BaseModel):
    model_config = ConfigDict(extra='forbid')
    id: str
    description: str = Field(max_length=4000)
    prose: str = Field('', max_length=2000)
    outfits: Outfits = Field(default_factory=dict)
    cast: list[str] = Field(max_length=12)
    loras: list[dict] = Field(default_factory=list, max_length=8)


class HybridRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    episode_id: str
    run_id: str
    image: dict
    actors: dict[str, Actor] = Field(max_length=32)
    panels: list[Panel] = Field(min_length=1,max_length=8)
    style: str = Field('',max_length=2000)
    # Each panel's frame on the canvas, in reading order: the composition starts from their
    # scaffold (comic.page_scaffold), as MOSS 4 found it must to keep a layout's proportions.
    # Absent on attempts saved before it, whose composition from noise a resume still reuses.
    frames: list[list[tuple[float,float]]] | None = Field(None,min_length=1,max_length=8)

    @model_validator(mode='after')
    def _steps(self,info:ValidationInfo):
        require_hybrid(info.context)
        if len({p.id for p in self.panels}) != len(self.panels):raise ValueError('duplicate hybrid panel IDs')
        if any(len(set(p.cast))!=len(p.cast) or set(p.cast)-self.actors.keys() for p in self.panels):
            raise ValueError('hybrid panel cast is not uniquely bound')
        if any(p.outfits.keys() - set(p.cast) for p in self.panels):
            raise ValueError('an outfit must belong to someone in the panel cast')
        self.image=check_step(info,'t2i.moss',{**self.image,'variant':'base','batch':1})
        cast={key:a.model_dump() for key,a in self.actors.items()}
        for p in self.panels:
            for key in p.cast:
                a=self.actors[key]
                if key.startswith('lead:') and a.reference is None:raise ValueError(f'{a.name} needs a reference')
                if a.reference is None:continue
                check_step(info,'inpaint.anima',{**hybrid.CORRECTION,'prompt':hybrid.correction_prompt(self.style,cast[key],p.description,cast,outfit=p.outfits.get(key)),
                    'negative_prompt':hybrid.NEGATIVE,'loras':prompts.merge(a.loras,p.loras),
                    'snapref':{'images':[a.reference],'mode':'cs','strength':0,'megapixels':1,'version':'v2a-pre2'}},
                    {'source':'image','mask':'mask'})
        if self.frames is not None and len(self.frames)!=len(self.panels):raise ValueError('one frame per hybrid panel')
        for name in ('comic.hybrid_crop','comic.hybrid_mask','comic.hybrid_composite','sam.mask','comic.page_cut','comic.page_scaffold'):
            if name not in (info.context or {}).get('pipelines',{}):raise ValueError(f'the hybrid workflow needs {name}')
        return self


class ComicHybrid:
    name='comic.hybrid'
    Request=HybridRequest

    def __init__(self,settings,faces,bodies,sam,tagger):
        self.settings,self.faces,self.bodies,self.sam,self.tagger=settings,faces,bodies,sam,tagger

    def _image(self,ctx,id,mode='RGB'):
        def locate(store):
            art = store.get(Artifact, id)
            if art is None:
                raise hybrid.Review(f'hybrid artifact #{id} is missing')
            return self.settings.data_dir / art.path
        path=ctx.with_store(locate)
        with Image.open(path) as im:return im.convert(mode)

    def _field(self,ctx,person,size):
        """A person's mask as a page-space boolean field."""
        a,b,c,d=person['box'];field=np.zeros((size[1],size[0]),bool)
        field[b:d,a:c]=np.asarray(self._image(ctx,person['mask'],'L').resize((c-a,d-b),Image.Resampling.NEAREST))>=128
        return field

    def _trim(self,req,ctx,person,lost,key):
        """Rewrite a person's mask without the page pixels it gave up; it must still hold its seeds."""
        mask=self._image(ctx,person['mask'],'L');a,b,c,d=person['box']
        local=Image.fromarray(lost[b:d,a:c].astype(np.uint8)*255).resize(mask.size,Image.Resampling.NEAREST)
        # widened by a scale step, so resizing the trimmed mask back cannot regain what it gave up
        r=math.ceil(max(mask.width/(c-a),mask.height/(d-b)))+1
        local=cv2.dilate(np.asarray(local),np.ones((2*r+1,2*r+1),np.uint8))
        [person['mask']]=self._step(req,ctx,key,'comic.hybrid_mask',
            {'source':person['source'],'polygons':hybrid.trim(mask,Image.fromarray(local))})
        seeds=lambda yes:[(p['x'],p['y']) for p in person['points'] if p['positive']==yes]
        hybrid.validate_mask(self._image(ctx,person['mask'],'L'),seeds(True),seeds(False))

    def _progress(self,req,ctx,phase,**values):
        ctx.check_cancel()
        if not ctx.with_store(lambda store:hybrid_service.progress(store,req.episode_id,req.run_id,phase,**values)):
            raise Cancelled
        ctx.progress(0)

    def _step(self,req,ctx,key,name,request,span=(0,1),duration=None):
        h=service._hash({'pipeline':name,'request':request})
        saved=ctx.with_store(lambda store:hybrid_service.saved(store,req.episode_id,req.run_id,key,h,self.settings.data_dir))
        if saved is None:raise Cancelled
        if saved:
            ctx.progress(span[1])
            return saved
        self._progress(req,ctx,key)
        count=len(request['boxes']) if name=='comic.page_cut' else 1
        if not ctx.with_store(lambda store:hybrid_service.begin_step(store,req.episode_id,req.run_id,key,h,name,count)):
            raise Cancelled
        started=time.monotonic()
        ids=ctx.step(name,request,span)
        if duration is not None:duration['seconds']=round(time.monotonic()-started,3)
        if not ctx.with_store(lambda store:hybrid_service.checkpoint(store,req.episode_id,req.run_id,key,h,ids)):
            raise Cancelled
        return ids

    def _frame_people(self,req,ctx,pi,frame,source,analysis,record,accept):
        """The frame's people, validated, then `accept`ed (segmented and identified); a failure of
        either redraws the frame, at most FRAME_REDRAWS times."""
        from studio.pipelines.t2i_moss import size

        labels=[line.split(':',1)[0] for line in req.image['prompt'].splitlines() if ' PANEL: ' in line]
        label=labels[pi] if len(labels)==len(req.panels) else f'PANEL {pi+1}'
        scene=hybrid.scene_prompt(req.panels[pi].model_dump(),{key:a.model_dump() for key,a in req.actors.items()})
        fw,fh=frame[2]-frame[0],frame[3]-frame[1]
        framing=hybrid.framing(req.panels[pi].description,hybrid.buckets((fw,fh))[0],(fw,fh))
        prompt=(f'One continuous anime illustration filling the image edge to edge. {hybrid.frame_style(req.panels[pi].description)} '
                f'Episode style: {req.style}.\n'
                +(f'{framing}\n' if framing else '')+
                f'The complete foreground cast has {len(req.panels[pi].cast)} people; show every member together. '
                'One camera view of one moment in one uninterrupted physical space. '
                'Show all scripted people together, visible at the same time in this single view. '
                'No inset portraits, separate views, dividing lines or inner panels.\n'
                f'{scene}\n'
                'Artwork only. No speech balloons, captions, lettering, text or background bystanders.')
        negative=pagelayout.negative(req.image.get('negative_prompt') or pagelayout.BASELINE,
            'text, lettering, comic page, manga page, multiple panels, split screen, inset portrait, collage, multiple views, '
            'dividing lines, inner borders, duplicate people, extra people, extra heads',hybrid.FRAME_STYLE_NEGATIVE)
        # A changed frame prompt gets a separate stream, excluding the former +1/+2 pair.
        stream=2+int(service._hash({'frame':pi,'prompt':prompt,'negative_prompt':negative})[:8],16)%(2**32-4)
        attempts=record.setdefault('attempts',[])
        original=source
        least=hybrid.least_people(req.panels[pi].description,len(req.panels[pi].cast))
        if 'init_source' not in record:
            record['init_source']=original
            for candidate in reversed(attempts):
                if not all(key in candidate for key in ('source','detected_bodies','detected_faces')):continue
                if candidate.get('failed')=='cast':continue  # its people passed, but were not the cast or off model
                try:
                    candidate_bodies=hybrid.foreground(candidate['detected_bodies'],len(req.panels[pi].cast),(fw,fh),
                                                       candidate['detected_faces'],least)
                    hybrid.face_owners(candidate_bodies,candidate['detected_faces'])
                except hybrid.Review:continue
                record['init_source']=candidate['source'];break
        for attempt in range(hybrid.FRAME_REDRAWS+1):
            if attempt>=len(attempts):attempts.append({'attempt':attempt,'artifact':source})
            receipt=attempts[attempt]
            if not attempt and analysis.get('assembled'):continue  # the scaffold's empty frame: drawn first
            if attempt:
                # Drawn at the SDXL size nearest the frame's shape, started from the frame centred in
                # it with its edges repeated, and cut back to the frame's shape (hybrid.cover).
                w,h=hybrid.buckets((fw,fh))[0]
                # With no saved drawing that passed the people check, the frame as drawn would carry its
                # wrong figures through a 0.9 redraw (live: two girls again). Its scaffold holds nothing
                # but the shape the bucket and the cut already give, and a 0.9 redraw from that flat
                # grey without a reference came back flat grey (live: 4 of 4), so it is drawn from text.
                start={}
                if record['init_source']!=original or req.frames is None:
                    [sketch]=self._step(req,ctx,f'redraw-sketch:{pi}','comic.hybrid_crop',
                        {'source':record['init_source'],'box':list(frame),'resize':False,'canvas':[w,h]})
                    start={'init':sketch,'strength':hybrid.REDRAW_STRENGTH}
                # No reference picture: the page's is one full-body standing picture of its first lead, and
                # MOSS pasted it beside his close-up as a second him (live: 3 of 4 redraws); a frame without
                # him would have him too. Identity comes from the cast lines and the correction's SnapRef.
                request={**req.image,'reference':None,'prompt':prompt,'negative_prompt':negative,'init':None,'strength':1,**start,'ratios':[f'{w}:{h}'],
                         'megapixels':w*h/1024**2,'seed':(req.image['seed']+pi*2+stream+attempt)%2**32}
                assert size(request['ratios'][0],request['megapixels'])==(w,h)
                self.sam.release()
                model=getattr(self.faces,'_model',None)
                if model is not None:model.to('cpu')
                duration={}
                [redrawn]=self._step(req,ctx,f'redraw:{pi}:{attempt}','t2i.moss',request,(.25,.27),duration=duration)
                if receipt.get('artifact')!=redrawn:
                    receipt.clear()
                    receipt.update(attempt=attempt,artifact=redrawn,**duration)
                    del attempts[attempt+1:]
                self._progress(req,ctx,f'redraw:{pi}:{attempt}',analysis=analysis)
                if 'drawn_faces' not in receipt:
                    receipt['drawn_faces']=[list(b) for b,_ in self.faces.detect(self._image(ctx,redrawn))]
                scaled,cut_box=hybrid.cover((w,h),(fw,fh),receipt['drawn_faces'],hybrid.shot_face(req.panels[pi].description))
                # The canonical outline now supplies rectangular layout borders. Keeping the old
                # raster sides also kept ticks from discarded dividers and neighbouring pictures.
                t=b=l=r=0
                if req.frames is None or not hybrid.rectangular(req.frames[pi]):
                    [init]=self._step(req,ctx,f'redraw-init:{pi}','comic.hybrid_crop',
                        {'source':record['init_source'],'box':list(frame),'resize':False})
                    t,b,l,r=hybrid.outline(np.asarray(self._image(ctx,init)))
                inside=[frame[0]+l,frame[1]+t,frame[2]-r,frame[3]-b]
                [resized]=self._step(req,ctx,f'redraw-resize:{pi}:{attempt}','comic.page_cut',
                    {'source':redrawn,'size':list(scaled),'boxes':[[cut_box[0]+l,cut_box[1]+t,cut_box[2]-r,cut_box[3]-b]]})
                [before]=self._step(req,ctx,f'redraw-inside:{pi}','comic.hybrid_crop',
                    {'source':original,'box':inside,'resize':False})
                [mask]=self._step(req,ctx,f'redraw-mask:{pi}','comic.hybrid_mask',
                    {'source':before,'polygons':[[(0,0),(fw-l-r-1,0),(fw-l-r-1,fh-t-b-1),(0,fh-t-b-1)]]})
                [source]=self._step(req,ctx,f'redraw-composite:{pi}:{attempt}','comic.hybrid_composite',
                    {'source':original,'pieces':[{'before':before,'corrected':resized,'mask':mask,'box':inside}]})
                ctx.engine.lend_if_cheap()
            cut=self._image(ctx,source).crop(frame)
            if receipt.get('source')!=source or 'detected_faces' not in receipt:
                receipt.pop('pose',None);receipt.pop('pose_scores',None)
                if not attempt:receipt['artifact']=source
                receipt.update(source=source,detected_bodies=self.bodies.persons(cut),detected_faces=self.faces.detect(cut))
            record.update(source=source,detected_bodies=receipt['detected_bodies'],detected_faces=receipt['detected_faces'])
            self._progress(req,ctx,f'validate-people:{pi+1}',analysis=analysis)
            checked=False
            try:
                bodies=hybrid.foreground(receipt['detected_bodies'],len(req.panels[pi].cast),cut.size,receipt['detected_faces'],least)
                hybrid.inner_border(cut,[body for body,_ in bodies])
                hybrid.cut_heads(receipt['detected_faces'],cut.size)
                owned=hybrid.face_owners(bodies,receipt['detected_faces'])
                keypoints=scores=None;keep=[]
                if bodies:
                    if 'pose' not in receipt:
                        norm=[[a/cut.width,b/cut.height,c/cut.width,d/cut.height] for (a,b,c,d),_ in bodies]
                        keypoints,scores,_=self.bodies.raw(cut,boxes=norm)
                        receipt.update(pose=keypoints.tolist(),pose_scores=scores.tolist())
                    keypoints,scores=np.asarray(receipt['pose']),np.asarray(receipt['pose_scores'])
                    for bi,((body,_),heads) in enumerate(zip(bodies,owned,strict=True)):
                        far=hybrid.distant(body,cut.size)
                        if hybrid.fragment(body,heads,keypoints[bi],scores[bi],far):continue
                        keep.append(bi)
                        crop=hybrid.crop_box(body,heads,cut.size)
                        hybrid.seeds(body,heads,keypoints[bi],scores[bi],
                                     [b for j,(b,_) in enumerate(bodies) if j!=bi],crop,far)
                # Fragments stay as drawn: out of segmentation and correction, counted by assign.
                record['fragments']=len(bodies)-len(keep)
                record['fragment_boxes']=[list(bodies[i][0]) for i in range(len(bodies)) if i not in keep]
                if keep:keypoints,scores=keypoints[keep],scores[keep]
                checked=True
                for bi,i in enumerate(keep):hybrid.proportion(owned[i],keypoints[bi],scores[bi],cut.size)
                accepted=accept(source,cut,[bodies[i] for i in keep],[owned[i] for i in keep],keypoints,scores)
            except hybrid.Review as e:
                receipt['review']=str(e)
                # Live: a boy shown only as an eye at the frame's corner was masked as that eye and
                # tagged 1girl. A frame whose people pass but cannot be identified is redrawn too, and
                # so is one whose person is drawn off model (hybrid.HEADS_MAX); neither starts a redraw.
                if checked:receipt['failed']='cast'
                self._progress(req,ctx,f'validate-people:{pi+1}',analysis=analysis)
                if attempt==hybrid.FRAME_REDRAWS:raise hybrid.Review(f'{label}: {e} after {attempt} frame redraws') from e
            else:
                receipt.pop('review',None);receipt.pop('failed',None)
                self._progress(req,ctx,f'validate-people:{pi+1}',analysis=analysis)
                return source,accepted

    def run(self,req,ctx):
        ticket=ctx.with_store(lambda store:hybrid_service.active(store,req.episode_id,req.run_id))
        # As sent: a field the request left out (a panel without prose) is not its default.
        if ticket is None or service._hash(ticket[2]['hybrid']['request']) != service._hash(req.model_dump(exclude_unset=True)):
            raise Cancelled
        started=time.monotonic()
        report = ctx.progress
        completed = 0.0
        def advance(value):
            nonlocal completed
            completed = max(completed, value)
            report(completed)
        ctx.progress = advance
        try:
            self._draw(req,ctx,started)
        except hybrid.Review as e:
            ctx.with_store(lambda store:hybrid_service.review(store,req.episode_id,req.run_id,str(e)))
        except Cancelled:
            raise
        except Exception as e:
            ctx.with_store(lambda store:hybrid_service.review(store,req.episode_id,req.run_id,str(e) or type(e).__name__))
            raise
        finally:
            ctx.progress = report
            self.sam.release()
            model = getattr(self.faces, '_model', None)
            if model is not None:
                model.to('cpu')
        return []

    def _draw(self,req,ctx,started):
        from studio.engine.tags import GENERAL

        image=req.image
        if req.frames is not None:
            [scaffold]=self._step(req,ctx,'scaffold','comic.page_scaffold',{'size':list(hybrid.CANVAS),'frames':req.frames})
            image={**image,'init':scaffold,'strength':service.PAGE_RENDER['strength']}
        cached=ctx.with_store(lambda store:hybrid_service.active(store,req.episode_id,req.run_id))
        if cached is None:raise Cancelled
        receipt=cached[2]['hybrid'].get('segmentation')
        redrawn=[]
        # A composition whose frames cannot be read is drawn again from the same scaffold with the
        # next seed. Each attempt is its own step, so a resume reuses every drawing already made.
        for attempt in range(hybrid.PAGE_REDRAWS+1):
            request=image if not attempt else {**image,'seed':(image['seed']+attempt)%2**32}
            [raw]=self._step(req,ctx,'composition' if not attempt else f'composition:{attempt}','t2i.moss',request,(0,.25))
            drawn=self._image(ctx,raw)
            if drawn.size!=hybrid.CANVAS:raise hybrid.Review('the composition has an unexpected canvas size')
            try:
                polygons=hybrid.frame_polygons(drawn,len(req.panels),req.frames);break
            except hybrid.Review as e:
                redrawn.append({'raw':raw,'review':str(e)})
                if attempt<hybrid.PAGE_REDRAWS:continue
                if req.frames is None:raise hybrid.Review(f'{e} after {attempt} page redraws')
                # Live: a page of four full-width rows (289, 250, 191 and 484 px) was drawn three times
                # with its rows evened out or merged. Its scaffold is then the page, and every frame
                # is drawn into it the way a failed frame is redrawn (_frame_people, `assembled`).
                raw=scaffold;drawn=self._image(ctx,raw)
                polygons=hybrid.frame_polygons(drawn,len(req.panels),req.frames)
        assembled=raw==image.get('init') and req.frames is not None
        image=drawn
        if receipt and receipt['v']==1 and receipt['analysis']['raw']==raw:
            analysis=copy.deepcopy(receipt['analysis'])
            source=analysis.get('source',raw)
            image=self._image(ctx,source)
            frames,polygons=analysis['frames'],analysis['frame_polygons']
            protected=Image.new('L',image.size)
            for panel, record in zip(req.panels, analysis['panels'], strict=True):
                for person in record['people']:
                    mask=self._image(ctx,person['mask'],'L');points=person['points']
                    hybrid.validate_mask(mask,[(p['x'],p['y']) for p in points if p['positive']],
                                         [(p['x'],p['y']) for p in points if not p['positive']])
                    a,b,c,d=person['box'];full=Image.new('L',image.size)
                    full.paste(mask.resize((c-a,d-b),Image.Resampling.NEAREST),(a,b))
                    hybrid.validate_separation(full,protected);protected=ImageChops.lighter(protected,full)
                assigned = hybrid.assign([set(p['tags']) for p in record['people']],
                                         {key: req.actors[key].identity(panel.outfits.get(key)) for key in panel.cast},record.get('fragments',0),
                                         hybrid.least_people(panel.description,len(panel.cast)))
                if assigned != [p['cast'] for p in record['people']]:
                    raise hybrid.Review('saved people no longer match their assigned character references')
        else:
            previous=cached[2]['hybrid'].get('analysis',{})
            source=raw
            analysis={'raw':raw,'frames':[],'panels':[],**({'redrawn':redrawn} if redrawn else {}),**({'assembled':True} if assembled else {})}
            self._progress(req,ctx,'validate-frames',analysis=analysis)
            frames=[(min(x for x,y in poly),min(y for x,y in poly),max(x for x,y in poly),max(y for x,y in poly)) for poly in polygons]
            ctx.engine.lend_if_cheap()
            analysis.update(frames=frames,frame_polygons=polygons);protected=Image.new('L',image.size)
            for pi,(frame,panel) in enumerate(zip(frames,req.panels,strict=True)):
                self._progress(req,ctx,f'segment:{pi+1}',analysis=analysis)
                found=[];record={'id':panel.id,'people':found}
                if previous.get('raw')==raw:
                    old=next((p for p in previous.get('panels',[]) if p['id']==panel.id),{})
                    record['attempts']=copy.deepcopy(old.get('attempts',[]))
                    if 'init_source' in old:record['init_source']=old['init_source']
                analysis['panels'].append(record)
                def accept(source,cut,bodies,owned,keypoints,scores,record=record,panel=panel,pi=pi,frame=frame,before=protected):
                    """Segment and identify one validated drawing of this frame; its people replace any
                    earlier attempt's. Returns the page's protected people after it."""
                    found=record['people']=[];protected=before
                    image=self._image(ctx,source)
                    for bi,((body,confidence),heads) in enumerate(zip(bodies,owned,strict=True)):
                        crop=shown=hybrid.crop_box(body,heads,cut.size)
                        # Seeded on what the frame shows, as validation seeded it: the grown crop may run past the
                        # frame (live: a bust whose body met the frame's bottom was refused when the crop grew below it).
                        positive,negative=hybrid.seeds(body,heads,keypoints[bi],scores[bi],[b for j,(b,_) in enumerate(bodies) if j!=bi],shown,
                                                       hybrid.distant(body,cut.size))
                        self._progress(req,ctx,f'segment:{pi+1}',analysis=analysis)
                        for grown in ('',':grown'):
                            # Corrected at an SDXL size: the crop grows to its shape, in the frame where it fits.
                            source_box=list(hybrid.bucket_box([crop[0]+frame[0],crop[1]+frame[1],crop[2]+frame[0],crop[3]+frame[1]],
                                                              frame,(0,0,image.width,image.height)))
                            crop=[source_box[0]-frame[0],source_box[1]-frame[1],source_box[2]-frame[0],source_box[3]-frame[1]]
                            [person_source]=self._step(req,ctx,f'crop:{pi}:{bi}{grown}','comic.hybrid_crop',{'source':source,'box':source_box},(.25,.27))
                            context=self._image(ctx,person_source);sx=context.width/(crop[2]-crop[0]);sy=context.height/(crop[3]-crop[1])
                            local=lambda point:(min(context.width-.001,max(0,(point[0]-crop[0])*sx)),min(context.height-.001,max(0,(point[1]-crop[1])*sy)))
                            pos,neg=list(map(local,positive)),list(map(local,negative))
                            points=[{'x':x,'y':y,'positive':yes} for yes,items in ((True,pos),(False,neg)) for x,y in items]
                            [mask_id]=self._step(req,ctx,f'mask:{pi}:{bi}{grown}','sam.mask',{'source':person_source,'points':points,'whole':hybrid.MASK_COVER[1]},(.27,.35))
                            mask=self._image(ctx,mask_id,'L')
                            # A mask running off a crop side inside the frame is cut there, and its correction
                            # ends in a seam (live: a sweater's blue changed at the crop's bottom edge).
                            wider=hybrid.reach(np.asarray(mask)>=128,crop,cut.size)
                            if grown or wider==crop:break
                            crop=wider
                        person={'source':person_source,'box':source_box,'crop':crop,'body':list(body),'confidence':confidence,
                                'faces':heads,'tags':[],'points':points,'mask':mask_id,'pose':keypoints[bi].tolist(),'pose_scores':scores[bi].tolist()}
                        found.append(person)
                        self._progress(req,ctx,f'validate-mask:{pi+1}',analysis=analysis)
                        hybrid.validate_mask(mask,pos,neg)
                        tags={t.name for t in self.tagger.tag(hybrid.masked_person(context,mask)) if t.category==GENERAL}
                        person['tags']=sorted(tags)
                        # A pixel two of this frame's people claim stays with the mask it lies deeper in;
                        # each mask that gives some up is rewritten and must still hold its own seeds.
                        field=lambda who:self._field(ctx,who,image.size)
                        for bj,other in enumerate(found[:-1]):
                            lose,yield_=hybrid.split_overlap(field(person),field(other))
                            if yield_.any():self._trim(req,ctx,other,yield_,f'mask-yield:{pi}:{bj}:{bi}')
                            if lose.any():self._trim(req,ctx,person,lose,f'mask-seam:{pi}:{bi}:{bj}')
                        fields=[field(who) for who in found];image_of=lambda f:Image.fromarray(f.astype(np.uint8)*255)
                        earlier=(np.asarray(before)>=128)|np.any(fields[:-1],axis=0)
                        hybrid.validate_separation(image_of(fields[-1]),image_of(earlier))
                        protected=image_of(earlier|fields[-1])
                        self._progress(req,ctx,f'identify:{pi+1}',analysis=analysis)
                    assigned=hybrid.assign([set(p['tags']) for p in found],{key:req.actors[key].identity(panel.outfits.get(key)) for key in panel.cast},
                                           record['fragments'],hybrid.least_people(panel.description,len(panel.cast)))
                    for person,key in zip(found,assigned,strict=True):person['cast']=key
                    return protected
                source,protected=self._frame_people(req,ctx,pi,frame,source,analysis,record,accept)
                image=self._image(ctx,source);analysis['source']=source
            self._progress(req,ctx,'segmented',analysis=analysis,
                           segmentation={'v':1,'analysis':copy.deepcopy(analysis)})
        # Fragments skip identity correction, but neither cleanup may erase their recorded extent.
        for frame,record in zip(frames,analysis['panels'],strict=True):
            for a,b,c,d in record.get('fragment_boxes',[]):
                box=(max(frame[0],math.floor(frame[0]+a)),max(frame[1],math.floor(frame[1]+b)),
                     min(frame[2],math.ceil(frame[0]+c)),min(frame[3],math.ceil(frame[1]+d)))
                if box[0]<box[2] and box[1]<box[3]:protected.paste(255,box)
        self._progress(req,ctx,'cleanup',analysis=analysis)
        self.sam.release()
        model=getattr(self.faces,'_model',None)
        if model is not None:model.to('cpu')
        pieces=[]
        cleanup=hybrid.balloon_mask(image,protected)
        if cleanup.getbbox():
            contours,_=cv2.findContours(np.asarray(cleanup),cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)
            polygons=[cv2.approxPolyDP(c,1,True).reshape(-1,2).tolist() for c in contours if cv2.contourArea(c)>0]
            [mask_id]=self._step(req,ctx,'cleanup-mask','comic.hybrid_mask',{'source':source,'polygons':polygons})
            prompt='architecture, building, wall, window, perspective, detailed background, no humans, no text'
            [clean]=self._step(req,ctx,'cleanup-paint','inpaint.anima',{**hybrid.CORRECTION,'source':source,'mask':mask_id,
                'prompt':prompt,'negative_prompt':hybrid.NEGATIVE,'strength':1,'seed':req.image['seed']},(.35,.42))
            pieces.append({'before':source,'corrected':clean,'mask':mask_id,'box':[0,0,image.width,image.height]})
        cast={key:a.model_dump() for key,a in req.actors.items()}
        total=max(1,sum(len(p['people']) for p in analysis['panels']));at=0
        for pi,(panel,record) in enumerate(zip(req.panels,analysis['panels'],strict=True)):
            for bi,person in enumerate(record['people']):
                actor=req.actors[person['cast']]
                if actor.reference is None:continue
                self._progress(req,ctx,f'correct:{pi+1}:{actor.name}',analysis=analysis)
                request={**hybrid.CORRECTION,'source':person['source'],'mask':person['mask'],
                    'prompt':hybrid.correction_prompt(req.style,cast[person['cast']],panel.description,cast,
                                                hybrid.expression(person['tags'],cast[person['cast']]),panel.outfits.get(person['cast'])),
                    'negative_prompt':hybrid.NEGATIVE,'loras':prompts.merge(actor.loras,panel.loras),'seed':(req.image['seed']+at+1)%2**32,
                    'snapref':{'images':[actor.reference],'mode':'cs','strength':0,'megapixels':1,'version':'v2a-pre2'}}
                [corrected]=self._step(req,ctx,f'correct:{pi}:{bi}','inpaint.anima',request,(.42+.4*at/total,.42+.4*(at+1)/total));at+=1
                person['corrected']=corrected
                pieces.append({'before':person['source'],'corrected':corrected,'mask':person['mask'],'box':person['box']})
        [composite]=self._step(req,ctx,'composite','comic.hybrid_composite',{'source':source,'pieces':pieces},(.82,.86))
        corrected=self._image(ctx,composite)
        ctx.engine.lend_if_cheap()
        for panel, record, frame in zip(req.panels, analysis['panels'], frames, strict=True):
            final_tags = []
            for person in record['people']:
                self._progress(req,ctx,f'verify:{panel.id}:{person["cast"]}',analysis=analysis,composite=composite)
                mask = self._image(ctx, person['mask'], 'L')
                crop = corrected.crop(person['box']).resize(mask.size, Image.Resampling.LANCZOS)
                found = {t.name for t in self.tagger.tag(hybrid.masked_person(crop, mask)) if t.category == GENERAL}
                person['final_tags'] = sorted(found);final_tags.append(found)
                self._progress(req,ctx,f'verify:{panel.id}:{person["cast"]}',analysis=analysis,composite=composite)
            try:
                final_ids = hybrid.assign(final_tags, {key: req.actors[key].identity(panel.outfits.get(key)) for key in panel.cast},
                                          record.get('fragments', 0), hybrid.least_people(panel.description, len(panel.cast)))
            except hybrid.Review as e:
                raise hybrid.Review(f'panel {req.panels.index(panel)+1}: {e}') from e
            if final_ids != [p['cast'] for p in record['people']]:
                raise hybrid.Review('corrected people no longer match their assigned character references')
        self._progress(req,ctx,'verify-identities',analysis=analysis,composite=composite)
        annotations=[];detections={}
        for frame,panel,record in zip(frames,req.panels,analysis['panels'],strict=True):
            cut=corrected.crop(frame);people=record['people']
            owned=hybrid.face_owners([(p['body'],p['confidence']) for p in people],self.faces.detect(cut))
            heads=[];bodies=[];det_faces=[];identified=[]
            for person,faces in zip(people,owned,strict=True):
                mask=self._image(ctx,person['mask'],'L');a,b,c,d=person['crop']
                field=Image.new('L',cut.size);field.paste(mask.resize((c-a,d-b),Image.Resampling.NEAREST),(a,b))
                head,source=hybrid.head_region(field,faces,person['pose'],person['pose_scores'])
                if source=='face':  # lettering avoids the face as protected: its outline when the pose gives one
                    largest=max(faces,key=lambda f:(f[0][2]-f[0][0])*(f[0][3]-f[0][1]))
                    faces=[(head if f is largest else f[0],f[1]) for f in faces]
                a,b,c,d=head
                dx,dy=(c-a)*.12,(d-b)*.12
                head=[max(0,a-dx),max(0,b-dy),min(cut.width,c+dx),min(cut.height,d+dy)]
                heads.append({'cast':person['cast'],'head':head,'source':source})
                identified.append({'identified':person['cast'],
                                   'box':[v/s for v,s in zip(head,(cut.width,cut.height,cut.width,cut.height))],
                                   'tags':person['final_tags'],'source':'masked_tags'})
                # a weak body box kept for the face it holds (hybrid.foreground) is as sure as that face
                bounds=field.getbbox();bodies.append({'box':[v/s for v,s in zip(bounds,(cut.width,cut.height,cut.width,cut.height))],
                                                      'score':max([person['confidence'],*(s for _,s in faces)])})
                det_faces.extend({'box':[v/s for v,s in zip(box,(cut.width,cut.height,cut.width,cut.height))],'score':score} for box,score in faces if score>=.5)
            # A fragment has no head to protect: it is a body balloons may cover (bubbles.occupancy,
            # its detection's `fragments`), and it anchors its speaker's tail when it can only be
            # the one cast member not identified.
            spare=[k for k in panel.cast if k not in {p['cast'] for p in people}]
            fragments=record.get('fragment_boxes',[])
            for box in fragments:
                heads.append({'cast':spare[0] if len(spare)==len(fragments)==1 else None,'head':box,'source':'fragment'})
            annotations.append(heads);detections[panel.id]={'size':list(cut.size),'faces':det_faces,'bodies':bodies,'errors':{},
                                                           'identified_people':identified,
                                                           'fragments':[[v/s for v,s in zip(box,(cut.width,cut.height,cut.width,cut.height))] for box in fragments]}
        got=ctx.with_store(lambda store:hybrid_service.active(store,req.episode_id,req.run_id))
        if got is None:raise Cancelled
        original_page=got[3];page_ticket=service._hash(original_page.model_dump(mode='json'))
        if req.frames is not None:
            contents=[hybrid.content_box(corrected,box,polygon,wanted,protected,source=composite)
                      for box,polygon,wanted in zip(frames,polygons,original_page.in_order(),strict=True)]
            hybrid.reframe_annotations(frames,contents,annotations,detections,[p.id for p in req.panels])
            # Cut before any enlargement: resampling the whole page mixes gutter and neighbour
            # pixels into panel edges. The canonical SVG performs the final uniform fitting.
            boxes=contents;cut_size=list(hybrid.CANVAS)
        else:
            contents=frames;cut_size=[1702,2400]
            boxes=[[round(a*1702/1024),round(b*2400/1440),round(c*1702/1024),round(d*2400/1440)] for a,b,c,d in frames]
        cuts=self._step(req,ctx,'cuts','comic.page_cut',{'source':composite,'size':cut_size,'boxes':boxes},(.86,.9))
        self._progress(req,ctx,'lettering',analysis=analysis,composite=composite)
        page=hybrid_service.build_page(original_page,contents,cuts,annotations,polygons,keep_layout=req.frames is not None)
        placed,records=bubbles.place(page,detections,{})
        self._progress(req,ctx,'lettering',analysis=analysis,composite=composite,
                       proposed_page=placed.model_dump(mode='json'),placements=records,detections=detections)
        self._validate_lettering(placed,detections,records)
        if req.frames is not None:
            geometry=hybrid.boundaries(original_page,placed)
            geometry.update(source_resolution=list(hybrid.CANVAS),detected=polygons,content_boxes=contents)
            analysis['geometry']=geometry
            self._progress(req,ctx,'verify-geometry',analysis=analysis,composite=composite)
        timing={'total':round(time.monotonic()-started,3)}
        accepted=ctx.with_store(lambda store:hybrid_service.finish(store,req.episode_id,req.run_id,frames,cuts,annotations,timing,
                                                                placed,records,detections,page_ticket))
        if not accepted:raise Cancelled
        ctx.progress(1)

    @staticmethod
    def _validate_lettering(page,detections,records):
        layouts=lettering.page(page);owners=page.owners()
        for b in page.bubbles:
            if str(b.id) not in layouts:continue
            owner,line=owners[b.line_id];lay=layouts[str(b.id)]
            if lay.overflow:raise hybrid.Review(f'panel {owner.order+1}: dialogue does not fit')
            flags=records[str(b.id)].get('attention',[])
            if flags:raise hybrid.Review(f"panel {owner.order+1}: balloon placement needs review ({', '.join(flags)})")
            x,y,w,h=lay.box
            occ=bubbles.occupancy(owner,detections.get(str(owner.id)))
            if any(max(0,min(x+w,c)-max(x,a))*max(0,min(y+h,d)-max(y,bb))>1 for a,bb,c,d in occ.faces):
                raise hybrid.Review(f'panel {owner.order+1}: the fitted dialogue overlaps a protected head')
            if line.speaker_ref and line.emotion!='narration':
                if b.tail is None and records[str(b.id)]['explain'].get('tailless'):continue  # bubbles.BESIDE, UNSEEN_SHOTS
                if b.tail is None:raise hybrid.Review(f'panel {owner.order+1}: the speaker has no visible balloon tail')
                tip=(b.tail[0]*1702,b.tail[1]*2400)
                if lay.shape is not None and cv2.pointPolygonTest(np.asarray(lay.shape.body,np.float32),tip,False)>=0:
                    raise hybrid.Review(f'panel {owner.order+1}: the fitted balloon hides its tail')
