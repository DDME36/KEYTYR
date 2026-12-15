"""Render A/B motion data and check the press/hold contract on solved v8 takes.

Example:
  python tasks/compare-hand-expression.py OUTPUT TITANIC BIGASS FUJII SPIRIT
  python tasks/build-touch-preview.py OUTPUT KEYTYR-Touch-Preview.html

Inputs are paths to .motion.json takes from run-own-pipeline.py --touch off.
No MIDI re-solving. Use the same input take for every preset.
"""
import argparse
import copy
import json
from pathlib import Path
import runpy
import sys
import time

import numpy as np
from scipy.ndimage import gaussian_filter1d

TASKS = Path(__file__).resolve().parent
SOLVER = TASKS.parent / 'handoff-bundle/hand-solver'
sys.path.insert(0, str(SOLVER))
from hand_expression import TOUCH, apply_expression
from motion import bake_changed_frames
from prepare_baked import BakedSchedule, HandSolver, Keyboard, load_hands, load_overlay
from travel_shape import FINGER_COLS

measure = runpy.run_path(str(TASKS / 'measure-style-ruler.py'))['measure_take']
audit = runpy.run_path(str(TASKS / 'travel-weight.py'))['_light_audit']


def check_contract(original, take, poses, schedule):
    for key in ('notes', 'contacts', 'assignments', 'pedals', 'soundEnd', 'keys'):
        if original[key] != take[key]:
            raise AssertionError(f'Changed {key}')
    for c in original['contacts']:
        side, finger, phases = c['hand'], c['finger'], c['phases']
        a, b = schedule.times.searchsorted([phases['press'][0], phases['hold'][1]])
        # Protect samples on both sides of a sub-frame press and key release.
        sl = slice(max(0, a-1), b+1)
        cols = list(range(8)) + FINGER_COLS[finger-1]
        prior = np.asarray(original['hands'][side]['dofs'][sl])
        if len(prior) and not np.array_equal(prior[:, cols], poses[side][sl, cols]):
            raise AssertionError(f"Changed supporting finger on {c['noteId']}")
        old, new = original['hands'][side], take['hands'][side]
        if old['forearmTranslationM'][sl] != new['forearmTranslationM'][sl]:
            raise AssertionError(f"Changed arm translation on {c['noteId']}")
        first = 4 * (2 + 3 * (finger - 1))
        for a0, a1 in zip(old['localRotations'][sl], new['localRotations'][sl]):
            if a0[:8] != a1[:8] or a0[first:first+12] != a1[first:first+12]:
                raise AssertionError(f"Changed baked contact rotation on {c['noteId']}")


def shake_degrees(m, schedule, poses):
    # RMS residual vs. a 4 Hz Gaussian trend. This also includes intentional
    # fast changes, so it is a proxy for shake, not a perceptual score.
    groups = [[], [], []]
    for s, x in poses.items():
        residual = np.degrees(x - gaussian_filter1d(x, 1/(2*np.pi*4*m['step']), axis=0))
        for finger, cols in enumerate(FINGER_COLS, start=1):
            mask = np.zeros(len(x), dtype=int)
            for c in m['contacts']:
                if c['hand'] == s and c['finger'] == finger:
                    p = c['phases']
                    a, b, e = schedule.times.searchsorted([p['approach'][0], p['press'][0], p['release'][1]])
                    mask[a:b] = 1
                    mask[b:e] = 2
            for phase, values in enumerate(groups):
                values.extend(residual[mask == phase][:, cols[:4]].ravel())
    return [round(float(np.mean(np.square(v))**.5), 4) if v else None for v in groups]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    songs = ['titanic', 'bigass', 'fujii', 'spirit']
    for song in songs:
        parser.add_argument(song, type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    kb = Keyboard()
    hands = load_hands(kb.layout, 'v8')[0]
    overlay = load_overlay(hands)
    results, cache = {}, {}
    for song in songs:
        original = json.loads(getattr(args, song).read_bytes())
        if original['metadata'].get('expression', {}).get('style', 'off') != 'off':
            raise ValueError('Already phrased. Use a take made with --touch off.')
        sch = BakedSchedule(original)
        solvers = {s: HandSolver(h, kb, sch, overlay) for s, h in hands.items()}
        results[song] = {}
        for style in ['off', *TOUCH]:
            take = copy.deepcopy(original)
            poses = {s: np.array(h['dofs'], dtype=float) for s, h in take['hands'].items()}
            begin = time.perf_counter()
            info = apply_expression(take, poses, solvers, sch, kb, style)
            elapsed = time.perf_counter() - begin
            take['metadata']['expression'] = info
            bake_changed_frames(take, poses, hands)
            check_contract(original, take, poses, sch)
            path = args.output / f'{song}-feel-{style}.motion.json'
            path.write_text(json.dumps(take, separators=(',', ':')), encoding='utf-8')
            stats = measure(str(path), kb, cache)
            check = audit(take, poses, solvers, sch, kb)
            if style == 'off':
                baseline = check
            for metric in ('strikeGapByNoteMm', 'holdPeakByNoteMm'):
                if check[metric] != baseline[metric]:
                    raise AssertionError(f'{song}: {style} changed {metric}')
            results[song][style] = dict(
                sec=round(elapsed, 4), counts=len(take['contacts']), style=stats, info=info,
                audit=dict(shake=shake_degrees(take, sch, poses),
                           gap=check['strikeGapMm'], slip=check['holdSlipMm']))
            print(song, style, stats['strikes'], 'verified', flush=True)
    (args.output / 'feel-results.json').write_text(json.dumps(results, indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()
