"""Contract tests for KEYTYR_HAND_ENGINE=v2 (V2.1 natural-motion engine, default on this branch)."""
import os
import sys
from pathlib import Path

if 'motion_profile' not in sys.modules:
    os.environ.setdefault('KEYTYR_HAND_ENGINE', 'v2')
    os.environ.pop('KEYTYR_EXP', None)
    os.environ.pop('KEYTYR_TOUCH', None)

import numpy as np
import motion_profile

assert motion_profile.ENGINE == 'v2', f'Run test_engine_v2.py with KEYTYR_HAND_ENGINE=v2 (got {motion_profile.ENGINE!r})'

import forearm_pass as fp
import gpu_refine as gr
import midi_io
import own_gen as og
import rest_pose as rp
import travel_shape as ts
from keyboard import Keyboard

OFFS = {'L': np.zeros((5, 3)), 'R': np.array([[-0.055, 0, 0.04], [-0.022, 0, 0], [0.0, 0, -0.006], [0.022, 0, 0], [0.046, 0, 0.015]])}


def test_v2_flags_and_default_engine():
    assert motion_profile.DEFAULT_ENGINE == 'v2'
    assert og.PLAY_V2 and not og.PLAY_V3
    assert gr.PLAY_V2 and not gr.PLAY_V3 and gr.SPLAY_CAP_V2
    assert rp.REST_V2 and abs(rp.BACK_M - 0.072) < 1e-9
    assert fp.TORSO_SWAY and abs(fp.ULNAR_DEV_DEG - 19.0) < 1e-9
    assert ts.SLOT_SAFE and not ts.PREP_V3 and not ts.CONTINUITY_V3
    assert motion_profile.BAKED_SUSTAIN_MODE == 'auto'
    assert motion_profile.touch_style() == 'off'


def test_v2_octave_fingering_avoids_impossible_pair():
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


def test_v2_pedalled_early_release_and_baked_sustain():
    kb = Keyboard()
    slot_notes = [
        dict(pitch=79, hand='R', finger=2, start=0.56, end=2.29, release=2.29, soundStart=0.56, soundEnd=2.29, channel=0),
        dict(pitch=86, hand='R', finger=5, start=0.77, end=1.21, release=1.21, soundStart=0.77, soundEnd=1.21, channel=0),
        dict(pitch=87, hand='R', finger=5, start=1.21, end=1.43, release=1.43, soundStart=1.21, soundEnd=1.43, channel=0),
    ]
    og.early_release(slot_notes, kb, OFFS, og.pedal_down_fn([(0.0, 64, 127, 0), (3.0, 64, 0, 0)]))
    assert slot_notes[0]['release'] < 0.72 and abs(slot_notes[0]['soundEnd'] - 2.29) < 1e-6, slot_notes[0]

    ch_wet = [
        dict(pitch=64, hand='R', finger=3, start=0.0, end=1.2, release=1.2, soundStart=0.0, soundEnd=1.2, channel=0),
        dict(pitch=67, hand='R', finger=5, start=0.0, end=1.2, release=1.2, soundStart=0.0, soundEnd=1.2, channel=0),
        dict(pitch=60, hand='R', finger=1, start=0.5, end=0.8, release=0.8, soundStart=0.5, soundEnd=0.8, channel=0),
    ]
    og.early_release(ch_wet, kb, OFFS, og.pedal_down_fn([(0.0, 64, 127, 0), (1.5, 64, 0, 0)]))
    assert ch_wet[0]['release'] < 0.42 and ch_wet[1]['release'] < 0.42, ch_wet
    assert abs(ch_wet[0]['soundEnd'] - 1.2) < 1e-6 and abs(ch_wet[1]['soundEnd'] - 1.2) < 1e-6

    three = [
        dict(pitch=67, start=0.0, end=2.0, soundStart=0.0, soundEnd=2.0, velocity=80, lockedHand='R'),
        dict(pitch=64, start=0.5, end=0.8, soundStart=0.5, soundEnd=0.8, velocity=80, lockedHand='R'),
        dict(pitch=60, start=1.0, end=1.3, soundStart=1.0, soundEnd=1.3, velocity=80, lockedHand='R'),
    ]
    pl3_baked, _, _ = og.finger_notes([dict(n) for n in three], baked_sustain=True)
    assert pl3_baked[0]['release'] < 0.5 and abs(pl3_baked[0]['soundEnd'] - 2.0) < 1e-6, pl3_baked[0]

    assert not og.detect_baked_sustain(three, [])
    baked_syn = [dict(pitch=48 + i, start=i * 0.05, end=4.0) for i in range(24)]
    assert og.detect_baked_sustain(baked_syn, [])
    assert not og.detect_baked_sustain(baked_syn, [[0.0, 64, 127, 0]])

    root = Path(__file__).resolve().parents[2]
    for rel, expect in (
        ('external/runs/studio-edits/_src/fujii.mid', True),
        ('external/corpus/dev/dev02_bach_fugue846_score.mid', False),
        ('external/corpus/dev/dev01_chopin_ballade1_perf.mid', False),
    ):
        mid = root / rel
        if mid.exists():
            raw, ps, _ = midi_io.read_midi(str(mid))
            assert og.detect_baked_sustain(raw, ps) is expect, (rel, expect)


def test_v2_rest_weights_default_continuous():
    assert rp.REST_V2
    for a, b in ((1.49, 1.50), (3.99, 4.00)):
        vals = []
        for g in (a, b):
            gt = np.array([0.0, 1.0 + g / 2.0, 2.0 + g])
            ww, _, ps = rp.rest_weights(gt, [[0.0, 1.0], [1.0 + g, 2.0 + g]])
            vals.append(float(ww[1] * ps[1] * rp.BACK_M * 1000.0))
        assert abs(vals[1] - vals[0]) < 0.05, (a, b, vals)


if __name__ == '__main__':
    test_v2_flags_and_default_engine()
    test_v2_octave_fingering_avoids_impossible_pair()
    test_v2_pedalled_early_release_and_baked_sustain()
    test_v2_rest_weights_default_continuous()
    print('engine v2 ok')
