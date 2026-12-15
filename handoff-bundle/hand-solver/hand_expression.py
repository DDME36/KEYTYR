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
    dy = np.clip(wrist, -.002, .003) * air
    x[:, 1] += np.clip(dy, np.minimum(0., solver.lo[1]-x[:, 1]), np.maximum(0., solver.hi[1]-x[:, 1]))
    droll = np.clip(gaussian_filter1d(wrist_roll, .045/dt), -np.deg2rad(2.8), np.deg2rad(2.8)) * air
    x[:, 5] += np.clip(droll, np.minimum(0., solver.lo[5]-x[:, 5]), np.maximum(0., solver.hi[5]-x[:, 5]))
    dflex = np.clip(gaussian_filter1d(wrist_flex, .045/dt), -np.deg2rad(3.2), np.deg2rad(3.2)) * air
    x[:, 6] += np.clip(dflex, np.minimum(0., solver.lo[6]-x[:, 6]), np.maximum(0., solver.hi[6]-x[:, 6]))


def apply_expression(motion, poses, solvers, sch, kb, style=None):
    """Shape a pristine solved take in place, before its final quaternion bake."""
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
