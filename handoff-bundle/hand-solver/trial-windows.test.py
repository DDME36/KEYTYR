"""Check local problem selection and reject collision growth between sampled endpoints."""
import importlib.util
import json
from pathlib import Path

import numpy as np

HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('window_trial',HERE/'trial-windows.py')
trial=importlib.util.module_from_spec(spec);spec.loader.exec_module(trial)
motion=json.loads((HERE/'out-trajectory-qp-resumed/chord-shapes.motion.json').read_text())
report=json.loads((HERE/'out-trajectory-qp-resumed/chord-shapes.report.json').read_text())
windows=trial.problem_windows(report,motion)
assert windows and any(start<=.40717<=end for _,start,end in windows)
on=next(c['phases']['press'][1] for c in motion['contacts'] if c['noteId']=='ch-61')
assert any(start<=on<=end for _,start,end in windows)
for onset,start,end in windows:
    group=[c for c in motion['contacts'] if c['hand']=='R' and abs(c['phases']['press'][1]-onset)<1e-6]
    assert start<min(c['phases']['press'][0] for c in group)
    assert end>max(c['phases']['release'][1] for c in group),'window must contain the entire contact interval'
old_constraints=trial.core.constraints
try:
    trial.core.constraints=lambda hs,x,t,with_jacobian=True:(np.zeros((1,29)),np.array([-t*(1-t)*x[0]]))
    X=np.zeros((2,29));delta=np.zeros_like(X);delta[:,0]=1
    changed,after,accepted,alpha=trial.dense_backtrack(None,np.array([0.,1.]),X,delta,set(),0)
    assert accepted and alpha<=.0625 and after<=.02
finally:
    trial.core.constraints=old_constraints
print('PASS: failed timing/collision spans selected; dense line search rejects an endpoint-safe interior collision')
