"""Note & Biomechanical Diagnostic Engine for Interactive Piano-Roll Studio UI.

Works cleanly under both .venv-audio (no torch/pygame needed) and .venv-gpu:
  - analyze_motion_file(motion_path): per-note & per-frame QA of baked 3D motion
  - analyze_raw_midi(midi_path, muted_ids, hand_overrides): pre-bake MIDI analysis
  - export_cleaned_midi(notes, pedals, muted_ids, hand_overrides): valid Type-1 .mid writer
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import importlib
import json
import os
from pathlib import Path
import sys
from threading import Lock
from typing import Any

import numpy as np
from scipy.spatial.distance import cdist

ROOT = Path(__file__).resolve().parents[1]
SOLVER_DIR = ROOT / 'handoff-bundle/hand-solver'

_MOD_LOCK = Lock()
_NAMES = ('C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B')
ADJ_MAX_ST = {
    (1, 2): 10, (2, 3): 6, (3, 4): 5, (4, 5): 6,
    (1, 3): 12, (2, 4): 8, (3, 5): 8, (1, 4): 14, (2, 5): 11, (1, 5): 15,
}
ADJ_MAX_WK = {
    (1, 2): 5.5, (1, 3): 6.5, (1, 4): 7.2, (1, 5): 8.3,
    (2, 3): 2.7, (2, 4): 4.2, (2, 5): 5.5, (3, 4): 2.5, (3, 5): 4.0, (4, 5): 2.5,
}
_CONFLICT_NAMES = ('prepare_baked', 'keyboard', 'rig', 'calibrate', 'solver', 'fingering', 'figures', 'common', 'hand_split', 'midi_loader', 'midi_note_plan', 'midi_io', 'hands', 'pianist', 'run')


def _th_en(value):
    """An issue text given as Thai only (str) or as (Thai, English)."""
    return (value, None) if isinstance(value, str) else (value[0], value[1])


def note_name(pitch: int) -> str:
    return f'{_NAMES[int(pitch) % 12]}{int(pitch) // 12 - 1}'


def _key_wk(pitch: int) -> float:
    _widx = {0: 0, 2: 1, 4: 2, 5: 3, 7: 4, 9: 5, 11: 6}
    _bpos = {1: 0.928, 3: 2.072, 6: 3.916, 8: 5.0, 10: 6.084}
    oct_ = pitch // 12 - 1
    pc = pitch % 12
    return oct_ * 7.0 + (_widx[pc] if pc in _widx else _bpos[pc])


@contextmanager
def _isolated_imports(target_dir: Path):
    """Import from target_dir without clashing with same-named modules already loaded from elsewhere."""
    with _MOD_LOCK:
        saved_mods = {k: sys.modules.pop(k) for k in list(sys.modules) if k in _CONFLICT_NAMES or k.split('.')[0] in _CONFLICT_NAMES}
        saved_path = list(sys.path)
        sys.path.insert(0, str(target_dir))
        try:
            yield
        finally:
            for k in list(sys.modules):
                if k in _CONFLICT_NAMES or k.split('.')[0] in _CONFLICT_NAMES:
                    sys.modules.pop(k, None)
            sys.modules.update(saved_mods)
            sys.path[:] = saved_path


def _choose_cut_note(notes_group: list[dict]) -> list[str]:
    """Pick the least musically essential note(s) from an awkward/wide chord (preserve melody top & bass bottom if 3+)."""
    if not notes_group:
        return []
    ordered = sorted(notes_group, key=lambda n: n['pitch'])
    if len(ordered) >= 3:
        # Interior filler note first (second lowest or second highest with lower velocity)
        mid = ordered[1:-1]
        pick = min(mid, key=lambda n: (n.get('velocity', 0.6), n['off'] - n['on']))
        return [pick['id']]
    if len(ordered) == 2:
        a, b = ordered
        if a.get('hand') == 'R':
            return [a['id']]   # keep top melody in RH
        return [b['id']]       # keep deep bass root in LH
    return [ordered[0]['id']]


def _melody_bass_ids(notes: list[dict], hands: dict[str, str], skip: set[str] = frozenset()) -> set[str]:
    """Top note of every right-hand onset and bottom note of every left-hand onset (a lone note is both): the melody and
    bass as struck. Auto-fix never cuts these. The old guard took the highest note still sounding, and transcribed MIDIs
    hold notes for seconds (pedal baked in), so Fujii lost 22 melody notes (D5 76.1 s, A4 90.9 s, E4 160.2 s) and Tattoo 73."""
    out: set[str] = set()
    for s, pick in (('R', max), ('L', min)):
        hs = sorted((n for n in notes if hands.get(n['id']) == s and n['id'] not in skip),
                    key=lambda n: n.get('musicalOn', n['on']))
        grp: list[dict] = []
        for n in hs + [None]:
            if grp and (n is None or n.get('musicalOn', n['on']) - grp[0].get('musicalOn', grp[0]['on']) > 0.04):
                top = pick(g['pitch'] for g in grp)
                out.update(g['id'] for g in grp if g['pitch'] == top)
                grp = []
            if n is not None:
                grp.append(n)
    return out


def _spare_melody_bass(notes: list[dict], issues: list[dict]) -> None:
    """Drop melody/bass notes from each issue's suggested cuts (the issue card and "cut all suggested")."""
    line = _melody_bass_ids([n for n in notes if not n.get('muted')], {n['id']: n.get('hand', 'R') for n in notes})
    for iss in issues:
        iss['autoCutNoteIds'] = [x for x in iss.get('autoCutNoteIds', ()) if x not in line]


