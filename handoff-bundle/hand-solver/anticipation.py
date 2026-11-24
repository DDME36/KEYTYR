"""Jointly prepare incoming strikes and maintain outgoing holds before baking a performance."""
import numpy as np
from scipy import sparse
from scipy.ndimage import gaussian_filter1d
from scipy.optimize import minimize, Bounds
from scipy.interpolate import PchipInterpolator


def distal_clearance_jacobian(hs, fk, axes):
    """Signed clearance from a 78 degree sagittal tilt, with its DOF derivatives."""
    heading = fk['p'][2, 0] - fk['wrist_p']
    heading[1] = 0.
    length = max(np.linalg.norm(heading), 1e-8)
    heading /= length
    heading_jac = hs._pj(axes, fk['p'][2, 0], 2, 0)[0]
    heading_jac[:, :3] = 0.
    heading_jac[1] = 0.
    heading_jac = (heading_jac - np.outer(heading, heading @ heading_jac)) / length
    plane = heading.copy()
    plane[1] = 1. / np.tan(np.deg2rad(78.))
    for f in range(1, 5):
        direction = fk['R'][f, 2, :, 1]
        yield direction @ plane, plane @ hs._dj(axes, direction, f) + direction @ heading_jac


def finger_surface_probes(hs, include_arm=False):
    """Representative outer skin points on each finger segment, expressed in its bone frame."""
    from metrics import Skin
    skin = Skin(hs.h)
    pose = hs.home
    fk = hs.h.fk(pose)
    vertices = skin.vertices(pose)
    offsets, fingers, joints = [], [], []
    directions = np.array([(x,y,z) for x in (-1,0,1) for y in (-1,0,1)
                           for z in (-1,0,1) if (x,y,z)!=(0,0,0)])
    bones = [(f,j,2+3*f+j,fk['p'][f,j],fk['R'][f,j]) for f in range(5) for j in range(3)]
    if include_arm:
        bones += [(-2,0,0,fk['forearm_p'],fk['forearm_R']), (-1,0,1,fk['wrist_p'],fk['wrist_R'])]
    for f,j,bone,origin,rotation in bones:
        points = (vertices[skin.dominant==bone]-origin) @ rotation
        # Include intermediate cross sections along each bone, especially the long forearm.
        for band in np.array_split(points[np.argsort(points[:,1])],12 if f<0 else 3):
            if len(band):
                shell = band[np.unique(np.argmax(band @ directions.T,axis=0))]
                offsets.extend(shell)
                fingers.extend([f]*len(shell))
                joints.extend([j]*len(shell))
    return np.asarray(offsets),np.asarray(fingers),np.asarray(joints)


