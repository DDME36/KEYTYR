"""Unified phrase-level full-arm planner: torso -> shoulder -> elbow -> forearm -> wrist.

Moves KEYTYR away from "solve fingers first, then bolt forearm angle on afterwards" by planning
both hands' torso lean/twist, dynamic elbow flare/height, anatomical forearm pronation/supination,
and wrist counter-deviation together BEFORE Stage-1 IK (_fit_chunk) and GPU refinement.

Opt-in via KEYTYR_ARM_PLAN=1 (default '0' keeps baseline v2 bit-identical).
Reuses arm_model.SHOULDER / UPPER_M / FORE_M (no duplicated geometry constants).
"""
from __future__ import annotations

import numpy as np

import arm_model

DEG = np.pi / 180.0
TORSO_SIGMA_S = 0.55
TORSO_FOLLOW_X = 0.52
TORSO_MAX_X_M = 0.22
TORSO_MAX_Z_M = 0.038
TORSO_MAX_Y_M = 0.008
TORSO_MAX_YAW_DEG = 13.0
ARM_YAW_LIM_DEG = 14.0
WDEV_COMP_LIM_DEG = 12.0
MAX_HAND_SLANT_DEG = 2.0
PITCH_DELTA_LIM_DEG = 3.5
ROLL_COUPLE_LIM_DEG = 9.0
SPINE_Z_OFF_M = 0.03


def _gauss(x: np.ndarray, sigma_frames: float) -> np.ndarray:
    arr = np.asarray(x, dtype=float)
    if len(arr) < 3 or sigma_frames < 0.5:
        return arr.copy()
    r = max(1, int(round(3.0 * sigma_frames)))
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma_frames) ** 2)
    k /= k.sum()
    return np.convolve(np.pad(arr, r, mode='edge'), k, 'valid')


def _two_link_elbow(shoulder: np.ndarray, wrist: np.ndarray, pull: np.ndarray) -> np.ndarray:
    """Exact two-link IK per frame with time-varying shoulder (n,3) and elbow-pull (n,3)."""
    v = wrist - shoulder
    d = np.linalg.norm(v, axis=1, keepdims=True)
    u = v / np.maximum(d, 1e-6)
    u_len, f_len = arm_model.UPPER_M, arm_model.FORE_M
    dc = np.clip(d, abs(u_len - f_len) + 1e-4, u_len + f_len - 1e-6)
    a = (u_len ** 2 - f_len ** 2 + dc ** 2) / (2.0 * dc)
    r = np.sqrt(np.clip(u_len ** 2 - a ** 2, 0.0, None))
    p = pull / np.maximum(np.linalg.norm(pull, axis=1, keepdims=True), 1e-9)
    proj = np.sum(u * p, axis=1, keepdims=True)
    perp = p - proj * u
    perp /= np.maximum(np.linalg.norm(perp, axis=1, keepdims=True), 1e-9)
    return shoulder + a * u + r * perp


