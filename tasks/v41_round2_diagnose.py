"""Round 2 forensic diagnosis on Conan (40-48s), Liszt (24-30s), Schubert (160-166s) from existing v4-review takes.

Finds the exact worst 1-2 events per clip (song time, clip time, hand, finger, pitch, noteId, phase state,
and cross-model comparison for the SAME note/frame across v3.2, v4-soft, v4-classical, v4-bold).
"""
import json, os, runpy, sys
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SOLVER_DIR = ROOT / 'handoff-bundle' / 'hand-solver'
sys.path.insert(0, str(SOLVER_DIR))

T = runpy.run_path(str(ROOT / 'tasks/trial-finger-anatomy.py'))
from metrics import mesh_check
from travel_shape import measure_penetration
import motion_audit

V4_DIR = ROOT / 'external/runs/v4-review'
kb = T['Keyboard']()
hands = T['load_hands'](kb.layout, 'v8')[0]
ov = T['load_overlay'](hands)

NOTE_NAMES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B']
def pname(p): return f'{NOTE_NAMES[p % 12]}{p // 12 - 1}'

def note_phase_at(contacts, hand, t):
    active = []
    for c in contacts:
        if c['hand'] != hand: continue
        ph = c['phases']
        for name in ('approach', 'press', 'hold', 'release'):
            a, b = ph[name]
            if a <= t <= b:
                active.append(f"f{c['finger']}({c['keyId']}:{name})")
                break
    return active

def per_frame_pen(m, poses, hs, sch):
    """Per-frame worst key/hand/finger penetration (mm) AND which (side, part 0..5) caused max key pen."""
    from travel_shape import _collisions_batch_gpu, _build_mine_by_frame
    n = m['frameCount']
    dt, t0 = m['step'], m['t0']
    times = t0 + np.arange(n) * dt
    c_by_s = {s: [c for c in m['contacts'] if c['hand'] == s] for s in ('L', 'R')}
    mine = _build_mine_by_frame(c_by_s, ('L', 'R'), times, tight=True)
    res = _collisions_batch_gpu(hs, kb, sch, poses, np.arange(n, dtype=int), mine)
    # res[side] has shape (n, 6, 3): parts 0..4 = fingers 1..5, part 5 = palm/arm; cols 0=key, 1=hand, 2=finger
    kL = res['L'][:, :, 0] * 1000.0
    kR = res['R'][:, :, 0] * 1000.0
    kp_L = kL.max(axis=1); kp_R = kR.max(axis=1)
    kp = np.maximum(kp_L, kp_R)
    hp = np.maximum(res['L'][:, :, 1].max(axis=1), res['R'][:, :, 1].max(axis=1)) * 1000.0
    fp = np.maximum(res['L'][:, :, 2].max(axis=1), res['R'][:, :, 2].max(axis=1)) * 1000.0
    who = []
    part_names = ['f1', 'f2', 'f3', 'f4', 'f5', 'palm']
    for i in range(n):
        if kp_L[i] >= kp_R[i]:
            who.append(f"L.{part_names[int(np.argmax(kL[i]))]}")
        else:
            who.append(f"R.{part_names[int(np.argmax(kR[i]))]}")
    return kp, hp, fp, times, who

