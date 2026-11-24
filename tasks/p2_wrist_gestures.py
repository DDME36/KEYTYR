"""Choose chord shapes and a wrist gesture through physical press, hold and recovery."""
from itertools import combinations, groupby
import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.optimize import least_squares


def plan_gestures(motion, side, poses, times, hs, keyboard, fit_shape=False):
    contacts=[c for c in motion['contacts'] if c['hand']==side]
    velocities={n['id']:n['velocity'] for n in motion['notes']}
    guide=gaussian_filter1d(poses[:,:3],4,axis=0,mode='nearest')
    lift=np.zeros(len(times))
    load=np.zeros(len(times))
    weighted=np.zeros(len(times))
    weights=np.zeros(len(times))
    gestures=[]
    shape_shift=np.zeros_like(poses)
    shape_weight=np.zeros(len(times))
    for on,group in groupby(sorted(contacts,key=lambda c:c['phases']['hold'][0]),lambda c:c['phases']['hold'][0]):
        chord=sorted(group,key=lambda c:int(c['keyId'][3:]),reverse=side=='L')
        if on<times[0] or on>times[-1] or len(chord)>5:
            continue
        press=min(c['phases']['press'][0] for c in chord)
        off=max(c['phases']['hold'][1] for c in chord)
        busy=[c for c in contacts if c not in chord and c['phases']['press'][0]<off and c['phases']['release'][1]>press+1e-7]
        row=np.argmin(abs(times-on))
        pose=poses[row].copy()
        pose[9:13]*=.20
        fk=hs.h.fk(pose)
        pads=[]
        original_pads=[]
        source_fk=hs.h.fk(poses[row])
        for f in range(5):
            cloud=fk['p'][f,2]+hs.tips[f]@fk['R'][f,2].T
            pads.append(cloud[np.argmin(cloud[:,1]),0])
            source_cloud=source_fk['p'][f,2]+hs.tips[f]@source_fk['R'][f,2].T
            original_pads.append(source_cloud[np.argmin(source_cloud[:,1])])
        key_x=np.array([keyboard.rest_pos[keyboard.index(int(c['keyId'][3:])),0] for c in chord])
        old=tuple(c['finger'] for c in chord)
        best=np.inf
        selected=old
        chosen_pose=None
        shift=0.
        for fingers in combinations(range(1,6),len(chord)):
            if set(fingers)&{c['finger'] for c in busy}:
                continue
            if len(chord)>1 and np.ptp(key_x)>.145 and (fingers[0]!=1 or fingers[-1]!=5):
                continue
            dx=key_x-np.array([pads[f-1] for f in fingers])
            translation=np.clip(np.mean(dx),-.014,.014)
            remaining=dx-translation
            cost=np.linalg.norm(remaining)+.25*abs(translation)+.003*sum(a!=b for a,b in zip(fingers,old))
            reach=[]
            for f,c in zip(fingers,chord):
                ki=keyboard.index(int(c['keyId'][3:]))
                R,o=keyboard.frame(ki,keyboard.max_angle[ki])
                local=R.T@(original_pads[f-1]+[translation,0,0]-o)
                reach.append(np.linalg.norm(local-keyboard.project(ki,local)))
            cost+=1.4*max(reach)+.35*sum(reach)
            if len(chord)==1:
                cost+=.009*abs(fingers[0]-3)
            fitted=None
            if fit_shape and len(chord)>=2:
                stride=poses[row].copy()
                neutral=stride.copy()
                neutral[9:13]*=.12
                start=neutral.copy()
                start[0]+=translation
                pads_local=[]
                goals=[]
                for f,c in zip(fingers,chord):
                    ki=keyboard.index(int(c['keyId'][3:]))
                    R,o=keyboard.frame(ki,keyboard.max_angle[ki])
                    # Anchor to the playable surface with room for the full finger pad.
                    local=keyboard.project(ki,R.T@(original_pads[f-1]-o))
                    local[0]*=.48
                    goals.append(o+R@keyboard.project(ki,local))
                    cloud=hs.tips[f-1]
                    pads_local.append(cloud[np.argmin((cloud@source_fk['R'][f-1,2].T)[:,1])])
                fingers0=np.array(fingers)-1
                penalty=np.r_[np.full(3,.16),np.full(5,.007),np.full(5,.012),np.full(16,.003)]
                # Compare the shapes after the joints and wrist actually reach the keys.
                def residual(x,jac=False):
                    state=hs.h.fk(x)
                    pts=np.array([state['p'][f,2]+state['R'][f,2]@p for f,p in zip(fingers0,pads_local)])
                    if jac:
                        return np.vstack((hs._pj(hs._axes(x,state),pts,fingers0,3).reshape(-1,len(x)),np.diag(penalty)))
                    return np.r_[(pts-goals).ravel(),penalty*(x-neutral)]
                lower=np.maximum(hs.lo,stride-np.r_[np.full(3,.035),np.full(26,.65)])
                upper=np.minimum(hs.hi,stride+np.r_[np.full(3,.035),np.full(26,.65)])
                result=least_squares(residual,np.clip(start,lower,upper),jac=lambda x:residual(x,True),
                                     bounds=(lower,upper),max_nfev=25)
                fitted=result.x
                error=np.linalg.norm(residual(fitted)[:3*len(chord)].reshape(-1,3),axis=1).max()
                cost=.10*cost+5*error+.020*np.max(np.abs(fitted[9:13]))+.15*abs(fitted[0]-stride[0])
                translation=fitted[0]-stride[0]
            if cost<best:
                best,selected,shift=cost,fingers,translation
                chosen_pose=fitted
        for c,f in zip(chord,selected):
            c['finger']=f
            motion['assignments'][c['noteId']]['finger']=f
        velocity=max(velocities[c['noteId']] for c in chord)
        previous=max((c['phases']['hold'][1] for c in contacts if c['phases']['hold'][0]<on),default=press-.14)
        support=any(c['phases']['hold'][0]<press<c['phases']['hold'][1] for c in contacts)
        # A held fingertip can act as pivot. Use a lower arc while it supports the hand.
        peak=(.004 if support else .010)*(.6+.4*velocity)
        lead=.12 if len(chord)>1 else .095
        u=np.clip((times-press+lead)/lead,0,1)
        arc=peak*np.sin(np.pi*u)**2
        if previous>press-lead:
            arc[times<previous]*=.55
        lift=np.maximum(lift,arc)
        down=np.clip((times-press)/max(.012,on-press),0,1)
        unload=np.clip((on+.09-times)/.09,0,1)
        load=np.maximum(load,(.0015+.0025*velocity)*down**2*(3-2*down)*unload**2*(3-2*unload))
        fade=np.clip((off+.09-times)/.09,0,1)
        influence=u*u*(3-2*u)*fade*fade*(3-2*fade)
        if chosen_pose is not None:
            # Blend the common chord posture in before the key starts moving; release with the first finger.
            first_off=min(c['phases']['hold'][1] for c in chord)
            shape=influence*smooth_fade(times,first_off)
            shape_shift+=shape[:,None]*(chosen_pose-poses[row])
            shape_weight+=shape
        weighted+=influence*shift
        weights+=influence
        gestures.append(dict(hand=side,on=on,keys=[c['keyId'] for c in chord],old=old,new=selected,
                             liftMm=peak*1000,wristShiftMm=shift*1000))
    guide[:,0]+=gaussian_filter1d(0.65*weighted/np.maximum(weights,1),2)
    guide[:,1]+=lift-load
    if fit_shape:
        poses+=shape_shift/np.maximum(1,shape_weight[:,None])
        np.clip(poses,hs.lo,hs.hi,out=poses)
    return guide,gestures


def smooth_fade(times,end):
    u=np.clip((end+.09-times)/.09,0,1)
    return u*u*(3-2*u)
