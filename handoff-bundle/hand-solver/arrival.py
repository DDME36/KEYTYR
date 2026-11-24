"""Offline repair of a missed landing and the neighbouring physical holds."""
import numpy as np
from scipy.ndimage import gaussian_filter1d

from anticipation import anticipate


def ease(u):
    u = np.clip(u, 0., 1.)
    return u*u*u*(10.+u*(-15.+6.*u))


def limit_joint_speed(values,times):
    # Two Lipschitz envelopes spread a fast transition over both sides of the strike.
    low,high=values.copy(),values.copy()
    step=np.deg2rad(8)*120*np.diff(times)
    for i,v in enumerate(step,1):
        low[i]=np.minimum(low[i],low[i-1]+v)
        high[i]=np.maximum(high[i],high[i-1]-v)
    for i in range(len(step)-1,-1,-1):
        low[i]=np.minimum(low[i],low[i+1]+step[i])
        high[i]=np.maximum(high[i],high[i+1]-step[i])
    return .5*(low+high)


def landing(hand, pose, schedule, keyboard, finger, key, time):
    r,o=keyboard.frame(key,schedule.key_angle(key,time))
    fk=hand.fk(pose)
    cloud=(fk['p'][finger,2]+hand.calib['tips'][finger]@fk['R'][finger,2].T-o)@r
    v=int(cloud[:,1].argmin())
    gap=min(np.linalg.norm(cloud-np.clip(cloud,lo[key],hi[key]),axis=1).min()
            for lo,hi in ((keyboard.region_lo,keyboard.region_hi),(keyboard.region2_lo,keyboard.region2_hi)))
    return v,cloud[v],gap


def held_pad_path(hs,poses,schedule,note,digit,start,stop):
    k=note['key']
    times=schedule.times[start:stop]
    vertex,_,_=landing(hs.h,poses[start],schedule,hs.kb,digit,k,times[0])
    pad=hs.tips[digit][vertex]
    path=[]
    for pose,t in zip(poses[start:stop],times):
        fk=hs.h.fk(pose)
        r,o=hs.kb.frame(k,schedule.key_angle(k,t))
        path.append((fk['p'][digit,2]+fk['R'][digit,2]@pad-o)@r)
    path=np.asarray(path)
    slip=np.linalg.norm((path-path[0])[:,[0,2]],axis=1).max()
    return pad,path,slip


def apply_finger_plan(source, motion, plan_path, hands, keyboard, schedule):
    """Use only complete missed phrases of a matching precomputed full-song proposal."""
    import hashlib
    import json
    from pathlib import Path
    plan=json.loads(plan_path.read_bytes())
    name=plan['song']
    if Path(name).name!=name or not name.endswith('.motion.json'):
        raise ValueError('Expected a sibling full-song motion filename')
    data=(source.parent/name).read_bytes()
    if hashlib.sha256(data).hexdigest()!=plan['sourceSha256']:
        raise ValueError('Fingering plan and original performance differ')
    reference=json.loads(data)
    notes={n['id']:n for n in motion['notes']}
    original={n['id']:n for n in reference['notes']}
    contacts={c['noteId']:c for c in motion['contacts']}
    original_contacts={c['noteId']:c for c in reference['contacts']}
    if any(original.get(k)!=n for k,n in notes.items()) or any(
            k not in original_contacts or c['keyId']!=original_contacts[k]['keyId'] or c['phases']!=original_contacts[k]['phases']
            for k,c in contacts.items()):
        raise ValueError('Clip notes or physical schedule differ from the proposed song')
    rows={r['note']:r for r in plan['transferProposals']}
    changes=[]
    selected=set()
    times=schedule.times
    for group in plan['phraseCoverage']:
        ids=group['notes']
        if group['feasible'] or not all(k in rows and k in contacts for k in ids):
            continue
        proposed={k:(rows[k]['hand'],rows[k]['finger']) for k in ids}
        if any(s not in hands or f not in range(1,6) for s,f in proposed.values()):
            raise ValueError('Invalid hand or finger proposal')
        changed={k for k in ids if proposed[k]!=(contacts[k]['hand'],contacts[k]['finger'])}
        if not changed or any(motion['assignments'][k].get('status')=='locked'
                              or reference['assignments'][k].get('status')=='locked'
                              or notes[k].get('lockedHand',proposed[k][0]) not in (None,proposed[k][0])
                              or notes[k].get('lockedFinger',proposed[k][1]) not in (None,proposed[k][1]) for k in changed):
            continue
        if any(contacts[k]['phases']['press'][0]<times[0] or contacts[k]['phases']['release'][1]>times[-1] for k in ids):
            continue
        misses=[]
        for k in ids:
            c=contacts[k]
            i=times.searchsorted(c['phases']['hold'][0])
            if i<len(times) and times[i]<=c['phases']['hold'][1]:
                s,f=c['hand'],c['finger']-1
                _,_,gap=landing(hands[s],np.asarray(motion['hands'][s]['dofs'][i]),schedule,keyboard,
                                f,keyboard.index(int(c['keyId'][3:])),times[i])
                if gap>.0015:
                    misses.append(k)
        if not misses:
            continue
        # A held finger outside this phrase can already own a proposed slot.
        conflict=False
        for k in changed:
            p=contacts[k]['phases']
            for other,c in contacts.items():
                if k==other or proposed[k]!=proposed.get(other,(c['hand'],c['finger'])):
                    continue
                q=c['phases']
                if min(p['hold'][1],q['hold'][1])-max(p['press'][0],q['press'][0])>1e-6:
                    conflict=True
                    break
        if conflict:
            continue
        selected.update(ids)
        for k in ids:
            s,f=proposed[k]
            c=contacts[k]
            if k in changed:
                changes.append(dict(note=k,previous=[c['hand'],c['finger']],assigned=[s,f]))
                motion['hands'][c['hand']]['solveInfo']['anchors'].pop(k,None)
                c.update(hand=s,finger=f)
                motion['assignments'][k]=dict(hand=s,finger=f,status='ok',source='physical hand transfer trial')
    return changes,selected


