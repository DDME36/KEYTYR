"""How many refine iterations does a good take need? Runs the app's build path (own_gen with OWN_EVAL=0 -> travel-weight
--no-release -> refine-natural-contacts) on benchmark windows at several REFINE_ITERS, timing what the user waits for
(press to viewable) and the refine stage alone, then runs the full check (not timed) and measures the take.

  .venv-gpu/Scripts/python.exe tasks/iters-sweep.py TAG --iters 350 500 700 --only boyd bigass fe023
Writes tasks/iters-sweep-TAG.json. Windows come from standard-bench.py (SONGS) or --window ID SRC START END.
"""
import argparse
import json
import os
from pathlib import Path
import re
import runpy
import subprocess
import time

ROOT = Path(__file__).resolve().parents[1]
B = runpy.run_path(str(ROOT / 'tasks/standard-bench.py'), run_name='bench')
SOLVER, PY = B['SOLVER'], B['PY']


def run(cmd, cwd, log, env):
    c = time.perf_counter()
    with open(log, 'a', encoding='utf-8') as fh:
        subprocess.run(cmd, cwd=cwd, stdout=fh, stderr=subprocess.STDOUT, check=True, env=env)
    return time.perf_counter() - c


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('tag')
    ap.add_argument('--iters', nargs='+', type=int, default=[350, 500, 700])
    ap.add_argument('--only', nargs='*')
    ap.add_argument('--window', nargs=4, action='append', metavar=('ID', 'SRC', 'START', 'END'), default=[])
    a = ap.parse_args()
    songs = [(s, (ROOT / src).resolve(), float(s0), float(s1)) for s, src, s0, s1 in a.window] or \
        [x for x in B['SONGS'] if not a.only or x[0] in a.only]
    out_path = ROOT / f'tasks/iters-sweep-{a.tag}.json'
    rows = json.loads(out_path.read_text(encoding='utf-8')) if out_path.exists() else {}
    for sid, src, s0, s1 in songs:
        for it in a.iters:
            key = f'{sid}@{it}'
            if key in rows and 'error' not in rows[key]:
                continue                                   # resumable
            name = f'sweep-{sid}-{a.tag}-i{it}'
            log = ROOT / f'external/runs/{name}.log'
            log.write_text('', encoding='utf-8')
            env = dict(os.environ, OWN_EVAL='0', REFINE_ITERS=str(it), PYTHONIOENCODING='utf-8')
            try:
                t_gen = run([str(PY), str(SOLVER / 'own_gen.py'), str(src), name, f'{s0:g}', f'{s1:g}', *B['FLAGS'].split()], SOLVER, log, env)
                t_calm = run([str(PY), str(ROOT / 'tasks/travel-weight.py'), name, name + '-calm', '--no-release'], ROOT, log, env)
                t_cont = run([str(PY), str(ROOT / 'tasks/refine-natural-contacts.py'), name + '-calm', name + '-final'], ROOT, log, env)
                run([str(PY), str(SOLVER / 'eval_take.py'), name + '-final'], ROOT, log, env)     # the full check, not timed
                refine = re.findall(r'refine: (\d+) iterations, .* on (\w+), ([\d.]+) s', log.read_text(encoding='utf-8'))
                r = B['measure'](name + '-final')
                r.update({'iters': it, 'device': refine[-1][1] if refine else None,
                          'refine_s': round(sum(float(x[2]) for x in refine), 1),
                          'wait_s': round(t_gen + t_calm + t_cont, 1), 'gen_s': round(t_gen, 1)})
            except Exception as e:                        # one failure must not hide the others
                r = {'iters': it, 'error': repr(e)}
            rows[key] = r
            out_path.write_text(json.dumps(rows, indent=1), encoding='utf-8')
            print(key, json.dumps(r), flush=True)


if __name__ == '__main__':
    main()
