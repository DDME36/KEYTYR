"""Stage-by-stage GPU diagnostics (init_fit -> gpu_refine -> travel_shape -> contact_polish) on padded dev slices."""
from __future__ import annotations

import copy
import importlib.util
import json
import os
from pathlib import Path
import runpy
import sys
import tempfile

import numpy as np
import torch

ROOT = Path(__file__).resolve().parents[1]
SOLVER_DIR = ROOT / 'handoff-bundle/hand-solver'
sys.path.insert(0, str(SOLVER_DIR))

import gpu_refine as g  # noqa: E402
import own_gen  # noqa: E402
from hold_calm import calm_holds  # noqa: E402
from travel_shape import guard_collisions, shape_travel  # noqa: E402

_STE_SPEC = importlib.util.spec_from_file_location('stress_test_engine', ROOT / 'tasks/stress-test-engine.py')
_STE = importlib.util.module_from_spec(_STE_SPEC)
assert _STE_SPEC and _STE_SPEC.loader
_STE_SPEC.loader.exec_module(_STE)

T = runpy.run_path(str(ROOT / 'tasks/trial-finger-anatomy.py'))
TW = runpy.run_path(str(ROOT / 'tasks/travel-weight.py'))
RNC = runpy.run_path(str(ROOT / 'tasks/refine-natural-contacts.py'))

CASES = [
    {
        'tag': 'dev02_bach_padded',
        'midi': ROOT / 'external/corpus/dev/dev02_bach_fugue846_score.mid',
        'winStart': 23.0,
        'winEnd': 42.0,
        'target': {'hand': 'L', 'finger': 5, 'pitch': 40, 'origTime': 39.000},
    },
    {
        'tag': 'dev04_schubert_padded',
        'midi': ROOT / 'external/corpus/dev/dev04_schubert_impromptu90_3_perf.mid',
        'winStart': 150.5,
        'winEnd': 169.5,
        'target': {'hand': 'L', 'finger': 5, 'pitch': 33, 'origTime': 166.7852},
    },
    {
        'tag': 'dev03_debussy_padded',
        'midi': ROOT / 'external/corpus/dev/dev03_debussy_reflets_perf.mid',
        'winStart': 123.0,
        'winEnd': 142.0,
        'target': {'hand': 'L', 'finger': 5, 'pitch': 35, 'origTime': 127.0508},
    },
]


def _worst_ff_detail(poses: dict[str, np.ndarray], hs: dict, sch, win_start: float) -> dict:
    dev = torch.device('cuda' if torch.cuda.is_available() else 'cpu')
    best = {'mm': 0.0, 'hand': None, 'fingers': None, 'sliceT': None, 'origT': None}
    shift = 0.50 - win_start
    for side, solver_s in hs.items():
        th = g.TorchHand(solver_s, dev)
        x_t = torch.as_tensor(poses[side], dtype=torch.float32, device=dev)
        with torch.no_grad():
            sph, _, _ = th.geometry(x_t, need_tips=False, need_tip_c=False)
            for (fa, fb), (a_idx, b_idx) in zip(solver_s.ff_pairs, solver_s.ff_idx):
                a_t = torch.as_tensor(a_idx, dtype=torch.long, device=dev)
                b_t = torch.as_tensor(b_idx, dtype=torch.long, device=dev)
                gap = (sph[:, a_t, None] - sph[:, None, b_t]).norm(dim=-1) - th.r[a_t][None, :, None] - th.r[b_t][None, None, :]
                pen_per_f = (-gap.amin(dim=(1, 2))) * 1000.0
                fi = int(pen_per_f.argmax().item())
                val = float(pen_per_f[fi].item())
                if val > best['mm']:
                    st = float(sch.times[fi])
                    best = {
                        'mm': round(val, 2),
                        'hand': side,
                        'fingers': [int(fa) + 1, int(fb) + 1],
                        'sliceT': round(st, 4),
                        'origT': round(st - shift, 4),
                    }
    return best


def _find_target_contact(m: dict, target: dict, win_start: float) -> dict | None:
    shift = 0.50 - win_start
    target_slice_t = target['origTime'] + shift
    note_by_id = {n['id']: n for n in m.get('notes', ())}
    cands = [
        c for c in m['contacts']
        if c['hand'] == target['hand']
        and int(c['finger']) == target['finger']
        and int(c['keyId'][3:]) == target['pitch']
        and abs(float(note_by_id.get(c['noteId'], {}).get('on', c['phases']['hold'][0])) - target_slice_t) <= 0.12
    ]
    if not cands:
        return None
    return min(cands, key=lambda c: abs(float(c['phases']['hold'][0]) - target_slice_t))


