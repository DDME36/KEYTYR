"""Rest pose: what a hand does while it has nothing to play.

Before its first note, after its last note and in long gaps (>= MIN_GAP_S) the hand eases back from the keys, lifts a
little, lets its fingers curl loosely (index least, little finger most) and breathes; about a second before its next
approach it comes back. Before this pass those hands hovered frozen over the first keys (wrist moved 2-7 mm in 3.5 s
before Spirited Away's first note) and stayed frozen on the keys for the 2 s after the last note.

A post pass on the final dofs (wrist xyz, angles, finger joints): it only changes frames of a hand outside that hand's
own notes (approach .. release, plus MARGIN_S), so note timing and key contact stay exactly as the solver left them.

Default since 2026-11-26 (off: KEYTYR_EXP=norestpose). own_gen adds a lead-in before a song whose first note is at 0 s.
"""
import os

import numpy as np

# Default since 2026-11-26 (user OK; off: KEYTYR_EXP=norestpose). Spirited 30 s with vs without on the same frames: every
# note metric identical, frames within 0.25 s of a note bit-identical (tasks/MASTER-PLAN-LOG.md 2026-11-26 01:30).
RESTPOSE = 'norestpose' not in {x.strip() for x in os.environ.get('KEYTYR_EXP', '').split(',')}
LEAD_IN_S = 2.5          # own_gen: at least this much time before the first note (frames start at a negative time)
TIP_CLEAR_M = 0.004      # resting fingertips stay this far above the white key tops (1.8 s lead-in, no guard: the
                         # loosely curled middle/ring tips hung 1-3.5 mm below the key tops at the key front)
MIN_GAP_S = 4.0          # a gap inside the song must be this long to rest in
MARGIN_S = 0.25          # untouched time after a release and before an approach
SETTLE_S = 0.9           # easing into the rest pose after a release
RETURN_S = 1.1           # easing back before the next approach
BACK_M, UP_M, ARC_M = 0.055, 0.010, 0.010   # wrist back toward the player, up, and an extra arc while moving
BREATH_S, BREATH_M, BREATH_DEG = 4.2, 0.0012, 1.2
# loose resting curl per finger (MCP, PIP, DIP deg): the natural cascade of a relaxed hand. 24-36 / 36-46 / 14-18
# read as a claw from above (Spirited Away test, 2026-11-26), so a softer curl.
REST_FLEX_DEG = {2: (16.0, 26.0, 10.0), 3: (19.0, 29.0, 11.0), 4: (22.0, 31.0, 12.0), 5: (26.0, 34.0, 13.0)}
FOLD = 0.5               # share of the sideways finger spread (abduction) given up at rest
SPAN_MARGIN_M = 0.03     # in a gap, the wrist stays within its two end positions plus this much sideways. My Heart
                         # 283-290 s: the left wrist ran 28 cm past its next notes, off the low end of the keys (x
                         # -0.63 m), and came back (2026-11-26); every other library gap stayed within 3 cm.
SPAN_EASE_S = 0.3        # the correction fades in / out over this after MARGIN_S
DEG = np.pi / 180
WRIST = slice(0, 3)      # dof layout as own_gen / solver.HandSolver: 0-2 wrist xyz (m, +z toward the player),
ABD = 8                  # 8-12 abduction of fingers 1-5,
FLEX = 13                # 13 + 3 * (finger - 1) .. +2: MCP, PIP, DIP flexion


def smooth(x):
    t = np.clip(x, 0.0, 1.0)
    return t * t * (3 - 2 * t)


def busy_intervals(motion, side):
    """[approach start, release end] of this hand's notes, merged."""
    spans = sorted((c['phases']['approach'][0], c['phases']['release'][1])
                   for c in motion.get('contacts', ()) if c.get('hand') == side)
    merged = []
    for a, b in spans:
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    return merged


