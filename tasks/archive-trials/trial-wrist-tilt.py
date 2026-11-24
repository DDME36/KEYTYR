import os,sys,json
from pathlib import Path
r=Path('handoff-bundle/hand-solver').resolve()
sys.path.insert(0,str(r))
os.environ['HAND_SOLVER_GENERATOR']='procedural'
from gen import generate
from run import run_one,fixtures

source=Path(generate.__file__).read_text(encoding='utf-8-sig')
assert source.count('    Rws = [_rw(h, W[i, 3], 0.0)')==1
assert source.count('    return Ry @ h.R_forearm @ h.R_wrist')==1
rows={}
for axis,degrees in [('pitch',-10),('pitch',10),('roll',-10),('roll',10)]:
    column=4 if axis=='pitch' else 5
    rotation='_Kx' if axis=='pitch' else '_Kz'
    code=source.replace('    Rws = [_rw(h, W[i, 3], 0.0)',f'    angle = float(np.clip(np.radians({degrees}), hs.lo[{column}], hs.hi[{column}]))\n    Rws = [_rw(h, W[i, 3], angle)')
    code=code.replace('    return Ry @ h.R_forearm @ h.R_wrist',f'    return Ry @ _rk(h.{rotation}, pitch)[0] @ h.R_forearm @ h.R_wrist')
    code=code.replace('    X[:, I_ROLL] = roll',f'    X[:, {column}] = angle\n    X[:, I_ROLL] = roll')
    exec(compile(code,str(generate.__file__),'exec'),generate.__dict__)
    for name in ('octave','chord-white','chord-shapes'):
        report,motion=run_one(name,fixtures()[name],mesh=False,parallel=False)
        rows[f'{name}/{axis}/{degrees}']={k:report[k] for k in ('contactPerNote','contactErrorMm','penetrationProxyMm','infeasibleNotes','jointLimits')}
        print(name,axis,degrees,report['contactErrorMm'],flush=True)
        (r/'out-gen-gap-guard'/'WRIST-TILT-TRIAL.json').write_text(json.dumps(rows,indent=2))
