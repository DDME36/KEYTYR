"""Limit contact-fit corrections around sampled collision regressions on the actual baked rig."""
import numpy as np

from metrics import mesh_check
from motion import sample_dofs


def guarded_contact_blend(solvers, source, fitted, schedule, keyboard, times, partial=False):
    dt=times[1]-times[0]
    if dt<=0 or any(not np.isfinite(x).all() for x in fitted.values()):
        raise ValueError('Expected finite poses on an increasing time grid')
    if all(np.array_equal(fitted[s],source[s]) for s in solvers):
        return source,dict(passes=0,selected='unchanged input')
    pairs={s:np.where(h.ff[:,None] & h.ff[None,:] & (h.sph_f[:,None]<h.sph_f[None,:])) for s,h in solvers.items()}
    ctx=dict(schedule=schedule,kb=keyboard,hands={s:h.h for s,h in solvers.items()})

    def sample(frames):
        motion=dict(t0=times[0],step=dt,frameCount=len(times),_dofs=frames)
        skin={}
        mesh_check(motion,ctx,None,min(dt/2,1/120),frame_depths=skin)
        values={}
        for (s,t),depth in skin.items():
            h=solvers[s]
            sph=h.geometry(sample_dofs(motion,s,t))[3]
            a,b=pairs[s]
            gap=np.linalg.norm(sph[a]-sph[b],axis=1)-h.sph_r[a]-h.sph_r[b]
            values[s,t]=np.r_[depth, max(0.,.001-gap.min())*1000]
        return values

    baseline=sample(source)
    limits={}
    for s in solvers:
        source_peak=np.max([v for (side,_),v in baseline.items() if side==s],axis=0)
        # The key-depth limits are the project's existing criteria, relaxed only
        # up to the peak already present in this hand of the input performance.
        limits[s]=np.maximum(source_peak,[1.,2.,0.,0.])+.0001
    masks={s:np.ones(len(times)) for s in solvers}
    current=fitted
    for iteration in range(5):
        bad={s:[] for s in solvers}
        for (s,t),value in sample(current).items():
            # For self contact, preserve the input margin locally as well.
            ceiling=limits[s].copy()
            base=baseline[s,t]
            ceiling[3]=min(ceiling[3],base[3]+.05)
            over=value>ceiling
            if over.any():
                keep=0.
                if partial and iteration<3:
                    room=np.maximum(0.,ceiling[over]-base[over])
                    ratio=np.min(room/np.maximum(value[over]-base[over],1e-9))
                    keep=.85*np.clip(ratio,0.,1.)*np.interp(t,times,masks[s])
                bad[s].append((t,keep))
        if not any(bad.values()):
            return current,dict(passes=iteration+1,meanFraction={s:float(w.mean()) for s,w in masks.items()})
        for s,events in bad.items():
            if not events:
                continue
            # A flat cap covers both frames used for interpolation.
            # Ease out over either side to avoid an abrupt change of joint velocity.
            for t,keep in events:
                u=np.clip((abs(times-t)-dt)/.11,0,1)
                masks[s]=np.minimum(masks[s],keep+(1.-keep)*u*u*(3-2*u))
        current={s:source[s]+masks[s][:,None]*(fitted[s]-source[s]) for s in masks}
    return source,dict(passes=5,selected='input after failed verification')
