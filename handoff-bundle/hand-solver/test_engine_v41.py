"""Contract tests for KEYTYR_HAND_ENGINE=v4.1 (span-safe roll/phrasing, single-peak leaps, contact-safe prep, unified articulation)."""
import os
import subprocess
import sys
from pathlib import Path

if 'motion_profile' not in sys.modules:
    os.environ.setdefault('KEYTYR_HAND_ENGINE', 'v4.1')
    os.environ.setdefault('KEYTYR_STYLE', 'classical')
    os.environ.pop('KEYTYR_EXP', None)
    os.environ.pop('KEYTYR_TOUCH', None)

import numpy as np
import motion_profile

assert motion_profile.ENGINE == 'v4.1', f'Run test_engine_v41.py with KEYTYR_HAND_ENGINE=v4.1 (got {motion_profile.ENGINE!r})'

import gpu_refine as gr
import hand_expression as hx
import own_gen as og
import solver
import travel_shape as ts
from keyboard import Keyboard

SOLVER_DIR = str(Path(__file__).resolve().parent)


def test_v41_flags_isolation_and_v4_preserved():
    assert motion_profile.DEFAULT_ENGINE == 'v2'
    assert 'v4' in motion_profile.VALID_ENGINES and 'v4.1' in motion_profile.VALID_ENGINES
    assert motion_profile.IS_V41 and motion_profile.PLAY_V41 and motion_profile.IS_V4 and motion_profile.PLAY_V4
    for flag in ('SPAN_SAFE_V41', 'SINGLE_PEAK_LEAP_V41', 'CONTACT_SAFE_PREP_V41', 'UNIFIED_ARTIC_V41'):
        assert getattr(motion_profile, flag), flag
    for other in ('classic', 'v2', 'v3', 'v4', 'lookahead'):
        prof = motion_profile.load_profile({'KEYTYR_HAND_ENGINE': other})
        assert not prof['IS_V41'] and not prof['PLAY_V41'], (other, prof)
        for flag in ('SPAN_SAFE_V41', 'SINGLE_PEAK_LEAP_V41', 'CONTACT_SAFE_PREP_V41', 'UNIFIED_ARTIC_V41'):
            assert not prof[flag], (other, flag)
    # Individual V4.1 rollback flags work cleanly.
    off_one = motion_profile.load_profile({'KEYTYR_HAND_ENGINE': 'v4.1', 'KEYTYR_EXP': 'nospansafev41,nosinglepeakv41'})
    assert off_one['PLAY_V41'] and not off_one['SPAN_SAFE_V41'] and not off_one['SINGLE_PEAK_LEAP_V41']
    assert off_one['CONTACT_SAFE_PREP_V41'] and off_one['UNIFIED_ARTIC_V41']


def test_v41_unified_articulation_and_flat_midi_consistency():
    kb = Keyboard()
    flat_notes = [
        {'id': 'leg1', 'pitch': 60, 'on': 0.50, 'off': 0.98, 'velocity': 0.65, 'channel': 0},
        {'id': 'leg2', 'pitch': 62, 'on': 1.00, 'off': 1.48, 'velocity': 0.65, 'channel': 0},
        {'id': 'ch_a', 'pitch': 60, 'on': 2.10, 'off': 2.50, 'velocity': 0.65, 'channel': 0},
        {'id': 'ch_b', 'pitch': 64, 'on': 2.10, 'off': 2.50, 'velocity': 0.65, 'channel': 0},
        {'id': 'ch_c', 'pitch': 67, 'on': 2.10, 'off': 2.50, 'velocity': 0.65, 'channel': 0},
    ]
    asg = {
        'leg1': {'hand': 'R', 'finger': 1}, 'leg2': {'hand': 'R', 'finger': 2},
        'ch_a': {'hand': 'R', 'finger': 1}, 'ch_b': {'hand': 'R', 'finger': 3}, 'ch_c': {'hand': 'R', 'finger': 5},
    }
    sch = solver.Schedule(flat_notes, asg, kb)
    ev_leg = next(e for e in sch.finger['R'][1] if e['id'] == 'leg1')
    ev_ch = next(e for e in sch.finger['R'][5] if e['id'] == 'ch_c')
    # Under unified articulation on flat-velocity MIDI, spaced 3-note chord must press brisker than legato note.
    assert ev_ch['press_shape'] > 0.30 and ev_leg['press_shape'] < 0.0, (ev_leg, ev_ch)
    assert (ev_ch['on'] - ev_ch['touch']) < (ev_leg['on'] - ev_leg['touch']) - 0.010

    # Verify Schedule.angles and Schedule.angles_matrix match to machine precision.
    ts_grid = np.linspace(0.40, 2.65, 120)
    ks = np.array([kb.index(60), kb.index(62), kb.index(64), kb.index(67)], dtype=int)
    err = float(np.max(np.abs(sch.angles_matrix(ks, ts_grid) - np.array([sch.angles(ks, float(t)) for t in ts_grid]))))
    assert err < 1e-12, err


