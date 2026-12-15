"""Measure finger splay, wrist descent, and actual pad travel with consistent event windows."""
import argparse
import json
from pathlib import Path
import sys
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'handoff-bundle/hand-solver'))
from keyboard import Keyboard
from rig import load_hands
from calibrate import load_overlay


def measure(motion,hands,kb):
    times=motion['t0']+np.arange(motion['frameCount'])*motion['step']
    angles=np.array(motion['keys']['anglesRad'])
    columns={key:j for j,key in enumerate(motion['keys']['ids'])}
    result={}
    for side,h in hands.items():
        hand=motion['hands'][side]
        poses=np.array(hand['dofs'])
        free=np.ones((len(times),5),bool)
        rows=[]
        for c in motion['contacts']:
            if c['hand']!=side:continue
            f=c['finger']-1
            press,on=c['phases']['press']
            _,off=c['phases']['hold']
            free[(times>=press-.065)&(times<=c['phases']['release'][1]+.07),f]=False
            if not times[0]<=press<on<=times[-1]:continue
            key=c['keyId'];ki=kb.index(int(key[3:]));col=columns[key]
            v,_=hand['solveInfo']['anchors'][c['noteId']]
            pad=h.calib['tips'][f][v]
            def contact(t):
                j=int(np.clip(np.searchsorted(times,t)-1,0,len(times)-2))
                u=(t-times[j])/(times[j+1]-times[j])
                fk=h.fk(poses[j]+u*(poses[j+1]-poses[j]))
                tip=fk['p'][f,2]+fk['R'][f,2]@pad
                R,o=kb.frame(ki,np.interp(t,times,angles[:,col]))
                return tip,R.T@(tip-o)
            tip,local=contact(on)
            pre=contact(press)[0]
            held=np.unique(np.r_[on,times[(times>on)&(times<off)],min(off,times[-1])])
            trace=np.array([contact(t)[1] for t in held])
            slip=np.linalg.norm((trace-local)[:,[0,2]],axis=1).max()*1000
            window=(times>=on-.15)&(times<=on)
            rows.append(dict(note=c['noteId'],pitch=ki+21,on=on,finger=f+1,
                             wristDropMm=float(max(0,poses[window,1].max()-np.interp(on,times,poses[:,1]))*1000),
                             padDropMm=float((pre[1]-tip[1])*1000),holdSlipMm=float(slip),
                             strikeGapMm=float(np.linalg.norm(local-kb.project(ki,local))*1000)))
        result[side]=dict(freeSplayP95Deg={str(f+1):float(np.percentile(np.abs(np.rad2deg(poses[free[:,f],8+f])),95))
                                         for f in (1,4) if free[:,f].any()},notes=rows)
    return result


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('fixtures',nargs='+');args=parser.parse_args()
    kb=Keyboard();hands,*_=load_hands(kb.layout,'v8');load_overlay(hands)
    data={}
    for fixture in args.fixtures:
        if Path(fixture).name!=fixture:raise ValueError('Invalid fixture')
        path=ROOT/'handoff-bundle/hand-solver/runs-generator/out-hthesia'/(fixture+'.motion.json')
        motion=json.loads(path.read_text())
        assert motion['metadata']['rigRevision']=='blender-hands-v8'
        data[fixture]=measure(motion,hands,kb)
    (ROOT/'tasks/gesture-review.json').write_text(json.dumps(data,indent=2))
    for name,m in data.items():
        print(name,m['R']['freeSplayP95Deg'])
        print([(r['pitch'],r['finger'],round(r['wristDropMm'],1),round(r['padDropMm'],1),round(r['strikeGapMm'],1)) for r in m['R']['notes'] if 194.27<r['on']<194.30])
