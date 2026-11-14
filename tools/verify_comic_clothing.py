"""Approved clothing trial only: production servers with shared paid and GPU-job caps.

Outputs belong to artifacts/clothing-continuity/results. This does not mock model responses,
change detectors, retry limits or rendering stages. The browser owns submissions and exports.
"""

import argparse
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
CAPS = {'reference': 2, 'page': 6}


def reserve_job(directory, pipeline, phase, request):
    """Reserve before enqueueing, including a failed or interrupted enqueue."""
    kind = {'character.reference': 'reference', 't2i.anima': 'reference', 'comic.hybrid': 'page'}.get(pipeline)
    if pipeline == 'comic.panels':
        return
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

    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        for _ in range(CAPS['reference']):
            reserve_job(root, 'character.reference', 'after', {})
        for _ in range(CAPS['page']):
            reserve_job(root, 'comic.hybrid', 'before', {})
        for pipeline in ('character.reference', 'comic.hybrid', 'i2v.wan'):
            try:
                reserve_job(root, pipeline, 'after', {})
            except RuntimeError:
                pass
            else:
                raise AssertionError('The GPU job cap did not refuse before enqueueing')
        assert len(json.loads((root / 'jobs.json').read_text())) == 8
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
    print('PASS: paid/model/endpoint/unknown-usage and shared GPU-job caps refuse before work')


def serve(phase):
    # Import the complete old backend for a real baseline, not selected old prompt functions.
    backend = ROOT / 'baseline-source/backend' if phase == 'before' else REPO / 'backend'
    sys.path.insert(0, str(backend))
    import httpx
    import openai
    from studio.settings import load
    from studio.engine import llm
    from studio.jobs.queue import JobQueue
    from studio.comic import hybrid
    from verify_dialogue_roles import CappedTransport

    assert Path(llm.__file__).resolve().is_relative_to(backend.resolve())
    data = ROOT / ('before-data' if phase == 'before' else 'data')
    assert Path(os.environ['STUDIO_DATA_DIR']).resolve() == data.resolve()
    assert hybrid.FRAME_REDRAWS == 4 and hybrid.PAGE_REDRAWS == 2
    assert hybrid.CORRECTION['strength'] == .55 and hybrid.CORRECTION['steps'] == 30
    load()  # Credentials load normally without the agent reading or copying their bytes.
    os.environ['STUDIO_ENV_FILE'] = str(ROOT / 'providers-empty.env')
    original_submit = JobQueue.submit
    def submit(queue, pipeline, request):
        reserve_job(RESULTS, pipeline, phase, request)
        return original_submit(queue, pipeline, request)
    JobQueue.submit = submit
    with openai.OpenAI(api_key=os.environ.get('GEMINI_API_KEY') or 'missing', base_url=llm.GEMINI_URL,
                       timeout=llm.TIMEOUTS['gemini'], max_retries=2,
                       http_client=httpx.Client(transport=CappedTransport(RESULTS / 'provider', httpx.HTTPTransport()))) as client:
        class MeasuredExpander(llm.Expander):
            def _hosted(self, provider, translating=False):
                if provider != 'gemini' or translating or not os.environ.get('GEMINI_API_KEY'):
                    raise RuntimeError('Only approved Gemini script calls are enabled')
                return client

            def generate_structured(self, messages, provider, model, schema, context=None):
                if (provider, model) != ('gemini', MODEL):
                    raise RuntimeError('Unapproved provider/model')
                return super().generate_structured(messages, provider, model, schema, context)
        llm.Expander = MeasuredExpander
        sys.argv = ['studio.server', '--port', '8765']
        runpy.run_module('studio.server', run_name='__main__')


if __name__ == '__main__':
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('prepare', 'self-check', 'before', 'after'))
    action = parser.parse_args().action
    if action == 'prepare':
        prepare()
    elif action == 'self-check':
        self_check()
    else:
        serve(action)
