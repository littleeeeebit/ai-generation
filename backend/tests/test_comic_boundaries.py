"""Final hybrid crops and canonical exports retain the requested page geometry."""

import io

import numpy as np
import pytest
from PIL import Image, ImageDraw

from studio.comic import hybrid, hybrid_service, render
from studio.comic.models import Page, Panel, rect


FRAME_STYLES = [(False, []), (True, ['top']), (True, ['right']), (True, ['bottom']),
                (True, ['left']), (True, ['top', 'left']), (False, ['top', 'right']),
                (True, ['top','right','bottom','left']), (False, ['top','right','bottom','left'])]


def polygon(box):
    a,b,c,d = box
    return [(a,b),(c,b),(c,d),(a,d)]


def requested(box, size, **kwargs):
    kwargs.setdefault('edge_intent','raster')
    kwargs.setdefault('edge_source',1)
    return Panel(order=0, polygon=[(x/size[0], y/size[1]) for x,y in polygon(box)], **kwargs)


def cleanup(*args):
    return hybrid.content_box(*args,source=1)


@pytest.mark.parametrize('fields', [{'edge_intent':'other'}, {'edge_intent':'raster'},
                                  {'edge_intent':'scene','edge_source':-1},
                                  {'edge_intent':'unclassified','edge_source':1}])
def test_perimeter_markings_reject_invalid_or_unbound_intent(fields):
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        Panel(order=0,polygon=rect(0,0,1,1),**fields)


@pytest.mark.parametrize('turn', range(4))
def test_neighbor_strip_and_border_ticks_are_removed_on_each_side(turn):
    image = Image.new('RGB',(400,300),'white');draw = ImageDraw.Draw(image)
    draw.rectangle((0,0,399,8),fill='red')  # the neighbouring picture and its separator
    draw.rectangle((0,6,399,8),fill='black')
    draw.rectangle((0,24,399,299),fill=(140,160,180),outline='black',width=3)
    draw.line((20,21,20,24),fill='black',width=2)
    # Rotate the image and requested mask together; the algorithm has no page coordinates.
    wanted = Image.new('L',image.size);ImageDraw.Draw(wanted).rectangle((0,24,399,299),fill=255)
    image=image.rotate(90*turn,expand=True);wanted=wanted.rotate(90*turn,expand=True)
    box=(0,0,*image.size)
    content=cleanup(image,box,polygon(box),requested(wanted.getbbox(),image.size),Image.new('L',image.size))
    result=np.asarray(image.crop(content))
    assert np.all(result == [140,160,180])


@pytest.mark.parametrize('at', [0, 6])
def test_scene_lines_are_not_treated_as_a_neighbor_strip(at):
    image=Image.new('RGB',(400,300),(140,160,180));draw=ImageDraw.Draw(image)
    draw.rectangle((0,at,399,8),fill='black')
    draw.rectangle((0,9,399,23),fill='white')
    draw.rectangle((0,24,399,26),fill='black')  # two horizontal rails in the scene
    box=(0,0,400,300)
    assert cleanup(image,box,polygon(box),requested(box,image.size),Image.new('L',image.size)) == box


@pytest.mark.parametrize('inset', [0, 2, 6, 20])
@pytest.mark.parametrize('exterior', ['absent','white','colored'])
@pytest.mark.parametrize('border,bleed', [(True,[]),*FRAME_STYLES])
def test_marked_scene_edges_keep_every_pixel_regardless_of_exterior(border, bleed, exterior, inset):
    """Explicit scene intent preserves the same scene with or without an exterior gutter."""
    offset=0 if exterior=='absent' else 6
    image=Image.new('RGB',(400+2*offset,300+2*offset),'white' if exterior=='white' else (140,160,180))
    box=(offset,offset,offset+400,offset+300)
    ImageDraw.Draw(image).rectangle((box[0],box[1],box[2]-1,box[3]-1),fill=(140,160,180))
    ImageDraw.Draw(image).rectangle((offset+inset,offset+inset,offset+399-inset,offset+299-inset),outline='black',width=3)
    content=cleanup(image,box,polygon(box),
                    requested((0,0,*image.size) if bleed else box,image.size,border={'enabled':border},bleed_edges=bleed,edge_intent='scene'),Image.new('L',image.size))
    assert content == box
    assert np.array_equal(np.asarray(image.crop(content)),np.asarray(image.crop(box)))


