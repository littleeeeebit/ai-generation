"""Phase 19: balloon placement and speaker anchors. The placement on synthetic occupancy, and the
bubbles stage through the app: imported synthetic art, fake detectors, the real comic.bubbles recipe."""

import copy
import io
import math
import threading
import uuid

import numpy as np
import pytest
from conftest import PATIENCE, wait_for
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw
from studio.api.app import create_app
from studio.comic import bubbles, lettering, models, service
from studio.comic.lettering import H, W
from studio.comic.models import (
    Box,
    Bubble,
    Line,
    Page,
    Panel,
    Region,
    Sfx,
    SpeakerAnchor,
    rect,
)
from studio.engine.registry import ModelRegistry
from studio.jobs.store import Artifact, Episode
from studio.pipelines.base import Output, registry
from studio.pipelines.inpaint_anima import InpaintAnimaRequest
from studio.recipes.comic import (
    ComicBalloonArt,
    ComicBalloonComposite,
    ComicBalloonCrop,
    ComicBubbles,
)
from test_comic import export_file, export_page, get, new_episode, save

SIZE = [1344, 768]  # the art's pixels: wider than the frame below, so `cover` cuts its sides
FRAME = (0.06, 0.05, 0.88, 0.4)


def det(*boxes, score=0.9):
    return [{"box": list(b), "score": score} for b in boxes]


def rec(faces=(), bodies=(), size=SIZE, errors=None):
    return {"size": list(size), "faces": det(*faces), "bodies": det(*bodies), "errors": errors or {}}


def page_of(*lines, frame=FRAME, leads=(1, 2), anchors=(), protected=(), sfx=(), locked=None, size=SIZE):
    """One page, one panel with `lines` (each its bubble at a throwaway box) and art of `size`."""
    p = Panel(polygon=rect(*frame), lines=list(lines), leads=list(leads), anchors=list(anchors), protected=list(protected),
              image_id=1, render_size=tuple(size))  # fmt: skip
    bs = [Bubble(line_id=x.id, box=Box(x=0.1, y=0.1, w=0.2, h=0.1)) for x in lines]
    for b, box in (locked or {}).items():
        bs[b] = bs[b].model_copy(update={"box": box, "position_locked": True})
    return Page(index=0, side="left", panels=[p], bubbles=bs, sfx=list(sfx))


def placed(page, r):
    out, records = bubbles.place(page, {str(page.panels[0].id): r}, {})
    return out, [records[str(b.id)] for b in out.bubbles]


def px(b: Bubble):
    return b.box.x * W, b.box.y * H, (b.box.x + b.box.w) * W, (b.box.y + b.box.h) * H


def overlap(a, b) -> float:
    return max(0.0, min(a[2], b[2]) - max(a[0], b[0])) * max(0.0, min(a[3], b[3]) - max(a[1], b[1]))


def face_rect(page, r, i=0):
    return bubbles.occupancy(page.panels[0], r).faces[i]


def say(text="안녕하세요, 오늘 날씨가 정말 좋네요.", who="lead:1", emotion="normal"):
    return Line(speaker_ref=who, text=text, emotion=emotion)


# --- placement


def test_a_balloon_stays_off_faces_and_keeps_to_the_top_right_when_it_can():
    r = rec(faces=[(0.62, 0.05, 0.9, 0.5)], bodies=[(0.55, 0.0, 0.95, 1.0)])
    page = page_of(say(), leads=(1,), anchors=[SpeakerAnchor(speaker_ref="lead:1", point=(0.76, 0.3))])
    out, [record] = placed(page, r)
    box = px(out.bubbles[0])
    assert overlap(box, face_rect(page, r)) == 0 and record["attention"] == []
    assert record["explain"]["face"] == 0 and record["explain"]["clean"] > 0
    _, y, _, h = page.panels[0].bounds
    assert box[1] < (y + h / 2) * H, "the upper half: nothing forces it lower"


@pytest.mark.parametrize('head_bottom,blocked',[(500.1,True),(500.0,False),(499.9,False)])
def test_head_overlap_below_raster_resolution_is_not_a_clean_position(head_bottom,blocked):
    panel=Panel(polygon=rect(0,0,1,1))
    occ=bubbles.Occupancy([(200,100,400,head_bottom)],[],None,None)
    field=bubbles.Field(panel,occ,[])
    measured=field.measure([100],[500],200,100,(0,0,200,100),None,[],[])
    assert bool(measured['face'][0]>0)==blocked


def test_balloon_search_measures_its_stored_coordinates(monkeypatch):
    panel=Panel(polygon=rect(0,0,1,1))
    occ=bubbles.Occupancy([(100,200,700,500.02)],[],None,None)
    field=bubbles.Field(panel,occ,[])
    monkeypatch.setattr(field,'positions',lambda *args:(np.array([100.06]),np.array([500.03])))
    line=say()
    box,_,explain,flag=bubbles.search(field,line,lettering.EMOTION_FONT['normal'],None,[],[],(40,40))
    assert flag=='collision' and explain['face']>0
    stored=bubbles._box(*box)
    assert stored.y*H<500.02


def test_bodies_cost_less_than_faces_but_are_avoided_when_the_panel_allows():
    r = rec(bodies=[(0.0, 0.0, 0.65, 1.0)])  # the left 65% is a body: the rest holds the balloon at the panel's scale
    _, [record] = placed(page_of(say()), r)
    assert record["explain"]["body"] == 0
    assert bubbles.WEIGHTS["face"] > bubbles.WEIGHTS["body"] > bubbles.WEIGHTS["bubble"]


def test_an_empty_panel_breaks_ties_to_the_top_right_and_repeats_exactly():
    page = page_of(say(), leads=())
    a, _ = placed(page, rec())
    b, _ = placed(page, rec())
    assert a.bubbles[0].box == b.bubbles[0].box
    x0, y0, x1, y1 = px(a.bubbles[0])
    fx, fy, fw, fh = page.panels[0].bounds
    assert abs(x1 - (fx + fw) * W) < 0.1 * fw * W and y0 < fy * H + 0.1 * fh * H, (x0, y0, x1, y1)


def test_three_lines_read_right_to_left_then_down_without_overlapping():
    lines = [say("첫 번째 대사입니다.", "lead:1"), say("두 번째로 말하는 사람은 저예요.", "lead:2"), say("세 번째!", "lead:1", "shout")]
    anchors = [SpeakerAnchor(speaker_ref="lead:1", point=(0.7, 0.45)), SpeakerAnchor(speaker_ref="lead:2", point=(0.3, 0.45))]
    r = rec(faces=[(0.62, 0.3, 0.78, 0.55), (0.22, 0.3, 0.38, 0.55)])
    out, records = placed(page_of(*lines, anchors=anchors), r)
    boxes = [px(b) for b in out.bubbles]
    for i in range(3):
        for j in range(i + 1, 3):
            assert overlap(boxes[i], boxes[j]) == 0
            assert bubbles.before(np.array(boxes[i]), np.array(boxes[j])), (i, j, boxes)
    assert all(not rr["explain"]["inverted"] for rr in records)
    for b, rr in zip(out.bubbles, records):
        assert b.tail is not None and rr["anchor"] is not None


def test_two_people_in_a_tall_panel_read_in_order_with_balloons_mostly_inside_the_frame():
    # A cowboy shot of two standing people: bodies fill the panel, only the strip over their heads
    # is free, and the first speaker stands left, so her balloon (upper right) points across.
    lines = [say("하나야, 오늘 공원에 와 줘서 고마워.", "lead:1"), say("당연하지! 날씨가 정말 좋다.", "lead:2"),
             say("저기 벤치에 앉을까?", "lead:1")]  # fmt: skip
    anchors = [SpeakerAnchor(speaker_ref="lead:1", point=(0.29, 0.235)), SpeakerAnchor(speaker_ref="lead:2", point=(0.64, 0.245))]
    art, frame = (848, 1232), (0.06, 0.05, 0.88, 0.9)
    r = rec(faces=[(0.18, 0.16, 0.42, 0.34), (0.54, 0.17, 0.77, 0.34)], bodies=[(0.03, 0.02, 0.56, 1.0), (0.43, 0.05, 1.0, 1.0)], size=art)
    out, records = placed(page_of(*lines, anchors=anchors, frame=frame, size=art), r)
    boxes = [px(b) for b in out.bubbles]
    assert all(rr["attention"] == [] for rr in records) and all(b.tail is not None for b in out.bubbles)
    assert all(bubbles.before(np.array(boxes[i]), np.array(boxes[i + 1])) for i in range(2)), boxes
    occ = bubbles.occupancy(out.panels[0], r)
    at = bubbles.anchor_points(out.panels[0], occ)

    def way(box, who):
        cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
        return [(cx + t * (at[who][0] - cx), cy + t * (at[who][1] - cy)) for t in np.linspace(0, 1, 50)]

    def on(pt, rr):
        return rr[0] <= pt[0] <= rr[2] and rr[1] <= pt[1] <= rr[3]

    for box, who, other in ((boxes[0], "lead:1", 1), (boxes[1], "lead:2", 0), (boxes[2], "lead:1", 1)):
        assert not any(on(pt, occ.faces[other]) for pt in way(box, who)), f"{who}'s tail points over the other face"
    assert not any(on(pt, boxes[1]) for pt in way(boxes[0], "lead:1")), "on the first tail's way"
    fx, fy, fw, fh = frame
    for box in boxes:  # manga-craft §6: at most a fifth outside the panel (a raster cell of slack)
        assert overlap(box, (fx * W, fy * H, (fx + fw) * W, (fy + fh) * H)) >= 0.78 * (box[2] - box[0]) * (box[3] - box[1]), box


