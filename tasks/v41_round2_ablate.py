"""Round 2 causal ablation & stage-by-stage breakdown on Conan, Liszt, and Schubert.

Tests disabling each V4 system one at a time via KEYTYR_EXP:
  - full V4 (none)
  - nophrasingv4
  - noattackv4
  - noreboundv4
  - noanticipationv4
  - noweightxferv4
  - noarticulationv4
Also checks stage-by-stage wrist_y peak on Liszt L@25.5s and where Schubert Bold's 42 >3mm frames come from.
"""
import json, os, subprocess, sys
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'external/runs/v4.1-review'
OUT.mkdir(parents=True, exist_ok=True)

WORKER = r"""
import json, os, runpy, sys, time
from pathlib import Path
import numpy as np

root = Path(sys.argv[1])
src, label, tag, style, t0_s, t1_s, run_mesh_s = sys.argv[2:9]
t0_w, t1_w = float(t0_s), float(t1_s)
run_mesh = run_mesh_s == '1'
sys.path.insert(0, str(root / 'handoff-bundle/hand-solver'))
os.environ['OWN_EVAL'] = '0'

import own_gen, rest_pose, forearm_pass, hand_expression, motion_profile, motion_audit
from travel_shape import shape_travel, guard_collisions, measure_penetration, _collisions_batch_gpu, _build_mine_by_frame
T = runpy.run_path(str(root / 'tasks/trial-finger-anatomy.py'))
TW = runpy.run_path(str(root / 'tasks/travel-weight.py'))
RNC = runpy.run_path(str(root / 'tasks/refine-natural-contacts.py'))

assert motion_profile.ENGINE == 'v4', motion_profile.ENGINE
assert motion_profile.PERFORMANCE_STYLE == style, motion_profile.PERFORMANCE_STYLE

ts = time.perf_counter()
m, _, st = own_gen.generate(
    src, f'_abl_{label}_{tag}', start=t0_w, end=t1_w,
    anatomical=True, hold_lock=True, calm_arm=True, natural_hand=True,
    rig='v8', articulate=True, write_output=False,
)
kb = T['Keyboard'](); hands = T['load_hands'](kb.layout, 'v8')[0]; ov = T['load_overlay'](hands)
sch = T['BakedSchedule'](m); hs = {s: T['HandSolver'](h, kb, sch, ov) for s, h in hands.items()}
poses = {s: np.asarray(h['dofs'], float).copy() for s, h in m['hands'].items()}
before = {s: p.copy() for s, p in poses.items()}

stages = {}
def snap(name):
    p = measure_penetration(m, poses, hs, sch, kb, tight_mine=True)['all']
    stages[name] = {
        'absMax': p['maxMm'], 'over3': p['framesOver3Mm'],
        'L_wyMax': round(float(poses['L'][:, 1].max() * 1000.0), 1),
        'R_wyMax': round(float(poses['R'][:, 1].max() * 1000.0), 1),
    }

snap('after_own_gen')
rep_t = shape_travel(m, poses, hs, sch, kb); sch = hs['L'].s
snap('after_shape_travel')
gdet = {}; rev = guard_collisions(m, before, poses, hs, sch, kb, details=gdet)
snap('after_guard')
base = TW['_light_audit'](m, poses, hs, sch, kb)
RNC['repair_large'](m, poses, hs, sch, kb, base)
RNC['press_depth'](m, poses, hs, sch, kb)
RNC['damp_held_sway'](m, poses, hs, sch, kb)
snap('after_contact_polish')
if rest_pose.RESTPOSE: rest_pose.apply_rest_pose(m, poses, hs)
if forearm_pass.ARMANGLE: forearm_pass.apply_forearm(m, poses, hs)
hand_expression.apply_expression(m, poses, hs, sch, kb, None)
snap('final')

aud = T['audit'](m, poses, hs, sch, kb, run_mesh=run_mesh)
# Check which hand/frames are >3mm on final
n = m['frameCount']; times = m['t0'] + np.arange(n) * m['step']
c_by_s = {s: [c for c in m['contacts'] if c['hand'] == s] for s in ('L', 'R')}
mine = _build_mine_by_frame(c_by_s, ('L', 'R'), times, tight=True)
col = _collisions_batch_gpu(hs, kb, sch, poses, np.arange(n, dtype=int), mine)
over3_L = int((col['L'][:, :, 0].max(axis=1) * 1000.0 > 3.0).sum())
over3_R = int((col['R'][:, :, 0].max(axis=1) * 1000.0 > 3.0).sum())
# Dynamic range (P95 - P05)
wy_span = round(float(np.mean([(np.percentile(poses[s][:, 1], 95) - np.percentile(poses[s][:, 1], 5)) * 1000.0 for s in ('L', 'R')])), 1)
rl_span = round(float(np.mean([np.rad2deg(np.percentile(poses[s][:, 5], 95) - np.percentile(poses[s][:, 5], 5)) for s in ('L', 'R')])), 1)

print('ABL_JSON ' + json.dumps({
    'label': label, 'tag': tag, 'style': style, 'exp': sorted(motion_profile.EXP_TOKENS),
    'sec': round(time.perf_counter() - ts, 1),
    'slip': round(float(aud['holdSlipMm']), 3), 'gap': round(float(aud['strikeGapMm']), 3),
    'extKey': round(float(aud['externalKeyMm']), 3) if run_mesh else None,
    'ownKey': round(float(aud['ownKeyMm']), 3) if run_mesh else None,
    'absMax': stages['final']['absMax'], 'over3': stages['final']['over3'],
    'over3_LR': [over3_L, over3_R], 'res': gdet['residualCollisionFrames'],
    'moves': rep_t.get('moves', 0), 'stages': stages,
    'wySpan': wy_span, 'rollSpan': rl_span,
}))
"""

