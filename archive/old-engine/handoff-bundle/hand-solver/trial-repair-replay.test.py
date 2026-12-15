"""Verify minimum convex blending and reject an invalid feasible endpoint."""
import importlib.util
from pathlib import Path
import numpy as np
from scipy import sparse

spec=importlib.util.spec_from_file_location('repair',Path(__file__).with_name('trial-repair-replay.py'))
trial=importlib.util.module_from_spec(spec);spec.loader.exec_module(trial)
A=sparse.csr_matrix([[1.,0.],[0.,1.]])
b=np.zeros(2);lo=np.full(2,-3.);hi=np.full(2,3.)
step,beta=trial.convex_repair(A,b,np.array([2.,1.]),np.array([-1.,-1.]),0.,lo,hi)
assert abs(beta-(2.-1e-4)/3.)<1e-10
assert np.max(A@step-b)<=1.00001e-4
same,beta=trial.convex_repair(A,b,np.array([-2.,-2.]),np.array([-1.,-1.]),0.,lo,hi)
assert beta==0 and np.array_equal(same,[-2.,-2.])
_,beta=trial.convex_repair(A,b,np.array([2.,1.]),np.array([1e-4,1e-4]),0.,lo,hi)
assert abs(beta-1)<1e-10
try:trial.convex_repair(A,b,np.array([2.,1.]),np.ones(2),0.,lo,hi)
except ValueError:pass
else:raise AssertionError('invalid primary must be rejected')
print('PASS: multi-row convex repair, unchanged feasible point, full fallback and invalid endpoint')
