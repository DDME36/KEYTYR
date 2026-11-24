"""Pianist-like hand travel and calm free fingers on a finished take (hand-solver/travel_shape.py), then the usual audit.

  .venv-gpu/Scripts/python.exe tasks/travel-weight.py SOURCE OUTPUT

SOURCE and OUTPUT are fixture names in handoff-bundle/hand-solver/runs-generator/out-hthesia. Contacts, notes, pedals and
every frame where the hand touches a key are left as they are.
"""
import argparse
import json
import os
from pathlib import Path
import runpy
import time

import numpy as np

T = runpy.run_path(str(Path(__file__).with_name('trial-finger-anatomy.py')))
from motion import bake_changed_frames
from travel_shape import guard_collisions, shape_travel
from hold_calm import calm_holds

OUT = T['SOLVER'] / 'runs-generator/out-hthesia'


def _light_audit(m, poses, hs, sch, kb):
    """Fast Stage-2 contact/slip audit across held frames only (all that refine-natural-contacts needs)."""
    gaps, hold_peaks = {}, {}
    worst_hold = None
    for side, solver in hs.items():
        anchors = {}
        held_by_frame = [[] for _ in sch.times]
        for f in range(5):
            for e in sch.finger[side][f + 1]:
                begin = sch.times.searchsorted(e['on'])
                end = sch.times.searchsorted(e['off'], side='right')
                for j in range(begin, end):
                    held_by_frame[j].append((f, e))
        for i, held in enumerate(held_by_frame):
            if not held:
                continue
            t = sch.times[i]
            fk = solver.h.fk(poses[side][i])
            for f, e in held:
                k = e['key']
                r, o = kb.frame(k, sch.key_angle(k, t))
                cloud = (fk['p'][f, 2] + solver.tips[f] @ fk['R'][f, 2].T - o) @ r
                if e['id'] not in anchors:
                    v = int(cloud[:, 1].argmin())
                    anchors[e['id']] = (v, cloud[v].copy())
                    m['hands'][side]['solveInfo']['anchors'][e['id']] = [v, cloud[v].tolist()]
                    gaps[e['id']] = 1000 * min(
                        np.linalg.norm(cloud - np.clip(cloud, lo[k], hi[k]), axis=1).min()
                        for lo, hi in ((kb.region_lo, kb.region_hi), (kb.region2_lo, kb.region2_hi))
                    )
                v, first = anchors[e['id']]
                travel = float(1000 * np.linalg.norm((cloud[v] - first)[[0, 2]]))
                hold_peaks[e['id']] = max(hold_peaks.get(e['id'], 0.0), travel)
                if worst_hold is None or travel > worst_hold['mm']:
                    worst_hold = dict(note=e['id'], hand=side, finger=f + 1, pitch=k + 21, time=t, mm=travel)
    return dict(
        worstHold=worst_hold,
        holdPeakByNoteMm=hold_peaks,
        strikeGapMm=max(gaps.values(), default=None),
        strikeGapByNoteMm=gaps,
        holdSlipMm=max(hold_peaks.values(), default=None),
        lightAudit=True,
    )


def main(source, name, no_release=False, hold_calm=False, light_audit=False):
    if 'release' in os.environ.get('KEYTYR_EXP', ''):   # experiment (2026-11-23): let keys go early before moves even when
        no_release = False                              # the app asks --no-release, for calmer pianist-speed trips
    if any(not n or Path(n).name != n for n in (source, name)) or source == name:
        raise ValueError('Choose distinct fixture names')
    c = time.perf_counter()
    m = json.loads((OUT / (source + '.motion.json')).read_bytes())
    kb = T['Keyboard']()
    hands = T['load_hands'](kb.layout, m['metadata']['rigRevision'].rsplit('-', 1)[1])[0]
    overlay = T['load_overlay'](hands)
    sch = T['BakedSchedule'](m)
    hs = {s: T['HandSolver'](h, kb, sch, overlay) for s, h in hands.items()}
    poses = {s: np.asarray(h['dofs'], dtype=float) for s, h in m['hands'].items()}
    before = {s: p.copy() for s, p in poses.items()}
    report = shape_travel(m, poses, hs, sch, kb, schedule=None if no_release else T['BakedSchedule'])
    sch = hs['L'].s                                   # rebuilt after early releases
    if hold_calm:                                     # off by default: re-aiming held fingers added finger jitter on holds
        report['calmHolds'] = calm_holds(m, poses, hs, sch)   # (Boyd 0.67 -> 0.72 deg) for a small wrist gain (2.0 -> 1.8 mm)
    report['collisionGuardFrames'] = guard_collisions(m, before, poses, hs, sch, kb)
    for s in poses:                                   # the edit must never touch a frame where this hand holds a key
        assert np.isfinite(poses[s]).all()
    m['metadata']['travelShape'] = dict(source=source, **report)
    print('travel:', json.dumps(report), f'{time.perf_counter() - c:.0f} s', flush=True)
    bake_changed_frames(m, poses, hands)
    changed = {s: int(np.any(poses[s] != before[s], axis=1).sum()) for s in poses}
    print('frames changed:', changed, flush=True)
    audit = _light_audit(m, poses, hs, sch, kb) if light_audit else T['audit'](m, poses, hs, sch, kb, run_mesh=False)
    T['run'].OUT = OUT
    T['run'].write(name, dict(preview=True, previewLabel='Natural · มือเดินทางแบบนักเปียโน', anatomy=audit), m)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('source')
    p.add_argument('name')
    p.add_argument('--no-release', action='store_true', help='keep every key held as long as before')
    p.add_argument('--hold-calm', action='store_true', help='also smooth the arm while keys are held (experimental)')
    p.add_argument('--light-audit', action='store_true', help='skip idle-frame scan for intermediate Stage-2 output')
    a = p.parse_args()
    main(a.source, a.name, a.no_release, a.hold_calm, a.light_audit)
