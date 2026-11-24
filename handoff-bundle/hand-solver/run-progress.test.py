"""Exercise seed checkpoint persistence without spending time in trajectory IK."""
import contextlib
import io
import json
import os
from pathlib import Path
import tempfile
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import numpy as np
import run

motion={'assignments':{'a':{'status':'unreachable','reason':'old result','finger':2},'b':{'status':'ok','finger':3}}}
report={'contactPerNote':{'a':{'maxErrMm':.4},'b':{'maxErrMm':3.}},'pass':{'contact':False}}
run.classify_contacts(motion,report,True)
assert report['infeasibleNotes']==['b'] and report['pass']['contact'] is True
assert motion['assignments']['a']=={'status':'ok','finger':2}
assert motion['assignments']['b']['status']=='unreachable'


def fake(name, fixture, mesh, parallel, seed):
    if seed == 1:
        # The first completed seed must already be durable before another finishes.
        import time
        deadline = time.monotonic()+5
        while not (run.OUT/f'{name}.report.json').exists() and time.monotonic()<deadline:
            time.sleep(.01)
        assert (run.OUT/f'{name}.report.json').exists()
    return {'score':float(2-seed), 'seed':seed, 'pass':{'check':np.bool_(True)}}, {'seed':seed}


with tempfile.TemporaryDirectory(prefix='piano-run-progress-') as folder:
    output = Path(folder)/'nested'/'results'
    capture = io.StringIO()
    with patch.object(run,'OUT',output), patch.object(run,'fixtures',return_value={'fixture':{}}), \
         patch.object(run,'ProcessPoolExecutor',ThreadPoolExecutor), patch.object(run,'run_one',fake), \
         patch.object(run,'fmt',side_effect=lambda r:{'score':r['score']}), \
         patch.dict(os.environ,{'HAND_SOLVER_SEEDS':'0,1','HAND_SOLVER_JOBS':'2'}), \
         contextlib.redirect_stdout(capture):
        run.main([])
    report = json.loads((output/'fixture.report.json').read_text())
    assert report['seed']==1 and report['seedProgress']=={'completed':2,'requested':2,'complete':True}
    assert report['pass']['check'] is True
    assert json.loads((output/'fixture.motion.json').read_text())['seed']==1
    assert json.loads((output/'summary.json').read_text())['env']['solverSettings']['knotHz']==run.solver.KNOT_HZ
    assert '1/2 complete' in capture.getvalue() and '2/2 complete' in capture.getvalue()
    assert not list(output.glob('*.tmp'))
print('PASS: per-seed durable checkpoint, best winner, progress, isolated output and NumPy serialization')
