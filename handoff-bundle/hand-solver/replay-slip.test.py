"""Check point Jacobians and contact correction against real v7 calibration."""
import importlib.util
import json
from pathlib import Path
import numpy as np

from calibrate import load_overlay
from fixtures import fixtures
from keyboard import Keyboard
from rig import load_hands
import solver

HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('replay',HERE/'replay-slip.py')
replay=importlib.util.module_from_spec(spec)
spec.loader.exec_module(replay)
kb=Keyboard()
hands,*_=load_hands(kb.layout)
overlay=load_overlay(hands)
motion=json.loads((HERE/'out/left-hand.motion.json').read_text())
schedule=solver.Schedule(fixtures()['left-hand']['notes'],motion['assignments'],kb)
for side in ('L','R'):
    hs=solver.HandSolver(hands[side],kb,schedule,overlay)
    for frame in np.array(motion['hands'][side]['dofs'])[::50]:
        fk=hs.h.fk(frame)
        for f in range(5):
            vertex=hs.tips[f][0]
            def point(x):
                k=hs.h.fk(x)
                return k['p'][f,2]+k['R'][f,2]@vertex
            p=point(frame)
            analytic=hs._pj(hs._axes(frame,fk),p,f,3)[0]
            cols=[8+f,13+3*f,14+3*f,15+3*f]+([28] if f==0 else [])
            for col in cols:
                plus=frame.copy();minus=frame.copy()
                plus[col]+=1e-6;minus[col]-=1e-6
                assert np.allclose(analytic[:,col],(point(plus)-point(minus))/2e-6,atol=1e-7)
print('PASS: analytic contact-point Jacobian matches finite differences, both hands and all fingers')

class CollisionFixture:
    def evaluate(self,x,t):
        return {'proxyPen':(.002*x[0]**2,None),'tipPen':(0,None),'fingerPen':(0,None),'bodyPen':0}

base=np.zeros((3,2))
candidate=np.array([[1.,0.],[1.,0.],[0.,0.]])
safe=replay.guard_intervals(CollisionFixture(),np.array([0.,.5,1.]),base,candidate)
for x in np.linspace(safe[0],safe[1],41):
    assert .002*x[0]**2<=.0004+1e-8
assert np.array_equal(replay.guard_intervals(CollisionFixture(),np.array([0.,.5,1.]),base,base),base)
print('PASS: interval guard backs off unsafe corrections and preserves an unchanged baseline')
