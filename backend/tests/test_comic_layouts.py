"""The page layout library (phase 9): MangaZero rows split, filtered, normalized by their frame
envelope, deduplicated and served; synthetic rows only, no network. Phase 10: the shortlist for a
scripted page, the generated fallback, polygon frames, bleed, borders and render sizes."""

import hashlib
import importlib.util
import io
import itertools
import json
import math
import random
import uuid

import pytest
from conftest import wait_for
from fastapi.testclient import TestClient
from PIL import Image
from test_comic import FakeDetail, FakeT2I, get, new_episode, render_panel, save

from studio.api.app import create_app
from studio.comic import layouts as L
from studio.comic import models, render, service
from studio.engine.registry import ModelRegistry
from studio.pipelines.base import registry
from studio.recipes.comic import ComicRender
from studio.settings import REPO_ROOT

spec = importlib.util.spec_from_file_location("fetch_comic_layouts", REPO_ROOT / "tools" / "fetch_comic_layouts.py")
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)

CAPTION = "A secret caption no asset may hold"
URL = "https://example.invalid/data/page.jpg"


def frame(x1, y1, x2, y2):
    return {"bbox": [x1, y1, x2, y2], "caption": CAPTION, "characters": [{"bbox": [x1, y1, x2, y2], "id": "c1", "type": 0}],
            "dialogs": [{"bbox": [x1, y1, x1 + 10, y1 + 10]}]}  # fmt: skip


def row(frames, w1=700, w2=700, path="scratch/000.jpg"):
    meta = {"url1": URL, "url2": URL}
    if w1 is not None:
        meta["width1"] = w1
    if w2 is not None:
        meta["width2"] = w2
    return {"image_path": path, "frames": [frame(*f) for f in frames], "meta": meta}


# Half 1 (x >= 700) is read first: a wide top frame, then two cells right to left. Half 0: two
# rows. Heights over 1000 on purpose: MangaZero has no universal page height.
RIGHT = [(710, 20, 1390, 700), (1060, 710, 1390, 1380), (710, 710, 1050, 1380)]
LEFT = [(10, 10, 690, 600), (10, 610, 690, 1390)]
SPREAD = row(RIGHT + LEFT)


def build(*rows):
    return L.build(list(rows))


def test_a_spread_row_splits_into_two_pages_in_the_datasets_order():
    items, counts = build(SPREAD)
    assert counts["retained_halves"] == 2 and counts["layouts"] == 2
    by_half = {t["half"]: t for t in items}
    assert [len(by_half[1]["boxes"]), len(by_half[0]["boxes"])] == [3, 2]
    t = L.template(by_half[1], "rev")
    assert [p["order"] for p in t["panels"]] == [0, 1, 2]
    first, second = t["panels"][1]["polygon"][0], t["panels"][2]["polygon"][0]
    assert second[0] < first[0], "the second cell of the row sits left of the first (right to left)"
    assert t["features"]["rows"] == [1, 2] and t["features"]["order"] == "rtl"
    assert t["source"] == {"dataset": L.DATASET, "revision": "rev", "row": 0, "half": 1}
    assert t["border"] is True and t["bleed"] is False and t["normalization"] == "frame-envelope"


def test_normalization_fits_the_envelope_into_the_default_inset_keeping_relative_boxes():
    items, _ = build(SPREAD)
    ix, iy, iw, ih = models.PANEL_BOX
    for rec in items:
        boxes = [[v / L.UNIT for v in b] for b in rec["boxes"]]
        xs = [v for b in boxes for v in (b[0], b[2])]
        ys = [v for b in boxes for v in (b[1], b[3])]
        assert ix - 1e-4 <= min(xs) and max(xs) <= ix + iw + 1e-4
        assert iy - 1e-4 <= min(ys) and max(ys) <= iy + ih + 1e-4
        # Uniformly fitted, then the outer sides squared: the outline is the inset on both axes.
        assert math.isclose(max(xs) - min(xs), iw, abs_tol=2e-4) and math.isclose(max(ys) - min(ys), ih, abs_tol=2e-4)
    # Relative boxes survive along the fitted axis: half 0's gutter (widened about its middle) stays
    # where it was drawn, 595 of the envelope's 1380.
    left = next(r for r in items if r["half"] == 0)["boxes"]
    mid = (left[0][3] + left[1][1]) / 2
    assert math.isclose((mid - left[0][1]) / (left[1][3] - left[0][1]), 595 / 1380, rel_tol=2e-3)


def test_ragged_outer_sides_square_to_the_inset_and_inner_gutters_stay():
    # Hand-drawn: the top frame stops short of the right margin, the lower left frame of the bottom
    # one, and the left column starts further in than the top frame.
    boxes = [[100, 50, 5000, 1500], [3000, 1600, 5600, 6000], [400, 1600, 2800, 3600], [400, 3700, 2800, 5200]]
    L.square(boxes)
    ix, iy, iw, ih = (round(v * L.UNIT) for v in (models.PANEL_BOX[0], models.PANEL_BOX[1],
                                                   models.PANEL_BOX[0] + models.PANEL_BOX[2], models.PANEL_BOX[1] + models.PANEL_BOX[3]))
    assert boxes[0] == [ix, iy, iw, 1500]  # nothing above, left or right of it
    assert boxes[1] == [3000, 1600, iw, ih]  # its left faces the column: kept
    assert boxes[2] == [ix, 1600, 2800, 3600]  # below it lies the next frame: kept
    assert boxes[3] == [ix, 3700, 2800, ih]
    # A frame beside a gap with a frame further along that row keeps its side: no overlap is made.
    pair = [[5000, 1000, 9000, 3000], [1000, 1000, 3000, 3000]]
    L.square(pair)
    assert pair[0][0] == 5000 and pair[1][2] == 3000
    # Two frames that met only at a corner face each other once widened: the gutter comes back.
    items, _ = build(row([(360, 10, 690, 480), (10, 485, 340, 990)]))
    a, b = items[0]["boxes"]
    assert a[0] == ix and b[2] == iw and b[1] - a[3] >= round(models.TIER_GUTTER * L.UNIT) - 1


