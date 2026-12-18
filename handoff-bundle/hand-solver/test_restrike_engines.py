"""Engine- and style-parameterized Key56 thumb restrike regression test.

Unlike the external .codex check_v31_restrike.py (which hardcodes KEYTYR_HAND_ENGINE='v3' on line 26),
this in-repo test sets KEYTYR_HAND_ENGINE and KEYTYR_STYLE BEFORE importing solver modules in a fresh
subprocess, asserts motion_profile matches the requested engine/style, and separates:
  1. Stage-2 synthetic Key56 thumb restrike (1 mm & 9 mm) on CPU and CUDA (solver tip samples).
  2. Optional --full-bake Key56 thumb restrike through own_gen + travel_shape + contact_polish + run_mesh=True.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOLVER_DIR = Path(__file__).resolve().parent

STAGE2_WORKER = r"""
import json, os, sys
from pathlib import Path
import numpy as np
from scipy.optimize import brentq
import torch

solver_dir = Path(sys.argv[1])
exp_eng, exp_style = sys.argv[2], sys.argv[3]
cpu_only = sys.argv[4] == '1'
sys.path.insert(0, str(solver_dir))

import motion_profile
assert motion_profile.ENGINE == exp_eng, f'ENGINE mismatch: expected {exp_eng!r}, got {motion_profile.ENGINE!r}'
assert motion_profile.PERFORMANCE_STYLE == exp_style, f'STYLE mismatch: expected {exp_style!r}, got {motion_profile.PERFORMANCE_STYLE!r}'

import travel_shape as travel
from prepare_baked import BakedSchedule, Keyboard, HandSolver, load_hands, load_overlay

kb = Keyboard()
hands = load_hands(kb.layout, 'v8')[0]
overlay = load_overlay(hands)
dt, n = 1.0 / 60.0, 50
times = np.arange(n) * dt
ki = kb.index(56)
contacts = []
for i in (10, 24):
    phases = dict(
        approach=[times[i - 5], times[i]],
        press=[times[i], times[i + 2]],
        hold=[times[i + 2], times[i + 8]],
        release=[times[i + 8], times[i + 10] + (0.006 if i == 10 else 0.0)],
    )
    contacts.append(dict(hand='R', finger=1, keyId='Key56', noteId=str(i), phases=phases))
angles = kb.max_angle[ki] * np.interp(np.arange(n), [0, 10, 12, 18, 20.36, 24, 26, 32, 34, 49], [0, 0, 1, 1, 0, 0, 1, 1, 0, 0])
motion = dict(t0=0.0, step=dt, frameCount=n, contacts=contacts, keys=dict(ids=['Key56'], anglesRad=angles[:, None]))
sch = BakedSchedule(motion)
solvers = {s: HandSolver(hands[s], kb, sch, overlay) for s in 'LR'}
right = solvers['R']

def tip_dist_mm(q, idx):
    pts = right.geometry(q)[1][0]
    return float(1000.0 * kb.signed_distance(pts, np.zeros(len(pts)), np.array([ki]), angles[idx:idx + 1]).min())

base = right.home.copy()
rotation, origin = kb.frame(ki, kb.max_angle[ki])
center = 0.5 * (kb.region_hi[ki] + kb.region_lo[ki])
pts0 = right.geometry(base)[1][0]
base[:3] += origin + rotation @ center - pts0[pts0[:, 1].argmin()]
pose_l = np.tile(solvers['L'].home, (n, 1))
pose_l[:, 0], pose_l[:, 1] = -0.43, 0.095

devices = ['cpu']
if not cpu_only and torch.cuda.is_available():
    devices.append('cuda')