def _target_slip_peak_time(pose_s: np.ndarray, solver_s, sch, kb, contact: dict, anchor_entry: list) -> float | None:
    v = int(anchor_entry[0])
    first = np.asarray(anchor_entry[1], dtype=float)
    f_idx = int(contact['finger']) - 1
    ki = int(contact['keyId'][3:]) - 21
    begin = sch.times.searchsorted(contact['phases']['hold'][0])
    end = sch.times.searchsorted(contact['phases']['hold'][1], side='right')
    best_t, best_mm = None, -1.0
    for i in range(begin, end):
        t = float(sch.times[i])
        r, o = kb.frame(ki, sch.key_angle(ki, t))
        fk = solver_s.h.fk(pose_s[i])
        cloud = (fk['p'][f_idx, 2] + solver_s.tips[f_idx] @ fk['R'][f_idx, 2].T - o) @ r
        mm = float(1000.0 * np.linalg.norm((cloud[v] - first)[[0, 2]]))
        if mm > best_mm:
            best_mm = mm
            best_t = t
    return round(best_t, 4) if best_t is not None else None


def _snapshot_stage(stage_name: str, m_live: dict, poses_live: dict, hs: dict, sch, kb, target_spec: dict, win_start: float) -> dict:
    m_snap = copy.deepcopy(m_live)
    poses_snap = {s: p.copy() for s, p in poses_live.items()}
    audit = T['audit'](m_snap, poses_snap, hs, sch, kb, run_mesh=False)
    shift = 0.50 - win_start

    gaps = list(audit['strikeGapByNoteMm'].values())
    within15 = sum(v <= 1.5 for v in gaps)
    ff = _worst_ff_detail(poses_snap, hs, sch, win_start)
    wh = audit.get('worstHold') or {}
    c_by_id = {c['noteId']: c for c in m_snap['contacts']}
    wg_id = max(audit['strikeGapByNoteMm'], key=audit['strikeGapByNoteMm'].get) if audit['strikeGapByNoteMm'] else None
    wg_c = c_by_id.get(wg_id, {})

    tc = _find_target_contact(m_snap, target_spec, win_start)
    target_info = None
    if tc is not None:
        nid = tc['noteId']
        t_on, t_off = tc['phases']['hold']
        anc = m_snap['hands'][tc['hand']]['solveInfo']['anchors'].get(nid)
        slip_t = _target_slip_peak_time(poses_snap[tc['hand']], hs[tc['hand']], sch, kb, tc, anc) if anc else None
        target_info = {
            'noteId': nid,
            'pitch': int(tc['keyId'][3:]),
            'sliceHold': [round(t_on, 4), round(t_off, 4)],
            'origHold': [round(t_on - shift, 4), round(t_off - shift, 4)],
            'pressDurMs': round((t_off - t_on) * 1000.0, 1),
            'strikeGapMm': round(float(audit['strikeGapByNoteMm'].get(nid, 0.0)), 2),
            'holdSlipMm': round(float(audit['holdPeakByNoteMm'].get(nid, 0.0)), 2),
            'slipPeakSliceT': slip_t,
            'slipPeakOrigT': round(slip_t - shift, 4) if slip_t is not None else None,
        }

    snap = {
        'stage': stage_name,
        'notes': len(gaps),
        'within15': within15,
        'within1_5_pct': round(100.0 * within15 / max(1, len(gaps)), 1),
        'strikeGapMm': round(float(audit['strikeGapMm'] or 0.0), 2),
        'worstGap': {
            'note': wg_id,
            'hand': wg_c.get('hand'),
            'finger': wg_c.get('finger'),
            'sliceT': round(float(wg_c.get('phases', {}).get('hold', [0.0])[0]), 4) if wg_c else None,
            'origT': round(float(wg_c.get('phases', {}).get('hold', [0.0])[0]) - shift, 4) if wg_c else None,
        },
        'holdSlipMm': round(float(audit['holdSlipMm'] or 0.0), 2),
        'worstHold': {
            'note': wh.get('note'),
            'hand': wh.get('hand'),
            'finger': wh.get('finger'),
            'sliceT': round(float(wh['time']), 4) if wh.get('time') is not None else None,
            'origT': round(float(wh['time']) - shift, 4) if wh.get('time') is not None else None,
            'mm': round(float(wh.get('mm') or 0.0), 2),
        },
        'fingerOverlap': ff,
        'backHeldPct': round(float(audit['backwardHeldPercent'] or 0.0), 2),
        'targetNote': target_info,
    }
    tn = target_info or {}
    print(
        f"    {stage_name:19s} w1.5={within15}/{len(gaps)} ({snap['within1_5_pct']:5.1f}%) "
        f"gap={snap['strikeGapMm']:5.2f}mm({snap['worstGap']['hand']}{snap['worstGap']['finger']}@{snap['worstGap']['origT']}s) "
        f"slip={snap['holdSlipMm']:5.2f}mm({snap['worstHold']['hand']}{snap['worstHold']['finger']}@{snap['worstHold']['origT']}s) "
        f"ff={ff['mm']:4.2f}mm({ff['hand']}{ff['fingers']}@{ff['origT']}s) back={snap['backHeldPct']:4.2f}% | "
        f"target[gap={tn.get('strikeGapMm')}mm slip={tn.get('holdSlipMm')}mm dur={tn.get('pressDurMs')}ms]",
        flush=True,
    )
    return snap


