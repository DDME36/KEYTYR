"""Contract tests for KEYTYR_HAND_ENGINE=v4 (pianist performance character + styles + V3.2 safety base)."""
import os
import sys

if 'motion_profile' not in sys.modules:
    os.environ.setdefault('KEYTYR_HAND_ENGINE', 'v4')
    os.environ.setdefault('KEYTYR_STYLE', 'classical')
    os.environ.pop('KEYTYR_EXP', None)
    os.environ.pop('KEYTYR_TOUCH', None)

import numpy as np
import motion_profile

assert motion_profile.ENGINE == 'v4', f'Run test_engine_v4.py with KEYTYR_HAND_ENGINE=v4 (got {motion_profile.ENGINE!r})'

import gpu_refine as gr
import own_gen as og
import solver
import travel_shape as ts
from keyboard import Keyboard


def test_v4_flags_styles_and_isolation():
    assert motion_profile.DEFAULT_ENGINE == 'v2'
    assert 'v4' in motion_profile.VALID_ENGINES
    assert motion_profile.VALID_STYLES == ('soft', 'classical', 'bold')
    assert motion_profile.IS_V4 and motion_profile.PLAY_V4 and motion_profile.PLAY_V3 and motion_profile.PLAY_V2
    for flag in ('ATTACK_DYN_V4', 'REBOUND_V4', 'PHRASING_V4', 'ANTICIPATION_V4', 'WEIGHT_XFER_V4', 'ARTICULATION_V4'):
        assert getattr(motion_profile, flag), flag
    for other in ('classic', 'v2', 'v3', 'lookahead'):
        prof = motion_profile.load_profile({'KEYTYR_HAND_ENGINE': other})
        assert not prof['IS_V4'] and not prof['PLAY_V4'], (other, prof)
        for flag in ('ATTACK_DYN_V4', 'REBOUND_V4', 'PHRASING_V4', 'ANTICIPATION_V4', 'WEIGHT_XFER_V4', 'ARTICULATION_V4'):
            assert not prof[flag], (other, flag)
    s_soft = motion_profile.style_profile('soft')
    s_cls = motion_profile.style_profile('classical')
    s_bold = motion_profile.style_profile('bold')
    for axis in ('wrist_y', 'wrist_flex', 'roll', 'attack_sink', 'rebound', 'anticipation', 'articulation', 'press_speed'):
        assert s_soft[axis] < s_cls[axis] < s_bold[axis], (axis, s_soft[axis], s_cls[axis], s_bold[axis])
    try:
        motion_profile.load_profile({'KEYTYR_HAND_ENGINE': 'v4', 'KEYTYR_STYLE': 'invalid_style'})
        raise AssertionError('Expected ValueError for unknown KEYTYR_STYLE')
    except ValueError:
        pass


def test_v4_attack_dynamics_key_curve_and_timing():
    tp_soft = solver.press_time(0.25, staccato=0.0, accent=0.0, legato=1.0)
    tp_acc = solver.press_time(0.92, staccato=1.0, accent=1.0, legato=0.0)
    assert tp_soft > tp_acc + 0.025, (tp_soft, tp_acc)
    tr_leg = solver.release_time(0.3, staccato=0.0, legato=1.0)
    tr_stac = solver.release_time(0.85, staccato=1.0, legato=0.0)
    assert tr_leg > tr_stac + 0.020, (tr_leg, tr_stac)

    u = np.linspace(0.0, 1.0, 41)
    c_soft = solver.attack_curve(u, -0.7)
    c_mid = solver.attack_curve(u, 0.0)
    c_fast = solver.attack_curve(u, 0.8)
    for c in (c_soft, c_mid, c_fast):
        assert abs(c[0]) < 1e-12 and abs(c[-1] - 1.0) < 1e-12
        assert np.all(np.diff(c) >= -1e-12)
    assert c_fast[20] > c_mid[20] > c_soft[20], (c_soft[20], c_mid[20], c_fast[20])

    # Schedule.key_angle and Schedule.angles_matrix stay numerically identical under V4 curves.
    kb = Keyboard()
    notes = [
        {'id': 'n0', 'pitch': 60, 'on': 0.50, 'off': 0.58, 'velocity': 0.92, 'channel': 0},
        {'id': 'n1', 'pitch': 64, 'on': 1.00, 'off': 1.48, 'velocity': 0.25, 'channel': 0},
        {'id': 'n2', 'pitch': 67, 'on': 1.50, 'off': 1.95, 'velocity': 0.30, 'channel': 0},
    ]
    asg = {'n0': {'hand': 'R', 'finger': 1}, 'n1': {'hand': 'R', 'finger': 3}, 'n2': {'hand': 'R', 'finger': 5}}
    sch = solver.Schedule(notes, asg, kb)
    assert sch.finger['R'][1][0]['on'] - sch.finger['R'][1][0]['touch'] < sch.finger['R'][3][0]['on'] - sch.finger['R'][3][0]['touch'] - 0.015
    ts_grid = np.linspace(0.40, 2.05, 100)
    k_idx = np.array([kb.index(60), kb.index(64), kb.index(67)], dtype=int)
    mat = sch.angles_matrix(k_idx, ts_grid)
    ref = np.array([sch.angles(k_idx, float(t)) for t in ts_grid])
    assert np.max(np.abs(mat - ref)) < 1e-12


