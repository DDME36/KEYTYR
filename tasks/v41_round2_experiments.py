r"""Round 2 controlled experiment runner for V4.1 mechanisms on the 3 dev clips ONLY (held-outs untouched!).

Usage:
  .\.venv-gpu\Scripts\python.exe tasks\v41_round2_experiments.py --tag <name> --engine <v4|v4.1> [--exp <tokens>] [--cases conan,liszt,schubert_bold,schubert_soft,schubert_cls]
Appends results to external/runs/v4.1-review/round2_experiments.json so both winning and failed trials are preserved.
"""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'external/runs/v4.1-review'
OUT.mkdir(parents=True, exist_ok=True)
LOG_PATH = OUT / 'round2_experiments.json'

CASES = {
    'conan': ('conan', r'C:\Users\satay\Downloads\Detective Conan - Detective Conan.mid', 'classical', 40.0, 48.0, False),
    'conan_bold': ('conan_bold', r'C:\Users\satay\Downloads\Detective Conan - Detective Conan.mid', 'bold', 40.0, 48.0, False),
    'liszt': ('liszt', str(ROOT / 'external/corpus/heldout/heldout03_liszt_la_campanella_perf.mid'), 'classical', 24.0, 30.0, False),
    'liszt_bold': ('liszt_bold', str(ROOT / 'external/corpus/heldout/heldout03_liszt_la_campanella_perf.mid'), 'bold', 24.0, 30.0, False),
    'schubert_cls': ('schubert_cls', str(ROOT / 'external/corpus/dev/dev04_schubert_impromptu90_3_perf.mid'), 'classical', 160.0, 166.0, False),
    'schubert_bold': ('schubert_bold', str(ROOT / 'external/corpus/dev/dev04_schubert_impromptu90_3_perf.mid'), 'bold', 160.0, 166.0, False),
    'schubert_soft': ('schubert_soft', str(ROOT / 'external/corpus/dev/dev04_schubert_impromptu90_3_perf.mid'), 'soft', 160.0, 166.0, True),
}

