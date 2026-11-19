"""The registered dialogue fixture and its checkout/data isolation boundaries."""

import hashlib
import importlib.util
import io
import json
import os
import shlex
import subprocess
import sys
import zipfile
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest
from studio.comic import dialogue

spec = importlib.util.spec_from_file_location("dialogue_local", Path(__file__).parents[2] / "tools/verify_dialogue_local.py")
local = importlib.util.module_from_spec(spec)
spec.loader.exec_module(local)


RETAINED_INPUTS = ('backend/studio', 'backend/tests/fixtures', 'frontend', 'tools', 'assets',
                   'requirements.txt', 'verification.json')


@pytest.fixture(scope='module')
def clothing_packet():
    digest = local.git_output('show', 'HEAD:docs/verification/evidence/clothing/CURRENT').decode('ascii').strip()
    assert len(digest) == 64 and set(digest) <= set('0123456789abcdef'), 'Invalid clothing archive digest'
    relative = Path('results/clothing') / (digest + '.zip')
    if root := os.environ.get('WIKI_VERIFICATION_ARTIFACTS'):
        path = Path(root) / relative
    else:
        path = local.REPO / 'artifacts/review' / relative
        if not path.is_file():
            main = local.git_output('worktree', 'list', '--porcelain', '-z').split(b'\0', 1)[0]
            path = Path(main.removeprefix(b'worktree ').decode()) / 'artifacts/review' / relative
    data = path.read_bytes()
    assert hashlib.sha256(data).hexdigest() == digest, 'Clothing archive differs from the reviewed packet'
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        yield zipfile.Path(archive)


def assert_retained_runtime_inputs(manifest):
    assert set(manifest['runtime_inputs']) == set(RETAINED_INPUTS), 'Incomplete runtime input inventory'
    for path, oid in manifest['runtime_inputs'].items():
        for revision in (manifest['head'], 'HEAD'):
            try:
                actual = local.git_output('rev-parse', '--verify', f'{revision}:{path}').decode('ascii').strip()
            except subprocess.CalledProcessError as exc:
                raise AssertionError(f'Retained evidence runtime input missing: {path}') from exc
            assert actual == oid, f'Retained evidence runtime input differs: {path}'


@pytest.mark.parametrize('flow_id', ['comic-clothing-editor', 'comic-boundary-editor', 'comic-dialogue-editor'])
def test_committed_clothing_evidence_preserves_emitted_results_and_runtime_inputs(flow_id, clothing_packet):
    evidence = clothing_packet
    manifest = json.loads((evidence / 'manifest.json').read_text(encoding='utf-8'))
    packet = next(p for p in manifest['packets'] if p['flow'] == flow_id)
    receipt = json.loads((evidence / flow_id / 'receipt.json').read_text(encoding='utf-8'))
    registered = json.loads((local.REPO / 'verification.json').read_text(encoding='utf-8'))
    flow = next(f for f in registered['flows'] if f['id'] == flow_id)
    assert receipt['head'] == receipt['build_head'] == manifest['head']
    assert receipt['environment_id'] == 'windows-local-ai-generation-py312'
    assert receipt['browser_tool'] == 'playwright-chromium'
    assert {a['id'] for a in receipt['observations']} == {a['id'] for a in flow['assertions']}
    assert all(a['pass'] is True and a['actual'] for a in receipt['observations'])
    assert receipt['actions'] and receipt['requests']
    assert all(200 <= r['status'] < 400 for r in receipt['requests'])
    for name, digest in packet['files'].items():
        data = (evidence / flow_id / name).read_bytes()
        if Path(name).suffix not in ('.png', '.zip'):
            data = data.replace(b'\r\n', b'\n')
        assert hashlib.sha256(data).hexdigest() == digest
    for name, digest in manifest['offline_files'].items():
        assert hashlib.sha256((evidence / name).read_bytes().replace(b'\r\n', b'\n')).hexdigest() == digest
    assert_retained_runtime_inputs(manifest)


HEAD_CHECK_CASES = (
    *(f'test_committed_clothing_evidence_preserves_emitted_results_and_runtime_inputs[{flow}]'
      for flow in ('comic-clothing-editor', 'comic-boundary-editor', 'comic-dialogue-editor')),
    *(f'test_clothing_runtime_denies_provider_jobs_and_unowned_destinations[{d}]'
      for d in ('owned', 'outside-data', 'outside-provider')),
    *(f'test_preview_and_save_resolve_the_same_wardrobe_for_old_and_current_clients[{w}-{doc}]'
      for w in ('omitted', 'replaced', 'cleared') for doc in (False, True)),
)
HEAD_CHECK_FILES = {
    'test_committed_clothing_evidence_preserves_emitted_results_and_runtime_inputs': 'test_dialogue_local_verification.py',
    'test_clothing_runtime_denies_provider_jobs_and_unowned_destinations': 'test_dialogue_local_verification.py',
    'test_preview_and_save_resolve_the_same_wardrobe_for_old_and_current_clients': 'test_comic_hybrid_api.py',
}


def assert_head_check(check, manifest):
    """A recorded check at a later head lets the packet be reused only on the packet's own runtime inputs."""
    try:
        local.git_output('merge-base', '--is-ancestor', check['head'], 'HEAD')
    except subprocess.CalledProcessError as exc:
        raise AssertionError('head check did not run on a commit in HEAD history') from exc
    assert check['packet_head'] == manifest['head'], 'head check names another packet'
    assert check['runtime_inputs'] == manifest['runtime_inputs'], 'head check ran on other runtime inputs'
    for path, oid in check['runtime_inputs'].items():
        actual = local.git_output('rev-parse', '--verify', f"{check['head']}:{path}").decode('ascii').strip()
        assert actual == oid, f'head check misreports runtime input: {path}'
    assert check['uncommitted_runtime_inputs'] == 0, 'head check ran on an uncommitted tree'
    assert check.get('exit_code') == 0, 'head check process did not exit 0'
    outcomes = {case['id'].rsplit('::', 1)[-1]: case['outcome'] for case in check['cases']}
    assert set(HEAD_CHECK_CASES) <= set(outcomes), 'head check skipped a packet or offline case'
    assert all(outcome == 'passed' for outcome in outcomes.values()), 'head check recorded a failure'


