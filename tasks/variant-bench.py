"""Engine variant bench on the user's own songs (the old standard-bench sources are gone, 2026-11-23).

  .venv-gpu/Scripts/python.exe tasks/variant-bench.py TAG [--exp a,b,c] [--only ID ...] [--keep]
  .venv-gpu/Scripts/python.exe tasks/variant-bench.py --compare TAG1 TAG2 [...]

Each window is built the way the app builds (own_gen with the app flags -> travel-weight --no-release ->
refine-natural-contacts -> eval_take) with KEYTYR_EXP set to --exp, then measured with standard-bench.measure (contact,
keys, slip, jitter, travel) and technique-measure.measure (idle spread, octave fan, groove, warps, wrist weight).
Writes tasks/variant-bench-TAG.json. Motion files are deleted afterwards unless --keep (they are 10-20 MB each).
"""
import argparse
import importlib.util
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOLVER = ROOT / 'handoff-bundle/hand-solver'
OUT = SOLVER / 'runs-generator/out-hthesia'
PY = ROOT / '.venv-gpu/Scripts/python.exe'
DL = Path.home() / 'Downloads'
FLAGS = '--rig v8 --anatomical --hold-lock --calm-arm --natural-hand --articulate'
WINDOWS = [   # id, notes source, start s, end s (all local test inputs, not shipped)
    ('boyd', DL / 'สักวันหนึ่ง_Boyd_Marisa.mid', 78.0, 90.0),
    ('bigass', DL / 'อย่างน้อย_BigAss.mid', 188.0, 200.0),
    ('heart', next(iter(sorted(DL.glob('My-Heart*.mid'))), DL / 'missing'), 60.0, 72.0),
    ('spirit', next(iter(sorted(DL.glob('Spirited*'))), DL / 'missing'), 92.0, 104.0),
    ('tech', ROOT / 'tasks/technique-fixture.json', 0.0, 17.0),
    ('fujii', next(iter(sorted(DL.glob('Fujii*'))), DL / 'missing'), 198.0, 210.0),   # middle finger into the D slot at 3:24
]
SHOW = ['within', 'contactMaxMm', 'keysMm', 'slipMm', 'fingersMm', 'jitter_approach', 'jitter_free', 'spreadIdleHand25',
        'octInner24', 'warpPerMin', 'skimPerMin', 'groovePct', 'idleFlexDeg', 'idleStraightPct', 'arcPer100mm', 'travelS', 'peakSpeed', 'dipLoudMm', 'dipSoftMm']


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path); mod = importlib.util.module_from_spec(spec)
    argv = sys.argv; sys.argv = ['x', 't']
    try:
        spec.loader.exec_module(mod)
    finally:
        sys.argv = argv
    return mod


def build(tag, exp, only, keep):
    sb = _load('sb', ROOT / 'tasks/standard-bench.py'); tm = _load('tm', ROOT / 'tasks/technique-measure.py')
    env = dict(os.environ, KEYTYR_EXP=exp)
    rows = {}
    for wid, src, s0, s1 in WINDOWS:
        if only and wid not in only:
            continue
        if not src.exists():
            print(wid, 'missing source', src); continue
        n = f'vb-{wid}-{tag}'
        log = ROOT / f'external/runs/{n}.log'; log.parent.mkdir(parents=True, exist_ok=True)
        c = time.perf_counter()
        with open(log, 'w', encoding='utf-8') as fh:
            steps = [([str(PY), 'own_gen.py', str(src), n, f'{s0:g}', f'{s1:g}', *FLAGS.split()], SOLVER),
                     ([str(PY), str(ROOT / 'tasks/travel-weight.py'), n, n + '-calm', '--no-release'], ROOT),
                     ([str(PY), str(ROOT / 'tasks/refine-natural-contacts.py'), n + '-calm', n + '-final'], ROOT),
                     ([str(PY), 'eval_take.py', n + '-final'], SOLVER)]
            ok = all(subprocess.run(cmd, cwd=cwd, env=env, stdout=fh, stderr=subprocess.STDOUT).returncode == 0 for cmd, cwd in steps)
        if not ok:
            rows[wid] = {'error': f'see {log}'}; print(wid, 'failed, see', log); continue
        r = sb.measure(n + '-final'); r.update(tm.measure(n + '-final'))
        r['seconds'] = round(time.perf_counter() - c)
        rows[wid] = r
        print(wid, {k: r.get(k) for k in SHOW}, flush=True)
        if not keep:
            for p in list(OUT.glob(f'{n}*')) + list((SOLVER / 'runs-generator/refine').glob(f'own-{n}*')):
                p.unlink()
    (ROOT / f'tasks/variant-bench-{tag}.json').write_text(json.dumps({'exp': exp, 'rows': rows}, indent=1))


def remeasure(tag):
    sb = _load('sb', ROOT / 'tasks/standard-bench.py'); tm = _load('tm', ROOT / 'tasks/technique-measure.py')
    path = ROOT / f'tasks/variant-bench-{tag}.json'; data = json.loads(path.read_text())
    for wid, r in data['rows'].items():
        nm = f'vb-{wid}-{tag}-final'
        if (OUT / f'{nm}.motion.json').exists():
            r.update(sb.measure(nm)); r.update(tm.measure(nm))
    path.write_text(json.dumps(data, indent=1))


def compare(tags):
    data = {t: json.loads((ROOT / f'tasks/variant-bench-{t}.json').read_text()) for t in tags}
    print(f'{"window":16s}' + ''.join(f'{k[:11]:>12s}' for k in SHOW))
    for wid, *_ in WINDOWS:
        for t in tags:
            r = data[t]['rows'].get(wid)
            if not r or 'error' in r:
                continue
            print(f'{wid[:6] + "-" + t[:9]:16s}' + ''.join(f'{str(round(r[k], 2) if isinstance(r.get(k), float) else r.get(k)):>12s}' for k in SHOW))


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('tag', nargs='?')
    ap.add_argument('--exp', default='')
    ap.add_argument('--only', nargs='*')
    ap.add_argument('--keep', action='store_true')
    ap.add_argument('--compare', nargs='*')
    ap.add_argument('--remeasure', action='store_true', help='measure the kept -final files of TAG again')
    a = ap.parse_args()
    if a.compare:
        compare(a.compare)
    elif a.remeasure:
        remeasure(a.tag)
    else:
        build(a.tag, a.exp, a.only, a.keep)
