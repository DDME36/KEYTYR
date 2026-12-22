"""Rest pose: what a hand does while it has nothing to play.

Before its first note, after its last note, and in gaps:
  - Short gaps (SOFT_GAP_S .. MIN_GAP_S): soft hover-relax (partial pullback and wrist/finger release).
  - Long gaps (>= MIN_GAP_S), lead-in and tail: full rest with relaxed wrist drop, gentle inward forearm roll,
    relaxed thumb, asymmetric breathing, left/right & finger-cascade phase offsets, overlapping wrist-before-finger
    timing, and subtle sympathetic sway toward the playing hand.

A post pass on the final DOFs: it only changes frames of a hand outside that hand's own notes
(approach .. release, plus MARGIN_S), so note timing and key contact stay bit-identical to the solver.

Flags in KEYTYR_EXP:
  - norestpose: disable this pass completely.
  - restv1: restore the earlier subtle rest pose (4.0 s threshold, 1.2 mm breath, no wrist/thumb angles).
"""
import numpy as np

import motion_profile

RESTPOSE = motion_profile.RESTPOSE
REST_V2 = motion_profile.REST_V2
REST_V5 = motion_profile.REST_V5

LEAD_IN_S = 2.5          # own_gen: at least this much time before the first note (frames start at a negative time)
TIP_CLEAR_M = 0.004      # resting fingertips stay at least this far above the white key tops
BLK_KEY_Z_M = -0.040     # front edge of the black-key zone (+Z toward player)
BLK_CLEAR_M = 0.0165     # 12.5 mm black key top + 4.0 mm clearance (V2)
BLK_CLEAR_V5_M = 0.0136  # V5: allow poised resting fingertips to drape gently near black-key crown (+1.1 mm)
SOFT_GAP_S = 1.5         # short gaps inside the song get a partial soft hover-relax (v2)
SOFT_GAP_V5_S = 1.15     # V5: mid-song poised hover starts cleanly on shorter musical breaths too
MIN_GAP_S = 4.0          # full rest gap threshold (v2)
MARGIN_S = 0.25          # untouched time after a release and before an approach
SETTLE_S = 0.9           # easing into the full rest pose after a release
RETURN_S = 1.1           # easing back before the next approach
SOFT_SETTLE_S = 0.55     # faster easing inside short hover-relax gaps
SOFT_RETURN_S = 0.65
FINGER_LAG_S = 0.11      # overlapping action: fingers follow the wrist slightly into rest

BACK_M = 0.072 if REST_V2 else 0.055
UP_M = -0.008 if REST_V2 else 0.010
ARC_M = 0.014 if REST_V2 else 0.010

# Natural asymmetric breathing (shared period for one pianist, phase-offset between hands and across fingers).
BREATH_S = 4.4 if REST_V2 else 4.2
SWAY_S = 11.3
SIDE_PHASE_S = {'L': 0.0, 'R': 0.55}
FINGER_PHASE_S = 0.12    # cascade index -> pinky
BREATH_M = 0.0042 if REST_V2 else 0.0012
BREATH_Z_M = 0.0022
SWAY_X_M = 0.0024
BREATH_DEG = 2.8 if REST_V2 else 1.2
BREATH_PIP_DEG = 1.9
BREATH_PITCH_DEG = 1.4
BREATH_WFLEX_DEG = 2.4
BREATH_ROLL_DEG = 1.2

# Relaxed wrist / forearm deltas (deg, verified against rig.py FK):
#   +pitch (DOF 4) lowers the elbow; small +wflex (DOF 6) lets the hand settle slightly flatter so the wrist can
#   sink comfortably lower instead of cocking upward; +roll (DOF 5) tilts L palm inward (mirror sign on R).
REST_PITCH_DEG = 5.5
REST_WFLEX_DEG = 1.5
REST_ROLL_DEG = 4.5      # multiplied by +1 for L, -1 for R
DEV_RELAX = 0.30         # share of wrist deviation eased toward neutral at rest
HOME_DRIFT_X = {'L': -0.22, 'R': 0.16}
HOME_DRIFT_SHARE = 0.22  # in long full rests, drift gently toward comfortable shoulder width