def test_committed_head_checks_validate_the_packet_at_their_heads(clothing_packet):
    manifest = json.loads((clothing_packet / 'manifest.json').read_text(encoding='utf-8'))
    checks = [p for p in (clothing_packet / 'head-checks').iterdir() if p.suffix == '.json']
    assert checks, 'no recorded head check'
    for path in checks:
        check = json.loads(path.read_text(encoding='utf-8'))
        assert path.stem == check['head'][:7]
        assert_head_check(check, manifest)


def _head_check(manifest, **change):
    check = {'head': manifest['head'], 'packet_head': manifest['head'], 'uncommitted_runtime_inputs': 0,
             'runtime_inputs': dict(manifest['runtime_inputs']), 'exit_code': 0,
             'cases': [{'id': f'backend/tests/x.py::{name}', 'outcome': 'passed'} for name in HEAD_CHECK_CASES]}
    for key, edit in change.items():
        check[key] = edit(check[key])
        if check[key] is ...:  # the form removes the field
            del check[key]
    return check, manifest


@pytest.mark.parametrize('form, change', [
    ('commit outside history', {'head': lambda _: '0' * 40}),
    ('another packet', {'packet_head': lambda _: '1' * 40}),
    ('changed runtime input', {'runtime_inputs': lambda r: {**r, 'tools': '2' * 40}}),
    ('missing runtime input', {'runtime_inputs': lambda r: {k: v for k, v in r.items() if k != 'frontend'}}),
    ('extra runtime input', {'runtime_inputs': lambda r: {**r, 'outside/target.txt': '3' * 40}}),
    ('dirty tree', {'uncommitted_runtime_inputs': lambda _: 1}),
    ('skipped flow case', {'cases': lambda c: c[1:]}),
    ('skipped offline case', {'cases': lambda c: c[:-1]}),
    ('one variant of a parametrized case', {'cases': lambda c: [x for x in c if 'wardrobe' not in x['id']] +
                                            [next(x for x in c if 'wardrobe' in x['id'])]}),
    ('failed case', {'cases': lambda c: [{**c[0], 'outcome': 'failed'}, *c[1:]]}),
    ('no cases', {'cases': lambda _: []}),
    ('nonzero exit', {'exit_code': lambda _: 1}),
    ('negative exit', {'exit_code': lambda _: -1}),
    ('missing exit code', {'exit_code': lambda _: ...}),
])
def test_head_check_denies_reuse_without_matching_passing_run(form, change, retained_input_repo):
    with pytest.raises(AssertionError):
        assert_head_check(*_head_check(retained_input_repo[1], **change))


def test_head_check_accepts_a_passing_run_on_the_packet_inputs(retained_input_repo):
    assert_head_check(*_head_check(retained_input_repo[1]))


def test_head_check_cases_are_every_collected_variant():
    """The required ids must stay equal to what pytest collects, so a new parametrization is required too."""
    nodes = [f'backend/tests/{file}::{name}' for name, file in HEAD_CHECK_FILES.items()]
    out = subprocess.run([sys.executable, '-m', 'pytest', '--collect-only', '-q', '-p', 'no:cacheprovider', *nodes],
                         cwd=local.REPO, capture_output=True, text=True, check=True).stdout
    collected = {line.rsplit('::', 1)[-1] for line in out.splitlines() if '::' in line}
    assert collected == set(HEAD_CHECK_CASES)


def identity(monkeypatch):
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=local.REPO, text=True).strip()
    for name, value in {"HEAD": head, "ENVIRONMENT": "isolated-test", "SCOPE": "synthetic-dialogue",
                        "BROWSER": "playwright-chromium"}.items():
        monkeypatch.setenv("WIKI_VERIFICATION_" + name, value)
    return head


@pytest.mark.parametrize('destination', ['owned', 'outside-data', 'outside-provider'])
def test_clothing_runtime_denies_provider_jobs_and_unowned_destinations(monkeypatch,tmp_path,destination):
    from studio.engine import llm
    from studio.jobs.queue import JobQueue

    identity(monkeypatch)
    monkeypatch.setattr(local,'FLOW','comic-clothing-editor')
    monkeypatch.setattr(local,'assert_reviewed_tree',lambda head:None)
    monkeypatch.setattr(sys,'pycache_prefix',str(tmp_path/'pycache'))
    monkeypatch.setattr(sys,'path',list(sys.path));monkeypatch.setattr(sys,'argv',list(sys.argv))
    monkeypatch.setenv('STUDIO_DATA_DIR',str(tmp_path/('outside' if destination=='outside-data' else 'data')))
    monkeypatch.setenv('STUDIO_ENV_FILE',str(tmp_path/('startup.rc' if destination=='outside-provider' else 'provider.env')))
    for owner,name in ((llm.Expander,'_hosted'),(llm.Expander,'generate_structured'),(JobQueue,'submit')):
        monkeypatch.setattr(owner,name,getattr(owner,name))
    observed=[]
    def server(*args,**kwargs):
        for denied in (llm.Expander._hosted,llm.Expander.generate_structured,JobQueue.submit):
            with pytest.raises(AssertionError,match='permits no provider or generation jobs'):
                denied(None,'fixture',{})
            observed.append(True)
    monkeypatch.setattr(local.runpy,'run_module',server)
    if destination=='owned':
        local.serve(tmp_path)
        assert observed==[True]*3
    else:
        with pytest.raises(AssertionError):local.serve(tmp_path)
        assert not observed


