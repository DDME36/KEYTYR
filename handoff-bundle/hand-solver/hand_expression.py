"""Contact-preserving phrasing for solved piano takes. Units: metres and seconds.

Apply after contact polish, before exporting bone quaternions. MIDI, key tracks,
press timing and the pose of every supporting finger stay with the solver.
"""
import motion_profile

import numpy as np
from scipy.ndimage import gaussian_filter1d

from travel_shape import FINGER_COLS, _plan_approach, guard_collisions


# Lift above the key (soft, accent), anticipation, neighbour response, wrist gain.
TOUCH = {
    'natural': (.003, .011, .28, 1., 1.),
    'soft': (.002, .006, .32, 1.1, .65),
    'expressive': (.003, .016, .31, 1.2, 1.35),
    'virtuoso': (.002, .008, .24, .7, .75),
    'dramatic': (.004, .020, .32, 1.3, 1.65),
}


def _ease(u):
    u = np.clip(u, 0., 1.)
    return u * u * (3 - 2 * u)


def _phrasing(events):
    """Group by onset, preserving the soft/loud ordering within chords.

    For nearly fixed-velocity tracks, use space before a chord, duration and
    phrase starts as a modest visual accent. No synthesized MIDI velocities.
    """
    groups = []
    for e in sorted(events, key=lambda e: e['on']):
        if not groups or e['on'] - groups[-1][0]['on'] > .035:
            groups.append([])
        groups[-1].append(e)
    if not groups:
        return
    low, high = np.percentile([e['v'] for e in events], [15, 90])
    dynamic = _ease((high - low) / .24)
    for i, group in enumerate(groups):
        t = group[0]['on']
        gap = t - groups[i-1][0]['on'] if i else .65
        step = groups[i+1][0]['on'] - t if i+1 < len(groups) else .55
        for e in group:
            duration = e['off'] - e['on']
            legato = _ease((duration / max(.035, step) - .55) / .40)
            space = _ease((gap - .08) / .40)
            relative = np.clip((e['v'] - low) / max(.10, high - low), 0, 1)
            accent = .20 * space + .065 * min(2, len(group)-1) + .08 * (1-legato)
            energy = .64 * e['v'] + .36 * dynamic * relative + (1 - .8 * dynamic) * accent
            yield e, float(np.clip(energy, 0., 1.)), float(space), float(legato)


def organic_wave(t, seed=0.0, freqs=(0.13, 0.21, 0.34), amps=(0.48, 0.34, 0.18)):
    """Deterministic, slow, non-periodic wave in [-1, 1] for phrase-scale variation."""
    t_arr = np.asarray(t, dtype=float)
    out = np.zeros_like(t_arr, dtype=float)
    for k, (fr, am) in enumerate(zip(freqs, amps)):
        phase = float(seed) * (1.6180339887 * (k + 1)) + 2.3999632297 * k
        out = out + am * np.sin(2.0 * np.pi * fr * t_arr + phase)
    norm = sum(abs(a) for a in amps) or 1.0
    return np.clip(out / norm, -1.0, 1.0)


def hand_seed(events, side):
    """Stable deterministic phase seed in [0, 100) derived from a hand's notes."""
    acc = 17.3 if side == 'L' else 53.9
    for i, e in enumerate(sorted(events, key=lambda ev: (ev['on'], ev.get('key', 0)))[:24]):
        acc += (i + 1) * (0.37 * float(e.get('key', 40)) + 1.13 * float(e['on']))
    return float(acc % 100.0)


