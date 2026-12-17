"""Self-check for travel_shape: the reshaped wrist path joins the original smoothly, lifts, and leaves contacts alone."""
import os
from unittest.mock import patch
import numpy as np

import travel_shape as ts


def test_quintic_end_states():
    p = ts.quintic(0.0, 0.1, 0.0, 0.2, 0.0, 0.0, 0.6, 37)
    assert abs(p[0]) < 1e-12 and abs(p[-1] - 0.2) < 1e-9
    v = np.diff(p) / (0.6 / 36)
    assert abs(v[-1]) < 0.02 and v.min() > -0.01            # arrives at rest, never runs backwards


def test_reshape_travel_is_continuous_and_lifts():
    dt, n = 1 / 60, 120
    x = np.zeros((n, 29))
    s = np.clip((np.arange(n) - 70) / 20, 0, 1)
    x[:, 0] = 0.15 * (10 * s**3 - 15 * s**4 + 6 * s**5)    # a late, fast 150 mm move inside a free stretch 10..110
    x[:, 1] = 0.03
    other = np.full(n, -0.5)
    new = ts.reshape_travel(x, other, dt, 10, 110)
    assert new is not None
    track = x[:, 0].copy(); track[10:110] = new[:, 0]
    assert np.abs(np.diff(track, 2)).max() < 0.002            # no kink where the edit meets the original
    assert (new[:, 1] >= 0.03 - 1e-9).all() and new[:, 1].max() > 0.03 + 0.012   # lifts about 15 mm, never dips
    half = np.argmax(np.abs(new[:, 0] - new[0, 0]) > 0.075)
    assert half < 40                                           # halfway there well before the original (frame 80 -> 70)


def test_other_hand_blocks_move():
    dt, n = 1 / 60, 60
    x = np.zeros((n, 29)); x[:, 0] = np.linspace(0, .1, n)
    other = np.full(n, 0.12)                                   # standing right where the hand would go early
    assert ts.reshape_travel(x, other, dt, 0, n) is None


def test_calm_weight_keeps_contact_exact():
    times = np.arange(0, 2, 1 / 60)
    c = {'finger': 2, 'phases': {'approach': [0.4, 0.5], 'press': [0.5, 0.56], 'hold': [0.56, 1.2], 'release': [1.2, 1.24]}}
    w = ts.calm_weight([c], times, 2)
    on_key = (times >= 0.5) & (times <= 1.2)                 # from the touch to the end of the hold the pad is left alone
    assert (w[on_key] == 0).all() and w[times < 0.5 - ts.LAND_EASE_S].min() == 1 and w[times > 1.24].min() == 1
    assert ts.calm_weight([c], times, 3).min() == 1          # other fingers are not held back by this contact


def test_calm_idle_wrist_preserves_contacts_and_damps_chatter():
    dt = 1.0 / 60.0
    times = np.arange(0, 2.0, dt)
    c = {'finger': 2, 'phases': {'approach': [0.4, 0.5], 'press': [0.5, 0.56], 'hold': [0.56, 1.2], 'release': [1.2, 1.24]}}
    x = np.zeros((len(times), 29))
    chatter = 0.002 * np.sin(2.0 * np.pi * 8.0 * times)
    chatter_deg = 0.04 * np.cos(2.0 * np.pi * 8.0 * times)
    x[:, 0] = chatter
    x[:, 1] = 0.03 + chatter
    x[:, 6] = -0.2 + chatter_deg
    out = ts.calm_idle_wrist(x, [c], times, dt)
    on_contact = (times >= 0.5) & (times <= 1.2)
    assert np.array_equal(out[on_contact, :8], x[on_contact, :8])
    idle = (times <= 0.40) | (times >= 1.35)
    before_rms = float(np.sqrt(np.mean(chatter[idle] ** 2)))
    after_rms = float(np.sqrt(np.mean(out[idle, 0] ** 2)))
    assert after_rms < 0.25 * before_rms, (before_rms, after_rms)


def test_calm_idle_wrist_preserves_xyz_during_crossing_and_damps_angle():
    dt = 1.0 / 60.0
    times = np.arange(0, 1.5, dt)
    x = np.zeros((len(times), 29))
    chatter = 0.002 * np.sin(2.0 * np.pi * 8.0 * times)
    ang_chatter = 0.05 * np.cos(2.0 * np.pi * 8.0 * times)
    x[:, 0] = 0.04 + chatter
    x[:, 1] = 0.03 + chatter
    x[:, 6] = -0.2 + ang_chatter
    other_x = np.full(len(times), 0.0)                      # within 0.06 m -> XYZ smoothing weight == 0
    out = ts.calm_idle_wrist(x, [], times, dt, other_x=other_x)
    assert np.allclose(out[:, :3], x[:, :3], atol=1e-12)
    ang_before = float(np.sqrt(np.mean(ang_chatter[10:-10] ** 2)))
    ang_after = float(np.sqrt(np.mean((out[10:-10, 6] + 0.2) ** 2)))
    assert ang_after < 0.25 * ang_before, (ang_before, ang_after)


