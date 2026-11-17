"""Approved clothing trial only: production servers with shared paid and GPU-job caps.

Outputs belong to artifacts/clothing-continuity/results. This does not mock model responses,
change detectors, retry limits or rendering stages. The browser owns submissions and exports.
"""

import argparse
import ast
import hashlib
import io
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tarfile
import tempfile

REPO = Path(__file__).resolve().parents[1]
ROOT = REPO / 'artifacts/clothing-continuity'
RESULTS = ROOT / 'results'
BASELINE = '52d22d7'
MODEL = 'gemini-3.5-flash-lite'
CAPS = {'reference': 2, 'page': 8, 'processing': 6}
PROCESSING_STEPS = {'comic.hybrid_crop', 'comic.hybrid_mask', 'comic.hybrid_composite',
                    'comic.page_cut', 'comic.page_scaffold', 'sam.mask'}


def reserve_job(directory, pipeline, phase, request, saved_only=False):
    """Reserve before enqueueing, including a failed or interrupted enqueue."""
    kind = {'character.reference': 'reference', 't2i.anima': 'reference', 'comic.hybrid': 'page'}.get(pipeline)
    if saved_only:
        if pipeline != 'comic.hybrid':
            raise RuntimeError('Saved-stage mode accepts only comic.hybrid')
        kind = 'processing'
    if kind is None:
        raise RuntimeError(f'Unapproved trial pipeline: {pipeline}')
    if pipeline == 't2i.anima' and request.get('batch', 1) != 1:
        raise RuntimeError('One reference image per approved job')
    directory.mkdir(parents=True, exist_ok=True)
    lock = directory / 'jobs.lock'
    fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    try:
        path = directory / 'jobs.json'
        entries = json.loads(path.read_text(encoding='utf-8')) if path.exists() else []
        if sum(e['kind'] == kind for e in entries) >= CAPS[kind]:
            raise RuntimeError(f'Approved {kind} job cap reached; renewed approval required')
        entries.append({'kind': kind, 'pipeline': pipeline, 'phase': phase, 'request': request})
        tmp = path.with_suffix('.tmp')
        tmp.write_text(json.dumps(entries, indent=2), encoding='utf-8')
        tmp.replace(path)
    finally:
        os.close(fd)
        lock.unlink()


def saved_steps(original):
    def step(ctx, pipeline, request, span=(0.0, 1.0)):
        if pipeline not in PROCESSING_STEPS:
            raise RuntimeError(f'Saved-stage approval forbids new artwork generation: {pipeline}')
        return original(ctx, pipeline, request, span)
    return step


def no_paid_calls(*args, **kwargs):
    raise RuntimeError('The approved local continuation permits no further provider calls')


def shared_outline(before, current):
    def function(source):
        return next(n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef) and n.name=='outline')
    old,new=function(before),function(current)
    lines=before.splitlines(keepends=True)
    result=''.join(lines[:old.lineno-1]+current.splitlines(keepends=True)[new.lineno-1:new.end_lineno]+lines[old.end_lineno:])
    # All generation, segmentation, assignment and prompt code stays frozen in the baseline.
    without=lambda source: ast.dump(ast.Module(body=[n for n in ast.parse(source).body
        if not isinstance(n,ast.FunctionDef) or n.name!='outline'],type_ignores=[]))
    assert without(result)==without(before)
    assert ast.dump(function(result))==ast.dump(new)
    return result


def prepare():
    destination = ROOT / 'baseline-source'
    if not destination.exists():
        raw = subprocess.check_output(['git', 'archive', BASELINE, 'backend', 'assets'], cwd=REPO)
        destination.mkdir(parents=True)
        with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
            archive.extractall(destination, filter='data')
    assert (destination / 'backend/studio/server.py').is_file()
    print(json.dumps({'baseline': subprocess.check_output(['git', 'rev-parse', BASELINE], cwd=REPO, text=True).strip(),
                      'destination': str(destination), 'paid_cap_usd': .50, 'physical_requests': 20, 'gpu_jobs': CAPS}))


