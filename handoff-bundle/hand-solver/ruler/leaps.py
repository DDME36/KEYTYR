"""How a hand travels between positions: pianists (FurElise, numbers only) next to our motion files.

  python -I ruler/leaps.py [motion names in runs-generator/out-hthesia ...]

A "move" is a stretch where the wrist travels along the keyboard faster than 80 mm/s, extended until it slows below
30 mm/s, covering at least 40 mm. Per move: distance, time, peak speed, how high the wrist rises above the straight line
between its end heights (arc), where the speed peaks (0.5 = bell), how many speed bumps it has, and how much it overshoots
its end point. Finger twitch: RMS of each fingertip's motion relative to the wrist after removing everything slower than
about 4 Hz (mm), while the wrist is not on a move.
FurElise (Wang et al., SIGGRAPH Asia 2024, CC BY-NC 4.0) is read in place; only these summary numbers leave it.
"""
import json
import os
import sys

import numpy as np
from scipy.ndimage import gaussian_filter1d

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, 'ruler'))

V_ON, V_OFF, MIN_D = 80.0, 30.0, 40.0   # mm/s, mm/s, mm


def moves(P, fps, along, up):
    """P (nf,3) wrist in mm -> list of per-move dicts."""
    x = P[:, along]
    h = P @ up
    v = np.abs(gaussian_filter1d(np.gradient(x) * fps, 2))
    out, i, n = [], 0, len(x)
    while i < n:
        if v[i] <= V_ON:
            i += 1
            continue
        a, b = i, i
        while a > 0 and v[a - 1] > V_OFF:
            a -= 1
        while b < n - 1 and v[b + 1] > V_OFF:
            b += 1
        i = b + 1
        D = abs(x[b] - x[a])
        if D < MIN_D or b - a < 4:
            continue
        seg = v[a:b + 1]
        line = h[a] + (h[b] - h[a]) * np.linspace(0, 1, b - a + 1)
        peaks = [k for k in range(1, len(seg) - 1) if seg[k] >= seg[k - 1] and seg[k] > seg[k + 1] and seg[k] > .35 * seg.max()]
        sgn = np.sign(x[b] - x[a])
        after = x[b:min(n, b + int(.3 * fps))]
        out.append(dict(D=D, T=(b - a) / fps, vpeak=seg.max(), arc=float((h[a:b + 1] - line).max()),
                        peak_at=float(np.argmax(seg) / max(1, len(seg) - 1)), bumps=max(1, len(peaks)),
                        overshoot=float(max(0.0, (sgn * (after - x[b])).max())) if len(after) else 0.0))
    return out


def twitch(tips_rel, fps, still):
    """tips_rel (nf,5,3) mm relative to the wrist; still (nf,) bool -> RMS mm of the >~4 Hz part."""
    hf = tips_rel - gaussian_filter1d(tips_rel, fps / (2 * np.pi * 4), axis=0)
    return float(np.sqrt((np.linalg.norm(hf, axis=-1)[still] ** 2).mean()))


def summary(M, tw):
    if not M:
        return {'moves': 0}
    q = lambda k: [round(float(v), 2) for v in np.percentile([m[k] for m in M], (10, 50, 90))]
    ratio = [m['arc'] / m['D'] for m in M]
    return {'moves': len(M), 'distance_mm': q('D'), 'time_s': q('T'), 'peak_speed_mm_s': q('vpeak'), 'arc_mm': q('arc'),
            'arc_per_100mm': [round(float(v) * 100, 2) for v in np.percentile(ratio, (10, 50, 90))], 'peak_at': q('peak_at'),
            'bumps_median': float(np.median([m['bumps'] for m in M])), 'overshoot_mm': q('overshoot'), 'finger_twitch_mm': round(tw, 3)}


def pianists():
    import measure
    import safe_pickle
    M, tws = [], []
    for pid in ('023', '057', '061', '085', '112'):
        try:
            _, _, info = measure.piece(pid)
        except Exception as e:                                        # a piece that fails to load is skipped, and said so
            print('skip', pid, e)
            continue
        up = np.zeros(3); up[info['up_axis']] = info['up_sign']
        m = safe_pickle.load(os.path.join(measure.ROOT, pid, 'motion.pkl'))
        for hand in ('left', 'right'):
            J = m[hand]['joints'].astype(float) * 1000
            ok = np.linalg.norm(np.diff(J[:, 0], axis=0), axis=1) < 60
            if ok.mean() < .95:
                continue
            mv = moves(J[:, 0], measure.FPS, 1, up)
            M += mv
            busy = np.zeros(len(J), bool)
            v = np.abs(gaussian_filter1d(np.gradient(J[:, 0, 1]) * measure.FPS, 2))
            busy |= v > V_OFF
            tws.append(twitch(J[:, measure.TIP] - J[:, :1], measure.FPS, ~busy))
    return summary(M, float(np.median(tws)) if tws else 0.0)


def ours(name):
    import torch
    import gpu_refine as g
    import solver
    from calibrate import load_overlay
    from keyboard import Keyboard
    from rig import load_hands
    m = json.load(open(os.path.join(HERE, 'runs-generator', 'out-hthesia', f'{name}.motion.json')))
    fps = 1 / m['step']
    kb = Keyboard()
    hands, *_ = load_hands(kb.layout)
    overlay = load_overlay(hands)
    sch = solver.Schedule([], {}, kb)
    M, tws = [], []
    for s in 'LR':
        D = np.array(m['hands'][s]['dofs'])
        hs = solver.HandSolver(hands[s], kb, sch, overlay)
        th = g.TorchHand(hs, torch.device('cpu'))
        with torch.no_grad():
            _, _, _, pw, _, _ = th.fk(torch.as_tensor(D, dtype=torch.float32))
            _, tips, _ = th.geometry(torch.as_tensor(D, dtype=torch.float32))
        pw = pw.numpy() * 1000
        valid = np.abs(tips.numpy()).sum(-1) > 0
        tp = np.where(valid[..., None], tips.numpy() * 1000, np.nan)
        pad = np.nanmean(tp, axis=2)                                                   # (nf,5,3)
        M += moves(pw, fps, 0, np.array([0.0, 1.0, 0.0]))
        v = np.abs(gaussian_filter1d(np.gradient(pw[:, 0]) * fps, 2))
        tws.append(twitch(pad - pw[:, None], fps, v <= V_OFF))
    return summary(M, float(np.median(tws)))


if __name__ == '__main__':
    rows = {'pianists (FurElise)': pianists()}
    for nm in sys.argv[1:]:
        rows[nm] = ours(nm)
    keys = [k for k in next(iter(rows.values())).keys()]
    print(f'{"measure (10/50/90)":22s} ' + ' | '.join(f'{n[-30:]:>30s}' for n in rows))
    for k in keys:
        print(f'{k:22s} ' + ' | '.join(f'{str(r.get(k)):>30s}' for r in rows.values()))
