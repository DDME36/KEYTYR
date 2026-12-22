"""KEYTYR V5 — Natural Hand Planning (Pre-IK Phrase, Depth, Articulation & Predictive Clearance).

Biomechanical foundations (see KEYTYR-V5-Natural-Hand-Planning-Report.md for full primary sources):
  - Engel, Flanders & Soechting (1997): anticipatory hand shaping & coarticulation (~350-550 ms
    ahead of diverging sequences; thumb-under starts internal CMC rotation several strokes early).
  - Furuya & Kinoshita: proximal-to-distal energy transfer via compliant wrist height & forearm
    pronation/supination rather than rigid single-height piston finger strokes.
  - Goebl & Palmer: distinct kinematics between curved struck touch (firm arch / stable DIP) and
    flatter pressed/lyrical touch (softer PIP/DIP, fleshy pad contact, smooth arm weight).
  - Schieber, Santello, Lang & Leijnse: juncturae tendinum spillover is strongest across digits
    3-4-5; real pianists maintain contextual posture memory rather than snapping back to rest.

All four V5 subsystems are modular and independently toggleable via motion_profile:
  1. PHRASE_PLAN_V5  (Phase 2): Adaptive-lookahead phrase segmentation + multi-candidate Viterbi DP
                                over wrist X/Y/Z, forearm roll, wrist flex/dev & palm arch.
  2. ADAPT_DEPTH_V5  (Phase 3): Context-aware multi-zone contact spots (front open, slot edge,
                                deep black-ready) coupled jointly into wrist depth planning.
  3. ARTIC_MEMORY_V5 (Phase 4): Distinct functional MCP/PIP/DIP & Thumb CMC/MCP/IP strike profiles
                                + inter-note finger shape memory & context-dependent rest (no fake waves).
  4. PRED_CLEAR_V5   (Phase 5): Predictive multi-phalanx (fingertip, pad, distal, middle, proximal)
                                black-key clearance corridors pre-IK & during GPU refinement.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import numpy as np
from scipy.ndimage import gaussian_filter1d

DEG = math.pi / 180.0
FPS = 60.0
CHORD_GROUP_S = 0.032

# Comfortable per-finger reach envelopes around home offset (metres) BEFORE the wrist needs to relocate.
# Derived from v8 rig anatomy (~115 mm natural hand span; thumb/pinky abduct comfortably wider than 2-4).
# Values are in hand-local signed lateral coordinates: (toward_thumb_m, toward_pinky_m).
COMFORT_LAT_M = {
    1: (0.032, 0.026),   # Thumb: comfortable palmar/radial freedom in 5-finger & Alberti zones
    2: (0.020, 0.018),   # Index: high independence
    3: (0.016, 0.016),   # Middle: hand center anchor
    4: (0.017, 0.018),   # Ring: moderate reach
    5: (0.024, 0.030),   # Pinky: comfortable outer/inward reach via mild wrist deviation
}
COMFORT_DEPTH_M = {
    1: (0.018, 0.020),   # (deeper -Z, shallower +Z)
    2: (0.024, 0.024),
    3: (0.025, 0.025),
    4: (0.024, 0.024),
    5: (0.022, 0.022),
}

# Context-driven functional strike joint profiles (degrees, fingers 2-5):
# (mcp_strike, pip_strike, dip_strike, mcp_prep, pip_prep, dip_prep, pre_lift_mm, rebound_mm)
# Biomechanics: MCP lifts/extends on prep (pr_mcp < st_mcp) while PIP stays curved/arched (pr_pip >= st_pip - 1 deg)
# so preparing for a repeated or brisk strike NEVER straightens the finger mid-gap!
STRIKE_PROFILES = {
    'curved_articulate': (22.0, 31.5, 20.0, 10.5, 32.0, 19.5, 11.5, 12.5),
    'flat_singing':      (26.5, 18.0,  9.5, 15.5, 18.5, 10.0,  5.0,  5.5),
    'legato_connected':  (24.0, 23.5, 13.5, 13.5, 24.0, 13.5,  6.2,  6.5),
    'staccato_detached': (20.5, 33.0, 21.0,  9.5, 34.0, 21.0, 14.0, 16.5),
    'chord_weight':      (25.0, 27.5, 19.0, 13.5, 27.5, 18.5,  9.5, 10.5),
    'repeated_note':     (21.5, 29.0, 18.0, 12.0, 29.5, 18.0,  8.5,  9.5),
    'black_key_arch':    (20.0, 30.0, 18.5, 10.0, 30.5, 18.5, 10.5, 11.0),
}

# Anatomical juncturae tendinum coupling matrix across fingers 2..5 (indices 0..3):
# Strongest between 3-4 and 4-5; index (2) has high independence (Schieber / Lang / Leijnse).
TENDON_COUPLE_25 = np.array([
    [0.00, 0.16, 0.04, 0.00],
    [0.14, 0.00, 0.44, 0.10],
    [0.04, 0.48, 0.00, 0.42],
    [0.00, 0.10, 0.40, 0.00],
], dtype=float)

# Baseline neutral resting finger flexion (only approached gradually during long gaps > 1.35 s).
LONG_REST_MCP = np.array([13.0, 14.0, 15.0, 16.0], dtype=float)
LONG_REST_PIP = np.array([19.5, 21.0, 22.5, 24.0], dtype=float)
LONG_REST_DIP = np.array([12.0, 13.0, 14.0, 15.0], dtype=float)


def is_black_key(k: int) -> bool:
    return (k + 9) % 12 in (1, 3, 6, 8, 10)


def key_black_neighbors(kb, k: int) -> Tuple[bool, bool]:
    """Return (has_left_black, has_right_black) for key index k in 0..87."""
    if not kb.white[k]:
        return False, False
    lb = (k > 0) and (not kb.white[k - 1])
    rb = (k < 87) and (not kb.white[k + 1])
    return lb, rb


def key_slot_kind(kb, k: int) -> int:
    """0 = black key, 1 = single-wall white key (C/E/F/B), 2 = double-wall narrow slot (D/G/A)."""
    if not kb.white[k]:
        return 0
    lb, rb = key_black_neighbors(kb, k)
    return int(lb) + int(rb)


def _kb_metrics(kb) -> dict:
    """Precompute keyboard Z landmarks from kb geometry (never hardcoded)."""
    bk = np.where(~kb.white)[0]
    wh = np.where(kb.white)[0]
    bk_front = float(np.median(kb.rest_pos[bk, 2] + kb.prim_c[bk, 0, 2] + kb.prim_h[bk, 0, 2]))
    bk_play_front = float(np.median(kb.rest_pos[bk, 2] + kb.region_hi[bk, 2]))
    bk_play_rear = float(np.median(kb.rest_pos[bk, 2] + kb.region_lo[bk, 2]))
    bk_top = float(np.median(kb.rest_pos[bk, 1] + kb.region_lo[bk, 1]))
    wh_front = float(np.median(kb.rest_pos[wh, 2] + kb.region_hi[wh, 2]))
    wh_apron_rear = float(np.median(kb.rest_pos[wh, 2] + kb.region_lo[wh, 2]))
    wh_top = float(np.median(kb.rest_pos[wh, 1] + kb.region_lo[wh, 1]))
    return {
        'bk_front': bk_front,
        'bk_play_front': bk_play_front,
        'bk_play_rear': bk_play_rear,
        'bk_top': bk_top,
        'wh_front': wh_front,
        'wh_apron_rear': wh_apron_rear,
        'wh_top': wh_top,
    }


def valid_spot_for_depth(kb, k: int, f: int, wanted_world_z: float,
                         allow_deep_slot: bool = True,
                         prefer_safe_x: bool = True) -> Tuple[np.ndarray, Tuple[float, float], int]:
    """Compute a physically valid contact spot on key k for finger f near wanted_world_z.

    Strictly respects kb.region_lo/hi (front wide region) and kb.region2_lo/hi (rear narrow region).
    Returns:
      spot_world (3,), (z_band_lo_world, z_band_hi_world), depth_zone (0=front_open, 1=slot_edge, 2=deep_slot/black)
    """
    R, o = kb.frame(k, 0.0)
    lo1, hi1 = kb.region_lo[k], kb.region_hi[k]
    lo2, hi2 = kb.region2_lo[k], kb.region2_hi[k]
    w_r1_lo = float(o[2] + lo1[2] + 0.003)
    w_r1_hi = float(o[2] + hi1[2] - 0.003)

    if not kb.white[k]:
        # Black key: pressable from front tip (-0.072) to mid-black (-0.102)
        z_lo = max(w_r1_lo, float(o[2] + hi1[2]) - 0.036)
        z_hi = w_r1_hi
        z = float(np.clip(wanted_world_z, z_lo, z_hi))
        x_loc = 0.5 * (lo1[0] + hi1[0])
        p = o + R @ np.array([x_loc, lo1[1], z - o[2]])
        return p, (z_lo, z_hi), 2

    # White key
    # Thumb (f==1) stays strictly in wide front apron (never wedged deep between black keys unless minimal).
    if f == 1 or (not kb.two[k]) or (not allow_deep_slot):
        z_lo = w_r1_lo
        z_hi = w_r1_hi
        z = float(np.clip(wanted_world_z, z_lo, z_hi))
        x_loc = 0.5 * (lo1[0] + hi1[0])
        p = o + R @ np.array([x_loc, lo1[1], z - o[2]])
        return p, (z_lo, z_hi), 0

    # Longer fingers (2-5) on two-region white key:
    # Front open zone: [w_r1_lo, w_r1_hi] (completely clear of black-key walls!)
    # Rear narrow zone: up to 24 mm inside region2 (still safely inside playable region2).
    slot_kind = key_slot_kind(kb, k)
    max_in_r2 = 0.022 if slot_kind == 2 else 0.028
    w_r2_hi = float(o[2] + hi2[2] - 0.002)
    w_r2_lo = max(float(o[2] + lo2[2] + 0.004), w_r2_hi - max_in_r2)

    if wanted_world_z >= w_r1_lo - 0.003:
        # Front open zone!
        z = float(np.clip(wanted_world_z, w_r1_lo, w_r1_hi))
        x_loc = 0.5 * (lo1[0] + hi1[0])
        # Subtle bias toward rear slot center as we near apron boundary so entry is smooth.
        if prefer_safe_x and z < w_r1_lo + 0.010:
            u = float(np.clip((w_r1_lo + 0.010 - z) / 0.010, 0.0, 1.0))
            x2 = 0.5 * (lo2[0] + hi2[0])
            x_loc = x_loc + 0.5 * u * (x2 - x_loc)
        p = o + R @ np.array([x_loc, lo1[1], z - o[2]])
        return p, (w_r1_lo, w_r1_hi), 0
    else:
        # Inside slot edge / deep rear region: strictly centered along narrow region2 midline!
        z = float(np.clip(wanted_world_z, w_r2_lo, w_r2_hi))
        x_loc = 0.5 * (lo2[0] + hi2[0])
        p = o + R @ np.array([x_loc, lo2[1], z - o[2]])
        zone = 1 if z >= w_r2_hi - 0.012 else 2
        return p, (w_r2_lo, w_r1_hi), zone


@dataclass
class StrikeGroup:
    idx: int
    t_on: float
    t_touch: float
    t_off: float
    events: List[Tuple[dict, int]]          # [(event_dict, finger_1to5), ...]
    held: List[Tuple[dict, int]]            # carried-over active holds from earlier groups
    velocities: List[float]
    mean_vel: float
    max_vel: float
    min_dur: float
    mean_dur: float
    has_black: bool
    all_black: bool
    has_slot2: bool                         # D/G/A narrow slot present
    has_thumb: bool
    key_xs: np.ndarray
    span_x: float
    span_st: int
    phrase_id: int = 0
    phrase_pos: float = 0.5
    ioi_prev: float = 0.5
    ioi_next: float = 0.5
    gap_prev: float = 0.2
    gap_next: float = 0.2
    lookahead_groups: int = 3
    lookahead_s: float = 0.55
    energy: float = 0.5
    legato_ratio: float = 0.5
    is_repeated: bool = False
    is_crossing_in: bool = False
    is_crossing_out: bool = False
    texture: str = 'legato_connected'


@dataclass
class HandCandidate:
    wx: float
    wy: float
    wz: float
    roll_deg: float
    wflex_deg: float
    wdev_deg: float
    arch_mode: float                        # 0.0 = flatter lyrical, 0.5 = balanced, 1.0 = high curved arch
    depth_zone: int                         # 0 = front_open, 1 = slot_edge, 2 = deep_black_ready
    spots: Dict[str, np.ndarray]            # {note_id: world spot}
    spot_bands: Dict[str, Tuple[float, float]]
    unary_cost: float = 0.0
    clear_strategy: str = 'none'


def _extract_groups(sch, kb, side: str, vel: Dict[str, float]) -> List[StrikeGroup]:
    """Extract chronological strike groups with held-note tracking, crossing detection, and adaptive lookahead."""
    raw = [(e, f) for f in range(1, 6) for e in sch.finger[side][f]]
    raw.sort(key=lambda ef: (ef[0]['on'], ef[0]['key'], ef[1]))
    if not raw:
        return []

    clusters: List[List[Tuple[dict, int]]] = []
    for ef in raw:
        if clusters and (ef[0]['on'] - clusters[-1][0][0]['on']) <= CHORD_GROUP_S:
            clusters[-1].append(ef)
        else:
            clusters.append([ef])

    groups: List[StrikeGroup] = []
    for idx, cl in enumerate(clusters):
        t_on = float(np.mean([e['on'] for e, _ in cl]))
        t_touch = float(min(e['touch'] for e, _ in cl))
        t_off = float(max(e['off'] for e, _ in cl))
        cl_ids = {e['id'] for e, _ in cl}
        held = [
            (e, f) for e, f in raw
            if e['id'] not in cl_ids and e['on'] < t_on - CHORD_GROUP_S and e['off'] > t_on + 0.025
        ]
        vels = [float(vel.get(e['id'], e.get('velocity', 0.55))) for e, _ in cl]
        durs = [max(0.03, float(e['off'] - e['on'])) for e, _ in cl]
        pitches = [int(e['key']) for e, _ in cl]
        xs = np.array([float(kb.rest_pos[e['key'], 0]) for e, _ in cl], dtype=float)
        all_pitches = pitches + [int(e['key']) for e, _ in held]
        all_xs = np.array([float(kb.rest_pos[p, 0]) for p in all_pitches], dtype=float)
        groups.append(StrikeGroup(
            idx=idx,
            t_on=t_on,
            t_touch=t_touch,
            t_off=t_off,
            events=cl,
            held=held,
            velocities=vels,
            mean_vel=float(np.mean(vels)),
            max_vel=float(np.max(vels)),
            min_dur=float(np.min(durs)),
            mean_dur=float(np.mean(durs)),
            has_black=any(not kb.white[e['key']] for e, _ in cl),
            all_black=all(not kb.white[e['key']] for e, _ in cl),
            has_slot2=any(key_slot_kind(kb, e['key']) == 2 for e, _ in cl),
            has_thumb=any(f == 1 for _, f in cl),
            key_xs=xs,
            span_x=float(all_xs.max() - all_xs.min()) if len(all_xs) else 0.0,
            span_st=int(max(all_pitches) - min(all_pitches)) if all_pitches else 0,
        ))

    # Populate inter-group timing, phrase segmentation, crossing flags, texture, and adaptive lookahead.
    n = len(groups)
    iois = np.array([groups[i + 1].t_on - groups[i].t_on for i in range(n - 1)], dtype=float) if n > 1 else np.array([0.5])
    for i, g in enumerate(groups):
        g.ioi_prev = float(g.t_on - groups[i - 1].t_on) if i > 0 else 0.8
        g.ioi_next = float(groups[i + 1].t_on - g.t_on) if i + 1 < n else 0.8
        g.gap_prev = float(g.t_touch - groups[i - 1].t_off) if i > 0 else 0.8
        g.gap_next = float(groups[i + 1].t_touch - g.t_off) if i + 1 < n else 0.8

        # Repeated note check (same key struck again quickly)
        if i > 0:
            prev_keys = {e['key'] for e, _ in groups[i - 1].events}
            cur_keys = {e['key'] for e, _ in g.events}
            if (prev_keys & cur_keys) and g.ioi_prev <= 0.42:
                g.is_repeated = True

        # Detect thumb-under / finger-over crossings across consecutive groups
        sgn = -1.0 if side == 'L' else 1.0
        if i > 0 and len(g.events) == 1 and len(groups[i - 1].events) == 1:
            e0, f0 = groups[i - 1].events[0]
            e1, f1 = g.events[0]
            dx_dir = sgn * (kb.rest_pos[e1['key'], 0] - kb.rest_pos[e0['key'], 0])
            # In natural hand order: increasing finger index moves in +sgn X direction.
            # Crossing occurs when finger index moves opposite to pitch direction (e.g. R: 3 -> 1 ascending, or 1 -> 3 descending)
            if ((f1 < f0 and dx_dir > 0.010) or (f1 > f0 and dx_dir < -0.010)) and g.ioi_prev < 0.55:
                g.is_crossing_in = True
                groups[i - 1].is_crossing_out = True

    # Segment into phrases using adaptive rest/leap boundaries (purely structural, zero hardcoded times)
    pid = 0
    phrase_starts = [0]
    for i in range(1, n):
        loc_slice = iois[max(0, i - 4):min(len(iois), i + 4)]
        loc_ioi = float(np.median(loc_slice)) if len(loc_slice) else 0.4
        leap_x = abs(float(groups[i].key_xs.mean() - groups[i - 1].key_xs.mean()))
        is_rest_break = (groups[i].gap_prev > max(0.32, 1.85 * loc_ioi)) and (len(groups[i].held) == 0)
        is_leap_break = (leap_x > 0.135) and (groups[i].gap_prev > 0.04) and (len(groups[i].held) == 0)
        if is_rest_break or is_leap_break:
            pid += 1
            phrase_starts.append(i)
        groups[i].phrase_id = pid
    phrase_starts.append(n)

    for p_idx in range(len(phrase_starts) - 1):
        a, b = phrase_starts[p_idx], phrase_starts[p_idx + 1]
        m = b - a
        for k in range(a, b):
            groups[k].phrase_pos = float(k - a) / max(1, m - 1) if m > 1 else 0.5

    # Smoothed local musical energy, legato overlap, texture, and adaptive lookahead horizon
    vels_arr = np.array([g.max_vel for g in groups], dtype=float)
    dens_arr = np.array([1.0 / max(0.08, min(g.ioi_prev, g.ioi_next)) for g in groups], dtype=float)
    energy_raw = np.clip(0.65 * vels_arr + 0.35 * np.clip((dens_arr - 1.5) / 8.0, 0.0, 1.0), 0.0, 1.0)
    if n >= 3:
        energy_sm = gaussian_filter1d(energy_raw, sigma=1.4, mode='nearest')
    else:
        energy_sm = energy_raw

    for i, g in enumerate(groups):
        g.energy = float(energy_sm[i])
        # Legato ratio from neighbor overlap / gap
        ov_next = float(np.clip((0.06 - g.gap_next) / 0.12, 0.0, 1.0))
        ov_prev = float(np.clip((0.06 - g.gap_prev) / 0.12, 0.0, 1.0))
        g.legato_ratio = 0.5 * (ov_next + ov_prev)

        # Classify group texture
        if len(g.events) >= 2:
            g.texture = 'chord_weight'
        elif g.is_repeated:
            g.texture = 'repeated_note'
        elif g.min_dur < 0.135 and g.gap_next > 0.055 and g.legato_ratio < 0.35:
            g.texture = 'staccato_detached'
        elif g.mean_vel < 0.52 and g.mean_dur > 0.28 and (not g.has_black) and g.legato_ratio > 0.35:
            g.texture = 'flat_singing'
        elif min(g.ioi_prev, g.ioi_next) < 0.17:
            g.texture = 'curved_articulate'
        elif g.has_black:
            g.texture = 'black_key_arch'
        else:
            g.texture = 'legato_connected'

        # Adaptive lookahead: scales dynamically with tempo, density, compact span, and upcoming leaps!
        loc_slice = iois[max(0, i - 3):min(len(iois), i + 4)]
        loc_ioi = float(np.median(loc_slice)) if len(loc_slice) else 0.40
        t_horizon = float(np.clip(0.42 + 0.65 * loc_ioi, 0.36, 1.30))
        h_cnt = 1
        x_lo_w = float(g.key_xs.min())
        x_hi_w = float(g.key_xs.max())
        for j in range(i + 1, min(n, i + 10)):
            dt_j = groups[j].t_on - g.t_on
            if groups[j].phrase_id != g.phrase_id and groups[j].gap_prev > 0.55:
                break
            x_lo_n = min(x_lo_w, float(groups[j].key_xs.min()))
            x_hi_n = max(x_hi_w, float(groups[j].key_xs.max()))
            compact = (x_hi_n - x_lo_n) <= 0.145
            leap_ahead = abs(float(groups[j].key_xs.mean() - g.key_xs.mean())) > 0.095
            if dt_j <= t_horizon or (compact and h_cnt < 7 and dt_j <= 1.55 * t_horizon) or (leap_ahead and h_cnt <= 2):
                h_cnt += 1
                x_lo_w, x_hi_w = x_lo_n, x_hi_n
                if h_cnt >= 8:
                    break
            else:
                break
        g.lookahead_groups = h_cnt
        g.lookahead_s = float(groups[min(n - 1, i + h_cnt - 1)].t_on - g.t_on) if h_cnt > 1 else t_horizon

    return groups


def _feasible_wrist_box(kb, g: StrikeGroup, off: np.ndarray, side: str,
                        spots: Dict[str, np.ndarray]) -> Tuple[float, float, float, float, float, float]:
    """Compute comfortable feasible wrist (x_lo, x_hi, x_center, z_lo, z_hi, z_center) for group g."""
    sgn = -1.0 if side == 'L' else 1.0
    all_ef = g.events + g.held
    req_xs, req_zs = [], []
    lo_xs, hi_xs, lo_zs, hi_zs = [], [], [], []

    for e, f in all_ef:
        sp = spots[e['id']]
        wx_nom = float(sp[0] - off[f - 1, 0])
        wz_nom = float(sp[2] - off[f - 1, 2])
        req_xs.append(wx_nom)
        req_zs.append(wz_nom)

        # Lateral comfort interval: tighter inside double-wall slots & tighter for held fingers
        c_th, c_pk = COMFORT_LAT_M[f]
        sk = key_slot_kind(kb, e['key'])
        slot_scale = 0.65 if (sk == 2 and sp[2] < -0.048) else 1.0
        is_held = (e, f) in g.held
        hold_scale = 0.72 if is_held else 1.0
        if sgn > 0:  # R hand: -X toward thumb, +X toward pinky
            dx_neg, dx_pos = c_th * slot_scale * hold_scale, c_pk * slot_scale * hold_scale
        else:        # L hand: +X toward thumb, -X toward pinky
            dx_neg, dx_pos = c_pk * slot_scale * hold_scale, c_th * slot_scale * hold_scale
        lo_xs.append(wx_nom - dx_neg)
        hi_xs.append(wx_nom + dx_pos)

        dz_deep, dz_shal = COMFORT_DEPTH_M[f]
        lo_zs.append(wz_nom - dz_deep * hold_scale)
        hi_zs.append(wz_nom + dz_shal * hold_scale)

    x_center = float(np.mean(req_xs))
    z_center = float(np.mean(req_zs))
    x_lo = float(max(lo_xs))
    x_hi = float(min(hi_xs))
    if x_lo > x_hi:
        # Wide chord exceeding single-finger comfort: relax symmetrically around midpoint
        mid = 0.5 * (x_lo + x_hi)
        x_lo, x_hi = mid - 0.006, mid + 0.006
        x_center = mid
    z_lo = float(max(lo_zs))
    z_hi = float(min(hi_zs))
    if z_lo > z_hi:
        mid = 0.5 * (z_lo + z_hi)
        z_lo, z_hi = mid - 0.006, mid + 0.006
        z_center = mid
    return x_lo, x_hi, x_center, z_lo, z_hi, z_center


def _build_candidates_for_group(
    groups: List[StrikeGroup],
    k_idx: int,
    kb,
    kbm: dict,
    side: str,
    off: np.ndarray,
    wy_base: float,
    *,
    use_depth: bool,
    use_clear: bool,
    base_spots: Optional[Dict[str, np.ndarray]] = None,
) -> List[HandCandidate]:
    """Generate diverse, anatomically valid candidate hand poses for strike group k_idx."""
    g = groups[k_idx]
    n = len(groups)
    sgn = -1.0 if side == 'L' else 1.0

    # Context window over adaptive lookahead (plus immediate predecessor for backward continuity)
    win_a = max(0, k_idx - 2)
    win_b = min(n, k_idx + g.lookahead_groups)
    win_groups = groups[win_a:win_b]
    win_has_black = any(wg.has_black for wg in win_groups)
    near_has_black = any(groups[j].has_black for j in range(max(0, k_idx - 1), min(n, k_idx + 3)))
    pure_white_phrase = not win_has_black

    # Compute window centroid for wrist X and wrist Z (weighted by proximity & thumb depth anchor)
    w_xs, w_zs, w_ws, w_zws = [], [], [], []
    for j in range(win_a, win_b):
        dt_w = abs(groups[j].t_on - g.t_on)
        decay = math.exp(-dt_w / max(0.25, g.lookahead_s))
        for e, f in groups[j].events:
            w_xs.append(float(kb.rest_pos[e['key'], 0] - off[f - 1, 0]))
            w_ws.append(decay * (1.2 if j == k_idx else 1.0))
            # Nominal comfortable spot Z for window depth consensus:
            # thumb prefers front apron (~-0.020), black keys need ~-0.082, long fingers adapt freely!
            if not kb.white[e['key']]:
                nom_sz = kbm['bk_play_front'] - 0.010
                zw = decay * 1.8
            elif f == 1:
                nom_sz = kbm['wh_front'] - 0.008
                zw = decay * 1.5
            else:
                nom_sz = kbm['wh_apron_rear'] + (0.006 if win_has_black else 0.016)
                zw = decay * 0.85
            w_zs.append(float(nom_sz - off[f - 1, 2]))
            w_zws.append(zw)
    wx_window = float(np.average(w_xs, weights=w_ws)) if w_xs else 0.0
    wz_window = float(np.average(w_zs, weights=w_zws)) if w_zs else 0.0

    # Phrase-level compact zone anchor: if the surrounding phrase segment spans <= 155 mm (single hand position),
    # compute its calm median wrist X so Alberti bass & compact patterns don't drift back-and-forth!
    p_lo, p_hi = k_idx, k_idx
    xk_lo, xk_hi = float(g.key_xs.min()), float(g.key_xs.max())
    while p_lo > 0 and groups[p_lo - 1].phrase_id == g.phrase_id:
        nx_lo = min(xk_lo, float(groups[p_lo - 1].key_xs.min()))
        nx_hi = max(xk_hi, float(groups[p_lo - 1].key_xs.max()))
        if nx_hi - nx_lo <= 0.160:
            p_lo -= 1; xk_lo, xk_hi = nx_lo, nx_hi
        else:
            break
    while p_hi + 1 < n and groups[p_hi + 1].phrase_id == g.phrase_id:
        nx_lo = min(xk_lo, float(groups[p_hi + 1].key_xs.min()))
        nx_hi = max(xk_hi, float(groups[p_hi + 1].key_xs.max()))
        if nx_hi - nx_lo <= 0.160:
            p_hi += 1; xk_lo, xk_hi = nx_lo, nx_hi
        else:
            break
    p_xs = [float(kb.rest_pos[e['key'], 0] - off[f - 1, 0]) for j in range(p_lo, p_hi + 1) for e, f in groups[j].events]
    wx_phrase_anchor = float(np.median(p_xs)) if len(p_xs) >= 3 else wx_window

    # Lookahead future target X (strictly forward groups for anticipatory positioning)
    fwd_xs, fwd_ws = [], []
    for j in range(k_idx + 1, win_b):
        dt_f = groups[j].t_on - g.t_on
        decay = math.exp(-dt_f / max(0.22, g.lookahead_s))
        for e, f in groups[j].events:
            fwd_xs.append(float(kb.rest_pos[e['key'], 0] - off[f - 1, 0]))
            fwd_ws.append(decay)
    wx_future = float(np.average(fwd_xs, weights=fwd_ws)) if fwd_xs else wx_window

    # Depth zones to evaluate (Phase 3)
    # Zone 0: Front Open (white keys well in front of black walls, ~-0.028..-0.038 m)
    # Zone 1: Slot Edge (white keys right near black-key front ~-0.052..-0.058 m; smooth black reach)
    # Zone 2: Deep Black-Ready (white keys inside slot ~-0.066..-0.074 m; black keys mid ~-0.086 m)
    if use_depth:
        # Derive target wrist Z for each depth zone from finger offsets
        # Target middle-finger contact Z in world coordinates:
        #   zone 0 (front open): wh_apron_rear + 0.016 ≈ -0.034 m (completely clear of black flanks!)
        #   zone 1 (slot edge):  bk_front - 0.002      ≈ -0.056 m (ready for adjacent black keys!)
        #   zone 2 (deep ready): bk_play_front - 0.008 ≈ -0.078 m (comfortable for black chords/thumb-in)
        z_zone_targets = [
            kbm['wh_apron_rear'] + 0.016,
            kbm['bk_front'] - 0.002,
            kbm['bk_play_front'] - 0.008,
        ]
        # Prune irrelevant zones to keep candidate count lean (<=15) & physically focused
        if g.all_black:
            zones_to_try = [1, 2]
        elif g.has_black:
            zones_to_try = [1, 2]
        elif pure_white_phrase:
            zones_to_try = [0, 1]
        else:
            zones_to_try = [0, 1, 2]
    else:
        zones_to_try = [-1]   # legacy base_spots mode

    # Finger weight distribution -> natural forearm pronation/supination & wrist deviation
    f_idx_arr = np.array([f for _, f in g.events], dtype=float)
    f_bias = float(np.mean((f_idx_arr - 3.0) / 2.0))   # -1=thumb .. 0=middle .. +1=pinky
    chord_wide = 1.0 if (g.span_st >= 8 or (1 in f_idx_arr and 5 in f_idx_arr)) else 0.0
    # Natural roll: pronate slightly toward thumb, supinate slightly toward pinky (damped on wide chords)
    base_roll = -sgn * (8.5 * f_bias) * (1.0 - 0.65 * chord_wide)
    if g.is_crossing_in or g.is_crossing_out:
        base_roll += -sgn * 4.5   # gentle pronation assisting thumb-under/over arc

    # Musical height & posture presets driven by dynamics, articulation, black-key elevation, and phrase contour:
    # Real pianists vary wrist height noticeably across soft singing, loud chord drops, crisp staccato, and phrase rises!
    # Contour boost: gentle arch peaking near phrase middle/climax (phrase_pos ~ 0.55)
    contour = math.sin(math.pi * g.phrase_pos)
    blk_elev = 0.006 if g.has_black else 0.0
    vel_centered = g.max_vel - 0.55

    if g.texture == 'flat_singing':
        y_modes = [(-0.013 + blk_elev + 0.005 * contour, -6.5, 0.15), (-0.004 + blk_elev, -1.5, 0.35)]
    elif g.texture == 'chord_weight':
        # Loud chords sink deeply into keybed with firm arch; softer chords stay supple
        drop = -0.014 - 0.010 * max(0.0, vel_centered)
        y_modes = [(drop + blk_elev, -7.5 - 4.5 * max(0.0, vel_centered), 0.72),
                   (0.006 + blk_elev + 0.007 * contour, 3.0, 0.58)]
    elif g.texture == 'staccato_detached':
        y_modes = [(0.013 + blk_elev + 0.007 * contour, 8.0, 0.90),
                   (0.004 + blk_elev, 3.0, 0.78)]
    elif g.texture == 'curved_articulate':
        y_modes = [(0.007 + blk_elev + 0.008 * contour, 4.5, 0.80),
                   (-0.007 + blk_elev, -2.5, 0.62)]
    else:
        # Legato / repeated / black_key_arch: offer both weighted lower & buoyant higher phrasing options
        y_low = -0.010 - 0.007 * max(0.0, vel_centered) + blk_elev
        y_hi = 0.009 + 0.008 * contour + blk_elev
        y_modes = [(y_low, -5.0, 0.38 if not g.has_black else 0.65),
                   (y_hi, 5.0, 0.72)]

    candidates: List[HandCandidate] = []
    for zone in zones_to_try:
        spots: Dict[str, np.ndarray] = {}
        spot_bands: Dict[str, Tuple[float, float]] = {}
        clear_strat = 'none'

        if zone == -1 and base_spots is not None:
            for e, f in g.events + g.held:
                spots[e['id']] = base_spots[e['id']].copy()
                spot_bands[e['id']] = (float(spots[e['id']][2] - 0.010), float(spots[e['id']][2] + 0.010))
            eff_zone = 1
        else:
            eff_zone = zone
            # Compute target wrist Z implied by this depth zone
            wz_zone = z_zone_targets[zone] - float(off[2, 2])
            # If any simultaneous black key is active, ensure wrist is deep enough for that black key!
            if g.has_black:
                blk_reqs = []
                for e, f in g.events:
                    if not kb.white[e['key']]:
                        tz = kbm['bk_play_front'] - (0.004 if zone == 1 else 0.016)
                        blk_reqs.append(tz - float(off[f - 1, 2]))
                if blk_reqs:
                    wz_zone = min(wz_zone, float(np.mean(blk_reqs)))
            # If wide chord with thumb + pinky on white keys, pull slightly shallower for comfortable span
            if chord_wide and not g.has_black and zone == 0:
                wz_zone += 0.006

            allow_deep = (zone >= 1)
            for e, f in g.events + g.held:
                want_z = wz_zone + float(off[f - 1, 2])
                # Phase 5 Predictive Clearance: prefer shallow open apron on narrow D/G/A slots when zone==0
                if use_clear and kb.white[e['key']] and key_slot_kind(kb, e['key']) == 2 and zone == 0:
                    want_z = max(want_z, kbm['wh_apron_rear'] + 0.010)
                    clear_strat = 'spot_shallow'
                sp, band, _ = valid_spot_for_depth(kb, e['key'], f, want_z, allow_deep_slot=allow_deep, prefer_safe_x=True)
                spots[e['id']] = sp
                spot_bands[e['id']] = band

        x_lo, x_hi, x_cen, z_lo, z_hi, z_cen = _feasible_wrist_box(kb, g, off, side, spots)

        # Lateral wrist X candidates:
        #   1) Phrase-zone compact anchor (keeps Alberti bass / 5-finger patterns calm like a human pianist!)
        #   2) Window anchor (clamped into comfortable box)
        #   3) Anticipatory forward-biased anchor — prepares upcoming leap/crossing early!
        #   4) Group neutral center — fallback for wide chords / isolated leaps.
        wx_phr_c = float(np.clip(wx_phrase_anchor, x_lo, x_hi))
        wx_win_c = float(np.clip(wx_window, x_lo, x_hi))
        wx_fwd_c = float(np.clip(0.55 * wx_window + 0.45 * wx_future, x_lo, x_hi))
        wx_opts = [wx_phr_c]
        if abs(wx_win_c - wx_phr_c) > 0.006:
            wx_opts.append(wx_win_c)
        if abs(wx_fwd_c - wx_win_c) > 0.007 and abs(wx_fwd_c - wx_phr_c) > 0.007:
            wx_opts.append(wx_fwd_c)
        if all(abs(x_cen - o) > 0.010 for o in wx_opts):
            wx_opts.append(x_cen)

        # Wrist depth Z: offer BOTH window-anchored steady depth (eliminates Alberti/scale Z pumping!)
        # AND local centered depth when distinct.
        wz_win_c = float(np.clip(wz_window, z_lo, z_hi))
        wz_opts = [wz_win_c]
        if abs(z_cen - wz_win_c) > 0.010:
            wz_opts.append(float(np.clip(z_cen, z_lo, z_hi)))

        for wx_c in wx_opts:
            # Wrist deviation follows small lateral offset between hand center and struck centroid
            dev_deg = float(np.clip(sgn * (x_cen - wx_c) * 140.0, -9.5, 9.5))
            for wz_c in wz_opts:
              for dy, wf_deg, arch_m in y_modes:
                wy_c = wy_base + dy
                roll_c = base_roll
                strat_c = clear_strat

                # Phase 5: if a narrow D/G/A slot is struck deep (zone >= 1), slightly elevate wrist & arch
                # so proximal & middle phalanges ride cleanly above adjacent black-key crowns!
                if use_clear and g.has_slot2 and eff_zone >= 1:
                    wy_c += 0.0045
                    arch_m = min(0.95, arch_m + 0.14)
                    if strat_c == 'none':
                        strat_c = 'wrist_elev_arch'

                # Unary biomechanical cost
                cost_reach = 0.0
                cost_bk_wall = 0.0
                for e, f in g.events + g.held:
                    sp = spots[e['id']]
                    dx_f = (sp[0] - (wx_c + off[f - 1, 0]))
                    dz_f = (sp[2] - (wz_c + off[f - 1, 2]))
                    c_th, c_pk = COMFORT_LAT_M[f]
                    lim_x = (c_pk if (sgn * dx_f) >= 0 else c_th)
                    dz_deep, dz_shal = COMFORT_DEPTH_M[f]
                    lim_z = dz_shal if dz_f >= 0 else dz_deep
                    over_x = max(0.0, abs(dx_f) - lim_x)
                    over_z = max(0.0, abs(dz_f) - lim_z)
                    # Mild quadratic comfort inside envelope + steep penalty beyond comfortable reach
                    cost_reach += 160.0 * (dx_f * dx_f) + 180.0 * (dz_f * dz_f) + 6500.0 * (over_x * over_x + over_z * over_z)

                    # Phase 5 / Phase 3: Black-key wall clearance cost on white keys inside slots
                    if kb.white[e['key']]:
                        sk = key_slot_kind(kb, e['key'])
                        in_slot_m = max(0.0, (kbm['bk_front'] + 0.006) - float(sp[2]))
                        if in_slot_m > 0.0:
                            # Penalize entering narrow D/G/A slots unnecessarily, especially on pure-white passages!
                            slot_w = 2.4 if sk == 2 else 0.9
                            if pure_white_phrase:
                                slot_w *= 2.8
                            elif not near_has_black:
                                slot_w *= 1.8
                            # Entering a slot at a lateral angle (|dx_f|) scrapes black-key sidewalls!
                            lat_scrape = (abs(dx_f) * 1000.0) ** 2 * (0.045 if use_clear else 0.015)
                            cost_bk_wall += slot_w * ((in_slot_m * 1000.0) ** 2 * 0.018 + lat_scrape)

                # Depth zone natural preference (Phase 3):
                cost_depth_ctx = 0.0
                if use_depth:
                    if pure_white_phrase and eff_zone >= 1:
                        cost_depth_ctx += 3.2 * eff_zone
                    elif g.has_black and eff_zone == 0:
                        cost_depth_ctx += 4.5
                    elif g.has_thumb and near_has_black and eff_zone == 0:
                        # Thumb on white key right next to black keys works smoothly at slot_edge (zone 1)
                        cost_depth_ctx += 1.4
                    if chord_wide and not g.has_black and eff_zone == 2:
                        cost_depth_ctx += 2.6

                # Joint comfort cost
                cost_joint = 0.012 * (dev_deg ** 2) + 0.008 * (roll_c ** 2) + 0.015 * (wf_deg ** 2)

                # Forward lookahead readiness (exponentially weighted distance to future groups)
                cost_lookahead = 0.0
                if fwd_xs:
                    cost_lookahead = 120.0 * ((wx_c - wx_future) ** 2)

                # Musical phrasing fit: reward matching the primary expressive height for the texture
                # (first y_mode is primary musical choice; second gives DP freedom to smooth transitions)
                cost_music = 0.0 if dy == y_modes[0][0] else 0.45

                u_cost = cost_reach + cost_bk_wall + cost_depth_ctx + cost_joint + cost_lookahead + cost_music
                candidates.append(HandCandidate(
                    wx=wx_c, wy=wy_c, wz=wz_c,
                    roll_deg=roll_c, wflex_deg=wf_deg, wdev_deg=dev_deg,
                    arch_mode=arch_m, depth_zone=eff_zone,
                    spots=spots, spot_bands=spot_bands,
                    unary_cost=float(u_cost),
                    clear_strategy=strat_c,
                ))

    # Beam prune per group if needed (keep top 14 diverse candidates by unary cost)
    if len(candidates) > 14:
        candidates.sort(key=lambda c: c.unary_cost)
        candidates = candidates[:14]
    return candidates


def _solve_phrase_dp(
    groups: List[StrikeGroup],
    cand_lists: List[List[HandCandidate]],
    *,
    use_depth: bool,
) -> List[HandCandidate]:
    """Exact Viterbi DP over all strike groups minimizing unary + transition biomechanical costs.

    Tracks previous move direction gently via beam-1 state extension or direct C1/C2 pairwise cost
    to suppress unnecessary lateral chasing in compact zones AND fore-aft depth pumping!
    """
    n = len(groups)
    if n == 0:
        return []
    dp: List[np.ndarray] = [np.array([c.unary_cost for c in cand_lists[0]], dtype=float)]
    back: List[np.ndarray] = [np.zeros(len(cand_lists[0]), dtype=int)]

    for k in range(1, n):
        g_prev, g_cur = groups[k - 1], groups[k]
        prev_cs, cur_cs = cand_lists[k - 1], cand_lists[k]
        dt = max(0.04, g_cur.t_on - g_prev.t_on)
        same_phrase = (g_cur.phrase_id == g_prev.phrase_id)
        has_hold = len(g_cur.held) > 0
        held_ids = {e['id'] for e, _ in g_cur.held}
        prev_cost = dp[k - 1]
        cur_dp = np.full(len(cur_cs), np.inf, dtype=float)
        cur_bp = np.zeros(len(cur_cs), dtype=int)

        # Speed scaling: rapid moves penalize large wrist shifts much more heavily than slow phrase breaks
        inv_dt = min(6.0, 0.35 / dt) if same_phrase else 0.25

        for j, cc in enumerate(cur_cs):
            best_val = np.inf
            best_i = 0
            for i, pc in enumerate(prev_cs):
                dx = cc.wx - pc.wx
                dy = cc.wy - pc.wy
                dz = cc.wz - pc.wz
                adx = abs(dx)
                adz = abs(dz)

                # 1. Unnecessary lateral relocation penalty:
                # Stronger L1 Huber penalty discourages twitchy 3-22 mm wrist chasing inside compact zones!
                small_chasing = 95.0 * min(adx, 0.022) + 1250.0 * (dx * dx) * inv_dt
                # 2. Fore-aft depth pumping penalty (Phase 3): strongly discourages Z oscillation!
                z_pump_w = 2400.0 if use_depth else 1200.0
                z_cost = z_pump_w * (dz * dz) * inv_dt + (95.0 * min(adz, 0.020) if use_depth else 0.0)
                if use_depth and cc.depth_zone != pc.depth_zone and dt < 0.35:
                    z_cost += 2.2 * (0.35 / max(0.08, dt))
                # 3. Vertical & rotational continuity
                y_cost = 420.0 * (dy * dy) * (0.65 * inv_dt)
                rot_cost = (
                    0.018 * ((cc.roll_deg - pc.roll_deg) ** 2)
                    + 0.014 * ((cc.wflex_deg - pc.wflex_deg) ** 2)
                    + 0.020 * ((cc.wdev_deg - pc.wdev_deg) ** 2)
                ) * (0.5 + 0.5 * inv_dt)

                # 4. Held-finger pivot compatibility: if a finger stays held, penalize dragging its contact!
                hold_cost = 0.0
                if has_hold:
                    hold_cost = 1800.0 * (dx * dx + 1.5 * dz * dz)
                    for hid in held_ids:
                        if hid in pc.spots and hid in cc.spots:
                            dsp = cc.spots[hid] - pc.spots[hid]
                            hold_cost += 4500.0 * float(dsp[0] ** 2 + dsp[2] ** 2)

                # 5. Anti-reversal Z pumping lookback (using previous DP pointer!)
                rev_cost = 0.0
                if k >= 2 and same_phrase and use_depth:
                    pi = int(back[k - 1][i])
                    prev_dz = pc.wz - cand_lists[k - 2][pi].wz
                    if prev_dz * dz < -1e-6:
                        # Penalize immediate fore-aft direction reversal
                        rev_cost = 1800.0 * min(abs(prev_dz), adz) * inv_dt

                val = prev_cost[i] + cc.unary_cost + small_chasing + z_cost + y_cost + rot_cost + hold_cost + rev_cost
                if val < best_val:
                    best_val = val
                    best_i = i
            cur_dp[j] = best_val
            cur_bp[j] = best_i
        dp.append(cur_dp)
        back.append(cur_bp)

    chosen_idx = [0] * n
    chosen_idx[-1] = int(np.argmin(dp[-1]))
    for k in range(n - 2, -1, -1):
        chosen_idx[k] = int(back[k + 1][chosen_idx[k + 1]])
    return [cand_lists[k][chosen_idx[k]] for k in range(n)]


def _c2_hermite_interp(times: np.ndarray, t_knots: np.ndarray, v_knots: np.ndarray,
                       phrase_ids: np.ndarray) -> np.ndarray:
    """C2-smooth quintic/cubic piecewise interpolation across strike-group knots (zero overshoot!)."""
    nf = len(times)
    if len(t_knots) == 0:
        return np.zeros(nf, dtype=float)
    if len(t_knots) == 1:
        return np.full(nf, float(v_knots[0]), dtype=float)

    out = np.empty(nf, dtype=float)
    # Clamp before first & after last knot
    out[times <= t_knots[0]] = v_knots[0]
    out[times >= t_knots[-1]] = v_knots[-1]

    for k in range(len(t_knots) - 1):
        t0, t1 = float(t_knots[k]), float(t_knots[k + 1])
        v0, v1 = float(v_knots[k]), float(v_knots[k + 1])
        m = (times >= t0) & (times <= t1)
        if not m.any():
            continue
        dt = max(1e-5, t1 - t0)
        u = (times[m] - t0) / dt
        # If there is a long rest gap (>0.7s) between phrases, wait calmly then move in the final ~0.42s
        # so the hand moves purposefully like a pianist instead of creeping linearly for 2 seconds!
        if dt > 0.70 and phrase_ids[k + 1] != phrase_ids[k]:
            move_s = min(0.48, 0.55 * dt)
            t_start = t1 - move_s
            u = np.clip((times[m] - t_start) / max(1e-5, move_s), 0.0, 1.0)
        # Quintic minimum-jerk easing: zero velocity & zero acceleration at endpoints!
        s = u * u * u * (10.0 - 15.0 * u + 6.0 * u * u)
        out[m] = v0 + s * (v1 - v0)
    return out


def _synthesize_wrist_trajectories(
    groups: List[StrikeGroup],
    chosen: List[HandCandidate],
    times: np.ndarray,
    wy_base: float,
    kb,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Build C2-smooth 60 Hz wrist XYZ, flex, roll, dev, and confidence stiffness curves."""
    nf = len(times)
    t_k = np.array([g.t_on for g in groups], dtype=float)
    pid_k = np.array([g.phrase_id for g in groups], dtype=int)

    wx = _c2_hermite_interp(times, t_k, np.array([c.wx for c in chosen]), pid_k)
    wy = _c2_hermite_interp(times, t_k, np.array([c.wy for c in chosen]), pid_k)
    wz = _c2_hermite_interp(times, t_k, np.array([c.wz for c in chosen]), pid_k)
    roll = _c2_hermite_interp(times, t_k, np.array([c.roll_deg * DEG for c in chosen]), pid_k)
    wflex = _c2_hermite_interp(times, t_k, np.array([c.wflex_deg * DEG for c in chosen]), pid_k)
    wdev = _c2_hermite_interp(times, t_k, np.array([c.wdev_deg * DEG for c in chosen]), pid_k)

    # Add biomechanically grounded inter-strike wrist phrasing arcs (proximal-to-distal energy transfer):
    #   - Between separated strikes / leaps: gentle parabolic wrist rise peaking ~45% through air phase
    #     (scaled by leap distance + staccato/energy — NEVER random sine waves!)
    #   - Into high-velocity / chordal downbeats: smooth cushioned wrist sink & supple flexion follow-through
    for k in range(len(groups)):
        g = groups[k]
        # Strike cushioned weight yield (proximal-to-distal shock absorption per Furuya & Kinoshita)
        if g.max_vel > 0.25 or len(g.events) >= 2:
            amp_y = (0.0042 + 0.0095 * max(0.0, g.max_vel - 0.25)) * (1.35 if len(g.events) >= 2 else 1.0)
            if g.texture == 'staccato_detached':
                amp_y *= 0.60
            elif g.texture == 'flat_singing':
                amp_y *= 1.20
            # Asymmetric drop peaking ~22 ms after key bottom, then gentle buoyant bloom
            tau_pre = 0.045
            tau_post = min(0.17, max(0.065, 0.48 * g.ioi_next))
            dt_t = times - (g.t_on + 0.020)
            sig = np.where(dt_t < 0.0, tau_pre, tau_post)
            env = np.exp(-0.5 * (dt_t / sig) ** 2)
            wy -= amp_y * env
            wflex -= (amp_y * 480.0) * DEG * env   # natural wrist cushion flexion coupled to vertical sink

        # Inter-strike airborne phrasing arc / leap clearance
        if k + 1 < len(groups):
            gn = groups[k + 1]
            dt_g = gn.t_on - g.t_on
            gap_air = gn.t_touch - g.t_off
            leap_m = float(np.hypot(chosen[k + 1].wx - chosen[k].wx, chosen[k + 1].wz - chosen[k].wz))
            if dt_g > 0.07 and (gap_air > 0.015 or leap_m > 0.035):
                t_mid = 0.5 * (max(g.t_on + 0.025, g.t_off) + gn.t_touch)
                half_w = max(0.038, 0.42 * min(dt_g, 0.55))
                arc_h = 0.0
                if leap_m > 0.030:
                    arc_h = min(0.032, 0.006 + 0.105 * leap_m)
                elif g.texture == 'staccato_detached' or gap_air > 0.11:
                    arc_h = min(0.015, 0.004 + 0.026 * min(0.45, max(0.0, gap_air)))
                if arc_h > 0.001:
                    u = (times - t_mid) / half_w
                    env = np.exp(-0.5 * u * u) * (np.abs(u) < 2.6)
                    wy += arc_h * env
                    wflex += (arc_h * 420.0) * DEG * env

    # Keep wrist safely above keybed while preserving full expressive dynamic height range
    wy = np.maximum(wy, wy_base - 0.0145)
    # Mild C2 temporal polish so derivatives stay clean without flattening phrase dynamics
    wx = gaussian_filter1d(wx, sigma=1.2, mode='nearest')
    wy = gaussian_filter1d(wy, sigma=1.1, mode='nearest')
    wz = gaussian_filter1d(wz, sigma=1.6, mode='nearest')
    roll = gaussian_filter1d(roll, sigma=1.6, mode='nearest')
    wflex = gaussian_filter1d(wflex, sigma=1.5, mode='nearest')
    wdev = gaussian_filter1d(wdev, sigma=1.5, mode='nearest')

    # Per-frame confidence stiffness for gpu_refine:
    #   High lateral stiffness when wrist is intentionally anchored in a compact zone (prevents gpu_refine
    #   from sliding back into per-note chasing!); relaxed on wide chords (>7 st) so contact gap stays tiny!
    stiff = np.ones((nf, 3), dtype=float)
    stiff[:, 0] = 0.65   # X baseline
    stiff[:, 1] = 1.00   # Y phrasing fidelity
    stiff[:, 2] = 0.85   # Z adaptive depth fidelity
    for k, g in enumerate(groups):
        i0 = int(np.clip(round((g.t_touch - 0.10 - times[0]) * FPS), 0, nf - 1))
        i1 = int(np.clip(round((g.t_off + 0.08 - times[0]) * FPS), 0, nf - 1))
        if i1 < i0:
            continue
        # Compact zone: boost X anchor stiffness so Mozart Alberti / 5-finger passages stay calm!
        if g.span_st <= 7 and len(g.events) <= 2:
            stiff[i0:i1 + 1, 0] = np.maximum(stiff[i0:i1 + 1, 0], 1.25)
        # Wide chord / octave: relax X/Y/Z stiffness so fingers never miss outer keys!
        if g.span_st >= 9 or len(g.events) >= 3:
            stiff[i0:i1 + 1, :] = np.minimum(stiff[i0:i1 + 1, :], 0.25)

    stiff = gaussian_filter1d(stiff, sigma=3.0, axis=0, mode='nearest')
    wrist_xyz = np.column_stack([wx, wy, wz])
    return wrist_xyz, wflex, roll, wdev, stiff


