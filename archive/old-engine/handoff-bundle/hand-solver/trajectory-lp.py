"""Experimental lexicographic trajectory refinement using SciPy/HiGHS.

Tier one minimizes the worst linearized contact/safety violation. Tier two freezes
that optimum, then minimizes temporal differences and deviation from the input.
Nonlinear checks and dense motion reports remain authoritative. No production overwrite.
"""
import argparse
import copy
import json
from pathlib import Path
import time

import numpy as np
from scipy import sparse
from scipy.optimize import linprog

from calibrate import load_overlay
from fixtures import fixtures
from keyboard import Keyboard
from metrics import evaluate, THRESHOLDS
from rig import load_hands, NDOF
from run import classify_contacts, write
import run
import solver

HERE=Path(__file__).resolve().parent
UNIT=np.r_[np.full(3,.001),np.full(NDOF-3,np.pi/180)]
EARLY_WINDOW_S=THRESHOLDS['noteOnTimingMs']/1000-1/1920


def constraints(hs,x,t,with_jacobian=True):
    """A*dx <= b, in millimetres. dx uses native metre/radian DOFs."""
    near=hs.near_keys(x)
    ctx=hs.context(t,near,None,0)
    residual=hs.residual(x,ctx)
    derivative=hs.jacobian(x,ctx) if with_jacobian else np.zeros((len(residual),NDOF))
    rows=[]; bounds=[]
    def upper(j,value,limit):
        rows.append(j);bounds.append(limit-value)
    fk,tips,_,_=hs.geometry(x)
    axes=hs._axes(x,fk) if with_jacobian else None
    for f,(kind,event) in enumerate(ctx['states']):
        if kind!='contact':
            continue
        ki=event['key'];R,o=hs.kb.frame(ki,hs.s.key_angle(ki,t))
        lowest=int(np.argmin(tips[f]@R[:,1]))
        vertex,anchor=hs.anchors.get(event['id'],(lowest,None))
        point=tips[f][vertex]
        local=R.T@(point-o)
        J=R.T@hs._pj(axes,point,f,3)[0] if with_jacobian else np.zeros((3,NDOF))
        local[1]=((tips[f]-o)@R[:,1]).min()
        if with_jacobian:
            J[1]=R[:,1]@hs._pj(axes,tips[f][lowest],f,3)[0]
        if anchor is None:
            anchor=hs.kb.project(ki,local)
        lo=np.array([anchor[0]-.0005,hs.kb.region_lo[ki][1]-.0002,anchor[2]-.0005])
        hi=np.array([anchor[0]+.0005,hs.kb.region_lo[ki][1]+.0002,anchor[2]+.0005])
        release=float(solver.smoothstep((t-event['off'])/max(event['end']-event['off'],1e-6)))
        hi[1]+=solver.HOVER_M*release
        for j in range(3):
            # After note-off the finger can lift and travel; the anchor is a held-note constraint.
            if release>0 and j!=1:
                continue
            upper(J[j]*1000,local[j]*1000,hi[j]*1000)
            upper(-J[j]*1000,-local[j]*1000,-lo[j]*1000)
        if t<=event['on']-EARLY_WINDOW_S:
            # Keep the pad above the fully depressed surface until the allowed timing window.
            full_R,full_o=hs.kb.frame(ki,hs.kb.max_angle[ki])
            height=(tips[f]-full_o)@full_R[:,1]
            first=int(np.argmin(height))
            gradient=full_R[:,1]@hs._pj(axes,tips[f][first],f,3)[0] if with_jacobian else np.zeros(NDOF)
            upper(-gradient*1000,-height[first]*1000,-(hs.kb.region_lo[ki][1]+.00031)*1000)
    # Extract only safety rows from the shared residual/Jacobian, not natural-pose costs.
    offset=0;tip_offset=0
    scale=solver.W_COLL
    for f in range(5):
        target=ctx['target'].get(f)
        offset+=3+(2 if target is not None and target[0]=='contact' else 0)
        margin=ctx['margin_t'][tip_offset]
        upper(derivative[offset]/scale,residual[offset]/scale,(margin+.0004)*1000)
        # The virtual hover plane is a pose preference, not actual keyboard collision geometry.
        offset+=2;tip_offset+=hs.n_sub[f]
    count=len(hs.sph_r)
    limits=np.r_[(ctx['margin_s']+.0004)*1000,
                  np.full(count,(solver.CLEAR_M+.0004)*1000),
                  np.full(len(hs.ff_idx),(solver.FF_CLEAR_M+.0004)*1000)]
    for j,limit in enumerate(limits):
        upper(derivative[offset+j]/scale,residual[offset+j]/scale,limit)
    # The final checker uses the full tip cloud, so constrain its deepest point per nearby key too.
    for f,cloud in enumerate(tips):
        distances=hs.kb.signed_distance(cloud,np.zeros(len(cloud)),near,None,frames=ctx['frames'])
        if f in ctx['own']:
            distances[:,near==ctx['own'][f]]=np.inf
        for key_column in np.nonzero(distances.min(axis=0)<.0015)[0]:
            vertex=int(np.argmin(distances[:,key_column]));point=cloud[vertex]
            J=np.zeros(NDOF)
            if with_jacobian:
                gradient=hs.kb.sd_grad(point[None],near[[key_column]],ctx['frames'][0][[key_column]],ctx['frames'][1][[key_column]])[0]
                J=-gradient@hs._pj(axes,point,f,3)[0]*1000
            upper(J,-distances[vertex,key_column]*1000,.4)
    return np.asarray(rows),np.asarray(bounds)


