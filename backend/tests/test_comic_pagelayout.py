"""MOSS 4: a page as one MOSS-Image JSON layout (studio.comic.pagelayout). The page-to-canvas
transform and its inverse, the model-facing box conversion, and the items a page makes. Synthetic
pages, scripts and sheets; no GPU."""

import json
import random
import uuid

import pytest

from studio.comic import pagelayout as pl
from studio.comic.lettering import H, W
from studio.comic.models import Box, Bubble, Line, Page, Panel, Scene, Script, Sfx, Sheet, Sheets, rect


def test_the_canvas_is_the_largest_multiple_of_16_pair_under_the_cap_and_t_inverse_undoes_t():
    t = pl.transform()
    assert (t.width, t.height) == (1024, 1440) and t.width % 16 == 0 and t.height % 16 == 0
    assert t.s == pytest.approx(0.6) and t.scaled == (1707, 2400)
    # The scaled page fits, centred, and a 16 px step more on either side would pass the cap.
    assert 0 <= t.ox and 0 <= t.oy and W * t.s + 2 * t.ox == pytest.approx(t.width) and H * t.s + 2 * t.oy == pytest.approx(t.height)
    rng = random.Random(4)
    for _ in range(500):
        x, y = rng.uniform(0, W), rng.uniform(0, H)
        u, v = t.to_canvas(x, y)
        assert 0 <= u <= t.width and 0 <= v <= t.height
        bx, by = t.to_page(u, v)
        assert abs(bx - x) < 1 and abs(by - y) < 1
        # What comic.page_cut cuts lands within a page pixel of the page box, on the 2400-tall image.
        x0, y0 = rng.uniform(0, W - 50), rng.uniform(0, H - 50)
        box = (x0, y0, rng.uniform(x0 + 1, W), rng.uniform(y0 + 1, H))
        cut = t.cut(box)
        assert all(abs(c - (b + o / t.s)) <= 1 for c, b, o in zip(cut, box, (t.ox, t.oy, t.ox, t.oy)))
    other = pl.transform((1000, 1000), (1024, 1440))
    assert (other.width, other.height) == (1024, 1024)


def test_compiled_boxes_are_centred_yxyx_enclosing_the_box_and_inside_the_canvas():
    assert pl.centred((10.2, 20.7, 100.5, 200.1), 1024, 1440) == [20 - 720, 10 - 512, 201 - 720, 101 - 512]
    t = pl.transform()
    rng = random.Random(7)
    for _ in range(300):
        x0, y0 = rng.uniform(0, W - 10), rng.uniform(0, H - 10)
        page_box = (x0, y0, rng.uniform(x0 + 5, W), rng.uniform(y0 + 5, H))
        c = t.box_to_canvas(page_box)
        y_0, x_0, y_1, x_1 = pl.centred(c, t.width, t.height)
        assert -t.width // 2 <= x_0 < x_1 <= t.width // 2 and -t.height // 2 <= y_0 < y_1 <= t.height // 2
        assert x_0 + t.width // 2 <= c[0] and c[2] <= x_1 + t.width // 2 and y_0 + t.height // 2 <= c[1] and c[3] <= y_1 + t.height // 2
    with pytest.raises(ValueError, match="not inside"):
        pl.centred((-1, 0, 10, 10), 1024, 1440)
    with pytest.raises(ValueError, match="multiples of 16"):
        pl.compile({"width": 1000, "height": 1440, "summary": {"caption": "x"}, "items": []})


# --- items ----------------------------------------------------------------------------------------

SCENE = uuid.uuid4()


def episode(shots=("cowboy", "close_up", "wide"), staging=(), mono=False):
    """Three panels of one scene: panel 1 (top right) Hana and Mina speaking, panel 2 (top left)
    Mina alone, panel 3 (bottom) both; a sound in panel 3."""
    lines = [Line(speaker_ref="lead:1", text="비가 오네."), Line(speaker_ref="lead:2", text="우산 같이 쓸래?", emotion="whisper")]
    panels = [Panel(order=0, polygon=rect(0.5, 0.03, 0.47, 0.45), lines=lines, leads=[2, 1], scene_id=SCENE, shot=shots[0], prompt="rain, street"),
              Panel(order=1, polygon=rect(0.03, 0.03, 0.45, 0.45), leads=[1], scene_id=SCENE, shot=shots[1]),
              Panel(order=2, polygon=rect(0.03, 0.5, 0.94, 0.47), leads=[1, 2], scene_id=SCENE, shot=shots[2])]  # fmt: skip
    page = Page(index=0, side="left", panels=panels, bubbles=[Bubble(line_id=x.id, box=Box(x=0.1, y=0.1, w=0.2, h=0.1)) for x in lines],
                sfx=[Sfx(text="쏴아", x=0.5, y=0.7)])  # fmt: skip
    sheets = Sheets(characters={1: Sheet(id=1, name="Mina", tags="mina, 1girl, black hair, red umbrella", loras=[], hash="a"),
                                2: Sheet(id=2, name="Hana", tags="hana, 1girl, blonde hair", loras=[], hash="b")})  # fmt: skip
    sc = Script(scenes=[Scene(id=SCENE, staging=list(staging), lighting_tags="overcast")], sheets=sheets)
    return page, sc, ({p.id for p in panels} if mono else set())