def test_guard_collisions_reverts_wrist_on_finger_collision():
    class _MockSolver:
        def __init__(self, r=0.01):
            self.sph_f = np.array([1], dtype=int)           # part=1 (index finger) located at wrist xyz
            self.sph_r = np.array([r], dtype=float)
            self.n_sub = np.zeros(5, dtype=int)
            self.ff_idx = []

        def geometry(self, pose):
            return None, None, np.empty((0, 3), dtype=float), pose[:3][None, :].copy()

    class _MockKB:
        def near(self, xlo, xhi):
            return np.array([0], dtype=int)

        def signed_distance(self, pts, rad, keys, ang):
            # key 0 surface at y = 0.010 across all x/z
            if len(pts) == 0:
                return np.empty((0, len(keys)), dtype=float)
            return (pts[:, 1] - rad - 0.010)[:, None]

    class _MockSch:
        def __init__(self, times):
            self.times = times

        def angles(self, keys, t):
            return np.zeros(len(keys), dtype=float)

    prev_env = os.environ.get('TRAVEL_CPU_GUARD')
    os.environ['TRAVEL_CPU_GUARD'] = '1'
    try:
        dt = 1.0 / 60.0
        times = np.arange(0, 1.0, dt)
        n = len(times)
        before = {'L': np.zeros((n, 29)), 'R': np.zeros((n, 29))}
        before['L'][:, :3] = [0.00, 0.035, 0.0]
        before['R'][:, :3] = [0.10, 0.035, 0.0]
        poses = {'L': before['L'].copy(), 'R': before['R'].copy()}
        # Frame 15: wrist-only move pushes L finger-1 into R hand (hand-hand collision)
        poses['L'][15, 0] = 0.095
        # Frame 40: wrist-only move drops L finger-1 into key 0 surface (key collision)
        poses['L'][40, 1] = 0.002
        solvers = {'L': _MockSolver(), 'R': _MockSolver()}
        m = {'step': dt, 'contacts': []}
        touched = ts.guard_collisions(m, before, poses, solvers, _MockSch(times), _MockKB())
        assert touched > 0
        assert abs(poses['L'][15, 0] - before['L'][15, 0]) < 1e-4, poses['L'][15, :3]
        assert abs(poses['L'][40, 1] - before['L'][40, 1]) < 1e-4, poses['L'][40, :3]

        # A one-frame collision should ease the same finger back over neighbouring frames.
        # A boolean blur used to jump from the edited angle to the original and straight back.
        poses = {s: x.copy() for s, x in before.items()}
        poses['L'][:, 16] = .2       # index MCP
        poses['L'][:, 19] = .1       # unaffected middle MCP
        poses['L'][:, 2] = .001      # unaffected wrist travel
        poses['L'][30, 16] = .6

        class _BendingIndex(_MockSolver):
            def geometry(self, pose):
                fk, tips, pads, sph = super().geometry(pose)
                sph[0, 1] -= .05 * pose[16]
                return fk, tips, pads, sph

        solvers['L'] = _BendingIndex()
        det = {}
        with patch.object(ts.motion_profile, 'LOOKAHEAD', True):
            rev = ts.guard_collisions(m, before, poses, solvers, _MockSch(times), _MockKB(), details=det)
        assert det['collisionFrames'] == 1 and det['collisionFramesByKind'] == {'key': 1, 'hand': 0, 'finger': 0}, det
        assert det['revertedFrames'] == rev and det['revertedFrames'] > 1 and det['blendedFrames'] >= rev, det
        assert det['residualCollisionFrames'] == 0, det
        curve = poses['L'][:, 16]
        assert curve[30] == 0 and curve[0] == curve[-1] == .2
        assert np.any((curve > 0) & (curve < .2))
        assert np.allclose(curve[20:31], curve[30:41][::-1])
        assert np.all(np.diff(curve[30:]) >= 0)
        assert np.all(poses['L'][:, 19] == .1) and np.all(poses['L'][:, 2] == .001)
        assert np.array_equal(poses['R'], before['R'])
    finally:
        if prev_env is None:
            os.environ.pop('TRAVEL_CPU_GUARD', None)
        else:
            os.environ['TRAVEL_CPU_GUARD'] = prev_env


def test_reshape_travel_followthrough_gathers_smoothly():
    dt, n = 1 / 60, 90
    x = np.zeros((n, 29))
    s = np.clip(np.arange(n) / (n - 1), 0.0, 1.0)
    x[:, 0] = 0.20 * (10 * s**3 - 15 * s**4 + 6 * s**5)
    x[:, 1] = 0.03
    x[:, 13] = np.deg2rad(-12.0)
    x[:, 9:13] = np.deg2rad([-8.0, 0.0, 6.0, 12.0])
    other = np.full(n, -0.5)
    new = ts.reshape_travel(x, other, dt, 0, n)
    assert new is not None
    assert new[:, 2].max() >= 0.010
    cand = ts.reshape_travel_followthrough(x, new, dt, 0, n, side='R')
    assert np.allclose(cand[0, 8:], x[0, 8:], atol=1e-9)
    assert np.allclose(cand[-1, 8:], x[-1, 8:], atol=1e-9)
    m = int(round(min(n * dt, ts.travel_time(0.20)) / dt))
    mid = m // 2
    assert cand[mid, 13] > np.deg2rad(4.5)
    assert cand[mid, 12] < x[0, 12] - np.deg2rad(6.0)


