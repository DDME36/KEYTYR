"""Offline temporal tie-break inside the existing minimum-distance repair box."""
import argparse
import importlib.util
import json
from pathlib import Path
import time

import numpy as np
import osqp
from scipy import sparse

spec=importlib.util.spec_from_file_location('diagnostic',Path(__file__).with_name('trial-stage-diagnostic.py'))
diagnostic=importlib.util.module_from_spec(spec);spec.loader.exec_module(diagnostic)


def smooth_repair(A,b,current,reference,qp_step,old_repair,optimum,lower,upper,time_limit=120,peak_alpha=None):
    radius=float(np.max(np.abs(old_repair-qp_step)))
    lo=np.maximum(lower,qp_step-radius-1e-7)
    hi=np.minimum(upper,qp_step+radius+1e-7)
    if np.any(lo>hi) or max(0.,float((A@old_repair-b).max()))>optimum+.002:
        raise ValueError('existing repair is not a valid starting point')
    D2=diagnostic.core.temporal_operator(len(current)//diagnostic.core.NDOF,2)
    D3=diagnostic.core.temporal_operator(len(current)//diagnostic.core.NDOF,3)
    temporal=10*(D2.T@D2)+100*(D3.T@D3)
    H=2*(temporal+.01*sparse.eye(len(current)))
    q=2*(temporal@current+.01*(current-reference))
    matrix=sparse.vstack([A,sparse.eye(len(current))],format='csc')
    lows=np.r_[np.full(len(b),-np.inf),lo];highs=np.r_[b+optimum+1e-4,hi]
    if peak_alpha is not None:
        if not 0<peak_alpha<=1:raise ValueError('invalid accepted alpha')
        baseline=D3@(current+peak_alpha*old_repair)
        caps=np.tile(np.max(np.abs(baseline.reshape(-1,diagnostic.core.NDOF)),axis=0),len(baseline)//diagnostic.core.NDOF)
        constant=D3@current
        matrix=sparse.vstack([matrix,peak_alpha*D3],format='csc')
        lows=np.r_[lows,-caps-constant];highs=np.r_[highs,caps-constant]
    problem=osqp.OSQP()
    problem.setup(P=sparse.triu(H,format='csc'),q=q,A=matrix,
        l=lows,u=highs,
        verbose=False,eps_abs=1e-5,eps_rel=1e-5,max_iter=100000,
        adaptive_rho_interval=50,polishing=True,time_limit=time_limit)
    problem.warm_start(x=old_repair)
    result=problem.solve(raise_error=False)
    candidate=result.x
    finite=candidate is not None and np.isfinite(candidate).all()
    violation=max(0.,float((A@candidate-b).max())) if finite else None
    bound_error=max(0.,float((lo-candidate).max()),float((candidate-hi).max())) if finite else None
    def cost(step):
        x=current+step
        return float(x@temporal@x+.01*np.sum((x-reference)**2))
    old_cost=cost(old_repair);new_cost=cost(candidate) if finite else None
    accepted=bool(finite and violation<=optimum+.002 and bound_error<=.002 and new_cost<=old_cost+1e-5)
    peak_excess=None
    if peak_alpha is not None and finite:
        peak_excess=max(0.,float((np.abs(D3@(current+peak_alpha*candidate))-caps).max()))
        accepted=accepted and peak_excess<=1e-7
    return candidate,{'qpStatus':result.info.status,'iterations':int(result.info.iter),
        'oldRepairRadius':radius,'linearViolationMm':violation,'boundErrorScaled':bound_error,
        'oldCost':old_cost,'candidateCost':new_cost,'acceptedForLinearReplay':accepted,
        'peakAlpha':peak_alpha,'peakExcessFrameUnits':peak_excess,
        'nonlinearChecked':False,'timeLimitS':time_limit,'primalResidual':float(result.info.prim_res),
        'dualResidual':float(result.info.dual_res)}


def main(file,peak_guard=False):
    with np.load(file,allow_pickle=False) as saved:data={k:saved[k].copy() for k in saved.files}
    A=sparse.csr_matrix((data['A_data'],data['A_indices'],data['A_indptr']),shape=tuple(data['A_shape']))
    if 'repairedStep' not in data:raise ValueError('no completed reference repair in this packet')
    started=time.perf_counter()
    candidate,report=smooth_repair(A,data['b'],data['current'],data['reference'],data['clippedStep'],
        data['repairedStep'],float(data['optimum']),data['lower'],data['upper'],
        peak_alpha=float(data['alpha']) if peak_guard else None)
    report.update(seconds=time.perf_counter()-started,packet=str(file),scope='Offline tie-break only; no corpus integration or motion approval')
    target=file.with_name(file.name.removesuffix('.problem.npz')+('.peak-repair' if peak_guard else '.smooth-repair'))
    if candidate is not None:np.savez_compressed(str(target)+'.npz',candidateStep=candidate)
    Path(str(target)+'.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(report),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('packet',type=Path)
    parser.add_argument('--peak-guard',action='store_true');args=parser.parse_args();main(args.packet,args.peak_guard)
