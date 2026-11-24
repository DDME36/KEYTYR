"""Isolated test of wide-chord pinky contact depth."""
import json
import os
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[1] / 'handoff-bundle' / 'hand-solver'
sys.path.insert(0, str(root))
os.environ['HAND_SOLVER_GENERATOR'] = 'procedural'
from gen import generate
from run import fixtures, run_one

source = Path(generate.__file__).read_text(encoding='utf-8-sig')
line = "            ki = e['key']"
assert source.count(line) == 1
replacement = line + """
            if f == 5:
                spot[e['id']][2] = max(kb.region_lo[ki][2], kb.region_hi[ki][2] - THUMB_FRONT_M)"""
exec(compile(source.replace(line, replacement), generate.__file__, 'exec'), generate.__dict__)
results = {}
output = root / 'out-gen-gap-guard' / 'PINKY-DEPTH-TRIAL.json'
for name in ('octave', 'chord-white', 'chord-shapes'):
    report, _ = run_one(name, fixtures()[name], mesh=False, parallel=False)
    results[name] = {k: report[k] for k in ('contactPerNote', 'contactErrorMm', 'penetrationProxyMm', 'infeasibleNotes')}
    output.write_text(json.dumps(results, indent=2))
    print(name, report['contactErrorMm'], flush=True)