def prepare_idle_wrist(fitted, solvers, schedule, repaired):
    times=schedule.times
    for side in fitted:
        other='L' if side=='R' else 'R'
        previous=times[0]
        for e in sorted((e for notes in schedule.finger[side].values() for e in notes), key=lambda e:e['touch']):
            touch=e['touch']
            start=max(previous,touch-.48)
            previous=max(previous,e['end'])
            if touch-start<.22 or not any(s==side and a<=touch<=b for s,a,b in repaired):
                continue
            a,b=times.searchsorted([start,touch])
            if b>=len(times) or b-a<3:
                continue
            own=fitted[side][a:b,:3]
            t=times[a:b]
            goal=fitted[side][b,:3]
            guide=own[0]+ease((t-start)/(touch-start))[:,None]*(goal-own[0])
            # Remove an inward detour only while it brings the idle hand close to its neighbour.
            sign=1 if side=='R' else -1
            dx=sign*(guide[:,0]-own[:,0])
            if dx.max()<.01:
                continue
            near=False
            for i in np.flatnonzero(dx>.01)[::2]:
                left=solvers[side].geometry(fitted[side][a+i])[3]
                right=solvers[other].geometry(fitted[other][a+i])[3]
                gap=np.linalg.norm(left[:,None]-right[None,:],axis=-1)-solvers[side].sph_r[:,None]-solvers[other].sph_r[None,:]
                if gap.min()<.015:
                    near=True
                    break
            if near:
                envelope=ease((t-start)/.075)*ease((touch-t)/.065)
                travel=np.maximum(dx,0.)
                own[:,0]+=sign*travel*envelope
                own[:,1]+=np.minimum(.024,.40*travel)*envelope


def steady_held_pads(fitted,solvers,schedule):
    """Correct residual tangential drift with the holding finger, leaving the wrist free for its neighbours."""
    times=schedule.times
    dt=times[1]-times[0]
    for side,hs in solvers.items():
        poses=fitted[side]
        for digit,notes in schedule.finger[side].items():
            f=digit-1
            cols=[8+f,*range(13+3*f,16+3*f)]
            if f==0:
                cols.append(28)
            for j,e in enumerate(notes):
                if e['touch']<times[0] or e['end']>times[-1]:
                    continue
                # The supporting digit may already be pressing its next key.
                if j and notes[j-1]['off']>e['touch'] or j+1<len(notes) and notes[j+1]['touch']<e['off']:
                    continue
                a=times.searchsorted(e['on'])
                b=times.searchsorted(e['off'],side='right')
                if b-a<3:
                    continue
                k=e['key']
                pad,path,slip=held_pad_path(hs,poses,schedule,e,f,a,b)
                if slip<=.0015:
                    continue
                correction=np.zeros((b-a,len(cols)))
                for i in range(a+1,b):
                    rot,origin=hs.kb.frame(k,schedule.key_angle(k,times[i]))
                    x=poses[i].copy()
                    fk=hs.h.fk(x)
                    point=fk['p'][f,2]+fk['R'][f,2]@pad
                    want=path[0].copy()
                    want[1]=path[i-a,1]
                    target=origin+rot@want
                    for _ in range(3):
                        error=target-point
                        if np.linalg.norm(error)<.00035:
                            break
                        J=hs._pj(hs._axes(x,fk),point,f,3)[0][:,cols]
                        delta=J.T@np.linalg.solve(J@J.T+.000012*np.eye(3),error)
                        offset=np.clip(x[cols]+delta-poses[i,cols],-np.deg2rad(12),np.deg2rad(12))
                        # Some imported takes already exceed a rig limit. Do not snap them to the boundary.
                        x[cols]=np.clip(poses[i,cols]+offset,np.minimum(poses[i,cols],hs.lo[cols]),
                                        np.maximum(poses[i,cols],hs.hi[cols]))
                        fk=hs.h.fk(x)
                        point=fk['p'][f,2]+fk['R'][f,2]@pad
                    correction[i-a]=x[cols]-poses[i,cols]
                correction=gaussian_filter1d(correction,.012/dt,axis=0,mode='nearest')
                correction*=ease((times[a:b]-times[a])/min(.03,max(dt,times[b-1]-times[a])))[:,None]
                until=min(e['off']+.055,notes[j+1]['touch'] if j+1<len(notes) else np.inf)
                stop=max(b,times.searchsorted(until))
                fade=ease((until-times[b:stop])/max(dt,until-times[b-1]))
                change=np.vstack([correction,fade[:,None]*correction[-1]])
                initial=poses[a:stop,cols]
                poses[a:stop,cols]=np.clip(initial+change,np.minimum(initial,hs.lo[cols]),np.maximum(initial,hs.hi[cols]))
                _,_,after=held_pad_path(hs,poses,schedule,e,f,a,b)
                if after>=slip:
                    poses[a:stop,cols]=initial