def rest_weight(times, busy):
    """0..1 per frame: how far the hand is into its rest pose; 0 within MARGIN_S of any of its notes."""
    t_start, t_end = times[0], times[-1]
    w = np.zeros(len(times))
    edges = [t_start] + [x for span in busy for x in span] + [t_end]
    for k in range(0, len(edges), 2):
        a, b = edges[k], edges[k + 1]
        first, last = k == 0, k == len(edges) - 2
        if not busy:
            first = last = True
        rise = np.ones(len(times)) if first else smooth((times - (a + MARGIN_S)) / SETTLE_S)
        fall = np.ones(len(times)) if last else smooth(((b - MARGIN_S) - times) / RETURN_S)
        room = (b - a) - (0 if first else MARGIN_S + SETTLE_S) - (0 if last else MARGIN_S + RETURN_S)
        if room < 0 or (not first and not last and b - a < MIN_GAP_S):
            continue                                   # too short: the hand stays ready
        inside = (times >= a) & (times <= b)
        w[inside] = np.maximum(w[inside], (rise * fall)[inside])
    return w


def keep_in_span(x, times, busy, step):
    """In each gap between two of a hand's notes, pull the wrist's sideways detours back to within SPAN_MARGIN_M of
    the span between its positions at the gap's two ends. Changes x[:, 0] in place; returns the largest pull (m).
    Frames within MARGIN_S of a note are never changed."""
    worst = 0.0
    for (_, g0), (g1, _) in zip(busy, busy[1:]):
        i0, i1 = (int(np.clip(round((g - times[0]) / step), 0, len(times) - 1)) for g in (g0, g1))
        if i1 - i0 < 3:
            continue
        lo, hi = sorted((x[i0, 0], x[i1, 0]))
        seg = slice(i0, i1 + 1)
        pull = np.clip(x[seg, 0], lo - SPAN_MARGIN_M, hi + SPAN_MARGIN_M) - x[seg, 0]
        if not np.any(pull):
            continue
        t = times[seg]
        fade = smooth((t - (g0 + MARGIN_S)) / SPAN_EASE_S) * smooth(((g1 - MARGIN_S) - t) / SPAN_EASE_S)
        # each direction as a lift: held, smoothed, never less than needed (smooth_lift), then faded at the gap ends
        soft = smooth_lift(np.maximum(pull, 0), step) - smooth_lift(np.maximum(-pull, 0), step)
        x[seg, 0] += soft * fade
        worst = max(worst, float(np.abs(pull).max()))
    return worst


def rest_pose(x, w, t, side):
    """Frames x (n, 29) blended toward the rest pose by weight w (n,) at times t (n,)."""
    y = x.copy()
    breath = np.sin(2 * np.pi * t / BREATH_S)
    y[:, 1] += w * (UP_M + BREATH_M * breath) + ARC_M * 4 * w * (1 - w)
    y[:, 2] += w * BACK_M
    for f, rest in REST_FLEX_DEG.items():
        j = FLEX + 3 * (f - 1)
        target = np.array(rest) * DEG
        y[:, j:j + 3] += w[:, None] * (target[None] - y[:, j:j + 3])
        y[:, j] += w * BREATH_DEG * DEG * breath
        y[:, ABD + f - 1] *= 1 - FOLD * w
    return y


def apply_rest_pose(motion, poses, solvers=None):
    """Blend each hand toward its rest pose where it has nothing to play. -> report dict."""
    t0, step = motion['t0'], motion['step']
    report = {}
    for side, x in poses.items():
        times = t0 + step * np.arange(len(x))
        busy = busy_intervals(motion, side)
        pulled = keep_in_span(x, times, busy, step)
        if solvers is not None:
            x[:, 0] = np.clip(x[:, 0], solvers[side].lo[0] + 1e-9, solvers[side].hi[0] - 1e-9)
        w = rest_weight(times, busy)
        changed = w > 1e-4
        if not changed.any():
            report[side] = dict(frames=0, spanPullMaxCm=round(pulled * 100, 1))
            continue
        new = rest_pose(x[changed], w[changed], times[changed], side)
        lift = 0.0
        if solvers is not None:
            hs = solvers[side]
            new = np.clip(new, hs.lo + 1e-9, hs.hi - 1e-9)
            low = np.array([min(float(np.min(tip[..., 1])) for tip in hs.geometry(f)[1]) for f in new])
            need = np.zeros(len(x))
            need[changed] = np.clip(TIP_CLEAR_M - low, 0, None)
            lift = smooth_lift(need, step) * np.minimum(1.0, 3 * w)    # never a jump, nothing where the rest is off
            new[:, 1] = np.minimum(new[:, 1] + lift[changed], hs.hi[1] - 1e-9)
        x[changed] = new
        report[side] = dict(frames=int(changed.sum()), tipLiftMaxMm=round(float(np.max(lift)) * 1000, 1),
                            spanPullMaxCm=round(pulled * 100, 1))
    return report