def test_registered_fixture_exercises_safe_reductions_and_recipient_retention():
    rows = local.cases()
    sources = {str(i): row["source"] for i, row in enumerate(rows)}
    candidates = {str(i): row["candidate"] for i, row in enumerate(rows)}
    context = {str(i): {"speaker": "lead:1", "cast": ["lead:1", "lead:2"], "emotion": "normal"} for i in range(len(rows))}
    allowed = dialogue.surface_edits(sources, candidates, context)
    assert [row["candidate"] if str(i) in allowed else row["source"] for i, row in enumerate(rows)] == [r["final"] for r in rows]
    assert len(allowed) == 4 and "4" not in allowed
    manifest = json.loads((local.REPO / "verification.json").read_text(encoding="utf-8"))
    flow = next(f for f in manifest["flows"] if f["id"] == local.FLOW)
    assert flow["kind"] == "browser" and len(flow["assertions"]) == 6
    assert all((local.REPO / p).is_file() for p in manifest["contracts"])


def test_a_different_requested_commit_stops_before_creating_an_attempt(monkeypatch, tmp_path):
    identity(monkeypatch)
    monkeypatch.setenv("WIKI_VERIFICATION_HEAD", "0" * 40)
    artifact = tmp_path / "attempt"
    monkeypatch.setenv("WIKI_VERIFICATION_ARTIFACTS", str(artifact))
    with pytest.raises(AssertionError, match="Requested commit"):
        local.run_flow()
    assert not artifact.exists()


def test_a_different_browser_tool_cannot_be_claimed_by_the_receipt(monkeypatch, tmp_path):
    identity(monkeypatch)
    monkeypatch.setenv("WIKI_VERIFICATION_BROWSER", "unconfigured-browser")
    artifact = tmp_path / "attempt"
    monkeypatch.setenv("WIKI_VERIFICATION_ARTIFACTS", str(artifact))
    with pytest.raises(AssertionError, match="Registered browser tool"):
        local.run_flow()
    assert not artifact.exists()


@pytest.mark.parametrize("artifact", ["relative-attempt", str(local.REPO)], ids=["relative", "checkout"])
def test_artifacts_cannot_be_relative_or_inside_the_checkout(monkeypatch, artifact):
    identity(monkeypatch)
    monkeypatch.setenv("WIKI_VERIFICATION_ARTIFACTS", artifact)
    with pytest.raises(AssertionError, match="Artifacts must be"):
        local.run_flow()


