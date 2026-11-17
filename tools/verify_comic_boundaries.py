"""Synthetic engine output; real comic queue, geometry, previews and editor exports."""

import asyncio
import hashlib
import io
import json
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
from PIL import Image, ImageDraw

COLORS = {"composition": (140, 160, 180), "frame-redraw": (150, 170, 190), "assembled": (160, 180, 200)}


def models(settings):
    from studio.engine.catalogue import COMIC_MOSS, ENTRIES
    from studio.engine.registry import ANIMA_FOLDER, ANIMA_INT8, BLOCK_MAP

    ENTRIES["moss-charref"] = replace(ENTRIES["moss-charref"], sha256=hashlib.sha256(b"model").hexdigest())
    for name in (*COMIC_MOSS, "sam2.1-hiera-large", "pixai-tagger-v1.0", "lllite-inpainting", "face-yolo", "snapref-v2a-pre2"):
        entry = ENTRIES[name]
        for file in entry.files:
            path = settings.models_dir / entry.dir / entry.saved(file)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"model")
        if entry.sums:
            (settings.models_dir / entry.dir / entry.sums).write_text("\n".join(
                f'{hashlib.sha256(b"model").hexdigest()}  {entry.saved(f)}' for f in entry.files if f != entry.sums), encoding="utf-8")
    anima = settings.models_dir / ANIMA_FOLDER
    anima.mkdir(parents=True)
    for file in ("modular_model_index.json", BLOCK_MAP, ANIMA_INT8):
        (anima / file).write_bytes(b"model")
    for directory in ("transformer", "text_conditioner", "text_encoder", "vae", "tokenizer", "t5_tokenizer", "scheduler"):
        (anima / directory).mkdir()
        (anima / directory / "config.json").write_text("{}", encoding="utf-8")
    settings.rtmw_dir.mkdir(parents=True)
    for file in ("yolox_m_humanart.onnx", "rtmw-dw-x-l_384x288.onnx"):
        (settings.rtmw_dir / file).write_bytes(b"model")


