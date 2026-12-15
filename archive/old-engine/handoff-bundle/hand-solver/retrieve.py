"""POC-2: play a new piece from real pianist motion by retrieval (tasks/ARCHITECTURE-REPORT-2026-11-16.md, method B+C).

  python retrieve.py <query export.json> <out export.json> [piece ids...]

Query: the notes (pitch, start, end, hand, finger) of an export. Library: FurElise pieces on disk (for_elise_export).
Per hand, notes struck together form a group. Every query group gets a library group of the same hand (Viterbi):
  match cost   = finger-set mismatch + hand-shape mismatch on the shared fingers + black/white mismatch
                 + difference in the time and distance from the previous / to the next group
  transition   = 0 when the chosen library groups are consecutive in the same piece (a passage is reused whole), else a
                 fixed penalty.
Motion: around each query strike the library hand plays at its natural speed, shifted along the keyboard so its keys land
on the query's; between two strikes the outgoing and the incoming library motion are cross-faded. The result is written
as an export; fit_points.py and the contact fix (diag/run_real.py) then put it on our rig and keys.

Uses FurElise motion: the output is non-commercial and must credit the dataset.
shortcut: no time-warp and one shift per group, so large tempo or chord-shape mismatches look stretched; upgrade when the
library is the full dataset and matches are close.
"""
import json
import sys

import numpy as np

import for_elise_export as fe

CHORD_S = 0.035          # notes this close together are one group
K = 30                   # candidates kept per query group
FADE_S = 0.25            # cross-fade to the next strike's motion over this long
W_FINGER, W_SHAPE_MM, W_COLOR, W_DT, W_DX_MM, W_JUMP = 10.0, 0.25, 1.5, 2.0, 0.05, 3.0


def groups(notes):
    """notes: [(time s, key, finger)] of one hand -> [dict(t, keys, fingers)] sorted by time."""
    out = []
    for t, k, f in sorted(notes):
        if out and t - out[-1]['t'] < CHORD_S:
            out[-1]['keys'].append(k); out[-1]['fingers'].append(f)
        else:
            out.append({'t': t, 'keys': [k], 'fingers': [f]})
    return out


def features(G, key_x, black):
    """Adds per group: x by finger, mean x, colour by finger, gaps to the neighbours (time s, distance m)."""
    for i, g in enumerate(G):
        g['fx'] = {f: key_x[k] for f, k in zip(g['fingers'], g['keys'])}
        g['fb'] = {f: bool(black[k]) for f, k in zip(g['fingers'], g['keys'])}
        g['x'] = float(np.mean(list(g['fx'].values())))
    for i, g in enumerate(G):
        p, n = (G[i - 1] if i else None), (G[i + 1] if i + 1 < len(G) else None)
        g['dt0'], g['dx0'] = (g['t'] - p['t'], g['x'] - p['x']) if p else (1.0, 0.0)
        g['dt1'], g['dx1'] = (n['t'] - g['t'], n['x'] - g['x']) if n else (1.0, 0.0)
    return G


def match_cost(q, l):
    common = set(q['fx']) & set(l['fx'])
    if not common:
        return None, 0.0
    union = set(q['fx']) | set(l['fx'])
    d = np.array([q['fx'][f] - l['fx'][f] for f in common])
    shift = float(d.mean())
    c = W_FINGER * (1 - len(common) / len(union)) + W_SHAPE_MM * float(np.abs(d - shift).mean()) * 1000
    c += W_COLOR * sum(q['fb'][f] != l['fb'][f] for f in common) / len(common)
    for a in ('0', '1'):
        c += W_DT * abs(np.log(max(q['dt' + a], 0.03) / max(l['dt' + a], 0.03)))
        c += W_DX_MM * abs(q['dx' + a] - l['dx' + a]) * 1000
    return c, shift


def choose(Q, L):
    """Viterbi over the query groups. L: library groups with 'piece' and 'idx'. Returns [(library group, shift)]."""
    cand = []
    for q in Q:
        cs = []
        for l in L:
            c, sh = match_cost(q, l)
            if c is not None:
                cs.append((c, sh, l))
        cs.sort(key=lambda a: a[0])
        if not cs:
            raise SystemExit(f'no library group shares a finger with the query group at {q["t"]:.2f} s')
        cand.append(cs[:K])
    best = [[c for c, _, _ in cand[0]]]; back = []
    for i in range(1, len(Q)):
        row, bk = [], []
        for c, _, l in cand[i]:
            tr = [best[-1][j] + (0.0 if (pl['piece'] == l['piece'] and pl['idx'] + 1 == l['idx']) else W_JUMP) for j, (_, _, pl) in enumerate(cand[i - 1])]
            j = int(np.argmin(tr)); row.append(tr[j] + c); bk.append(j)
        best.append(row); back.append(bk)
    j = int(np.argmin(best[-1])); path = [j]
    for bk in reversed(back):
        j = bk[j]; path.append(j)
    path.reverse()
    return [(cand[i][j][2], cand[i][j][1], cand[i][j][0]) for i, j in enumerate(path)]


