"""Reject stale/nonfinite checkpoint state and preserve saved adaptive samples/history."""
import importlib.util
import json
from pathlib import Path
import tempfile

import numpy as np

spec=importlib.util.spec_from_file_location('resume_qp',Path(__file__).with_name('resume-qp.py'))
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
with tempfile.TemporaryDirectory() as folder:
    path=Path(folder)/'state.npz';times=np.array([0.,.5,1.]);dofs=np.zeros((3,29))
    np.savez(path,times=times,dofs=dofs,extra=np.array([.25]),trace=json.dumps([{'iteration':4}]))
    state=module.read_checkpoint(path,times,dofs.shape)
    assert state['trace'][0]['iteration']==4 and np.array_equal(state['extra'],[.25])
    for bad_times,bad_dofs,bad_extra in [(times+.01,dofs,[.25]),(times,np.full_like(dofs,np.nan),[.25]),(times,dofs,[1.5])]:
        np.savez(path,times=bad_times,dofs=bad_dofs,extra=bad_extra,trace='[{}]')
        try:module.read_checkpoint(path,times,dofs.shape)
        except ValueError:pass
        else:raise AssertionError('invalid checkpoint accepted')
print('PASS: resume retains adaptive samples/history and rejects stale times, nonfinite DOFs and out-of-range samples')
