import json,sys,numpy as np
from pathlib import Path
r=Path('handoff-bundle/hand-solver').resolve();sys.path.insert(0,str(r))
from keyboard import Keyboard
from rig import load_hands
from solver import Schedule
from fixtures import fixtures
from metrics import mesh_check
kb=Keyboard();hands,*_=load_hands(kb.layout)
folder=r/'out-gen-gap-guard'
rows=json.loads((folder/'CLEARANCE-POSE-TRIAL.json').read_bytes())
for tag,row in rows.items():
 name=tag.split('/')[0]; t=row['timeS']
 src=json.loads((folder/f'{name}.motion.json').read_bytes())
 dt=src['step']; i=round((t-src['t0'])/dt)
 sch=Schedule(fixtures()[name]['notes'],src['assignments'],kb)
 x=src['hands']['L']['dofs'][i]
 motion={'t0':t,'step':dt,'frameCount':2,'_dofs':{'R':np.array([row['dofs']]*2),'L':np.array([x]*2)}}
 # Exclude any event sample after the requested hold instant.
 motion['step']=1e-8
 row['mesh']=mesh_check(motion,{'kb':kb,'hands':hands,'schedule':sch},None,1)
 assert row['mesh']['samples']==1
 print(tag,row['mesh']['collision'],row['mesh']['contactCompression'])
(folder/'CLEARANCE-POSE-MESH.json').write_text(json.dumps(rows,indent=2))
