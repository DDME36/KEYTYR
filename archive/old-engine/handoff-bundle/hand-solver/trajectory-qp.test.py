"""Verify the QP cannot trade away first-tier contact feasibility for smoothness."""
import importlib.util
from pathlib import Path
import numpy as np
import subprocess
import sys
from scipy import sparse
from rig import NDOF

spec=importlib.util.spec_from_file_location('trajectory_qp',Path(__file__).with_name('trajectory-qp.py'))
trial=importlib.util.module_from_spec(spec)
spec.loader.exec_module(trial)
current=np.zeros((5,NDOF));current[1,0]=1;current[2,0]=-1
n=current.size
A=sparse.csr_matrix(([-1.],([0],[NDOF])),shape=(1,n))
lower=np.full(n,-2.);upper=np.full(n,2.)
lower[:NDOF]=upper[:NDOF]=0
lower[-NDOF:]=upper[-NDOF:]=0
step,info=trial.two_tier(A,np.array([-1.]),current.ravel(),current.ravel(),lower,upper)
assert info['primaryViolationMm']<1e-7
assert step[NDOF]>=1-.002
assert np.all(step>=lower-.002) and np.all(step<=upper+.002)
assert np.isfinite(step).all()
stages=[]
observed,observed_info=trial.two_tier(A,np.array([-1.]),current.ravel(),current.ravel(),lower,upper,
    diagnostic=lambda stage,data:stages.append((stage,data)))
assert [stage for stage,_ in stages]==['problem','qp','repaired']
assert np.allclose(step,observed,atol=1e-7),'diagnostic observer must not change the mathematical result'
assert np.allclose(stages[-1][1]['repairedStep'],observed)
assert stages[0][1]['A'].shape==A.shape and stages[0][1]['primaryStep'].shape==step.shape
scaled_step,scaled_info=trial.two_tier(A,np.array([-1.]),current.ravel(),current.ravel(),lower,upper,objective_scale=.001)
assert scaled_info['linearViolationMm']<=scaled_info['primaryViolationMm']+.002
assert np.allclose(step,scaled_step,atol=.002),'uniform scaling must preserve the converged test optimum'
assert abs(info['secondaryCost']-scaled_info['secondaryCost'])<.05
assert np.isfinite(scaled_info['qpDualResidualOriginalScale'])
high_step,high_info=trial.two_tier(A,np.array([-1.]),current.ravel(),current.ravel(),lower,upper,jerk_weight=1000)
assert high_info['primaryViolationMm']<1e-7 and high_step[NDOF]>=1-.002,'stronger temporal weighting must not buy extra contact violation'
script=Path(__file__).with_name('trajectory-qp.py')
for arguments,message in [(['white-single','--iterations','0'],'must be positive'),
                          (['white-single','--jerk-weight','nan'],'finite and positive'),
                          (['white-single','--objective-scale','0'],'finite and positive'),
                          (['white-single','--output',str(script.parent/'out')],'must be separate')]:
    check=subprocess.run([sys.executable,str(script),*arguments],capture_output=True,text=True)
    assert check.returncode==2 and message in check.stderr
print('PASS: temporal QP respects first-tier feasibility and finite bounded steps; status='+info['qpStatus'])