cases = []
for lift_mm in (1.0, 9.0):
    pose_r = np.tile(base, (n, 1))
    targets = np.interp(
        np.arange(n),
        [0, 8, 10, 18, 19, 20, 21, 22, 23, 24, 32, 35, 49],
        [3.0, 1.0, 0.0, 0.0, lift_mm * 0.2, lift_mm * 0.7, lift_mm, lift_mm * 0.78, lift_mm * 0.28, 0.0, 0.0, 2.0, 3.0],
    )
    for idx_f, q in enumerate(pose_r):
        def _err(a):
            q[8] = a
            return tip_dist_mm(q, idx_f) - targets[idx_f]
        q[8] = brentq(_err, -0.23, 0.13)
    assert np.all(pose_r >= right.lo - 1e-8) and np.all(pose_r <= right.hi + 1e-8)
    before = {'L': pose_l.copy(), 'R': pose_r.copy()}
    poses = {s: v.copy() for s, v in before.items()}
    in_mm = [round(tip_dist_mm(before['R'][i], i), 4) for i in range(19, 24)]
    travel.shape_travel(motion, poses, solvers, sch, kb)
    tr_mm = [round(tip_dist_mm(poses['R'][i], i), 4) for i in range(19, 24)]
    dev_res = {}
    for dev in devices:
        prev_env = os.environ.get('TRAVEL_CPU_GUARD')
        os.environ['TRAVEL_CPU_GUARD'] = '1' if dev == 'cpu' else '0'
        try:
            g = {s: v.copy() for s, v in poses.items()}
            det = {}
            rev = travel.guard_collisions(motion, before, g, solvers, sch, kb, details=det)
            out_mm = [round(tip_dist_mm(g['R'][i], i), 4) for i in range(19, 24)]
            max_drop = max(max(0.0, a - b) for a, b in zip(in_mm, out_mm))
            dev_res[dev] = {
                'clearanceMm': out_mm,
                'minClearanceMm': min(out_mm),
                'maxDropMm': round(max_drop, 4),
                'revertedFrames': int(rev),
                'residualCollisionFrames': int(det.get('residualCollisionFrames', -1)),
            }
            assert det.get('residualCollisionFrames') == 0, (exp_eng, exp_style, lift_mm, dev, det)
            assert min(out_mm) >= min(in_mm) - 0.05, (exp_eng, exp_style, lift_mm, dev, in_mm, out_mm)
        finally:
            if prev_env is None:
                os.environ.pop('TRAVEL_CPU_GUARD', None)
            else:
                os.environ['TRAVEL_CPU_GUARD'] = prev_env
    cases.append({'liftMm': lift_mm, 'inputMm': in_mm, 'afterTravelMm': tr_mm, 'devices': dev_res})

print('RESTRIKE_S2 ' + json.dumps({
    'engine': motion_profile.ENGINE,
    'style': motion_profile.PERFORMANCE_STYLE,
    'playV4': bool(motion_profile.PLAY_V4),
    'playV41': bool(getattr(motion_profile, 'PLAY_V41', False)),
    'cases': cases,
}))
"""

FULL_BAKE_WORKER = r"""
import json, os, runpy, sys, tempfile
from pathlib import Path
import numpy as np

root = Path(sys.argv[1])
exp_eng, exp_style = sys.argv[2], sys.argv[3]
sys.path.insert(0, str(root / 'handoff-bundle/hand-solver'))
os.environ['OWN_EVAL'] = '0'

import motion_profile
assert motion_profile.ENGINE == exp_eng, f'ENGINE mismatch: expected {exp_eng!r}, got {motion_profile.ENGINE!r}'
assert motion_profile.PERFORMANCE_STYLE == exp_style, f'STYLE mismatch: expected {exp_style!r}, got {motion_profile.PERFORMANCE_STYLE!r}'

import own_gen, rest_pose, forearm_pass, hand_expression, motion_audit
from travel_shape import shape_travel, guard_collisions, measure_penetration
T = runpy.run_path(str(root / 'tasks/trial-finger-anatomy.py'))
TW = runpy.run_path(str(root / 'tasks/travel-weight.py'))
RNC = runpy.run_path(str(root / 'tasks/refine-natural-contacts.py'))

