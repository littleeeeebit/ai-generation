"""Check the fresh Draws (review round 2) against the committed code, from what the app saved.
Run from the repository root:  python artifacts/assembled-style/tools/fresh_check.py <job> [<job> ...]
Writes docs/verification/evidence/assembled-style/fresh/receipt.json and copies the exports."""
import hashlib, json, shutil, sqlite3, subprocess, sys
from pathlib import Path

sys.path.insert(0, 'backend')
from PIL import Image  # noqa: E402
from studio.comic import hybrid  # noqa: E402

SRC = Path('artifacts/assembled-style')
OUT = Path('docs/verification/evidence/assembled-style/fresh')
JOBS = [int(j) for j in sys.argv[1:]]
# The commit each backend served (its start against the commit times; backend logs in artifacts/assembled-style).
SERVED = {31: ('74041da', 'backend8.txt'), 32: ('74041da', 'backend8.txt'), 33: ('74041da', 'backend9.err.txt'),
          34: ('bb5dd4f', 'backend10.err.txt'), 35: ('bb5dd4f', 'backend10.err.txt'), 36: ('bb5dd4f', 'backend10.err.txt')}
# Each commit's SHOT_REACH (74041da: from the page layout's body shares; bb5dd4f: the committed table).
from studio.comic import pagelayout  # noqa: E402
REACH = {'74041da': {s: hybrid.HEADS_MAX * pagelayout.BODY[s] / pagelayout.BODY['full_body'] for s in hybrid.SHOT_FACE},
         'bb5dd4f': dict(hybrid.SHOT_REACH)}
assert not subprocess.check_output(['git', 'diff', 'bb5dd4f', 'HEAD', '--', 'backend/studio']), 'backend/studio changed after bb5dd4f'
db = sqlite3.connect(SRC / 'live/studio.db')
git = lambda *a: subprocess.check_output(['git', *a], text=True).strip()
head = git('rev-parse', 'HEAD')
assert not git('status', '--porcelain', '--', 'backend/studio', 'frontend', 'tools'), 'runtime tree differs from HEAD'
checks = []


def check(id, expected, observed, ok):
    checks.append({'id': id, 'expected': expected, 'observed': observed, 'pass': bool(ok)})


def art(i):
    r = db.execute('select pipeline, request_json, width, height, path, job_id from artifacts where id=?', (i,)).fetchone()
    return {'pipeline': r[0], 'request': json.loads(r[1] or '{}'), 'size': [r[2], r[3]], 'path': r[4], 'job': r[5]}


fixtures = {}
for fx in ('episode', 'episode-b'):
    ep = json.loads((SRC / f'{fx}.json').read_text(encoding='utf-8'))
    fixtures[ep['id']] = fx
runs, by_id = [], {}
for eid, fx in fixtures.items():
    st = json.loads(db.execute('select stage_state_json from episode where id=?', (eid,)).fetchone()[0])
    by_id.update(st['runs'])
    for r in st['runs'].values():
        if r.get('stage') == 'page' and r.get('job_id') in JOBS:
            runs.append((fx, r))
