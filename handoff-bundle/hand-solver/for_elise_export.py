"""FurElise (real pianist motion capture) -> the export format retarget_hthesia.py reads.

  python for_elise_export.py <piece id> <start s> <end s> <out.json>

FurElise: Wang et al., SIGGRAPH Asia 2024, CC BY-NC 4.0. Motion made from it is NON-COMMERCIAL and must credit the dataset.

Keyboard placement is exact: the dataset's own 88 key meshes (visualizer/assets/piano_meshes, fetched to
external/for_elise/piano_meshes) are in the motion frame after the visualizer's 90 degree turn about x:
data (X, Y, Z) = mesh (x, -z, y). Y runs along the keyboard (key 0 = A0 at Y~0), Z is up (white tops at -0.0008, black
tops at 0.0092), X runs from the fallboard (-0.0075) to the player (white fronts 0.1475, black fronts 0.0965).
An earlier version guessed the placement from fingertip statistics (uniform 13.7 mm per key): 56 of 217 presses got no
finger, wrong fingers were dragged to keys and the result looked worse than the unconstrained fit.

Point layout expected by the retarget (27 per hand): thumb 0-3 (tip 3); fingers f=1..4 at b=4+5(f-1): b palm base, b+1
knuckle, b+2 PIP, b+3 DIP, b+4 tip; 24, 25 wrist sides; 26 forearm. FurElise joints: 0 wrist, 1-4 thumb, 5-8 index, ...
"""
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, 'ruler'))
import safe_pickle  # noqa: E402

FE = os.path.join(HERE, '..', '..', 'external', 'for_elise')
ROOT = os.path.join(FE, 'dataset')
REF = os.path.join(HERE, '..', '..', 'external', 'runs', 'titanic-60s-v7size.json')
FPS = 60000 / 1001
TIPS = [4, 8, 12, 16, 20]
SOURCE = 'FurElise (Wang et al. 2024), CC BY-NC 4.0: non-commercial, credit required'


def key_boxes():
    """Per key in the data frame: (X lo, X hi, Y lo, Y hi, top Z)."""
    out = []
    for k in range(88):
        v = np.array([[float(x) for x in ln.split()[1:4]] for ln in open(os.path.join(FE, 'piano_meshes', f'{k}.obj')) if ln.startswith('v ')])
        d = np.stack([v[:, 0], -v[:, 2], v[:, 1]], 1)
        out.append((d[:, 0].min(), d[:, 0].max(), d[:, 1].min(), d[:, 1].max(), d[:, 2].max()))
    return np.array(out)


def despike(J):
    """Replace frames where the wrist jumps more than 60 mm (tracking glitches) by linear interpolation."""
    bad = np.zeros(len(J), bool)
    bad[1:] = np.linalg.norm(np.diff(J[:, 0], axis=0), axis=1) > 0.06
    bad = np.convolve(bad, np.ones(5), 'same') > 0
    if bad.any() and not bad.all():
        idx = np.arange(len(J)); good = ~bad
        J = J.copy()
        for j in range(J.shape[1]):
            for a in range(3):
                J[bad, j, a] = np.interp(idx[bad], idx[good], J[good, j, a])
    return J, int(bad.sum())


_REF = {}


def reference():
    """Our keyboard description in the export frame (from our own Titanic export) and the data -> export conversion."""
    if not _REF:
        from keyboard import Keyboard
        kb = Keyboard()
        ref = json.load(open(REF))
        KB = key_boxes()
        keys = {k['pitch']: k for k in ref['keyboard']['keys']}
        white = [p for p in keys if not keys[p]['black']]
        cx = np.polyfit([0.5 * (KB[p - 21, 2] + KB[p - 21, 3]) for p in white], [0.5 * (keys[p]['x0'] + keys[p]['x1']) for p in white], 1)
        # depth and height: our white keys have their front edge at world z = 0 and their top at world y = 0 (keyboard.py:
        # frame origin + primitive boxes; the region_* arrays are key-LOCAL, an earlier version here mistook them for world
        # values and put the hands 104 mm too near the player). Their white fronts are at X = max, tops at Z = max.
        wht = [k for k in range(88) if (k + 9) % 12 not in (1, 3, 6, 8, 10)]
        x_front, z_top = float(np.median(KB[wht, 1])), float(np.median(KB[wht, 4]))
        o39 = kb.frame(39, 0.0)[1]
        assert abs(o39[2] + kb.prim_c[39][0][2] + kb.prim_h[39][0][2]) < 1e-6 and abs(o39[1] + kb.region_lo[39, 1]) < 1e-6, 'keyboard origin changed'

        def conv(P):
            ours_z = P[..., 0] - x_front                                         # toward the player = +z in our scene
            return np.stack([cx[0] * P[..., 1] + cx[1], -ours_z, P[..., 2] - z_top], -1)
        _REF.update(KB=KB, conv=conv, keyboard=ref['keyboard'],
                    key_x=np.array([0.5 * (keys[k + 21]['x0'] + keys[k + 21]['x1']) for k in range(88)]),
                    black=np.array([keys[k + 21]['black'] for k in range(88)]))
    return _REF


