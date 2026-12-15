"""Regression tests for Studio analysis, MIDI export and the short-take input."""
import runpy
import sys
import tempfile
import unittest
from pathlib import Path

import mido

from analyze_midi_notes import SOLVER_DIR, _build_optimization_plan, analyze_raw_midi, export_cleaned_midi

sys.path.insert(0, str(SOLVER_DIR))
from midi_io import piano_strikes, read_midi, trim_restrikes
from midi_note_plan import finger_notes, source_notes


def note(pitch, on=0, off=1, hand='R', channel=0):
    return dict(id=str(pitch), pitch=pitch, on=on, off=off, hand=hand, channel=channel, velocity=0.8)


class AutoFixKeepsMelody(unittest.TestCase):
    @staticmethod
    def n(nid, pitch, on, off, hand='R'):
        return dict(id=nid, pitch=pitch, on=on, off=off, hand=hand, noteName=str(pitch), velocity=0.24)

    @staticmethod
    def red(code, t, hand, ids):
        return dict(severity='red', code=code, t=t, endT=t + 0.06, hand=hand, noteIds=ids)

    def test_melody_under_pedal_held_notes_is_not_cut(self):
        # Fujii 76.1 s: F#5 and G5 still sound (pedal baked into the lengths) over the melody F5 -> D5 on the same finger
        ns = [self.n('fs5', 78, 0.0, 3.0), self.n('g5', 79, 0.2, 3.0), self.n('f5', 77, 0.5, 0.7), self.n('d5', 74, 0.7, 0.9)]
        lh = [self.n(f'l{p}', p, 0.0, 3.0, 'L') for p in (36, 40, 43, 48)]   # left hand full: no swap possible
        plan = _build_optimization_plan(ns + lh, [self.red('SAME_FINGER_CLASH', 0.7, 'R', ['f5', 'd5'])])
        self.assertEqual(plan['recommendedCuts'], [])

    def test_inner_doubled_chord_note_is_still_cut(self):
        rh = [self.n(f'r{p}', p, 2.0, 3.0) for p in (60, 64, 67, 72, 76)]
        lh = [self.n(f'l{p}', p, 2.0, 3.0, 'L') for p in (36, 40, 43, 48)]   # left hand full: no swap possible
        plan = _build_optimization_plan(rh + lh, [self.red('UNREACHABLE_SPAN', 2.0, 'R', [n['id'] for n in rh])])
        self.assertEqual(plan['recommendedCuts'], ['r64'])


