"""The same ruler as measure.py, applied to one of our motion files, printed next to style_targets.json.
Run from hand-solver/:  python ruler/measure_ours.py <motion name in runs-generator/out-hthesia> [start end]   (clip runs: give their times)

Same definitions: fingertip END minus the last finger joint for steepness (the tip end is the tip-cloud point farthest
from that joint), tip within 10 mm of its key along the keyboard for "over the key", descent while the tip drops faster
than 0.3 mm/frame.
"""
import json
import sys

import numpy as np
import torch

sys.path.insert(0, '.')
import gpu_refine as g  # noqa: E402
import retarget_hthesia as rt  # noqa: E402
import solver  # noqa: E402

FPS = 60.0
name = sys.argv[1]
rt.PLAN_PATH = False
clip = (float(sys.argv[2]), float(sys.argv[3])) if len(sys.argv) > 3 else None
_, _, ctx = rt.retarget_file('../../external/runs/titanic-60s-v7size.json', None, do_eval=False, quiet=True, start=clip[0] if clip else None,
                             end=clip[1] if clip else None, init_cache=None if clip else 'runs-generator/refine/init-full-v3.npz')
t0 = ctx['times'][0]
sch, kb = ctx['schedule'], ctx['kb']
m = json.load(open(f'runs-generator/out-hthesia/{name}.motion.json'))
R, wrist_p99, wrist_max, rel = [], [], [], []
for s in 'LR':
    hs = solver.HandSolver(ctx['hands'][s], kb, sch, ctx['overlay'])
    th = g.TorchHand(hs, torch.device('cpu'))
    D = np.array(m['hands'][s]['dofs'])
    with torch.no_grad():
        _, _, _, pw, _, P = th.fk(torch.as_tensor(D, dtype=torch.float32))
        _, tips, _ = th.geometry(torch.as_tensor(D, dtype=torch.float32))
    tp, P, pw = tips.numpy() * 1000, P.numpy() * 1000, pw.numpy() * 1000
    valid = np.abs(tp).sum(-1) > 0                                           # (nf,5,V)
    dip = P[:, :, 2]                                                          # last joint of each finger
    dist = np.where(valid, np.linalg.norm(tp - dip[:, :, None], axis=-1), -1)
    far = np.argmax(dist.mean(0), axis=1)                                     # per finger: the cloud point farthest from the joint
    end = np.stack([tp[:, f, far[f]] for f in range(5)], 1)                  # (nf,5,3) fingertip end
    nf = len(D)
    for f in range(1, 6):
        for e in sch.finger[s][f]:
            t = int(round((e['on'] - t0) * FPS))
            if t < 90 or t > nf - 5:
                continue
            kx = kb.frame(e['key'], 0.0)[1][0] * 1000
            tip = end[:, f - 1]
            hgt = tip[:, 1]
            d = end[t, f - 1] - dip[t, f - 1]
            steep = np.degrees(np.arcsin(np.clip(-d[1] / np.linalg.norm(d), -1, 1)))
            v = np.diff(hgt)
            a = t - 1
            while a > t - 60 and v[a - 1] < -0.3:
                a -= 1
            lead = 0
            while lead < 90 and abs(tip[t - lead, 0] - kx) < 10:
                lead += 1
            R.append(dict(finger=f, steep=float(steep), descent_s=(t - a) / FPS, lift_mm=float(hgt[a] - hgt[t]),
                          peak_down=float(-v[a:t].min()) if t > a else 0.0, hover_s=lead / FPS, wrist_h=float(pw[t, 1] - hgt[t]),
                          hold_s=e['off'] - e['on']))
    wx = np.abs(np.diff(pw[:, 0]))
    wrist_p99.append(np.percentile(wx, 99)); wrist_max.append(wx.max())
    rel.append([np.percentile(np.linalg.norm(np.diff(end[:, f] - pw, axis=0), axis=1), 99) for f in range(5)])


def P_(k, sel=None):
    v = [r[k] for r in R if sel is None or sel(r)]
    return [round(float(x), 2) for x in np.percentile(v, (10, 50, 90))]


ours = {'strikes': len(R),
        'tip_steepness_deg_fingers2to5': P_('steep', lambda r: r['finger'] > 1), 'tip_steepness_deg_thumb': P_('steep', lambda r: r['finger'] == 1),
        'descent_s': P_('descent_s'), 'lift_before_strike_mm': P_('lift_mm'), 'peak_descent_mm_per_frame': P_('peak_down'),
        'tip_over_key_before_strike_s': P_('hover_s'), 'wrist_above_tip_mm_fingers2to5': P_('wrist_h', lambda r: r['finger'] > 1), 'hold_s': P_('hold_s'),
        'wrist_step_p99_mm_per_frame': round(float(np.median(wrist_p99)), 2), 'wrist_step_max_mm_per_frame': round(float(np.max(wrist_max)), 1),
        'tip_rel_wrist_step_p99_mm_per_frame_by_finger': np.round(np.median(rel, 0), 2).tolist()}
ref = json.load(open('ruler/style_targets.json'))
print(f'{"measure (10/50/90 percentile)":46s} {"pianists":28s} {name}')
for k, v in ours.items():
    print(f'{k:46s} {str(ref.get(k)):28s} {v}')
