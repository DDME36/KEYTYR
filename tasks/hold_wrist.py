"""Fit wrist travel around simultaneous held-pad constraints on the original time grid."""
import numpy as np
from scipy import sparse
from scipy.sparse.linalg import spsolve


def hold_wrist(hand, poses, times, contacts, anchors, kb, angles, columns):
    count = len(times)
    if count < 3:
        return poses.copy()
    dt = times[1]-times[0]
    demand = np.zeros((count,2))
    weight = np.zeros(count)
    fk = {}
    for c in contacts:
        key = kb.index(int(c['keyId'][3:]))
        f = c['finger']-1
        on,off = c['phases']['hold']
        frame = int(np.clip(round((on-times[0])/dt),0,count-1))
        v = anchors[c['noteId']][0]
        pad = hand.calib['tips'][f][v]
        def position(i):
            if i not in fk:
                fk[i] = hand.fk(poses[i])
            k = fk[i]
            return k['p'][f,2]+k['R'][f,2]@pad
        col = columns[c['keyId']]
        rot,origin = kb.frame(key,angles[frame,col])
        local = kb.project(key,(position(frame)-origin)@rot)
        a,b = times.searchsorted([c['phases']['press'][0],off],side='left')
        for i in range(a,min(count,b+1)):
            rot,origin=kb.frame(key,angles[i,col])
            # The current finger stays attached as the next finger begins its descent.
            w = np.clip((times[i]-c['phases']['press'][0])/max(dt,on-c['phases']['press'][0]),0,1)**2
            if times[i]>off: continue
            demand[i] += w*(origin+rot@local-position(i))[[0,2]]
            weight[i] += w
    eye = sparse.eye(count,format='csr')
    first=(eye[1:]-eye[:-1])/dt
    second=(first[1:]-first[:-1])/dt
    smooth=.030**2*(first.T@first)+.046**4*(second.T@second)
    prior=poses[:,[0,2]]
    new=spsolve((sparse.diags(.055+weight)+smooth).tocsc(),(.055+weight[:,None])*prior+demand)
    out=poses.copy()
    out[:,[0,2]]=new
    return out