# Synthetic 3-strike Key56 (G#3, pitch 56) repeated right-thumb passage (100 ms gap).
src_doc = {
    'song': 'key56_restrike', 'fps': 60, 't0': 0.0, 'frames': 180, 'pedals': [],
    'notes': [
        {'pitch': 56, 'start': 0.50, 'end': 0.65, 'velocity': 88, 'lockedHand': 'R', 'lockedFinger': 1},
        {'pitch': 56, 'start': 0.75, 'end': 0.90, 'velocity': 92, 'lockedHand': 'R', 'lockedFinger': 1},
        {'pitch': 56, 'start': 1.00, 'end': 1.15, 'velocity': 90, 'lockedHand': 'R', 'lockedFinger': 1},
    ],
}
with tempfile.TemporaryDirectory() as td:
    src_p = os.path.join(td, 'key56_restrike.json')
    with open(src_p, 'w', encoding='utf-8') as fh:
        json.dump(src_doc, fh)
    m, _, _ = own_gen.generate(
        src_p, f'_rs_{exp_eng}_{exp_style}', start=0.0, end=1.6,
        anatomical=True, hold_lock=True, calm_arm=True, natural_hand=True,
        rig='v8', articulate=True, write_output=False,
    )
kb = T['Keyboard'](); hands = T['load_hands'](kb.layout, 'v8')[0]; ov = T['load_overlay'](hands)
sch = T['BakedSchedule'](m); hs = {s: T['HandSolver'](h, kb, sch, ov) for s, h in hands.items()}
poses = {s: np.asarray(h['dofs'], float).copy() for s, h in m['hands'].items()}
before = {s: p.copy() for s, p in poses.items()}
shape_travel(m, poses, hs, sch, kb); sch = hs['L'].s
gdet = {}; rev = guard_collisions(m, before, poses, hs, sch, kb, details=gdet)
base = TW['_light_audit'](m, poses, hs, sch, kb)
RNC['repair_large'](m, poses, hs, sch, kb, base)
RNC['press_depth'](m, poses, hs, sch, kb)
RNC['damp_held_sway'](m, poses, hs, sch, kb)
if rest_pose.RESTPOSE: rest_pose.apply_rest_pose(m, poses, hs)
if forearm_pass.ARMANGLE: forearm_pass.apply_forearm(m, poses, hs)
hand_expression.apply_expression(m, poses, hs, sch, kb, None)
aud = T['audit'](m, poses, hs, sch, kb, run_mesh=True)
pen = measure_penetration(m, poses, hs, sch, kb, tight_mine=True)['all']

# Measure peak thumb clearance above Key56 in both 100ms inter-strike gaps (0.65..0.75, 0.90..1.00).
ki = kb.index(56)
right = hs['R']
times = sch.times
gap_peaks = []
for ga, gb in ((0.65, 0.75), (0.90, 1.00)):
    best = -999.0
    for idx in range(len(times)):
        if ga <= times[idx] <= gb:
            pts = right.geometry(poses['R'][idx])[1][0]
            ang = np.array([sch.key_angle(ki, times[idx])])
            dmm = float(1000.0 * kb.signed_distance(pts, np.zeros(len(pts)), np.array([ki]), ang).min())
            if dmm > best:
                best = dmm
    gap_peaks.append(round(best, 3))

m['metadata']['handEngine'] = motion_profile.ENGINE
m['metadata']['performanceStyle'] = motion_profile.PERFORMANCE_STYLE
uln = motion_audit.extract_ulnar_metrics(m)
assert gdet['residualCollisionFrames'] == 0, gdet
assert aud['caseMm'] == 0.0, aud['caseMm']
assert min(gap_peaks) > 1.5, f'Restrike lift collapsed: {gap_peaks}'