def _build_optimization_plan(notes: list[dict], issues: list[dict]) -> dict[str, Any]:
    """Plan undoable hand swaps & minimal cuts for hard passages while strictly preserving RH melody & LH bass."""
    active = [n for n in notes if not n.get('muted')]
    by_id = {n['id']: n for n in active}
    sim_hands = {n['id']: n.get('hand', 'R') for n in active}
    sim_cuts: set[str] = set()
    sim_swaps: dict[str, str] = {}
    actions: list[dict[str, Any]] = []
    protected_skipped = 0

    def win_notes(t0: float, t1: float, hand_filter: str | None = None) -> list[dict]:
        lo, hi = t0 - 0.04, max(t1, t0) + 0.04
        out = []
        for n in active:
            if n['id'] in sim_cuts:
                continue
            if n['off'] >= lo and n['on'] <= hi:
                if hand_filter is None or sim_hands.get(n['id']) == hand_filter:
                    out.append(n)
        return out

    def protected_ids(t0: float, t1: float) -> set[str]:
        prot: set[str] = set()
        rh = win_notes(t0, t1, 'R')
        lh = win_notes(t0, t1, 'L')
        if rh:
            top_p = max(n['pitch'] for n in rh)
            prot.update(n['id'] for n in rh if n['pitch'] == top_p)
        if lh:
            bot_p = min(n['pitch'] for n in lh)
            prot.update(n['id'] for n in lh if n['pitch'] == bot_p)
        return prot

    def can_hand_take(cand: dict, target_hand: str, allow_uncross: bool = False) -> bool:
        other_hand = 'L' if target_hand == 'R' else 'R'
        t0, t1 = cand['on'], cand['off']
        peers = [n for n in win_notes(t0, t1, target_hand) if n['id'] != cand['id']]
        opp = [n for n in win_notes(t0, t1, other_hand) if n['id'] != cand['id']]
        # Guard finger capacity & anatomical span in target hand (<= 7.2 white keys comfort span)
        if len(peers) >= 4:
            return False
        pitches = [n['pitch'] for n in peers] + [cand['pitch']]
        if max(_key_wk(p) for p in pitches) - min(_key_wk(p) for p in pitches) > 7.2:
            return False
        # Avoid introducing a new L>R crossing unless already uncrossing
        if not allow_uncross and opp:
            if target_hand == 'L' and cand['pitch'] > min(n['pitch'] for n in opp) + 2:
                return False
            if target_hand == 'R' and cand['pitch'] < max(n['pitch'] for n in opp) - 2:
                return False
        # Also avoid >10.5 wk extreme leap from immediate neighbor in target_hand
        near_same = [n for n in active if n['id'] not in sim_cuts and n['id'] != cand['id']
                     and sim_hands.get(n['id']) == target_hand and abs(n['on'] - cand['on']) < 0.12]
        if any(abs(_key_wk(n['pitch']) - _key_wk(cand['pitch'])) > 10.5 for n in near_same):
            return False
        return True

    def record_swap(n: dict, to_h: str, code: str, reason: str) -> None:
        nid = n['id']
        from_h = sim_hands.get(nid, n.get('hand', 'R'))
        sim_hands[nid] = to_h
        sim_swaps[nid] = to_h
        actions.append({
            'type': 'swap',
            'noteId': nid,
            'noteName': n['noteName'],
            'pitch': int(n['pitch']),
            't': round(float(n['on']), 3),
            'fromHand': from_h,
            'toHand': to_h,
            'issueCode': code,
            'reasonTh': reason,
        })

    def record_cut(n: dict, code: str, reason: str) -> None:
        nid = n['id']
        sim_cuts.add(nid)
        actions.append({
            'type': 'cut',
            'noteId': nid,
            'noteName': n['noteName'],
            'pitch': int(n['pitch']),
            't': round(float(n['on']), 3),
            'fromHand': sim_hands.get(nid, n.get('hand', 'R')),
            'toHand': None,
            'issueCode': code,
            'reasonTh': reason,
        })

    for iss in issues:
        if iss.get('severity') != 'red':
            continue
        code = str(iss.get('code', ''))
        t0, t1 = float(iss['t']), float(iss['endT'])
        cands = [by_id[nid] for nid in iss.get('noteIds', ()) if nid in by_id and nid not in sim_cuts]
        if not cands:
            continue
        prot = protected_ids(t0, t1)

        # 1) Cross-hand / LR collision: prefer swapping L<->R back to uncrossed side before cutting
        if code in ('HAND_CROSS_COLLISION', 'LR_COLLISION'):
            rh_cands = sorted([n for n in cands if sim_hands.get(n['id']) == 'R'], key=lambda x: x['pitch'])
            lh_cands = sorted([n for n in cands if sim_hands.get(n['id']) == 'L'], key=lambda x: -x['pitch'])
            if rh_cands and lh_cands and lh_cands[0]['pitch'] > rh_cands[0]['pitch'] + 1:
                ln, rn = lh_cands[0], rh_cands[0]
                if ln['id'] not in prot and can_hand_take(ln, 'R', allow_uncross=True):
                    record_swap(ln, 'R', code, 'ย้ายโน้ตฝั่งสูงให้มือขวาช่วยรับ แก้แขนไขว้ทับกันโดยไม่ตัดเสียง')
                    continue
                if rn['id'] not in prot and can_hand_take(rn, 'L', allow_uncross=True):
                    record_swap(rn, 'L', code, 'ย้ายโน้ตฝั่งต่ำให้มือซ้ายช่วยรับ แก้แขนไขว้ทับกันโดยไม่ตัดเสียง')
                    continue

        # 2) Same-hand impossible span / clash / warp / leap / miss: try cross-hand assist swap first
        hand = iss.get('hand')
        if hand in ('L', 'R'):
            same_cands = sorted([n for n in cands if sim_hands.get(n['id']) == hand], key=lambda x: x['pitch'])
            if not same_cands:
                continue  # Already swapped/resolved by an earlier issue
            if code == 'UNREACHABLE_SPAN':
                span_wk = max(_key_wk(n['pitch']) for n in same_cands) - min(_key_wk(n['pitch']) for n in same_cands)
                if span_wk <= 8.2:
                    continue
            opp = 'R' if hand == 'L' else 'L'
            swap_order = [same_cands[-1]] if hand == 'L' else [same_cands[0]]
            if code in ('RAPID_LEAP', 'TELEPORT_WARP', 'SAME_FINGER_CLASH', 'SAME_FINGER_OVERLAP', 'NON_THUMB_CROSS'):
                swap_order = sorted([n for n in same_cands if n['id'] not in prot], key=lambda x: abs(x['on'] - t0)) or same_cands
            swapped = False
            for cand in swap_order:
                if cand['id'] in prot:
                    continue
                if can_hand_take(cand, opp):
                    record_swap(cand, opp, code, 'ย้ายโน้ตให้มืออีกข้างช่วยรับ (ไม่ต้องตัดเสียง)')
                    swapped = True
                    break
            if swapped:
                continue

        # 3) Fallback minimal cut strictly protecting RH highest melody & LH lowest bass
        win_all = win_notes(t0, t1)
        pc_counts: dict[int, int] = {}
        for wn in win_all:
            pc_counts[wn['pitch'] % 12] = pc_counts.get(wn['pitch'] % 12, 0) + 1

        line = _melody_bass_ids(active, sim_hands, sim_cuts)
        pool = [n for n in cands if n['id'] not in prot and n['id'] not in line]
        if not pool:
            protected_skipped += 1
            continue

        # Priority: (a) pitch-class octave doubling, (b) interior filler, (c) non-melody/non-bass lowest-priority note
        if len(cands) >= 3:
            ordered = sorted(cands, key=lambda x: x['pitch'])
            interior = {n['id'] for n in ordered[1:-1]}
        else:
            interior = set()

        def cut_rank(n: dict) -> tuple[int, float, float, int]:
            is_doubled = 0 if pc_counts.get(n['pitch'] % 12, 0) >= 2 else 1
            is_interior = 0 if n['id'] in interior else 1
            # For 2-note LH keep bottom bass (prefer cutting higher); for RH keep top melody (prefer cutting lower)
            h_now = sim_hands.get(n['id'], 'R')
            outer_bias = n['pitch'] if h_now == 'R' else -n['pitch']
            return (is_doubled, is_interior, float(n.get('velocity', 0.6)), outer_bias)

        pick = min(pool, key=cut_rank)
        is_dbl = pc_counts.get(pick['pitch'] % 12, 0) >= 2
        why = 'ตัดโน้ตซ้ำเสียง/ซ้ำคู่แปดด้านใน (คงเมโลดี้ขวาบนและเบสซ้ายล่างไว้)' if is_dbl else 'ตัดโน้ตเติมด้านในที่เกินช่วงมือ (คงเมโลดี้และเบสหลักไว้)'
        record_cut(pick, code, why)

    cut_ids = [a['noteId'] for a in actions if a['type'] == 'cut']
    n_sw, n_ct = len(sim_swaps), len(cut_ids)
    if n_sw or n_ct:
        msg = f'แนะนำสลับมือ {n_sw} โน้ต + ตัดโน้ตเกินช่วง {n_ct} โน้ต (รักษาโน้ตสูงสุดมือขวา & เบสต่ำสุดมือซ้ายไว้ครบ)'
    elif protected_skipped:
        msg = f'ไม่พบโน้ตที่ไม่กระทบเสียงหลัก ({protected_skipped} จุดเป็นเมโลดี้/เบสหลัก จึงคงไว้ไม่ตัดออก)'
    else:
        msg = 'โน้ตผ่านเกณฑ์ความสามารถในการเล่นครบ ไม่ต้องตัดหรือสลับมือ'
    return {
        'recommendedCuts': cut_ids,
        'recommendedSwaps': sim_swaps,
        'actions': actions,
        'protectedSkippedCount': int(protected_skipped),
        'preservedSummaryTh': msg,
    }