CASES = [
    # Conan classical: why absMax=5.08 and gap=1.135?
    ('conan', r'C:\Users\satay\Downloads\Detective Conan - Detective Conan.mid', 'classical', 40.0, 48.0, False,
     ['', 'noweightxferv4', 'nophrasingv4', 'noattackv4', 'noreboundv4', 'noanticipationv4', 'noarticulationv4']),
    # Liszt classical: why L wy=111mm and slip=1.834?
    ('liszt', str(ROOT / 'external/corpus/heldout/heldout03_liszt_la_campanella_perf.mid'), 'classical', 24.0, 30.0, False,
     ['', 'nophrasingv4', 'noweightxferv4', 'noattackv4', 'noreboundv4', 'noanticipationv4']),
    # Schubert bold: why over3=42?
    ('schubert_bold', str(ROOT / 'external/corpus/dev/dev04_schubert_impromptu90_3_perf.mid'), 'bold', 160.0, 166.0, False,
     ['', 'nophrasingv4', 'noattackv4', 'noweightxferv4', 'noreboundv4', 'noanticipationv4']),
    # Schubert soft: why f309 R.f4 absMax=5.47 / extKey=4.788?
    ('schubert_soft', str(ROOT / 'external/corpus/dev/dev04_schubert_impromptu90_3_perf.mid'), 'soft', 160.0, 166.0, True,
     ['', 'nophrasingv4', 'noattackv4', 'noweightxferv4', 'noreboundv4', 'noanticipationv4']),
]

all_rows = []
for label, src, style, t0_w, t1_w, do_mesh, exps in CASES:
    print(f'\n===== ABLATION: {label} (style={style}) =====', flush=True)
    for exp in exps:
        tag = exp or 'FULL_V4'
        env = {k: v for k, v in os.environ.items() if k not in ('KEYTYR_HAND_ENGINE', 'KEYTYR_STYLE', 'KEYTYR_EXP', 'KEYTYR_TOUCH')}
        env['KEYTYR_HAND_ENGINE'] = 'v4'
        env['KEYTYR_STYLE'] = style
        if exp:
            env['KEYTYR_EXP'] = exp
        r = subprocess.run(
            [sys.executable, '-c', WORKER, str(ROOT), src, label, tag, style, str(t0_w), str(t1_w), '1' if do_mesh else '0'],
            env=env, capture_output=True, text=True,
        )
        if r.returncode != 0:
            raise RuntimeError(f'FAIL {label} {tag}:\n{r.stdout[-800:]}\n{r.stderr[-1200:]}')
        for ln in r.stdout.splitlines():
            if ln.startswith('ABL_JSON '):
                row = json.loads(ln[9:])
                all_rows.append(row)
                st_og = row['stages']['after_own_gen']
                st_tr = row['stages']['after_shape_travel']
                st_cp = row['stages']['after_contact_polish']
                mesh_s = f" ext={row['extKey']}" if row['extKey'] is not None else ''
                print(f"  {tag:16s} | slip={row['slip']:5.3f} gap={row['gap']:5.3f}{mesh_s} | "
                      f"absMax={row['absMax']:4.2f} >3={row['over3']:2d}({row['over3_LR'][0]}L/{row['over3_LR'][1]}R) | "
                      f"L_wyMax(og/tr)={st_og['L_wyMax']}/{st_tr['L_wyMax']} mv={row['moves']} | "
                      f"stage(>3): og={st_og['over3']} tr={st_tr['over3']} cp={st_cp['over3']} | "
                      f"span(wy/rl)={row['wySpan']}/{row['rollSpan']}", flush=True)

(OUT / 'round2_ablations.json').write_text(json.dumps(all_rows, indent=2), encoding='utf-8')
print('\nSAVED:', OUT / 'round2_ablations.json')
