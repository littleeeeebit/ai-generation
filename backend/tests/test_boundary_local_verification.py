"""The boundary verifier must refuse a visually or geometrically wrong result."""

import importlib.util
import io
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image
from studio.comic import hybrid, render, service
from studio.comic.models import Page, Panel, rect
from studio.jobs import store as store_module

spec = importlib.util.spec_from_file_location("boundary_local", Path(__file__).parents[2] / "tools/verify_comic_boundaries.py")
boundary = importlib.util.module_from_spec(spec)
spec.loader.exec_module(boundary)


def test_synthetic_catalogue_passes_production_readiness_without_real_weights(settings, monkeypatch):
    from studio.engine.catalogue import ENTRIES
    from studio.engine.comic_dependencies import hybrid_dependencies

    monkeypatch.setitem(ENTRIES, "moss-charref", ENTRIES["moss-charref"])
    boundary.models(settings)
    assert all(row["ready"] for row in hybrid_dependencies(settings.models_dir))
    assert max(file.stat().st_size for file in settings.models_dir.rglob("*") if file.is_file()) < 1024


@pytest.fixture
def results(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    pages, states, rows, calls = {}, {}, [], []
    for index, (route, color) in enumerate(boundary.COLORS.items()):
        panels = [Panel(order=i, polygon=rect(.09, y, .82, h), image_id=index + 1, render_size=(160, 200))
                  for i, (y, h) in enumerate([(.07, .24), (.36, .24), (.65, .28)] if route == "assembled" else [(.07, .86)])]
        page = Page(index=0, side="right", panels=panels)
        if route == "composition":
            page.panels[0].border.enabled = False
            page.panels[0].edge_intent='raster'
            page.panels[0].edge_source=99
        if route == "frame-redraw":
            page.panels[0].polygon = rect(.09, 0, .82, .93)
            page.panels[0].bleed_edges = ["top"]
        pages[route] = page
        image = Image.new("RGB", (160, 200), color)
        image.save(data / f"{index+1}.png")
        png = io.BytesIO()
        image.save(png, format="PNG")
        svg = render.page_svg(page, lambda artifact: png.getvalue())
        (tmp_path / f"{route}.svg").write_text(svg, encoding="utf-8")
        (tmp_path / f"{route}.png").write_bytes(render.page_png(svg))
        rows.append({"route": route, "id": route, "requested": page.model_dump(mode="json")})
        states[route] = {"hybrid_pages": {str(page.id): "run"}, "runs": {"run": {"status": "done", "hybrid": {"composite":99,
            "analysis": {"assembled": route == "assembled", "geometry": hybrid.boundaries(page, page)}}}}}
        calls += [{"route": route, "composition": True}] * (3 if route == "assembled" else 1)
        calls += [{"route": route, "composition": False}] * {"composition": 0, "frame-redraw": 1, "assembled": 3}[route]
    (tmp_path / "boundary-pages.json").write_text(json.dumps(rows), encoding="utf-8")
    (tmp_path / "engine-calls.json").write_text(json.dumps(calls), encoding="utf-8")
    closed = []

    class Store:
        def __init__(self, path):
            pass

        def get(self, model, key):
            return SimpleNamespace(path=f"{key}.png") if model is store_module.Artifact else key

        def close(self):
            closed.append(True)

    monkeypatch.setattr(store_module, "Store", Store)
    monkeypatch.setattr(service, "pages", lambda ep: [pages[ep]])
    monkeypatch.setattr(service, "state", lambda ep: states[ep])
    return tmp_path, pages, states, closed


def test_clean_results_measure_all_routes_and_close_the_store(results):
    root, _, _, closed = results
    actual = boundary.check(root)
    assert set(actual) == {"requested-boundaries", "clean-crops", "preview-export", "rendering-routes", "edge-intent"}
    assert len(json.loads((root / "measurements.json").read_text(encoding="utf-8"))) == 3
    assert closed == [True]


@pytest.mark.parametrize("defect", ["crop-border", "export", "saved-frame", "stale-geometry", "extra-redraw", "unclassified-marking", "wrong-source"])
def test_wrong_results_cannot_be_reported_as_passed(results, defect):
    root, pages, states, closed = results
    if defect == "crop-border":
        image = Image.open(root / "data/1.png").convert("RGB")
        image.putpixel((0, 0), (0, 0, 0))
        image.save(root / "data/1.png")
    elif defect == "export":
        image = Image.open(root / "composition.png").convert("RGB")
        image.putpixel((0, 0), (0, 0, 0))
        image.save(root / "composition.png")
    elif defect == "saved-frame":
        pages["composition"].panels[0].polygon = rect(.03, .07, .88, .86)
    elif defect == "stale-geometry":
        states["composition"]["runs"]["run"]["hybrid"]["analysis"]["geometry"]["outer_frame_margins"][0] = 0
    elif defect=='unclassified-marking':
        pages['composition'].panels[0].edge_intent='unclassified'
        pages['composition'].panels[0].edge_source=None
    elif defect=='wrong-source':
        pages['composition'].panels[0].edge_source=100
    else:
        path = root / "engine-calls.json"
        calls = json.loads(path.read_text(encoding="utf-8"))
        calls.append({"route": "composition", "composition": False})
        path.write_text(json.dumps(calls), encoding="utf-8")
    with pytest.raises((AssertionError, hybrid.Review)):
        boundary.check(root)
    assert closed == [True] and not (root / "measurements.json").exists()