def _phrase_signals(times: np.ndarray, sch, side: str, vel: dict, SP: dict, dt: float):
    """Build smooth per-frame loudness, chord-width, crossing, and finger-bias signals."""
    nf = len(times)
    loud = np.zeros(nf, dtype=float)
    chord_w = np.zeros(nf, dtype=float)
    cross_w = np.zeros(nf, dtype=float)
    bias_x = np.zeros(nf, dtype=float)
    pin_slot = np.zeros(nf, dtype=float)
    ev = sorted(((e, f) for f in range(1, 6) for e in sch.finger[side][f]), key=lambda a: a[0]['on'])
    if not ev:
        return loud, chord_w, cross_w, bias_x, pin_slot

    # Group near-simultaneous strikes to estimate chord span and voicing weight.
    groups = []
    for e, f in ev:
        v_e = float(vel.get(e['id'], 0.55)) if vel else 0.55
        x_e = float(SP[e['id']][0])
        z_e = float(SP[e['id']][2])
        if groups and e['on'] - groups[-1]['t'] < 0.035:
            g = groups[-1]
            g['vel'] = max(g['vel'], v_e)
            g['xs'].append(x_e)
            g['fs'].append(f)
            g['max_off'] = max(g['max_off'], float(e['off']))
        else:
            groups.append({'t': float(e['on']), 'vel': v_e, 'xs': [x_e], 'fs': [f], 'max_off': float(e['off'])})

        # Flag black-key slot pins so forearm roll calms down instead of twisting inside tight walls.
        is_white = (e['key'] + 21) % 12 not in (1, 3, 6, 8, 10)
        if f in (2, 3, 4) and is_white and z_e < -0.044:
            a, b = np.searchsorted(times, [e['on'] - 0.04, e['off'] + 0.04])
            pin_slot[a:b] = 1.0

    m_dir = -1.0 if side == 'L' else 1.0
    for idx, g in enumerate(groups):
        a, b = np.searchsorted(times, [g['t'] - 0.08, g['max_off'] + 0.12])
        a = max(0, a); b = min(nf, max(a + 1, b))
        loud_v = float(np.clip((g['vel'] - 0.25) / 0.65, 0.0, 1.0))
        loud[a:b] = np.maximum(loud[a:b], loud_v)
        span = (max(g['xs']) - min(g['xs'])) if len(g['xs']) >= 2 else 0.0
        cw = float(np.clip(span / 0.15, 0.0, 1.0)) if len(g['xs']) >= 2 else 0.0
        if len(g['xs']) >= 3:
            cw = max(cw, 0.55)
        chord_w[a:b] = np.maximum(chord_w[a:b], cw)
        # Outer finger bias (-1 = bass/-X, +1 = treble/+X) for chord voicing and weight transfer.
        f_mean = float(np.mean(g['fs']))
        fb = m_dir * float(np.clip((f_mean - 3.0) / 2.0, -1.0, 1.0))
        if len(g['fs']) >= 2:
            # Subtle lean toward the outer melody/bass voice of chords.
            fb = m_dir * 0.45 * float(np.clip(1.0 - span / 0.16, 0.15, 1.0))
        bias_x[a:b] = fb

        if idx > 0:
            gp = groups[idx - 1]
            dt_g = g['t'] - gp['t']
            if 0.04 < dt_g < 0.42:
                f_prev, f_cur = gp['fs'][0], g['fs'][0]
                x_prev, x_cur = gp['xs'][0], g['xs'][0]
                if f_prev != f_cur and len(g['fs']) == 1 and len(gp['fs']) == 1:
                    if (m_dir * (x_cur - x_prev)) * (f_cur - f_prev) < 0:
                        ca, cb = np.searchsorted(times, [gp['t'] - 0.05, g['t'] + 0.08])
                        cross_w[max(0, ca):min(nf, max(ca + 1, cb))] = 1.0

    loud = _gauss(loud, 0.22 / dt)
    chord_w = _gauss(chord_w, 0.24 / dt)
    cross_w = _gauss(cross_w, 0.12 / dt)
    bias_x = _gauss(bias_x, 0.09 / dt)
    pin_slot = _gauss(pin_slot, 0.06 / dt)
    return loud, chord_w, cross_w, bias_x, pin_slot


