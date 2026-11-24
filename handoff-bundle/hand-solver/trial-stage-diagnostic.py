"""Measure unchanged QP stages on all fixtures; save replayable difficult subproblems."""
import argparse
from collections import Counter
from functools import partial
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time

import numpy as np

HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('qp_diagnostic',HERE/'trajectory-qp.py')
qp=importlib.util.module_from_spec(spec);spec.loader.exec_module(qp)
core=qp.core


def stage_metrics(x,reference,step):
    x=np.asarray(x).reshape(-1,core.NDOF);reference=np.asarray(reference).reshape(x.shape)
    cost=10*np.sum(np.diff(x,n=2,axis=0)**2,axis=0)+100*np.sum(np.diff(x,n=3,axis=0)**2,axis=0)+.01*np.sum((x-reference)**2,axis=0)
    jerk=np.abs(np.diff(x[:,3:],n=3,axis=0))/step**3
    return {'temporalCost':float(cost.sum()),'costPerDof':cost.tolist(),
        'angularJerkP95PerDof':np.percentile(jerk,95,axis=0).tolist(),
        'angularJerkMaxPerDof':jerk.max(axis=0).tolist()}


def worker(names,output):
    original_backtrack=core.backtrack
    for name in names:
        motion=json.loads((HERE/'out'/f'{name}.motion.json').read_text())
        state={};counts=Counter();saved=set()
        def save():
            data={k:v for k,v in state.items() if k not in ['A','metrics','path']}
            A=state['A'].tocsr()
            np.savez_compressed(state['path'],**data,A_data=A.data,A_indices=A.indices,A_indptr=A.indptr,A_shape=A.shape)
        def observe(stage,data):
            if stage=='problem':
                state.clear();state.update(data);state['metrics']={'before':stage_metrics(data['current'],data['reference'],motion['step'])}
            else:
                state.update(data)
                keys=['rawStep','clippedStep'] if stage=='qp' else ['repairedStep']
                for key in keys:state['metrics'][key]=stage_metrics(state['current']+state[key],state['reference'],motion['step'])
                if stage=='qp':
                    counts['qp']+=1
                    violation=max(0,float((state['A']@state['clippedStep']-state['b']).max()))
                    category='repair' if violation>state['optimum']+.002 else 'inexact' if data['qpStatus']!='solved' else None
                    if category and category not in saved:
                        saved.add(category);state['path']=output/f'{name}-{category}.problem.npz'
                if 'path' in state:save()
        def solve(*args):
            delta,info=qp.two_tier(*args,diagnostic=observe)
            info['stageMetrics']=state['metrics']
            return delta,info
        def backtrack(hs,times,X,delta,extra,before):
            result=original_backtrack(hs,times,X,delta,extra,before)
            state['metrics']['accepted']=stage_metrics(result[0]/core.UNIT,state['reference'],motion['step'])
            if 'path' in state:
                state['acceptedStep']=((result[0]-X)/core.UNIT).ravel();state['times']=times;state['alpha']=result[3];save()
            return result
        core.two_tier=solve;core.backtrack=backtrack
        print('START_DIAGNOSTIC',name,flush=True)
        try:
            core.main([name],10,output,'Unchanged j100 QP with stage-by-stage diagnostic observer',revision='qp-stage-diagnostic-1')
        except RuntimeError as error:
            (output/f'{name}.failure.json').write_text(json.dumps({'fixture':name,'error':str(error)},indent=2))
            print('FAILED',name,str(error),flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--worker',nargs='+');parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();output=args.output.resolve()
    if args.worker:
        worker(args.worker,output);return
    output.mkdir();(output/'logs').mkdir();(output/'source-snapshot').mkdir()
    control=json.loads((HERE/'out-regression-qp08-j100/RUN-MANIFEST.json').read_text())
    sources=set(control['sourceHashes'])|{'trial-stage-diagnostic.py','compare-replay.py'}
    manifest={k:control[k] for k in ['groups','inputHashes','assetHashes']}
    manifest.update(status='running',iterations=10,jerkWeight=100,objectiveScale=1,jobs=[],sourceHashes={})
    for name in sources:
        shutil.copy2(HERE/name,output/'source-snapshot'/name)
        manifest['sourceHashes'][name]=hashlib.sha256((HERE/name).read_bytes()).hexdigest()
    spec=importlib.util.spec_from_file_location('supervisor',HERE/'finish-regression-pair.py')
    helper=importlib.util.module_from_spec(spec);spec.loader.exec_module(helper)
    helper.verify_sources(manifest)
    jobs=[]
    for i,group in enumerate(manifest['groups']):
        command=[sys.executable,str(Path(__file__).resolve()),'--output',str(output),'--worker',*group]
        log=output/'logs'/f'batch-{i}.log'
        with log.open('w',encoding='utf-8') as stream:
            p=subprocess.Popen(command,cwd=HERE,stdout=stream,stderr=subprocess.STDOUT,stdin=subprocess.DEVNULL,
                creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        jobs.append(p);manifest['jobs'].append({'pid':p.pid,'command':command,'log':str(log)})
    while any(p.poll() is None for p in jobs):
        manifest['attempts']=helper.attempts(output,sum(manifest['groups'],[]))
        helper.write_json(output/'RUN-MANIFEST.json',manifest);time.sleep(2)
    helper.verify_sources(manifest)
    manifest.update(status='terminal-needs-assessment',exitCodes=[p.returncode for p in jobs],attempts=helper.attempts(output,sum(manifest['groups'],[])))
    helper.write_json(output/'RUN-MANIFEST.json',manifest)
    with (output/'comparison-run.log').open('w',encoding='utf-8') as stream:
        result=subprocess.run([sys.executable,str(HERE/'compare-replay.py'),str(output),'--baseline',str(HERE/'out-regression-qp08-j100')],cwd=HERE,stdout=stream,stderr=subprocess.STDOUT)
    manifest['comparisonExitCode']=result.returncode;helper.write_json(output/'RUN-MANIFEST.json',manifest)


if __name__=='__main__':main()
