"""Round 3 unified evaluation for V3.2, V4 original, and V4.1 across dev + untouched held-out clips.

Identical padded-window protocol (pad=1.0s before/after core, core-only metric audit, FPS=60, rig=v8,
run_mesh=True on every take). Checks hard invariants, hand/finger consistency across padded vs unpadded
windows, core-only P95/max/event counts/durations, continuity, mesh safety, and pairwise playback deltas.

Writes:
  external/runs/v4.1-review/{clip}-{take}.motion.json  (full padded motion for identical Studio playback)
  external/runs/v4.1-review/v41_eval_summary.json
  external/runs/v4.1-review/v41_eval_table.csv
"""
import argparse
import csv
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'external/runs/v4.1-review'
OUT.mkdir(parents=True, exist_ok=True)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(65536), b''):
            h.update(chunk)
    return h.hexdigest()


CLIPS = [
    dict(id='conan', shortName='Conan', title='Detective Conan',
         path=Path(r'C:\Users\satay\Downloads\Detective Conan - Detective Conan.mid'),
         coreStart=40.0, coreEnd=48.0, pad=1.0, isHeldOut=False, hasAllStyles=True),
    dict(id='liszt', shortName='Liszt', title='Liszt · La Campanella',
         path=ROOT / 'external/corpus/heldout/heldout03_liszt_la_campanella_perf.mid',
         coreStart=24.0, coreEnd=30.0, pad=1.0, isHeldOut=False, hasAllStyles=True),
    dict(id='schubert', shortName='Schubert', title='Schubert · Impromptu Op.90 No.3',
         path=ROOT / 'external/corpus/dev/dev04_schubert_impromptu90_3_perf.mid',
         coreStart=160.0, coreEnd=166.0, pad=1.0, isHeldOut=False, hasAllStyles=True),
    dict(id='rach', shortName='Rach', title='Rachmaninoff · Prelude Op.23 No.4',
         path=ROOT / 'external/corpus/heldout/heldout01_rachmaninoff_op23_4_perf.mid',
         coreStart=45.0, coreEnd=51.0, pad=1.0, isHeldOut=True, hasAllStyles=False),
    dict(id='beethoven', shortName='Beethoven', title='Beethoven · Moonlight Mov.3',
         path=ROOT / 'external/corpus/heldout/heldout04_beethoven_sonata14_3_perf.mid',
         coreStart=60.0, coreEnd=66.0, pad=1.0, isHeldOut=True, hasAllStyles=False),
    dict(id='chopin', shortName='Chopin', title='Chopin · Ballade No.1',
         path=ROOT / 'external/corpus/dev/dev01_chopin_ballade1_perf.mid',
         coreStart=90.0, coreEnd=96.0, pad=1.0, isHeldOut=True, hasAllStyles=False),
]

TAKES_DEV = [
    ('v3.2', 'v3', 'classical'),
    ('v4-soft', 'v4', 'soft'),
    ('v4-classical', 'v4', 'classical'),
    ('v4-bold', 'v4', 'bold'),
    ('v4.1-soft', 'v4.1', 'soft'),
    ('v4.1-classical', 'v4.1', 'classical'),
    ('v4.1-bold', 'v4.1', 'bold'),
]

TAKES_HELDOUT = [
    ('v3.2', 'v3', 'classical'),
    ('v4-classical', 'v4', 'classical'),
    ('v4.1-classical', 'v4.1', 'classical'),
]

