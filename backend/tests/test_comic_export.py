"""Phase 22: an episode exported as page PNGs, a layered package, PDF and CBZ; the downloads; and the
layered package imported into a new episode."""

import hashlib
import io
import json
import stat
import threading
import uuid
import zipfile

import pytest
from conftest import PATIENCE, wait_for, scenery_hybrid_pipelines
from fastapi.testclient import TestClient
from PIL import Image
from pypdf import PdfReader
from test_comic import (
    FakeDetail,
    FakeI2I,
    FakeT2I,
    accept,
    export_file,
    export_page,
    get,
    new_episode,
    render_panel,
    save,
    wait_export,
    with_prompt,
)
from test_comic_bubbles import (  # noqa: F401 - generated_app: a fixture
    balloon_run,
    generated_app,
    generated_episode,
    placed_ep,
    two_speakers,
)
from test_comic_colour import episode as colour_episode
from test_comic_colour import imported, run_colour, accepted_import
from test_comic_post import (  # noqa: F401 - detail, faces, i2i, uc, upscaler, weights: fixtures
    detail,
    faces,
    i2i,
    lit,
    saved_unify,
    run_upscale,
    uc,
    upscale_settings,
    upscaler,
    weights,
)

from studio import storage
from studio.api.app import create_app
from studio.comic import export, lettering, render
from studio.engine.registry import ModelRegistry
from studio.jobs.store import Episode
from studio.pipelines.base import registry
from studio.recipes.comic import ComicColour, ComicColourMatch, ComicRender, ComicUnify
from studio.settings import Settings

RED, BLUE = (220, 40, 40), (40, 60, 220)


@pytest.fixture
def client(settings, fake, comic_hybrid_models):
    with TestClient(create_app(settings, registry(*scenery_hybrid_pipelines(settings, FakeT2I()), fake), ModelRegistry({})),
                    base_url="http://127.0.0.1") as c:  # fmt: skip
        yield c


@pytest.fixture
def c(settings, fake):
    """Renders, colour matches and unifying passes (fakes)."""
    pipelines = registry(ComicRender(), FakeT2I(), FakeI2I(), FakeDetail(faces=1), ComicColour(), ComicColourMatch(), ComicUnify(), fake)
    with TestClient(create_app(settings, pipelines, ModelRegistry({})), base_url="http://127.0.0.1") as client:
        yield client


def two_pages(client):
    """Two pages, each one panel of imported art (page 1 red, page 2 blue) and a Korean line."""
    ep = new_episode(client, page_count=2)
    ep["pages"][0]["panels"][0]["lines"][0]["text"] = "첫 페이지"
    ep["pages"][1]["panels"][0]["lines"][0]["text"] = "둘째 페이지"
    ep = save(client, ep).json()
    for k, rgb in ((0, RED), (1, BLUE)):
        ep = imported(client, ep, ep["pages"][k]["panels"][0]["id"], rgb)
    return ep


def done(client, ep, fmt, page_ids=None, **more):
    body = {"expected_revision": ep["revision"], "request_id": str(uuid.uuid4()), "format": fmt, **more}
    if page_ids is not None:
        body["page_ids"] = page_ids
    r = client.post(f"/comics/{ep['id']}/exports", json=body)
    assert r.status_code == 202, r.text
    st = wait_export(client, ep["id"], r.json()["export_id"])
    assert st["status"] == "ready", st
    return st


def fetch(client, st, k=0):
    r = client.get(st["files"][k]["download_url"])
    assert r.status_code == 200, r.text
    return r


