import json,sys,runpy
from pathlib import Path
import numpy as np
ROOT=Path(__file__).resolve().parent
audit=runpy.run_path(str(ROOT/'audit-held-pad.py'))
base=audit['audit']
sys.path.insert(0,str(base['SOLVER']))
from motion import _bake_chunk
from hold_wrist import hold_wrist
kb=base['Keyboard']();hands,*_=base['load_hands'](kb.layout);base['load_overlay'](hands)
for prefix in sys.argv[1:]:
    folder=base['SOLVER']/'runs-generator/out-hthesia'
    m=json.loads((folder/(prefix+'-restrike.motion.json')).read_bytes())
    times=m['t0']+np.arange(m['frameCount'])*m['step']
    for s,h in hands.items():
        output=m['hands'][s]
        q=hold_wrist(h,np.array(output['dofs']),times,[c for c in m['contacts'] if c['hand']==s],
                     output['solveInfo']['anchors'],kb,np.array(m['keys']['anglesRad']),{k:i for i,k in enumerate(m['keys']['ids'])})
        tr,rot=_bake_chunk(h,q);rot=np.array(rot)
        for i in range(1,len(q)):
            rot[i,(rot[i]*rot[i-1]).sum(-1)<0]*=-1
        output.update(dofs=q.round(7).tolist(),forearmTranslationM=np.round(tr,6).tolist(),localRotations=rot.reshape(len(q),-1).round(7).tolist())
    m['metadata']['settings']['holdWrist']=True
    (folder/(prefix+'-holdwrist.motion.json')).write_text(json.dumps(m,separators=(',',':')))
    (folder/(prefix+'-holdwrist.report.json')).write_text(json.dumps(dict(preview=True,previewLabel='Held fingertip wrist path')))
    print(prefix,audit['slips'](m,kb,hands)[0],base['measure'](m,kb,hands))
