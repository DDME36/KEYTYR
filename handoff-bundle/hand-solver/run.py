"""Run fixtures: solve, bake, check, write motion + reports.

  .venv-model/Scripts/python.exe handoff-bundle/hand-solver/run.py            # all fixtures
  .venv-model/Scripts/python.exe handoff-bundle/hand-solver/run.py scale-thumb-under jump --no-mesh
"""

import ctypes
import json
import os
import platform
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import numpy as np  # noqa: E402
try:
    import scipy  # noqa: E402
except ImportError:
    scipy = None
import solver  # noqa: E402

from fixtures import fixtures  # noqa: E402
from metrics import evaluate  # noqa: E402
from motion import solve_motion  # noqa: E402

OUT = Path(os.environ['HAND_SOLVER_OUT']).resolve() if os.environ.get('HAND_SOLVER_OUT') else HERE / ('out-trial' if os.environ.get('HAND_SOLVER_LAYOUT') else 'out')
INFEASIBLE_MM = 2.0


def peak_memory_mb():
    if platform.system() != 'Windows':
        import resource
        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024

    class PMC(ctypes.Structure):
        _fields_ = [('cb', ctypes.c_ulong), ('PageFaultCount', ctypes.c_ulong), ('PeakWorkingSetSize', ctypes.c_size_t),
                    ('WorkingSetSize', ctypes.c_size_t), ('QuotaPeakPagedPoolUsage', ctypes.c_size_t),
                    ('QuotaPagedPoolUsage', ctypes.c_size_t), ('QuotaPeakNonPagedPoolUsage', ctypes.c_size_t),
                    ('QuotaNonPagedPoolUsage', ctypes.c_size_t), ('PagefileUsage', ctypes.c_size_t), ('PeakPagefileUsage', ctypes.c_size_t)]
    c = PMC(); c.cb = ctypes.sizeof(PMC)
    k32 = ctypes.windll.kernel32
    k32.GetCurrentProcess.restype = ctypes.c_void_p
    if not k32.K32GetProcessMemoryInfo(ctypes.c_void_p(k32.GetCurrentProcess()), ctypes.byref(c), c.cb):
        return None
    return c.PeakWorkingSetSize / 2 ** 20


def score(r):
    """Lower is better: how far past each threshold a run is (mm / ms normalised by the threshold)."""
    p, m, th = r['penetrationProxyMm'], r.get('mesh', {}), r['thresholds']
    feasible = {k: v for k, v in r['contactPerNote'].items() if k not in r['infeasibleNotes']}
    s = max([v['maxErrMm'] for v in feasible.values()] + [0]) / th['contactErrorMm']
    s += max(r['holdSlipMm'] - th['holdSlipMm'], 0) / th['holdSlipMm']
    s += max(m.get('collision', {}).get('depthMm', 0) - th['meshCollisionMm'], 0) / th['meshCollisionMm']
    s += max(m.get('contactCompression', {}).get('depthMm', 0) - th['meshCompressionMm'], 0) / th['meshCompressionMm']
    s += 0.2 * max(max(p['proxy']['depthMm'], p['tip']['depthMm'], p['finger']['depthMm']) - th['proxyPenetrationMm'], 0)
    t = r['noteOnTimingMs']['maxAbs']
    s += 1.0 if t is None else max(t - th['noteOnTimingMs'], 0) / th['noteOnTimingMs']
    return s


def classify_contacts(motion, report, expect_infeasible=False):
    """Refresh reachability from this result, including when a refinement repairs an earlier failure."""
    infeasible = sorted(nid for nid, v in report['contactPerNote'].items() if v['maxErrMm'] > INFEASIBLE_MM)
    report['infeasibleNotes'] = infeasible
    for nid, assignment in motion['assignments'].items():
        if nid in infeasible:
            assignment['status'] = 'unreachable'
            assignment['reason'] = f'contact error > {INFEASIBLE_MM} mm in this solved motion; MIDI timing kept'
        elif nid in report['contactPerNote'] and assignment.get('status') == 'unreachable':
            assignment['status'] = 'ok'
            assignment.pop('reason', None)
    if expect_infeasible:
        report['pass']['contact'] = bool(infeasible)    # passing here means it was reported, not hidden