# Relaxed thumb (FK verified: +f1_cmc moves thumb TOWARD index; +f1_abd moves thumb away).
REST_THUMB_FLEX_DEG = (9.5, 13.0, 10.0)
REST_THUMB_ABD_DEG = 2.0
REST_THUMB_ROLL_DEG = 9.0  # multiplied by +1 for L, -1 for R
# Softer, gentler resting curve in V2 (MCP, PIP, DIP deg); classic restores the main baseline curve.
REST_FLEX_DEG = (
    {2: (11.0, 16.0, 7.0), 3: (13.0, 18.0, 8.0), 4: (16.0, 20.0, 9.0), 5: (20.0, 23.0, 10.0)}
    if REST_V2 else
    {2: (16.0, 26.0, 10.0), 3: (19.0, 29.0, 11.0), 4: (22.0, 31.0, 12.0), 5: (26.0, 34.0, 13.0)}
)
# In the v8 rig, abd=0 fans fingers wide; pull fingers 2-5 softly together toward these angles at rest.
REST_ABD_DEG = {'L': (-14.0, 0.0, 7.0, 6.0), 'R': (14.0, 0.0, -7.0, -6.0)}
FOLD = 0.5               # v1 fallback only

# V5 Contextual Multi-Style Rest & Prepared-Hover Archetypes:
# Instead of always retreating 7.2 cm off the keyboard on every pause, mid-song gaps stay poised over/near
# the upcoming keys and glide early into position, while starts, tails, and long rests vary cohesively.
REST_STYLES_V5 = {
    'poised_hover': {
        'back_m': 0.012, 'up_m': 0.007, 'arc_m': 0.006,
        'pitch_deg': 1.2, 'wflex_deg': -1.2, 'roll_deg': 1.8, 'wdev_lead_deg': 1.5,
        'thumb_flex': (7.5, 11.0, 8.0), 'thumb_abd': 2.5, 'thumb_roll': 6.0,
        'flex': {2: (11.5, 17.5, 8.5), 3: (12.5, 18.5, 9.0), 4: (14.5, 20.0, 9.5), 5: (17.5, 21.5, 10.0)},
        'abd_scale': 0.78, 'anticipate': 0.85, 'home_drift': 0.0, 'breath': 0.55,
    },
    'key_lip_rest': {
        'back_m': 0.028, 'up_m': -0.003, 'arc_m': 0.008,
        'pitch_deg': 3.5, 'wflex_deg': 1.1, 'roll_deg': 3.5, 'wdev_lead_deg': 2.2,
        'thumb_flex': (8.5, 12.0, 9.0), 'thumb_abd': 2.0, 'thumb_roll': 8.0,
        'flex': {2: (9.5, 14.5, 6.5), 3: (11.5, 16.5, 7.5), 4: (14.5, 19.0, 8.5), 5: (18.0, 21.5, 9.5)},
        'abd_scale': 0.90, 'anticipate': 0.65, 'home_drift': 0.0, 'breath': 0.78,
    },
    'angled_ready': {
        'back_m': 0.044, 'up_m': -0.005, 'arc_m': 0.011,
        'pitch_deg': 4.2, 'wflex_deg': 0.4, 'roll_deg': 4.8, 'wdev_lead_deg': 3.8,
        'thumb_flex': (9.0, 12.5, 9.5), 'thumb_abd': 2.2, 'thumb_roll': 8.5,
        'flex': {2: (10.5, 15.5, 7.0), 3: (13.0, 18.5, 8.0), 4: (16.5, 21.0, 9.5), 5: (21.0, 24.0, 10.5)},
        'abd_scale': 0.95, 'anticipate': 0.74, 'home_drift': 0.06, 'breath': 0.85,
    },
    'poised_start': {
        'back_m': 0.036, 'up_m': 0.002, 'arc_m': 0.009,
        'pitch_deg': 2.6, 'wflex_deg': -0.6, 'roll_deg': 2.8, 'wdev_lead_deg': 0.0,
        'thumb_flex': (8.0, 11.5, 8.5), 'thumb_abd': 2.2, 'thumb_roll': 7.0,
        'flex': {2: (11.0, 17.0, 8.0), 3: (12.5, 18.5, 8.5), 4: (15.0, 20.0, 9.0), 5: (18.5, 22.0, 9.5)},
        'abd_scale': 0.86, 'anticipate': 0.0, 'home_drift': 0.0, 'breath': 0.75,
    },
    'settled_rest': {
        'back_m': 0.064, 'up_m': -0.008, 'arc_m': 0.014,
        'pitch_deg': 5.8, 'wflex_deg': 1.8, 'roll_deg': 5.2, 'wdev_lead_deg': 2.0,
        'thumb_flex': (9.5, 13.0, 10.0), 'thumb_abd': 2.0, 'thumb_roll': 9.2,
        'flex': {2: (10.5, 15.0, 6.5), 3: (13.0, 17.5, 7.5), 4: (16.5, 20.5, 9.0), 5: (20.5, 23.5, 10.0)},
        'abd_scale': 1.0, 'anticipate': 0.45, 'home_drift': 0.18, 'breath': 1.0,
    },
}