def test_gather_leap_fingers_preserves_contacts_and_gathers():
    dt, n = 1 / 60, 60
    times = np.arange(n) * dt
    x = np.zeros((n, 29))
    x[20:, 0] = 0.22 * np.clip((np.arange(40)) / 18.0, 0.0, 1.0)
    x[:, 1] = 0.03
    x[:, 13] = np.deg2rad(-12.0)
    x[:, 9:13] = np.deg2rad([-8.0, 0.0, 6.0, 12.0])
    # Contact 1 ends release at frame 18; Contact 2 begins press at frame 38 (approaches overlap -> padded free_runs would miss, airborne gap=17 frames)
    cs = [
        {'finger': 1, 'phases': {'approach': [0.0, 0.1], 'press': [0.1, 0.15], 'hold': [0.15, 0.26], 'release': [0.26, 0.30]}},
        {'finger': 5, 'phases': {'approach': [0.35, 0.63], 'press': [0.63, 0.68], 'hold': [0.68, 0.90], 'release': [0.90, 0.94]}},
    ]
    out, cnt = ts.gather_leap_fingers(x, cs, times, dt, 'R')
    assert cnt == 1
    assert np.array_equal(out[:17], x[:17])
    assert np.array_equal(out[38:], x[38:])
    mid = 27
    assert out[mid, 13] > np.deg2rad(5.0)
    assert out[mid, 12] < x[0, 12] - np.deg2rad(6.0)
    assert out[mid, 2] >= 0.012


def test_future_contacts_prepare_free_fingers_only():
    dt = 1 / 60
    times = np.arange(45) * dt
    def event(f, start, end):
        return {'finger': f, 'phases': {'press': [times[start], times[start+1]],
                                        'hold': [times[start+1], times[end]]}}
    cs = [event(2, 15, 26), event(3, 23, 29), event(2, 32, 36)]
    x = np.zeros((45, 29))
    x[14:, 0] = .02
    x[14:31, 9] = .15
    x[22:, 10] = .2
    old = x.copy()
    assert ts.plan_next_contacts(x, cs, times, dt, np.ones(45)) > 0
    assert np.array_equal(x[:3], old[:3])
    assert np.array_equal(x[14:30, :8], old[14:30, :8])
    assert np.array_equal(x[14:27, 9], old[14:27, 9])
    assert np.array_equal(x[22:, 10], old[22:, 10])
    assert np.array_equal(x[31:], old[31:])
    assert x[13, 9] > 0 and x[21, 10] > 0 and x[30, 9] < .15
    assert np.linalg.norm(np.diff(x, n=2, axis=0)) < np.linalg.norm(np.diff(old, n=2, axis=0))
    near = old.copy()
    ts.plan_next_contacts(near, cs[::-1], times, dt, old[:, 0])
    assert np.array_equal(near[:, :8], old[:, :8])
    assert np.array_equal(near[:, 8:], x[:, 8:])


def test_large_leap_begins_preparation_earlier():
    dt = 1 / 60
    times = np.arange(55) * dt
    contacts = [dict(finger=f, phases=dict(press=[times[i], times[i+1]],
                                            hold=[times[i+1], times[i+3]]))
                for f, i in ((1, 5), (2, 40))]
    x = np.zeros((55, 29))
    x[22:25, 9] = .10
    small, large = x.copy(), x.copy()
    large[15:41, 0] = np.linspace(0, .22, 26)
    for poses in (small, large):
        ts.plan_next_contacts(poses, contacts, times, dt, np.ones(55))
    assert np.array_equal(small[22:25, 9], x[22:25, 9])
    assert large[23, 9] < x[23, 9]


def test_fractional_contact_anchors_both_interpolation_samples():
    dt = 1 / 60
    times = np.arange(42) * dt
    cs = [{'finger': 1, 'phases': {'press': [15.5 * dt, 17 * dt],
                                   'hold': [17 * dt, 22.5 * dt]}},
          {'finger': 1, 'phases': {'press': [26.5 * dt, 28 * dt],
                                   'hold': [28 * dt, 32 * dt]}}]
    x = np.random.default_rng(5).normal(0, .02, (len(times), 29))
    old = x.copy()
    assert ts.plan_next_contacts(x, cs, times, dt, np.ones(len(x))) > 0
    assert np.array_equal(x[15:24], old[15:24])
    assert np.array_equal(x[26:], old[26:])
    assert np.abs(x[:, 0] - old[:, 0]).max() <= .004 + 1e-12
    assert np.abs(x[:, 8:] - old[:, 8:]).max() <= np.deg2rad(6) + 1e-12


