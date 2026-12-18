"""Verify repeat-run determinism and rollback-flag parity (v4+noplayv4 vs v3, v4.1+all_no vs v4)."""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
PY = str(ROOT / '.venv-gpu/Scripts/python.exe')
OUT_PATH = ROOT / 'external/runs/v4.1-review/round3_determinism_and_parity.json'
CONAN_MIDI = r'C:\Users\satay\Downloads\Detective Conan - Detective Conan.mid'

WORKER = r"""
import json, os, runpy, sys
from pathlib import Path
import numpy as np

root = Path(sys.argv[1])
src, start_s, end_s, out_npz = sys.argv[2:6]
sys.path.insert(0, str(root / 'handoff-bundle/hand-solver'))
os.environ['OWN_EVAL'] = '0'

import own_gen, rest_pose, forearm_pass, hand_expression, motion_audit
from travel_shape import shape_travel, guard_collisions

T = runpy.run_path(str(root / 'tasks/trial-finger-anatomy.py'))
TW = runpy.run_path(str(root / 'tasks/travel-weight.py'))
RNC = runpy.run_path(str(root / 'tasks/refine-natural-contacts.py'))

rt = motion_audit.capture_runtime_profile()
m, _, _ = own_gen.generate(
    src, '_det_chk', start=float(start_s), end=float(end_s),
    anatomical=True, hold_lock=True, calm_arm=True, natural_hand=True,
    rig='v8', articulate=True, write_output=False,
)
kb = T['Keyboard'](); hands = T['load_hands'](kb.layout, 'v8')[0]; ov = T['load_overlay'](hands)
sch = T['BakedSchedule'](m); hs = {s: T['HandSolver'](h, kb, sch, ov) for s, h in hands.items()}
poses = {s: np.asarray(h['dofs'], float).copy() for s, h in m['hands'].items()}
before = {s: p.copy() for s, p in poses.items()}
shape_travel(m, poses, hs, sch, kb); sch = hs['L'].s
guard_collisions(m, before, poses, hs, sch, kb)
base = TW['_light_audit'](m, poses, hs, sch, kb)
RNC['repair_large'](m, poses, hs, sch, kb, base)
RNC['press_depth'](m, poses, hs, sch, kb)
RNC['damp_held_sway'](m, poses, hs, sch, kb)
if rest_pose.RESTPOSE:
    rest_pose.apply_rest_pose(m, poses, hs)
if forearm_pass.ARMANGLE:
    forearm_pass.apply_forearm(m, poses, hs)
hand_expression.apply_expression(m, poses, hs, sch, kb, None)
np.savez(out_npz, L=poses['L'], R=poses['R'])
print('DET_META:' + json.dumps({'engine': rt['profile']['ENGINE'], 'style': rt['profile']['PERFORMANCE_STYLE'], 'play_v4': rt['profile']['PLAY_V4'], 'play_v41': rt['profile']['PLAY_V41']}))
"""


def run_bake(engine: str, style: str, exp: str, start: float, end: float, out_npz: Path) -> dict:
    env = os.environ.copy()
    env['KEYTYR_HAND_ENGINE'] = engine
    env['KEYTYR_STYLE'] = style
    if exp:
        env['KEYTYR_EXP'] = exp
    else:
        env.pop('KEYTYR_EXP', None)
    p = subprocess.run(
        [PY, '-c', WORKER, str(ROOT), CONAN_MIDI, str(start), str(end), str(out_npz)],
        cwd=str(ROOT), env=env, capture_output=True, text=True, check=True,
    )
    meta = {}
    for line in p.stdout.splitlines():
        if line.startswith('DET_META:'):
            meta = json.loads(line[len('DET_META:'):])
    return meta


def compare_poses(aL, aR, bL, bR) -> dict:
    w_diffs = []
    ang_diffs = []
    for a, b in ((aL, bL), (aR, bR)):
        w_diffs.append(np.linalg.norm((a[:, :3] - b[:, :3]) * 1000.0, axis=1))
        ang_diffs.append(np.rad2deg(np.abs(a[:, 3:] - b[:, 3:])))
    wd = np.concatenate(w_diffs)
    ad = np.concatenate(ang_diffs)
    return {
        'wristMaxMm': round(float(wd.max()), 4),
        'wristP95Mm': round(float(np.percentile(wd, 95)), 4),
        'wristMedMm': round(float(np.median(wd)), 4),
        'dofAngleMaxDeg': round(float(ad.max()), 4),
        'dofAngleP95Deg': round(float(np.percentile(ad, 95)), 4),
    }


def load_lr(npz_path: Path):
    with np.load(npz_path) as data:
        return data['L'].copy(), data['R'].copy()


def main():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        tdp = Path(td)
        # 1. Repeat-run determinism check on full padded Conan (39..49s, compare core 40..48s vs saved v4.1-classical).
        saved = json.loads((ROOT / 'external/runs/v4.1-review/conan-v4.1-classical.motion.json').read_text(encoding='utf-8'))
        rep_npz = tdp / 'conan_rep.npz'
        rep_meta = run_bake('v4.1', 'classical', '', 39.0, 49.0, rep_npz)
        repL, repR = load_lr(rep_npz)
        times = saved['t0'] + np.arange(saved['frameCount']) * saved['step']
        cm = (times >= 40.0 - 1e-6) & (times <= 48.0 + 1e-6)
        sL = np.asarray(saved['hands']['L']['dofs'], float)[cm]
        sR = np.asarray(saved['hands']['R']['dofs'], float)[cm]
        repeat_diff = compare_poses(sL, sR, repL[cm], repR[cm])

        # 2. v4 + noplayv4 vs v3 exact parity on Conan 40.0..42.5s.
        v3_npz, v4no_npz = tdp / 'v3.npz', tdp / 'v4no.npz'
        m_v3 = run_bake('v3', 'classical', '', 40.0, 42.5, v3_npz)
        m_v4no = run_bake('v4', 'classical', 'noplayv4', 40.0, 42.5, v4no_npz)
        aL, aR = load_lr(v3_npz)
        bL, bR = load_lr(v4no_npz)
        noplayv4_parity = compare_poses(aL, aR, bL, bR)

        # 3. v4.1 + all 4 rollback flags vs v4 exact parity on Conan 40.0..42.5s.
        v4_npz, v41no_npz = tdp / 'v4.npz', tdp / 'v41no.npz'
        m_v4 = run_bake('v4', 'classical', '', 40.0, 42.5, v4_npz)
        m_v41no = run_bake(
            'v4.1', 'classical',
            'nospansafev41,nosinglepeakv41,nocontactsafeprepv41,nounifiedarticv41',
            40.0, 42.5, v41no_npz,
        )
        cL, cR = load_lr(v4_npz)
        dL, dR = load_lr(v41no_npz)
        v41_rollback_parity = compare_poses(cL, cR, dL, dR)

    res = {
        'repeatRunConanV41Classical': {'meta': rep_meta, 'diffVsSavedCore': repeat_diff},
        'v4NoPlayV4VsV3Parity': {'v3Meta': m_v3, 'v4NoPlayMeta': m_v4no, 'diff': noplayv4_parity},
        'v41AllRollbackFlagsVsV4Parity': {'v4Meta': m_v4, 'v41NoAllMeta': m_v41no, 'diff': v41_rollback_parity},
    }
    OUT_PATH.write_text(json.dumps(res, indent=2), encoding='utf-8')
    print(json.dumps(res, indent=2))


if __name__ == '__main__':
    main()
