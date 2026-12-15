"""Propose fingerings and a common lateral wrist shift for unresolved passages."""
import numpy as np


def propose_transfer(contacts,hand,hand_solver,keyboard,times,poses):
    contacts=sorted(contacts,key=lambda c:c['phases']['press'][0])
    beam=[(0.,(),(),0.,contacts[0]['phases']['press'][0])]
    for c in contacts:
        press=c['phases']['press'][0]
        on=c['phases']['hold'][0]
        end=c['phases']['release'][1]
        ki=keyboard.index(int(c['keyId'][3:]))
        fk=hand.fk(poses[np.argmin(abs(times-on))])
        pad_x=[]
        for f in range(5):
            cloud=fk['p'][f,2]+hand_solver.tips[f]@fk['R'][f,2].T
            pad=cloud[np.argmin(cloud[:,1])]
            pad_x.append(pad[0])
        desired=keyboard.rest_pos[ki,0]-np.asarray(pad_x)
        candidates=[]
        for score,sequence,occupied,last_shift,last_t in beam:
            held=[(end,f,k,keyboard.rest_pos[k,0]-pad_x[f-1]) for end,f,k,_ in occupied if end>press+1e-7]
            for f,offset in enumerate(desired,1):
                if any(old==f or (f-old)*(ki-pitch)*(1 if hand.side=='R' else -1)<0
                       for _,old,pitch,_ in held):
                    continue
                active=held+[(end,f,ki,offset)]
                offsets=np.array([a[3] for a in active])
                shift=float(np.mean(offsets))
                mismatch=float(np.max(abs(offsets-shift)))
                if mismatch>.026 or abs(shift)>.115:
                    continue
                cost=score+1000*(1.5*mismatch+.25*abs(shift)+.20*abs(shift-last_shift)/max(.08,press-last_t))
                cost+=1.5*(f!=c['finger'])
                candidates.append((cost,sequence+((c['noteId'],f,shift),),tuple(active),shift,press))
        if not candidates:
            return []
        beam=sorted(candidates,key=lambda x:x[0])[:256]
    return [dict(note=nid,finger=f,shiftM=shift) for nid,f,shift in beam[0][1]]
