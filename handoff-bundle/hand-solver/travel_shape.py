"""Hands travel like a pianist's between key positions, and free fingers stop twitching.

Measured with ruler/leaps.py (2026-11-20): pianists (FurElise, numbers only) take 0.61 s for a median 89 mm move and lift the
wrist about 10 mm per 100 mm travelled (up to 50 per 100 on big leaps); our natural take moved in 0.47 s and lifted 3 mm per
100 mm, so the hand shot to its target in a straight line, the robotic look the user described.

Only frames where no finger of the hand touches a key (approach to release, plus a margin) change:
  - the wrist leaves as soon as the last finger is up, travels on a minimum-jerk path over a pianist-like duration, arrives
    early and waits (the original path is kept after arrival, so the approach into the next strike is untouched);
  - it rises on an arc that grows with the distance;
  - each free finger's angles lose their >4 Hz part, faded in and out around its contacts.
Each changed interval is checked against keys, case and the other hand and lifted further or dropped if it would collide.
"""
import os
import motion_profile
import numpy as np
from scipy.linalg import solveh_banded
from scipy.ndimage import distance_transform_edt, gaussian_filter1d, maximum_filter1d

MARGIN_S = 0.018           # a hand counts as free this long after its last release and before its next approach
MIN_TRAVEL_M = 0.030       # shorter moves keep their path
ARC_PER_M, ARC_BIG_PER_M, ARC_MAX_M = 0.13, 0.16, 0.054  # lift: 13 mm per 100 mm, +16 per 100 beyond 150 mm, at most 54 mm
TWITCH_HZ = 2.8
IDLE_WRIST_HZ = 2.4
LAND_EASE_S = 0.04         # smoothing fades out over this long before the pad touches its key, and is off from the touch
                           # (tried on Big Ass / Boyd / 023 swing shake, deg: 0.15 s 1.33/1.10/1.21, 0.08 1.21/1.01/1.13, 0.04
                           # 1.11/0.92/1.06, 0.02 1.04/0.85/1.01 but a one-frame switch at the touch; slides stay 2/0/7 for all)
HANDS_MIN_M = 0.09         # wrists keep at least this far apart sideways (or as far as they already were)


def travel_time(d):
    """Pianist-like travel time for a lateral distance d (m): 0.51 s at 89 mm, nimble on short moves, graceful on leaps."""
    return float(np.clip(0.30 + 2.4 * d, 0.24, 1.25))


def quintic(p0, v0, a0, p1, v1, a1, T, n):
    """Positions of the quintic with the given end states over duration T at n evenly spaced samples (inclusive)."""
    t = np.linspace(0.0, T, n)
    A = np.array([[T**3, T**4, T**5], [3*T**2, 4*T**3, 5*T**4], [6*T, 12*T**2, 20*T**3]])
    b = np.array([p1 - (p0 + v0*T + a0*T**2/2), v1 - (v0 + a0*T), a1 - a0])
    c3, c4, c5 = np.linalg.solve(A, b)
    return p0 + v0*t + a0*t**2/2 + c3*t**3 + c4*t**4 + c5*t**5


def bump(n):
    """0 -> 1 -> 0 with zero slope and curvature at both ends (64 s^3 (1-s)^3)."""
    s = np.linspace(0.0, 1.0, n)
    return 64.0 * s**3 * (1 - s)**3


def ballistic_bump(n):
    """Asymmetric C^2-smooth leap curve: brisk buoyant lift (peak ~0.43), silky cushioned landing."""
    if n < 2:
        return np.zeros(n)
    s = np.linspace(0.0, 1.0, n)
    return 119.0063 * (s ** 3) * ((1.0 - s) ** 4)


MIN_HOLD_S = 0.12          # a key is held at least this long before an early release
UNPEDALLED_EARLY_S = 0.12  # without the sustain pedal a key is let go at most this much earlier (a slight detache)
RELEASE_S = 0.04           # key rise after a release


def sustain_down(pedals):
    """-> down(t0, t1): True if the sustain pedal (CC64 >= 64, any channel) is down over the whole interval."""
    ev = sorted((p['t'], p['value'] >= 64) for p in pedals if p.get('controller', 64) == 64)

    def down(t0, t1):
        state = False
        for t, d in ev:
            if t > t0:
                break
            state = d
        return state and not any(t0 < t <= t1 and not d for t, d in ev)
    return down


def wrist_moves(x, dt):
    """(a, b) frame spans where the wrist travels at least MIN_TRAVEL_M along the keys (same rule as ruler/leaps.py)."""
    v = np.abs(gaussian_filter1d(np.gradient(x) / dt, 2)) * 1000
    out, i, n = [], 0, len(x)
    while i < n:
        if v[i] <= 80:
            i += 1
            continue
        a = b = i
        while a > 0 and v[a - 1] > 30:
            a -= 1
        while b < n - 1 and v[b + 1] > 30:
            b += 1
        i = b + 1
        if abs(x[b] - x[a]) >= MIN_TRAVEL_M and b - a >= 4:
            out.append((a, b))
    return out


def release_for_leaps(m, poses, times):
    """Before each move, let go of the keys still held from the old position early enough for a pianist-like trip, as a
    pianist does under the pedal. Edits contacts' hold/release phases and the keys' angle tracks; the sound (notes, pedals)
    is unchanged. -> number of contacts released early."""
    dt = m['step']
    down = sustain_down(m.get('pedals', []))
    cols = {k: i for i, k in enumerate(m['keys']['ids'])}
    ang = np.asarray(m['keys']['anglesRad'], dtype=float)
    by_key = {}
    for c in m['contacts']:
        by_key.setdefault(c['keyId'], []).append(c)
    count = 0
    for side, x in poses.items():
        C = [c for c in m['contacts'] if c['hand'] == side]
        for a, b in wrist_moves(x[:, 0], dt):
            ta, tb = times[a], times[b]
            dep = [c for c in C if c['phases']['hold'][0] <= ta + .02 < c['phases']['hold'][1]]
            arr = [c for c in C if ta - .05 <= c['phases']['approach'][0] <= tb + .1]
            if not dep or not arr:
                continue
            t_app = min(c['phases']['approach'][0] for c in arr)
            if any(c not in dep and c not in arr and c['phases']['hold'][1] > ta and c['phases']['hold'][0] < t_app for c in C):
                continue                                         # another note held across the trip: leave it alone
            t_r = t_app - travel_time(abs(x[b, 0] - x[a, 0])) - RELEASE_S - MARGIN_S
            for c in dep:
                on, off = c['phases']['hold']
                new = max(on + MIN_HOLD_S, min(off, t_r))
                if not down(new, off):
                    new = max(new, off - UNPEDALLED_EARLY_S)
                if new >= off - .02:
                    continue
                old_end = c['phases']['release'][1]
                later = [o['phases']['press'][0] for o in by_key[c['keyId']] if o is not c and o['phases']['press'][0] > on]
                stop = min(later + [old_end])
                col = cols.get(c['keyId'])
                if col is not None:                              # the key rises from the new release time
                    i0, i1 = times.searchsorted([new, stop])
                    full = np.interp(new, times, ang[:, col])
                    s = np.clip((times[i0:i1] - new) / RELEASE_S, 0, 1)
                    ang[i0:i1, col] = np.minimum(ang[i0:i1, col], full * (1 - s * s * (3 - 2 * s)))
                c['phases']['hold'][1] = new
                c['phases']['release'] = [new, new + RELEASE_S]
                c['earlyRelease'] = round(off - new, 3)
                # the finger lets go with its key: it eases into the pose it had after its old release (or just before its
                # next strike), instead of staying pressed while the key rises into it (key penetration 3.8 -> 7.6 mm p99)
                f = c['finger']
                fcols = [7 + f] + [13 + 3 * (f - 1) + j for j in range(3)] + ([28] if f == 1 else [])
                nxt = [o['phases']['press'][0] for o in C if o['finger'] == f and o['phases']['press'][0] > on]
                i0 = int(times.searchsorted(new))
                i1 = int(min(times.searchsorted(old_end) + 2, times.searchsorted(min(nxt + [1e9])) - 1, len(times) - 1))
                if i1 > i0:
                    s = np.clip((times[i0:i1 + 1] - new) / 0.08, 0, 1)
                    s = s * s * (3 - 2 * s)
                    x[i0:i1 + 1, fcols] = (1 - s)[:, None] * x[i0:i1 + 1, fcols] + s[:, None] * x[i1, fcols]
                count += 1
    m['keys']['anglesRad'] = ang.round(7).tolist()
    return count