for clip in ('conan', 'liszt', 'schubert'):
    print(f'\n==================== {clip.upper()} ====================')
    ms = {t: json.loads((V4_DIR / f'{clip}-{t}.motion.json').read_text(encoding='utf-8'))
          for t in ('v3.2', 'v4-soft', 'v4-classical', 'v4-bold')}
    # Verify note/assignment invariance across all 4 existing takes
    for t in ('v4-soft', 'v4-classical', 'v4-bold'):
        inv = motion_audit.check_note_and_assignment_invariance(ms['v3.2'], ms[t])
        assert inv['ok'], f'Invariance fail {clip} {t}: {inv}'
    print(f"  [Invariance OK: {len(ms['v3.2']['notes'])} notes, identical ID/pitch/on/off/vel/pedals/assignments]")

    auds = {}
    pens = {}
    for tag, m in ms.items():
        sch = T['BakedSchedule'](m)
        hs = {s: T['HandSolver'](h, kb, sch, ov) for s, h in hands.items()}
        poses = {s: np.asarray(h['dofs'], float) for s, h in m['hands'].items()}
        auds[tag] = T['audit'](m, poses, hs, sch, kb, run_mesh=False)
        kp, hp, fp, times, who = per_frame_pen(m, poses, hs, sch)
        pens[tag] = (kp, hp, fp, times, who)

        # Print worst slip, worst gap, worst solver key pen, worst hand/finger pen
        wh = auds[tag]['worstHold']
        gaps = auds[tag]['strikeGapByNoteMm']
        wg_id = max(gaps, key=gaps.get)
        wg_asg = m['assignments'][wg_id]
        wg_n = next(x for x in m['notes'] if x['id'] == wg_id)
        fi_kp = int(np.argmax(kp))
        fi_hp = int(np.argmax(hp))
        fi_fp = int(np.argmax(fp))
        t_kp = times[fi_kp]
        print(f"  {tag:12s} | worstSlip={wh['mm']:.3f}mm ({wh['note']} {wh['hand']}f{wh['finger']} {pname(wh['pitch'])}@{wh['time']:.2f}s) "
              f"| worstGap={gaps[wg_id]:.3f}mm ({wg_id} {wg_asg['hand']}f{wg_asg['finger']} {pname(wg_n['pitch'])}@{wg_n['on']:.2f}s) "
              f"| maxKeyPen={kp[fi_kp]:.2f}mm({who[fi_kp]})@f{fi_kp}({t_kp:.2f}s,clip+{t_kp-m['t0']:.2f}s) >3mm={int((kp>3.0).sum())} "
              f"| maxHandPen={hp[fi_hp]:.2f} maxFingPen={fp[fi_fp]:.2f}")

    # Cross-model comparison on the worst V4-classical & V4-bold/soft hotspot frames!
    kp_c, _, _, times, _ = pens['v4-classical']
    kp_b, _, _, _, _ = pens['v4-bold']
    kp_s, _, _, _, _ = pens['v4-soft']
    hot_frames = sorted({int(np.argmax(kp_c)), int(np.argmax(kp_b)), int(np.argmax(kp_s))})
    print('  --- Hotspot frame deep dive (solver key proxy pen + active contacts + wrist_y/roll/wflex) ---')
    for fi in hot_frames:
        t = times[fi]
        print(f'    Frame {fi} (song t={t:.3f}s, clip +{t-ms["v3.2"]["t0"]:.3f}s):')
        print(f'      L phases: {note_phase_at(ms["v4-classical"]["contacts"], "L", t)}')
        print(f'      R phases: {note_phase_at(ms["v4-classical"]["contacts"], "R", t)}')
        for tag in ('v3.2', 'v4-soft', 'v4-classical', 'v4-bold'):
            m = ms[tag]
            dL = np.asarray(m['hands']['L']['dofs'])[fi]
            dR = np.asarray(m['hands']['R']['dofs'])[fi]
            print(f'      {tag:12s}: keyPen={pens[tag][0][fi]:5.2f}mm({pens[tag][4][fi]:6s}) | '
                  f'L(wy={dL[1]*1000:5.1f} roll={np.rad2deg(dL[5]):+5.1f} wf={np.rad2deg(dL[6]):+5.1f}) | '
                  f'R(wy={dR[1]*1000:5.1f} roll={np.rad2deg(dR[5]):+5.1f} wf={np.rad2deg(dR[6]):+5.1f})')

    # Cross-model comparison on worst slip & worst gap note IDs from V4-classical
    target_nids = sorted({
        auds['v4-classical']['worstHold']['note'],
        max(auds['v4-classical']['strikeGapByNoteMm'], key=auds['v4-classical']['strikeGapByNoteMm'].get),
        auds['v3.2']['worstHold']['note'],
    })
    print('  --- Same-note slip/gap comparison across models ---')
    for nid in target_nids:
        nobj = next(x for x in ms['v3.2']['notes'] if x['id'] == nid)
        asg = ms['v3.2']['assignments'][nid]
        row = []
        for tag in ('v3.2', 'v4-soft', 'v4-classical', 'v4-bold'):
            sl = auds[tag]['holdPeakByNoteMm'].get(nid, -1.0)
            gp = auds[tag]['strikeGapByNoteMm'].get(nid, -1.0)
            row.append(f'{tag}:slip={sl:.2f}/gap={gp:.2f}')
        print(f"    {nid} ({asg['hand']}f{asg['finger']} {pname(nobj['pitch'])} on={nobj['on']:.3f} dur={nobj['off']-nobj['on']:.3f}s v={nobj['velocity']:.2f}): " + ' | '.join(row))