def test_v3_adaptive_prep_lead_and_continuity_polish():
    assert abs(ts.prep_lead_seconds(0.0, 0.0, adaptive=False) - 0.20) < 1e-9
    l_small = ts.prep_lead_seconds(0.0, 0.0, adaptive=True)
    l_leap = ts.prep_lead_seconds(0.18, 0.8, adaptive=True)
    l_f1 = ts.prep_lead_seconds(0.0, 0.0, finger_pitch_gap=1, adaptive=True)
    l_f7 = ts.prep_lead_seconds(0.0, 0.0, finger_pitch_gap=7, adaptive=True)
    assert 0.16 <= l_small < l_leap <= 0.38 and l_f1 < l_f7 <= 0.38

    dt = 1.0 / 60.0
    times = np.arange(90) * dt
    rng = np.random.default_rng(11)
    x = rng.normal(0.0, 0.02, (len(times), 29))
    x[:, 0] = 0.0
    cs = [{'finger': 2, 'phases': {'approach': [0.40, 0.50], 'press': [0.50, 0.55], 'hold': [0.55, 0.90], 'release': [0.90, 0.96]}}]
    out = ts.smooth_free_continuity(x, cs, times, dt)
    assert np.array_equal(out[0], x[0]) and np.array_equal(out[-1], x[-1])
    on_key = (times >= 0.50) & (times <= 0.90)
    assert np.array_equal(out[on_key, :8], x[on_key, :8])
    assert np.array_equal(out[on_key][:, ts.FINGER_COLS[1]], x[on_key][:, ts.FINGER_COLS[1]])
    assert np.linalg.norm(np.diff(out[:, 3:], n=3, axis=0)) < 0.75 * np.linalg.norm(np.diff(x[:, 3:], n=3, axis=0))


def test_v31_plan_next_contacts_chord_permutation_invariance():
    from itertools import permutations
    dt, n = 1.0 / 60.0, 65
    times = np.arange(n) * dt
    base = np.zeros((n, 29))
    base[18:45, 0] = np.linspace(0.0, 0.22, 27)
    base[45:, 0] = 0.22
    for fg, col in ((2, 9), (3, 10), (5, 12)):
        base[26:31, col] = 0.12
    prev_c = {'finger': 1, 'keyId': 'Key60', 'phases': {'press': [times[5], times[6]], 'hold': [times[6], times[8]]}}
    chord = [
        {'finger': 2, 'keyId': 'Key72', 'phases': {'press': [times[45], times[46]], 'hold': [times[46], times[49]]}},
        {'finger': 3, 'keyId': 'Key76', 'phases': {'press': [times[45] + 0.010, times[47]], 'hold': [times[47], times[50]]}},
        {'finger': 5, 'keyId': 'Key79', 'phases': {'press': [times[45] + 0.020, times[48]], 'hold': [times[48], times[51]]}},
    ]
    for adaptive in (False, True):
        ref = None
        for perm in permutations(chord):
            x = base.copy()
            ts.plan_next_contacts(x, [prev_c, *perm], times, dt, np.full(n, -1.0), adaptive=adaptive)
            if ref is None:
                ref = x
            else:
                assert np.array_equal(x, ref), f'chord permutation changed plan (adaptive={adaptive})'
        # Every finger in the chord must share the leap anticipation, not only the first note.
        no_leap = base.copy(); no_leap[:, 0] = 0.0
        ts.plan_next_contacts(no_leap, [prev_c, *chord], times, dt, np.full(n, -1.0), adaptive=adaptive)
        for col in (9, 10, 12):
            assert ref[28, col] < no_leap[28, col] - 1e-4, (adaptive, col, ref[28, col], no_leap[28, col])