def temporal_operator(count,order):
    coefficients={2:[1,-2,1],3:[-1,3,-3,1]}[order]
    T=sparse.diags([np.full(count-order,c,dtype=float) for c in coefficients],range(order+1),shape=(count-order,count))
    return sparse.kron(T,sparse.eye(NDOF),format='csr')


def two_tier(A,b,current,reference,lower,upper):
    """Solve feasibility first; temporal objectives cannot purchase extra violation."""
    n=len(current)
    hard=sparse.hstack([A,-np.ones((A.shape[0],1))],format='csr')
    bounds=list(zip(lower,upper))+[(0,None)]
    primary=linprog(np.r_[np.zeros(n),1.],A_ub=hard,b_ub=b,bounds=bounds,method='highs',options={'time_limit':30})
    if not primary.success:
        raise RuntimeError('primary LP: '+primary.message)
    count=n//NDOF
    D2=temporal_operator(count,2)
    D3=temporal_operator(count,3)
    D=sparse.vstack([D2,D3,sparse.eye(n)],format='csr')
    constant=np.r_[D2@current,D3@current,current-reference]
    m=D.shape[0]
    constraints_matrix=sparse.vstack([
        sparse.hstack([hard,sparse.csr_matrix((len(b),m))]),
        sparse.hstack([D,sparse.csr_matrix((m,1)),-sparse.eye(m)]),
        sparse.hstack([-D,sparse.csr_matrix((m,1)),-sparse.eye(m)])],format='csr')
    rhs=np.r_[b,-constant,constant]
    costs=np.r_[np.zeros(n+1),np.full(D2.shape[0],10.),np.full(D3.shape[0],25.),np.full(n,.02)]
    secondary=linprog(costs,A_ub=constraints_matrix,b_ub=rhs,
        bounds=list(zip(lower,upper))+[(0,float(primary.x[-1])+1e-5)]+[(0,None)]*m,
        method='highs',options={'time_limit':45})
    if not secondary.success:
        raise RuntimeError('secondary LP: '+secondary.message)
    assert secondary.x[n]<=primary.x[-1]+1.1e-5
    return secondary.x[:n],{'primaryViolationMm':float(primary.x[-1]),'secondaryCost':float(secondary.fun)}


def interpolated(X,times,t):
    i=int(np.clip(np.searchsorted(times,t)-1,0,len(times)-2))
    a=float(np.clip((t-times[i])/(times[i+1]-times[i]),0,1))
    return (1-a)*X[i]+a*X[i+1],i,a