assert sorted(r['job_id'] for _, r in runs) == sorted(JOBS)
jobs = []
for fx, r in sorted(runs, key=lambda x: x[1]['job_id']):
    j = r['job_id']; h = r['hybrid']; a = h['analysis']; req = h['request']
    # A run resumed after an interruption continues its fresh Draw: follow it back to that Draw.
    chain = [r]
    while chain[-1].get('resumed_from'):
        chain.append(by_id[chain[-1]['resumed_from']])
    chain_jobs = [c['job_id'] for c in chain]
    made = {}
    for cj in chain_jobs:
        for pipe, n in db.execute('select pipeline, count(*) from artifacts where job_id=? group by pipeline', (cj,)):
            made[pipe] = made.get(pipe, 0) + n
    status = db.execute('select status, created_at, finished_at from jobs where id=?', (j,)).fetchone()
    route = 'assembled' if a.get('assembled') else 'composed'
    check(f'job{j}-done', 'job and page run done', f'job {status[0]}, run {r["status"]}', status[0] == 'done' and r['status'] == 'done')
    origin = chain[-1]
    origin_status = db.execute('select status, error from jobs where id=?', (origin['job_id'],)).fetchone()
    check(f'job{j}-fresh', 'started by a fresh Draw (not a resume of an earlier finished page), drawing its own MOSS pictures',
          {'jobs': chain_jobs, 'origin_job': origin['job_id'], 'origin_status': list(origin_status), 't2i.moss artifacts': made.get('t2i.moss', 0)},
          origin.get('resumed_from') is None and made.get('t2i.moss', 0) >= 1 and all(c['hybrid']['request']['image']['seed'] == req['image']['seed'] for c in chain))
    frames_alone = 0
    panels = []
    for pi, (p, rec) in enumerate(zip(req['panels'], a['panels'])):
        f = a['frames'][pi]; fw, fh = f[2] - f[0], f[3] - f[1]
        size = hybrid.shot_size(p['description'])
        accepted = [x for x in rec['attempts'] if not x.get('review')]
        panel = {'order': pi + 1, 'shot': size and next(s for s in hybrid.SHOT_FACE if hybrid.shot_size(s) == size),
                 'frame_size': [fw, fh], 'attempts': [{k: x.get(k) for k in ('attempt', 'artifact', 'review')} for x in rec['attempts']]}
        panels.append(panel)
        if not accepted or not accepted[-1].get('attempt'):
            continue
        x = accepted[-1]; frames_alone += 1
        drawn = art(x['artifact']); w, hh = drawn['size']; faces = x['drawn_faces']
        check(f'job{j}-frame{pi+1}-drawn-here', f'drawing made by jobs {chain_jobs}', f'artifact {x["artifact"]} {drawn["pipeline"]} by job {drawn["job"]}',
              drawn['job'] in chain_jobs and drawn['pipeline'] == 't2i.moss')
        ck = h['checkpoints'][f'redraw-resize:{pi}:{x["attempt"]}'][-1]['outputs'][0]
        resized = art(ck); rq = resized['request']; box = rq['box']  # each cut output records its own box
        commit = SERVED[resized['job']][0]
        if size:  # the shot's (share, reach) in the code that made this cut
            size = (size[0], REACH[commit][panel['shot']])
        scaled, cut = hybrid.cover((w, hh), (fw, fh), faces, size)
        margins = [box[0] - cut[0], box[1] - cut[1], cut[2] - box[2], cut[3] - box[3]]
        check(f'job{j}-frame{pi+1}-cut', f'comic.page_cut by job {resized["job"]} ({commit}) equals hybrid.cover under {commit}: scaled {list(scaled)}, box {list(cut)} less the frame outline',
              f'scaled {rq["size"]}, box {box} (outline l,t,r,b {margins})',
              rq['size'] == list(scaled) and all(0 <= m <= 12 for m in margins))
        k = scaled[0] / w
        if faces and size:
            now_k = hybrid.cover((w, hh), (fw, fh), faces, hybrid.shot_size(panel['shot']))[0][0] / w
            tall = max(f_[3] - f_[1] for f_ in faces)
            plain_scaled, plain_cut = hybrid.cover((w, hh), (fw, fh), faces)
            before = hybrid.cover((w, hh), (fw, fh), faces, (size[0], 1.0))[0][0] / w
            plain_k = plain_scaled[0] / w
            share = lambda kk: round(tall * kk / fh, 3)
            closer = scaled != plain_scaled
            # Why the share stops where it does (hybrid.cover's bounds, in the order they bind).
            if share(plain_k) >= size[0]: why = 'the frame shape alone already magnifies past the share; plain cover kept'
            elif closer and abs(k - 1) < 1e-6: why = "drawing's own pixels (never enlarged past native size)"
            elif k < before - 1e-6: why = "each figure's body extent for the shot (review F1)"
            elif closer: why = 'share reached, or the faces span the frame'
            else: why = 'no closer cut possible; plain cover kept'
            panel['face_share'] = {'plain_cover': share(plain_k), 'before_f1_cut': share(before), 'app_cut': share(k), 'app_cut_code': commit,
                                   f'{head[:7]}_rule_on_same_drawing': share(now_k), 'target': round(size[0], 3), 'app_cut_bound_by': why}
            if closer:
                extents = [min((f_[1] + size[1] * (f_[3] - f_[1])) * k, scaled[1]) for f_ in faces]
                check(f'job{j}-frame{pi+1}-body-kept', f'the closer cut keeps each figure {size[1]:.2f} face heights below its face top',
                      f'extent bottoms {[round(e) for e in extents]}, cut bottom {cut[3]}', all(e <= cut[3] + 1 for e in extents))
                check(f'job{j}-frame{pi+1}-share', f'closer than the plain cover and at most the target {size[0]:.2f}',
                      panel['face_share'], share(plain_k) < share(k) <= size[0] + .01)
            else:
                check(f'job{j}-frame{pi+1}-plain', 'no closer cut: the plain face-holding cover, unchanged by this task',
                      {'scaled': list(scaled), 'cut': list(cut), 'plain': [list(plain_scaled), list(plain_cut)], **panel['face_share']},
                      (scaled, cut) == (plain_scaled, plain_cut))
    check(f'job{j}-alone', 'at least one frame drawn alone (the changed cut ran)', f'{frames_alone} accepted frames drawn alone', frames_alone >= 1)
    check(f'job{j}-correction', 'Anima correction and SAM masks made by this job', {k_: made.get(k_, 0) for k_ in ('inpaint.anima', 'sam.mask')},
          made.get('inpaint.anima', 0) >= 1 and made.get('sam.mask', 0) >= 1)
    check(f'job{j}-limits', f'<= {hybrid.PAGE_REDRAWS} refused compositions and <= {hybrid.FRAME_REDRAWS} redraws per frame',
          {'refused_compositions': len(a.get('redrawn', [])), 'attempts': [len(pp['attempts']) for pp in panels]},
          len(a.get('redrawn', [])) <= hybrid.PAGE_REDRAWS + 1 and all(len(pp['attempts']) <= hybrid.FRAME_REDRAWS + 1 for pp in panels))
    served = {cj: SERVED[cj] for cj in chain_jobs}
    cut_code = git('rev-parse', 'HEAD:backend/studio/comic/hybrid.py')
    jobs.append({'job': j, 'served_code': {str(k): {'commit': v[0], 'log': v[1]} for k, v in served.items()},
                 'cut_checked_against': {'commit': head, 'hybrid.py blob': cut_code}, 'resumed_from_jobs': chain_jobs[1:], 'fixture': fx, 'page_id': r['targets'][0], 'created_utc': status[1], 'finished_utc': status[2],
                 'route': route, 'refused_compositions': [z.get('review') for z in a.get('redrawn', [])], 'artifacts_made': made, 'panels': panels})