def run_case(case: dict, tmp: Path) -> dict:
    tag = case['tag']
    w0, w1 = case['winStart'], case['winEnd']
    slice_mid = tmp / f'{tag}.mid'
    _STE._slice_midi(case['midi'], slice_mid, w0, w1)
    print(f'\n=== {tag} ([{w0}, {w1}] s, target {case["target"]}) ===', flush=True)

    os.environ['OWN_EVAL'] = '0'
    os.environ['SDL_VIDEODRIVER'] = 'dummy'
    os.environ['SDL_AUDIODRIVER'] = 'dummy'

    # Stage 0: init_fit (refine=False)
    m0, _, _ = own_gen.generate(
        str(slice_mid), f'diag-{tag}-s0',
        refine=False, anatomical=True, hold_lock=True, calm_arm=True, natural_hand=True,
        rig='v8', articulate=True, write_output=False,
    )
    kb = T['Keyboard']()
    hands = T['load_hands'](kb.layout, 'v8')[0]
    overlay = T['load_overlay'](hands)
    sch0 = T['BakedSchedule'](m0)
    hs0 = {s: T['HandSolver'](h, kb, sch0, overlay) for s, h in hands.items()}
    poses0 = {s: np.asarray(h['dofs'], dtype=float).copy() for s, h in m0['hands'].items()}
    s0 = _snapshot_stage('0_init_fit', m0, poses0, hs0, sch0, kb, case['target'], w0)

    # Stage 1: gpu_refine (refine=True)
    m1, _, _ = own_gen.generate(
        str(slice_mid), f'diag-{tag}-s1',
        refine=True, anatomical=True, hold_lock=True, calm_arm=True, natural_hand=True,
        rig='v8', articulate=True, write_output=False,
    )
    sch1 = T['BakedSchedule'](m1)
    hs1 = {s: T['HandSolver'](h, kb, sch1, overlay) for s, h in hands.items()}
    poses1 = {s: np.asarray(h['dofs'], dtype=float).copy() for s, h in m1['hands'].items()}
    s1 = _snapshot_stage('1_post_gpu_refine', m1, poses1, hs1, sch1, kb, case['target'], w0)

    # Stage 2: travel_shape (matches run-own-pipeline.py exact no_release=True defaults)
    m2 = copy.deepcopy(m1)
    sch2 = T['BakedSchedule'](m2)
    hs2 = {s: T['HandSolver'](h, kb, sch2, overlay) for s, h in hands.items()}
    poses2 = {s: np.asarray(h['dofs'], dtype=float).copy() for s, h in m2['hands'].items()}
    before2 = {s: p.copy() for s, p in poses2.items()}
    shape_travel(m2, poses2, hs2, sch2, kb, schedule=None)
    sch2 = hs2['L'].s
    guard_collisions(m2, before2, poses2, hs2, sch2, kb)
    s2 = _snapshot_stage('2_post_travel_shape', m2, poses2, hs2, sch2, kb, case['target'], w0)

    # Stage 3: contact_polish (matches run-own-pipeline.py exact flow)
    m3 = copy.deepcopy(m2)
    sch3 = T['BakedSchedule'](m3)
    hs3 = {s: T['HandSolver'](h, kb, sch3, overlay) for s, h in hands.items()}
    poses3 = {s: p.copy() for s, p in poses2.items()}
    baseline = TW['_light_audit'](m3, poses3, hs3, sch3, kb)
    RNC['repair_large'](m3, poses3, hs3, sch3, kb, baseline)
    RNC['press_depth'](m3, poses3, hs3, sch3, kb)
    RNC['damp_held_sway'](m3, poses3, hs3, sch3, kb)
    s3 = _snapshot_stage('3_post_polish', m3, poses3, hs3, sch3, kb, case['target'], w0)

    return {'tag': tag, 'winStart': w0, 'winEnd': w1, 'target': case['target'], 'stages': [s0, s1, s2, s3]}


def _json_default(obj):
    if isinstance(obj, np.integer):
        return int(obj)
    if isinstance(obj, np.floating):
        return float(obj)
    if isinstance(obj, np.ndarray):
        return obj.tolist()
    raise TypeError(f'Object of type {type(obj).__name__} is not JSON serializable')


def main() -> None:
    out_path = ROOT / 'external/corpus/dev-stage-diagnostics.json'
    results = []
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        for case in CASES:
            results.append(run_case(case, tmp))
    out_path.write_text(json.dumps(results, indent=2, default=_json_default), encoding='utf-8')
    print('\nwrote', out_path, flush=True)


if __name__ == '__main__':
    main()