# Subtle sympathetic sway when the opposite hand plays across the keyboard.
PEER_SIGMA_S = 0.45
PEER_FOLLOW_X = 0.035    # m per m of smoothed opposite-hand shift (clamped)
PEER_MAX_X_M = 0.006
PEER_FOLLOW_Y = 0.06
PEER_MAX_Y_M = 0.0025

SPAN_MARGIN_M = 0.03
SPAN_EASE_S = 0.3
DEG = np.pi / 180
WRIST = slice(0, 3)      # 0-2 wrist xyz (m, +z toward the player)
PITCH, ROLL, WFLEX, WDEV = 4, 5, 6, 7
ABD = 8                  # 8-12 abduction of fingers 1-5
FLEX = 13                # 13 + 3 * (finger - 1) .. +2: MCP/CMC, PIP/MCP, DIP/IP flexion
THUMB_ROLL = 28


def smooth(x):
    t = np.clip(x, 0.0, 1.0)
    return t * t * (3 - 2 * t)


def _gauss_1d(arr, sigma_frames):
    if sigma_frames < 0.5 or len(arr) < 3:
        return arr.copy()
    r = max(1, int(round(3 * sigma_frames)))
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma_frames) ** 2)
    k /= k.sum()
    return np.convolve(np.pad(arr, r, mode='edge'), k, 'valid')


def _breath_wave(t, phase_s=0.0):
    """Asymmetric breathing curve roughly in [-1, 1]: slightly brisker inhale, lingering exhale."""
    phi = 2 * np.pi * (t - phase_s) / BREATH_S
    if not REST_V2:
        return np.sin(phi)
    return 0.72 * np.sin(phi) + 0.28 * np.sin(2 * phi - 0.9)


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


def _gap_envelope(times, a, b, first, last, margin_l, margin_r, settle_s, return_s, peak):
    rise = np.ones(len(times)) if first else smooth((times - (a + margin_l)) / max(1e-4, settle_s))
    fall = np.ones(len(times)) if last else smooth(((b - margin_r) - times) / max(1e-4, return_s))
    env = peak * rise * fall
    if not first:
        env[times <= a + margin_l] = 0.0
    if not last:
        env[times >= b - margin_r] = 0.0
    return env


def rest_weights(times, busy):
    """Return (w_wrist, w_finger, is_soft_scale) in 0..1 per frame; strictly 0 within MARGIN_S of any note."""
    t_start, t_end = times[0], times[-1]
    n = len(times)
    w_wrist = np.zeros(n)
    w_finger = np.zeros(n)
    pull_scale = np.ones(n)
    edges = [t_start] + [x for span in busy for x in span] + [t_end]
    for k in range(0, len(edges), 2):
        a, b = edges[k], edges[k + 1]
        first, last = k == 0, k == len(edges) - 2
        if not busy:
            first = last = True
        gap = b - a
        full_room = gap - (0 if first else MARGIN_S + SETTLE_S) - (0 if last else MARGIN_S + RETURN_S)
        inside = (times >= a) & (times <= b)
        if not inside.any():
            continue
        if first or last:
            if full_room < 0:
                continue
            ww = _gap_envelope(times, a, b, first, last, MARGIN_S, MARGIN_S, SETTLE_S, RETURN_S, 1.0)
            if REST_V2:
                # Fingers enter rest slightly after the wrist and still finish returning by b - MARGIN_S.
                lag_room = gap - (0 if first else MARGIN_S + FINGER_LAG_S + SETTLE_S) - (0 if last else MARGIN_S + RETURN_S)
                lag = FINGER_LAG_S if lag_room >= 0 else 0.0
                wf = _gap_envelope(times, a, b, first, last, MARGIN_S + lag, MARGIN_S, SETTLE_S, max(0.35, RETURN_S - 0.5 * lag), 1.0)
                wf = np.where(ww > 0, wf, 0.0)
            else:
                wf = ww
            w_wrist[inside] = np.maximum(w_wrist[inside], ww[inside])
            w_finger[inside] = np.maximum(w_finger[inside], wf[inside])
            pull_scale[inside] = np.where(ww[inside] > 1e-6, 1.0, pull_scale[inside])
        elif REST_V2 and gap > SOFT_GAP_S:
            # Single continuous C1 ramp from 0 at SOFT_GAP_S up to 1.0 at MIN_GAP_S (no step jump at 1.5 s or 4.0 s).
            u = float(smooth((gap - SOFT_GAP_S) / max(1e-4, MIN_GAP_S - SOFT_GAP_S)))
            peak = u
            avail = max(0.0, gap - 2 * MARGIN_S)
            if peak <= 1e-6 or avail < 0.25:
                continue
            settle = min(SOFT_SETTLE_S + (SETTLE_S - SOFT_SETTLE_S) * u, avail * 0.45)
            ret = min(SOFT_RETURN_S + (RETURN_S - SOFT_RETURN_S) * u, avail * 0.50)
            ww = _gap_envelope(times, a, b, False, False, MARGIN_S, MARGIN_S, settle, ret, peak)
            lag_target = FINGER_LAG_S * (0.65 + 0.35 * u)
            lag = min(lag_target, max(0.0, avail - settle - ret) * 0.4)
            wf = _gap_envelope(times, a, b, False, False, MARGIN_S + lag, MARGIN_S, settle, max(0.35, ret - 0.5 * lag), peak)
            wf = np.where(ww > 0, wf, 0.0)
            ps_val = 0.35 + 0.65 * u
            w_wrist[inside] = np.maximum(w_wrist[inside], ww[inside])
            w_finger[inside] = np.maximum(w_finger[inside], wf[inside])
            pull_scale[inside] = np.where(ww[inside] > 1e-6, ps_val, pull_scale[inside])
        elif not REST_V2 and gap >= MIN_GAP_S and full_room >= 0:
            ww = _gap_envelope(times, a, b, False, False, MARGIN_S, MARGIN_S, SETTLE_S, RETURN_S, 1.0)
            w_wrist[inside] = np.maximum(w_wrist[inside], ww[inside])
            w_finger[inside] = np.maximum(w_finger[inside], ww[inside])
            pull_scale[inside] = np.where(ww[inside] > 1e-6, 1.0, pull_scale[inside])
    return w_wrist, w_finger, pull_scale