def linearize(hs,times,X,extra):
    blocks=[];limits=[]
    for t,x in zip(times,X):
        A,b=constraints(hs,x,t);blocks.append(sparse.csr_matrix(A*UNIT));limits.append(b)
    matrices=[sparse.block_diag(blocks,format='csr')]
    for t in sorted(extra):
        x,i,a=interpolated(X,times,t)
        A,b=constraints(hs,x,t);A=sparse.csr_matrix(A*UNIT)
        matrices.append(sparse.hstack([sparse.csr_matrix((len(b),i*NDOF)),(1-a)*A,a*A,
            sparse.csr_matrix((len(b),(len(times)-i-2)*NDOF))],format='csr'))
        limits.append(b)
    return sparse.vstack(matrices,format='csr'),np.concatenate(limits)


def backtrack(hs,times,X,delta,extra,before):
    # Large temporal steps can cross a nonlinear collision boundary even when the linear step is feasible.
    for alpha in (1.,.5,.25,.125,.0625,.03125,.015625,.0078125):
        trial=X+alpha*delta
        check=np.r_[times,sorted(extra)]
        after=max(0,max(-constraints(hs,interpolated(trial,times,t)[0],t,False)[1].min() for t in check))
        if after<=max(.02,before*.995):
            return trial,float(after),True,alpha
    return X,before,False,alpha


def refine(hs,times,initial,iterations,checkpoint=None,resume=None,fixed_frames=1):
    X=initial.copy(); reference=(initial/UNIT).ravel()
    trace=[]
    extra={e[key] for events in hs.s.finger[hs.side].values() for e in events
        for key in ('touch','on','off','end') if times[0]<e[key]<times[-1] and np.min(np.abs(times-e[key]))>1e-8}
    # Enforce both sides of the contact/free mode switch; checking the boundary alone uses just one mode.
    extra.update(e[key]+offset for events in hs.s.finger[hs.side].values() for e in events
        for key in ('touch','end') for offset in (-1e-5,1e-5)
        if times[0]<e[key]+offset<times[-1])
    extra.update(e['on']-EARLY_WINDOW_S for events in hs.s.finger[hs.side].values() for e in events
        if times[0]<e['on']-EARLY_WINDOW_S<times[-1])
    if resume is not None:
        X=resume['dofs'].copy();trace=list(resume['trace']);extra.update(resume['extra'])
        if X.shape!=initial.shape or not np.isfinite(X).all() or np.any(X<hs.lo-1e-6) or np.any(X>hs.hi+1e-6):
            raise ValueError('checkpoint DOFs do not match current trajectory/bounds')
    first_iteration=trace[-1]['iteration']+1 if trace else 0
    for offset in range(iterations):
        iteration=first_iteration+offset
        started=time.perf_counter()
        A,b=linearize(hs,times,X,extra)
        before=float(max(0,-b.min()))
        trust=np.tile(np.r_[np.full(3,2.),np.full(NDOF-3,4.)],len(times))
        lo=np.maximum((hs.lo-X)/UNIT,-trust.reshape(X.shape)).ravel()
        hi=np.minimum((hs.hi-X)/UNIT,trust.reshape(X.shape)).ravel()
        # Keep endpoints anchored to the original pose; free motion between them can change.
        lo[:fixed_frames*NDOF]=hi[:fixed_frames*NDOF]=0;lo[-fixed_frames*NDOF:]=hi[-fixed_frames*NDOF:]=0
        delta,info=two_tier(A,b,(X/UNIT).ravel(),reference,lo,hi)
        delta=delta.reshape(X.shape)*UNIT
        X,after,accepted,alpha=backtrack(hs,times,X,delta,extra,before)
        dense=[]
        for t in np.arange(times[0],times[-1],1/480):
            value=max(0,float(-constraints(hs,interpolated(X,times,t)[0],t,False)[1].min()))
            dense.append((value,float(t)))
        added=[]
        for value,t in sorted(dense,reverse=True):
            if value<=.02:
                break
            if np.min(np.abs(np.r_[times,sorted(extra),added]-t))>1e-6:
                added.append(t)
                if len(added)==8:
                    break
        extra.update(added)
        trace.append({**info,'iteration':iteration,'beforeViolationMm':before,'afterViolationMm':float(after),
                      'accepted':accepted,'alpha':alpha,'seconds':time.perf_counter()-started,
                      'denseViolationMm':max(v for v,_ in dense),'addedConstraintTimes':added,'extraTimes':len(extra)})
        print(hs.side,json.dumps(trace[-1]),flush=True)
        if checkpoint is not None:
            checkpoint=Path(checkpoint);checkpoint.parent.mkdir(parents=True,exist_ok=True)
            pending=checkpoint.with_suffix('.pending.npz')
            np.savez_compressed(pending,times=times,dofs=X,trace=json.dumps(trace),extra=np.array(sorted(extra)))
            pending.replace(checkpoint)
        if not accepted and not added:
            break
    return X,trace


