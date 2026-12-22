"""solveMotion / sampleMotion for the Blender v2 hands on the workshop keyboard.

Pipeline per hand:
  1. schedule: each assigned note -> finger contact interval [touch, on, off, release] and key hinge profile.
     note-on is the moment the key reaches full depression; the press starts before it.
  2. keyframes at every phase boundary plus lift/approach points inside free gaps.
  3. each keyframe: scipy least_squares (trf, bounds) over 28 DOFs, warm-started from the previous keyframe
     with an analytic wrist shift. Residuals: tip-cloud contact on the moving key surface (mm), proxy
     collision penalties vs all nearby keys + case, pad orientation, hover/approach, natural pose, continuity.
  4. joint least-squares over a knot grid (phase times + 1/60 s): same residuals per knot plus integrated
     squared acceleration, then PCHIP per DOF (no overshoot) and bake at a fixed step.
Penalties are not hard guarantees: metrics.py re-checks the baked result densely and on the skinned mesh.
"""

import time

import motion_profile
import numpy as np
try:   # the optimizer path needs SciPy; the procedural generator (gen/) does not, and SciPy may be blocked by the OS
    from scipy.interpolate import PchipInterpolator
    from scipy import sparse
    from scipy.optimize import least_squares
except ImportError:
    PchipInterpolator = sparse = least_squares = None

from rig import EYE3, _rk, NDOF, I_POS, I_ARM, I_WRIST, I_ABD, I_FLEX, I_ROLL

U4 = np.linspace(0, 1, 4)
SOLVER_VERSION = 'hand-solver-0.1'
TAU_RELEASE = 0.04        # key/finger rise after note-off (design value)
TAU_APPROACH = 0.12       # finger hovers above its next key from this long before touch
TAU_LIFT = 0.06
HOVER_M = 0.008           # lift height above the key top in free gaps
LIFT_PER_M, LIFT_MAX_M = 0.12, 0.03   # hand arc during jumps: 12 mm per 100 mm of travel, capped (design values)
CLEAR_M = 0.0015          # proxy clearance wanted for non-contact pairs
SOFTMIN_M = 0.0004
HOME_X = {'L': -0.25, 'R': 0.12}
MIN_TRAVEL_S = 0.05      # free time a finger gets between two different keys (design value)
KF_TOL = 1e-5            # keyframe tolerance; 1e-3 stopped solves at start-dependent points (stability.py)
FINGER_MAX_DEG = 75
THUMB_MAX_DEG = 60       # 35-40 forced the palm into the keys even with the roll DOF (octave mesh 3.3-5.3 mm)
KNOT_HZ = 60             # joint-solve knot grid (plus every phase time); 60 Hz affordable with the analytic Jacobian
W_ACC = 2e-4             # acceleration cost per mm/s^2 or deg/s^2 (x sqrt s); 5e-5 gave no contact gain on the scale, 2x slower
JOINT_NFEV = 100       # analytic Jacobian made each step cheap; 40 stopped before convergence
DENSE_ROUNDS, DENSE_PEN_M = 2, 0.0005
NATURAL_DEG = {  # fingers: workshop "piano" preset; thumb: relaxed (v7 rest thumb is straight and flat, user review)
    1: [-8.0, 5.0, 5.0], 2: [15.4, 29.3, 19.2], 3: [13.4, 25.6, 16.8], 4: [15.7, 29.9, 19.6], 5: [17.9, 34.2, 22.4]}
# contact and collision 10 (was 3): the leftover cost showed natural-pose pulls beating contact (1-3 mm off);
# raising both together fixed long-over-short/octave/chord-white; raising contact alone made the hand clip keys.
W_CONTACT, W_COLL, W_ORIENT, W_HOVER, W_NAT, W_COUPLE = 10.0, 10.0, 0.3, 0.6, 0.04, 0.08
# palmar abduction; roll toward the index (sign per hand). Chosen from viewer renders with the user: more flex or
# 15-20 deg palmar abduction tucked the thumb under the index (hidden from above); CMC at its -8 deg radial limit
# with little abduction keeps it beside the hand, lying forward along the keys.
THUMB_NAT_ABD_DEG, THUMB_NAT_ROLL_DEG = 5.0, 10.0
W_ABD = 0.15             # abduction pull to rest and toward neighbours (0.04 let fingers splay apart, user review)
ANCHOR_OK_M = 0.0003
SLIP_M = 0.0005          # the skin point that first touched a key may slide this far while held (rolling is allowed)
FF_CLEAR_M = 0.001       # finger-finger proxy clearance (MCP base spheres excluded: they touch at rest)


def smoothstep(u):
    u = np.clip(u, 0, 1)
    return u * u * (3 - 2 * u)


def attack_curve(u, shape=0.0):
    """Key depression profile in [0, 1]: shape=0 -> smoothstep, <0 soft cushioned, >0 brisk ballistic."""
    u = np.clip(u, 0.0, 1.0)
    if abs(float(shape)) < 1e-6:
        return u * u * (3.0 - 2.0 * u)
    if shape < 0.0:
        w = float(np.clip(-shape, 0.0, 1.0))
        us = np.power(u, 1.0 + 0.55 * w)
        return us * us * (3.0 - 2.0 * us)
    w = float(np.clip(shape, 0.0, 1.0))
    base = u * u * (3.0 - 2.0 * u)
    ballistic = 1.0 - np.power(1.0 - u, 2.0 + 1.3 * w)
    # Blend keeps zero velocity at u=0 for small u while accelerating rapidly onto the keybed.
    return (1.0 - 0.72 * w) * base + (0.72 * w) * (base * (1.0 - u) + ballistic * u)


def press_time(velocity, staccato=0.0, accent=0.0, legato=0.0):
    if not motion_profile.ATTACK_DYN_V4 and staccato == 0.0 and accent == 0.0 and legato == 0.0:
        return float(np.clip(0.075 - 0.04 * velocity, 0.03, 0.07))
    sp = float(np.clip(motion_profile.style_profile()['press_speed'], 0.88, 1.24)) if motion_profile.ATTACK_DYN_V4 else 1.0
    v = float(np.clip(velocity, 0.0, 1.0))
    base = 0.074 - 0.044 * v - 0.013 * float(staccato) - 0.011 * float(accent) + 0.008 * float(legato)
    return float(np.clip(base / sp, 0.020, 0.072))


def release_time(velocity=0.5, staccato=0.0, legato=0.0):
    if not motion_profile.ATTACK_DYN_V4:
        return TAU_RELEASE
    sp = motion_profile.style_profile()['press_speed']
    base = 0.044 - 0.016 * float(staccato) + 0.020 * float(legato) - 0.006 * float(np.clip(velocity, 0.0, 1.0))
    return float(np.clip(base / max(sp, 0.6), 0.024, 0.068))


