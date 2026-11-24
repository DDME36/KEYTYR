"""Target failed chord-shapes spans with dense-guarded overlapping local trajectory QPs."""
import importlib.util
import json
from pathlib import Path

import numpy as np

HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('window_qp',HERE/'trajectory-qp.py')
qp=importlib.util.module_from_spec(spec);spec.loader.exec_module(qp)
core=qp.core


def problem_windows(report,motion):
    contacts={c['noteId']:c for c in motion['contacts']}
    centers=[]
    for nid,error in report['noteOnTimingMs']['perNote'].items():
        if error is None or abs(error)>report['thresholds']['noteOnTimingMs']:
            centers.append(contacts[nid]['phases']['press'][1])
    for failure in report['penetrationProxyMm'].values():
        if failure['depthMm']>report['thresholds']['proxyPenetrationMm'] and failure['t'] is not None:
            centers.append(failure['t'])
    right=[contact for contact in contacts.values() if contact['hand']=='R']
    onsets=sorted({min(right,key=lambda contact:abs(contact['phases']['press'][1]-center))['phases']['press'][1] for center in centers})
    windows=[]
    for onset in onsets:
        group=[contact for contact in right if abs(contact['phases']['press'][1]-onset)<1e-6]
        # Freeze boundaries in the lift between chords, rather than freezing an inaccurate held contact.
        start=min(contact['phases']['press'][0] for contact in group)-.08
        end=max(contact['phases']['release'][1] for contact in group)+.015
        windows.append((onset,start,end))
    return windows


native_backtrack=core.backtrack


def dense_backtrack(hs,times,X,delta,extra,before):
    check=set(extra)|set(np.arange(times[0],times[-1],1/480))
    worst=max(0,max(-core.constraints(hs,core.interpolated(X,times,t)[0],t,False)[1].min() for t in check))
    return native_backtrack(hs,times,X,delta,check,max(before,worst))


def main():
    name='chord-shapes';source=HERE/'out-trajectory-qp-windows-v2';output=HERE/'out-trajectory-qp-windows-v3'
    motion=json.loads((source/f'{name}.motion.json').read_text())
    report=json.loads((source/f'{name}.report.json').read_text())
    windows=problem_windows(report,motion)
    original_refine=core.refine
    core.two_tier=qp.two_tier;core.backtrack=dense_backtrack
    def window_refine(hs,times,initial,iterations,checkpoint=None):
        if hs.side!='R':
            return initial,[]
        X=initial.copy();trace=[]
        for index,(center,start,end) in enumerate(windows):
            a=max(0,int(np.searchsorted(times,start))-3)
            b=min(len(times),int(np.searchsorted(times,end))+4)
            if b-a<8:
                continue
            print('WINDOW',json.dumps({'center':center,'from':float(times[a]),'to':float(times[b-1]),'frames':b-a}),flush=True)
            old=X[a:b].copy()
            X[a:b],history=original_refine(hs,times[a:b],old,iterations,
                output/f'{name}-R-window{index}.checkpoint.npz',fixed_frames=3)
            assert np.array_equal(X[a:a+3],old[:3]) and np.array_equal(X[b-3:b],old[-3:])
            trace.extend({**row,'window':[float(times[a]),float(times[b-1])]} for row in history)
        return X,trace
    core.refine=window_refine
    output.mkdir(exist_ok=True)
    (output/'WINDOWS.json').write_text(json.dumps(windows,indent=2)+'\n',encoding='utf-8')
    core.main([name],4,output,'Phase-aligned failed-span QPs; frozen three-frame boundaries, 480Hz nonlinear guard, retry newly discovered constraints; notes/anchors preserved',
        source,revision='trajectory-qp-windows-0.3')


if __name__=='__main__':
    main()