def rest_weight(times, busy):
    """0..1 per frame (wrist weight): how far the hand is into its rest pose; 0 within MARGIN_S of any note."""
    return rest_weights(times, busy)[0]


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
        soft = smooth_lift(np.maximum(pull, 0), step) - smooth_lift(np.maximum(-pull, 0), step)
        x[seg, 0] += soft * fade
        worst = max(worst, float(np.abs(pull).max()))
    return worst


def rest_pose(x, w, t, side, *, w_finger=None, pull_scale=None, peer_offset=None):
    """Frames x (n, 29) blended toward the rest pose by weight w (n,) at times t (n,)."""
    y = x.copy()
    wf = w if w_finger is None else w_finger
    ps = 1.0 if pull_scale is None else pull_scale
    sign = 1.0 if side == 'L' else -1.0
    side_phase = SIDE_PHASE_S.get(side, 0.0) if REST_V2 else 0.0
    breath = _breath_wave(t, side_phase)

    y[:, 1] += w * (UP_M + BREATH_M * breath) + ARC_M * 4 * w * (1 - w) * ps
    y[:, 2] += w * BACK_M * ps
    if REST_V2:
        sway = np.sin(2 * np.pi * (t - 0.7 * side_phase) / SWAY_S)
        home_x = HOME_DRIFT_X.get(side)
        if home_x is not None:
            full_mask = np.clip((ps - 0.85) / 0.15, 0.0, 1.0)
            y[:, 0] += (w * full_mask * HOME_DRIFT_SHARE) * (home_x - y[:, 0])
        y[:, 0] += w * SWAY_X_M * sway
        y[:, 2] += w * BREATH_Z_M * breath
        if peer_offset is not None:
            y[:, 0] += w * peer_offset[:, 0]
            y[:, 1] += w * peer_offset[:, 1]
        # Relax wrist & forearm angles (elbow drops softly, hand drapes, palms tilt gently inward).
        y[:, PITCH] += w * (REST_PITCH_DEG + BREATH_PITCH_DEG * breath) * DEG
        y[:, WFLEX] += wf * (REST_WFLEX_DEG + BREATH_WFLEX_DEG * breath) * DEG
        y[:, ROLL] += w * sign * (REST_ROLL_DEG + BREATH_ROLL_DEG * breath) * DEG
        y[:, WDEV] *= 1.0 - DEV_RELAX * w
        # Relax thumb (CMC/MCP/IP flexion, palmar abduction, axial roll).
        tb = _breath_wave(t, side_phase - 0.06 * REST_V2)
        t_target = np.array(REST_THUMB_FLEX_DEG) * DEG
        y[:, FLEX:FLEX + 3] += wf[:, None] * (t_target[None] - y[:, FLEX:FLEX + 3])
        y[:, FLEX + 1] += wf * (BREATH_PIP_DEG * 0.7) * DEG * tb
        y[:, ABD] += wf * (REST_THUMB_ABD_DEG * DEG - y[:, ABD])
        y[:, THUMB_ROLL] += wf * (sign * REST_THUMB_ROLL_DEG * DEG - y[:, THUMB_ROLL])

    for f, rest in REST_FLEX_DEG.items():
        j = FLEX + 3 * (f - 1)
        fb = _breath_wave(t, side_phase + (FINGER_PHASE_S * (f - 2) if REST_V2 else 0.0))
        target = np.array(rest) * DEG
        y[:, j:j + 3] += wf[:, None] * (target[None] - y[:, j:j + 3])
        y[:, j] += wf * BREATH_DEG * DEG * fb
        if REST_V2:
            y[:, j + 1] += wf * BREATH_PIP_DEG * DEG * fb
            abd_tgt = REST_ABD_DEG.get(side, (0.0, 0.0, 0.0, 0.0))[f - 2] * DEG
            y[:, ABD + f - 1] += wf * (abd_tgt - y[:, ABD + f - 1])
        else:
            y[:, ABD + f - 1] *= 1 - FOLD * wf
    return y