RESTRIKE_MAX_GAP_S = 0.30  # same-finger, same-key restrike gap matching gpu_refine.py restrike_lift window


def _sort_contacts(contacts):
    """Deterministic, permutation-invariant ordering of contacts."""
    return sorted(
        contacts,
        key=lambda c: (
            round(float(c['phases']['press'][0]), 6),
            int(c['finger']),
            round(float(c['phases']['hold'][1]), 6),
            str(c.get('keyId') or ''),
        ),
    )


def contact_anchor_mask(contacts, times, f=None):
    """Boolean (len(times),) mask locking both bracketing interpolation samples around every press..hold."""
    n = len(times)
    locked = np.zeros(n, dtype=bool)
    for c in contacts:
        if f is not None and c['finger'] != f:
            continue
        p = c['phases']
        b, e = times.searchsorted([p['press'][0], p['hold'][1]])
        locked[max(0, int(b) - 1):min(n, int(e) + 1)] = True
    return locked


def restrike_protection_mask(contacts, times, f=None, max_gap_s=RESTRIKE_MAX_GAP_S):
    """Boolean (len(times),) mask protecting short same-finger, same-key restrike lift arches (plus bracketing samples).

    Shared across calm_idle_wrist(), calm_free_fingers(), busy_mask(), gather_leap_fingers(),
    plan_next_contacts(), and smooth_free_continuity() so no Stage-2 pass crushes gpu_refine's restrike_lift.
    When f is None, unions all fingers 1..5 to protect the wrist from dipping a restriking finger into its rising key.
    """
    n = len(times)
    locked = np.zeros(n, dtype=bool)
    if not contacts or n == 0:
        return locked
    prev_by_f = {}
    for c in _sort_contacts(contacts):
        fg = int(c['finger'])
        if not (1 <= fg <= 5):
            continue
        if f is not None and fg != f:
            continue
        p = c['phases']
        t_p0 = float(p['press'][0])
        t_h1 = float(p['hold'][1])
        kid = c.get('keyId')
        if fg in prev_by_f:
            pkid, p_h1 = prev_by_f[fg]
            if kid and pkid == kid and 0.0 <= t_p0 - p_h1 <= max_gap_s:
                ia = int(times.searchsorted(p_h1, side='left'))
                ib = int(times.searchsorted(t_p0, side='right'))
                locked[max(0, ia - 1):min(n, ib + 1)] = True
            if t_h1 >= p_h1:
                prev_by_f[fg] = (kid, t_h1)
        else:
            prev_by_f[fg] = (kid, t_h1)
    return locked


def busy_mask(contacts, times, fingers=None, margin=MARGIN_S):
    busy = np.zeros(len(times), bool)
    for c in contacts:
        if fingers is not None and c['finger'] not in fingers:
            continue
        # an early-released key frees the hand at once, so the hand can lift away as the key rises
        end = c['phases']['hold'][1] if c.get('earlyRelease') else c['phases']['release'][1] + margin
        a, b = times.searchsorted([c['phases']['approach'][0] - margin, end])
        busy[a:b] = True
    if motion_profile.PLAY_V3:
        if fingers is None:
            busy |= contact_anchor_mask(contacts, times)
            busy |= restrike_protection_mask(contacts, times)
        else:
            for fg in fingers:
                busy |= contact_anchor_mask(contacts, times, f=fg)
                busy |= restrike_protection_mask(contacts, times, f=fg)
    return busy


def free_runs(busy, min_len):
    edges = np.flatnonzero(np.diff(np.r_[True, busy, True].astype(int)))
    return [(a, b) for a, b in edges.reshape(-1, 2) if b - a >= min_len]


def reshape_travel(x, other, dt, a, b):
    """New wrist x, y, z for frames a..b-1 of pose array x (or None to keep). other: the other hand's wrist x track."""
    n = b - a
    xs = x[a:b, 0]
    d = abs(xs[-1] - xs[0])
    if d < MIN_TRAVEL_M:
        return None
    vel = np.gradient(x[:, :3], dt, axis=0)
    acc = np.gradient(vel, dt, axis=0)
    m = int(round(min(n * dt, travel_time(d)) / dt))
    full = n - m < 6                       # no room to wait: the move takes the whole free time
    if full:
        m = n
    new = x[a:b, :3].copy()
    for ax in (0, 2):                      # along the keys and in depth, on one timing
        goal = x[b - 1, ax]                # where the hand must be when the free stretch ends
        v0_ax, a0_ax = vel[a, ax], acc[a, ax]
        v1, a1 = (vel[b - 1, ax], acc[b - 1, ax]) if full else (0.0, 0.0)
        if ax == 2 and motion_profile.SINGLE_PEAK_LEAP_V41:
            # Prevent release-circle Z velocity/accel bursts at boundary a from exploding the quintic pullback off the keys.
            v0_ax = float(np.clip(v0_ax, -0.12, 0.12))
            a0_ax = 0.0
            if full:
                v1 = float(np.clip(v1, -0.12, 0.12))
                a1 = 0.0
        new[:m, ax] = quintic(x[a, ax], v0_ax, a0_ax, goal, v1, a1, (m - 1) * dt, m)
        if not full:                       # waiting over the target, then easing into the original approach velocity
            v1_end = float(np.clip(vel[b - 1, ax], -0.12, 0.12)) if (ax == 2 and motion_profile.SINGLE_PEAK_LEAP_V41) else vel[b - 1, ax]
            a1_end = 0.0 if (ax == 2 and motion_profile.SINGLE_PEAK_LEAP_V41) else acc[b - 1, ax]
            new[m - 1:, ax] = quintic(goal, 0.0, 0.0, goal, v1_end, a1_end, (n - m) * dt, n - m + 1)
    lift = min(ARC_MAX_M, ARC_PER_M * d + ARC_BIG_PER_M * max(0.0, d - 0.15))
    if motion_profile.SINGLE_PEAK_LEAP_V41:
        # Measure existing arch from the lower resting anchor (not an elevated release peak) so own_gen + travel_shape
        # produce ONE graceful leap peak (<=~92 mm) instead of double-stacking +17..33 mm on top of own_gen's arc.
        base_y = min(float(new[0, 1]), float(new[m - 1, 1]))
        cur_peak = float(new[:m, 1].max())
        target_peak = min(base_y + lift, 0.090)
        add_lift = max(0.0, target_peak - cur_peak)
        new[:m, 1] += add_lift * ballistic_bump(m)
    elif motion_profile.PLAY_V4:
        # Don't double-stack travel_shape's leap arc on top of own_gen's already-arched wrist phrasing.
        end_y = max(float(new[0, 1]), float(new[m - 1, 1]))
        cur_arch = max(0.0, float(new[:m, 1].max()) - end_y)
        add_lift = max(0.0, lift - cur_arch)
        new[:m, 1] += add_lift * ballistic_bump(m)
    else:
        new[:m, 1] += lift * ballistic_bump(m)
    if d >= 0.055:
        if motion_profile.SINGLE_PEAK_LEAP_V41:
            z_base = max(float(x[a, 2]), float(x[b - 1, 2]))
            cur_pull_z = max(0.0, float(new[:m, 2].max()) - z_base)
            want_pull_z = min(0.018, 0.055 * d)
            add_pull_z = max(0.0, want_pull_z - cur_pull_z)
            new[:m, 2] += add_pull_z * bump(m)
        else:
            new[:m, 2] += min(0.015, 0.055 * d) * bump(m)
    gap0 = np.abs(xs - other[a:b])
    if (np.abs(new[:, 0] - other[a:b]) < np.minimum(gap0, HANDS_MIN_M) - 1e-4).any() or \
            (np.sign(new[:, 0] - other[a:b]) != np.sign(xs - other[a:b])).any():
        return None                        # the other hand is in the way: keep the original path
    return new


