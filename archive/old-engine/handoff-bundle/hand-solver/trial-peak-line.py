from pathlib import Path
import numpy as np
from scipy import sparse
import importlib.util,json
root=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('smooth',root/'trial-smooth-repair.py'); m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)

def repair(d,c):
    if c.shape!=d["repairedStep"].shape or not np.isfinite(c).all():
        raise ValueError("candidate shape or values invalid")
    A=sparse.csr_matrix((d['A_data'],d['A_indices'],d['A_indptr']),shape=tuple(d['A_shape']))
    o=d['repairedStep']; direction=c-o; current=d['current']; alpha=float(d['alpha']); n=len(o)//m.diagnostic.core.NDOF
    D3=m.diagnostic.core.temporal_operator(n,3); D2=m.diagnostic.core.temporal_operator(n,2)
    radius=np.max(np.abs(o-d['clippedStep'])); lo=np.maximum(d['lower'],d['clippedStep']-radius-1e-7);hi=np.minimum(d['upper'],d['clippedStep']+radius+1e-7)
    c=np.clip(c,lo,hi); direction=c-o
    base=D3@(current+alpha*o); caps=np.tile(np.max(np.abs(base.reshape(-1,m.diagnostic.core.NDOF)),axis=0),n-3)
    B=sparse.vstack([A,sparse.eye(len(o)),-sparse.eye(len(o)),alpha*D3,-alpha*D3],format='csr')
    u=np.r_[d['b']+float(d['optimum'])+.00199,hi,-lo,caps-D3@current+1e-7,caps+D3@current+1e-7]
    slack=u-B@o; slope=B@direction
    assert slack.min()>-1e-7
    positive=slope>1e-12
    fraction=min(1.,max(0.,float(np.min(np.maximum(slack[positive],0)/slope[positive])))) if positive.any() else 1.
    T=10*(D2.T@D2)+100*(D3.T@D3); x=current+o
    linear=float(direction@(T@x+.01*(x-d['reference']))); quad=float(direction@(T@direction)+.01*(direction@direction))
    fraction=min(fraction,max(0.,-linear/quad)) if quad>0 else fraction
    result=o+fraction*direction
    assert np.max(B@result-u)<1e-7
    cost=lambda step:float((current+step)@T@(current+step)+.01*np.sum((current+step-d['reference'])**2))
    report={'fractionTowardCandidate':fraction,'oldCost':cost(o),'candidateCost':cost(result),'costReductionPercent':100*(1-cost(result)/cost(o)),'linearViolationMm':float(np.max(A@result-d['b'])),'peakExcessFrameUnits':float(np.max(np.abs(D3@(current+alpha*result))-caps)),'nonlinearChecked':False,'scope':'Feasible line search on frozen chord-mixed subproblem; no production integration'}
    return result,report

if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser();parser.add_argument('packet',type=Path);parser.add_argument('candidate',type=Path);args=parser.parse_args()
    with np.load(args.packet,allow_pickle=False) as z:d={k:z[k] for k in z.files}
    with np.load(args.candidate,allow_pickle=False) as z:c=z['candidateStep']
    result,report=repair(d,c)
    target=args.candidate.with_suffix('')
    Path(str(target)+'.peak-line.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    np.savez_compressed(str(target)+'.peak-line.npz',candidateStep=result)
    print(json.dumps(report))