def test_a_tail_never_ends_pointing_into_the_other_persons_body_while_a_clear_place_exists():
    # Phase 19.5's live check: a wide cowboy shot mirrored so the first speaker stands right, her
    # side walled by her body and the frame. Beside the other girl, her tail ended on that girl's
    # shoulder and read as hers; between the two faces it reaches her clear.
    lines = [say("안녕, 하나야.", "lead:1"), say("어, 미나구나!", "lead:2")]
    anchors = [SpeakerAnchor(speaker_ref="lead:1", point=(0.68, 0.217)), SpeakerAnchor(speaker_ref="lead:2", point=(0.299, 0.212))]
    art, frame = (1216, 864), (0.06, 0.05, 0.88, 0.44)
    r = rec(faces=[(0.226, 0.10, 0.372, 0.324), (0.606, 0.109, 0.755, 0.325)],
            bodies=[(0.130, 0.035, 0.445, 0.997), (0.556, 0.049, 0.889, 0.988)], size=art)  # fmt: skip
    out, records = placed(page_of(*lines, anchors=anchors, frame=frame, size=art), r)
    boxes = [px(b) for b in out.bubbles]
    assert all(rr["attention"] == [] and not rr["explain"]["crosses"] for rr in records), records
    assert bubbles.before(np.array(boxes[0]), np.array(boxes[1])), boxes
    occ = bubbles.occupancy(out.panels[0], r)
    at = bubbles.anchor_points(out.panels[0], occ)
    for box, who, other in ((boxes[0], "lead:1", 0), (boxes[1], "lead:2", 1)):
        cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
        way = [(cx + t * (at[who][0] - cx), cy + t * (at[who][1] - cy)) for t in np.linspace(0, 1, 50)]
        body = occ.bodies[other]
        assert not any(body[0] <= x <= body[2] and body[1] <= y <= body[3] for x, y in way), f"{who}'s tail points into the other body"


def test_a_box_on_an_earlier_balloons_way_to_its_speaker_costs_as_a_balloon():
    page = page_of(say(), leads=())
    p = page.panels[0]
    x, y, w, h = p.bounds
    way = (x * W + 0.9 * w * W, y * H + 0.1 * h * H, x * W + 0.1 * w * W, y * H + 0.9 * h * H)  # corner to corner
    occ = bubbles.occupancy(p, rec())
    on, off = [x * W + 0.5 * w * W - 100], [y * H + 0.5 * h * H - 50]  # a 200 × 100 box on the middle of it
    room = (0, 0, 200, 100)
    assert bubbles.Field(p, occ, []).measure(on, off, 200, 100, room, None, [], [])["bubble"][0] == 0
    assert bubbles.Field(p, occ, [], [way]).measure(on, off, 200, 100, room, None, [], [])["bubble"][0] > 0
    # A box beside the way whose own line to its speaker cuts across it: the tails would cross.
    f = bubbles.Field(p, occ, [], [way])
    left, right = [x * W + 0.1 * w * W], [x * W + 0.6 * w * W]
    top = [y * H + 0.05 * h * H]
    speaker = (x * W + 0.8 * w * W, y * H + 0.8 * h * H)  # past the way from the left box, not from the right one
    assert f.measure(left, top, 200, 100, room, speaker, [], [])["crosses"][0]
    assert not f.measure(right, [y * H + 0.6 * h * H], 200, 100, room, speaker, [], [])["crosses"][0]


def test_reading_order_is_right_before_left_within_a_row_and_upper_before_lower():
    a, b = (1000, 100, 1200, 200), (600, 120, 800, 220)  # one row: the right one first
    assert bubbles.before(a, b) and not bubbles.before(b, a)
    c = (1000, 400, 1200, 500)  # below: read after both
    assert bubbles.before(b, c) and bubbles.before(a, c)


def test_a_locked_balloon_keeps_its_box_and_the_others_avoid_it():
    lines = [say("먼저 말할게요.", "lead:1"), say("그 다음은 저입니다.", "lead:2")]
    lock = Box(x=0.62, y=0.06, w=0.3, h=0.12)
    out, records = placed(page_of(*lines, locked={0: lock}), rec())
    assert out.bubbles[0].box == lock and records[0]["locked"]
    assert overlap(px(out.bubbles[0]), px(out.bubbles[1])) == 0


def test_a_dragged_balloon_points_at_its_speaker_again_but_a_tip_moved_by_hand_stays():
    anchors = [SpeakerAnchor(speaker_ref="lead:1", point=(0.3, 0.5))]
    page = page_of(say(), leads=(1,), anchors=anchors)
    r = {str(page.panels[0].id): rec(faces=[(0.2, 0.35, 0.4, 0.65)])}
    first, records = bubbles.place(page, r, {})
    moved = first.model_copy(deep=True)  # dragged to the far left, over the face: the old tip lies to its right
    moved.bubbles[0].box = Box(x=0.07, y=0.06, w=first.bubbles[0].box.w, h=0.1)
    moved.bubbles[0].position_locked = True
    again, _ = bubbles.place(moved, r, records)
    assert again.bubbles[0].box == moved.bubbles[0].box and again.bubbles[0].tail != first.bubbles[0].tail
    assert again.bubbles[0].tail[0] < first.bubbles[0].tail[0]
    moved.bubbles[0].tail = (0.5, 0.3)  # the user's own tip
    kept, records = bubbles.place(moved, r, records)
    assert kept.bubbles[0].tail == (0.5, 0.3)
    kept, _ = bubbles.place(kept, r, records)  # and on every rerun after
    assert kept.bubbles[0].tail == (0.5, 0.3)


def test_a_locked_balloon_is_scored_and_avoided_as_lettering_draws_it_grown():
    long = say("아주 길고 긴 대사가 여기에 들어갑니다. 계속해서 더 길게 이어집니다. 정말 끝나지 않는 말입니다.")
    page = page_of(long, say("짧아요.", "lead:2"), locked={0: Box(x=0.8, y=0.06, w=0.08, h=0.04)})
    out, records = placed(page, rec(faces=[(0.4, 0.5, 0.6, 0.9)]))
    lay = lettering.bubble(out.bubbles[0], out.panels[0].lines[0], out.panels[0])
    grown = (lay.box[0], lay.box[1], lay.box[0] + lay.box[2], lay.box[1] + lay.box[3])
    other = px(out.bubbles[1])
    assert lay.grown and out.bubbles[0].box == page.bubbles[0].box
    assert overlap(grown, other) < FRAME[2] * W / bubbles.RASTER * (other[3] - other[1])  # under a raster cell's width
    assert "collision" not in records[1]["attention"]


def test_a_turned_locked_balloon_is_scored_as_turned():
    size = (1702, 2400)  # the page's shape: the art fills the frame uncut
    page = page_of(say("Hi", emotion="narration"), frame=(0.05, 0.05, 0.9, 0.9), size=size,
                   locked={0: Box(x=0.35, y=0.3, w=0.3, h=0.06)})  # fmt: skip
    r = rec(faces=[(0.48, 0.4, 0.52, 0.43)], size=size)  # below the box as it stands, under it turned upright
    _, [record] = placed(page, r)
    assert "collision" not in record["attention"]
    page.bubbles[0].rotation = 90
    _, [record] = placed(page, r)
    assert "collision" in record["attention"]


def test_an_empty_locked_balloon_takes_no_room():
    lines = [say("Hi", emotion="narration"), say("", emotion="narration")]
    page = page_of(*lines, leads=(1,), locked={1: Box(x=FRAME[0], y=FRAME[1], w=FRAME[2], h=FRAME[3])})  # the whole panel, drawn as nothing
    _, records = bubbles.place(page, {str(page.panels[0].id): rec(faces=[(0.1, 0.1, 0.2, 0.2)])}, {})
    assert [x["attention"] for x in records.values()] == [[]]


def test_a_locked_balloon_outside_its_frame_is_flagged():
    page = page_of(say("Hi", emotion="narration"), locked={0: Box(x=0.3, y=0.0, w=0.2, h=0.04)})  # above the frame
    out, [record] = placed(page, rec())
    assert "collision" in record["attention"] and record["explain"]["clean"] == 0 and out.bubbles[0].box == page.bubbles[0].box


def test_a_locked_balloon_covering_a_face_is_flagged_where_it_is():
    r = rec(faces=[(0.6, 0.0, 1.0, 0.6)])
    page = page_of(say(), locked={0: Box(x=0.62, y=0.06, w=0.3, h=0.12)})
    out, [record] = placed(page, r)
    assert "collision" in record["attention"] and out.bubbles[0].box == page.bubbles[0].box


def test_a_speaker_outside_the_panel_gets_no_tail():
    page = page_of(say(who="lead:9"), leads=(1,), anchors=[SpeakerAnchor(speaker_ref="lead:1", point=(0.5, 0.5))])
    out, [record] = placed(page, rec(faces=[(0.4, 0.3, 0.6, 0.6)]))
    assert out.bubbles[0].tail is None and record["attention"] == ["unknown_speaker"]
    assert "offscreen" in record["explain"]["speaker"]
    # An anchor left from when they were in the panel changes nothing.
    page.panels[0].anchors.append(SpeakerAnchor(speaker_ref="lead:9", point=(0.7, 0.5), confirmed=True))
    out, [record] = placed(page, rec(faces=[(0.4, 0.3, 0.6, 0.6)]))
    assert out.bubbles[0].tail is None and record["attention"] == ["unknown_speaker"]


def test_two_faces_and_no_anchor_never_take_the_largest_face_for_the_speaker():
    r = rec(faces=[(0.1, 0.2, 0.5, 0.8), (0.7, 0.3, 0.8, 0.5)])  # one face far larger
    out, [record] = placed(page_of(say()), r)
    assert out.bubbles[0].tail is None and "unknown_speaker" in record["attention"]
    assert out.panels[0].anchors == []