def test_v31_slot_clearance_blocks_sideways_drift_in_prep_and_continuity():
    import solver as sv_mod
    from calibrate import load_overlay
    from keyboard import Keyboard
    from rig import load_hands

    kb = Keyboard()
    hands = load_hands(kb.layout, 'v8')[0]
    sv = sv_mod.HandSolver(hands['R'], kb, sv_mod.Schedule([], {}, kb), load_overlay(hands))
    dt, n = 1.0 / 60.0, 48
    times = np.arange(n) * dt
    # Position R hand so finger 3 (index 2) sits low inside the D4/E4/G4 black-key slot region.
    pose = sv.home.copy()
    fk0 = sv.h.fk(pose)
    tip3 = (fk0['p'][2, 2] + sv.tips[2] @ fk0['R'][2, 2].T).mean(0)
    b_front = float(np.median([kb.rest_pos[k, 2] + kb.prim_c[k, 0, 2] + kb.prim_h[k, 0, 2] for k in (40, 42, 45)]))
    b_top = float(np.median([kb.rest_pos[k, 1] + kb.region_lo[k, 1] for k in (40, 42, 45)]))
    pose[1] += (b_top - 0.008) - tip3[1]
    pose[2] += (b_front - 0.015) - tip3[2]
    x = np.tile(pose, (n, 1))
    # Vary middle-finger abduction (col 10) sharply so unfiltered smoothing / prep would drag it sideways.
    x[14:30, 10] += 0.14
    sc = ts._slot_clearance_weight(x, sv, kb, dt)
    in_slot = sc[:, 1] == 0.0
    assert in_slot[16:28].all(), f'expected finger 3 inside black-key slot, got min={sc[:, 1].min()}'

    with patch.object(ts, 'SLOT_SAFE', True):
        out_plain = ts.smooth_free_continuity(x, [], times, dt)
        out_slot = ts.smooth_free_continuity(x, [], times, dt, solver=sv, kb=kb)
        assert np.max(np.abs(out_plain[in_slot, 10] - x[in_slot, 10])) > 1e-3
        assert np.array_equal(out_slot[in_slot, 10], x[in_slot, 10]), 'continuity polish moved abduction inside black-key slot'

        cs = [{'finger': 3, 'keyId': 'Key62', 'phases': {'press': [times[34], times[35]], 'hold': [times[35], times[38]], 'release': [times[38], times[40]]}}]
        xp_plain = x.copy(); xp_slot = x.copy()
        ts.plan_next_contacts(xp_plain, cs, times, dt, np.full(n, -1.0), adaptive=True)
        ts.plan_next_contacts(xp_slot, cs, times, dt, np.full(n, -1.0), adaptive=True, solver=sv, kb=kb)
        assert np.max(np.abs(xp_plain[in_slot, 10] - x[in_slot, 10])) > 1e-3
        assert np.array_equal(xp_slot[in_slot, 10], x[in_slot, 10]), 'plan_next_contacts moved abduction inside black-key slot'


def test_v31_fractional_contact_anchors_locked_everywhere():
    dt, n = 1.0 / 60.0, 50
    times = np.arange(n) * dt
    rng = np.random.default_rng(7)
    x = rng.normal(0.0, 0.03, (n, 29))
    x[:, 0] = 0.0
    cs = [{'finger': 2, 'phases': {
        'approach': [13.0 * dt, 15.5 * dt],
        'press': [15.5 * dt, 17.0 * dt],
        'hold': [17.0 * dt, 22.5 * dt],
        'release': [22.5 * dt, 24.5 * dt],
    }}]
    locked = ts.contact_anchor_mask(cs, times, f=2)
    assert locked[15:24].all() and not locked[14] and not locked[24]
    fcols = ts.FINGER_COLS[1]
    for out in (
        ts.smooth_free_continuity(x, cs, times, dt),
        ts.calm_idle_wrist(x, cs, times, dt, lock_anchors=True),
        ts.calm_free_fingers(x, cs, times, dt, lock_anchors=True),
    ):
        assert np.array_equal(out[15:24, :8], x[15:24, :8])
        assert np.array_equal(out[15:24][:, fcols], x[15:24][:, fcols])
    xp = x.copy()
    ts.plan_next_contacts(xp, cs, times, dt, np.full(n, -1.0), adaptive=True)
    assert np.array_equal(xp[15:24, :8], x[15:24, :8])
    assert np.array_equal(xp[15:24][:, fcols], x[15:24][:, fcols])
    with patch.object(ts.motion_profile, 'PLAY_V3', True):
        assert ts.busy_mask(cs, times)[15:24].all()
        assert ts.busy_mask([dict(cs[0], earlyRelease=True)], times)[15:24].all()