class Schedule:
    """Key hinge profiles (all notes) and per-hand finger contact intervals."""

    def __init__(self, notes, assignments, kb):
        self.kb = kb
        self.key_events = {}
        self.finger = {s: {f: [] for f in range(1, 6)} for s in ('L', 'R')}
        self.warnings = []
        v4_hints = {}
        if motion_profile.UNIFIED_ARTIC_V41 and motion_profile.ATTACK_DYN_V4 and notes:
            from hand_expression import classify_note_articulation
            use_art = bool(motion_profile.ARTICULATION_V4)
            by_stream = {}
            for n in notes:
                a = assignments.get(n['id'])
                stream = a['hand'] if (a and a.get('hand') in ('L', 'R')) else 'ALL'
                by_stream.setdefault(stream, []).append(n)
            for stream_notes in by_stream.values():
                ph_in = [
                    {'id': n['id'], 'on': float(n['on']), 'off': float(n['off']),
                     'key': kb.index(n['pitch']), 'v': float(n.get('velocity', 0.5))}
                    for n in stream_notes
                ]
                art_map, _ = classify_note_articulation(ph_in)
                for n in stream_notes:
                    pm = art_map[n['id']]
                    if use_art:
                        stac, leg, loud = pm['staccato'], pm['legato'], pm['loud']
                        # Fast loud staccato leaps still strike briskly even when inter-onset space is small.
                        acc = max(pm['accent'], float(np.clip((loud - 0.55) / 0.45, 0.0, 1.0)) * (0.65 + 0.35 * max(pm['space'], stac)))
                    else:
                        stac = acc = leg = 0.0
                        loud = float(np.clip((float(n.get('velocity', 0.5)) - 0.35) / 0.50, 0.0, 1.0))
                    p_shape = float(np.clip(0.85 * max(acc, stac) - 0.70 * leg * (1.0 - acc) - 0.35 * (1.0 - loud), -1.0, 1.0))
                    r_shape = float(np.clip(0.75 * stac - 0.55 * leg, -1.0, 1.0))
                    v4_hints[n['id']] = (stac, acc, leg, p_shape, r_shape)
        elif motion_profile.ATTACK_DYN_V4 and notes:
            by_stream = {}
            for n in notes:
                a = assignments.get(n['id'])
                stream = a['hand'] if (a and a.get('hand') in ('L', 'R')) else 'ALL'
                by_stream.setdefault(stream, []).append(n)
            for stream_notes in by_stream.values():
                s_notes = sorted(stream_notes, key=lambda x: (x['on'], x['pitch']))
                vs = np.array([float(x.get('velocity', 0.5)) for x in s_notes], dtype=float)
                v_lo, v_hi = (np.percentile(vs, [20, 90]) if len(vs) >= 3 else (0.35, 0.85))
                v_span = max(0.12, float(v_hi - v_lo))
                # Group near-simultaneous strikes to inspect inter-onset steps cleanly.
                grps = []
                for n in s_notes:
                    if not grps or n['on'] - grps[-1][0]['on'] > 0.035:
                        grps.append([n])
                    else:
                        grps[-1].append(n)
                for gi, grp in enumerate(grps):
                    t0 = grp[0]['on']
                    t_next = grps[gi + 1][0]['on'] if gi + 1 < len(grps) else t0 + 0.55
                    step_next = max(0.035, t_next - t0)
                    for n in grp:
                        dur = max(0.02, float(n['off'] - n['on']))
                        v_n = float(n.get('velocity', 0.5))
                        v_rel = float(np.clip((v_n - v_lo) / v_span, 0.0, 1.0))
                        leg = float(smoothstep((dur / step_next - 0.55) / 0.40))
                        stac = float(np.clip((0.38 - leg) / 0.38, 0.0, 1.0)) * float(np.clip((0.22 - dur) / 0.14, 0.20, 1.0))
                        acc = float(np.clip((v_rel - 0.55) / 0.45, 0.0, 1.0))
                        if len(grp) >= 2:
                            acc = max(acc, 0.35 * min(2, len(grp) - 1) * (0.5 + 0.5 * v_rel))
                        p_shape = float(np.clip(0.85 * max(acc, stac) - 0.70 * leg * (1.0 - acc) - 0.35 * (1.0 - v_rel), -1.0, 1.0))
                        r_shape = float(np.clip(0.75 * stac - 0.55 * leg, -1.0, 1.0))
                        v4_hints[n['id']] = (stac, acc, leg, p_shape, r_shape)
        for n in notes:
            stac, acc, leg, p_shape, r_shape = v4_hints.get(n['id'], (0.0, 0.0, 0.0, 0.0, 0.0))
            tp = press_time(n['velocity'], staccato=stac, accent=acc, legato=leg) if motion_profile.ATTACK_DYN_V4 else press_time(n['velocity'])
            tr = release_time(n['velocity'], staccato=stac, legato=leg) if motion_profile.ATTACK_DYN_V4 else TAU_RELEASE
            ki = kb.index(n['pitch'])
            ev = {'id': n['id'], 'key': ki, 'touch': n['on'] - tp, 'on': n['on'], 'off': n['off'], 'end': n['off'] + tr}
            if motion_profile.ATTACK_DYN_V4:
                ev['press_shape'] = p_shape
                ev['rel_shape'] = r_shape
            self.key_events.setdefault(ki, []).append(ev)
        # repeated key: the key must rise before the next strike. When off->next on is shorter than
        # release + press, shrink both ramps proportionally (MIDI on/off unchanged).
        for evs in self.key_events.values():
            evs.sort(key=lambda e: e['on'])
            for a, b in zip(evs, evs[1:]):
                tp, tr = b['on'] - b['touch'], a['end'] - a['off']
                gap = b['on'] - a['off']
                if 0 < gap < tp + tr:
                    k = gap / (tp + tr)
                    a['end'] = a['off'] + tr * k
                    b['touch'] = b['on'] - tp * k
        if motion_profile.UNIFIED_ARTIC_V41 or motion_profile.PLAY_V6:
            # Never let a slow soft pre-onset press ramp creep backwards across a non-overlapping wide span
            # (>=10 semitones) in the same hand and manufacture an impossible simultaneous chord (MIDI on/off unchanged).
            by_hand_ev = {'L': [], 'R': []}
            for n in notes:
                a = assignments.get(n['id'])
                if a and a.get('hand') in ('L', 'R') and a.get('finger'):
                    ev = next(e for e in self.key_events[kb.index(n['pitch'])] if e['id'] == n['id'])
                    by_hand_ev[a['hand']].append(ev)
            for h_evs in by_hand_ev.values():
                h_evs.sort(key=lambda e: (e['on'], e['key']))
                for i_b, b in enumerate(h_evs):
                    for a in h_evs[:i_b]:
                        if a['off'] < b['on'] - 0.015 and abs(b['key'] - a['key']) >= 10:
                            min_touch = min(b['on'] - 0.020, a['off'] + 0.008)
                            if b['touch'] < min_touch:
                                b['touch'] = min_touch
        for n in notes:
            a = assignments.get(n['id'])
            if a and a.get('finger'):
                ev = next(e for e in self.key_events[kb.index(n['pitch'])] if e['id'] == n['id'])
                # Keep the original dynamics even if a retrigger shortened the key ramp.
                self.finger[a['hand']][a['finger']].append(dict(ev, velocity=n['velocity']))
        for s in self.finger:
            for f, evs in self.finger[s].items():
                evs.sort(key=lambda e: (e['on'], e['touch']))
                for a, b in zip(evs, evs[1:]):   # leave the key before touching the next one
                    if a['key'] != b['key'] and b['touch'] - a['off'] < MIN_TRAVEL_S:
                        self.warnings.append(f"{s} finger {f}: {a['id']} -> {b['id']} leaves only {1000 * (b['touch'] - a['off']):.0f} ms "
                                             f"to move keys (fingering or lock forces it); expect slip or a late arrival")
                    # moving to another key: leave at note-off so the finger has time to clear what lies between
                    # (13 ms left after following the key up made the pinky drag through C#5 in octaves)
                    a['end'] = max(a['off'], min(a['end'], b['touch'] - (MIN_TRAVEL_S if a['key'] != b['key'] else 0.004)))
                    # avoid overlapping active [touch, off] holds on the same finger during tight rolls/arpeggios
                    if b['touch'] < a['off'] < b['on']:
                        b['touch'] = min(a['off'], b['on'] - 0.012)
        self.keys = np.array(sorted(self.key_events), int)

    def key_angle(self, ki, t):
        ang = 0.0
        amp = self.kb.max_angle[ki]
        for e in self.key_events.get(ki, ()):
            if e['touch'] <= t <= e['end']:
                if t < e['on']:
                    u = (t - e['touch']) / (e['on'] - e['touch'])
                    ps = e.get('press_shape', 0.0)
                    v = float(attack_curve(u, ps)) if ps else float(smoothstep(u))
                elif t <= e['off']:
                    v = 1.0
                else:
                    u = (t - e['off']) / (e['end'] - e['off'])
                    rs = e.get('rel_shape', 0.0)
                    v = 1.0 - (float(attack_curve(u, rs)) if rs else float(smoothstep(u)))
                ang = max(ang, amp * v)
        return ang

    def angles(self, idx, t):
        return np.array([self.key_angle(int(i), t) for i in idx])

    def angles_matrix(self, idx, times):
        """Vectorized key angles (len(times), len(idx)) matching key_angle() cleanly."""
        times = np.asarray(times, dtype=float)
        out = np.zeros((len(times), len(idx)), dtype=float)
        for col, ki in enumerate(idx):
            ki = int(ki)
            evs = self.key_events.get(ki, ())
            if not evs:
                continue
            amp = self.kb.max_angle[ki]
            arr = out[:, col]
            for e in evs:
                i0 = int(np.searchsorted(times, e['touch'], side='left'))
                i1 = int(np.searchsorted(times, e['end'], side='right'))
                if i1 <= i0:
                    continue
                t_sub = times[i0:i1]
                ton, toff = e['on'], e['off']
                v = np.ones(i1 - i0, dtype=float)
                m_pre = t_sub < ton
                if m_pre.any():
                    u_pre = (t_sub[m_pre] - e['touch']) / max(ton - e['touch'], 1e-9)
                    ps = e.get('press_shape', 0.0)
                    v[m_pre] = attack_curve(u_pre, ps) if ps else smoothstep(u_pre)
                m_post = t_sub > toff
                if m_post.any():
                    u_post = (t_sub[m_post] - toff) / max(e['end'] - toff, 1e-9)
                    rs = e.get('rel_shape', 0.0)
                    v[m_post] = 1.0 - (attack_curve(u_post, rs) if rs else smoothstep(u_post))
                np.maximum(arr[i0:i1], amp * v, out=arr[i0:i1])
        return out

    def finger_state(self, side, f, t):
        """('contact', ev) | ('free', info) where info gives hover height and optional approach key."""
        evs = self.finger[side][f]
        prev_end, nxt = None, None
        for e in evs:
            if e['touch'] - 1e-9 <= t <= e['end'] + 1e-9:
                return 'contact', e
            if e['end'] < t:
                prev_end = e
            elif nxt is None and e['touch'] > t:
                nxt = e
        h_l = 1.0 if prev_end is None else smoothstep((t - prev_end['end']) / TAU_LIFT)
        h_a = 1.0 if nxt is None else smoothstep((nxt['touch'] - t) / TAU_APPROACH)
        # approach window never longer than half the free gap, and its pull ramps in (an instant full pull
        # made the hand jump 126 mm in one frame right after release)
        win = TAU_APPROACH if prev_end is None or nxt is None else min(TAU_APPROACH, 0.5 * (nxt['touch'] - prev_end['end']))
        approach = nxt if nxt is not None and nxt['touch'] - t < win else None
        pull = 0.0 if approach is None else float(smoothstep(1 - (nxt['touch'] - t) / max(win, 1e-3)))
        h = HOVER_M * min(h_l, h_a)
        # hand-level arc: while no finger of this hand is on a key, lift in proportion to the lateral travel
        hp = [e for g in range(1, 6) for e in self.finger[side][g] if e['end'] <= t]
        hn = [e for g in range(1, 6) for e in self.finger[side][g] if e['touch'] >= t]
        busy = any(e['touch'] <= t <= e['end'] for g in range(1, 6) for e in self.finger[side][g])
        if hp and hn and not busy:
            a_, b_ = max(hp, key=lambda e: e['end']), min(hn, key=lambda e: e['touch'])
            dx = abs(self.kb.rest_pos[b_['key'], 0] - self.kb.rest_pos[a_['key'], 0])
            gap = b_['touch'] - a_['end']
            shape = smoothstep(min(t - a_['end'], b_['touch'] - t) / max(0.25 * gap, 1e-3))
            h = max(h, min(LIFT_PER_M * dx, LIFT_MAX_M) * shape)
        return 'free', {'h': h, 'approach': approach, 'pull': pull, 'idle': prev_end is None and nxt is None}

    def keyframe_times(self, side, t0, t1):
        ts = {t0, t1}
        for f in range(1, 6):
            evs = self.finger[side][f]
            for i, e in enumerate(evs):
                ts.update((e['touch'], e['on'], e['off'], e['end']))
                # inside the ramps too: the key moves on a smoothstep, a curve through the ends alone ran the
                # finger ahead of the key (4.5 mm into F during the press)
                ts.update(e['touch'] + np.array([1 / 3, 2 / 3]) * (e['on'] - e['touch']))
                ts.add(e['off'] + 0.5 * (e['end'] - e['off']))
                start = evs[i - 1]['end'] if i else t0
                gap = e['touch'] - start
                if gap > 0.02:
                    ts.add(start + min(TAU_LIFT, gap / 2))
                    ts.add(e['touch'] - min(TAU_APPROACH, gap / 2))
                elif gap > 0.006:
                    ts.add(start + gap / 2)
            if evs and evs[-1]['end'] + TAU_LIFT < t1:
                ts.add(evs[-1]['end'] + TAU_LIFT)
        # hand-level gaps (no finger on a key): lift first, travel high, descend last
        spans = sorted((e['touch'], e['end']) for g in range(1, 6) for e in self.finger[side][g])
        busy_end = None
        for a_, b_ in spans:
            if busy_end is not None and a_ - busy_end > 0.02:
                gap = a_ - busy_end
                ts.update((busy_end + 0.15 * gap, busy_end + 0.5 * gap, a_ - 0.15 * gap))
            busy_end = b_ if busy_end is None else max(busy_end, b_)
        ts = sorted(t for t in ts if t0 <= t <= t1)
        out = [ts[0]]
        for t in ts[1:]:
            if t - out[-1] > 0.002:
                out.append(t)
        return np.array(out)


