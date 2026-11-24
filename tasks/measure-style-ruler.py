"""Self-contained style ruler comparing any .motion.json take against real pianist statistics (ruler/style_targets.json).

  .venv-gpu/Scripts/python.exe tasks/measure-style-ruler.py NAME [NAME ...]
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import torch

ROOT = Path(__file__).resolve().parents[1]
SOLVER = ROOT / 'handoff-bundle/hand-solver'
OUT = SOLVER / 'runs-generator/out-hthesia'
sys.path.insert(0, str(SOLVER))

import gpu_refine as g  # noqa: E402
import solver  # noqa: E402
from calibrate import load_overlay  # noqa: E402
from keyboard import Keyboard  # noqa: E402
from rig import load_hands  # noqa: E402


def measure_take(name: str, kb: Keyboard | None = None, hands_cache: dict | None = None) -> dict:
    path = Path(name)
    if not path.exists():
        path = OUT / f'{name}.motion.json'
    m = json.loads(path.read_bytes())
    kb = kb or Keyboard()
    rev = m['metadata']['rigRevision'].rsplit('-', 1)[1]
    if hands_cache is not None and rev in hands_cache:
        hands, overlay = hands_cache[rev]
    else:
        hands = load_hands(kb.layout, rev)[0]
        overlay = load_overlay(hands)
        if hands_cache is not None:
            hands_cache[rev] = (hands, overlay)

    fps = round(1.0 / m['step'])
    t0 = float(m['t0'])
    sch = solver.Schedule([], {}, kb)
    R, wrist_p99, wrist_max, rel = [], [], [], []
    by_hand = {'L': {f: [] for f in range(1, 6)}, 'R': {f: [] for f in range(1, 6)}}
    for c in m['contacts']:
        h = c['phases']['hold']
        by_hand[c['hand']][c['finger']].append({
            'key': int(c['keyId'][3:]) - 21,
            'on': float(h[0]),
            'off': float(h[1]),
        })

    for s in 'LR':
        hs = solver.HandSolver(hands[s], kb, sch, overlay)
        th = g.TorchHand(hs, torch.device('cpu'))
        D = np.asarray(m['hands'][s]['dofs'], dtype=np.float32)
        with torch.no_grad():
            _, _, _, pw, _, P = th.fk(torch.as_tensor(D))
            _, tips, _ = th.geometry(torch.as_tensor(D))
        tp, P_mm, pw_mm = tips.numpy() * 1000.0, P.numpy() * 1000.0, pw.numpy() * 1000.0
        valid = np.abs(tp).sum(-1) > 0
        dip = P_mm[:, :, 2]
        dist = np.where(valid, np.linalg.norm(tp - dip[:, :, None], axis=-1), -1.0)
        far = np.argmax(dist.mean(0), axis=1)
        end = np.stack([tp[:, f, far[f]] for f in range(5)], 1)
        nf = len(D)
        for f in range(1, 6):
            for e in by_hand[s][f]:
                t = int(round((e['on'] - t0) * fps))
                if t < 5 or t > nf - 5:
                    continue
                kx = kb.frame(e['key'], 0.0)[1][0] * 1000.0
                tip = end[:, f - 1]
                hgt = tip[:, 1]
                d = end[t, f - 1] - dip[t, f - 1]
                steep = float(np.degrees(np.arcsin(np.clip(-d[1] / max(1e-6, float(np.linalg.norm(d))), -1.0, 1.0))))
                v = np.diff(hgt)
                a = t
                while a > max(1, t - fps) and v[a - 1] < -0.3:
                    a -= 1
                lead = 0
                while lead < min(t, int(1.5 * fps)) and abs(tip[t - lead, 0] - kx) < 10.0:
                    lead += 1
                R.append({
                    'finger': f,
                    'steep': steep,
                    'descent_s': (t - a) / fps,
                    'lift_mm': float(hgt[a] - hgt[t]),
                    'peak_down': float(-v[a:t].min()) if t > a else 0.0,
                    'hover_s': lead / fps,
                    'wrist_h': float(pw_mm[t, 1] - hgt[t]),
                    'hold_s': e['off'] - e['on'],
                })
        wx = np.abs(np.diff(pw_mm[:, 0]))
        wrist_p99.append(np.percentile(wx, 99))
        wrist_max.append(wx.max())
        rel.append([np.percentile(np.linalg.norm(np.diff(end[:, f] - pw_mm, axis=0), axis=1), 99) for f in range(5)])

    def pct(k, sel=None):
        vals = [r[k] for r in R if sel is None or sel(r)]
        return [round(float(x), 2) for x in np.percentile(vals, (10, 50, 90))] if vals else [None, None, None]

    return {
        'strikes': len(R),
        'tip_steepness_deg_fingers2to5': pct('steep', lambda r: r['finger'] > 1),
        'tip_steepness_deg_thumb': pct('steep', lambda r: r['finger'] == 1),
        'descent_s': pct('descent_s'),
        'lift_before_strike_mm': pct('lift_mm'),
        'peak_descent_mm_per_frame': pct('peak_down'),
        'tip_over_key_before_strike_s': pct('hover_s'),
        'wrist_above_tip_mm_fingers2to5': pct('wrist_h', lambda r: r['finger'] > 1),
        'hold_s': pct('hold_s'),
        'wrist_step_p99_mm_per_frame': round(float(np.median(wrist_p99)), 2),
        'wrist_step_max_mm_per_frame': round(float(np.max(wrist_max)), 1),
        'tip_rel_wrist_step_p99_mm_per_frame_by_finger': np.round(np.median(rel, 0), 2).tolist(),
    }


def main() -> None:
    if len(sys.argv) < 2:
        print('Usage: python tasks/measure-style-ruler.py NAME [NAME ...]')
        sys.exit(2)
    ref = json.loads((SOLVER / 'ruler/style_targets.json').read_text(encoding='utf-8'))
    kb = Keyboard()
    cache = {}
    results = {nm: measure_take(nm, kb=kb, hands_cache=cache) for nm in sys.argv[1:]}
    keys = [
        'strikes',
        'tip_steepness_deg_fingers2to5',
        'tip_steepness_deg_thumb',
        'descent_s',
        'lift_before_strike_mm',
        'peak_descent_mm_per_frame',
        'tip_over_key_before_strike_s',
        'wrist_above_tip_mm_fingers2to5',
        'hold_s',
        'wrist_step_p99_mm_per_frame',
        'wrist_step_max_mm_per_frame',
        'tip_rel_wrist_step_p99_mm_per_frame_by_finger',
    ]
    names = list(results.keys())
    print(f'{"metric (p10/p50/p90)":46s} {"pianists":24s}' + ''.join(f'{n[-22:]:>24s}' for n in names))
    for k in keys:
        print(f'{k:46s} {str(ref.get(k)):24s}' + ''.join(f'{str(results[n].get(k)):>24s}' for n in names))


if __name__ == '__main__':
    main()
