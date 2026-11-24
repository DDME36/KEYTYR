"""Isolated test of wide-chord inner contact edges."""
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
low = "spot[e['id']][0] = kb.region_lo[ki][0] + EDGE_M"
high = "spot[e['id']][0] = kb.region_hi[ki][0] - EDGE_M"
assert source.count(low) == source.count(high) == 1
source = source.replace(low, "__LOW_EDGE__").replace(high, low).replace("__LOW_EDGE__", high)
exec(compile(source, generate.__file__, 'exec'), generate.__dict__)
results = {}
output = root / 'out-gen-gap-guard' / 'INNER-EDGE-TRIAL.json'
for name in ('octave', 'chord-white', 'chord-shapes'):
    report, _ = run_one(name, fixtures()[name], mesh=False, parallel=False)
    results[name] = {k: report[k] for k in ('contactPerNote', 'contactErrorMm', 'penetrationProxyMm', 'infeasibleNotes')}
    output.write_text(json.dumps(results, indent=2))
    print(name, report['contactErrorMm'], flush=True)