def run_one(name, fx, mesh=True, parallel=True, seed=0):
    inp = {'notes': fx['notes'], 'pedals': fx.get('pedals', []), 'settings': {'mode': 'keyframe-lsq', 'seed': seed, 'generator': os.environ.get('HAND_SOLVER_GENERATOR')}}
    c = time.perf_counter()
    motion, ctx = solve_motion(inp, parallel=parallel)
    solve_wall = time.perf_counter() - c
    report = evaluate(motion, ctx, mesh=mesh)
    classify_contacts(motion, report, fx.get('expectInfeasible') or name == 'unreachable')
    motion['diagnostics'] = {k: report[k] for k in ('contactErrorMm', 'penetrationProxyMm', 'jointLimits', 'infeasibleNotes', 'noteOnTimingMs')}
    motion['diagnostics']['mesh'] = report.get('mesh')
    report['solveWallS'] = solve_wall
    report['notes'] = len(fx['notes'])
    report['durationS'] = max(nn['off'] for nn in fx['notes'])
    report['solveInfo'] = {s: motion['hands'][s]['solveInfo'] for s in ('L', 'R')}
    report['stageTiming'] = motion['timing']
    report['expect'] = fx['expect']
    labelled = [nn for nn in fx['notes'] if 'expectFinger' in nn]
    if labelled:
        hits = sum(motion['assignments'][nn['id']]['finger'] == nn['expectFinger'] for nn in labelled)
        report['fingeringAccuracy'] = {'match': hits, 'labelled': len(labelled)}
    report['seed'] = seed
    report['score'] = score(report)
    return report, motion


def write(name, report, motion):
    OUT.mkdir(parents=True, exist_ok=True)
    # Replace complete files only; an interrupted save must not truncate the previous result.
    for suffix, value in [('motion', motion), ('report', report)]:
        path = OUT / f'{name}.{suffix}.json'
        pending = path.with_suffix('.json.tmp')
        pending.write_text(json.dumps(value, separators=(',', ':'), default=lambda v: v.item() if isinstance(v, np.generic) else float(v)))
        pending.replace(path)


def fmt(r):
    p = r['penetrationProxyMm']
    m = r.get('mesh', {})
    kf = sum(r['solveInfo'][s].get('keyframes', 0) for s in ('L', 'R'))
    ik = max(r['solveInfo'][s].get('wall', 0) for s in ('L', 'R'))
    return {'notes': r['notes'], 'contactMaxMm': round(r['contactErrorMm']['max'], 3),
            'gapMinMm': round(r['contactSignedGapMm']['min'], 3),
            'onTimingMaxMs': None if r['noteOnTimingMs']['maxAbs'] is None else round(r['noteOnTimingMs']['maxAbs'], 2),
            'proxyPenMm': round(max(p['proxy']['depthMm'], p['tip']['depthMm']), 3), 'casePenMm': round(p['body']['depthMm'], 3),
            'handHandMm': round(p['hands']['depthMm'], 3), 'fingerFingerMm': round(p['finger']['depthMm'], 3), 'slipMm': round(r['holdSlipMm'], 3),
            'meshCollMm': round(m.get('collision', {}).get('depthMm', float('nan')), 3),
            'meshCompMm': round(m.get('contactCompression', {}).get('depthMm', float('nan')), 3),
            'limitViol': sum(h['violations'] for h in r['jointLimits'].values()),
            'jerkP95': round(max(r['smoothness'][s]['angJerkDegS3']['p95'] for s in ('L', 'R'))),
            'accMax': round(max(r['smoothness'][s]['angAccDegS2']['max'] for s in ('L', 'R'))),
            'keyframes': kf, 'ikS': round(ik, 2), 'solveWallS': round(r['solveWallS'], 2),
            'checkS': round(sum(r['timing'].values()), 2), 'infeasible': r['infeasibleNotes'],
            'fingering': r.get('fingeringAccuracy'), 'seed': r.get('seed'), 'seedScores': r.get('seedScores'), 'pass': all(r['pass'].values()), 'failed': [k for k, v in r['pass'].items() if not v]}


