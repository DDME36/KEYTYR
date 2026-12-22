"""Unit and contract tests for KEYTYR V5 — Natural Hand Planning.

Verifies:
  1. Engine isolation & DEFAULT_ENGINE == 'v2' preservation + modular feature flags.
  2. Phase 2: Adaptive lookahead, compact-zone lateral stability, held-finger pivot.
  3. Phase 3: Adaptive depth zones (pure white vs black-key chord) inside exact kb bounds.
  4. Phase 4: Bounded independent DIP articulation, context strike profiles, inter-note shape memory, thumb-under prep.
  5. Phase 5: Predictive multi-phalanx black-key clearance corridors (D/G/A + single-wall neighbors).
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import numpy as np
import torch

SOLVER_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SOLVER_DIR))

import motion_profile
import natural_plan
import solver
import gpu_refine
from keyboard import Keyboard
from rig import load_hands
from calibrate import load_overlay


def _make_schedule(kb, note_specs):
    """note_specs: list of (pitch, on, off, vel, hand, finger)."""
    sn, assign = [], {}
    for i, (pitch, on, off, vel, hand, finger) in enumerate(note_specs):
        nid = f't{i:04d}'
        sn.append({'id': nid, 'pitch': pitch, 'on': on, 'off': off, 'velocity': vel, 'channel': 0})
        assign[nid] = {'hand': hand, 'finger': finger, 'status': 'ok'}
    return sn, solver.Schedule(sn, assign, kb), {n['id']: n['velocity'] for n in sn}


def test_profile_flags_and_isolation():
    assert motion_profile.DEFAULT_ENGINE == 'v2'
    p_def = motion_profile.load_profile({})
    assert p_def['ENGINE'] == 'v2' and not p_def['PLAY_V5']
    assert not p_def['PHRASE_PLAN_V5'] and not p_def['ADAPT_DEPTH_V5']

    p_v41 = motion_profile.load_profile({'KEYTYR_HAND_ENGINE': 'v4.1'})
    assert p_v41['PLAY_V41'] and not p_v41['PLAY_V5'] and not p_v41['ANCHOR_SLIP_V411']
    assert p_v41['VARY_V2']

    p_v5 = motion_profile.load_profile({'KEYTYR_HAND_ENGINE': 'v5'})
    assert p_v5['PLAY_V5'] and p_v5['PHRASE_PLAN_V5'] and p_v5['ADAPT_DEPTH_V5']
    assert p_v5['ARTIC_MEMORY_V5'] and p_v5['PRED_CLEAR_V5']
    assert p_v5['ANTI_SCISSOR_V5'] and p_v5['OCTAVE_LOCK_V5'] and p_v5['SOFT_BK_GRAZE_V5'] and p_v5['REST_V5']
    assert not p_def['ANTI_SCISSOR_V5'] and not p_def['OCTAVE_LOCK_V5'] and not p_def['SOFT_BK_GRAZE_V5'] and not p_def['REST_V5']
    assert not p_v5['ANCHOR_SLIP_V411'] and not p_v5['PLAN_SLOT_N7'] and not p_v5['SLOT_POLISH_V5']
    assert not p_v5['VARY_V2'], 'Phase 4 must disable decorative sine-wave drift by default'

    # Ablation toggling (Candidate C = phrase only)
    p_c = motion_profile.load_profile({'KEYTYR_HAND_ENGINE': 'v5', 'KEYTYR_EXP': 'nodepthv5,nomemoryv5,noclearv5'})
    assert p_c['PLAY_V5'] and p_c['PHRASE_PLAN_V5']
    assert not p_c['ADAPT_DEPTH_V5'] and not p_c['ARTIC_MEMORY_V5'] and not p_c['PRED_CLEAR_V5']
    print('PASS: test_profile_flags_and_isolation')


def test_phrase_compact_stability_and_lookahead():
    kb = Keyboard()
    hands, *_ = load_hands(kb.layout, 'v8')
    ov = load_overlay(hands)
    # Compact Alberti bass (C3-G3-E3-G3 repeated in L hand: fingers 5-1-3-1)
    specs = []
    pat = [(48, 5), (55, 1), (52, 3), (55, 1)] * 4
    for idx, (pitch, f) in enumerate(pat):
        t = 0.4 + idx * 0.16
        specs.append((pitch, t, t + 0.14, 0.55, 'L', f))
    _, sch, vel = _make_schedule(kb, specs)
    hs = solver.HandSolver(hands['L'], kb, sch, ov)
    fk = hands['L'].fk(hs.home)
    off = np.array([(fk['p'][f, 2] + hs.tips[f] @ fk['R'][f, 2].T).mean(0) for f in range(5)]) - hs.home[:3]
    pad_c = np.full(5, 0.008)
    times = np.arange(0, int(3.4 * 60) + 1) / 60.0

    plan = natural_plan.plan_hand_v5(sch, kb, 'L', off, pad_c, 0.035, times, vel,
                                     use_phrase=True, use_depth=True, use_memory=True, use_clear=True)
    assert plan['active']
    wxyz = plan['wrist_xyz']
    assert np.isfinite(wxyz).all()
    act = (times >= 0.45) & (times <= 2.8)
    span_x_mm = float(np.ptp(wxyz[act, 0]) * 1000.0)
    span_z_mm = float(np.ptp(wxyz[act, 2]) * 1000.0)
    assert span_x_mm < 28.0, f'Compact Alberti wrist X chased too much: {span_x_mm:.1f} mm'
    assert span_z_mm < 15.0, f'Pure-white Alberti wrist Z pumped too much: {span_z_mm:.1f} mm'
    assert plan['stats']['depthZones'].get(2, 0) == 0, f'Pure-white passage should never plunge deep into slots: {plan["stats"]["depthZones"]}'
    assert plan['stats']['depthZones'].get(0, 0) >= 10, f'Pure-white passage should favor front open zone: {plan["stats"]["depthZones"]}'
    print(f'PASS: test_phrase_compact_stability_and_lookahead (spanX={span_x_mm:.1f}mm, spanZ={span_z_mm:.1f}mm)')


def test_adaptive_depth_pure_white_vs_black_chord():
    kb = Keyboard()
    hands, *_ = load_hands(kb.layout, 'v8')
    ov = load_overlay(hands)
    # Phrase 1: pure white C4-D4-E4-F4; Phrase 2: F#4-A#4-C#5 black chord + D#5
    specs = [
        (60, 0.3, 0.65, 0.45, 'R', 1),
        (62, 0.7, 1.05, 0.45, 'R', 2),
        (64, 1.1, 1.45, 0.45, 'R', 3),
        (65, 1.5, 1.85, 0.45, 'R', 4),
        # Gap -> black chord
        (66, 2.5, 3.10, 0.80, 'R', 1),
        (70, 2.5, 3.10, 0.80, 'R', 3),
        (73, 2.5, 3.10, 0.80, 'R', 5),
    ]
    _, sch, vel = _make_schedule(kb, specs)
    hs = solver.HandSolver(hands['R'], kb, sch, ov)
    fk = hands['R'].fk(hs.home)
    off = np.array([(fk['p'][f, 2] + hs.tips[f] @ fk['R'][f, 2].T).mean(0) for f in range(5)]) - hs.home[:3]
    times = np.arange(0, int(3.5 * 60) + 1) / 60.0

    plan = natural_plan.plan_hand_v5(sch, kb, 'R', off, np.full(5, 0.008), 0.035, times, vel)
    # Every spot must lie strictly inside its real key playable regions
    for e in sch.finger['R'][1] + sch.finger['R'][2] + sch.finger['R'][3] + sch.finger['R'][4] + sch.finger['R'][5]:
        sp = plan['spots'][e['id']]
        k = e['key']
        loc = sp - kb.rest_pos[k]
        in_r1 = (loc >= kb.region_lo[k] - 1e-4).all() and (loc <= kb.region_hi[k] + 1e-4).all()
        in_r2 = (loc >= kb.region2_lo[k] - 1e-4).all() and (loc <= kb.region2_hi[k] + 1e-4).all()
        assert in_r1 or in_r2, f'Spot out of playable region for key {k+21}: {loc}'
    # White D4 (id t0001) in pure white phrase must be shallower (+Z closer to player) than black chord F#4 (t0004)
    z_white_d4 = plan['spots']['t0001'][2]
    z_black_fs4 = plan['spots']['t0004'][2]
    assert z_white_d4 > -0.052, f'Pure-white D4 plunged into slot: z={z_white_d4:.4f}'
    assert z_black_fs4 < -0.068, f'Black F#4 not on black playable zone: z={z_black_fs4:.4f}'
    assert z_white_d4 - z_black_fs4 > 0.025
    print(f'PASS: test_adaptive_depth_pure_white_vs_black_chord (D4 z={z_white_d4*1000:.1f}mm, F#4 z={z_black_fs4*1000:.1f}mm)')


def test_articulation_memory_and_dip_independence():
    kb = Keyboard()
    hands, *_ = load_hands(kb.layout, 'v8')
    ov = load_overlay(hands)
    # Repeated E4 (finger 3, short 0.22s gap) + thumb-under crossing (E4 f3 -> F4 f1) + lyrical soft note vs staccato
    specs = [
        (64, 0.30, 0.40, 0.82, 'R', 3),   # staccato curved
        (64, 0.62, 0.72, 0.80, 'R', 3),   # repeated short gap (0.22s) -> shape memory!
        (65, 0.82, 1.00, 0.62, 'R', 1),   # thumb-under crossing (f3 E4 -> f1 F4 ascending!)
        (67, 1.60, 2.20, 0.38, 'R', 3),   # soft lyrical flat_singing
    ]
    _, sch, vel = _make_schedule(kb, specs)
    hs = solver.HandSolver(hands['R'], kb, sch, ov)
    fk = hands['R'].fk(hs.home)
    off = np.array([(fk['p'][f, 2] + hs.tips[f] @ fk['R'][f, 2].T).mean(0) for f in range(5)]) - hs.home[:3]
    times = np.arange(0, int(2.6 * 60) + 1) / 60.0

    plan = natural_plan.plan_hand_v5(sch, kb, 'R', off, np.full(5, 0.008), 0.035, times, vel)
    fc = plan['finger_ctx']
    # Between t=0.40 and t=0.62 (short reuse of f3), mem_pip must stay high (curved memory) and NOT drop to rest
    mid_idx = int(round(0.51 * 60))
    assert fc['mem_pip_deg'][mid_idx, 1] > 26.0, f'Lost shape memory mid-gap: {fc["mem_pip_deg"][mid_idx, 1]:.1f} deg'
    # Thumb-under crossing must trigger cross_prep before t=0.82
    pre_cross = int(round(0.72 * 60))
    assert fc['cross_prep'][pre_cross] > 0.25, f'Missing anticipatory thumb-under prep: {fc["cross_prep"][pre_cross]:.2f}'
    # Distinct strike profiles: staccato PIP > flat_singing PIP
    assert fc['note_profiles']['t0000']['st_pip'] > fc['note_profiles']['t0003']['st_pip'] + 6.0

    # Verify full_x(dip_free=True) actually unlocks bounded independent DIP!
    scale = torch.full((29,), np.deg2rad(1.0))
    scale[:3] = 1e-3
    Z_a = torch.zeros((4, 29))
    Z_a[:, 17:28:3] = 28.0   # same PIP = 28 deg
    Z_a[0, 18:28:3] = 8.0    # flatter DIP
    Z_a[1, 18:28:3] = 28.0   # firmer DIP
    ratio = torch.full((4, 5), 0.62)
    X_locked = gpu_refine.full_x(Z_a, scale, ratio[:1, :][0], dip_free=False)
    X_free = gpu_refine.full_x(Z_a, scale, ratio, dip_free=True)
    # Locked: DIP is identical for rows 0 and 1; Free: row 1 DIP >> row 0 DIP!
    assert abs(float(X_locked[1, 18] - X_locked[0, 18])) < 1e-6
    diff_deg = float(np.rad2deg((X_free[1, 18] - X_free[0, 18]).item()))
    assert diff_deg > 10.0, f'DIP independence too small: {diff_deg:.1f} deg'
    assert float(np.rad2deg(X_free[:, 18:28:3].min().item())) >= -2.1
    assert float(np.rad2deg(X_free[:, 18:28:3].max().item())) <= 52.0
    print(f'PASS: test_articulation_memory_and_dip_independence (DIP delta={diff_deg:.1f}deg)')


def test_predictive_clearance_corridors():
    kb = Keyboard()
    hands, *_ = load_hands(kb.layout, 'v8')
    ov = load_overlay(hands)
    # Mixed black + narrow D4 slot + single-wall E4 -> triggers approach/exit corridors & slot centering!
    specs = [
        (61, 0.30, 0.55, 0.65, 'R', 2),   # C#4 black
        (62, 0.58, 0.90, 0.65, 'R', 3),   # D4 double-wall slot (deep because adjacent to C#4/D#4!)
        (63, 0.92, 1.15, 0.65, 'R', 4),   # D#4 black
        (64, 1.20, 1.50, 0.60, 'R', 5),   # E4 single-wall white
    ]
    _, sch, vel = _make_schedule(kb, specs)
    hs = solver.HandSolver(hands['R'], kb, sch, ov)
    fk = hands['R'].fk(hs.home)
    off = np.array([(fk['p'][f, 2] + hs.tips[f] @ fk['R'][f, 2].T).mean(0) for f in range(5)]) - hs.home[:3]
    times = np.arange(0, int(1.9 * 60) + 1) / 60.0

    plan = natural_plan.plan_hand_v5(sch, kb, 'R', off, np.full(5, 0.008), 0.035, times, vel)
    cp = plan['clear_plan']
    assert cp['corridor_gate'][:, 2].max() > 0.5, 'D4 finger 3 should activate predictive corridor gate'
    assert cp['hover_floor_mm'][:, 2].max() > 12.0, 'D4 deep slot entry/exit should raise hover corridor above black crown'
    assert cp['slot_center_w'][:, 2].max() > 0.5, 'D4 deep slot should activate midline centering'
    print(f'PASS: test_predictive_clearance_corridors (strats={cp["strategies_used"]})')


def test_rest_v5_contextual_styles_and_prepared_hover():
    import rest_pose
    step = 1.0 / 60.0
    times = np.arange(-2.0, 26.0, step)
    # Notes at [0..2], [4..6] (2.0s short gap -> poised_hover), [10..12] (4.0s med gap -> non-deep),
    # [20..22] (8.0s long gap -> settled_rest), tail [22..26]
    busy = [[0.0, 2.0], [4.0, 6.0], [10.0, 12.0], [20.0, 22.0]]
    x = np.zeros((len(times), 29), dtype=float)
    # Make upcoming note at t=4.0 sit 15 cm to the right of t=2.0 (linear travel in solver baseline)
    x[:, 0] = np.interp(times, [-2.0, 2.0, 4.0, 6.0, 10.0, 12.0, 20.0, 26.0],
                        [0.0, 0.0, 0.15, 0.15, -0.05, -0.05, 0.10, 0.10])
    before = x.copy()
    rep = rest_pose._apply_rest_v5_side(x, times, busy, step, 'R', None, None)
    assert rep['version'] == 5
    assert 'poised_hover' in rep['styles'], f'Short 2s gap must use poised_hover: {rep}'
    assert 'settled_rest' in rep['styles'], f'Long 8s gap/tail should include settled_rest: {rep}'
    assert len(rep['styles']) >= 3, f'Should use multiple distinct rest styles: {rep["styles"]}'
    # Contact intervals & margins must stay bit-identical
    for a, b in busy:
        m = (times >= a - rest_pose.MARGIN_S + 1e-4) & (times <= b + rest_pose.MARGIN_S - 1e-4)
        assert np.allclose(x[m], before[m]), f'Rest V5 modified frames near contact [{a},{b}]'
    # In short 2s gap [2..4], hand must NOT retract deeply (< 2.5 cm) AND must anticipate X early!
    mid_short = int(round((3.0 - times[0]) / step))
    assert x[mid_short, 2] < 0.025, f'Short mid-song pause retracted too far: {x[mid_short, 2]*100:.1f} cm'
    assert x[mid_short, 0] > before[mid_short, 0] + 0.02, 'Prepared hover must glide early toward upcoming X'
    print(f'PASS: test_rest_v5_contextual_styles_and_prepared_hover (styles={rep["styles"]})')


if __name__ == '__main__':
    test_profile_flags_and_isolation()
    test_phrase_compact_stability_and_lookahead()
    test_adaptive_depth_pure_white_vs_black_chord()
    test_articulation_memory_and_dip_independence()
    test_predictive_clearance_corridors()
    test_rest_v5_contextual_styles_and_prepared_hover()
    print('ALL V5 UNIT TESTS PASSED!')