def _blend_midair_gather(arr, m, d, side, gain=1.0):
    """Apply C2-smooth Concert-Creator mid-flight finger gathering over arr[:m] in place."""
    if m < 4 or d < 0.055:
        return
    # V5 Phase 4: preserve contextual inter-note finger shape memory instead of pulling mid-air fingers to fixed constants.
    if motion_profile.ARTIC_MEMORY_V5:
        env = bump(m)
        g_sc = min(1.0, (d - 0.055) / 0.14)
        w_abd = np.clip(0.35 * gain, 0.0, 0.5) * (g_sc * env)[:, None]
        if side in ('L', 'R'):
            sgn = -1.0 if side == 'L' else 1.0
            tgt_abd = np.deg2rad([3.0, 4.0 * sgn, 0.0, -3.5 * sgn, -6.5 * sgn])
            arr[:m, 8:13] = (1.0 - w_abd) * arr[:m, 8:13] + w_abd * tgt_abd[None, :]
        return
    env = bump(m)
    g_sc = min(1.0, (d - 0.055) / 0.12)
    ge = g_sc * env
    if side not in ('L', 'R'):
        arr[:m, 8:13] *= (1.0 - 0.45 * gain * ge[:, None])
        return
    sgn = -1.0 if side == 'L' else 1.0
    tgt_abd = np.deg2rad([3.5, 4.5 * sgn, 0.0, -4.0 * sgn, -7.5 * sgn])
    w_abd = np.clip(0.85 * gain, 0.0, 0.95) * ge[:, None]
    arr[:m, 8:13] = (1.0 - w_abd) * arr[:m, 8:13] + w_abd * tgt_abd[None, :]
    w_th = np.clip(0.82 * gain, 0.0, 0.95) * ge
    arr[:m, 13] = (1.0 - w_th) * arr[:m, 13] + w_th * np.deg2rad(13.0)
    arr[:m, 14] = (1.0 - w_th) * arr[:m, 14] + w_th * np.deg2rad(13.0)
    arr[:m, 15] = (1.0 - w_th) * arr[:m, 15] + w_th * np.deg2rad(8.45)
    w_dome = np.clip(0.45 * gain, 0.0, 0.95) * ge[:, None]
    arr[:m, 16:28:3] = (1.0 - w_dome) * arr[:m, 16:28:3] + w_dome * np.deg2rad(13.5)
    arr[:m, 17:28:3] = (1.0 - w_dome) * arr[:m, 17:28:3] + w_dome * np.deg2rad(21.5)
    arr[:m, 18:28:3] = (1.0 - w_dome) * arr[:m, 18:28:3] + w_dome * np.deg2rad(14.0)


def reshape_travel_followthrough(x, new_xyz, dt, a, b, side=None):
    """Coordinate wrist float, forearm banking, lateral wrist lag, and mid-air Concert-Creator finger gather across a reshaped move."""
    cand = x[a:b].copy()
    cand[:, :3] = new_xyz
    n = b - a
    d = abs(cand[-1, 0] - cand[0, 0])
    m = int(round(min(n * dt, travel_time(d)) / dt))
    if n - m < 6:
        m = n
    if m < 4:
        return cand
    bb = ballistic_bump(m)
    env = bump(m)
    vx = np.gradient(cand[:m, 0], dt)
    vx_lag = np.roll(vx, 1); vx_lag[0] = 0.0
    cand[:m, 6] = np.clip(cand[:m, 6] + np.deg2rad(min(9.5, 38.0 * d)) * bb, -0.58, 0.58)
    cand[:m, 5] = np.clip(cand[:m, 5] + np.clip(0.12 * vx, -np.deg2rad(6.5), np.deg2rad(6.5)) * env, -0.78, 0.78)
    cand[:m, 7] = np.clip(cand[:m, 7] - np.clip(0.11 * vx_lag, -np.deg2rad(6.0), np.deg2rad(6.0)) * env, -0.35, 0.35)
    _blend_midair_gather(cand, m, d, side, gain=0.88)
    return cand


def penetration(solver, kb, sch, pose, t):
    """Deepest key penetration (m, >= 0) of the hand's spheres and pads at pose, time t."""
    _, _, pads, spheres = solver.geometry(pose)
    pts = np.vstack((spheres, pads))
    rad = np.r_[solver.sph_r, np.zeros(len(pads))]
    keys = kb.near(pts[:, 0].min() - .012, pts[:, 0].max() + .012)
    if not len(keys):
        return 0.0
    return float(max(0.0, -kb.signed_distance(pts, rad, keys, sch.angles(keys, t)).min()))


# The wrist/arm smoothing used to switch on and off within 2-3 frames around each landing and release, and the collision
# guard blended poses back within ~1.5 frames, so a hop got kinks ("warps"): the wrist's second difference rose from 2.9
# to 6.8 mm/frame^2 (max 13.5) on the technique piece. Both now ease over 0.15 s (default since 2026-11-23, 6 song windows
# equal or better on every bench number; tasks/standard-bench-smooth-compare.json). KEYTYR_EXP=nosmooth restores the old.
SMOOTH_EXP = motion_profile.SMOOTH_EXP
SLOT_SAFE = motion_profile.SLOT_SAFE
PREP_V3 = motion_profile.PREP_V3
CONTINUITY_V3 = motion_profile.CONTINUITY_V3
WRIST_EASE_S = 0.15
FINGER_GUARD_EASE_S = 0.075


def _contact_free_weight(contacts, times, f=None, min_rel_s=None, lock_anchors=False, lock_restrike=False, quintic_ease=False, min_ease_in_s=None):
    """Per-frame smoothing weight (1 when free, 0 across press/hold) for finger f or the whole hand when f is None."""
    n = len(times)
    w = np.ones(n)
    if n == 0:
        return w
    min_rel = ((WRIST_EASE_S if SMOOTH_EXP else 0.04) if f is None else 1e-3) if min_rel_s is None else min_rel_s
    ease_in = WRIST_EASE_S if (SMOOTH_EXP and f is None) else LAND_EASE_S
    if min_ease_in_s is not None:
        ease_in = max(ease_in, min_ease_in_s)
    ease_fn = (lambda u: u * u * u * (10.0 - 15.0 * u + 6.0 * u * u)) if quintic_ease else (lambda u: u * u * (3.0 - 2.0 * u))
    for c in contacts:
        if f is not None and c['finger'] != f:
            continue
        p = c['phases']
        p0, h0, h1, r1 = p['press'][0], p['hold'][0], p['hold'][1], p['release'][1]
        if lock_anchors:
            b, e = times.searchsorted([p0, h1])
            p0 = min(p0, float(times[max(0, int(b) - 1)]))
            h1 = max(h1, float(times[min(n - 1, int(e))]))
            r1 = max(r1, h1)
        ramp_in = np.clip((p0 - times) / ease_in, 0, 1)                   # 1 before the landing, 0 from the touch on
        ramp_out = np.clip((times - h1) / max(r1 - h1, min_rel), 0, 1)    # 0 at hold end, 1 after the release
        w = np.minimum(w, np.where(times < h0, ease_fn(ramp_in), np.where(times <= h1, 0.0, ease_fn(ramp_out))))
    if lock_anchors:
        w[contact_anchor_mask(contacts, times, f=f)] = 0.0
    if lock_restrike:
        w[restrike_protection_mask(contacts, times, f=f)] = 0.0
    return w


def hand_free_weight(contacts, times, *, lock_anchors=False, lock_restrike=False):
    """Per-frame idle smoothing weight for the wrist/arm: 0 during every contact press/hold, smoothly ramping to 1 when free."""
    return _contact_free_weight(contacts, times, f=None, lock_anchors=lock_anchors, lock_restrike=lock_restrike)


def calm_weight(contacts, times, f):
    """Per frame, how much finger f may be smoothed: 1 when free and while it swings toward its key, easing to 0 just before
    the pad touches the key so it lands exactly where the solver put it, 0 while it presses and holds, back to 1 across the
    release. (Easing across the press itself slid the pad 3+ mm along the key surface on 27 of 107 Big Ass notes.) (Measured on Boyd:
    joint-angle jitter above 4 Hz was 2.1 deg during approach and press, 1.9 on release, 0.6 when free; gpu3 0.9 / 1.0 / 0.4.)"""
    return _contact_free_weight(contacts, times, f=f)


def _smooth_cols_by_weight(x, out, cols, w, hz, dt):
    sigma = 1.0 / (2 * np.pi * hz * dt)
    smooth = gaussian_filter1d(x[:, cols], sigma, axis=0, mode='nearest')
    out[:, cols] = x[:, cols] + w[:, None] * (smooth - x[:, cols])