def main(names,iterations,output=None,experiment=None,source=None,revision='trajectory-lp-0.1'):
    kb=Keyboard();hands,*_=load_hands(kb.layout);overlay=load_overlay(hands)
    run.OUT=Path(output) if output is not None else HERE/'out-trajectory-lp'
    source=Path(source) if source is not None else HERE/'out'
    for name in names:
        start=time.perf_counter()
        original=json.loads((source/f'{name}.motion.json').read_text())
        assert original['metadata']['calibrationSources']==overlay['sources']
        motion=copy.deepcopy(original);fx=fixtures()[name]
        schedule=solver.Schedule(fx['notes'],motion['assignments'],kb)
        times=motion['t0']+motion['step']*np.arange(motion['frameCount'])
        frames={};trace={}
        for side,hand in hands.items():
            hs=solver.HandSolver(hand,kb,schedule,overlay)
            hs.anchors={k:(v,np.array(p)) for k,(v,p) in motion['hands'][side]['solveInfo'].get('anchors',{}).items()}
            frames[side]=np.array(motion['hands'][side]['dofs'])
            if hs.anchors:
                frames[side],trace[side]=refine(hs,times,frames[side],iterations,run.OUT/f'{name}-{side}.checkpoint.npz')
            ts,qs=zip(*(hand.local_quats(x) for x in frames[side]))
            motion['hands'][side]['dofs']=frames[side].tolist()
            motion['hands'][side]['forearmTranslationM']=np.array(ts).tolist()
            motion['hands'][side]['localRotations']=np.array(qs).reshape(len(times),-1).tolist()
        ctx={'schedule':schedule,'kb':kb,'hands':hands,'overlay':overlay,'dofFrames':frames}
        report=evaluate(motion,ctx,mesh=True)
        classify_contacts(motion,report,name=='unreachable' or fx.get('expectInfeasible'))
        motion.pop('_dofs',None)
        motion['metadata']['experiment']=experiment or 'Two-tier sequential linear trajectory program; contact/safety feasibility before temporal L1 acceleration/jerk'
        motion['metadata']['solverVersion']=revision
        motion['metadata']['trajectorySourceFolder']=str(source)
        motion['diagnostics']={k:report[k] for k in ('contactErrorMm','penetrationProxyMm','jointLimits','noteOnTimingMs','mesh','infeasibleNotes')}
        original_report=json.loads((HERE/'out'/f'{name}.report.json').read_text())
        for key in ('expect','solveWallS','notes','durationS'):report[key]=original_report[key]
        report['replayWallS']=time.perf_counter()-start
        report['trajectoryTrace']=trace
        write(name,report,motion)
        print('RESULT',name,json.dumps({'failed':[k for k,v in report['pass'].items() if not v],
            'contactMm':report['contactErrorMm']['max'],'slipMm':report['holdSlipMm'],
            'meshMm':report['mesh']['collision']['depthMm'],'seconds':report['replayWallS']}),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('names',nargs='*',default=['white-single'])
    parser.add_argument('--iterations',type=int,default=5)
    args=parser.parse_args()
    main(args.names,args.iterations)
