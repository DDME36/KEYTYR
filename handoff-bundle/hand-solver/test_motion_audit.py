"""Unit tests for motion_audit.py, engine/style propagation, noplayv4 equivalence, and ulnar metrics."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
import numpy as np

SOLVER_DIR = Path(__file__).resolve().parent
ROOT = SOLVER_DIR.parents[1]
sys.path.insert(0, str(SOLVER_DIR))

import motion_audit
import motion_profile


def test_ulnar_metrics_sign_excess_and_missing_fields():
    dof_names = ['wrist_x', 'wrist_y', 'wrist_z', 'arm_yaw', 'arm_pitch', 'arm_roll', 'wrist_flex', 'wrist_dev']
    # L ulnar is negative wrist_dev (-17.88 deg), R ulnar is positive wrist_dev (+19.50 deg -> excess 0.50 over 19.0 cap).
    dL = np.zeros((4, 8))
    dL[:, 7] = np.deg2rad([2.0, -10.0, -17.88, -5.0])
    dR = np.zeros((4, 8))
    dR[:, 7] = np.deg2rad([-8.0, 12.0, 19.50, 4.0])
    m = {
        't0': 40.0, 'step': 1.0 / 60.0,
        'metadata': {'dofNames': dof_names, 'handEngine': 'v4'},
        'hands': {'L': {'dofs': dL.tolist()}, 'R': {'dofs': dR.tolist()}},
    }
    res = motion_audit.extract_ulnar_metrics(m)
    assert res['status'] == 'ok', res
    assert abs(res['sides']['L']['ulnarMaxDeg'] - 17.88) < 1e-2, res
    assert abs(res['sides']['L']['ulnarExcessDeg'] - 0.0) < 1e-3, res
    assert abs(res['sides']['R']['ulnarMaxDeg'] - 19.50) < 1e-2, res
    assert abs(res['sides']['R']['ulnarExcessDeg'] - 0.50) < 1e-2, res
    assert res['sides']['R']['framesOverCap'] == 1, res
    assert abs(res['ulnarMaxDeg'] - 19.50) < 1e-2

    # Missing dofNames or missing dofs MUST report missing, NEVER silent 0.0!
    m_no_names = {'metadata': {'handEngine': 'v4'}, 'hands': {'L': {'dofs': dL.tolist()}, 'R': {'dofs': dR.tolist()}}}
    r_miss = motion_audit.extract_ulnar_metrics(m_no_names)
    assert r_miss['status'] == 'missing' and 'ulnarMaxDeg' not in r_miss, r_miss

    m_wrong_key = {'metadata': {'dofNames': ['wrist_x', 'wrist_y']}, 'hands': {'L': {'dofs': [[0, 0]]}}}
    r_miss2 = motion_audit.extract_ulnar_metrics(m_wrong_key)
    assert r_miss2['status'] == 'missing' and 'ulnarMaxDeg' not in r_miss2, r_miss2


def test_runtime_profile_mismatch_fails_loudly():
    # Subprocess explicitly requesting v4 must load ENGINE=v4, PLAY_V4=True; asserting wrong expected engine must raise.
    code = r"""
import sys
sys.path.insert(0, sys.argv[1])
import motion_audit, motion_profile
snap = motion_audit.capture_runtime_profile(expected_engine='v4', expected_style='bold')
assert snap['engine'] == 'v4' and snap['playV4'] is True and snap['style'] == 'bold'
try:
    motion_audit.capture_runtime_profile(expected_engine='v3')
    raise SystemExit(2)
except AssertionError:
    pass
print('OK_PROP')
"""
    env = {k: v for k, v in os.environ.items() if k not in ('KEYTYR_HAND_ENGINE', 'KEYTYR_STYLE', 'KEYTYR_EXP')}
    env['KEYTYR_HAND_ENGINE'] = 'v4'
    env['KEYTYR_STYLE'] = 'bold'
    r = subprocess.run([sys.executable, '-c', code, str(SOLVER_DIR)], env=env, capture_output=True, text=True)
    assert r.returncode == 0 and 'OK_PROP' in r.stdout, (r.stdout, r.stderr)

    # Requesting v3 while asserting v4 MUST fail loudly.
    env_v3 = dict(env, KEYTYR_HAND_ENGINE='v3')
    r_bad = subprocess.run([sys.executable, '-c', code, str(SOLVER_DIR)], env=env_v3, capture_output=True, text=True)
    assert r_bad.returncode != 0, 'Expected failure when v3 loaded but v4 requested'


def test_noplayv4_matches_v3_profile_flags():
    p_v3 = motion_profile.load_profile({'KEYTYR_HAND_ENGINE': 'v3'})
    p_np4 = motion_profile.load_profile({'KEYTYR_HAND_ENGINE': 'v4', 'KEYTYR_EXP': 'noplayv4'})
    for k in p_v3:
        if k in ('ENGINE', 'IS_V4', 'EXP_TOKENS'):
            continue
        assert p_v3[k] == p_np4[k], f'Flag mismatch between v3 and v4+noplayv4 on {k}: {p_v3[k]} vs {p_np4[k]}'


def test_invariance_checker_catches_note_or_finger_changes():
    base = {
        'notes': [{'id': 'h0', 'pitch': 60, 'on': 0.5, 'off': 0.8, 'velocity': 0.7}],
        'soundEnd': {'h0': 0.8},
        'assignments': {'h0': {'hand': 'R', 'finger': 1}},
        'pedals': [{'t': 0.4, 'controller': 64, 'value': 127}],
    }
    assert motion_audit.check_note_and_assignment_invariance(base, base)['ok']
    mut = json.loads(json.dumps(base))
    mut['assignments']['h0']['finger'] = 2
    assert not motion_audit.check_note_and_assignment_invariance(base, mut)['ok']
    mut2 = json.loads(json.dumps(base))
    mut2['notes'][0]['on'] = 0.52
    assert not motion_audit.check_note_and_assignment_invariance(base, mut2)['ok']


if __name__ == '__main__':
    for name, fn in sorted(globals().items()):
        if name.startswith('test_') and callable(fn):
            fn()
            print(f'ok {name}')
    print('All motion_audit tests passed.')