def items(lay, kind):
    return [(it, r) for it, r in zip(lay.draft["items"], lay.roles) if r["kind"] == kind]


def test_a_page_is_its_frames_its_people_by_staging_and_shot_and_its_sounds_with_no_balloons():
    page, sc, mono = episode()
    lay = pl.build(page, sc, mono, [page])
    out = json.loads(lay.prompt)
    assert out["bbox_coord_space"] == "abs_centralized" and out["bbox_format"] == "yxyx"
    assert out["summary"]["canvas"] == "multi_panel" and "full-colour" in out["summary"]["caption"]
    assert "exactly 3 panels" in out["summary"]["caption"] and "no speech balloons" in out["summary"]["caption"]
    frames = items(lay, "panel")
    assert [r["id"] for _, r in frames] == [str(p.id) for p in page.in_order()]
    assert all(it["label"] == "object" and it["caption"].startswith(pl.FRAME_CAPTION) for it, _ in frames)
    assert "rain, street" in frames[0][0]["caption"] and "overcast" in frames[0][0]["caption"]
    people = items(lay, "character")
    # Panel 1: the derived staging stands Mina (the first speaker) right, Hana left of her.
    first = [(it, r) for it, r in people if r["panel"] == str(page.panels[0].id)]
    assert [r["id"] for _, r in first] == ["lead:1", "lead:2"]
    assert first[0][0]["bbox"][0] > first[1][0]["bbox"][2] - 1  # draft boxes: canvas xyxy
    assert first[0][0]["caption"] == "mina, 1girl, black hair, red umbrella"
    assert all(it["label"] == "character" for it, _ in people) and len(people) == 5
    # The dialogue's balloons are vector, placed on the cuts later: the model is asked for none.
    assert {r["kind"] for r in lay.roles} == {"panel", "character", "sfx"} and lay.placed.bubbles == []
    [(sound, _)] = items(lay, "sfx")
    assert sound["label"] == "text" and sound["text"] == "쏴아" and "Korean" in sound["caption"]
    # The sound stays in its frame (the cut keeps only the frame's box).
    x0, y0, x1, y1 = sound["bbox"]
    f = lay.t.box_to_canvas(pl.frame_box(page.panels[2]))
    inside = max(0, min(x1, f[2]) - max(x0, f[0])) * max(0, min(y1, f[3]) - max(y0, f[1]))
    assert inside >= (1 - pl.OUTSIDE - 1e-6) * (x1 - x0) * (y1 - y0)


def test_head_height_follows_the_shot_and_the_staging_orders_the_columns():
    page, sc, _ = episode(staging=("lead:2", "lead:1"))
    p = page.panels[0]
    figs = pl.figures(p, pl.people(p, sc, [page]))
    assert list(figs) == ["lead:2", "lead:1"] and figs["lead:2"][0][0] > figs["lead:1"][0][2]  # the first staged stands right
    fh = (p.bounds[3]) * H
    heights = {}
    for shot in pl.HEAD:
        q = p.model_copy(update={"shot": shot})
        face, body = pl.figures(q, ["lead:1"])["lead:1"]
        heights[shot] = (face[3] - face[1]) / fh
        assert face[1] == pytest.approx(pl.frame_box(q)[1] + pl.HEAD[shot][0] * fh) and body[3] <= pl.frame_box(q)[3] + 1e-6
    assert heights["close_up"] > heights["bust"] > heights["cowboy"] > heights["full_body"] > heights["wide"]


def test_monochrome_says_black_and_white_and_drops_colour_words():
    page, sc, mono = episode(mono=True)
    lay = pl.build(page, sc, mono, [page])
    out = json.loads(lay.prompt)
    assert "black-and-white" in out["summary"]["caption"]
    [mina] = [it for it, r in items(lay, "character") if r["id"] == "lead:1"][:1]
    assert "black hair" not in mina["caption"] and "red umbrella" not in mina["caption"] and "mina" in mina["caption"]


def test_the_layout_ignores_balloons_dialogue_and_stored_sound_places_so_writing_a_render_back_stales_nothing():
    page, sc, mono = episode()
    before = pl.key(page, sc, mono, [page])
    lay = pl.build(page, sc, mono, [page])
    written = page.model_copy(deep=True)
    for b in written.bubbles:
        b.box, b.position_locked = Box(x=0.6, y=0.2, w=0.1, h=0.05), True
    written.sfx = [s.model_copy(update={"x": 0.4, "y": 0.8, "rotation": 20, "position_locked": True}) for s in written.sfx]
    assert pl.key(written, sc, mono, [written]) == before
    assert pl.build(written, sc, mono, [written]).prompt == lay.prompt
    # The dialogue is not in the layout; the frames are.
    reworded = page.model_copy(deep=True)
    reworded.panels[0].lines[0].text = "비가 많이 오네."
    assert pl.build(reworded, sc, mono, [reworded]).prompt == lay.prompt
    reframed = page.model_copy(deep=True)
    reframed.panels[2].polygon = rect(0.03, 0.55, 0.94, 0.42)
    assert pl.build(reframed, sc, mono, [reframed]).prompt != lay.prompt