def _peer_sway(peer_x, step):
    """Low-pass filtered opposite-hand drift used for subtle sympathetic sway of the resting hand."""
    if peer_x is None or len(peer_x) < 3:
        return None
    sigma = PEER_SIGMA_S / step
    sx = _gauss_1d(peer_x[:, 0], sigma)
    sy = _gauss_1d(peer_x[:, 1], sigma)
    dx = np.clip((sx - np.median(sx)) * PEER_FOLLOW_X, -PEER_MAX_X_M, PEER_MAX_X_M)
    dy = np.clip((sy - np.median(sy)) * PEER_FOLLOW_Y, -PEER_MAX_Y_M, PEER_MAX_Y_M)
    return np.column_stack((dx, dy))


def _select_rest_style_v5(gap_idx, a, b, first, last, dx_next, side):
    """Deterministically choose a cohesive pianist rest/hover archetype for one gap."""
    gap = float(b - a)
    h = (gap_idx * 37 + (11 if side == 'R' else 3) + int(round(max(0.0, a) * 5.0))) % 3
    if first:
        if gap < 3.6:
            return 'poised_start'
        return ('poised_start', 'key_lip_rest', 'settled_rest')[h]
    if last:
        if gap < 2.6:
            return 'key_lip_rest'
        return 'settled_rest'
    # Mid-song pause: keep hands engaged near/over the upcoming keys instead of always retreating 7 cm!
    if gap < 2.6:
        return 'poised_hover'
    if gap < 5.0:
        if abs(dx_next) > 0.11:
            return 'angled_ready' if h != 0 else 'poised_hover'
        return ('poised_hover', 'key_lip_rest', 'angled_ready')[h]
    if gap < 7.2:
        return 'angled_ready' if (abs(dx_next) > 0.08 or h != 1) else 'key_lip_rest'
    return 'settled_rest'