def test_v41_soft_wide_gap_never_manufactures_impossible_overlap():
    # Reproduces Schubert Soft f=309 (R.f4/f5 B4+C5 off=5.1505s, R.f1 B3 on=5.2201s, 13-st stretch across 70ms gap).
    code = (
        f"import json, sys; sys.path.insert(0, {SOLVER_DIR!r}); "
        "import solver; from keyboard import Keyboard; kb = Keyboard(); "
        "ns = ["
        "{'id': 'a', 'pitch': 71, 'on': 5.1055, 'off': 5.1505, 'velocity': 0.55, 'channel': 0}, "
        "{'id': 'b', 'pitch': 72, 'on': 5.1094, 'off': 5.1497, 'velocity': 0.55, 'channel': 0}, "
        "{'id': 'c', 'pitch': 59, 'on': 5.2201, 'off': 5.4500, 'velocity': 0.25, 'channel': 0}, "
        "{'id': 'd', 'pitch': 62, 'on': 5.4600, 'off': 5.7500, 'velocity': 0.28, 'channel': 0}]; "
        "asg = {'a': {'hand': 'R', 'finger': 4}, 'b': {'hand': 'R', 'finger': 5}, 'c': {'hand': 'R', 'finger': 1}, 'd': {'hand': 'R', 'finger': 2}}; "
        "sch = solver.Schedule(ns, asg, kb); "
        "ec = sch.finger['R'][1][0]; "
        "print(json.dumps({'touch': ec['touch'], 'on': ec['on'], 'off': ec['off']}))"
    )
    env_base = {k: v for k, v in os.environ.items() if k not in ('KEYTYR_HAND_ENGINE', 'KEYTYR_STYLE', 'KEYTYR_EXP', 'KEYTYR_TOUCH')}
    r4 = subprocess.run([sys.executable, '-c', code], env={**env_base, 'KEYTYR_HAND_ENGINE': 'v4', 'KEYTYR_STYLE': 'soft'},
                        capture_output=True, text=True, check=True)
    r41 = subprocess.run([sys.executable, '-c', code], env={**env_base, 'KEYTYR_HAND_ENGINE': 'v4.1', 'KEYTYR_STYLE': 'soft'},
                         capture_output=True, text=True, check=True)
    d4 = __import__('json').loads(r4.stdout.strip().splitlines()[-1])
    d41 = __import__('json').loads(r41.stdout.strip().splitlines()[-1])
    # V4 original overlaps (<5.1505); V4.1 keeps touch strictly after a['off'] (+8ms) with identical on/off!
    assert d4['touch'] < 5.1505, d4
    assert d41['touch'] >= 5.1505 + 0.0079, d41
    assert abs(d41['on'] - 5.2201) < 1e-9 and abs(d41['off'] - 5.4500) < 1e-9


def test_v41_single_peak_leap_prevents_y_stack_and_z_quintic_explosion():
    dt, n = 1.0 / 60.0, 90
    x = np.zeros((n, 29))
    u = np.linspace(0.0, 1.0, n)
    # Simulate Liszt L@25.5s: 320 mm leap with own_gen's already-elevated release boundary (y=58mm, strong +Z velocity/accel).
    x[:, 0] = 0.09 - 0.32 * (3 * u ** 2 - 2 * u ** 3)
    x[:, 1] = 0.044 + 0.014 * np.exp(-((u - 0.02) / 0.08) ** 2) + 0.042 * ts.ballistic_bump(n)
    x[:, 2] = 0.045 + 0.025 * np.sin(np.pi * u) + 0.016 * np.exp(-((u - 0.05) / 0.06) ** 2)
    other = np.full(n, 0.45)
    new_xyz = ts.reshape_travel(x, other, dt, 2, n - 2)
    assert new_xyz is not None
    assert float(new_xyz[:, 1].max()) <= 0.093, float(new_xyz[:, 1].max())
    assert float(new_xyz[:, 2].max()) <= 0.085, float(new_xyz[:, 2].max())


