"""Standard-engine benchmark: our own generator on a fixed set of songs, measured against pianists' numbers.

  .venv-gpu/Scripts/python.exe tasks/standard-bench.py TAG [--only ID ...] [--skip-gen] [--flags "..."]

For each song window: own_gen.py (rig v8 and the flags below) -> optional calm-finger pass (travel_shape) -> measures:
notes on their keys, worst contact error, hand/finger overlap, key penetration, wrist travel (time, peak speed, arc per
100 mm), finger jitter above 4 Hz by phase (approach+press, hold, release, free). Writes tasks/standard-bench-TAG.json and
prints one table. Pianist targets come from ruler/leaps.py (FurElise numbers only).
The MIDI files are local test inputs and are not shipped.
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import time

import numpy as np
from scipy.ndimage import gaussian_filter1d

ROOT = Path(__file__).resolve().parents[1]
SOLVER = ROOT / 'handoff-bundle/hand-solver'
OUT = SOLVER / 'runs-generator/out-hthesia'
PY = ROOT / '.venv-gpu/Scripts/python.exe'
sys.path.insert(0, str(SOLVER)); sys.path.insert(0, str(SOLVER / 'ruler'))

DL = Path.home() / 'Downloads'
SONGS = [   # id, notes source, start s, end s
    ('boyd', DL / 'สักวันหนึ่ง_Boyd_Marisa.mid', 78.0, 90.0),
    ('bigass', DL / 'อย่างน้อย_BigAss.mid', 188.0, 200.0),
    ('titanic', ROOT / 'external/runs/titanic-60s-v7size.json', 8.0, 20.0),
    ('fe023', ROOT / 'external/for_elise/dataset/023/midi.mid', 10.0, 22.0),
    ('fe057', ROOT / 'external/for_elise/dataset/057/midi.mid', 10.0, 22.0),
    ('fe061', ROOT / 'external/for_elise/dataset/061/midi.mid', 10.0, 22.0),
    ('fe112', ROOT / 'external/for_elise/dataset/112/midi.mid', 0.0, 12.0),
    ('demo', ROOT / 'external/3D-piano-animator/MIDIs/demo_song.mid', 10.0, 22.0),
    ('tech', ROOT / 'tasks/technique-fixture.json', 0.0, 17.0),   # octaves, scale, leaps, black keys (make-technique-fixture.py)
]
FLAGS = '--rig v8 --anatomical --hold-lock --calm-arm --natural-hand --articulate'
# what "natural" means here: pianists' medians (ruler/leaps.py) and gpu3's finger calm, with some slack
TARGET = {'travel_s': 0.50, 'arc_per_100mm': 6.0, 'peak_speed': 340.0, 'jitter_approach': 1.1, 'within': 0.97}


def jitter_by_phase(m):
    dt = m['step']; n = m['frameCount']; times = m['t0'] + np.arange(n) * dt
    sig = 1 / (2 * np.pi * 4 * dt)
    acc = {'approach': [], 'hold': [], 'release': [], 'free': []}
    for s in 'LR':
        X = np.degrees(np.asarray(m['hands'][s]['dofs'])); hf = X - gaussian_filter1d(X, sig, axis=0)
        for f in range(1, 6):
            lab = np.full(n, 'free', dtype=object)
            for c in m['contacts']:
                if c['hand'] != s or c['finger'] != f:
                    continue
                p = c['phases']
                for k, (t0, t1) in (('approach', (p['approach'][0], p['hold'][0])), ('hold', p['hold']), ('release', p['release'])):
                    a, b = times.searchsorted([t0, t1]); lab[a:b] = k
            cols = [7 + f] + [13 + 3 * (f - 1) + j for j in range(3)]
            for k in acc:
                acc[k].append(hf[lab == k][:, cols].ravel())
    return {k: round(float(np.sqrt((np.concatenate(v) ** 2).mean())), 2) if sum(len(x) for x in v) else None for k, v in acc.items()}


def held_wrist_shake(m):
    """mm: wrist motion above 4 Hz while the hand holds keys (the shake the user saw while holding)."""
    dt = m['step']; n = m['frameCount']; times = m['t0'] + np.arange(n) * dt
    sig = 1 / (2 * np.pi * 4 * dt); out = []
    for s in 'LR':
        X = np.asarray(m['hands'][s]['dofs']); hf = X - gaussian_filter1d(X, sig, axis=0); held = np.zeros(n, bool)
        for c in m['contacts']:
            if c['hand'] == s:
                a, b = times.searchsorted(c['phases']['hold']); held[a:b] = True
        if held.any():
            out.append(np.sqrt((hf[held][:, :3] ** 2).sum(1).mean()) * 1000)
    return round(float(np.mean(out)), 2) if out else None


def measure(name):
    import leaps
    m = json.loads((OUT / f'{name}.motion.json').read_bytes())
    r = json.loads((OUT / f'{name}.report.json').read_bytes())
    lp = leaps.ours(name)
    pen = r.get('penetrationProxyMm', {})
    per = [v['maxErrMm'] for v in r.get('contactPerNote', {}).values()]
    within = round(sum(e <= 1.5 for e in per) / max(1, len(per)), 3)        # share of notes whose pad stays within 1.5 mm
    out = {'within': within, 'slipMm': r.get('holdSlipMm'), 'contactMaxMm': r.get('contactErrorMm', {}).get('max') if isinstance(r.get('contactErrorMm'), dict) else r.get('contactMaxMm'),
           'keysMm': (pen.get('proxy') or {}).get('depthMm'), 'handsMm': (pen.get('hands') or {}).get('depthMm'),
           'fingersMm': (pen.get('finger') or {}).get('depthMm'),
           'travel_s': lp.get('time_s', [None] * 3)[1], 'peak_speed': lp.get('peak_speed_mm_s', [None] * 3)[1],
           'arc_per_100mm': lp.get('arc_per_100mm', [None] * 3)[1], 'moves': lp.get('moves')}
    out.update({f'jitter_{k}': v for k, v in jitter_by_phase(m).items()})
    out['heldWristMm'] = held_wrist_shake(m)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('tag')
    ap.add_argument('--only', nargs='*')
    ap.add_argument('--skip-gen', action='store_true')
    ap.add_argument('--flags', default=FLAGS)
    ap.add_argument('--calm', action='store_true', help='add the calm-finger pass after generation')
    a = ap.parse_args()
    rows = {}
    for sid, src, s0, s1 in SONGS:
        if a.only and sid not in a.only:
            continue
        name = f'std-{sid}-{a.tag}'
        if not src.exists():
            print('missing', src); continue
        c = time.perf_counter()
        if not a.skip_gen:
            log = ROOT / f'external/runs/std-{sid}-{a.tag}.log'
            with open(log, 'w', encoding='utf-8') as fh:
                rc = subprocess.run([str(PY), str(SOLVER / 'own_gen.py'), str(src), name, f'{s0:g}', f'{s1:g}', *a.flags.split()],
                                    cwd=SOLVER, stdout=fh, stderr=subprocess.STDOUT).returncode
            if rc:
                print(sid, 'generation failed, see', log); rows[sid] = {'error': f'rc {rc}'}; continue
            if a.calm:                       # the same passes the app runs after the engine, then the full check
                with open(log, 'a', encoding='utf-8') as fh:
                    for cmd in ([str(PY), str(ROOT / 'tasks/travel-weight.py'), name, name + '-calm', '--no-release'],
                                [str(PY), str(ROOT / 'tasks/refine-natural-contacts.py'), name + '-calm', name + '-final'],
                                [str(PY), str(SOLVER / 'eval_take.py'), name + '-final']):
                        subprocess.run(cmd, cwd=ROOT, stdout=fh, stderr=subprocess.STDOUT, check=True)
        try:
            rows[sid] = measure(name + ('-final' if a.calm else ''))
        except Exception as e:                       # one broken song must not hide the others
            rows[sid] = {'error': repr(e)}
        rows[sid]['seconds'] = round(time.perf_counter() - c)
        print(sid, json.dumps(rows[sid]), flush=True)
    (ROOT / f'tasks/standard-bench-{a.tag}.json').write_text(json.dumps({'flags': a.flags, 'calm': a.calm, 'songs': rows}, indent=1))
    keys = ['within', 'contactMaxMm', 'keysMm', 'handsMm', 'fingersMm', 'travel_s', 'peak_speed', 'arc_per_100mm',
            'jitter_approach', 'jitter_hold', 'jitter_release', 'jitter_free', 'heldWristMm']
    print(f'{"song":8s}' + ''.join(f'{k[:13]:>14s}' for k in keys))
    for sid, r in rows.items():
        print(f'{sid:8s}' + ''.join(f'{str(round(r[k], 2) if isinstance(r.get(k), float) else r.get(k)):>14s}' for k in keys))
    print('targets', TARGET)


if __name__ == '__main__':
    main()
