"""tools/fetch_models.py's Civitai fetch on a canned download; no network."""

import importlib.util
import sys

from studio.engine.catalogue import Civitai
from studio.settings import REPO_ROOT

sys.path.insert(0, str(REPO_ROOT / "tools"))  # its `from fetch_mica import download`
spec = importlib.util.spec_from_file_location("fetch_models", REPO_ROOT / "tools" / "fetch_models.py")
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)

PIN = Civitai(url="https://civitai.invalid/1", file="expert.safetensors", sha256="0" * 64, dir="diffusion_models")


def test_freefield_install_uses_catalogue_names_without_console_roundtrip(tmp_path, monkeypatch):
    import hashlib
    from dataclasses import replace
    from types import SimpleNamespace

    entry = replace(tool.ENTRIES['freefield-birefnet'], sha256=hashlib.sha256(b'weights').hexdigest())
    name = 'freefield-镜头转换'
    shared = 'moss-vae'
    code_name = 'moge3-code'
    assert {name, shared, code_name, 'seedvr2-code'} <= set(tool.FREEFIELD_DOWNLOADS)
    monkeypatch.setattr(tool, 'FREEFIELD_DOWNLOADS', (name, shared, code_name))
    monkeypatch.setattr(tool, 'ENTRIES', {name: entry, shared: replace(entry, dir='shared'), 'other': replace(entry, dir='elsewhere')})
    models = tmp_path / 'models'
    monkeypatch.setattr(tool.settings_mod, 'load', lambda: SimpleNamespace(models_dir=models, data_dir=tmp_path))
    code = tool.CODE[code_name]
    vendor = tmp_path / 'vendor' / code.dir
    vendor.mkdir(parents=True)
    (vendor / '.commit').write_text(code.commit, encoding='utf-8')
    monkeypatch.setattr(sys, 'argv', ['fetch_models.py', 'freefield'])
    def download(repo, file, *, revision, local_dir, force_download):
        assert repo == entry.repo and revision == entry.revision and local_dir in (models / entry.dir, models / 'shared')
        target = local_dir / file
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b'weights')
        return target
    monkeypatch.setattr(tool, 'hf_hub_download', download)
    tool.main()
    for folder in (models / entry.dir, models / 'shared'):
        assert (folder / entry.files[0]).read_bytes() == b'weights'
    assert not (models / 'elsewhere').exists()


def test_cli_repairs_only_the_changed_bundle_member(tmp_path, monkeypatch):
    from dataclasses import replace
    import hashlib
    from types import SimpleNamespace
    from studio.engine import comic_dependencies as deps

    name = "z-image-configs"
    entry = tool.ENTRIES[name]
    bodies = {f: f.encode() for f in entry.files}
    entry = replace(entry, file_hashes={f: hashlib.sha256(body).hexdigest() for f, body in bodies.items()})
    monkeypatch.setitem(tool.ENTRIES, name, entry)
    models = tmp_path / "models"
    monkeypatch.setattr(tool.settings_mod, "load", lambda: SimpleNamespace(models_dir=models, data_dir=tmp_path))
    for f, body in bodies.items():
        dest = models / entry.dir / f
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(body)
    dest.write_bytes(b"different")
    changed = f
    calls = []
    def fetch(repo, filename, *, local_dir, **kwargs):
        calls.append(filename)
        p = local_dir / filename
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(bodies[filename])
        return p
    monkeypatch.setattr(deps, "hf_hub_download", fetch)
    monkeypatch.setattr(sys, "argv", ["fetch_models.py", name])
    tool.main()
    tool.main()
    assert calls == [changed] and dest.read_bytes() == bodies[changed]


def test_panorama_video_downloads_cover_the_pinned_workflow_loaders():
    import json
    from pathlib import Path
    from studio.engine.catalogue import CIVITAI, ENTRIES

    records = json.loads((REPO_ROOT / "docs/lab/inventory.json").read_bytes())
    graphs = {g["id"]: set(g["models"]) for g in records["panorama"]["workflows"]}
    for prefix, graph, shared in [
        ("h3-crossview-", "pika-h3-flex-moge3-crossview.json", {"moge3-vitg"}),
        ("ltx23-", "LTX-2.3_360vr_distilled_3stage.json", set()),
    ]:
        files = set()
        for name, entry in ENTRIES.items():
            if name.startswith(prefix) or name in shared:
                assert len(entry.revision) == 40 and len(entry.sha256) == 64
                files.update(Path(path).name for path in entry.files)
        for name, entry in CIVITAI.items():
            if name.startswith(prefix):
                assert len(entry.sha256) == 64
                files.add(entry.file)
        assert files == graphs[graph]


def test_a_present_file_still_goes_through_the_hash_checked_download(tmp_path, monkeypatch):
    """A file already there with the wrong bytes is not "present": the download checks its hash and
    replaces it."""
    (tmp_path / "diffusion_models").mkdir()
    (tmp_path / "diffusion_models" / "expert.safetensors").write_bytes(b"corrupt")
    calls = []
    monkeypatch.setattr(tool, "download", lambda req, dest, want: calls.append((req.full_url, dest, want)))
    tool.fetch_civitai("wan22-high", PIN, tmp_path)
    assert calls == [(PIN.url, tmp_path / "diffusion_models" / "expert.safetensors", PIN.sha256)]


def test_an_entry_with_sums_names_the_files_that_do_not_match(tmp_path):
    """SnapRef's repository pins its files by a SHA256SUMS: a changed file, or one it does not list, fails."""
    import hashlib

    from studio.engine.catalogue import ENTRIES

    e = ENTRIES["snapref-v1a"]
    for f in e.files:
        (tmp_path / f).write_bytes(f.encode())
    sha = {f: hashlib.sha256(f.encode()).hexdigest() for f in e.files}
    (tmp_path / e.sums).write_text(f"{sha['snapref_v1a.safetensors']} *./snapref_v1a.safetensors\n{'0' * 64} *./LICENSE.md\n")
    assert tool.check_sums(tmp_path, e) == ["LICENSE.md", "NOTICE.txt"]


def test_pinned_huggingface_recovery_replaces_invalid_bytes_and_checks_download(tmp_path, monkeypatch):
    import hashlib
    from dataclasses import replace
    from types import SimpleNamespace
    from studio.engine.catalogue import ENTRIES

    entry = replace(ENTRIES['qwen21-transformer'], sha256=hashlib.sha256(b'valid').hexdigest())
    monkeypatch.setattr(tool, 'ENTRIES', {'synthetic': entry})
    monkeypatch.setattr(tool.settings_mod, 'load', lambda: SimpleNamespace(models_dir=tmp_path))
    monkeypatch.setattr(sys, 'argv', ['fetch_models.py', 'synthetic'])
    target = tmp_path / entry.dir / entry.saved(entry.files[0])
    target.parent.mkdir(parents=True)
    target.write_bytes(b'corrupt')
    calls = []
    def download(repo, name, **kwargs):
        calls.append(kwargs)
        target.write_bytes(b'valid')
        return str(target)
    monkeypatch.setattr(tool, 'hf_hub_download', download)
    tool.main()
    assert calls[0]['force_download'] is True and calls[0]['revision'] == entry.revision
    tool.main()
    assert len(calls) == 1