def _build_finger_articulation_and_memory(
    sch,
    kb,
    side: str,
    groups: List[StrikeGroup],
    chosen: List[HandCandidate],
    times: np.ndarray,
    vel: Dict[str, float],
) -> Tuple[dict, dict]:
    """Phase 4: Functional MCP/PIP/DIP + Thumb CMC/MCP/IP strike profiles & inter-note shape memory.

    Produces per-frame contextual targets (no decorative sine waves!):
      - mem_mcp_deg, mem_pip_deg, mem_dip_deg, mem_abd_deg (nf, 4): contextual idle/transition shape
      - mem_w (nf, 4): shape-memory pull strength (high in short gaps, gentle in long rests)
      - strike_mcp_deg, strike_pip_deg, strike_dip_deg (nf, 4) & strike_w (nf, 4): functional strike posture
      - dip_ratio (nf, 5), dip_bias_deg (nf, 5): unlocks bounded independent DIP articulation!
      - thumb targets: th_cmc_deg, th_mcp_deg, th_ip_deg, th_abd_deg, th_roll_deg, th_w, cross_prep (nf,)
    """
    nf = len(times)
    sgn = -1.0 if side == 'L' else 1.0
    group_by_nid = {}
    cand_by_nid = {}
    for g, c in zip(groups, chosen):
        for e, _ in g.events:
            group_by_nid[e['id']] = g
            cand_by_nid[e['id']] = c

    # Per-frame strike targets & weights for fingers 2..5
    strike_mcp = np.zeros((nf, 4), dtype=float)
    strike_pip = np.zeros((nf, 4), dtype=float)
    strike_dip = np.zeros((nf, 4), dtype=float)
    strike_w = np.zeros((nf, 4), dtype=float)

    # Contextual shape-memory curves (replace fixed constant rest!)
    mem_mcp = np.tile(LONG_REST_MCP, (nf, 1))
    mem_pip = np.tile(LONG_REST_PIP, (nf, 1))
    mem_dip = np.tile(LONG_REST_DIP, (nf, 1))
    mem_w = np.full((nf, 4), 0.35, dtype=float)

    # Per-frame DIP functional target (ratio & bias) for all 5 fingers (thumb uses col 0)
    dip_ratio = np.full((nf, 5), 0.62, dtype=float)
    dip_ratio[:, 0] = 0.55
    dip_bias = np.zeros((nf, 5), dtype=float)

    profile_counts: Dict[str, int] = {}
    note_profile_info: Dict[str, dict] = {}

    for f in range(2, 6):
        fi = f - 2
        ev_list = sorted(sch.finger[side][f], key=lambda e: (e['on'], e['touch']))
        if not ev_list:
            continue

        # Classify each note's functional strike profile
        ev_prof = []
        for e in ev_list:
            g = group_by_nid.get(e['id'])
            c = cand_by_nid.get(e['id'])
            v = float(vel.get(e['id'], e.get('velocity', 0.55)))
            dur = max(0.03, float(e['off'] - e['on']))
            is_blk = not kb.white[e['key']]
            if g is not None:
                pname = g.texture
                # Refine per-note inside chords/mixed groups
                if is_blk and pname == 'flat_singing':
                    pname = 'black_key_arch'
                if g.span_st >= 9:
                    # Wide span naturally flattens fingers slightly for anatomical reach
                    pname = 'flat_singing' if not is_blk else 'legato_connected'
            else:
                pname = 'black_key_arch' if is_blk else 'legato_connected'
            profile_counts[pname] = profile_counts.get(pname, 0) + 1
            m_st, p_st, d_st, m_pr, p_pr, d_pr, lift_mm, reb_mm = STRIKE_PROFILES[pname]
            # Modulate gently by velocity & finger anatomical length (middle/ring slightly more curved than pinky)
            len_curl = (-1.2, 0.8, 1.4, -0.6)[fi]
            vel_scale = (v - 0.55) * 4.5
            # If DP chose high arch mode vs flatter lyrical mode, honor it continuously
            arch_shift = ((c.arch_mode - 0.55) * 9.0) if c is not None else 0.0
            st_mcp = float(np.clip(m_st + 0.35 * vel_scale - 0.25 * arch_shift, 12.0, 36.0))
            st_pip = float(np.clip(p_st + len_curl + 0.55 * vel_scale + arch_shift, 13.0, 40.0))
            st_dip = float(np.clip(d_st + 0.4 * len_curl + 0.40 * vel_scale + 0.65 * arch_shift, 6.0, 28.0))
            pr_mcp = float(np.clip(m_pr - 0.20 * arch_shift, 7.0, 26.0))
            pr_pip = float(np.clip(p_pr + len_curl + 0.85 * arch_shift, 13.0, 36.0))
            pr_dip = float(np.clip(d_pr + 0.35 * len_curl + 0.55 * arch_shift, 6.0, 24.0))
            ev_prof.append((e, pname, st_mcp, st_pip, st_dip, pr_mcp, pr_pip, pr_dip, lift_mm, reb_mm))
            note_profile_info[e['id']] = {
                'profile': pname,
                'pre_lift_mm': lift_mm,
                'rebound_mm': reb_mm,
                'st_mcp': st_mcp,
                'st_pip': st_pip,
                'st_dip': st_dip,
            }

        # Paint strike & preparation envelopes onto frames
        for idx_e, (e, pname, st_mcp, st_pip, st_dip, pr_mcp, pr_pip, pr_dip, lift_mm, reb_mm) in enumerate(ev_prof):
            t_touch = float(e['touch'])
            t_on = float(e['on'])
            t_off = float(e['off'])
            # Adaptive preparation lead time (120-260 ms depending on gap & velocity)
            prev_off = float(ev_prof[idx_e - 1][0]['off']) if idx_e > 0 else -1e9
            gap_avail = max(0.02, t_touch - prev_off)
            prep_lead = float(np.clip(min(0.24, 0.72 * gap_avail), 0.045, 0.24))
            t_prep = t_touch - prep_lead

            # Preparation phase: MCP poised slightly higher, PIP curved into strike arch
            m_prep = (times >= t_prep) & (times < t_touch)
            if m_prep.any():
                u = (times[m_prep] - t_prep) / max(1e-4, prep_lead)
                s_u = u * u * (3.0 - 2.0 * u)
                # Blend weight peaks right before touch
                w_p = 0.75 * s_u
                better = w_p >= strike_w[m_prep, fi]
                idxs = np.flatnonzero(m_prep)[better]
                strike_mcp[idxs, fi] = pr_mcp
                strike_pip[idxs, fi] = pr_pip
                strike_dip[idxs, fi] = pr_dip
                strike_w[idxs, fi] = w_p[better]

            # Active strike & hold phase: MCP drives key down, PIP/DIP hold functional profile
            m_act = (times >= t_touch) & (times <= t_off + 0.03)
            if m_act.any():
                u_press = np.clip((times[m_act] - t_touch) / max(0.015, t_on - t_touch), 0.0, 1.0)
                s_p = u_press * u_press * (3.0 - 2.0 * u_press)
                strike_mcp[m_act, fi] = pr_mcp + s_p * (st_mcp - pr_mcp)
                strike_pip[m_act, fi] = pr_pip + s_p * (st_pip - pr_pip)
                strike_dip[m_act, fi] = pr_dip + s_p * (st_dip - pr_dip)
                strike_w[m_act, fi] = 1.0
                # Set functional DIP target ratio & bias directly from profile (decouples flat vs curved!)
                dip_ratio[m_act, f - 1] = float(np.clip(st_dip / max(12.0, st_pip), 0.35, 0.80))
                dip_bias[m_act, f - 1] = st_dip - dip_ratio[m_act, f - 1] * st_pip

        # Inter-Note Shape Memory across gaps between uses of finger f!
        # Eliminates Symptom #2 (snapping back to fixed rest angles between notes).
        for idx_e in range(len(ev_prof)):
            e_cur, _, st_m1, st_p1, st_d1, pr_m1, pr_p1, pr_d1, _, _ = ev_prof[idx_e]
            # Span before first note (anticipatory warm-up up to 0.8s before first touch)
            if idx_e == 0:
                t_a = max(times[0], float(e_cur['touch']) - 0.85)
                t_b = float(e_cur['touch'])
                m = (times >= t_a) & (times <= t_b)
                if m.any():
                    u = (times[m] - t_a) / max(1e-4, t_b - t_a)
                    s_u = u * u * (3.0 - 2.0 * u)
                    mem_mcp[m, fi] = LONG_REST_MCP[fi] + s_u * (pr_m1 - LONG_REST_MCP[fi])
                    mem_pip[m, fi] = LONG_REST_PIP[fi] + s_u * (pr_p1 - LONG_REST_PIP[fi])
                    mem_dip[m, fi] = LONG_REST_DIP[fi] + s_u * (pr_d1 - LONG_REST_DIP[fi])
                    mem_w[m, fi] = 0.45 + 0.45 * s_u
                continue

            e_prev, _, st_m0, st_p0, st_d0, _, _, _, _, _ = ev_prof[idx_e - 1]
            t_a = float(e_prev['off'])
            t_b = float(e_cur['touch'])
            gap = t_b - t_a
            m = (times > t_a) & (times < t_b)
            if not m.any() or gap <= 0.0:
                continue
            u = (times[m] - t_a) / max(1e-4, gap)
            s_u = u * u * (3.0 - 2.0 * u)
            # Direct smooth interpolation from previous exit shape to upcoming prep shape
            interp_m = (st_m0 * 0.85) + s_u * (pr_m1 - st_m0 * 0.85)
            interp_p = st_p0 + s_u * (pr_p1 - st_p0)
            interp_d = st_d0 + s_u * (pr_d1 - st_d0)

            if gap <= 0.70:
                # Short gap: 95-100% shape retention! Keep PIP arched >= min(exit, prep) so finger never straightens!
                relax = 0.0
                w_m = 1.05
                interp_p = np.maximum(interp_p, min(st_p0, pr_p1) - 0.5)
                interp_d = np.maximum(interp_d, min(st_d0, pr_d1) - 0.5)
            elif gap <= 1.45:
                # Medium gap: partial mid-gap relaxation proportional to excess beyond 0.70s,
                # smoothly gathering back into upcoming prep shape!
                depth_rel = float(np.clip((gap - 0.70) / 1.05, 0.0, 0.50))
                mid_bell = np.sin(np.pi * u) ** 1.4
                relax = depth_rel * mid_bell
                w_m = 0.92 - 0.25 * relax
            else:
                # Long gap (>1.45s): ease smoothly into relaxed playing posture, then prepare ahead of next note
                mid_bell = np.clip(np.minimum(u * gap / 0.45, (1.0 - u) * gap / 0.55), 0.0, 1.0)
                relax = mid_bell
                w_m = 0.78 - 0.32 * relax

            mem_mcp[m, fi] = interp_m + relax * (LONG_REST_MCP[fi] - interp_m)
            mem_pip[m, fi] = interp_p + relax * (LONG_REST_PIP[fi] - interp_p)
            mem_dip[m, fi] = interp_d + relax * (LONG_REST_DIP[fi] - interp_d)
            mem_w[m, fi] = w_m

        # Hold memory gently for ~0.45s after last note before fading to rest
        e_last, _, st_ml, st_pl, st_dl, _, _, _, _, _ = ev_prof[-1]
        t_last = float(e_last['off'])
        m_tail = times > t_last
        if m_tail.any():
            u_t = np.clip((times[m_tail] - t_last) / 0.75, 0.0, 1.0)
            s_t = u_t * u_t * (3.0 - 2.0 * u_t)
            mem_mcp[m_tail, fi] = st_ml * 0.85 + s_t * (LONG_REST_MCP[fi] - st_ml * 0.85)
            mem_pip[m_tail, fi] = st_pl + s_t * (LONG_REST_PIP[fi] - st_pl)
            mem_dip[m_tail, fi] = st_dl + s_t * (LONG_REST_DIP[fi] - st_dl)
            mem_w[m_tail, fi] = 0.75 - 0.35 * s_t

    # Smooth contextual curves so gradients are C2-clean
    mem_mcp = gaussian_filter1d(mem_mcp, sigma=2.2, axis=0, mode='nearest')
    mem_pip = gaussian_filter1d(mem_pip, sigma=2.2, axis=0, mode='nearest')
    mem_dip = gaussian_filter1d(mem_dip, sigma=2.2, axis=0, mode='nearest')
    dip_ratio = gaussian_filter1d(dip_ratio, sigma=2.5, axis=0, mode='nearest')
    dip_bias = gaussian_filter1d(dip_bias, sigma=2.5, axis=0, mode='nearest')

    # Thumb contextual CMC/MCP/IP/ABD/ROLL & anticipatory thumb-under crossing preparation (Engel et al. 1997!)
    th_cmc = np.full(nf, 4.0, dtype=float)
    th_mcp = np.full(nf, 9.5, dtype=float)
    th_ip = np.full(nf, 5.5, dtype=float)
    th_abd = np.full(nf, 3.0, dtype=float)
    th_roll = np.full(nf, 8.5 if side == 'L' else -8.5, dtype=float)
    th_w = np.full(nf, 0.45, dtype=float)
    cross_prep = np.zeros(nf, dtype=float)

    for k, g in enumerate(groups):
        # Anticipatory thumb-under preparation: 220 ms BEFORE thumb strikes on a crossing-in!
        if g.is_crossing_in and g.has_thumb:
            t_target = g.t_touch
            t_start = max(times[0], t_target - 0.26)
            m = (times >= t_start) & (times <= g.t_on + 0.08)
            if m.any():
                u = np.clip((times[m] - t_start) / max(0.05, t_target - t_start), 0.0, 1.0)
                fade_out = np.clip((g.t_on + 0.08 - times[m]) / 0.08, 0.0, 1.0)
                env = np.sin(0.5 * np.pi * u) * fade_out
                cross_prep[m] = np.maximum(cross_prep[m], env)
                # Anticipatory thumb CMC tuck & internal axial rotation under palm
                th_cmc[m] += 7.5 * env
                th_mcp[m] += 4.5 * env
                th_roll[m] += (5.5 if side == 'L' else -5.5) * env
                th_w[m] = np.maximum(th_w[m], 0.85 * env)
        elif g.has_thumb:
            # Normal thumb strike: slightly firmer side-pad orientation when playing black keys or wide chords
            m = (times >= g.t_touch - 0.10) & (times <= g.t_off + 0.05)
            if m.any():
                if g.has_black:
                    th_cmc[m] = 6.5
                    th_mcp[m] = 11.5
                    th_ip[m] = 7.5
                elif g.span_st >= 8:
                    th_cmc[m] = -2.0
                    th_mcp[m] = 7.0
                    th_ip[m] = 4.0
                th_w[m] = np.maximum(th_w[m], 0.65)

    th_cmc = gaussian_filter1d(th_cmc, sigma=2.2, mode='nearest')
    th_mcp = gaussian_filter1d(th_mcp, sigma=2.2, mode='nearest')
    th_ip = gaussian_filter1d(th_ip, sigma=2.2, mode='nearest')
    th_roll = gaussian_filter1d(th_roll, sigma=2.2, mode='nearest')

    finger_ctx = {
        'mem_mcp_deg': mem_mcp,
        'mem_pip_deg': mem_pip,
        'mem_dip_deg': mem_dip,
        'mem_w': mem_w,
        'strike_mcp_deg': strike_mcp,
        'strike_pip_deg': strike_pip,
        'strike_dip_deg': strike_dip,
        'strike_w': strike_w,
        'dip_ratio': dip_ratio,
        'dip_bias_deg': dip_bias,
        'th_cmc_deg': th_cmc,
        'th_mcp_deg': th_mcp,
        'th_ip_deg': th_ip,
        'th_abd_deg': th_abd,
        'th_roll_deg': th_roll,
        'th_w': th_w,
        'cross_prep': cross_prep,
        'note_profiles': note_profile_info,
    }
    return finger_ctx, profile_counts