def main(argv):
    mesh = '--no-mesh' not in argv
    names = [a for a in argv if not a.startswith('--')]
    F = fixtures()
    names = names or list(F)
    rows = {}
    c = time.perf_counter()
    # fixtures are independent: one process each (hands solved in turn inside it); 6 of 12 threads by default
    workers = int(os.environ.get('HAND_SOLVER_JOBS', max(1, (os.cpu_count() or 2) // 2)))
    # multi-start: each fixture from several perturbed start poses (fixed seeds); keep the best-scoring run.
    # Single runs swung 1-4 mm between tiny setting changes; picking the best of a few makes results stable.
    seeds = [int(s) for s in os.environ.get('HAND_SOLVER_SEEDS', '0,1,2').split(',')]
    best = {}
    with ProcessPoolExecutor(min(workers, len(names) * len(seeds))) as ex:
        futures = {ex.submit(run_one, name, F[name], mesh, False, sd): name for name in names for sd in seeds}
        for fut in as_completed(futures):
            name = futures[fut]
            report, motion = fut.result()
            report.setdefault('seedScores', {})
            if name not in best or report['score'] < best[name][0]['score']:
                prev = best.get(name, ({'seedScores': {}},))[0]['seedScores']
                report['seedScores'] = {**prev, report['seed']: round(report['score'], 3)}
                best[name] = (report, motion)
            else:
                best[name][0]['seedScores'][report['seed']] = round(report['score'], 3)
            # Save the best completed seed immediately, even when other seeds are still running.
            winner = best[name][0]
            winner['seedProgress'] = {'completed': len(winner['seedScores']), 'requested': len(seeds),
                                      'complete': len(winner['seedScores']) == len(seeds)}
            write(name, *best[name])
            print(f"{name}: seed {report['seed']} score={report['score']:.3f}; "
                  f"best={winner['score']:.3f}; {len(winner['seedScores'])}/{len(seeds)} complete", flush=True)
            if len(best[name][0]['seedScores']) == len(seeds):
                rows[name] = fmt(best[name][0])
                print(name, json.dumps(rows[name]), flush=True)
    rows = {n: rows[n] for n in names}   # keep fixture order in the summary
    env = {'python': sys.version.split()[0], 'numpy': np.__version__, 'scipy': getattr(scipy, '__version__', None), 'platform': platform.platform(),
           'cpu': platform.processor(), 'peakWorkingSetMB_mainProcess': round(peak_memory_mb(), 1),
           'totalWallS': round(time.perf_counter() - c, 2),
           'jobs': workers, 'seeds': seeds,
           'solverSettings': {'knotHz': solver.KNOT_HZ, 'jointNfev': solver.JOINT_NFEV},
           'note': 'fixtures run in parallel worker processes (HAND_SOLVER_JOBS); worker memory not included in the main-process peak; per-fixture solve times include CPU sharing.'}
    summary = {'env': env, 'fixtures': rows}
    prev = json.loads((OUT / 'summary.json').read_text()) if (OUT / 'summary.json').exists() else {'fixtures': {}}
    if len(names) < len(F):   # partial run: merge rows into the existing summary
        prev['fixtures'].update(rows); summary['fixtures'] = prev['fixtures']
    (OUT / 'summary.json').write_text(json.dumps(summary, indent=1))
    print(json.dumps(env, indent=1))


if __name__ == '__main__':
    main(sys.argv[1:])