def test_one_face_one_speaker_proposes_an_unconfirmed_anchor_and_a_tail():
    r = rec(faces=[(0.4, 0.2, 0.6, 0.6)])
    out, [record] = placed(page_of(say(), leads=(1,)), r)
    [a] = out.panels[0].anchors
    assert (a.speaker_ref, a.source, a.confirmed) == ("lead:1", "single_face", False)
    assert a.point == (0.5, 0.4) and out.bubbles[0].tail is not None and record["attention"] == []
    # Two people named: the one face may be either, so nothing is proposed.
    out, _ = placed(page_of(say(), leads=(1, 2)), r)
    assert out.panels[0].anchors == []
    # A face the crop cuts off (`cover` trims the art's sides) is nobody's, and does not count against the one shown.
    cut = (0.0, 0.2, 0.02, 0.4)
    out, [record] = placed(page_of(say(), leads=(1,)), rec(faces=[cut]))
    assert out.panels[0].anchors == [] and out.bubbles[0].tail is None and "unknown_speaker" in record["attention"]
    assert record["explain"]["detection"].startswith("0 faces found")
    out, _ = placed(page_of(say(), leads=(1,)), rec(faces=[cut, (0.4, 0.2, 0.6, 0.6)]))
    assert [a.point for a in out.panels[0].anchors] == [(0.5, 0.4)]


def test_the_tail_stops_short_of_the_speakers_face_and_narration_has_none():
    r = rec(faces=[(0.4, 0.4, 0.6, 0.8)])
    page = page_of(say(), say("그날 밤.", None, "narration"), leads=(1,), anchors=[SpeakerAnchor(speaker_ref="lead:1", point=(0.5, 0.6))])
    out, records = placed(page, r)
    tip = (out.bubbles[0].tail[0] * W, out.bubbles[0].tail[1] * H)
    fx0, fy0, fx1, fy1 = face_rect(page, r)
    assert not (fx0 <= tip[0] <= fx1 and fy0 <= tip[1] <= fy1), (tip, face_rect(page, r))
    assert out.bubbles[1].tail is None and records[1]["attention"] == []


def test_a_balloon_is_never_set_against_its_speakers_head_where_no_tail_can_show():
    # Live (page 5): a long thought of a small far figure was set against her protected head at the
    # largest size, no cheaper than the panel's far corner, and lettering stopped on its missing tail.
    line = say("도서관을 나선 두 사람 앞에 어떤 상황이 기다리고 있을까?", "lead:4", "thought")
    p = Panel(polygon=rect(0.0596, 0.6736, 0.8848, 0.2778), lines=[line], leads=[3, 4], image_id=1, render_size=(1506, 666),
              anchors=[SpeakerAnchor(speaker_ref="lead:4", point=(0.1415, 0.5112)), SpeakerAnchor(speaker_ref="lead:3", point=(0.3227, 0.2176))],
              protected=[Region(x=0.0918, y=0.4057, w=0.0994, h=0.211), Region(x=0.2904, y=0.1471, w=0.0646, h=0.1409)])  # fmt: skip
    page = Page(index=0, side="left", panels=[p], bubbles=[Bubble(line_id=line.id, box=Box(x=0.1, y=0.1, w=0.2, h=0.1))])
    r = rec(faces=[(0.2967, 0.1608, 0.3487, 0.2744)], bodies=[(0.0872, 0.395, 0.1876, 0.8675), (0.2804, 0.0425, 0.4581, 0.7975)],
            size=(906, 400))  # fmt: skip
    out, [record] = placed(page, r)
    assert out.bubbles[0].tail is not None and record["attention"] == [] and record["explain"]["tail"] < 1, record


def test_text_too_long_for_a_tiny_panel_overflows_at_the_minimum_size_and_stays_visible():
    long = say("이 대사는 너무 길어서 아주 작은 칸에는 어떤 크기로도 들어가지 않습니다. " * 2, None, "narration")
    out, [record] = placed(page_of(long, frame=(0.4, 0.4, 0.08, 0.05), leads=()), rec())
    assert record["attention"] == ["overflow"] and record["px"] == lettering.MIN_PX
    b = out.bubbles[0].box
    assert b.w > 0 and b.h > 0 and 0 <= b.x <= 1 - b.w and 0 <= b.y <= 1 - b.h


def test_sounds_and_protected_rectangles_are_occupied():
    s = Sfx(text="쾅", x=0.8, y=0.12, font_px=160, position_locked=True)  # placed by hand: it stays, and is avoided
    x, y, w, h = lettering.sfx(s).box
    out, [record] = placed(page_of(say(who=None, emotion="narration"), leads=(), sfx=[s]), rec())
    assert overlap(px(out.bubbles[0]), (x, y, x + w, y + h)) == 0 and record["attention"] == []
    guard = Region(x=0.5, y=0.0, w=0.5, h=0.5)  # the art's top right, as a face
    out, _ = placed(page_of(say(who=None, emotion="narration"), leads=(), protected=[guard]), rec())
    art = bubbles.art_rect(out.panels[0], SIZE)
    shield = (art[0] + 0.5 * art[2], art[1], art[0] + art[2], art[1] + 0.5 * art[3])
    assert overlap(px(out.bubbles[0]), shield) == 0


def test_a_turned_sound_is_occupied_as_drawn():
    s = Sfx(text="AAAAAAAAAAAA", x=0.9, y=0.15, font_px=120, rotation=90, position_locked=True)  # a vertical strip down the right
    page = page_of(say("Hi", who=None, emotion="narration"), frame=(0.05, 0.05, 0.9, 0.9), size=(1702, 2400), leads=(), sfx=[s])
    out, [record] = placed(page, rec(size=(1702, 2400)))
    x, y, w, h = lettering.sfx(s).box
    cx, cy, k = x + w / 2, y + h / 2, s.stroke_px / 2
    upright = (cx - h / 2 - k, cy - w / 2 - k, cx + h / 2 + k, cy + w / 2 + k)
    cell = 0.9 * W / bubbles.RASTER * 0.9 * H / bubbles.RASTER  # placement sees the page in raster cells
    assert overlap(px(out.bubbles[0]), upright) < cell and record["attention"] == []


TALL = (0.05, 0.05, 0.9, 0.9)  # a frame of the page's shape, with art of it: drawn uncut
PAGE_SIZE = (1702, 2400)


def test_the_attraction_saturates_and_outweighs_a_fifth_of_a_body_at_half_a_diagonal():
    lam, sigma = bubbles.WEIGHTS["tail"], bubbles.SIGMA
    assert lam * (1 - math.exp(-((0.5 / sigma) ** 2) / 2)) > bubbles.WEIGHTS["body"] * 0.2
    assert bubbles.WEIGHTS["face"] * 0.1 > lam  # covering a tenth of a face still costs more than the farthest place
    # Beside the speaker, over some of their body, rather than in the empty far corner.
    page = page_of(say("저기, 잠깐만요."), frame=TALL, size=PAGE_SIZE, leads=(1,),
                   anchors=[SpeakerAnchor(speaker_ref="lead:1", point=(0.25, 0.62))])  # fmt: skip
    r = rec(faces=[(0.18, 0.56, 0.32, 0.68)], bodies=[(0.05, 0.5, 0.5, 1.0)], size=PAGE_SIZE)
    out, [record] = placed(page, r)
    box, face = px(out.bubbles[0]), face_rect(page, r)
    gap = math.hypot(max(face[0] - box[2], box[0] - face[2], 0), max(face[1] - box[3], box[1] - face[3], 0))
    _, _, fw, fh = page.panels[0].bounds
    assert overlap(box, face) == 0 and gap < 0.3 * math.hypot(fw * W, fh * H), (box, face, record["explain"])


def sound_page(*sounds, lines=(), **kw):
    """A tall panel with `sounds`; the panel's and the sounds' ids fixed, so their seeds are."""
    page = page_of(*(lines or [say("Hi", who=None, emotion="narration")]), frame=TALL, size=PAGE_SIZE, sfx=list(sounds), **kw)
    page.panels[0].id = uuid.UUID(int=1)
    for k, sound in enumerate(page.sfx):
        sound.id = uuid.UUID(int=100 + k)
    return page


def inset(r, k=1.0):
    """r less k raster cells a side: placement scores coverage on its raster (Field), not to the pixel."""
    cw, ch = TALL[2] * W / bubbles.RASTER, TALL[3] * H / bubbles.RASTER
    return r[0] + k * cw, r[1] + k * ch, r[2] - k * cw, r[3] - k * ch


def test_sounds_take_their_size_class_stay_off_faces_and_balloons_and_repeat_exactly():
    page = sound_page(Sfx(text="쾅", x=0.5, y=0.5, size="large"), Sfx(text="톡", x=0.5, y=0.5, size="small"), leads=())
    r = rec(faces=[(0.4, 0.15, 0.6, 0.3)], bodies=[(0.3, 0.1, 0.7, 1.0)], size=PAGE_SIZE)
    rs = {str(page.panels[0].id): r}
    out, records = bubbles.place(page, rs, {})
    big, small = out.sfx
    p = page.panels[0]
    assert (big.font_px, small.font_px) == (lettering.sfx_px(p, "large", "쾅", big.font_id), lettering.sfx_px(p, "small", "톡", small.font_id))
    assert big.font_px / small.font_px == pytest.approx(lettering.PHI**2, rel=0.02)
    feet = [bubbles.sound_footprint(s) for s in out.sfx]
    for s, fp in zip(out.sfx, feet):
        assert overlap(inset(fp), face_rect(page, r)) == 0 and overlap(inset(fp), px(out.bubbles[0])) == 0
        assert records[str(s.id)]["attention"] == [] and records[str(s.id)]["explain"]["clean"] > 0
        assert abs(s.rotation) <= bubbles.MAX_TURN
    assert overlap(inset(feet[0]), feet[1]) == 0 and big.stroke_px == pytest.approx(17 / 120 * big.font_px, abs=0.01)
    again, _ = bubbles.place(page, rs, {})
    assert again.sfx == out.sfx  # seeded: the same panel places the same way every time
    # Nothing bounds a lone sound but the art's centre: ties go by the sound's seed, not the lattice.
    lone = sound_page(Sfx(text="쾅", x=0.5, y=0.5), leads=())
    spots = set()
    for k in range(4):
        lone.sfx[0].id = uuid.UUID(int=k)
        spots.add(bubbles.place(lone, {}, {})[0].sfx[0].x)
    assert len(spots) > 1


