"""Same fixture, several start-pose seeds: how much does the result move? (solver robustness check)

  .venv-model/Scripts/python.exe handoff-bundle/hand-solver/stability.py chord-white octave --seeds 0 1 2
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from fixtures import fixtures  # noqa: E402
from metrics import evaluate  # noqa: E402
from motion import solve_motion  # noqa: E402


def main(argv):
    i = argv.index('--seeds') if '--seeds' in argv else len(argv)
    names, seeds = argv[:i], [int(s) for s in argv[i + 1:]] or [0, 1, 2]
    F = fixtures()
    out = {}
    for name in names:
        rows = []
        for seed in seeds:
            fx = F[name]
            m, ctx = solve_motion({'notes': fx['notes'], 'pedals': fx.get('pedals', []), 'settings': {'seed': seed}})
            r = evaluate(m, ctx, mesh=False)
            p = r['penetrationProxyMm']
            rows.append({'seed': seed, 'contactMaxMm': round(r['contactErrorMm']['max'], 2),
                         'proxyPenMm': round(max(p['proxy']['depthMm'], p['tip']['depthMm']), 2),
                         'slipMm': round(r['holdSlipMm'], 2),
                         'worst': max(({'kind': k, **v} for k, v in p.items()), key=lambda v: v['depthMm']), 'solveS': round(max(m['hands'][s]['solveInfo']['wall'] for s in 'LR'), 1)})
            print(name, rows[-1], flush=True)
        c = [x['contactMaxMm'] for x in rows]
        out[name] = {'runs': rows, 'contactSpreadMm': round(max(c) - min(c), 2)}
        print(name, 'contact spread', out[name]['contactSpreadMm'], flush=True)
    path = Path(__file__).resolve().parent / 'out' / 'stability.json'
    prev = json.loads(path.read_text()) if path.exists() else {}
    prev[sys.argv[0] and ' '.join(argv)] = out
    path.write_text(json.dumps(prev, indent=1))


if __name__ == '__main__':
    main(sys.argv[1:])
