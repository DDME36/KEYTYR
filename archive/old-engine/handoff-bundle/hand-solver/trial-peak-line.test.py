import importlib.util
from pathlib import Path
import numpy as np
root=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('line',root/'trial-peak-line.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
with np.load(root/'out-stage-diagnostic-v1/chord-mixed-repair.problem.npz',allow_pickle=False) as z:d={k:z[k] for k in z.files}
old=d['repairedStep'];result,report=m.repair(d,old.copy())
assert np.array_equal(result,old) and report['costReductionPercent']==0
invalid=old.copy();invalid[0]=np.nan
try:m.repair(d,invalid)
except ValueError:pass
else:raise AssertionError('nonfinite candidate accepted')
print('PASS: unchanged feasible reference preserved; invalid candidate rejected')