def test_a_sound_is_drawn_to_its_maker_and_turned_along_the_bearing_unless_the_script_turns_it():
    anchors = [SpeakerAnchor(speaker_ref="lead:1", point=(0.75, 0.3)), SpeakerAnchor(speaker_ref="lead:2", point=(0.25, 0.3))]
    r = rec(faces=[(0.68, 0.22, 0.82, 0.38), (0.18, 0.22, 0.32, 0.38)], bodies=[(0.55, 0.2, 0.95, 1.0), (0.05, 0.2, 0.45, 1.0)], size=PAGE_SIZE)
    page = sound_page(Sfx(text="두근", x=0.5, y=0.5, anchor="lead:2"), anchors=anchors)
    rs = {str(page.panels[0].id): r}
    out, records = bubbles.place(page, rs, {})
    s, occ = out.sfx[0], bubbles.occupancy(out.panels[0], r)
    body = occ.bodies[1]
    assert records[str(s.id)]["anchor"] == [round((body[0] + body[2]) / 2), round((body[1] + body[3]) / 2)]
    assert body[0] <= s.x * W <= body[2] and records[str(s.id)]["explain"]["body"] > 0  # bodies are allowed
    anchor = records[str(s.id)]["anchor"]
    assert s.rotation == pytest.approx(float(bubbles.bearing(anchor, s.x * W, s.y * H)), abs=0.1)
    hinted = page.model_copy(deep=True)
    hinted.sfx[0].rotation_hint = -30
    assert bubbles.place(hinted, rs, {})[0].sfx[0].rotation == -30
    assert float(bubbles.bearing((0, 0), 10, -100)) == -45 and float(bubbles.bearing((0, 0), -10, -1)) == pytest.approx(5.71, abs=0.01)


def test_a_sound_nobody_makes_stays_off_the_bodies_its_makers_sound_may_cover():
    # live: rain ("주룩주룩"), drawn to the art's centre, covered a walking couple
    r = rec(faces=[(0.42, 0.12, 0.58, 0.25)], bodies=[(0.3, 0.1, 0.7, 0.6)], size=PAGE_SIZE)
    page = sound_page(Sfx(text="주룩주룩", x=0.5, y=0.5, size="medium"), leads=())
    rs = {str(page.panels[0].id): r}
    out, records = bubbles.place(page, rs, {})
    assert records[str(out.sfx[0].id)]["explain"]["body"] == 0
    made = page.model_copy(deep=True)
    made.sfx[0].anchor = "lead:1"  # a sound someone makes may still lie on a body
    assert bubbles.place(made, rs, {})[1][str(made.sfx[0].id)]["explain"]["weights"] == bubbles.SFX_WEIGHTS


def test_a_locked_sound_keeps_its_box_and_one_in_a_gutter_moves_into_the_nearest_frame():
    # Fifth run, page 10: a sound set in the requested layout's blank band stayed between the frames.
    locked = Sfx(text="쾅", x=0.3, y=0.4, font_px=200, rotation=7, position_locked=True)
    gutter = Sfx(text="휙", x=0.99, y=0.99)  # outside the frame
    page = sound_page(locked, gutter, Sfx(text="톡", x=0.5, y=0.5), leads=())
    out, records = bubbles.place(page, {}, {})
    assert out.sfx[0] == page.sfx[0] and out.sfx[1] != page.sfx[1] and out.sfx[2] != page.sfx[2]
    assert bubbles.home(out, out.sfx[1]) is out.panels[0]
    x0, y0, w, h = out.panels[0].bounds
    assert x0 < out.sfx[1].x < x0 + w and y0 < out.sfx[1].y < y0 + h  # its centre now inside
    for s in out.sfx[1:]:
        assert overlap(inset(bubbles.sound_footprint(s)), bubbles.sound_footprint(locked)) == 0
    assert set(records) == {str(b.id) for b in out.bubbles} | {str(s.id) for s in out.sfx[1:]}


def test_a_turned_sound_shrinks_until_its_turned_box_fits_its_panel_or_is_flagged():
    frame = (0.05, 0.4, 0.9, 0.1)
    long = Sfx(text="가" * 12, x=0.5, y=0.45, size="large", rotation_hint=45)
    page = page_of(frame=frame, leads=(), sfx=[long])
    out, records = bubbles.place(page, {}, {})
    x0, y0, x1, y1 = bubbles.sound_footprint(out.sfx[0])
    fx0, fy0, fx1, fy1 = frame[0] * W, frame[1] * H, (frame[0] + frame[2]) * W, (frame[1] + frame[3]) * H
    assert out.sfx[0].font_px < lettering.sfx_px(page.panels[0], "large", long.text, long.font_id)
    assert (fx0 - 1, fy0 - 1) <= (x0, y0) and (x1, y1) <= (fx1 + 1, fy1 + 1) and records[str(long.id)]["attention"] == []
    sliver = page_of(frame=(0.05, 0.4, 0.9, 0.02), leads=(), sfx=[long.model_copy(update={"y": 0.41})])  # 48 px tall: no size fits at 45°
    out, records = bubbles.place(sliver, {}, {})
    assert out.sfx[0].font_px == lettering.SFX_PX[0] and records[str(long.id)]["attention"] == ["overflow"]


def test_a_turned_balloons_tail_reaches_from_its_own_edge():
    size, turn = (1702, 2400), 45
    page = page_of(say("Hi"), frame=(0.05, 0.05, 0.9, 0.9), size=size, leads=(1,),
                   anchors=[SpeakerAnchor(speaker_ref="lead:1", point=(0.2709, 0.387), confirmed=True)])  # fmt: skip
    r = {str(page.panels[0].id): rec(faces=[(0.25, 0.372, 0.292, 0.402)], size=size)}
    first, records = bubbles.place(page, r, {})
    moved = first.model_copy(deep=True)
    moved.bubbles[0].box, moved.bubbles[0].rotation, moved.bubbles[0].position_locked = Box(x=0.3, y=0.24, w=0.35, h=0.06), turn, True
    out, _ = bubbles.place(moved, r, records)
    x, y, w, h = lettering.bubble(out.bubbles[0], out.panels[0].lines[0], out.panels[0]).box
    cx, cy = x + w / 2, y + h / 2
    tx, ty = out.bubbles[0].tail[0] * W, out.bubbles[0].tail[1] * H
    # The tip in the balloon's own frame: how far past its ellipse it lies.
    a = np.radians(-turn)
    lx, ly = (tx - cx) * np.cos(a) - (ty - cy) * np.sin(a), (tx - cx) * np.sin(a) + (ty - cy) * np.cos(a)
    d = np.hypot(lx, ly)
    edge = 1 / np.hypot(lx / d / (w / 2), ly / d / (h / 2))
    assert 0 < d - edge <= bubbles.TAIL_REACH * min(w, h) + 1
    # Reset placement leaves the turn; placing sets the balloon upright with its new box.
    moved.bubbles[0].position_locked = False
    out, _ = bubbles.place(moved, r, records)
    assert out.bubbles[0].rotation == 0


def test_a_missing_or_weak_detection_is_flagged_never_called_safe():
    page = page_of(say(), leads=(1,), anchors=[SpeakerAnchor(speaker_ref="lead:1", point=(0.5, 0.5))])
    weak = rec() | {"faces": det((0.4, 0.3, 0.6, 0.6), score=0.42)}
    for r, why in ((None, "not detected"), (rec(errors={"faces": "no face detector"}), "no face detector"),
                   (weak, "confidence"), (rec(), "1 people")):  # fmt: skip
        _, [record] = placed(page, r)
        assert "uncertain_detection" in record["attention"] and why in record["explain"]["detection"], (why, record)
    _, [record] = placed(page, rec(faces=[(0.4, 0.3, 0.6, 0.6)]))
    assert "uncertain_detection" not in record["attention"]
    # A protected area stands in for a missed person only where the panel shows it.
    page.panels[0].protected = [Region(x=0.4, y=0.3, w=0.2, h=0.3)]
    assert bubbles.occupancy(page.panels[0], rec()).uncertain is None
    page.panels[0].protected = [Region(x=0.0, y=0.2, w=0.02, h=0.2)]  # cut off by the crop
    assert "1 people" in bubbles.occupancy(page.panels[0], rec()).uncertain


def test_a_fragment_filling_its_frame_is_a_body_its_speakers_balloon_may_cover():
    # Fifth run, page 1: a hands close-up whose fragment box held three quarters of the frame was
    # protected as a head, no position was clean, and lettering stopped on `collision`.
    hands = (0.08, 0.05, 0.92, 0.95)
    page = page_of(say(), leads=(1,), anchors=[SpeakerAnchor(speaker_ref="lead:1", point=(0.5, 0.5), confirmed=True)])
    r = rec() | {"fragments": [list(hands)]}
    occ = bubbles.occupancy(page.panels[0], r)
    assert occ.faces == [] and len(occ.bodies) == 1 and occ.uncertain is None  # one of the people shown
    out, [record] = placed(page, r)
    assert record["attention"] == [] and record["explain"]["body"] > 0 and out.bubbles[0].tail is not None
    # Only where the panel shows it: one the crop cuts off counts for nobody.
    assert "1 people" in bubbles.occupancy(page.panels[0], rec() | {"fragments": [[0.0, 0.2, 0.02, 0.4]]}).uncertain


