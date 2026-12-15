"""Lexicographic trajectory trial: feasibility LP followed by a sparse temporal QP."""
import argparse
from functools import partial
import importlib.util
import json
from pathlib import Path
import time

import numpy as np
import osqp
from scipy import sparse
from scipy.optimize import linprog

HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('trajectory_core',HERE/'trajectory-lp.py')
core=importlib.util.module_from_spec(spec)
spec.loader.exec_module(core)


def two_tier(A,b,current,reference,lower,upper,qp_time_limit=20,repair_time_limit=30,jerk_weight=100,objective_scale=1,diagnostic=None):
    if not np.isfinite(objective_scale) or objective_scale<=0:
        raise ValueError('objective_scale must be finite and positive')
    n=len(current)
    hard=sparse.hstack([A,-np.ones((A.shape[0],1))],format='csr')
    primary=linprog(np.r_[np.zeros(n),1.],A_ub=hard,b_ub=b,
        bounds=list(zip(lower,upper))+[(0,None)],method='highs',options={'time_limit':30})
    if not primary.success:
        raise RuntimeError('primary feasibility LP: '+primary.message)
    D2=core.temporal_operator(n//core.NDOF,2)
    D3=core.temporal_operator(n//core.NDOF,3)
    temporal=10*(D2.T@D2)+jerk_weight*(D3.T@D3)
    H=2*(temporal+.01*sparse.eye(n))
    q=2*(temporal@current+.01*(current-reference))
    optimum=max(0,float(primary.x[-1]))
    if diagnostic is not None:
        diagnostic('problem',dict(A=A,b=b,current=current,reference=reference,lower=lower,upper=upper,
            primaryStep=primary.x[:n],optimum=optimum,jerkWeight=jerk_weight,objectiveScale=objective_scale))
    matrix=sparse.vstack([A,sparse.eye(n)],format='csc')
    lo=np.r_[np.full(len(b),-np.inf),lower]
    hi=np.r_[b+optimum+1e-4,upper]
    problem=osqp.OSQP()
    # Positive uniform scaling preserves the exact optimum; finite solver tolerances can still change the result.
    problem.setup(P=objective_scale*sparse.triu(H,format='csc'),q=objective_scale*q,A=matrix,l=lo,u=hi,verbose=False,
        eps_abs=1e-5,eps_rel=1e-5,max_iter=20000,adaptive_rho_interval=50,
        polishing=True,time_limit=qp_time_limit)
    # The feasibility LP may return an arbitrary trust-box vertex; zero delta starts from the current curve.
    problem.warm_start(x=np.zeros(n))
    result=problem.solve(raise_error=False)
    if result.x is None or not np.isfinite(result.x).all():
        raise RuntimeError('temporal QP: '+result.info.status)
    step=np.clip(result.x,lower,upper)
    if diagnostic is not None:
        diagnostic('qp',dict(rawStep=result.x.copy(),clippedStep=step.copy(),qpStatus=result.info.status))
    repair_distance=0.
    if max(0,float((A@step-b).max()))>optimum+.002:
        # Repair residual feasibility without restarting the temporal solve: nearest scaled L-infinity step.
        I=sparse.eye(n,format='csr');minus_one=-np.ones((n,1))
        repair_matrix=sparse.vstack([sparse.hstack([A,sparse.csr_matrix((len(b),1))]),
            sparse.hstack([I,minus_one]),sparse.hstack([-I,minus_one])],format='csr')
        repair=linprog(np.r_[np.zeros(n),1.],A_ub=repair_matrix,
            b_ub=np.r_[b+optimum+1e-4,step,-step],bounds=list(zip(lower,upper))+[(0,None)],
            method='highs',options={'time_limit':repair_time_limit})
        if not repair.success:
            raise RuntimeError('QP feasibility repair: '+repair.message)
        step=repair.x[:n];repair_distance=float(repair.x[-1])
    if diagnostic is not None:
        diagnostic('repaired',dict(repairedStep=step.copy(),repairDistance=repair_distance))
    bound_error=max(0,float((lower-step).max()),float((step-upper).max()))
    violation=max(0,float((A@step-b).max()))
    if violation>optimum+.002 or bound_error>.002:
        raise RuntimeError(f'temporal QP infeasible result: {result.info.status}, violation={violation}, bounds={bound_error}')
    return step,{'primaryViolationMm':optimum,'secondaryCost':float(result.info.obj_val)/objective_scale,
        'objectiveScale':objective_scale,'qpPrimalResidual':float(result.info.prim_res),
        'qpDualResidualOriginalScale':float(result.info.dual_res)/objective_scale,
        'qpStatus':result.info.status,'qpIterations':int(result.info.iter),
        'linearViolationMm':violation,'boundErrorScaled':bound_error,'feasibilityRepairScaled':repair_distance}


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('names',nargs='*')
    parser.add_argument('--all',action='store_true',help='evaluate every saved fixture')
    parser.add_argument('--iterations',type=int,default=5)
    parser.add_argument('--jerk-weight',type=float,default=100,help='temporal jerk weight; evaluate all fixtures before adopting a change')
    parser.add_argument('--objective-scale',type=float,default=1,help='uniform positive QP objective scaling; experimental numerical conditioning')
    parser.add_argument('--source',type=Path,help='resume from an existing motion folder; default: production out/')
    parser.add_argument('--output',type=Path,help='isolated output folder; default: out-trajectory-qp/')
    args=parser.parse_args()
    if args.iterations<1:
        parser.error('--iterations must be positive')
    if not np.isfinite(args.jerk_weight) or args.jerk_weight<=0:
        parser.error('--jerk-weight must be finite and positive')
    if not np.isfinite(args.objective_scale) or args.objective_scale<=0:
        parser.error('--objective-scale must be finite and positive')
    if args.all and args.names:
        parser.error('choose --all or explicit fixture names')
    names=list(core.fixtures()) if args.all else args.names or ['white-single']
    unknown=set(names)-set(core.fixtures())
    if unknown:
        parser.error('unknown fixtures: '+', '.join(sorted(unknown)))
    output=args.output or HERE/'out-trajectory-qp'
    if output.resolve()==(HERE/'out').resolve() or output.resolve()==(args.source or HERE/'out').resolve():
        parser.error('experimental output must be separate from production and source motions')
    core.two_tier=partial(two_tier,jerk_weight=args.jerk_weight,objective_scale=args.objective_scale)
    revision=f'trajectory-qp-0.9-j{args.jerk_weight:g}-s{args.objective_scale:g}'
    failed=[]
    for name in names:
        started=time.perf_counter()
        print('START',name,'jerkWeight',args.jerk_weight,'objectiveScale',args.objective_scale,flush=True)
        try:
            core.main([name],args.iterations,output,
                f'Two-tier trajectory: contact/safety feasibility LP then temporal QP; jerkWeight={args.jerk_weight:g}; objectiveScale={args.objective_scale:g}; OSQP '+osqp.__version__,
                args.source,revision=revision)
        except RuntimeError as error:
            output.mkdir(parents=True,exist_ok=True)
            (output/f'{name}.failure.json').write_text(json.dumps({'fixture':name,'error':str(error),
                'seconds':time.perf_counter()-started,'source':str(args.source or HERE/'out'),
                'revision':revision,'checkpoint':'inspect matching .checkpoint.npz if present'},indent=2))
            print('FAILED',name,str(error),flush=True);failed.append(name)
    if failed:
        raise SystemExit(1)