class MidiRoundTrip(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / 'score.mid'

    def test_stacked_unisons_do_not_assign_more_than_one_finger(self):
        midi = mido.MidiFile(ticks_per_beat=480)
        tr = midi.add_track()
        for pitch, velocity in [(79, 55), (79, 96), (82, 60), (82, 60)]:
            tr.append(mido.Message('note_on', note=pitch, velocity=velocity, time=0))
        for i, pitch in enumerate([79, 79, 82, 82]):
            tr.append(mido.Message('note_off', note=pitch, time=240 if i < 2 else 0))
        midi.save(self.path)
        raw = read_midi(self.path)[0]
        result = analyze_raw_midi(self.path)
        self.assertEqual(result['summary']['mergedUnisons'], 2)
        self.assertEqual([n['id'] for n in result['notes']], ['m00000', 'm00002'])
        self.assertEqual([n['off'] for n in result['notes']], [.5, .5])
        self.assertAlmostEqual(result['notes'][0]['velocity'], 96 / 127, places=3)
        edited = analyze_raw_midi(self.path, muted_ids={'m00000'}, hand_overrides={'m00002':'L'})
        self.assertEqual([(n['pitch'], n['hand']) for n in edited['notes'] if not n['muted']], [(82, 'L')])
        self.assertEqual(len(read_midi(self.path)[0]), 4)
        export_cleaned_midi(result['notes'], out_path=self.path)
        self.assertEqual([(n['pitch'], n['off']) for n in read_midi(self.path)[0]], [(79, .5), (82, .5)])
        self.assertEqual([n['off'] for n in piano_strikes(raw)], [.5, .5])
        self.assertEqual(raw[0]['off'], .25)

    def test_separate_voices_and_fast_restrikes_survive(self):
        base = dict(note(64), track=0, program=0)
        notes = [base, dict(base, on=.001), dict(base, channel=1), dict(base, track=1),
                 dict(base, program=2), dict(base, pitch=65)]
        self.assertEqual(piano_strikes(notes), notes)

    def test_planned_roll_keeps_score(self):
        pitches = [64, 73, 76, 85, 88]
        export_cleaned_midi([note(p) for p in pitches], out_path=self.path)
        analysis = analyze_raw_midi(self.path)
        self.assertEqual([n['on'] for n in analysis['notes']], [0] * 5)
        self.assertEqual([n['press'] for n in analysis['notes']], [0, .04, .08, .12, .16])
        rolls = [i for i in analysis['issues'] if i['code'] == 'PLANNED_ROLL']
        self.assertEqual(len(rolls), 1)
        self.assertEqual(rolls[0]['autoCutNoteIds'], [])
        self.assertEqual(analysis['optimizationPlan']['recommendedCuts'], [])

    def test_shared_channel_crossed_hands_and_pedal(self):
        notes = [note(84, hand='L', channel=3), note(48, channel=3), note(52, channel=6)]
        pedals = [dict(t=t, value=v, channel=c, controller=64) for t, v, c in
                  [(0, 91, 3), (.125, 76, 6), (.25, 0, 3), (.75, 0, 6)]]
        export_cleaned_midi(notes, pedals, out_path=self.path)
        for _ in range(2):
            data = analyze_raw_midi(self.path)
            self.assertEqual(data['pedals'], pedals)
            self.assertEqual({n['pitch']: (n['hand'], n['channel']) for n in data['notes']},
                             {84: ('L', 3), 48: ('R', 3), 52: ('R', 6)})
            export_cleaned_midi(data['notes'], data['pedals'], out_path=self.path)
        clipped = self.path.with_suffix('.slice.mid')
        extract = runpy.run_path(str(Path(__file__).with_name('run-studio-rebake.py')))['extract_window_midi']
        extract(self.path, clipped, .2, .8)
        raw, controls, _ = read_midi(clipped)
        planned = finger_notes(source_notes(raw))[0]
        self.assertEqual({n['pitch']: (n['hand'], n['channel']) for n in planned},
                         {84: ('L', 3), 48: ('R', 3), 52: ('R', 6)})
        self.assertEqual([(p['channel'], p['value']) for p in controls], [(3, 91), (6, 76), (3, 0), (6, 0)])
        self.assertAlmostEqual(max(n['end'] for n in planned), 1.1, places=3)

    def test_muting_restrike_restores_note_and_preserves_other_channel(self):
        midi = mido.MidiFile(ticks_per_beat=480)
        track = midi.add_track()
        last = 0
        for tick, ch, event in [(0, 2, 'note_on'), (240, 5, 'note_on'), (480, 2, 'note_on'),
                                (720, 5, 'note_off'), (960, 2, 'note_off'), (1200, 2, 'note_off')]:
            track.append(mido.Message(event, channel=ch, note=60, velocity=80, time=tick-last))
            last = tick
        midi.save(self.path)
        initial = analyze_raw_midi(self.path)['notes']
        self.assertEqual([n['off'] for n in initial], [.5, .75, 1.25])
        mute = {initial[-1]['id']}
        edited = analyze_raw_midi(self.path, muted_ids=mute)['notes']
        self.assertEqual([n['id'] for n in initial], [n['id'] for n in edited])
        self.assertEqual(edited[0]['off'], 1)
        export_cleaned_midi(initial, muted_ids=mute, out_path=self.path)
        self.assertEqual([n['off'] for n in read_midi(self.path)[0]], [1, .75])
        export_cleaned_midi(edited, muted_ids=set(), out_path=self.path)
        self.assertEqual([n['off'] for n in read_midi(self.path)[0]], [.5, .75, 1.25])

    def test_two_tracks_release_their_own_shared_pitch(self):
        export_cleaned_midi([note(60, 0, 1, 'L'), note(60, .25, .5, 'R')], out_path=self.path)
        self.assertEqual([(n['lockedHand'], n['off']) for n in read_midi(self.path)[0]], [('L', 1), ('R', .5)])

    def test_one_named_track_overrides_pitch_order(self):
        raw = [dict(note(84), track=1, lockedHand='L'), dict(note(48), track=2)]
        self.assertEqual([n['lockedHand'] for n in source_notes(raw)], ['L', 'R'])

    def test_folded_pitch_and_legacy_pedal(self):
        self.assertEqual([n['pitch'] for n in trim_restrikes([note(12), note(119)])], [24, 107])
        notes = [note(48, hand='L'), note(72)]
        for n in notes:
            del n['channel']
        export_cleaned_midi(notes, [dict(t=.2, value=87, channel=0)], out_path=self.path)
        self.assertEqual(sorted((p['channel'], p['value']) for p in read_midi(self.path)[1]), [(0, 87), (1, 87)])

    def test_explicit_locked_hand_wide_chord_kept_in_analysis(self):
        export_cleaned_midi(
            [note(48, 0, 1, 'L'), note(55, 0, 1, 'L'), note(64, 0, 1, 'L'), note(72, 2, 3, 'R')],
            out_path=self.path,
        )
        analysis = analyze_raw_midi(self.path)
        chord = [n for n in analysis['notes'] if n['on'] == 0]
        self.assertEqual([n['hand'] for n in chord], ['L', 'L', 'L'])
        self.assertEqual([n['on'] for n in chord], [0, 0, 0])
        sug = [i for i in analysis['issues'] if i['code'] == 'LOCKED_HAND_SHARE_SUGGESTION']
        self.assertTrue(len(sug) >= 1, analysis['issues'])

    def test_titanic_restrike_preserves_sound_end_and_trims_physical_release(self):
        mid = Path(__file__).resolve().parents[1] / 'external/runs/natural-round3-check/titanic-excerpt.mid'
        analysis = analyze_raw_midi(mid)
        hit = [n for n in analysis['notes'] if n['pitch'] == 76 and abs(n['on'] - 3.6979) < 0.002]
        self.assertEqual(len(hit), 1, hit)
        self.assertAlmostEqual(hit[0]['sourceOff'], 4.375, places=3)
        self.assertAlmostEqual(hit[0]['soundEnd'], 4.375, places=3)
        self.assertLess(hit[0]['release'], 3.80)
        raw, _, _ = read_midi(str(mid))
        planned, warns, _ = finger_notes(source_notes(trim_restrikes(raw)))
        self.assertEqual(len(planned), len(raw))
        self.assertEqual(warns, [])
        p_hit = [n for n in planned if n['pitch'] == 76 and abs(n['soundStart'] - 3.697917) < 0.002]
        self.assertEqual(len(p_hit), 1, p_hit)
        self.assertAlmostEqual(p_hit[0]['soundEnd'], 4.375, places=4)
        self.assertLess(p_hit[0]['release'], 3.80)


if __name__ == '__main__':
    unittest.main()
