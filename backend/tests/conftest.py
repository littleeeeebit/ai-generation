import os
import threading
import time

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from pydantic import BaseModel
from studio.api.app import create_app
from studio.engine.registry import ModelRegistry
from studio.pipelines.base import Output, registry
from studio.settings import Settings

PATIENCE = float(os.environ.get("STUDIO_TEST_PATIENCE", "300"))  # seconds; see deadline()
DEV_ORIGIN = "http://localhost:5173"
WS = "ws://127.0.0.1/events"  # TestClient ignores base_url for WebSockets; the Host guard needs this


class FakeRequest(BaseModel):
    prompt: str
    steps: int = 2
    seed: int = 7


class FakePipeline:
    """Paints a tiny image. Clear `gate` to hold it at every step (for cancel-while-running)."""

    Request = FakeRequest

    def __init__(self, name: str = "fake"):
        self.name = name
        self.gate = threading.Event()
        self.gate.set()

    def run(self, req, ctx):
        for i in range(req.steps):
            self.gate.wait(10)
            ctx.progress((i + 1) / req.steps)
            ctx.check_cancel()
        return [
            Output(
                image=Image.new("RGB", (16, 16), (200, 10, 10)),
                seed=req.seed,
                params=req.model_dump(),
            )
        ]


@pytest.fixture(autouse=True)
def no_repo_env(tmp_path, monkeypatch):
    """settings.load() reads <REPO_ROOT>/.env; tests never read the real one (it holds keys)."""
    monkeypatch.setattr("studio.settings.REPO_ROOT", tmp_path / "repo")
    monkeypatch.delenv("STUDIO_ENV_FILE", raising=False)


@pytest.fixture
def fake():
    return FakePipeline()


@pytest.fixture
def settings(tmp_path):
    return Settings(data_dir=tmp_path / "data")


@pytest.fixture
def comic_moss_models(settings, monkeypatch):
    """Install synthetic catalogue files; production hashing and directory checks still run."""
    import hashlib
    from dataclasses import replace
    from studio.engine.catalogue import COMIC_MOSS, ENTRIES

    for name in COMIC_MOSS:
        e = ENTRIES[name]
        data = b"charref" if name == "moss-charref" else b"model"
        if e.sha256:
            monkeypatch.setitem(ENTRIES, name, replace(e, sha256=hashlib.sha256(data).hexdigest()))
        elif e.file_hashes:
            pins = {f: hashlib.sha256(data).hexdigest() for f in e.files}
            monkeypatch.setitem(ENTRIES, name, replace(e, file_hashes=pins))
        for f in e.files:
            p = settings.models_dir / e.dir / e.saved(f)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)


@pytest.fixture
def comic_hybrid_models(settings, comic_moss_models):
    """Synthetic files for the complete production comic dependency contract."""
    import hashlib
    from studio.engine.catalogue import ENTRIES
    from studio.engine.registry import ANIMA_FOLDER, ANIMA_INT8, BLOCK_MAP

    for name in ('sam2.1-hiera-large', 'pixai-tagger-v1.0', 'lllite-inpainting', 'face-yolo', 'snapref-v2a-pre2'):
        entry = ENTRIES[name]
        for file in entry.files:
            path = settings.models_dir / entry.dir / entry.saved(file)
            path.parent.mkdir(parents=True, exist_ok=True);path.write_bytes(b'model')
        if entry.sums:
            sums = '\n'.join(f'{hashlib.sha256(b"model").hexdigest()}  {entry.saved(f)}' for f in entry.files if f != entry.sums)
            (settings.models_dir / entry.dir / entry.sums).write_text(sums, encoding='utf-8')
    anima = settings.models_dir / ANIMA_FOLDER;anima.mkdir(parents=True)
    for f in ('modular_model_index.json', BLOCK_MAP, ANIMA_INT8):
        (anima / f).write_bytes(b'model')
    for d in ('transformer', 'text_conditioner', 'text_encoder', 'vae', 'tokenizer', 't5_tokenizer', 'scheduler'):
        (anima / d).mkdir();(anima / d / 'config.json').write_bytes(b'{}')
    settings.rtmw_dir.mkdir(parents=True)
    for f in ('yolox_m_humanart.onnx', 'rtmw-dw-x-l_384x288.onnx'):
        (settings.rtmw_dir / f).write_bytes(b'model')


@pytest.fixture
def client(settings, fake):
    app = create_app(settings, registry(fake), ModelRegistry({}))
    with TestClient(app, base_url="http://127.0.0.1") as c:
        yield c


def deadline() -> float:
    """When a wait on background work gives up. Every such wait polls and returns the moment its
    condition holds, so the ceiling only decides how long a real hang takes to report; it must
    not be a test's normal duration, which a loaded machine stretches."""
    return time.monotonic() + PATIENCE