def test_v31_restrike_lift_preserved_and_guard_catches_release_plunge():
    dt, n = 1.0 / 60.0, 50
    times = np.arange(n) * dt
    # Same-key restrike on Key56 separated by 6 frames (~0.10 s) with an explicit lift arch in between.
    cs = [
        {'finger': 1, 'keyId': 'Key56', 'phases': {
            'press': [times[10], times[12]], 'hold': [times[12], times[18]], 'release': [times[18], times[20] + 0.006]}},
        {'finger': 1, 'keyId': 'Key56', 'phases': {
            'press': [times[24], times[26]], 'hold': [times[26], times[32]], 'release': [times[32], times[34]]}},
    ]
    x = np.zeros((n, 29))
    x[20:23, 28] = [0.22, 0.30, 0.18]
    old = x.copy()
    ts.plan_next_contacts(x, cs, times, dt, np.full(n, -1.0), adaptive=True)
    assert np.array_equal(x[19:24][:, ts.FINGER_COLS[0]], old[19:24][:, ts.FINGER_COLS[0]]), 'same-key restrike lift was flattened'
    # Permutation invariance must still hold with restrike locking.
    x_rev = old.copy()
    ts.plan_next_contacts(x_rev, cs[::-1], times, dt, np.full(n, -1.0), adaptive=True)
    assert np.array_equal(x_rev, x)
    # Different-key short gap remains eligible for preparation (not falsely locked).
    cs_diff = [cs[0], dict(cs[1], keyId='Key60')]
    x_diff = old.copy()
    ts.plan_next_contacts(x_diff, cs_diff, times, dt, np.full(n, -1.0), adaptive=True)
    assert not np.array_equal(x_diff[20:23, 28], old[20:23, 28])

    # Guard must catch own-key plunges during release (frame 20) and just after release[1] (frame 21) in V3.
    class _ThumbSolver:
        def __init__(self, x_off=0.0):
            self.x_off = x_off
            self.sph_f = np.array([0], dtype=int)
            self.sph_r = np.array([0.005], dtype=float)
            self.n_sub = np.zeros(5, dtype=int)
            self.ff_idx = []
        def geometry(self, pose):
            p = np.array([[self.x_off, 0.020 - 0.05 * pose[28], 0.0]], dtype=float)
            return None, None, np.empty((0, 3), dtype=float), p

    class _Key56KB:
        def near(self, xlo, xhi):
            return np.array([56 - 21], dtype=int)
        def signed_distance(self, pts, rad, keys, ang):
            return (pts[:, 1] - rad - 0.010)[:, None] if len(pts) else np.empty((0, len(keys)))

    class _FlatSch:
        def __init__(self, t):
            self.times = t
        def angles(self, keys, t):
            return np.zeros(len(keys), dtype=float)

    prev_env = os.environ.get('TRAVEL_CPU_GUARD')
    os.environ['TRAVEL_CPU_GUARD'] = '1'
    try:
        m = {'step': dt, 'contacts': [dict(c, hand='R') for c in cs]}
        before = {'L': np.zeros((n, 29)), 'R': np.zeros((n, 29))}
        before['L'][:, 28] = 0.0
        poses = {s: v.copy() for s, v in before.items()}
        # Push R thumb 5 mm into its own Key56 at frame 20 (mid-release) and frame 21 (10 ms after release[1]).
        poses['R'][20:22, 28] = 0.20
        solvers = {'L': _ThumbSolver(-1.0), 'R': _ThumbSolver(0.0)}
        det = {}
        with patch.object(ts.motion_profile, 'PLAY_V3', True):
            rev = ts.guard_collisions(m, before, poses, solvers, _FlatSch(times), _Key56KB(), details=det)
        assert rev > 0 and det['collisionFrames'] >= 2 and det['residualCollisionFrames'] == 0, (rev, det)
        assert np.allclose(poses['R'][20:22, 28], 0.0, atol=1e-4), poses['R'][20:22, 28]
        # Legacy mode (PLAY_V3=False) keeps its existing +-20 ms release exemption untouched.
        poses_leg = {s: v.copy() for s, v in before.items()}
        poses_leg['R'][20:22, 28] = 0.20
        with patch.object(ts.motion_profile, 'PLAY_V3', False):
            assert ts.guard_collisions(m, before, poses_leg, solvers, _FlatSch(times), _Key56KB()) == 0
    finally:
        if prev_env is None:
            os.environ.pop('TRAVEL_CPU_GUARD', None)
        else:
            os.environ['TRAVEL_CPU_GUARD'] = prev_env


