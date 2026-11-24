"""Compare exported timings, strike reach and wrist continuity for paired control/standard clips."""
import argparse
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SOLVER = ROOT/'handoff-bundle/hand-solver'
sys.path.insert(0,str(SOLVER))
from calibrate import load_overlay
from keyboard import Keyboard
from rig import load_hands


def measure(motion, kb, hands):
    dt = motion['step']
    wrist_accel, seams, gaps = [], [], []
    for side, hand in hands.items():
        x = np.asarray(motion['hands'][side]['dofs'])
        assert np.isfinite(x).all()
        wrist_accel.extend(np.linalg.norm(np.diff(x[:,:3],axis=0,n=2),axis=1)/dt**2)
        for i in range(round(2/dt),len(x),round(2/dt)):
            seams.append(np.linalg.norm(x[i,:3]-x[i-1,:3])*1000)
        for c in motion['contacts']:
            if c['hand'] != side:
                continue
            i = int(np.clip(round((c['phases']['hold'][0]-motion['t0'])/dt),0,len(x)-1))
            f = c['finger']-1
            k = int(c['keyId'][3:])-21
            fk = hand.fk(x[i])
            pad = fk['p'][f,2]+hand.calib['tips'][f]@fk['R'][f,2].T
            col = motion['keys']['ids'].index(c['keyId'])
            rot,o = kb.frame(k,motion['keys']['anglesRad'][i][col])
            local = (pad-o)@rot
            gaps.append(1000*min(np.linalg.norm(local-np.clip(local,lo[k],hi[k]),axis=1).min()
                                 for lo,hi in ((kb.region_lo,kb.region_hi),(kb.region2_lo,kb.region2_hi))))
    return dict(wristAccelP95MS2=round(np.percentile(wrist_accel,95),3),strikeGapMaxMm=round(max(gaps,default=0),3),
                seamStepMm=round(max(seams,default=0),3))


if __name__ == '__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('prefix',nargs='+')
    args=parser.parse_args()
    kb=Keyboard()
    hands,*_=load_hands(kb.layout)
    load_overlay(hands)
    rows=[]
    for prefix in args.prefix:
        pair=[json.loads((SOLVER/'runs-generator/out-hthesia'/f'{prefix}-{v}.motion.json').read_bytes())
              for v in ('control','standard')]
        assert all(pair[0][k]==pair[1][k] for k in ('notes','contacts','keys','pedals','assignments'))
        before,after=[measure(m,kb,hands) for m in pair]
        assert after['wristAccelP95MS2'] <= before['wristAccelP95MS2']+.002
        assert after['strikeGapMaxMm'] <= before['strikeGapMaxMm']+.002
        rows.append(dict(clip=prefix,notes=len(pair[0]['notes']),before=before,after=after))
    (ROOT/'tasks/standard-anticipation-cross-song.json').write_text(json.dumps(rows,indent=2))
    print(rows)
