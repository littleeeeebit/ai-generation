"""The page layout library (phase 9): MangaZero rows split, filtered, normalized by their frame
envelope, deduplicated and served; synthetic rows only, no network."""

import hashlib
import importlib.util
import itertools
import json
import math
import random

import pytest
from fastapi.testclient import TestClient
from studio.api.app import create_app
from studio.comic import layouts as L
from studio.comic import models
from studio.engine.registry import ModelRegistry
from studio.pipelines.base import registry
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
        # The envelope touches the inset on one axis (a uniform fit), centred on the other.
        assert math.isclose(max(xs) - min(xs), iw, abs_tol=2e-4) or math.isclose(max(ys) - min(ys), ih, abs_tol=2e-4)
    # Relative boxes survive: half 0's two frames keep their source height ratio 590:780.
    left = next(r for r in items if r["half"] == 0)["boxes"]
    assert math.isclose((left[0][3] - left[0][1]) / (left[1][3] - left[1][1]), 590 / 780, rel_tol=2e-3)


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
    gx, gy = L.MIN_GUTTER * L.UNIT, L.MIN_GUTTER * L.UNIT * L.W / L.H
    assert tall[0] - top[2] >= gx - 1 and tall[0] - bottom[2] >= gx - 1
    assert top[2] == bottom[2], "the stacked frames' right edges stay one line"
    assert bottom[1] - top[3] >= gy - 1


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
    assert CAPTION not in text and "http" not in text and "c1" not in text and "scratch/000" not in text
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
    if not lib.records:
        pytest.skip("no layout library imported")
    assert lib.manifest["counts"]["layouts"] == len(lib.records)
    assert lib.manifest["source"]["revision"] == tool.REVISION and lib.manifest["source"]["sha256"] == tool.SHA256
    raw = (L.LAYOUTS_DIR / "layouts.json").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == lib.manifest["layouts_sha256"]
    assert all(1 <= len(r["boxes"]) <= models.MAX_PANELS for r in lib.records)
