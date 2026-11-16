"""Build docs/verification/evidence/assembled-style/ from the agent-owned scratch store, backend logs and
diagnostic images in artifacts/assembled-style (git-ignored). Run from the repository root:
    python artifacts/assembled-style/tools/packet.py <reviewed head>
Every record it writes is a copy or a projection of what the app stored or logged; nothing is generated."""
import hashlib, json, re, shutil, sqlite3, subprocess, sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, 'backend')
from PIL import Image  # noqa: E402
from studio.comic import hybrid  # noqa: E402

SRC = Path('artifacts/assembled-style')
OUT = Path('docs/verification/evidence/assembled-style')
HEAD = sys.argv[1]
JOBS = (16, 18, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32, 33, 34, 35, 36)
# Each backend log's server, and the committed code it ran (its start against the commit times).
BACKENDS = [
    ('backend2.txt', '540b48d, possibly with working-tree edits of 20932e3 (started 20:59:35, between the two commit times)'),
    ('backend3.txt', 'working tree after 20932e3 with the intermediate wording that 2dd122b replaced'),
    ('backend4.txt', '2dd122b'),
    ('backend5.txt', '2dd122b'),
    ('backend6.txt', '858fb89 (its change was edited in before the start and committed unchanged at 07:10:18)'),
    ('backend7.txt', '74041da (jobs 29 and 30: resumes of finished pages, which reuse their saved cuts)'),
    ('backend8.txt', '74041da (stopped by the agent host 2-hour background limit during job 32)'),
    ('backend9.err.txt', '74041da'),
    ('backend10.err.txt', 'bb5dd4f'),
]
STAMP = re.compile(r'^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d),\d+ ')

db = sqlite3.connect(SRC / 'live/studio.db')
OUT.mkdir(parents=True, exist_ok=True)
(OUT / 'images').mkdir(exist_ok=True)


def windows():
    out = []
    for name, code in BACKENDS:
        lines = (SRC / name).read_text(encoding='utf-8', errors='replace').splitlines()
        stamps = [m.group(1) for m in map(STAMP.match, lines) if m]
        out.append({'log': name, 'code': code, 'first': stamps[0], 'last': stamps[-1]})
    return out


def backend_of(created, spans):
    # The store keeps UTC; the backend logs are local time (UTC+9).
    t = str(datetime.fromisoformat(created[:19]) + timedelta(hours=9))
    return next((s['log'] for s in spans if s['first'] <= t <= s['last']), None)


def artifact(i):
    row = db.execute('select path, request_json, width, height from artifacts where id=?', (i,)).fetchone()
    return row and {'path': row[0], 'request': json.loads(row[1] or '{}'), 'size': [row[2], row[3]]}


def shot(description):
    tags = {t.strip() for t in description.split(',')}
    return next((s for s in ('close_up', 'bust', 'cowboy', 'full_body', 'wide') if s in tags), None)


spans = windows()
episodes = {}
for fx in ('episode', 'episode-b'):
    ep = json.loads((SRC / f'{fx}.json').read_text(encoding='utf-8'))
    episodes[ep['id']] = (fx, {p['id']: n + 1 for n, p in enumerate(ep['pages'])})