def plan_arm_chain(times, wrists, sch, vel, SP_by_side, play_pitch_deg=-18.5):
    """Plan coupled torso -> shoulder -> elbow -> forearm -> wrist cues for both hands.

    FK-verified rig signs (rig.Hand.fk):
      +arm_yaw (DOF 3)   -> -fa_tilt_deg (so target yaw = -atan2(wx-ex, -(wz-ez)))
      +arm_pitch (DOF 4) -> +d(wy-ey) (elbow drops; target delta matches wrist-elbow elevation)
      +arm_roll (DOF 5)  -> L lifts thumb/lowers pinky (+X up, -X down); R mirrors (-X up, +X down)
      +wrist_dev (DOF 7) -> +hand_yaw (+9.2 deg per +10 deg wdev; counter-deviates against arm_yaw)
    """
    times = np.asarray(times, dtype=float)
    nf = len(times)
    dt = float(times[1] - times[0]) if nf > 1 else (1.0 / 60.0)
    sides = [s for s in ('L', 'R') if s in wrists]
    if nf < 3 or not sides:
        return {}

    sig = {s: _phrase_signals(times, sch, s, vel, SP_by_side[s], dt) for s in sides}
    neutral_x = 0.5 * (arm_model.SHOULDER['L'][0] + arm_model.SHOULDER['R'][0])
    sh_y = float(arm_model.SHOULDER['L'][1])
    sh_z = float(arm_model.SHOULDER['L'][2])
    mid_x = sum(np.asarray(wrists[s][:, 0], dtype=float) for s in sides) / len(sides)
    spread = np.abs(wrists['L'][:, 0] - wrists['R'][:, 0]) if len(sides) == 2 else np.zeros(nf)
    loud_both = np.max([sig[s][0] for s in sides], axis=0)
    chord_both = np.max([sig[s][1] for s in sides], axis=0)

    sigma_t = TORSO_SIGMA_S / dt
    mid_sm = _gauss(mid_x, sigma_t)
    spread_sm = _gauss(spread, sigma_t)
    energy_sm = _gauss(np.clip(0.65 * loud_both + 0.35 * chord_both, 0.0, 1.0), 0.45 / dt)

    shift_x = np.clip((mid_sm - neutral_x) * TORSO_FOLLOW_X, -TORSO_MAX_X_M, TORSO_MAX_X_M)
    reach_fac = np.clip(
        np.abs(shift_x) / TORSO_MAX_X_M
        + np.clip((spread_sm - 0.55) / 0.45, 0.0, 1.0) * 0.70
        + 0.35 * energy_sm,
        0.0, 1.0,
    )
    shift_z = -TORSO_MAX_Z_M * reach_fac
    # Neutral-to-lifted torso breathing keeps idle fingertips clear of keys.
    shift_y = TORSO_MAX_Y_M * energy_sm
    torso_shift = np.column_stack((shift_x, shift_y, shift_z))

    # Subtle chest twist when hands travel asymmetrically or reach across centre.
    cross_bias = np.zeros(nf, dtype=float)
    if 'L' in wrists:
        cross_bias += np.maximum(0.0, wrists['L'][:, 0] - neutral_x)
    if 'R' in wrists:
        cross_bias += np.minimum(0.0, wrists['R'][:, 0] - neutral_x)
    torso_yaw_rad = np.radians(
        np.clip(_gauss(cross_bias, 0.48 / dt) * 28.0 + (shift_x / TORSO_MAX_X_M) * 4.5, -TORSO_MAX_YAW_DEG, TORSO_MAX_YAW_DEG)
    )
    spine = np.array([neutral_x, sh_y, sh_z + SPINE_Z_OFF_M], dtype=float)

    out = {'_torso_shift': torso_shift, '_torso_yaw_rad': torso_yaw_rad}
    cos_y, sin_y = np.cos(torso_yaw_rad), np.sin(torso_yaw_rad)
    for s in sides:
        loud, chord_w, cross_w, bias_x, pin_slot = sig[s]
        base_sh = np.array(arm_model.SHOULDER[s], dtype=float)
        rel = base_sh - spine
        # Rotate shoulder around +Y spine axis, then translate with seated torso lean.
        rx = cos_y * rel[0] + sin_y * rel[2]
        rz = -sin_y * rel[0] + cos_y * rel[2]
        shoulder = spine[None, :] + torso_shift + np.column_stack((rx, np.full(nf, rel[1]), rz))

        sgn = -1.0 if s == 'L' else 1.0  # -X bass for L, +X treble for R
        # Co-planned forearm weight-transfer roll (radians): leaning toward side bias_x uses roll = -bias_x.
        roll_calm = 1.0 - 0.65 * np.clip(pin_slot, 0.0, 1.0)
        roll_cue = np.radians(np.clip(-bias_x * (4.5 + 5.5 * loud) * roll_calm, -ROLL_COUPLE_LIM_DEG, ROLL_COUPLE_LIM_DEG))
        # Pronation (leaning toward thumb) slightly abducts/lifts the elbow outward.
        pronation_w = np.clip(-sgn * roll_cue / np.radians(10.0), 0.0, 1.0)

        out_dir = -1.0 if s == 'L' else 1.0
        # Moderate elbow flare reduces ulnar-cap saturation while keeping natural shoulder-elbow lines.
        pull_out = 0.18 + 0.11 * loud + 0.08 * chord_w + 0.10 * cross_w + 0.04 * pronation_w
        pull_fwd = 0.10 - 0.09 * loud - 0.06 * chord_w - 0.08 * cross_w
        pull_down = -1.0 + 0.10 * loud + 0.06 * chord_w
        pull = np.column_stack((out_dir * pull_out, pull_down, pull_fwd))

        w_xyz = np.asarray(wrists[s], dtype=float)
        elbow = _two_link_elbow(shoulder, w_xyz, pull)

        fa = w_xyz - elbow
        horiz = np.maximum(np.hypot(fa[:, 0], fa[:, 2]), 1e-4)
        # Stage-1 forearm yaw points toward dynamic elbow while keeping excess hand slant <= 6 deg over keys.
        # (Stage-3 forearm_pass still uses the full dynamic elbow(t) target without moving fingertips.)
        fa_tilt_deg = np.degrees(np.arctan2(fa[:, 0], -fa[:, 2]))
        yaw_cap = min(ARM_YAW_LIM_DEG, WDEV_COMP_LIM_DEG + MAX_HAND_SLANT_DEG)
        arm_yaw_rad = np.radians(np.clip(-fa_tilt_deg, -yaw_cap, yaw_cap))
        wdev_comp_rad = np.clip(-arm_yaw_rad, -np.radians(WDEV_COMP_LIM_DEG), np.radians(WDEV_COMP_LIM_DEG))

        # Dynamic forearm pitch tracks wrist-above-elbow elevation relative to neutral posture.
        elev_deg = np.degrees(np.arctan2(fa[:, 1], horiz))
        elev_base = float(np.median(elev_deg))
        pitch_delta_deg = np.clip(elev_deg - elev_base, -PITCH_DELTA_LIM_DEG, PITCH_DELTA_LIM_DEG)
        arm_pitch_rad = np.radians(play_pitch_deg + pitch_delta_deg)

        out[s] = {
            'shoulder': shoulder,
            'elbow': elbow,
            'arm_yaw': arm_yaw_rad,
            'arm_pitch': arm_pitch_rad,
            'wdev_comp': wdev_comp_rad,
            'roll_cue': roll_cue,
            'elbow_flare': pull_out,
            'fa_tilt_deg': fa_tilt_deg,
            'stats': {
                'elbowTravelCm': round(float(np.linalg.norm(np.diff(elbow, axis=0), axis=1).sum() * 100.0), 1),
                'elbowFlareMax': round(float(pull_out.max()), 3),
                'forearmTiltP5_50_95': [round(float(np.percentile(fa_tilt_deg, q)), 1) for q in (5, 50, 95)],
                'rollCueRangeDeg': [round(float(np.degrees(roll_cue.min())), 1), round(float(np.degrees(roll_cue.max())), 1)],
            },
        }
    return out