def test_v32_shared_restrike_mask_and_wrist_preservation():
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
    rm_all = ts.restrike_protection_mask(cs, times, f=None)
    rm_f1 = ts.restrike_protection_mask(cs, times, f=1)
    rm_f2 = ts.restrike_protection_mask(cs, times, f=2)
    assert rm_f1[18:25].all() and np.array_equal(rm_all, rm_f1) and not rm_f2.any()
    assert np.array_equal(ts.restrike_protection_mask(cs[::-1], times, f=1), rm_f1)
    # Different-key gap or missing keyId is NOT masked.
    assert not ts.restrike_protection_mask([cs[0], dict(cs[1], keyId='Key60')], times, f=1).any()
    assert not ts.restrike_protection_mask([dict(cs[0], keyId=None), dict(cs[1], keyId=None)], times, f=1).any()
    # Gap > 0.30 s is NOT masked.
    cs_far = [cs[0], {'hand': 'R', 'finger': 1, 'keyId': 'Key56', 'phases': {
        'press': [times[40], times[42]], 'hold': [times[42], times[46]], 'release': [times[46], times[48]]}}]
    assert not ts.restrike_protection_mask(cs_far, times, f=1).any()

    # Build a path with both a thumb lift arch AND a 3 mm wrist-bob lift across frames 19..23,
    # plus free-finger chatter on finger 2 (which must still be calmed).
    rng = np.random.default_rng(19)
    x = np.zeros((n, 29))
    x[:, 1] = 0.080
    x[19:24, 1] += [0.0008, 0.0022, 0.0030, 0.0020, 0.0006]
    x[19:24, 8] = [0.04, 0.14, 0.20, 0.15, 0.05]
    x[:, 16] = rng.normal(0.0, 0.08, n)
    ox = np.full(n, -0.5)
    with patch.object(ts.motion_profile, 'PLAY_V3', True), \
            patch.object(ts.motion_profile, 'PREP_V3', True), \
            patch.object(ts.motion_profile, 'CONTINUITY_V3', True):
        cw = ts.calm_idle_wrist(x, cs, times, dt, other_x=ox)
        assert np.array_equal(cw[18:25, :8], x[18:25, :8]), 'calm_idle_wrist altered restrike wrist arc'
        cf = ts.calm_free_fingers(x, cs, times, dt)
        assert np.array_equal(cf[18:25][:, ts.FINGER_COLS[0]], x[18:25][:, ts.FINGER_COLS[0]]), 'calm_free_fingers flattened restrike'
        assert not np.array_equal(cf[18:25, 16], x[18:25, 16]), 'unrelated free finger 2 should still be smoothed'
        xp = x.copy()
        ts.plan_next_contacts(xp, cs, times, dt, ox, adaptive=True)
        assert np.array_equal(xp[18:25, :8], x[18:25, :8]), 'plan_next_contacts altered restrike wrist arc'
        assert np.array_equal(xp[18:25][:, ts.FINGER_COLS[0]], x[18:25][:, ts.FINGER_COLS[0]])
        sc = ts.smooth_free_continuity(x, cs, times, dt, other_x=ox)
        assert np.array_equal(sc[18:25, :8], x[18:25, :8]), 'smooth_free_continuity altered restrike wrist arc'
        assert np.array_equal(sc[18:25][:, ts.FINGER_COLS[0]], x[18:25][:, ts.FINGER_COLS[0]])
        assert ts.busy_mask(cs, times)[18:25].all()