WORKER = r"""
import json, os, runpy, sys, time
from pathlib import Path
import numpy as np
import torch

root = Path(sys.argv[1])
src, clip_id, tag, engine, style, bake0_s, bake1_s, core0_s, core1_s, out_motion = sys.argv[2:12]
bake0, bake1, core0, core1 = float(bake0_s), float(bake1_s), float(core0_s), float(core1_s)

sys.path.insert(0, str(root / 'handoff-bundle/hand-solver'))
os.environ['OWN_EVAL'] = '0'

import own_gen, rest_pose, forearm_pass, hand_expression, motion_profile, motion_audit
from travel_shape import shape_travel, guard_collisions, _collisions_batch_gpu, _build_mine_by_frame
from motion import bake_changed_frames
from metrics import mesh_check

T = runpy.run_path(str(root / 'tasks/trial-finger-anatomy.py'))
TW = runpy.run_path(str(root / 'tasks/travel-weight.py'))
RNC = runpy.run_path(str(root / 'tasks/refine-natural-contacts.py'))

rt_prof = motion_audit.capture_runtime_profile(expected_engine=engine, expected_style=style)
assert motion_profile.DEFAULT_ENGINE == 'v2', motion_profile.DEFAULT_ENGINE

t_start = time.perf_counter()
m, _, st = own_gen.generate(
    src, f'_r3_{clip_id}_{tag}', start=bake0, end=bake1,
    anatomical=True, hold_lock=True, calm_arm=True, natural_hand=True,
    rig='v8', articulate=True, write_output=False,
)
kb = T['Keyboard'](); hands = T['load_hands'](kb.layout, 'v8')[0]; ov = T['load_overlay'](hands)
sch = T['BakedSchedule'](m); hs = {s: T['HandSolver'](h, kb, sch, ov) for s, h in hands.items()}
poses = {s: np.asarray(h['dofs'], float).copy() for s, h in m['hands'].items()}
before = {s: p.copy() for s, p in poses.items()}

rep_t = shape_travel(m, poses, hs, sch, kb); sch = hs['L'].s
gdet = {}; rev = guard_collisions(m, before, poses, hs, sch, kb, details=gdet)
base = TW['_light_audit'](m, poses, hs, sch, kb)
RNC['repair_large'](m, poses, hs, sch, kb, base)
RNC['press_depth'](m, poses, hs, sch, kb)
RNC['damp_held_sway'](m, poses, hs, sch, kb)
if rest_pose.RESTPOSE:
    rest_pose.apply_rest_pose(m, poses, hs)
if forearm_pass.ARMANGLE:
    forearm_pass.apply_forearm(m, poses, hs)
hand_expression.apply_expression(m, poses, hs, sch, kb, None)
build_sec = round(time.perf_counter() - t_start, 2)

# Write updated poses & quaternions back to motion dict so saved JSON matches evaluated poses 1:1.
n = m['frameCount']; dt = float(m['step']); t0 = float(m['t0'])
times = t0 + np.arange(n) * dt
bake_changed_frames(m, poses, hands)
m.setdefault('metadata', {})
m['metadata']['handEngine'] = rt_prof['profile']['ENGINE']
m['metadata']['performanceStyle'] = rt_prof['profile']['PERFORMANCE_STYLE']
m['metadata']['gitCommit'] = rt_prof['git']['commit']
m['metadata']['evalCoreWindow'] = [core0, core1]

# Save full padded motion JSON (identical playback window with context padding).
Path(out_motion).write_text(json.dumps(m, separators=(',', ':')), encoding='utf-8')

# Core-only mask for metrics (strictly [core0, core1]!)
core_mask = (times >= core0 - 1e-6) & (times <= core1 + 1e-6)
core_idx = np.flatnonzero(core_mask)
core_n = len(core_idx)

# Check finite DOFs & ulnar metrics on core.
finite_ok = all(bool(np.isfinite(poses[s]).all()) for s in ('L', 'R'))
m_core_view = {
    'metadata': m['metadata'],
    'hands': {s: {'dofs': poses[s][core_idx].tolist()} for s in ('L', 'R')},
}
uln = motion_audit.extract_ulnar_metrics(m_core_view)

# Per-note slip & gap strictly for notes whose onset lies in [core0, core1].
aud_full = T['audit'](m, poses, hs, sch, kb, run_mesh=False)
core_notes = [nt for nt in m['notes'] if core0 - 1e-6 <= float(nt['on']) <= core1 + 1e-6]
core_ids = {nt['id'] for nt in core_notes}
contact_by_id = {c['noteId']: c for c in m['contacts']}

slips, gaps = [], []
worst_slip = {'mm': -1.0}
worst_gap = {'mm': -1.0}
for nid in core_ids:
    s_mm = float(aud_full['holdPeakByNoteMm'].get(nid, 0.0))
    g_mm = float(aud_full['strikeGapByNoteMm'].get(nid, 0.0))
    slips.append(s_mm); gaps.append(g_mm)
    c = contact_by_id.get(nid, {})
    if s_mm > worst_slip['mm']:
        worst_slip = {'mm': round(s_mm, 3), 'noteId': nid, 'hand': c.get('hand'), 'finger': c.get('finger'),
                      'keyId': c.get('keyId'), 'songT': round(float(c.get('phases', {}).get('hold', [0])[0]), 3),
                      'clipT': round(float(c.get('phases', {}).get('hold', [0])[0]) - core0, 3)}
    if g_mm > worst_gap['mm']:
        worst_gap = {'mm': round(g_mm, 3), 'noteId': nid, 'hand': c.get('hand'), 'finger': c.get('finger'),
                     'keyId': c.get('keyId'), 'songT': round(float(c.get('phases', {}).get('hold', [0])[0]), 3),
                     'clipT': round(float(c.get('phases', {}).get('hold', [0])[0]) - core0, 3)}

# Solver penetration strictly on core_idx.
c_by_s = {s: [c for c in m['contacts'] if c['hand'] == s] for s in ('L', 'R')}
mine = _build_mine_by_frame(c_by_s, ('L', 'R'), times, tight=True)
col_core = _collisions_batch_gpu(hs, kb, sch, poses, core_idx, mine)
pen_all = np.maximum(col_core['L'].max(axis=(1, 2)), col_core['R'].max(axis=(1, 2))) * 1000.0
pen_L = col_core['L'][:, :, 0].max(axis=1) * 1000.0
pen_R = col_core['R'][:, :, 0].max(axis=1) * 1000.0
wi = int(np.argmax(pen_all))
w_side = 'L' if col_core['L'][wi].max() >= col_core['R'][wi].max() else 'R'
w_part_idx = int(np.argmax(col_core[w_side][wi].max(axis=1)))
w_part = f'f{w_part_idx + 1}' if w_part_idx < 5 else 'palm'
worst_pen = {
    'mm': round(float(pen_all[wi]), 2), 'side': w_side, 'part': w_part,
    'frame': int(wi), 'clipT': round(float(times[core_idx[wi]] - core0), 3),
    'songT': round(float(times[core_idx[wi]]), 3),
}

# Real Blender mesh check strictly on the core window [core0, core1] at 120 Hz + phase boundaries!
core_dofs = {s: poses[s][core_idx] for s in ('L', 'R')}
core_m_stub = dict(t0=float(times[core_idx[0]]), step=dt, frameCount=core_n, _dofs=core_dofs)
mesh_res = mesh_check(core_m_stub, dict(schedule=sch, kb=kb, hands={s: h.h for s, h in hs.items()}), None, 1.0 / 120.0)

# Continuity & expressive spans on core.
w_vel_p95, w_vel_max, w_jrk_rms, f_jrk_rms = [], [], [], []
wy_spans, rl_spans, wf_spans = [], [], []
for s in ('L', 'R'):
    pc = poses[s][core_idx]
    vel = np.linalg.norm(np.diff(pc[:, :3], axis=0), axis=1) / dt * 1000.0
    jrk_w = np.linalg.norm(np.diff(pc[:, :3], n=3, axis=0), axis=1) / (dt ** 3) * 1000.0
    jrk_f = np.rad2deg(np.diff(pc[:, 8:], n=3, axis=0)) / (dt ** 3)
    w_vel_p95.append(float(np.percentile(vel, 95)))
    w_vel_max.append(float(vel.max()))
    w_jrk_rms.append(float(np.sqrt(np.mean(jrk_w ** 2))))
    f_jrk_rms.append(float(np.sqrt(np.mean(jrk_f ** 2))))
    wy_spans.append(float((np.percentile(pc[:, 1], 95) - np.percentile(pc[:, 1], 5)) * 1000.0))
    rl_spans.append(float(np.rad2deg(np.percentile(pc[:, 5], 95) - np.percentile(pc[:, 5], 5))))
    wf_spans.append(float(np.rad2deg(np.percentile(pc[:, 6], 95) - np.percentile(pc[:, 6], 5))))

# Check padded vs unpadded hand/finger consistency on core notes (reference check on first take).
pad_check = None
if tag == 'v4.1-classical':
    src_loaded = own_gen.load_source(src)
    bs = own_gen.detect_baked_sustain(src_loaded['notes'], src_loaded.get('pedals', ()))
    ns_unpad, _, _ = own_gen.finger_notes(own_gen.read_notes(src_loaded, core0, core1), baked_sustain=bs)
    by_key_unpad = {(int(n['pitch']), round(float(n['start']) + core0, 2)): (n.get('hand'), n.get('finger')) for n in ns_unpad}
    match_h = match_f = total_c = 0
    for nt in core_notes:
        a = m['assignments'].get(nt['id'], {})
        k = (int(nt['pitch']), round(float(nt['on']), 2))
        if k in by_key_unpad:
            total_c += 1
            uh, uf = by_key_unpad[k]
            if uh == a.get('hand'): match_h += 1
            if uf == a.get('finger'): match_f += 1
    pad_check = {'matchedNotes': total_c, 'handMatch': match_h, 'fingerMatch': match_f}

row = {
    'clip': clip_id, 'tag': tag, 'engine': engine, 'style': style,
    'gitCommit': rt_prof['git']['commit'],
    'device': 'cuda' if torch.cuda.is_available() else 'cpu',
    'flags': {k: rt_prof['profile'][k] for k in ('ENGINE', 'PERFORMANCE_STYLE', 'PLAY_V4', 'PLAY_V41', 'WEIGHT_XFER_V4', 'PHRASING_V4', 'ATTACK_DYN_V4', 'REBOUND_V4', 'ANTICIPATION_V4', 'ARTICULATION_V4') if k in rt_prof['profile']},
    'coreNotes': len(core_notes), 'coreFrames': core_n, 'buildSec': build_sec,
    'finiteDofs': finite_ok,
    'slip': round(float(max(slips) if slips else 0.0), 3),
    'slipP95': round(float(np.percentile(slips, 95) if slips else 0.0), 3),
    'slipOver15': int(sum(1 for x in slips if x > 1.5)),
    'worstSlip': worst_slip,
    'gap': round(float(max(gaps) if gaps else 0.0), 3),
    'gapP95': round(float(np.percentile(gaps, 95) if gaps else 0.0), 3),
    'gapOver10': int(sum(1 for x in gaps if x > 1.0)),
    'worstGap': worst_gap,
    'absMax': round(float(pen_all.max()), 2),
    'absP95': round(float(np.percentile(pen_all, 95)), 2),
    'absP99': round(float(np.percentile(pen_all, 99)), 2),
    'over1': int((pen_all > 1.0).sum()),
    'over2': int((pen_all > 2.0).sum()),
    'over3': int((pen_all > 3.0).sum()),
    'over3Sec': round(float((pen_all > 3.0).sum() * dt), 3),
    'over3LR': [int((pen_L > 3.0).sum()), int((pen_R > 3.0).sum())],
    'worstPen': worst_pen,
    'incColl': int(gdet['incrementalCollisionFrames']),
    'resColl': int(gdet['residualCollisionFrames']),
    'extKey': round(float(mesh_res['collision']['depthMm']), 3),
    'ownKey': round(float(mesh_res['contactCompression']['depthMm']), 3),
    'caseMm': round(float(mesh_res['case']['depthMm']), 3),
    'ulnarMax': uln['ulnarMaxDeg'],
    'ulnarL': uln['sides']['L']['ulnarMaxDeg'],
    'ulnarR': uln['sides']['R']['ulnarMaxDeg'],
    'ulnarExcess': uln['ulnarExcessDeg'],
    'wristVelP95MmS': round(float(np.mean(w_vel_p95)), 1),
    'wristVelMaxMmS': round(float(max(w_vel_max)), 1),
    'wristJerkRms': round(float(np.mean(w_jrk_rms)), 0),
    'fingerJerkRms': round(float(np.mean(f_jrk_rms)), 0),
    'wySpanMm': round(float(np.mean(wy_spans)), 1),
    'rollSpanDeg': round(float(np.mean(rl_spans)), 1),
    'wflexSpanDeg': round(float(np.mean(wf_spans)), 1),
    'L_wyMaxMm': round(float(poses['L'][core_idx, 1].max() * 1000.0), 1),
    'L_wzMaxMm': round(float(poses['L'][core_idx, 2].max() * 1000.0), 1),
    'R_wyMaxMm': round(float(poses['R'][core_idx, 1].max() * 1000.0), 1),
    'moves': int(rep_t.get('moves', 0)),
    'padConsistency': pad_check,
}
print('R3_JSON ' + json.dumps(row))
"""


