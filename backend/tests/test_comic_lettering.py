"""Phase 3 lettering: Korean wrapping, limits, emotion shapes, the interior, fit, SFX and escaping.
Golden geometry is synthetic; no full-image snapshots."""

import io
import uuid

import numpy as np
import pytest
from PIL import Image

from studio.comic import lettering as L
from studio.comic import models, render


def one_bubble(text, emotion="normal", box=(0.3, 0.1, 0.4, 0.15), tail=None, rotation=0.0, panel=(0.05, 0.05, 0.9, 0.9)):
    line = models.Line(text=text, emotion=emotion)
    p = models.Panel(polygon=models.rect(*panel), lines=[line])
    b = models.Bubble(line_id=line.id, box=models.Box(x=box[0], y=box[1], w=box[2], h=box[3]), tail=tail, rotation=rotation)
    return models.Page(index=0, side="left", panels=[p], bubbles=[b]), b, line, p


def inside(inner, outer, tol=1e-6):
    x, y, w, h = inner
    ox, oy, ow, oh = outer
    return x >= ox - tol and y >= oy - tol and x + w <= ox + ow + tol and y + h <= oy + oh + tol


def test_text_is_nfc_and_counted_in_code_points_without_breaks():
    decomposed = "각"  # 각, as jamo
    line = models.Line(text=decomposed + " a!\n,")
    assert line.text == "각 a!\n,"
    assert models.length(line.text) == 5  # 각, space, a, !, comma; the break is layout


def test_limits_at_40_and_41_characters_and_per_panel_count():
    page, _, line, panel = one_bubble("가" * 40)
    settings = models.EpisodeSettings()
    assert (settings.max_chars, settings.bubbles_per_panel) == (40, 3)
    assert L.check([page], settings) is None
    line.text = "가" * 41
    assert "41 characters; the limit is 40" in L.check([page], settings)
    assert L.check([page], models.EpisodeSettings(max_chars=41)) is None
    line.text = "ok"
    panel.lines += [models.Line() for _ in range(3)]
    assert "4 lines; the limit is 3" in L.check([page], settings)
    assert L.check([page], models.EpisodeSettings(bubbles_per_panel=4)) is None
    for bad in ({"max_chars": 0}, {"max_chars": 201}, {"bubbles_per_panel": 9}):
        with pytest.raises(ValueError):
            models.EpisodeSettings(**bad)


def test_characters_no_font_draws_are_refused_at_export_not_on_save():
    # Saved (an upgraded phase 2 line may hold one, review round 3), never exported.
    from studio.comic import service

    page, *_ = one_bubble("좋아 😀")
    page.panels[0].image_id = 1
    assert L.check([page], models.EpisodeSettings()) is None
    assert "😀" in service.unfinished(page)
    page.panels[0].lines[0].text = "좋아"
    page.sfx = [models.Sfx(text="쾅😀", x=0.5, y=0.5)]
    assert "sound 1" in service.unfinished(page)
    page.sfx[0].text = "쾅"
    assert service.unfinished(page) is None


def test_wrapping_breaks_at_eojeol_keeps_explicit_breaks_and_mixed_scripts():
    text = "오늘 Latte 한 잔, 주세요!\n네"
    lines = L.wrap(text, "noto-sans-kr", 38, 200)
    assert lines[-1] == "네"
    assert " ".join(lines[:-1]) == "오늘 Latte 한 잔, 주세요!"  # no eojeol split, none lost
    assert all(L.width(t, "noto-sans-kr", 38) <= 200 for t in lines)
    assert L.wrap("가\n\n나", "noto-sans-kr", 38, 500) == ["가", "", "나"]
    long = "가나다라마바사아자차카타파하"
    assert L.wrap(long, "noto-sans-kr", 38, 200) is None  # never split inside an eojeol
    assert L.wrap(f"네 {long}", "noto-sans-kr", 38, 200, force=True) == ["네", long]


def test_wrapped_lines_are_as_many_as_greedy_breaks_make_but_even_so_no_short_eojeol_stands_alone():
    # live: "혼자서도 할 / 수 / 있었거든요?!" and "그래, 혼자 / 잘 / 해보시지." in narrow balloons
    for text, even in [("혼자서도 할 수 있었거든요?!", ["혼자서도", "할 수", "있었거든요?!"]),
                       ("그래, 혼자 잘 해보시지.", ["그래,", "혼자 잘", "해보시지."])]:
        narrow = L.width(text.split()[-1], "noto-sans-kr", 30) * 1.02
        assert L.wrap(text, "noto-sans-kr", 30, narrow) == even


