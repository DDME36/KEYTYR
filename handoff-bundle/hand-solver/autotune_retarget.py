"""Automatic tuning of the Hand-thesia -> v7 retarget constants against our own metrics (no viewing needed).

  .venv-model/Scripts/python.exe handoff-bundle/hand-solver/autotune_retarget.py external/runs/titanic-60s-v7size.json --trials 40

Each trial: the retarget runs on short clips of the export in parallel, `metrics.evaluate` judges each clip, and one score
(lower = better) combines contact accuracy, penetration, hand contact and smoothness (see `score`). Search: the current
constants first, then random samples over `SPACE`, then perturbations around the best so far. Every trial is appended to
runs-generator/autotune/trials.jsonl (a rerun skips nothing but keeps the history); the best is written to best.json and can
be applied with `retarget_hthesia.py ... --params runs-generator/autotune/best.json`.

The score measures what is measurable (contact, collisions, joint speed); it does not certify naturalness: look at the result.
"""

import argparse
import json
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
os.environ.setdefault('OPENBLAS_NUM_THREADS', '1')

import retarget_hthesia as rt  # noqa: E402

# name: (low, high, kind)  kind 'f' float, 'i' integer
SPACE = {
    'SMOOTH_FRAMES': (1.5, 5.0, 'f'), 'RAMP_S': (0.08, 0.35, 'f'), 'PRESS_IK_ITERS': (6, 20, 'i'), 'THUMB_W': (1.0, 6.0, 'f'),
    'CLEAR_M': (0.0, 0.004, 'f'), 'RAISE_MAX_M': (0.0, 0.02, 'f'), 'FINGER_SMOOTH': (0.0, 2.5, 'f'), 'MIN_SEP_M': (0.09, 0.16, 'f'),
    'COUPLE_DEG': (15.0, 40.0, 'f'), 'MIDDLE_ABD_DEG': (4.0, 15.0, 'f'), 'PAD_HALF_M': (0.002, 0.008, 'f'),
    'FOREARM_DEV_MAX_DEG': (8.0, 20.0, 'f'),
}
CLIPS = ((8.0, 22.0), (28.0, 42.0), (44.0, 58.0))


def summarize(motion, report):
    errs = np.array(sorted(v['maxErrMm'] for v in report['contactPerNote'].values())) if report.get('contactPerNote') else np.array([0.0])
    p = report['penetrationProxyMm']
    fstep, wstep = [], []
    for h in motion['hands'].values():
        X = np.array(h['dofs'])
        fstep.append(np.percentile(np.degrees(np.abs(np.diff(X[:, 8:], axis=0))).max(1), 99))
        wstep.append(np.percentile(np.linalg.norm(np.diff(X[:, :3], axis=0), axis=1) * 1000, 99))
    return {'notes': int(len(errs)), 'within': float((errs <= 1.5).mean()), 'median': float(np.median(errs)), 'p90': float(np.percentile(errs, 90)),
            'keyPen': float(max(p['proxy']['depthMm'], p['tip']['depthMm'])), 'bodyPen': float(p['body']['depthMm']),
            'hands': float(p['hands']['depthMm']), 'fingers': float(p['finger']['depthMm']),
            'fingerStepP99': float(max(fstep)), 'wristStepP99': float(max(wstep))}


def score(m):
    """Lower is better. Contact first (share within 1.5 mm, median, p90), then penetration and hand/finger contact beyond
    small allowances, then joint speed beyond what the source motion itself shows (fingers ~10 deg/frame, wrist ~6 mm/frame)."""
    return (10 * (1 - m['within']) + 0.5 * m['median'] + 0.1 * m['p90']
            + 0.2 * max(m['keyPen'] - 1, 0) + 0.2 * m['bodyPen'] + 0.2 * max(m['hands'] - 2, 0) + 0.1 * max(m['fingers'] - 2, 0)
            + 0.5 * max(m['fingerStepP99'] - 10, 0) + 1.0 * max(m['wristStepP99'] - 6, 0))


def run_clip(args):
    export, params, clip = args
    rt.set_params(params)
    motion, report, _ = rt.retarget_file(export, None, do_eval=True, start=clip[0], end=clip[1], quiet=True)
    return summarize(motion, report)


def current_params():
    return {k: getattr(rt, k) for k in SPACE}


def sample(rng, around=None, scale=0.15):
    out = {}
    for k, (lo, hi, kind) in SPACE.items():
        v = rng.uniform(lo, hi) if around is None else float(np.clip(around[k] + rng.normal() * scale * (hi - lo), lo, hi))
        out[k] = int(round(v)) if kind == 'i' else round(v, 5)
    return out


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('export'); ap.add_argument('--trials', type=int, default=40); ap.add_argument('--random', type=int, default=16)
    ap.add_argument('--out', default=str(HERE / 'runs-generator' / 'autotune')); ap.add_argument('--seed', type=int, default=0)
    a = ap.parse_args()
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(a.seed)
    export = json.load(open(a.export))
    best = None
    log = open(out / 'trials.jsonl', 'a', encoding='utf-8')
    with ProcessPoolExecutor(len(CLIPS)) as ex:
        for trial in range(a.trials):
            params = current_params() if trial == 0 else sample(rng) if trial <= a.random else sample(rng, best['params'])
            c = time.perf_counter()
            clips = list(ex.map(run_clip, [(export, params, clip) for clip in CLIPS]))
            mean = {k: float(np.mean([m[k] for m in clips])) for k in clips[0]}
            sc = float(np.mean([score(m) for m in clips]))
            rec = {'trial': trial, 'score': round(sc, 4), 'params': params, 'mean': {k: round(v, 3) for k, v in mean.items()},
                   'wallS': round(time.perf_counter() - c, 1), 'export': str(a.export), 'clips': CLIPS}
            log.write(json.dumps(rec) + '\n'); log.flush()
            tag = ''
            if best is None or sc < best['score']:
                best = rec; tag = '  <- best'
                (out / 'best.json').write_text(json.dumps(best, indent=1))
            print(f"trial {trial:3d} score {sc:7.3f} within {mean['within']:.2f} median {mean['median']:.2f} keyPen {mean['keyPen']:.1f} "
                  f"hands {mean['hands']:.1f} fstep {mean['fingerStepP99']:.1f} ({rec['wallS']} s){tag}", flush=True)
    print('best', json.dumps(best, indent=1))
