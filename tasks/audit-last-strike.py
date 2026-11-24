"""Inspect the final strike in both baked previews, including actual inter-hand triangles."""
import argparse
import json
import sys
import subprocess
import tempfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'handoff-bundle/hand-solver'))
from keyboard import Keyboard
from metrics import Skin
from rig import load_hands

if __name__ == '__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('blender')
    parser.add_argument('fixtures',nargs='+')
    args=parser.parse_args()
    hands,doc,accessor,_=load_hands(Keyboard().layout,'v8')
    skins={s:Skin(h) for s,h in hands.items()}
    faces={}
    for s in hands:
        node=next(n for n in doc['nodes'] if n.get('name')==f'Blender_{s}_Hand')
        prim=doc['meshes'][node['mesh']]['primitives'][0]
        faces[s]=accessor(prim['indices']).reshape(-1,3)
    summary={}
    for name in args.fixtures:
        m=json.loads((ROOT/'handoff-bundle/hand-solver/runs-generator/out-hthesia'/(name+'.motion.json')).read_bytes())
        q={s:np.array(m['hands'][s]['dofs']) for s in hands}
        times=m['t0']+np.arange(m['frameCount'])*m['step']
        rows=np.flatnonzero((times>=155.54)&(times<=155.94))
        section=q['L'][rows]
        acceleration=np.max(abs(np.diff(section[:,3:8],n=2,axis=0)),axis=1)*180/np.pi/m['step']**2
        peak=int(np.argmax(acceleration))
        data={}
        for i in rows:
            points={s:skin.vertices(q[s][i]) for s,skin in skins.items()}
            lo=np.maximum(points['L'].min(0),points['R'].min(0))
            hi=np.minimum(points['L'].max(0),points['R'].max(0))
            for s in hands:
                triangles=points[s][faces[s]]
                mask=((triangles.max(1)>=lo)&(triangles.min(1)<=hi)).all(1)
                data[f'{i}{s}']=triangles[mask].astype('float32')
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            np.savez(folder/'tri.npz',**data)
            (folder/'check.py').write_text("""from mathutils.bvhtree import BVHTree
from pathlib import Path
import numpy as np, json
folder=Path(__file__).parent
data=np.load(folder/'tri.npz')
hits=[]
for key in data.files:
    if not key.endswith('L'):continue
    trees=[]
    for side in 'LR':
        tri=data[key[:-1]+side].reshape(-1,3)
        if len(tri):
            trees.append(BVHTree.FromPolygons(tri.tolist(),np.arange(len(tri)).reshape(-1,3).tolist(),all_triangles=True))
    if len(trees)==2 and trees[0].overlap(trees[1]):hits.append(int(key[:-1]))
(folder/'hits.json').write_text(json.dumps(hits))
""")
            subprocess.run([args.blender,'-b','--python-exit-code','1','--python',str(folder/'check.py')],check=True,stdout=subprocess.DEVNULL)
            hits=json.loads((folder/'hits.json').read_text())
        summary[name]=dict(frames=len(rows),skinIntersectionTimes=times[hits].tolist(),
                           strikeFrameIntersects=int(np.argmin(abs(times-155.7141))) in hits,
                           worstAccelDegS2=float(acceleration[peak]),worstAccelTime=times[rows[peak+1]],
                           maxWristStepMm=1000*np.linalg.norm(np.diff(section[:,:3],axis=0),axis=1).max())
    (ROOT/'tasks/bigass-last-strike-audit.json').write_text(json.dumps(summary,indent=2))
    print(summary)
