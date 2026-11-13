"""Real child processes distinguish declared tooling from inherited startup inputs."""

import importlib.util
import json
import os
import subprocess
from contextlib import closing
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("dialogue_runtime", Path(__file__).parents[2] / "tools/verify_dialogue_local.py")
local = importlib.util.module_from_spec(spec)
spec.loader.exec_module(local)


@pytest.fixture
def runtime_root(tmp_path, monkeypatch):
    root = tmp_path / "results"
    root.mkdir()
    for name, value in {"HEAD": "0" * 40, "ENVIRONMENT": "isolated-test", "SCOPE": "synthetic-dialogue",
                        "BROWSER": "playwright-chromium", "ARTIFACTS": str(tmp_path)}.items():
        monkeypatch.setenv("WIKI_VERIFICATION_" + name, value)
    return root


@pytest.mark.parametrize("method", ["command", "start"])
@pytest.mark.parametrize("hook", ["require", "import"])
@pytest.mark.parametrize("behavior", ["marker", "exit"])
def test_runtime_launches_exclude_undeclared_startup_inputs(runtime_root, tmp_path, monkeypatch, method, hook, behavior):
    """Both launch paths run their entry, never a caller's preload, and drop unrelated variables."""
    outside = tmp_path / "outside folder"
    outside.mkdir()
    marker = outside / "startup.rc"
    helper = outside / "startup.cjs"
    helper.write_text('require("node:fs").appendFileSync(' + json.dumps(str(marker)) + ', "startup\\n");\n'
                      + ('console.error("Fixture startup exit"); process.exit(73);\n' if behavior == "exit" else ""), encoding="utf-8")
    option = "--require " + json.dumps(str(helper)) if hook == "require" else "--import " + helper.as_uri()
    monkeypatch.setenv("NODE_OPTIONS", option)
    monkeypatch.setenv("NODE_PATH", str(outside))
    monkeypatch.setenv("PYTHONPATH", str(outside))
    monkeypatch.setenv("UNRELATED_FIXTURE_VALUE", "fixture-override")
    control = subprocess.run([str(local.NODE), "-e", 'console.log("control-entry")'], env=dict(os.environ),
                             check=False, capture_output=True, text=True, encoding="utf-8", timeout=15)
    assert control.returncode == (73 if behavior == "exit" else 0)
    assert marker.read_text(encoding="utf-8") == "startup\n"
    assert ("control-entry" in control.stdout) == (behavior == "marker")
    marker.unlink()
    entry = tmp_path / "reviewed.cjs"
    entry.write_text('console.log(JSON.stringify({entry:"reviewed", inputs:Object.fromEntries('
                     '["NODE_OPTIONS","NODE_PATH","PYTHONPATH","UNRELATED_FIXTURE_VALUE"].map('
                     'key=>[key,process.env[key]??null])),data:process.env.STUDIO_DATA_DIR,'
                     'head:process.env.WIKI_VERIFICATION_HEAD,systemRoot:process.env.SystemRoot??process.env.SYSTEMROOT}));\n', encoding="utf-8")
    with closing(local.Runtime(runtime_root)) as runtime:
        if method == "command":
            output = runtime.command([str(local.NODE), str(entry)], cwd=tmp_path).stdout
        else:
            child = runtime.start([str(local.NODE), str(entry)], "started.txt", cwd=tmp_path)
            assert child.wait(timeout=15) == 0
    if method == "start":
        output = (runtime_root / "started.txt").read_text(encoding="utf-8")
    observed = json.loads(output)
    assert observed["entry"] == "reviewed"
    assert all(value is None for value in observed["inputs"].values())
    assert observed["data"] == str(runtime_root / "data") and observed["head"] == "0" * 40
    if os.name == "nt":
        assert observed["systemRoot"] == os.environ["SystemRoot"]
    assert not marker.exists()
    assert all(log.closed for log in runtime.logs)
    assert all(child.poll() is not None for child in runtime.processes)


