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


def test_a_present_file_still_goes_through_the_hash_checked_download(tmp_path, monkeypatch):
    """A file already there with the wrong bytes is not "present": the download checks its hash and
    replaces it."""
    (tmp_path / "diffusion_models").mkdir()
    (tmp_path / "diffusion_models" / "expert.safetensors").write_bytes(b"corrupt")
    calls = []
    monkeypatch.setattr(tool, "download", lambda req, dest, want: calls.append((req.full_url, dest, want)))
    tool.fetch_civitai("wan22-high", PIN, tmp_path)
    assert calls == [(PIN.url, tmp_path / "diffusion_models" / "expert.safetensors", PIN.sha256)]