def test_missing_glyphs_fall_back_to_noto_in_their_own_run():
    # Gaegu has neither 똠 nor the ellipsis; they are drawn by Noto Sans KR, never by a renderer's guess.
    runs = L.runs("아…똠", "gaegu")
    assert [(fid, len(a)) for fid, a in runs] == [("gaegu", 1), ("noto-sans-kr", 2)]
    page, *_ = one_bubble("아…똠", "thought")
    svg = render.page_svg(page, lambda id: None)
    assert "font-family=\"'Gaegu'\">아</tspan>" in svg and "font-family=\"'Noto Sans KR'\">…똠</tspan>" in svg


@pytest.mark.parametrize("emotion", ["normal", "shout", "thought", "whisper", "narration"])
def test_every_line_box_lies_inside_the_interior_inside_the_box(emotion):
    page, b, _, p = one_bubble("정말이야? 믿을 수가 없어!\n다시 말해 봐", emotion, tail=(0.5, 0.4))
    lay = L.page(page)[str(b.id)]
    lo, hi = L.text_px(p)
    assert not lay.overflow and lo <= lay.font_px <= hi
    assert len(lay.lines) >= 2 and lay.lines[-1] == "다시 말해 봐"
    assert inside(lay.interior, lay.box)
    pad = L.PAD * min(lay.box[2], lay.box[3])
    x, y, w, h = lay.box
    assert inside(lay.interior, (x + pad * 0.9, y + pad * 0.9, w - 1.8 * pad, h - 1.8 * pad))
    assert all(inside(lb, lay.interior) for lb in lay.line_boxes)


def test_the_interior_is_the_largest_rectangle_in_the_padded_ellipse():
    body = L.shape("normal", (0, 0, 500, 300), None).body
    x, y, w, h = L.interior(body, (0, 0, 500, 300))
    pad = L.PAD * 300
    # An ellipse's largest inscribed rectangle is its axes over sqrt 2.
    assert w == pytest.approx((500 - 2 * pad) / 2**0.5, rel=0.03)
    assert h == pytest.approx((300 - 2 * pad) / 2**0.5, rel=0.03)
    assert x + w / 2 == pytest.approx(250, abs=2) and y + h / 2 == pytest.approx(150, abs=2)


def test_the_tail_is_outside_the_interior_and_the_shapes_differ():
    box = (100, 100, 400, 240)
    tip = (300, 600)
    plain = L.shape("normal", box, None)
    tailed = L.shape("normal", box, tip)
    assert tailed.outline[-1] == tip and tailed.body == plain.body
    assert L.interior(tailed.body, box) == L.interior(plain.body, box)
    assert L.shape("narration", box, tip).outline == L.shape("narration", box, None).outline  # no tail
    thought = L.shape("thought", box, tip)
    assert len(thought.dots) == 3 and thought.dots[0][2] > thought.dots[-1][2]
    assert L.shape("whisper", box, tip).dashed
    shout = L.shape("shout", box, None)
    assert shout.body == L.shape("shout", box, None).body  # deterministic
    radii = [np.hypot((px - 300) / 200, (py - 220) / 120) for px, py in shout.body]
    assert max(radii) - min(radii) > 0.15  # jagged


def test_font_shrinks_then_the_balloon_grows_then_overflow_is_reported():
    page, b, line, p = one_bubble("네", box=(0.3, 0.1, 0.25, 0.1))
    lo, hi = L.text_px(p)  # a frame of 0.81 of the page: twice the reference panel's sizes
    assert L.page(page)[str(b.id)].font_px == hi == round(L.DEFAULT_PX * L.scale(p))
    page, b, line, _ = one_bubble("오늘은 정말로 이상한 하루였어. 너도 그렇지 않았어?", box=(0.3, 0.1, 0.45, 0.15))
    lay = L.page(page)[str(b.id)]
    assert lo < lay.font_px < hi and not lay.grown and not lay.overflow
    bigger = L.wrap(line.text, "noto-sans-kr", lay.font_px + 1, lay.interior[2])
    assert bigger is None or L.block_height(len(bigger), lay.font_px + 1) > lay.interior[3]  # the largest that fits
    # A small balloon with a long line: it grows about its centre, inside its panel.
    page, b, line, p = one_bubble("가나다 라마바 사아자 차카타 파하 가나다 라마바 사아자 차카", box=(0.4, 0.4, 0.12, 0.05))
    lay = L.page(page)[str(b.id)]
    assert lay.grown and not lay.overflow
    px, py, pw, ph = p.bounds
    assert inside(lay.box, (px * L.W, py * L.H, pw * L.W, ph * L.H))
    assert all(inside(lb, lay.interior) for lb in lay.line_boxes)
    # One eojeol wider than any balloon the panel allows: overflow, drawn at the minimum, box kept.
    page, b, *_ = one_bubble("가" * 40, box=(0.4, 0.4, 0.12, 0.05), panel=(0.35, 0.35, 0.25, 0.12))
    lay = L.page(page)[str(b.id)]
    assert lay.overflow and lay.font_px == L.text_px(models.Panel(polygon=models.rect(0.35, 0.35, 0.25, 0.12)))[0] and not lay.grown
    assert lay.lines == ["가" * 40]


