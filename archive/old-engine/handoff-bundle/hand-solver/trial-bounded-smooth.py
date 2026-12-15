"""Isolated full-fixture trial of bounded smooth repair; original outputs are preserved."""
import importlib.util,json,sys,time,hashlib
from pathlib import Path
import numpy as np
HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('line',HERE/'trial-peak-line.py');line=importlib.util.module_from_spec(spec);spec.loader.exec_module(line)
smooth=line.m; diagnostic=smooth.diagnostic; qp=diagnostic.qp; core=qp.core

def no_jerk_regression(old,new,dt):
    a=diagnostic.stage_metrics(old,old,dt);b=diagnostic.stage_metrics(new,old,dt)
    return all(np.all(np.asarray(b[key])<=np.asarray(a[key])*(1+1e-6)+1e-5) for key in ('angularJerkP95PerDof','angularJerkMaxPerDof'))

def run(output,names,iterations):
    output.mkdir(parents=True,exist_ok=False)
    sources={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in [Path(__file__),HERE/'trajectory-qp.py',HERE/'trajectory-lp.py',HERE/'trial-peak-line.py',HERE/'trial-smooth-repair.py']}
    (output/'RUN-MANIFEST.json').write_text(json.dumps({'names':names,'iterations':iterations,'sourceHashes':sources,'source':'out','promotion':False},indent=2))
    for filename in sources:(output/filename).write_bytes((HERE/filename).read_bytes())
    original=core.backtrack; state={};info={}
    def observe(stage,data):
        if stage=='problem':state.clear()
        state.update(data)
    def solve(*args):
        nonlocal info
        delta,info=qp.two_tier(*args,diagnostic=observe)
        return delta,info
    def backtrack(hs,times,X,delta,extra,before):
        baseline=original(hs,times,X,delta,extra,before)
        info['boundedSmoothRepair']={'attempted':False}
        if not baseline[2] or state.get('repairDistance',0)<=0:return baseline
        started=time.perf_counter();alpha=baseline[3];state['alpha']=alpha
        candidate,report=smooth.smooth_repair(state['A'],state['b'],state['current'],state['reference'],state['clippedStep'],state['repairedStep'],state['optimum'],state['lower'],state['upper'],time_limit=120)
        details={'attempted':True,'smooth':report,'accepted':False};info['boundedSmoothRepair']=details
        if candidate is None or not np.isfinite(candidate).all():return baseline
        A=state['A'].tocsr();packet={**state,'A_data':A.data,'A_indices':A.indices,'A_indptr':A.indptr,'A_shape':A.shape}
        repaired,linear=line.repair(packet,candidate);details['line']=linear
        trial=X+alpha*repaired.reshape(X.shape)*core.UNIT
        if not no_jerk_regression(baseline[0]/core.UNIT,trial/core.UNIT,float(times[1]-times[0])):
            details['rejection']='per-joint jerk';return baseline
        samples=np.unique(np.r_[times,sorted(extra),np.arange(times[0],times[-1],1/480)])
        after=max(0.,max(float(-core.constraints(hs,core.interpolated(trial,times,t)[0],t,False)[1].min()) for t in samples))
        details.update(seconds=time.perf_counter()-started,denseViolationMm=after)
        if after>max(.02,before*.995):details['rejection']='nonlinear gate';return baseline
        if linear['costReductionPercent']<=0:details['rejection']='no cost improvement';return baseline
        details['accepted']=True
        return trial,after,True,alpha
    core.two_tier=solve;core.backtrack=backtrack
    for name in names:
        print('START',name,flush=True)
        try:core.main([name],iterations,output,'Bounded smooth restoration with per-joint peak/p95 and dense nonlinear guards',revision='bounded-smooth-experiment-1')
        except RuntimeError as error:
            (output/(name+'.failure.json')).write_text(json.dumps({'fixture':name,'error':str(error)}));print('FAILED',name,str(error),flush=True)
    print('ALL_ATTEMPTED',flush=True)

if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True);parser.add_argument('--iterations',type=int,default=10);args=parser.parse_args()
    a=np.zeros((5,core.NDOF));assert no_jerk_regression(a,a,1)
    b=a.copy();b[2,3]=1;assert not no_jerk_regression(a,b,1)
    run(args.output,list(core.fixtures()),args.iterations)