def pack_metadata(times: np.ndarray, chain: dict, target_hz: float = 15.0) -> dict:
    """Pack compact 15 Hz arm-chain trajectories + summary for Studio debug or future full-arm rigs."""
    if not chain or '_torso_shift' not in chain:
        return {}
    nf = len(times)
    dt = float(times[1] - times[0]) if nf > 1 else (1.0 / 60.0)
    stride = max(1, int(round((1.0 / target_hz) / dt)))
    idx = np.arange(0, nf, stride)
    if idx[-1] != nf - 1:
        idx = np.append(idx, nf - 1)
    ts = chain['_torso_shift']
    ty = chain['_torso_yaw_rad']
    meta = {
        'enabled': True,
        'sampleHz': round(1.0 / (dt * stride), 2),
        'torsoSwayMaxCm': round(float(np.abs(ts[:, 0]).max() * 100.0), 1),
        'torsoLeanZMaxCm': round(float(np.abs(ts[:, 2]).max() * 100.0), 1),
        'torsoYawMaxDeg': round(float(np.degrees(np.abs(ty).max())), 2),
        'frames': idx.tolist(),
        'torsoShiftM': np.round(ts[idx], 4).tolist(),
        'torsoYawDeg': np.round(np.degrees(ty[idx]), 2).tolist(),
        'hands': {},
    }
    for s in ('L', 'R'):
        if s not in chain:
            continue
        meta['hands'][s] = {
            **chain[s]['stats'],
            'shoulderM': np.round(chain[s]['shoulder'][idx], 4).tolist(),
            'elbowM': np.round(chain[s]['elbow'][idx], 4).tolist(),
        }
    return meta


def unpack_elbow(motion: dict, side: str, nf: int) -> tuple[np.ndarray | None, np.ndarray | None]:
    """Resample stored 15 Hz armChain elbow & torsoShift back to nf frames at motion['step']."""
    ac = motion.get('metadata', {}).get('armChain')
    if not ac or not ac.get('enabled'):
        return None, None
    frames = np.asarray(ac.get('frames', []), dtype=float)
    if len(frames) < 2:
        return None, None
    x_all = np.arange(nf, dtype=float)
    ts_s = np.asarray(ac['torsoShiftM'], dtype=float)
    ts = np.column_stack([np.interp(x_all, frames, ts_s[:, c]) for c in range(3)])
    hs = ac.get('hands', {}).get(side)
    if not hs or 'elbowM' not in hs:
        return ts, None
    el_s = np.asarray(hs['elbowM'], dtype=float)
    el = np.column_stack([np.interp(x_all, frames, el_s[:, c]) for c in range(3)])
    return ts, el
