"""Solve a real MIDI file with the procedural generator and write motion + report like run.py.

  .venv-model/Scripts/python.exe handoff-bundle/hand-solver/run_midi.py song.mid --name titanic --track 1 [--start 0 --end 60] [--no-eval]
Output: hand-solver/runs-generator/out-midi/<name>.motion.json / .report.json (open with viewer.html?out=runs-generator/out-midi&fixture=<name>).
"""

import argparse
import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
os.environ.setdefault('HAND_SOLVER_GENERATOR', 'procedural')

from midi_io import read_midi  # noqa: E402

if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('midi'); ap.add_argument('--name', required=True)
    ap.add_argument('--track', type=int, action='append', help='keep only these tracks (repeatable); default all')
    ap.add_argument('--start', type=float, default=0.0); ap.add_argument('--end', type=float, default=1e9)
    ap.add_argument('--no-eval', action='store_true'); ap.add_argument('--out', default='runs-generator/out-midi')
    a = ap.parse_args()
    import run
    from metrics import evaluate
    from motion import solve_motion
    notes, pedals, info = read_midi(a.midi)
    if a.track:
        notes = [n for n in notes if n['track'] in a.track]
    notes = [dict(n, on=round(n['on'] - a.start, 6), off=round(min(n['off'], a.end) - a.start, 6)) for n in notes if a.start <= n['on'] < a.end]
    pedals = [dict(p, t=round(p['t'] - a.start, 6)) for p in pedals if a.start <= p['t'] < a.end]
    chans = {n['channel'] for n in notes}
    pedals = [p for p in pedals if p['channel'] in chans]
    for n in notes:
        n.pop('track', None)
    print(f"{len(notes)} notes, {len(pedals)} pedal events, {max(n['off'] for n in notes):.1f} s", flush=True)
    c = time.perf_counter()
    motion, ctx = solve_motion({'notes': notes, 'pedals': pedals, 'settings': {'mode': 'keyframe-lsq', 'generator': 'procedural'}}, parallel=True)
    wall = time.perf_counter() - c
    print(f'solve {wall:.1f} s = {1000 * wall / len(notes):.0f} ms/note; stages {motion["timing"]}', flush=True)
    run.OUT = HERE / a.out
    if a.no_eval:
        report = {'notes': len(notes), 'solveWallS': wall}
    else:
        c = time.perf_counter()
        report = evaluate(motion, ctx, mesh=False)
        run.classify_contacts(motion, report)
        report.update(solveWallS=wall, notes=len(notes), durationS=max(n['off'] for n in notes), expect=f'{Path(a.midi).name} {info}',
                      evalWallS=time.perf_counter() - c, planWarnings=motion['planWarnings'][:50])
        errs = sorted(v['maxErrMm'] for v in report['contactPerNote'].values())
        print(json.dumps({'contactMaxMm': round(report['contactErrorMm']['max'], 2), 'contactMeanMm': round(report['contactErrorMm']['mean'], 2),
                          'contactP50Mm': round(errs[len(errs) // 2], 2), 'contactP90Mm': round(errs[int(len(errs) * .9)], 2),
                          'within1_5mm': f"{sum(e <= 1.5 for e in errs)}/{len(errs)}", 'unreachable': len(report['infeasibleNotes']),
                          'timingMaxMs': report['noteOnTimingMs']['maxAbs'], 'neverReached': len(report['noteOnTimingMs']['neverReached']),
                          'handHandMm': round(report['penetrationProxyMm']['hands']['depthMm'], 1), 'fingerFingerMm': round(report['penetrationProxyMm']['finger']['depthMm'], 1),
                          'slipMm': round(report['holdSlipMm'], 1), 'evalS': round(report['evalWallS'], 1)}), flush=True)
    motion['diagnostics'] = {k: report.get(k) for k in ('contactErrorMm', 'penetrationProxyMm', 'jointLimits', 'infeasibleNotes', 'noteOnTimingMs')}
    run.write(a.name, report, motion)
    print('wrote', run.OUT / f'{a.name}.motion.json', flush=True)