def analyze_motion_file(motion_path: Path) -> dict[str, Any]:
    """Full biomechanical + note-level diagnostic of a baked .motion.json (NumPy/SciPy only)."""
    m = json.loads(Path(motion_path).read_bytes())
    rig_rev = m.get('metadata', {}).get('rigRevision', 'blender-hands-v8')
    rig_ver = rig_rev.rsplit('-', 1)[1] if '-' in rig_rev else 'v8'

    with _isolated_imports(SOLVER_DIR):
        pb = importlib.import_module('prepare_baked')
        kb = pb.Keyboard()
        hands, *_ = pb.load_hands(kb.layout, rig_ver)
        ov = pb.load_overlay(hands)
        sch = pb.BakedSchedule(m)
        hs = {s: pb.HandSolver(hands[s], kb, sch, ov) for s in ('L', 'R')}

    poses = {s: np.array(m['hands'][s]['dofs'], float) for s in ('L', 'R') if s in m.get('hands', {})}
    dt = float(m['step'])
    t0 = float(m['t0'])
    nf = int(m['frameCount'])
    times = t0 + dt * np.arange(nf)
    dur = float(times[-1]) if nf else 0.0

    # Build note records merging audio notes, assignments, and contacts
    c_by_nid = {c['noteId']: c for c in m.get('contacts', [])}
    assign = m.get('assignments', {})
    shared_map = m.get('metadata', {}).get('midiScore', {}).get('sharedStrikes', {})

    notes = []
    for n in m.get('notes', []):
        nid = n['id']
        strike_id = shared_map.get(nid, nid)
        c = c_by_nid.get(strike_id) or c_by_nid.get(nid)
        asg = assign.get(strike_id) or assign.get(nid) or {}
        hand = (c['hand'] if c else None) or asg.get('hand') or ('L' if n['pitch'] < 60 else 'R')
        finger = int((c['finger'] if c else None) or asg.get('finger') or 0)
        ph = c['phases'] if c else None
        vel = float(n.get('velocity', 0.6))
        if vel > 1.0:
            vel /= 127.0
        notes.append({
            'id': nid,
            'strikeId': strike_id,
            'channel': n.get('channel', 0),
            'pitch': int(n['pitch']),
            'noteName': note_name(n['pitch']),
            'on': round(float(n['on']), 4),
            'off': round(float(n['off']), 4),
            'velocity': round(vel, 3),
            'hand': hand,
            'finger': finger,
            'press': round(float(ph['press'][0]) if ph else float(n['on']), 4),
            'release': round(float(ph['release'][1]) if ph else float(n['off']), 4),
            'holdStart': round(float(ph['hold'][0]) if ph else float(n['on']), 4),
            'holdEnd': round(float(ph['hold'][1]) if ph else float(n['off']), 4),
            'strikeGapMm': 0.0,
            'slipMm': 0.0,
            'severity': None,
            'issueIds': [],
        })
    notes.sort(key=lambda x: (x['on'], x['pitch']))
    note_by_strike = {}
    for nr in notes:
        note_by_strike.setdefault(nr['strikeId'], nr)

    def rest_top_y(pitch: int) -> float:
        ki = kb.index(pitch)
        _, o = kb.frame(ki, 0.0)
        return float(o[1] + kb.region_lo[ki, 1])

    issues: list[dict[str, Any]] = []
    issue_counter = 0

    def add_issue(severity: str, code: str, t: float, end_t: float, hand: str, note_ids: list[str],
                  pitches: list[int], title_th: str, detail_th: str, suggestion_th: str,
                  auto_cut: list[str] | None = None):
        nonlocal issue_counter
        issue_counter += 1
        iid = f'iss-{issue_counter:04d}'
        (title_th, title_en), (detail_th, detail_en), (suggestion_th, suggestion_en) = (
            _th_en(title_th), _th_en(detail_th), _th_en(suggestion_th))
        issues.append({
            'id': iid,
            'severity': severity,
            'code': code,
            't': round(float(t), 3),
            'endT': round(float(max(end_t, t + 0.05)), 3),
            'hand': hand,
            'noteIds': list(dict.fromkeys(note_ids)),
            'pitches': [int(p) for p in pitches],
            'titleTh': title_th,
            'detailTh': detail_th,
            'suggestionTh': suggestion_th,
            'titleEn': title_en, 'detailEn': detail_en, 'suggestionEn': suggestion_en,
            'autoCutNoteIds': list(dict.fromkeys(auto_cut if auto_cut is not None else [])),
        })
        return iid

    # 1. Per-note contact gap & hold slip + missed key / hold slip issues
    if 'L' in poses and 'R' in poses:
        for s in ('L', 'R'):
            h, sol = hands[s], hs[s]
            X = poses[s]
            for f in range(5):
                for e in sch.finger[s][f + 1]:
                    i_on = int(np.clip(round((e['on'] - t0) / dt), 0, nf - 1))
                    i0 = int(np.clip(np.searchsorted(times, e['on']), 0, nf - 1))
                    i1 = int(np.clip(np.searchsorted(times, e['off'], side='right'), i0 + 1, nf))
                    k_idx = e['key']
                    # Check gap across the first few hold frames and strike frame
                    best_gap = 1e9
                    anchor_v = None
                    anchor_pt = None
                    for fi in range(i0, min(i1, i0 + 3)):
                        R, o = kb.frame(k_idx, sch.key_angle(k_idx, times[fi]))
                        fk = h.fk(X[fi])
                        cloud = (fk['p'][f, 2] + sol.tips[f] @ fk['R'][f, 2].T - o) @ R
                        gap_mm = 1000.0 * min(
                            float(np.linalg.norm(cloud - np.clip(cloud, lo[k_idx], hi[k_idx]), axis=1).min())
                            for lo, hi in ((kb.region_lo, kb.region_hi), (kb.region2_lo, kb.region2_hi))
                        )
                        if gap_mm < best_gap:
                            best_gap = gap_mm
                        if fi == i0:
                            anchor_v = int(cloud[:, 1].argmin())
                            anchor_pt = cloud[anchor_v][[0, 2]]
                    max_slip = 0.0
                    if anchor_pt is not None and i1 > i0 + 1:
                        for fi in range(i0 + 1, i1, max(1, (i1 - i0) // 24)):
                            R, o = kb.frame(k_idx, sch.key_angle(k_idx, times[fi]))
                            fk = h.fk(X[fi])
                            pt = ((fk['p'][f, 2] + sol.tips[f] @ fk['R'][f, 2].T - o) @ R)[anchor_v, [0, 2]]
                            max_slip = max(max_slip, float(np.linalg.norm(pt - anchor_pt)) * 1000.0)
                    nr = note_by_strike.get(e['id'])
                    if nr:
                        nr['strikeGapMm'] = round(best_gap if best_gap < 1e8 else 0.0, 2)
                        nr['slipMm'] = round(max_slip, 2)
                        if nr['strikeGapMm'] > 2.2:
                            add_issue(
                                'red', 'MISSED_KEY', nr['on'], nr['off'], s, [nr['id']], [nr['pitch']],
                                (f"{s}{f+1} กดไม่ถึงก้นคีย์ {nr['noteName']} ({nr['strikeGapMm']:.1f} mm)",
                                 f"{s}{f+1} does not reach the bottom of {nr['noteName']} ({nr['strikeGapMm']:.1f} mm)"),
                                (f"ปลายนิ้วอยู่ห่างเป้าคีย์ {nr['strikeGapMm']:.1f} mm (อาจเพราะคอร์ดกางเกินหรือมือเอื้อมไม่ทัน)",
                                 f"The fingertip stops {nr['strikeGapMm']:.1f} mm from the key (chord too wide, or the hand arrives late)"),
                                (f"ลองตัด {nr['noteName']} ออก หรือย้ายไปให้อีกมือช่วยกด",
                                 f"Cut {nr['noteName']}, or move it to the other hand"),
                                [nr['id']],
                            )
                        elif nr['slipMm'] > 2.8:
                            add_issue(
                                'amber', 'HOLD_SLIP', nr['on'], nr['off'], s, [nr['id']], [nr['pitch']],
                                (f"{s}{f+1} ลื่นบนคีย์ {nr['noteName']} ({nr['slipMm']:.1f} mm)",
                                 f"{s}{f+1} slides on {nr['noteName']} ({nr['slipMm']:.1f} mm)"),
                                (f"ขณะกดค้าง ปลายนิ้วไถล {nr['slipMm']:.1f} mm เพื่อเตรียมเอื้อมไปโน้ตถัดไป",
                                 f"While holding, the fingertip slides {nr['slipMm']:.1f} mm to reach the next note"),
                                (f"ดูช่วง {nr['on']:.2f}s ที่ 0.25× หรือสลับนิ้ว/ตัดโน้ตพ่วง",
                                 f"Check {nr['on']:.2f}s at 0.25× speed, or change the finger or cut the extra note"),
                                [],
                            )

    # 2. Same-finger overlaps, no-lift drags, warps, extreme stretch, non-thumb crossings
    cs_all = sorted(m.get('contacts', []), key=lambda c: (c['phases']['hold'][0], int(c['keyId'][3:])))
    for s in ('L', 'R'):
        sgn = -1 if s == 'L' else 1
        cs = [c for c in cs_all if c['hand'] == s]
        by_f = {f: [] for f in range(1, 6)}
        for c in cs:
            by_f[c['finger']].append(c)

        for f, fl in by_f.items():
            for a, b in zip(fl, fl[1:]):
                ka, kb_id = int(a['keyId'][3:]), int(b['keyId'][3:])
                if ka == kb_id:
                    continue
                ah0, ah1 = a['phases']['hold']
                bh0, bh1 = b['phases']['hold']
                na, nb_n = note_by_strike.get(a['noteId']), note_by_strike.get(b['noteId'])
                nids = [x['id'] for x in (na, nb_n) if x]
                if ah1 > bh0 + 1e-4:
                    cut = [nb_n['id']] if nb_n else []
                    add_issue(
                        'red', 'SAME_FINGER_OVERLAP', bh0, ah1, s, nids, [ka, kb_id],
                        (f"{s}{f} กดซ้อน 2 คีย์พร้อมกัน ({note_name(ka)} + {note_name(kb_id)})",
                         f"{s}{f} holds two keys at once ({note_name(ka)} + {note_name(kb_id)})"),
                        (f"นิ้วเดิมยังไม่ปล่อย {note_name(ka)} แต่ต้องกด {note_name(kb_id)} ซ้อน {(ah1-bh0)*1000:.0f} ms",
                         f"The finger still holds {note_name(ka)} when it must press {note_name(kb_id)} ({(ah1-bh0)*1000:.0f} ms overlap)"),
                        ("สลับมืออีกข้างช่วยกด 1 ตัว หรือตัดโน้ตใดโน้ตหนึ่งออก",
                         "Give one note to the other hand, or cut one of them"),
                        cut,
                    )
                    continue
                gap = bh0 - ah1
                dk = abs(kb_id - ka)
                if (gap < 0.04 and dk >= 2) or (gap < 0.08 and dk >= 5):
                    cut = [nb_n['id']] if nb_n else []
                    add_issue(
                        'red', 'TELEPORT_WARP', ah1, bh0 + 0.1, s, nids, [ka, kb_id],
                        (f"{s}{f} วาร์ปข้าม {dk} คีย์ใน {gap*1000:.0f} ms",
                         f"{s}{f} jumps {dk} keys in {gap*1000:.0f} ms"),
                        (f"นิ้ว {f} กระโดดจาก {note_name(ka)} ไป {note_name(kb_id)} เร็วเกินธรรมชาติ",
                         f"Finger {f} leaps from {note_name(ka)} to {note_name(kb_id)} faster than a hand can"),
                        ("เปลี่ยนมืออีกข้างรับ หรือตัดโน้ตกระโดดนี้",
                         "Let the other hand take it, or cut the jumping note"),
                        cut,
                    )
                elif gap < 0.40 and s in poses and s in hs:
                    i0 = max(0, int(round((ah1 - t0) / dt)))
                    i1 = min(nf - 1, int(round((bh0 - t0) / dt)))
                    if i1 >= i0:
                        ref_y = max(rest_top_y(ka), rest_top_y(kb_id))
                        max_clear = -1e9
                        for fi in range(i0, i1 + 1):
                            fk = hands[s].fk(poses[s][fi])
                            tip_y = (fk['p'][f - 1, 2] + hs[s].tips[f - 1] @ fk['R'][f - 1, 2].T)[:, 1].min()
                            max_clear = max(max_clear, float(tip_y - ref_y) * 1000.0)
                        if max_clear < 1.5:
                            add_issue(
                                'amber', 'NO_LIFT_DRAG', ah1, bh0 + 0.08, s, nids, [ka, kb_id],
                                (f"{s}{f} ลากไม่ยกนิ้ว ({note_name(ka)} → {note_name(kb_id)})",
                                 f"{s}{f} drags without lifting ({note_name(ka)} → {note_name(kb_id)})"),
                                (f"ระยะยกนิ้วระหว่างเปลี่ยนคีย์ {max_clear:.2f} mm (ต่ำกว่า 1.5 mm)",
                                 f"The finger lifts only {max_clear:.2f} mm between keys (under 1.5 mm)"),
                                ("ดูช้าๆ 0.25× หรือสลับมือช่วยถ้าระยะกระชั้น",
                                 "Check it at 0.25× speed, or let the other hand help if the notes are close"),
                                [],
                            )

        # Simultaneous / held stretch & non-thumb crossing
        seen_pairs = set()
        for i, a in enumerate(cs):
            ah0, ah1 = a['phases']['hold']
            ka, fa = int(a['keyId'][3:]), a['finger']
            for b in cs[i + 1:]:
                bh0, bh1 = b['phases']['hold']
                if bh0 > ah1 - 0.005:
                    break
                kb_id, fb = int(b['keyId'][3:]), b['finger']
                if fa == fb or ka == kb_id:
                    continue
                na, nb_n = note_by_strike.get(a['noteId']), note_by_strike.get(b['noteId'])
                cand = [x for x in (na, nb_n) if x]
                nids = [x['id'] for x in cand]
                if (fa < fb) != (sgn * ka < sgn * kb_id) and 1 not in (fa, fb):
                    key_p = ('cross', round(bh0, 2), ka, kb_id)
                    if key_p not in seen_pairs:
                        seen_pairs.add(key_p)
                        add_issue(
                            'red', 'NON_THUMB_CROSS', bh0, min(ah1, bh1), s, nids, [ka, kb_id],
                            (f"นิ้วมือ {s} ไขว้ทับกันผิดธรรมชาติ ({fa}@{note_name(ka)} / {fb}@{note_name(kb_id)})",
                             f"{s} fingers cross unnaturally ({fa}@{note_name(ka)} / {fb}@{note_name(kb_id)})"),
                            ("นิ้วที่ไม่ใช่นิ้วโป้งไขว้ทับข้ามกันขณะกดค้าง",
                             "Two non-thumb fingers cross over each other while holding"),
                            ("ย้ายโน้ตฝั่งในไปให้อีกมือช่วย หรือตัดโน้ตเติมคอร์ดออก",
                             "Move the inner note to the other hand, or cut a filler note of the chord"),
                            _choose_cut_note(cand),
                        )
                lo_f, hi_f = (fa, fb) if fa < fb else (fb, fa)
                st = abs(kb_id - ka)
                wk = abs(_key_wk(kb_id) - _key_wk(ka))
                if st > ADJ_MAX_ST[(lo_f, hi_f)] or wk > ADJ_MAX_WK[(lo_f, hi_f)] + 0.6:
                    key_p = ('stretch', round(bh0, 2), min(ka, kb_id), max(ka, kb_id))
                    if key_p not in seen_pairs:
                        seen_pairs.add(key_p)
                        # Grab all simultaneous notes in same hand around bh0
                        grp = [x for x in notes if x['hand'] == s and x['on'] <= bh0 + 0.04 and x['off'] >= bh0 + 0.01]
                        add_issue(
                            'red', 'UNREACHABLE_SPAN', bh0, min(ah1, bh1), s, [x['id'] for x in grp] or nids,
                            [x['pitch'] for x in grp] or [ka, kb_id],
                            (f"มือ {s} กางนิ้ว {lo_f}–{hi_f} เกินช่วง ({wk:.1f} คีย์ขาว, {note_name(min(ka,kb_id))}–{note_name(max(ka,kb_id))})",
                             f"{s} fingers {lo_f}–{hi_f} stretch too far ({wk:.1f} white keys, {note_name(min(ka,kb_id))}–{note_name(max(ka,kb_id))})"),
                            (f"ระยะเอื้อม {st} ครึ่งเสียง ({wk:.1f} คีย์ขาว) เกินลิมิตกายภาพนิ้ว ({ADJ_MAX_WK[(lo_f,hi_f)]:.1f} คีย์ขาว)",
                             f"A reach of {st} semitones ({wk:.1f} white keys) is past what these fingers can span ({ADJ_MAX_WK[(lo_f,hi_f)]:.1f})"),
                            ("แนะนำตัดโน้ตเติมด้านในของคอร์ด หรือส่งอีกโน้ตให้มืออีกข้างช่วย",
                             "Cut an inner filler note, or give one note to the other hand"),
                            _choose_cut_note(grp or cand),
                        )

    # 3. Kinematic jumps, L-R collision & Forearm tilt check (NumPy only!)
    if 'L' in poses and 'R' in poses and nf >= 2:
        for s in ('L', 'R'):
            X = poses[s]
            dw = np.linalg.norm(np.diff(X[:, :3], axis=0), axis=1) * 1000.0
            # Group wrist jumps > 22 mm/frame into episodes separated by >= 0.4s
            last_wt = -10.0
            for idx in np.flatnonzero(dw > 22.0):
                tf = float(times[idx + 1])
                if tf - last_wt < 0.4:
                    continue
                last_wt = tf
                near = [nr for nr in notes if nr['hand'] == s and abs(nr['on'] - tf) < 0.12]
                add_issue(
                    'red', 'WRIST_JUMP', tf, tf + 0.1, s, [x['id'] for x in near], [x['pitch'] for x in near],
                    (f"ข้อมือ {s} วาร์ป {dw[idx]:.1f} mm/เฟรม",
                     f"{s} wrist jumps {dw[idx]:.1f} mm per frame"),
                    (f"ข้อมือเคลื่อนที่เร็วผิดปกติ {dw[idx]:.1f} mm ใน 1 เฟรม ({tf:.2f}s) มักเกิดจากคอร์ดไกลต่อเนื่องกัน",
                     f"The wrist moves {dw[idx]:.1f} mm in one frame at {tf:.2f}s, usually from far-apart chords in a row"),
                    ("ตัดโน้ตปลายทางที่กระโดดไกล หรือสลับมือช่วยเล่น",
                     "Cut the far target note, or let the other hand play it"),
                    _choose_cut_note(near),
                )

        # Fast L-R proximity + forearm tilt on strided frames (~60Hz / 2 = 30Hz; all close frames for LR)
        lr_close = (poses['R'][:, 0] - poses['L'][:, 0]) < 0.23
        lr_hits = []
        for fi in np.flatnonzero(lr_close):
            _, _, _, sL = hs['L'].geometry(poses['L'][fi])
            _, _, _, sR = hs['R'].geometry(poses['R'][fi])
            d = cdist(sL, sR) - hs['L'].sph_r[:, None] - hs['R'].sph_r[None, :]
            pen = float((-d).max() * 1000.0)
            if pen > 2.5:
                lr_hits.append((float(times[fi]), pen))
        lr_eps = []
        for tf, v in lr_hits:
            if not lr_eps or tf - lr_eps[-1]['end'] > 0.45:
                lr_eps.append({'start': tf, 'end': tf, 'peakMm': v, 'atT': tf})
            else:
                lr_eps[-1]['end'] = tf
                if v > lr_eps[-1]['peakMm']:
                    lr_eps[-1]['peakMm'], lr_eps[-1]['atT'] = v, tf
        for ep in lr_eps:
            tmid = ep['atT']
            active = [nr for nr in notes if nr['on'] - 0.05 <= tmid <= nr['off'] + 0.05]
            r_in_l = [nr for nr in active if nr['hand'] == 'R']
            l_in_r = [nr for nr in active if nr['hand'] == 'L']
            cand = sorted(r_in_l, key=lambda x: x['pitch'])[:1] or sorted(l_in_r, key=lambda x: -x['pitch'])[:1]
            add_issue(
                'red', 'LR_COLLISION', ep['start'], ep['end'], 'LR', [x['id'] for x in active],
                [x['pitch'] for x in active],
                (f"มือซ้าย–ขวาชน/ทะลุกัน ({ep['peakMm']:.1f} mm @ {tmid:.2f}s)",
                 f"Left and right hands collide ({ep['peakMm']:.1f} mm at {tmid:.2f}s)"),
                (f"มือทั้งสองข้างซ้อนทับกันช่วง {ep['start']:.2f}–{ep['end']:.2f}s ลึกสุด {ep['peakMm']:.1f} mm",
                 f"The hands overlap from {ep['start']:.2f} to {ep['end']:.2f}s, up to {ep['peakMm']:.1f} mm deep"),
                ("สลับมือโน้ตที่ไขว้ทับกัน หรือตัดโน้ตประสานที่ชนออก",
                 "Swap hands on the crossing notes, or cut the colliding harmony note"),
                [x['id'] for x in cand],
            )

        # Forearm tilt episodes on strided frames (30 Hz)
        step_fi = 2 if dt < 0.02 else 1
        for s in ('L', 'R'):
            h = hands[s]
            bad_runs = []
            for fi in range(0, nf, step_fi):
                x = poses[s][fi]
                wx_mm = float(x[0]) * 1000.0
                fk = h.fk(x)
                v_fa = fk['wrist_p'] - fk['forearm_p']
                fa_deg = float(np.degrees(np.arctan2(v_fa[0], max(1e-4, -v_fa[2]))))
                wrong = (s == 'R' and wx_mm < -35.0 and fa_deg > 4.0) or (s == 'L' and wx_mm > 35.0 and fa_deg < -4.0)
                if wrong:
                    tf = float(times[fi])
                    if not bad_runs or tf - bad_runs[-1][1] > 0.15:
                        bad_runs.append([tf, tf, abs(fa_deg)])
                    else:
                        bad_runs[-1][1] = tf
                        bad_runs[-1][2] = max(bad_runs[-1][2], abs(fa_deg))
            for a_t, b_t, pk_deg in bad_runs:
                if b_t - a_t >= 0.25:
                    active = [nr for nr in notes if nr['hand'] == s and nr['on'] - 0.05 <= b_t and nr['off'] + 0.05 >= a_t]
                    dir_th = 'ซ้าย' if s == 'R' else 'ขวา'
                    opp_th = 'ขวา' if s == 'R' else 'ซ้าย'
                    add_issue(
                        'amber', 'FOREARM_TWIST', a_t, b_t, s, [x['id'] for x in active],
                        [x['pitch'] for x in active],
                        (f"มุมแขนมือ {s} เอียงผิดฝั่ง ({pk_deg:.0f}° ไปทาง{opp_th})",
                         f"{s} forearm leans the wrong way ({pk_deg:.0f}° to the {'right' if s == 'R' else 'left'})"),
                        (f"มือ {s} เล่นฝั่ง{dir_th} ({a_t:.2f}–{b_t:.2f}s) แต่องศาแขนชี้ไปทาง{opp_th}",
                         f"{s} plays on the {'left' if s == 'R' else 'right'} ({a_t:.2f}–{b_t:.2f}s) but the forearm points {'right' if s == 'R' else 'left'}"),
                        ("ลองสลับโน้ตช่วงนี้ให้อีกมือ หรือกด Re-bake ด้วยเอนจินล่าสุด",
                         "Move these notes to the other hand, or rebuild the hands with the latest engine"),
                        [],
                    )

    # Link issues back to notes (red overrides amber)
    iss_map = {x['id']: x for x in issues}
    for iss in issues:
        for nid in iss['noteIds']:
            for nr in notes:
                if nr['id'] == nid:
                    nr['issueIds'].append(iss['id'])
                    if iss['severity'] == 'red' or nr['severity'] is None:
                        nr['severity'] = iss['severity']
    issues.sort(key=lambda x: (x['t'], 0 if x['severity'] == 'red' else 1))
    _spare_melody_bass(notes, issues)

    return {
        'sourceType': 'motion',
        'name': Path(motion_path).stem.replace('.motion', ''),
        'duration': round(dur, 3),
        't0': round(t0, 3),
        'notes': notes,
        'pedals': m.get('pedals', []),
        'bars': m.get('bars', []),
        'issues': issues,
        'optimizationPlan': _build_optimization_plan(notes, issues),
        'summary': {
            'noteCount': len(notes),
            'redCount': sum(1 for x in issues if x['severity'] == 'red'),
            'amberCount': sum(1 for x in issues if x['severity'] == 'amber'),
            'flaggedNoteCount': sum(1 for n in notes if n['severity'] is not None),
        },
    }


def analyze_raw_midi(midi_path: Path, muted_ids: set[str] | None = None,
                     hand_overrides: dict[str, str] | None = None) -> dict[str, Any]:
    """Check the planned contacts and retain score times for MIDI export."""
    os.environ.setdefault('NATURAL_HAND_PLAN_MODE', 'both')
    muted = set(muted_ids or ())
    overrides = {str(k): v for k, v in (hand_overrides or {}).items() if v in ('L', 'R')}

    with _isolated_imports(SOLVER_DIR):
        midi_io = importlib.import_module('midi_io')
        planner = importlib.import_module('midi_note_plan')
        raw_notes, pedals_raw, _info = midi_io.read_midi(str(midi_path))
        base_notes = midi_io.piano_strikes(raw_notes)
        for n in base_notes:
            n['pitch'] = midi_io.piano_pitch(n['pitch'])
        score = midi_io.trim_restrikes(n for n in base_notes if n['id'] not in muted)
        ends = {n['id']: n['off'] for n in score}
        active_ids = [n['id'] for n in score]
        score_for_plan = [
            dict(n, lockedHand=overrides[n['id']], handLockSource='explicit') if n['id'] in overrides else dict(n)
            for n in score
        ]
        plan_advisories: list[dict[str, Any]] = []
        kept = planner.source_notes(score_for_plan, advisories=plan_advisories)
        rolls = []
        baked_sustain = planner.detect_baked_sustain(kept, pedals_raw)
        planned = planner.finger_notes(kept, rolled_groups=rolls, advisories=plan_advisories, baked_sustain=baked_sustain)[0] if kept else []
        assign = dict(zip(active_ids, planned))

    notes_out = []
    for n in base_notes:
        nid = n['id']
        a = assign.get(nid)
        hand = a['hand'] if a else (overrides.get(nid) or n.get('lockedHand') or ('L' if n['pitch'] < 60 else 'R'))
        notes_out.append({
            'id': nid,
            'strikeId': nid,
            'channel': n['channel'],
            'pitch': int(n['pitch']),
            'noteName': note_name(n['pitch']),
            'on': round(float(n['on']), 4),
            'off': round(ends.get(nid, n['off']), 4),
            'sourceOff': round(n['off'], 4),
            'soundEnd': round(float(a['soundEnd'] if a else n['off']), 4),
            'velocity': round(float(n['velocity']), 3),
            'hand': hand,
            'finger': int((a or {}).get('finger') or 0),
            'press': round(a['press'] if a else n['on'], 4),
            'release': round(a['release'] if a else n['off'], 4),
            'muted': a is None,
            'severity': None,
            'issueIds': [],
        })

    active = [n for n in notes_out if not n['muted']]
    issues: list[dict[str, Any]] = []
    issue_counter = 0

    def add_issue(severity: str, code: str, t: float, end_t: float, hand: str, note_ids: list[str],
                  pitches: list[int], title_th: str, detail_th: str, suggestion_th: str, auto_cut: list[str]):
        nonlocal issue_counter
        issue_counter += 1
        (title_th, title_en), (detail_th, detail_en), (suggestion_th, suggestion_en) = (
            _th_en(title_th), _th_en(detail_th), _th_en(suggestion_th))
        issues.append({
            'id': f'iss-{issue_counter:04d}',
            'severity': severity,
            'code': code,
            't': round(float(t), 3),
            'endT': round(float(max(end_t, t + 0.05)), 3),
            'hand': hand,
            'noteIds': list(dict.fromkeys(note_ids)),
            'pitches': [int(p) for p in pitches],
            'titleTh': title_th,
            'detailTh': detail_th,
            'suggestionTh': suggestion_th,
            'titleEn': title_en, 'detailEn': detail_en, 'suggestionEn': suggestion_en,
            'autoCutNoteIds': list(dict.fromkeys(auto_cut)),
        })

    for group in rolls:
        ids = [active_ids[i] for i in group]
        presses = [planned[i]['press'] for i in group]
        delay_ms = round((max(presses) - min(presses)) * 1000)
        add_issue('amber', 'PLANNED_ROLL', min(presses), max(presses), planned[group[0]]['hand'],
                  ids, [planned[i]['pitch'] for i in group], ('คอร์ดนี้จะเล่นไล่จากต่ำไปสูง', 'This chord is rolled from low to high'),
                  (f'เวลาจากคีย์แรกถึงคีย์สุดท้าย {delay_ms} มิลลิวินาที', f'{delay_ms} ms from the first key to the last'),
                  ('ฟังเทียบกับคอร์ดต้นฉบับ หรือเลือกสลับมือ', 'Compare with the original chord, or swap a hand'), [])

    for adv in plan_advisories:
        if adv.get('code') != 'LOCKED_HAND_WIDE_CHORD':
            continue
        matched = [n for n in active if n['hand'] == adv['hand'] and abs(n['on'] - adv['t']) <= 0.04]
        add_issue(
            'amber', 'LOCKED_HAND_SHARE_SUGGESTION', adv['t'], adv['t'] + 0.05, adv['hand'],
            [n['id'] for n in matched],
            sorted({n['pitch'] for n in matched}) or [adv['pitch']],
            (f"มือ {adv['hand']} ที่ล็อกไว้จับกว้างเกินช่วงมือ ({note_name(adv['pitch'])})",
             f"Locked {adv['hand']} hand stretches too wide ({note_name(adv['pitch'])})"),
            (f"คอร์ดกว้าง {adv['span']} ครึ่งเสียง ({adv['count']} โน้ต) — ระบบเคารพการล็อกมือ {adv['hand']} จึงไม่ย้ายโน้ตให้อัตโนมัติ",
             f"The chord spans {adv['span']} semitones ({adv['count']} notes); {adv['hand']} is locked, so no note is moved automatically"),
            (f"ทางเลือก: ย้ายโน้ต {note_name(adv['pitch'])} ไปมือ {adv['suggestedHand']} หรือเล่นแบบกลิ้ง",
             f"Move {note_name(adv['pitch'])} to the {adv['suggestedHand']} hand, or play it rolled"),
            [],
        )

    # Score issues against the planned physical contacts; export still uses the musical on/off times.
    physical = sorted((dict(n, on=n['press'], off=n['release'], musicalOn=n['on']) for n in active), key=lambda n: (n['on'], n['pitch']))
    # Chord & transition checks per hand
    for s in ('L', 'R'):
        hs_notes = [n for n in physical if n['hand'] == s]
        # Cluster simultaneous groups (<= 35ms) + held notes
        seen_span = set()
        for i, a in enumerate(hs_notes):
            grp = [a]
            for b in hs_notes[i + 1:]:
                if b['on'] - a['on'] <= 0.035:
                    grp.append(b)
                else:
                    break
            # Also gather currently held notes from earlier
            held = [h for h in hs_notes[:i] if h['off'] > a['on'] + 0.04 and all(g['pitch'] != h['pitch'] for g in grp)]
            active_now = sorted(grp + held, key=lambda x: x['pitch'])
            if len(active_now) >= 2:
                lo_p, hi_p = active_now[0]['pitch'], active_now[-1]['pitch']
                span_wk = _key_wk(hi_p) - _key_wk(lo_p)
                st_span = hi_p - lo_p
                k_tag = (s, round(a['on'], 2), lo_p, hi_p)
                if k_tag not in seen_span and (span_wk > 8.2 or st_span > 15 or len(active_now) > 4):
                    seen_span.add(k_tag)
                    if span_wk > 9.3 or st_span > 17 or len(active_now) > 5:
                        add_issue(
                            'red', 'UNREACHABLE_SPAN', a['on'], max(x['off'] for x in grp), s,
                            [x['id'] for x in active_now], [x['pitch'] for x in active_now],
                            (f"มือ {s} กดไม่ถึง ({note_name(lo_p)}–{note_name(hi_p)}, {span_wk:.1f} คีย์ขาว)",
                             f"{s} cannot reach ({note_name(lo_p)}–{note_name(hi_p)}, {span_wk:.1f} white keys)"),
                            (f"ต้องจับพร้อมกัน {len(active_now)} โน้ต ระยะห่าง {st_span} ครึ่งเสียง เกินช่วงมือมนุษย์ (~10 คู่เสียง)",
                             f"{len(active_now)} notes at once across {st_span} semitones, wider than a human hand (about a tenth)"),
                            ("ตัดโน้ตเติมตรงกลางออก หรือสลับโน้ตข้างเคียงให้อีกมือช่วย",
                             "Cut a middle filler note, or give a nearby note to the other hand"),
                            _choose_cut_note(active_now),
                        )
                    else:
                        add_issue(
                            'amber', 'ROLLED_CHORD', a['on'], max(x['off'] for x in grp), s,
                            [x['id'] for x in active_now], [x['pitch'] for x in active_now],
                            (f"มือ {s} คอร์ดกว้างต้องกลิ้งนิ้ว ({note_name(lo_p)}–{note_name(hi_p)})",
                             f"{s} wide chord is rolled ({note_name(lo_p)}–{note_name(hi_p)})"),
                            (f"ช่วงกาง {span_wk:.1f} คีย์ขาว ({len(active_now)} โน้ต) ระบบจะหน่วง/กลิ้งโน้ตล่าง→บน",
                             f"A {span_wk:.1f} white-key stretch ({len(active_now)} notes) is played low to high"),
                            ("เล่นได้แบบกลิ้ง หรือตัดโน้ตพ่วงออกเพื่อให้กดตรงจังหวะ",
                             "Playable as a roll; cut a doubled note to hit it on the beat"),
                            _choose_cut_note(active_now),
                        )
            if i > 0:
                prev = hs_notes[i - 1]
                gap = a['on'] - prev['on']
                dk = abs(a['pitch'] - prev['pitch'])
                wk = abs(_key_wk(a['pitch']) - _key_wk(prev['pitch']))
                if 0.035 < gap < 0.14 and wk > 11.0:
                    add_issue(
                        'red', 'RAPID_LEAP', prev['on'], a['on'] + 0.05, s,
                        [prev['id'], a['id']], [prev['pitch'], a['pitch']],
                        (f"มือ {s} กระโดดไกลมากใน {gap*1000:.0f} ms ({note_name(prev['pitch'])} → {note_name(a['pitch'])})",
                         f"{s} leaps very far in {gap*1000:.0f} ms ({note_name(prev['pitch'])} → {note_name(a['pitch'])})"),
                        (f"ระยะ {wk:.1f} คีย์ขาว ใช้ความเร็วสูง อาจเกิดท่ามือวาร์ป",
                         f"{wk:.1f} white keys at high speed; the hand may look like it teleports"),
                        ("สลับมืออีกข้างรับโน้ตปลายทาง หรือตัดโน้ตประดับออก",
                         "Let the other hand take the target note, or cut the ornament"),
                        [a['id']],
                    )
                elif a['finger'] and prev['finger'] and a['finger'] == prev['finger'] and a['pitch'] != prev['pitch']:
                    # own_gen lets the earlier key go early when the same finger is needed elsewhere (held at least 20 ms,
                    # 45 ms when the presses are 90 ms or more apart), so only the time between presses decides. The old
                    # release-gap test flagged Tattoo notes 500 ms apart as clashes (73 false red marks, 2026-11-24).
                    g_rel = a['on'] - prev['on'] - (0.020 if gap < 0.09 else 0.045)
                    if g_rel < 0.015 + 0.008 * dk:   # fingering.plan_hand's time to lift, move and land
                        add_issue(
                            'red', 'SAME_FINGER_CLASH', a['on'], a['on'] + 0.06, s,
                            [prev['id'], a['id']], [prev['pitch'], a['pitch']],
                            (f"{s}{a['finger']} ซ้อน/กระโดดกะทันหัน ({note_name(prev['pitch'])} → {note_name(a['pitch'])})",
                             f"{s}{a['finger']} overlaps or jumps suddenly ({note_name(prev['pitch'])} → {note_name(a['pitch'])})"),
                            (f"นิ้ว {a['finger']} มีเวลาย้าย {max(0.0, g_rel)*1000:.0f} ms ไปอีก {dk} ครึ่งเสียง ไม่ทัน",
                             f"Finger {a['finger']} has {max(0.0, g_rel)*1000:.0f} ms to move {dk} semitones, too little"),
                            ("ย้ายโน้ตให้อีกมือช่วย หรือตัดตัวใดตัวหนึ่งออก",
                             "Give a note to the other hand, or cut one of them"),
                            [a['id']],
                        )

    # Hand crossing collisions in raw MIDI (both hands playing, L higher than R by > 3 semitones)
    rh = [n for n in physical if n['hand'] == 'R']
    lh = [n for n in physical if n['hand'] == 'L']
    seen_lr = set()
    for ln in lh:
        for rn in rh:
            if rn['on'] > ln['off'] - 0.01:
                break
            if rn['off'] > ln['on'] + 0.01 and ln['pitch'] > rn['pitch'] + 3:
                tag = (round(max(ln['on'], rn['on']), 2), ln['pitch'], rn['pitch'])
                if tag not in seen_lr:
                    seen_lr.add(tag)
                    add_issue(
                        'red', 'HAND_CROSS_COLLISION', max(ln['on'], rn['on']), min(ln['off'], rn['off']),
                        'LR', [ln['id'], rn['id']], [ln['pitch'], rn['pitch']],
                        (f"มือซ้ายไขว้ทับมือขวา (L:{ln['noteName']} > R:{rn['noteName']})",
                         f"Left hand crosses over the right (L:{ln['noteName']} > R:{rn['noteName']})"),
                        ("ช่วงเวลาเดียวกัน มือซ้ายกดคีย์สูงกว่ามือขวา เสี่ยงมือชนกันใน 3D",
                         "At the same moment the left hand plays higher than the right, so the 3D hands may collide"),
                        ("กดปุ่ม สลับมือ (L↔R) เพื่อแลกโน้ตกลับมาฝั่งที่ถูกต้อง",
                         "Press Switch hand (L↔R) to move the notes back to the right side"),
                        [rn['id']],
                    )

    by_id = {n['id']: n for n in notes_out}
    for iss in issues:
        for nid in iss['noteIds']:
            nr = by_id[nid]
            nr['issueIds'].append(iss['id'])
            if iss['severity'] == 'red' or nr['severity'] is None:
                nr['severity'] = iss['severity']
    issues.sort(key=lambda x: (x['t'], 0 if x['severity'] == 'red' else 1))
    _spare_melody_bass(active, issues)

    pedals_out =[dict(p, t=round(p['t'], 4)) for p in pedals_raw]
    try:
        import pretty_midi
        bars = [round(float(b), 4) for b in pretty_midi.PrettyMIDI(str(midi_path)).get_downbeats()]
    except Exception:   # odd time-signature data: bar lines are only cosmetic
        bars = []
    return {
        'sourceType': 'midi',
        'name': Path(midi_path).stem,
        'duration': round(max((n['off'] for n in notes_out), default=0.0), 3),
        't0': 0.0,
        'notes': notes_out,
        'pedals': pedals_out,
        'bars': bars,
        'issues': issues,
        'optimizationPlan': _build_optimization_plan(physical, issues),
        'summary': {
            'noteCount': len(notes_out),
            'mergedUnisons': len(raw_notes) - len(base_notes),
            'activeNoteCount': len(active),
            'mutedCount': len(notes_out) - len(active),
            'redCount': sum(1 for x in issues if x['severity'] == 'red'),
            'amberCount': sum(1 for x in issues if x['severity'] == 'amber'),
            'flaggedNoteCount': sum(1 for n in active if n['severity'] is not None),
        },
    }


def export_cleaned_midi(notes: list[dict], pedals: list[dict] | None = None,
                        muted_ids: set[str] | list[str] | None = None,
                        hand_overrides: dict[str, str] | None = None,
                        out_path: Path | None = None) -> bytes:
    """Build a valid Type-1 MIDI preserving exact on/off/velocity/CC64 while excluding muted notes and locking hands."""
    import io
    import mido

    muted = set(muted_ids or ())
    overrides = dict(hand_overrides or {})
    tpb = 480   # 120 BPM (500,000 us/beat) -> 960 ticks/sec (~1.04 ms resolution)
    mid = mido.MidiFile(type=1, ticks_per_beat=tpb)
    tr_r = mido.MidiTrack()
    tr_l = mido.MidiTrack()
    tr_r.append(mido.MetaMessage('track_name', name='Right Hand', time=0))
    tr_r.append(mido.MetaMessage('set_tempo', tempo=500000, time=0))
    tr_r.append(mido.Message('program_change', channel=0, program=0, time=0))
    tr_l.append(mido.MetaMessage('track_name', name='Left Hand', time=0))
    tr_l.append(mido.Message('program_change', channel=1, program=0, time=0))

    def to_tick(sec: float) -> int:
        return max(0, int(round(float(sec) * 960.0)))

    events = {'R': [], 'L': []}
    channels = {'R': set(), 'L': set()}
    if muted_ids is None:
        kept = [n for n in notes if not n.get('muted')]
    else:
        kept = [n for n in notes if str(n.get('id', '')) not in muted]
    if any('sourceOff' in n for n in kept):
        with _isolated_imports(SOLVER_DIR):
            kept = importlib.import_module('midi_io').trim_restrikes(kept)
    for n in kept:
        nid = str(n.get('id', ''))
        hand = overrides.get(nid, n.get('hand', 'R'))
        if hand not in ('L', 'R'):
            hand = 'L' if int(n['pitch']) < 60 else 'R'
        ch = int(n.get('channel', 0 if hand == 'R' else 1))
        channels[hand].add(ch)
        p = max(21, min(108, int(n['pitch'])))
        vel_raw = float(n.get('velocity', 0.6))
        vel = max(1, min(127, int(round(vel_raw * 127.0 if vel_raw <= 1.0 else vel_raw))))
        tk_on = to_tick(float(n['on']))
        tk_off = max(tk_on + 10, to_tick(float(n['off'])))
        # Precedence order at identical ticks: note_off (0), control (1), hand-marker text (2), note_on (3)
        events[hand].append((tk_off, 0, p, mido.Message('note_off', channel=ch, note=p, velocity=0, time=0)))
        events[hand].append((tk_on, 2, p, mido.MetaMessage('text', text=hand, time=0)))
        events[hand].append((tk_on, 3, p, mido.Message('note_on', channel=ch, note=p, velocity=vel, time=0)))

    # CC64 belongs to the MIDI channel, including when two hand tracks share that channel.
    pedal_tracks = {ch: hand for hand in ('L', 'R') for ch in channels[hand]}
    legacy_channels = all('channel' not in n for n in kept)
    for p_ev in (pedals or ()):
        if isinstance(p_ev, (list, tuple)):
            t_p, c_p, v_p = p_ev[0], p_ev[1], p_ev[2]
        else:
            t_p, c_p, v_p = p_ev.get('t', 0.0), p_ev.get('controller', 64), p_ev.get('value', 0)
        if int(c_p) == 64:
            channel = p_ev.get('channel') if isinstance(p_ev, dict) else (p_ev[3] if len(p_ev) > 3 else None)
            for ch, hand in pedal_tracks.items():
                if channel is None or legacy_channels or channel == ch:
                    msg = mido.Message('control_change', channel=ch, control=64, value=max(0, min(127, int(v_p))), time=0)
                    events[hand].append((to_tick(float(t_p)), 1, 0, msg))

    for hand, tr in (('R', tr_r), ('L', tr_l)):
        ev_list = sorted(events[hand], key=lambda item: (item[0], item[1], item[2]))
        last_tick = 0
        for tk, _, _, msg in ev_list:
            msg.time = max(0, tk - last_tick)
            last_tick = tk
            tr.append(msg)
        tr.append(mido.MetaMessage('end_of_track', time=0))

    mid.tracks.extend([tr_r, tr_l])
    buf = io.BytesIO()
    mid.save(file=buf)
    raw_bytes = buf.getvalue()
    if out_path is not None:
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)
        Path(out_path).write_bytes(raw_bytes)
    return raw_bytes


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('target', help='Path or fixture name (.motion.json or .mid)')
    ap.add_argument('--json-out', type=Path, default=None)
    args = ap.parse_args()

    p = Path(args.target)
    if not p.exists():
        cand = SOLVER_DIR / 'runs-generator/out-hthesia' / f'{args.target}.motion.json'
        if cand.exists():
            p = cand
    if p.suffix.lower() in ('.mid', '.midi'):
        res = analyze_raw_midi(p)
    else:
        res = analyze_motion_file(p)
    print(json.dumps(res['summary'], ensure_ascii=False))
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()