@pytest.mark.parametrize('intent,marked_source', [('unclassified',None),('raster',2),('scene',2)])
@pytest.mark.parametrize('exterior', ['absent','white','colored'])
@pytest.mark.parametrize('border,bleed', [(True,[]),*FRAME_STYLES])
def test_ambiguous_unclassified_or_stale_markings_pause_before_cropping(intent, marked_source, exterior, border, bleed):
    offset=0 if exterior=='absent' else 6
    image=Image.new('RGB',(400+2*offset,300+2*offset),'white' if exterior=='white' else (140,160,180))
    box=(offset,offset,offset+400,offset+300)
    ImageDraw.Draw(image).rectangle((box[0],box[1],box[2]-1,box[3]-1),fill=(140,160,180),outline='black',width=3)
    before=np.asarray(image).copy()
    panel=requested((0,0,*image.size) if bleed else box,image.size,border={'enabled':border},bleed_edges=bleed,
                    edge_intent=intent,edge_source=marked_source)
    with pytest.raises(hybrid.Review,match='perimeter artwork is unclassified'):
        cleanup(image,box,polygon(box),panel,Image.new('L',image.size))
    assert np.array_equal(np.asarray(image),before)


def test_deliberate_shaped_frame_keeps_the_original_scene_pixels():
    image=Image.new('RGB',(400,300),(140,160,180))
    ImageDraw.Draw(image).rectangle((0,0,399,299),outline='black',width=3)
    box=(0,0,*image.size);panel=requested(box,image.size)
    panel.polygon=[(0,0),(1,0),(.9,1),(0,1)]
    assert cleanup(image,box,polygon(box),panel,Image.new('L',image.size)) == box


@pytest.mark.parametrize('gutter', [0,6])
@pytest.mark.parametrize('border,bleed', [(True,[]),*FRAME_STYLES])
def test_marked_raster_exports_use_only_requested_vector_borders(border, bleed, gutter):
    """Raster scaffolding is never an intentional border, regardless of the requested edge style."""
    color=(140,160,180)
    image=Image.new('RGB',(400+2*gutter,300+2*gutter),'white')
    box=(gutter,gutter,400+gutter,300+gutter)
    ImageDraw.Draw(image).rectangle((box[0],box[1],box[2]-1,box[3]-1),fill=color,outline='black',width=3)
    panel=requested((0,0,*image.size) if bleed else box,image.size,border={'enabled':border},bleed_edges=bleed)
    source=Page(index=0,side='left',panels=[panel])
    content=cleanup(image,box,polygon(box),panel,Image.new('L',image.size))
    cropped=image.crop(content)
    actual=io.BytesIO();cropped.save(actual,'PNG')
    final=hybrid_service.build_page(source,[content],[1],[[]],keep_layout=True)
    exported=render.page_png(render.page_svg(final,lambda _:actual.getvalue()))
    clean=io.BytesIO();Image.new('RGB',cropped.size,color).save(clean,'PNG')
    expected=render.page_png(render.page_svg(final,lambda _:clean.getvalue()))
    assert np.array_equal(np.asarray(Image.open(io.BytesIO(exported))),np.asarray(Image.open(io.BytesIO(expected))))
    assert np.all(np.asarray(cropped)==color)
    assert final.panels[0].border==panel.border and final.panels[0].bleed_edges==bleed
    assert final.panels[0].polygon==panel.polygon