def test_a_balloon_against_the_head_of_the_only_person_shown_is_theirs_without_a_tail():
    # Fifth run, page 1: a thought over a close-up girl's hair, her head filling the narrow frame,
    # had no position with room for a tail at any size, and lettering stopped on the missing tail.
    page = page_of(say(), leads=(1,), anchors=[SpeakerAnchor(speaker_ref="lead:1", point=(0.5, 0.6), confirmed=True)])
    alone = rec(faces=[(0.1, 0.2, 0.9, 0.95)])
    out, [record] = placed(page, alone)
    assert out.bubbles[0].tail is None and record["attention"] == [] and record["explain"]["clean"] > 0
    assert record["explain"]["tailless"] == "beside"
    p, (face,) = page.panels[0], bubbles.occupancy(page.panels[0], alone).faces
    point = ((face[0] + face[2]) / 2, (face[1] + face[3]) / 2)
    above = (face[0], face[1] - 100 - bubbles.BESIDE, face[2], face[1] - bubbles.BESIDE)
    assert bubbles.beside(p, alone, above, point, [face])
    assert not bubbles.beside(p, alone, (above[0], above[1] - 1, above[2], above[3] - 1), point, [face])  # farther: not theirs
    assert not bubbles.beside(p, alone, above, None, [face])
    # Anyone else shown, a face, a body or a fragment, could be the one speaking.
    for other in ({"faces": det((0.1, 0.2, 0.9, 0.95), (0.45, 0.02, 0.55, 0.12))}, {"bodies": det((0.0, 0.1, 1.0, 1.0), (0.0, 0.0, 0.1, 0.3))},
                  {"fragments": [[0.0, 0.0, 0.1, 0.3]]}):  # fmt: skip
        assert not bubbles.beside(p, alone | other, above, point, [face])
        assert placed(page, alone | other)[1][0]["explain"]["tailless"] is None


def test_a_close_ups_speaker_it_does_not_show_is_an_off_panel_voice():
    # Fifth run, page 3: a close-up of both players' fists (one fragment, nobody identified) held
    # her thought; lettering stopped on `unknown_speaker` and "0 faces found for 2 people".
    fists = rec() | {"fragments": [[0.05, 0.0, 1.0, 0.99]]}
    page = page_of(say(who="lead:2", emotion="thought"), leads=(1, 2))
    page.panels[0].shot = "close_up"
    out, [record] = placed(page, fists)
    assert out.bubbles[0].tail is None and record["attention"] == [] and record["explain"]["tailless"] == "unseen"
    # A close-up needs show only one of its people; nobody shown is still uncertain.
    assert bubbles.occupancy(page.panels[0], rec()).uncertain == "0 faces found for 1 people: protect what was missed"
    page.panels[0].shot = "bust"  # any other shot still asks for the anchor
    _, [record] = placed(page, fists)
    assert record["attention"] == ["unknown_speaker", "uncertain_detection"] and record["explain"]["tailless"] is None


def test_a_balloon_clean_nowhere_in_its_usual_shape_is_tried_wider_before_it_collides(monkeypatch):
    # Fifth run, page 4: a long thought in a narrow bust frame was 394×328 px at its floor and
    # overlapped her head wherever it went; four times as wide as tall it lies under her chin.
    page = page_of(say("내 사탕이었는데... 진짜 억울해 죽겠네.", who="lead:2", emotion="thought"), frame=(0.6836, 0.7313, 0.2568, 0.2132),
                   leads=(2,), size=(438, 512), anchors=[SpeakerAnchor(speaker_ref="lead:2", point=(0.45, 0.3), confirmed=True)])  # fmt: skip
    r = rec(faces=[(0.22, 0.13, 0.68, 0.48)], bodies=[(0.0, 0.01, 0.92, 0.99)], size=(438, 512))
    out, [record] = placed(page, r)
    (box,) = out.bubbles
    assert record["attention"] == [] and record["explain"]["face"] == 0 and box.tail is not None
    assert box.box.w * W > 2.5 * box.box.h * H  # the wide shape
    monkeypatch.setattr(bubbles, "WIDE", bubbles.ASPECT)  # without it: the usual shape, over her head
    assert placed(page, r)[1][0]["attention"] == ["collision"]
    # A balloon clean in its usual shape keeps it.
    usual = placed(page_of(say()), rec())[0].bubbles[0].box
    assert usual.w * W < 2.5 * usual.h * H


def test_occupancy_follows_the_crop_and_survives_a_larger_copy_of_the_art():
    r = rec(faces=[(0.1, 0.2, 0.3, 0.5)])
    page = page_of(say())
    big = rec(faces=[(0.1, 0.2, 0.3, 0.5)], size=(SIZE[0] * 2, SIZE[1] * 2))  # the same art, upscaled
    assert bubbles.occupancy(page.panels[0], r).faces == bubbles.occupancy(page.panels[0], big).faces
    assert placed(page, r)[0].bubbles == placed(page, big)[0].bubbles
    moved = page.model_copy(deep=True)
    moved.panels[0].crop = models.Crop(focal=(0.0, 0.5))  # show the art's left end
    a, b = face_rect(page, r), face_rect(moved, r)
    assert b[0] > a[0] and b[1] == a[1]
    art = bubbles.art_rect(moved.panels[0], SIZE)
    assert art[0] == pytest.approx(FRAME[0] * W)  # the art's left edge on the frame's


# --- the stage, through the app


class Faces:
    def __init__(self, found):
        self.found, self.calls = found, 0

    def detect(self, image):
        self.calls += 1
        w, h = image.size
        return [((x0 * w, y0 * h, x1 * w, y1 * h), s) for (x0, y0, x1, y1), s in self.found]


class Bodies(Faces):
    persons = Faces.detect


@pytest.fixture
def faces():
    return Faces([((0.62, 0.3, 0.78, 0.55), 0.9), ((0.22, 0.3, 0.38, 0.55), 0.8)])


@pytest.fixture
def c(settings, faces):
    bodies = Bodies([((0.55, 0.25, 0.85, 1.0), 0.9), ((0.15, 0.25, 0.45, 1.0), 0.9)])
    with TestClient(create_app(settings, registry(ComicBubbles(faces, bodies)), ModelRegistry({})), base_url="http://127.0.0.1") as client:
        yield client


def two_speakers(c, page_count=1):
    """An episode whose first panel shows imported art and holds three lines of two leads."""
    ep = new_episode(c, page_count=page_count)
    p = ep["pages"][0]["panels"][0]
    p["polygon"] = [list(v) for v in rect(*FRAME)]
    p["prompt"] = "2girls, park"  # two people (poses.head_count), no sheets to bind
    lines = [say("안녕하세요, 오늘 날씨가 정말 좋네요.", "lead:1"), say("그렇네요! 산책이라도 갈까요?", "lead:2"), say("좋아요.", "lead:1", "shout")]
    p["lines"] = [x.model_dump(mode="json") for x in lines]
    p["anchors"] = [{"speaker_ref": "lead:1", "point": [0.7, 0.4]}, {"speaker_ref": "lead:2", "point": [0.3, 0.4]}]
    ep["pages"][0]["bubbles"] = [{"line_id": str(x.id), "box": {"x": 0.1, "y": 0.1, "w": 0.2, "h": 0.1}} for x in lines]
    ep["pages"][0]["sfx"] = []
    r = save(c, ep)
    assert r.status_code == 200, r.text
    ep = r.json()
    buf = io.BytesIO()
    Image.new("RGB", tuple(SIZE), (90, 120, 160)).save(buf, "PNG")
    r = c.post(f"/comics/{ep['id']}/imports", files={"file": ("a.png", buf.getvalue(), "image/png")},
               data={"panel_id": p["id"], "expected_revision": str(ep["revision"])})  # fmt: skip
    assert r.status_code == 200, r.text
    return r.json()


def place(c, ep, **more):
    body = {"expected_revision": ep["revision"], "request_id": str(uuid.uuid4()), "stage": "bubbles", "page_ids": [ep["pages"][0]["id"]], **more}
    return c.post(f"/comics/{ep['id']}/runs", json=body)


def placed_ep(c, ep):
    r = place(c, ep)
    assert r.status_code == 202, r.text
    if r.json()["job_id"] is not None:
        wait_for(c, r.json()["job_id"], "done")
    return r.json(), get(c, ep)


def test_placing_detects_once_and_a_text_edit_reflows_with_no_job(c, faces):
    ep = two_speakers(c)
    run, ep = placed_ep(c, ep)
    assert run["job_id"] is not None and faces.calls == 1
    pid, page_id = ep["pages"][0]["panels"][0]["id"], ep["pages"][0]["id"]
    occ = ep["occupancy"][pid]
    assert len(occ["detected"]["faces"]) == 2 and occ["uncertain"] is None and occ["people"] == 2
    view = ep["bubbles"][page_id]
    assert view["status"] == "current" and ep["bubbles_run"]["status"] == "review"
    assert all(rec["attention"] == [] for rec in view["placements"].values()), view
    assert all(b["tail"] is not None for b in ep["pages"][0]["bubbles"])
    ep["pages"][0]["panels"][0]["lines"][1]["text"] = "좋아요, 공원까지 천천히 걸어가 봐요."
    ep = save(c, ep).json()
    assert get(c, ep)["bubbles"][page_id]["status"] == "stale"
    run, ep = placed_ep(c, ep)
    assert run["job_id"] is None and faces.calls == 1, "text only: nothing detected again"
    assert ep["bubbles"][page_id]["status"] == "current"


