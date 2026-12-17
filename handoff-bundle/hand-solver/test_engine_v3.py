"""Contract tests for KEYTYR_HAND_ENGINE=v3 (V3.2 biomechanics + contact fidelity + restrike preservation)."""
import os
import sys

if 'motion_profile' not in sys.modules:
    os.environ.setdefault('KEYTYR_HAND_ENGINE', 'v3')
    os.environ.pop('KEYTYR_EXP', None)
    os.environ.pop('KEYTYR_TOUCH', None)

import numpy as np
import motion_profile

assert motion_profile.ENGINE == 'v3', f'Run test_engine_v3.py with KEYTYR_HAND_ENGINE=v3 (got {motion_profile.ENGINE!r})'

import gpu_refine as gr
import own_gen as og
import rest_pose as rp
import travel_shape as ts
from keyboard import Keyboard

OFFS = {'L': np.zeros((5, 3)), 'R': np.array([[-0.055, 0, 0.04], [-0.022, 0, 0], [0.0, 0, -0.006], [0.022, 0, 0], [0.046, 0, 0.015]])}


def test_v3_flags_and_expression_default_off():
    assert motion_profile.DEFAULT_ENGINE == 'v2'  # V2 remains default while V3 is validated
    assert motion_profile.IS_V2 and motion_profile.PLAY_V2 and motion_profile.IS_V3 and motion_profile.PLAY_V3
    assert motion_profile.CONTACT_AWARE_V3 and motion_profile.WEIGHT_TRANSFER_V3
    assert motion_profile.INDEPENDENCE_V3 and motion_profile.STIFFNESS_V3
    assert motion_profile.PREP_V3 and motion_profile.CONTINUITY_V3
    assert og.PLAY_V3 and gr.PLAY_V3 and ts.PREP_V3 and ts.CONTINUITY_V3 and ts.SLOT_SAFE
    assert rp.REST_V2
    assert gr.TOGETHER_K == gr.TOGETHER_K_V3
    assert motion_profile.touch_style() == 'off'


def test_v3_inherits_v2_octave_and_early_release():
    seq = [
        dict(pitch=49, start=0.874, end=1.072, soundStart=0.874, soundEnd=1.072, velocity=80, lockedHand='L'),
        dict(pitch=25, start=1.269, end=1.861, soundStart=1.269, soundEnd=1.861, velocity=80, lockedHand='L'),
        dict(pitch=37, start=1.269, end=1.861, soundStart=1.269, soundEnd=1.861, velocity=80, lockedHand='L'),
        dict(pitch=49, start=1.466, end=1.664, soundStart=1.466, soundEnd=1.664, velocity=80, lockedHand='L'),
    ]
    planned, warns, _ = og.finger_notes(seq)
    assert not warns, warns
    oct_f = sorted([(n['pitch'], n['finger']) for n in planned if abs(n['soundStart'] - 1.269) < 0.02])
    assert oct_f == [(25, 5), (37, 1)], oct_f

    kb = Keyboard()
    slot_notes = [
        dict(pitch=79, hand='R', finger=2, start=0.56, end=2.29, release=2.29, soundStart=0.56, soundEnd=2.29, channel=0),
        dict(pitch=86, hand='R', finger=5, start=0.77, end=1.21, release=1.21, soundStart=0.77, soundEnd=1.21, channel=0),
        dict(pitch=87, hand='R', finger=5, start=1.21, end=1.43, release=1.43, soundStart=1.21, soundEnd=1.43, channel=0),
    ]
    og.early_release(slot_notes, kb, OFFS, og.pedal_down_fn([(0.0, 64, 127, 0), (3.0, 64, 0, 0)]))
    assert slot_notes[0]['release'] < 0.72 and abs(slot_notes[0]['soundEnd'] - 2.29) < 1e-6


def test_v3_stage2_locks_anchors_and_restrike_by_default():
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
    x = np.random.default_rng(3).normal(0.0, 0.02, (n, 29))
    x[:, 1] = 0.08
    x[19:24, 1] += [0.001, 0.0025, 0.0035, 0.0022, 0.0008]
    ox = np.full(n, -0.6)
    cw = ts.calm_idle_wrist(x, cs, times, dt, other_x=ox)
    cf = ts.calm_free_fingers(cw, cs, times, dt)
    xp = cf.copy()
    ts.plan_next_contacts(xp, cs, times, dt, ox)
    sc = ts.smooth_free_continuity(xp, cs, times, dt, other_x=ox)
    # Frame 32 equals hold[1] exactly, so locked span is [9, 33) (frames 9..32).
    assert np.array_equal(sc[9:33, :8], x[9:33, :8])
    assert np.array_equal(sc[9:33][:, ts.FINGER_COLS[0]], x[9:33][:, ts.FINGER_COLS[0]])
    assert ts.busy_mask(cs, times)[18:25].all()


def test_v3_guard_tight_mine_and_absolute_report():
    dt, n = 1.0 / 60.0, 50
    times = np.arange(n) * dt
    cs = [{'hand': 'R', 'finger': 1, 'keyId': 'Key56', 'phases': {
        'press': [times[10], times[12]], 'hold': [times[12], times[18]], 'release': [times[18], times[20] + 0.006]}}]

    class _S:
        def __init__(self, x):
            self.x = x; self.sph_f = np.array([0], int); self.sph_r = np.array([0.005]); self.n_sub = np.zeros(5, int); self.ff_idx = []
        def geometry(self, pose):
            return None, None, np.empty((0, 3)), np.array([[self.x, 0.020 - 0.05 * pose[28], 0.0]])

    class _KB:
        def near(self, a, b): return np.array([56 - 21], int)
        def signed_distance(self, pts, rad, keys, ang): return (pts[:, 1] - rad - 0.010)[:, None] if len(pts) else np.empty((0, len(keys)))

    class _Sch:
        def __init__(self, t): self.times = t
        def angles(self, keys, t): return np.zeros(len(keys))

    prev = os.environ.get('TRAVEL_CPU_GUARD')
    os.environ['TRAVEL_CPU_GUARD'] = '1'
    try:
        before = {'L': np.zeros((n, 29)), 'R': np.zeros((n, 29))}
        poses = {s: v.copy() for s, v in before.items()}
        poses['R'][20:22, 28] = 0.20  # 5 mm plunge during release and just after release[1]
        det = {}
        rev = ts.guard_collisions({'step': dt, 'contacts': cs}, before, poses, {'L': _S(-1.0), 'R': _S(0.0)}, _Sch(times), _KB(), details=det)
        assert rev > 0 and det['incrementalCollisionFrames'] >= 2 and det['residualCollisionFrames'] == 0
        assert det['absoluteBefore']['key']['maxMm'] >= 4.9 and det['absoluteBefore']['key']['framesOver3Mm'] >= 2
        assert det['absoluteAfter']['key']['maxMm'] < 0.01 and det['absoluteAfter']['key']['framesGt0Mm'] == 0
    finally:
        if prev is None:
            os.environ.pop('TRAVEL_CPU_GUARD', None)
        else:
            os.environ['TRAVEL_CPU_GUARD'] = prev


if __name__ == '__main__':
    test_v3_flags_and_expression_default_off()
    test_v3_inherits_v2_octave_and_early_release()
    test_v3_stage2_locks_anchors_and_restrike_by_default()
    test_v3_guard_tight_mine_and_absolute_report()
    print('engine v3 ok')