def test_an_overflowing_page_cannot_be_exported():
    from studio.comic import service

    page, *_ = one_bubble("가" * 40, box=(0.4, 0.4, 0.12, 0.05), panel=(0.35, 0.35, 0.25, 0.12))
    page.panels[0].image_id = 1
    assert "does not fit its balloon" in service.unfinished(page)


def test_rotation_turns_the_group_and_moves_the_tail_into_its_frame():
    page, b, *_ = one_bubble("돌아!", tail=(0.5, 0.4), rotation=30)
    svg = render.page_svg(page, lambda id: None)
    lay = L.page(page)[str(b.id)]
    cx, cy = lay.box[0] + lay.box[2] / 2, lay.box[1] + lay.box[3] / 2
    assert f'transform="rotate(30 {L.num(cx)} {L.num(cy)})"' in svg
    # Drawn in the rotated group, the tail still ends at the stored tip.
    local_tip = lay.shape.outline[-1]
    assert L._rotate(local_tip, (cx, cy), 30) == pytest.approx((0.5 * L.W, 0.4 * L.H))


def test_sfx_attributes_are_validated_and_text_escaped():
    for bad in ({"fill": "url(#x)"}, {"fill": "red"}, {"stroke": '#000000" onload="x'}, {"text": "쾅\n쾅"},
                {"font_id": "Comic Sans"}, {"stroke_px": 999}, {"text": "쾅" * 13}):  # fmt: skip
        with pytest.raises(ValueError):
            models.Sfx(x=0.5, y=0.5, **bad)
    s = models.Sfx(text="<쾅/>&", x=0.5, y=0.5, fill="#ff0000", stroke="#00ff00", stroke_px=9, font_px=100, rotation=20)
    page = models.Page(index=0, side="left", panels=[models.Panel(polygon=models.rect(0.1, 0.1, 0.8, 0.8))], sfx=[s])
    svg = render.page_svg(page, lambda id: None)
    assert "&lt;쾅/&gt;&amp;" in svg and "<쾅" not in svg
    assert 'fill="#ff0000" stroke="#00ff00" stroke-width="9"' in svg and 'rotate(20 851 1200)' in svg
    lay = L.page(page)[str(s.id)]
    assert lay.box[2] == pytest.approx(L.width("<쾅/>&", "black-han-sans", 100)) and lay.box[3] == 100


def test_markup_in_lines_is_escaped():
    page, *_ = one_bubble('</text><script>alert(1)</script>"')
    svg = render.page_svg(page, lambda id: None)
    assert "<script>" not in svg and "&lt;/text&gt;&lt;script&gt;" in svg


def test_sfx_behind_bubbles_are_drawn_before_them():
    page, b, *_ = one_bubble("안녕")
    front, back = models.Sfx(text="쿵", x=0.5, y=0.5), models.Sfx(text="휙", x=0.5, y=0.6, behind_bubbles=True)
    page.sfx = [front, back]
    svg = render.page_svg(page, lambda id: None)
    assert svg.index(f'data-id="{back.id}"') < svg.index(f'data-id="{b.id}"') < svg.index(f'data-id="{front.id}"')


def test_bubbles_must_draw_a_line_of_their_page_once():
    page, *_ = one_bubble("안녕")
    raw = page.model_dump(mode="json")
    raw["bubbles"][0]["line_id"] = str(uuid.uuid4())
    with pytest.raises(ValueError, match="no panel of the page has"):
        models.Page.model_validate(raw)
    raw["bubbles"] = [page.bubbles[0].model_dump(mode="json"), {**page.bubbles[0].model_dump(mode="json"), "id": str(uuid.uuid4())}]
    with pytest.raises(ValueError, match="two bubbles"):
        models.Page.model_validate(raw)
    # A line no bubble draws would be left out of the export (review round 3).
    raw["bubbles"] = []
    with pytest.raises(ValueError, match="no bubble draws"):
        models.Page.model_validate(raw)


