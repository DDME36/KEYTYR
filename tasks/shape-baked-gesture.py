"""Add a wrist-led approach while keeping each supporting pad on its baked trajectory."""
import argparse
import copy
import json
import sys
from pathlib import Path

import numpy as np
from scipy.ndimage import gaussian_filter1d
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'handoff-bundle/hand-solver'))
from keyboard import Keyboard
from rig import load_hands
from calibrate import load_overlay
from solver import HandSolver,Schedule
from motion import _bake_chunk


def smooth(t):
    t=np.clip(t,0,1)
    return t*t*(3-2*t)


def apply(hand,hs,side,motion,times,lock_keys=False,clear_free=False):
    poses=np.asarray(motion['hands'][side]['dofs'])
    notes=[c for c in motion['contacts'] if c['hand']==side]
    velocities={n['id']:n['velocity'] for n in motion['notes']}
    anchors=motion['hands'][side]['solveInfo']['anchors']
    protect=np.zeros((len(times),5))
    vertex=np.zeros((len(times),5),int)
    destinations=np.zeros((len(times),5,3))
    keyboard=hs.kb
    columns={key:j for j,key in enumerate(motion['keys']['ids'])}
    angles=np.array(motion['keys']['anglesRad'])
    lift=np.zeros(len(times))
    down=np.zeros(len(times))
    lateral=np.zeros(len(times))
    for c in notes:
        f=c['finger']-1
        on,off=c['phases']['hold']
        press,end=c['phases']['press'][0],c['phases']['release'][1]
        w=smooth((times-press+.065)/.065)*smooth((end+.07-times)/.07)
        active=w>protect[:,f]
        v,local=anchors[c['noteId']]
        vertex[active,f]=v
        if lock_keys:
            key=c['keyId']
            for i in np.flatnonzero(active):
                R,o=keyboard.frame(keyboard.index(int(key[3:])),angles[i,columns[key]])
                destinations[i,f]=o+R@local
        protect[:,f]=np.maximum(protect[:,f],w)
        if not times[0]<=on<=times[-1]:continue
        v=velocities[c['noteId']]
        # Start the arc in the preceding release and finish the descent through actual key travel.
        u=np.clip((times-press+.105)/(.105+on-press),0,1)
        lift=np.maximum(lift,(.005+.004*v)*np.sin(np.pi*u)**2)
        down=np.maximum(down,(.001+.0018*v)*smooth((times-press)/(on-press))*smooth((on+.09-times)/.09))
        i=int(np.argmin(abs(times-on)))
        j=max(0,i-round(.13/(times[1]-times[0])))
        anticipation=(poses[i,0]-poses[j,0])*.35
        mask=(times>=press-.105)&(times<=on)
        lateral[mask]+=np.clip(anticipation,-.006,.006)*np.sin(np.pi*u[mask])**2
    out=poses.copy()
    for i,base in enumerate(poses):
        support=protect[i]
        delta=np.array([np.clip(lateral[i],-.007,.007),lift[i]-down[i],0])
        delta*=1-.5*np.max(support)
        fk=hand.fk(base)
        fs=np.flatnonzero(support>.005)
        pads=[hs.tips[f][vertex[i,f]] for f in fs]
        target=np.array([fk['p'][f,2]+fk['R'][f,2]@p for f,p in zip(fs,pads)])
        if lock_keys and len(fs):
            target+=support[fs,None]*(destinations[i,fs]-target)
        for amplitude in (1.,.55,.25,0.):
            pose=base.copy()
            pose[:3]+=amplitude*delta
            # Close free fingers toward neutral without pulling a supporting finger sideways.
            pose[9:13]*=1-.82*(1-support[1:])**2
            if len(fs):
                for _ in range(9 if lock_keys else 4):
                    k=hand.fk(pose)
                    ax=hs._axes(pose,k)
                    for n,(f,p) in enumerate(zip(fs,pads)):
                        tip=k['p'][f,2]+k['R'][f,2]@p
                        cols=[8+f,*range(13+3*f,16+3*f)]
                        if f==0:cols.append(28)
                        J=hs._pj(ax,tip,f,3)[0][:,cols]
                        err=(target[n]-tip)*support[f]
                        step=J.T@np.linalg.solve(J@J.T+.000025*np.eye(3),err)
                        pose[cols]=np.clip(pose[cols]+np.clip(step,-.12,.12),hs.lo[cols],hs.hi[cols])
                k=hand.fk(pose)
                miss=max(support[f]*np.linalg.norm(k['p'][f,2]+k['R'][f,2]@p-target[n]) for n,(f,p) in enumerate(zip(fs,pads)))
                if miss>.00065 and amplitude>0:continue
            if lock_keys and len(fs):
                # Shared translation absorbs residual fingertip error when one digit reaches its joint limit.
                for _ in range(5):
                    k=hand.fk(pose);ax=hs._axes(pose,k)
                    points=[k['p'][f,2]+k['R'][f,2]@p for f,p in zip(fs,pads)]
                    err=((target-points)*support[fs,None]).ravel()
                    J=np.vstack([hs._pj(ax,tip,f,3)[0] for tip,f in zip(points,fs)])
                    scale=np.r_[np.full(3,.002),np.full(5,.015),np.full(5,.025),np.full(16,.08)]
                    A=J*scale
                    step=A.T@np.linalg.solve(A@A.T+.000002*np.eye(len(err)),err)
                    lower=np.maximum(hs.lo,pose-scale)
                    upper=np.minimum(hs.hi,pose+scale)
                    lower[:3]=np.maximum(lower[:3],base[:3]+amplitude*delta-.003)
                    upper[:3]=np.minimum(upper[:3],base[:3]+amplitude*delta+.003)
                    pose=np.clip(pose+step*scale,lower,upper)
            if clear_free:
                near=keyboard.near(pose[0]-.19,pose[0]+.19)
                key_angles=np.array([angles[i,columns['Key'+str(k+21)]] if 'Key'+str(k+21) in columns else 0 for k in near])
                frames=keyboard.frames(near,key_angles)
                for _ in range(4):
                    k=hand.fk(pose);ax=hs._axes(pose,k);corrected=False
                    for f in range(5):
                        if support[f]>.65:continue
                        cloud=k['p'][f,2]+hs.tips[f][::3]@k['R'][f,2].T
                        if cloud[:,1].min()>.021:continue
                        distance=keyboard.signed_distance(cloud,np.zeros(len(cloud)),near,None,frames=frames)
                        pt,key=np.unravel_index(distance.argmin(),distance.shape)
                        if distance[pt,key]>.0005:continue
                        # Lift a resting fingertip above the moving top before gathering it sideways.
                        ki=near[key];R,o=frames[0][key],frames[1][key]
                        local=R.T@(cloud[pt]-o)
                        height=keyboard.region_hi[ki,1]-local[1]+.0012
                        if height<=0:continue
                        cols=list(range(13+3*f,16+3*f))
                        J=hs._pj(ax,cloud[pt],f,3)[0][1,cols]
                        move=J*min(height,.010)/(J@J+.000025)
                        pose[cols]=np.clip(pose[cols]+np.clip(move,-.12,.12)*(1-support[f]),hs.lo[cols],hs.hi[cols])
                        corrected=True
                    if not corrected:break
            out[i]=pose
            break
    # Filter the modification only; suppression of high-frequency corrections preserves baked attacks.
    return poses+gaussian_filter1d(out-poses,.9,axis=0,mode='nearest')


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--clear-free',action='store_true');parser.add_argument('--lock-keys',action='store_true');parser.add_argument('source');parser.add_argument('name')
    parser.add_argument('--left-source')
    args=parser.parse_args()
    folder=ROOT/'handoff-bundle/hand-solver/runs-generator/out-hthesia'
    for name in filter(None,(args.source,args.name,args.left_source)):
        if Path(name).name!=name:raise ValueError('Expected fixture name')
    source=json.loads((folder/(args.source+'.motion.json')).read_text())
    if args.left_source:
        left=json.loads((folder/(args.left_source+'.motion.json')).read_text())
        assert all(left[key]==source[key] for key in ('notes','keys','step','t0','frameCount'))
        assert left['metadata']['rigRevision']==source['metadata']['rigRevision']
        assert {c['noteId'] for c in left['contacts'] if c['hand']=='L'}=={c['noteId'] for c in source['contacts'] if c['hand']=='L'}
        source['hands']['L']=left['hands']['L']
        source['contacts']=[c for c in source['contacts'] if c['hand']=='R']+[c for c in left['contacts'] if c['hand']=='L']
        for c in source['contacts']:
            if c['hand']=='L':
                source['assignments'][c['noteId']]=left['assignments'][c['noteId']]
    trial=copy.deepcopy(source)
    if source['metadata']['rigRevision']!='blender-hands-v8':raise ValueError('Expected v8 motion')
    kb=Keyboard();hands,*_=load_hands(kb.layout,'v8');overlay=load_overlay(hands)
    times=source['t0']+np.arange(source['frameCount'])*source['step']
    for side,hand in hands.items():
        hs=HandSolver(hand,kb,Schedule([],{},kb),overlay)
        x=apply(hand,hs,side,trial,times,args.lock_keys,args.clear_free)
        trans,rots=_bake_chunk(hand,x);rots=np.asarray(rots)
        for i in range(1,len(rots)):rots[i,(rots[i]*rots[i-1]).sum(-1)<0]*=-1
        trial['hands'][side].update(dofs=x.round(7).tolist(),forearmTranslationM=np.round(trans,6).tolist(),
                                   localRotations=rots.reshape(len(times),-1).round(7).tolist())
    assert trial['keys']==source['keys'] and trial['notes']==source['notes']
    for suffix,output in [('baseline',source),('trial',trial)]:
        output['metadata']['experiment'].update(name=args.name,variant=suffix,parent=args.source,leftParent=args.left_source)
        stem=folder/(args.name+'-'+suffix)
        Path(str(stem)+'.motion.json').write_text(json.dumps(output,separators=(',',':')))
        Path(str(stem)+'.report.json').write_text(json.dumps(dict(preview=True,previewLabel='Wrist-led gesture preview')))
if __name__=='__main__':
    main()
