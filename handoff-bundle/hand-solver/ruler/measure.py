"""Ruler: measure how real pianists move, from FurElise pieces fetched by fetch_for_elise.py.
Output: style_targets.json (numbers only; no data and nothing trained on the data leaves external/for_elise).
Dataset: FurElise, Wang et al., SIGGRAPH Asia 2024, CC BY-NC 4.0.   python -I measure.py [piece ids...]

Joints (checked from bone lengths): 0 wrist, 1-4 thumb, 5-8 index, 9-12 middle, 13-16 ring, 17-20 little (last = tip).
Axis 1 runs along the keyboard (correlation 0.94 with the key index); the up axis is detected per piece.
"""
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import safe_pickle  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, '..', '..', '..', 'external', 'for_elise', 'dataset')
TIP, DIP = [4, 8, 12, 16, 20], [3, 7, 11, 15, 19]
FPS = 59.94
MM_PER_KEY = 164.6 / 12


def piece(pid):
    m = safe_pickle.load(os.path.join(ROOT, pid, 'motion.pkl'))
    pk = safe_pickle.load(os.path.join(ROOT, pid, 'vis', 'pressed_keys.pkl')) > 0.5
    J = {h: m[h]['joints'].astype(float) * 1000 for h in ('left', 'right')}                      # mm
    nf = len(pk)
    on = np.argwhere(pk[1:] & ~pk[:-1])
    on[:, 0] += 1
    off_of = {}
    for t, k in on:
        e = t
        while e < nf and pk[e, k]:
            e += 1
        off_of[(t, k)] = e
    ok = {h: np.linalg.norm(np.diff(J[h][:, 0], axis=0), axis=1) < 60 for h in J}              # tracking glitches out
    tips_all = np.concatenate([J[h][:, TIP] for h in ('left', 'right')], 1)                    # (nf,10,3)
    wr_all = np.concatenate([J['left'][:, :1], J['right'][:, :1]], 1)                          # (nf,2,3)
    desc = tips_all[np.clip(on[:, 0] - 5, 0, nf - 1)] - tips_all[on[:, 0]]                     # 5 frames before minus now
    # up axis: of axes 0 and 2 (either sign), the one on which the striking fingertips vary least, wrist above the tip
    best, choice = None, None
    for ax in (0, 2):
        for sg in (1, -1):
            i = np.argmax(sg * desc[:, :, ax], 1)                                               # the tip that came down most
            h = tips_all[on[:, 0], i, ax]
            spread = np.median(np.abs(h - np.median(h)))
            wrist_above = np.median(sg * (wr_all[on[:, 0], i // 5, ax] - h))
            if wrist_above > 0 and (best is None or spread < best):
                best, choice = spread, (ax, sg, i)
    ax, sg, pick = choice
    up = np.zeros(3)
    up[ax] = sg
    # key position along the keyboard: the slope is physical (an octave is 164.6 mm), its sign comes from the wrists, and
    # the offset is the most common value of (tip y - slope * key) over all ten fingertips at every onset. A free line fit
    # through "the tip that came down most" failed on chordal pieces (slopes of 0.3-7.5 mm per key instead of 13.7).
    a = MM_PER_KEY * np.sign(np.corrcoef(np.concatenate([wr_all[on[:, 0], 0, 1], wr_all[on[:, 0], 1, 1]]), np.tile(on[:, 1], 2))[0, 1])
    res = (tips_all[on[:, 0], :, 1] - a * on[:, 1:2]).ravel()
    hist, edges = np.histogram(res, bins=np.arange(res.min(), res.max() + 4, 4))
    b0 = edges[np.argmax(np.convolve(hist, np.ones(3), 'same'))] + 2
    b = float(np.median(res[np.abs(res - b0) < 8]))
    rows = []
    for t, k in on:
        ky = a * k + b
        err = np.abs(tips_all[t, :, 1] - ky)
        low = tips_all[t] @ up
        i = int(np.argmin(err + 3 * (low - low.min())))                                          # near the key and low
        if err[i] > 9 or t < 90 or t > nf - 5:
            continue
        h, f = ('left', 'right')[i // 5], i % 5
        Jh = J[h]
        if not ok[h][max(0, t - 90):t].all():
            continue
        tip = Jh[:, TIP[f]]
        hgt = tip @ up
        d = Jh[t, TIP[f]] - Jh[t, DIP[f]]
        steep = np.degrees(np.arcsin(np.clip(-(d @ up) / np.linalg.norm(d), -1, 1)))
        v = np.diff(hgt)
        s = t - 1
        while s > t - 60 and v[s - 1] < -0.3:                                                     # start of the final descent
            s -= 1
        lead = 0
        while lead < 90 and abs(tip[t - lead, 1] - ky) < 10:                                      # tip already over its key
            lead += 1
        rows.append(dict(hand=h, finger=f + 1, key=int(k), steep=float(steep), descent_s=(t - s) / FPS, lift_mm=float(hgt[s] - hgt[t]),
                         peak_down=float(-v[s:t].min()) if t > s else 0.0, hover_s=lead / FPS,
                         wrist_h=float((Jh[t, 0] - Jh[t, TIP[f]]) @ up), hold_s=(off_of[(t, k)] - t) / FPS))
    glob = {}
    for h in ('left', 'right'):
        Jh, good = J[h], ok[h]
        wy = np.abs(np.diff(Jh[:, 0, 1]))[good]
        rel = Jh[:, TIP] - Jh[:, :1]                                                             # tips relative to the wrist
        rs = np.linalg.norm(np.diff(rel, axis=0), axis=-1)[good]
        glob[h] = dict(wrist_step_p99=float(np.percentile(wy, 99)), wrist_step_max=float(wy.max()),
                       tip_rel_step_p99=[float(np.percentile(rs[:, f], 99)) for f in range(5)])
    return rows, glob, dict(up_axis=ax, up_sign=sg, offset_mm=round(b, 1), onsets=int(len(on)), used=len(rows))


if __name__ == '__main__':
    ids = sys.argv[1:] or sorted(os.listdir(ROOT))
    R, G = [], {}
    for pid in ids:
        rows, glob, info = piece(pid)
        print(pid, info, flush=True)
        R += rows
        G[pid] = glob

    def P(k, sel=None):
        v = [r[k] for r in R if sel is None or sel(r)]
        return [round(float(x), 2) for x in np.percentile(v, (10, 50, 90))]

    def not_thumb(r):
        return r['finger'] > 1

    def thumb(r):
        return r['finger'] == 1

    hands = [g[h] for g in G.values() for h in g]
    out = {'source': 'FurElise (Wang et al. 2024), CC BY-NC 4.0; pieces ' + ','.join(ids) + '; statistics only',
           'strikes': len(R), 'percentiles': [10, 50, 90],
           'tip_steepness_deg_fingers2to5': P('steep', not_thumb), 'tip_steepness_deg_thumb': P('steep', thumb),
           'descent_s': P('descent_s'), 'lift_before_strike_mm': P('lift_mm'), 'peak_descent_mm_per_frame': P('peak_down'),
           'tip_over_key_before_strike_s': P('hover_s'), 'wrist_above_tip_mm_fingers2to5': P('wrist_h', not_thumb), 'hold_s': P('hold_s'),
           'wrist_step_p99_mm_per_frame': round(float(np.median([g['wrist_step_p99'] for g in hands])), 2),
           'wrist_step_max_mm_per_frame': round(float(np.max([g['wrist_step_max'] for g in hands])), 1),
           'tip_rel_wrist_step_p99_mm_per_frame_by_finger': np.round(np.median([g['tip_rel_step_p99'] for g in hands], 0), 2).tolist(),
           'per_piece_wrist_step_p99': {p: [round(g['left']['wrist_step_p99'], 1), round(g['right']['wrist_step_p99'], 1)] for p, g in G.items()}}
    json.dump(out, open(os.path.join(HERE, 'style_targets.json'), 'w'), indent=1)
    print(json.dumps(out, indent=1))