def calm_idle_wrist(x, contacts, times, dt, other_x=None, *, lock_anchors=None, lock_restrike=None):
    """Remove >IDLE_WRIST_HZ chatter on wrist translation/rotation (DOFs 0..7) strictly outside press/hold phases."""
    out = x.copy()
    lock = motion_profile.PLAY_V3 if lock_anchors is None else bool(lock_anchors)
    lock_r = motion_profile.PLAY_V3 if lock_restrike is None else bool(lock_restrike)
    hz = 6.0 if motion_profile.PHRASE_PLAN_V5 else (4.2 if motion_profile.PLAY_V4 else IDLE_WRIST_HZ)
    w = hand_free_weight(contacts, times, lock_anchors=lock, lock_restrike=lock_r)
    w_xyz = w if other_x is None else w * np.clip((np.abs(x[:, 0] - other_x) - 0.06) / 0.07, 0.0, 1.0)
    _smooth_cols_by_weight(x, out, [0, 1, 2], w_xyz, hz, dt)
    _smooth_cols_by_weight(x, out, [3, 4, 5, 6, 7], w, hz, dt)
    return out


def _slot_clearance_weight(x, solver, kb, dt, ease_s=0.065):
    """(n, 4) smooth weight in [0, 1]: 0 while fingers 2-5 sit low inside the black-key zone, 1 once clear."""
    n = len(x)
    b_top = float(np.median([kb.rest_pos[k, 1] + kb.region_lo[k, 1] for k in (40, 42, 45)]))
    b_front = float(np.median([kb.rest_pos[k, 2] + kb.prim_c[k, 0, 2] + kb.prim_h[k, 0, 2] for k in (40, 42, 45)]))
    in_slot = np.zeros((n, 4), dtype=bool)
    h = solver.h
    for i in range(n):
        fk = h.fk(x[i])
        for fi in range(1, 5):
            cl = fk['p'][fi, 2] + solver.tips[fi] @ fk['R'][fi, 2].T
            if cl[:, 2].min() < b_front + 0.008 and cl[:, 1].min() < b_top + 0.004:
                in_slot[i, fi - 1] = True
    clear = np.ones((n, 4), dtype=float)
    for j in range(4):
        if in_slot[:, j].any():
            u = np.clip(distance_transform_edt(~in_slot[:, j]) * (dt / ease_s), 0.0, 1.0)
            clear[:, j] = u * u * (3.0 - 2.0 * u)
    return clear


def _suppress_short_free_runs(w, dt, min_s=0.16, full_s=0.26):
    """Fade out smoothing islands too short for the low-pass filter (prevents 0->1->0 jerk impulses between rapid notes)."""
    out = w.copy()
    n = len(out)
    i = 0
    while i < n:
        if out[i] <= 1e-6:
            i += 1
            continue
        j = i
        while j < n and out[j] > 1e-6:
            j += 1
        dur = (j - i) * dt
        if dur < min_s:
            out[i:j] = 0.0
        elif dur < full_s:
            u = (dur - min_s) / max(full_s - min_s, 1e-6)
            out[i:j] *= u * u * u * (10.0 - 15.0 * u + 6.0 * u * u)
        i = j
    return out


def calm_free_fingers(x, contacts, times, dt, solver=None, kb=None, *, lock_anchors=None, lock_restrike=None):
    """Remove the >TWITCH_HZ part of each finger's joint angles (abduction, three flexions, thumb roll) except where it
    presses or holds a key (calm_weight). When solver/kb are given, fades out sideways abduction smoothing inside
    black-key slots so blurring never drags a finger back into an adjacent black-key wall."""
    out = x.copy()
    lock = motion_profile.PLAY_V3 if lock_anchors is None else bool(lock_anchors)
    lock_r = motion_profile.PLAY_V3 if lock_restrike is None else bool(lock_restrike)
    hz = 6.2 if motion_profile.ARTIC_MEMORY_V5 else (4.5 if motion_profile.PLAY_V4 else TWITCH_HZ)
    use_slot = SLOT_SAFE and solver is not None and kb is not None
    calm_safe = os.environ.get('KEYTYR_CALM_FREE_SAFE', '0') == '1'
    slot_clear = _slot_clearance_weight(x, solver, kb, dt) if use_slot else None
    for f in range(1, 6):
        if calm_safe:
            w = _contact_free_weight(
                contacts, times, f=f,
                min_rel_s=0.09, min_ease_in_s=0.08, quintic_ease=True,
                lock_anchors=lock, lock_restrike=lock_r,
            )
            w = _suppress_short_free_runs(w, dt)
        else:
            w = _contact_free_weight(contacts, times, f=f, min_rel_s=0.09 if use_slot else None, lock_anchors=lock, lock_restrike=lock_r) if (use_slot or lock or lock_r) else calm_weight(contacts, times, f)
        abd_col = 7 + f
        flex_cols = [13 + 3 * (f - 1) + j for j in range(3)] + ([28] if f == 1 else [])
        if slot_clear is not None and f >= 2:
            sc = slot_clear[:, f - 2]
            _smooth_cols_by_weight(x, out, [abd_col], w * sc, hz, dt)
            _smooth_cols_by_weight(x, out, flex_cols, w * (0.25 + 0.75 * sc), hz, dt)
        else:
            _smooth_cols_by_weight(x, out, [abd_col] + flex_cols, w, hz, dt)
    return out


def gather_leap_fingers(x, contacts, times, dt, side):
    """Gather fingers and pull Z slightly back on true airborne leaps (>=7 contact-free frames, >=85mm lateral travel)."""
    out = x.copy()
    n = len(times)
    touch = np.zeros(n, dtype=bool)
    for c in contacts:
        end = c['phases']['hold'][1] if c.get('earlyRelease') else c['phases']['release'][1]
        a_c, b_c = times.searchsorted([c['phases']['press'][0] - 0.020, end])
        touch[max(0, int(a_c)) : min(n, int(b_c) + 1)] = True
    if motion_profile.PLAY_V3:
        touch |= contact_anchor_mask(contacts, times)
        touch |= restrike_protection_mask(contacts, times)
    count = 0
    for a, b in free_runs(touch, 7):
        d = abs(float(out[min(n - 1, b + 3), 0] - out[max(0, a - 3), 0]))
        if d < 0.085:
            continue
        m = b - a
        env = bump(m)
        ge = min(1.0, (d - 0.065) / 0.10) * env
        end_z = 0.5 * float(out[a, 2] + out[b - 1, 2])
        cur_pull = max(0.0, float(out[a:b, 2].max() - end_z))
        want_pull = min(0.022, 0.080 * d)
        add_pull = max(0.0, want_pull - cur_pull)
        out[a:b, 2] += add_pull * ge
        _blend_midair_gather(out[a:b], m, d, side, gain=1.0)
        count += 1
    return out, count


def _plan_approach(path, free, dt, limit, finger):
    """Minimize tracking error + squared acceleration, with fixed landing poses.

    Solve for corrections on free samples only. D is the second difference.
    Masking columns of D keeps the velocities on both sides of each landing
    in the objective, even when the next strike is just a few frames away.
    """
    n = len(path)
    if n < 3 or not free.any():
        return path
    weight = 8.0 * (1 / (60 * dt)) ** 4
    bands = np.zeros((3, n))
    rhs = np.zeros_like(path, dtype=float)
    acc = np.diff(path, n=2, axis=0)
    # Soften the velocity match at contact. A fast downstroke should not
    # induce a compensating backswing in the free finger.
    scale = np.ones(n - 2)
    if finger:
        scale[~free[1:-1]] = .05
    for i, a in enumerate((1., -2., 1.)):
        sl = slice(i, i + n - 2)
        bands[0, sl] += a * a * scale
        rhs[sl] -= a * acc * scale[:, None]
    bands[1, :-2] -= 2 * scale
    bands[1, 1:-1] -= 2 * scale
    bands[2, :-2] = scale
    for k in (0, 1, 2):
        bands[k, :n-k] *= free[k:] & free[:n-k]
    bands[0] += 1 / weight
    if finger:
        # A low-frequency tracking target anticipates the landing without
        # copying a one-frame change in angular velocity into the backswing.
        sigma = 1 / (2 * np.pi * 4 * dt)
        rhs += (gaussian_filter1d(path, sigma, axis=0) - path) / weight
    rhs[~free] = 0
    delta = solveh_banded(bands, rhs, lower=True)
    return path + np.clip(delta, -limit, limit)


