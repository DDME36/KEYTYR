"""Contract tests for KEYTYR_HAND_ENGINE=classic (main baseline isolation, no V2/V3 extensions)."""
import os
import sys
from pathlib import Path
from unittest.mock import patch

if 'motion_profile' not in sys.modules:
    os.environ.setdefault('KEYTYR_HAND_ENGINE', 'classic')
    os.environ.pop('KEYTYR_EXP', None)
    os.environ.pop('KEYTYR_TOUCH', None)

import numpy as np
import motion_profile

assert motion_profile.ENGINE == 'classic', f'Run test_engine_classic.py with KEYTYR_HAND_ENGINE=classic (got {motion_profile.ENGINE!r})'

import forearm_pass as fp
import gpu_refine as gr
import own_gen as og
import rest_pose as rp
import travel_shape as ts
from keyboard import Keyboard

OFFS = {'L': np.zeros((5, 3)), 'R': np.array([[-0.055, 0, 0.04], [-0.022, 0, 0], [0.0, 0, -0.006], [0.022, 0, 0], [0.046, 0, 0.015]])}


def test_classic_flags_and_constants():
    assert not og.PLAY_V2 and not og.PLAY_V3
    assert not gr.PLAY_V2 and not gr.PLAY_V3 and not gr.SPLAY_CAP_V2
    assert not rp.REST_V2 and abs(rp.BACK_M - 0.055) < 1e-9
    assert list(rp.REST_FLEX_DEG[2]) == [16.0, 26.0, 10.0]
    assert not fp.TORSO_SWAY and abs(fp.ULNAR_DEV_DEG - 32.0) < 1e-9
    assert not ts.SLOT_SAFE and not ts.PREP_V3 and not ts.CONTINUITY_V3
    assert motion_profile.BAKED_SUSTAIN_MODE == 'off'
    assert motion_profile.touch_style() == 'off'


def test_classic_preserves_baseline_octave_fingering():
    seq = [
        dict(pitch=49, start=0.874, end=1.072, soundStart=0.874, soundEnd=1.072, velocity=80, lockedHand='L'),
        dict(pitch=25, start=1.269, end=1.861, soundStart=1.269, soundEnd=1.861, velocity=80, lockedHand='L'),
        dict(pitch=37, start=1.269, end=1.861, soundStart=1.269, soundEnd=1.861, velocity=80, lockedHand='L'),
        dict(pitch=49, start=1.466, end=1.664, soundStart=1.466, soundEnd=1.664, velocity=80, lockedHand='L'),
    ]
    planned, warns, _ = og.finger_notes(seq)
    assert not warns, warns
    oct_f = sorted([(n['pitch'], n['finger']) for n in planned if abs(n['soundStart'] - 1.269) < 0.02])
    assert oct_f == [(25, 5), (37, 4)], oct_f


def test_classic_skips_v2_pedalled_early_release_and_baked_sustain():
    kb = Keyboard()
    slot_notes = [
        dict(pitch=79, hand='R', finger=2, start=0.56, end=2.29, release=2.29, soundStart=0.56, soundEnd=2.29, channel=0),
        dict(pitch=86, hand='R', finger=5, start=0.77, end=1.21, release=1.21, soundStart=0.77, soundEnd=1.21, channel=0),
        dict(pitch=87, hand='R', finger=5, start=1.21, end=1.43, release=1.43, soundStart=1.21, soundEnd=1.43, channel=0),
    ]
    og.early_release(slot_notes, kb, OFFS, og.pedal_down_fn([(0.0, 64, 127, 0), (3.0, 64, 0, 0)]))
    assert abs(slot_notes[0]['release'] - 2.29) < 1e-6, slot_notes[0]

    chord = [
        dict(pitch=64, hand='R', finger=3, start=0.0, end=1.2, release=1.2, soundStart=0.0, soundEnd=1.2, channel=0),
        dict(pitch=67, hand='R', finger=5, start=0.0, end=1.2, release=1.2, soundStart=0.0, soundEnd=1.2, channel=0),
        dict(pitch=60, hand='R', finger=1, start=0.5, end=0.8, release=0.8, soundStart=0.5, soundEnd=0.8, channel=0),
    ]
    og.early_release(chord, kb, OFFS, og.pedal_down_fn([(0.0, 64, 127, 0), (1.5, 64, 0, 0)]))
    assert abs(chord[0]['release'] - 1.2) < 1e-6 and abs(chord[1]['release'] - 1.2) < 1e-6, chord

    baked_syn = [dict(pitch=48 + i, start=i * 0.05, end=4.0) for i in range(24)]
    assert not og.detect_baked_sustain(baked_syn, [])
    three = [
        dict(pitch=67, start=0.0, end=2.0, soundStart=0.0, soundEnd=2.0, velocity=80, lockedHand='R'),
        dict(pitch=64, start=0.5, end=0.8, soundStart=0.5, soundEnd=0.8, velocity=80, lockedHand='R'),
        dict(pitch=60, start=1.0, end=1.3, soundStart=1.0, soundEnd=1.3, velocity=80, lockedHand='R'),
    ]
    pl, _, _ = og.finger_notes(three, baked_sustain=True)
    assert abs(pl[0]['release'] - 2.0) < 1e-6, pl[0]


def test_classic_uses_legacy_rest_weights_and_guard_window():
    # Classic rest_pose uses REST_V2=False (BACK_M = 55 mm) and legacy guard keeps +-20 ms release exemption.
    gt = np.array([0.0, 3.0, 6.0])
    ww, wf, ps = rp.rest_weights(gt, [[0.0, 1.0], [5.0, 6.0]])
    assert 0.0 <= wf[1] <= ww[1] <= 1.0 and 0.0 <= ps[1] <= 1.0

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

    before = {'L': np.zeros((n, 29)), 'R': np.zeros((n, 29))}
    poses = {s: v.copy() for s, v in before.items()}
    poses['R'][20:22, 28] = 0.20
    with patch.dict(os.environ, {'TRAVEL_CPU_GUARD': '1'}):
        assert ts.guard_collisions({'step': dt, 'contacts': cs}, before, poses, {'L': _S(-1.0), 'R': _S(0.0)}, _Sch(times), _KB()) == 0


if __name__ == '__main__':
    test_classic_flags_and_constants()
    test_classic_preserves_baseline_octave_fingering()
    test_classic_skips_v2_pedalled_early_release_and_baked_sustain()
    test_classic_uses_legacy_rest_weights_and_guard_window()
    print('engine classic ok')