WORKER = r"""
import json, os, runpy, sys, time
from pathlib import Path
import numpy as np

root = Path(sys.argv[1])
src, label, tag, engine, style, t0_s, t1_s, run_mesh_s = sys.argv[2:10]
t0_w, t1_w = float(t0_s), float(t1_s)
run_mesh = run_mesh_s == '1'
sys.path.insert(0, str(root / 'handoff-bundle/hand-solver'))
os.environ['OWN_EVAL'] = '0'

import own_gen, rest_pose, forearm_pass, hand_expression, motion_profile, motion_audit
from travel_shape import shape_travel, guard_collisions, measure_penetration, _collisions_batch_gpu, _build_mine_by_frame
T = runpy.run_path(str(root / 'tasks/trial-finger-anatomy.py'))
TW = runpy.run_path(str(root / 'tasks/travel-weight.py'))
RNC = runpy.run_path(str(root / 'tasks/refine-natural-contacts.py'))

rt = motion_audit.capture_runtime_profile(expected_engine=engine, expected_style=style)
ts = time.perf_counter()
m, _, st = own_gen.generate(
    src, f'_exp_{label}_{tag}', start=t0_w, end=t1_w,
    anatomical=True, hold_lock=True, calm_arm=True, natural_hand=True,
    rig='v8', articulate=True, write_output=False,
)
kb = T['Keyboard'](); hands = T['load_hands'](kb.layout, 'v8')[0]; ov = T['load_overlay'](hands)
sch = T['BakedSchedule'](m); hs = {s: T['HandSolver'](h, kb, sch, ov) for s, h in hands.items()}
poses = {s: np.asarray(h['dofs'], float).copy() for s, h in m['hands'].items()}
before = {s: p.copy() for s, p in poses.items()}

L_wy_og = round(float(poses['L'][:, 1].max() * 1000.0), 1)
L_wz_og = round(float(poses['L'][:, 2].max() * 1000.0), 1)
rep_t = shape_travel(m, poses, hs, sch, kb); sch = hs['L'].s
L_wy_tr = round(float(poses['L'][:, 1].max() * 1000.0), 1)
L_wz_tr = round(float(poses['L'][:, 2].max() * 1000.0), 1)
gdet = {}; rev = guard_collisions(m, before, poses, hs, sch, kb, details=gdet)
base = TW['_light_audit'](m, poses, hs, sch, kb)
RNC['repair_large'](m, poses, hs, sch, kb, base)
RNC['press_depth'](m, poses, hs, sch, kb)
RNC['damp_held_sway'](m, poses, hs, sch, kb)
if rest_pose.RESTPOSE: rest_pose.apply_rest_pose(m, poses, hs)
if forearm_pass.ARMANGLE: forearm_pass.apply_forearm(m, poses, hs)
hand_expression.apply_expression(m, poses, hs, sch, kb, None)

aud = T['audit'](m, poses, hs, sch, kb, run_mesh=run_mesh)
pen = measure_penetration(m, poses, hs, sch, kb, tight_mine=True)['all']
n = m['frameCount']; times = m['t0'] + np.arange(n) * m['step']
c_by_s = {s: [c for c in m['contacts'] if c['hand'] == s] for s in ('L', 'R')}
mine = _build_mine_by_frame(c_by_s, ('L', 'R'), times, tight=True)
col = _collisions_batch_gpu(hs, kb, sch, poses, np.arange(n, dtype=int), mine)
over3_L = int((col['L'][:, :, 0].max(axis=1) * 1000.0 > 3.0).sum())
over3_R = int((col['R'][:, :, 0].max(axis=1) * 1000.0 > 3.0).sum())
uln = motion_audit.extract_ulnar_metrics({'metadata': m['metadata'], 'hands': {s: {'dofs': poses[s].tolist()} for s in ('L', 'R')}})

# Compare vs V3.2 reference from external/runs/v4-review/ for expressiveness retention check (dev clips only).
base_clip = label.split('_')[0]
ref_p = root / f'external/runs/v4-review/{base_clip}-v3.2.motion.json'
delta_v32 = {}
if ref_p.exists():
    mr = json.loads(ref_p.read_text(encoding='utf-8'))
    if mr['frameCount'] == n:
        wd, rd, fd = [], [], []
        for s in ('L', 'R'):
            a = np.asarray(mr['hands'][s]['dofs'], float)
            b = poses[s]
            wd.append(np.linalg.norm(b[:, :3] - a[:, :3], axis=1) * 1000.0)
            rd.append(np.abs(np.rad2deg(b[:, 5] - a[:, 5])))
            fd.append(np.max(np.abs(np.rad2deg(b[:, 8:] - a[:, 8:])), axis=1))
        delta_v32 = {
            'wristMedMm': round(float(np.median(np.concatenate(wd))), 2),
            'rollP90Deg': round(float(np.percentile(np.concatenate(rd), 90)), 2),
            'fingerP90Deg': round(float(np.percentile(np.concatenate(fd), 90)), 2),
        }

wy_span = round(float(np.mean([(np.percentile(poses[s][:, 1], 95) - np.percentile(poses[s][:, 1], 5)) * 1000.0 for s in ('L', 'R')])), 1)
rl_span = round(float(np.mean([np.rad2deg(np.percentile(poses[s][:, 5], 95) - np.percentile(poses[s][:, 5], 5)) for s in ('L', 'R')])), 1)

print('EXP_JSON ' + json.dumps({
    'tag': tag, 'label': label, 'engine': engine, 'style': style,
    'exp': sorted(motion_profile.EXP_TOKENS), 'gitCommit': rt['git']['commit'],
    'sec': round(time.perf_counter() - ts, 1),
    'slip': round(float(aud['holdSlipMm']), 3), 'gap': round(float(aud['strikeGapMm']), 3),
    'extKey': round(float(aud['externalKeyMm']), 3) if run_mesh else None,
    'caseMm': round(float(aud['caseMm']), 3) if run_mesh else None,
    'absMax': pen['maxMm'], 'over3': pen['framesOver3Mm'], 'over3LR': [over3_L, over3_R],
    'res': gdet['residualCollisionFrames'], 'ulnarMax': uln['ulnarMaxDeg'], 'ulnarExcess': uln['ulnarExcessDeg'],
    'L_wy': [L_wy_og, L_wy_tr], 'L_wz': [L_wz_og, L_wz_tr], 'moves': rep_t.get('moves', 0),
    'wySpan': wy_span, 'rollSpan': rl_span, 'vsV32': delta_v32,
}))
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--tag', required=True)
    ap.add_argument('--engine', default='v4.1')
    ap.add_argument('--exp', default='')
    ap.add_argument('--cases', default='conan,liszt,schubert_bold,schubert_soft')
    ap.add_argument('--note', default='')
    args = ap.parse_args()

    history = json.loads(LOG_PATH.read_text(encoding='utf-8')) if LOG_PATH.exists() else []
    run_rows = []
    print(f"\n=== EXPERIMENT {args.tag} (engine={args.engine} exp={args.exp!r}) ===", flush=True)
    for cname in [c.strip() for c in args.cases.split(',') if c.strip()]:
        label, src, style, t0_w, t1_w, do_mesh = CASES[cname]
        env = {k: v for k, v in os.environ.items() if k not in ('KEYTYR_HAND_ENGINE', 'KEYTYR_STYLE', 'KEYTYR_EXP', 'KEYTYR_TOUCH')}
        env['KEYTYR_HAND_ENGINE'] = args.engine
        env['KEYTYR_STYLE'] = style
        if args.exp:
            env['KEYTYR_EXP'] = args.exp
        r = subprocess.run(
            [sys.executable, '-c', WORKER, str(ROOT), src, label, args.tag, args.engine, style, str(t0_w), str(t1_w), '1' if do_mesh else '0'],
            env=env, capture_output=True, text=True,
        )
        if r.returncode != 0:
            raise RuntimeError(f"FAIL {args.tag} {cname}:\n{r.stdout[-800:]}\n{r.stderr[-1200:]}")
        for ln in r.stdout.splitlines():
            if ln.startswith('EXP_JSON '):
                row = json.loads(ln[9:])
                row['note'] = args.note
                run_rows.append(row)
                ms = f" ext={row['extKey']}" if row['extKey'] is not None else ''
                dv = row['vsV32']
                dvs = f" vsV32(w={dv.get('wristMedMm')}/r={dv.get('rollP90Deg')}/f={dv.get('fingerP90Deg')})" if dv else ''
                print(f"  {label:14s} | slip={row['slip']:5.3f} gap={row['gap']:5.3f}{ms} | "
                      f"abs={row['absMax']:4.2f} >3={row['over3']:2d}({row['over3LR'][0]}L/{row['over3LR'][1]}R) res={row['res']} | "
                      f"L_wy={row['L_wy'][0]}/{row['L_wy'][1]} L_wz={row['L_wz'][0]}/{row['L_wz'][1]} | "
                      f"uln={row['ulnarMax']:5.2f} span={row['wySpan']}/{row['rollSpan']}{dvs}", flush=True)
    history.append({'tag': args.tag, 'engine': args.engine, 'exp': args.exp, 'note': args.note, 'rows': run_rows})
    LOG_PATH.write_text(json.dumps(history, indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()