def _contact_pitch(c):
    kid = c.get('keyId')
    if isinstance(kid, str) and kid.startswith('Key') and kid[3:].isdigit():
        return int(kid[3:])
    return None


def prep_lead_seconds(distance_m, speed_mps, *, finger_pitch_gap=0, adaptive=False):
    """Approach preparation window (s) from wrist leap distance, speed, and (in V3) per-finger pitch shift."""
    if not adaptive:
        return 0.20 + min(0.18, max(0.0, distance_m - 0.045) * (1.0 + min(speed_mps, 1.0)))
    wrist_term = min(0.16, max(0.0, distance_m - 0.040) * (0.85 + min(speed_mps, 1.1)))
    finger_term = min(0.08, max(0.0, finger_pitch_gap - 2) * 0.012)
    return float(np.clip(0.16 + wrist_term + finger_term, 0.16, 0.38))


def smooth_free_continuity(x, contacts, times, dt, other_x=None, hz=9.0, solver=None, kb=None, *, lock_restrike=True):
    """Light post-prep C2 continuity polish on strictly contact-free frames.

    Preserves endpoints, both bracketing interpolation anchors around every press..hold, and
    short same-key restrike lift arches (via restrike_protection_mask), and respects
    _slot_clearance_weight() inside narrow black-key slots when solver/kb are given.
    """
    if len(x) < 4:
        return x.copy()
    out = x.copy()
    w_hand = hand_free_weight(contacts, times, lock_anchors=True, lock_restrike=lock_restrike)
    w_hand[[0, -1]] = 0.0
    w_xyz = w_hand if other_x is None else w_hand * np.clip((np.abs(x[:, 0] - other_x) - 0.06) / 0.07, 0.0, 1.0)
    _smooth_cols_by_weight(x, out, [0, 1, 2], w_xyz, hz, dt)
    _smooth_cols_by_weight(x, out, [3, 4, 5, 6, 7], w_hand, hz, dt)
    use_slot = SLOT_SAFE and solver is not None and kb is not None
    slot_clear = _slot_clearance_weight(x, solver, kb, dt) if use_slot else None
    for f in range(1, 6):
        wf = _contact_free_weight(contacts, times, f=f, min_rel_s=0.09 if use_slot else None, lock_anchors=True, lock_restrike=lock_restrike)
        wf[[0, -1]] = 0.0
        if slot_clear is not None and f >= 2:
            sc = slot_clear[:, f - 2]
            abd_col = 7 + f
            flex_cols = [13 + 3 * (f - 1) + j for j in range(3)]
            _smooth_cols_by_weight(x, out, [abd_col], wf * sc, hz, dt)
            _smooth_cols_by_weight(x, out, flex_cols, wf * (0.25 + 0.75 * sc), hz, dt)
        else:
            _smooth_cols_by_weight(x, out, FINGER_COLS[f - 1], wf, hz, dt)
    return out


def plan_next_contacts(x, contacts, times, dt, other_x, *, adaptive=None, solver=None, kb=None):
    """Plan ahead per chord group according to the next leap, speed, and (in V3) per-finger pitch shift.

    Deterministic and permutation-invariant across contact ordering inside a chord. Respects
    contact_anchor_mask() on every press..hold and _slot_clearance_weight() when solver/kb are given.
    """
    n = len(x)
    if not contacts or n < 3:
        return 0
    use_adaptive = motion_profile.PREP_V3 if adaptive is None else bool(adaptive)
    ordered = _sort_contacts(contacts)
    groups = []
    for c in ordered:
        t_c = float(c['phases']['press'][0])
        if groups and t_c - float(groups[-1][0]['phases']['press'][0]) <= 0.035 + 1e-9:
            groups[-1].append(c)
        else:
            groups.append([c])
    lead = np.zeros((6, n), dtype=bool)
    prev_grp_i = None
    prev_pitch = {}
    for grp in groups:
        t_grp = min(float(c['phases']['press'][0]) for c in grp)
        i_grp = min(int(times.searchsorted(t_grp)), n - 1)
        distance = abs(float(x[i_grp, 0] - x[prev_grp_i, 0])) if prev_grp_i is not None else 0.0
        speed = (distance / max(dt, (i_grp - prev_grp_i) * dt)) if prev_grp_i is not None else 0.0
        next_pitch = {}
        for c in grp:
            t = float(c['phases']['press'][0])
            b = int(times.searchsorted(t))
            fg = int(c['finger'])
            pitch = _contact_pitch(c)
            f_gap = abs(pitch - prev_pitch[fg]) if (pitch is not None and fg in prev_pitch) else 0
            if pitch is not None:
                next_pitch[fg] = pitch
            lead_s = prep_lead_seconds(distance, speed, finger_pitch_gap=f_gap, adaptive=use_adaptive) if (prev_grp_i is not None or use_adaptive) else 0.20
            a = int(times.searchsorted(t - lead_s))
            lead[0, a:b] = True
            lead[fg, a:b] = True
        prev_pitch.update(next_pitch)
        prev_grp_i = i_grp
    use_slot = SLOT_SAFE and solver is not None and kb is not None
    slot_clear = _slot_clearance_weight(x, solver, kb, dt) if use_slot else None
    locked_hand = contact_anchor_mask(ordered, times, f=None)
    if use_adaptive:
        locked_hand = locked_hand | restrike_protection_mask(ordered, times, f=None)
    changed = 0
    for f, cols in enumerate([list(range(8)), *FINGER_COLS]):
        if f == 0:
            locked_f = locked_hand
        else:
            locked_f = contact_anchor_mask(ordered, times, f=f)
            if use_adaptive:
                locked_f = locked_f | restrike_protection_mask(ordered, times, f=f)
        free = lead[f] & ~locked_f
        free[[0, -1]] = False
        limit = np.deg2rad(4.5 if use_adaptive else 6.)
        if f == 0:
            free &= np.abs(x[:, 0] - other_x) > (.16 if use_adaptive else .13)
            limit = np.array([.0035 if use_adaptive else .004, .001 if use_adaptive else .002, .0025 if use_adaptive else .003] + [np.deg2rad(1.6 if use_adaptive else 2.)] * 5)
        if not free.any():
            continue
        path = x[:, cols]
        planned = _plan_approach(path, free, dt, limit, f != 0)
        # Avoid overshooting joint ranges even on takes with custom bounds.
        planned = np.clip(planned, path.min(axis=0), path.max(axis=0))
        if use_adaptive and f == 0:
            # Never dip the wrist lower than the refined path during early preparation.
            planned[:, 1] = np.maximum(planned[:, 1], path[:, 1])
        if slot_clear is not None and f >= 2:
            # FINGER_COLS[f-1][0] is abduction; halt sideways drift inside black-key slots.
            sc = slot_clear[:, f - 2]
            gate = np.empty_like(planned)
            gate[:, 0] = sc
            gate[:, 1:] = 0.25 + 0.75 * sc[:, None]
            planned = path + (planned - path) * gate
        changed += int(np.any(np.abs(planned - path) > 1e-6, axis=1).sum())
        x[:, cols] = planned
    return changed