print('RESTRIKE_FULL ' + json.dumps({
    'engine': motion_profile.ENGINE,
    'style': motion_profile.PERFORMANCE_STYLE,
    'gapClearancePeakMm': gap_peaks,
    'slip': round(float(aud['holdSlipMm']), 3),
    'gap': round(float(aud['strikeGapMm']), 3),
    'extKey': round(float(aud['externalKeyMm']), 3),
    'ownKey': round(float(aud['ownKeyMm']), 3),
    'caseMm': round(float(aud['caseMm']), 3),
    'absMax': pen['maxMm'],
    'resColl': gdet['residualCollisionFrames'],
    'ulnarMaxDeg': uln.get('ulnarMaxDeg'),
}))
"""


def run_combo(engine: str, style: str, *, cpu_only: bool = False, full_bake: bool = False) -> dict:
    env = {k: v for k, v in os.environ.items() if k not in ('KEYTYR_HAND_ENGINE', 'KEYTYR_STYLE', 'KEYTYR_EXP', 'KEYTYR_TOUCH')}
    env['KEYTYR_HAND_ENGINE'] = engine
    env['KEYTYR_STYLE'] = style
    r1 = subprocess.run(
        [sys.executable, '-c', STAGE2_WORKER, str(SOLVER_DIR), engine, style, '1' if cpu_only else '0'],
        env=env, capture_output=True, text=True, cwd=str(ROOT),
    )
    if r1.returncode != 0:
        raise RuntimeError(f'Stage2 restrike failed for {engine}/{style}:\n{r1.stdout[-1000:]}\n{r1.stderr[-1500:]}')
    s2 = None
    for ln in r1.stdout.splitlines():
        if ln.startswith('RESTRIKE_S2 '):
            s2 = json.loads(ln[12:])
    assert s2 is not None, r1.stdout
    out = {'stage2': s2, 'fullBake': None}
    if full_bake:
        r2 = subprocess.run(
            [sys.executable, '-c', FULL_BAKE_WORKER, str(ROOT), engine, style],
            env=env, capture_output=True, text=True, cwd=str(ROOT),
        )
        if r2.returncode != 0:
            raise RuntimeError(f'Full-bake restrike failed for {engine}/{style}:\n{r2.stdout[-1000:]}\n{r2.stderr[-1500:]}')
        for ln in r2.stdout.splitlines():
            if ln.startswith('RESTRIKE_FULL '):
                out['fullBake'] = json.loads(ln[14:])
        assert out['fullBake'] is not None, r2.stdout
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--combos', default='v3:classical,v4:soft,v4:classical,v4:bold,v4.1:soft,v4.1:classical,v4.1:bold',
                    help='Comma-separated engine:style list')
    ap.add_argument('--cpu-only', action='store_true')
    ap.add_argument('--full-bake', action='store_true')
    ap.add_argument('--out-json', default='')
    args = ap.parse_args()
    results = []
    for item in args.combos.split(','):
        item = item.strip()
        if not item:
            continue
        eng, sty = item.split(':', 1) if ':' in item else (item, 'classical')
        res = run_combo(eng, sty, cpu_only=args.cpu_only, full_bake=args.full_bake)
        results.append(res)
        s2 = res['stage2']
        c1, c9 = s2['cases'][0], s2['cases'][1]
        devs = list(c1['devices'].keys())
        summary = f"ok Stage2 {eng}/{sty} ({'+'.join(devs)}): 1mm min={c1['devices'][devs[-1]]['minClearanceMm']:.3f}mm res={c1['devices'][devs[-1]]['residualCollisionFrames']} | 9mm min={c9['devices'][devs[-1]]['minClearanceMm']:.3f}mm res={c9['devices'][devs[-1]]['residualCollisionFrames']}"
        if res['fullBake']:
            fb = res['fullBake']
            summary += f" | fullBake+mesh peaks={fb['gapClearancePeakMm']}mm slip={fb['slip']} gap={fb['gap']} ext={fb['extKey']} case={fb['caseMm']} ulnar={fb['ulnarMaxDeg']}deg"
        print(summary, flush=True)
    if args.out_json:
        Path(args.out_json).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out_json).write_text(json.dumps(results, indent=2), encoding='utf-8')
    print(f'Restrike engine matrix passed ({len(results)} combos, full_bake={args.full_bake}).')


if __name__ == '__main__':
    main()