def note_phrasing(events):
    """Return (by_id, dynamic) using _phrasing plus relative energy, spacing, and chord rank.

    Works on both expressive and flat-velocity MIDIs without synthesizing MIDI velocities.
    """
    ev_list = sorted(events, key=lambda e: (e['on'], e.get('key', 0)))
    if not ev_list:
        return {}, 0.0
    low_v, high_v = np.percentile([e['v'] for e in ev_list], [15, 90])
    dynamic = float(_ease((high_v - low_v) / .24))
    groups = []
    for e in ev_list:
        if not groups or e['on'] - groups[-1][0]['on'] > .035:
            groups.append([])
        groups[-1].append(e)
    raw = {e.get('id', id(e)): (en, sp, leg) for e, en, sp, leg in _phrasing(ev_list)}
    all_en = np.array([v[0] for v in raw.values()], dtype=float)
    e_lo, e_hi = np.percentile(all_en, [15, 90])
    e_span = max(0.08, float(e_hi - e_lo))
    by_id = {}
    for gi, grp in enumerate(groups):
        t0 = grp[0]['on']
        t_next = groups[gi + 1][0]['on'] if gi + 1 < len(groups) else t0 + 0.65
        grp_sorted = sorted(grp, key=lambda e: e.get('key', 0))
        glen = len(grp_sorted)
        for ri, e in enumerate(grp_sorted):
            eid = e.get('id', id(e))
            en, sp, leg = raw[eid]
            dur = max(0.02, float(e['off'] - e['on']))
            gap_next = max(0.0, float(t_next - e['off']))
            by_id[eid] = {
                'energy': en,
                'e_rel': float(np.clip((en - e_lo) / e_span, 0.0, 1.0)),
                'space': sp,
                'space_next': float(_ease((gap_next - 0.06) / 0.36)),
                'legato': leg,
                'dur': dur,
                'step_next': max(0.035, float(t_next - t0)),
                'group_idx': gi,
                'group_len': glen,
                'rank_hi': float((ri / (glen - 1)) if glen > 1 else 0.5),
            }
    return by_id, dynamic


def classify_articulation_scores(legato, dur, loud, space, n_strike):
    """Unified continuous articulation scores in [0, 1]: (lyrical, staccato, accent, chord_w, soft_w)."""
    leg = float(np.clip(legato, 0.0, 1.0))
    stac = float(np.clip((0.40 - leg) / 0.40, 0.0, 1.0)) * float(np.clip((0.23 - dur) / 0.14, 0.22, 1.0))
    accent = float(np.clip((loud - 0.52) / 0.48, 0.0, 1.0)) * (0.50 + 0.50 * float(np.clip(space, 0.0, 1.0)))
    chord_w = float(np.clip((n_strike - 1) / 2.0, 0.0, 1.0))
    if n_strike >= 2:
        accent = max(accent, 0.35 * chord_w * (0.45 + 0.55 * loud))
    lyrical = leg * (1.0 - 0.62 * accent) * (1.0 - 0.35 * chord_w)
    soft_w = float(np.clip((0.42 - loud) / 0.42, 0.0, 1.0)) * (1.0 - 0.70 * chord_w)
    return lyrical, stac, accent, chord_w, soft_w


def classify_note_articulation(events, *, vel_soft=0.35, vel_loud=0.85):
    """Shared per-note phrasing + articulation map used by solver.Schedule, own_gen, and gpu_refine in V4.1.

    Returns (by_id, dynamic) where each entry adds lyrical, staccato, accent, chord_w, soft_w, loud.
    Works consistently on both expressive and flat-velocity MIDIs without synthesizing velocities.
    """
    by_id, dynamic = note_phrasing(events)
    if not by_id:
        return by_id, dynamic
    v_by_id = {e.get('id', id(e)): float(e.get('v', e.get('velocity', 0.5))) for e in events}
    for eid, pm in by_id.items():
        v_raw = v_by_id.get(eid, 0.5)
        loud_v = float(np.clip((v_raw - vel_soft) / max(vel_loud - vel_soft, 1e-6), 0.0, 1.0))
        loud = (0.35 * loud_v + 0.65 * pm['e_rel']) if dynamic > 0.25 else pm['e_rel']
        lyr, stac, acc, ch_w, soft_w = classify_articulation_scores(
            pm['legato'], pm['dur'], loud, pm['space'], pm['group_len']
        )
        pm['loud'] = float(loud)
        pm['lyrical'] = float(lyr)
        pm['staccato'] = float(stac)
        pm['accent'] = float(acc)
        pm['chord_w'] = float(ch_w)
        pm['soft_w'] = float(soft_w)
    return by_id, dynamic