def _apply_rest_v5_side(x, times, busy, step, side, peer_off, solver):
    """Apply V5 multi-style contextual rest & early prepared hover to one hand in-place -> report dict."""
    n = len(x)
    t_start, t_end = times[0], times[-1]
    edges = [t_start] + [v for span in busy for v in span] + [t_end]
    sign = 1.0 if side == 'L' else -1.0
    side_phase = SIDE_PHASE_S.get(side, 0.0)
    y = x.copy()
    w_all = np.zeros(n)
    style_counts = {}
    soft_frames = 0
    for g_idx, k in enumerate(range(0, len(edges), 2)):
        a, b = edges[k], edges[k + 1]
        first, last = (k == 0), (k == len(edges) - 2)
        if not busy:
            first = last = True
        gap = b - a
        avail = max(0.0, gap - (0.0 if first else MARGIN_S) - (0.0 if last else MARGIN_S))
        if (not first and not last and gap < SOFT_GAP_V5_S) or avail < 0.30:
            continue
        i_a = int(np.clip(round(((a if first else a + MARGIN_S) - t_start) / step), 0, n - 1))
        i_b = int(np.clip(round(((b if last else b - MARGIN_S) - t_start) / step), 0, n - 1))
        if i_b <= i_a + 2:
            continue
        dx_next = 0.0 if (first or last) else float(x[i_b, 0] - x[i_a, 0])
        style_name = _select_rest_style_v5(g_idx, a, b, first, last, dx_next, side)
        st = REST_STYLES_V5[style_name]
        # Smooth continuous amplitude ramp on short mid-song pauses (no jump at 1.15s)
        if first or last:
            peak = 1.0
            settle = min(SETTLE_S, avail * 0.45)
            ret = min(RETURN_S, avail * 0.50)
        else:
            u_g = float(smooth((gap - SOFT_GAP_V5_S) / 1.10))
            peak = 0.45 + 0.55 * u_g
            settle = min(0.45 + 0.35 * u_g, avail * 0.40)
            ret = min(0.55 + 0.40 * u_g, avail * 0.45)
        seg = slice(i_a, i_b + 1)
        ts = times[seg]
        ww = _gap_envelope(ts, a, b, first, last, MARGIN_S, MARGIN_S, settle, ret, peak)
        lag = min(FINGER_LAG_S * 0.85, max(0.0, avail - settle - ret) * 0.35)
        wf = _gap_envelope(ts, a, b, first, last, MARGIN_S + lag, MARGIN_S, settle, max(0.30, ret - 0.5 * lag), peak)
        wf = np.where(ww > 0, wf, 0.0)
        if not (ww > 1e-4).any():
            continue
        style_counts[style_name] = style_counts.get(style_name, 0) + 1
        if style_name != 'settled_rest':
            soft_frames += int((ww > 1e-4).sum())
        w_all[seg] = np.maximum(w_all[seg], ww)

        # 1) Early prepared hover: glide smoothly toward upcoming note's X (and subtle Z) early in mid-song gaps,
        #    so the hand waits poised over the next register rather than retreating and lunging back at the end.
        seg_y = y[seg].copy()
        ant = float(st['anticipate'])
        if (not first) and (not last) and ant > 0.0 and avail > 0.55:
            t0_g = a + MARGIN_S
            t1_g = b - MARGIN_S
            u_travel = smooth((ts - t0_g) / max(0.25, 0.56 * avail))
            alpha_a = ant * smooth((ts - t0_g) / max(0.18, 0.22 * avail)) * smooth((t1_g - ts) / max(0.16, 0.16 * avail))
            x_early = x[i_a, 0] + (x[i_b, 0] - x[i_a, 0]) * u_travel
            seg_y[:, 0] = (1.0 - alpha_a) * seg_y[:, 0] + alpha_a * x_early
            z_early = x[i_a, 2] + (x[i_b, 2] - x[i_a, 2]) * u_travel
            seg_y[:, 2] = (1.0 - 0.65 * alpha_a) * seg_y[:, 2] + (0.65 * alpha_a) * z_early

        # 2) Style-specific depth, height, gentle breathing, subtle shoulder drift & peer sympathy
        br_sc = float(st['breath'])
        breath = _breath_wave(ts, side_phase + 0.35 * (g_idx % 3)) * br_sc
        sway = np.sin(2 * np.pi * (ts - 0.7 * side_phase) / SWAY_S) * br_sc
        seg_y[:, 1] += ww * (st['up_m'] + BREATH_M * breath) + st['arc_m'] * 4.0 * ww * (1.0 - ww)
        seg_y[:, 2] += ww * (st['back_m'] + BREATH_Z_M * breath)
        home_x = HOME_DRIFT_X.get(side)
        if home_x is not None and st['home_drift'] > 0.0:
            seg_y[:, 0] += (ww * st['home_drift']) * (home_x - seg_y[:, 0])
        seg_y[:, 0] += ww * SWAY_X_M * sway
        if peer_off is not None:
            seg_y[:, 0] += ww * peer_off[seg, 0]
            seg_y[:, 1] += ww * peer_off[seg, 1]

        # 3) Cohesive wrist & forearm angles (including directional wrist-deviation anticipation toward next notes)
        seg_y[:, PITCH] += ww * (st['pitch_deg'] + BREATH_PITCH_DEG * breath) * DEG
        seg_y[:, WFLEX] += wf * (st['wflex_deg'] + BREATH_WFLEX_DEG * breath) * DEG
        seg_y[:, ROLL] += ww * sign * (st['roll_deg'] + BREATH_ROLL_DEG * breath) * DEG
        dev_lead = 0.0
        if (not first) and (not last) and abs(dx_next) > 0.03:
            dev_lead = float(np.clip(dx_next / 0.16, -1.0, 1.0)) * st['wdev_lead_deg'] * (-sign)
        seg_y[:, WDEV] = seg_y[:, WDEV] * (1.0 - DEV_RELAX * ww) + ww * dev_lead * DEG

        # 4) Relaxed / poised thumb & cascaded fingers
        tb = _breath_wave(ts, side_phase - 0.06) * br_sc
        t_tgt = np.array(st['thumb_flex']) * DEG
        seg_y[:, FLEX:FLEX + 3] += wf[:, None] * (t_tgt[None] - seg_y[:, FLEX:FLEX + 3])
        seg_y[:, FLEX + 1] += wf * (BREATH_PIP_DEG * 0.65) * DEG * tb
        seg_y[:, ABD] += wf * (st['thumb_abd'] * DEG - seg_y[:, ABD])
        seg_y[:, THUMB_ROLL] += wf * (sign * st['thumb_roll'] * DEG - seg_y[:, THUMB_ROLL])
        for f, rest_f in st['flex'].items():
            j = FLEX + 3 * (f - 1)
            fb = _breath_wave(ts, side_phase + FINGER_PHASE_S * (f - 2)) * br_sc
            tgt = np.array(rest_f) * DEG
            seg_y[:, j:j + 3] += wf[:, None] * (tgt[None] - seg_y[:, j:j + 3])
            seg_y[:, j] += wf * BREATH_DEG * DEG * fb
            seg_y[:, j + 1] += wf * BREATH_PIP_DEG * DEG * fb
            abd_tgt = REST_ABD_DEG.get(side, (0.0, 0.0, 0.0, 0.0))[f - 2] * st['abd_scale'] * DEG
            seg_y[:, ABD + f - 1] += wf * (abd_tgt - seg_y[:, ABD + f - 1])
        y[seg] = seg_y

    changed = w_all > 1e-4
    if not changed.any():
        return dict(frames=0, softFrames=0, tipLiftMaxMm=0.0, styles=style_counts, version=5)
    lift = np.zeros(n)
    if solver is not None:
        y[changed] = np.clip(y[changed], solver.lo + 1e-9, solver.hi - 1e-9)
        req = np.zeros(int(changed.sum()))
        for idx, frame_dof in enumerate(y[changed]):
            worst_need = 0.0
            for tip in solver.geometry(frame_dof)[1]:
                y_vals = tip[..., 1]
                z_vals = tip[..., 2]
                floor = np.where(z_vals < BLK_KEY_Z_M, BLK_CLEAR_V5_M, TIP_CLEAR_M)
                worst_need = max(worst_need, float(np.max(floor - y_vals)))
            req[idx] = max(0.0, worst_need)
        need = np.zeros(n)
        need[changed] = req
        lift = smooth_lift(need, step) * np.minimum(1.0, 3.0 * w_all)
        y[changed, 1] = np.minimum(y[changed, 1] + lift[changed], solver.hi[1] - 1e-9)
    x[changed] = y[changed]
    return dict(
        frames=int(changed.sum()),
        softFrames=soft_frames,
        tipLiftMaxMm=round(float(np.max(lift)) * 1000, 1),
        styles=style_counts,
        version=5,
    )