def test_white_sky_and_horizon_inside_a_requested_frame_are_preserved():
    image=Image.new('RGB',(400,300),(140,160,180));draw=ImageDraw.Draw(image)
    draw.rectangle((0,0,399,299),outline='black',width=3)
    draw.rectangle((3,3,396,23),fill='white')
    draw.rectangle((3,24,396,26),fill='black')
    box=(0,0,*image.size);panel=requested(box,image.size)
    content=cleanup(image,box,polygon(box),panel,Image.new('L',image.size))
    assert content[1] < 24
    assert np.all(np.asarray(image.crop(content))[24-content[1]]==0)
    assert hybrid.frames(image,1,[polygon(box)])==[box]


@pytest.mark.parametrize('box', [(4,4,396,296), (4,4,393,293)])
def test_old_divider_ticks_in_retained_sides_are_removed_after_a_frame_redraw(box):
    image=Image.new('RGB',(400,300),'white');draw=ImageDraw.Draw(image)
    draw.rectangle((4,4,395,295),fill=(140,160,180),outline='black',width=3)
    draw.rectangle((4,130,395,133),fill='black')
    # A redraw replaced the interior while keeping the old frame sides and their ticks.
    draw.rectangle((9,9,390,290),fill=(140,160,180))
    content=cleanup(image,box,polygon(box),requested(box,image.size),Image.new('L',image.size))
    assert np.all(np.asarray(image.crop(content))==[140,160,180])


@pytest.mark.parametrize('border,bleed', [(True,[]),*FRAME_STYLES])
def test_cleanup_refuses_to_cut_a_protected_head_or_body(border, bleed):
    image=Image.new('RGB',(400,300),'white');draw=ImageDraw.Draw(image)
    draw.rectangle((4,4,395,295),fill=(140,160,180),outline='black',width=3)
    protected=Image.new('L',image.size);ImageDraw.Draw(protected).ellipse((2,20,30,60),fill=255)
    with pytest.raises(hybrid.Review,match='protected artwork'):
        cleanup(image,(0,0,400,300),polygon((0,0,400,300)),
                           requested((0,0,400,300),image.size,border={'enabled':border},bleed_edges=bleed),protected)


@pytest.mark.parametrize('turn', range(4))
def test_border_antialias_padding_yields_to_protected_artwork_on_each_side(turn):
    image=Image.new('RGB',(400,300),'white')
    ImageDraw.Draw(image).rectangle((6,6,393,293),fill=(140,160,180),outline='black',width=3)
    ImageDraw.Draw(image).rectangle((380,130,390,145),fill='blue')
    protected=Image.new('L',image.size)
    ImageDraw.Draw(protected).rectangle((380,130,390,145),fill=255)
    image=image.rotate(90*turn,expand=True);protected=protected.rotate(90*turn,expand=True)
    box=(6,6,image.width-6,image.height-6)
    content=cleanup(image,box,polygon(box),requested(box,image.size),protected)
    assert np.count_nonzero(np.asarray(protected.crop(content))) == np.count_nonzero(np.asarray(protected))
    assert not np.any(np.all(np.asarray(image.crop(content))==0,axis=2))


@pytest.mark.parametrize('turn',range(4))
@pytest.mark.parametrize('tone',[0,20,40])
def test_raster_stroke_does_not_consume_dark_scenery_or_shaded_clothes(turn,tone):
    image=Image.new('RGB',(400,300),(160,170,180));draw=ImageDraw.Draw(image)
    draw.rectangle((0,0,399,299),outline=(tone,tone,tone),width=3)
    draw.rectangle((3,3,55,296),fill=(tone+35,tone+30,tone+25))
    garment=[(25,230),(80,180),(145,240),(145,296),(25,296)]
    draw.polygon(garment,fill=(19,37,79))
    protected=Image.new('L',image.size);ImageDraw.Draw(protected).polygon(garment,fill=255)
    image=image.rotate(turn*90,expand=True);protected=protected.rotate(turn*90,expand=True)
    box=(0,0,*image.size)
    content=cleanup(image,box,polygon(box),requested(box,image.size),protected)
    assert np.count_nonzero(np.asarray(protected.crop(content)))==np.count_nonzero(np.asarray(protected))
    assert np.all(np.asarray(image.crop(content))[np.asarray(protected.crop(content))>0]==[19,37,79])
    assert min(content[:2])>=3