@pytest.fixture
def reviewed_repo(tmp_path, monkeypatch):
    repo = tmp_path / "checkout"
    repo.mkdir()
    files = ["backend/runtime.py", "frontend/src/view.ts", "tools/fixture.py",
             "backend/tests/fixtures/case.json", "verification.json", "requirements.txt",
             "docs/verification/contract.md", ".wiki/graph.json"]
    for name in files:
        file = repo / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text("fixture\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                    "commit", "-qm", "Fixture"], cwd=repo, check=True)
    monkeypatch.setattr(local, "REPO", repo)
    head = identity(monkeypatch)
    return repo, head


INDEX_FLAGS = {"ordinary": (), "assume": ("--assume-unchanged",), "skip": ("--skip-worktree",),
               "both": ("--assume-unchanged", "--skip-worktree")}


@pytest.fixture
def retained_input_repo(reviewed_repo):
    repo, _ = reviewed_repo
    for path in RETAINED_INPUTS:
        target = repo / path if Path(path).suffix else repo / path / 'target.txt'
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text('fixture\n', encoding='utf-8')
    subprocess.run([str(local.GIT), 'add', '.'], cwd=repo, check=True)
    subprocess.run([str(local.GIT), '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
                    'commit', '-qm', 'Retained runtime fixture'], cwd=repo, check=True)
    head = local.git_output('rev-parse', 'HEAD').decode('ascii').strip()
    manifest = {'head': head, 'runtime_inputs': {
        path: local.git_output('rev-parse', f'{head}:{path}').decode('ascii').strip() for path in RETAINED_INPUTS}}
    return repo, manifest


@pytest.mark.parametrize('path', RETAINED_INPUTS)
@pytest.mark.parametrize('change', ['changed', 'missing'])
def test_retained_evidence_denies_a_later_head_with_changed_runtime_inputs(retained_input_repo, path, change):
    repo, manifest = retained_input_repo
    assert_retained_runtime_inputs(manifest)
    target = repo / path if Path(path).suffix else repo / path / 'target.txt'
    if change == 'missing':
        target.unlink()
    else:
        target.write_text('updated\n', encoding='utf-8')
    subprocess.run([str(local.GIT), 'add', '-A'], cwd=repo, check=True)
    subprocess.run([str(local.GIT), '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
                    'commit', '-qm', 'Changed runtime fixture'], cwd=repo, check=True)
    assert local.git_output('rev-parse', 'HEAD').decode('ascii').strip() != manifest['head']
    with pytest.raises(AssertionError, match='Retained evidence runtime input'):
        assert_retained_runtime_inputs(manifest)


def test_retained_evidence_accepts_a_later_documentation_only_head(retained_input_repo):
    repo, manifest = retained_input_repo
    for path in ('docs/verification/contract.md', '.wiki/graph.json'):
        (repo / path).write_text('updated\n', encoding='utf-8')
    subprocess.run([str(local.GIT), 'add', '.'], cwd=repo, check=True)
    subprocess.run([str(local.GIT), '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
                    'commit', '-qm', 'Documentation-only fixture'], cwd=repo, check=True)
    assert local.git_output('rev-parse', 'HEAD').decode('ascii').strip() != manifest['head']
    assert_retained_runtime_inputs(manifest)


def index_flags(repo, name, flags):
    for flag in INDEX_FLAGS[flags]:
        subprocess.run([str(local.GIT), "update-index", flag, "--", name], cwd=repo, check=True)
    return subprocess.check_output([str(local.GIT), "ls-files", "-v", "--", name], cwd=repo)


@pytest.mark.parametrize("flags", INDEX_FLAGS)
@pytest.mark.parametrize("change", ["equal-length", "missing"])
def test_index_flags_do_not_hide_runtime_content_changes(reviewed_repo, monkeypatch, tmp_path, capsys, flags, change):
    """Fresh content, not index shortcuts, controls every startup and receipt boundary."""
    repo, head = reviewed_repo
    file = repo / "backend/runtime.py"
    before = index_flags(repo, "backend/runtime.py", flags)
    if change == "missing":
        file.unlink()
    else:
        original = file.read_bytes()
        changed = original.replace(b"fixture", b"changed")
        assert len(changed) == len(original) and changed != original
        file.write_bytes(changed)
    artifact = tmp_path / "attempt"
    monkeypatch.setenv("WIKI_VERIFICATION_ARTIFACTS", str(artifact))
    monkeypatch.setattr(local.tempfile, "mkdtemp", lambda **kw: pytest.fail("No attempt resources may be prepared"))
    with pytest.raises(AssertionError, match="Runtime inputs differ"):
        local.assert_reviewed_tree(head)
    with pytest.raises(AssertionError, match="Runtime inputs differ"):
        local.run_flow()
    with pytest.raises(AssertionError, match="Runtime inputs differ"):
        local.serve(tmp_path)
    with pytest.raises(AssertionError, match="Runtime inputs differ"):
        local.emit_receipt(tmp_path, {"head": head})
    assert not artifact.exists() and not (tmp_path / "receipt.json").exists()
    assert "```local-evidence" not in capsys.readouterr().out
    assert subprocess.check_output([str(local.GIT), "ls-files", "-v", "--", "backend/runtime.py"], cwd=repo) == before


@pytest.mark.parametrize("flags", INDEX_FLAGS)
def test_a_late_hidden_edit_cannot_certify_an_initially_clean_run(reviewed_repo, tmp_path, capsys, flags):
    repo, head = reviewed_repo
    local.assert_reviewed_tree(head)
    index_flags(repo, "backend/runtime.py", flags)
    file = repo / "backend/runtime.py"
    file.write_bytes(file.read_bytes().replace(b"fixture", b"changed"))
    with pytest.raises(AssertionError, match="Runtime inputs differ"):
        local.emit_receipt(tmp_path, {"head": head})
    assert not (tmp_path / "receipt.json").exists()
    assert "```local-evidence" not in capsys.readouterr().out


@pytest.mark.parametrize("changed", [False, True], ids=["unchanged", "changed"])
def test_content_verdict_is_independent_of_index_flag_changes(reviewed_repo, changed):
    repo, head = reviewed_repo
    file = repo / "backend/runtime.py"
    if changed:
        file.write_bytes(file.read_bytes().replace(b"fixture", b"changed"))
    contents = file.read_bytes()
    for flags in INDEX_FLAGS:
        for clear in ("--no-assume-unchanged", "--no-skip-worktree"):
            subprocess.run([str(local.GIT), "update-index", clear, "--", "backend/runtime.py"], cwd=repo, check=True)
        before = index_flags(repo, "backend/runtime.py", flags)
        if changed:
            with pytest.raises(AssertionError, match="Runtime inputs differ"):
                local.assert_reviewed_tree(head)
        else:
            local.assert_reviewed_tree(head)
        assert file.read_bytes() == contents
        assert subprocess.check_output([str(local.GIT), "rev-parse", "HEAD"], cwd=repo, text=True).strip() == head
        assert subprocess.check_output([str(local.GIT), "ls-files", "-v", "--", "backend/runtime.py"], cwd=repo) == before


def commit_index(repo):
    subprocess.run([str(local.GIT), "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                    "commit", "-qm", "Content fixture"], cwd=repo, check=True)
    return subprocess.check_output([str(local.GIT), "rev-parse", "HEAD"], cwd=repo, text=True).strip()


def test_boundary_fixture_is_measured_before_it_can_be_imported(reviewed_repo, monkeypatch):
    repo, _ = reviewed_repo
    helper = repo / "tools/verify_comic_boundaries.py"
    helper.write_text("raise RuntimeError('The boundary helper was imported')\n", encoding="utf-8")
    subprocess.run([str(local.GIT), "add", helper.name], cwd=helper.parent, check=True)
    monkeypatch.setenv("WIKI_VERIFICATION_HEAD", commit_index(repo))
    file = repo / "backend/runtime.py"
    index_flags(repo, "backend/runtime.py", "skip")
    file.write_text("changed\n", encoding="utf-8")
    with pytest.raises(AssertionError, match="Runtime inputs differ"):
        local.boundary_helper()


def test_staged_change_is_refused_even_when_worktree_bytes_match_head(reviewed_repo, tmp_path, capsys):
    repo, head = reviewed_repo
    file = repo / "backend/runtime.py"
    original = file.read_bytes()
    file.write_bytes(original.replace(b"fixture", b"changed"))
    subprocess.run([str(local.GIT), "add", "backend/runtime.py"], cwd=repo, check=True)
    file.write_bytes(original)
    with pytest.raises(AssertionError, match="Runtime inputs differ"):
        local.emit_receipt(tmp_path, {"head": head})
    assert not (tmp_path / "receipt.json").exists() and "```local-evidence" not in capsys.readouterr().out


@pytest.mark.parametrize("name", ["backend/target notes.txt", "backend/café target.txt"])
def test_content_checks_support_spaces_unicode_and_same_stat_edits(reviewed_repo, name):
    repo, _ = reviewed_repo
    file = repo / name
    file.write_bytes(b"fixture\n")
    subprocess.run([str(local.GIT), "add", "."], cwd=repo, check=True)
    head = commit_index(repo)
    local.assert_reviewed_tree(head)
    before = file.stat()
    file.write_bytes(b"changed\n")
    os.utime(file, ns=(before.st_atime_ns, before.st_mtime_ns))
    with pytest.raises(AssertionError, match="Runtime inputs differ"):
        local.assert_reviewed_tree(head)


def test_supported_text_checkout_accepts_only_declared_crlf_conversion(reviewed_repo):
    repo, head = reviewed_repo
    file = repo / "backend/runtime.py"
    file.write_bytes(b"fixture\r\n")
    if os.name == "nt":
        local.assert_reviewed_tree(head)
    else:
        with pytest.raises(AssertionError, match="Runtime inputs differ"):
            local.assert_reviewed_tree(head)
    file.write_bytes(b"fixture \n")
    with pytest.raises(AssertionError, match="Runtime inputs differ"):
        local.assert_reviewed_tree(head)


@pytest.mark.parametrize("group", ["fonts", "layouts", "choice", "pose"])
@pytest.mark.parametrize("change", [b"pinned\r\n", b"Pinned\n"], ids=["newline", "same-length"])
def test_pinned_assets_are_compared_exactly_despite_index_flags(reviewed_repo, group, change):
    repo, _ = reviewed_repo
    name = f"assets/comic/{group}/target.txt"
    file = repo / name
    file.parent.mkdir(parents=True)
    file.write_bytes(b"pinned\n")
    (repo / ".gitattributes").write_text(f"assets/comic/{group}/* -text\n", encoding="utf-8")
    subprocess.run([str(local.GIT), "add", "."], cwd=repo, check=True)
    head = commit_index(repo)
    local.assert_reviewed_tree(head)
    index_flags(repo, name, "both")
    file.write_bytes(change)
    with pytest.raises(AssertionError, match="Runtime inputs differ"):
        local.assert_reviewed_tree(head)


@pytest.mark.parametrize("mode", ["120000", "160000"], ids=["link", "gitlink"])
def test_unsupported_committed_file_types_are_refused(reviewed_repo, mode):
    repo, head = reviewed_repo
    oid = head if mode == "160000" else subprocess.check_output(
        [str(local.GIT), "rev-parse", "HEAD:backend/runtime.py"], cwd=repo, text=True).strip()
    subprocess.run([str(local.GIT), "update-index", "--cacheinfo", f"{mode},{oid},backend/runtime.py"], cwd=repo, check=True)
    head = commit_index(repo)
    with pytest.raises(AssertionError, match="Runtime inputs differ.*unsupported"):
        local.assert_reviewed_tree(head)


def test_a_directory_cannot_replace_a_tracked_regular_file(reviewed_repo):
    repo, head = reviewed_repo
    file = repo / "backend/runtime.py"
    file.unlink()
    file.mkdir()
    with pytest.raises(AssertionError, match="Runtime inputs differ.*unsupported"):
        local.assert_reviewed_tree(head)


@pytest.mark.parametrize("kind", ["info", "configured", "committed", "nested"])
def test_unsupported_attribute_policies_are_refused_without_running_filters(reviewed_repo, tmp_path, kind):
    repo, head = reviewed_repo
    marker = tmp_path / "startup.rc"
    helper = tmp_path / "outside.py"
    helper.write_text("from pathlib import Path\nPath(" + repr(str(marker)) + ").write_text('ran')\n", encoding="utf-8")
    if kind in ("committed", "nested"):
        file = repo / (".gitattributes" if kind == "committed" else "backend/.gitattributes")
        file.write_text("*.py filter=fixture\n", encoding="utf-8")
        subprocess.run([str(local.GIT), "add", "."], cwd=repo, check=True)
        head = commit_index(repo)
    elif kind == "info":
        (repo / ".git/info/attributes").write_text("*.py filter=fixture\n", encoding="utf-8")
    else:
        attributes = tmp_path / "attributes.rc"
        attributes.write_text("*.py filter=fixture\n", encoding="utf-8")
        subprocess.run([str(local.GIT), "config", "core.attributesFile", str(attributes)], cwd=repo, check=True)
    if kind in ("info", "configured"):
        command = '"' + sys.executable.replace("\\", "/") + '" "' + helper.as_posix() + '"'
        subprocess.run([str(local.GIT), "config", "filter.fixture.clean", command], cwd=repo, check=True)
    with pytest.raises(AssertionError, match="Unsupported checkout conversion policy"):
        local.assert_reviewed_tree(head)
    assert not marker.exists()


def test_object_replacements_cannot_redefine_the_reviewed_tree(reviewed_repo):
    repo, head = reviewed_repo
    file = repo / "backend/runtime.py"
    file.write_bytes(file.read_bytes().replace(b"fixture", b"changed"))
    subprocess.run([str(local.GIT), "add", "."], cwd=repo, check=True)
    tree = subprocess.check_output([str(local.GIT), "write-tree"], cwd=repo, text=True).strip()
    replacement = subprocess.check_output([str(local.GIT), "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                                           "commit-tree", tree], cwd=repo, input=b"Fixture replacement\n").decode("ascii").strip()
    subprocess.run([str(local.GIT), "replace", head, replacement], cwd=repo, check=True)
    with pytest.raises(AssertionError, match="Runtime inputs differ"):
        local.assert_reviewed_tree(head)


def test_an_unreadable_source_directory_cannot_pass_inventory(reviewed_repo, monkeypatch):
    _, head = reviewed_repo

    def denied_walk(root, **kwargs):
        kwargs["onerror"](PermissionError("Fixture directory denial"))
        return iter(())

    monkeypatch.setattr(local.os, "walk", denied_walk)
    with pytest.raises(AssertionError, match="Untracked runtime inputs cannot be inventoried"):
        local.assert_reviewed_tree(head)


@pytest.mark.parametrize("name", ["backend/runtime.py", "frontend/src/view.ts", "tools/fixture.py",
                                  "backend/tests/fixtures/case.json", "verification.json", "requirements.txt",
                                  "docs/verification/contract.md"])
@pytest.mark.parametrize("change", ["working-tree", "staged", "deleted"])
def test_dirty_tracked_inputs_cannot_start_or_certify_a_run(reviewed_repo, monkeypatch, tmp_path, capsys, name, change):
    """Every tracked executable/contract input must match the requested commit at both boundaries."""
    repo, head = reviewed_repo
    file = repo / name
    if change == "deleted":
        file.unlink()
    else:
        file.write_text("changed fixture\n", encoding="utf-8")
        if change == "staged":
            subprocess.run(["git", "add", name], cwd=repo, check=True)
    artifact = tmp_path / "attempt"
    monkeypatch.setenv("WIKI_VERIFICATION_ARTIFACTS", str(artifact))
    monkeypatch.setattr(local.tempfile, "mkdtemp", lambda **kw: pytest.fail("No runtime resources may be prepared"))
    with pytest.raises(AssertionError, match="Runtime inputs differ"):
        local.run_flow()
    assert not artifact.exists()
    with pytest.raises(AssertionError, match="Runtime inputs differ"):
        local.emit_receipt(tmp_path, {"head": head})
    assert not (tmp_path / "receipt.json").exists()
    assert "```local-evidence" not in capsys.readouterr().out


@pytest.mark.parametrize("name", ["backend/dependency.py", "backend/dependency/__init__.py",
                                  "backend/dependency.pyc", "backend/dependency.pyd", "backend/studio/plugin.py",
                                  "tools/dependency.py", "frontend/src/dependency.ts",
                                  "frontend/vite.config.local.ts", "assets/comic/fonts/local.json"])
@pytest.mark.parametrize("ignored", [False, True], ids=["untracked", "ignored"])
def test_untracked_runtime_inputs_cannot_start_or_certify_a_run(reviewed_repo, monkeypatch, tmp_path, capsys, name, ignored):
    """Runtime source and data must belong to the commit, regardless of Git ignore rules."""
    repo, head = reviewed_repo
    file = repo / name
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text("unreviewed fixture\n", encoding="utf-8")
    if ignored:
        with (repo / ".git/info/exclude").open("a", encoding="utf-8") as excludes:
            excludes.write("\n/" + name + "\n")
    assert subprocess.run(["git", "check-ignore", "-q", name], cwd=repo, check=False).returncode == (0 if ignored else 1)
    assert subprocess.run(["git", "diff", "--quiet", head], cwd=repo, check=False).returncode == 0
    artifact = tmp_path / "attempt"
    monkeypatch.setenv("WIKI_VERIFICATION_ARTIFACTS", str(artifact))
    monkeypatch.setattr(local.tempfile, "mkdtemp", lambda **kw: pytest.fail("No runtime resources may be prepared"))
    with pytest.raises(AssertionError, match="Untracked runtime inputs"):
        local.assert_reviewed_tree(head)
    with pytest.raises(AssertionError, match="Untracked runtime inputs"):
        local.run_flow()
    with pytest.raises(AssertionError, match="Untracked runtime inputs"):
        local.serve(tmp_path)
    assert not artifact.exists()
    with pytest.raises(AssertionError, match="Untracked runtime inputs"):
        local.emit_receipt(tmp_path, {"head": head})
    assert not (tmp_path / "receipt.json").exists()
    assert "```local-evidence" not in capsys.readouterr().out


def test_generated_outputs_and_installed_dependencies_do_not_contaminate_source_inventory(reviewed_repo):
    repo, head = reviewed_repo
    for name in ["backend/__pycache__/runtime.cpython-312.pyc", "tools/__pycache__/fixture.cpython-312.pyc",
                 "backend/.ruff_cache/index", "backend/.pytest_cache/index", "backend/example.egg-info/PKG-INFO",
                 "frontend/node_modules/example/index.js", "frontend/dist/index.html",
                 "frontend/src-tauri/target/state", "frontend/src-tauri/gen/state"]:
        file = repo / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text("generated fixture\n", encoding="utf-8")
    local.assert_reviewed_tree(head)


@pytest.mark.parametrize("prefix", [None, "outside/cache"], ids=["default-cache", "foreign-cache"])
def test_backend_child_refuses_a_cache_outside_its_attempt(reviewed_repo, monkeypatch, tmp_path, prefix):
    monkeypatch.setattr(local.sys, "pycache_prefix", prefix)
    with pytest.raises(AssertionError, match="Backend bytecode cache must be isolated"):
        local.serve(tmp_path)


def test_runtime_uses_a_fresh_external_bytecode_cache(monkeypatch, tmp_path):
    importlib.import_module("studio.comic.script")
    identity(monkeypatch)
    monkeypatch.setenv("WIKI_VERIFICATION_ARTIFACTS", str(tmp_path / "attempt"))
    monkeypatch.setattr(local, "assert_reviewed_tree", lambda head: None)
    monkeypatch.setattr(local.sys, "path", list(local.sys.path))
    monkeypatch.setattr(local.sys, "pycache_prefix", None)
    monkeypatch.setattr(local.socket, "socket", lambda: nullcontext(SimpleNamespace(bind=lambda address: None)))
    commands = []

    def prepare_build(runtime, args, cwd):
        commands.append(args)
        cache = Path(local.sys.pycache_prefix)
        assert cache.parent.parent == tmp_path / "attempt"
        assert not cache.is_relative_to(local.REPO)
        assert "PYTHONPYCACHEPREFIX" not in runtime.env
        assert "PYTHONPATH" not in runtime.env
        if len(commands) == 2:
            (runtime.root / "dist").mkdir()
            (runtime.root / "dist/index.html").write_text("<head></head>", encoding="utf-8")

    def inspect_child(runtime, args, name):
        flow = next(f for f in json.loads((local.REPO / "verification.json").read_text(encoding="utf-8"))["flows"] if f["id"] == local.FLOW)
        bootstrap = shlex.split(flow["command"].split(" python ", 1)[1])
        assert bootstrap[:2] == ["-I", "-c"] and len(commands) == 2
        assert args == [sys.executable, "-I", "-X", f"pycache_prefix={runtime.root / 'pycache'}",
                        "-c", bootstrap[2], "--serve", str(runtime.root)]
        assert name == "backend.txt"
        raise RuntimeError("Committed child and cache boundary inspected")

    monkeypatch.setattr(local.Runtime, "command", prepare_build)
    monkeypatch.setattr(local.Runtime, "start", inspect_child)
    with pytest.raises(RuntimeError, match="Committed child and cache boundary inspected"):
        local.run_flow()


def test_clean_runtime_can_emit_evidence_with_unrelated_wiki_metadata(reviewed_repo, tmp_path, capsys):
    repo, head = reviewed_repo
    (repo / ".wiki/graph.json").write_text("local metadata\n", encoding="utf-8")
    (repo / ".wiki/local.md").write_text("untracked local metadata\n", encoding="utf-8")
    local.assert_reviewed_tree(head)
    local.emit_receipt(tmp_path, {"head": head})
    assert json.loads((tmp_path / "receipt.json").read_text(encoding="utf-8"))["head"] == head
    assert "```local-evidence" in capsys.readouterr().out


def test_reviewed_tree_uses_declared_newline_rules_without_global_configuration(reviewed_repo, tmp_path, monkeypatch):
    repo, head = reviewed_repo
    config = tmp_path / "startup.rc"
    config.write_text("[core]\n\tautocrlf = false\n", encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    file = repo / "backend/runtime.py"
    stamp = file.stat().st_mtime + 2
    os.utime(file, (stamp, stamp))
    local.assert_reviewed_tree(head)


def test_a_changed_head_cannot_certify_an_earlier_run(reviewed_repo, tmp_path, capsys):
    repo, head = reviewed_repo
    local.assert_reviewed_tree(head)
    (repo / "backend/runtime.py").write_text("new committed fixture\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                    "commit", "-qm", "Next fixture"], cwd=repo, check=True)
    with pytest.raises(AssertionError, match="Requested commit"):
        local.emit_receipt(tmp_path, {"head": head})
    assert not (tmp_path / "receipt.json").exists()
    assert "```local-evidence" not in capsys.readouterr().out


def test_backend_imports_from_another_checkout_cannot_start_a_run(reviewed_repo, monkeypatch, tmp_path):
    artifact = tmp_path / "attempt"
    monkeypatch.setenv("WIKI_VERIFICATION_ARTIFACTS", str(artifact))
    monkeypatch.setattr(local.sys, "path", list(local.sys.path))
    with pytest.raises(AssertionError, match="Backend imports must come from the reviewed checkout"):
        local.run_flow()
    assert not artifact.exists()


@pytest.mark.parametrize("module", ["subprocess", "argparse", "json", "pathlib", "httpx", "socket"])
@pytest.mark.parametrize("location", ["tools", "outside"], ids=["script-directory", "python-path"])
def test_registered_startup_denies_unreviewed_inputs_without_importing_shadow_modules(registered_repo, tmp_path, module, location):
    """A fresh registered process must measure the checkout without loading local checker replacements."""
    repo, head, args = registered_repo
    runner = repo / "tools/verify_dialogue_local.py"
    outside = tmp_path / "outside"
    outside.mkdir()
    shadow = (runner.parent if location == "tools" else outside) / (module + ".py")
    shadow.write_text("raise RuntimeError('Unreviewed startup module was imported')\n", encoding="utf-8")
    (repo / "backend/dependency.py").write_text("unreviewed fixture\n", encoding="utf-8")
    artifact = tmp_path / "attempt"
    env = {**os.environ, "WIKI_VERIFICATION_HEAD": head, "WIKI_VERIFICATION_ENVIRONMENT": "isolated-test",
           "WIKI_VERIFICATION_SCOPE": "synthetic-dialogue", "WIKI_VERIFICATION_BROWSER": "playwright-chromium",
           "WIKI_VERIFICATION_ARTIFACTS": str(artifact), "PYTHONPATH": str(outside)}
    result = subprocess.run([sys.executable, *args], cwd=repo, env=env, check=False,
                            capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert result.returncode != 0
    assert "Untracked runtime inputs" in result.stderr
    assert "Unreviewed startup module was imported" not in result.stderr
    assert "```local-evidence" not in result.stdout
    assert not artifact.exists()


@pytest.fixture(params=["comic-dialogue-editor", "comic-boundary-editor"])
def registered_repo(reviewed_repo, request, monkeypatch):
    monkeypatch.setattr(local, "FLOW", request.param)
    repo, _ = reviewed_repo
    (repo / "tools/verify_dialogue_local.py").write_bytes(Path(local.__file__).read_bytes())
    manifest = Path(local.__file__).parents[1] / "verification.json"
    (repo / "verification.json").write_bytes(manifest.read_bytes())
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                    "commit", "-qm", "Verification fixture"], cwd=repo, check=True)
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()
    flow = next(f for f in json.loads(manifest.read_text(encoding="utf-8"))["flows"] if f["id"] == local.FLOW)
    return repo, head, shlex.split(flow["command"].split(" python ", 1)[1])


@pytest.mark.parametrize("change,flags", [("prefix", ()), ("replacement", ()), ("syntax", ()), ("missing", ()),
                                         ("replacement", ("--assume-unchanged",)),
                                         ("replacement", ("--skip-worktree",)),
                                         ("replacement", ("--assume-unchanged", "--skip-worktree"))])
@pytest.mark.parametrize("child", [False, True], ids=["runner", "backend-child"])
def test_registered_entry_never_executes_changed_worktree_verifier(registered_repo, tmp_path, change, flags, child):
    """Entry bytes must come from the requested commit even when worktree or index metadata lies."""
    repo, head, args = registered_repo
    runner = repo / "tools/verify_dialogue_local.py"
    marker = tmp_path / "startup.rc"
    payload = f"from pathlib import Path\nPath({str(marker)!r}).write_text('fixture', encoding='utf-8')\nraise SystemExit(73)\n"
    for flag in flags:
        subprocess.run(["git", "update-index", flag, "tools/verify_dialogue_local.py"], cwd=repo, check=True)
    if change == "missing":
        runner.unlink()
    else:
        runner.write_text({"prefix": payload + runner.read_text(encoding="utf-8"), "replacement": payload,
                           "syntax": "def fixture(\n"}[change], encoding="utf-8")
    artifact = tmp_path / "attempt"
    env = {**os.environ, "WIKI_VERIFICATION_HEAD": head, "WIKI_VERIFICATION_ENVIRONMENT": "isolated-test",
           "WIKI_VERIFICATION_SCOPE": "synthetic-dialogue", "WIKI_VERIFICATION_BROWSER": "playwright-chromium",
           "WIKI_VERIFICATION_ARTIFACTS": str(artifact)}
    result = subprocess.run([sys.executable, *args, *(["--serve", str(artifact)] if child else [])], cwd=repo,
                            env=env, check=False, capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert result.returncode != 0
    assert "Runtime inputs differ from the reviewed commit" in result.stderr
    assert not marker.exists() and not artifact.exists()
    assert "```local-evidence" not in result.stdout


@pytest.mark.parametrize("child", [False, True], ids=["runner", "backend-child"])
def test_committed_entry_reaches_the_clean_verifiers_preflight(registered_repo, tmp_path, child):
    repo, head, args = registered_repo
    artifact = tmp_path / "attempt"
    env = {**os.environ, "WIKI_VERIFICATION_HEAD": head, "WIKI_VERIFICATION_ENVIRONMENT": "isolated-test",
           "WIKI_VERIFICATION_SCOPE": "synthetic-dialogue", "WIKI_VERIFICATION_BROWSER": "fixture-browser",
           "WIKI_VERIFICATION_ARTIFACTS": str(artifact)}
    result = subprocess.run([sys.executable, *args, *(["--serve", str(artifact)] if child else [])], cwd=repo,
                            env=env, check=False, capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert result.returncode != 0
    expected = "Backend bytecode cache must be isolated" if child else "Registered browser tool must be playwright-chromium"
    assert expected in result.stderr
    assert not artifact.exists() and "```local-evidence" not in result.stdout


@pytest.mark.parametrize("head", ["", "fixture-ref", "f" * 39, "F" * 40, "0" * 40])
def test_bootstrap_requires_a_literal_current_commit_before_loading_code(registered_repo, tmp_path, head):
    repo, _, args = registered_repo
    result = subprocess.run([sys.executable, *args], cwd=repo, env={**os.environ, "WIKI_VERIFICATION_HEAD": head},
                            check=False, capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert result.returncode != 0
    assert ("Requested commit differs from the checkout" if head == "0" * 40 else "Invalid requested commit") in result.stderr
    assert "```local-evidence" not in result.stdout


@pytest.mark.parametrize("module", ["subprocess", "httpx"])
@pytest.mark.parametrize("child", [False, True], ids=["runner", "backend-child"])
def test_nonisolated_entry_refuses_before_path_resolved_imports(tmp_path, module, child):
    runner = tmp_path / "tools/check.py"
    runner.parent.mkdir()
    runner.write_bytes(Path(local.__file__).read_bytes())
    (runner.parent / (module + ".py")).write_text(
        "raise RuntimeError('Unreviewed startup module was imported')\n", encoding="utf-8")
    artifact = tmp_path / "attempt"
    args = ["--serve", str(artifact)] if child else []
    result = subprocess.run([sys.executable, str(runner), *args], cwd=tmp_path, check=False,
                            capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert result.returncode != 0
    assert "Isolated startup required" in result.stderr
    assert "Unreviewed startup module was imported" not in result.stderr
    assert "```local-evidence" not in result.stdout
    assert not artifact.exists()