def test_a_panel_whose_faces_could_not_be_tagged_is_detected_again(settings, faces):
    from studio.engine.tagger import Tag, TaggerUnavailable

    class Tagger:
        last_seconds, missing = 0.1, True

        def tag(self, image):
            if self.missing:
                raise TaggerUnavailable("PixAI Tagger not found")
            return [Tag("smile", 0, 0.9)]

    tagger = Tagger()
    with TestClient(create_app(settings, registry(ComicBubbles(faces, None, tagger)), ModelRegistry({})), base_url="http://127.0.0.1") as c:
        ep = two_speakers(c)
        _, ep = placed_ep(c, ep)
        pid = ep["pages"][0]["panels"][0]["id"]
        assert "not found" in ep["occupancy"][pid]["detected"]["tag_error"] and faces.calls == 1
        tagger.missing = False  # fetched since
        run, ep = placed_ep(c, ep)
        assert run["job_id"] is not None and faces.calls == 2 and ep["occupancy"][pid]["detected"]["tag_error"] is None
        run, ep = placed_ep(c, ep)
        assert run["job_id"] is None and faces.calls == 2, "tagged: detected once"


def test_a_dragged_balloon_stays_on_a_rerun_and_locking_leaves_exports_current(c):
    ep = two_speakers(c)
    _, ep = placed_ep(c, ep)
    before = service.page_hash(Page.model_validate(ep["pages"][0]), models.EpisodeSettings())
    b = ep["pages"][0]["bubbles"][2]
    b["position_locked"] = True
    assert service.page_hash(Page.model_validate(ep["pages"][0]), models.EpisodeSettings()) == before
    b["box"] = {"x": 0.07, "y": 0.35, "w": 0.2, "h": 0.07}
    ep = save(c, ep).json()
    _, ep = placed_ep(c, ep)
    kept = next(x for x in ep["pages"][0]["bubbles"] if x["id"] == b["id"])
    assert kept["box"] == b["box"] and kept["position_locked"]
    assert ep["bubbles"][ep["pages"][0]["id"]]["placements"][b["id"]]["locked"]


def test_balloons_moved_back_by_an_undo_read_stale(c):
    ep = two_speakers(c)
    before = [b["box"] for b in ep["pages"][0]["bubbles"]]
    _, ep = placed_ep(c, ep)
    page_id = ep["pages"][0]["id"]
    assert ep["bubbles"][page_id]["status"] == "current"
    for b, box in zip(ep["pages"][0]["bubbles"], before):  # the undo's snapshot: the boxes from before placing
        b["box"] = box
    ep = save(c, ep).json()
    assert get(c, ep)["bubbles"][page_id]["status"] == "stale"


def test_placing_refuses_an_unknown_page_and_a_repeat_returns_the_same_run(c):
    ep = two_speakers(c)
    r = place(c, ep, page_ids=["nope"])
    assert r.status_code == 422 and "no page" in r.text
    rid = str(uuid.uuid4())
    first = place(c, ep, request_id=rid).json()
    assert place(c, ep, request_id=rid).json()["run_id"] == first["run_id"]


class Held(Faces):
    """Faces that, once asked, wait until the test lets them answer."""

    def __init__(self, found):
        super().__init__(found)
        self.asked, self.answer = threading.Event(), threading.Event()

    def detect(self, image):
        self.asked.set()
        assert self.answer.wait(PATIENCE)
        return super().detect(image)


@pytest.fixture
def held(settings):
    faces = Held([((0.62, 0.3, 0.78, 0.55), 0.9), ((0.22, 0.3, 0.38, 0.55), 0.8)])
    with TestClient(create_app(settings, registry(ComicBubbles(faces, None)), ModelRegistry({})), base_url="http://127.0.0.1") as client:
        yield client, faces


def test_a_cancel_during_the_last_detection_places_nothing(held):
    c, faces = held
    ep = two_speakers(c)
    boxes = [b["box"] for b in ep["pages"][0]["bubbles"]]
    run = place(c, ep).json()
    assert faces.asked.wait(PATIENCE)
    c.post(f"/comics/{ep['id']}/runs/{run['run_id']}/cancel")
    faces.answer.set()
    wait_for(c, run["job_id"], "cancelled")
    ep = get(c, ep)
    assert ep["bubbles_run"]["status"] == "cancelled" and ep["bubbles"][ep["pages"][0]["id"]]["status"] == "none"
    assert [b["box"] for b in ep["pages"][0]["bubbles"]] == boxes


def test_a_target_page_deleted_while_detecting_leaves_the_others_placed(held):
    c, faces = held
    ep = two_speakers(c, page_count=2)
    gone, kept = ep["pages"][0]["id"], ep["pages"][1]["id"]
    run = place(c, ep, page_ids=[gone, kept]).json()
    assert faces.asked.wait(PATIENCE)
    ep = get(c, ep)
    ep["pages"] = ep["pages"][1:]
    ep["pages"][0].update(index=0, side="left")
    r = save(c, ep)
    assert r.status_code == 200, r.text
    faces.answer.set()
    wait_for(c, run["job_id"], "done")
    ep = get(c, ep)
    assert ep["bubbles_run"]["status"] == "review" and ep["bubbles"][kept]["status"] == "current"


# --- generated artwork


@pytest.mark.parametrize("kind", ["outlined", "blank", "open", "open_colour", "dark", "protected", "protected_hole", "outside_mask"])
def test_generated_interior_is_bounded_and_rejects_unusable_regions(kind):
    image = Image.new("RGB", (300, 220), "#7890a0")
    draw = ImageDraw.Draw(image)
    roi = (20, 20, 280, 200)
    if kind != "blank":
        draw.ellipse((35, 35, 265, 185), fill="black" if kind == "dark" else "white", outline="black", width=5)
    if kind == "open":
        draw.rectangle((130, 20, 160, 60), fill="white")
    if kind == "open_colour":
        draw.rectangle((130, 30, 160, 55), fill="#e8c9be")
    if kind == "protected_hole":
        draw.rectangle((130, 80, 160, 120), fill="#7890a0")
    guards = [(130, 80, 160, 120)] if kind in ("protected", "protected_hole") else []
    mask = Image.new("L", image.size, 0) if kind == "outside_mask" else None
    polygon, confidence, reason = bubbles.detect_interior(image, roi, guards, mask)
    assert bool(polygon) == (kind == "outlined")
    assert (confidence > 0) == (kind == "outlined")
    assert (reason is None) == (kind == "outlined")


class BalloonInpaint:
    name = "inpaint.anima"
    Request = InpaintAnimaRequest

    def __init__(self):
        self.requests, self.blank = [], False
        self.gate, self.asked = threading.Event(), threading.Event()
        self.gate.set()

    def run(self, req, ctx):
        self.requests.append(req)
        self.asked.set()
        self.gate.wait(10)
        ctx.check_cancel()
        with Image.open(req._source.path) as im:
            image = im.convert("RGB").resize(req.size())
        with Image.open(req._mask.path) as im:
            box = im.getbbox()
        if not self.blank and box:
            x0, y0, x1, y1 = box
            inset = max(8, int(min(x1 - x0, y1 - y0) * .05))
            ImageDraw.Draw(image).ellipse((x0 + inset, y0 + inset, x1 - inset, y1 - inset), fill="white", outline="black", width=5)
        return [Output(image=image, seed=req.seed, params=req.model_dump(), parents=[req.source, req.mask])]


@pytest.fixture
def generated_app(settings):
    paint = BalloonInpaint()
    class Tags:
        available = True
        calls = 0

        def vocabulary(self):
            return frozenset()

        def tag(self, image):
            self.calls += 1
            return []

    with TestClient(create_app(settings, registry(ComicBalloonArt(settings.data_dir), ComicBalloonCrop(),
                    ComicBalloonComposite(), ComicBubbles(Faces([]), Bodies([])), paint), ModelRegistry({}), tagger=Tags()), base_url="http://127.0.0.1") as c:
        yield c, paint


def generated_episode(c, box=None):
    ep = new_episode(c, page_count=1)
    page = ep["pages"][0]
    p = page["panels"][0]
    p["polygon"] = [list(v) for v in rect(0, 0, 1, 1)]
    p["lines"][0]["text"] = "안녕하세요."
    page["bubbles"][0].update(mode="generated", box=box or {"x": .15, "y": .1, "w": .6, "h": .45})
    ep["settings"].update(max_chars=200, colour_match=False)
    ep["settings"]["unify"]["enabled"] = False
    ep = save(c, ep, settings=ep["settings"]).json()
    rng = np.random.default_rng(20)
    image = Image.fromarray(rng.integers(60, 160, (2400, 1702, 3), dtype=np.uint8))
    buf = io.BytesIO()
    image.save(buf, "PNG")
    r = c.post(f"/comics/{ep['id']}/imports", files={"file": ("synthetic.png", buf.getvalue(), "image/png")},
               data={"panel_id": p["id"], "expected_revision": str(ep["revision"])})
    assert r.status_code == 200, r.text
    return r.json()


def balloon_run(c, ep):
    r = c.post(f"/comics/{ep['id']}/runs", json={"expected_revision": ep["revision"], "request_id": str(uuid.uuid4()),
               "stage": "balloon_art", "bubble_ids": [ep["pages"][0]["bubbles"][0]["id"]]})
    assert r.status_code == 202, r.text
    wait_for(c, r.json()["job_id"], "done")
    return get(c, ep)