def repair_arrivals(solvers, poses, schedule, keyboard, changed=(), focus=None):
    times = schedule.times
    fitted = {s: x.copy() for s, x in poses.items()}
    report = []
    columns = {f'Key{k+21}': i for k, i in schedule.columns.items()}
    for side, hs in solvers.items():
        other = 'L' if side == 'R' else 'R'
        events = []
        for digit, notes in schedule.finger[side].items():
            f = digit-1
            for e in notes:
                first = times.searchsorted(e['on'])
                if first == len(times) or times[first] > e['off']:
                    continue
                k = e['key']
                v,local,gap=landing(hs.h,poses[side][first],schedule,keyboard,f,k,times[first])
                fixed = keyboard.project(k,local)
                if gap > .0015:
                    fixed[0] *= .35
                    fixed = keyboard.project(k,fixed)
                events.append((e,f,v,fixed,gap))
        # Only missed attacks create repair windows. Good notes must not extend them across a song.
        groups = []
        for row in sorted(events, key=lambda row: row[0]['touch']):
            e,_,_,_,gap = row
            if focus is not None and e['id'] not in focus:
                continue
            if (gap<=.0015 and e['id'] not in changed) or e['on']<times[0]:
                continue
            if not groups or e['touch']-.20 > groups[-1][1]:
                groups.append([e['touch']-.20,e['end']+.14,[]])
            groups[-1][1] = max(groups[-1][1],e['end']+.14)
            groups[-1][2].append(e['id'])
        for start,end,misses in groups:
            # Include all supporting fingers when shifting the wrist.
            group=[row for row in events if row[0]['off']+.065>=start and row[0]['touch']-.14<=end]
            a,b = np.searchsorted(times,[start,end],side='left')
            t = times[a:b]
            if len(t)<3:
                continue
            seed = poses[side][a:b].copy()
            targets = {}
            busy = np.zeros((len(t),5))
            wrist_delta = np.zeros((len(t),3))
            wrist_weight = np.zeros(len(t))
            for e,f,v,fixed,_ in group:
                k = e['key']
                # Keep contact through hold, then let the old key go before the next press.
                preparation = ease((t-e['touch']+.14)/.14)
                release = ease((e['off']+.065-t)/.065)
                influence = preparation*release
                busy[:,f] = np.maximum(busy[:,f],influence)
                for i in np.flatnonzero(influence>0):
                    r,o = keyboard.frame(k,schedule.key_angle(k,t[i]))
                    target = o+r@fixed
                    contact = e['touch']<=t[i]<=e['off']
                    if not contact:
                        target[1] += .009*(1-influence[i])
                    # A contact outranks an approach even when their envelopes overlap.
                    weight = 3.0 if contact else 1.8*influence[i]
                    if (i,f) not in targets or targets[i,f][0]<weight:
                        targets[i,f] = (weight,target,v,k if contact else -1)
                    if contact:
                        fk = hs.h.fk(seed[i])
                        pad = fk['p'][f,2]+fk['R'][f,2]@hs.tips[f][v]
                        wrist_delta[i] += target-pad
                        wrist_weight[i] += 1.
            sigma = .045/(t[1]-t[0])
            weight = gaussian_filter1d(wrist_weight,sigma,mode='constant')
            shift = gaussian_filter1d(wrist_delta,sigma,axis=0,mode='constant')/np.maximum(weight[:,None],.15)
            seed[:,:3] += np.clip(shift,-.05,.05)
            for f in range(5):
                idx = [8+f,*range(13+3*f,16+3*f)]
                freedom = (1-busy[:,f,None])*.85
                seed[:,idx] += freedom*(hs.home[idx]-seed[:,idx])
            solution = anticipate(hs,seed,targets,t,keyboard,schedule.values[a:b],columns,
                                  solvers[other],fitted[other][a:b],True,True,True,arrival=True)
            blend = ease((t-start)/.10)*ease((end-t)/.095)
            fitted[side][a:b] += blend[:,None]*(solution-fitted[side][a:b])
            fitted[side][a:b,3:] = limit_joint_speed(fitted[side][a:b,3:],t)
            report.append(dict(hand=side,start=float(t[0]),end=float(t[-1]),misses=misses))
    repaired=[(r['hand'],r['start'],r['end']) for r in report]
    prepare_idle_wrist(fitted,solvers,schedule,repaired)
    return fitted,report