def test_v32_rig_v8_restrike_repro_cpu_and_gpu_and_abs_penetration():
    """Permanent regression port of check_v31_restrike.py (1 mm & 9 mm thumb restrike on Rig V8 Key56)."""
    from scipy.optimize import brentq
    from prepare_baked import BakedSchedule, Keyboard, HandSolver, load_hands, load_overlay

    kb = Keyboard()
    hands = load_hands(kb.layout, 'v8')[0]
    overlay = load_overlay(hands)
    dt, n = 1.0 / 60.0, 50
    times = np.arange(n) * dt
    ki = kb.index(56)
    contacts = []
    for i in (10, 24):
        phases = dict(
            approach=[times[i - 5], times[i]],
            press=[times[i], times[i + 2]],
            hold=[times[i + 2], times[i + 8]],
            release=[times[i + 8], times[i + 10] + (0.006 if i == 10 else 0.0)],
        )
        contacts.append(dict(hand='R', finger=1, keyId='Key56', noteId=str(i), phases=phases))
    angles = kb.max_angle[ki] * np.interp(
        np.arange(n), [0, 10, 12, 18, 20.36, 24, 26, 32, 34, 49], [0, 0, 1, 1, 0, 0, 1, 1, 0, 0]
    )
    motion = dict(t0=0.0, step=dt, frameCount=n, contacts=contacts, keys=dict(ids=['Key56'], anglesRad=angles[:, None]))
    sch = BakedSchedule(motion)
    solvers = {s: HandSolver(hands[s], kb, sch, overlay) for s in 'LR'}
    right = solvers['R']

    def tips(q):
        return right.geometry(q)[1][0]

    def distance(q, i):
        pts = tips(q)
        return 1000.0 * kb.signed_distance(pts, np.zeros(len(pts)), np.array([ki]), angles[i:i + 1]).min()

    base = right.home.copy()
    rotation, origin = kb.frame(ki, kb.max_angle[ki])
    center = (kb.region_hi[ki] + kb.region_lo[ki]) / 2.0
    pts0 = tips(base)
    base[:3] += origin + rotation @ center - pts0[pts0[:, 1].argmin()]
    left = np.tile(solvers['L'].home, (n, 1))
    left[:, 0], left[:, 1] = -0.43, 0.095

    def measure(path):
        return np.array([distance(path[i], i) for i in range(19, 24)])

    devices = ['CPU']
    try:
        import torch
        if torch.cuda.is_available():
            devices.append('CUDA')
    except ImportError:
        pass

    prev_env = os.environ.get('TRAVEL_CPU_GUARD')
    try:
        with patch.object(ts.motion_profile, 'PLAY_V3', True), \
                patch.object(ts.motion_profile, 'PREP_V3', True), \
                patch.object(ts.motion_profile, 'CONTINUITY_V3', True), \
                patch.object(ts, 'SLOT_SAFE', True):
            for peak in (1.0, 9.0):
                x = np.tile(base, (n, 1))
                targets = np.interp(
                    np.arange(n),
                    [0, 8, 10, 18, 19, 20, 21, 22, 23, 24, 32, 35, 49],
                    [3, 1, 0, 0, peak * 0.2, peak * 0.7, peak, peak * 0.78, peak * 0.28, 0, 0, 2, 3],
                )
                for i, q in enumerate(x):
                    def _err(a):
                        q[8] = a
                        return distance(q, i) - targets[i]
                    q[8] = brentq(_err, -0.23, 0.13)
                assert np.all(x >= right.lo - 1e-8) and np.all(x <= right.hi + 1e-8)
                before = dict(R=x.copy(), L=left.copy())
                poses = {s: v.copy() for s, v in before.items()}
                ts.shape_travel(motion, poses, solvers, sch, kb)
                np.testing.assert_allclose(measure(poses['R']), targets[19:24], atol=1e-6)
                abs_by_dev = {}
                for dev in devices:
                    os.environ['TRAVEL_CPU_GUARD'] = '1' if dev == 'CPU' else '0'
                    guarded = {s: v.copy() for s, v in poses.items()}
                    det = {}
                    ts.guard_collisions(motion, before, guarded, solvers, sch, kb, details=det)
                    d = measure(guarded['R'])
                    np.testing.assert_allclose(d, targets[19:24], atol=1e-6)
                    assert det['residualCollisionFrames'] == 0
                    assert 'absoluteBaseline' in det and 'absoluteBefore' in det and 'absoluteAfter' in det
                    abs_by_dev[dev] = det['absoluteAfter']
                if 'CUDA' in abs_by_dev:
                    for kind in ('all', 'key', 'hand', 'finger'):
                        assert abs(abs_by_dev['CPU'][kind]['maxMm'] - abs_by_dev['CUDA'][kind]['maxMm']) < 0.05

            # Sub-threshold penetration (0.4 mm < allow=1.5 mm) must still surface in absoluteAfter even when
            # incremental residualCollisionFrames == 0.
            x_clean = np.tile(base, (n, 1))
            t_clean = np.interp(np.arange(n), [0, 8, 10, 18, 21, 24, 32, 35, 49], [3, 1, 0, 0, 1.0, 0, 0, 2, 3])
            for i, q in enumerate(x_clean):
                def _ec(a):
                    q[8] = a
                    return distance(q, i) - t_clean[i]
                q[8] = brentq(_ec, -0.23, 0.13)
            x_sub = x_clean.copy()
            x_sub[21, 8] = brentq(lambda a: (x_sub.__setitem__((21, 8), a) or distance(x_sub[21], 21) + 0.45), -0.23, 0.13)
            for dev in devices:
                os.environ['TRAVEL_CPU_GUARD'] = '1' if dev == 'CPU' else '0'
                det = {}
                g_sub = dict(R=x_sub.copy(), L=left.copy())
                ts.guard_collisions(motion, dict(R=x_clean, L=left), g_sub, solvers, sch, kb, details=det)
                assert det['residualCollisionFrames'] == 0
                assert det['incrementalAllowMm']['key'] == 1.5
                # _collisions samples tip_sub (subset of full tip cloud), so 0.45 mm full-tip depth reports ~0.37 mm.
                assert det['absoluteAfter']['key']['maxMm'] >= 0.30, (dev, det['absoluteAfter'])
                assert det['absoluteAfter']['key']['framesGt0Mm'] >= 1
                assert set(det['absoluteAfter']['key']) == {
                    'maxMm', 'p95Mm', 'p99Mm', 'framesGt0Mm', 'framesOver1Mm', 'framesOver2Mm', 'framesOver3Mm'
                }
    finally:
        if prev_env is None:
            os.environ.pop('TRAVEL_CPU_GUARD', None)
        else:
            os.environ['TRAVEL_CPU_GUARD'] = prev_env


if __name__ == '__main__':
    test_v3_adaptive_prep_lead_and_continuity_polish()
    test_v31_plan_next_contacts_chord_permutation_invariance()
    test_v31_slot_clearance_blocks_sideways_drift_in_prep_and_continuity()
    test_v31_fractional_contact_anchors_locked_everywhere()
    test_v31_restrike_lift_preserved_and_guard_catches_release_plunge()
    test_v32_shared_restrike_mask_and_wrist_preservation()
    test_v32_rig_v8_restrike_repro_cpu_and_gpu_and_abs_penetration()
    test_large_leap_begins_preparation_earlier()
    test_fractional_contact_anchors_both_interpolation_samples()
    test_future_contacts_prepare_free_fingers_only()
    test_quintic_end_states(); test_reshape_travel_is_continuous_and_lifts(); test_other_hand_blocks_move()
    test_calm_weight_keeps_contact_exact(); test_calm_idle_wrist_preserves_contacts_and_damps_chatter()
    test_calm_idle_wrist_preserves_xyz_during_crossing_and_damps_angle()
    test_guard_collisions_reverts_wrist_on_finger_collision()
    test_reshape_travel_followthrough_gathers_smoothly()
    test_gather_leap_fingers_preserves_contacts_and_gathers()
    print('travel_shape ok')