def shape_travel(m, poses, solvers, sch, kb, schedule=None):
    """Edit poses in place; with schedule (a function m -> baked schedule) also release keys early before moves, editing
    contacts and key tracks, and point the solvers at the rebuilt schedule. -> report dict."""
    dt, times = m['step'], sch.times
    report = {'moves': 0, 'kept': 0, 'liftedForKeys': 0, 'wristFramesCalmed': 0, 'fingerFramesCalmed': 0, 'leapsGathered': 0, 'earlyReleases': 0}
    old_sch = sch                                   # "before" penetration is measured with the keys as they were
    if schedule is not None:
        report['earlyReleases'] = release_for_leaps(m, poses, times)
        sch = schedule(m)
        for sv in solvers.values():
            sv.s = sch
    for side in ('L', 'R'):
        x = poses[side]
        other = poses['R' if side == 'L' else 'L'][:, 0]
        contacts = [c for c in m['contacts'] if c['hand'] == side]
        solver = solvers[side]
        for a, b in free_runs(busy_mask(contacts, times), 5):
            new = reshape_travel(x, other, dt, a, b)
            if new is None:
                continue
            cand = reshape_travel_followthrough(x, new, dt, a, b, side=side)
            extra = np.zeros(b - a)
            for _ in range(2):                                   # lift where the new path would cut into a key
                deficit = np.zeros(b - a)
                for i in range(0, b - a):
                    pose = cand[i].copy(); pose[1] += extra[i]
                    before = penetration(solver, kb, old_sch, x[a + i], times[a + i])
                    deficit[i] = max(0.0, penetration(solver, kb, sch, pose, times[a + i]) - before - 3e-4)
                if not deficit.any():
                    break
                extra += gaussian_filter1d(maximum_filter1d(deficit + 1e-3 * (deficit > 0), 9), 3)
                report['liftedForKeys'] += 1
            else:
                report['kept'] += 1
                continue
            x[a:b] = cand
            x[a:b, 1] += extra
            report['moves'] += 1
        calmed_w = calm_idle_wrist(x, contacts, times, dt, other_x=other)
        report['wristFramesCalmed'] += int(np.any(np.abs(calmed_w[:, :8] - x[:, :8]) > 1e-6, axis=1).sum())
        x[:] = calmed_w
        calmed = calm_free_fingers(x, contacts, times, dt, solver=solver, kb=kb)
        report['fingerFramesCalmed'] += int(np.any(np.abs(calmed[:, 8:] - x[:, 8:]) > 1e-6, axis=1).sum())
        x[:] = calmed
        gathered, n_g = gather_leap_fingers(x, contacts, times, dt, side)
        x[:] = gathered
        report['leapsGathered'] += n_g
    report['plannedApproachSamples'] = 0
    report['continuityFrames'] = 0
    if motion_profile.LOOKAHEAD or motion_profile.PREP_V3:
        wrist_x = {s: poses[s][:, 0].copy() for s in ('L', 'R')}
        for side, other in [('L', 'R'), ('R', 'L')]:
            contacts = [c for c in m['contacts'] if c['hand'] == side]
            report['plannedApproachSamples'] += plan_next_contacts(
                poses[side], contacts, times, dt, wrist_x[other],
                adaptive=motion_profile.PREP_V3,
                solver=solvers[side], kb=kb,
            )
    if motion_profile.CONTINUITY_V3:
        wrist_x = {s: poses[s][:, 0].copy() for s in ('L', 'R')}
        for side, other in [('L', 'R'), ('R', 'L')]:
            contacts = [c for c in m['contacts'] if c['hand'] == side]
            before_c = poses[side]
            after_c = smooth_free_continuity(
                before_c, contacts, times, dt, other_x=wrist_x[other],
                solver=solvers[side], kb=kb,
            )
            report['continuityFrames'] += int(np.any(np.abs(after_c - before_c) > 1e-6, axis=1).sum())
            poses[side][:] = after_c
    return report


FINGER_COLS = [[7 + f] + [13 + 3 * (f - 1) + j for j in range(3)] + ([28] if f == 1 else []) for f in range(1, 6)]


def _collisions(solvers, kb, sch, contacts, poses, i, mine_by_frame=None):
    """-> {side: (6,3) array}: per finger 0-4 and the palm/arm (5), deepest key penetration, hand-hand penetration,
    and intra-hand finger-finger overlap (m) at frame i. Keys this hand is pressing are its own."""
    t = sch.times[i]
    geo = {s: solvers[s].geometry(poses[s][i]) for s in poses}
    out = {}
    for s in poses:
        sv = solvers[s]
        _, _, pads, sph = geo[s]
        part_s = np.where(sv.sph_f < 0, 5, sv.sph_f)
        part_p = np.repeat(np.arange(5), sv.n_sub)
        if mine_by_frame is not None:
            mine = mine_by_frame[s][i]
        else:
            mine = {int(c['keyId'][3:]) - 21 for c in contacts[s] if c['phases']['press'][0] - .02 <= t <= c['phases']['release'][1] + .02}
        pts = np.vstack((sph, pads))
        keys = np.array([k for k in kb.near(pts[:, 0].min() - .012, pts[:, 0].max() + .012) if k not in mine], dtype=int)
        res = np.zeros((6, 3))
        if len(keys):
            ang = sch.angles(keys, t)
            ds = kb.signed_distance(sph, sv.sph_r, keys, ang).min(1)
            dp = kb.signed_distance(pads, np.zeros(len(pads)), keys, ang).min(1)
            for part, d in ((part_s, ds), (part_p, dp)):
                np.maximum.at(res[:, 0], part, np.maximum(0.0, -d))
        o = 'R' if s == 'L' else 'L'
        hh = np.maximum(0.0, -(np.linalg.norm(sph[:, None] - geo[o][3][None], axis=-1) - sv.sph_r[:, None] - solvers[o].sph_r[None]).min(1))
        np.maximum.at(res[:, 1], part_s, hh)
        for a_i, b_i in sv.ff_idx:
            ff_pen = np.maximum(0.0, -(np.linalg.norm(sph[a_i, None] - sph[b_i], axis=-1) - sv.sph_r[a_i, None] - sv.sph_r[b_i]))
            np.maximum.at(res[:, 2], part_s[a_i], ff_pen.max(1))
            np.maximum.at(res[:, 2], part_s[b_i], ff_pen.max(0))
        out[s] = res
    return out


