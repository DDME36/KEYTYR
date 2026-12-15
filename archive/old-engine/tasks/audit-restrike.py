"""Audit alternate fingering against the standard take with the same sounding notes."""
import json
import runpy
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parent
audit = runpy.run_path(str(ROOT/'audit-standard-anticipation.py'))
mesh = runpy.run_path(str(ROOT/'audit-p2-preview-mesh.py'))
kb = audit['Keyboard']()
hands,*_ = audit['load_hands'](kb.layout)
audit['load_overlay'](hands)
results = {}
for prefix in ('yang-noi-bigass-full-41','yang-noi-bigass-full-193','titanic-60s-v7size-32'):
    rows = {}
    folder = audit['SOLVER']/'runs-generator/out-hthesia'
    for label in ('standard','restrike'):
        m = json.loads((folder/f'{prefix}-{label}.motion.json').read_bytes())
        if label == 'standard':
            source = m
        assert m['notes']==source['notes'] and m['pedals']==source['pedals']
        m['_dofs'] = {s:np.asarray(h['dofs']) for s,h in m['hands'].items()}
        stats = audit['measure'](m,kb,hands)
        metrics = mesh['mesh_check'](m,dict(schedule=mesh['BakedSchedule'](m),kb=kb,hands=hands),None,1/30)
        stats['externalKeyPenetrationMm30Hz'] = round(metrics['collision']['depthMm'],3)
        stats['changes'] = [dict(note=n,old=source['assignments'][n]['finger'],new=a['finger']) for n,a in m['assignments'].items() if a['finger']!=source['assignments'][n]['finger']]
        rows[label] = stats
    results[prefix] = rows
    print(prefix,rows,flush=True)
(ROOT/'restrike-cross-song.json').write_text(json.dumps(results,indent=2))