def artifact_image(c, id):
    return Image.open(io.BytesIO(c.get(f"/artifacts/{id}/file").content))


def exported(c, ep):
    r = export_page(c, ep)
    assert r.status_code == 202, r.text
    return export_file(c, ep, r)


def test_generated_upscaled_panel_bounds_prompt_pixels_retries_and_vector_restore(generated_app):
    c, paint = generated_app
    ep = generated_episode(c)
    ep["pages"][0]["bubbles"][0]["mode"] = "vector"
    ep = save(c, ep).json()
    baseline = exported(c, ep)
    baseline_id = get(c, ep)["exports"][0]["id"]
    ep["pages"][0]["bubbles"][0]["mode"] = "generated"
    ep = save(c, ep).json()
    ep = balloon_run(c, ep)
    g = ep["pages"][0]["bubbles"][0]["generated"]
    assert c.app.state.queue.tagger.calls == 1, "only the source import is tagged, never balloon layers"
    assert g["detection"] == "accepted", g
    assert g["interior_polygon"] and g["interior"] and 0 < g["confidence"] <= 1
    assert g["size"] == [1702, 2400]
    page = Page.model_validate(ep["pages"][0])
    page.bubbles[0].position_locked = False
    placed_page, _ = bubbles.place(page, {str(page.panels[0].id): rec(size=(1702, 2400))}, {})
    assert placed_page.bubbles[0].box == page.bubbles[0].box, "placement only re-letters generated artwork"
    req = paint.requests[-1]
    w, h = req.size()
    assert g["roi"] == [255, 240, 1277, 1320]
    assert g["crop"]["rect"] == [0, 0, 1533, 1590]
    assert w * h <= 1_000_000 and max(w, h) <= 2048 and w % 16 == h % 16 == 0
    assert req.strength == .55 and req.batch == 1 and req.grow == req.feather == 0
    assert "안녕하세요" not in req.prompt and "text" in req.negative_prompt and "empty" in req.prompt
    source, result, mask = [artifact_image(c, g[k]) for k in ("source_id", "art_id", "mask_id")]
    assert result.size == source.size == (1702, 2400)
    outside = np.asarray(mask) == 0
    assert np.array_equal(np.asarray(source)[outside], np.asarray(result)[outside])
    assert not np.array_equal(np.asarray(Image.open(io.BytesIO(exported(c, ep)))), np.asarray(Image.open(io.BytesIO(baseline))))
    ep = balloon_run(c, ep)
    again = ep["pages"][0]["bubbles"][0]["generated"]
    assert again["source_id"] == g["source_id"] and again["art_id"] != g["art_id"]
    assert np.array_equal(np.asarray(artifact_image(c, again["art_id"])), np.asarray(result))
    ep["pages"][0]["bubbles"][0]["mode"] = "vector"
    ep = save(c, ep).json()
    assert np.array_equal(np.asarray(Image.open(io.BytesIO(exported(c, ep)))), np.asarray(Image.open(io.BytesIO(baseline))))
    assert not next(e for e in ep["exports"] if e["id"] == baseline_id)["stale"]


@pytest.mark.parametrize("interior_kind", ["accepted", "manual"])
def test_generated_line_edits_reletter_or_fall_back_and_shape_edits_invalidate(generated_app, interior_kind):
    c, paint = generated_app
    ep = balloon_run(c, generated_episode(c, {"x": .2, "y": .1, "w": .3, "h": .15}))  # room for the line at a full page's scale
    b = ep["pages"][0]["bubbles"][0]
    assert b["generated"]["detection"] == "accepted"
    if interior_kind == "manual":
        r = c.post(f"/comics/{ep['id']}/bubbles/{b['id']}/interior", json={
            "expected_revision": ep["revision"], "polygon": b["generated"]["interior_polygon"]})
        assert r.status_code == 200, r.text
        ep = r.json()
        b = ep["pages"][0]["bubbles"][0]
    art_id = b["generated"]["art_id"]
    ep["pages"][0]["panels"][0]["lines"][0]["text"] = "네."
    ep = save(c, ep).json()
    assert ep["pages"][0]["bubbles"][0]["generated"]["art_id"] == art_id and len(paint.requests) == 1
    box = ep["pages"][0]["bubbles"][0]["box"].copy()
    ep["pages"][0]["bubbles"][0]["position_locked"] = False
    ep = save(c, ep).json()
    _, ep = placed_ep(c, ep)
    assert ep["pages"][0]["bubbles"][0]["generated"]["art_id"] == art_id
    assert ep["pages"][0]["bubbles"][0]["box"] == box and len(paint.requests) == 1
    ep["pages"][0]["panels"][0]["lines"][0]["text"] = "가" * 200
    ep = save(c, ep).json()
    assert ep["pages"][0]["bubbles"][0]["generated"]["detection"] == "fallback_vector"
    assert "minimum" in ep["pages"][0]["bubbles"][0]["generated"]["reason"]
    assert len(paint.requests) == 1
    legacy = Page.model_validate(ep["pages"][0])
    legacy.bubbles[0].generated.interior_detection = None
    legacy.panels[0].lines[0].text = "네."
    service.sync_balloon_art(legacy, models.EpisodeSettings.model_validate(ep["settings"]))
    assert legacy.bubbles[0].generated.detection == interior_kind
    ep["pages"][0]["panels"][0]["lines"][0]["text"] = "네."
    ep = save(c, ep).json()
    recovered = ep["pages"][0]["bubbles"][0]["generated"]
    assert recovered["detection"] == interior_kind
    assert recovered["reason"] is None and recovered["art_id"] == art_id and len(paint.requests) == 1
    ep["pages"][0]["panels"][0]["lines"][0]["emotion"] = "shout"
    ep = save(c, ep).json()
    assert ep["pages"][0]["bubbles"][0]["generated"] is None


def test_generated_failed_roi_manual_validation_and_repair(generated_app):
    c, paint = generated_app
    paint.blank = True
    ep = balloon_run(c, generated_episode(c))
    b = ep["pages"][0]["bubbles"][0]
    assert b["generated"]["detection"] == "fallback_vector"
    polygon = [[.25, .2], [.55, .2], [.55, .4], [.25, .4]]
    path = f"/comics/{ep['id']}/bubbles/{b['id']}/interior"
    def mark(pts, revision=None):
        return c.post(path, json={"expected_revision": ep["revision"] if revision is None else revision, "polygon": pts})
    assert mark([polygon[0], polygon[2], polygon[1], polygon[3]]).status_code == 422
    assert mark([[.01, .01], [.99, .01], [.99, .99]]).status_code == 422
    assert mark([[.3, .3], [.301, .3], [.301, .301], [.3, .301]]).status_code == 422
    assert mark(polygon, ep["revision"] - 1).status_code == 409
    r = mark(polygon)
    assert r.status_code == 200, r.text
    assert r.json()["pages"][0]["bubbles"][0]["generated"]["detection"] == "manual"


def test_generated_protected_face_falls_back_and_manual_interior_cannot_cross_it(generated_app):
    c, _ = generated_app
    ep = generated_episode(c)
    ep["pages"][0]["panels"][0]["protected"] = [{"x": .35, "y": .1, "w": .15, "h": .45}]
    ep = save(c, ep).json()
    ep = balloon_run(c, ep)
    b = ep["pages"][0]["bubbles"][0]
    g = b["generated"]
    assert g["detection"] == "fallback_vector"
    source, result = [np.asarray(artifact_image(c, g[k])) for k in ("source_id", "art_id")]
    assert np.array_equal(source[240:1320,596:851], result[240:1320,596:851])
    r = c.post(f"/comics/{ep['id']}/bubbles/{b['id']}/interior", json={"expected_revision": ep["revision"],
               "polygon": [[.25,.2],[.55,.2],[.55,.4],[.25,.4]]})
    assert r.status_code == 422 and "protected" in r.text


def test_generated_box_edit_invalidates_only_its_bubble_and_client_cannot_replace_artwork(generated_app):
    c, _ = generated_app
    ep = generated_episode(c)
    line = Line(text="두 번째")
    ep["pages"][0]["panels"][0]["lines"].append(line.model_dump(mode="json"))
    ep["pages"][0]["bubbles"].append(Bubble(line_id=line.id, mode="generated", box=Box(x=.05,y=.65,w=.2,h=.2)).model_dump(mode="json"))
    ep = save(c, ep).json()
    r = c.post(f"/comics/{ep['id']}/runs", json={"expected_revision":ep["revision"], "request_id":str(uuid.uuid4()),
               "stage":"balloon_art", "bubble_ids":[b["id"] for b in ep["pages"][0]["bubbles"]]})
    assert r.status_code == 202, r.text
    wait_for(c, r.json()["job_id"], "done")
    ep = get(c, ep)
    other_art = ep["pages"][0]["bubbles"][1]["generated"]["art_id"]
    b = ep["pages"][0]["bubbles"][0]
    source_id = b["generated"]["source_id"]
    b["generated"]["art_id"] = source_id
    ep = save(c, ep).json()
    assert ep["pages"][0]["bubbles"][0]["generated"]["art_id"] != source_id
    ep["pages"][0]["bubbles"][0]["box"]["x"] += .02
    preview = c.post(f"/comics/{ep['id']}/preview", json={"page": ep["pages"][0]})
    assert preview.status_code == 200, preview.text
    artwork = preview.json()["balloon_art"]
    assert artwork[ep["pages"][0]["bubbles"][0]["id"]] is None
    assert artwork[ep["pages"][0]["bubbles"][1]["id"]]["art_id"] == other_art
    assert get(c, ep)["pages"][0]["bubbles"][0]["generated"] is not None, "draft preview does not save"
    ep = save(c, ep).json()
    assert ep["pages"][0]["bubbles"][0]["generated"] is None
    assert ep["pages"][0]["bubbles"][1]["generated"]["art_id"] == other_art
    assert ep["pages"][0]["panels"][0]["image_id"] == source_id
    ep = balloon_run(c, ep)
    g = ep["pages"][0]["bubbles"][0]["generated"]
    outside = np.asarray(artifact_image(c, g["mask_id"])) == 0
    source, result = [np.asarray(artifact_image(c, g[k])) for k in ("source_id", "art_id")]
    assert np.array_equal(source[outside], result[outside]), "moving and rerunning restores the old ROI"