def smooth_lift(need, step, hold_s=0.25, sigma_s=0.12):
    """A lift that covers `need` everywhere: running max over +-hold_s, then a Gaussian smaller than the hold."""
    r = max(1, int(round(hold_s / step)))
    pad = np.pad(need, r, mode='edge')
    held = np.max(np.lib.stride_tricks.sliding_window_view(pad, 2 * r + 1), axis=1)
    s = sigma_s / step
    k = np.exp(-0.5 * (np.arange(-int(3 * s), int(3 * s) + 1) / s) ** 2)
    k /= k.sum()
    out = np.convolve(np.pad(held, len(k) // 2, mode='edge'), k, 'valid')
    return np.maximum(out, need)


def _self_check():
    step = 1 / 60
    times = np.arange(-1.8, 20.0, step)
    busy = [[0.0, 3.0], [9.0, 12.0], [14.0, 15.0]]
    w = rest_weight(times, busy)
    at = lambda t: w[int(round((t - times[0]) / step))]
    assert at(-1.8) == 1.0 and at(-0.2) == 0.0, 'lead-in: rested at the start, ready before the first approach'
    assert all(at(t) == 0.0 for t in (0.5, 2.9, 3.1, 8.8, 10.0, 12.2, 13.5, 14.5)), 'no change near or inside notes'
    assert at(5.5) > 0.99, 'a 6 s gap rests in the middle'
    assert at(13.0) == 0.0, 'a 2 s gap does not rest'
    assert at(17.0) > 0.99 and at(19.9) > 0.99, 'rests after the last note'
    x = np.zeros((3, 29)); x[:, FLEX + 3:FLEX + 6] = 0.1
    y = rest_pose(x, np.array([0.0, 0.5, 1.0]), np.zeros(3), 'R')
    assert np.allclose(y[0], x[0]) and abs(y[2, 2] - BACK_M) < 1e-12 and abs(y[2, FLEX + 3] - 16 * DEG) < 1e-12
    assert y[1, 1] > y[2, 1] - 1e-12, 'the hand arcs up while it moves'
    need = np.zeros(200); need[100] = 0.003
    lift = smooth_lift(need, step)
    assert lift[100] >= 0.003 and lift[95] >= 0.0027 and lift[0] == 0 and np.abs(np.diff(lift)).max() < 0.0006, \
        'tip lift covers the need and has no jumps'
    # a 7 s gap whose wrist wanders 28 cm past its next position comes back within the margin; ends untouched
    gt = np.arange(0.0, 12.0, step)
    xs = np.zeros((len(gt), 29)); xs[:, 0] = np.interp(gt, [0, 3, 4, 7, 9, 12], [-0.05, -0.05, -0.33, -0.63, -0.35, -0.35])
    before = xs.copy()
    pulled = keep_in_span(xs, gt, [[0.0, 3.0], [10.0, 12.0]], step)
    inside = (gt > 3.0) & (gt < 10.0)
    assert pulled > 0.24 and xs[inside, 0].min() >= -0.35 - SPAN_MARGIN_M - 1e-6, 'detour pulled back'
    near = (gt <= 3.0 + MARGIN_S) | (gt >= 10.0 - MARGIN_S)
    assert np.array_equal(xs[near], before[near]) and np.abs(np.diff(xs[:, 0])).max() < 0.01, 'notes untouched, no jump'
    calm = before.copy(); assert keep_in_span(calm, gt, [[0.0, 3.0], [3.5, 12.0]], step) == 0.0, 'short gap in span: no change'


_self_check()
