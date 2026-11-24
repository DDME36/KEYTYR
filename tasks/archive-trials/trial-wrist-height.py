import os,sys,json
from pathlib import Path
r=Path('handoff-bundle/hand-solver').resolve()
sys.path.insert(0,str(r))
os.environ['HAND_SOLVER_GENERATOR']='procedural'
from gen import generate
from run import run_one,fixtures
src=Path(generate.__file__).read_text(encoding='utf-8-sig')
needle='        targets.append((b0, b1, np.array([a_xz[0], y, a_xz[1], psi])))'
assert src.count(needle)==1
fx=fixtures()
rows={}
for mm in (0,6,12):
 code=src.replace(needle,f'        if len(act) >= 2: y -= {mm/1000!r}\n'+needle)
 exec(compile(code,str(generate.__file__),'exec'),generate.__dict__)
 for name in ('octave','chord-white','chord-shapes'):
  report,motion=run_one(name,fx[name],mesh=False,parallel=False)
  rows[f'{name}/{mm}']={k:report[k] for k in ('contactPerNote','contactErrorMm','penetrationProxyMm','infeasibleNotes')}
  print(name,mm,report['contactErrorMm'],flush=True)
  (r/'out-gen-gap-guard'/'WRIST-HEIGHT-TRIAL.json').write_text(json.dumps(rows,indent=2))