def compute_pair_delta(m_a, m_b, core0, core1):
    dt = float(m_a['step'])
    n = min(m_a['frameCount'], m_b['frameCount'])
    ts = float(m_a['t0']) + np.arange(n) * dt
    idx = np.flatnonzero((ts >= core0 - 1e-6) & (ts <= core1 + 1e-6))
    w_diffs, r_diffs, wf_diffs, f_diffs = [], [], [], []
    per_frame_w = np.zeros(len(idx), dtype=float)
    for s in ('L', 'R'):
        a = np.asarray(m_a['hands'][s]['dofs'], float)[idx]
        b = np.asarray(m_b['hands'][s]['dofs'], float)[idx]
        dw = np.linalg.norm(b[:, :3] - a[:, :3], axis=1) * 1000.0
        per_frame_w = np.maximum(per_frame_w, dw)
        w_diffs.append(dw)
        r_diffs.append(np.abs(np.rad2deg(b[:, 5] - a[:, 5])))
        wf_diffs.append(np.abs(np.rad2deg(b[:, 6] - a[:, 6])))
        f_diffs.append(np.max(np.abs(np.rad2deg(b[:, 8:] - a[:, 8:])), axis=1))
    w_all = np.concatenate(w_diffs)
    r_all = np.concatenate(r_diffs)
    wf_all = np.concatenate(wf_diffs)
    f_all = np.concatenate(f_diffs)
    pk_i = int(np.argmax(per_frame_w))
    return {
        'wristMedMm': round(float(np.median(w_all)), 2),
        'wristP95Mm': round(float(np.percentile(w_all, 95)), 2),
        'wristMaxMm': round(float(per_frame_w[pk_i]), 2),
        'rollP90Deg': round(float(np.percentile(r_all, 90)), 2),
        'wflexP90Deg': round(float(np.percentile(wf_all, 90)), 2),
        'fingerP90Deg': round(float(np.percentile(f_all, 90)), 2),
        'peakFrame': pk_i,
        'peakTimeSec': round(float(pk_i * dt), 3),
        'curveMm': [round(float(v), 2) for v in per_frame_w],
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--clips', default='', help='Comma-separated subset of clip IDs (default: all 6)')
    args = ap.parse_args()
    sel = {s.strip() for s in args.clips.split(',') if s.strip()} if args.clips else None

    sys.path.insert(0, str(ROOT / 'handoff-bundle/hand-solver'))
    import motion_audit

    rows = []
    deltas = {}
    invariance = {}
    clips_meta = []

    for c in CLIPS:
        if sel and c['id'] not in sel:
            continue
        sha = sha256_file(c['path'])
        bake0 = max(0.0, c['coreStart'] - c['pad'])
        bake1 = c['coreEnd'] + c['pad']
        clips_meta.append({
            'id': c['id'], 'shortName': c['shortName'], 'title': c['title'],
            'midiPath': str(c['path']), 'midiSha256': sha,
            'coreStart': c['coreStart'], 'coreEnd': c['coreEnd'],
            'bakeStart': bake0, 'bakeEnd': bake1,
            'isHeldOut': c['isHeldOut'], 'hasAllStyles': c['hasAllStyles'],
        })
        takes = TAKES_DEV if c['hasAllStyles'] else TAKES_HELDOUT
        print(f"\n===== ROUND 3 EVAL: {c['id']} (core {c['coreStart']}-{c['coreEnd']}s, bake {bake0}-{bake1}s, sha={sha[:12]}) =====", flush=True)
        motions = {}
        for tag, eng, sty in takes:
            out_m = OUT / f"{c['id']}-{tag}.motion.json"
            env = {k: v for k, v in os.environ.items() if k not in ('KEYTYR_HAND_ENGINE', 'KEYTYR_STYLE', 'KEYTYR_EXP', 'KEYTYR_TOUCH')}
            env['KEYTYR_HAND_ENGINE'] = eng
            env['KEYTYR_STYLE'] = sty
            r = subprocess.run(
                [sys.executable, '-c', WORKER, str(ROOT), str(c['path']), c['id'], tag, eng, sty,
                 str(bake0), str(bake1), str(c['coreStart']), str(c['coreEnd']), str(out_m)],
                env=env, capture_output=True, text=True,
            )
            if r.returncode != 0:
                raise RuntimeError(f"FAIL {c['id']} {tag}:\n{r.stdout[-800:]}\n{r.stderr[-1200:]}")
            row = None
            for ln in r.stdout.splitlines():
                if ln.startswith('R3_JSON '):
                    row = json.loads(ln[8:])
                    break
            if row is None:
                raise RuntimeError(f"No R3_JSON for {c['id']} {tag}")
            row['midiSha256'] = sha
            row['isHeldOut'] = c['isHeldOut']
            rows.append(row)
            motions[tag] = json.loads(out_m.read_text(encoding='utf-8'))
            print(f"  {tag:14s} | slip={row['slip']:5.3f}(p95={row['slipP95']:5.3f}) gap={row['gap']:5.3f} | "
                  f"abs={row['absMax']:4.2f} >3={row['over3']:2d}({row['over3Sec']:.2f}s) | "
                  f"mesh ext={row['extKey']:5.3f} own={row['ownKey']:5.3f} case={row['caseMm']:.1f} | "
                  f"uln={row['ulnarMax']:5.2f} L_wy={row['L_wyMaxMm']:5.1f} L_wz={row['L_wzMaxMm']:5.1f} | "
                  f"span={row['wySpanMm']:4.1f}/{row['rollSpanDeg']:4.1f} | {row['buildSec']:.1f}s", flush=True)

        # Invariance check across all takes of this clip against v3.2 baseline.
        ref_m = motions['v3.2']
        inv_clip = {}
        for tag, mm in motions.items():
            if tag == 'v3.2':
                continue
            inv_clip[tag] = motion_audit.check_note_and_assignment_invariance(ref_m, mm)
            assert inv_clip[tag]['ok'], (c['id'], tag, inv_clip[tag])
        invariance[c['id']] = inv_clip

        # Pairwise core deltas.
        pairs = [
            ('v4-classical', 'v4.1-classical'),
            ('v3.2', 'v4.1-classical'),
            ('v3.2', 'v4-classical'),
        ]
        if c['hasAllStyles']:
            pairs += [
                ('v4-soft', 'v4.1-soft'),
                ('v4-bold', 'v4.1-bold'),
                ('v4.1-soft', 'v4.1-bold'),
                ('v4-soft', 'v4-bold'),
            ]
        deltas[c['id']] = {}
        for a, b in pairs:
            deltas[c['id']][f'{a}__{b}'] = compute_pair_delta(motions[a], motions[b], c['coreStart'], c['coreEnd'])

    summary = {
        'protocol': {'fps': 60, 'rig': 'v8', 'padSec': 1.0, 'measureCoreOnly': True, 'runMesh': True, 'fingerLead': 1},
        'clips': clips_meta,
        'rows': rows,
        'invariance': invariance,
        'deltas': deltas,
    }
    sum_path = OUT / 'v41_eval_summary.json'
    sum_path.write_text(json.dumps(summary, indent=2), encoding='utf-8')

    csv_path = OUT / 'v41_eval_table.csv'
    cols = ['clip', 'isHeldOut', 'tag', 'engine', 'style', 'coreNotes', 'slip', 'slipP95', 'slipOver15',
            'gap', 'gapP95', 'gapOver10', 'absMax', 'absP95', 'absP99', 'over1', 'over2', 'over3', 'over3Sec',
            'extKey', 'ownKey', 'caseMm', 'incColl', 'resColl', 'ulnarMax', 'ulnarExcess',
            'wristVelP95MmS', 'wristJerkRms', 'fingerJerkRms', 'wySpanMm', 'rollSpanDeg', 'wflexSpanDeg',
            'L_wyMaxMm', 'L_wzMaxMm', 'buildSec']
    with csv_path.open('w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction='ignore')
        w.writeheader()
        w.writerows(rows)
    print(f'\nSAVED {sum_path} and {csv_path} ({len(rows)} rows)')


if __name__ == '__main__':
    main()
