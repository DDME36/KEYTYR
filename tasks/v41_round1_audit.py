"""Round 1 diagnostic audit for KEYTYR V4.1:
- R1.3: Real ulnar wrist_dev metrics across all 12 existing v4-review takes (read-only).
- R1.5: End-to-end trace of one real note from MIDI through all solver stages + JS sampleMotion (fingerLead=0 vs 1).
- R1.6: Compare solver.v4_hints vs own_gen.classify_articulation vs gpu_refine inline scores on soft/loud/chord/repeat notes,
        and verify Schedule.angles vs Schedule.angles_matrix and noarticulationv4 behavior.
"""
import json, os, subprocess, sys
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SOLVER_DIR = ROOT / 'handoff-bundle' / 'hand-solver'
sys.path.insert(0, str(SOLVER_DIR))

os.environ['KEYTYR_HAND_ENGINE'] = 'v4'
os.environ['KEYTYR_STYLE'] = 'classical'
os.environ.pop('KEYTYR_EXP', None)

import forearm_pass
import hand_expression
import motion_profile
import own_gen
import solver
from keyboard import Keyboard

print('=== R1.3: REAL ULNAR WRIST_DEV METRICS ON EXISTING external/runs/v4-review/ ===')
v4_dir = ROOT / 'external/runs/v4-review'
for clip in ('conan', 'liszt', 'schubert'):
    for tag in ('v3.2', 'v4-soft', 'v4-classical', 'v4-bold'):
        p = v4_dir / f'{clip}-{tag}.motion.json'
        m = json.loads(p.read_text(encoding='utf-8'))
        names = m.get('metadata', {}).get('dofNames')
        idx = names.index('wrist_dev')
        cap_deg = forearm_pass.ULNAR_DEV_V2_DEG
        parts = []
        for s in ('L', 'R'):
            dofs = np.asarray(m['hands'][s]['dofs'], dtype=float)
            dev_deg = np.rad2deg(dofs[:, idx])
            # forearm_pass.ulnar_dev_bounds: ulnar is +wrist_dev for R, -wrist_dev for L
            ulnar = dev_deg if s == 'R' else -dev_deg
            imax = int(np.argmax(ulnar))
            umax = float(ulnar[imax])
            exc = max(0.0, umax - cap_deg)
            t_pk = m['t0'] + imax * m['step']
            parts.append(f'{s}: ulnarMax={umax:5.2f}deg (excess={exc:4.2f}@{t_pk:.2f}s, radialMax={float((-ulnar).max()):5.2f}deg)')
        print(f'  {clip:8s} {tag:12s} | ' + ' | '.join(parts))

print('\n=== R1.6: SOLVER v4_hints vs OWN_GEN classify_articulation vs NOTE_PHRASING ===')
kb = Keyboard()
# Build synthetic test with soft legato, loud staccato, accent chord, and repeated notes
syn_notes = [
    {'id': 'soft_leg1', 'pitch': 60, 'on': 0.50, 'off': 0.98, 'velocity': 0.24, 'channel': 0},
    {'id': 'soft_leg2', 'pitch': 62, 'on': 1.00, 'off': 1.48, 'velocity': 0.26, 'channel': 0},
    {'id': 'loud_stac', 'pitch': 64, 'on': 1.60, 'off': 1.67, 'velocity': 0.88, 'channel': 0},
    {'id': 'chord_a',   'pitch': 60, 'on': 2.10, 'off': 2.50, 'velocity': 0.90, 'channel': 0},
    {'id': 'chord_b',   'pitch': 64, 'on': 2.10, 'off': 2.50, 'velocity': 0.86, 'channel': 0},
    {'id': 'chord_c',   'pitch': 67, 'on': 2.10, 'off': 2.50, 'velocity': 0.92, 'channel': 0},
    {'id': 'rep_1',     'pitch': 65, 'on': 2.80, 'off': 2.89, 'velocity': 0.72, 'channel': 0},
    {'id': 'rep_2',     'pitch': 65, 'on': 2.95, 'off': 3.04, 'velocity': 0.78, 'channel': 0},
    {'id': 'rep_3',     'pitch': 65, 'on': 3.10, 'off': 3.19, 'velocity': 0.82, 'channel': 0},
]
asg = {
    'soft_leg1': {'hand': 'R', 'finger': 1}, 'soft_leg2': {'hand': 'R', 'finger': 2},
    'loud_stac': {'hand': 'R', 'finger': 3},
    'chord_a': {'hand': 'R', 'finger': 1}, 'chord_b': {'hand': 'R', 'finger': 3}, 'chord_c': {'hand': 'R', 'finger': 5},
    'rep_1': {'hand': 'R', 'finger': 4}, 'rep_2': {'hand': 'R', 'finger': 4}, 'rep_3': {'hand': 'R', 'finger': 4},
}
sch = solver.Schedule(syn_notes, asg, kb)
ph_in = [{'id': n['id'], 'on': n['on'], 'off': n['off'], 'key': kb.index(n['pitch']), 'v': n['velocity']} for n in syn_notes]
ph_map, dyn = hand_expression.note_phrasing(ph_in)
for n in syn_notes:
    f = asg[n['id']]['finger']
    ev = next(e for e in sch.finger['R'][f] if e['id'] == n['id'])
    pm = ph_map[n['id']]
    loud_v = float(np.clip((n['velocity'] - own_gen.VEL_SOFT) / (own_gen.VEL_LOUD - own_gen.VEL_SOFT), 0, 1))
    loud = (0.35 * loud_v + 0.65 * pm['e_rel']) if dyn > 0.25 else pm['e_rel']
    lyr, stac, acc, ch, soft = own_gen.classify_articulation(pm['legato'], pm['dur'], loud, pm['space'], pm['group_len'])
    tp_ms = (ev['on'] - ev['touch']) * 1000.0
    tr_ms = (ev['end'] - ev['off']) * 1000.0
    print(f"  {n['id']:10s} | tp={tp_ms:5.1f}ms tr={tr_ms:5.1f}ms p_sh={ev.get('press_shape',0):+.2f} r_sh={ev.get('rel_shape',0):+.2f} "
          f"| og(lyr={lyr:.2f} stac={stac:.2f} acc={acc:.2f} ch={ch:.2f} soft={soft:.2f})")