def _build_predictive_clearance(
    sch,
    kb,
    kbm: dict,
    side: str,
    spots: Dict[str, np.ndarray],
    times: np.ndarray,
) -> dict:
    """Phase 5: Predictive multi-phalanx black-key clearance corridors (ALL black-key neighbors).

    Generates smooth pre-IK approach/exit lift corridors, lateral centering targets inside narrow slots,
    and per-frame corridor gates used by Stage 1C (gpu_refine) at 120 Hz swept multi-phalanx checks.
    """
    nf = len(times)
    corridor_gate = np.zeros((nf, 5), dtype=float)
    hover_floor_mm = np.zeros((nf, 5), dtype=float)
    slot_center_x = np.zeros((nf, 5), dtype=float)
    slot_center_w = np.zeros((nf, 5), dtype=float)
    tip_overrides: Dict[str, dict] = {}
    strat_counts = {'approach_corridor': 0, 'exit_corridor': 0, 'slot_center': 0, 'single_wall_guard': 0}

    bk_front = kbm['bk_front']
    bk_top_mm = kbm['bk_top'] * 1000.0

    for f in range(1, 6):
        fi = f - 1
        ev_list = sorted(sch.finger[side][f], key=lambda e: (e['on'], e['touch']))
        for idx_e, e in enumerate(ev_list):
            k = int(e['key'])
            sp = spots.get(e['id'])
            if sp is None:
                continue
            sk = key_slot_kind(kb, k)
            # Check if this contact sits near or behind the black-key front line
            near_bk_z = float(sp[2]) < (bk_front + 0.014)
            deep_in_slot = float(sp[2]) < (bk_front + 0.002)

            if kb.white[k] and sk >= 1 and near_bk_z:
                # 1. Corridor gate covers entry ([touch - 160ms, touch + 30ms]) and exit ([off - 20ms, off + 150ms])
                t_in_a = float(e['touch']) - 0.165
                t_in_b = float(e['touch']) + 0.035
                t_out_a = float(e['off']) - 0.025
                t_out_b = float(e['off']) + 0.155
                strength = 1.0 if sk == 2 else 0.65
                if sk == 1:
                    strat_counts['single_wall_guard'] += 1

                for ta, tb in ((t_in_a, t_in_b), (t_out_a, t_out_b)):
                    m = (times >= ta) & (times <= tb)
                    if m.any():
                        u = (times[m] - ta) / max(1e-4, tb - ta)
                        bell = np.sin(np.pi * np.clip(u, 0.0, 1.0)) ** 0.75
                        corridor_gate[m, fi] = np.maximum(corridor_gate[m, fi], strength * bell)

                # 2. If entering/exiting a deep slot from/to a DIFFERENT key, shape a clean vertical corridor:
                #    lift slightly above black-key crown BEFORE sliding laterally!
                prev_diff = (idx_e > 0) and (ev_list[idx_e - 1]['key'] != k)
                next_diff = (idx_e + 1 < len(ev_list)) and (ev_list[idx_e + 1]['key'] != k)
                extra_lift_m = 0.0
                if deep_in_slot and (prev_diff or idx_e == 0):
                    # Approach corridor: hover above bk_top + 4.5 mm until ~55 ms before touch, then descend cleanly
                    t_c0 = float(e['touch']) - 0.16
                    t_c1 = float(e['touch']) - 0.045
                    if idx_e > 0:
                        t_c0 = max(t_c0, float(ev_list[idx_e - 1]['off']) + 0.01)
                    if t_c1 > t_c0 + 0.015:
                        m = (times >= t_c0) & (times <= t_c1)
                        if m.any():
                            u = (times[m] - t_c0) / max(1e-4, t_c1 - t_c0)
                            bell = np.sin(np.pi * np.clip(u, 0.0, 1.0)) ** 0.6
                            req_mm = bk_top_mm + (5.0 if sk == 2 else 3.0)
                            hover_floor_mm[m, fi] = np.maximum(hover_floor_mm[m, fi], req_mm * bell)
                            extra_lift_m = 0.0045 if sk == 2 else 0.0025
                            strat_counts['approach_corridor'] += 1

                if deep_in_slot and next_diff:
                    t_e0 = float(e['off']) + 0.025
                    t_e1 = min(float(e['off']) + 0.145, float(ev_list[idx_e + 1]['touch']) - 0.02)
                    if t_e1 > t_e0 + 0.015:
                        m = (times >= t_e0) & (times <= t_e1)
                        if m.any():
                            u = (times[m] - t_e0) / max(1e-4, t_e1 - t_e0)
                            bell = np.sin(np.pi * np.clip(u, 0.0, 1.0)) ** 0.6
                            req_mm = bk_top_mm + (4.5 if sk == 2 else 2.5)
                            hover_floor_mm[m, fi] = np.maximum(hover_floor_mm[m, fi], req_mm * bell)
                            strat_counts['exit_corridor'] += 1

                # 3. Gentle midline centering inside narrow D/G/A slots (keeps distal+middle phalanges off walls!)
                if deep_in_slot and sk == 2 and f >= 2:
                    mid_x = float(kb.rest_pos[k, 0] + 0.5 * (kb.region2_lo[k, 0] + kb.region2_hi[k, 0]))
                    m_slot = (times >= float(e['touch']) - 0.06) & (times <= float(e['off']) + 0.05)
                    if m_slot.any():
                        slot_center_x[m_slot, fi] = mid_x
                        slot_center_w[m_slot, fi] = np.maximum(slot_center_w[m_slot, fi], 1.0)
                        strat_counts['slot_center'] += 1

                if extra_lift_m > 0.0:
                    tip_overrides[e['id']] = {'pre_lift_extra_m': extra_lift_m}

            # 4. Also guard black-key approach/exit corridors when adjacent white keys are active
            elif not kb.white[k]:
                m = (times >= float(e['touch']) - 0.12) & (times <= float(e['off']) + 0.10)
                if m.any():
                    corridor_gate[m, fi] = np.maximum(corridor_gate[m, fi], 0.45)

    corridor_gate = gaussian_filter1d(corridor_gate, sigma=1.5, axis=0, mode='nearest')
    hover_floor_mm = gaussian_filter1d(hover_floor_mm, sigma=1.5, axis=0, mode='nearest')
    return {
        'corridor_gate': corridor_gate,
        'hover_floor_mm': hover_floor_mm,
        'slot_center_x': slot_center_x,
        'slot_center_w': slot_center_w,
        'tip_overrides': tip_overrides,
        'bk_front': bk_front,
        'bk_top': kbm['bk_top'],
        'strategies_used': strat_counts,
    }


