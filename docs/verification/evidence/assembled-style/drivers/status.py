"""Each page run's phase, route and frame attempts, from the scratch store."""
import json, sqlite3, sys
c = sqlite3.connect('artifacts/assembled-style/live/studio.db')
eid = json.load(open('artifacts/assembled-style/'+__import__('os').environ.get('FIXTURE','episode')+'.json', encoding='utf-8'))['id']
st = json.loads(c.execute('select stage_state_json from episode where id=?', (eid,)).fetchone()[0])
jobs = {j: s for j, s in c.execute('select id,status from jobs')}
for r in st['runs'].values():
    if r.get('stage') != 'page':
        continue
    h = r['hybrid']; a = h.get('analysis', {})
    print(r['job_id'], jobs.get(r['job_id']), r['status'], h.get('phase'), 'assembled' if a.get('assembled') else '',
          'page-redraws', len(a.get('redrawn', [])), r.get('error') or '')
    for p in a.get('panels', []):
        print('   ', [(x.get('attempt'), x.get('artifact'), (x.get('review') or '')[:70]) for x in p.get('attempts', [])])
