"""Check priority freezing, temporal operators and physical contact linearization."""
import importlib.util
import json
from pathlib import Path
import numpy as np
from types import SimpleNamespace
from scipy import sparse

from calibrate import load_overlay
from fixtures import fixtures
from keyboard import Keyboard
from rig import load_hands,NDOF
import solver

HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('trajectory',HERE/'trajectory-lp.py')
trial=importlib.util.module_from_spec(spec)
spec.loader.exec_module(trial)
current=np.zeros((4,NDOF));current[1,0]=1;current[2,0]=-1
A=sparse.csr_matrix(([-1.],([0],[NDOF])),shape=(1,current.size))
lower=np.full(current.size,-2.);upper=np.full(current.size,2.)
lower[:NDOF]=upper[:NDOF]=0
lower[-NDOF:]=upper[-NDOF:]=0
step,info=trial.two_tier(A,np.array([-1.]),current.ravel(),current.ravel(),lower,upper)
assert info['primaryViolationMm']<1e-7
assert step[NDOF]>=1-1.1e-5, 'secondary smoothness purchased a hard violation'
linear=np.arange(6)[:,None]*np.ones((1,NDOF))
assert np.allclose(trial.temporal_operator(6,2)@linear.ravel(),0)
assert np.allclose(trial.temporal_operator(6,3)@(linear**2).ravel(),0)

kb=Keyboard();hands,*_=load_hands(kb.layout);overlay=load_overlay(hands)

# A nonlinear collision rejects the old 1/8 minimum but improves with a smaller step.
original_constraints=trial.constraints
try:
    trial.constraints=lambda hs,x,t,with_jacobian=True:(np.zeros((1,NDOF)),np.array([-(.04-.04*x[0]+x[0]**2)]))
    curve=np.zeros((2,NDOF));delta=np.zeros_like(curve);delta[:,0]=1
    changed,after,accepted,alpha=trial.backtrack(None,np.array([0.,1.]),curve,delta,set(),.04)
    assert accepted and alpha==.03125 and after<.04*.995
    assert np.allclose(changed[:,0],alpha)
    trial.constraints=lambda hs,x,t,with_jacobian=True:(np.zeros((1,NDOF)),np.array([-.04-x[0]**2]))
    changed,after,accepted,alpha=trial.backtrack(None,np.array([0.,1.]),curve,delta,set(),.04)
    assert not accepted and np.array_equal(changed,curve) and after==.04
finally:
    trial.constraints=original_constraints

original_two_tier=trial.two_tier;original_backtrack=trial.backtrack
try:
    trial.constraints=lambda hs,x,t,with_jacobian=True:(np.zeros((1,NDOF)),np.array([-.05 if abs(t-.5)<1e-9 else 0.]))
    trial.two_tier=lambda A,b,current,reference,lo,hi:(np.zeros_like(current),{})
    trial.backtrack=lambda hs,times,X,delta,extra,before:(X,before,False,.125)
    fake=SimpleNamespace(side='R',lo=np.full(NDOF,-1.),hi=np.full(NDOF,1.),s=SimpleNamespace(finger={'R':{1:[]}}))
    _,history=trial.refine(fake,np.array([0.,1.]),np.zeros((2,NDOF)),4)
    assert len(history)==2 and history[0]['addedConstraintTimes']==[.5]
    assert not history[-1]['addedConstraintTimes'],'retry only while rejected steps discover new constraints'
finally:
    trial.constraints=original_constraints;trial.two_tier=original_two_tier;trial.backtrack=original_backtrack

motion=json.loads((HERE/'out/white-single.motion.json').read_text())
schedule=solver.Schedule(fixtures()['white-single']['notes'],motion['assignments'],kb)
hs=solver.HandSolver(hands['R'],kb,schedule,overlay)
hs.anchors={n:(v,np.array(p)) for n,(v,p) in motion['hands']['R']['solveInfo']['anchors'].items()}
frame=int((.713-motion['t0'])/motion['step'])
x=np.array(motion['hands']['R']['dofs'][frame]);t=motion['t0']+frame*motion['step']
A,b=trial.constraints(hs,x,t)
d=trial.UNIT*np.random.default_rng(4).normal(size=NDOF)
eps=1e-3
numeric=(trial.constraints(hs,x+eps*d,t)[1]-trial.constraints(hs,x-eps*d,t)[1])/(2*eps)
assert np.allclose(numeric[:6],(-A@d)[:6],atol=1e-3)
assert np.isfinite(A).all() and np.isfinite(b).all()
assert np.array_equal(b,trial.constraints(hs,x,t,False)[1])
X=np.array([x,x+d*.01])
times=np.array([t,t+.01])
extra={t+.003}
global_A,global_b=trial.linearize(hs,times,X,extra)
direction=np.tile(d/trial.UNIT,2)
_,bp=trial.linearize(hs,times,X+eps*direction.reshape(2,NDOF)*trial.UNIT,extra)
_,bm=trial.linearize(hs,times,X-eps*direction.reshape(2,NDOF)*trial.UNIT,extra)
size=len(b)
contact_rows=np.r_[np.arange(6),size+np.arange(6),2*size+np.arange(6)]
assert np.allclose(((bp-bm)/(2*eps))[contact_rows],(-global_A@direction)[contact_rows],atol=1e-3)
event=schedule.finger['R'][1][0]
press_t=event['on']-.01
lowered=x.copy();lowered[1]-=.02
_,press_limits=trial.constraints(hs,lowered,press_t,False)
assert press_limits[6]<0, 'a pad already at key bottom before the timing window must be rejected'
release_t=(event['off']+event['end'])/2
_,release_limits=trial.constraints(hs,x,release_t,False)
R,o=kb.frame(event['key'],schedule.key_angle(event['key'],release_t))
cloud=hs.geometry(x)[1][0]
assert release_limits[0]>(kb.region_lo[event['key']][1]+.0002-((cloud-o)@R[:,1]).min())*1000, 'release must allow upward clearance after note-off'
print('PASS: contact priority survives temporal objective; temporal differences and physical contact derivatives match')