def apply_rest_pose(motion, poses, solvers=None):
    """Blend each hand toward its rest pose where it has nothing to play. -> report dict."""
    t0, step = motion['t0'], motion['step']
    orig_poses = {s: np.asarray(x, dtype=float).copy() for s, x in poses.items()}
    report = {}
    for side, x in poses.items():
        times = t0 + step * np.arange(len(x))
        busy = busy_intervals(motion, side)
        pulled = keep_in_span(x, times, busy, step)
        if solvers is not None:
            x[:, 0] = np.clip(x[:, 0], solvers[side].lo[0] + 1e-9, solvers[side].hi[0] - 1e-9)
        peer_side = 'R' if side == 'L' else 'L'
        peer_off = _peer_sway(orig_poses.get(peer_side), step) if (REST_V2 or REST_V5) else None
        if REST_V5:
            rep_s = _apply_rest_v5_side(x, times, busy, step, side, peer_off, solvers[side] if solvers is not None else None)
            rep_s['spanPullMaxCm'] = round(pulled * 100, 1)
            report[side] = rep_s
            continue
        w, wf, ps = rest_weights(times, busy)
        changed = w > 1e-4
        if not changed.any():
            report[side] = dict(frames=0, softFrames=0, spanPullMaxCm=round(pulled * 100, 1))
            continue
        new = rest_pose(
            x[changed], w[changed], times[changed], side,
            w_finger=wf[changed], pull_scale=ps[changed],
            peer_offset=peer_off[changed] if peer_off is not None else None,
        )
        lift = np.zeros(len(x))
        if solvers is not None:
            hs = solvers[side]
            new = np.clip(new, hs.lo + 1e-9, hs.hi - 1e-9)
            req = np.zeros(len(new))
            for idx, frame_dof in enumerate(new):
                worst_need = 0.0
                for tip in hs.geometry(frame_dof)[1]:
                    y_vals = tip[..., 1]
                    z_vals = tip[..., 2]
                    floor = np.where(z_vals < BLK_KEY_Z_M, BLK_CLEAR_M, TIP_CLEAR_M) if REST_V2 else TIP_CLEAR_M
                    worst_need = max(worst_need, float(np.max(floor - y_vals)))
                req[idx] = max(0.0, worst_need)
            need = np.zeros(len(x))
            need[changed] = req
            lift = smooth_lift(need, step) * np.minimum(1.0, 3 * w)
            new[:, 1] = np.minimum(new[:, 1] + lift[changed], hs.hi[1] - 1e-9)
        x[changed] = new
        soft_count = int((changed & (ps < 0.99)).sum())
        report[side] = dict(
            frames=int(changed.sum()),
            softFrames=soft_count,
            tipLiftMaxMm=round(float(np.max(lift)) * 1000, 1),
            spanPullMaxCm=round(pulled * 100, 1),
            version=2 if REST_V2 else 1,
        )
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
    times = np.arange(-1.8, 22.0, step)
    busy = [[0.0, 3.0], [9.0, 12.0], [14.6, 15.6], [16.5, 17.5]]
    ww, wf, ps = rest_weights(times, busy)
    at = lambda arr, t: arr[int(round((t - times[0]) / step))]
    assert at(ww, -1.8) == 1.0 and at(ww, -0.2) == 0.0, 'lead-in: rested at the start, ready before the first approach'
    assert all(at(ww, t) == 0.0 for t in (0.5, 2.9, 3.1, 8.8, 10.0, 12.2, 14.4, 15.0, 15.8, 16.3, 17.0)), 'no change near or inside notes'
    assert all(at(wf, t) == 0.0 for t in (0.5, 2.9, 3.1, 8.8, 12.2, 14.4, 15.8, 16.3)), 'fingers untouched near notes'
    assert at(ww, 5.5) > 0.99, 'a 6 s gap rests in the middle'
    assert at(ww, 16.05) == 0.0, 'a 0.9 s gap does not rest'
    if REST_V2:
        assert 0.15 < at(ww, 13.3) < 0.65 and at(ps, 13.3) < 0.8, 'a 2.6 s gap gets soft hover-relax'
        assert at(ww, 3.30) > at(wf, 3.30), 'wrist leads fingers slightly into rest (overlapping action)'
        prev_pb = None
        for g in (1.49, 1.50, 1.51, 3.99, 4.00, 4.01):
            gt_c = np.array([0.0, 1.0 + g / 2.0, 2.0 + g])
            wc, _, pc = rest_weights(gt_c, [[0.0, 1.0], [1.0 + g, 2.0 + g]])
            pb = float(wc[1] * pc[1] * BACK_M * 1000.0)
            if prev_pb is not None and g in (1.50, 1.51, 4.00, 4.01):
                assert 0.0 <= pb - prev_pb < 0.1, (g, prev_pb, pb)
            prev_pb = pb
    else:
        assert at(ww, 13.3) == 0.0, 'classic leaves gaps below MIN_GAP_S untouched'
    assert at(ww, 19.8) > 0.99 and at(ww, 21.9) > 0.99, 'rests after the last note'
    x = np.zeros((3, 29)); x[:, FLEX + 3:FLEX + 6] = 0.1
    yL = rest_pose(x, np.array([0.0, 0.5, 1.0]), np.array([0.0, 0.5, 1.0]), 'L')
    yR = rest_pose(x, np.array([0.0, 0.5, 1.0]), np.array([0.0, 0.5, 1.0]), 'R')
    assert np.allclose(yL[0], x[0]) and np.allclose(yR[0], x[0])
    if REST_V2:
        assert yL[2, ROLL] > 0 and yR[2, ROLL] < 0, 'L/R forearms roll inward symmetrically'
        assert yL[2, WFLEX] > 0 and yL[2, PITCH] > 0, 'wrist drapes gently and elbow lowers'
        assert yL[2, 1] != yR[2, 1], 'L/R breathing is phase-offset'
        assert abs(yL[2, THUMB_ROLL] - REST_THUMB_ROLL_DEG * DEG) < 1e-12, 'thumb roll relaxes'
        assert abs(yR[2, THUMB_ROLL] + REST_THUMB_ROLL_DEG * DEG) < 1e-12
    need = np.zeros(200); need[100] = 0.003
    lift = smooth_lift(need, step)
    assert lift[100] >= 0.003 and lift[95] >= 0.0027 and lift[0] == 0 and np.abs(np.diff(lift)).max() < 0.0006
    gt = np.arange(0.0, 12.0, step)
    xs = np.zeros((len(gt), 29)); xs[:, 0] = np.interp(gt, [0, 3, 4, 7, 9, 12], [-0.05, -0.05, -0.33, -0.63, -0.35, -0.35])
    before = xs.copy()
    pulled = keep_in_span(xs, gt, [[0.0, 3.0], [10.0, 12.0]], step)
    inside = (gt > 3.0) & (gt < 10.0)
    assert pulled > 0.24 and xs[inside, 0].min() >= -0.35 - SPAN_MARGIN_M - 1e-6
    near = (gt <= 3.0 + MARGIN_S) | (gt >= 10.0 - MARGIN_S)
    assert np.array_equal(xs[near], before[near]) and np.abs(np.diff(xs[:, 0])).max() < 0.01


_self_check()
