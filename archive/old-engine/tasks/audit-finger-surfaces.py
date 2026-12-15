"""Check crossings between the five finger surfaces at baked frames with Blender's triangle BVH."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile

import numpy as np

ROOT=Path(__file__).resolve().parents[1]
SOLVER=ROOT/'handoff-bundle/hand-solver'
sys.path.insert(0,str(SOLVER))


def intersections(folder):
    from mathutils.bvhtree import BVHTree
    found=[]
    with np.load(folder/'skin.npz') as data:
        for side in 'LR':
            indices,faces=[],[]
            for f in range(5):
                used,local=np.unique(data[side+str(f)].ravel(),return_inverse=True)
                indices.append(used)
                faces.append(local.reshape(-1,3).tolist())
            for i,points in enumerate(data[side]):
                boxes=[(points[idx].min(0),points[idx].max(0)) for idx in indices]
                trees={}
                for f in range(4):
                    for g in range(f+1,5):
                        if (np.maximum(boxes[f][0],boxes[g][0])>np.minimum(boxes[f][1],boxes[g][1])).any():
                            continue
                        for digit in (f,g):
                            if digit not in trees:
                                trees[digit]=BVHTree.FromPolygons(points[indices[digit]].tolist(),faces[digit],all_triangles=True)
                        if trees[f].overlap(trees[g]):
                            found.append([side,i,f+1,g+1])
    (folder/'hits.json').write_text(json.dumps(found))
    if (folder/'between').exists():
        hits=[]
        with np.load(folder/'skin.npz') as data:
            left,right=data['L'],data['R']
            faces=[data[s+'Faces'] for s in 'LR']
            for i,(l,r) in enumerate(zip(left,right)):
                low=np.maximum(l.min(0),r.min(0))
                high=np.minimum(l.max(0),r.max(0))
                if (low>high).any():
                    continue
                trees=[]
                for vertices,tri in zip((l,r),faces):
                    points=vertices[tri]
                    subset=tri[((points.max(1)>=low)&(points.min(1)<=high)).all(1)]
                    if not len(subset):
                        break
                    ids,local=np.unique(subset,return_inverse=True)
                    trees.append(BVHTree.FromPolygons(vertices[ids].tolist(),local.reshape(-1,3).tolist(),all_triangles=True))
                if len(trees)==2 and trees[0].overlap(trees[1]):
                    hits.append(i)
        (folder/'between.json').write_text(json.dumps(hits))


def audit(blender,name,substeps,between=False):
    from keyboard import Keyboard
    from metrics import Skin
    from rig import load_hands
    m=json.loads((SOLVER/'runs-generator/out-hthesia'/(name+'.motion.json')).read_bytes())
    hands,doc,accessor,_=load_hands(Keyboard().layout,m['metadata']['rigRevision'].rsplit('-',1)[1])
    data={}
    for side,h in hands.items():
        skin=Skin(h)
        pose=np.asarray(m['hands'][side]['dofs'])
        frames=1+(len(pose)-1)*substeps
        data[side]=np.empty((frames,len(skin.pos),3),dtype='float32')
        for i in range(frames):
            frame,part=divmod(i,substeps)
            x=pose[frame] if part==0 else pose[frame]+(part/substeps)*(pose[frame+1]-pose[frame])
            data[side][i]=skin.vertices(x)
        node=next(n for n in doc['nodes'] if n.get('name')==f'Blender_{side}_Hand')
        prim=doc['meshes'][node['mesh']]['primitives'][0]
        faces=accessor(prim['indices']).reshape(-1,3).astype(int)
        if between:
            data[side+'Faces']=faces
        digit=(skin.dominant.astype(int)-2)//3
        for f in range(5):
            group=faces[(digit[faces]==f).all(1)]
            assert len(group)
            data[side+str(f)]=group
    with tempfile.TemporaryDirectory() as tmp:
        folder=Path(tmp)
        if between:
            (folder/'between').touch()
        np.savez(folder/'skin.npz',**data)
        subprocess.run([blender,'-b','--python-exit-code','1','--python',__file__,'--',tmp],check=True,stdout=subprocess.DEVNULL)
        hits=json.loads((folder/'hits.json').read_text())
        if between:
            between_hits=json.loads((folder/'between.json').read_text())
    report=dict(frames=frames,step=m['step']/substeps,framesWithCrossing=len({i for _,i,_,_ in hits}),hits=hits,
                scope='Triangle intersections on the main skinned primitive. Excludes palm, shared web and mixed-digit triangles.')
    if between:
        report['betweenHands']=dict(framesWithCrossing=len(between_hits),frames=between_hits,scope='All triangles of the main left and right skinned primitives.')
    (ROOT/'tasks'/(name+'-finger-mesh.json')).write_text(json.dumps(report))
    print(name,report['framesWithCrossing'],'/',report['frames'],flush=True)


if __name__=='__main__':
    if '--' in sys.argv:
        intersections(Path(sys.argv[sys.argv.index('--')+1]))
    else:
        parser=argparse.ArgumentParser()
        parser.add_argument('blender')
        parser.add_argument('names',nargs='+')
        parser.add_argument('--substeps',type=int,choices=(1,2),default=1)
        parser.add_argument('--between-hands',action='store_true')
        args=parser.parse_args()
        for name in args.names:
            audit(args.blender,name,args.substeps,args.between_hands)