def load_piece(pid):
    """-> J {'L','R'}: (nf,21,3) joints in the export frame (x along the keys, y away from the player, z up),
    notes: [dict(t, e, key, hand, finger, err)] one per key press (t, e frames), stats dict."""
    r = reference()
    KB = r['KB']
    m = safe_pickle.load(os.path.join(ROOT, pid, 'motion.pkl'))
    pk = safe_pickle.load(os.path.join(ROOT, pid, 'vis', 'pressed_keys.pkl')) > 0.5
    raw, fixed = {}, {}
    for h, s in (('left', 'L'), ('right', 'R')):
        raw[s], fixed[s] = despike(m[h]['joints'].astype(float))
    nf = min(len(pk), len(raw['L']), len(raw['R']))
    on = np.argwhere(pk[1:nf] & ~pk[:nf - 1]); on[:, 0] += 1
    tips_all = np.concatenate([raw['L'][:, TIPS], raw['R'][:, TIPS]], 1)        # (nf,10,3) m
    notes = []                                                                   # each press: the fingertip over the key's rectangle (and low)
    for t, k in on:
        e = t
        while e < nf and pk[e, k]:
            e += 1
        xl, xh, yl, yh, top = KB[k]
        p = tips_all[t]
        dy = np.maximum(0, np.maximum(yl - p[:, 1], p[:, 1] - yh)); dx = np.maximum(0, np.maximum(xl - p[:, 0], p[:, 0] - xh))
        i = int(np.argmin(dy + dx + 0.5 * np.maximum(0, p[:, 2] - top - 0.01)))
        notes.append(dict(t=int(t), e=int(e), key=int(k), hand='LR'[i // 5], finger=i % 5 + 1, err=float(dy[i] + dx[i]), h=float(p[i, 2] - top)))
    return {s: r['conv'](raw[s][:nf]) for s in 'LR'}, notes, dict(nf=nf, fixed=fixed)


def to27(Q):
    """(n,21,3) joints in the export frame -> (n,27,3) retarget points."""
    n = len(Q)
    P = np.zeros((n, 27, 3))
    P[:, 0:4] = Q[:, 1:5]
    for f in range(1, 5):
        bb = 4 + 5 * (f - 1)
        P[:, bb] = 0.7 * Q[:, 0] + 0.3 * Q[:, 5 + 4 * (f - 1)]                   # palm base: on the wrist-knuckle line
        P[:, bb + 1:bb + 5] = Q[:, 5 + 4 * (f - 1):9 + 4 * (f - 1)]
    lat = Q[:, 17] - Q[:, 5]; lat /= np.linalg.norm(lat, axis=1, keepdims=True)   # index knuckle -> little knuckle
    P[:, 24] = Q[:, 0] - 0.025 * lat; P[:, 25] = Q[:, 0] + 0.025 * lat
    back = Q[:, 0] - Q[:, 9]; back[:, 2] *= 0.3; back /= np.linalg.norm(back, axis=1, keepdims=True)
    P[:, 26] = Q[:, 0] + 0.25 * back                                             # no forearm in the data: straight behind the hand
    return P


def write_export(out, song, hands, notes):
    """hands: {'L','R'} (n,21,3) export-frame joints; notes: export note dicts."""
    n = len(next(iter(hands.values())))
    d = {'song': song, 'source': SOURCE, 'fps': FPS, 't0': 0.0, 'frames': n, 'pianist': 'FurElise', 'keyboard': reference()['keyboard'],
         'hands': {s: {'mirror': False, 'frames': np.round(to27(Q).reshape(n, 81), 5).tolist(), 'arch': None} for s, Q in hands.items()},
         'notes': notes, 'pedals': [], 'bars': []}
    json.dump(d, open(out, 'w'))


def main(pid, t0, t1, out):
    J, notes, st = load_piece(pid)
    i0, i1 = int(round(t0 * FPS)), min(st['nf'], int(round(t1 * FPS)) + 1)
    out_notes = []
    for nt in notes:
        if nt['t'] < i0 or nt['t'] >= i1 - 3:
            continue
        s0, e0 = (nt['t'] - i0) / FPS, (min(nt['e'], i1 - 1) - i0) / FPS
        out_notes.append({'pitch': nt['key'] + 21, 'hand': nt['hand'], 'velocity': 80, 'start': s0, 'end': e0, 'press': s0, 'release': e0, 'finger': nt['finger']})
    write_export(out, f'FurElise piece {pid} ({t0}-{t1} s)', {s: J[s][i0:i1] for s in 'LR'}, out_notes)
    err = np.array([nt['err'] for nt in notes]) * 1000; hh = np.array([nt['h'] for nt in notes]) * 1000
    print(f'{pid}: frames {i1 - i0}, notes {len(out_notes)}, glitch frames fixed {st["fixed"]}')
    print(f'  presses with a fingertip over the key: {int((err == 0).sum())} of {len(notes)}; within 3 mm: {int((err < 3).sum())}; '
          f'tip height above the key top at the press, 10/50/90 %: {np.percentile(hh, [10, 50, 90]).round(1)} mm')


if __name__ == '__main__':
    main(sys.argv[1], float(sys.argv[2]), float(sys.argv[3]), sys.argv[4])
