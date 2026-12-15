"""Fit one settled pose to an uninterrupted held chord, with eased entry and release."""
import numpy as np
from scipy.optimize import least_squares


def settle_chords(hs, poses, side, contacts, events, keyboard, key_angles, columns, times):
    intervals=[(c['phases']['hold'],c['noteId']) for c in contacts
               if c['hand']==side and c['noteId'] in events]
    activity=[tuple(nid for (on,off),nid in intervals if on<=t<=off) for t in times]
    groups=[]
    start=0
    while start<len(times):
        stop=start+1
        while stop<len(times) and activity[stop]==activity[start]:
            stop+=1
        ids=activity[start]
        if len(ids)>=2 and times[stop-1]-times[start]>=.45:
            anchor=(start+stop)//2
            notes=[events[nid] for nid in ids]
            fingers=[entry[1] for entry in notes]
            if len(set(fingers))!=len(fingers):
                start=stop
                continue
            targets=[]
            for _,f,v,key,local in notes:
                column=columns['Key'+str(key+21)]
                R,o=keyboard.frame(key,key_angles[anchor,column])
                targets.append(o+R@local)
            def error(x):
                k=hs.h.fk(x)
                return np.array([k['p'][f,2]+k['R'][f,2]@hs.tips[f][v]-g
                                 for (_,f,v,_,_),g in zip(notes,targets)])
            best=min(range(start,stop,6),key=lambda i:np.linalg.norm(error(poses[i])))
            seed=poses[best].copy()
            keys=keyboard.near(seed[0]-.22,seed[0]+.22)
            frames=keyboard.frames(keys,np.array([key_angles[anchor,columns['Key'+str(k+21)]] if 'Key'+str(k+21) in columns else 0 for k in keys]))
            def residual(x):
                spheres=hs.geometry(x)[3]
                depth=keyboard.signed_distance(spheres,hs.sph_r,keys,None,frames=frames).min(axis=1)
                return np.r_[error(x).ravel(),1.1*np.minimum(depth+.0008,0),
                             (x-seed)*np.r_[np.full(3,.12),np.full(26,.0015)]]
            result=least_squares(residual,np.clip(seed,hs.lo,hs.hi),bounds=(hs.lo,hs.hi),
                                 x_scale=np.r_[np.full(3,.025),np.full(26,.24)],max_nfev=70)
            # Ease back to the dynamic fit before the first finger releases.
            blend=np.minimum(np.clip((times[start:stop]-times[start])/.10,0,1),
                             np.clip((times[stop-1]-times[start:stop])/.10,0,1))
            blend=blend*blend*(3-2*blend)
            poses[start:stop]+=(result.x-poses[start:stop])*blend[:,None]
            groups.append(dict(hand=side,start=float(times[start]),end=float(times[stop-1]),notes=ids,
                               settledContactMaxMm=float(np.linalg.norm(error(result.x),axis=1).max()*1000)))
        start=stop
    return groups