routes, measured = [], []
for eid, (fx, pages) in episodes.items():
    st = json.loads(db.execute('select stage_state_json from episode where id=?', (eid,)).fetchone()[0])
    for r in st['runs'].values():
        if r.get('stage') != 'page' or r.get('job_id') not in JOBS:
            continue
        job = db.execute('select pipeline, status, error, created_at, finished_at from jobs where id=?', (r['job_id'],)).fetchone()
        h = r['hybrid']; a = h.get('analysis') or {}; req = h['request']
        entry = {'job': r['job_id'], 'fixture': fx, 'page_id': r.get('targets', [None])[0], 'pipeline': job[0], 'job_status': job[1],
                 'created': job[3], 'finished': job[4], 'backend': backend_of(job[3], spans), 'run_status': r['status'],
                 'phase': h.get('phase'), 'error': r.get('error'),
                 'route': 'assembled' if a.get('assembled') else 'composed',
                 'refused_compositions': [x.get('review') for x in a.get('redrawn', [])],
                 'composition_prompt_head': req['image']['prompt'][:300], 'panels': []}
        for pi, (p, rec) in enumerate(zip(req['panels'], a.get('panels', []))):
            frame = a['frames'][pi]
            panel = {'order': pi + 1, 'shot': shot(p['description']), 'cast': len(p['cast']),
                     'frame_size': [frame[2] - frame[0], frame[3] - frame[1]], 'attempts': []}
            for x in rec.get('attempts', []):
                at = {'attempt': x.get('attempt'), 'artifact': x.get('artifact'), 'review': x.get('review') or None}
                if x.get('attempt'):
                    art = artifact(x['artifact'])
                    rq = art['request'] if art else {}
                    at.update(drawn_size=art and art['size'], seed=rq.get('seed'), prompt=rq.get('prompt'),
                              negative_prompt=rq.get('negative_prompt'), drawn_faces=x.get('drawn_faces'))
                    faces, size = x.get('drawn_faces'), panel['frame_size']
                    if faces and art and not x.get('review') and panel['shot']:
                        w, hgt = art['size']; tall = max(f[3] - f[1] for f in faces)
                        plain = max(size[0] / w, size[1] / hgt)
                        before = hybrid.SHOT_FACE.get(panel['shot'])
                        # Reach 1 bounds the cut by the face boxes alone: the cut of 20932e3..1f9fa5b, before review F1.
                        before_f1 = hybrid.cover((w, hgt), size, faces, before and (before, 1.0))[0][0] / w
                        now = hybrid.cover((w, hgt), size, faces, hybrid.shot_size(p['description']))[0][0] / w
                        measured.append({'job': r['job_id'], 'fixture': fx, 'frame': pi + 1, 'artifact': x['artifact'],
                                         'shot': panel['shot'], 'cast': panel['cast'], 'frame_aspect': round(size[0] / size[1], 2),
                                         'face_share_plain_cover': round(tall * plain / size[1], 3),
                                         'face_share_cut_before_f1': round(tall * before_f1 / size[1], 3),
                                         'face_share_current_cut': round(tall * now / size[1], 3),
                                         'target_share': before})
                panel['attempts'].append(at)
            entry['panels'].append(panel)
        routes.append(entry)
routes.sort(key=lambda e: e['job'])
(OUT / 'routes.json').write_text(json.dumps(routes, indent=1, ensure_ascii=False) + '\n', encoding='utf-8')
(OUT / 'measurements.json').write_text(json.dumps(measured, indent=1) + '\n', encoding='utf-8')
(OUT / 'backends.json').write_text(json.dumps(spans, indent=1) + '\n', encoding='utf-8')

# The HTTP requests the editor drivers made, as the backends logged them (health polls dropped).
api = []
for name, _ in BACKENDS:
    for line in (SRC / name).read_text(encoding='utf-8', errors='replace').splitlines():
        if 'uvicorn.access' in line and re.search(r'"(POST|PATCH|PUT|DELETE) /comics', line):
            api.append(f'{name}: {line}')
(OUT / 'api-requests.txt').write_text('\n'.join(api) + '\n', encoding='utf-8')

# Exported pages, the saved assembled page, and the comparison sheets.
images = {'job16-composed-export.png': SRC / 'page-1-export.png',
          'job23-redraw-export.png': SRC / 'redraw-page3-job23-export.png',
          'job28-redraw-export.png': SRC / 'episode-b-page-1-export.png',
          'comparison.png': SRC / 'diag/comparison.png', 'linework-crops.png': SRC / 'diag/linework-crops.png',
          'job24-attempts.png': SRC / 'diag/job24-attempts.png', 'inner-borders.png': SRC / 'diag/inner-borders.png',
          'assembled-before-after.png': SRC / 'diag/assembled-before-after.png'}
for name, path in images.items():
    shutil.copyfile(path, OUT / 'images' / name)
j18 = next(e for e in routes if e['job'] == 18)
st = json.loads(db.execute('select stage_state_json from episode where id=?', (next(iter(episodes)),)).fetchone()[0])
src18 = next(r for r in st['runs'].values() if r.get('job_id') == 18 and r.get('stage') == 'page')['hybrid']['analysis']['source']
shutil.copyfile(SRC / 'live' / artifact(src18)['path'], OUT / 'images/job18-assembled-page.png')
for i in (404, 413):  # job 24's accepted frames drawn alone on an assembled page
    shutil.copyfile(SRC / 'live' / artifact(i)['path'], OUT / f'images/job24-frame-{i}.png')
