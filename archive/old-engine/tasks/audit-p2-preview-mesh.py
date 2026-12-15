"""Audit actual skin against baked key motion on a chosen P2 preview window.

This sampled audit deliberately uses the artifact's key angles and physical contacts,
not a newly generated Schedule that would erase the repeated-key experiment.
"""
import argparse
import json
import sys
import time
from pathlib import Path
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'handoff-bundle/hand-solver'))
from keyboard import Keyboard
from rig import load_hands
from metrics import mesh_check


class BakedSchedule:
    def __init__(self,motion):
        self.motion=motion
        self.key_events={}
        self.time=motion['t0']+np.arange(motion['frameCount'])*motion['step']
        self.columns={int(key[3:])-21:i for i,key in enumerate(motion['keys']['ids'])}
        self.values=np.array(motion['keys']['anglesRad'])

    def angles(self,indices,t):
        return np.array([np.interp(t,self.time,self.values[:,self.columns[int(i)]]) if int(i) in self.columns else 0 for i in indices])

    def finger_state(self,side,finger,t):
        for c in self.motion['contacts']:
            if c['hand']==side and c['finger']==finger and c['phases']['press'][0]<=t<=c['phases']['release'][1]:
                return 'contact',{'key':int(c['keyId'][3:])-21}
        return 'free',{}


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('stem')
    parser.add_argument('--hz',type=float,default=30)
    parser.add_argument('--rig', choices=('v7', 'v8'), default='v7')
    args=parser.parse_args()
    if not 1<=args.hz<=480 or Path(args.stem).name!=args.stem:raise ValueError('Invalid audit arguments')
    folder=ROOT/'handoff-bundle/hand-solver/runs-generator/out-hthesia'
    kb=Keyboard();hands,*_=load_hands(kb.layout,args.rig)
    results={}
    for variant in ('baseline','trial'):
        motion=json.loads((folder/(args.stem+'-'+variant+'.motion.json')).read_text())
        motion['_dofs']={side:np.asarray(hand['dofs']) for side,hand in motion['hands'].items()}
        schedule=BakedSchedule(motion)
        started=time.perf_counter()
        results[variant]=mesh_check(motion,{'schedule':schedule,'kb':kb,'hands':hands},None,1/args.hz)
        results[variant]['wallSeconds']=time.perf_counter()-started
        results[variant]['sampleHz']=args.hz
        results[variant]['evaluatedRig']=hands['R'].manifest['revision']
        print(variant,json.dumps(results[variant]),flush=True)
    (ROOT/'tasks'/(args.stem+('-v8' if args.rig=='v8' else '')+'-mesh.json')).write_text(json.dumps(results,indent=2))
