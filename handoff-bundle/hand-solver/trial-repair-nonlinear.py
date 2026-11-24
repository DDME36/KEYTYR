"""Check saved old/new steps at the same accepted alpha against dense nonlinear geometry."""
import argparse
import importlib.util
import json
from pathlib import Path

import numpy as np

HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('diagnostic',HERE/'trial-stage-diagnostic.py')
diagnostic=importlib.util.module_from_spec(spec);spec.loader.exec_module(diagnostic)
core=diagnostic.core


def main(folder):
    kb=core.Keyboard();hands,*_=core.load_hands(kb.layout);overlay=core.load_overlay(hands)
    results={}
    for file in folder.glob('*.finished-repair.npz'):
        stem=file.name.removesuffix('.finished-repair.npz');name=stem.removesuffix('-repair')
        with np.load(folder/(stem+'.problem.npz'),allow_pickle=False) as saved:data={k:saved[k].copy() for k in saved.files}
        with np.load(file,allow_pickle=False) as saved:new=saved['candidateStep'].copy()
        motion=json.loads((HERE/'out'/f'{name}.motion.json').read_text())
        current=data['current'].reshape(-1,core.NDOF)*core.UNIT
        sides=[side for side,hand in motion['hands'].items() if np.allclose((np.asarray(hand['dofs'])/core.UNIT).ravel(),data['reference'],rtol=0,atol=1e-8)]
        if len(sides)!=1:raise ValueError('captured reference does not uniquely identify the original hand')
        side=sides[0]
        schedule=core.solver.Schedule(core.fixtures()[name]['notes'],motion['assignments'],kb)
        hs=core.solver.HandSolver(hands[side],kb,schedule,overlay)
        hs.anchors={key:(vertex,np.array(point)) for key,(vertex,point) in motion['hands'][side]['solveInfo']['anchors'].items()}
        times=motion['t0']+motion['step']*np.arange(motion['frameCount'])
        assert current.shape==(len(times),core.NDOF) and np.isfinite(new).all()
        events=[event for group in schedule.finger[side].values() for event in group]
        boundaries=[event[key]+offset for event in events for key in ['touch','on','off','end'] for offset in [-1e-5,0,1e-5]]
        boundaries.extend(event['on']-core.EARLY_WINDOW_S for event in events)
        samples=np.unique(np.r_[times,np.arange(times[0],times[-1],1/480),boundaries])
        samples=samples[(samples>=times[0])&(samples<=times[-1])]
        alpha=float(data['alpha']);row={'hand':side,'alpha':alpha,'sampleCount':len(samples),
            'scope':'One captured iteration at identical old/new alpha; dense proxy/contact constraints, not complete mesh or full solver regression',
            'fullFixtureAccepted':False}
        for label,delta in [('old',data['repairedStep']),('new',new)]:
            curve=current+alpha*delta.reshape(current.shape)*core.UNIT
            assert np.isfinite(curve).all()
            worst=(-1,None)
            for t in samples:
                x=core.interpolated(curve,times,t)[0]
                violation=max(0.,float(-core.constraints(hs,x,t,False)[1].min()))
                if violation>worst[0]:worst=(violation,float(t))
            metrics=diagnostic.stage_metrics(curve/core.UNIT,data['reference'],motion['step'])
            row[label]={'nonlinearViolationMm':worst[0],'peakTimeS':worst[1],'metrics':metrics}
        row['nonlinearNoWorse']=row['new']['nonlinearViolationMm']<=row['old']['nonlinearViolationMm']+1e-5
        results[name]=row
        (folder/'NONLINEAR-REPAIR-ASSESSMENT.json').write_text(json.dumps(results,indent=2)+'\n',encoding='utf-8')
        print(json.dumps({'fixture':name,'alpha':alpha,'oldViolationMm':row['old']['nonlinearViolationMm'],
            'newViolationMm':row['new']['nonlinearViolationMm'],'costRatio':row['new']['metrics']['temporalCost']/row['old']['metrics']['temporalCost']}),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('folder',type=Path);main(parser.parse_args().folder)
