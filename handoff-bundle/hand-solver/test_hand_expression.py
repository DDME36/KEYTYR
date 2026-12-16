"""CPU tests for phrasing and contact boundaries. No song or GPU required."""
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

import hand_expression as hx


def test_flat_phrase_break_and_velocity_order():
    events = [dict(on=t, off=t+.12, v=.5) for t in (1., 1.12, 1.24, 2.)]
    energies = [r[1] for r in hx._phrasing(events)]
    assert energies[-1] > energies[1]
    assert all(e['v'] == .5 for e in events)
    chord = [dict(on=1., off=1.4, v=v) for v in (.28, .65, .89)]
    values = [r[1] for r in hx._phrasing(chord)]
    assert 0 <= values[0] < values[1] < values[2] <= 1


def test_off_and_invalid_presets():
    sch = SimpleNamespace(times=np.arange(10))
    with patch.dict('os.environ', KEYTYR_TOUCH='off'):
        assert hx.apply_expression({}, {}, {}, sch, None)['style'] == 'off'
    try:
        hx.apply_expression({}, {}, {}, sch, None, 'unknown')
    except ValueError:
        return
    raise AssertionError('Unknown touch should fail')


def test_idle_neighbours_move_while_support_is_fixed():
    for fps in (30, 60, 120):
        dt = 1/fps
        n = 2*fps
        times = dt*np.arange(n)
        controls = np.zeros((n, 29))
        solver = SimpleNamespace(lo=np.full(29, -.1), hi=np.full(29, .1))
        kb = SimpleNamespace(rest_pos=np.zeros((1, 3)), region_lo=np.zeros((1, 3)))
        centres = np.zeros((n, 5, 3))
        centres[..., 0] = .015
        low = np.full((n, 5), .012)
        jac = np.zeros((n, 5, 3, 4))
        jac[..., 0, 0] = .09
        jac[..., 1, 1] = .09
        events = [dict(f=2, key=0, touch=.697, on=.75, off=1.13, v=.7),
                  dict(f=2, key=0, touch=1.158, on=1.20, off=1.50, v=.8)]
        with patch.object(hx, '_pad_geometry', return_value=(centres, low, jac)):
            hx._gesture(controls, solver, events, times, dt, kb, 'natural')
        assert np.isfinite(controls).all() and np.max(np.abs(controls)) <= .1
        assert np.all(controls[[0, -1]] == 0)
        finger = hx.FINGER_COLS[2]
        assert np.any(controls[times < .6][:, finger] != 0)
        assert np.any(controls[(times > .8) & (times < 1.)][:, hx.FINGER_COLS[3]] != 0)
        for e in events:
            a, b = times.searchsorted([e['touch'], e['off']])
            assert np.all(controls[a-1:b+1, list(range(8))+finger] == 0)
        if hx.motion_profile.PLAY_V2:
            assert np.any(controls[:, 5] != 0) or np.any(controls[:, 6] != 0)
        classic_ctrl = np.zeros((n, 29))
        with patch.object(hx.motion_profile, 'PLAY_V2', False), patch.object(hx, '_pad_geometry', return_value=(centres, low, jac)):
            hx._gesture(classic_ctrl, solver, events, times, dt, kb, 'natural')
        assert np.all(classic_ctrl[:, [5, 6]] == 0)
        v2_ctrl = np.zeros((n, 29))
        v3_ctrl = np.zeros((n, 29))
        with patch.object(hx.motion_profile, 'PLAY_V2', True), patch.object(hx.motion_profile, 'CONTACT_AWARE_V3', False), patch.object(hx, '_pad_geometry', return_value=(centres, low, jac)):
            hx._gesture(v2_ctrl, solver, events, times, dt, kb, 'natural')
        with patch.object(hx.motion_profile, 'PLAY_V2', True), patch.object(hx.motion_profile, 'CONTACT_AWARE_V3', True), patch.object(hx, '_pad_geometry', return_value=(centres, low, jac)):
            hx._gesture(v3_ctrl, solver, events, times, dt, kb, 'natural')
        assert np.abs(v3_ctrl[:, [1, 5, 6]]).sum() <= np.abs(v2_ctrl[:, [1, 5, 6]]).sum() + 1e-12


def test_bake_preserves_unedited_chains():
    from keyboard import Keyboard
    from motion import bake_changed_frames
    from rig import load_hands

    hand = load_hands(Keyboard().layout, 'v8')[0]['R']
    # One edited degree of freedom per frame exercises every dependency
    # (including thumb roll) against the unmasked forward kinematics.
    x = np.tile(hand.rest_dofs(), (29, 1))
    translations, rotations = hand.local_quats_batch(x)
    old = rotations + 1e-8
    old_tr = translations + 1e-8
    data = dict(dofs=x.tolist(), forearmTranslationM=old_tr.tolist(),
                localRotations=old.reshape(29, -1).tolist())
    x += .01 * np.eye(29)
    expected_tr, expected_q = hand.local_quats_batch(x)
    bake_changed_frames({'hands': {'R': data}}, {'R': x}, {'R': hand})
    q = np.asarray(data['localRotations']).reshape(29, 17, 4)
    tr = np.asarray(data['forearmTranslationM'])
    np.testing.assert_allclose(q, expected_q, atol=6e-8, rtol=0)
    np.testing.assert_allclose(tr, expected_tr, atol=6e-7, rtol=0)
    still = np.all(expected_q == rotations, axis=-1)
    np.testing.assert_array_equal(q[still], old[still])
    np.testing.assert_array_equal(tr[6:], old_tr[6:])


if __name__ == '__main__':
    test_flat_phrase_break_and_velocity_order()
    test_off_and_invalid_presets()
    test_idle_neighbours_move_while_support_is_fixed()
    test_bake_preserves_unedited_chains()
    print('4 hand expression checks passed')