OUT.mkdir(parents=True, exist_ok=True)
exports = []
for fx, n, j in [(fx, int(n), j) for fx, n, j in (arg.split(':') for arg in __import__('os').environ['EXPORTS'].split())]:
    src = SRC / f'fresh/{fx}-page-{n}-export.png'
    im = Image.open(src)
    dst = OUT / f'job{j}-export.png'; shutil.copyfile(src, dst)
    for name in (f'{fx}-page-{n}-export-ui.png', f'{fx}-page-{n}-preview.png'):
        shutil.copyfile(SRC / 'fresh' / name, OUT / f'job{j}-{name.split("-page-")[1].split("-", 1)[1]}')
    rec = json.loads((SRC / f'fresh/export-receipt-{fx}.json').read_text(encoding='utf-8'))
    rec = next(x for x in rec if x['page'] == n)
    sha = hashlib.sha256(dst.read_bytes()).hexdigest()
    check(f'job{j}-export', 'editor PNG export 1702 x 2400 without page errors', {'size': list(im.size), 'sha256': sha, 'errors': rec['errors'], 'export_anyway': rec.get('export_anyway')},
          im.size == (1702, 2400) and not rec['errors'])
    exports.append({'job': j, 'file': dst.name, 'sha256': sha, 'export_anyway': rec.get('export_anyway')})
receipt = {'owner': 'implementation agent on the local Windows host', 'certification': 'owner execution, not server-certified',
           'head': head, 'backend/studio': git('rev-parse', 'HEAD:backend/studio'), 'frontend': git('rev-parse', 'HEAD:frontend'),
           'environment': {'python': sys.version.split()[0], 'conda_env': 'ai-generation', 'browser': 'Playwright Chromium, visible, maximized',
                           'servers': 'backend 127.0.0.1:8765 on a scratch STUDIO_DATA_DIR with an empty provider env (jobs 31, 32: backend8.txt, stopped by the '
                                      'agent host\'s 2-hour background limit during job 32\'s correction; job 33: backend9.err.txt; jobs 34 to 36 on bb5dd4f: backend10.err.txt), Vite 5173',
                           'paid_calls': 0},
           'jobs': jobs, 'exports': exports, 'checks': checks, 'all_pass': all(c['pass'] for c in checks)}
(OUT / 'receipt.json').write_bytes((json.dumps(receipt, indent=1, ensure_ascii=False) + '\n').encode())
print(sum(c['pass'] for c in checks), '/', len(checks), 'checks pass')
for c in checks:
    if not c['pass']: print('FAIL', c)
