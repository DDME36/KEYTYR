"""Local simultaneous contact correction for the P2 articulation experiment."""
import numpy as np
from scipy.optimize import least_squares
from scipy.ndimage import gaussian_filter1d


def fit_support(hs, original, targets, kb, keys, columns, times, other_hs, other_original,
                collision=3, stride=3, wrist_range=.04, temporal_mode=False, velocity_limits=False, low_wrist=None, pad_clearance=False, prepare=False, wrist_guide=None, smooth_fingers=False, gesture=None):
    indices = np.r_[0:3, 6:29]
    radius = np.r_[np.full(3, wrist_range), np.full(2, np.radians(10)), np.full(21, np.radians(25))]
    lo, hi = hs.lo[indices], hs.hi[indices]
    knots = np.unique(np.r_[np.arange(0,len(times),stride), len(times)-1]).astype(int)
    offsets = np.zeros((len(knots),len(indices)))
    previous = np.zeros(len(indices))
    previous_pose=original[0,indices].copy()
    if prepare:
        # A symmetric 50 ms window anticipates abrupt wrist transfers in the baked path.
        wrist_path=gaussian_filter1d(original[:,:3],.05/np.median(np.diff(times)),axis=0,mode='nearest')
    costs = []
    for row,i in enumerate(knots):
        base = original[i].copy()
        contacts = [(f,*targets[i,f]) for f in range(5) if (i,f) in targets]
        near = kb.near(base[0]-.23,base[0]+.23)
        angles = np.array([keys[i,columns['Key'+str(k+21)]] if 'Key'+str(k+21) in columns else 0 for k in near])
        frames = kb.frames(near,angles)
        other_spheres = other_hs.geometry(other_original[i])[3]
        # Keep the frame's baseline target as a smooth fade at contact boundaries.
        fk = hs.h.fk(base)
        desired=[]
        for f,weight,target,vertex,nid in contacts:
            point = fk['p'][f,2] + fk['R'][f,2] @ hs.tips[f][vertex]
            desired.append((f,vertex,point+weight*(target-point)))
        lower=np.maximum(lo,base[indices]-radius)
        upper=np.minimum(hi,base[indices]+radius)
        if wrist_guide is not None:
            lower[:3]=np.maximum(lo[:3],wrist_guide[i]-.0001)
            upper[:3]=np.minimum(hi[:3],wrist_guide[i]+.0001)
        if velocity_limits and row:
            dt=times[i]-times[knots[row-1]]
            speed=np.r_[np.full(3,.25),np.full(23,np.radians(600))]
            # The anatomical and speed bounds outrank proximity to the old pose.
            lower=np.maximum(lo,previous_pose-speed*dt)
            upper=np.minimum(hi,previous_pose+speed*dt)
        if np.any(lower>=upper):
            continue
        initial=np.clip(base[indices]+previous,lower+1e-10,upper-1e-10)
        def residual(values):
            x=base.copy();x[indices]=values
            k,tips,_,spheres=hs.geometry(x)
            contact=np.concatenate([k['p'][f,2]+k['R'][f,2]@hs.tips[f][v]-target for f,v,target in desired]) if desired else np.zeros(0)
            delta=values-base[indices]
            pose=delta*np.r_[np.full(3,.12),np.full(23,.0015)]
            if low_wrist is not None:
                pose[1]=.8*(delta[1]+low_wrist[i])
            temporal=(values-previous_pose)*np.r_[np.full(3,.25),np.full(23,.003)] if temporal_mode else (delta-previous)*np.r_[np.full(3,.10),np.full(23,.0015)]
            values_out=[contact,pose,temporal]
            if gesture is not None:
                values_out.append(np.array([.60,1.2,.60])*(values[:3]-gesture[i]))
                # Free fingers can return to neutral; fingers bearing a chord retain their reach.
                spread=np.full(4,.035)
                for f,weight,*_ in contacts:
                    if f>0:
                        spread[f-1]*=1-.88*weight
                values_out.append(spread*x[9:13])
            elif prepare:
                values_out.append(.8*(values[:3]-wrist_path[i]))
            if pad_clearance:
                for f,v,target in desired:
                    # Limit compression of the lowest pad sample against its contact plane.
                    values_out.append(np.array([3*max(0.,target[1]-.0008-tips[f][:,1].min())]))
            if collision:
                distances=kb.signed_distance(spheres,hs.sph_r,near,None,frames=frames).min(axis=1)
                values_out.append(collision*np.maximum(0,-distances-.0008))
                for a,b in hs.ff_idx:
                    distance=np.linalg.norm(spheres[a,None]-spheres[b],axis=-1)-hs.sph_r[a,None]-hs.sph_r[b]
                    values_out.append(collision*np.maximum(0,-distance.min(axis=1)-.0008))
                distance=np.linalg.norm(spheres[:,None]-other_spheres[None],axis=-1)-hs.sph_r[:,None]-other_hs.sph_r[None]
                values_out.append(collision*np.maximum(0,-distance.min(axis=1)-.001))
            return np.concatenate(values_out)
        result=least_squares(residual,initial,bounds=(lower,upper),max_nfev=10,
                             x_scale=np.r_[np.full(3,.02),np.full(23,.2)],ftol=1e-4,xtol=1e-4,gtol=1e-7)
        offsets[row]=result.x-base[indices]
        previous=offsets[row]
        previous_pose=result.x.copy()
        costs.append(float(result.cost))
    correction=np.stack([np.interp(np.arange(len(times)),knots,offsets[:,j]) for j in range(len(indices))],axis=1)
    correction=gaussian_filter1d(correction,1.,axis=0,mode='nearest')
    out=original.copy();out[:,indices]=np.clip(original[:,indices]+correction,lo,hi)
    if (prepare or wrist_guide is not None) and not velocity_limits:
        # Interpolate solved wrist positions; restoring source offsets would restore its jolts.
        fitted=original[knots,:3]+offsets[:,:3]
        out[:,:3]=np.stack([np.interp(np.arange(len(times)),knots,fitted[:,j]) for j in range(3)],axis=1)
    if smooth_fingers:
        fitted=original[knots][:,indices[3:]]+offsets[:,3:]
        angular=np.stack([np.interp(np.arange(len(times)),knots,angle) for angle in fitted.T],axis=1)
        out[:,indices[3:]]=gaussian_filter1d(angular,1.5,axis=0,mode='nearest')
    if velocity_limits:
        fitted=original[knots][:,indices]+offsets
        out[:,indices]=np.stack([np.interp(np.arange(len(times)),knots,fitted[:,j]) for j in range(len(indices))],axis=1)
        out[:,indices]=gaussian_filter1d(out[:,indices],1.,axis=0,mode='nearest')
    elif temporal_mode:
        out[:,indices]=gaussian_filter1d(out[:,indices],1.5,axis=0,mode='nearest')
    assert np.isfinite(out).all()
    if not velocity_limits: assert np.max(np.abs(out[:,:3]-original[:,:3]))<=wrist_range+.005
    if velocity_limits: assert np.max(abs(np.diff(out[:,:3],axis=0)))<=.25*(times[1]-times[0])+1e-8
    return out,{'knots':len(knots),'stride':stride,'wristRangeM':wrist_range,'temporalMode':temporal_mode,'velocityLimits':velocity_limits,'maxCost':max(costs,default=0)}
