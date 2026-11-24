"""Fast local P2 articulation experiment; does not overwrite baseline or MIDI timing.

Usage: .venv-gpu/Scripts/python.exe tasks/trial-p2-articulation.py --start 91 --end 95
The fit keeps the existing wrist and uses bounded per-finger IK. Full mesh safety is
not implied by the diagnostic metrics. Physical early releases are recorded explicitly.
"""
import argparse
import copy
import json
import hashlib
import re
import sys
import time
from p2_key_releases import plan_releases
from pathlib import Path

import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.optimize import least_squares

ROOT = Path(__file__).resolve().parents[1]
SOLVER = ROOT / 'handoff-bundle/hand-solver'
sys.path.insert(0, str(SOLVER))
from keyboard import Keyboard
from rig import load_hands
from calibrate import load_overlay
from motion import _bake_chunk
import solver


def smooth(u):
    u = np.clip(u, 0, 1)
    return u**3 * (10 + u * (-15 + 6*u))


def repeat_profile(t, start, top, press, strike):
    if t <= top:
        return 1 - smooth((t-start)/(top-start))
    return smooth((t-press)/(strike-press))


def run(args):
    if not re.fullmatch(r'[A-Za-z0-9_-]+',args.tag) or not 0<=args.smooth<=5 or not 0<=args.collision<=10: raise ValueError('Invalid trial settings')
    clock = time.perf_counter()
    folder = SOLVER / 'runs-generator/out-hthesia'
    source = folder / 'yang-noi-bigass-full-p2.motion.json'
    source_hash=hashlib.sha256(source.read_bytes()).hexdigest()
    original = json.loads(source.read_text())
    assert original['t0'] <= args.start < args.end <= original['t0'] + original['step']*(original['frameCount']-1)
    times = np.arange(round(args.start*120), round(args.end*120)+1)/120
    old_times = original['t0'] + np.arange(original['frameCount'])*original['step']
    interpolate = lambda values: np.stack([np.interp(times, old_times, col) for col in np.asarray(values).T], 1)
    motion = copy.deepcopy(original)
    motion.update(t0=float(times[0]), step=1/120, frameCount=len(times))
    motion['contacts'] = [c for c in motion['contacts'] if c['phases']['release'][1] >= times[0]-.2 and c['phases']['approach'][0] <= times[-1]+.2]
    baseline_contacts = copy.deepcopy(motion['contacts'])
    ids = {c['noteId'] for c in motion['contacts']}
    motion['notes'] = [n for n in original['notes'] if n['id'] in ids]
    motion['assignments'] = {k:copy.deepcopy(v) for k,v in original['assignments'].items() if k in ids}
    motion['keys']['anglesRad'] = interpolate(original['keys']['anglesRad']).tolist()
    old_keys = np.array(motion['keys']['anglesRad'])
    new_keys = old_keys.copy()
    kb = Keyboard()
    key_columns = {key:i for i,key in enumerate(motion['keys']['ids'])}
    repeats=plan_releases(motion['contacts'],times[0],times[-1])
    for repeat in repeats:
        key=repeat['key']
        column=key_columns[key]
        angle=kb.max_angle[int(key[3:])-21]
        start,top,press,strike=(repeat[k] for k in ('start','top','press','strike'))
        mask=(times>=start)&(times<=strike)
        repeat['oldMinimum']=float(old_keys[mask,column].min()/angle)
        new_keys[mask,column]=angle*np.array([repeat_profile(t,start,top,press,strike) for t in times[mask]])
        repeat['newMinimum']=float(new_keys[mask,column].min()/angle)
    hands,*_ = load_hands(kb.layout,args.rig)
    overlay = load_overlay(hands)
    schedule = solver.Schedule([],{},kb)
    hs = {side:solver.HandSolver(hands[side],kb,schedule,overlay) for side in ('L','R')}
    if args.rig != 'v7':
        source_hands,*_=load_hands(kb.layout)
        load_overlay(source_hands)
        # Old anchor indices belong to v7's sampled tip clouds. Rebind in distal-bone space.
        for c in motion['contacts']:
            side,f,nid=c['hand'],c['finger']-1,c['noteId']
            anchor=motion['hands'][side]['solveInfo']['anchors'][nid]
            old_point=source_hands[side].calib['tips'][f][anchor[0]]
            anchor[0]=int(np.argmin(np.linalg.norm(hs[side].tips[f]-old_point,axis=1)))
        motion['metadata']['rigRevision']=hands['R'].manifest['revision']
    baseline = copy.deepcopy(motion)
    baseline['contacts'] = baseline_contacts
    baseline['keys']['anglesRad'] = old_keys.tolist()
    dofs = {side:interpolate(original['hands'][side]['dofs']) for side in ('L','R')}
    source_dofs = {side:x.copy() for side,x in dofs.items()}
    candidates = {side:x.copy() for side,x in dofs.items()}
    targets = {side:{} for side in hands}
    events = {}
    skipped = []
    depth_changes = []

    def point(side,x,f,vertex):
        fk = hands[side].fk(x)
        return fk['p'][f,2] + fk['R'][f,2] @ hs[side].tips[f][vertex]

    press_before={c['noteId']:c['phases']['press'][0] for c in motion['contacts']}
    finger_changes=[]
    if args.use_song_plan:
        report=json.loads((ROOT/'tasks'/args.use_song_plan).read_text())
        if report['sourceSha256']!=source_hash or report['calibration']!=overlay['sources']:
            raise ValueError('Song fingering plan does not match the motion and rig')
        contacts={c['noteId']:c for c in motion['contacts']}
        for change in report.get('plannedAttacks',[]):
            c=contacts.get(change['note'])
            if c is not None:
                if abs(c['phases']['press'][0]-change['old'])>1e-6:
                    raise ValueError('Physical attack differs from full-song plan')
                c['phases']['press'][0]=change['new']
                c['phases']['approach'][1]=change['new']
        for change in report['changes']:
            c=contacts.get(change['note'])
            if c is None:
                continue
            assert c['finger']==change['old'] and c['keyId']==change['key']
            c['finger']=change['new']
            motion['assignments'][change['note']]['finger']=c['finger']
            finger_changes.append(change)
        if args.transfer_plan:
            moved={row['note']:row for row in report['transferProposals'] if row['note'] in contacts}
            for nid,row in moved.items():
                c=contacts[nid]
                old_hand,old_finger=c['hand'],c['finger']
                c.update(hand=row['hand'],finger=row['finger'])
                if old_hand!=c['hand']:
                    motion['hands'][old_hand]['solveInfo']['anchors'].pop(nid,None)
                motion['assignments'][nid].update(hand=c['hand'],finger=c['finger'])
                if (old_hand,old_finger)!=(c['hand'],c['finger']):
                    finger_changes.append(dict(note=nid,old=old_finger,new=c['finger'],oldHand=old_hand,hand=c['hand']))
            for side in hands:
                lateral=np.zeros(len(times))
                weights=np.zeros(len(times))
                for nid in moved:
                    c=contacts[nid]
                    if c['hand']!=side:
                        continue
                    on,off=c['phases']['hold']
                    f=c['finger']-1
                    pitch=int(c['keyId'][3:])
                    for i in np.flatnonzero((times>on-.16)&(times<off+.14)):
                        t=times[i]
                        w=float(smooth((t-on+.16)/.16)*smooth((off+.14-t)/.14))
                        fk=hands[side].fk(source_dofs[side][i])
                        pad=fk['p'][f,2]+hs[side].tips[f]@fk['R'][f,2].T
                        shift=kb.rest_pos[kb.index(pitch),0]-pad[np.argmin(pad[:,1]),0]
                        lateral[i]+=w*np.clip(shift,-.115,.115)
                        weights[i]+=w
                dofs[side][:,0]+=gaussian_filter1d(lateral/np.maximum(1.,weights),3,mode='nearest')
                candidates[side]=dofs[side].copy()
    elif args.phrase and not args.source_fingers:
        from p2_phrase_fingering import plan_phrase
        finger_changes=plan_phrase(motion,times,dofs,hands,hs,kb)
    attacks=[]
    for c in motion['contacts']:
        old=press_before[c['noteId']]
        press=c['phases']['press'][0]
        if press<=old+1e-7:
            continue
        on=c['phases']['hold'][0]
        column=key_columns[c['keyId']]
        mask=(times>=old)&(times<=on)
        if old<times[0] or on>times[-1]:
            # Sample the original full track when the preview starts or ends inside the attack.
            endpoints=np.interp([old,on],old_times,np.asarray(original['keys']['anglesRad'])[:,column])
        else:
            endpoints=np.interp([old,on],times,new_keys[:,column])
        new_keys[mask,column]=endpoints[0]+(endpoints[1]-endpoints[0])*smooth((times[mask]-press)/(on-press))
        attacks.append(dict(note=c['noteId'],old=old,press=press,strike=on))
    if args.try_fingering:
        for repeat in repeats:
            c=next(c for c in motion['contacts'] if c['noteId']==repeat['next'])
            side=c['hand'];old=c['finger'];ki=int(c['keyId'][3:])-21
            on,off=c['phases']['hold']
            occupied=[k for k in motion['contacts'] if k is not c and k['hand']==side and
                      k['phases']['release'][1]>repeat['top']-.025 and k['phases']['press'][0]<off+.05]
            R,o=kb.frame(ki,0)
            hand=hands[side]
            rows=np.flatnonzero((times>=repeat['top']-.055)&(times<=on))
            def approach_cost(f):
                distances=[]
                for i in rows:
                    fk=hand.fk(dofs[side][i])
                    pad=fk['p'][f-1,2]+hs[side].tips[f-1].mean(axis=0)@fk['R'][f-1,2].T
                    local=R.T@(pad-o)
                    distances.append(np.linalg.norm(local-kb.project(ki,local)))
                return np.mean(distances) if distances else np.inf
            viable=[f for f in range(1,6) if f!=old and all(k['finger']!=f and
                    (int(k['keyId'][3:])-21-ki)*(k['finger']-f)*(1 if side=='R' else -1)>=0 for k in occupied)]
            if viable:
                new=min(viable,key=approach_cost)
                row=int(np.argmin(abs(times-on)))
                fk=hand.fk(dofs[side][row])
                cloud=fk['p'][new-1,2]+hs[side].tips[new-1]@fk['R'][new-1,2].T
                RR,oo=kb.frame(ki,kb.max_angle[ki])
                loc=RR.T@(cloud[int(np.argmin(cloud[:,1]))]-oo)
                if np.linalg.norm(loc-kb.project(ki,loc))<=.012 and approach_cost(old)-approach_cost(new)>.004:
                    c['finger']=new
                    motion['assignments'][c['noteId']]={**motion['assignments'][c['noteId']],'finger':new}
                    finger_changes.append(dict(note=c['noteId'],old=old,new=new))
    gestures={}
    gesture_rows=[]
    if args.gesture:
        from p2_wrist_gestures import plan_gestures
        for side in hands:
            gestures[side],rows=plan_gestures(motion,side,dofs[side],times,hs[side],kb,fit_shape=args.chord_ik)
            gesture_rows.extend(rows)
    for c in motion['contacts']:
        side,f = c['hand'],c['finger']-1
        on,off = c['phases']['hold']; ki = int(c['keyId'][3:])-21
        if off < times[0] or on > times[-1]:
            continue
        row = int(np.argmin(abs(times-on)))
        x = dofs[side][row]
        old_assignment=original['assignments'][c['noteId']]
        vertex=baseline['hands'][old_assignment['hand']]['solveInfo']['anchors'][c['noteId']][0]
        changed=(old_assignment['hand'],old_assignment['finger'])!=(side,f+1)
        if changed:
            fk=hands[side].fk(x)
            cloud=fk['p'][f,2]+hs[side].tips[f]@fk['R'][f,2].T
            vertex=int(np.argmin(cloud[:,1]))
        R,o = kb.frame(ki,kb.max_angle[ki])
        loc = R.T @ (point(side,x,f,vertex)-o)
        fixed = kb.project(ki,loc)
        error = np.linalg.norm(fixed-loc)
        tolerance=(.042 if args.use_song_plan else .028) if changed else .012
        if on<times[0] and not changed:
            fixed=np.asarray(baseline['hands'][side]['solveInfo']['anchors'][c['noteId']][1])
        elif error>tolerance and not args.gesture and not (args.transfer_plan and c['noteId'] in moved):
            skipped.append(dict(note=c['noteId'],on=on,distanceMm=float(error*1000)))
            continue
        if args.front_touch:
            # Pick one reachable depth for the hold, looking ahead to where the P2 pad travels.
            hold_rows=np.flatnonzero((times>=on)&(times<=off))[::4]
            if len(hold_rows):
                depths=[(R.T@(point(side,dofs[side][j],f,vertex)-o))[2] for j in hold_rows]
                same_chord=[k for k in motion['contacts'] if k['hand']==side and k['phases']['hold'][0] <= on+.035 and k['phases']['hold'][1]>=on]
                mixed=any(not kb.white[int(k['keyId'][3:])-21] for k in same_chord)
                old_depth=fixed[2]
                front_bias=.005 if kb.white[ki] and not mixed else 0.
                desired=fixed.copy()
                desired[2]+=np.clip(np.median(depths)-fixed[2]+front_bias,-.009,.009)
                fixed=kb.project(ki,desired)
                depth_changes.append(dict(note=c['noteId'],shiftMm=float((fixed[2]-old_depth)*1000)))
        if args.pad_placement:
            # Test translations of the actual pad around its preferred anchor at several held poses.
            sample_rows=np.unique(np.clip(np.searchsorted(times,np.linspace(on,off,3)),0,len(times)-1))
            neighbours=kb.near(o[0]-.05,o[0]+.05)
            neighbours=neighbours[neighbours!=ki]
            options=np.unique([kb.project(ki,fixed+[dx,0,dz]) for dx in (-.008,-.004,0,.004,.008)
                               for dz in (-.012,0,.012,.024)],axis=0)
            cost=np.linalg.norm(options-fixed,axis=1)
            for i in sample_rows:
                pose=hands[side].fk(dofs[side][i])
                tips=(hs[side].tips[f][::4]-hs[side].tips[f][vertex])@pose['R'][f,2].T
                placed=tips[None,:,:]+(o+options@R.T)[:,None,:]
                angles=np.array([new_keys[i,key_columns['Key'+str(k+21)]] if 'Key'+str(k+21) in key_columns else 0 for k in neighbours])
                flat=placed.reshape(-1,3)
                d=kb.signed_distance(flat,np.zeros(len(flat)),neighbours,angles)
                clearance=d.reshape(len(options),-1).min(axis=1)
                cost+=2*np.maximum(0,.001-clearance)
            fixed=options[np.argmin(cost)]
        events[c['noteId']] = (side,f,vertex,ki,fixed)
        motion['hands'][side]['solveInfo']['anchors'][c['noteId']] = [int(vertex), fixed.tolist()]
        touch = c['phases']['press'][0]; end = c['phases']['release'][1]
        lead = .04
        if args.prepare:
            previous = max((q['phases']['release'][1] for q in motion['contacts']
                            if q['hand']==side and q['finger']==f+1 and
                            q['phases']['hold'][0]<on), default=touch-.14)
            lead = np.clip(touch-previous, .04, .14)
        for i in np.flatnonzero((times>=touch-lead)&(times<=end+.04)):
            t=times[i]; weight=float(smooth((t-(touch-lead))/lead)*smooth((end+.04-t)/.04))
            R,o=kb.frame(ki,new_keys[i,key_columns[c['keyId']]])
            target=o+R@fixed
            if args.prepare and t<touch:
                target[1] += .005*smooth((touch-t)/lead)
            value=(weight,target,vertex,c['noteId'])
            if (i,f) not in targets[side] or weight>targets[side][i,f][0]:
                targets[side][i,f]=value

    if args.release_lift:
        for change in finger_changes:
            changed=next(c for c in motion['contacts'] if c['noteId']==change['note'])
            side=change.get('oldHand',changed['hand'])
            old_f=change['old']-1
            strike=changed['phases']['hold'][0]
            before=[c for c in motion['contacts'] if c['hand']==side and c['finger']==old_f+1
                    and c['phases']['hold'][0]<strike and c['noteId'] in events]
            if not before:
                continue
            prev=max(before,key=lambda c:c['phases']['hold'][0])
            release=prev['phases']['hold'][1]
            if abs(strike-release)>.18:
                continue
            next_press=min((c['phases']['press'][0] for c in motion['contacts'] if c['hand']==side
                            and c['finger']==old_f+1 and c['phases']['hold'][0]>=strike),default=release+.35)
            finish=min(next_press,release+.35)
            if finish<=release+.04:
                continue
            _,_,v,ki,loc=events[prev['noteId']]
            for i in np.flatnonzero((times>=release)&(times<finish)):
                amount=smooth((times[i]-release)/.065)
                fade=smooth((finish-times[i])/.07)
                R,o=kb.frame(ki,new_keys[i,key_columns[prev['keyId']]])
                anchored=o+R@loc
                free=point(side,dofs[side][i],old_f,v)
                # Follow part of the hand transfer only after the released fingertip has lifted.
                desired=anchored+amount*.4*(free-anchored)
                desired[1]=max(anchored[1],desired[1])+amount*.015
                existing=targets[side].get((i,old_f))
                if existing is None or existing[3]==prev['noteId']:
                    targets[side][i,old_f]=(float(fade),desired,v,prev['noteId'])

    # Repeated-key reset uses the same contact vertex as the adjacent hold.
    for repeat in repeats:
        for nid in (repeat['previous'],repeat['next']):
            if nid not in events:
                continue
            side,f,v,ki,loc=events[nid]
            pair_same_finger = repeat['previous'] in events and repeat['next'] in events and events[repeat['previous']][:2]==events[repeat['next']][:2]
            for i in np.flatnonzero((times>=repeat['start'])&(times<=repeat['strike'])):
                t=times[i]
                if not pair_same_finger and ((nid==repeat['previous'] and t>repeat['top']) or (nid==repeat['next'] and t<repeat['top'])):
                    continue
                R,o=kb.frame(ki,new_keys[i,key_columns[repeat['key']]])
                target=o+R@loc
                target[1]+=.0015*np.sin(np.pi*(t-repeat['start'])/(repeat['strike']-repeat['start']))**2
                targets[side][i,f]=(1.,target,v,nid)

    support_stats={}
    cached_support=None
    if args.support_cache:
        if not re.fullmatch(r'[A-Za-z0-9_-]+',args.support_cache):raise ValueError('Invalid support cache')
        cached_support=json.loads((folder/(args.support_cache+'.motion.json')).read_text())
        assert cached_support['t0']==times[0] and cached_support['frameCount']==len(times) and cached_support['step']==1/120
    guide=None
    if args.wrist_guide:
        if not re.fullmatch(r'[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*',args.wrist_guide): raise ValueError('Invalid wrist guide')
        guide=json.loads((folder/(args.wrist_guide+'.motion.json')).read_text())
        if (guide['t0'],guide['frameCount'],guide['step'],guide['metadata']['rigRevision']) != (times[0],len(times),1/120,motion['metadata']['rigRevision']):
            raise ValueError('Wrist guide and trial must match')
    for side in hands:
        if cached_support and not args.anticipate_pose:
            x=np.array(cached_support['hands'][side]['dofs'])
            knots=np.unique(np.r_[np.arange(0,len(times),3),len(times)-1]).astype(int)
            selected=np.r_[0:3,6:29]
            candidates[side][:,selected]=np.stack([np.interp(np.arange(len(times)),knots,x[knots,j]) for j in selected],axis=1)
            candidates[side][:,selected]=gaussian_filter1d(candidates[side][:,selected],args.smooth,axis=0,mode='nearest')
            support_stats[side]={'source':args.support_cache,'interpolation':'absolute pose, not baseline plus offset','smoothSigma':args.smooth}
            continue
        if args.anticipate_pose:
            from anticipation import anticipate
            other = 'R' if side == 'L' else 'L'
            seed = np.array(cached_support['hands'][side]['dofs']) if cached_support else dofs[side]
            opposite = np.array(cached_support['hands'][other]['dofs']) if cached_support and side=='L' else candidates[other]
            candidates[side]=anticipate(hs[side],seed,targets[side],times,kb,new_keys,key_columns,hs[other],opposite,stabilize_holds=args.stabilize_holds)
            continue
        if args.quick_gesture:
            from p2_fast_gesture import fit_gesture
            candidates[side]=fit_gesture(hs[side],dofs[side],targets[side],gestures[side],times[1]-times[0])
            continue
        if args.support:
            from p2_support_fit import fit_support
            other='R' if side=='L' else 'L'
            low_wrist=None
            if args.low_wrist:
                # Give single-note passages a lower wrist preference; release it ahead of wide chords.
                busy=np.zeros(len(times))
                for i,t in enumerate(times):
                    sounding=[int(c['keyId'][3:]) for c in motion['contacts'] if c['hand']==side and c['phases']['press'][0]-.08<=t<=c['phases']['release'][1]]
                    if len(sounding)>=3 or (sounding and max(sounding)-min(sounding)>=7): busy[i]=1
                low_wrist=.004*(1-gaussian_filter1d(busy,4.))
            candidates[side],support_stats[side]=fit_support(hs[side],dofs[side],targets[side],kb,new_keys,key_columns,times,hs[other],dofs[other],collision=args.collision,wrist_range=.04 if args.support_temporal else .025,temporal_mode=args.support_temporal,velocity_limits=args.velocity_limits,low_wrist=low_wrist,pad_clearance=args.phrase,prepare=args.prepare,wrist_guide=gaussian_filter1d(np.array(guide['hands'][side]['dofs'])[:,:3],4,axis=0,mode='nearest') if guide else None,smooth_fingers=args.smooth_fingers,gesture=gestures.get(side))
            print(side,'support solve',support_stats[side],'elapsed',round(time.perf_counter()-clock,2),flush=True)
            continue
        xbase=dofs[side]; lo,hi=hands[side].bounds(overlay)
        for (i,f),(weight,target,vertex,nid) in targets[side].items():
            indices=np.array([8+f,13+3*f,14+3*f,15+3*f])
            x=xbase[i].copy(); q=x[indices].copy()
            lower=np.maximum(lo[indices],q-np.radians(15)); upper=np.minimum(hi[indices],q+np.radians(15))
            if np.any(lower>=upper) or np.any(q<lower) or np.any(q>upper):
                continue
            sphere_mask=hs[side].sph_f==f
            near=kb.near(x[0]-.16,x[0]+.16)
            near_angles=np.array([new_keys[i,key_columns['Key'+str(k+21)]] if 'Key'+str(k+21) in key_columns else 0 for k in near])
            frames=kb.frames(near,near_angles)
            def residual(values):
                x[indices]=values
                basic=np.r_[(point(side,x,f,vertex)-target), .001*(values-q)]
                if args.collision:
                    spheres=hs[side].geometry(x)[3][sphere_mask]
                    distance=kb.signed_distance(spheres,hs[side].sph_r[sphere_mask],near,None,frames=frames)
                    return np.r_[basic,args.collision*np.maximum(0,-distance.min(axis=1)-.001)]
                return basic
            result=least_squares(residual,q,bounds=(lower,upper),max_nfev=7,ftol=1e-5,xtol=1e-5,gtol=1e-8)
            candidates[side][i,indices]=q+weight*(result.x-q)
        # Smooth corrections only; do not flatten the P2 wrist or free-finger trajectory.
        candidates[side]=xbase+gaussian_filter1d(candidates[side]-xbase,args.smooth,axis=0,mode='nearest')
        print(side,'local targets',len(targets[side]),'elapsed',round(time.perf_counter()-clock,2),flush=True)

    if args.refine_contacts or args.surface_contacts:
        from p2_contact_trajectory import refine
        for side in hands:
            candidates[side]=refine(hs[side],candidates[side],targets[side],times[1]-times[0],(kb,key_columns,new_keys) if args.surface_contacts else None,bounded=args.bounded_contacts,ease=args.ease_contacts,guided=guide is not None)

    settled=[]
    if args.settle_chords:
        from p2_settle_chord import settle_chords
        for side in hands:
            settled.extend(settle_chords(hs[side],candidates[side],side,motion['contacts'],events,kb,new_keys,key_columns,times))

    waiting_lift={}
    if args.waiting_clearance:
        from p2_waiting_hand import clear_waiting_hand
        waiting_lift=clear_waiting_hand(candidates,hs,motion['contacts'],times)

    def summarize(X,keys,source=False):
        slips=[];errors=[];rows=[];strikes=[]
        for c in motion['contacts']:
            if c['noteId'] not in events:continue
            side,f,v,ki,loc=events[c['noteId']];on,off=c['phases']['hold']
            indices=np.flatnonzero((times>=on)&(times<=off))
            if source:
                side=original['assignments'][c['noteId']]['hand']
                f=original['assignments'][c['noteId']]['finger']-1
                v,source_local=baseline['hands'][side]['solveInfo']['anchors'][c['noteId']]
                loc=kb.project(ki,np.asarray(source_local))
            pts=[]
            for i in indices:
                R,o=kb.frame(ki,keys[i,key_columns[c['keyId']]])
                pts.append(R.T@(point(side,X[side][i],f,v)-o))
            if not pts:continue
            pts=np.array(pts);slip=float(np.max(np.linalg.norm(pts[:,[0,2]]-pts[0,[0,2]],axis=1))*1000)
            error=float(np.max(np.linalg.norm(pts-loc,axis=1))*1000)
            onset=int(np.argmin(abs(times-on)))
            R,o=kb.frame(ki,keys[onset,key_columns[c['keyId']]])
            at_on=R.T@(point(side,X[side][onset],f,v)-o)
            onset_error=None
            depth_error=None
            if times[0]<=on<=times[-1]:
                onset_error=float(np.linalg.norm(at_on-loc)*1000)
                depth_error=float((at_on-loc)[2]*1000)
                strikes.append(onset_error)
            slips.append(slip);errors.append(error)
            rows.append(dict(note=c['noteId'],hand=side,finger=f+1,pitch=ki+21,on=on,
                             onsetErrorMm=onset_error,depthErrorAtOnsetMm=depth_error,
                             playableGapAtOnsetMm=float(np.linalg.norm(at_on-kb.project(ki,at_on))*1000) if onset_error is not None else None,
                             slipMm=slip,errorMm=error))
        proxy=0.;hand_overlap=0.;finger_overlap=0.
        for i in range(0,len(times),4):
            spheres={s:hs[s].geometry(X[s][i])[3] for s in hands}
            distance=np.linalg.norm(spheres["L"][:,None]-spheres["R"][None],axis=-1)-hs["L"].sph_r[:,None]-hs["R"].sph_r[None]
            hand_overlap=max(hand_overlap,float(max(0,-distance.min())*1000))
            for s in hands:
                for a,b in hs[s].ff_idx:
                    distance=np.linalg.norm(spheres[s][a,None]-spheres[s][b],axis=-1)-hs[s].sph_r[a,None]-hs[s].sph_r[b]
                    finger_overlap=max(finger_overlap,float(max(0,-distance.min())*1000))
        for side in hands:
            for i in range(0,len(times),4):
                spheres=hs[side].geometry(X[side][i])[3]
                nearby=kb.near(spheres[:,0].min()-.02,spheres[:,0].max()+.02)
                angles=np.array([keys[i,key_columns.get('Key'+str(k+21))] if 'Key'+str(k+21) in key_columns else 0 for k in nearby])
                proxy=max(proxy,float(max(0,-kb.signed_distance(spheres,hs[side].sph_r,nearby,angles).min())*1000))
        wrist={}
        for side,x in X.items():
            steps=np.linalg.norm(np.diff(x[:,:3],axis=0),axis=1)*1000
            worst=int(np.argmax(steps))
            wrist[side]=dict(worstTime=float(times[worst+1]),maxStepMm=float(steps[worst]),
                             p95StepMm=float(np.percentile(steps,95)))
        return dict(wrist=wrist,onsetErrorMaxMm=max(strikes,default=0),holdSlipMaxMm=max(slips,default=0),holdSlipMedianMm=float(np.median(slips)) if slips else 0,
                    anchorErrorMaxMm=max(errors,default=0),sampledProxyPenetrationMm=proxy,
                    sampledHandOverlapMm=hand_overlap,sampledFingerOverlapMm=finger_overlap,
                    maxWristStepMm=max(float(np.max(np.linalg.norm(np.diff(x[:,:3],axis=0),axis=1))*1000) for x in X.values()),
                    maxFingerStepDeg=max(float(np.max(abs(np.diff(x[:,8:],axis=0)))*180/np.pi) for x in X.values()),perNote=rows)

    stats={'gestures':gesture_rows,'waitingLiftMm':waiting_lift,'settledChords':settled,'plannedAttacks':attacks,'fingerChanges':finger_changes,'depthChanges':depth_changes,'support':support_stats,'baseline':summarize(source_dofs,old_keys,source=True),'candidate':summarize(candidates,new_keys),'repeats':repeats,'skipped':skipped}
    for output,X in [(baseline,source_dofs),(motion,candidates)]:
        for side in hands:
            trans,rots=_bake_chunk(hands[side],X[side]); rots=np.array(rots)
            for i in range(1,len(rots)):
                rots[i,(rots[i]*rots[i-1]).sum(-1)<0]*=-1
            output['hands'][side]['forearmTranslationM']=np.round(trans,6).tolist()
            output['hands'][side]['localRotations']=np.round(rots.reshape(len(times),-1),7).tolist()
            output['hands'][side]['dofs']=np.round(X[side],7).tolist()
    motion['keys']['anglesRad']=np.round(new_keys,7).tolist()
    assert motion['notes']==baseline['notes'], 'MIDI timing/velocity must stay unchanged'
    for X in candidates.values(): assert np.isfinite(X).all()
    for repeat in repeats:
        assert repeat['start']<repeat['top']<repeat['press']<repeat['strike']
        assert repeat['newMinimum']<.05
        assert abs(repeat_profile(repeat['strike'],repeat['start'],repeat['top'],repeat['press'],repeat['strike'])-1)<1e-12
    assert hashlib.sha256(source.read_bytes()).hexdigest()==source_hash
    stats['sourceSha256']=source_hash
    stats['settings']={'anticipatePose':args.anticipate_pose,'stabilizeHolds':args.stabilize_holds,'support':args.support,'supportTemporal':args.support_temporal,'velocityLimits':args.velocity_limits,'collisionWeight':args.collision,'smoothSigmaFrames':None if args.support else args.smooth,'sampleRate':120,'phrase':args.phrase,'useSongPlan':args.use_song_plan,'transferPlan':args.transfer_plan,'refineContacts':args.refine_contacts or args.surface_contacts,'surfaceContacts':args.surface_contacts,'boundedContacts':args.bounded_contacts,'easeContacts':args.ease_contacts,'sourceFingers':args.source_fingers,'releaseLift':args.release_lift,'padPlacement':args.pad_placement,'prepare':args.prepare,'smoothFingers':args.smooth_fingers,'wristGuide':args.wrist_guide,'frontTouch':args.front_touch,'lowWrist':args.low_wrist,'metricsScope':'same candidate hold intervals, fixed onset anchors; proxy sampled at 30 Hz'}
    stats['wallSeconds']=time.perf_counter()-clock
    stem=f'bigass-p2-articulation-{args.start:g}-{args.end:g}-{args.tag}'
    for suffix,output in [('baseline',baseline),('trial',motion)]:
        output['metadata']['experiment']={'name':stem,'variant':suffix,'fullMeshVerified':False,'physicalEarlyReleases':repeats if suffix=='trial' else []}
        name=stem+'-'+suffix
        (folder/(name+'.motion.json')).write_text(json.dumps(output,separators=(',',':')))
        (folder/(name+'.report.json')).write_text(json.dumps({'preview':True,'previewLabel':'Articulation experiment · hands + keys · not validated','experiment':stats}))
    (ROOT/'tasks'/(stem+'.json')).write_text(json.dumps(stats,indent=2))
    print(json.dumps({k:v for k,v in stats.items() if k not in ('baseline','candidate')},indent=2))
    print(json.dumps({k:{a:b for a,b in stats[k].items() if a!='perNote'} for k in ('baseline','candidate')},indent=2))


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--start',type=float,default=91)
    parser.add_argument('--end',type=float,default=95)
    parser.add_argument('--smooth',type=float,default=2.2)
    parser.add_argument('--tag',default='s22')
    parser.add_argument('--collision',type=float,default=0)
    parser.add_argument('--support',action='store_true')
    parser.add_argument('--support-temporal',action='store_true')
    parser.add_argument('--velocity-limits',action='store_true')
    parser.add_argument('--support-cache')
    parser.add_argument('--low-wrist',action='store_true')
    parser.add_argument('--ease-contacts',action='store_true')
    parser.add_argument('--bounded-contacts',action='store_true')
    parser.add_argument('--pad-placement',action='store_true')
    parser.add_argument('--waiting-clearance',action='store_true')
    parser.add_argument('--settle-chords',action='store_true')
    parser.add_argument('--chord-ik',action='store_true')
    parser.add_argument('--stabilize-holds',action='store_true')
    parser.add_argument('--anticipate-pose',action='store_true')
    parser.add_argument('--quick-gesture',action='store_true')
    parser.add_argument('--gesture',action='store_true')
    parser.add_argument('--transfer-plan',action='store_true')
    parser.add_argument('--release-lift',action='store_true')
    parser.add_argument('--surface-contacts',action='store_true')
    parser.add_argument('--refine-contacts',action='store_true')
    parser.add_argument('--smooth-fingers',action='store_true')
    parser.add_argument('--wrist-guide')
    parser.add_argument('--rig',choices=('v7','v8'),default='v7')
    parser.add_argument('--prepare',action='store_true')
    plans=parser.add_mutually_exclusive_group()
    plans.add_argument('--source-fingers',action='store_true')
    plans.add_argument('--use-song-plan', nargs='?', const='bigass-full-v8-fingering.json', choices=('bigass-full-v8-fingering.json','bigass-p2-sequence-plan.json'))
    parser.add_argument('--phrase',action='store_true')
    parser.add_argument('--front-touch',action='store_true')
    parser.add_argument('--try-fingering',action='store_true')
    args=parser.parse_args()
    if args.stabilize_holds and not args.anticipate_pose:
        parser.error('--stabilize-holds requires --anticipate-pose')
    if args.quick_gesture and not args.gesture:
        parser.error('--quick-gesture requires --gesture')
    if args.transfer_plan and args.use_song_plan != 'bigass-full-v8-fingering.json':
        parser.error('--transfer-plan requires the full v8 fingering plan')
    run(args)
