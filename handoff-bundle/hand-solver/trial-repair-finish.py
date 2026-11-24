"""Finish approximate smooth repairs within the existing linear acceptance tolerance."""
import argparse
import importlib.util
import json
from pathlib import Path

import numpy as np
from scipy import sparse

HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('blend',HERE/'trial-repair-replay.py')
blend=importlib.util.module_from_spec(spec);spec.loader.exec_module(blend)
spec=importlib.util.spec_from_file_location('diagnostic',HERE/'trial-stage-diagnostic.py')
diagnostic=importlib.util.module_from_spec(spec);spec.loader.exec_module(diagnostic)


def finish(A,b,candidate,old,qp,optimum,lower,upper):
    radius=float(np.max(np.abs(old-qp)))
    lo=np.maximum(lower,qp-radius-1e-7);hi=np.minimum(upper,qp+radius+1e-7)
    candidate=np.clip(candidate,lo,hi)
    # Existing acceptance permits optimum+.002 mm; reserve .00001 mm for roundoff.
    repaired,beta=blend.convex_repair(A,b+.00189,candidate,old,optimum,lo,hi)
    assert np.isfinite(repaired).all()
    assert np.max(A@repaired-b)<=optimum+.002
    assert np.all(repaired>=lo-1e-8) and np.all(repaired<=hi+1e-8)
    return repaired,beta


def main(folder):
    rows={}
    for file in folder.glob('*.smooth-repair.npz'):
        stem=file.name.removesuffix('.smooth-repair.npz')
        with np.load(folder/(stem+'.problem.npz'),allow_pickle=False) as saved:data={k:saved[k].copy() for k in saved.files}
        with np.load(file,allow_pickle=False) as saved:candidate=saved['candidateStep'].copy()
        A=sparse.csr_matrix((data['A_data'],data['A_indices'],data['A_indptr']),shape=tuple(data['A_shape']))
        result,beta=finish(A,data['b'],candidate,data['repairedStep'],data['clippedStep'],float(data['optimum']),data['lower'],data['upper'])
        fixture=stem.removesuffix('-repair')
        motion=json.loads((folder.parent/'out'/f'{fixture}.motion.json').read_text())
        def metric(step):return diagnostic.stage_metrics(data['current']+step,data['reference'],motion['step'])
        old_metrics=metric(data['repairedStep']);new_metrics=metric(result)
        rows[fixture]={'betaTowardOldRepair':beta,'oldRepair':old_metrics,'finishedSmoothRepair':new_metrics,
            'linearViolationMm':max(0.,float((A@result-data['b']).max())),'primaryOptimumMm':float(data['optimum']),
            'costImproved':new_metrics['temporalCost']<old_metrics['temporalCost'],'nonlinearChecked':False,
            'scope':'Frozen subproblem, not a complete fixture trajectory or release candidate'}
        np.savez_compressed(folder/(stem+'.finished-repair.npz'),candidateStep=result)
    (folder/'FINISHED-REPAIR-ASSESSMENT.json').write_text(json.dumps(rows,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({k:{'beta':v['betaTowardOldRepair'],'costRatio':v['finishedSmoothRepair']['temporalCost']/v['oldRepair']['temporalCost'],'linearViolationMm':v['linearViolationMm']} for k,v in rows.items()}))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('folder',type=Path);main(parser.parse_args().folder)