# Also test flat-velocity MIDI where solver v4_hints vs note_phrasing diverge!
flat_notes = [dict(n, velocity=0.65) for n in syn_notes]
sch_flat = solver.Schedule(flat_notes, asg, kb)
ph_flat, dyn_flat = hand_expression.note_phrasing([{'id': n['id'], 'on': n['on'], 'off': n['off'], 'key': kb.index(n['pitch']), 'v': n['velocity']} for n in flat_notes])
print(f'\n  [Flat-velocity MIDI dynamic={dyn_flat:.2f}]')
for n in flat_notes:
    f = asg[n['id']]['finger']
    ev = next(e for e in sch_flat.finger['R'][f] if e['id'] == n['id'])
    pm = ph_flat[n['id']]
    lyr, stac, acc, ch, soft = own_gen.classify_articulation(pm['legato'], pm['dur'], pm['e_rel'], pm['space'], pm['group_len'])
    print(f"  {n['id']:10s} | tp={(ev['on']-ev['touch'])*1000:5.1f}ms p_sh={ev.get('press_shape',0):+.2f} "
          f"| og(e_rel={pm['e_rel']:.2f} lyr={lyr:.2f} stac={stac:.2f} acc={acc:.2f} ch={ch:.2f})")

# Check angles vs angles_matrix exact parity on both expressive and flat schedules
ts_grid = np.linspace(0.40, 3.30, 175)
ks = np.array(sorted({kb.index(n['pitch']) for n in syn_notes}), dtype=int)
err_exp = float(np.max(np.abs(sch.angles_matrix(ks, ts_grid) - np.array([sch.angles(ks, float(t)) for t in ts_grid]))))
err_flt = float(np.max(np.abs(sch_flat.angles_matrix(ks, ts_grid) - np.array([sch_flat.angles(ks, float(t)) for t in ts_grid]))))
print(f'\n  angles vs angles_matrix max abs diff: expressive={err_exp:.2e} rad, flat={err_flt:.2e} rad')

print('\n=== R1.5: END-TO-END PLAYBACK COMPARISON (sampleMotion fingerLead=0 vs fingerLead=1) ===')
# Pick one concrete note in Conan V4 Classical (e.g. near t=45.0s, RH F4-G#4-F5 chord)
node_script = r"""
import fs from 'node:fs';
import { sampleMotion } from './handoff-bundle/hand-solver/motion-player.mjs';
const m = JSON.parse(fs.readFileSync('external/runs/v4-review/conan-v4-classical.motion.json', 'utf8'));
// Find RH contact near t=45.0s
const c = m.contacts.find(x => x.hand === 'R' && x.phases.hold[0] >= 44.8 && x.phases.hold[0] <= 45.2 && x.finger === 2);
console.log('TRACED CONTACT:', JSON.stringify(c));
const kIdx = m.keys.ids.indexOf(c.keyId);
for (const [label, t] of [
  ['pre_100ms', c.phases.press[0] - 0.10],
  ['pre_40ms',  c.phases.press[0] - 0.04],
  ['touch',     c.phases.press[0]],
  ['on',        c.phases.hold[0]],
  ['mid_hold',  0.5*(c.phases.hold[0] + c.phases.hold[1])],
  ['off',       c.phases.hold[1]],
  ['post_50ms', c.phases.hold[1] + 0.05],
]) {
  const p0 = sampleMotion(m, t, 0);
  const p1 = sampleMotion(m, t, 1);
  // Compare finger 2 (Index) bone quaternions and key angle
  const names = m.hands.R.bones;
  let maxQDiff = 0;
  for (let b = 0; b < names.length; b++) {
    let dot = 0;
    for (let k = 0; k < 4; k++) dot += p0.R.q[4*b+k] * p1.R.q[4*b+k];
    const ang = 2 * Math.acos(Math.min(1, Math.abs(dot))) * 180 / Math.PI;
    if (ang > maxQDiff) maxQDiff = ang;
  }
  const fi = Math.round((t - m.t0) / m.step);
  const keyFile = m.keys.anglesRad[fi][kIdx];
  const keyPlay = p1.keys[c.keyId];
  console.log(`  ${label.padEnd(10)} t=${t.toFixed(4)}s | keyFile=${(keyFile*180/Math.PI).toFixed(3)}deg keyPlay=${(keyPlay*180/Math.PI).toFixed(3)}deg | wristY=${(p1.R.t[1]*1000).toFixed(2)}mm | maxQuatDiff(lead0 vs lead1)=${maxQDiff.toFixed(3)}deg`);
}
"""
res = subprocess.run(['node', '--input-type=module', '-e', node_script], cwd=str(ROOT), capture_output=True, text=True)
print(res.stdout.strip())
if res.returncode != 0:
    print('NODE ERR:', res.stderr)
