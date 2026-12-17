"""Synthetic articulation test suite covering 7 core piano techniques with real Rig V8 kinematics.

Default mode runs planning + pose fitting (refine=False) + Stage-2 shape_travel + guard_collisions +
absolute penetration audit so it stays fast enough for run-tests.ps1.
Pass --refine to run full GPU refinement + Stage-3 polish + mesh_check on every pattern.
"""
from __future__ import annotations

import argparse
import os
import runpy
import struct
import sys
import tempfile
from pathlib import Path

os.environ.setdefault('OWN_EVAL', '0')
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import numpy as np
import forearm_pass
import hand_expression
import motion_profile
import own_gen
import rest_pose
import travel_shape as ts
from calibrate import load_overlay
from keyboard import Keyboard
from prepare_baked import BakedSchedule, HandSolver
from rig import load_hands

PEN_KEYS = {'maxMm', 'p95Mm', 'p99Mm', 'framesGt0Mm', 'framesOver1Mm', 'framesOver2Mm', 'framesOver3Mm'}


def _vlq(n: int) -> bytes:
    buf = [n & 0x7F]
    while n >= 0x80:
        n >>= 7
        buf.append((n & 0x7F) | 0x80)
    return bytes(reversed(buf))


def _write_midi(path: Path, tracks_notes: list[tuple[str, list[tuple[int, float, float, int]]]], pedals=()) -> None:
    tps = 960.0
    tracks_bin = []
    for ti, (tname, nlist) in enumerate(tracks_notes):
        ch = 0 if 'right' in tname.lower() else (1 if 'left' in tname.lower() else ti % 16)
        hand_tag = 'R' if 'right' in tname.lower() else ('L' if 'left' in tname.lower() else None)
        evs: list[tuple[int, int, bytes]] = [(0, 0, b'\xff\x03' + _vlq(len(tname)) + tname.encode('ascii'))]
        if ti == 0:
            evs.append((0, 0, b'\xff\x51\x03\x07\xa1\x20'))  # 120 BPM
        for p, on, off, vel in nlist:
            tk0 = max(0, int(round(on * tps)))
            tk1 = max(tk0 + 10, int(round(off * tps)))
            if hand_tag:
                evs.append((tk0, 2, b'\xff\x01\x01' + hand_tag.encode('ascii')))
            evs.append((tk0, 3, bytes([0x90 | ch, int(p), max(1, min(127, int(vel)))])))
            evs.append((tk1, 0, bytes([0x80 | ch, int(p), 0])))
        for pt, pval in pedals:
            evs.append((max(0, int(round(pt * tps))), 1, bytes([0xB0 | ch, 64, max(0, min(127, int(pval)))])))
        evs.sort(key=lambda x: (x[0], x[1]))
        body = bytearray()
        prev = 0
        for tk, _, raw in evs:
            body.extend(_vlq(tk - prev))
            body.extend(raw)
            prev = tk
        body.extend(b'\x00\xff\x2f\x00')
        tracks_bin.append(b'MTrk' + struct.pack('>I', len(body)) + bytes(body))
    path.write_bytes(b'MThd' + struct.pack('>IHHH', 6, 1, len(tracks_bin), 480) + b''.join(tracks_bin))