def test_every_template_is_a_valid_page_of_rectangles():
    items, _ = build(SPREAD, row([(10, 0, 690, 1900)], w2=None))
    for rec in items:
        t = L.template(rec, "rev")
        page = models.Page(index=0, side="left", layout_id=t["id"],
                           panels=[models.Panel(order=p["order"], polygon=p["polygon"]) for p in t["panels"]])  # fmt: skip
        assert len(page.panels) == t["features"]["count"]


@pytest.mark.parametrize(
    ("r", "reason", "count"),
    [
        (row(RIGHT + [(600, 10, 900, 400)]), "crossing", 2),  # across width1: both halves
        (row(RIGHT, w1=1600, w2=700) | {"frames": [frame(*f) for f in [(10, 10, 1590, 1100)] + [(1610, 10, 2290, 1100)]]},
         "spread", 1),  # width1 is itself a spread: 1600 wide over a 1090-high envelope
        (row(RIGHT), "empty", 1),  # half 0 holds nothing
        (row(RIGHT + [(10, 10, float("nan"), 400)]), "nonfinite", 2),
        (row(RIGHT + [(400, 10, 200, 400)]), "degenerate", 1),
        (row(RIGHT + [(10, -300, 600, 400)]), "out_of_width", 1),
        (row(RIGHT, w1=None), "missing_width", 2),
        (row([(10 + i * 80, 10, 80 + i * 80, 400) for i in range(8)][::-1] + [(10, 500, 690, 900)] + RIGHT), "too_many", 1),
        (row(RIGHT + [(10, 10, 690, 700), (100, 100, 500, 600)]), "overlap", 1),  # a frame drawn over another
        (row(RIGHT + [(10, 10, 300, 600), (400, 10, 690, 600)]), "order", 1),  # left, then right: not RTL
        (row(RIGHT + [(682, 10, 690, 1390), (10, 10, 670, 1390)]), "small", 1),  # 8 px wide: 1% of the page once placed
    ],
)
def test_each_rejection_is_counted(r, reason, count):
    _, counts = build(r)
    assert counts["dropped"][reason] == count
    assert counts["retained_halves"] + sum(counts["dropped"].values()) == counts["halves"]


@pytest.mark.parametrize("box", [(1410, 10, 1500, 400), (-200, 10, -100, 400)])
def test_a_box_off_the_joined_page_rejects_the_half_it_lies_beside(box):
    _, counts = build(row(RIGHT + [box] + LEFT))
    assert counts["dropped"]["out_of_width"] == 1 and counts["retained_halves"] == 1
    kept, _ = L.halves(row(RIGHT + [box] + LEFT))
    assert [h for h, _, _ in kept] == [0 if box[0] > 0 else 1]


@pytest.mark.parametrize("box", [(-100, 10, 900, 1100), (500, 10, 1500, 1100)])
def test_a_box_off_the_page_and_across_the_split_rejects_both_halves(box):
    _, counts = build(row([(710, 10, 1390, 1100), (10, 10, 690, 1100), box]))
    assert counts["retained_halves"] == 0 and counts["dropped"]["out_of_width"] == 2


@pytest.mark.parametrize("box", [(1400, 10, 1410, 1010), (-10, 10, 0, 1010), (10, -14, 690, -1)])
@pytest.mark.parametrize("others", [[(10, 10, 690, 1100)], [(710, 10, 1390, 1100), (10, 10, 690, 1100)]])
def test_a_box_left_with_no_area_once_clipped_to_the_page_is_off_the_page(box, others):
    # Within the slack of an edge but wholly outside the page: clipping leaves no area
    _, counts = build(row(others + [box]))
    assert {k: v for k, v in counts["dropped"].items() if v} in ({"out_of_width": 1}, {"out_of_width": 1, "empty": 1})


@pytest.mark.parametrize("box", [(-10, 10, 690, 1100), (710, 10, 1405, 1100), (10, -5, 690, 1100)])
def test_only_the_split_is_clipped_a_box_past_an_outer_edge_is_off_the_page(box):
    _, counts = build(row([(710, 10, 1390, 1100), (10, 10, 690, 1100), box]))
    assert counts["dropped"]["out_of_width"] == 1 and counts["retained_halves"] == 1


def test_rows_drawn_at_the_edges_never_crash_and_place_inside_the_inset():
    # Seeded rows with boxes at 0, the split and the far edge, a slack's width either side
    rnd = random.Random(9)

    def at():
        return round(rnd.choice([0, 700, 1400, rnd.uniform(0, 1400)]) + rnd.choice([0, rnd.uniform(-30, 30), rnd.uniform(-3, 3)]), 1)

    x, y, w, h = models.PANEL_BOX
    for _ in range(5000):
        frames = []
        for _ in range(rnd.randint(0, 6)):
            x1, x2 = sorted([at(), at()]) if rnd.random() < 0.9 else (at(), at())
            y1 = rnd.choice([0, rnd.uniform(-20, 20), rnd.uniform(0, 1000)])
            frames.append((x1, y1, x2, y1 + rnd.choice([rnd.uniform(-5, 5), rnd.uniform(50, 900)])))
        records, counts = build(row(frames))
        assert counts["retained_halves"] + sum(counts["dropped"].values()) == counts["halves"]
        for x1, y1, x2, y2 in (tuple(v / L.UNIT for v in b) for r in records for b in r["boxes"]):
            assert x - 1e-4 <= x1 < x2 <= x + w + 1e-4 and y - 1e-4 <= y1 < y2 <= y + h + 1e-4