class HandSolver:
    def __init__(self, hand, kb, schedule, overlay):
        self.h, self.kb, self.s = hand, kb, schedule
        self.side = hand.side
        self.lo, self.hi = hand.bounds(overlay)
        c = hand.calib
        self.tips = list(c['tips'])
        self.tip_sub = [t[::max(1, len(t) // 40)] for t in c['tips']]
        self.n_sub = [len(t) for t in self.tip_sub]
        self.seg_r = c['seg_r']
        self.palm_segs, self.palm_r, self.forearm_r = c['palm_segs'], c['palm_r'], c['forearm_r']
        self.nat = np.radians(np.array([NATURAL_DEG[f] for f in range(1, 6)])).ravel()
        x0 = hand.rest_dofs()
        x0[I_FLEX] = self.nat
        self.nat_abd = np.radians([THUMB_NAT_ABD_DEG, 0, 0, 0, 0])
        # opposition turns the thumb pad toward the index: negative roll on the right hand, positive on the left (v7)
        self.nat_roll = np.radians(-THUMB_NAT_ROLL_DEG if hand.side == 'R' else THUMB_NAT_ROLL_DEG)
        x0[I_ABD], x0[I_ROLL] = self.nat_abd, self.nat_roll
        # home wrist X: GLB rest (+-0.105 m) puts the left hand over middle C, where the right hand plays.
        # Seat the hands around C3 / C5 instead (design choice; no inter-hand term in the solve yet).
        x0[0] = HOME_X[hand.side]
        self.home = x0
        self.nat_w = np.ones(15); self.nat_w[2] = 4.0   # thumb IP stays near straight; lower the hand instead of hooking
        # wrist position bounds (scene): above and in front of the keys
        self.lo[0:3] = [-0.75, 0.005, -0.03]
        self.hi[0:3] = [0.75, 0.13, 0.16]
        # fixed proxy layout: finger f, segment j, sample u (3 each) -> 45 spheres; palm 6x4; forearm 3
        fin, seg, uu, rad = [], [], [], []
        for f in range(5):
            for j in range(3):
                for u in (0.0, 0.5, 1.0):
                    fin.append(f); seg.append(j); uu.append(u); rad.append(self.seg_r[f, j])
        n_palm = len(self.palm_segs) * 4
        fin += [-1] * (n_palm + 3); seg += [-1] * (n_palm + 3); uu += [0] * (n_palm + 3)
        rad += [self.palm_r] * n_palm + [self.forearm_r] * 3
        self.sph_f, self.sph_j, self.sph_u, self.sph_r = map(np.array, (fin, seg, uu, rad))
        self.distal_tip = (self.sph_f >= 0) & (self.sph_j == 2) & (self.sph_u > 0)
        dep = np.zeros((6, NDOF), bool)          # rows owned by finger f (0..4) or the wrist (5)
        for f in range(5):
            dep[f, :8] = True; dep[f, 8 + f] = True; dep[f, 13 + 3 * f:16 + 3 * f] = True
        dep[0, I_ROLL] = True
        dep[5, :8] = True
        self.dep = dep
        self.ff = (self.sph_f >= 0) & ~((self.sph_j == 0) & (self.sph_u == 0))
        self.ff_pairs = [(0, 1), (1, 2), (2, 3), (3, 4)]
        self.key_top = float((kb.rest_pos[:, 1] + kb.half[:, 1]).max())
        self.anchors = {}   # note id -> (tip-cloud vertex that touched first, its key-local position)
        self.ff_idx = [(np.nonzero(self.ff & (self.sph_f == f))[0], np.nonzero(self.ff & (self.sph_f == g))[0]) for f, g in self.ff_pairs]

    # ---- geometry -----------------------------------------------------------------------------
    def geometry(self, x):
        k = self.h.fk(x)
        R, P = k['R'], k['p']
        tips = [P[f, 2] + self.tips[f] @ R[f, 2].T for f in range(5)]
        tips_sub = np.vstack([P[f, 2] + self.tip_sub[f] @ R[f, 2].T for f in range(5)])
        ends = np.empty((5, 3, 2, 3))
        ends[:, :, 0] = P
        ends[:, 0, 1], ends[:, 1, 1] = P[:, 1], P[:, 2]
        tipy = self.h.calib['tipY'] - self.seg_r[:, 2]
        ends[:, 2, 1] = P[:, 2] + R[:, 2, :, 1] * tipy[:, None]
        u = np.array([0.0, 0.5, 1.0])
        fsph = ends[:, :, None, 0] + u[None, None, :, None] * (ends[:, :, None, 1] - ends[:, :, None, 0])
        Rw, pw = k['wrist_R'], k['wrist_p']
        pa = pw + self.palm_segs[:, 0] @ Rw.T
        pb = pw + self.palm_segs[:, 1] @ Rw.T
        palm = pa[:, None] + U4[None, :, None] * (pb - pa)[:, None]
        arm = pw + np.array([0.25, 0.6, 1.0])[:, None] * (k['forearm_p'] - pw)
        sph = np.vstack([fsph.reshape(-1, 3), palm.reshape(-1, 3), arm])
        return k, tips, tips_sub, sph

    def contact_point(self, tip_world, n):
        h = tip_world @ n
        w = np.exp(-(h - h.min()) / SOFTMIN_M)
        c = (w[:, None] * tip_world).sum(0) / w.sum()
        return c + n * (h.min() - c @ n)     # lateral position smooth, height = true lowest point

    def states(self, t):
        return [self.s.finger_state(self.side, f, t) for f in range(1, 6)]

    def context(self, t, near, x_ref, w_ref):
        states = self.states(t)
        angles = self.s.angles(near, t)
        ctx = {'t': t, 'states': states, 'near': near, 'frames': self.kb.frames(near, angles),
               'x_ref': x_ref, 'w_ref': w_ref, 'own': {}, 'target': {}, 'floor': {}}
        margin_s = np.full(len(self.sph_r), CLEAR_M)
        skip_s = np.zeros((len(self.sph_r), len(near)), bool)
        margin_t = np.empty(sum(self.n_sub))
        skip_t = np.zeros((len(margin_t), len(near)), bool)
        a = 0
        for f, (kind, info) in enumerate(states):
            b = a + self.n_sub[f]
            if kind == 'contact':
                ki = info['key']
                ctx['own'][f] = ki
                ctx['target'][f] = ('contact', ki, self.kb.frame(ki, self.s.key_angle(ki, t)), self.anchors.get(info['id']))
                skip_s[(self.sph_f == f) & self.distal_tip] |= (near == ki)
                skip_t[a:b] |= (near == ki)
                margin_t[a:b] = CLEAR_M * 0.5
            else:
                margin_t[a:b] = CLEAR_M + info['h']
                ctx['floor'][f] = self.key_top + info['h']
                margin_s[(self.sph_f == f) & (self.sph_j == 2)] = CLEAR_M + info['h']
                if info['approach'] is not None:
                    ki = info['approach']['key']
                    ctx['target'][f] = ('approach', ki, self.kb.frame(ki, self.s.key_angle(ki, t)), info['h'], info['pull'])
            a = b
        ctx.update(margin_s=margin_s, skip_s=skip_s, margin_t=margin_t, skip_t=skip_t)
        return ctx

    # ---- residuals (row layout must match jacobian) ------------------------------------------
    def residual(self, x, ctx):
        k, tips, tips_sub, sph = self.geometry(x)
        near = ctx['near']
        pts = np.vstack([sph, tips_sub])
        radii = np.concatenate([self.sph_r, np.zeros(len(tips_sub))])
        sd = self.kb.signed_distance(pts, radii, near, None, frames=ctx['frames'])
        ns = len(sph)
        pen_s = np.where(ctx['skip_s'], 0, np.maximum(0, ctx['margin_s'][:, None] - sd[:ns]))
        pen_t = np.where(ctx['skip_t'], 0, np.maximum(0, ctx['margin_t'][:, None] - sd[ns:])).max(1)
        res = []
        a = 0
        for f in range(5):
            tgt = ctx['target'].get(f)
            if tgt is None:
                res.append(np.zeros(3))
            elif tgt[0] == 'contact':
                ki, (R, o) = tgt[1], tgt[2]
                n = R[:, 1]
                cw = self.contact_point(tips[f], n)
                lc = R.T @ (cw - o)
                r_ = lc - self.kb.project(ki, lc)
                if tgt[3] is not None:              # held: the anchored skin point stays where it touched
                    vi, a_ = tgt[3]
                    lv = R.T @ (tips[f][vi] - o)
                    r_[[0, 2]] = (lv - np.clip(lv, a_ - SLIP_M, a_ + SLIP_M))[[0, 2]]
                res.append(r_ * 1000 * W_CONTACT)
                mid = 0.5 * (self.kb.region_lo[ki][0] + self.kb.region_hi[ki][0])
                d = k['R'][f, 2][:, 1]
                elev = np.degrees(np.arcsin(np.clip(-d @ n, -1, 1)))
                # fingers 10-75 deg down. The upper bound was lost in an earlier row reshuffle (thumb hooked down).
                # Thumb capped at 60: 35 (lying on its side) dropped the palm into the keys (octave mesh 5.3 mm)
                # because the rig thumb has no CMC axial roll to turn its side down.
                lo_e, hi_e = (-5, THUMB_MAX_DEG) if f == 0 else (10, FINGER_MAX_DEG)
                rear = max(0.0, self.kb.region_lo[ki][2] - lc[2])   # depth into the rear (between-black) region
                res.append([np.hypot(0.3 * (lc[0] - mid), 0.05 * rear) * 1000,   # centre across the key (0.05 let a pad touch a black key 1 mm from its edge and roll off)
                             (max(0, lo_e - elev) + max(0, elev - hi_e)) * W_ORIENT])
            else:
                ki, (R, o), h = tgt[1], tgt[2], tgt[3]
                lc = R.T @ (self.contact_point(tips[f], R[:, 1]) - o)
                lo_r, hi_r = self.kb.region_lo[ki].copy(), self.kb.region_hi[ki].copy()
                lo_r[1] = hi_r[1] = lo_r[1] + h
                res.append((lc - np.clip(lc, lo_r, hi_r)) * 1000 * W_HOVER * tgt[4])
            b = a + self.n_sub[f]
            res.append([pen_t[a:b].max() * 1000 * W_COLL])
            # a free finger stays above the key-top plane, also in front of the keys (a released thumb
            # otherwise hung below the keys toward the player and hit the case instead of passing under)
            fl = ctx['floor'].get(f)
            res.append([0.0 if fl is None else max(0, fl - tips_sub[a:b, 1].min()) * 1000 * W_COLL])
            a = b
        res.append(pen_s.max(1) * 1000 * W_COLL)
        res.append(np.maximum(0, CLEAR_M - self.kb.body_distance(sph, self.sph_r)) * 1000 * W_COLL)
        for A, B in self.ff_idx:
            d = np.linalg.norm(sph[A][:, None] - sph[B][None], axis=-1) - self.sph_r[A][:, None] - self.sph_r[B][None]
            res.append([max(0, FF_CLEAR_M - d.min()) * 1000 * W_COLL])
        flex = x[I_FLEX]
        res.append(np.degrees(flex - self.nat) * W_NAT * self.nat_w)
        fl = flex.reshape(5, 3)
        res.append(np.degrees(fl[1:, 2] - 0.67 * fl[1:, 1]) * W_COUPLE)
        res.append(np.degrees(x[I_ABD] - self.nat_abd) * W_ABD)
        res.append(np.degrees(np.diff(x[I_ABD][1:])) * W_ABD)   # fingers 2-5 fan together, not apart
        res.append(np.degrees(x[I_ARM]) * 0.06)
        res.append(np.degrees(x[I_WRIST]) * 0.08)
        res.append([(x[1] - 0.055) * 1000 * 0.02])   # mild preference for the workshop wrist height
        res.append([np.degrees(x[I_ROLL] - self.nat_roll) * W_ABD])
        if ctx['x_ref'] is not None:
            d = x - ctx['x_ref']
            res.append(np.concatenate([d[:3] * 1000, np.degrees(d[3:])]) * ctx['w_ref'])
        return np.concatenate([np.ravel(r) for r in res])

    # ---- analytic Jacobian (rows match residual) ----------------------------------------------
    def _axes(self, x, k):
        """World axis, pivot and reach of every rotational DOF (arrays).
        sf: -2 moves everything incl. the forearm, -1 wrist + fingers, f: finger f points at level > sl."""
        h = self.h
        Ry = _rk(h._Ky, x[3])[0]; Rx = _rk(h._Kx, x[4])[0]
        Rf, Rw, pw = k['forearm_R'], k['wrist_R'], k['wrist_p']
        R, P = k['R'], k['p']
        cols = [3, 4, 5, 6, 7]; A = [[0.0, 1, 0], Ry @ [1.0, 0, 0], Ry @ Rx @ [0.0, 0, 1], Rf @ h.R_wrist @ h.wrist_flex_axis,
                                     Rf @ h.R_wrist @ _rk(h._Kwf, x[6])[0] @ h.wrist_dev_axis]
        piv = [pw] * 5; sf = [-2, -2, -2, -1, -1]; sl = [0] * 5
        for f in range(5):
            Rroll_T = _rk(h._Kroll, x[I_ROLL])[0].T if f == 0 else EYE3
            cols += [13 + 3 * f, 8 + f, 14 + 3 * f, 15 + 3 * f]
            A += [Rw @ h.R_joint[f, 0] @ h.flex_axes[f, 0], R[f, 0] @ Rroll_T @ h.abd_axes[f],
                  R[f, 0] @ h.R_joint[f, 1] @ h.flex_axes[f, 1], R[f, 1] @ h.R_joint[f, 2] @ h.flex_axes[f, 2]]
            piv += [P[f, 0], P[f, 0], P[f, 1], P[f, 2]]; sf += [f] * 4; sl += [0, 0, 1, 2]
            if f == 0:
                cols.append(I_ROLL); A.append(R[0, 0] @ [0.0, 1, 0]); piv.append(P[0, 0]); sf.append(0); sl.append(0)
        return np.array(cols), np.array(A, float), np.array(piv, float), np.array(sf), np.array(sl)

    def _pj(self, axes, pts, fing, lev):
        """d point / d x for points (N,3) with owner finger (N,) (-2 forearm, -1 wrist) and level (N,): (N,3,NDOF)."""
        cols, A, piv, sf, sl = axes
        pts = np.atleast_2d(pts); fing = np.broadcast_to(fing, len(pts)); lev = np.broadcast_to(lev, len(pts))
        M = (sf[None] == -2) | ((sf[None] == -1) & (fing[:, None] != -2)) | ((sf[None] == fing[:, None]) & (lev[:, None] > sl[None]))
        C = np.cross(A[None], pts[:, None] - piv[None]) * M[..., None]          # (N, n_ax, 3)
        J = np.zeros((len(pts), 3, NDOF))
        J[:, :, 0:3] = EYE3
        J[:, :, cols] = C.transpose(0, 2, 1)
        return J

    def _dj(self, axes, d, f):
        """d (unit direction of finger f's distal bone) / d x: rotations only."""
        cols, A, piv, sf, sl = axes
        M = (sf < 0) | (sf == f)
        J = np.zeros((3, NDOF))
        J[:, cols[M]] = np.cross(A[M], d).T
        return J

    def jacobian(self, x, ctx):
        """Analytic d residual / d x. Penalty kinks use the active branch; softmin weights are held fixed."""
        k, tips, tips_sub, sph = self.geometry(x)
        ax = self._axes(x, k)
        near, (Rk, ok) = ctx['near'], ctx['frames']
        kb = self.kb
        rows = []
        R, P = k['R'], k['p']
        tipy = self.h.calib['tipY'] - self.seg_r[:, 2]
        fi, ji = self.sph_f[:45], self.sph_j[:45]
        starts = P[fi, ji]
        ends = np.where((ji < 2)[:, None], P[fi, np.minimum(ji + 1, 2)], P[fi, 2] + R[fi, 2][:, :, 1] * tipy[fi][:, None])
        u = self.sph_u[:45, None, None]
        Jsph = np.empty((len(sph), 3, NDOF))
        Jsph[:45] = (1 - u) * self._pj(ax, starts, fi, ji) + u * self._pj(ax, ends, fi, np.where(ji < 2, ji + 1, 3))
        Jsph[45:-3] = self._pj(ax, sph[45:-3], -1, 0)
        Jsph[-3:] = self._pj(ax, sph[-3:], -2, 0)
        pts = np.vstack([sph, tips_sub])
        radii = np.concatenate([self.sph_r, np.zeros(len(tips_sub))])
        sd = kb.signed_distance(pts, radii, near, None, frames=ctx['frames'])
        ns = len(sph)
        val_s = np.where(ctx['skip_s'], -np.inf, ctx['margin_s'][:, None] - sd[:ns])
        val_t = np.where(ctx['skip_t'], -np.inf, ctx['margin_t'][:, None] - sd[ns:])

        def pen_row(p, kk, Jp):
            g = kb.sd_grad(p[None], near[[kk]], Rk[[kk]], ok[[kk]])[0]
            return -(g @ Jp) * 1000 * W_COLL

        a = 0
        for f in range(5):
            tgt = ctx['target'].get(f)
            if tgt is None:
                rows.append(np.zeros((3, NDOF)))
            else:
                ki, (Rkey, okey) = tgt[1], tgt[2]
                n = Rkey[:, 1]
                hh = tips[f] @ n
                w = np.exp(-(hh - hh.min()) / SOFTMIN_M); w /= w.sum()
                cs = (w[:, None] * tips[f]).sum(0)
                imin = int(np.argmin(hh))
                Jcs = self._pj(ax, cs, f, 3)[0]
                Jc = Jcs - np.outer(n, n @ Jcs) + np.outer(n, n @ self._pj(ax, tips[f][imin], f, 3)[0])
                c = cs + n * (hh.min() - cs @ n)
                lc = Rkey.T @ (c - okey)
                Jlc = Rkey.T @ Jc
                if tgt[0] == 'contact':
                    pr = kb.project(ki, lc)
                    outside = np.abs(lc - pr) > 1e-12
                    Jr = Jlc * outside[:, None]
                    if tgt[3] is not None:
                        vi, a_ = tgt[3]
                        lv = Rkey.T @ (tips[f][vi] - okey)
                        Jlv = Rkey.T @ self._pj(ax, tips[f][vi], f, 3)[0]
                        out_v = (lv < a_ - SLIP_M) | (lv > a_ + SLIP_M)
                        for cidx in (0, 2):
                            Jr[cidx] = Jlv[cidx] * out_v[cidx]
                    rows.append(Jr * 1000 * W_CONTACT)
                    mid = 0.5 * (kb.region_lo[ki][0] + kb.region_hi[ki][0])
                    rear = max(0.0, kb.region_lo[ki][2] - lc[2])
                    hy = np.hypot(0.3 * (lc[0] - mid), 0.05 * rear)
                    rA = np.zeros(NDOF)
                    if hy > 0:
                        rA = (0.09 * (lc[0] - mid) * Jlc[0] - (0.0025 * rear * Jlc[2] if rear > 0 else 0)) / hy * 1000
                    d = R[f, 2][:, 1]
                    s_ = np.clip(-d @ n, -1, 1)
                    elev = np.degrees(np.arcsin(s_))
                    delev = -np.degrees(1.0) * (n @ self._dj(ax, d, f)) / max(np.sqrt(1 - s_ * s_), 1e-6)
                    lo_e, hi_e = (-5, THUMB_MAX_DEG) if f == 0 else (10, FINGER_MAX_DEG)
                    rB = (-delev if elev < lo_e else delev if elev > hi_e else 0 * delev) * W_ORIENT
                    rows.append(np.vstack([rA, rB]))
                else:
                    hgt = tgt[3]
                    lo_r, hi_r = kb.region_lo[ki].copy(), kb.region_hi[ki].copy()
                    lo_r[1] = hi_r[1] = lo_r[1] + hgt
                    outside = (lc < lo_r) | (lc > hi_r)
                    rows.append(Jlc * outside[:, None] * 1000 * W_HOVER * tgt[4])
            b = a + self.n_sub[f]
            vt = val_t[a:b]
            i, kk = np.unravel_index(np.argmax(vt), vt.shape)
            rows.append((pen_row(tips_sub[a + i], kk, self._pj(ax, tips_sub[a + i], f, 3)[0]) if vt[i, kk] > 0 else np.zeros(NDOF))[None])
            fl = ctx['floor'].get(f)
            im = a + int(np.argmin(tips_sub[a:b, 1]))
            rows.append((-self._pj(ax, tips_sub[im], f, 3)[0][1] * 1000 * W_COLL if fl is not None and fl - tips_sub[im, 1] > 0 else np.zeros(NDOF))[None])
            a = b
        Js = np.zeros((ns, NDOF))
        kk = val_s.argmax(1); act = val_s[np.arange(ns), kk] > 0
        if act.any():
            g = kb.sd_grad(sph[act], near[kk[act]], Rk[kk[act]], ok[kk[act]])
            Js[act] = -np.einsum('pa,pak->pk', g, Jsph[act]) * 1000 * W_COLL
        rows.append(Js)
        bd = kb.body_distance(sph, self.sph_r)
        Jb = -np.einsum('pa,pak->pk', kb.body_grad(sph), Jsph) * 1000 * W_COLL
        Jb[CLEAR_M - bd <= 0] = 0
        rows.append(Jb)
        for A, B in self.ff_idx:
            dmat = np.linalg.norm(sph[A][:, None] - sph[B][None], axis=-1) - self.sph_r[A][:, None] - self.sph_r[B][None]
            i, j = np.unravel_index(np.argmin(dmat), dmat.shape)
            r = np.zeros(NDOF)
            if FF_CLEAR_M - dmat[i, j] > 0:
                v = sph[A[i]] - sph[B[j]]; v /= max(np.linalg.norm(v), 1e-12)
                r = -(v @ (Jsph[A[i]] - Jsph[B[j]])) * 1000 * W_COLL
            rows.append(r[None])
        deg = np.degrees(1.0)
        E = np.eye(NDOF)
        rows.append(E[13:28] * (deg * W_NAT * self.nat_w)[:, None])
        rows.append(np.stack([(E[13 + 3 * f + 2] - 0.67 * E[13 + 3 * f + 1]) * deg * W_COUPLE for f in range(1, 5)]))
        rows.append(E[8:13] * deg * W_ABD)
        rows.append(np.stack([(E[10 + i] - E[9 + i]) * deg * W_ABD for i in range(3)]))
        rows.append(E[3:6] * deg * 0.06)
        rows.append(E[6:8] * deg * 0.08)
        rows.append(E[1:2] * 1000 * 0.02)
        rows.append(E[I_ROLL:I_ROLL + 1] * deg * W_ABD)
        if ctx['x_ref'] is not None:
            rows.append(np.vstack([E[:3] * 1000, E[3:] * deg]) * ctx['w_ref'])
        return np.vstack(rows)

    def near_keys(self, x):
        k = self.h.fk(x)
        xs = np.concatenate([k['p'][:, :, 0].ravel(), [k['wrist_p'][0]]])
        return self.kb.near(xs.min() - 0.05, xs.max() + 0.05)

    def initial(self, x_prev, t, states):
        """Analytic warm start: shift the wrist so contacting/approaching pads sit over their targets."""
        x = x_prev.copy()
        k = self.h.fk(x)
        shifts = []
        for f, (kind, info) in enumerate(states):
            ev = info if kind == 'contact' else info['approach']
            if ev is None:
                continue
            ki = ev['key']
            tgt = self.kb.rest_pos[ki] + 0.5 * (self.kb.region_lo[ki] + self.kb.region_hi[ki])
            tip = k['p'][f, 2] + k['R'][f, 2] @ np.array([0, self.h.calib['tipY'][f] - 0.006, 0])
            shifts.append(tgt[[0, 2]] - tip[[0, 2]])
        if shifts:
            s = np.mean(shifts, 0)
            x[0] += s[0]; x[2] += np.clip(s[1], -0.03, 0.03)
        return np.clip(x, self.lo + 1e-9, self.hi - 1e-9)

    def _ls(self, x0, ctx, nfev):
        # loose tolerances (3-note smoke fixture: 4x faster, same contact error). max_nfev 20 was too few for
        # wide chords (octave chord stopped at 4-7 mm), so the cap is 60 and the tolerance ends easy solves early;
        # the joint trajectory solve refines what the early stop leaves.
        return least_squares(self.residual, x0, bounds=(self.lo, self.hi), method='trf', x_scale='jac',
                             jac=self.jacobian, args=(ctx,), max_nfev=nfev, xtol=KF_TOL, ftol=KF_TOL)

    def _solve_from(self, x_start, t, x_ref, w_ref):
        x0 = self.initial(x_start, t, self.states(t))
        near = self.near_keys(x0)
        r = self._ls(x0, self.context(t, near, x_ref, w_ref), 60)
        nfev = r.nfev
        near2 = self.near_keys(r.x)
        if not np.array_equal(near2, near):   # hand moved over other keys: re-solve with that set
            r = self._ls(r.x, self.context(t, near2, x_ref, w_ref), 30)
            nfev += r.nfev
        return r, nfev

    def badness(self, x, t):
        ev = self.evaluate(x, t)
        return max([e[1] for e in ev['contact'].values()] + [0]) + ev['proxyPen'][0] + ev['tipPen'][0]

    def solve_at(self, t, x_ref, w_ref, x_init=None):
        r, nfev = self._solve_from(x_ref if x_init is None else x_init, t, x_ref, w_ref)
        if any(k == 'contact' for k, _ in self.states(t)):
            # Two starts (warm, neutral hand), winner by the same total cost in one shared context. A
            # "restart only if bad" threshold let 0.2 mm start changes flip chord results by 2+ mm.
            r2, n2 = self._solve_from(self.home, t, x_ref, w_ref)
            nfev += n2
            near = np.union1d(self.near_keys(r.x), self.near_keys(r2.x))
            ctx = self.context(t, near, x_ref, w_ref)
            if np.sum(self.residual(r2.x, ctx) ** 2) < np.sum(self.residual(r.x, ctx) ** 2):
                r = r2
        return r.x, nfev

    def record_anchors(self, x, t):
        for nid, err, gap, lc, vi, av in self.evaluate(x, t)['contact'].values():
            if err < ANCHOR_OK_M:   # only lock a touch point the solve actually reached
                self.anchors.setdefault(nid, (vi, lc.copy()))

    def slip(self, ev):
        """Largest key-plane drift (m) of a held contact from its anchored touch point."""
        d = [np.linalg.norm((c[5] - self.anchors[c[0]][1])[[0, 2]]) for c in ev['contact'].values() if c[0] in self.anchors]
        return max(d, default=0.0)

    # ---- evaluation used for refinement and metrics --------------------------------------------
    def evaluate(self, x, t):
        """Contact error per contacting finger and worst proxy / tip-cloud penetration (metres, + = into)."""
        near = self.near_keys(x)
        ctx = self.context(t, near, None, 0)
        k, tips, tips_sub, sph = self.geometry(x)
        errs = {}
        for f, tgt in ctx['target'].items():
            if tgt[0] != 'contact':
                continue
            ki, (R, o) = tgt[1], tgt[2]
            h = tips[f] @ R[:, 1]
            vi = int(np.argmin(h))
            lc = R.T @ (tips[f][vi] - o)       # hard min: the lowest skin point of the tip
            nid = ctx['states'][f][1]['id']
            av = R.T @ (tips[f][self.anchors[nid][0]] - o) if nid in self.anchors else lc
            errs[f + 1] = (ctx['states'][f][1]['id'], float(np.linalg.norm(lc - self.kb.project(ki, lc))),
                           float(lc[1] - self.kb.region_lo[ki][1]), lc, vi, av)
        sd = self.kb.signed_distance(sph, self.sph_r, near, None, frames=ctx['frames'])
        sd[ctx['skip_s']] = 1
        worst = (0.0, None)
        if sd.size:
            i, kk = np.unravel_index(np.argmin(sd), sd.shape)
            worst = (float(max(0, -sd[i, kk])), {'finger': int(self.sph_f[i]) + 1, 'segment': int(self.sph_j[i]), 'key': int(near[kk]) + 21})
        tipw = (0.0, None)
        for f in range(5):
            sdt = self.kb.signed_distance(tips[f], np.zeros(len(tips[f])), near, None, frames=ctx['frames'])
            if f in ctx['own']:
                sdt[:, near == ctx['own'][f]] = 1
            v = float(max(0, -sdt.min())) if sdt.size else 0.0   # no key near the hand (or a NaN pose)
            if v > tipw[0]:
                tipw = (v, {'finger': f + 1, 'key': int(near[np.unravel_index(np.argmin(sdt), sdt.shape)[1]]) + 21})
        body = float(max(0, -self.kb.body_distance(sph, self.sph_r).min()))
        fingerw = (0.0, None)
        for f, g in self.ff_pairs:
            A, B = self.ff & (self.sph_f == f), self.ff & (self.sph_f == g)
            d = (np.linalg.norm(sph[A][:, None] - sph[B][None], axis=-1) - self.sph_r[A][:, None] - self.sph_r[B][None]).min()
            if -d > fingerw[0]:
                fingerw = (float(-d), {'fingers': [f + 1, g + 1]})
        return {'fingerPen': fingerw, 'contact': errs, 'proxyPen': worst, 'tipPen': tipw, 'bodyPen': body,
                'states': [s[0] for s in ctx['states']], 'geometry': (k, sph)}


def continuity_weight(dt):
    return 0.02 * float(np.clip(0.1 / max(dt, 1e-3), 1, 15))


def hold_slip_correct(hs, times, X):
    """Keep anchored skin points where they touched, on baked frames (no optimizer, stateless output).

    Interpolating joint angles between knots let held pads drift 1-3 mm. Step 1 shifts the wrist in the key plane
    by the weighted mean drift (the part all fingers share). Step 2 moves each held finger's own joints
    (abduction + three flexions) by a damped least-squares step that cancels its remaining x/z drift and keeps
    the anchored point's height. Weights ramp in over the press and out over the release, so nothing jumps.
    A hard version (finger joints solved exactly inside the optimizer and on every frame) was tried and made
    octave/chord-white worse (3.7-6 mm off, slip up to 6 mm) and 3-5x slower, so it was removed.
    """
    X = X.copy()

    def drifts(x, t):
        k = hs.h.fk(x); out = []
        for f in range(5):
            kind, e = hs.s.finger_state(hs.side, f + 1, t)
            if kind != 'contact' or e['id'] not in hs.anchors:
                continue
            vi, a0 = hs.anchors[e['id']]
            R, o = hs.kb.frame(e['key'], hs.s.key_angle(e['key'], t))
            d = (k['p'][f, 2] + k['R'][f, 2] @ hs.tips[f][vi]) - (o + R @ a0)
            # ramp over the whole press (a 10 ms ramp overshot: octave slip 1.4 -> 4.8 mm, pad 3 mm into the key)
            w = smoothstep((t - e['touch']) / max(e['on'] - e['touch'], 1e-3)) * (1 - smoothstep((t - e['off']) / max(e['end'] - e['off'], 1e-3)))
            out.append((f, vi, d, w))
        return out

    for i, t in enumerate(times):
        ds = drifts(X[i], t)
        wsum = sum(w for *_, w in ds)
        if wsum <= 0:
            continue
        X[i, [0, 2]] -= (sum(w * d for _, _, d, w in ds) / max(wsum, 1.0))[[0, 2]]
        for f, vi, d, w in drifts(X[i], t):
            cols = [8 + f, 13 + 3 * f, 14 + 3 * f, 15 + 3 * f]
            def point(x):
                k = hs.h.fk(x); return k['p'][f, 2] + k['R'][f, 2] @ hs.tips[f][vi]
            p0 = point(X[i]); J = np.empty((3, 4))
            for c, col in enumerate(cols):
                xx = X[i].copy(); xx[col] += 1e-4; J[:, c] = (point(xx) - p0) / 1e-4
            target = -w * np.array([d[0], 0.0, d[2]])        # cancel key-plane drift, keep the height
            dq = J.T @ np.linalg.solve(J @ J.T + 1e-6 * np.eye(3), target)
            X[i, cols] = np.clip(X[i, cols] + dq, hs.lo[cols], hs.hi[cols])
    return X


def solve_hand(hs, t0, t1):
    """Sequential keyframe solves (initial guess + touch anchors), then one joint solve over all knots."""
    timing = {}
    ts = hs.s.keyframe_times(hs.side, t0, t1)
    xs, nfev = [], 0
    x_prev = hs.home.copy()
    c0 = time.perf_counter()
    for i, t in enumerate(ts):
        w = continuity_weight(t - ts[i - 1]) if i else 0.01
        x, n = hs.solve_at(t, x_prev, w)
        nfev += n
        hs.record_anchors(x, t)
        xs.append(x); x_prev = x
    timing['keyframes'] = time.perf_counter() - c0
    c0 = time.perf_counter()
    knots, X, info = smooth_trajectory(hs, np.array(ts), np.array(xs))
    added = 0
    for _ in range(DENSE_ROUNDS):   # knots only see their own instant: add knots where the curve between them fails
        interp = PchipInterpolator(knots, X, axis=0)
        probe = np.arange(knots[0], knots[-1], 1 / 240)
        bad = []
        for t in probe:
            ev = hs.evaluate(interp(t), t)
            # collisions only: adding knots for slip too inserted hundreds (485 on chord-shapes) and the joint
            # solve could no longer fix them
            if ev['proxyPen'][0] + ev['tipPen'][0] + ev['fingerPen'][0] > DENSE_PEN_M and np.abs(knots - t).min() > 0.003:
                if not bad or t - bad[-1] > 0.01:
                    bad.append(t)
        if not bad:
            break
        added += len(bad)
        kt = np.sort(np.concatenate([knots, bad]))
        Xk = interp(kt)
        for i, t in enumerate(kt):   # new knots start from a real solve, not the colliding interpolation
            if t in bad:
                Xk[i], n = hs.solve_at(t, Xk[i], continuity_weight(0.01), x_init=Xk[i])
                nfev += n
        knots, X, info = smooth_trajectory(hs, kt, Xk)
    timing['joint'] = time.perf_counter() - c0
    info['denseKnotsAdded'] = added
    return knots, X, {'nfev': nfev, 'keyframes': len(ts), 'knots': len(knots), 'jointNfev': info['nfev'],
                      'jointCostBefore': info['cost0'], 'jointCostAfter': info['cost'], 'denseKnotsAdded': info['denseKnotsAdded'], 'timing': timing}


def smooth_trajectory(hs, ts, xs):
    """Minimise per-knot residuals + integrated squared acceleration over a knot grid, jointly.

    Knots: keyframe (phase) times plus a uniform 1/KNOT_HZ grid. Contact/collision/pose residuals are the
    per-keyframe ones (no continuity term); smoothness is w * second divided difference * sqrt(local dt),
    so the sum approximates the integral of acceleration^2 on a non-uniform grid.
    """
    grid = np.arange(ts[0], ts[-1], 1 / KNOT_HZ)
    grid = grid[np.abs(grid[:, None] - ts[None]).min(1) > 0.003]   # phase times win over nearby grid points
    knots = np.sort(np.concatenate([ts, grid]))
    X0 = PchipInterpolator(ts, xs, axis=0)(knots)
    K = len(knots)
    ctxs = [hs.context(t, hs.kb.near(*_xrange(hs, X0[i])), None, 0) for i, t in enumerate(knots)]
    sizes = [len(hs.residual(X0[i], c)) for i, c in enumerate(ctxs)]
    offs = np.concatenate([[0], np.cumsum(sizes)])
    # smoothness operator: rows (K-2)*NDOF, scaled to mm / deg
    unit = np.concatenate([np.full(3, 1000.0), np.full(NDOF - 3, np.degrees(1.0))])
    rows, cols, vals = [], [], []
    r = 0
    for i in range(1, K - 1):
        h0, h1 = knots[i] - knots[i - 1], knots[i + 1] - knots[i]
        a, b, c = 2 / (h0 * (h0 + h1)), -2 / (h0 * h1), 2 / (h1 * (h0 + h1))
        s = W_ACC * np.sqrt(0.5 * (h0 + h1))
        for d in range(NDOF):
            for j, v in ((i - 1, a), (i, b), (i + 1, c)):
                rows.append(r); cols.append(j * NDOF + d); vals.append(v * s * unit[d])
            r += 1
    S = sparse.csr_matrix((vals, (rows, cols)), shape=(r, K * NDOF))
    lo, hi = np.tile(hs.lo, K), np.tile(hs.hi, K)

    def fun(z):
        Z = z.reshape(K, NDOF)
        return np.concatenate([hs.residual(Z[i], ctxs[i]) for i in range(K)] + [S @ z])


    def jac(z):
        Z = z.reshape(K, NDOF)
        # analytic per-knot blocks (4x cheaper than grouped finite differences, same values off penalty kinks)
        J = sparse.block_diag([hs.jacobian(Z[i], ctxs[i]) for i in range(K)], format='csr')
        return sparse.vstack([J, S]).tocsr()

    z0 = np.clip(X0.ravel(), lo + 1e-9, hi - 1e-9)
    cost0 = 0.5 * float((fun(z0) ** 2).sum())
    res = least_squares(fun, z0, jac=jac, bounds=(lo, hi), method='trf', tr_solver='lsmr', x_scale='jac',
                        max_nfev=JOINT_NFEV, xtol=1e-6, ftol=1e-6)
    return knots, res.x.reshape(K, NDOF), {'nfev': res.nfev, 'cost0': cost0, 'cost': float(res.cost)}


def _xrange(hs, x):
    k = hs.h.fk(x)
    xs = np.concatenate([k['p'][:, :, 0].ravel(), [k['wrist_p'][0]]])
    return xs.min() - 0.07, xs.max() + 0.07
