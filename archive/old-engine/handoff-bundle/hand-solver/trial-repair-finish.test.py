"""Restore a slightly infeasible smooth step without discarding its whole trajectory."""
import importlib.util
from pathlib import Path
import numpy as np
from scipy import sparse

spec=importlib.util.spec_from_file_location('finish',Path(__file__).with_name('trial-repair-finish.py'))
trial=importlib.util.module_from_spec(spec);spec.loader.exec_module(trial)
A=sparse.csr_matrix([[1.,0.]])
result,beta=trial.finish(A,np.array([0.]),np.array([.004,0.]),np.array([0.,1.]),np.array([1.,0.]),0.,np.full(2,-2.),np.full(2,2.))
assert 0<beta<1 and result[0]<=.002 and result[1]<1
same,beta=trial.finish(A,np.array([0.]),np.array([-.1,0.]),np.array([0.,1.]),np.array([1.,0.]),0.,np.full(2,-2.),np.full(2,2.))
assert beta==0 and np.allclose(same,[-.0000001,0.]),'existing repair-distance box must remain enforced'
print('PASS: smooth repair restored to existing tolerance without enlarging repair box')