def anticipate(hs, original, targets, times, keyboard, angles, columns, other, other_poses, stabilize_holds=False, anatomical=False, skin_contact=False, arrival=False):
    if len(times) < 3:
        return original.copy()
    knots = np.unique(np.r_[np.arange(0, len(times), max(1,round(1/(60*(times[1]-times[0]))))), len(times)-1])
    # Fit in millimetres and roughly equivalent degrees of fingertip travel.
    scale = np.r_[np.full(3, .001), np.full(26, .025)]
    prior = gaussian_filter1d(original, .09 / (times[1]-times[0]), axis=0, mode='nearest')[knots]
    poses = np.clip(prior,hs.lo,hs.hi)
    live = [[(f, *targets[i, f][:3]) for f in range(5) if (i, f) in targets] for i in knots]
    keys = np.array(sorted({k for p in prior for k in keyboard.near(p[0]-.23, p[0]+.23)}))
    frames = [keyboard.frames(keys, np.array([angles[i,columns['Key'+str(k+21)]] if 'Key'+str(k+21) in columns else 0. for k in keys])) for i in knots]
    opposite = [other.geometry(other_poses[i])[3] for i in knots]
    n = len(knots)
    dt = np.diff(times[knots])
    velocity = sparse.diags([-1/dt, 1/dt], [0,1], shape=(n-1,n)).tocsr()
    accel = (velocity[1:]-velocity[:-1]).multiply((2/(dt[:-1]+dt[1:]))[:,None])
    smooth = sparse.kron(.035**2 * (velocity.T@velocity) + .045**4 * (accel.T@accel), sparse.eye(29)).tocsc()
    if stabilize_holds:
        wrist_mask = sparse.diags(np.r_[np.ones(3),np.zeros(26)])
        smooth += sparse.kron(.095**4*(accel.T@accel),wrist_mask,format='csc')
    if arrival:
        angular = sparse.diags(np.r_[np.zeros(3),np.ones(26)])
        smooth += sparse.kron(.085**4*(accel.T@accel),angular,format='csc')
        difference = sparse.kron(sparse.diags([-np.ones(n-1), np.ones(n-1)], [0,1], shape=(n-1,n)), sparse.eye(29),format='csr')
        step_limit = np.deg2rad(8)*120*dt[:,None]/scale
        step_limit[:,:3] = np.inf
    if anatomical:
        pair_a,pair_b=np.where(hs.ff[:,None] & hs.ff[None,:] & (hs.sph_f[:,None]<hs.sph_f[None,:]))
        pair_r=hs.sph_r[pair_a]+hs.sph_r[pair_b]
    if skin_contact:
        offsets, probe_f, probe_j = finger_surface_probes(hs, include_arm=arrival)
        own = np.full((n,5),-1,dtype=int)
        for j,i in enumerate(knots):
            for f in range(5):
                target=targets.get((i,f))
                if target is not None and len(target)>3:
                    own[j,f]=target[3]
    for _ in range(18):
        blocks, rhs = [], []
        for j, pose in enumerate(poses):
            fk, _, _, spheres = hs.geometry(pose)
            axes = hs._axes(pose, fk)
            jac = [np.eye(29)*.35]
            delta = [.35*(prior[j]-pose)/scale]
            if anatomical:
                # Constrain the distal axis against the moving palm heading. Both
                # rotate with the wrist, so include both terms in the derivative.
                for clearance, derivative in distal_clearance_jacobian(hs, fk, axes):
                    if clearance < 0:
                        jac.append(140. * derivative[None, :] * scale)
                        delta.append(np.array([-140. * clearance]))
                # Opposite-hand separation cannot prevent two fingers of this
                # hand intersecting. Include relative motion of BOTH sphere centers.
                pair_vector=spheres[pair_a]-spheres[pair_b]
                norm=np.linalg.norm(pair_vector,axis=1)
                gap=norm-pair_r
                margin=.003 if arrival else .0018
                near=gap<margin
                if np.any(near):
                    ia,ib=pair_a[near],pair_b[near]
                    diff=hs._pj(axes,spheres[ia],hs.sph_f[ia],hs.sph_j[ia]+1)-hs._pj(axes,spheres[ib],hs.sph_f[ib],hs.sph_j[ib]+1)
                    normals=pair_vector[near]/np.maximum(norm[near,None],1e-9)
                    separation=12000. if arrival else 6000.
                    jac.append(separation*np.einsum('ij,ijk->ik',normals,diff)*scale)
                    delta.append(separation*(margin-gap[near]))
            for f,w,target,v in live[j]:
                point = fk['p'][f,2]+fk['R'][f,2]@hs.tips[f][v]
                jac.append(w*4500*hs._pj(axes,point,f,3)[0]*scale)
                delta.append(w*4500*(target-point))
            rot, origin = frames[j]
            if skin_contact:
                cloud = fk['p'][probe_f,probe_j]+np.einsum('nij,nj->ni',fk['R'][probe_f,probe_j],offsets)
                if arrival:
                    for owner,bone in ((-2,'forearm'),(-1,'wrist')):
                        section = probe_f==owner
                        cloud[section] = fk[bone+'_p']+offsets[section]@fk[bone+'_R'].T
                        over = section & (cloud[:,2]>=keyboard.rest_pos[:,2].min()-keyboard.half[:,2].max()) & (cloud[:,2]<=np.max(keyboard.rest_pos[:,2]+keyboard.half[:,2]))
                        if np.any(over):
                            v = np.flatnonzero(over)[np.argmin(cloud[over,1])]
                            rise = hs.key_top+.002-cloud[v,1]
                            if rise>0:
                                jac.append(17000.*hs._pj(axes,cloud[v],owner,0)[0,1:2]*scale)
                                delta.append(np.array([17000.*rise]))
                ids = np.flatnonzero(cloud[:,1]<.023)
                if len(ids):
                    # Only test keys within the low skin's lateral span in this frame.
                    keys_here = np.flatnonzero((origin[:,0]>=cloud[ids,0].min()-.025)&(origin[:,0]<=cloud[ids,0].max()+.025))
                    if len(keys_here):
                        kk=keys[keys_here]
                        distances=keyboard.signed_distance(cloud[ids],np.zeros(len(ids)),kk,None,frames=(rot[keys_here],origin[keys_here]))
                        allowed=(probe_f[ids,None]>=0)&(probe_j[ids,None]>0)&(own[j,probe_f[ids],None]==kk)
                        residual=np.where(allowed,-.001,.0004)-distances
                        # One worst vertex per bone and key avoids mesh-density bias.
                        pi,ki=np.where(residual>0)
                        if len(pi):
                            order=np.argsort(-residual[pi,ki])
                            bone=3*probe_f[ids[pi]]+probe_j[ids[pi]]
                            keep=order[np.unique((bone*len(kk)+ki)[order],return_index=True)[1]]
                            pi,ki=pi[keep],ki[keep]
                            v=ids[pi]
                            gradient=keyboard.sd_grad(cloud[v],kk[ki],rot[keys_here[ki]],origin[keys_here[ki]])
                            deriv=hs._pj(axes,cloud[v],probe_f[v],probe_j[v]+1)
                            strength=10500. if arrival else 4400.
                            jac.append(strength*np.einsum('ij,ijk->ik',gradient,deriv)*scale)
                            delta.append(strength*residual[pi,ki])
            sd = keyboard.signed_distance(spheres, hs.sph_r, keys, None, frames=frames[j])
            nearest = np.argmin(sd,axis=1)
            distance = sd[np.arange(len(spheres)),nearest]
            body = keyboard.body_distance(spheres,hs.sph_r)
            for is_case, gap in ((False,distance),(True,body)):
                ids = np.flatnonzero(gap < .001)
                if not len(ids):
                    continue
                pts = spheres[ids]
                k = nearest[ids]
                grad = keyboard.body_grad(pts) if is_case else keyboard.sd_grad(pts,keys[k],rot[k],origin[k])
                deriv = hs._pj(axes,pts,hs.sph_f[ids],hs.sph_j[ids]+1)
                jac.append(1200*np.einsum('ij,ijk->ik',grad,deriv)*scale)
                delta.append(1200*(.001-gap[ids]))
            vectors = spheres[:,None]-opposite[j][None,:]
            norms = np.linalg.norm(vectors,axis=2)
            gaps = norms-hs.sph_r[:,None]-other.sph_r[None,:]
            neighbors = np.argmin(gaps,axis=1)
            ids = np.flatnonzero(gaps[np.arange(len(spheres)),neighbors] < .002)
            if len(ids):
                k = neighbors[ids]
                normal = vectors[ids,k]/np.maximum(norms[ids,k,None],1e-9)
                deriv = hs._pj(axes,spheres[ids],hs.sph_f[ids],hs.sph_j[ids]+1)
                jac.append(2200*np.einsum('ij,ijk->ik',normal,deriv)*scale)
                delta.append(2200*(.002-gaps[ids,k]))
            A = np.vstack(jac)
            blocks.append(A.T@A+.25*np.eye(29))
            rhs.append(A.T@np.concatenate(delta))
        system = smooth + sparse.block_diag(blocks,format='csc')
        b = np.concatenate(rhs)-smooth@(poses/scale).ravel()
        if arrival:
            change=np.diff(poses/scale,axis=0)
            excess=(change-np.clip(change,-step_limit*.94,step_limit*.94)).ravel()
            active=np.flatnonzero(excess)
            if len(active):
                D=difference[active]
                system+=400.*(D.T@D)
                b-=400.*(D.T@excess[active])
        # Scale the box-constrained step so joints already at their limits cannot absorb reach.
        diag = np.sqrt(system.diagonal())
        def quadratic(z):
            x = z/diag
            Ax = system@x
            return x@(.5*Ax-b), (Ax-b)/diag
        lower = np.maximum(-12,(hs.lo-poses)/scale).ravel()*diag
        upper = np.minimum(12,(hs.hi-poses)/scale).ravel()*diag
        res = minimize(quadratic,np.zeros_like(b),jac=True,method='L-BFGS-B',
                       bounds=Bounds(lower,upper),options={'maxiter':90,'ftol':1e-10,'maxcor':5})
        step = (res.x/diag).reshape(poses.shape)
        poses = np.clip(poses+.65*scale*np.clip(step,-12,12),hs.lo,hs.hi)
    result = PchipInterpolator(times[knots],poses,axis=0)(times)
    assert np.isfinite(result).all()
    return result
 