def _pad_geometry(solver, poses):
    """Pad positions, lowest skin samples and per-finger translation Jacobians.

    Perturb the same DOF of all five independent chains together. Chunk the
    clouds to bound temporary memory on full songs.
    """
    import torch
    from gpu_refine import TorchHand
    dev = torch.device('cuda' if torch.cuda.is_available() else 'cpu')
    hand = TorchHand(solver, dev)
    centres, bottom, jac = [], [], []
    with torch.no_grad():
        for i in range(0, len(poses), 768):
            x = torch.tensor(poses[i:i+768], dtype=torch.float32, device=dev)
            p, R, _ = hand.fit_targets(x)
            cloud = (hand.tips @ R.transpose(-1, -2))
            centres.append(p.cpu().numpy())
            bottom.append((p[..., 1] + cloud[..., 1].amin(-1)
                           - (R @ hand.tip_mean[..., None])[..., 1, 0]).cpu().numpy())
            derivatives = []
            for cols in zip(*FINGER_COLS):
                test = x.clone()
                test[:, list(cols)] += .001
                derivatives.append((hand.fit_targets(test)[0] - p).cpu().numpy() / .001)
            jac.append(np.stack(derivatives, axis=-1))
    return np.concatenate(centres), np.concatenate(bottom), np.concatenate(jac)