@pytest.mark.parametrize("name", ["NODE_OPTIONS", "NODE_PATH", "NODE_EXTRA_CA_CERTS", "PYTHONPATH", "PYTHONHOME",
                                  "LD_PRELOAD", "DYLD_INSERT_LIBRARIES", "VITE_API_URL", "HTTP_PROXY", "HTTPS_PROXY",
                                  "PLAYWRIGHT_BROWSERS_PATH", "GIT_CONFIG_COUNT", "GIT_EXTERNAL_DIFF",
                                  "NPM_CONFIG_USERCONFIG", "BASH_ENV", "ENV", "SSL_CERT_FILE", "UNRELATED_FIXTURE_VALUE",
                                  "WIKI_VERIFICATION_EXTRA"])
def test_runtime_environment_excludes_every_undeclared_variable(runtime_root, monkeypatch, name):
    monkeypatch.setenv(name, "fixture-override")
    with closing(local.Runtime(runtime_root)) as runtime:
        assert name not in {key.upper() for key in runtime.env}


def test_tool_paths_and_fixture_settings_do_not_follow_parent_overrides(runtime_root, tmp_path, monkeypatch):
    outside = tmp_path / "outside folder"
    for name in ("PATH", "STUDIO_DATA_DIR", "STUDIO_ENV_FILE", "STUDIO_GEMINI_MODEL", "DIALOGUE_VERIFICATION_RESULTS"):
        monkeypatch.setenv(name, str(outside))
    monkeypatch.setenv("STUDIO_COMPILE", "1")
    with closing(local.Runtime(runtime_root)) as runtime:
        paths = runtime.env["PATH"].split(os.pathsep)
        assert str(outside) not in paths
        assert str(local.NODE.parent) in paths and str(local.GIT.parent) in paths
        assert local.NODE.is_absolute() and local.NODE.is_file()
        assert local.GIT.is_absolute() and local.GIT.is_file()
        assert runtime.env["STUDIO_DATA_DIR"] == str(runtime_root / "data")
        assert runtime.env["STUDIO_ENV_FILE"] == str(runtime_root / "provider.env")
        assert runtime.env["STUDIO_GEMINI_MODEL"] == local.MODEL and runtime.env["STUDIO_COMPILE"] == "0"
        assert runtime.env["DIALOGUE_VERIFICATION_RESULTS"] == str(runtime_root)
        assert runtime.env["GIT_CONFIG_GLOBAL"] == os.devnull and runtime.env["GIT_CONFIG_NOSYSTEM"] == "1"


def test_failed_commands_preserve_diagnostics_and_emit_no_receipt(runtime_root, tmp_path, capsys):
    entry = tmp_path / "reviewed.cjs"
    entry.write_text('console.error("Fixture entry failure"); process.exit(73);\n', encoding="utf-8")
    with closing(local.Runtime(runtime_root)) as runtime, pytest.raises(RuntimeError, match="Command failed"):
        runtime.command([str(local.NODE), str(entry)], cwd=tmp_path)
    assert "Fixture entry failure" in (runtime_root / "command-1.txt").read_text(encoding="utf-8")
    assert not (runtime_root / "receipt.json").exists()
    assert "```local-evidence" not in capsys.readouterr().out


def test_runtime_closes_log_when_start_cannot_create_a_child(runtime_root, tmp_path):
    with closing(local.Runtime(runtime_root)) as runtime, pytest.raises(FileNotFoundError):
        runtime.start([str(tmp_path / "outside/target.exe")], "failed-start.txt", cwd=tmp_path)
    assert runtime.logs and all(log.closed for log in runtime.logs)
    assert runtime.processes == [] and not (runtime_root / "receipt.json").exists()


def test_runtime_closes_an_owned_running_child_and_its_log(runtime_root, tmp_path):
    entry = tmp_path / "reviewed.cjs"
    entry.write_text("setInterval(() => {}, 1000);\n", encoding="utf-8")
    with closing(local.Runtime(runtime_root)) as runtime:
        child = runtime.start([str(local.NODE), str(entry)], "running.txt", cwd=tmp_path)
        assert child.poll() is None
    assert child.poll() is not None and all(log.closed for log in runtime.logs)
    assert not (runtime_root / "receipt.json").exists()
