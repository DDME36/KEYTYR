"""Check that reported stage costs measure actual curves, including repair damage."""
import importlib.util
from pathlib import Path
import numpy as np

spec=importlib.util.spec_from_file_location('diagnostic',Path(__file__).with_name('trial-stage-diagnostic.py'))
trial=importlib.util.module_from_spec(spec);spec.loader.exec_module(trial)
x=np.zeros((8,trial.core.NDOF));reference=x.copy()
quiet=trial.stage_metrics(x,reference,.01)
x[3,6]=1
rough=trial.stage_metrics(x,reference,.01)
expected=10*np.sum(np.diff(x,n=2,axis=0)**2)+100*np.sum(np.diff(x,n=3,axis=0)**2)+.01*np.sum(x*x)
assert abs(rough['temporalCost']-expected)<1e-9
assert quiet['temporalCost']==0 and rough['temporalCost']>0
assert rough['angularJerkMaxPerDof'][3]>0
assert len(rough['costPerDof'])==29
assert np.allclose(x[3,6],1),'metrics must not mutate the trajectory'
print('PASS: stage costs include all DOFs and expose a post-repair wrist spike')