def _gesture(x, solver, events, times, dt, kb, style):
    soft, strong, lead, follow, weight = TOUCH[style]
    p, bottom, J = _pad_geometry(solver, x)
    n = len(times)
    free = np.ones((n, 5))
    prep = np.zeros_like(free)
    drive = np.zeros_like(free)
    desired = np.zeros_like(p, dtype=float)
    wrist = np.zeros(n)
    wrist_roll = np.zeros(n)
    wrist_flex = np.zeros(n)
    # Visit upcoming events first so the closest target owns a repeated key.
    for e, energy, space, legato in reversed(list(_phrasing(events))):
        f, k, t, end = e['f'], e['key'], e['touch'], e['off']
        a, b = times.searchsorted([t - lead - .13, end + .16])
        sl = slice(a, b)
        tau = t - times[sl]
        free[sl, f] = np.minimum(free[sl, f], _ease((tau - dt)/.125)
                                 + _ease((times[sl] - end - dt)/.10))
        drive[sl, f] = np.maximum(drive[sl, f], (.45 + .55 * energy)
                                  * _ease((.11 - tau)/.11) * _ease((end + .12 - times[sl])/.12))
        # Aim earlier in open phrases. Don't drag fingers across the board on
        # wide leaps. Thumb crossings have their own path in the first pass.
        dx = kb.rest_pos[k, 0] - p[sl, f, 0]
        reach = _ease((.083 - np.abs(dx)) / .050)
        intent = _ease((lead + .10 - tau) / .17) * reach * (tau > 0)
        prep[sl, f] = np.maximum(prep[sl, f], intent)
        height = bottom[sl, f] - (kb.rest_pos[k, 1] + kb.region_lo[k, 1])
        lift = soft + (strong-soft) * energy**1.5 * (.50 + .50*space) * (1 - .32*legato)
        aim = desired[sl, f]
        blend = intent[:, None]
        aim *= 1 - blend
        gain = .65 if f == 0 else 1.
        aim[:, 0] += gain * intent * np.clip(.62 * dx, -.013, .013)
        aim[:, 1] += gain * intent * np.clip(.90 * (lift-height), -.014, .003)
        # Restrict wrist motion to airborne intervals. Lean into an accent,
        # tilt gently toward the upcoming finger/key, and soften wrist-flex into releases.
        pulse = np.exp(-.5*((tau - .105)/.070)**2)
        wrist[sl] += pulse * weight * (.0035 * energy - .002) * (.45 + .55*space)
        if motion_profile.PLAY_V2:
            wrist_flex[sl] -= pulse * weight * np.deg2rad(2.8 * (energy - 0.35)) * (.35 + .65*space)
            rel_pulse = np.exp(-.5*((times[sl] - (end + .065))/.060)**2)
            wrist_flex[sl] += rel_pulse * weight * np.deg2rad(2.2 * (.4 + .6*energy)) * (1 - .7*legato)
            wrist_roll[sl] -= pulse * weight * np.deg2rad(2.4) * np.clip(dx / .045, -1., 1.) * (.35 + .65*space)

    # A relaxed ring finger follows the middle and little fingers more than
    # the index does. Release this pull when spreading or preparing to strike.
    span = np.abs(p[:, 4, 0] - p[:, 0, 0])
    gathered = _ease((.175 - span) / .065)
    neighbours = np.array([[0, .25, 0, 0], [.20, 0, .42, 0],
                           [0, .55, 0, .45], [0, 0, .55, 0]])
    response = gaussian_filter1d(drive[:, 1:] @ neighbours.T, .034/dt, axis=0)
    desired[:, 1:, 1] -= .006 * follow * response * gathered[:, None] * (1-prep[:, 1:])
    # Damped least squares in pad space. Prefer MCP flexion over curling
    # the distal joint. No changes to thumb roll or wrist joint angles.
    J = J.astype(float)
    mobility = np.array([1., 1., .44, .16])
    JT = np.swapaxes(J, -1, -2) * mobility[:, None]
    step = JT @ np.linalg.solve(J @ JT + .024**2 * np.eye(3), desired[..., None])
    step = gaussian_filter1d(step[..., 0], .055/dt, axis=0) * free[..., None]
    edge = _ease(np.minimum(times-times[0], times[-1]-times) / .10)
    for f, cols in enumerate(FINGER_COLS):
        cols = cols[:4]
        current = x[:, cols]
        tentative = current + step[:, f] * edge[:, None]
        movable = (free[:, f] > 0) & (edge > 0) & (np.abs(step[:, f]).max(axis=1) > 1e-6)
        planned = _plan_approach(tentative, movable, dt, np.deg2rad(7), True)
        delta = np.clip(planned-current, -np.deg2rad(8), np.deg2rad(8))
        x[:, cols] += np.clip(delta, np.minimum(0., solver.lo[cols] - current),
                              np.maximum(0., solver.hi[cols] - current))
    air = free.min(axis=1) * edge
    if motion_profile.CONTACT_AWARE_V3:
        air = air * air
    dy = np.clip(wrist, -.002, .003) * air
    x[:, 1] += np.clip(dy, np.minimum(0., solver.lo[1]-x[:, 1]), np.maximum(0., solver.hi[1]-x[:, 1]))
    if motion_profile.PLAY_V2:
        droll = np.clip(gaussian_filter1d(wrist_roll, .045/dt), -np.deg2rad(2.8), np.deg2rad(2.8)) * air
        x[:, 5] += np.clip(droll, np.minimum(0., solver.lo[5]-x[:, 5]), np.maximum(0., solver.hi[5]-x[:, 5]))
        dflex = np.clip(gaussian_filter1d(wrist_flex, .045/dt), -np.deg2rad(3.2), np.deg2rad(3.2)) * air
        x[:, 6] += np.clip(dflex, np.minimum(0., solver.lo[6]-x[:, 6]), np.maximum(0., solver.hi[6]-x[:, 6]))


def apply_expression(motion, poses, solvers, sch, kb, style=None):
    """Shape a pristine solved take in place, before its final quaternion bake."""
    if motion_profile.IS_V6:
        req = (style or '').strip().lower()
        if req and req != 'off':
            raise ValueError(f"Engine 'v6' does not support legacy hand_expression touch={style!r}; use 'off'")
        return {'style': 'off', 'skippedForV6': True}
    style = style or motion_profile.touch_style()
    if style == 'off' or len(sch.times) < 3:
        return {'style': 'off'}
    if style not in TOUCH:
        raise ValueError(f'Unknown piano touch: {style}')
    before = {s: x.copy() for s, x in poses.items()}
    for s, x in poses.items():
        events = [dict(e, f=finger-1, v=e.get('velocity', .5))
                  for finger, lane in sch.finger[s].items() for e in lane]
        if events:
            _gesture(x, solvers[s], events, sch.times, motion['step'], kb, style)
    if not all(np.isfinite(x).all() for x in poses.values()):
        raise ValueError('Non-finite hand pose after finger phrasing')
    reverted = guard_collisions(motion, before, poses, solvers, sch, kb, tol=.0001, allow=.00035)
    return {'style': style, 'guardFrames': reverted}
