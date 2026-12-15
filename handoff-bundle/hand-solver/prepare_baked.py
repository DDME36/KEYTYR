"""Apply current anticipation to an existing baked performance without repeating the GPU solve."""
import argparse
import json
from pathlib import Path
import time

import numpy as np

from anticipation import prepare_performance
from calibrate import load_overlay
from keyboard import Keyboard
from motion import _bake_chunk
from rig import load_hands
from solver import HandSolver
import run


class BakedSchedule:
    def __init__(self, motion):
        self.times = motion['t0']+motion['step']*np.arange(motion['frameCount'])
        self.values = np.asfortranarray(motion['keys']['anglesRad'],dtype=float)
        self.columns = {int(k[3:])-21:i for i,k in enumerate(motion['keys']['ids'])}
        self.keys = np.array(sorted(self.columns),dtype=int)
        self.key_events = {k:[] for k in self.keys}
        self.finger = {s:{f:[] for f in range(1,6)} for s in ('L','R')}
        velocities = {n['id']: n['velocity'] for n in motion.get('notes', ()) if 'id' in n and 'velocity' in n}
        for c in motion['contacts']:
            p = c['phases']
            e = dict(id=c['noteId'],key=int(c['keyId'][3:])-21,touch=p['press'][0],
                     on=p['hold'][0],off=p['hold'][1],end=p['release'][1])
            if e['id'] in velocities:
                e['velocity'] = velocities[e['id']]
            self.finger[c['hand']][c['finger']].append(e)
            self.key_events[e['key']].append(e)
        for side in self.finger.values():
            for events in side.values():
                events.sort(key=lambda e:e['touch'])

    def key_angle(self, key, t):
        col = self.columns.get(key)
        return 0. if col is None else np.interp(t,self.times,self.values[:,col])

    def angles(self, keys, t):
        # Refinement requests the whole keyboard at each baked frame.
        if len(keys)==88 and np.array_equal(keys,np.arange(88)):
            i=self.times.searchsorted(t)
            if i<len(self.times) and self.times[i]==t:
                row=np.zeros(88)
                row[list(self.columns)]=self.values[i]
                return row
        return np.array([self.key_angle(k,t) for k in keys])

    def angles_matrix(self, idx, times):
        times = np.asarray(times, dtype=float)
        idx = np.asarray(idx, dtype=int)
        out = np.zeros((len(times), len(idx)), dtype=float)
        same_grid = (len(times) == len(self.times)) and np.allclose(times, self.times, atol=1e-7)
        for col, ki in enumerate(idx):
            c = self.columns.get(int(ki))
            if c is None:
                continue
            out[:, col] = self.values[:, c] if same_grid else np.interp(times, self.times, self.values[:, c])
        return out

    def finger_state(self, side, finger, t):
        for e in self.finger[side][finger]:
            if e['touch']>t:
                break
            if t<=e['end']:
                return 'contact',e
        return 'free',{}