@pytest.mark.parametrize('margin', [.035,.09])
def test_requested_margins_survive_final_fitting_lettering_and_png_export(margin):
    # Two unequal tiers, an RTL top pair and a dominant bottom panel (manga-craft sections 1–3).
    panels=[Panel(order=0,polygon=rect(.55,margin,.45-margin,.30)),
            Panel(order=1,polygon=rect(margin,margin,.51-margin,.30)),
            Panel(order=2,polygon=rect(margin,margin+.35,1-2*margin,1-2*margin-.35))]
    source=Page(index=0,side='left',panels=panels)
    frames=[(0,0,400,300)]*3
    colors=['red','green','blue'];images={}
    for i,color in enumerate(colors,1):
        buf=io.BytesIO();Image.new('RGB',(400,300),color).save(buf,'PNG');images[i]=buf.getvalue()
    final=hybrid_service.build_page(source,frames,[1,2,3],[[],[],[]],keep_layout=True)
    report=hybrid.boundaries(source,final)
    assert report['resolution']==[1702,2400] and report['coordinate_tolerance_px']==0
    assert [p.id for p in final.in_order()]==[p.id for p in source.in_order()]
    assert [p.border for p in final.panels]==[p.border for p in source.panels]
    exported=Image.open(io.BytesIO(render.page_png(render.page_svg(final,images.get)))).convert('RGB')
    for panel,color in zip(final.in_order(),[(255,0,0),(0,128,0),(0,0,255)],strict=True):
        x,y,w,h=panel.bounds
        assert exported.getpixel((round((x+w/2)*1702),round((y+h/2)*2400))) == color
    ink=np.any(np.asarray(exported)<240,axis=2);ys,xs=np.where(ink)
    # The vector outline is centred on the requested edge, with at most 1 px antialiasing.
    half=panels[0].border.width/2
    assert abs(xs.min()-(margin*1702-half)) <= 1
    assert abs(ys.min()-(margin*2400-half)) <= 1
    assert abs(xs.max()-((1-margin)*1702+half-1)) <= 1
    assert abs(ys.max()-((1-margin)*2400+half-1)) <= 1
    final.panels[0].polygon=rect(.5,.01,.49,.4)
    with pytest.raises(hybrid.Review,match='requested frame'):
        hybrid.boundaries(source,final)


def test_content_crops_move_heads_bodies_fragments_and_speaker_anchors_together():
    old=[(0,0,400,300)];new=[(5,7,395,293)]
    annotations=[[{'head':[40,30,80,70],'cast':'extra:1'}]]
    detection={'size':[400,300],'faces':[{'box':[.1,.1,.2,.2]}],
               'bodies':[{'box':[.1,.1,.5,.9]}],'identified_people':[{'box':[.1,.1,.2,.2]}],
               'fragments':[[.6,.6,.9,.9]],'errors':{}}
    hybrid.reframe_annotations(old,new,annotations,{'p':detection},['p'])
    assert annotations[0][0]['head']==[35,23,75,63]
    assert detection['faces'][0]['box']==pytest.approx([35/390,23/286,75/390,53/286])
    assert detection['bodies'][0]['box']==pytest.approx([35/390,23/286,195/390,263/286])
    assert detection['fragments'][0]==pytest.approx([235/390,173/286,355/390,263/286])
    page=Page(index=0,side='left',panels=[Panel(order=0,polygon=rect(0,0,1,1),bleed_edges=['top','left'],border={'enabled':False})])
    final=hybrid_service.build_page(page,new,[1],annotations,keep_layout=True)
    assert final.panels[0].anchors[0].point==pytest.approx((55/390,43/286))
    assert final.panels[0].protected[0].x==pytest.approx(35/390)
    assert hybrid.boundaries(page,final)['panels'][0]['requested']==[[0,0],[1702,0],[1702,2400],[0,2400]]
