"""Fit an anticipatory wrist path and key contacts using the hand's analytic point Jacobians."""
import numpy as np
from scipy.ndimage import gaussian_filter1d


def fit_gesture(hs, poses, targets, guide, dt):
    count=len(poses)
    # Interpolate poses at 60 Hz; keep the existing 120 Hz key and event timeline.
    rows=np.unique(np.r_[np.arange(0,count,2),count-1]).astype(int)
    out=poses.copy()
    by_frame=[[] for _ in poses]
    for (i,f),(weight,target,v,_) in targets.items():
        if weight>.001:
            by_frame[i].append((f,weight,target,hs.tips[f][v]))
    last=poses[0].copy()
    scale=np.r_[np.full(3,.008),np.full(26,.16)]
    for i in rows:
        desired=poses[i].copy()
        desired[:3]=guide[i]
        fingers=by_frame[i]
        contact_weight={f:w for f,w,*_ in fingers}
        for f in range(1,5):
            desired[8+f]*=.10+.48*contact_weight.get(f,0.)
        pose=np.clip(.7*last+.3*desired,hs.lo,hs.hi)
        stiffness=np.r_[[1.1,1.15,1.0],np.full(5,.70),np.full(5,.8),np.full(16,.44)]
        for iteration in range(6):
            fk=hs.h.fk(pose)
            axes=hs._axes(pose,fk)
            jac=[np.diag(stiffness),np.eye(len(pose))*.72]
            rhs=[stiffness*(desired-pose)/scale,.72*(last-pose)/scale]
            for f,w,target,pad in fingers:
                tip=fk['p'][f,2]+fk['R'][f,2]@pad
                factor=w/.0014
                jac.append(hs._pj(axes,tip,f,3)[0]*scale*factor)
                rhs.append((target-tip)*factor)
            A=np.vstack(jac)
            b=np.concatenate(rhs)
            step=np.linalg.solve(A.T@A+.1*np.eye(len(pose)),A.T@b)
            updated=np.clip(pose+scale*np.clip(step,-1,1),hs.lo,hs.hi)
            if np.max(abs(updated-pose)/scale)<.005:
                break
            pose=updated
        out[i]=pose
        last=pose.copy()
    out=np.stack([np.interp(np.arange(count),rows,out[rows,j]) for j in range(out.shape[1])],axis=1)
    assert np.isfinite(out).all()
    return out
