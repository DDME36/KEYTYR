"""A temporal tie-break removes free-coordinate chatter without enlarging repair radius."""
import importlib.util
from pathlib import Path
import numpy as np
from scipy import sparse

spec=importlib.util.spec_from_file_location('repair',Path(__file__).with_name('trial-smooth-repair.py'))
trial=importlib.util.module_from_spec(spec);spec.loader.exec_module(trial)
n=5*trial.diagnostic.core.NDOF
current=np.zeros(n);qp=np.zeros(n);old=np.zeros(n)
old[trial.diagnostic.core.NDOF]=1
old[2*trial.diagnostic.core.NDOF+6]=.8
A=sparse.csr_matrix(([-1.],([0],[trial.diagnostic.core.NDOF])),shape=(1,n))
candidate,report=trial.smooth_repair(A,np.array([-1.]),current,current,qp,old,0.,np.full(n,-2.),np.full(n,2.),time_limit=5)
assert report['acceptedForLinearReplay']
assert report['candidateCost']<report['oldCost']
assert candidate[trial.diagnostic.core.NDOF]>=1-.002
assert np.max(np.abs(candidate-qp))<=report['oldRepairRadius']+.002
print('PASS: smooth tie-break improves temporal cost and retains feasibility/repair radius')

protected,guard=trial.smooth_repair(A,np.array([-1.]),current,current,qp,old,0.,np.full(n,-2.),np.full(n,2.),time_limit=5,peak_alpha=.5)
assert guard['acceptedForLinearReplay'] and guard['peakExcessFrameUnits']<=1e-7
print('PASS: accepted-alpha peak guard preserves existing per-DOF jerk ceilings')
