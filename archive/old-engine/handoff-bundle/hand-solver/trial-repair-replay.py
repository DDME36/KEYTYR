"""Compare convex repair with captured QP/LP steps; no claim of nonlinear feasibility."""
import argparse
import importlib.util
import json
from pathlib import Path

import numpy as np
from scipy import sparse


def convex_repair(A,b,step,primary,optimum,lower,upper):
    if not all(np.isfinite(x).all() for x in [step,primary,b,lower,upper]):
        raise ValueError('nonfinite repair input')
    limit=b+optimum+1e-4
    if (A@primary-limit).max()>1e-8 or np.any(primary<lower-1e-8) or np.any(primary>upper+1e-8):
        raise ValueError('primary point is not a verified feasible endpoint')
    if np.any(step<lower-1e-8) or np.any(step>upper+1e-8):
        raise ValueError('candidate must first satisfy variable bounds')
    v=A@step-limit;w=A@primary-limit;bad=v>0
    beta=float(np.max(v[bad]/(v[bad]-w[bad]))) if bad.any() else 0.
    beta=min(1.,max(0.,beta))
    result=(1-beta)*step+beta*primary
    if (A@result-limit).max()>1e-7:
        raise ValueError('convex repair failed linear residual check')
    return result,beta


def main(folder):
    spec=importlib.util.spec_from_file_location('stage_metrics',Path(__file__).with_name('trial-stage-diagnostic.py'))
    diagnostic=importlib.util.module_from_spec(spec);spec.loader.exec_module(diagnostic)
    rows={}
    for file in folder.glob('*.problem.npz'):
        with np.load(file,allow_pickle=False) as saved:
            data={key:saved[key].copy() for key in saved.files}
        A=sparse.csr_matrix((data['A_data'],data['A_indices'],data['A_indptr']),shape=tuple(data['A_shape']))
        strict_step,strict_beta=convex_repair(A,data['b'],data['clippedStep'],data['primaryStep'],float(data['optimum']),data['lower'],data['upper'])
        needs_repair=max(0.,float((A@data['clippedStep']-data['b']).max()))>float(data['optimum'])+.002
        step,beta=(strict_step,strict_beta) if needs_repair else (data['clippedStep'],0.)
        fixture=file.name.rsplit('-',1)[0]
        source=json.loads((folder.parent/'out'/f'{fixture}.motion.json').read_text())
        def metric(delta):return diagnostic.stage_metrics(data['current']+delta,data['reference'],source['step'])
        rows[file.name]={'repairRequiredByExistingPolicy':needs_repair,'beta':beta,'linearViolationMm':max(0.,float((A@step-data['b']).max())),
            'hypotheticalStrictBlend':{'beta':strict_beta,'metrics':metric(strict_step)},
            'clippedQP':metric(data['clippedStep']),'convexRepair':metric(step),
            'savedRepair':metric(data['repairedStep']) if 'repairedStep' in data else None,
            'nonlinearChecked':False}
    (folder/'REPAIR-REPLAY.json').write_text(json.dumps(rows,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({'capturedProblems':len(rows),'output':str(folder/'REPAIR-REPLAY.json')}))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('folder',type=Path)
    main(parser.parse_args().folder)
