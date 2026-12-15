"""Measure P2 pads on a calibrated hand surface at strike and through every MIDI hold."""
import argparse
import hashlib
import json
import sys
from pathlib import Path
from time import perf_counter

import numpy as np

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'handoff-bundle/hand-solver'))
from calibrate import load_overlay
from fingering import HOLD_EPS, plan_baked_fingering
from keyboard import Keyboard
from rig import load_hands


def double_booked_presses(contacts):
    """Find distinct keys requiring one finger between physical press and end of hold."""
    occupied={}
    conflicts=[]
    for c in sorted(contacts,key=lambda c:c['phases']['press'][0]):
        start=c['phases']['press'][0]
        end=c['phases']['hold'][1]
        slot=c['hand'],c['finger']
        active=[p for p in occupied.get(slot,[]) if p['phases']['hold'][1]>start+1e-6]
        for p in active:
            duration=min(end,p['phases']['hold'][1])-start
            if p['keyId']!=c['keyId'] and duration>1e-6:
                conflicts.append(dict(hand=slot[0],finger=slot[1],notes=[p['noteId'],c['noteId']],
                                      keys=[p['keyId'],c['keyId']],start=start,durationMs=duration*1000))
        occupied[slot]=[*active,c]
    return conflicts


def physical_fingering_preview(motion, tolerance):
    by_id={c['noteId']:c for c in motion['contacts']}
    t0=perf_counter()
    plan=plan_baked_fingering(motion,hold_tolerance=tolerance)
    elapsed=perf_counter()-t0
    assignments=plan['assignments']
    assert assignments.keys()==by_id.keys()
    assert all(a['hand']==by_id[k]['hand'] for k,a in assignments.items())
    changes={k:[by_id[k]['finger'],a['finger']] for k,a in assignments.items() if a['finger']!=by_id[k]['finger']}
    assigned=[dict(by_id[k],finger=a['finger']) for k,a in assignments.items() if a['finger'] in range(1,6)]
    return dict(holdToleranceSeconds=tolerance,changes=changes,candidateConflicts=double_booked_presses(assigned),
                unassigned=[k for k,a in assignments.items() if a['finger'] not in range(1,6)],
                warnings=plan['warnings'],wallSeconds=elapsed)


def main(version='v8',plan_fingers=False):
    kb=Keyboard()
    folder=ROOT/'handoff-bundle/hand-solver/runs-generator/out-hthesia'
    source=folder/'yang-noi-bigass-full-p2.motion.json'
    data=source.read_bytes()
    motion=json.loads(data)
    source_version=motion['metadata']['rigRevision'].rsplit('-',1)[1]
    source_hands,*_=load_hands(kb.layout,source_version)
    overlay=load_overlay(source_hands)
    hands=source_hands
    if version!=source_version:
        hands,*_=load_hands(kb.layout,version)
        overlay=load_overlay(hands)
    poses={s:np.array(h['dofs']) for s,h in motion['hands'].items()}
    angles=np.array(motion['keys']['anglesRad'])
    times=motion['t0']+np.arange(motion['frameCount'])*motion['step']
    columns={k:i for i,k in enumerate(motion['keys']['ids'])}
    rows=[]
    for c in motion['contacts']:
        nid,side,f,key=c['noteId'],c['hand'],c['finger']-1,c['keyId']
        on,off=c['phases']['hold']
        ki=int(key[3:])-21
        idx=motion['hands'][side]['solveInfo']['anchors'][nid][0]
        pad=source_hands[side].calib['tips'][f][idx]
        hand=hands[side]
        if version!=source_version:
            cloud=hand.calib['tips'][f]
            pad=cloud[np.argmin(np.linalg.norm(cloud-pad,axis=1))]
        contacts=[]
        for t in np.unique(np.r_[on,times[(times>on)&(times<off)],off]):
            j=int(np.clip(np.searchsorted(times,t,side='right')-1,0,len(times)-2))
            weight=np.clip((t-times[j])/motion['step'],0,1)
            pose=(1-weight)*poses[side][j]+weight*poses[side][j+1]
            fk=hand.fk(pose)
            angle=(1-weight)*angles[j,columns[key]]+weight*angles[j+1,columns[key]]
            R,o=kb.frame(ki,angle)
            contacts.append(R.T@(fk['p'][f,2]+fk['R'][f,2]@pad-o))
        path=np.array(contacts)
        gap=np.linalg.norm(path[0]-kb.project(ki,path[0]))*1000
        slip=np.linalg.norm((path-path[0])[:,[0,2]],axis=1).max()*1000
        rows.append(dict(note=nid,hand=side,finger=f+1,key=key,on=on,off=off,
                         onsetGapMm=float(gap),holdSlipMm=float(slip)))
    assert len(rows)==len(motion['contacts']) and all(np.isfinite([r['onsetGapMm'],r['holdSlipMm']]).all() for r in rows)
    summary={k:dict(zip(('median','p95','max'),np.percentile([r[k] for r in rows],[50,95,100])))
             for k in ('holdSlipMm','onsetGapMm')}
    result=dict(source='yang-noi-bigass-full-p2.motion.json',rig=overlay['sources'],sourceStep=motion['step'],
                summary=summary,contacts=rows,doubleBookedPresses=double_booked_presses(motion['contacts']))
    (ROOT/f'tasks/bigass-full-p2-{version}-contact-audit.json').write_text(json.dumps(result,indent=2))
    print(len(rows),summary)
    if plan_fingers:
        preview=dict(source=source.name,sourceSha256=hashlib.sha256(data).hexdigest(),notes=len(rows),
                     baselineConflicts=result['doubleBookedPresses'],midiTolerance=physical_fingering_preview(motion,HOLD_EPS),
                     exactPhysical=physical_fingering_preview(motion,0.))
        (ROOT/'tasks/bigass-full-p2-physical-fingering-preview.json').write_text(json.dumps(preview,indent=2))
        for name in ('midiTolerance','exactPhysical'):
            print(name,len(preview[name]['candidateConflicts']),'overlaps,',len(preview[name]['changes']),'finger changes')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rig',choices=('v7','v8'),default='v8')
    parser.add_argument('--plan-fingering',action='store_true',help='Compare finger assignments on physical press intervals; writes a separate plan preview')
    args=parser.parse_args()
    main(args.rig,args.plan_fingering)