def plan_hand_v5(
    sch,
    kb,
    side: str,
    off: np.ndarray,
    pad_c: np.ndarray,
    wy_base: float,
    times: np.ndarray,
    vel: Dict[str, float],
    *,
    use_phrase: bool = True,
    use_depth: bool = True,
    use_memory: bool = True,
    use_clear: bool = True,
    base_spots: Optional[Dict[str, np.ndarray]] = None,
) -> dict:
    """Master entry point for V5 — Natural Hand Planning for one hand (`side` in 'L'/'R').

    Each subsystem (`use_phrase`, `use_depth`, `use_memory`, `use_clear`) can be toggled cleanly
    for controlled ablation experiments.
    """
    kbm = _kb_metrics(kb)
    groups = _extract_groups(sch, kb, side, vel)
    nf = len(times)
    if not groups:
        return {
            'active': False,
            'spots': dict(base_spots or {}),
            'spot_bands': {},
            'wrist_xyz': None,
            'wrist_flex': None,
            'arm_roll': None,
            'wrist_dev': None,
            'wrist_stiff': None,
            'finger_ctx': None,
            'clear_plan': None,
            'stats': {'groups': 0, 'phrases': 0},
        }

    # Build candidates & solve global phrase DP (used by Phrase Planning AND/OR Adaptive Depth)
    cand_lists = [
        _build_candidates_for_group(
            groups, k, kb, kbm, side, off, wy_base,
            use_depth=use_depth,
            use_clear=use_clear,
            base_spots=base_spots,
        )
        for k in range(len(groups))
    ]
    chosen = _solve_phrase_dp(groups, cand_lists, use_depth=use_depth)

    # Assemble chosen contact spots & per-note Z bands
    spots: Dict[str, np.ndarray] = dict(base_spots or {})
    spot_bands: Dict[str, Tuple[float, float]] = {}
    zone_counts = {0: 0, 1: 0, 2: 0}
    dp_clear_strats: Dict[str, int] = {}
    for g, c in zip(groups, chosen):
        zone_counts[c.depth_zone] = zone_counts.get(c.depth_zone, 0) + 1
        dp_clear_strats[c.clear_strategy] = dp_clear_strats.get(c.clear_strategy, 0) + 1
        if use_depth:
            for e, _ in g.events:
                spots[e['id']] = c.spots[e['id']].copy()
                spot_bands[e['id']] = c.spot_bands[e['id']]
        else:
            for e, _ in g.events:
                if e['id'] in spots:
                    z0 = float(spots[e['id']][2])
                    spot_bands[e['id']] = (z0 - 0.012, z0 + 0.012)

    wrist_xyz = wrist_flex = arm_roll = wrist_dev = wrist_stiff = None
    if use_phrase:
        wrist_xyz, wrist_flex, arm_roll, wrist_dev, wrist_stiff = _synthesize_wrist_trajectories(
            groups, chosen, times, wy_base, kb
        )

    finger_ctx = None
    profile_counts: Dict[str, int] = {}
    if use_memory:
        finger_ctx, profile_counts = _build_finger_articulation_and_memory(
            sch, kb, side, groups, chosen, times, vel
        )

    clear_plan = None
    if use_clear:
        clear_plan = _build_predictive_clearance(sch, kb, kbm, side, spots, times)

    phrases = len({g.phrase_id for g in groups})
    look_counts = [g.lookahead_groups for g in groups]
    stats = {
        'groups': len(groups),
        'phrases': phrases,
        'avgCandPerGroup': round(float(np.mean([len(cl) for cl in cand_lists])), 1),
        'lookaheadGroupsMinMedMax': [int(min(look_counts)), round(float(np.median(look_counts)), 1), int(max(look_counts))],
        'depthZones': zone_counts,
        'strikeProfiles': profile_counts,
        'dpClearStrategies': dp_clear_strats,
        'clearCorridors': clear_plan['strategies_used'] if clear_plan else {},
        'flags': {'phrase': use_phrase, 'depth': use_depth, 'memory': use_memory, 'clear': use_clear},
    }
    return {
        'active': True,
        'spots': spots,
        'spot_bands': spot_bands,
        'wrist_xyz': wrist_xyz,
        'wrist_flex': wrist_flex,
        'arm_roll': arm_roll,
        'wrist_dev': wrist_dev,
        'wrist_stiff': wrist_stiff,
        'finger_ctx': finger_ctx,
        'clear_plan': clear_plan,
        'stats': stats,
    }