def _solve_window(data, span):
    solvers,poses,targets,times,keyboard,angles,columns,anatomical,skin_contact = data
    a,b,strong = span
    solved = {}
    for side,other in (('L','R'),('R','L')):
        local = {(i-a,f):targets[side][i,f] for i in range(a,b) for f in range(5) if (i,f) in targets[side]}
        solved[side] = anticipate(solvers[side],poses[side][a:b],local,times[a:b],keyboard,
                                  angles[a:b],columns,solvers[other],solved.get(other,poses[other][a:b]),strong,anatomical,skin_contact)
    return solved


def _init_window_worker(data):
    global _window_data
    _window_data = data


def _worker_window(span):
    return _solve_window(_window_data,span)


def prepare_performance(solvers, poses, anchors, schedule, keyboard, times, fit_pad=False, stabilize_holds=None, decision=None, progress=None, workers=1, anatomical=False, skin_contact=False, plan_hold_depth=False, travel_approach=False):
    """Prepare every strike on the physical schedule. Blend overlapping solutions before baking."""
    if len(times) < 3:
        return poses
    dt = times[1]-times[0]
    keys = list(schedule.keys)
    columns = {f'Key{k+21}': i for i,k in enumerate(keys)}
    # Each key's track is independent, including repetitions.
    angles = np.zeros((len(times),len(keys)))
    for column,key in enumerate(keys):
        for event in schedule.key_events[key]:
            a,b = np.searchsorted(times,[event['touch']-dt,event['end']+dt])
            angles[a:b,column] = [schedule.key_angle(key,t) for t in times[a:b]]
    targets = {side:{} for side in solvers}
    strikes = {side:[] for side in solvers}
    holds = {side:[] for side in solvers}
    planned_anchors = {side:{} for side in solvers}
    for side,hs in solvers.items():
        for finger in range(5):
            previous_end = -np.inf
            for e in sorted(schedule.finger[side][finger+1],key=lambda e:e['on']):
                v, local = anchors[side][e['id']]
                key = e['key']
                frame = int(np.clip(round((e['on']-times[0])/dt),0,len(times)-1))
                rot,origin = keyboard.frame(key,angles[frame,columns[f'Key{key+21}']])
                strikes[side].append((frame,finger,key,rot,origin))
                fixed = keyboard.project(key,np.asarray(local))
                if plan_hold_depth:
                    # A pianist can land further in on the SAME key when the next
                    # chord draws the wrist back. Choose once, before contact.
                    begin,stop=np.searchsorted(times,[e['on'],e['off']])
                    if stop-begin>=3:
                        grid=np.unique(np.linspace(begin,stop-1,min(12,stop-begin)).round().astype(int))
                        depths=[]
                        for i in grid:
                            fk=hs.h.fk(poses[side][i])
                            tip=fk['p'][finger,2]+fk['R'][finger,2]@hs.tips[finger][v]
                            r,o=keyboard.frame(key,angles[i,columns[f'Key{key+21}']])
                            depths.append(((tip-o)@r)[2])
                        middle=np.mean(np.percentile(depths,[10,90]))
                        spot=fixed.copy()
                        spot[2]+=np.clip(middle-fixed[2],-.016,.016)
                        fixed=keyboard.project(key,spot)
                if fit_pad:
                    # Estimate the footprint in the moving key frame at strike. Fit it to
                    # either playable rectangle; prefer the smallest reachable displacement.
                    fk = hs.h.fk(poses[side][frame])
                    pad = (hs.tips[finger]-hs.tips[finger][v])@fk['R'][finger,2].T@rot
                    options = []
                    for lo,hi in ((keyboard.region_lo[key],keyboard.region_hi[key]),
                                  (keyboard.region2_lo[key],keyboard.region2_hi[key])):
                        lower = lo[[0,2]]-pad[:,[0,2]].min(0)+.001
                        upper = hi[[0,2]]-pad[:,[0,2]].max(0)-.001
                        middle = .5*(lower+upper)
                        spot = fixed.copy()
                        spot[[0,2]] = np.clip(fixed[[0,2]],np.minimum(lower,middle),np.maximum(upper,middle))
                        spot[1] = lo[1]
                        score = np.linalg.norm(spot-fixed)+2*np.maximum(0,lower-upper).sum()
                        options.append((score,spot))
                    fixed = min(options,key=lambda op:op[0])[1]
                planned_anchors[side][e['id']] = [int(v),fixed.tolist()]
                if stabilize_holds is not False:
                    begin = times.searchsorted(e['on'])
                    stop = times.searchsorted(e['off'],side='right')
                    holds[side].append((begin,stop,finger,int(v),key))
                touch,end = e['touch'],e['end']
                lead = max(dt,min(.14,touch-previous_end))
                if travel_approach:
                    # Left/right distance to the incoming chord sets the time budget.
                    # Anchor the path to the input pose once, without retargeting at every frame.
                    available=max(0.,touch-previous_end)
                    probe_t=touch-min(.24,available)
                    probe_i=int(np.clip(np.searchsorted(times,probe_t),0,len(times)-1))
                    fk=hs.h.fk(poses[side][probe_i])
                    tip=fk['p'][finger,2]+fk['R'][finger,2]@hs.tips[finger][v]
                    destination=origin+rot@fixed
                    distance=np.linalg.norm((tip-destination)[[0,2]])
                    lead=max(dt,min(available,np.clip(.09+distance/.52,.09,.30)))
                    launch_i=int(np.clip(np.searchsorted(times,touch-lead),0,len(times)-1))
                    fk=hs.h.fk(poses[side][launch_i])
                    launch=fk['p'][finger,2]+fk['R'][finger,2]@hs.tips[finger][v]
                previous_end = max(previous_end,end)
                a,b = np.searchsorted(times,[touch-lead,end+.04],side='left')
                for i in range(a,b):
                    t = times[i]
                    u = np.clip(min((t-touch+lead)/lead,(end+.04-t)/.04),0,1)
                    w = u*u*(3-2*u)
                    rot,origin = keyboard.frame(key,angles[i,columns[f'Key{key+21}']])
                    point = origin+rot@fixed
                    point[1] += .005*np.clip((touch-t)/lead,0,1)
                    if travel_approach and t<touch:
                        # Fly over the intervening keys, arriving with zero target velocity.
                        u=np.clip((t-touch+lead)/lead,0.,1.)
                        ease=u*u*(3.-2.*u)
                        point=launch*(1.-ease)+(origin+rot@fixed)*ease
                        point[1]+=min(.014,.003+.12*distance)*16.*u*u*(1.-u)**2
                    prev = targets[side].get((i,finger))
                    if prev is None or w>prev[0]:
                        targets[side][i,finger] = (w,point,int(v),key if touch<=t<=end else -1)
    def solve_windows(strong):
        core = max(4,round(2/dt))
        overlap = max(2,round(.24/dt))
        output = {s:np.zeros_like(x) for s,x in poses.items()}
        total = np.zeros(len(times))
        boundaries = [(start,min(start+core,len(times))) for start in range(0,len(times),core)]
        spans = [(max(0,start-overlap),min(len(times),end+overlap),strong) for start,end in boundaries]
        data = (solvers,poses,targets,times,keyboard,angles,columns,anatomical,skin_contact)
        pool = None
        try:
            if workers>1 and len(spans)>1:
                from concurrent.futures import ProcessPoolExecutor
                pool = ProcessPoolExecutor(min(workers,len(spans)),initializer=_init_window_worker,initargs=(data,))
                outputs = pool.map(_worker_window,spans)
            else:
                outputs = (_solve_window(data,span) for span in spans)
            for (start,end),(a,b,_),solved in zip(boundaries,spans,outputs):
                weight = np.ones(b-a)
                if a<start:
                    weight[:start-a] = np.linspace(0,1,start-a,endpoint=False)
                if end<b:
                    weight[end-a:] = np.linspace(1,0,b-end,endpoint=False)
                for side in solvers:
                    output[side][a:b] += solved[side]*weight[:,None]
                total[a:b] += weight
                if progress and (start//core%5==0 or end==len(times)):
                    progress(f"hold mode={strong}: {end}/{len(times)} frames")
        finally:
            if pool:
                pool.shutdown(cancel_futures=True)
        return {s:x/total[:,None] for s,x in output.items()}

    def quality(frames):
        accelerations = []
        worst_gap = worst_slip = 0.
        for side,x in frames.items():
            accelerations.extend(np.linalg.norm(np.diff(x[:,:3],n=2,axis=0),axis=1)/dt**2)
            hs = solvers[side]
            for frame,f,key,rot,origin in strikes[side]:
                fk = hs.h.fk(x[frame])
                pad = fk['p'][f,2]+hs.tips[f]@fk['R'][f,2].T
                local = (pad-origin)@rot
                gap = min(np.linalg.norm(local-np.clip(local,lo[key],hi[key]),axis=1).min()
                          for lo,hi in ((keyboard.region_lo,keyboard.region_hi),(keyboard.region2_lo,keyboard.region2_hi)))
                worst_gap = max(worst_gap,gap)
            if stabilize_holds is not False:
                for begin,stop,f,vertex,key in holds[side]:
                    first = None
                    for i in range(begin,stop):
                        fk = hs.h.fk(x[i])
                        point = fk['p'][f,2]+fk['R'][f,2]@hs.tips[f][vertex]
                        rot,origin = keyboard.frame(key,angles[i,columns[f'Key{key+21}']])
                        local = ((point-origin)@rot)[[0,2]]
                        if first is None:
                            first = local
                        worst_slip = max(worst_slip,np.linalg.norm(local-first))
        return np.array([np.percentile(accelerations,95),worst_gap,worst_slip])

    baseline = quality(poses)

    def fit(strong):
        corrected = solve_windows(strong)
        for fraction in (1.,.75,.5,.25,.125):
            mixed = {s:poses[s]+fraction*(corrected[s]-poses[s]) for s in poses}
            score = quality(mixed)
            checked = 3 if strong else 2
            if np.all(score[:checked]<=baseline[:checked]+1e-9):
                return mixed,score
        return poses,baseline

    chosen,score = fit(bool(stabilize_holds))
    label = 'hold-stabilized' if stabilize_holds else 'standard'
    if stabilize_holds is None and score[2]>.001:
        alternative,alternative_score = fit(True)
        if alternative_score[2]<score[2] and np.all(alternative_score<=score+1e-9):
            # Validate the final nonlinear blend against the skinned hands before adopting it.
            from metrics import mesh_check
            ctx = dict(schedule=schedule,kb=keyboard,hands={s:h.h for s,h in solvers.items()})
            def penetration(frames):
                motion = dict(t0=times[0],step=dt,frameCount=len(times),_dofs=frames)
                check = mesh_check(motion,ctx,None,1/120)
                return np.array([check[name]['depthMm'] for name in ('collision','contactCompression','case')])
            if np.all(penetration(alternative)<=penetration(chosen)+1e-6):
                chosen,score,label = alternative,alternative_score,'hold-stabilized'
    if chosen is not poses:
        for side in anchors:
            anchors[side].update(planned_anchors[side])
    if decision is not None:
        decision.update(selected=label if chosen is not poses else 'original',wristAccelP95MS2=float(score[0]),
                        strikeGapMm=float(score[1]*1000),holdSlipMm=float(score[2]*1000) if stabilize_holds is not False else None)
    return chosen