def synth(Q, picks, lib_J, n_out):
    """Cross-faded library motion for one hand: (n_out, 21, 3) in the export frame."""
    T = np.array([q['t'] for q in Q])

    def source(i, t):
        l, shift, _ = picks[i]
        J = lib_J[l['piece']]
        f = (l['t'] + (t - T[i])) * fe.FPS                           # natural speed around the strike
        f0 = np.clip(np.floor(f).astype(int), 0, len(J) - 2); a = np.clip(f - f0, 0, 1)[:, None, None]
        P = (1 - a) * J[f0] + a * J[f0 + 1]
        P[..., 0] += shift
        return P
    t = np.arange(n_out) / fe.FPS
    seg = np.clip(np.searchsorted(T, t, side='right') - 1, 0, len(T) - 1)   # last strike at or before t
    out = np.zeros((n_out, 21, 3))
    for i in range(len(T)):
        m = seg == i
        if i == 0:
            m |= t < T[0]
        if not m.any():
            continue
        A = source(i, t[m])
        if i + 1 < len(T):
            # fade late: the current motion keeps its key held, the next one takes over in the last FADE_S (or 60 % of a
            # short gap). Fading over the whole gap let go of held notes at once (contact p50 34 mm on Titanic).
            gap = T[i + 1] - T[i]; D = min(FADE_S, 0.6 * gap)
            u = np.clip((t[m] - (T[i + 1] - D)) / max(D, 1e-6), 0, 1)
            w = (u * u * (3 - 2 * u))[:, None, None]
            A = (1 - w) * A + w * source(i + 1, t[m])
        out[m] = A
    return out


def main(query, out, ids):
    r = fe.reference()
    d = json.load(open(query))
    lib_J, L = {s: {} for s in 'LR'}, {s: [] for s in 'LR'}
    for pid in ids:
        J, notes, _ = fe.load_piece(pid)
        for s in 'LR':
            lib_J[s][pid] = J[s]
            G = features(groups([(n['t'] / fe.FPS, n['key'], n['finger']) for n in notes if n['hand'] == s and n['err'] < 0.003]), r['key_x'], r['black'])
            for i, g in enumerate(G):
                g['piece'], g['idx'] = pid, i
            L[s] += G
    n_out = int(round(d['frames'] / d['fps'] * fe.FPS))
    hands, report = {}, {}
    for s in 'LR':
        qn = [(n['start'] - d['t0'], n['pitch'] - 21, n['finger']) for n in d['notes'] if n['hand'] == s and n['finger'] and n['start'] - d['t0'] < d['frames'] / d['fps'] - 0.05]
        Q = features(groups(qn), r['key_x'], r['black'])
        picks = choose(Q, L[s])
        hands[s] = synth(Q, picks, lib_J[s], n_out)
        runs = 1 + sum(not (a[0]['piece'] == b[0]['piece'] and a[0]['idx'] + 1 == b[0]['idx']) for a, b in zip(picks, picks[1:]))
        exact = sum(set(q['fx']) == set(p[0]['fx']) for q, p in zip(Q, picks))
        report[s] = dict(queryGroups=len(Q), libraryGroups=len(L[s]), passages=runs, sameFingerSet=exact,
                         costP50=round(float(np.median([p[2] for p in picks])), 2), costP90=round(float(np.percentile([p[2] for p in picks], 90)), 2),
                         shiftAbsP50Mm=round(float(np.median([abs(p[1]) for p in picks])) * 1000))
    notes = [dict(n, start=n['start'] - d['t0'], end=n['end'] - d['t0'], press=n['press'] - d['t0'], release=n['release'] - d['t0'])
             for n in d['notes'] if n['hand'] in hands and n['finger']]
    fe.write_export(out, f"{d['song']} played from FurElise motion (retrieval, library {','.join(ids)})", hands, notes)
    print(json.dumps(report))
    return report


if __name__ == '__main__':
    # self-check: a query that is a transposed copy of a library passage is recognised as one whole passage
    A = features(groups([(0.5 * i, 40 + [0, 2, 4, 5, 7][i % 5], i % 5 + 1) for i in range(20)]), np.arange(88) * 0.0137, np.zeros(88, bool))
    for i, g in enumerate(A):
        g['piece'], g['idx'] = 'x', i
    Bq = features(groups([(0.5 * i, 47 + [0, 2, 4, 5, 7][(i + 5) % 5], (i + 5) % 5 + 1) for i in range(6)]), np.arange(88) * 0.0137, np.zeros(88, bool))
    pk = choose(Bq, A)
    assert all(b[0]['idx'] == a[0]['idx'] + 1 for a, b in zip(pk, pk[1:])), [p[0]['idx'] for p in pk]
    assert abs(pk[0][1] - 7 * 0.0137) < 1e-9, pk[0][1]
    if len(sys.argv) > 2:
        main(sys.argv[1], sys.argv[2], sys.argv[3:] or ['023', '057', '061', '085', '112'])
    else:
        print('self-check ok')