def _patterns():
    # 1. Repeated notes (same key, 0.10 s gaps) on R thumb (Key56) and R middle (Key64).
    rep_r = [(56, 0.30 + i * 0.22, 0.42 + i * 0.22, 82) for i in range(4)] + \
            [(64, 1.35 + i * 0.22, 1.47 + i * 0.22, 78) for i in range(4)]
    # 2. Rapid trill (C5-D5, 10 notes, 0.08 s IOI).
    trill_r = [(72 if i % 2 == 0 else 74, 0.30 + i * 0.085, 0.37 + i * 0.085, 76) for i in range(10)]
    # 3. Octave tremolo (C4-C5, 8 notes, 0.095 s IOI).
    trem_r = [(60 if i % 2 == 0 else 72, 0.30 + i * 0.095, 0.385 + i * 0.095, 84) for i in range(8)]
    # 4. Thumb-under ascending C-major scale (C4..C5).
    scale_p = [60, 62, 64, 65, 67, 69, 71, 72]
    thumb_r = [(p, 0.30 + i * 0.18, 0.49 + i * 0.18, 80) for i, p in enumerate(scale_p)]
    # 5. Legato 5-note connected phrase (dry, 0.02 s overlap).
    leg_p = [60, 62, 64, 65, 67]
    leg_r = [(p, 0.30 + i * 0.34, 0.66 + i * 0.34, 72) for i, p in enumerate(leg_p)]
    # 6. Octave jump (C4+C5 -> C5+C6 -> C4+C5).
    oct_r = [
        (60, 0.30, 0.60, 90), (72, 0.30, 0.60, 90),
        (72, 0.85, 1.15, 92), (84, 0.85, 1.15, 92),
        (60, 1.40, 1.70, 90), (72, 1.40, 1.70, 90),
    ]
    # 7. Hand crossing (LH bass C3 -> crosses over RH holding C4+E4 to play G5 -> returns to C3).
    cross_l = [(48, 0.30, 0.70, 82), (79, 1.05, 1.45, 78), (48, 1.80, 2.20, 82)]
    cross_r = [(60, 0.35, 2.15, 68), (64, 0.35, 2.15, 68)]
    return [
        ('repeated_notes', [('Right Hand', rep_r)], 2.5, 8),
        ('trill', [('Right Hand', trill_r)], 1.6, 10),
        ('tremolo', [('Right Hand', trem_r)], 1.5, 8),
        ('thumb_under', [('Right Hand', thumb_r)], 2.1, 8),
        ('legato', [('Right Hand', leg_r)], 2.3, 5),
        ('octave_jump', [('Right Hand', oct_r)], 2.1, 6),
        ('hand_crossing', [('Right Hand', cross_r), ('Left Hand', cross_l)], 2.5, 5),
    ]


