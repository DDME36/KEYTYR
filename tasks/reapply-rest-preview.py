"""Fast preview tool: reapply rest_pose v2, torso-sway forearm_pass, and hand_expression
to an existing baked .motion.json without re-running the slow GPU trajectory optimizer.

Writes a new take (e.g. studio-anim2-<short>) alongside the library without modifying the source.
Note: strips the earlier v1 rest_pose wrist offset before applying v2 so hands are not double-retracted.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import time

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SOLVER = ROOT / 'handoff-bundle/hand-solver'
OUT = SOLVER / 'runs-generator/out-hthesia'
sys.path.insert(0, str(SOLVER))

from calibrate import load_overlay  # noqa: E402
import forearm_pass  # noqa: E402
import hand_expression  # noqa: E402
from keyboard import Keyboard  # noqa: E402
from motion import bake_changed_frames  # noqa: E402
import rest_pose  # noqa: E402
from rig import load_hands  # noqa: E402
import solver  # noqa: E402


class _BakedSchedule:
    def __init__(self, m: dict):
        self.t0 = m['t0']
        self.step = m['step']
        self.nf = m['frameCount']
        self.times = self.t0 + self.step * np.arange(self.nf)
        self.keys = [int(k[3:]) - 21 for k in m['keys']['ids']]
        self._kmap = {ki: idx for idx, ki in enumerate(self.keys)}
        self._ang = np.asarray(m['keys']['anglesRad'], dtype=float)
        vel = {n['id']: n.get('velocity', 0.5) for n in m.get('notes', ())}
        self.finger = {'L': {f: [] for f in range(1, 6)}, 'R': {f: [] for f in range(1, 6)}}
        for c in m.get('contacts', ()):
            s, f = c['hand'], int(c['finger'])
            ph = c['phases']
            self.finger[s][f].append({
                'id': c['noteId'],
                'key': int(c['keyId'][3:]) - 21,
                'touch': ph['press'][0],
                'on': ph['hold'][0],
                'off': ph['hold'][1],
                'end': ph['release'][1],
                'velocity': vel.get(c['noteId'], 0.5),
            })

    def key_angle(self, key: int, t: float) -> float:
        idx = self._kmap.get(int(key))
        if idx is None:
            return 0.0
        u = np.clip((t - self.t0) / self.step, 0.0, self.nf - 1)
        i = int(u)
        j = min(self.nf - 1, i + 1)
        a = u - i
        return float((1 - a) * self._ang[i, idx] + a * self._ang[j, idx])

    def angles(self, keys, t: float) -> np.ndarray:
        return np.array([self.key_angle(int(k), t) for k in keys], dtype=float)


def _undo_v1_rest(motion: dict, poses: dict[str, np.ndarray]) -> None:
    if not motion.get('metadata', {}).get('restPose'):
        return
    t0, step = motion['t0'], motion['step']
    for side, x in poses.items():
        if motion['metadata']['restPose'].get(side, {}).get('frames', 0) <= 0:
            continue
        if motion['metadata']['restPose'].get(side, {}).get('version', 1) >= 2:
            continue
        times = t0 + step * np.arange(len(x))
        busy = rest_pose.busy_intervals(motion, side)
        w = np.zeros(len(x))
        edges = [times[0]] + [v for sp in busy for v in sp] + [times[-1]]
        for k in range(0, len(edges), 2):
            a, b = edges[k], edges[k + 1]
            first, last = k == 0, k == len(edges) - 2
            room = (b - a) - (0 if first else 0.25 + 0.9) - (0 if last else 0.25 + 1.1)
            if room < 0 or (not first and not last and b - a < 4.0):
                continue
            inside = (times >= a) & (times <= b)
            rise = np.ones(len(x)) if first else rest_pose.smooth((times - (a + 0.25)) / 0.9)
            fall = np.ones(len(x)) if last else rest_pose.smooth(((b - 0.25) - times) / 1.1)
            w[inside] = np.maximum(w[inside], (rise * fall)[inside])
        breath = np.sin(2 * np.pi * times / 4.2)
        x[:, 1] -= w * (0.010 + 0.0012 * breath) + 0.010 * 4 * w * (1 - w)
        x[:, 2] -= w * 0.055


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('src', help='Source fixture stem in out-hthesia/ or path to .motion.json')
    ap.add_argument('dst', help='Destination fixture stem in out-hthesia/ (e.g. studio-anim2-spirited)')
    ap.add_argument('--title', default=None)
    ap.add_argument('--touch', default='natural', choices=[*hand_expression.TOUCH, 'off'])
    args = ap.parse_args()

    src_path = Path(args.src)
    if not src_path.is_file():
        src_path = OUT / f'{args.src}.motion.json'
    t0 = time.perf_counter()
    m = json.loads(src_path.read_bytes())
    rig_rev = m['metadata']['rigRevision'].rsplit('-', 1)[1]
    kb = Keyboard()
    hands, *_ = load_hands(kb.layout, rig_rev)
    overlay = load_overlay(hands)
    sch = _BakedSchedule(m)
    hs = {s: solver.HandSolver(h, kb, sch, overlay) for s, h in hands.items()}
    poses = {s: np.asarray(h['dofs'], dtype=float).copy() for s, h in m['hands'].items()}
    orig = {s: p.copy() for s, p in poses.items()}

    _undo_v1_rest(m, poses)
    if rest_pose.RESTPOSE:
        m['metadata']['restPose'] = rest_pose.apply_rest_pose(m, poses, hs)
    if forearm_pass.ARMANGLE:
        m['metadata']['armAngle'] = forearm_pass.apply_forearm(m, poses, hs)
    prev_style = (m['metadata'].get('expression') or {}).get('style', 'off')
    if prev_style == 'off' and args.touch != 'off':
        m['metadata']['expression'] = hand_expression.apply_expression(m, poses, hs, sch, kb, args.touch)

    # Guardrail: verify frames during hold/press did not drift on fingertips or wrist position.
    max_hold_pos_mm = 0.0
    times = sch.times
    for c in m.get('contacts', ()):
        s = c['hand']
        a, b = times.searchsorted([c['phases']['press'][0], c['phases']['hold'][1]])
        if b > a:
            d = np.abs(poses[s][a:b, :3] - orig[s][a:b, :3]).max() * 1000.0
            max_hold_pos_mm = max(max_hold_pos_mm, float(d))

    bake_changed_frames(m, poses, hands)
    dst_path = OUT / f'{args.dst}.motion.json'
    dst_path.write_text(json.dumps(m, separators=(',', ':')), encoding='utf-8')
    meta_path = OUT / f'{args.dst}.meta.json'
    meta_path.write_text(json.dumps({
        'title': args.title or f'{args.dst} (anim v2 preview)',
        'createdAt': round(time.time(), 1),
    }, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'{args.dst}: {time.perf_counter() - t0:.1f} s | maxHoldWristDrift={max_hold_pos_mm:.6f} mm')
    print('  restPose:', json.dumps(m['metadata'].get('restPose')))
    print('  torsoSwayMaxCm:', m['metadata'].get('armAngle', {}).get('_torsoSwayMaxCm'))
    print('  expression:', json.dumps(m['metadata'].get('expression')))


if __name__ == '__main__':
    main()