def scenery_hybrid_pipelines(settings, source):
    """Run the real page recipe with synthetic scenery, retaining the source's lifecycle gates."""
    import re
    from types import SimpleNamespace
    from PIL import ImageDraw
    from studio.pipelines.hybrid import HybridCrop, HybridMask, HybridComposite
    from studio.pipelines.inpaint_anima import InpaintAnima
    from studio.pipelines.sam_mask import SamMask
    from studio.pipelines.t2i_moss import T2IMossRequest
    from studio.recipes.comic import ComicPageCut, ComicPageScaffold
    from studio.recipes.hybrid import ComicHybrid

    class Composition:
        name = 't2i.moss'
        Request = T2IMossRequest

        def run(self, req, ctx):
            if not re.search(r'Exactly \w+ panels:', req.prompt):  # a frame redraw, not the page
                from studio.pipelines.t2i_moss import size
                for out in source.run(req, ctx):
                    out.image=out.image.resize(size(req.ratios[0],req.megapixels))
                    yield out
                return
            words = ['ONE', 'TWO', 'THREE', 'FOUR', 'FIVE', 'SIX', 'SEVEN', 'EIGHT']
            count = words.index(re.search(r'Exactly (\w+) panels:', req.prompt)[1]) + 1
            for out in source.run(req, ctx):
                image = Image.new('RGB', (1024, 1440), 'white');draw = ImageDraw.Draw(image)
                for i in range(count):
                    top,bottom=round(i*1440/count),round((i+1)*1440/count)-9
                    draw.rectangle((0,top,1023,bottom),fill=out.image.getpixel((0,0)))
                    # Lifecycle fixtures need tier separators; four-sided ambiguity has its own image tests.
                    draw.rectangle((0,top,1023,top+2),fill='black')
                    draw.rectangle((0,bottom-2,1023,bottom),fill='black')
                out.image = image
                yield out

    sam = SimpleNamespace(release=lambda: None)
    recipe = ComicHybrid(settings, SimpleNamespace(detect=lambda im: []), SimpleNamespace(persons=lambda im: []), sam, None)
    return [Composition(), recipe, HybridCrop(), HybridMask(), HybridComposite(), SamMask(sam),
            InpaintAnima(lllite_path=settings.lllite_inpaint_path), ComicPageCut(), ComicPageScaffold()]


def person_hybrid_pipelines(settings, source):
    """The real recipe over synthetic person detections, segmentation and bounded inpainting."""
    from types import SimpleNamespace
    import numpy as np
    from PIL import ImageDraw
    from studio.engine.tagger import Tag
    from studio.pipelines.inpaint_anima import InpaintAnimaRequest
    from studio.pipelines.sam_mask import SamMask
    from studio.recipes.hybrid import ComicHybrid

    class Bodies:
        def persons(self, im):
            return [((im.width*.45, im.height*.08, im.width*.8, im.height*.96), .95)]

        def raw(self, im, boxes):
            points=np.zeros((1,133,2));scores=np.zeros((1,133))
            for k,(x,y) in {0:(.63,.18),1:(.59,.16),2:(.67,.16),5:(.52,.35),6:(.73,.35),11:(.53,.7),12:(.72,.7)}.items():
                points[0,k]=[im.width*x,im.height*y];scores[0,k]=4
            return points,scores,np.array(boxes)

    class Sam:
        def release(self):pass

        def mask(self, im, points, key, whole=None):
            positive=[p for p in points if p.positive]
            xs=[p.x for p in positive];ys=[p.y for p in positive]
            mask=Image.new('L', im.size);draw=ImageDraw.Draw(mask)
            draw.rectangle((max(0,min(xs)-im.width*.12),max(0,min(ys)-im.height*.08),
                            min(im.width-1,max(xs)+im.width*.12),min(im.height-1,max(ys)+im.height*.08)),fill=255)
            return mask

    class Inpaint:
        name='inpaint.anima';Request=InpaintAnimaRequest

        def run(self, req, ctx):
            ctx.check_cancel()
            with Image.open(req._source.path) as im:out=im.convert('RGB')
            return [Output(image=out,seed=req.seed,params=req.model_dump(),parents=[req.source,req.mask])]

    sampler=Sam();bodies=Bodies()
    faces=SimpleNamespace(detect=lambda im:[((im.width*.56,im.height*.1,im.width*.72,im.height*.27),.95)])
    tagger=SimpleNamespace(available=True,tag=lambda im:[Tag('short_hair',0,.9)],vocabulary=lambda:frozenset({'short_hair'}))
    pipelines=scenery_hybrid_pipelines(settings,source)
    pipelines=[p for p in pipelines if p.name not in {'comic.hybrid','sam.mask','inpaint.anima'}]
    return [*pipelines,ComicHybrid(settings,faces,bodies,sampler,tagger),SamMask(sampler),Inpaint()]


def wait_for(client, job_id, *statuses):
    end = deadline()
    while True:
        job = client.get(f"/jobs/{job_id}").json()
        if job["status"] in statuses:
            return job
        if time.monotonic() > end:  # checked after the read: the last status seen is current
            raise AssertionError(f"test timeout after {PATIENCE:g} s: job {job_id} never reached {statuses}; last {job}")
        time.sleep(0.02)