def test_v41_span_safe_roll_dedup_keeps_legato_expressive_and_calms_octaves():
    times = np.arange(0.0, 2.0, 1.0 / 60.0)
    # Single-note legato run retains clear forearm roll (>6 deg).
    groups_single = [
        {'t': 0.30, 'max_off': 0.62, 'x': 0.00, 'n': 1, 'span': 0.0, 'e_rel': 0.75},
        {'t': 0.60, 'max_off': 0.92, 'x': 0.075, 'n': 1, 'span': 0.0, 'e_rel': 0.80},
        {'t': 0.90, 'max_off': 1.22, 'x': 0.010, 'n': 1, 'span': 0.0, 'e_rel': 0.75},
    ]
    _, _, _, roll_s = og.compute_weight_transfer(times, groups_single)
    assert np.rad2deg(np.max(np.abs(roll_s))) > 6.0, np.rad2deg(np.max(np.abs(roll_s)))

    # Full-octave chord span (165 mm) gets strongly damped weight-transfer roll compared to single note.
    groups_oct = [
        {'t': 0.30, 'max_off': 0.62, 'x': 0.00, 'n': 2, 'span': 0.165, 'e_rel': 0.80},
        {'t': 0.60, 'max_off': 0.92, 'x': 0.075, 'n': 2, 'span': 0.165, 'e_rel': 0.80},
    ]
    _, _, _, roll_o = og.compute_weight_transfer(times, groups_oct)
    assert np.max(np.abs(roll_o)) < 0.25 * np.max(np.abs(roll_s)), (np.rad2deg(np.max(np.abs(roll_o))), np.rad2deg(np.max(np.abs(roll_s))))


def test_slot_release_is_local_and_restrike_has_time_to_lift():
    t = np.arange(121)/120
    fingers = {f:[] for f in range(1,6)}
    for f, midi in enumerate([62,64,67,69,70],1):
        fingers[f].append(dict(touch=.25, off=.75, key=midi-21))
    w = gr.slot_windows(t, fingers)
    assert np.array_equal(w[30], [1,0,1,1,0])
    assert np.array_equal(w[90], w[30])
    assert not w[60].any() and not w[0].any() and not w[-1].any()
    assert np.all(np.diff(w[17:31,0]) >= 0)
    lift = np.array([gr.slot_restrike_mm(g) for g in np.linspace(.0,.15,121)])
    assert 1 <= lift[0] <= 2 and np.all(np.diff(lift) >= 0)
    assert gr.slot_restrike_mm(.1) == gr.RESTRIKE_LIFT_MM


def test_compact_position_and_distal_load():
    import torch
    t = np.arange(121)/60
    q = np.zeros((len(t), 29))
    q[:,17] = np.deg2rad(24)
    events = {f: [] for f in range(1,6)}
    for f, key, on in [(2,40,.5), (3,42,.75), (2,40,1.0), (4,44,1.25)]:
        events[f].append(dict(touch=on-.05,on=on,off=on+.14,key=key))
    w, x, reuse, curl, ratio = gr.compact_position(t, events, q)
    assert w[47] > .8 and reuse[47,0] > .9 and abs(curl[47,0]-24)<.1
    assert ratio[33,1] < .6 and np.allclose(ratio[:,0],1.)
    z = torch.tensor(q)
    scale = torch.ones(29)
    legacy = gr.full_x(z, scale, torch.tensor(gr.RATIO))
    flex = gr.full_x(z, scale, torch.tensor(ratio))
    assert torch.allclose(legacy[:,18], z[:,17]*.67)
    assert flex[33,18] < legacy[33,18] and torch.equal(legacy[:,:16],flex[:,:16])
    events[3][0]['key'] = 65
    assert gr.compact_position(t,events,q)[0][47] < .15


def test_natural7_motion_is_opt_in():
    flags = ('PLAN_SLOT_N7','CLEAR_N7','ROUTE_N7','STAY_N7', 'PLACE_N7', 'ARCH_N7', 'FLOW_N7', 'ANCHOR_SLIP_V411')
    for engine in motion_profile.VALID_ENGINES:
        env = dict(KEYTYR_HAND_ENGINE=engine)
        assert not any(motion_profile.load_profile(env)[f] for f in flags)
        env['KEYTYR_EXP'] = 'anchorslipv411,flown7,archn7,placen7,stayn7,routen7,clearn7,planslotn7'
        profile = motion_profile.load_profile(env)
        assert all(profile[f] == (engine == 'v4.1') for f in flags)
    profile = motion_profile.load_profile(dict(KEYTYR_HAND_ENGINE='v4.1', KEYTYR_EXP='archn7'))
    assert profile['ARCH_N7'] and not profile['FLOW_N7']


if __name__ == '__main__':
    for name, fn in sorted(globals().items()):
        if name.startswith('test_') and callable(fn):
            fn()
            print(f'ok {name}')
    print('All V4.1 engine contract tests passed.')
