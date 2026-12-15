"""Plan clearance of a free hand over the hand currently supporting a note."""
import numpy as np
from scipy.ndimage import gaussian_filter1d, maximum_filter1d


def clear_waiting_hand(poses,solvers,contacts,times):
    dt=times[1]-times[0]
    freedom={}
    for side in poses:
        distance=np.full(len(times),np.inf)
        for note in contacts:
            if note['hand']==side:
                start,end=note['phases']['press'][0],note['phases']['release'][1]
                distance=np.minimum(distance,np.maximum(start-times,times-end))
        u=np.clip(distance/.075,0,1)
        freedom[side]=u*u*(3-2*u)
    required={s:np.zeros(len(times)) for s in poses}
    for i in range(0,len(times),2):
        side=max(poses,key=lambda s:freedom[s][i])
        if freedom[side][i]<.05:
            continue
        other='R' if side=='L' else 'L'
        a,b=[solvers[s].geometry(poses[s][i])[3] for s in (side,other)]
        delta=a[:,None]-b[None]
        radius=solvers[side].sph_r[:,None]+solvers[other].sph_r+.001
        collide=np.sum(delta**2,axis=2)<radius**2
        if collide.any():
            horizontal=delta[:,:,0]**2+delta[:,:,2]**2
            dy=np.sqrt(np.maximum(radius**2-horizontal,0))-delta[:,:,1]
            required[side][i]=np.clip(dy[collide].max()/freedom[side][i],0,.045)
    peaks={}
    for side,values in required.items():
        envelope=maximum_filter1d(values,size=2*round(.05/dt)+1,mode='nearest')
        lift=freedom[side]*gaussian_filter1d(envelope,.022/dt,mode='nearest')
        poses[side][:,1]+=lift
        peaks[side]=float(lift.max()*1000)
    return peaks
