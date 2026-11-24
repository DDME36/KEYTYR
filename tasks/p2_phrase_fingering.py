"""Select a whole fingering sequence for a preview using baked poses and physical holds."""
import numpy as np
from scipy.optimize import least_squares


def plan_phrase(motion, times, poses, hands, solvers, keyboard, coverage=None):
    changes = []
    for side in ('L', 'R'):
        contacts = [c for c in motion['contacts'] if c['hand'] == side]
        pending=list(reversed(list(phrase_groups(contacts))))
        while pending:
            group=pending.pop()
            feasible=choose_group(group, side, motion, times, poses, hands, solvers, keyboard, changes)
            if not feasible and len(group)>1:
                # Isolate a failed chord at a real hand release, preserving all overlapping holds.
                releases=np.maximum.accumulate([c['phases']['release'][1] for c in group[:-1]])
                gaps=np.array([c['phases']['press'][0] for c in group[1:]])-releases
                cut=int(np.argmax(gaps))
                if gaps[cut]>=0:
                    pending.extend((group[cut+1:],group[:cut+1]))
                    continue
            used_ik=False
            if not feasible:
                feasible=choose_group(group,side,motion,times,poses,hands,solvers,keyboard,changes,check_reach=True)
                used_ik=feasible
            if coverage is not None:
                coverage.append(dict(hand=side,notes=[c['noteId'] for c in group],count=len(group),start=group[0]['phases']['press'][0],
                                     feasible=feasible,extraReach=used_ik))
    return changes


def phrase_groups(contacts):
    # A rest resets finger occupancy only after all sustained notes finish releasing.
    group=[]
    free_at=-np.inf
    for contact in sorted(contacts,key=lambda c:c['phases']['press'][0]):
        if group and contact['phases']['press'][0] - free_at >= .20:
            yield group
            group=[]
        group.append(contact)
        free_at=max(free_at,contact['phases']['release'][1])
    if group:
        yield group


def choose_group(contacts, side, motion, times, poses, hands, solvers, keyboard, changes, check_reach=False):
    beam = [(0., (), (None,) * 5)]
    locked={n['id']:n['lockedFinger'] for n in motion.get('notes',[]) if n.get('lockedFinger') is not None}
    for c in contacts:
        key = int(c['keyId'][3:]) - 21
        old = c['finger']
        on, off = c['phases']['hold']
        press = c['phases']['press'][0]
        release = c['phases']['release'][1]
        costs = {old: 0.}
        if times[0] <= press and release <= times[-1]:
            indices = np.unique(np.searchsorted(times, np.linspace(on, off, 5)).clip(0, len(times)-1))
            samples = [hands[side].fk(poses[side][i]) for i in indices]
            R, origin = keyboard.frame(key, keyboard.max_angle[key])
            costs = {}
            for f in range(5):
                cloud = solvers[side].tips[f]
                vertex = np.argmin((samples[0]['p'][f,2] + cloud @ samples[0]['R'][f,2].T)[:,1])
                path = np.array([R.T @ (k['p'][f,2] + k['R'][f,2] @ cloud[vertex] - origin) for k in samples])
                fixed = keyboard.project(key, np.median(path, axis=0))
                distances = np.linalg.norm(path-fixed, axis=1)*1000
                reachable=False
                if check_reach and f+1 != old and 24 < distances[0] <= 42:
                    # Check a nearby alternative against the fixed key target at onset and release.
                    # Allow a small wrist transfer. The downstream simultaneous fit tests supporting fingers.
                    joints=np.r_[0:3,8+f,13+3*f:16+3*f]
                    correction_limit=np.r_[[.018,.006,.012],np.radians([15,24,24,18])]
                    solver=solvers[side]
                    target=origin+R@fixed
                    reachable=True
                    for idx in np.unique(indices[[0,-1]]):
                        q=poses[side][idx].copy()
                        start=q[joints].copy()
                        lower=np.maximum(solver.lo[joints],start-correction_limit)
                        upper=np.minimum(solver.hi[joints],start+correction_limit)
                        if np.any(upper-lower<1e-7):
                            reachable=False
                            break
                        def pad_error(angles):
                            q[joints]=angles
                            fk=hands[side].fk(q)
                            return fk['p'][f,2]+fk['R'][f,2]@cloud[vertex]-target
                        result=least_squares(pad_error,np.clip(start,lower,upper),bounds=(lower,upper),x_scale=correction_limit,max_nfev=16,gtol=1e-9)
                        if np.linalg.norm(result.fun)>.003:
                            reachable=False
                            break
                if f+1 == old or distances[0] <= 24 or reachable:
                    costs[f+1] = float(.6*np.mean(distances)+.4*np.max(distances)+(f+1 != old)*2)
        required=locked.get(c['noteId'])
        if required is None and motion['assignments'][c['noteId']].get('status')=='locked':
            required=old
        if required is not None:
            costs={f:cost for f,cost in costs.items() if f==required}
        candidates = []
        for score, seq, last in beam:
            for finger, cost in costs.items():
                prev = last[finger-1]
                attack=press
                if prev and prev[1] > press+1e-7:
                    if not check_reach or key==prev[0]:
                        continue
                    # Use the gap between playable surfaces, with a 2 mm inset to avoid edge-only contacts.
                    travel_m=key_gap(keyboard,prev[0],key)
                    attack=prev[1]+travel_m/.9
                    key_busy=any(q is not c and q['keyId']==c['keyId'] and
                                 q['phases']['press'][0]<on and q['phases']['release'][1]>press
                                 for q in motion['contacts'])
                    if key_busy or attack-press>.035 or on-attack<.018:
                        continue
                travel = 0.
                if prev:
                    travel = abs(key-prev[0])* .65 / max(.12, min(1., press-prev[1]+.12))
                crossing = sum(8 for f,other in enumerate(last,1) if other and other[1]>press and
                               (finger-f)*(key-other[0])*(1 if side=='R' else -1)<0)
                state = list(last)
                state[finger-1] = (key, release)
                candidates.append((score+cost+travel+crossing+100*(attack-press),seq+((finger,attack),),tuple(state)))
        if not candidates:
            # Boundary contacts can overlap in the source. Retain the original choices until the next rest.
            beam = []
            break
        beam = sorted(candidates, key=lambda x:(x[0],x[1]))[:128]
    if not beam:
        return False
    for c,(finger,attack) in zip(contacts,beam[0][1]):
        previous=c['phases']['press'][0]
        if attack>previous+1e-7:
            c['phases']['approach'][1]=attack
            c['phases']['press'][0]=attack
        if c['finger'] != finger:
            changes.append(dict(note=c['noteId'],old=c['finger'],new=finger))
            c['finger']=finger
            motion['assignments'][c['noteId']]['finger']=finger
    return True


def key_gap(keyboard, previous, current):
    best=np.inf
    for lo_a,hi_a in ((keyboard.region_lo,keyboard.region_hi),(keyboard.region2_lo,keyboard.region2_hi)):
        for lo_b,hi_b in ((keyboard.region_lo,keyboard.region_hi),(keyboard.region2_lo,keyboard.region2_hi)):
            low_a=lo_a[previous]+keyboard.rest_pos[previous]
            high_a=hi_a[previous]+keyboard.rest_pos[previous]
            low_b=lo_b[current]+keyboard.rest_pos[current]
            high_b=hi_b[current]+keyboard.rest_pos[current]
            margin=np.array([.002,0.,.002])
            gap=np.maximum(np.maximum(low_a+2*margin-high_b,low_b+2*margin-high_a),0)
            best=min(best,float(np.linalg.norm(gap[[0,2]])))
    return best