def test_the_export_draws_every_line_inside_its_balloon():
    """The PNG's dark ink of a line sits inside the line boxes the preview returns (plus the 1 em
    box's slack), for every emotion's font: preview geometry is export geometry."""
    for emotion in ("normal", "shout", "thought", "whisper", "narration"):
        page, b, *_ = one_bubble("커피 한 잔\n주세요!", emotion, box=(0.3, 0.1, 0.4, 0.15))
        lay = L.page(page)[str(b.id)]
        im = np.asarray(Image.open(io.BytesIO(render.page_png(render.page_svg(page, lambda id: None)))).convert("L"))
        x, y, w, h = (round(v) for v in lay.interior)
        ys, xs = np.nonzero(im[y - 10 : y + h + 10, x - 10 : x + w + 10] < 100)
        assert len(xs) > 200, emotion  # Hangul was drawn
        ink = (x - 10 + xs.min(), y - 10 + ys.min(), x - 10 + xs.max(), y - 10 + ys.max())
        lx0 = min(lb[0] for lb in lay.line_boxes)
        lx1 = max(lb[0] + lb[2] for lb in lay.line_boxes)
        ly0 = min(lb[1] for lb in lay.line_boxes)
        ly1 = max(lb[1] + lb[3] for lb in lay.line_boxes)
        assert lx0 - 2 <= ink[0] and ink[2] <= lx1 + 2 and ly0 - 2 <= ink[1] and ink[3] <= ly1 + 2, (emotion, ink, (lx0, ly0, lx1, ly1))


def test_scale_follows_area_not_aspect():
    """lettering.scale, sound px and the balloon fit's range: equal at equal area whatever the
    aspect, doubled when the area quadruples (within rounding)."""
    rng = np.random.default_rng(7)
    for _ in range(40):
        a = rng.uniform(0.02, 0.1)  # a frame's area, of the page (four times it still fits the page)
        aspects = rng.uniform(0.7, 1.4, size=2)
        frames = [models.Panel(polygon=models.rect(0.02, 0.02, (a * k) ** 0.5, (a / k) ** 0.5)) for k in aspects]
        big = models.Panel(polygon=models.rect(0.02, 0.02, 2 * (a * aspects[0]) ** 0.5, 2 * (a / aspects[0]) ** 0.5))
        s = [L.scale(p) for p in frames]
        assert s[0] == pytest.approx(s[1]) == pytest.approx((5 * a) ** 0.5)
        assert L.scale(big) == pytest.approx(2 * s[0])
        for size in ("small", "medium", "large"):
            px = [L.sfx_px(p, size, "쾅", "black-han-sans") for p in frames]
            assert abs(px[0] - px[1]) <= 1, (a, aspects, size)
            if 2 * px[0] < L.SFX_PX[1]:
                assert abs(L.sfx_px(big, size, "쾅", "black-han-sans") - 2 * px[0]) <= 2, (a, size)
        lo, hi = L.text_px(frames[0])
        assert lo == max(L.MIN_PX, round(L.MIN_PX * s[0])) and hi == max(lo, round(L.DEFAULT_PX * s[0]))
    # The ladder: φ apart in a reference panel (a fifth of the page); a long sound clamped to the frame.
    ref = models.Panel(polygon=models.rect(0.1, 0.1, 0.2**0.5, 0.2**0.5))
    small, medium, large = (L.sfx_px(ref, k, "쾅", "black-han-sans") for k in ("small", "medium", "large"))
    assert medium == L.SFX_BASE and small == round(L.SFX_BASE / L.PHI) and large == round(L.SFX_BASE * L.PHI)
    _, _, iw, _ = L.inscribed(ref)
    long = L.sfx_px(ref, "large", "두근두근두근두근", "black-han-sans")
    assert long < large and L.width("두근두근두근두근", "black-han-sans", long) <= iw
    # A balloon in a reference panel letters from DEFAULT_PX; one in four times the area from twice it.
    assert L.text_px(ref) == (L.MIN_PX, L.DEFAULT_PX)
    assert L.text_px(models.Panel(polygon=models.rect(0.05, 0.05, 2 * 0.2**0.5, 2 * 0.2**0.5))) == (2 * L.MIN_PX, 2 * L.DEFAULT_PX)
    # Live: a thought in Gaegu at the 24 px floor drew its syllables like speech at 17 px. Each font's
    # range is scaled by how much smaller it draws them, so every emotion reaches one drawn floor.
    for kind, font_id in L.EMOTION_FONT.items():
        lo, hi = L.text_px(ref, font_id)
        drawn = lo * L.font(font_id).size
        assert abs(drawn - L.MIN_PX * L.font(L.FALLBACK).size) <= L.font(font_id).size, kind
        assert lo >= L.MIN_PX and hi >= L.DEFAULT_PX
    assert L.text_px(ref, "gaegu")[0] > L.text_px(ref)[0] * 1.3
