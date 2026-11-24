"""Measure lateral pad drift on each held key, including when it first exceeds 1 mm."""
import argparse
import json
from pathlib import Path
import runpy
import numpy as np

ROOT = Path(__file__).resolve().parent
audit = runpy.run_path(str(ROOT/'audit-standard-anticipation.py'))


def slips(m, kb, hands):
    times = m['t0']+np.arange(m['frameCount'])*m['step']
    rows = []
    for c in m['contacts']:
        s,f,key = c['hand'],c['finger']-1,kb.index(int(c['keyId'][3:]))
        vertex = m['hands'][s]['solveInfo']['anchors'][c['noteId']][0]
        col = m['keys']['ids'].index(c['keyId'])
        on,off = c['phases']['hold']
        frames = np.flatnonzero((times>=on)&(times<=off))
        path = []
        for i in frames:
            fk = hands[s].fk(np.asarray(m['hands'][s]['dofs'][i]))
            point = fk['p'][f,2]+fk['R'][f,2]@hands[s].calib['tips'][f][vertex]
            rot,origin = kb.frame(key,m['keys']['anglesRad'][i][col])
            path.append(((point-origin)@rot)[[0,2]])
        if not path:
            continue
        drift = 1000*np.linalg.norm(np.asarray(path)-path[0],axis=1)
        bad = frames[drift>1]
        rows.append(dict(note=c['noteId'],hand=s,finger=f+1,key=c['keyId'],on=on,off=off,maxMm=round(float(max(drift)),3),
                         firstOver1=round(times[bad[0]],5) if len(bad) else None,peak=round(times[frames[np.argmax(drift)]],5)))
    return sorted(rows,key=lambda r:-r['maxMm'])


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('fixtures',nargs='+')
    args=parser.parse_args()
    kb=audit['Keyboard']()
    hands,*_=audit['load_hands'](kb.layout)
    audit['load_overlay'](hands)
    for tag in args.fixtures:
        folder=audit['SOLVER']/'runs-generator/out-hthesia'
        m=json.loads((folder/(tag+'.motion.json')).read_bytes())
        rows=slips(m,kb,hands)
        report=dict(measure=audit['measure'](m,kb,hands),medianMm=float(np.median([r['maxMm'] for r in rows])),holds=rows)
        (ROOT/(tag+'-holds.json')).write_text(json.dumps(report,indent=2))
        print(tag,rows[0],report['measure'],flush=True)
