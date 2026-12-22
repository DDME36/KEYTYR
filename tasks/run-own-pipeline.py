"""Single-process 3-stage fused 'own' hand generation pipeline (no intermediate 35 MB JSON disk I/O).

Stages in one memory-resident Python process:
  1. own_gen.generate(..., write_output=False)
  2. travel_shape (shape_travel + GPU guard_collisions + fast Stage-2 light audit)
  3. refine-natural-contacts (repair_large + press_depth + damp_held_sway) -> single vectorized quaternion bake -> single GPU audit -> single JSON write
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import runpy
import sys
import time

# Honor optional --engine / --style CLI flags BEFORE importing solver modules (motion_profile loads on import).
for _i, _tok in enumerate(sys.argv[1:], start=1):
    if _tok == '--engine' and _i + 1 < len(sys.argv):
        os.environ['KEYTYR_HAND_ENGINE'] = sys.argv[_i + 1]
    elif _tok.startswith('--engine='):
        os.environ['KEYTYR_HAND_ENGINE'] = _tok.split('=', 1)[1]
    elif _tok == '--style' and _i + 1 < len(sys.argv):
        os.environ['KEYTYR_STYLE'] = sys.argv[_i + 1]
    elif _tok.startswith('--style='):
        os.environ['KEYTYR_STYLE'] = _tok.split('=', 1)[1]

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SOLVER_DIR = ROOT / 'handoff-bundle/hand-solver'
OUT_DIR = SOLVER_DIR / 'runs-generator/out-hthesia'
sys.path.insert(0, str(SOLVER_DIR))

os.environ.setdefault('OWN_EVAL', '0')

import own_gen  # noqa: E402
from motion import bake_changed_frames  # noqa: E402
from travel_shape import guard_collisions, measure_penetration, shape_travel  # noqa: E402
from hold_calm import calm_holds  # noqa: E402
import rest_pose  # noqa: E402
import forearm_pass  # noqa: E402
import hand_expression  # noqa: E402
import motion_profile  # noqa: E402
import motion_audit  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('source')
    ap.add_argument('name')
    ap.add_argument('--start', type=float, default=0.0)
    ap.add_argument('--end', type=float, default=None)
    ap.add_argument('--rig', default='v8', choices=('v7', 'v8'))
    ap.add_argument('--iters', type=int, default=None)
    ap.add_argument('--no-release', action='store_true', default=True)
    ap.add_argument('--allow-release', action='store_false', dest='no_release')
    ap.add_argument('--hold-calm', action='store_true')
    ap.add_argument('--touch', choices=[*hand_expression.TOUCH, 'off'],
                    help='Finger phrasing preset (default off in classic/v2/v3/v4, natural in lookahead, or KEYTYR_TOUCH)')
    ap.add_argument('--engine', choices=motion_profile.VALID_ENGINES, default=None,
                    help='Optional hand engine override (sets KEYTYR_HAND_ENGINE before import)')
    ap.add_argument('--style', choices=motion_profile.VALID_STYLES, default=None,
                    help='Optional V4 performance style override (sets KEYTYR_STYLE before import)')
    args = ap.parse_args()
    if args.engine is not None and motion_profile.ENGINE != args.engine:
        raise RuntimeError(f'Engine propagation mismatch: requested {args.engine!r}, loaded {motion_profile.ENGINE!r}')
    if args.style is not None and motion_profile.PERFORMANCE_STYLE != args.style:
        raise RuntimeError(f'Style propagation mismatch: requested {args.style!r}, loaded {motion_profile.PERFORMANCE_STYLE!r}')
    if motion_profile.IS_V6:
        bad_exp = motion_profile.parse_tokens(os.environ.get('KEYTYR_EXP', '')) - motion_profile.V6_ALLOWED_TOKENS
        if bad_exp:
            raise ValueError(f"Engine 'v6' rejects unsupported KEYTYR_EXP token(s): {sorted(bad_exp)}")
        if args.touch not in (None, 'off'):
            raise ValueError(f"Engine 'v6' does not support legacy --touch {args.touch!r}; omit --touch or pass --touch off")
        if args.style is not None and args.style != motion_profile.DEFAULT_STYLE:
            raise ValueError(f"Engine 'v6' does not support --style {args.style!r}; omit --style or pass --style {motion_profile.DEFAULT_STYLE}")

    if not args.name or Path(args.name).name != args.name:
        raise ValueError(f'Invalid output fixture name: {args.name}')

    t0 = time.perf_counter()
    print('[PIPELINE_STAGE 1] own_gen', flush=True)
    m, _, _ = own_gen.generate(
        args.source, args.name, start=args.start, end=args.end,
        anatomical=True, hold_lock=True, calm_arm=True, natural_hand=True,
        rig=args.rig, articulate=True, iters=args.iters, write_output=False,
    )

    T = runpy.run_path(str(ROOT / 'tasks/trial-finger-anatomy.py'))
    TW = runpy.run_path(str(ROOT / 'tasks/travel-weight.py'))
    RNC = runpy.run_path(str(ROOT / 'tasks/refine-natural-contacts.py'))

    strict_v6 = bool(motion_profile.STRICT_STAGE3_V6)
    kb = T['Keyboard']()
    hands = T['load_hands'](kb.layout, m['metadata']['rigRevision'].rsplit('-', 1)[1])[0]
    overlay = T['load_overlay'](hands)
    sch = T['BakedSchedule'](m)
    hs = {s: T['HandSolver'](h, kb, sch, overlay) for s, h in hands.items()}
    poses = {s: np.asarray(h['dofs'], dtype=float).copy() for s, h in m['hands'].items()}
    before = {s: p.copy() for s, p in poses.items()}
    stage_pen = {'after_own_gen': measure_penetration(m, poses, hs, sch, kb, tight_mine=True)}
    v6_stage_audit = {}
    pw_prev = None
    if strict_v6:
        import v6_audit
        pw_gpu = v6_audit.pairwise_penetration_events(m, poses, hs, sch, kb, threshold_mm=2.0)
        pw_prev = pw_gpu
        v6_stage_audit['after_gpu'] = pw_gpu['summary']
        print('[PIPELINE_STAGE 2] travel_shape (skipped for v6)', flush=True)
        m['metadata']['travelShape'] = dict(source=args.name + '-own', skippedForV6=True, reason='unified_in_stage1_and_stage2')
        baseline = TW['_light_audit'](m, poses, hs, sch, kb)
    else:
        print('[PIPELINE_STAGE 2] travel_shape', flush=True)
        c2 = time.perf_counter()
        report_t = shape_travel(m, poses, hs, sch, kb, schedule=None if args.no_release else T['BakedSchedule'])
        sch = hs['L'].s
        if args.hold_calm:
            report_t['calmHolds'] = calm_holds(m, poses, hs, sch)
        stage_pen['after_shape_travel'] = measure_penetration(m, poses, hs, sch, kb, tight_mine=True)
        guard_details = {}
        report_t['collisionGuardFrames'] = guard_collisions(m, before, poses, hs, sch, kb, details=guard_details)
        report_t['collisionGuard'] = guard_details
        stage_pen['after_guard_collisions'] = measure_penetration(m, poses, hs, sch, kb, tight_mine=True)
        for s in poses:
            assert np.isfinite(poses[s]).all()
        m['metadata']['travelShape'] = dict(source=args.name + '-own', **report_t)
        baseline = TW['_light_audit'](m, poses, hs, sch, kb)
        print('travel:', json.dumps(report_t), f'{time.perf_counter() - c2:.0f} s', flush=True)

    print('[PIPELINE_STAGE 3] contact_polish', flush=True)
    c3 = time.perf_counter()

    def _v6_diff_changed(step_name: str, prev_p: dict[str, np.ndarray]) -> None:
        if not strict_v6:
            return
        chg_mask = np.zeros(len(sch.times), dtype=bool)
        for s_k in poses:
            if s_k in prev_p:
                chg_mask |= np.any(np.abs(poses[s_k] - prev_p[s_k]) > 1e-6, axis=1)
        chg_idx = np.flatnonzero(chg_mask)
        if len(chg_idx) == 0:
            v6_stage_audit[step_name] = {'changedFrames': 0, 'bornCount': 0, 'resolvedCount': 0, 'netEventDelta': 0}
            return
        pw_b = v6_audit.pairwise_penetration_events(m, prev_p, hs, sch, kb, frame_indices=chg_idx, threshold_mm=2.0)
        pw_a = v6_audit.pairwise_penetration_events(m, poses, hs, sch, kb, frame_indices=chg_idx, threshold_mm=2.0)
        diff_s = v6_audit.diff_penetration_events(pw_b, pw_a)
        diff_s['changedFrames'] = int(len(chg_idx))
        v6_stage_audit[step_name] = diff_s

    prev_snap = {s_k: p_k.copy() for s_k, p_k in poses.items()} if strict_v6 else {}
    groups = RNC['repair_large'](m, poses, hs, sch, kb, baseline)
    _v6_diff_changed('after_repair_large', prev_snap)

    prev_snap = {s_k: p_k.copy() for s_k, p_k in poses.items()} if strict_v6 else {}
    nudges = RNC['press_depth'](m, poses, hs, sch, kb, strict_collision=strict_v6, ref_poses=before if strict_v6 else None)
    _v6_diff_changed('after_press_depth', prev_snap)
    m['metadata']['contactPolish'] = dict(source=args.name + '-own-calm', arrivals=groups, pressDepthNotes=nudges)
    print('Presses corrected:', len(nudges), flush=True)

    prev_snap = {s_k: p_k.copy() for s_k, p_k in poses.items()} if strict_v6 else {}
    grips = RNC['damp_held_sway'](m, poses, hs, sch, kb)
    _v6_diff_changed('after_damp_held_sway', prev_snap)
    m['metadata']['heldSway'] = dict(source=args.name + '-own-calm', grips=grips)
    print('Quiet grips adjusted:', len(grips), flush=True)
    stage_pen['after_contact_polish'] = measure_penetration(m, poses, hs, sch, kb, tight_mine=True)
    if rest_pose.RESTPOSE:                 # last: it only touches frames away from each hand's notes
        prev_snap = {s_k: p_k.copy() for s_k, p_k in poses.items()} if strict_v6 else {}
        m['metadata']['restPose'] = rest_pose.apply_rest_pose(m, poses, hs)
        print('Rest pose frames:', m['metadata']['restPose'], flush=True)
        _v6_diff_changed('after_rest', prev_snap)
    if forearm_pass.ARMANGLE:              # after the rest pose: it turns forearms only, every hand frame kept
        prev_snap = {s_k: p_k.copy() for s_k, p_k in poses.items()} if strict_v6 else {}
        m['metadata']['armAngle'] = forearm_pass.apply_forearm(m, poses, hs)
        print('Arm angle:', json.dumps(m['metadata']['armAngle']), flush=True)
        _v6_diff_changed('after_forearm', prev_snap)
    stage_pen['after_rest_and_arm'] = measure_penetration(m, poses, hs, sch, kb, tight_mine=True)

    m['metadata']['handEngine'] = motion_profile.ENGINE
    m['metadata']['performanceStyle'] = motion_profile.PERFORMANCE_STYLE
    m['metadata']['handProfile'] = motion_profile.as_dict()
    m['metadata']['gitCommit'] = motion_audit.git_head_info().get('commit')
    m['metadata']['expression'] = hand_expression.apply_expression(m, poses, hs, sch, kb, args.touch)
    print('Finger phrasing:', m['metadata']['expression'], flush=True)
    stage_pen['after_expression'] = measure_penetration(m, poses, hs, sch, kb, tight_mine=True)
    m['metadata']['stagePenetration'] = stage_pen
    if (motion_profile.PLAN_SLOT_N7 or motion_profile.SLOT_POLISH_V5 or strict_v6) and args.rig == 'v8':
        from slot_plan import plan_slots
        if strict_v6:
            prev_snap = {s_k: p_k.copy() for s_k, p_k in poses.items()}
            changed = plan_slots(poses, hs, sch, kb, min_pen_mm=0.80, max_delta_deg=2.0, check_whip=True)
            _v6_diff_changed('after_slot_plan', prev_snap)
            pw_final = v6_audit.pairwise_penetration_events(m, poses, hs, sch, kb, threshold_mm=2.0)
            v6_stage_audit['totalVsGpu'] = v6_audit.diff_penetration_events(pw_gpu, pw_final)
        else:
            changed = plan_slots(poses, hs, sch, kb)
        m['metadata']['slotPlan'] = changed
        stage_pen['after_slot_plan'] = measure_penetration(m, poses, hs, sch, kb, tight_mine=True)
        print(f'Natural 7 slot routes: {len(changed)}', flush=True)
    if strict_v6:
        m['metadata']['v6StageAudit'] = v6_stage_audit
    bake_changed_frames(m, poses, hands)
    m['metadata']['ulnarMetrics'] = motion_audit.extract_ulnar_metrics(m)
    audit = T['audit'](m, poses, hs, sch, kb, run_mesh=False)
    T['run'].OUT = OUT_DIR
    T['run'].write(args.name, dict(preview=True, previewLabel='Natural · ปรับน้ำหนักมือและระยะกด', anatomy=audit), m)
    print(f'fused pipeline complete: {time.perf_counter() - t0:.1f} s (contacts+bake+audit {time.perf_counter() - c3:.1f} s)', flush=True)


if __name__ == '__main__':
    main()