def _collisions_batch_gpu(solvers, kb, sch, poses, frame_idx, mine_by_frame, chunk=1024):
    """Batched CUDA equivalent of _collisions() across frame_idx -> {side: (len(frame_idx), 6, 3)} in metres."""
    import torch
    from gpu_refine import TorchHand, _box_sd

    dev = torch.device('cuda')
    n_idx = len(frame_idx)
    sides = list(poses.keys())
    out = {s: np.zeros((n_idx, 6, 3), dtype=float) for s in sides}
    if n_idx == 0:
        return out

    if hasattr(sch, 'values') and hasattr(sch, 'columns'):
        ang_88 = np.zeros((n_idx, 88), dtype=np.float32)
        cols_k = list(sch.columns.keys())
        vals_k = [sch.columns[k] for k in cols_k]
        ang_88[:, cols_k] = sch.values[frame_idx][:, vals_k]
    else:
        ang_88 = np.asarray([sch.angles(np.arange(88), sch.times[fi]) for fi in frame_idx], dtype=np.float32)

    prep = {}
    for s in sides:
        sv = solvers[s]
        th = TorchHand(sv, dev)
        max_sub = max(sv.n_sub)
        sub_pad = np.zeros((5, max_sub, 3), dtype=np.float32)
        valid_flat = []
        for fi in range(5):
            nf_ = sv.n_sub[fi]
            sub_pad[fi, :nf_] = sv.tip_sub[fi]
            valid_flat.extend(fi * max_sub + np.arange(nf_))
        part_s = np.where(sv.sph_f < 0, 5, sv.sph_f)
        part_p = np.repeat(np.arange(5), sv.n_sub)
        part_all = np.concatenate([part_s, part_p])
        rad_all = np.r_[sv.sph_r, np.zeros(len(part_p), dtype=np.float32)].astype(np.float32)
        ff_pairs = [
            (
                torch.as_tensor(a_i, dtype=torch.long, device=dev),
                torch.as_tensor(b_i, dtype=torch.long, device=dev),
                int(part_s[a_i[0]]),
                int(part_s[b_i[0]]),
            )
            for a_i, b_i in sv.ff_idx
            if len(a_i) and len(b_i)
        ]
        prep[s] = dict(
            sv=sv, th=th,
            sub_pad=torch.as_tensor(sub_pad, dtype=torch.float32, device=dev),
            valid_idx=torch.as_tensor(valid_flat, dtype=torch.long, device=dev),
            rad_t=torch.as_tensor(rad_all, dtype=torch.float32, device=dev),
            part_masks=[torch.as_tensor(part_all == p, dtype=torch.bool, device=dev) for p in range(6)],
            sph_masks=[torch.as_tensor(part_s == p, dtype=torch.bool, device=dev) for p in range(6)],
            ff_pairs=ff_pairs,
        )

    T32 = lambda a: torch.as_tensor(np.asarray(a, np.float32), dtype=torch.float32, device=dev)
    TB = lambda a: torch.as_tensor(np.asarray(a, bool), dtype=torch.bool, device=dev)

    with torch.no_grad():
        for c0 in range(0, n_idx, chunk):
            c1 = min(n_idx, c0 + chunk)
            B = c1 - c0
            f_sub = frame_idx[c0:c1]
            ang_c = ang_88[c0:c1]
            sph_c = {}
            for s in sides:
                pr = prep[s]
                X_t = T32(poses[s][f_sub])
                _, _, _, _, R, P = pr['th'].fk(X_t)
                R2, P2 = R[:, :, 2], P[:, :, 2]
                sub_pts = (P2[:, :, None] + torch.matmul(pr['sub_pad'], R2.transpose(-1, -2))).reshape(B, -1, 3)[:, pr['valid_idx']]
                # Rebuild spheres cleanly via TorchHand.geometry (note geometry returns (sph, tips, sub) with strided sub; we reuse sph only)
                sph_s, _, _ = pr['th'].geometry(X_t, need_tips=False)
                sph_c[s] = sph_s
                for a_t, b_t, fa, fb in pr['ff_pairs']:
                    ff_gap = (sph_s[:, a_t, None] - sph_s[:, None, b_t]).norm(dim=-1) - pr['th'].r[a_t][None, :, None] - pr['th'].r[b_t][None, None, :]
                    ff_pen = torch.clamp(-ff_gap.amin(dim=(1, 2)), min=0.0).cpu().numpy()
                    out[s][c0:c1, fa, 2] = np.maximum(out[s][c0:c1, fa, 2], ff_pen)
                    out[s][c0:c1, fb, 2] = np.maximum(out[s][c0:c1, fb, 2], ff_pen)
                pts_s = torch.cat([sph_s, sub_pts], dim=1)

                xlo = pts_s[..., 0].min(1).values.cpu().numpy()
                xhi = pts_s[..., 0].max(1).values.cpu().numpy()
                near = []
                for bi in range(B):
                    fi = int(f_sub[bi])
                    mine = mine_by_frame[s][fi]
                    near.append([k for k in kb.near(xlo[bi] - .012, xhi[bi] + .012) if k not in mine])
                K = max((len(nk) for nk in near), default=0)
                if K > 0:
                    kidx = np.zeros((B, K), int)
                    valid = np.zeros((B, K), bool)
                    for bi, nk in enumerate(near):
                        if nk:
                            kidx[bi, :len(nk)] = nk
                            valid[bi, :len(nk)] = True
                    R_k, o_k = kb.frames(kidx.ravel(), np.take_along_axis(ang_c, kidx, 1).ravel())
                    R_t = T32(R_k).reshape(B, K, 3, 3)
                    o_t = T32(o_k).reshape(B, K, 3)
                    pc_t, ph_t, pt_t = T32(kb.prim_c[kidx]), T32(kb.prim_h[kidx]), T32(kb.prim_top[kidx])
                    local = torch.einsum('nkqa,nkab->nkqb', pts_s[:, None] - o_t[:, :, None], R_t)
                    sd = torch.minimum(
                        _box_sd(local, pc_t[:, :, None, 0], ph_t[:, :, None, 0], pt_t[:, :, None, 0]),
                        _box_sd(local, pc_t[:, :, None, 1], ph_t[:, :, None, 1], pt_t[:, :, None, 1]),
                    ).transpose(1, 2) - pr['rad_t'][None, :, None]
                    pen_q = torch.relu(-sd).masked_fill(~TB(valid)[:, None, :], 0.0).amax(dim=-1)
                    for p_i in range(6):
                        m_p = pr['part_masks'][p_i]
                        if m_p.any():
                            out[s][c0:c1, p_i, 0] = pen_q[:, m_p].amax(dim=1).cpu().numpy()

            if 'L' in sph_c and 'R' in sph_c:
                dd_hh = torch.cdist(sph_c['L'], sph_c['R']) - prep['L']['th'].r[None, :, None] - prep['R']['th'].r[None, None, :]
                hh_by = {'L': torch.clamp(-dd_hh.amin(dim=2), min=0.0), 'R': torch.clamp(-dd_hh.amin(dim=1), min=0.0)}
                for s in ('L', 'R'):
                    hh = hh_by[s]
                    for p_i in range(6):
                        m_s = prep[s]['sph_masks'][p_i]
                        if m_s.any():
                            out[s][c0:c1, p_i, 1] = hh[:, m_s].amax(dim=1).cpu().numpy()
    return out


def _build_mine_by_frame(contacts, sides, times, tight=False):
    n_frames = len(times)
    mine_by_frame = {s: [set() for _ in range(n_frames)] for s in sides}
    for s in sides:
        for c in contacts[s]:
            ki = int(c['keyId'][3:]) - 21
            p = c['phases']
            if tight:
                a = max(0, int(times.searchsorted(p['press'][0], side='left')))
                b = min(n_frames, int(times.searchsorted(p['hold'][1], side='right')))
            else:
                a = max(0, int(times.searchsorted(p['press'][0] - .02, side='left')))
                b = min(n_frames, int(times.searchsorted(p['release'][1] + .02, side='right')))
            for fi in range(a, b):
                mine_by_frame[s][fi].add(ki)
    return mine_by_frame


def _summarize_pen_mm(arr):
    if len(arr) == 0:
        return {'maxMm': 0.0, 'p95Mm': 0.0, 'p99Mm': 0.0, 'framesGt0Mm': 0, 'framesOver1Mm': 0, 'framesOver2Mm': 0, 'framesOver3Mm': 0}
    return {
        'maxMm': round(float(arr.max()), 4),
        'p95Mm': round(float(np.percentile(arr, 95)), 4),
        'p99Mm': round(float(np.percentile(arr, 99)), 4),
        'framesGt0Mm': int((arr > 1e-6).sum()),
        'framesOver1Mm': int((arr > 1.0).sum()),
        'framesOver2Mm': int((arr > 2.0).sum()),
        'framesOver3Mm': int((arr > 3.0).sum()),
    }


def _resolve_use_gpu(use_gpu=None):
    if use_gpu is not None:
        return bool(use_gpu)
    if os.environ.get('TRAVEL_CPU_GUARD') == '1':
        return False
    try:
        import torch
        return bool(torch.cuda.is_available())
    except ImportError:
        return False


def measure_penetration(m, poses, solvers, sch, kb, *, tight_mine=True, mine_by_frame=None, use_gpu=None):
    """Measure absolute proxy penetration (mm) across ALL frames, separate from incremental guard thresholds.

    With tight_mine=True (default), only active press..hold keys are exempted so approach/release plunges
    into a finger's own rising key are counted under `key` (and `all`).
    """
    times = sch.times
    n_frames = len(times)
    sides = list(poses.keys())
    contacts = {s: [c for c in m['contacts'] if c['hand'] == s] for s in sides}
    if mine_by_frame is None:
        mine_by_frame = _build_mine_by_frame(contacts, sides, times, tight=tight_mine)
    if n_frames == 0:
        z = _summarize_pen_mm(np.empty(0, dtype=float))
        return {'frames': 0, 'tightMine': bool(tight_mine), 'all': z, 'key': dict(z), 'hand': dict(z), 'finger': dict(z)}
    per_frame = np.zeros((n_frames, 3), dtype=float)
    if _resolve_use_gpu(use_gpu):
        res_gpu = _collisions_batch_gpu(solvers, kb, sch, poses, np.arange(n_frames, dtype=int), mine_by_frame)
        for s in sides:
            per_frame = np.maximum(per_frame, res_gpu[s].max(axis=1))
    else:
        for i in range(n_frames):
            res_i = _collisions(solvers, kb, sch, contacts, poses, i, mine_by_frame)
            for s in sides:
                per_frame[i] = np.maximum(per_frame[i], res_i[s].max(axis=0))
    mm = per_frame * 1000.0
    return {
        'frames': int(n_frames),
        'tightMine': bool(tight_mine),
        'all': _summarize_pen_mm(mm.max(axis=1)),
        'key': _summarize_pen_mm(mm[:, 0]),
        'hand': _summarize_pen_mm(mm[:, 1]),
        'finger': _summarize_pen_mm(mm[:, 2]),
    }