def serve(root):
    from studio.api.app import create_app
    from studio.engine.registry import ModelRegistry
    from studio.engine.llm import Expander
    from studio.pipelines.base import Output, registry
    from studio.pipelines.hybrid import HybridCrop, HybridMask, HybridComposite
    from studio.pipelines.sam_mask import SamMask
    from studio.pipelines.t2i_moss import T2IMoss, size
    from studio.recipes.comic import ComicPageCut, ComicPageScaffold
    from studio.recipes.hybrid import ComicHybrid
    from studio.server import serve as serve_app
    from studio.settings import load

    settings = load()
    assert settings.data_dir.resolve() == root / "data"
    models(settings)
    from studio.engine.comic_dependencies import hybrid_dependencies
    assert all(row["ready"] for row in hybrid_dependencies(settings.models_dir)), "Synthetic catalogue is incomplete"
    calls, people_checks = [], []

    class FixtureMoss(T2IMoss):
        def run(self, req, ctx):
            route = next(key for key in COLORS if f"boundary-{key}" in req.prompt)
            composition = "Exactly " in req.prompt
            calls.append({"route": route, "composition": composition})
            (root / "engine-calls.json").write_text(json.dumps(calls), encoding="utf-8")
            image = Image.new("RGB", size(req.ratios[0], req.megapixels), COLORS[route])
            if composition:
                image = Image.new("RGB", image.size, "white")
                draw = ImageDraw.Draw(image)
                draw.rectangle((4, 4, image.width-5, image.height-5), fill=COLORS[route], outline="black", width=3)
                if route == "frame-redraw":
                    draw.line((4, image.height//2, image.width-5, image.height//2), fill="black", width=3)
            return [Output(image=image, seed=req.seed, params=req.model_dump())]

    def people(image):
        # A false person in an empty scene forces the production frame-redraw path once.
        redrawing = image.getpixel((image.width//2, image.height//4)) == COLORS["frame-redraw"]
        people_checks.append(redrawing)
        return [((20, 20, 400, 700), .9)] if redrawing and sum(people_checks) == 1 else []

    sam = SimpleNamespace(release=lambda: None)
    class OfflineExpander(Expander):
        def _hosted(self, *args, **kwargs):
            raise AssertionError("External providers are disabled in this registered flow")

    recipe = ComicHybrid(settings, SimpleNamespace(detect=lambda image: []), SimpleNamespace(persons=people), sam, None)
    app = create_app(settings, registry(FixtureMoss(), recipe, HybridCrop(), HybridMask(), HybridComposite(), SamMask(sam),
                                      ComicPageCut(), ComicPageScaffold()), ModelRegistry({}), OfflineExpander(settings))
    asyncio.run(serve_app(app, 10765, False))


def check(root):
    from studio.comic import hybrid, render, service
    from studio.comic.models import Page
    from studio.jobs.store import Artifact, Episode, Store
    from studio.settings import Settings

    settings = Settings(data_dir=root / "data")
    calls = json.loads((root / "engine-calls.json").read_text(encoding="utf-8"))
    rows = json.loads((root / "boundary-pages.json").read_text(encoding="utf-8"))
    measurements = []
    store = Store(settings.db_path)
    try:
        for row in rows:
            route, requested = row["route"], row["requested"]
            ep = store.get(Episode, row["id"])
            state = service.state(ep)
            page = service.pages(ep)[0]
            run = state["runs"][state["hybrid_pages"][str(page.id)]]
            assert run["status"] == "done", run["hybrid"].get("review")
            analysis = run["hybrid"]["analysis"]
            if route=='composition':
                assert page.in_order()[0].edge_intent=='raster', 'The ambiguous composition must be explicitly classified'
            for panel in page.in_order():
                if panel.edge_intent!='unclassified':
                    assert panel.edge_source==run['hybrid']['composite'], 'A marking belongs to the inspected composite'
            geometry = analysis["geometry"]
            assert geometry["resolution"] == [1702, 2400]
            assert geometry["coordinate_tolerance_px"] == 0 and geometry["raster_tolerance_px"] == 1
            final_geometry = hybrid.boundaries(Page.model_validate(requested), page)
            assert all(geometry[key] == value for key, value in final_geometry.items()), "Recorded geometry differs from the final page"
            assert [p.polygon for p in page.in_order()] == [[tuple(xy) for xy in p["polygon"]] for p in requested["panels"]]
            assert [str(p.id) for p in page.in_order()] == [p["id"] for p in requested["panels"]]
            assert bool(analysis.get("assembled")) == (route == "assembled")
            route_calls = [c for c in calls if c["route"] == route]
            assert sum(c["composition"] for c in route_calls) == (hybrid.PAGE_REDRAWS+1 if route == "assembled" else 1)
            assert sum(not c["composition"] for c in route_calls) == {"composition": 0, "frame-redraw": 1, "assembled": 3}[route]
            clean_images = {}
            for panel, original in zip(page.in_order(), requested["panels"], strict=True):
                assert panel.border.model_dump(mode="json") == original["border"]
                assert panel.bleed_edges == original["bleed_edges"]
                artifact = store.get(Artifact, panel.image_id)
                pixels = np.asarray(Image.open(settings.data_dir / artifact.path).convert("RGB"))
                assert np.all(pixels == COLORS[route]), "Residual border, divider tick or neighboring strip survived in a panel"
                clean = io.BytesIO()
                Image.new("RGB", (pixels.shape[1], pixels.shape[0]), COLORS[route]).save(clean, "PNG")
                clean_images[panel.image_id] = clean.getvalue()
            exported = Image.open(root / f"{route}.png").convert("RGB")
            canonical = Image.open(io.BytesIO(render.page_png((root / f"{route}.svg").read_text(encoding="utf-8")))).convert("RGB")
            assert exported.size == (1702, 2400)
            assert np.array_equal(np.asarray(exported), np.asarray(canonical)), "Preview and export differ"
            pixels = np.asarray(exported)
            intended = np.asarray(Image.open(io.BytesIO(render.page_png(render.page_svg(page, clean_images.get)))).convert("RGB"))
            assert np.array_equal(pixels, intended), "Export differs from clean artwork with the requested vector border and bleed styles"
            # Borderless contain-fit art can stop inside its clip; the intended render includes that whitespace.
            expected_y, expected_x = np.where(np.any(intended < 250, axis=2))
            expected_bounds = [int(expected_x.min()), int(expected_y.min()), int(expected_x.max()), int(expected_y.max())]
            ys, xs = np.where(np.any(pixels < 250, axis=2))
            assert len(xs) and np.all(np.abs(np.array([xs.min(), ys.min(), xs.max(), ys.max()]) - expected_bounds) <= 1)
            measurements.append({"route": route, "geometry": geometry, "ink_bounds": [int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())],
                                 "expected_ink_bounds": expected_bounds, "ink_tolerance_px": 1, "calls": route_calls,
                                 "styles": [{"border": p.border.enabled, "bleed_edges": p.bleed_edges} for p in page.in_order()]})
    finally:
        store.close()
    assert len(measurements) == 3 and hybrid.FRAME_REDRAWS == 4
    (root / "measurements.json").write_text(json.dumps(measurements, indent=2), encoding="utf-8")
    return {"requested-boundaries": "All three routes preserved requested frame coordinates, borders and reading order at 1702 by 2400 pixels",
            "clean-crops": "Panel pixels contain only the fixture scene; no source outline, internal divider or neighboring strip remains",
            "preview-export": "Each editor PNG matched its preview and clean artwork with the requested vector border and bleed styles pixel for pixel",
            "rendering-routes": "Normal composition, one frame redraw and assembled fallback used the existing retry counts; FRAME_REDRAWS remained four",
            "edge-intent": "Ambiguous compositions paused before cuts; editor markings persisted and reused saved generation without extra engine calls"}
