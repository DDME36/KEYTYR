"""Lift free distal pads above key tops while preserving wrist and playing-finger trajectories."""
import numpy as np
from scipy.ndimage import gaussian_filter1d


def clear_free_pads(hs, poses, times, key_angle, finger_events):
    kb = hs.kb
    dt = times[1]-times[0]
    freedom = np.ones((len(times),5))
    for finger, events in finger_events.items():
        for e in events:
            # Preserve the strike, hold and release. Ease corrections over adjacent free frames.
            a,b = np.searchsorted(times,[e['touch']-.07,e['end']+.07])
            t = times[a:b]
            u = np.clip(np.maximum(e['touch']-t,t-e['end'])/.07,0,1)
            freedom[a:b,finger-1] = np.minimum(freedom[a:b,finger-1],u*u*(3-2*u))
    out = poses.copy()
    for _ in range(4):
        offset = np.zeros_like(out)
        for i,x in enumerate(out):
            fk = hs.h.fk(x)
            axes = hs._axes(x,fk)
            for f in np.flatnonzero(freedom[i]>0):
                points = fk['p'][f,2]+hs.tips[f][::3]@fk['R'][f,2].T
                if points[:,1].min()>.02:
                    continue
                keys = kb.near(points[:,0].min()-.002,points[:,0].max()+.002)
                if not len(keys):
                    continue
                rot,origin = kb.frames(keys,np.array([key_angle(k,times[i]) for k in keys]))
                sd = kb.signed_distance(points,np.zeros(len(points)),keys,None,frames=(rot,origin))
                j,col = np.unravel_index(np.argmin(sd),sd.shape)
                if sd[j,col] >= .0005:
                    continue
                normal = rot[col,:,1]
                depth = kb.region_hi[keys[col],1] - normal@(points[j]-origin[col]) + .001
                if depth<=0:
                    continue
                joints = np.arange(13+3*f,16+3*f)
                gradient = (normal@hs._pj(axes,points[j],f,3)[0])[joints]
                offset[i,joints] = np.clip(depth*gradient/(gradient@gradient+.00004),-.14,.14)
        for f in range(5):
            joints = slice(13+3*f,16+3*f)
            step = gaussian_filter1d(offset[:,joints],.028/dt,axis=0,mode='nearest')
            mask = freedom[:,f]>0
            out[mask,joints] = np.clip(out[mask,joints]+step[mask]*freedom[mask,f,None],hs.lo[joints],hs.hi[joints])
    assert np.isfinite(out).all()
    return out