def main(source, name, workers, anatomical=False, guard=False, skin_contact=False, plan_hold_depth=False, travel_approach=False, repair=False, finger_plan=None, steady=False):
    if workers<1:
        raise ValueError('workers must be positive')
    if Path(name).name!=name or not name or source.name==name+'.motion.json':
        raise ValueError('Choose a separate output fixture name')
    m=json.loads(source.read_bytes())
    sch=BakedSchedule(m)
    kb=Keyboard()
    if m['metadata']['keyboardRevision']!=kb.revision:
        raise ValueError('Keyboard revision differs from baked motion')
    version={'blender-hands-v7':'v7','blender-hands-v8':'v8'}[m['metadata']['rigRevision']]
    hands,*_=load_hands(kb.layout,version)
    overlay=load_overlay(hands)
    report={}
    changes=[]
    focus=None
    if finger_plan:
        if not repair or guard:
            raise ValueError('A hand-transfer trial needs --repair-arrivals without blending back to different assignments')
        from arrival import apply_finger_plan
        changes,focus=apply_finger_plan(source,m,finger_plan,hands,kb,sch)
        report.update(fingerPlan=finger_plan.name,fingerChanges=changes)
        sch=BakedSchedule(m)
    hs={s:HandSolver(h,kb,sch,overlay) for s,h in hands.items()}
    poses={s:np.array(m['hands'][s]['dofs']) for s in hands}
    anchors={s:m['hands'][s]['solveInfo']['anchors'] for s in hands}
    start=time.perf_counter()
    if steady:
        from arrival import steady_held_pads
        if any((repair,finger_plan,plan_hold_depth,travel_approach,anatomical)):
            raise ValueError('Run the fixed-finger hold trial as a separate stage')
        guard=skin_contact=True
        fitted={s:x.copy() for s,x in poses.items()}
        steady_held_pads(fitted,hs,sch)
        report['steadyHolds']=True
    elif repair:
        from arrival import repair_arrivals
        anatomical=skin_contact=True
        fitted,report['arrivalRepairs']=repair_arrivals(hs,poses,sch,kb,{r['note'] for r in changes},focus)
    else:
        fitted=prepare_performance(hs,poses,anchors,sch,kb,sch.times,decision=report,workers=workers,anatomical=anatomical,skin_contact=skin_contact,plan_hold_depth=plan_hold_depth,travel_approach=travel_approach,
                                   progress=lambda text:print(text,flush=True))
    if guard:
        from guarded_contact import guarded_contact_blend
        fitted,report['surfaceGuard']=guarded_contact_blend(hs,poses,fitted,sch,kb,sch.times,partial=skin_contact)
    if guard or repair:
        for s,h in hs.items():
            if np.array_equal(fitted[s],poses[s]) and not any(r['assigned'][0]==s for r in changes):
                continue
            for f,events in sch.finger[s].items():
                for e in events:
                    j=int(np.clip(np.ceil((e['on']-m['t0'])/m['step']),0,len(sch.times)-1))
                    fk=h.h.fk(fitted[s][j]); r,o=kb.frame(e['key'],sch.key_angle(e['key'],sch.times[j]))
                    local=(fk['p'][f-1,2]+h.tips[f-1]@fk['R'][f-1,2].T-o)@r
                    v=int(local[:,1].argmin())
                    anchors[s][e['id']]=[v,local[v].tolist()]
        if guard:
            report={'beforeSurfaceGuard':{k:v for k,v in report.items() if k!='surfaceGuard'},'surfaceGuard':report['surfaceGuard']}
    for s,x in fitted.items():
        tr,rot=_bake_chunk(hands[s],x)
        rot=np.asarray(rot)
        for i in range(1,len(rot)):
            rot[i,(rot[i]*rot[i-1]).sum(-1)<0]*=-1
        m['hands'][s].update(dofs=x.round(7).tolist(),forearmTranslationM=np.round(tr,6).tolist(),
                             localRotations=rot.reshape(len(x),-1).round(7).tolist())
    report.update(source=source.name,skinContact=skin_contact,planHoldDepth=plan_hold_depth,travelApproach=travel_approach,anatomical=anatomical,wallSeconds=time.perf_counter()-start)
    m['metadata']['settings']['anticipationResult']=report
    run.OUT=source.parent
    run.write(name,{'preview':True,'previewLabel':'Hand motion preview with contact preparation','anticipation':report},m)
    print(json.dumps(report),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('source',type=Path)
    parser.add_argument('--name',required=True)
    parser.add_argument('--workers',type=int,default=1)
    parser.add_argument('--anatomical',action='store_true',help='Keep non-thumb distal axes facing forward during the final contact fit')
    parser.add_argument('--guard-surface',action='store_true',help='Ease out contact corrections around sampled key and finger collision regressions')
    parser.add_argument('--skin-contact',action='store_true',help='Fit sampled finger surfaces against moving keys during anticipation')
    parser.add_argument('--plan-hold-depth',action='store_true',help='Choose a fixed depth from the wrist and pad trajectory across each hold')
    parser.add_argument('--travel-approach',action='store_true',help='Give an available finger a smooth airborne approach sized to its travel')
    parser.add_argument('--repair-arrivals',action='store_true',help='Refit missed physical strikes on an existing take and relax free fingers over the neighbouring holds')
    parser.add_argument('--steady-holds',action='store_true',help='Reduce drift during complete uncontested holds, with the surface guard')
    parser.add_argument('--finger-plan',type=Path,help='Audition hand transfers from a matching full-song fingering report on missed phrases')
    args=parser.parse_args()
    if args.repair_arrivals and (args.travel_approach or args.plan_hold_depth):
        parser.error('Run the travel/depth bake first, then apply --repair-arrivals to its output')
    main(args.source,args.name,args.workers,args.anatomical,args.guard_surface,args.skin_contact,args.plan_hold_depth,args.travel_approach,args.repair_arrivals,args.finger_plan,args.steady_holds)