def test_border_noise_is_split_so_no_frames_overlap():
    # 6 px across the split (clipped), frames overlapping by 4 px (under OVERLAP): kept.
    items, counts = build(row([(694, 10, 1390, 700), (1050, 704, 1390, 1380), (710, 704, 1054, 1380)] + LEFT))
    assert counts["retained_halves"] == 2
    boxes = next(r for r in items if r["half"] == 1)["boxes"]
    for i, a in enumerate(boxes):
        for b in boxes[i + 1 :]:
            assert min(a[2], b[2]) <= max(a[0], b[0]) or min(a[3], b[3]) <= max(a[1], b[1])


def test_hand_drawn_edges_a_few_pixels_apart_become_one_line():
    # Stacked frames whose left edges were annotated at 10, 14 and 12 px and right edges at
    # 690, 686 and 693; the gutters between them (8 px) stay.
    items, _ = build(row(RIGHT + [(10, 10, 690, 400), (14, 408, 686, 800), (12, 808, 693, 1390)]))
    boxes = next(r for r in items if r["half"] == 0)["boxes"]
    assert len({b[0] for b in boxes}) == 1 and len({b[2] for b in boxes}) == 1
    assert all(b[1] > a[3] for a, b in itertools.pairwise(boxes)), "gutters survive the snap"


def test_frames_drawn_edge_to_edge_get_a_gutter_and_stay_aligned():
    # A tall frame on the right touching two stacked frames on the left, which touch each other.
    items, _ = build(row(RIGHT + [(400, 10, 690, 1390), (10, 10, 400, 700), (10, 700, 400, 1390)]))
    tall, top, bottom = next(r for r in items if r["half"] == 0)["boxes"]
    gx, gy = models.GUTTER * L.UNIT, models.TIER_GUTTER * L.UNIT
    assert tall[0] - top[2] >= gx - 1 and tall[0] - bottom[2] >= gx - 1
    assert top[2] == bottom[2], "the stacked frames' right edges stay one line"
    assert bottom[1] - top[3] >= gy - 1
    assert abs(gy * L.H / (gx * L.W) - 2) < 0.01, "a tier gutter is twice an in-tier one in pixels"


def test_column_reading_is_tagged_for_review_not_reordered():
    # Right column top then bottom, then the left column's top: only column reading explains it.
    items, counts = build(row(RIGHT + [(360, 10, 690, 600), (360, 610, 690, 1390), (10, 10, 350, 600), (10, 610, 350, 1390)]))
    rec = next(r for r in items if r["half"] == 0)
    assert rec["order"] == "review" and counts["review_order"] == 1
    t = L.template(rec, "rev")
    assert [p["polygon"][0] for p in t["panels"]] == [[b[0] / L.UNIT, b[1] / L.UNIT] for b in rec["boxes"]]
    assert "reading order to review" in t["description"]


def test_duplicates_merge_at_a_hundredth_keeping_every_provenance_and_the_id_is_row_order_free():
    # The same page scanned 1.5 times larger, one pixel off: the same template.
    same = row([(700 + (x1 - 700) * 1.5 + 1, y1 * 1.5, 700 + (x2 - 700) * 1.5, y2 * 1.5) for x1, y1, x2, y2 in RIGHT], w2=1050)
    items, counts = build(SPREAD, same)  # `same` has no half 0
    rec = next(r for r in items if len(r["boxes"]) == 3)
    assert counts["layouts"] == 2 and rec["duplicates"] == [[1, 1]] and (rec["row"], rec["half"]) == (0, 1)
    items2, _ = build(same, SPREAD)
    assert sorted(r["id"] for r in items2) == sorted(r["id"] for r in items)
    rec2 = next(r for r in items2 if len(r["boxes"]) == 3)
    assert (rec2["row"], rec2["duplicates"]) == (0, [[1, 1]])


def test_features_and_description_come_from_geometry():
    items, _ = build(SPREAD)
    t = L.template(next(r for r in items if r["half"] == 1), "rev")
    f, panels = t["features"], t["panels"]
    assert f["count"] == 3 and f["main"] == 0 and panels[0]["area_rank"] == 1
    assert sorted(p["area_rank"] for p in panels) == [1, 2, 3]
    assert math.isclose(sum(p["area"] for p in panels), 1, abs_tol=2e-3)
    assert f["emphasis_index"] == panels[0]["area"]
    assert f["text_capacity"] == sum(p["text_capacity"] for p in panels) and all(p["text_capacity"] >= 1 for p in panels)
    assert panels[0]["ratio"] > panels[1]["ratio"]
    assert t["description"].startswith("3 panels in 2 rows (1-2); panel 1 leads with")


