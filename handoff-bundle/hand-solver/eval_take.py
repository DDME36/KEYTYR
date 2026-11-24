"""Full contact / collision / timing check (metrics.evaluate) of any finished take, written as its report.
  python eval_take.py NAME [NAME ...]     (names in runs-generator/out-hthesia)
  python eval_take.py --fast NAME ...     quick check for long songs: contact and penetration sampled at 120 Hz instead of
                                          480, no mesh pass; written to NAME.fastcheck.json (the report is left alone).
                                          The full check of a 5-minute song ran over 2 hours without finishing.
Later passes (travel-weight, refine-natural-contacts) write a preview report; this replaces it with the full one, keeping
the preview's anatomy numbers."""
import json
from pathlib import Path
import runpy
import sys

import numpy as np

HERE = Path(__file__).resolve().parent
T = runpy.run_path(str(HERE.parents[1] / 'tasks/trial-finger-anatomy.py'))
import metrics  # noqa: E402
from metrics import evaluate  # noqa: E402
import run  # noqa: E402
import solver  # noqa: E402

OUT = HERE / 'runs-generator/out-hthesia'
FAST = '--fast' in sys.argv
if FAST:
    metrics.DENSE = 1 / 120          # shortest holds (30 ms) still get >= 3 samples
for name in [a for a in sys.argv[1:] if a != '--fast']:
    m = json.loads((OUT / f'{name}.motion.json').read_bytes())
    old = json.loads((OUT / f'{name}.report.json').read_bytes()) if (OUT / f'{name}.report.json').exists() else {}
    kb = T['Keyboard']()
    hands = T['load_hands'](kb.layout, m['metadata']['rigRevision'].rsplit('-', 1)[1])[0]
    # the checker needs per-finger approach / hover state, which solver.Schedule derives from the physical holds
    notes = [{'id': c['noteId'], 'pitch': int(c['keyId'][3:]), 'on': c['phases']['hold'][0], 'off': c['phases']['hold'][1],
              'velocity': .7, 'channel': 0} for c in m['contacts']]
    assign = {c['noteId']: {'hand': c['hand'], 'finger': c['finger'], 'status': 'ok'} for c in m['contacts']}
    sch = solver.Schedule(notes, assign, kb)
    sch.times = m['t0'] + m['step'] * np.arange(m['frameCount'])
    ctx = {'schedule': sch, 'hands': hands, 'kb': kb, 'overlay': T['load_overlay'](hands),
           'dofFrames': {s: np.asarray(h['dofs']) for s, h in m['hands'].items()}, 'times': sch.times}
    if FAST:
        import time
        c = time.perf_counter()
        report = evaluate(m, ctx, mesh=False)
        errs = [v['maxErrMm'] for v in report['contactPerNote'].values()]
        quick = {'denseHz': 120, 'mesh': False, 'seconds': round(time.perf_counter() - c, 1), 'notes': len(errs),
                 'within1_5mm': round(sum(e <= 1.5 for e in errs) / max(1, len(errs)), 3),
                 'contactMaxMm': round(max(errs, default=0), 2), 'holdSlipMm': round(report.get('holdSlipMm', 0), 2),
                 'penetrationProxyMm': report.get('penetrationProxyMm'), 'contactPerNote': report['contactPerNote']}
        (OUT / f'{name}.fastcheck.json').write_text(json.dumps(quick, indent=1), encoding='utf-8')
        print(name, 'fast check:', {k: quick[k] for k in ('seconds', 'notes', 'within1_5mm', 'contactMaxMm', 'holdSlipMm')}, flush=True)
        continue
    report = evaluate(m, ctx)
    for k in ('anatomy', 'preview', 'previewLabel'):
        if k in old:
            report[k] = old[k]
    run.OUT = OUT
    run.write(name, report, m)
    errs = [v['maxErrMm'] for v in report['contactPerNote'].values()]
    print(name, 'within 1.5 mm', f"{sum(e <= 1.5 for e in errs)}/{len(errs)}", 'keys', round(report['penetrationProxyMm']['proxy']['depthMm'], 2), flush=True)
