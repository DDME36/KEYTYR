"""CPU & baked verification for general hand-allocation lookahead and wrist pre-shift.

Run on CPU under the exporter environment:
  uv run --offline --no-project --python 3.12 --with pygame --with pretty-midi python tasks/test-natural-hand-split.py
  uv run --offline --no-project --python 3.12 --with pygame --with pretty-midi python tasks/test-natural-hand-split.py --compare-modes
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
EXPORTER_DIR = ROOT / 'external/3D-piano-animator'
SOLVER_DIR = ROOT / 'handoff-bundle/hand-solver'
CHECK_DIR = ROOT / 'external/runs/natural-hand-split-check'
BOYD_MIDI = Path(r'C:\Users\satay\Downloads\สักวันหนึ่ง_Boyd_Marisa.mid')
FUR_ELISE_MIDI = ROOT / 'external/for_elise/dataset/112/midi.mid'
OUT_DIR = SOLVER_DIR / 'runs-generator/out-hthesia'

MODES = ('baseline', 'wrist', 'assist', 'both')
V8_MAX_WK = 8.0


def _load_exporter():
    import pretty_midi
    if str(EXPORTER_DIR) not in sys.path:
        sys.path.insert(0, str(EXPORTER_DIR))
    import fingering as fg
    from export3d import Export
    return pretty_midi, fg, Export


def _write_single_track_probe(path: Path, notes_spec: list[tuple[int, float, float, int]]) -> None:
    pretty_midi, _, _ = _load_exporter()
    pm = pretty_midi.PrettyMIDI(resolution=480, initial_tempo=120.0)
    inst = pretty_midi.Instrument(0, name='Piano')
    for pitch, start, end, vel in notes_spec:
        inst.notes.append(pretty_midi.Note(velocity=vel, pitch=pitch, start=start, end=end))
    pm.instruments.append(inst)
    path.parent.mkdir(parents=True, exist_ok=True)
    pm.write(str(path))


def _write_boyd_excerpt(src: Path, dst: Path, win_start: float, win_end: float, lead_in: float = 0.50) -> None:
    pretty_midi, _, _ = _load_exporter()
    pm_src = pretty_midi.PrettyMIDI(str(src))
    pm_dst = pretty_midi.PrettyMIDI(resolution=480, initial_tempo=120.0)
    max_end = lead_in
    shift = lead_in - win_start
    for src_inst in pm_src.instruments:
        if src_inst.is_drum or not src_inst.notes:
            continue
        dst_inst = pretty_midi.Instrument(src_inst.program, is_drum=False, name=src_inst.name)
        for n in sorted(src_inst.notes, key=lambda x: (x.start, x.pitch)):
            if n.end > win_start + 1e-4 and n.start < win_end - 1e-4:
                st = max(win_start, n.start) + shift
                en = max(st + 0.03, n.end + shift)
                max_end = max(max_end, en)
                dst_inst.notes.append(pretty_midi.Note(velocity=int(n.velocity), pitch=int(n.pitch), start=st, end=en))
        # Preserve initial sustain state and in-window CC64 events
        prior_cc64 = [c for c in src_inst.control_changes if c.number == 64 and c.time < win_start]
        if prior_cc64 and prior_cc64[-1].value >= 64:
            dst_inst.control_changes.append(pretty_midi.ControlChange(number=64, value=int(prior_cc64[-1].value), time=0.0))
        for c in src_inst.control_changes:
            if c.number == 64 and win_start <= c.time <= win_end:
                dst_inst.control_changes.append(pretty_midi.ControlChange(number=64, value=int(c.value), time=c.time + shift))
        pm_dst.instruments.append(dst_inst)
    tail_t = max_end + 0.05
    for dst_inst in pm_dst.instruments:
        if any(c.value >= 64 for c in dst_inst.control_changes):
            dst_inst.control_changes.append(pretty_midi.ControlChange(number=64, value=0, time=tail_t))
    dst.parent.mkdir(parents=True, exist_ok=True)
    pm_dst.write(str(dst))


def ensure_test_midis() -> dict[str, Path]:
    CHECK_DIR.mkdir(parents=True, exist_ok=True)
    held_bass_open = [
        (40, 0.40, 2.20, 74),  # E2 held bass
        (67, 0.40, 0.75, 74),  # G4 opening RH
        (47, 1.00, 1.16, 72),  # B2 chord low
        (55, 1.00, 1.16, 76),  # G3 chord top (15 st / 9.0 wk above held E2)
    ]
    free_path = CHECK_DIR / 'held-bass-rh-free.mid'
    busy_path = CHECK_DIR / 'held-bass-rh-busy.mid'
    _write_single_track_probe(free_path, held_bass_open + [
        (64, 2.00, 2.40, 72),  # RH rests after 1.16, enters gently at 2.00
    ])
    _write_single_track_probe(busy_path, held_bass_open + [
        (76, 1.20, 1.38, 82),  # E5 200 ms after chord onset / 40 ms after chord release (12 wk jump from G3)
        (79, 1.40, 1.58, 82),
        (83, 1.60, 1.78, 84),
        (88, 1.80, 2.20, 86),
    ])
    paths = {'held-bass-rh-free': free_path, 'held-bass-rh-busy': busy_path}
    if BOYD_MIDI.exists():
        b96 = CHECK_DIR / 'boyd-96-excerpt.mid'
        b110 = CHECK_DIR / 'boyd-110-excerpt.mid'
        _write_boyd_excerpt(BOYD_MIDI, b96, 93.5, 100.5, lead_in=0.50)
        _write_boyd_excerpt(BOYD_MIDI, b110, 107.5, 114.0, lead_in=0.50)
        paths['boyd-96-excerpt'] = b96
        paths['boyd-110-excerpt'] = b110
    if FUR_ELISE_MIDI.exists():
        paths['for-elise-112'] = FUR_ELISE_MIDI
    return paths


def inspect_export(midi_path: Path, max_print_notes: int = 30) -> dict:
    _, fg, Export = _load_exporter()
    ex = Export(str(midi_path))
    events = []
    held_conflicts = []
    hand_stats = {}

    for side in ('L', 'R'):
        a = ex.hands.get(side)
        if not a:
            continue
        # Check that no single finger holds two distinct keys at once (outside double_ok pairs)
        for f, ns in a.by_finger.items():
            pairs = sorted(zip(a.finger_starts[f], a.finger_ends[f], ns), key=lambda x: x[0])
            for (s0, e0, n0), (s1, e1, n1) in zip(pairs, pairs[1:]):
                if abs(s1 - s0) < 0.01 and a.pair_key.get(id(n0)) == a.pair_key.get(id(n1)) and a.pair_key.get(id(n0)) is not None:
                    continue
                if e0 > s1 + 1e-4:
                    held_conflicts.append({
                        'hand': side, 'finger': f,
                        'pitch0': n0.pitch, 'end0': round(e0, 4),
                        'pitch1': n1.pitch, 'start1': round(s1, 4),
                        'overlapMs': round((e0 - s1) * 1000, 1),
                    })

        perf_sorted = sorted(a.performance, key=lambda x: (x[0], x[2].pitch))
        # Group into chords to measure physical spans, free windows, and travel speeds
        cgroups = []
        for pr, rel, n in perf_sorted:
            if cgroups and abs(pr - cgroups[-1][0]) <= 0.035:
                cgroups[-1][1].append((pr, rel, n))
            else:
                cgroups.append([pr, [(pr, rel, n)]])
        wide_chords = []
        max_req_speed = 0.0
        max_span_wk = 0.0
        for gi, (pr_t, items) in enumerate(cgroups):
            ps = [n.pitch for _, _, n in items]
            held_ps = [n.pitch for pr0, rel0, n in perf_sorted if pr0 < pr_t - 0.035 and rel0 > pr_t + 0.03]
            span_strike_wk = round(fg.key_pos(max(ps)) - fg.key_pos(min(ps)), 2)
            all_ps = ps + held_ps
            span_held_wk = round(fg.key_pos(max(all_ps)) - fg.key_pos(min(all_ps)), 2)
            max_span_wk = max(max_span_wk, span_strike_wk, span_held_wk)
            if span_strike_wk > V8_MAX_WK or span_held_wk > V8_MAX_WK:
                reasons = []
                if span_strike_wk > V8_MAX_WK:
                    reasons.append('exceeds_v8_span_strike')
                if span_held_wk > V8_MAX_WK:
                    reasons.append('exceeds_v8_span_held')
                if len(items) > 5:
                    reasons.append('over_5_notes')
                wide_chords.append({
                    'time': round(pr_t, 4),
                    'pitches': ps,
                    'heldPitches': held_ps,
                    'spanStrikeWk': span_strike_wk,
                    'spanWithHeldWk': span_held_wk,
                    'reasons': reasons,
                })
            if gi > 0:
                prev_items = cgroups[gi - 1][1]
                prev_on = cgroups[gi - 1][0]
                prev_rel = max(r for _, r, _ in prev_items)
                free_before = round(pr_t - prev_rel, 4)
                dt_on = max(1e-3, pr_t - prev_on)
                prev_ps = [n.pitch for _, _, n in prev_items]
                travel_wk = round(max(0.0, fg.key_pos(min(ps)) - (fg.key_pos(max(prev_ps)) - 4.0),
                                      fg.key_pos(min(prev_ps)) - (fg.key_pos(max(ps)) - 4.0)), 2)
                req_mps = round(1.875 * travel_wk * fg.WHITE_KEY_M / dt_on, 2) if travel_wk > 0 else 0.0
                max_req_speed = max(max_req_speed, req_mps)

        hand_stats[side] = {
            'notes': len(perf_sorted),
            'rolled': a.rolled,
            'delayed': a.delayed,
            'maxSpanWk': round(max_span_wk, 2),
            'maxReqSpeedMps': round(max_req_speed, 2),
            'wideOrUnreachable': wide_chords,
        }

        for pr, rel, n in perf_sorted:
            stagger_ms = round((pr - n.start) * 1000, 1)
            events.append({
                'pitch': n.pitch,
                'soundStart': round(n.start, 4),
                'soundEnd': round(n.end, 4),
                'velocity': int(n.velocity),
                'press': round(pr, 4),
                'release': round(rel, 4),
                'staggerMs': stagger_ms,
                'hand': side,
                'finger': int(a.finger_for(n)),
                'keyPosWk': round(fg.key_pos(n.pitch), 2),
            })

    events.sort(key=lambda e: (e['soundStart'], e['pitch']))
    rolled_notes = [e for e in events if abs(e['staggerMs']) > 2.0]
    unreachable_notes = []
    for e in rolled_notes:
        unreachable_notes.append({'time': e['soundStart'], 'pitch': e['pitch'], 'hand': e['hand'],
                                  'finger': e['finger'], 'reason': 'rolled_stagger', 'staggerMs': e['staggerMs']})
    for side, st in hand_stats.items():
        for w in st['wideOrUnreachable']:
            unreachable_notes.append({'time': w['time'], 'pitches': w['pitches'], 'heldPitches': w['heldPitches'],
                                      'hand': side, 'spanStrikeWk': w['spanStrikeWk'], 'spanWithHeldWk': w['spanWithHeldWk'],
                                      'reason': ','.join(w['reasons'])})

    import hand_split
    return {
        'midi': midi_path.name,
        'mode': hand_split.plan_mode(),
        'noteCount': len(events),
        'pedalsCount': len(ex.song.controls),
        'heldConflicts': held_conflicts,
        'handStats': hand_stats,
        'rolledNotesCount': len(rolled_notes),
        'unreachableOrStaggered': unreachable_notes,
        'events': events if len(events) <= max_print_notes else [],
    }


def print_report(rep: dict) -> None:
    print(f"\n[{rep['mode']}] {rep['midi']} (notes={rep['noteCount']}, rolled={rep['rolledNotesCount']}, conflicts={len(rep['heldConflicts'])})")
    for side in ('L', 'R'):
        st = rep['handStats'].get(side)
        if st:
            print(f"  {side}: notes={st['notes']} rolled={st['rolled']} delayed={st['delayed']} maxSpan={st['maxSpanWk']:.2f}wk maxSpeed={st['maxReqSpeedMps']:.2f}m/s")
    if rep['heldConflicts']:
        print('  HELD CONFLICTS:', rep['heldConflicts'])
    if rep['unreachableOrStaggered']:
        print('  UNREACHABLE / STAGGERED:', rep['unreachableOrStaggered'][:6])
    for e in rep['events']:
        print(f"    t={e['soundStart']:6.3f}..{e['soundEnd']:6.3f} (pr={e['press']:6.3f}, rel={e['release']:6.3f}, dt={e['staggerMs']:+5.1f}ms) | {e['hand']}{e['finger']} Key{e['pitch']} v={e['velocity']}")


def verify_baked(midi_path: Path, motion_path: Path, mode: str) -> None:
    _, _, Export = _load_exporter()
    os.environ['NATURAL_HAND_PLAN_MODE'] = mode
    ex = Export(str(midi_path))
    motion = json.loads(motion_path.read_bytes())

    sys.path.insert(0, str(SOLVER_DIR))
    from midi_io import read_midi  # noqa: E402
    midi_notes, midi_pedals, _ = read_midi(str(midi_path))
    m_notes = sorted(motion['notes'], key=lambda x: (x['on'], x['pitch']))
    r_notes = sorted(midi_notes, key=lambda x: (x['on'], x['pitch']))
    assert len(m_notes) == len(r_notes), f"Note count mismatch: {len(m_notes)} != {len(r_notes)}"
    for a, b in zip(m_notes, r_notes):
        assert a['pitch'] == b['pitch'], (a, b)
        assert abs(a['on'] - b['on']) < 1e-4, (a, b)
        assert abs(a['off'] - b['off']) < 1e-4, (a, b)
        assert abs(a['velocity'] - b['velocity']) < 0.02, (a, b)
    assert len(motion.get('pedals', [])) == len(midi_pedals), (len(motion.get('pedals', [])), len(midi_pedals))

    # Build lookup of planned Export (hand, finger) by (round(start, 3), pitch)
    planned = {}
    for h, anim in ex.hands.items():
        for _, _, n in anim.performance:
            planned.setdefault((round(n.start, 3), int(n.pitch)), []).append((h, anim.finger_for(n)))

    by_id = {n['id']: n for n in motion['notes']}
    hand_mismatches = []
    finger_mismatches = []
    by_slot = defaultdict(list)
    for c in motion['contacts']:
        n = by_id[c['noteId']]
        key = (round(n['on'], 3), int(n['pitch']))
        exp_list = planned.get(key) or planned.get((round(n['on'] + 0.001, 3), int(n['pitch']))) or planned.get((round(n['on'] - 0.001, 3), int(n['pitch'])))
        if exp_list:
            exp_hands = [x[0] for x in exp_list]
            exp_fingers = [x[1] for x in exp_list]
            if c['hand'] not in exp_hands:
                hand_mismatches.append((n['on'], n['pitch'], exp_hands, c['hand']))
            if c['finger'] not in exp_fingers:
                finger_mismatches.append((n['on'], n['pitch'], exp_list, (c['hand'], c['finger'])))
        by_slot[(c['hand'], c['finger'])].append((c['phases']['hold'][0], c['phases']['hold'][1], int(n['pitch'])))

    hold_overlaps = []
    for (h, f), spans in by_slot.items():
        spans.sort()
        for (a0, a1, p0), (b0, b1, p1) in zip(spans, spans[1:]):
            if b0 - a0 < 0.025 and abs(p1 - p0) <= 2:
                continue
            if a1 > b0 + 1e-4:
                hold_overlaps.append((h, f, a0, a1, p0, b0, p1))

    assert not hand_mismatches, f"Hand allocation overwritten after planning: {hand_mismatches[:5]}"
    assert not hold_overlaps, f"Physical single-finger overlap in baked motion: {hold_overlaps[:5]}"
    print(json.dumps({
        'verifiedBaked': motion_path.name,
        'mode': mode,
        'notes': len(m_notes),
        'contacts': len(motion['contacts']),
        'pedals': len(motion.get('pedals', [])),
        'handMismatches': len(hand_mismatches),
        'fingerChangesAfterSplit': len(finger_mismatches),
        'fingerChangesSample': finger_mismatches[:5],
        'holdOverlaps': len(hold_overlaps),
    }, indent=2))


def run_bake(midi_path: Path, name: str, mode: str) -> None:
    """Execute the exact bake-natural-midi.ps1 stages with logs redirected to CHECK_DIR."""
    CHECK_DIR.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env.update({
        'PYTHONUTF8': '1',
        'SDL_VIDEODRIVER': 'dummy',
        'SDL_AUDIODRIVER': 'dummy',
        'NATURAL_HAND_PLAN_MODE': mode,
        'REFINE_CHUNK': '1350',
        'OMP_NUM_THREADS': '2',
        'OPENBLAS_NUM_THREADS': '1',
    })
    py = str(ROOT / '.venv-gpu/Scripts/python.exe')
    export_json = ROOT / f'external/runs/{name}-handthesia.json'
    source = f'{name}-v8-source'
    natural = f'{name}-v8-natural'
    travel = f'{natural}-travel'
    weighted = f'{natural}-weighted'
    log_path = CHECK_DIR / f'{name}.log'
    with log_path.open('w', encoding='utf-8') as logf:
        def step(cmd):
            logf.write(f'\n$ {" ".join(str(x) for x in cmd)}\n')
            logf.flush()
            subprocess.check_call([str(x) for x in cmd], cwd=ROOT, env=env, stdout=logf, stderr=subprocess.STDOUT)

        step(['uv', 'run', '--offline', '--no-project', '--python', '3.12', '--with', 'pygame', '--with', 'pretty-midi',
              'python', ROOT / 'external/3D-piano-animator/export3d.py', midi_path, export_json, '--fps', '60', '--start', '0'])
        step([py, ROOT / 'tasks/bake-natural-source.py', export_json, source])
        exp_data = json.loads(export_json.read_bytes())
        end_s = repr((exp_data['frames'] - 1) / exp_data['fps'])
        step([py, ROOT / 'tasks/trial-finger-anatomy.py', source, '0', end_s, '--trial-only', '--out-name', natural,
              '--rig', 'v8', '--focused-holds', '--conflict-fingers', '--articulate-repeats', '--calm-arm',
              '--natural-hand', '--iters', '200', '--no-mesh-audit', '--verbose'])
        step([py, ROOT / 'tasks/restore-natural-score.py', midi_path, OUT_DIR / f'{natural}.motion.json'])
        step([py, ROOT / 'tasks/refine-natural-travel.py', natural, '--out', travel])
        step([py, ROOT / 'tasks/refine-natural-contacts.py', travel, weighted])

    stages_dir = SOLVER_DIR / 'runs-generator/refine' / name
    stages_dir.mkdir(parents=True, exist_ok=True)
    for stg in (source, travel):
        for suf in ('motion', 'report'):
            src_f = OUT_DIR / f'{stg}.{suf}.json'
            if src_f.exists():
                shutil.move(str(src_f), str(stages_dir / f'{stg}.{suf}.json'))
    print(f'Baked [{mode}] {weighted} (log: {log_path.name})', flush=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--compare-modes', action='store_true', help='Compare baseline, wrist, assist, both across all MIDIs')
    ap.add_argument('--mode', choices=MODES, default=None, help='Inspect a single NATURAL_HAND_PLAN_MODE')
    ap.add_argument('--json-out', type=Path, default=None, help='Write JSON report of single-mode run')
    ap.add_argument('--verify-baked', nargs=3, metavar=('MIDI', 'MOTION_JSON', 'MODE'),
                    help='Verify that a baked v8 motion file preserves score, timing, and planned hands')
    ap.add_argument('--run-bake', nargs=3, metavar=('MIDI', 'NAME', 'MODE'),
                    help='Run the full Natural pipeline for one MIDI and log output')
    args = ap.parse_args()

    if args.verify_baked:
        verify_baked(Path(args.verify_baked[0]), Path(args.verify_baked[1]), args.verify_baked[2])
        return
    if args.run_bake:
        run_bake(Path(args.run_bake[0]), args.run_bake[1], args.run_bake[2])
        return

    paths = ensure_test_midis()
    if args.compare_modes:
        summary = {}
        uv_cmd = ['uv', 'run', '--offline', '--no-project', '--python', '3.12', '--with', 'pygame', '--with', 'pretty-midi', 'python', __file__]
        for mode in MODES:
            tmp_json = CHECK_DIR / f'_tmp_{mode}.json'
            subprocess.check_call(uv_cmd + ['--mode', mode, '--json-out', str(tmp_json)], cwd=ROOT)
            summary[mode] = json.loads(tmp_json.read_text(encoding='utf-8'))
            tmp_json.unlink(missing_ok=True)
        out_path = CHECK_DIR / 'cpu-ab-report.json'
        out_path.write_text(json.dumps(summary, indent=2), encoding='utf-8')
        print('\n=== CPU A/B SUMMARY ===')
        for name in paths:
            print(f'\n-- {name} --')
            for mode in MODES:
                r = summary[mode][name]
                l_st = r['handStats'].get('L', {})
                r_st = r['handStats'].get('R', {})
                key_ev = [f"{e['hand']}{e['finger']}@{e['pitch']}(rel={e['release']:.2f},dt={e['staggerMs']:+.0f})"
                          for e in r.get('events', []) if 0.95 <= e['soundStart'] <= 4.10]
                if len(key_ev) > 10:
                    target_t = 3.774 if '96' in name else 3.323
                    key_ev = [f"{e['hand']}{e['finger']}@{e['pitch']}(dt={e['staggerMs']:+.0f})"
                              for e in r['events'] if abs(e['soundStart'] - target_t) < 0.05]
                print(f"  {mode:8s}: rolled={r['rolledNotesCount']} conflicts={len(r['heldConflicts'])} "
                      f"L(span={l_st.get('maxSpanWk', 0):.1f}wk, spd={l_st.get('maxReqSpeedMps', 0):.1f}) "
                      f"R(span={r_st.get('maxSpanWk', 0):.1f}wk, spd={r_st.get('maxReqSpeedMps', 0):.1f}) "
                      f"{'notes=' + str(key_ev) if key_ev else ''}")
        print(f'\nSaved full CPU A/B report: {out_path}')
        return

    if args.mode:
        os.environ['NATURAL_HAND_PLAN_MODE'] = args.mode
    if args.json_out:
        res = {name: inspect_export(p, max_print_notes=40) for name, p in paths.items()}
        args.json_out.write_text(json.dumps(res, indent=2), encoding='utf-8')
        return
    for name, p in paths.items():
        print_report(inspect_export(p, max_print_notes=40))


if __name__ == '__main__':
    main()