def centre(png: bytes, y=0.5) -> tuple:
    """The colour inside the page's one panel (the default frame), above its balloon."""
    with Image.open(io.BytesIO(png)) as im:
        return im.convert("RGB").getpixel((render.W // 2, round(render.H * y)))


def near(a, b, tol=40):
    return all(abs(x - y) <= tol for x, y in zip(a, b))


def layered(client, ep) -> bytes:
    return fetch(client, done(client, ep, "layered", override_attention=True)).content


def other_app(tmp_path, name="other"):
    return TestClient(create_app(Settings(data_dir=tmp_path / name), registry(), ModelRegistry({})), base_url="http://127.0.0.1")


@pytest.fixture(scope='module')
def perimeter_base_backend(tmp_path_factory):
    from test_comic_rollback import checkout
    return checkout(tmp_path_factory, '468fb953e0bfdb0f3114fbd4b2e19d76c3d6d2aa')


@pytest.mark.parametrize('intent', ['unclassified', 'raster', 'scene'])
@pytest.mark.parametrize('wardrobe', ['none', 'page', 'script', 'both'])
def test_layered_versions_match_the_document_shape_for_frozen_and_current_readers(client, tmp_path, perimeter_base_backend, intent, wardrobe):
    import os
    import subprocess
    import sys

    ep = two_pages(client)
    from studio.comic import service
    from studio.comic.models import PanelsScript, PanelScript, Scene
    lead = client.post('/characters', json={'name': 'Synthetic lead', 'tags': 'blue sweater'}).json()['id']
    for page in ep['pages']:
        page['panels'][0].update(edge_intent=intent, edge_source=17 if intent != 'unclassified' else None)
        page['panels'][0]['leads'] = [lead]
        if wardrobe in ('page', 'both'):
            page['panels'][0]['outfits'] = {f'lead:{lead}': 'red jacket'}
    ep = save(client, ep).json()
    if wardrobe in ('script', 'both'):
        row = client.app.state.store.get(Episode, ep['id']);script = service.script(row);scene = Scene()
        script.panels = PanelsScript(scenes=[scene], panels=[PanelScript(page_id=ep['pages'][0]['id'], scene_id=scene.id,
            order=0, shot='wide', angle='eye_level', cast_refs=[f'lead:{lead}'], outfits={f'lead:{lead}': 'green cardigan'})])
        service._write(client.app.state.store, row, row.revision, script_json=script.model_dump_json())
        ep = get(client, ep)
    before = done(client, ep, 'png', override_attention=True)
    original_pages = [fetch(client, before, k).content for k in range(2)]
    data = layered(client, ep);package = tmp_path / 'episode.zip';package.write_bytes(data)
    version = 1 if wardrobe == 'none' else 2
    assert json.loads(zipfile.ZipFile(io.BytesIO(data)).read('manifest.json'))['schema_version'] == version
    code = '''
import sys
from pathlib import Path
from fastapi.testclient import TestClient
from studio.api.app import create_app
from studio.comic import export
from studio.engine.registry import ModelRegistry
from studio.pipelines.base import registry
from studio.settings import Settings
assert Path(export.__file__).resolve().is_relative_to(Path(sys.argv[1]))
settings=Settings(data_dir=Path(sys.argv[3]),env_path=Path(sys.argv[3])/'scratch.env')
with TestClient(create_app(settings,registry(),ModelRegistry({})),base_url='http://127.0.0.1') as c:
    r=c.post('/comics/import',files={'file':('episode.zip',Path(sys.argv[2]).read_bytes(),'application/zip')})
    if sys.argv[4]=='1':
        assert r.status_code==201,r.text
        assert len(c.get('/comics/'+r.json()['episode_id']).json()['pages'])==2
    else:
        assert r.status_code==422 and 'unsupported layered package version' in r.text,r.text
        assert c.get('/comics').json()==[]
'''
    result = subprocess.run([sys.executable, '-c', code, str(perimeter_base_backend), str(package), str(tmp_path / 'base-data'), str(version)],
                            env={**os.environ, 'PYTHONPATH': str(perimeter_base_backend)}, capture_output=True, text=True, encoding='utf-8', timeout=120)
    assert result.returncode == 0, result.stderr
    with other_app(tmp_path) as other:
        r = import_zip(other, data);assert r.status_code == 201, r.text
        imported = other.get(f"/comics/{r.json()['episode_id']}").json()
        assert [(p['edge_intent'], p['edge_source']) for page in imported['pages'] for p in page['panels']] == [('unclassified', None)] * 2
        output = done(other, imported, 'png', override_attention=True)
        assert [fetch(other, output, k).content for k in range(2)] == original_pages
        assert all(p['image_id'] is not None for page in imported['pages'] for p in page['panels'])
        assert [p['outfits'] for page in imported['pages'] for p in page['panels']] == [p['outfits'] for page in ep['pages'] for p in page['panels']]
        assert imported['script']['panels'] == ep['script']['panels']
    if wardrobe != 'none':
        episode_doc=json.loads(zipfile.ZipFile(io.BytesIO(data)).read('episode.json'))
        for manifest_version,document_version in ((1,1),(1,2),(2,1)):
            malformed=repack(data,manifest={'schema_version':manifest_version},change={
                'episode.json':json.dumps({**episode_doc,'schema_version':document_version}).encode()})
            with other_app(tmp_path,name=f'refused-{manifest_version}-{document_version}') as other:
                denied=import_zip(other,malformed)
                assert denied.status_code==422,denied.text
                assert other.get('/comics').json()==[]


def import_zip(client, data: bytes):
    return client.post("/comics/import", files={"file": ("episode-layered.zip", data, "application/zip")})


def test_layered_round_trip_preserves_scoped_outfits_and_sheet_defaults(client, tmp_path):
    lead = client.post('/characters', json={'name': 'Synthetic boy', 'tags': 'short hair, blue sweater'}).json()['id']
    ep = two_pages(client)
    for page in ep['pages']:
        page['panels'][0]['leads'] = [lead]
    ep['pages'][0]['panels'][0]['outfits'] = {f'lead:{lead}': 'red jacket, black pants'}
    ep = save(client, ep).json()
    state = done(client, ep, 'layered', override_attention=True)
    assert state['manifest']['schema_version']==2
    package = fetch(client, state).content
    archive = zipfile.ZipFile(io.BytesIO(package))
    assert json.loads(archive.read('pages/0001.json'))['panels'][0]['outfits'] == {f'lead:{lead}': 'red jacket, black pants'}
    assert 'outfits' not in json.loads(archive.read('pages/0002.json'))['panels'][0]
    with other_app(tmp_path) as other:
        imported = import_zip(other, package)
        assert imported.status_code == 201, imported.text
        restored = other.get(f"/comics/{imported.json()['episode_id']}").json()
        assert [p['panels'][0]['outfits'] for p in restored['pages']] == [{f'lead:{lead}': 'red jacket, black pants'}, {}]
        from studio.comic import service
        sheet = service.script(other.app.state.store.get(Episode, restored['id'])).sheets.characters[lead]
        assert sheet.tags == 'short hair, blue sweater'
    store=client.app.state.store;row=store.get(Episode,ep['id']);st=service.state(row)
    st['exports'][state['id']].pop('schema_version')
    service.put_state(store,row.id,st)
    replacement=done(client,ep,'layered',override_attention=True)
    assert replacement['id']!=state['id'] and replacement['manifest']['schema_version']==2
    assert fetch(client,state).content==package


def test_every_format_holds_the_pages_in_order_with_rtl_metadata_and_hashes(client, settings):
    ep = two_pages(client)
    pages = [p["id"] for p in ep["pages"]]
    # PNG: one file per page, in sequence, each its own download, at the canonical size.
    png = done(client, ep, "png", pages[::-1])  # named in any order, exported in the reading sequence
    assert png["page_ids"] == pages and [f["page_id"] for f in png["files"]] == pages and png["download_url"] is None
    shots = [fetch(client, png, k) for k in range(2)]
    assert [Image.open(io.BytesIO(r.content)).size for r in shots] == [(1702, 2400)] * 2
    assert near(centre(shots[0].content, 0.6), RED) and near(centre(shots[1].content, 0.6), BLUE)
    assert [r.headers["content-disposition"].endswith(f"Scratch%20episode-p{k}.png") for k, r in enumerate(shots, 1)] == [True, True]
    for f, r in zip(png["files"], shots):
        assert f["sha256"] == hashlib.sha256(r.content).hexdigest() and f["bytes"] == len(r.content)
    assert png["manifest"]["episode_revision"] == ep["revision"] and len(png["manifest"]["files"]) == 2
    # PDF: the pages in sequence at 300 DPI, right to left, titled and labelled 1..N.
    pdf = done(client, ep, "pdf")
    r = fetch(client, pdf)
    assert r.headers["content-type"] == "application/pdf" and r.content.startswith(b"%PDF")
    reader = PdfReader(io.BytesIO(r.content))
    assert reader.viewer_preferences.direction == "/R2L" and reader.metadata.title == "Scratch episode"
    assert reader.page_labels == ["1", "2"] and len(reader.pages) == 2
    assert [(float(p.mediabox.width), float(p.mediabox.height)) for p in reader.pages] == [pytest.approx((1702 / 300 * 72, 2400 / 300 * 72))] * 2
    drawn = [p.images[0].image for p in reader.pages]
    assert [im.size for im in drawn] == [(1702, 2400)] * 2
    assert near(drawn[0].convert("RGB").getpixel((851, 1440)), RED) and near(drawn[1].convert("RGB").getpixel((851, 1440)), BLUE)
    # CBZ: zero-padded pages 1..N (the very PNGs the PNG export gives) and ComicInfo for right to left.
    cbz = zipfile.ZipFile(io.BytesIO(fetch(client, done(client, ep, "cbz")).content))
    assert cbz.namelist() == ["0001.png", "0002.png", "ComicInfo.xml"]
    assert [cbz.read(n) for n in ("0001.png", "0002.png")] == [s.content for s in shots]
    info = cbz.read("ComicInfo.xml").decode()
    assert "<Manga>YesAndRightToLeft</Manga>" in info and "<PageCount>2</PageCount>" in info and "<Title>Scratch episode</Title>" in info
    # Layered: every file hashed in the manifest, images once by content, the fonts the pages use with
    # their licences, SVGs that reference only packaged files, and no local path anywhere.
    zf = zipfile.ZipFile(io.BytesIO(layered(client, ep)))
    manifest = json.loads(zf.read("manifest.json"))
    assert manifest["schema_version"] == export.LEGACY_EXPORT_SCHEMA and manifest["format"] == "layered"
    assert sorted(f["path"] for f in manifest["files"]) == sorted(n for n in zf.namelist() if n != "manifest.json")
    for f in manifest["files"]:
        assert hashlib.sha256(zf.read(f["path"])).hexdigest() == f["sha256"]
    noto = lettering.manifest()["noto-sans-kr"]
    assert hashlib.sha256(zf.read(f"fonts/{noto['file']}")).hexdigest() == noto["sha256"]
    assert f"fonts/{noto['licence_file']}" in zf.namelist()
    doc = json.loads(zf.read("episode.json"))
    assert doc["pages"] == ["pages/0001.json", "pages/0002.json"]
    assert {int(i) for i in doc["assets"]} == {p["panels"][0]["image_id"] for p in ep["pages"]}
    assert json.loads(zf.read("pages/0001.json"))["id"] == pages[0]
    svg = zf.read("pages/0001.svg").decode()
    assert 'href="../assets/' in svg and f"url(../fonts/{noto['file']})" in svg and "data:" not in svg
    local = [str(settings.data_dir).encode(), str(settings.data_dir.resolve()).encode(), str(settings.data_dir.as_posix()).encode()]
    assert not any(path in zf.read(n) for n in zf.namelist() for path in local)


ALL = ("queued", "running", "done", "failed", "cancelled")


def test_no_export_goes_through_the_queue_or_its_mp4_path(client, monkeypatch):
    ep = two_pages(client)

    def no_video(*a, **k):
        raise AssertionError("an export reached the MP4 path")

    monkeypatch.setattr(storage, "finish_video", no_video)
    before = len(client.app.state.store.jobs(*ALL))
    for fmt in ("png", "pdf", "cbz", "layered"):
        done(client, ep, fmt)
    assert len(client.app.state.store.jobs(*ALL)) == before  # no job: an export is no queue output
    assert len(client.get(f"/comics/{ep['id']}/assets").json()) == 2  # and no artifact


def canonical(client, node):
    """A document with each artifact id replaced by its image's pixels' hash, and without the plan
    hashes made of those ids (import makes them anew): equal across stores."""

    def pixels(i):
        with Image.open(io.BytesIO(client.get(f"/artifacts/{i}/file").content)) as im:
            return hashlib.sha256(im.tobytes() + im.mode.encode() + str(im.size).encode()).hexdigest()

    def unhashed(n):
        if isinstance(n, dict):
            return {k: unhashed(v) for k, v in n.items() if k != "hash"}
        return [unhashed(v) for v in n] if isinstance(n, list) else n

    return unhashed(export._walk(node, pixels))


def test_a_layered_package_round_trips_into_an_empty_store_with_its_stage_results(c, tmp_path):
    ep, [s], [a, b] = colour_episode(c, unify=True)
    ep = lit(c, ep)
    ep = accepted_import(c, ep, b)
    _, ep = run_colour(c, get(c, ep), [s])
    ep = saved_unify(c, ep, [a, b])
    assert ep["colour_scenes"][s]["reference_by"] == "accepted" and all(ep["unify"][p]["current"] for p in (a, b))
    page = export_file(c, ep, export_page(c, ep, override=True))
    data = layered(c, ep)
    with other_app(tmp_path) as o:
        r = import_zip(o, data)
        assert r.status_code == 201, r.text
        out = r.json()
        assert any("colour reference" in w and "pinned" in w for w in out["warnings"])
        new = o.get(f"/comics/{out['episode_id']}").json()
        assert new["revision"] == out["revision"] and new["title"] == ep["title"]
        # The same documents (stable UUIDs) once artifact ids are read as the images they name.
        assert canonical(o, new["pages"]) == canonical(c, ep["pages"])
        assert [s_["id"] for s_ in new["scenes"]] == [s]
        # The results current at export are current here: nothing to run again, nothing resumes.
        assert all(new["unify"][p]["current"] for p in (a, b)) and new["colour"][a]["current"] and new["colour"][b]["current"]
        assert new["panels"] == {} and new["colour_scenes"][s]["reference_panel_id"] == b
        assert canonical(o, new["unify"][a]["result"]) == canonical(c, ep["unify"][a]["result"])
        # The candidates and pre-pass art came along as the episode's assets.
        assert len(o.get(f"/comics/{out['episode_id']}/assets").json()) == len(json.loads(zipfile.ZipFile(io.BytesIO(data)).read("episode.json"))["assets"])
        # It exports without a run, to the same page.
        again = export_page(o, new, override=False)
        assert again.status_code == 202, again.text
        assert export_file(o, new, again) == page
        # And it exports the package it came from, documents and all, under its own ids.
        back = zipfile.ZipFile(io.BytesIO(layered(o, new)))
        first = zipfile.ZipFile(io.BytesIO(data))
        assert canonical(o, json.loads(back.read("pages/0001.json"))) == canonical(c, json.loads(first.read("pages/0001.json")))
        def state(z, cl):  # sizes are keyed by artifact id: compared as {pixels: size}
            s = json.loads(z.read("episode.json"))["state"]
            sizes = {canonical(cl, {"image_id": int(k)})["image_id"]: v for k, v in s.pop("sizes").items()}
            return canonical(cl, {k: v for k, v in s.items() if k != "colour_refs"}), sizes

        assert state(back, o) == state(first, c)
        # The rollback layers (here b's raw render, behind its face detail) survive the import:
        # exported again with no run to read them from, the package still holds them.
        assert layers(back, o) == layers(first, c) and layers(first, c)[b]


def test_an_earlier_post_image_stays_in_the_package_as_a_rollback_layer(uc, tmp_path):  # noqa: F811
    ep = two_speakers(uc)
    pid = ep["pages"][0]["panels"][0]["id"]
    ep = upscale_settings(uc, ep, panels={pid: True})
    r, ep = run_upscale(uc, ep, [pid])
    assert r.status_code == 202, r.text
    up = ep["upscale"][pid]["output_id"]
    ep = upscale_settings(uc, ep, panels={pid: False})  # the source is shown again: the upscale is history
    _, ep = placed_ep(uc, ep)  # and no detection names it any more
    assert ep["upscale"][pid]["shown_id"] != up and ep["occupancy"][pid]["image_id"] != up
    data = layered(uc, ep)
    pixels = canonical(uc, {"image_id": up})["image_id"]
    assert pixels in layers(zipfile.ZipFile(io.BytesIO(data)), uc)[pid]
    with other_app(tmp_path) as o:  # imported, it is still there to roll back to, and exports again
        r = import_zip(o, data)
        assert r.status_code == 201, r.text
        new = o.get(f"/comics/{r.json()['episode_id']}").json()
        assert pixels in layers(zipfile.ZipFile(io.BytesIO(layered(o, new))), o)[pid]


def layers(z: zipfile.ZipFile, client) -> dict:
    """A package's rollback layers, each image as its pixels' hash (equal across stores)."""
    held = json.loads(z.read("episode.json"))["layers"]
    return {pid: sorted(canonical(client, {"image_id": i})["image_id"] for i in v) for pid, v in held.items()}


def test_an_imported_episode_takes_an_edit_and_exports_again(client, tmp_path):
    ep = two_pages(client)
    before = [fetch(client, done(client, ep, "png"), k).content for k in range(2)]
    with other_app(tmp_path) as o:
        out = import_zip(o, layered(client, ep)).json()
        new = o.get(f"/comics/{out['episode_id']}").json()
        new["pages"][0]["panels"][0]["lines"][0]["text"] = "고친 대사"
        new = save(o, new).json()
        after = [fetch(o, done(o, new, "png"), k).content for k in range(2)]
    assert after[1] == before[1] and after[0] != before[0]


def repack(data: bytes, change=None, add=(), relist=True, manifest=None) -> bytes:
    """The package with entries changed (name -> bytes, None drops it) and `add` ((ZipInfo or
    name, bytes)) appended; the manifest relisted to match unless `relist` is off."""
    change = change or {}
    src = zipfile.ZipFile(io.BytesIO(data))
    files = {n: change.get(n, src.read(n)) for n in src.namelist() if n != "manifest.json" and change.get(n, b"") is not None}
    man = json.loads(src.read("manifest.json"))
    if relist:
        man["files"] = [{"path": n, "sha256": hashlib.sha256(d).hexdigest(), "bytes": len(d)} for n, d in files.items()]
    man.update(manifest or {})
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for n, d in files.items():
            zf.writestr(n, d)
        for info, d in add:
            zf.writestr(info, d)
        zf.writestr("manifest.json", json.dumps(man))
    return buf.getvalue()


def test_import_refuses_unsafe_or_inconsistent_archives_before_storing_anything(client, tmp_path, monkeypatch):
    ep = two_pages(client)
    data = layered(client, ep)
    src = zipfile.ZipFile(io.BytesIO(data))
    asset = next(n for n in src.namelist() if n.startswith("assets/"))
    link = zipfile.ZipInfo("assets/link.png")
    link.external_attr = (stat.S_IFLNK | 0o777) << 16
    episode_json = json.loads(src.read("episode.json"))
    wide = json.loads(json.dumps(episode_json))
    first = next(iter(wide["assets"]))
    wide["assets"][first]["width"] += 1
    flipped = bytearray(src.read(asset))
    flipped[-20] ^= 0xFF
    page_svg = src.read("pages/0001.svg").decode()
    svg = page_svg.replace('href="../assets/', 'href="file:///C:/Windows/', 1).encode()
    css = lambda rule: page_svg.replace("<style>", f"<style>{rule}", 1).encode()
    page_id = json.loads(src.read("pages/0001.json"))["id"]
    panel_id = json.loads(src.read("pages/0001.json"))["panels"][0]["id"]
    staged = lambda **s: json.dumps({**episode_json, "state": {**episode_json["state"], **s}}).encode()
    cases = {
        "unsafe path": repack(data, add=[("../evil.txt", b"x")], relist=False),
        "unsafe path ": repack(data, add=[("C:/evil.txt", b"x")], relist=False),
        "unsafe path  ": repack(data, add=[("/evil.txt", b"x")], relist=False),
        "symbolic link": repack(data, add=[(link, b"target")], relist=False),
        "twice": repack(data, add=[(asset.upper(), b"x")], relist=False),
        "does not list": repack(data, add=[("notes.txt", b"x")], relist=False),
        "does not match its hash": repack(data, change={asset: bytes(flipped)}, relist=False),
        "unsupported layered package version 99": repack(data, manifest={"schema_version": 99}),
        "not a layered package": repack(data, manifest={"format": "cbz"}),
        "outside resource": repack(data, change={"pages/0001.svg": svg}),
        "outside resource ": repack(data, change={"pages/0001.svg": css('@import "https://example.com/outside.css";')}),
        "outside resource  ": repack(data, change={"pages/0001.svg": css("@import 'https://example.com/outside.css';")}),
        "outside resource   ": repack(data, change={"pages/0001.svg": css('g{fill:image-set("https://example.com/a.png" 1x)}')}),
        "outside resource    ": repack(data, change={"pages/0001.svg": css(r"g{fill:\75rl(https://example.com/a.png)}")}),
        "outside resource     ": repack(data, change={"pages/0001.svg": page_svg.replace(
            "<svg", '<?xml-stylesheet type="text/css" href="https://example.com/a.css"?><svg', 1).encode()}),
        "stage state": repack(data, change={"episode.json": staged(bubbles={page_id: {}})}),
        "stage state ": repack(data, change={"episode.json": staged(unify={panel_id: {}})}),
        "stage state  ": repack(data, change={"episode.json": staged(sizes={"not an id": [1, 1]})}),
        "the package says":repack(data, change={"episode.json": json.dumps(wide).encode()}),
        "not a ZIP": b"not a zip",
    }
    with other_app(tmp_path) as o:
        for why, archive in cases.items():
            r = import_zip(o, archive)
            assert r.status_code == 422 and why.strip() in r.json()["detail"], (why, r.text)
        monkeypatch.setattr(export, "MAX_ENTRIES", 5)
        assert "entries" in import_zip(o, data).json()["detail"]
        monkeypatch.setattr(export, "MAX_ENTRIES", 4096)
        monkeypatch.setattr(export, "MAX_EXPANDED", 1000)  # a zip bomb's ratio: past the expanded bound
        assert "expands past" in import_zip(o, data).json()["detail"]
        monkeypatch.setattr(export, "MAX_ARCHIVE_BYTES", 100)
        assert import_zip(o, data).status_code == 413
        monkeypatch.setattr(export, "MAX_ARCHIVE_BYTES", 2 * 1024**3)
        monkeypatch.setattr(export, "MAX_EXPANDED", 8 * 1024**3)
        build = export.build

        def fails(*a, **k):  # a failure past the checks, once the images are stored
            raise RuntimeError("disk full")

        monkeypatch.setattr(export, "build", fails)
        with pytest.raises(RuntimeError):
            import_zip(o, data)
        monkeypatch.setattr(export, "build", build)
        assert o.get("/comics").json() == [] and o.app.state.store.jobs(*ALL) == []  # nothing stored
        assert not [p for p in (tmp_path / "other").rglob("*") if p.is_file() and p.suffix != ".db" and "models" not in p.parts]
        assert import_zip(o, data).status_code == 201
        said = page_svg.replace("</svg>", "<text>url(https://example.com/a.css) @import \\</text></svg>")  # a line, not a reference
        assert import_zip(o, repack(data, change={"pages/0001.svg": said.encode()})).status_code == 201


def test_a_request_repeats_reuses_and_goes_stale_by_revision(client):
    ep = two_pages(client)
    body = {"expected_revision": ep["revision"], "request_id": "same", "format": "cbz"}
    first = client.post(f"/comics/{ep['id']}/exports", json=body).json()
    assert client.post(f"/comics/{ep['id']}/exports", json=body).json()["export_id"] == first["export_id"]  # a repeat
    st = wait_export(client, ep["id"], first["export_id"])
    reused = client.post(f"/comics/{ep['id']}/exports", json={**body, "request_id": "again"}).json()
    assert reused == {"export_id": first["export_id"], "status": "ready", "revision": ep["revision"]}
    assert client.post(f"/comics/{ep['id']}/exports", json={**body, "request_id": "late", "expected_revision": 1}).status_code == 409
    assert client.post(f"/comics/{ep['id']}/exports", json={**body, "request_id": "part", "format": "layered",
                                                            "page_ids": [ep["pages"][0]["id"]]}).status_code == 422  # fmt: skip
    # Another revision is another export; the same pages give the same archive (reproducible).
    ep["pages"][0]["panels"][0]["crop"]["focal"] = [0.5, 0.4]
    ep = save(client, ep).json()
    ep["pages"][0]["panels"][0]["crop"]["focal"] = [0.5, 0.5]
    ep = save(client, ep).json()
    later = done(client, ep, "cbz")
    assert later["id"] != first["export_id"] and later["files"][0]["sha256"] == st["files"][0]["sha256"]


def test_changing_an_active_image_stales_every_format_holding_its_page(client):
    ep = two_pages(client)
    made = {fmt: done(client, ep, fmt)["id"] for fmt in ("png", "pdf", "cbz", "layered")}
    only_two = done(client, ep, "png", [ep["pages"][1]["id"]])["id"]
    assert not any(e["stale"] for e in get(client, ep)["exports"])
    ep = imported(client, ep, ep["pages"][0]["panels"][0]["id"], (30, 200, 30))  # page 1 shows another image
    stale = {e["id"]: e["stale"] for e in ep["exports"]}
    assert all(stale[i] for i in made.values()) and not stale[only_two]
    assert client.get(f"/comics/{ep['id']}/exports/{made['layered']}").json()["stale"]


def test_attention_needs_an_explicit_override_recorded_in_the_manifest(client):
    ep = with_prompt(client, new_episode(client, page_count=1))
    wait_for(client, render_panel(client, ep).json()["job_id"], "done")
    ep = get(client, ep)
    ep["pages"][0]["panels"][0]["prompt"] = "1girl, beach"
    ep = save(client, ep).json()  # the image was made for the earlier prompt
    pre = client.post(f"/comics/{ep['id']}/exports/preflight", json={"format": "pdf"}).json()
    assert pre["blocking"] == [] and pre["attention"] == [
        "Page 1, panel 1: its image was made for an earlier prompt or setting",
        "Page 1: its balloons were placed for an earlier version of the page"]
    assert pre["estimate_bytes"] is None
    r = export_page(client, ep, fmt="pdf", override=False)
    assert r.status_code == 422 and r.json()["detail"]["attention"] == pre["attention"]
    r = export_page(client, ep, fmt="pdf", override=True)
    st = client.get(f"/comics/{ep['id']}/exports/{r.json()['export_id']}").json()
    assert st["overrides"] == pre["attention"] == st["manifest"]["overrides"]
    # A blocking reason is never overridden.
    blank = new_episode(client, page_count=1)
    r = export_page(client, blank, fmt="cbz", override=True)
    assert r.status_code == 422 and "unfinished" in r.json()["detail"]
    assert client.post(f"/comics/{blank['id']}/exports/preflight", json={"format": "layered"}).json()["estimate_bytes"] > 0


def test_a_cancel_removes_only_its_temporary_folder(client, settings, monkeypatch):
    ep = two_pages(client)
    root = settings.data_dir / "comics" / ep["id"]
    root.mkdir(parents=True)
    (root / "keep.txt").write_text("not the export's")
    gate, started, page_png = threading.Event(), threading.Event(), render.page_png

    def held(svg):
        started.set()
        assert gate.wait(PATIENCE)
        return page_png(svg)

    monkeypatch.setattr(render, "page_png", held)
    r = client.post(f"/comics/{ep['id']}/exports", json={"expected_revision": ep["revision"], "request_id": "c", "format": "cbz"})
    export_id = r.json()["export_id"]
    assert started.wait(PATIENCE) and (root / f".{export_id}.tmp").is_dir()
    threading.Timer(0.2, gate.set).start()
    st = client.post(f"/comics/{ep['id']}/exports/{export_id}/cancel").json()
    assert st["status"] == "cancelled" and st["files"] == []
    assert not (root / f".{export_id}.tmp").exists() and not (root / export_id).exists() and (root / "keep.txt").is_file()
    assert client.get(f"/comics/{ep['id']}/exports/{export_id}/download").status_code == 409
    with pytest.raises(ValueError):
        export.confined(root, root / ".." / "x")
    job = export.Job(id="../../escape", episode_id=ep["id"], format="cbz", title="t", revision=1, root=root, pages=[], grey=[],
                     paths={}, meta={}, page_hashes={}, overrides=[])  # fmt: skip
    (settings.data_dir / "escape.tmp").mkdir()
    export.discard(job)  # its folder would not be below the root: left alone
    assert (settings.data_dir / "escape.tmp").is_dir()


def test_an_export_cut_off_by_a_restart_reads_failed_and_its_folder_goes(client, settings):
    ep = two_pages(client)
    store = client.app.state.store
    row = store.get(Episode, ep["id"])
    st = json.loads(row.stage_state_json)
    st.setdefault("exports", {})["lost"] = {"id": "lost", "status": "running", "format": "pdf", "page_ids": [], "page_hashes": {},
                                            "overrides": [], "files": [], "document_hash": None, "request_id": "r", "revision": 1,
                                            "bytes": None, "error": None, "created_at": "2026-10-27T00:00:00+00:00", "finished_at": None}  # fmt: skip
    store.update(Episode, row.id, stage_state_json=json.dumps(st))
    tmp = settings.data_dir / "comics" / ep["id"] / ".lost.tmp"
    tmp.mkdir(parents=True)
    export.recover(store, settings.data_dir)
    st = client.get(f"/comics/{ep['id']}/exports/lost").json()
    assert st["status"] == "failed" and "stopped" in st["error"] and not tmp.exists()


def test_balloon_art_and_placements_stay_current_through_a_round_trip(generated_app, tmp_path):  # noqa: F811
    c, _ = generated_app
    ep = balloon_run(c, generated_episode(c))
    _, ep = placed_ep(c, ep)
    page_id, bubble = ep["pages"][0]["id"], ep["pages"][0]["bubbles"][0]
    assert bubble["generated"]["detection"] == "accepted" and ep["bubbles"][page_id]["status"] == "current"
    page = export_file(c, ep, export_page(c, ep))
    with other_app(tmp_path) as o:
        r = import_zip(o, layered(c, ep))
        assert r.status_code == 201, r.text
        new = o.get(f"/comics/{r.json()['episode_id']}").json()
        g = new["pages"][0]["bubbles"][0]["generated"]
        assert g is not None and g["detection"] == "accepted" and canonical(o, g) == canonical(c, bubble["generated"])
        assert new["bubbles"][page_id]["status"] == "current"
        assert new["occupancy"][new["pages"][0]["panels"][0]["id"]]["detected"] is not None  # no detection to run again
        flags = lambda cl, e: cl.post(f"/comics/{e['id']}/exports/preflight", json={"format": "png"}).json()
        assert flags(o, new) == flags(c, ep)  # the same attention (a tail-less balloon), nothing blocking
        assert export_file(o, new, export_page(o, new)) == page