def run_suite(*, refine: bool = False) -> list[dict]:
    kb = Keyboard()
    hands = load_hands(kb.layout, 'v8')[0]
    overlay = load_overlay(hands)
    T = TW = RNC = None
    if refine:
        T = runpy.run_path(str(ROOT / 'tasks/trial-finger-anatomy.py'))
        TW = runpy.run_path(str(ROOT / 'tasks/travel-weight.py'))
        RNC = runpy.run_path(str(ROOT / 'tasks/refine-natural-contacts.py'))

    results = []
    with tempfile.TemporaryDirectory(prefix='keytyr_syn_') as td:
        for name, tracks, end_s, exp_notes in _patterns():
            mid = Path(td) / f'{name}.mid'
            _write_midi(mid, tracks)
            m, _, st = own_gen.generate(
                str(mid), f'_syn_{name}', start=0.0, end=end_s, refine=refine,
                anatomical=True, hold_lock=True, calm_arm=True, natural_hand=True,
                rig='v8', articulate=True, write_output=False,
            )
            assert st['notes'] == exp_notes, (name, st)
            assert st['unassigned'] == 0, (name, st)
            if name in ('repeated_notes', 'trill', 'legato', 'octave_jump'):
                assert st['fingeringWarnings'] == 0, (name, st)

            # Verify soundEnd fidelity against raw MIDI note offsets.
            raw_ends = sorted((p, round(off, 3)) for _, nl in tracks for p, _, off, _ in nl)
            out_ends = sorted((int(c['keyId'][3:]), round(float(m['soundEnd'][c['noteId']]), 3)) for c in m['contacts'])
            assert len(raw_ends) == len(out_ends), (name, len(raw_ends), len(out_ends))
            for (rp, re), (op, oe) in zip(raw_ends, out_ends):
                assert rp == op and abs(re - oe) <= 0.005, (name, (rp, re), (op, oe))

            sch = BakedSchedule(m)
            hs = {s: HandSolver(h, kb, sch, overlay) for s, h in hands.items()}
            poses = {s: np.asarray(h['dofs'], dtype=float).copy() for s, h in m['hands'].items()}
            before = {s: p.copy() for s, p in poses.items()}
            times = sch.times

            pen_pre = ts.measure_penetration(m, poses, hs, sch, kb, tight_mine=True)
            assert set(pen_pre['all']) == PEN_KEYS and set(pen_pre['key']) == PEN_KEYS
            ts.shape_travel(m, poses, hs, sch, kb)
            sch = hs['L'].s

            # In V3, Stage 2 must leave every press..hold anchor and short restrike gap untouched.
            if motion_profile.PLAY_V3:
                for s in ('L', 'R'):
                    cs_s = [c for c in m['contacts'] if c['hand'] == s]
                    w_lock = ts.contact_anchor_mask(cs_s, times, f=None) | ts.restrike_protection_mask(cs_s, times, f=None)
                    assert np.array_equal(poses[s][w_lock, :8], before[s][w_lock, :8]), (name, s, 'wrist lock violated')
                    for fg in range(1, 6):
                        f_lock = ts.contact_anchor_mask(cs_s, times, f=fg) | ts.restrike_protection_mask(cs_s, times, f=fg)
                        assert np.array_equal(poses[s][f_lock][:, ts.FINGER_COLS[fg - 1]], before[s][f_lock][:, ts.FINGER_COLS[fg - 1]]), (name, s, fg, 'finger lock violated')

            det = {}
            ts.guard_collisions(m, before, poses, hs, sch, kb, details=det)
            for s in ('L', 'R'):
                assert np.isfinite(poses[s]).all(), (name, s)
            pen_post = ts.measure_penetration(m, poses, hs, sch, kb, tight_mine=True)
            if refine:
                assert det['residualCollisionFrames'] == 0, (name, det)
            else:
                # Unrefined _fit_chunk takes can have deep baseline hand overlap before gpu_refine separates them;
                # verify Stage 2 + guard does not push peak absolute penetration above baseline beyond guard tolerance.
                assert pen_post['key']['maxMm'] <= max(pen_pre['key']['maxMm'] + 0.35, 1.55), (name, pen_pre, pen_post)
                assert pen_post['hand']['maxMm'] <= max(pen_pre['hand']['maxMm'] + 0.35, 0.55), (name, pen_pre, pen_post)

            # Technique-specific invariants.
            if name == 'trill':
                fingers_used = {c['finger'] for c in m['contacts']}
                assert len(fingers_used) >= 2, (name, fingers_used)
                seq_f = [c['finger'] for c in sorted(m['contacts'], key=lambda c: c['phases']['press'][0])]
                assert all(a != b for a, b in zip(seq_f, seq_f[1:])), (name, seq_f)
            elif name == 'tremolo':
                pairs = sorted((c['phases']['press'][0], int(c['keyId'][3:]), c['finger']) for c in m['contacts'])
                assert all(a[2] != b[2] for a, b in zip(pairs, pairs[1:])), (name, pairs)
            elif name == 'thumb_under':
                cs_r = sorted([c for c in m['contacts'] if c['hand'] == 'R'], key=lambda c: c['phases']['press'][0])
                assert all(a['finger'] != b['finger'] for a, b in zip(cs_r, cs_r[1:])), (name, [c['finger'] for c in cs_r])
                if refine:
                    assert pen_post['hand']['maxMm'] == 0.0, (name, pen_post['hand'])
            elif name == 'legato':
                # Dry legato notes must not have their physical holds cut short.
                for c in m['contacts']:
                    se = float(m['soundEnd'][c['noteId']])
                    assert c['phases']['hold'][1] >= se - 0.025, (name, c['noteId'], c['phases']['hold'][1], se)
            elif name == 'octave_jump':
                by_t = {}
                for c in m['contacts']:
                    by_t.setdefault(round(c['phases']['press'][0], 1), []).append((int(c['keyId'][3:]), c['finger']))
                assert len(by_t) == 3, (name, by_t)
                if motion_profile.PLAY_V2:
                    for grp in by_t.values():
                        assert [f for _, f in sorted(grp)] == [1, 5], (name, grp)
            elif name == 'hand_crossing':
                assert {c['hand'] for c in m['contacts']} == {'L', 'R'}
                g5 = [c for c in m['contacts'] if c['keyId'] == 'Key79']
                assert len(g5) == 1 and g5[0]['hand'] == 'L', (name, g5)
            elif name == 'repeated_notes' and motion_profile.PLAY_V3:
                masked = sum(
                    int(ts.restrike_protection_mask([c for c in m['contacts'] if c['hand'] == s], times, f=None).sum())
                    for s in ('L', 'R')
                )
                assert masked >= 30, (name, masked)

            row = {
                'name': name,
                'notes': st['notes'],
                'warnings': st['fingeringWarnings'],
                'penPreKeyMax': pen_pre['key']['maxMm'],
                'penPostKeyMax': pen_post['key']['maxMm'],
                'penPostHandMax': pen_post['hand']['maxMm'],
                'penPostOver1': pen_post['all']['framesOver1Mm'],
                'incColl': det['incrementalCollisionFrames'],
                'resColl': det['residualCollisionFrames'],
            }
            if refine:
                base = TW['_light_audit'](m, poses, hs, sch, kb)
                RNC['repair_large'](m, poses, hs, sch, kb, base)
                RNC['press_depth'](m, poses, hs, sch, kb)
                RNC['damp_held_sway'](m, poses, hs, sch, kb)
                if rest_pose.RESTPOSE:
                    rest_pose.apply_rest_pose(m, poses, hs)
                ulnar_pre_arm = max(float(np.rad2deg(poses['R'][:, 7]).max()), float(np.rad2deg(-poses['L'][:, 7]).max()))
                if forearm_pass.ARMANGLE:
                    forearm_pass.apply_forearm(m, poses, hs)
                hand_expression.apply_expression(m, poses, hs, sch, kb, None)
                aud = T['audit'](m, poses, hs, sch, kb, run_mesh=True)
                row.update({
                    'slip': round(float(aud['holdSlipMm'] or 0.0), 3),
                    'gap': round(float(aud['strikeGapMm'] or 0.0), 3),
                    'extKey': round(float(aud['externalKeyMm'] or 0.0), 3),
                    'ownKey': round(float(aud['ownKeyMm'] or 0.0), 3),
                    'caseMm': round(float(aud['caseMm'] or 0.0), 3),
                    'ulnarPreArm': round(ulnar_pre_arm, 2),
                    'ulnarMax': round(max(float(np.rad2deg(poses['R'][:, 7]).max()), float(np.rad2deg(-poses['L'][:, 7]).max())), 2),
                    'devMax': round(float(max(np.max(np.abs(np.rad2deg(poses[s][:, 7]))) for s in ('L', 'R'))), 2),
                })
                assert row['caseMm'] == 0.0, row
                assert row['devMax'] <= 20.05, row
                if motion_profile.ULNAR_CAP_V2:
                    assert row['ulnarMax'] <= max(19.05, ulnar_pre_arm + 0.05), row
                print('SYN_ROW', row, flush=True)
            results.append(row)
    return results


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--refine', action='store_true')
    args = ap.parse_args()
    rows = run_suite(refine=args.refine)
    if args.refine:
        for r in rows:
            print(r)
    print(f'synthetic articulation ok ({motion_profile.ENGINE}, refine={args.refine}, {len(rows)} patterns)')
