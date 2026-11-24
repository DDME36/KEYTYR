"""Correct baked hand poses against the skinned surface of moving keys."""
import argparse
import copy
import json
import sys
from pathlib import Path

import numpy as np
from scipy.ndimage import gaussian_filter1d

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'handoff-bundle/hand-solver'))
from calibrate import load_overlay
from keyboard import Keyboard
from metrics import Skin
from motion import _bake_chunk
from rig import load_hands
from solver import HandSolver, Schedule


def correct(side, hand, motion, keyboard, overlay):
    hs = HandSolver(hand, keyboard, Schedule([], {}, keyboard), overlay)
    skin = Skin(hand)
    # Subsample the optimizer mesh only. The independent audit uses every vertex.
    ids = np.arange(0, len(skin.pos), 4)
    skin.pos, skin.W, skin.dominant = skin.pos[ids], skin.W[ids], skin.dominant[ids]
    skin.targets = [(*target[:4], target[4][ids]) for target in skin.targets]
    base = np.array(motion['hands'][side]['dofs'])
    times = motion['t0'] + np.arange(len(base))*motion['step']
    columns = {int(k[3:])-21:i for i,k in enumerate(motion['keys']['ids'])}
    angles = np.array(motion['keys']['anglesRad'])
    active = [{} for _ in times]
    for c in motion['contacts']:
        if c['hand'] != side:
            continue
        for i in np.flatnonzero((times >= c['phases']['press'][0]) & (times <= c['phases']['release'][1])):
            active[i][c['finger']-1] = keyboard.index(int(c['keyId'][3:]))
    out = base.copy()
    scale = np.r_[np.full(3,.003), np.full(5,.035), np.full(5,.055), np.full(16,.10)]
    held = [{} for _ in times]
    for c in motion['contacts']:
        if c['hand']==side:
            on,off=c['phases']['hold']
            for i in np.flatnonzero((times>=on)&(times<=off)):
                held[i][c['finger']-1]=keyboard.index(int(c['keyId'][3:]))
    for iteration in range(10):
        offsets = np.zeros_like(base)
        for i,x in enumerate(out):
            k = hand.fk(x)
            axes = hs._axes(x,k)
            pts = skin.vertices(x)
            low = pts[:,1] < .02
            if not low.any():
                continue
            pts = pts[low]
            dom = skin.dominant[low]
            near = keyboard.near(pts[:,0].min()-.012, pts[:,0].max()+.012)
            ang = [angles[i,columns[key]] if key in columns else 0. for key in near]
            R,o = keyboard.frames(near,np.asarray(ang))
            sd = keyboard.signed_distance(pts, np.zeros(len(pts)),near,None,frames=(R,o))
            J, rhs = [], []
            for bone in np.unique(dom):
                f = (bone-2)//3 if bone>=2 else (-2 if bone==0 else -1)
                level = (bone-2)%3+1 if bone>=2 else 0
                mask = np.flatnonzero(dom==bone)
                block = sd[mask]
                deepest = np.argmin(block,axis=0)
                for col in np.flatnonzero(block[deepest,np.arange(len(near))]<-.00045):
                    j = mask[deepest[col]]
                    local = R[col].T@(pts[j]-o[col])
                    dy = keyboard.region_hi[near[col],1]-local[1]
                    own = active[i].get(f)==near[col] and level>=2
                    margin = -.00065 if own else .00025
                    if own or f not in active[i]:
                        normal = R[col,:,1]
                        distance = dy + margin
                    else:
                        normal = keyboard.sd_grad(pts[[j]],near[[col]],R[[col]],o[[col]])[0]
                        distance = -sd[j,col]+margin
                    if distance<=0:
                        continue
                    jac = hs._pj(axes,pts[j],f,level)[0]
                    J.append(normal@jac*scale/.00075)
                    rhs.append(min(.012,distance)/.00075)
            for f,key in held[i].items():
                cols=np.flatnonzero(near==key)
                if not len(cols):continue
                col=cols[0]
                pad=np.flatnonzero(dom==4+3*f)
                if not len(pad):continue
                local=(pts[pad]-o[col])@R[col]
                inside=np.zeros(len(pad),bool)
                for lo,hi in ((keyboard.region_lo[key],keyboard.region_hi[key]),
                              (keyboard.region2_lo[key],keyboard.region2_hi[key])):
                    inside|=np.all((local[:,[0,2]]>=lo[[0,2]])&(local[:,[0,2]]<=hi[[0,2]]),axis=1)
                available=np.flatnonzero(inside)
                if not len(available):continue
                j=available[np.argmin(local[available,1])]
                gap=local[j,1]-keyboard.region_hi[key,1]
                jac=hs._pj(axes,pts[pad[j]],f,3)[0]
                J.append(R[col,:,1]@jac*scale/.00065)
                rhs.append((-gap-.00035)/.00065)
            if not J:
                continue
            base_fk=hand.fk(base[i])
            for f in active[i]:
                pad=hs.tips[f].mean(axis=0)
                point=k['p'][f,2]+k['R'][f,2]@pad
                target=base_fk['p'][f,2]+base_fk['R'][f,2]@pad
                tangent=hs._pj(axes,point,f,3)[0][[0,2]]
                J.extend(tangent*scale/.0009)
                rhs.extend((target-point)[[0,2]]/.0009)
            J=np.array(J)
            current=(x-base[i])/scale
            step=np.linalg.solve(J.T@J+.5*np.eye(len(x)),J.T@rhs-.22*current)
            offsets[i]=scale*np.clip(step,-1.2,1.2)
        out=np.clip(out+gaussian_filter1d(offsets,1.2,axis=0,mode='nearest')*.85,hs.lo,hs.hi)
    assert np.isfinite(out).all()
    return out


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('source')
    parser.add_argument('name')
    parser.add_argument('--soften', action='store_true', help='Apply a partial, temporally smoothed correction')
    args=parser.parse_args()
    folder=ROOT/'handoff-bundle/hand-solver/runs-generator/out-hthesia'
    for name in (args.source,args.name):
        if Path(name).name!=name: raise ValueError('Invalid fixture')
    source=json.loads((folder/(args.source+'.motion.json')).read_text())
    version = {'blender-hands-v7':'v7','blender-hands-v8':'v8'}[source['metadata']['rigRevision']]
    trial=copy.deepcopy(source)
    kb=Keyboard()
    hands,*_=load_hands(kb.layout,version)
    overlay=load_overlay(hands)
    for side,hand in hands.items():
        x=correct(side,hand,source,kb,overlay)
        if args.soften:
            base=np.asarray(source['hands'][side]['dofs'])
            correction=gaussian_filter1d(x-base,.055/source['step'],axis=0,mode='nearest')
            lower,upper=hand.bounds(overlay)
            x=np.clip(base+.6*correction,lower,upper)
        pos,rot=_bake_chunk(hand,x)
        rot=np.asarray(rot)
        for i in range(1,len(rot)):
            rot[i,(rot[i]*rot[i-1]).sum(-1)<0]*=-1
        trial['hands'][side].update(dofs=x.round(7).tolist(),forearmTranslationM=np.round(pos,6).tolist(),
                localRotations=rot.reshape(len(x),-1).round(7).tolist())
    for suffix,output in [('baseline',source),('trial',trial)]:
        output['metadata'].setdefault('experiment',{}).update(name=args.name,variant=suffix,parent=args.source)
        prefix=folder/(args.name+'-'+suffix)
        Path(str(prefix)+'.motion.json').write_text(json.dumps(output,separators=(',',':')))
        Path(str(prefix)+'.report.json').write_text(json.dumps(dict(preview=True,previewLabel='ท่ายกมือและลงน้ำหนัก · ทดลองปรับการชนผิว')))
    assert source['notes']==trial['notes'] and source['contacts']==trial['contacts'] and source['keys']==trial['keys']


if __name__=='__main__':
    main()