def test_v4_articulation_classifier_and_weight_transfer():
    lyr, stac, acc, ch, soft = og.classify_articulation(legato=0.95, dur=0.55, loud=0.20, space=0.15, n_strike=1)
    assert lyr > 0.75 and soft > 0.45 and stac < 0.05 and acc < 0.05 and ch == 0.0

    lyr2, stac2, acc2, ch2, soft2 = og.classify_articulation(legato=0.05, dur=0.08, loud=0.65, space=0.4, n_strike=1)
    assert stac2 > 0.70 and lyr2 < 0.10

    lyr3, stac3, acc3, ch3, soft3 = og.classify_articulation(legato=0.40, dur=0.35, loud=0.95, space=0.80, n_strike=3)
    assert acc3 > 0.70 and ch3 > 0.90 and soft3 < 0.05

    # V4 weight transfer should produce clearly visible continuous forearm roll (>6 deg) on a legato run.
    times = np.arange(0.0, 2.0, 1.0 / 60.0)
    groups = [
        {'t': 0.30, 'max_off': 0.62, 'x': 0.00, 'n': 1, 'span': 0.0, 'e_rel': 0.75},
        {'t': 0.60, 'max_off': 0.92, 'x': 0.075, 'n': 1, 'span': 0.0, 'e_rel': 0.80},
        {'t': 0.90, 'max_off': 1.22, 'x': 0.010, 'n': 1, 'span': 0.0, 'e_rel': 0.75},
    ]
    sx, sy, sz, roll = og.compute_weight_transfer(times, groups)
    assert np.rad2deg(np.max(np.abs(roll))) > 6.0, np.rad2deg(np.max(np.abs(roll)))
    assert np.max(np.abs(sx)) * 1000.0 > 4.0
    assert np.isfinite(roll).all()


def test_v4_arm_sink_separates_soft_from_loud_chord():
    kb = Keyboard()
    notes = [
        {'id': 's0', 'pitch': 60, 'on': 0.40, 'off': 0.75, 'velocity': 0.22, 'channel': 0},
        {'id': 's1', 'pitch': 62, 'on': 0.80, 'off': 1.15, 'velocity': 0.24, 'channel': 0},
        {'id': 'c0', 'pitch': 60, 'on': 1.60, 'off': 2.05, 'velocity': 0.95, 'channel': 0},
        {'id': 'c1', 'pitch': 64, 'on': 1.60, 'off': 2.05, 'velocity': 0.95, 'channel': 0},
        {'id': 'c2', 'pitch': 67, 'on': 1.60, 'off': 2.05, 'velocity': 0.95, 'channel': 0},
    ]
    asg = {
        's0': {'hand': 'R', 'finger': 1}, 's1': {'hand': 'R', 'finger': 2},
        'c0': {'hand': 'R', 'finger': 1}, 'c1': {'hand': 'R', 'finger': 3}, 'c2': {'hand': 'R', 'finger': 5},
    }
    sch = solver.Schedule(notes, asg, kb)
    times = np.arange(0.0, 2.4, 1.0 / 60.0)
    sink = gr._arm_sink(sch, 'R', times)
    soft_pk = float(sink[(times >= 0.35) & (times <= 0.65)].max())
    chord_pk = float(sink[(times >= 1.55) & (times <= 1.85)].max())
    assert chord_pk > 3.0 * max(soft_pk, 0.5) and chord_pk <= 15.0, (soft_pk, chord_pk)


def test_v4_inherits_restrike_lock_and_no_double_leap_arc():
    dt, n = 1.0 / 60.0, 50
    times = np.arange(n) * dt
    cs = [
        {'hand': 'R', 'finger': 1, 'keyId': 'Key56', 'phases': {
            'approach': [times[5], times[10]], 'press': [times[10], times[12]],
            'hold': [times[12], times[18]], 'release': [times[18], times[20] + 0.006]}},
        {'hand': 'R', 'finger': 1, 'keyId': 'Key56', 'phases': {
            'approach': [times[19], times[24]], 'press': [times[24], times[26]],
            'hold': [times[26], times[32]], 'release': [times[32], times[34]]}},
    ]
    x = np.random.default_rng(7).normal(0.0, 0.02, (n, 29))
    x[:, 1] = 0.07
    x[19:24, 1] += [0.001, 0.003, 0.004, 0.0025, 0.001]
    ox = np.full(n, -0.6)
    cw = ts.calm_idle_wrist(x, cs, times, dt, other_x=ox)
    cf = ts.calm_free_fingers(cw, cs, times, dt)
    xp = cf.copy()
    ts.plan_next_contacts(xp, cs, times, dt, ox)
    sc = ts.smooth_free_continuity(xp, cs, times, dt, other_x=ox)
    assert np.array_equal(sc[9:33, :8], x[9:33, :8])
    assert np.array_equal(sc[9:33][:, ts.FINGER_COLS[0]], x[9:33][:, ts.FINGER_COLS[0]])

    # reshape_travel must not double-stack ARC_MAX_M on top of an already-arched wrist path.
    m_len = 40
    xl = np.zeros((m_len, 29))
    xl[:, 0] = np.linspace(0.0, 0.35, m_len)
    xl[:, 1] = 0.040 + 0.048 * ts.ballistic_bump(m_len)
    new_xyz = ts.reshape_travel(xl, np.full(m_len, -0.5), dt, 0, m_len)
    assert new_xyz is not None
    assert float(new_xyz[:, 1].max()) <= 0.040 + ts.ARC_MAX_M + 0.006, float(new_xyz[:, 1].max())


if __name__ == '__main__':
    for name, fn in sorted(globals().items()):
        if name.startswith('test_') and callable(fn):
            fn()
            print(f'ok {name}')
    print('All V4 engine contract tests passed.')