def guard_collisions(m, before, poses, solvers, sch, kb, tol=3e-4, allow=1.5e-3, rounds=4, details=None):
    """Undo, smoothly, any edit that pushes a finger (or the palm and arm) deeper into a key or into the other hand than
    the original take did, beyond a touch of `allow`. Only the offending finger's joints are put back; the arm and wrist
    only when the palm itself collides. (Fur Elise 112, 2026-11-20: undoing whole poses kept collisions at the original
    level but threw away most of the calming.) -> frames where something was put back (w > 0.5).
    If a dict `details` is provided, populates separate incremental collision counts, reverted/blended frame counts,
    and absolute before/after penetration statistics (max, P95, P99, and frames over 0/1/2/3 mm)."""
    dt = m['step']
    times = sch.times
    n_frames = len(times)
    contacts = {s: [c for c in m['contacts'] if c['hand'] == s] for s in poses}
    tight_mine = motion_profile.PLAY_V3
    mine_by_frame = _build_mine_by_frame(contacts, poses.keys(), times, tight=tight_mine)
    changed_mask = np.any([
        (np.max(np.abs(poses[s][:, :3] - before[s][:, :3]), axis=1) > 1e-4)
        | (np.max(np.abs(poses[s][:, 3:] - before[s][:, 3:]), axis=1) > 1.5e-3)
        for s in poses
    ], axis=0)
    wrist_changed = {
        s: (np.max(np.abs(poses[s][:, :3] - before[s][:, :3]), axis=1) > 1e-4)
           | (np.max(np.abs(poses[s][:, 3:8] - before[s][:, 3:8]), axis=1) > 1.5e-3)
        for s in poses
    }
    allow_vec = np.array([allow, min(allow, 5e-4), allow], dtype=float)
    use_gpu = _resolve_use_gpu()
    allow_meta = {
        'key': round(float(allow_vec[0]) * 1000.0, 4),
        'hand': round(float(allow_vec[1]) * 1000.0, 4),
        'finger': round(float(allow_vec[2]) * 1000.0, 4),
    }
    abs_baseline = measure_penetration(m, before, solvers, sch, kb, tight_mine=tight_mine, mine_by_frame=mine_by_frame, use_gpu=use_gpu) if details is not None else None
    changed = np.flatnonzero(changed_mask)
    if len(changed) == 0:
        if details is not None:
            details.clear()
            details.update({
                'collisionFrames': 0,
                'incrementalCollisionFrames': 0,
                'collisionFramesByKind': {'key': 0, 'hand': 0, 'finger': 0},
                'incrementalTolMm': round(float(tol) * 1000.0, 4),
                'incrementalAllowMm': allow_meta,
                'revertedFrames': 0,
                'blendedFrames': 0,
                'residualCollisionFrames': 0,
                'absoluteBaseline': abs_baseline,
                'absoluteBefore': abs_baseline,
                'absoluteAfter': abs_baseline,
            })
        return 0
    abs_before = measure_penetration(m, poses, solvers, sch, kb, tight_mine=tight_mine, mine_by_frame=mine_by_frame, use_gpu=use_gpu) if details is not None else None
    pos_map = {int(fi): idx for idx, fi in enumerate(changed)}
    if use_gpu:
        base_gpu = _collisions_batch_gpu(solvers, kb, sch, before, changed, mine_by_frame)
    else:
        base = {i: _collisions(solvers, kb, sch, contacts, before, i, mine_by_frame) for i in changed}
    touched = set()
    blended = set()
    raw_coll = set()
    raw_by_kind = {'key': set(), 'hand': set(), 'finger': set()}
    active = changed
    last_had_bad = False
    for rd in range(rounds):
        if len(active) == 0:
            break
        bad = {s: np.zeros((n_frames, 6), dtype=bool) for s in poses}
        bad_hh = {s: np.zeros(n_frames, dtype=bool) for s in poses}
        if use_gpu:
            now_gpu = _collisions_batch_gpu(solvers, kb, sch, poses, active, mine_by_frame)
            a_pos = np.array([pos_map[int(fi)] for fi in active], dtype=int)
            for s in poses:
                thr = np.maximum(base_gpu[s][a_pos] + tol, allow_vec[None, None, :])
                diff_b = now_gpu[s] > thr
                bad[s][active] = diff_b.any(axis=-1)
                bad_hh[s][active] = diff_b[:, :, 1].any(axis=-1)
                raw_coll.update(active[diff_b.any(axis=(1, 2))].tolist())
                for ki, kname in enumerate(('key', 'hand', 'finger')):
                    raw_by_kind[kname].update(active[diff_b[:, :, ki].any(axis=1)].tolist())
        else:
            for i in active:
                now = _collisions(solvers, kb, sch, contacts, poses, i, mine_by_frame)
                for s in poses:
                    thr = np.maximum(base[i][s] + tol, allow_vec[None, :])
                    diff_b = now[s] > thr
                    bad[s][i] = diff_b.any(axis=1)
                    bad_hh[s][i] = diff_b[:, 1].any()
                    if diff_b.any():
                        raw_coll.add(int(i))
                        for ki, kname in enumerate(('key', 'hand', 'finger')):
                            if diff_b[:, ki].any():
                                raw_by_kind[kname].add(int(i))
        last_had_bad = any(b.any() for b in bad.values())
        if not last_had_bad:
            break
        mod_mask = np.zeros(n_frames, dtype=bool)
        hh_any = np.any(list(bad_hh.values()), axis=0)
        for s in poses:
            wrist_bad = bad[s][:, 5] | (hh_any & wrist_changed[s])
            if rd >= 1:
                wrist_bad = wrist_bad | (bad[s][:, :5].any(axis=1) & wrist_changed[s])
            for part in range(6):
                b = wrist_bad if part == 5 else bad[s][:, part]
                if not b.any():
                    continue
                if motion_profile.LOOKAHEAD or SLOT_SAFE:
                    # A boolean Gaussian blur drops fractional weights to zero, snapping a finger back for one frame.
                    # Ease smoothly by distance to the nearest collision so a cluster shares one envelope.
                    duration = WRIST_EASE_S if SMOOTH_EXP and part == 5 else FINGER_GUARD_EASE_S
                    u = np.maximum(0., 1. - distance_transform_edt(~b) * (dt / duration))
                    w = u * u * (3 - 2 * u)
                else:
                    # Preserve the November collision mask, including its boolean filtering.
                    width, sigma = (.12, .06) if SMOOTH_EXP and part == 5 else (.05, .025)
                    neighborhood = maximum_filter1d(b, int(width / dt) | 1)
                    w = np.maximum(np.clip(gaussian_filter1d(neighborhood, sigma / dt) * 2.5, 0, 1), b)
                cols = list(range(8)) if part == 5 else FINGER_COLS[part]
                affected = w > 0
                rows = np.ix_(affected, cols)
                original = before[s][rows]
                poses[s][rows] = original + (poses[s][rows] - original) * (1 - w[affected, None])
                mod_mask |= affected
                blended.update(np.flatnonzero(affected).tolist())
                touched.update(np.flatnonzero(w > 0.5).tolist())
        active = np.flatnonzero(mod_mask & changed_mask)
    if details is not None:
        residual = set()
        if last_had_bad and len(active) > 0:
            if use_gpu:
                now_gpu = _collisions_batch_gpu(solvers, kb, sch, poses, active, mine_by_frame)
                a_pos = np.array([pos_map[int(fi)] for fi in active], dtype=int)
                for s in poses:
                    thr = np.maximum(base_gpu[s][a_pos] + tol, allow_vec[None, None, :])
                    residual.update(active[(now_gpu[s] > thr).any(axis=(1, 2))].tolist())
            else:
                for i in active:
                    now = _collisions(solvers, kb, sch, contacts, poses, i, mine_by_frame)
                    for s in poses:
                        thr = np.maximum(base[i][s] + tol, allow_vec[None, :])
                        if (now[s] > thr).any():
                            residual.add(int(i))
        abs_after = measure_penetration(m, poses, solvers, sch, kb, tight_mine=tight_mine, mine_by_frame=mine_by_frame, use_gpu=use_gpu)
        details.clear()
        details.update({
            'collisionFrames': len(raw_coll),
            'incrementalCollisionFrames': len(raw_coll),
            'collisionFramesByKind': {k: len(v) for k, v in raw_by_kind.items()},
            'incrementalTolMm': round(float(tol) * 1000.0, 4),
            'incrementalAllowMm': allow_meta,
            'revertedFrames': len(touched),
            'blendedFrames': len(blended),
            'residualCollisionFrames': len(residual),
            'absoluteBaseline': abs_baseline,
            'absoluteBefore': abs_before,
            'absoluteAfter': abs_after,
        })
    return len(touched)