def self_check():
    import httpx
    from verify_dialogue_roles import CappedTransport

    assert shared_outline('def untouched(): return 1\ndef outline(a): return 0\n',
                          'def outline(a): return 2\n')=='def untouched(): return 1\ndef outline(a): return 2\n'
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        for _ in range(CAPS['reference']):
            reserve_job(root, 'character.reference', 'after', {})
        for _ in range(CAPS['page']):
            reserve_job(root, 'comic.hybrid', 'before', {})
        for _ in range(CAPS['processing']):
            reserve_job(root, 'comic.hybrid', 'after', {}, saved_only=True)
        for pipeline in ('character.reference', 'comic.hybrid', 'comic.panels', 'i2v.wan'):
            try:
                reserve_job(root, pipeline, 'after', {})
            except RuntimeError:
                pass
            else:
                raise AssertionError('The GPU job cap did not refuse before enqueueing')
        try:
            reserve_job(root, 'comic.hybrid', 'after', {}, saved_only=True)
        except RuntimeError:
            pass
        else:
            raise AssertionError('The saved-stage cap did not refuse before enqueueing')
        assert len(json.loads((root / 'jobs.json').read_text())) == sum(CAPS.values())
        steps = []
        guarded = saved_steps(lambda ctx, pipeline, request, span: steps.append(pipeline))
        for name in PROCESSING_STEPS:
            guarded(None, name, {})
        for name in ('t2i.moss', 'inpaint.anima', 'i2i.anima'):
            try:
                guarded(None, name, {})
            except RuntimeError:
                pass
            else:
                raise AssertionError('Saved-stage processing reached artwork generation')
        assert set(steps) == PROCESSING_STEPS
        try:
            no_paid_calls()
        except RuntimeError:
            pass
        else:
            raise AssertionError('Further paid calls were enabled')
        calls = []
        def reply(request):
            calls.append(request)
            return httpx.Response(200, json={'usage': {'prompt_tokens': 100, 'completion_tokens': 50}})
        with httpx.Client(transport=CappedTransport(root / 'paid', httpx.MockTransport(reply))) as client:
            for _ in range(20):
                client.post('https://generativelanguage.googleapis.com/v1beta/openai/chat/completions', json={'model': MODEL})
            for url, model in (('https://generativelanguage.googleapis.com/v1beta/openai/chat/completions', MODEL),
                               ('https://example.com/v1beta/openai/chat/completions', MODEL),
                               ('https://generativelanguage.googleapis.com/v1beta/openai/chat/completions', 'other')):
                try:
                    client.post(url, json={'model': model})
                except RuntimeError:
                    pass
                else:
                    raise AssertionError('The provider boundary did not refuse before transport')
        assert len(calls) == 20
        # Unknown usage retains a full reservation, preventing another call past the money cap.
        with httpx.Client(transport=CappedTransport(root / 'unknown', httpx.MockTransport(lambda r: httpx.Response(503)))) as client:
            for _ in range(3):
                client.post('https://generativelanguage.googleapis.com/v1beta/openai/chat/completions', json={'model': MODEL})
            try:
                client.post('https://generativelanguage.googleapis.com/v1beta/openai/chat/completions', json={'model': MODEL})
            except RuntimeError:
                pass
            else:
                raise AssertionError('Unknown usage released its reservation')
    print('PASS: paid/model/endpoint/unknown-usage, extended job caps and saved-stage generation guard')


def serve(phase, saved_only=False):
    # Import the complete old backend for a real baseline, not selected old prompt functions.
    backend = ROOT / 'baseline-source/backend' if phase == 'before' else REPO / 'backend'
    if phase=='before':
        before=subprocess.check_output(['git','show',f'{BASELINE}:backend/studio/comic/hybrid.py'],cwd=REPO).decode('utf-8')
        fixed=shared_outline(before,(REPO/'backend/studio/comic/hybrid.py').read_text(encoding='utf-8'))
        (backend/'studio/comic/hybrid.py').write_text(fixed,encoding='utf-8')
        (RESULTS/'baseline-boundary-patch.json').write_text(json.dumps({
            'baseline':BASELINE,'only_replaced_function':'outline',
            'before_sha256':hashlib.sha256(before.encode()).hexdigest(),
            'after_sha256':hashlib.sha256(fixed.encode()).hexdigest()},indent=2),encoding='utf-8')
    sys.path.insert(0, str(backend))
    from studio.settings import load
    from studio.engine import llm
    from studio.jobs.queue import JobQueue
    from studio.comic import hybrid
    from studio.pipelines.base import RunContext

    assert Path(llm.__file__).resolve().is_relative_to(backend.resolve())
    data = ROOT / ('before-data' if phase == 'before' else 'data')
    assert Path(os.environ['STUDIO_DATA_DIR']).resolve() == data.resolve()
    assert hybrid.FRAME_REDRAWS == 4 and hybrid.PAGE_REDRAWS == 2
    assert hybrid.CORRECTION['strength'] == .55 and hybrid.CORRECTION['steps'] == 30
    os.environ['STUDIO_ENV_FILE'] = str(ROOT / 'providers-empty.env')
    load()
    original_submit = JobQueue.submit
    def submit(queue, pipeline, request):
        reserve_job(RESULTS, pipeline, phase, request, saved_only)
        return original_submit(queue, pipeline, request)
    JobQueue.submit = submit
    if saved_only:
        RunContext.step = saved_steps(RunContext.step)
    llm.Expander._hosted = no_paid_calls
    llm.Expander.generate_structured = no_paid_calls
    sys.argv = ['studio.server', '--port', '10765']
    runpy.run_module('studio.server', run_name='__main__')


if __name__ == '__main__':
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('prepare', 'self-check', 'before', 'after'))
    parser.add_argument('--saved-only', action='store_true', help='Refuse uncached artwork generation steps')
    args = parser.parse_args()
    action = args.action
    if action == 'prepare':
        prepare()
    elif action == 'self-check':
        self_check()
    else:
        serve(action, args.saved_only)
