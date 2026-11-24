"""Comprehensive multi-MIDI stress-test & QA audit for KEYTYR (9 real + 10 standard genres + 15 GPU slices + optional full SA)."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import time

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SOLVER_DIR = ROOT / 'handoff-bundle/hand-solver'
OUT_DIR = SOLVER_DIR / 'runs-generator/out-hthesia'
sys.path.insert(0, str(SOLVER_DIR))

import gpu_refine as g  # noqa: E402
import metrics  # noqa: E402
import midi_io  # noqa: E402
import midi_note_plan  # noqa: E402
import own_gen  # noqa: E402
import solver  # noqa: E402
from calibrate import load_overlay  # noqa: E402
from keyboard import Keyboard  # noqa: E402
from rig import load_hands  # noqa: E402
from travel_shape import _collisions_batch_gpu  # noqa: E402

REAL_MIDIS = [
    ROOT / 'external/runs/studio-edits/studio-Spirited-Away---Inochi-no-Na-250ba9.mid',
    ROOT / 'external/runs/boyd-marisa-full-v5-optimized.mid',
    ROOT / 'external/runs/natural-round3-check/titanic-excerpt.mid',
    ROOT / 'external/for_elise/dataset/023/midi.mid',
    ROOT / 'external/for_elise/dataset/057/midi.mid',
    ROOT / 'external/for_elise/dataset/061/midi.mid',
    ROOT / 'external/for_elise/dataset/085/midi.mid',
    ROOT / 'external/for_elise/dataset/112/midi.mid',
    ROOT / 'external/3D-piano-animator/MIDIs/demo_song.mid',
    ROOT / 'external/3D-piano-animator/MIDIs/right_hand_octaves_test.mid',
]


def _discover_corpus_midis(split: str = 'dev') -> list[Path]:
    """Discover corpus MIDIs for ONE explicit split ('dev' or 'heldout') without cross-contamination."""
    d = ROOT / 'external/corpus' / split
    if not d.is_dir():
        return []
    return sorted(p for p in d.rglob('*') if p.suffix.lower() in ('.mid', '.midi'))


HARD_GPU_SLICES = [
    ('titanic_hard', ROOT / 'external/runs/natural-round3-check/titanic-excerpt.mid', 0.0, 12.5),
]


REAL_GPU_SLICES = [
    ('sa_open', ROOT / 'external/runs/studio-edits/studio-Spirited-Away---Inochi-no-Na-250ba9.mid', 0.0, 8.0),
    ('sa_046_slot', ROOT / 'external/runs/studio-edits/studio-Spirited-Away---Inochi-no-Na-250ba9.mid', 45.0, 47.5),
    ('sa_106_prep', ROOT / 'external/runs/studio-edits/studio-Spirited-Away---Inochi-no-Na-250ba9.mid', 64.5, 67.5),
    ('sa_roll_cross', ROOT / 'external/runs/studio-edits/studio-Spirited-Away---Inochi-no-Na-250ba9.mid', 90.0, 106.0),
    ('sa_158_stretch', ROOT / 'external/runs/studio-edits/studio-Spirited-Away---Inochi-no-Na-250ba9.mid', 117.0, 119.5),
    ('sa_r5_oct', ROOT / 'external/runs/studio-edits/studio-Spirited-Away---Inochi-no-Na-250ba9.mid', 140.0, 145.0),
    ('boyd_scale', ROOT / 'external/runs/boyd-marisa-full-v5-optimized.mid', 179.0, 185.0),
    ('boyd_195', ROOT / 'external/runs/v7-smoke/boyd-195-204.mid', 0.0, 10.2),
    ('elise_085', ROOT / 'external/for_elise/dataset/085/midi.mid', 0.0, 15.0),
    ('elise_023', ROOT / 'external/for_elise/dataset/023/midi.mid', 10.0, 25.0),
    ('elise_057', ROOT / 'external/for_elise/dataset/057/midi.mid', 0.0, 12.0),
    ('elise_112', ROOT / 'external/for_elise/dataset/112/midi.mid', 0.0, 12.0),
    ('demo_song', ROOT / 'external/3D-piano-animator/MIDIs/demo_song.mid', 0.0, 12.0),
    ('elise_061', ROOT / 'external/for_elise/dataset/061/midi.mid', 0.0, 12.0),
]

STD_GPU_NAMES = {
    'std_bach_polyphony.mid',
    'std_chopin_nocturne.mid',
    'std_hanon_scales.mid',
    'std_ragtime_stride.mid',
    'std_liszt_octaves.mid',
    'std_debussy_black.mid',
    'std_close_interlock.mid',
    'std_wide_roll_fast_melody.mid',
}

MESH_AUDIT_TAGS = {'sa_roll_cross', 'std_liszt_octaves'}


def _vlq(n: int) -> bytes:
    buf = [n & 0x7F]
    while n >= 0x80:
        n >>= 7
        buf.append((n & 0x7F) | 0x80)
    return bytes(reversed(buf))


def _write_midi(path: Path, tracks_notes: list[tuple[str, list[tuple[int, float, float, int]]]], pedals=()):
    """Minimal dependency-free Type-1 SMF writer (480 tpb, 120 BPM -> 960 ticks/sec)."""
    import struct
    tps = 960.0
    tracks_bin = []
    for ti, (tname, nlist) in enumerate(tracks_notes):
        ch = 0 if 'right' in tname.lower() else (1 if 'left' in tname.lower() else ti % 16)
        hand_tag = 'R' if 'right' in tname.lower() else ('L' if 'left' in tname.lower() else None)
        evs: list[tuple[int, int, bytes]] = []
        tb = tname.encode('ascii', 'replace')
        evs.append((0, 0, b'\xff\x03' + _vlq(len(tb)) + tb))
        if ti == 0:
            evs.append((0, 0, b'\xff\x51\x03\x07\xa1\x20'))
        for p, on, off, vel in nlist:
            tk0 = max(0, int(round(on * tps)))
            tk1 = max(tk0 + 10, int(round(off * tps)))
            if hand_tag:
                ht = hand_tag.encode('ascii')
                evs.append((tk0, 2, b'\xff\x01' + _vlq(len(ht)) + ht))
            evs.append((tk0, 3, bytes([0x90 | ch, int(p), max(1, min(127, int(vel)))])))
            evs.append((tk1, 0, bytes([0x80 | ch, int(p), 0])))
        for pt, pval in pedals:
            tkp = max(0, int(round(pt * tps)))
            evs.append((tkp, 1, bytes([0xB0 | ch, 64, max(0, min(127, int(pval)))])))
        evs.sort(key=lambda x: (x[0], x[1]))
        body = bytearray()
        prev = 0
        for tk, _, raw in evs:
            body.extend(_vlq(tk - prev))
            body.extend(raw)
            prev = tk
        body.extend(b'\x00\xff\x2f\x00')
        tracks_bin.append(b'MTrk' + struct.pack('>I', len(body)) + bytes(body))
    hdr = b'MThd' + struct.pack('>IHHH', 6, 1, len(tracks_bin), 480)
    path.write_bytes(hdr + b''.join(tracks_bin))


def _compare_audio_fidelity(src_midi: Path, out_notes: list[dict], *, start_key: str = 'on', end_key: str = 'off') -> dict:
    """Compare output note stream against untrimmed raw MIDI (note count parity + start/end timing drift)."""
    raw_n, _, _ = midi_io.read_midi(str(src_midi))
    exp_by_p: dict[int, list[tuple[float, float]]] = {}
    for rn in raw_n:
        p = midi_io.piano_pitch(int(rn['pitch']))
        exp_by_p.setdefault(p, []).append((float(rn['on']), float(rn['off'])))
    act_by_p: dict[int, list[tuple[float, float]]] = {}
    for mn in out_notes:
        p = midi_io.piano_pitch(int(mn['pitch']))
        act_by_p.setdefault(p, []).append((float(mn[start_key]), float(mn[end_key])))

    missing = 0
    extra = 0
    on_drift_ms = 0.0
    off_drift_ms = 0.0
    worst_off = {'pitch': None, 'on': None, 'expectedOff': None, 'actualOff': None, 'diffMs': 0.0}
    for p in sorted(set(exp_by_p) | set(act_by_p)):
        es = sorted(exp_by_p.get(p, ()))
        ac = sorted(act_by_p.get(p, ()))
        if len(es) > len(ac):
            missing += len(es) - len(ac)
        elif len(ac) > len(es):
            extra += len(ac) - len(es)
        for (e_on, e_off), (a_on, a_off) in zip(es, ac):
            on_drift_ms = max(on_drift_ms, abs(a_on - e_on) * 1000.0)
            doff = abs(a_off - e_off) * 1000.0
            if doff > off_drift_ms:
                off_drift_ms = doff
                worst_off = {
                    'pitch': int(p),
                    'on': round(e_on, 4),
                    'expectedOff': round(e_off, 4),
                    'actualOff': round(a_off, 4),
                    'diffMs': round(doff, 2),
                }
    return {
        'expectedNotes': len(raw_n),
        'actualNotes': len(out_notes),
        'missingNotes': missing,
        'extraNotes': extra,
        'audioOnDriftMaxMs': round(on_drift_ms, 3),
        'audioOffDriftMaxMs': round(off_drift_ms, 3),
        'audioDriftMaxMs': round(max(on_drift_ms, off_drift_ms), 3),
        'worstAudioOff': worst_off,
    }


def _select_challenging_window(midi_p: Path, win_s: float = 15.0) -> tuple[float, float, dict]:
    """Select a 10-20s challenging window featuring wide chords, repeats+pedal, crossings, or leaps."""
    raw_n, pedals, info = midi_io.read_midi(str(midi_p))
    dur = float(info.get('durationS') or (max((n['off'] for n in raw_n), default=win_s)))
    if dur <= win_s + 0.5:
        return 0.0, round(max(dur, 1.0), 3), {'mode': 'full', 'notes': len(raw_n)}
    planned, _, _ = midi_note_plan.finger_notes(midi_note_plan.source_notes(midi_io.trim_restrikes(raw_n)))
    ped_iv = []
    down_t = None
    for pe in sorted((p for p in pedals if p.get('controller', 64) == 64), key=lambda x: x['t']):
        if pe['value'] >= 64 and down_t is None:
            down_t = float(pe['t'])
        elif pe['value'] < 64 and down_t is not None:
            ped_iv.append((down_t, float(pe['t'])))
            down_t = None
    if down_t is not None:
        ped_iv.append((down_t, dur + 1.0))

    def has_ped(t: float) -> bool:
        return any(a <= t <= b for a, b in ped_iv)

    best_score = -1.0
    best_win = (0.0, round(win_s, 3), {})
    t = 0.0
    while t <= max(0.0, dur - win_s) + 1e-6:
        t0, t1 = round(t, 2), round(min(dur, t + win_s), 2)
        sub = [n for n in planned if t0 <= n['soundStart'] < t1]
        if len(sub) >= 40:
            wide_chords = 0
            repeats_ped = 0
            crossings = 0
            wide_leaps = 0
            by_h = {s: sorted([n for n in sub if n['hand'] == s], key=lambda x: (x['soundStart'], x['pitch'])) for s in ('L', 'R')}
            for s in ('L', 'R'):
                hn = by_h[s]
                i = 0
                while i < len(hn):
                    grp = [hn[i]]
                    while i + len(grp) < len(hn) and hn[i + len(grp)]['soundStart'] <= hn[i]['soundStart'] + 0.035:
                        grp.append(hn[i + len(grp)])
                    if len(grp) >= 2 and (max(g_['pitch'] for g_ in grp) - min(g_['pitch'] for g_ in grp)) > 12:
                        wide_chords += 1
                    i += len(grp)
                for a, b in zip(hn, hn[1:]):
                    dt_ab = b['soundStart'] - a['soundStart']
                    if dt_ab < 0.35 and abs(b['pitch'] - a['pitch']) >= 10:
                        wide_leaps += 1
            by_p: dict[int, list[dict]] = {}
            for n in sub:
                by_p.setdefault(int(n['pitch']), []).append(n)
            for p_list in by_p.values():
                p_list.sort(key=lambda x: x['soundStart'])
                for a, b in zip(p_list, p_list[1:]):
                    if b['soundStart'] - a['soundStart'] <= 0.25 or b['soundStart'] < a['soundEnd'] - 0.005:
                        repeats_ped += 2 if has_ped(b['soundStart']) else 1
            for ln in by_h['L']:
                for rn in by_h['R']:
                    if abs(ln['soundStart'] - rn['soundStart']) <= 0.05 and ln['pitch'] > rn['pitch'] + 2:
                        crossings += 1
            score = (
                4.0 * wide_chords
                + 2.5 * min(repeats_ped, 20)
                + 5.0 * min(crossings, 12)
                + 2.0 * min(wide_leaps, 25)
                + 0.25 * min(len(sub), 220)
            )
            if score > best_score:
                best_score = score
                best_win = (t0, t1, {
                    'notes': len(sub),
                    'wideChords': wide_chords,
                    'repeatsPedal': repeats_ped,
                    'crossings': crossings,
                    'wideLeaps': wide_leaps,
                    'score': round(score, 1),
                })
        t += 2.5
    return best_win


def _load_or_select_corpus_slices(split: str) -> list[tuple[str, Path, float, float]]:
    cfg_path = ROOT / 'external/corpus/slices.json'
    cfg = json.loads(cfg_path.read_text(encoding='utf-8')) if cfg_path.exists() else {}
    out: list[tuple[str, Path, float, float]] = []
    for mp in _discover_corpus_midis(split):
        key = mp.name
        if key in cfg:
            t0, t1 = float(cfg[key]['start']), float(cfg[key]['end'])
        else:
            t0, t1, _ = _select_challenging_window(mp)
        out.append((mp.stem, mp, t0, t1))
    return out


def _slice_midi(src_mid: Path, dst_mid: Path, win_start: float, win_end: float) -> None:
    """Slice [win_start, win_end] shifted to t=0.50s while preserving track separation for multi-track MIDIs."""
    notes, pedals, _ = midi_io.read_midi(src_mid)
    shift = 0.50 - win_start
    by_hand: dict[str, list[tuple[int, float, float, int]]] = {'Right': [], 'Left': []}
    by_track: dict[int, list[tuple[int, float, float, int]]] = {}
    has_locks = bool(notes) and all(n.get('lockedHand') in ('L', 'R') for n in notes)
    max_end = 0.75
    for n in notes:
        if n['off'] > win_start and n['on'] < win_end:
            st = max(win_start, n['on']) + shift
            en = max(st + 0.03, min(win_end, n['off']) + shift)
            vel = max(1, min(127, int(round(n['velocity'] * 127))))
            item = (midi_io.piano_pitch(int(n['pitch'])), st, en, vel)
            max_end = max(max_end, en)
            if has_locks:
                by_hand['Right' if n['lockedHand'] == 'R' else 'Left'].append(item)
            else:
                by_track.setdefault(int(n.get('track', 0)), []).append(item)
    ped_out = []
    state = False
    for p in sorted(pedals, key=lambda x: x['t']):
        if p.get('controller', 64) != 64:
            continue
        if p['t'] < win_start:
            state = p['value'] >= 64
        elif p['t'] <= win_end:
            ped_out.append((p['t'] + shift, int(p['value'])))
    if state:
        ped_out.insert(0, (0.0, 127))
    if ped_out:
        ped_out.append((max_end + 0.05, 0))
    if has_locks:
        _write_midi(dst_mid, [('Right Hand', by_hand['Right']), ('Left Hand', by_hand['Left'])], pedals=ped_out)
    elif len(by_track) >= 2:
        _write_midi(dst_mid, [(f'Track {tr}', by_track[tr]) for tr in sorted(by_track)], pedals=ped_out)
    else:
        sole = next(iter(by_track.values()), [])
        _write_midi(dst_mid, [('Piano', sole)], pedals=ped_out)


def make_synthetic_midis(tmpdir: Path) -> list[Path]:
    out = []

    # 1. Bach-style 2-voice polyphony within each hand (held voice + moving inner voice)
    rh_bach = [
        (76, 0.5, 2.0, 82), (72, 0.5, 0.85, 74), (71, 0.9, 1.25, 74), (69, 1.3, 1.65, 74), (68, 1.7, 2.05, 74),
        (74, 2.2, 3.6, 82), (71, 2.2, 2.55, 74), (69, 2.6, 2.95, 74), (67, 3.0, 3.35, 74), (65, 3.4, 3.75, 74),
        (72, 3.9, 5.2, 84), (64, 3.9, 4.3, 75), (67, 4.35, 4.75, 75), (64, 4.8, 5.2, 75),
    ]
    lh_bach = [
        (45, 0.5, 2.0, 78), (52, 0.7, 1.05, 70), (50, 1.1, 1.45, 70), (48, 1.5, 1.9, 70),
        (43, 2.2, 3.6, 78), (50, 2.4, 2.75, 70), (48, 2.8, 3.15, 70), (47, 3.2, 3.6, 70),
        (48, 3.9, 5.2, 80), (55, 4.1, 4.5, 72), (53, 4.55, 5.0, 72),
    ]
    p = tmpdir / 'std_bach_polyphony.mid'; _write_midi(p, [('Right', rh_bach), ('Left', lh_bach)]); out.append(p)

    # 2. Chopin Nocturne-style: sweeping LH 10th-12th broken arpeggios under pedal + ornate RH melody
    lh_chop = []
    for k, bass in enumerate((36, 41, 38, 43)):
        t0 = 0.5 + k * 1.6
        arp = [bass, bass + 7, bass + 16, bass + 19, bass + 16, bass + 7]
        for j, pt in enumerate(arp):
            lh_chop.append((pt, t0 + 0.25 * j, t0 + 0.25 * j + 1.4, 72 + (j % 3) * 4))
    rh_chop = [
        (67, 0.5, 1.4, 84), (72, 1.45, 1.9, 86), (74, 1.95, 2.15, 82), (72, 2.16, 2.35, 80), (71, 2.36, 2.55, 80),
        (72, 2.56, 3.2, 85), (76, 3.5, 4.3, 88), (75, 4.35, 4.65, 82), (76, 4.7, 5.2, 84), (79, 5.3, 6.2, 90),
    ]
    p = tmpdir / 'std_chopin_nocturne.mid'; _write_midi(p, [('Right', rh_chop), ('Left', lh_chop)], pedals=[(0.45, 127), (2.05, 0), (2.10, 127), (3.65, 0), (3.70, 127), (6.5, 0)]); out.append(p)

    # 3. Hanon/Czerny fast scales: 125ms parallel + contrary 2-octave runs + chromatic
    cmaj = [60, 62, 64, 65, 67, 69, 71, 72, 74, 76, 77, 79, 81, 83, 84]
    rh_han = [(pt, 0.5 + 0.125 * i, 0.5 + 0.125 * i + 0.11, 84) for i, pt in enumerate(cmaj)]
    rh_han += [(pt, 2.55 + 0.125 * i, 2.55 + 0.125 * i + 0.11, 82) for i, pt in enumerate(reversed(cmaj))]
    rh_han += [(pt, 4.6 + 0.12 * i, 4.6 + 0.12 * i + 0.10, 84) for i, pt in enumerate(range(60, 73))]
    lh_han = [(pt - 24, 0.5 + 0.125 * i, 0.5 + 0.125 * i + 0.11, 80) for i, pt in enumerate(cmaj)]
    lh_han += [(pt - 12, 2.55 + 0.125 * i, 2.55 + 0.125 * i + 0.11, 80) for i, pt in enumerate(cmaj)]
    lh_han += [(pt - 12, 4.6 + 0.12 * i, 4.6 + 0.12 * i + 0.10, 80) for i, pt in enumerate(range(60, 73))]
    p = tmpdir / 'std_hanon_scales.mid'; _write_midi(p, [('Right', rh_han), ('Left', lh_han)]); out.append(p)

    # 4. Ragtime stride: rapid 19-24 st LH jumps bass <-> mid chord every 250ms + syncopated RH
    lh_rag, rh_rag = [], []
    patterns = [((36,), (48, 52, 55)), ((43,), (48, 52, 55)), ((29,), (48, 53, 57)), ((31,), (47, 53, 55))]
    t_cur = 0.5
    for _ in range(3):
        for bass, ch in patterns:
            for b in bass:
                lh_rag.append((b, t_cur, t_cur + 0.18, 86))
            t_cur += 0.25
            for c in ch:
                lh_rag.append((c, t_cur, t_cur + 0.18, 78))
            t_cur += 0.25
    rh_seq = [64, 67, 69, 72, 71, 69, 67, 64, 65, 69, 72, 71, 67, 64, 60, 62, 64, 67, 72, 76, 74, 72, 69, 67]
    for i, pt in enumerate(rh_seq):
        rh_rag.append((pt, 0.5 + 0.25 * i, 0.5 + 0.25 * i + 0.20, 88))
    p = tmpdir / 'std_ragtime_stride.mid'; _write_midi(p, [('Right', rh_rag), ('Left', lh_rag)]); out.append(p)

    # 5. Liszt octaves & 4-note chord bursts
    rh_lis, lh_lis = [], []
    oct_roots = [60, 62, 63, 64, 65, 67, 69, 71, 72, 71, 69, 67, 64, 60]
    for i, rt_p in enumerate(oct_roots):
        t0 = 0.5 + 0.24 * i
        rh_lis.append((rt_p, t0, t0 + 0.19, 94)); rh_lis.append((rt_p + 12, t0, t0 + 0.19, 96))
        if i % 2 == 0:
            rh_lis.append((rt_p + 4, t0, t0 + 0.19, 86)); rh_lis.append((rt_p + 7, t0, t0 + 0.19, 86))
        lh_lis.append((rt_p - 24, t0, t0 + 0.20, 90)); lh_lis.append((rt_p - 12, t0, t0 + 0.20, 90))
    p = tmpdir / 'std_liszt_octaves.mid'; _write_midi(p, [('Right', rh_lis), ('Left', lh_lis)]); out.append(p)

    # 6. Debussy black-key pentatonic runs + mixed thumb-on-black / region2 white chords
    pent = [66, 68, 70, 73, 75, 78, 82, 78, 75, 73, 70, 68, 66]
    rh_deb = [(pt, 0.5 + 0.16 * i, 0.5 + 0.16 * i + 0.14, 76) for i, pt in enumerate(pent)]
    rh_deb += [(56, 2.8, 3.7, 78), (62, 2.85, 3.7, 80), (67, 2.90, 3.7, 82),
               (58, 3.9, 4.8, 78), (60, 3.95, 4.8, 80), (67, 4.00, 4.8, 82),
               (52, 5.0, 5.35, 76), (54, 5.35, 5.7, 78), (55, 5.7, 6.1, 80), (59, 6.05, 6.45, 82)]
    lh_deb = [(pt - 24, 0.5 + 0.32 * i, 0.5 + 0.32 * i + 0.28, 72) for i, pt in enumerate([66, 70, 73, 75, 78, 73])]
    lh_deb += [(40, 2.8, 3.6, 74), (46, 3.9, 4.7, 74), (43, 5.0, 6.2, 74)]
    p = tmpdir / 'std_debussy_black.mid'; _write_midi(p, [('Right', rh_deb), ('Left', lh_deb)], pedals=[(0.4, 127), (6.5, 0)]); out.append(p)

    # 7. Close interlocking L/R hands near middle C (2-4 st apart)
    lh_int, rh_int = [], []
    for i, (lp, rp) in enumerate([(59, 62), (60, 64), (57, 60), (59, 62), (60, 62), (57, 59), (55, 60), (57, 62)]):
        t0 = 0.5 + 0.45 * i
        lh_int.append((lp, t0, t0 + 0.38, 76))
        rh_int.append((rp, t0 + 0.02, t0 + 0.38, 80))
    p = tmpdir / 'std_close_interlock.mid'; _write_midi(p, [('Right', rh_int), ('Left', lh_int)]); out.append(p)

    # 8. Rapid trills & repeated restrikes (10 Hz)
    rh_tr = [(72 + (i % 2) * 2, 0.5 + 0.095 * i, 0.5 + 0.095 * i + 0.08, 82) for i in range(16)]
    rh_tr += [(76, 2.3 + 0.11 * i, 2.3 + 0.11 * i + 0.08, 88) for i in range(12)]
    p = tmpdir / 'std_trills_restrike.mid'; _write_midi(p, [('Right', rh_tr), ('Left', [(48, 0.5, 2.0, 75), (52, 2.3, 3.6, 75)])]); out.append(p)

    # 9. Wide 17-st left-hand chords with free vs busy R hand
    lh_w = [(pt, 0.6, 2.2, 85) for pt in (52, 55, 59, 62, 69)] + [(pt, 2.6, 4.2, 85) for pt in (52, 55, 60, 62, 69)]
    p = tmpdir / 'std_wide17_roll.mid'; _write_midi(p, [('Left', lh_w), ('Right', [(76, 2.55, 3.2, 80)])]); out.append(p)

    # 10. Broken 10th arpeggios under pedal
    lh_arp, rh_mel = [], []
    for rep, root_p in enumerate((36, 41, 43, 36)):
        t0 = 0.5 + rep * 1.4
        for j, pt in enumerate([root_p, root_p + 7, root_p + 16, root_p + 7]):
            lh_arp.append((pt, t0 + 0.30 * j, t0 + 0.30 * j + 1.2, 75))
    for i, pt in enumerate([72, 76, 79, 77, 76, 74, 72, 71, 72]):
        rh_mel.append((pt, 0.5 + 0.6 * i, 0.5 + 0.6 * i + 0.5, 88))
    p = tmpdir / 'std_broken10th.mid'; _write_midi(p, [('Left', lh_arp), ('Right', rh_mel)], pedals=[(0.4, 127), (5.8, 0)]); out.append(p)

    # 11. Wide rolled chord immediately followed by a fast melody note (must never reverse physical onset order)
    lh_rf = [(pt, 1.0, 1.38, 82) for pt in (48, 55, 60, 64)] + [(67, 1.09, 1.45, 86), (48, 1.8, 2.2, 80), (55, 1.8, 2.2, 78)]
    rh_rf = [(pt, 2.0, 2.38, 82) for pt in (60, 67, 72, 76)] + [(79, 2.09, 2.45, 86)]
    p = tmpdir / 'std_wide_roll_fast_melody.mid'; _write_midi(p, [('Left', lh_rf), ('Right', rh_rf)]); out.append(p)

    return out


def audit_layer1(midi_paths: list[Path], *, raise_on_fail: bool = True) -> list[dict]:
    kb = Keyboard()
    hands, *_ = load_hands(kb.layout, 'v8')
    overlay = load_overlay(hands)
    rows = []
    l1_failures: list[str] = []
    for mp in midi_paths:
        src = own_gen.load_source(str(mp))
        end = src['frames'] / src['fps']
        in_notes = own_gen.read_notes(src, 0.0, end)
        rolls: list[list[int]] = []
        advisories: list[dict] = []
        planned, warns, _ = midi_note_plan.finger_notes([dict(n) for n in in_notes], rolled_groups=rolls, advisories=advisories)
        fid = _compare_audio_fidelity(mp, planned, start_key='soundStart', end_key='soundEnd')
        locked_viol = sum(
            1 for n, n0 in zip(planned, in_notes)
            if n0.get('lockedHand') in ('L', 'R') and n0.get('handLockSource', 'explicit') != 'inferred'
            and n['hand'] != n0['lockedHand']
        )
        roll_order_viol = 0
        for grp in rolls:
            s_h = planned[grp[0]]['hand']
            t0_g = min(planned[i]['soundStart'] for i in grp)
            max_roll_p = max(planned[i]['press'] for i in grp)
            presses_ord = [planned[i]['press'] for i in sorted(grp, key=lambda idx: (planned[idx]['pitch'], planned[idx]['soundStart']))]
            if any(b < a - 1e-6 for a, b in zip(presses_ord, presses_ord[1:])):
                roll_order_viol += 1
            nxt_same = [n for n in planned if n['hand'] == s_h and n['soundStart'] > t0_g + midi_note_plan.CHORD_S]
            if nxt_same and max_roll_p >= min(n['press'] for n in nxt_same) - 1e-4:
                roll_order_viol += 1
        tiny_chop = sum(1 for n in planned if n['end'] - n['release'] > 0.3 and n['release'] - n['start'] < 0.08)
        consec_ntc = fast_same = over_cross = crab21 = 0
        for s in ('L', 'R'):
            hn = sorted([n for n in planned if n['hand'] == s and n['finger']], key=lambda x: (x['start'], x['pitch']))
            seq_cross = []
            for a, b in zip(hn, hn[1:]):
                dt = b['start'] - a['start']
                if dt < 0.035:
                    continue
                dp = abs(b['pitch'] - a['pitch'])
                if a['finger'] == b['finger'] and dp >= 3 and dt < 0.18:
                    fast_same += 1
                if dt < 0.45:
                    sdp = (b['pitch'] - a['pitch']) if s == 'R' else (a['pitch'] - b['pitch'])
                    df = b['finger'] - a['finger']
                    if (sdp > 0 and df < 0) or (sdp < 0 and df > 0):
                        if 1 not in (a['finger'], b['finger']):
                            consec_ntc += 1
                        if b['start'] - 0.05 < a['release'] + 0.035:
                            over_cross += 1
                        seq_cross.append((sdp > 0, a['finger'], b['finger']))
            for i in range(len(seq_cross) - 2):
                fset = {seq_cross[i][1], seq_cross[i][2], seq_cross[i+1][1], seq_cross[i+1][2], seq_cross[i+2][1], seq_cross[i+2][2]}
                if fset == {1, 2}:
                    crab21 += 1
        nf = int(round(end * own_gen.FPS)) + 1
        times = np.arange(nf) / own_gen.FPS
        t_end = times[-1]
        snd_on_map: dict[str, float] = {}
        def mk_sch():
            sn, assign = [], {}
            for k, n in enumerate(planned):
                if n['start'] >= t_end - 0.05 or n['hand'] not in ('L', 'R') or not n['finger']:
                    continue
                nid = f'h{k:05d}'
                snd_on_map[nid] = float(n['soundStart'])
                sn.append({'id': nid, 'pitch': n['pitch'], 'on': n['start'], 'off': max(n['start'] + 0.03, min(n['release'], n['end'], t_end - 0.05)), 'velocity': n['velocity'] / 127, 'channel': n.get('channel', 0)})
                assign[nid] = {'hand': n['hand'], 'finger': n['finger'], 'status': 'ok'}
            return sn, solver.Schedule(sn, assign, kb)
        sn, sch = mk_sch()
        H = {}
        for s in 'LR':
            hs = solver.HandSolver(hands[s], kb, sch, overlay)
            hs.home = hs.home.copy()
            hs.home[3] = own_gen.PLAY_YAW_DEG[s]*own_gen.DEG; hs.home[4] += own_gen.PLAY_PITCH_DEG*own_gen.DEG; hs.home[5] += (own_gen.PLAY_ROLL_DEG if s=='L' else -own_gen.PLAY_ROLL_DEG)*own_gen.DEG
            hs.home[6] = own_gen.PLAY_WFLEX_DEG*own_gen.DEG; hs.home[7] = own_gen.PLAY_DEV_DEG[s]*own_gen.DEG
            hs.home[8:13] = np.array(own_gen.PLAY_ABD_DEG[s])*own_gen.DEG; hs.home[28] = (8.0 if s=='L' else -8.0)*own_gen.DEG
            for fi in range(1, 6):
                hs.home[13 + 3 * (fi - 1):16 + 3 * (fi - 1)] = np.array(own_gen.PLAY_FLEX_DEG[fi]) * own_gen.DEG
            fk = hands[s].fk(hs.home)
            pc = np.array([(fk['p'][fi, 2] + hs.tips[fi] @ fk['R'][fi, 2].T).mean(0) for fi in range(5)])
            low = np.array([(fk['p'][fi, 2] + hs.tips[fi] @ fk['R'][fi, 2].T)[:, 1].min() for fi in range(5)])
            xs = np.concatenate([hs.geometry(hs.home)[3][:, 0]] + [(fk['p'][fi, 2] + hs.tips[fi] @ fk['R'][fi, 2].T)[:, 0] for fi in range(5)]) - hs.home[0]
            H[s] = {'off': pc - hs.home[:3], 'pad_c': pc[:, 1] - low, 'ext': xs.max() if s == 'L' else xs.min()}
        own_gen.early_release(planned, kb, {s: H[s]['off'] for s in 'LR'}, own_gen.pedal_down_fn(src.get('pedals', [])))
        sn, sch = mk_sch()
        touch_lag_ms = max(
            (max(0.0, (e['touch'] - snd_on_map[e['id']]) * 1000.0) for s in 'LR' for f in range(1, 6) for e in sch.finger[s][f]),
            default=0.0,
        )
        strike_lag_ms = max(
            (max(0.0, (e['on'] - snd_on_map[e['id']]) * 1000.0) for s in 'LR' for f in range(1, 6) for e in sch.finger[s][f]),
            default=0.0,
        )
        vel = {n['id']: n['velocity'] for n in sn}
        W = {}
        for s in 'LR':
            ry, wy = own_gen.rest_height(kb, H[s]['off'], H[s]['pad_c'])
            SP = own_gen.choose_spots(sch, kb, s, H[s]['off'])
            W[s], _, _ = own_gen.plan_wrist(sch, kb, s, H[s]['off'], wy, times, SP, vel=vel)
            H[s]['ry'] = ry; H[s]['wy'] = wy; H[s]['SP'] = SP
        W['L'], W['R'], _ = own_gen.separate(W['L'], W['R'], H['L']['ext'], H['R']['ext'])
        worst_mm = 0.0
        for s in 'LR':
            _, _, w = own_gen.choreograph(sch, kb, s, H[s]['off'], H[s]['pad_c'], times, W[s], H[s]['ry'], H[s]['wy'], H[s]['SP'], vel)
            worst_mm = max(worst_mm, w * 1000.0)
        row = {
            'name': mp.name if mp.name != 'midi.mid' else f'elise_{mp.parent.name}',
            'notes': len(planned),
            'expectedNotes': fid['expectedNotes'],
            'missingNotes': fid['missingNotes'],
            'extraNotes': fid['extraNotes'],
            'warn': len(warns),
            'tinyChop': tiny_chop,
            'consecNTC': consec_ntc,
            'fastSame180': fast_same,
            'overCross': over_cross,
            'crab21': crab21,
            'audioOnDriftMaxMs': fid['audioOnDriftMaxMs'],
            'audioOffDriftMaxMs': fid['audioOffDriftMaxMs'],
            'audioDriftMaxMs': fid['audioDriftMaxMs'],
            'audioToTouchMaxMs': round(touch_lag_ms, 2),
            'audioToStrikeMaxMs': round(strike_lag_ms, 2),
            'rollOrderViolations': roll_order_viol,
            'lockedHandViolations': locked_viol,
            'worstMm': round(worst_mm, 3),
        }
        rows.append(row)
        print(
            f"  L1 {row['name']:42s} notes={row['notes']:4d} miss={row['missingNotes']}/{row['extraNotes']} warn={row['warn']:2d} "
            f"onD={row['audioOnDriftMaxMs']:.2f}ms offD={row['audioOffDriftMaxMs']:.2f}ms touchLag={row['audioToTouchMaxMs']:.1f}ms "
            f"rollV={row['rollOrderViolations']} lockV={row['lockedHandViolations']} "
            f"tinyChop={row['tinyChop']:2d} consecNTC={row['consecNTC']:2d} fastSame180={row['fastSame180']:2d} "
            f"overCross={row['overCross']:2d} crab21={row['crab21']:2d} worst={row['worstMm']:.2f}mm",
            flush=True,
        )
        row_fails = []
        if row['warn'] != 0:
            row_fails.append(f"L1 {row['name']} fingering warnings: {warns[:5]}")
        if row['missingNotes'] != 0 or row['extraNotes'] != 0:
            row_fails.append(f"L1 {row['name']} note parity: miss={row['missingNotes']} extra={row['extraNotes']}")
        if row['audioOnDriftMaxMs'] > 0.1 or row['audioOffDriftMaxMs'] > 0.1:
            row_fails.append(f"L1 {row['name']} audio drift on={row['audioOnDriftMaxMs']}ms off={row['audioOffDriftMaxMs']}ms ({fid['worstAudioOff']})")
        if row['rollOrderViolations'] != 0:
            row_fails.append(f"L1 {row['name']} roll order violations: {row['rollOrderViolations']}")
        if row['lockedHandViolations'] != 0:
            row_fails.append(f"L1 {row['name']} lockedHand violations: {row['lockedHandViolations']}")
        if row['worstMm'] >= 2.0:
            row_fails.append(f"L1 {row['name']} plan miss {row['worstMm']}mm")
        if row_fails:
            l1_failures.extend(row_fails)
            if raise_on_fail:
                assert False, '\n  '.join(row_fails)
    if l1_failures and not raise_on_fail:
        print('LAYER 1 FINDINGS (non-fatal):', '\n  ' + '\n  '.join(l1_failures), flush=True)
    return rows


def inspect_motion_qa(tag: str, motion_path: Path, rep_path: Path, kb, hands, overlay, *, src_midi: Path | None = None, run_mesh: bool = False, wall_s: float = 0.0, cg_fb: int = 0) -> dict:
    import torch
    m = json.loads(motion_path.read_bytes())
    rep = json.loads(rep_path.read_bytes())
    ana = rep['anatomy']
    nudges = len(m['metadata'].get('contactPolish', {}).get('pressDepthNotes', []))
    T = runpy.run_path(str(ROOT / 'tasks/trial-finger-anatomy.py'))
    sch = T['BakedSchedule'](m)
    hs = {s: T['HandSolver'](h, kb, sch, overlay) for s, h in hands.items()}
    poses = {s: np.asarray(h['dofs'], dtype=float) for s, h in m['hands'].items()}
    nf = len(sch.times)
    dt = m['step']

    fid = {
        'expectedNotes': len(m.get('notes', ())),
        'actualNotes': len(m.get('notes', ())),
        'missingNotes': 0,
        'extraNotes': 0,
        'audioOnDriftMaxMs': 0.0,
        'audioOffDriftMaxMs': 0.0,
        'audioDriftMaxMs': 0.0,
        'worstAudioOff': {},
    }
    if src_midi is not None and src_midi.exists():
        fid = _compare_audio_fidelity(src_midi, m.get('notes', []))

    # Full-frame GPU collision scan (externalKeyMm + handsMm)
    contacts_by_s = {s: [c for c in m['contacts'] if c['hand'] == s] for s in poses}
    contact_by_nid = {c['noteId']: c for c in m['contacts']}
    notes_list = m.get('notes', [])
    missing_contacts = sum(1 for n in notes_list if n['id'] not in contact_by_nid)
    max_touch_lag_ms = 0.0
    touch_after_audio_cnt = 0
    worst_touch_lag: dict = {}
    max_strike_lag_ms = 0.0
    strike_after_audio_cnt = 0
    worst_strike_lag: dict = {}
    for n in notes_list:
        c = contact_by_nid.get(n['id'])
        if not c:
            continue
        t_snd = float(n['on'])
        t_touch = float(c['phases']['press'][0])
        t_strike = float(c['phases']['hold'][0])
        tlag = (t_touch - t_snd) * 1000.0
        slag = (t_strike - t_snd) * 1000.0
        if tlag > 1.0:
            touch_after_audio_cnt += 1
        if slag > 1.0:
            strike_after_audio_cnt += 1
        if tlag > max_touch_lag_ms or not worst_touch_lag:
            if tlag > max_touch_lag_ms:
                max_touch_lag_ms = tlag
            if not worst_touch_lag or tlag >= worst_touch_lag.get('touchLagMs', -1e9):
                worst_touch_lag = {
                    'note': n['id'], 'hand': c.get('hand'), 'finger': c.get('finger'),
                    'pitch': int(n['pitch']), 'soundOn': round(t_snd, 4),
                    'touchT': round(t_touch, 4), 'strikeT': round(t_strike, 4),
                    'touchLagMs': round(tlag, 2), 'strikeLagMs': round(slag, 2),
                }
        if slag > max_strike_lag_ms or not worst_strike_lag:
            if slag > max_strike_lag_ms:
                max_strike_lag_ms = slag
            if not worst_strike_lag or slag >= worst_strike_lag.get('strikeLagMs', -1e9):
                worst_strike_lag = {
                    'note': n['id'], 'hand': c.get('hand'), 'finger': c.get('finger'),
                    'pitch': int(n['pitch']), 'soundOn': round(t_snd, 4),
                    'touchT': round(t_touch, 4), 'strikeT': round(t_strike, 4),
                    'touchLagMs': round(tlag, 2), 'strikeLagMs': round(slag, 2),
                }

    mine = {s: [set() for _ in range(nf)] for s in poses}
    for s in poses:
        for c in contacts_by_s[s]:
            ki = int(c['keyId'][3:]) - 21
            a = max(0, int(sch.times.searchsorted(c['phases']['press'][0] - .02, side='left')))
            b = min(nf, int(sch.times.searchsorted(c['phases']['release'][1] + .02, side='right')))
            for fi in range(a, b):
                mine[s][fi].add(ki)
    col_gpu = _collisions_batch_gpu(hs, kb, sch, poses, np.arange(nf, dtype=int), mine)
    ext_key_mm = 0.0
    hands_mm = 0.0
    worst_ext = {'hand': None, 'finger': None, 't': None, 'mm': 0.0}
    for s in poses:
        arr_k = col_gpu[s][:, :, 0] * 1000.0
        fi_k, f_k = np.unravel_index(int(np.argmax(arr_k)), arr_k.shape)
        val_k = float(arr_k[fi_k, f_k])
        if val_k > ext_key_mm:
            ext_key_mm = val_k
            worst_ext = {'hand': s, 'finger': int(f_k) + 1, 't': round(float(sch.times[fi_k]), 3), 'mm': round(val_k, 2)}
        hands_mm = max(hands_mm, float(col_gpu[s][:, :, 1].max()) * 1000.0)

    max_curl = 0.0
    max_jvel = 0.0
    worst_jvel = {'hand': None, 't': None, 'degS': 0.0}
    worst_curl = {'hand': None, 'finger': None, 't': None, 'deg': 0.0}
    hyper_mcp = 0
    for s in ('L', 'R'):
        th = g.TorchHand(hs[s], torch.device('cuda'))
        with torch.no_grad():
            _, _, _, ext = th.geometry(torch.as_tensor(poses[s], dtype=torch.float32, device='cuda'), extra=True, need_tips=False, need_tip_c=False)
            curl = g.distal_curl_deg(ext[1][:, 1:, :, 1], ext[2]).cpu().numpy()
            ci, cf = np.unravel_index(int(np.argmax(curl)), curl.shape)
            if float(curl[ci, cf]) > max_curl:
                max_curl = float(curl[ci, cf])
                worst_curl = {'hand': s, 'finger': int(cf) + 2, 't': round(float(sch.times[ci]), 3), 'deg': round(max_curl, 1)}
        jv = np.max(np.abs(np.diff(poses[s][:, 3:], axis=0)), axis=1) / dt * 180.0 / np.pi
        ji = int(np.argmax(jv))
        if float(jv[ji]) > max_jvel:
            max_jvel = float(jv[ji])
            worst_jvel = {'hand': s, 't': round(float(sch.times[ji + 1]), 3), 'degS': round(max_jvel, 0)}
        hyper_mcp += int((np.rad2deg(poses[s][:, [16, 19, 22, 25]]).min(axis=1) < -1.0).sum())

    mesh_coll_mm = mesh_comp_mm = None
    if run_mesh:
        mesh_res = metrics.mesh_check(dict(m, _dofs=poses), {'schedule': sch, 'kb': kb, 'hands': hands}, hs, 1 / 120)
        mesh_coll_mm = round(float(mesh_res['collision']['depthMm']), 2)
        mesh_comp_mm = round(float(mesh_res['contactCompression']['depthMm']), 2)

    gap_items = list(ana['strikeGapByNoteMm'].items())
    gaps = [v for _, v in gap_items]
    within15 = sum(v <= 1.5 for v in gaps)
    worst_gap = {'note': None, 'hand': None, 'finger': None, 't': None, 'mm': 0.0}
    if gap_items:
        gnid, gmm = max(gap_items, key=lambda kv: kv[1])
        gc = contact_by_nid.get(gnid, {})
        worst_gap = {
            'note': gnid, 'hand': gc.get('hand'), 'finger': gc.get('finger'),
            't': round(float(gc.get('phases', {}).get('hold', [0.0])[0]), 3) if gc else None,
            'mm': round(float(gmm), 2),
        }
    wh = ana.get('worstHold') or {}
    worst_slip = {
        'note': wh.get('note'), 'hand': wh.get('hand'), 'finger': wh.get('finger'),
        't': round(float(wh['time']), 3) if wh.get('time') is not None else None,
        'mm': round(float(wh.get('mm') or ana['holdSlipMm'] or 0.0), 2),
    }
    res = {
        'tag': tag,
        'notes': len(gaps),
        'expectedNotes': fid['expectedNotes'],
        'actualNotes': fid['actualNotes'],
        'missingNotes': fid['missingNotes'],
        'extraNotes': fid['extraNotes'],
        'missingContacts': missing_contacts,
        'within15': within15,
        'within1_5': f"{within15}/{len(gaps)} ({100.0 * within15 / max(1, len(gaps)):.1f}%)",
        'within1_5_pct': 100.0 * within15 / max(1, len(gaps)),
        'strikeGapMm': round(float(ana['strikeGapMm'] or 0.0), 2),
        'holdSlipMm': round(float(ana['holdSlipMm'] or 0.0), 2),
        'fingerOverlapMm': round(float(ana['fingerProxyOverlapMm'] or 0.0), 2),
        'extKeyMm': round(ext_key_mm, 2),
        'handsMm': round(hands_mm, 2),
        'backHeldPct': round(float(ana['backwardHeldPercent'] or 0.0), 2),
        'maxCurlDeg': round(max_curl, 1),
        'hyperMCP': hyper_mcp,
        'maxJvelDegS': round(max_jvel, 0),
        'audioOnDriftMaxMs': round(fid['audioOnDriftMaxMs'], 2),
        'audioOffDriftMaxMs': round(fid['audioOffDriftMaxMs'], 2),
        'audioDriftMaxMs': round(fid['audioDriftMaxMs'], 2),
        'worstAudioOff': fid['worstAudioOff'],
        'audioToTouchMaxMs': round(max_touch_lag_ms, 2),
        'touchAfterAudioCount': touch_after_audio_cnt,
        'worstTouchLag': worst_touch_lag,
        'audioToStrikeMaxMs': round(max_strike_lag_ms, 2),
        'strikeAfterAudioCount': strike_after_audio_cnt,
        'worstStrikeLag': worst_strike_lag,
        'worstGap': worst_gap,
        'worstSlip': worst_slip,
        'worstExtKey': worst_ext,
        'worstJvel': worst_jvel,
        'worstCurl': worst_curl,
        'nudges': nudges,
        'cgFallbacks': cg_fb,
        'meshCollMm': mesh_coll_mm,
        'meshCompMm': mesh_comp_mm,
        'wallS': round(wall_s, 1),
    }
    mesh_str = f" meshColl={mesh_coll_mm}mm meshComp={mesh_comp_mm}mm" if run_mesh else ""
    print(
        f"  L2 {tag:30s} wall={res['wallS']:5.1f}s within1.5={res['within1_5']:15s} "
        f"miss={res['missingNotes']}/{res['extraNotes']} onD={res['audioOnDriftMaxMs']:.2f}ms offD={res['audioOffDriftMaxMs']:.2f}ms "
        f"touchLag={res['audioToTouchMaxMs']:.1f}ms({touch_after_audio_cnt}) strikeLag={res['audioToStrikeMaxMs']:.1f}ms "
        f"gap={res['strikeGapMm']:.2f}mm({worst_gap['hand']}{worst_gap['finger']}@{worst_gap['t']}s) "
        f"slip={res['holdSlipMm']:.2f}mm({worst_slip['hand']}{worst_slip['finger']}@{worst_slip['t']}s) "
        f"ff={res['fingerOverlapMm']:.2f}mm extK={res['extKeyMm']:.2f}mm hands={res['handsMm']:.2f}mm "
        f"maxCurl={res['maxCurlDeg']:.1f}d hMCP={res['hyperMCP']:2d} jvel={res['maxJvelDegS']:.0f}d/s "
        f"nudges={nudges:2d} cgFB={cg_fb}{mesh_str}",
        flush=True,
    )
    return res


def _assert_qa_gates(results: list[dict], *, raise_on_fail: bool = True) -> list[str]:
    failures: list[str] = []
    for r in results:
        tag = r['tag']
        if 'pipelineError' in r:
            failures.append(f"{tag}: pipelineError={r['pipelineError']}")
            continue
        if r['cgFallbacks'] != 0:
            failures.append(f"{tag}: cgFallbacks={r['cgFallbacks']} != 0")
        if r['missingNotes'] != 0 or r['extraNotes'] != 0 or r['missingContacts'] != 0:
            failures.append(
                f"{tag}: note/contact parity miss={r['missingNotes']} extra={r['extraNotes']} missContacts={r['missingContacts']}"
            )
        if r['audioOnDriftMaxMs'] > 1.5 or r['audioOffDriftMaxMs'] > 1.5:
            failures.append(
                f"{tag}: audioDrift on={r['audioOnDriftMaxMs']}ms off={r['audioOffDriftMaxMs']}ms > 1.5ms ({r['worstAudioOff']})"
            )
        if r['notes'] >= 40:
            if r['within1_5_pct'] < 98.5:
                wg = r['worstGap']
                failures.append(f"{tag}: within1_5_pct={r['within1_5_pct']:.1f}% < 98.5% (worstGap {wg})")
        elif (r['notes'] - r['within15']) > 1:
            wg = r['worstGap']
            failures.append(f"{tag}: missed_1_5={r['notes'] - r['within15']} > 1 on {r['notes']} notes (worstGap {wg})")
        if r['strikeGapMm'] > 2.5:
            failures.append(f"{tag}: strikeGapMm={r['strikeGapMm']}mm > 2.5mm ({r['worstGap']})")
        if r['holdSlipMm'] > 3.0:
            failures.append(f"{tag}: holdSlipMm={r['holdSlipMm']}mm > 3.0mm ({r['worstSlip']})")
        if r['fingerOverlapMm'] > 2.5:
            failures.append(f"{tag}: fingerOverlapMm={r['fingerOverlapMm']}mm > 2.5mm")
        ext_lim = 9.5 if tag == 'sa_full' else 8.0
        if r['extKeyMm'] > ext_lim:
            failures.append(f"{tag}: extKeyMm={r['extKeyMm']}mm > {ext_lim}mm ({r['worstExtKey']})")
        if r['handsMm'] > 2.5:
            failures.append(f"{tag}: handsMm={r['handsMm']}mm > 2.5mm")
        if r['backHeldPct'] != 0.0:
            failures.append(f"{tag}: backHeldPct={r['backHeldPct']}% != 0.0%")
        if r['maxCurlDeg'] > 96.0:
            failures.append(f"{tag}: maxCurlDeg={r['maxCurlDeg']}d > 96.0d ({r['worstCurl']})")
    if raise_on_fail:
        assert not failures, 'QA regression gate failure(s):\n  ' + '\n  '.join(failures)
    return failures


def run_gpu_slices(
    synth_paths: list[Path],
    *,
    run_full_sa: bool = False,
    slice_filter: set[str] | None = None,
    corpus_slices: list[tuple[str, Path, float, float]] | tuple = (),
    include_hard: bool = False,
    include_default: bool = True,
    run_std: bool = True,
    fail_on_pipeline_error: bool = True,
) -> list[dict]:
    py_gpu = str(ROOT / '.venv-gpu/Scripts/python.exe')
    T = runpy.run_path(str(ROOT / 'tasks/trial-finger-anatomy.py'))
    kb = T['Keyboard']()
    hands = T['load_hands'](kb.layout, 'v8')[0]
    overlay = T['load_overlay'](hands)

    created_files: list[Path] = []
    results = []
    try:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            jobs: list[tuple[str, Path, float | None, float | None]] = []
            slice_specs: list[tuple[str, Path, float, float]] = []
            if include_default:
                slice_specs.extend(REAL_GPU_SLICES)
            slice_specs.extend(corpus_slices)
            if include_hard:
                slice_specs.extend(HARD_GPU_SLICES)
            for tag, midi_p, t0, t1 in slice_specs:
                if slice_filter and tag not in slice_filter:
                    continue
                slice_mid = tmp / f'stress-{tag}.mid'
                _slice_midi(midi_p, slice_mid, t0, t1)
                jobs.append((tag, slice_mid, None, None))
            if run_std:
                for sp in synth_paths:
                    if sp.name in STD_GPU_NAMES and (not slice_filter or sp.stem in slice_filter):
                        jobs.append((sp.stem, sp, None, None))
            if run_full_sa and (not slice_filter or 'sa_full' in slice_filter):
                jobs.append(('sa_full', ROOT / 'external/runs/studio-edits/studio-Spirited-Away---Inochi-no-Na-250ba9.mid', None, None))

            for tag, midi_p, _, _ in jobs:
                final = f'stress-{tag}'
                created_files.extend([
                    OUT_DIR / f'{final}.motion.json',
                    OUT_DIR / f'{final}.report.json',
                    SOLVER_DIR / 'runs-generator/refine' / f'own-{final}.npz',
                ])
                env = os.environ.copy()
                env.update({'SDL_VIDEODRIVER': 'dummy', 'SDL_AUDIODRIVER': 'dummy', 'OWN_EVAL': '0'})
                ts0 = time.perf_counter()
                p = subprocess.run([
                    py_gpu, str(ROOT / 'tasks/run-own-pipeline.py'), str(midi_p), final, '--rig', 'v8',
                ], cwd=ROOT, env=env, capture_output=True, text=True)
                wall = time.perf_counter() - ts0
                if p.returncode != 0:
                    if fail_on_pipeline_error:
                        assert p.returncode == 0, p.stdout + p.stderr
                    err_lines = [ln for ln in (p.stderr or p.stdout).strip().splitlines() if ln.strip()][-6:]
                    print(f"  L2 {tag:30s} wall={wall:5.1f}s PIPELINE_ERROR: {' | '.join(err_lines)}", flush=True)
                    results.append({'tag': tag, 'pipelineError': err_lines, 'wallS': round(wall, 1)})
                    continue
                cg_fb = (p.stdout + p.stderr).count('CUDAGraph capture fallback')
                if tag == 'sa_full':
                    print('\n=== FULL SPIRITED AWAY PIPELINE LOG ===', flush=True)
                    for ln in p.stdout.splitlines():
                        if any(k in ln for k in ('[PIPELINE_STAGE', 'own_gen:', 'refine plan:', 'window ', 'travel:', 'Presses corrected:', 'fused pipeline complete:')):
                            print(' ', ln, flush=True)
                res = inspect_motion_qa(
                    tag, OUT_DIR / f'{final}.motion.json', OUT_DIR / f'{final}.report.json',
                    kb, hands, overlay, src_midi=midi_p, run_mesh=(tag in MESH_AUDIT_TAGS), wall_s=wall, cg_fb=cg_fb,
                )
                results.append(res)
    finally:
        for fp in created_files:
            if fp.exists():
                fp.unlink()
    return results


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--layer1-only', action='store_true')
    ap.add_argument('--full-sa', action='store_true', help='Also run full 4m14s Spirited Away benchmark via fused pipeline')
    ap.add_argument('--slices', type=str, default='', help='Optional comma-separated subset of L2 slice tags to run')
    ap.add_argument('--corpus-dev-only', action='store_true', help='Run L1 on dev corpus (+ Titanic) and L2 GPU ONLY on dev corpus slices')
    ap.add_argument('--eval-heldout', action='store_true', help='Explicitly evaluate sealed heldout split ONLY')
    ap.add_argument('--include-hard', action='store_true', help='Include hard-piece GPU slices (titanic_hard) in Layer 2')
    ap.add_argument('--no-fail-gates', action='store_true', help='Report QA gate findings without aborting')
    ap.add_argument('--skip-l1', action='store_true', help='Skip Layer 1 and jump straight to Layer 2 GPU slices')
    ap.add_argument('--json-out', type=Path, default=None, help='Optional JSON file to save QA results')
    ap.add_argument('--inspect-motion', nargs=2, metavar=('MOTION_JSON', 'SRC_MIDI'), help='Run QA inspection on an existing .motion.json + source .mid')
    args = ap.parse_args()

    if args.inspect_motion:
        motion_p, src_p = Path(args.inspect_motion[0]), Path(args.inspect_motion[1])
        rep_p = motion_p.with_name(motion_p.name.replace('.motion.json', '.report.json'))
        m_hdr = json.loads(motion_p.read_bytes())
        rig = m_hdr['metadata']['rigRevision'].rsplit('-', 1)[1]
        T = runpy.run_path(str(ROOT / 'tasks/trial-finger-anatomy.py'))
        kb = T['Keyboard']()
        hands = T['load_hands'](kb.layout, rig)[0]
        overlay = T['load_overlay'](hands)
        res = inspect_motion_qa(motion_p.stem, motion_p, rep_p, kb, hands, overlay, src_midi=src_p, run_mesh=False)
        print(json.dumps(res, indent=2), flush=True)
        if args.json_out:
            args.json_out.parent.mkdir(parents=True, exist_ok=True)
            args.json_out.write_text(json.dumps(res, indent=2), encoding='utf-8')
        return

    split = 'heldout' if args.eval_heldout else 'dev'
    corpus = _discover_corpus_midis(split)
    corpus_slices = _load_or_select_corpus_slices(split) if (args.corpus_dev_only or args.eval_heldout or corpus) else []
    with tempfile.TemporaryDirectory() as td:
        synth = [] if (args.corpus_dev_only or args.eval_heldout) else make_synthetic_midis(Path(td))
        if args.eval_heldout:
            all_l1 = corpus
            l1_desc = f'{len(corpus)} HELDOUT CORPUS'
        elif args.corpus_dev_only:
            titanic = ROOT / 'external/runs/natural-round3-check/titanic-excerpt.mid'
            all_l1 = ([titanic] if titanic.exists() else []) + corpus
            l1_desc = f'1 TITANIC + {len(corpus)} DEV CORPUS'
        else:
            all_l1 = REAL_MIDIS + corpus + synth
            l1_desc = f'{len(REAL_MIDIS)} REAL + {len(corpus)} DEV CORPUS + {len(synth)} STANDARD PIANO GENRES'
        if args.skip_l1:
            l1 = []
        else:
            print(f'=== LAYER 1 ({split.upper()}): {l1_desc} ===', flush=True)
            l1 = audit_layer1(all_l1, raise_on_fail=not args.no_fail_gates)
        if args.layer1_only:
            if args.json_out:
                args.json_out.parent.mkdir(parents=True, exist_ok=True)
                args.json_out.write_text(json.dumps({'layer1': l1}, indent=2), encoding='utf-8')
            return
        flt = {s.strip() for s in args.slices.split(',') if s.strip()} or None
        include_default = not (args.corpus_dev_only or args.eval_heldout)
        run_std = include_default
        include_hard = args.include_hard or bool(flt and any(t in flt for t, *_ in HARD_GPU_SLICES))
        base_count = (
            (len(REAL_GPU_SLICES) if include_default else 0)
            + len(corpus_slices)
            + (len(HARD_GPU_SLICES) if include_hard else 0)
            + (len(STD_GPU_NAMES) if run_std else 0)
            + int(args.full_sa)
        )
        n_l2 = len(flt) if flt else base_count
        print(f'\n=== LAYER 2 ({split.upper()}): {n_l2} GPU SLICES (FUSED 3-STAGE PIPELINE) ===', flush=True)
        l2 = run_gpu_slices(
            synth,
            run_full_sa=args.full_sa,
            slice_filter=flt,
            corpus_slices=corpus_slices,
            include_hard=include_hard,
            include_default=include_default,
            run_std=run_std,
            fail_on_pipeline_error=not args.no_fail_gates,
        )
        gate_failures = _assert_qa_gates(l2, raise_on_fail=not args.no_fail_gates)
        if gate_failures:
            print('\nLAYER 2 QA GATE FINDINGS (non-fatal):', '\n  ' + '\n  '.join(gate_failures), flush=True)
        if args.json_out:
            args.json_out.parent.mkdir(parents=True, exist_ok=True)
            args.json_out.write_text(
                json.dumps({'split': split, 'layer1': l1, 'layer2': l2, 'gateFailures': gate_failures}, indent=2),
                encoding='utf-8',
            )
        print('\nSUMMARY L1 OK:', len(l1), 'MIDIs | L2 OK:', len(l2), 'runs', flush=True)


if __name__ == '__main__':
    main()