def test_generated_preview_metadata_tracks_unsaved_hash_and_capacity_edits(generated_app):
    c, paint = generated_app
    ep = balloon_run(c, generated_episode(c))
    original = copy.deepcopy(ep["pages"][0])
    bid = original["bubbles"][0]["id"]
    art = original["bubbles"][0]["generated"]
    for field in ("width", "rotation", "tail", "emotion", "frame", "crop", "protected", "monochrome", "retarget"):
        page = copy.deepcopy(original)
        b, p = page["bubbles"][0], page["panels"][0]
        if field == "width":
            b["box"]["w"] -= .02
        elif field == "rotation":
            b["rotation"] = 15
        elif field == "tail":
            b["tail"] = [.8, .8]
        elif field == "emotion":
            p["lines"][0]["emotion"] = "shout"
        elif field == "frame":
            p["polygon"][1][0] = .95
        elif field == "crop":
            p["crop"]["focal"] = [.3, .4]
        elif field == "protected":
            p["protected"] = [Region(x=.8, y=.8, w=.05, h=.05).model_dump(mode="json")]
        elif field == "monochrome":
            p["colour_mode"] = "monochrome"
        elif field == "retarget":
            owner = copy.deepcopy(p)
            owner.update(id=str(uuid.uuid4()), order=1, polygon=[[0,.5],[1,.5],[1,1],[0,1]])
            p["polygon"] = [[0,0],[1,0],[1,.45],[0,.45]]
            p["lines"] = []
            page["panels"].append(owner)
        response = c.post(f"/comics/{ep['id']}/preview", json={"page": page})
        assert response.status_code == 200, (field, response.text)
        assert response.json()["balloon_art"][bid] is None, field
        assert "data-balloon-art" not in response.json()["svg"], field
    for text, detection in (("가" * 200, "fallback_vector"), ("네.", "accepted")):
        page = copy.deepcopy(original)
        page["panels"][0]["lines"][0]["text"] = text
        response = c.post(f"/comics/{ep['id']}/preview", json={"page": page})
        assert response.status_code == 200, response.text
        g = response.json()["balloon_art"][bid]
        assert g["art_id"] == art["art_id"] and g["detection"] == detection
    fresh = get(c, ep)
    assert fresh["pages"][0] == original and fresh["revision"] == ep["revision"]
    assert len(paint.requests) == 1


def test_generated_late_result_cannot_replace_an_edited_box(generated_app):
    c, paint = generated_app
    ep = generated_episode(c)
    paint.gate.clear()
    r = c.post(f"/comics/{ep['id']}/runs", json={"expected_revision":ep["revision"], "request_id":str(uuid.uuid4()),
               "stage":"balloon_art", "bubble_ids":[ep["pages"][0]["bubbles"][0]["id"]]})
    assert r.status_code == 202 and paint.asked.wait(PATIENCE)
    ep = get(c, ep)
    ep["pages"][0]["bubbles"][0]["box"]["x"] += .02
    ep = save(c, ep).json()
    paint.gate.set()
    wait_for(c, r.json()["job_id"], "done")
    ep = get(c, ep)
    assert ep["pages"][0]["bubbles"][0]["generated"] is None
    assert len(c.get(f"/jobs/{r.json()['job_id']}/artifacts").json()) == 5, "late artwork remains available"


def test_generated_manual_interior_stays_inside_shaped_panel(generated_app):
    c, paint = generated_app
    paint.blank = True
    ep = generated_episode(c, {"x": .05, "y": .6, "w": .3, "h": .3})
    ep["pages"][0]["panels"][0]["polygon"] = [[0, 0], [1, 0], [.6, 1], [.4, 1]]
    ep["pages"][0]["panels"][0]["lines"][0]["text"] = "네."
    ep = balloon_run(c, save(c, ep).json())
    b = ep["pages"][0]["bubbles"][0]
    polygon = [[.1, .65], [.2, .65], [.2, .8], [.1, .8]]
    geometry = bubbles.balloon_geometry(Bubble.model_validate(b), Panel.model_validate(ep["pages"][0]["panels"][0]), (1702, 2400), None)
    ax, ay, sx, sy = geometry["mapping"]
    mask = np.asarray(artifact_image(c, b["generated"]["mask_id"]))
    assert all(mask[round((y * H - ay) / sy), round((x * W - ax) / sx)] == 0 for x, y in polygon)
    r = c.post(f"/comics/{ep['id']}/bubbles/{b['id']}/interior", json={
        "expected_revision": ep["revision"], "polygon": polygon})
    assert r.status_code == 422, r.text


def test_generated_cancel_after_final_composite_does_not_adopt(generated_app, monkeypatch):
    c, _ = generated_app
    ep = generated_episode(c)
    entered, release = threading.Event(), threading.Event()
    detect = bubbles.detect_interior
    def held(*args, **kwargs):
        entered.set()
        assert release.wait(PATIENCE)
        return detect(*args, **kwargs)
    monkeypatch.setattr(bubbles, "detect_interior", held)
    r = c.post(f"/comics/{ep['id']}/runs", json={"expected_revision": ep["revision"], "request_id": str(uuid.uuid4()),
               "stage": "balloon_art", "bubble_ids": [ep["pages"][0]["bubbles"][0]["id"]]})
    assert r.status_code == 202
    run = r.json()
    try:
        assert entered.wait(PATIENCE)
        assert len(c.get(f"/jobs/{run['job_id']}/artifacts").json()) == 5
        assert c.post(f"/comics/{ep['id']}/runs/{run['run_id']}/cancel").status_code == 202
    finally:
        release.set()
    wait_for(c, run["job_id"], "cancelled")
    ep = get(c, ep)
    assert ep["balloon_art_run"]["status"] == "cancelled"
    assert ep["pages"][0]["bubbles"][0]["generated"] is None


def test_generated_pending_cancellation_is_reported(generated_app):
    c, paint = generated_app
    ep = generated_episode(c)
    paint.gate.clear()
    r = c.post(f"/comics/{ep['id']}/runs", json={"expected_revision": ep["revision"], "request_id": str(uuid.uuid4()),
               "stage": "balloon_art", "bubble_ids": [ep["pages"][0]["bubbles"][0]["id"]]})
    assert r.status_code == 202
    run = r.json()
    try:
        assert paint.asked.wait(PATIENCE)
        assert c.post(f"/comics/{ep['id']}/runs/{run['run_id']}/cancel").status_code == 202
        pending = get(c, ep)["balloon_art_run"]
        assert pending["status"] == "running" and pending["cancelling"] is True
    finally:
        paint.gate.set()
    wait_for(c, run["job_id"], "cancelled")
    terminal = get(c, ep)["balloon_art_run"]
    assert terminal["status"] == "cancelled" and terminal["cancelling"] is False


@pytest.mark.parametrize("mask_fault", ["hole", "missing", "wrong_size"])
def test_generated_manual_interior_requires_the_whole_saved_mask(generated_app, settings, mask_fault):
    c, paint = generated_app
    paint.blank = True
    ep = balloon_run(c, generated_episode(c))
    b = ep["pages"][0]["bubbles"][0]
    mask_id = b["generated"]["mask_id"]
    path = settings.data_dir / c.app.state.store.get(Artifact, mask_id).path
    if mask_fault == "missing":
        path.unlink()
    else:
        with Image.open(path) as im:
            mask = im.copy()
        if mask_fault == "hole":
            ImageDraw.Draw(mask).rectangle((650, 600, 680, 650), fill=0)
        else:
            mask = mask.resize((16, 16))
        mask.save(path)
    # All four vertices are painted; the filled interior crosses an unpainted hole.
    polygon = [[.25, .2], [.55, .2], [.55, .4], [.25, .4]]
    r = c.post(f"/comics/{ep['id']}/bubbles/{b['id']}/interior", json={
        "expected_revision": ep["revision"], "polygon": polygon})
    assert r.status_code == 422 and "mask" in r.text


@pytest.mark.parametrize("boundary", ["balloon_painted", "finish_balloon_art"])
def test_generated_cancel_at_store_boundary_cannot_complete(generated_app, monkeypatch, boundary):
    c, _ = generated_app
    ep = generated_episode(c)
    callback = getattr(service, boundary)
    def cancel_at_boundary(store, episode_id, run_id, *args):
        service.cancel(store, c.app.state.queue.cancel, store.get(Episode, episode_id), run_id)
        return callback(store, episode_id, run_id, *args)
    monkeypatch.setattr(service, boundary, cancel_at_boundary)
    r = c.post(f"/comics/{ep['id']}/runs", json={"expected_revision": ep["revision"], "request_id": str(uuid.uuid4()),
               "stage": "balloon_art", "bubble_ids": [ep["pages"][0]["bubbles"][0]["id"]]})
    assert r.status_code == 202, r.text
    wait_for(c, r.json()["job_id"], "cancelled")
    ep = get(c, ep)
    assert ep["balloon_art_run"]["status"] == "cancelled"
    assert (ep["pages"][0]["bubbles"][0]["generated"] is None) == (boundary == "balloon_painted")