print(len(routes), 'runs;', len(measured), 'measured frames;', len(api), 'requests;', len(list((OUT / 'images').iterdir())), 'images')

# The drivers that worked the editor, their receipts, the agent-authored fixtures, and editor screenshots.
(OUT / 'drivers').mkdir(exist_ok=True)
for name in ('seed.py', 'seed_b.py', 'status.py', 'probe.mjs', 'classify.mjs', 'draw.mjs', 'draw_any.mjs', 'cancel.mjs',
             'retry.mjs', 'export.mjs', 'episode.json', 'episode-b.json', 'draw-receipt-1.json', 'draw-receipt-2.json',
             'draw-receipt.json', 'draw-receipt-episode-b.json', 'export-receipt.json', 'page-1-classify-receipt.json',
             'page-3-classify-receipt.json', 'page-2-retry-1794744300202.json', 'page-2-retry-1794747638598.json',
             'page-1-retry-1794752717187.json'):
    shutil.copyfile(SRC / name, OUT / 'drivers' / name)
shutil.copyfile(Path(__file__), OUT / 'drivers/packet.py')
(OUT / 'editor').mkdir(exist_ok=True)
for name in ('page-1-classified-ui.png', 'page-3-classified-ui.png', 'page-3-blocked.png', 'page-3-export-ui.png',
             'page-1-export-ui.png', 'episode-b-page-1-queued.png'):
    shutil.copyfile(SRC / name, OUT / 'editor' / name)

# Review round 2: the fresh Draws' drivers, receipts, screenshots and sheets (the checker writes fresh/receipt.json).
for name in ('comparison-fresh.png', 'comparison-acceptance.png', 'episode-b-page-1-classified-ui.png', 'episode-b-page-1-classify-receipt.json',
             'draw-receipt-episode-job34.json', 'page-3-retry-1794807337479.json', 'job35-panel2-edges.png', 'export-receipt-episode-b.json',
             'export-receipt-job31-episode-b.json'):
    shutil.copyfile(SRC / 'fresh' / name, OUT / 'fresh' / name)
for name in ('draw_fresh.mjs', 'retry_fresh.mjs', 'export_fresh.mjs', 'classify_fresh.mjs', 'tools/fresh_check.py'):
    shutil.copyfile(SRC / name, OUT / 'drivers' / Path(name).name)
shutil.copyfile(SRC / 'draw-receipt-episode-b-fresh.json', OUT / 'fresh/draw-receipt-episode-b-job35.json')

# Focused test output for the changed hybrid behaviour, run at the reviewed head (argv[2] holds it).
(OUT / 'tests').mkdir(exist_ok=True)
for path in Path(sys.argv[2]).iterdir():
    shutil.copyfile(path, OUT / 'tests' / path.name)

# Text is hashed as committed (UTF-8, LF); binary files byte for byte.
BINARY = {'.png', '.zip'}
files = {}
for path in sorted(p for p in OUT.rglob('*') if p.is_file() and p.name != 'manifest.json'):
    data = path.read_bytes()
    if path.suffix not in BINARY:
        data = data.replace(b'\r\n', b'\n')
        path.write_bytes(data)
    files[path.relative_to(OUT).as_posix()] = hashlib.sha256(data).hexdigest()
tree = lambda p: subprocess.check_output(['git', 'rev-parse', f'{HEAD}:{p}'], text=True).strip()
manifest = {'owner': 'implementation agent on the local Windows host',
            'certification': 'Executed owner records; independent server certification is not claimed',
            'text_hash_format': 'UTF-8 with LF line endings', 'reviewed_head': subprocess.check_output(['git', 'rev-parse', HEAD], text=True).strip(),
            'runtime_inputs': {p: tree(p) for p in ('backend/studio', 'frontend', 'tools')},
            'scratch_store': 'artifacts/assembled-style/live (git-ignored)', 'files': files}
(OUT / 'manifest.json').write_bytes((json.dumps(manifest, indent=1) + '\n').encode())
print(len(files), 'files hashed')