def test_assets_hold_no_caption_or_url_and_rewrite_byte_for_byte(tmp_path):
    rows = [SPREAD, row(RIGHT), row(RIGHT + [(10, 10, float("nan"), 400)])]
    source = {"dataset": L.DATASET, "revision": "rev", "file": "annotations.json"}
    tool.write_assets(rows, tmp_path / "a", source)
    tool.write_assets(json.loads(json.dumps(rows)), tmp_path / "b", source)
    for name in ("layouts.json", "manifest.json", "LICENSE-MangaZero.txt"):
        a = (tmp_path / "a" / name).read_bytes()
        assert a == (tmp_path / "b" / name).read_bytes()
        assert not a.startswith(b"\xef\xbb\xbf") and b"\r\n" not in a
    text = (tmp_path / "a" / "layouts.json").read_text(encoding="utf-8")
    assert CAPTION not in text and "http" not in text and '"c1"' not in text and "scratch/000" not in text
    manifest = json.loads((tmp_path / "a" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["counts"]["dropped"]["nonfinite"] == 2 and manifest["import"]["normalization"] == "frame-envelope"


def test_an_import_retaining_nothing_writes_nothing(tmp_path):
    with pytest.raises(SystemExit, match="retained no layout"):
        tool.write_assets([row(RIGHT, w1=None)], tmp_path / "out", {"revision": "rev"})
    assert not (tmp_path / "out").exists()


@pytest.fixture
def client(settings, fake):
    with TestClient(create_app(settings, registry(fake), ModelRegistry({})), base_url="http://127.0.0.1") as c:
        yield c


def test_the_api_filters_pages_and_reports_the_import(client, tmp_path, monkeypatch):
    tool.write_assets([SPREAD, row(RIGHT, path="scratch/001.jpg")], tmp_path / "lib", {"revision": "rev"})
    lib = L.Library(tmp_path / "lib")
    monkeypatch.setattr(L, "library", lambda: lib)
    all_ = client.get("/comic-layouts").json()
    assert all_["total"] == 2 and all_["manifest_hash"] and all_["import_counts"]["layouts"] == 2
    three = client.get("/comic-layouts", params={"panel_count": 3}).json()
    assert [t["features"]["count"] for t in three["items"]] == [3] and three["items"][0]["duplicates"] == [[1, 1]]
    assert client.get("/comic-layouts", params={"panel_count": 3, "order": "review"}).json()["total"] == 0
    assert client.get("/comic-layouts", params={"offset": 1, "limit": 1}).json()["items"][0]["features"]["count"] == 3
    one = client.get(f"/comic-layouts/{three['items'][0]['id']}").json()
    assert one == three["items"][0]
    assert client.get("/comic-layouts/mz-nothing").status_code == 404
    assert client.get("/comic-layouts", params={"panel_count": 9}).status_code == 422


def test_no_library_is_an_empty_answer_and_pages_stay_editable(client, tmp_path, monkeypatch):
    monkeypatch.setattr(L, "library", lambda: L.Library(tmp_path / "missing"))
    assert client.get("/comic-layouts").json() == {"items": [], "total": 0, "manifest_hash": "", "import_counts": None, "source": None}
    ep = client.post("/comics", json={"title": "Scratch layouts"}).json()
    page = ep["pages"][0] | {"layout_id": "mz-0123456789ab"}
    r = client.patch(f"/comics/{ep['id']}", json={"expected_revision": ep["revision"], "pages": [page, *ep["pages"][1:]]})
    assert r.status_code == 200, r.text
    assert client.get(f"/comics/{ep['id']}").json()["pages"][0]["layout_id"] == "mz-0123456789ab"


def test_the_shipped_library_is_nonempty_and_matches_its_manifest():
    lib = L.Library()
    assert lib.records, "the bundled layout library must be present"
    assert lib.manifest["counts"]["layouts"] == len(lib.records)
    assert lib.manifest["source"]["revision"] == tool.REVISION and lib.manifest["source"]["sha256"] == tool.SHA256
    raw = (L.LAYOUTS_DIR / "layouts.json").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == lib.manifest["layouts_sha256"]
    assert all(1 <= len(r["boxes"]) <= models.MAX_PANELS for r in lib.records)


# --- phase 10: shortlist, generated fallback, polygons, bleed and render sizes ----------------------


def want(count, shots=None, lines=None, emphasis=None, people=None):
    return {"count": count, "shots": shots or [None] * count, "lines": lines or [0] * count, "emphasis": emphasis or [0.5] * count,
            "people": people or [0] * count}  # fmt: skip


def page_of(polygons, **panel):
    return models.Page(index=0, side="left", panels=[models.Panel(order=i, polygon=p, **panel) for i, p in enumerate(polygons)])


def test_the_fallback_lays_out_every_count_right_to_left_without_overlap():
    for n in range(1, models.MAX_PANELS + 1):
        for main in (None, *range(n)):
            e = [0.5] * n if main is None else [0.9 if i == main else 0.3 for i in range(n)]
            t = L.fallback(want(n, emphasis=e))
            assert t["id"].startswith("gen-") and t["provenance"] == "generated" and t["id"] == L.fallback(want(n, emphasis=e))["id"]
            boxes = [[round(v * L.UNIT) for v in (*p["polygon"][0], *p["polygon"][2])] for p in t["panels"]]
            assert [p["order"] for p in t["panels"]] == list(range(n)) and L.order_check(boxes) == "rtl", (n, main)
            assert all(b[2] - b[0] >= L.MIN_LEAF * L.UNIT - 1 and b[3] - b[1] >= L.MIN_LEAF * L.UNIT - 1 for b in boxes)
            assert models.overlaps(page_of([p["polygon"] for p in t["panels"]])) is None
            if main is not None and n > 1:
                assert t["features"]["main"] == main  # the emphasized panel has the most room
            s = L.structure(boxes)
            assert s["tiers"] == 0.0 and s["order"] == 0.0, (n, main)
            # Tier gutters twice the in-tier ones; in-tier gutters of consecutive tiers never line up.
            tiers = [[b for b in boxes if b[1] == top] for top in sorted({b[1] for b in boxes})]
            for upper, lower in itertools.pairwise(tiers):
                assert lower[0][1] - upper[0][3] >= round(models.TIER_GUTTER * L.UNIT) - 1
                assert not {b[0] for b in upper[:-1]} & {b[0] for b in lower[:-1]}, (n, main)
            for tier in tiers:
                for a, b in itertools.pairwise(tier):
                    assert abs(a[0] - b[2] - models.GUTTER * L.UNIT) <= 1


def test_a_fallback_under_the_minimum_becomes_equal_rows(monkeypatch):
    monkeypatch.setattr(L, "MIN_LEAF", 0.2)  # 8 panels with one emphasized need five rows: too thin now
    t = L.fallback(want(8, emphasis=[0.9] + [0.1] * 7))
    assert t["features"]["rows"] == [2, 2, 2, 2] and t["features"]["emphasis_index"] == 0.15  # 3:2 cells
    t = L.fallback(want(7, emphasis=[0.9] + [0.1] * 6))  # its other rows 0.16 tall: under the minimum
    assert t["features"]["rows"] == [2, 2, 2, 1]  # an odd last panel across its row


def test_the_score_weighs_shot_text_and_emphasis():
    wide = {"ratio": 1.8, "text_capacity": 1, "area": 0.75}
    tall = {"ratio": 0.6, "text_capacity": 1, "area": 0.25}
    tiers = [[600, 500, 9400, 7000], [600, 7300, 9400, 9500]]  # two tiers, the first leads: structure 0
    clean = {"tiers": 0.0, "order": 0.0, "dominant": 0.0, "people": 0.0}
    s, parts = L.score([wide, tall], want(2, ["wide", "full_body"], [3, 1], [1.0, 0.0]), tiers)
    assert parts == {"shot": 0.0, "text": 0.5, "emphasis": 0.0, **clean}  # 2 of 4 balloons have no room
    assert s == 0.25 * 0.5
    s, parts = L.score([tall, wide], want(2, ["wide", "full_body"], [0, 0], [0.5, 0.5]), tiers)
    assert parts == {"shot": 1.0, "text": 0.0, "emphasis": 0.25, **clean} and s == 0.30 + 0.10 * 0.25
    one = L.score([wide | {"area": 1.0}], want(1), [[600, 500, 9400, 9500]])
    assert one == (0.0, {"shot": 0.0, "text": 0.0, "emphasis": 0.0, **clean})  # nothing scripted
    # people weighs as much as every fit part together: a cramped layout scores at least 1.
    assert sum(v for k, v in L.WEIGHTS.items() if k != "people") == 1 == L.WEIGHTS["people"]


def test_people_in_a_too_narrow_frame_rank_below_a_wide_frame_and_the_fallback_widens_them(tmp_path):
    # A MOSS page drew a two-person wide shot in a 0.4 column and lost one of them past the frame;
    # the ranking never saw how many people a panel holds.
    assert L.needs(1) == 0.0 and L.needs(2) == 0.9 and L.needs(3) == 1.35
    assert L.narrow(0.4, 2) and not L.narrow(0.9, 2) and not L.narrow(0.1, 1) and not L.narrow(0.1, 0)
    column, wide = {"ratio": 0.4, "text_capacity": 1, "area": 0.5}, {"ratio": 1.8, "text_capacity": 1, "area": 0.5}
    tiers = [[600, 500, 9400, 7000], [600, 7300, 9400, 9500]]
    two = want(2, ["wide", None], people=[2, 1])
    cramped, fits = L.score([column, wide], two, tiers), L.score([wide, column], two, tiers)
    assert cramped[1]["people"] == 1.0 and fits[1]["people"] == 0.0 and cramped[0] >= 1 > fits[0]
    # In the shortlist too, where the two columns' family would otherwise lead for full-body shots.
    lib = small_library(tmp_path, SIDE, STACK)
    ids = {r["row"]: r["id"] for r in lib.records}
    assert [c["layout_id"] for c in L.shortlist(lib, want(2, ["full_body"] * 2))[0]] == [ids[0], ids[1]]
    found = L.shortlist(lib, want(2, ["full_body"] * 2, people=[2, 0]))[0]
    assert [c["layout_id"] for c in found] == [ids[1], ids[0]] and found[1]["parts"]["people"] == 1.0
    # The generated layout never squeezes them, whoever else is on the page.
    t = L.fallback(want(4, ["wide", "close_up", None, None], people=[2, 1, 0, 1]))
    assert t["panels"][0]["ratio"] >= 0.9 and t["features"]["rows"][0] == 1  # a row of their own
    for n in range(1, models.MAX_PANELS + 1):
        for people in ([2] * n, [3, *[1] * (n - 1)], [*[0] * (n - 1), 6], [k % 4 for k in range(n)]):
            for e in ([0.5] * n, [0.9, *[0.3] * (n - 1)]):
                t = L.fallback(want(n, emphasis=e, people=people))
                assert not any(L.narrow(p["ratio"], k) for p, k in zip(t["panels"], people)), (n, people, e)
                boxes = [[round(v * L.UNIT) for v in (*p["polygon"][0], *p["polygon"][2])] for p in t["panels"]]
                assert L.order_check(boxes) == "rtl" and models.overlaps(page_of([p["polygon"] for p in t["panels"]])) is None


def test_a_template_with_a_frame_too_small_to_find_is_never_shortlisted(tmp_path):
    # Live: a template's 4.5%-high strip was never drawn as a frame of its own, so the page stopped.
    lib = small_library(tmp_path, STACK, THIN)
    assert len(lib.records) == 2
    found, passed = L.shortlist(lib, want(2))
    assert [c["layout_id"] for c in found] == [r["id"] for r in lib.records if r["row"] == 0] and passed == 1
    thin = [p["polygon"] for p in lib.template(next(r for r in lib.records if r["row"] == 1))["panels"]]
    assert [u["panel"] for u in L.undrawn(page_of(thin))] == [1] and L.undrawn(page_of([p["polygon"] for p in found[0]["template"]["panels"]])) == []


def test_structure_reads_tiers_blockage_and_a_lead_panel():
    # Tall on the left beside a stack on the right: the stack is read first, so that order is clean.
    stack_first = [[5100, 500, 9400, 4900], [5100, 5200, 9400, 9500], [600, 500, 4800, 9500]]
    assert L.reading(stack_first) == [0, 1, 2]
    s = L.structure(stack_first)
    assert s["order"] == 0.0 and s["tiers"] == 1.0  # the stack's gutter is its only one, not a tier line
    # The story wanting the tall panel between the stacked two reads against the geometry.
    assert L.structure([stack_first[0], stack_first[2], stack_first[1]])["order"] == 1.0
    # Two columns with stepped horizontal gutters: no straight tier line, read down the columns.
    stepped = [[5100, 500, 9400, 4000], [600, 500, 4800, 5000], [5100, 4300, 9400, 9500], [600, 5300, 4800, 9500]]
    s = L.structure(stepped)
    assert s["tiers"] == 1.0 and s["order"] == 1.0 and L.reading(stepped) == [0, 2, 1, 3]
    # A grid of equals has no lead; one frame half again the next is the lead.
    grid = [[5100, 500, 9400, 4900], [600, 500, 4900, 4900], [5100, 5200, 9400, 9500], [600, 5200, 4900, 9500]]
    assert L.structure(grid) == {"tiers": 0.0, "order": 0.0, "dominant": 1.0}
    assert L.structure([[600, 500, 9400, 5900], [600, 6200, 9400, 9500]])["dominant"] == 0.0  # 5400 over 3300
    # A pinwheel has no straight cut at all.
    pinwheel = [[3000, 500, 9400, 3000], [6500, 3300, 9400, 9500], [600, 7000, 6200, 9500], [600, 500, 2700, 6700], [3000, 3300, 6200, 6700]]
    assert L.reading(pinwheel) is None and L.structure(pinwheel)["order"] == 1.0


# Half 0 only (half 1 empty), envelopes of the inset's shape (680 × 980) unless said: side by side,
# stacked, a narrow strip of the page (squared, the stack again), column reading, three rows.
SIDE = [(360, 10, 690, 990), (10, 10, 340, 990)]
STACK = [(10, 10, 690, 490), (10, 510, 690, 990)]
NARROW = [(300, 10, 400, 490), (300, 510, 400, 990)]
COLUMN = [(360, 510, 690, 990), (10, 10, 340, 490)]
THREE = [(10, 10, 690, 320), (10, 340, 690, 660), (10, 680, 690, 990)]
THIN = [(10, 10, 690, 890), (10, 910, 690, 990)]  # its lower strip about 7% of the page high


def small_library(tmp_path, *frames):
    tool.write_assets([row(f, path=f"scratch/{i}.jpg") for i, f in enumerate(frames)], tmp_path / "lib", {"revision": "rev"})
    return L.Library(tmp_path / "lib")


def test_the_shortlist_keeps_the_count_and_rtl_order_and_ranks_by_shot(tmp_path):
    lib = small_library(tmp_path, SIDE, STACK, NARROW, COLUMN, THREE)
    ids = {r["row"]: r["id"] for r in lib.records}
    assert len(ids) == 4 and lib.by_id[ids[3]]["order"] == "review"
    assert lib.by_id[ids[1]]["duplicates"] == [[2, 0]]  # the narrow strip squares out to the stack
    found, matching = L.shortlist(lib, want(2, ["wide", "wide"]))
    assert matching == 2 and [c["layout_id"] for c in found] == [ids[1], ids[0]]  # stacked wide frames first
    assert [c["layout_id"] for c in L.shortlist(lib, want(2, ["full_body", "full_body"]))[0]] == [ids[0], ids[1]]
    assert L.shortlist(lib, want(3))[1] == 1 and L.shortlist(lib, want(5)) == ([], 0)  # none fit: the fallback only


def test_the_shortlist_takes_each_familys_best_before_a_near_copy(tmp_path):
    # Two of one family (1-1-1, the first leads) and a 1-2 page whose tall frames fit wide shots worse.
    lead = [(10, 10, 690, 500), (10, 520, 690, 750), (10, 770, 690, 990)]
    copy = [(10, 10, 690, 530), (10, 550, 690, 770), (10, 790, 690, 990)]
    split = [(10, 10, 690, 490), (360, 510, 690, 990), (10, 510, 340, 990)]
    lib = small_library(tmp_path, lead, copy, split)
    ids = {r["row"]: r["id"] for r in lib.records}
    found = L.shortlist(lib, want(3, ["wide"] * 3))[0]
    assert found[0]["score"] < found[2]["score"] < found[1]["score"]  # both copies outscore the 1-2 page
    assert found[1]["layout_id"] == ids[2] and {found[0]["layout_id"], found[2]["layout_id"]} == {ids[0], ids[1]}


def test_equal_scores_keep_the_id_order_up_to_the_shortlist(tmp_path, monkeypatch):
    lib = small_library(tmp_path, SIDE, STACK)
    assert [c["score"] for c in L.shortlist(lib, want(2))[0]] == [0.1, 0.1]  # nothing scripted, no lead panel
    monkeypatch.setattr(L, "SHORTLIST", 1)
    assert [c["layout_id"] for c in L.shortlist(lib, want(2))[0]] == [min(r["id"] for r in lib.records)]


def scripted(client, ep, shots, lines):
    """Page 1 as `len(shots)` stacked frames with these shots and written lines."""
    page = ep["pages"][0]
    n = len(shots)
    h = (0.9 - 0.02 * (n - 1)) / n
    page["panels"] = [
        {"id": str(uuid.uuid4()), "order": i, "polygon": models.rect(0.06, round(0.05 + i * (h + 0.02), 4), 0.88, round(h, 4)),
         "shot": s, "lines": [{"id": str(uuid.uuid4()), "text": f"대사 {k}"} for k in range(k_)]}
        for i, (s, k_) in enumerate(zip(shots, lines))
    ]  # fmt: skip
    page["bubbles"] = [{"id": str(uuid.uuid4()), "line_id": ln["id"], "box": {"x": 0.1, "y": 0.1, "w": 0.05, "h": 0.03}}
                       for p in page["panels"] for ln in p["lines"]]  # fmt: skip
    r = save(client, ep)
    assert r.status_code == 200, r.text
    return r.json()


def test_the_api_ranks_the_stored_page_and_always_offers_a_fallback(client, tmp_path, monkeypatch):
    lib = small_library(tmp_path, SIDE, STACK, THREE)
    monkeypatch.setattr(L, "library", lambda: lib)
    ep = scripted(client, new_episode(client, page_count=1), ["wide", "wide"], [1, 0])
    body = {"page_id": ep["pages"][0]["id"], "expected_revision": ep["revision"]}
    out = client.post(f"/comics/{ep['id']}/layout-candidates", json=body).json()
    assert out["intent"] == {"count": 2, "shots": ["wide", "wide"], "lines": [1, 0], "emphasis": [0.5, 0.5], "people": [0, 0]}
    assert out["matching"] == 2 and len(out["candidates"]) == 2 and out["manifest_hash"] == lib.manifest_hash
    assert out["fallback"]["provenance"] == "generated" and len(out["fallback"]["panels"]) == 2
    assert client.post(f"/comics/{ep['id']}/layout-candidates", json=body).json()["question_hash"] == out["question_hash"]
    assert client.post(f"/comics/{ep['id']}/layout-candidates", json=body | {"expected_revision": 0}).status_code == 409
    assert client.post(f"/comics/{ep['id']}/layout-candidates", json=body | {"page_id": "nope"}).status_code == 422
    # The generated layout applied and saved, under its own id.
    ep["pages"][0]["layout_id"] = out["fallback"]["id"]
    for p, f in zip(ep["pages"][0]["panels"], out["fallback"]["panels"]):
        p["polygon"] = f["polygon"]
    assert save(client, ep).json()["pages"][0]["layout_id"].startswith("gen-")


def test_without_a_library_only_the_fallback_is_offered(client, tmp_path, monkeypatch):
    monkeypatch.setattr(L, "library", lambda: L.Library(tmp_path / "missing"))
    ep = scripted(client, new_episode(client, page_count=1), ["close_up"] * 8, [3] + [0] * 7)
    out = client.post(f"/comics/{ep['id']}/layout-candidates", json={"page_id": ep["pages"][0]["id"], "expected_revision": ep["revision"]}).json()
    assert out["candidates"] == [] and out["matching"] == 0 and out["manifest_hash"] == ""
    assert out["fallback"]["features"]["count"] == 8


def test_polygons_take_3_to_8_clockwise_simple_vertices_inside_the_page():
    assert models.Panel(polygon=[[0.1, 0.1], [0.9, 0.1], [0.5, 0.9]]).bounds == (0.1, 0.1, 0.8, 0.8)
    models.Panel(polygon=[[0.1, 0.1], [0.9, 0.1], [0.9, 0.5], [0.7, 0.9], [0.1, 0.9]])  # a slanted corner
    models.Panel(polygon=[[0.1, 0.1], [0.5, 0.3], [0.9, 0.1], [0.9, 0.9], [0.1, 0.9]])  # concave, still simple
    bad = [
        [[0.1, 0.1], [0.9, 0.1]],  # 2 vertices
        [[0.1 + 0.1 * i, 0.1] for i in range(5)] + [[0.9, 0.9], [0.5, 0.9], [0.3, 0.9], [0.1, 0.9]],  # 9
        [[0.1, 0.1], [0.5, 0.9], [0.9, 0.1]],  # counter-clockwise
        [[0.1, 0.1], [0.9, 0.9], [0.9, 0.1], [0.1, 0.9]],  # a bow tie
        [[0.1, 0.1], [0.9, 0.1], [0.5, 0.1], [0.5, 0.9]],  # folds back along an edge
        [[0.1, 0.1], [0.9, 0.1], [0.9, 0.1], [0.1, 0.9]],  # a vertex twice
        [[0.1, 0.1], [1.2, 0.1], [0.5, 0.9]],  # off the page
        [[0.1, 0.1], [float("nan"), 0.1], [0.5, 0.9]],
        [[0.1, 0.1], [0.5, 0.1], [0.9, 0.1]],  # no area
    ]
    for polygon in bad:
        with pytest.raises(ValueError):
            models.Panel(polygon=polygon)


def test_bleed_needs_an_edge_on_that_page_side_and_is_kept_in_side_order():
    top_left = models.rect(0.0, 0.0, 0.5, 0.4)
    assert models.Panel(polygon=top_left, bleed_edges=["left", "top"]).bleed_edges == ["top", "left"]
    for sides in (["right"], ["top", "top"]):
        with pytest.raises(ValueError):
            models.Panel(polygon=top_left, bleed_edges=sides)
    with pytest.raises(ValueError):  # a vertex on the edge is not an edge on it
        models.Panel(polygon=[[0.2, 0.0], [0.5, 0.3], [0.1, 0.3]], bleed_edges=["top"])


def test_frames_may_share_a_border_but_not_overlap(client):
    assert models.overlaps(page_of([models.rect(0.1, 0.1, 0.4, 0.8), models.rect(0.5, 0.1, 0.4, 0.8)])) is None
    diagonal = [[[0.1, 0.1], [0.6, 0.1], [0.4, 0.9], [0.1, 0.9]], [[0.6, 0.1], [0.9, 0.1], [0.9, 0.9], [0.4, 0.9]]]
    assert models.overlaps(page_of(diagonal)) is None  # a slanted shared border
    assert "panels 1 and 2 overlap" in models.overlaps(page_of([models.rect(0.1, 0.1, 0.45, 0.8), models.rect(0.5, 0.1, 0.4, 0.8)]))
    ep = new_episode(client, page_count=1)
    page = ep["pages"][0]
    page["panels"][0]["polygon"] = models.rect(0.06, 0.05, 0.5, 0.9)
    page["panels"].append({"id": str(uuid.uuid4()), "order": 1, "polygon": models.rect(0.5, 0.05, 0.44, 0.9)})
    r = save(client, ep)
    assert r.status_code == 422 and "overlap" in r.text
    preview = client.post(f"/comics/{ep['id']}/preview", json={"page": page}).json()
    assert preview["problems"] == ["page 1: panels 1 and 2 overlap; frames may share a border, not cover each other"]


def red_png(size=(64, 90)):
    buf = io.BytesIO()
    Image.new("RGB", size, (200, 30, 30)).save(buf, "PNG")
    return buf.getvalue()


def test_bleed_runs_the_art_off_the_page_and_borderless_draws_no_line():
    page = models.Page(index=0, side="left", panels=[
        models.Panel(order=0, polygon=models.rect(0.0, 0.0, 1.0, 0.45), bleed_edges=["top", "right", "left"], image_id=1),
        models.Panel(order=1, polygon=[[0.3, 0.5], [0.94, 0.5], [0.94, 0.95], [0.4, 0.95]], border=models.Border(enabled=False), image_id=1),
        models.Panel(order=2, polygon=[[0.06, 0.55], [0.25, 0.95], [0.06, 0.95]], border=models.Border(width=12), image_id=1),
    ])  # fmt: skip
    svg = render.page_svg(page, lambda id: red_png())
    assert svg.count('stroke-width="6"') == 1 and svg.count('stroke-width="12"') == 1  # the bleed path, the triangle
    assert '<path d="M1702,1080 L0,1080"' in svg  # only the bleeding panel's bottom edge is stroked
    im = Image.open(io.BytesIO(render.page_png(svg))).convert("RGB")
    assert im.getpixel((2, 2)) == im.getpixel((1699, 2)) == (200, 30, 30)  # art to the page's corners
    assert im.getpixel((851, 1080))[0] < 60  # its one stroke
    x1 = round(0.94 * render.W)
    assert im.getpixel((x1 - 2, 1500)) == (200, 30, 30) and im.getpixel((x1 + 3, 1500)) == (255, 255, 255)  # borderless edge
    assert im.getpixel((round(0.4 * render.W) - 40, round(0.95 * render.H) - 5)) == (255, 255, 255)  # clipped to its slant


def test_extreme_frames_render_clamped_and_every_size_is_one_t2i_makes():
    strip = models.Panel(polygon=models.rect(0.06, 0.4, 0.88, 0.03))
    assert service._ratio(strip) == "4:1" and service.render_size(strip) == (2048, 512) and service.clamped(strip)
    pole = models.Panel(polygon=models.rect(0.4, 0.05, 0.03, 0.9))
    assert service._ratio(pole) == "1:4" and service.render_size(pole) == (512, 2048)
    assert not service.clamped(models.Panel(polygon=models.rect(0.06, 0.05, 0.88, 0.44)))
    for w in (0.02, 0.05, 0.1, 0.3, 0.6, 1.0):
        for h in (0.02, 0.05, 0.1, 0.3, 0.6, 1.0):
            size = service.render_size(models.Panel(polygon=models.rect(0, 0, w, h)))
            assert all(256 <= s <= 2048 and s % 16 == 0 for s in size) and 0.9e6 < size[0] * size[1] < 1.2e6, (w, h, size)


@pytest.fixture
def comic(settings, fake, comic_hybrid_models):
    from conftest import scenery_hybrid_pipelines
    t2i = FakeT2I()
    with TestClient(create_app(settings, registry(*scenery_hybrid_pipelines(settings, t2i), fake), ModelRegistry({})), base_url="http://127.0.0.1") as c:
        c.t2i = t2i
        yield c


def test_a_strip_uses_the_whole_page_composition_and_records_the_detected_geometry(comic):
    ep = new_episode(comic, page_count=1)
    # A strip still big enough to find once drawn (layouts.DRAWN): a thinner one is refused.
    ep["pages"][0]["panels"][0].update(prompt="empty railway", polygon=models.rect(0.06, 0.4, 0.88, 0.1))
    ep = save(comic, ep).json()
    run = render_panel(comic, ep)
    assert run.status_code == 202, run.text
    wait_for(comic, run.json()["job_id"], "done")
    assert comic.t2i.requests[-1]["ratios"] == ["1024:1440"]
    ep = get(comic, ep)
    panel = ep["pages"][0]["panels"][0]
    assert ep['settings']['renderer'] == 'hybrid'
    assert panel['render_size'] != [2048, 512]
    assert panel['image_id'] is not None


def test_stroke_text_and_crop_edits_keep_the_render_and_a_ratio_change_stales_it(comic):
    ep = new_episode(comic, page_count=1)
    ep["pages"][0]["panels"][0]["prompt"] = "empty cafe"
    ep = save(comic, ep).json()
    wait_for(comic, render_panel(comic, ep).json()["job_id"], "done")
    ep = get(comic, ep)
    pid = ep["pages"][0]["panels"][0]["id"]
    assert ep["panels"][pid]["status"] == "review"
    p = ep["pages"][0]["panels"][0]
    p.update(border={"enabled": False, "width": 6}, crop={"mode": "contain", "focal": [0.2, 0.3]})
    p["lines"][0]["text"] = "안녕"
    ep = save(comic, ep).json()
    assert ep["panels"][pid]["status"] == "review" and ep["pages"][0]["panels"][0]["image_id"] is not None
    ep["pages"][0]["panels"][0].update(polygon=models.rect(0.0, 0.0, 0.94, 0.95), bleed_edges=["top", "left"])  # another box
    assert save(comic, ep).json()["panels"][pid]["status"] == "stale"
