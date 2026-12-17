"""Self-check for own_gen's planned travel helpers (pedal state, pianist travel time) and the hand-split crowding rule."""
from unittest.mock import patch

import fingering
import motion_profile
import own_gen as og


@patch.object(motion_profile, 'LOOKAHEAD', False)
def test_classic_does_not_advance_octaves():
    ns = [dict(start=1. + (i // 2) * .052, end=1.30, pitch=p, velocity=70, lockedHand='R')
          for i, p in enumerate([69, 81, 81, 93])]
    advisories = []
    with patch.object(fingering, '_future_reach', side_effect=AssertionError('unexpected lookahead')):
        planned, _, _ = og.finger_notes(ns, advisories=advisories)
    assert not any(a['code'] == 'LINKED_OCTAVE_ROLL' for a in advisories)
    assert [n['start'] for n in planned] == [1., 1., 1.052, 1.052]
    with patch.dict('os.environ', KEYTYR_TOUCH=''):
        assert motion_profile.touch_style() == 'off'


@patch.object(motion_profile, 'LOOKAHEAD', True)
def test_linked_octaves_preserve_audio_and_locks():
    for side, pitches in [('R', [69, 81, 81, 93]), ('L', [65, 53, 53, 41])]:
        def make(t):
            return [dict(start=t + (i // 2) * .052, end=t + .30, pitch=p,
                         velocity=70, lockedHand=side) for i, p in enumerate(pitches)]

        adv = []
        planned, warns, _ = og.finger_notes(make(1.), advisories=adv)
        assert not warns and any(a['code'] == 'LINKED_OCTAVE_ROLL' for a in adv)
        assert all(n['hand'] == side and n['finger'] for n in planned)
        assert [(n['soundStart'], n['soundEnd']) for n in planned] == [
            (n['start'], n['end']) for n in make(1.)]
        assert [n['start'] for n in planned[1:3]] == [1., 1.052]
        assert .94 <= planned[0]['start'] < 1.
        assert 1.052 < planned[-1]['start'] <= 1.112
        for ns in (make(0.), make(1.) + [dict(start=1.13, end=1.6, pitch=pitches[1]+1,
                                              velocity=70, lockedHand=side)]):
            adv = []
            og.finger_notes(ns, advisories=adv)
            assert all(a['code'] != 'LINKED_OCTAVE_ROLL' for a in adv)


@patch.object(motion_profile, 'LOOKAHEAD', True)
def test_octave_restrikes_keep_each_audio_event():
    for pitches in ([80, 68, 68, 80], [90, 78, 66, 78]):
        times = [1., 1.006, 1.018, 1.019]
        notes = [dict(start=t, end=t+.25, pitch=p, velocity=85, lockedHand='R')
                 for t, p in zip(times, pitches)]
        adv = []
        out, warnings, _ = og.finger_notes(notes, advisories=adv)
        assert not warnings and any(a['code'] == 'OCTAVE_RESTRIKE' for a in adv)
        assert [n['soundStart'] for n in out] == times
        assert [n['soundEnd'] for n in out] == [t+.25 for t in times]
        for p in set(pitches):
            repeated = [n for n in out if n['pitch'] == p]
            if len(repeated) == 2:
                assert repeated[0]['release'] < repeated[1]['press']
        assert all(n['finger'] and n['hand'] == 'R' for n in out)


def test_preview_reach_uses_future_groups_and_rest():
    options = [(1,), (5,)]
    groups = [(0., [60]), (.05, [61]), (.09, [72])]
    costs = fingering._future_reach(groups, 0, [60], options)
    assert costs[(1,)] < costs[(5,)]
    groups[-1] = (1., [72])
    assert not any(fingering._future_reach(groups, 0, [60], options).values())


def test_wrist_lead_respects_release():
    import numpy as np
    times = np.arange(61) / 60
    pos = np.array([[0., 0.], [.2, 0.]])
    ev = [({'on': 0., 'off': .75}, 1), ({'on': 1., 'off': 1.3}, 5)]
    bias = np.zeros_like(times)
    assert og._anticipate_wrist(times, ev, [0., 1.], pos, bias) == 1
    assert not bias[:46].any() and bias[-1] == 0
    assert 0 < bias.max() <= .018
    ev[0][0]['off'] = .98
    assert og._anticipate_wrist(times, ev, [0., 1.], pos, bias) == 0


@patch.object(motion_profile, 'LOOKAHEAD', True)
def test_soft_restrike_keeps_its_dynamics():
    import numpy as np

    # A repeated key needs a shorter press, but the second note is still soft.
    notes = [dict(id=str(i), pitch=60, on=on, off=off, velocity=v)
             for i, (on, off, v) in enumerate([(0.5, .99, .25), (1., 1.2, .25), (2., 2.2, .85)])]
    assign = {n['id']: dict(hand='R', finger=2) for n in notes}
    sch = og.solver.Schedule(notes, assign, og.Keyboard())
    second = sch.finger['R'][2][1]
    assert second['on'] - second['touch'] < .01
    soft, loud = og.g._arm_sink(sch, 'R', np.array([1.03, 2.06]))
    assert soft < 3 and loud > 15, (soft, loud)


def test_pedal_and_travel():
    d = og.pedal_down_fn([[0.0, 64, 127], [1.0, 64, 0], [1.2, 64, 127]])
    assert d(0.1, 0.9) and not d(0.5, 1.1) and not d(1.05, 1.1) and d(1.3, 2.0)
    assert not og.pedal_down_fn([])(0, 1)
    separate = og.pedal_down_fn([[0, 64, 100, 2], [0.1, 64, 80, 5], [0.2, 64, 0, 2]])
    assert separate(0.12, 0.3, 5) and not separate(0.12, 0.3, 2)
    assert not separate(0.12, 0.3, 0)
    assert abs(og.pianist_travel_s(0.089) - 0.611) < 0.01          # FurElise median: 89 mm in 0.61 s


def test_split_keeps_hands_apart():
    # a single-track passage where the left hand would play a note two keys under the right hand's chord (Fur Elise 112)
    ns = [dict(id='a', pitch=62, on=0.0, off=0.3), dict(id='b', pitch=66, on=0.3, off=0.65),
          dict(id='c', pitch=71, on=0.62, off=0.9), dict(id='d', pitch=65, on=0.66, off=0.9), dict(id='e', pitch=68, on=0.66, off=1.2),
          dict(id='lo', pitch=45, on=0.0, off=1.2)]
    for n in ns:
        n.update(velocity=0.6, channel=0)
    a = fingering.plan_fingering(ns)['assignments']
    sim = [a[k]['hand'] for k in ('d', 'e')]
    assert sim[0] == sim[1], a                                      # F4 goes with G#4 in one hand, not beside it in the other


def test_wide_chord_is_rolled():
    # a right-hand 10th (59-66-74, 15 semitones) struck as a block is rolled from the bottom; an octave stays a block
    mk = lambda ps, t: [dict(pitch=p, start=t, end=t + 1.0, velocity=80, lockedHand='R') for p in ps]
    notes, _, _ = og.finger_notes(mk([59, 66, 74], 0.0) + mk([60, 67, 72], 2.0))
    on = {(n['pitch'], round(n['start'], 3)) for n in notes}
    snd = {(n['pitch'], round(n['soundStart'], 3)) for n in notes}
    assert {(59, 0.0), (66, 0.04), (74, 0.08)} <= on, on
    assert {(59, 0.0), (66, 0.0), (74, 0.0)} <= snd, snd
    assert {(60, 2.0), (67, 2.0), (72, 2.0)} <= on, on


def test_wide_chord_roll_never_reverses_next_note():
    # Chord at 1.000 s followed closely by 67 at 1.090 s must compress roll so all chord presses precede 1.090 s
    mk = lambda ps, t: [dict(pitch=p, start=t, end=t + 0.5, soundStart=t, soundEnd=t + 0.5, velocity=80, lockedHand='L') for p in ps]
    advisories = []
    notes, _, _ = og.finger_notes(mk([48, 55, 60, 64], 1.0) + mk([67], 1.09), advisories=advisories)
    chord = sorted([n for n in notes if n['pitch'] in (48, 55, 60, 64)], key=lambda n: n['pitch'])
    nxt = [n for n in notes if n['pitch'] == 67][0]
    assert all(abs(n['soundStart'] - 1.0) < 1e-6 for n in chord), chord
    assert abs(nxt['soundStart'] - 1.09) < 1e-6, nxt
    presses = [n['press'] for n in chord]
    assert presses == sorted(presses) and len(set(presses)) == len(presses), presses
    assert presses[-1] < nxt['press'], (presses, nxt['press'])
    assert any(a['code'] == 'ROLLED_CHORD_TIMING' and a['compressed'] for a in advisories), advisories


def test_explicit_locked_hand_never_auto_moved():
    # LH wide chord [48, 55, 64] (16 st) while RH is free MUST preserve explicit L locks and emit an advisory
    mk_l = lambda ps, t: [dict(pitch=p, on=t, off=t + 1.0, velocity=0.7, channel=0, track=1, lockedHand='L') for p in ps]
    raw_2tr = mk_l([48, 55, 64], 0.0) + [dict(pitch=72, on=2.0, off=3.0, velocity=0.7, channel=0, track=0, lockedHand='R')]
    adv1 = []
    src_notes = og.source_notes(raw_2tr, advisories=adv1)
    assert [n['lockedHand'] for n in src_notes] == ['L', 'L', 'L', 'R'], src_notes
    assert any(a['code'] == 'LOCKED_HAND_WIDE_CHORD' and a['hand'] == 'L' for a in adv1), adv1
    adv2 = []
    planned, _, _ = og.finger_notes([dict(n) for n in src_notes], advisories=adv2)
    assert [n['hand'] for n in planned[:3]] == ['L', 'L', 'L'], planned
    # Direct finger_notes call with lockedHand='L' only
    direct = [dict(pitch=p, start=0.0, end=1.0, velocity=80, lockedHand='L') for p in (48, 55, 64)]
    adv3 = []
    planned_d, _, _ = og.finger_notes(direct, advisories=adv3)
    assert [n['hand'] for n in planned_d] == ['L', 'L', 'L'], planned_d
    assert any(a['code'] == 'LOCKED_HAND_WIDE_CHORD' for a in adv3), adv3


def test_inferred_two_track_auto_shares_wide_chord():
    # Two unnamed tracks without explicit lockedHand may still auto-share impossible chords
    raw = [
        dict(pitch=48, on=0.0, off=1.0, velocity=0.7, channel=0, track=1),
        dict(pitch=55, on=0.0, off=1.0, velocity=0.7, channel=0, track=1),
        dict(pitch=64, on=0.0, off=1.0, velocity=0.7, channel=0, track=1),
        dict(pitch=72, on=2.0, off=3.0, velocity=0.7, channel=0, track=0),
    ]
    out = og.source_notes(raw)
    by_p = {n['pitch']: n['lockedHand'] for n in out}
    assert by_p == {48: 'L', 55: 'L', 64: 'R', 72: 'R'}, by_p


def test_restrike_preserves_sound_end_titanic():
    # Titanic excerpt at 3.697917s MIDI 76 overlaps a restrike at 3.813542s:
    # physical key release must trim so the finger re-articulates, while soundEnd keeps original 4.375s.
    from pathlib import Path
    import midi_io
    mid = Path(__file__).resolve().parents[2] / 'external/runs/natural-round3-check/titanic-excerpt.mid'
    raw, _, _ = midi_io.read_midi(str(mid))
    src_notes = og.source_notes(midi_io.trim_restrikes(raw))
    planned, warns, _ = og.finger_notes([dict(n) for n in src_notes])
    assert len(planned) == len(raw), (len(planned), len(raw))
    assert not warns, warns
    cands = [n for n in planned if n['pitch'] == 76 and abs(n['soundStart'] - 3.697917) < 0.002]
    assert len(cands) == 1, cands
    n = cands[0]
    assert abs(n['soundEnd'] - 4.375) < 1e-4, n
    assert n['release'] <= 3.79, n


def test_chopin_0449_no_same_finger_same_frame():
    # (a) Exact synthetic Chopin 04:49.6 RH rolled chord [69, 71, 73, 78, 83] where 78 & 83 fell 9.57 ms apart
    # in the same 60-fps frame: both must get distinct fingers (R4 and R5) with zero warnings and exact audio times.
    from pathlib import Path
    import numpy as np
    import midi_io
    import solver
    from calibrate import load_overlay
    from keyboard import Keyboard
    from rig import load_hands

    syn_raw = [
        (73, 0.5350, 0.5657),
        (69, 0.5924, 0.6365),
        (71, 0.5844, 0.6805),
        (73, 0.5857, 0.9289),
        (78, 0.5897, 0.7540),
        (83, 0.6071, 0.6498),
        (81, 0.6351, 0.6658),
        (69, 0.9450, 1.0865),
        (81, 0.9463, 1.0318),
    ]
    syn_in = [
        dict(pitch=p, start=on, end=off, soundStart=on, soundEnd=off, velocity=80, lockedHand='R')
        for p, on, off in syn_raw
    ]
    planned_syn, warns_syn, _ = og.finger_notes([dict(n) for n in syn_in])
    assert not warns_syn, warns_syn
    f_by_p = {n['pitch']: n['finger'] for n in planned_syn if 0.58 <= n['soundStart'] <= 0.62}
    assert f_by_p[78] != f_by_p[83], f_by_p
    assert (f_by_p[78], f_by_p[83]) == (4, 5), f_by_p
    for a, b in zip(sorted(planned_syn, key=lambda x: x['press']), sorted(planned_syn, key=lambda x: x['press'])[1:]):
        if a['finger'] == b['finger'] and a['pitch'] != b['pitch']:
            assert b['press'] - a['press'] >= 0.020 and round(b['press'] * 60.0) != round(a['press'] * 60.0), (a, b)
    for n, (p, on, off) in zip(planned_syn, syn_raw):
        assert n['pitch'] == p and abs(n['soundStart'] - on) < 1e-6 and abs(n['soundEnd'] - off) < 1e-6, (n, p, on, off)

    # (b) Real Chopin excerpt [287.0, 291.5]: verify zero warnings, zero same-frame clashes, and L1 choreograph miss < 2 mm.
    mid = Path(__file__).resolve().parents[2] / 'external/corpus/dev/dev01_chopin_ballade1_perf.mid'
    raw, _, _ = midi_io.read_midi(str(mid))
    sub = [dict(n, on=n['on'] - 287.0, off=n['off'] - 287.0) for n in raw if 287.0 <= n['on'] <= 291.5]
    in_notes = og.source_notes(midi_io.trim_restrikes(sub))
    planned, warns, _ = og.finger_notes([dict(n) for n in in_notes])
    assert not warns, warns
    pair_r = {n['pitch']: n['finger'] for n in planned if n['hand'] == 'R' and n['pitch'] in (78, 83) and 2.55 <= n['soundStart'] <= 2.65}
    assert pair_r.get(78) != pair_r.get(83), pair_r
    kb = Keyboard()
    hands, *_ = load_hands(kb.layout, 'v8')
    overlay = load_overlay(hands)
    end_s = 5.0
    times = np.arange(int(round(end_s * og.FPS)) + 1) / og.FPS
    t_end = times[-1]
    def mk_sch():
        sn, assign = [], {}
        for k, n in enumerate(planned):
            nid = f'h{k:05d}'
            sn.append({'id': nid, 'pitch': n['pitch'], 'on': n['start'], 'off': max(n['start'] + 0.03, min(n['release'], n['end'], t_end - 0.05)), 'velocity': n['velocity'] / 127, 'channel': n.get('channel', 0)})
            assign[nid] = {'hand': n['hand'], 'finger': n['finger'], 'status': 'ok'}
        return sn, solver.Schedule(sn, assign, kb)
    sn, sch = mk_sch()
    H = {}
    for s in 'LR':
        hs = solver.HandSolver(hands[s], kb, sch, overlay)
        hs.home = hs.home.copy()
        hs.home[3] = og.PLAY_YAW_DEG[s]*og.DEG; hs.home[4] += og.PLAY_PITCH_DEG*og.DEG; hs.home[5] += (og.PLAY_ROLL_DEG if s=='L' else -og.PLAY_ROLL_DEG)*og.DEG
        hs.home[6] = og.PLAY_WFLEX_DEG*og.DEG; hs.home[7] = og.PLAY_DEV_DEG[s]*og.DEG
        hs.home[8:13] = np.array(og.PLAY_ABD_DEG[s])*og.DEG; hs.home[28] = (8.0 if s=='L' else -8.0)*og.DEG
        for fi in range(1, 6):
            hs.home[13 + 3 * (fi - 1):16 + 3 * (fi - 1)] = np.array(og.PLAY_FLEX_DEG[fi]) * og.DEG
        fk = hands[s].fk(hs.home)
        pc = np.array([(fk['p'][fi, 2] + hs.tips[fi] @ fk['R'][fi, 2].T).mean(0) for fi in range(5)])
        low = np.array([(fk['p'][fi, 2] + hs.tips[fi] @ fk['R'][fi, 2].T)[:, 1].min() for fi in range(5)])
        xs = np.concatenate([hs.geometry(hs.home)[3][:, 0]] + [(fk['p'][fi, 2] + hs.tips[fi] @ fk['R'][fi, 2].T)[:, 0] for fi in range(5)]) - hs.home[0]
        H[s] = {'off': pc - hs.home[:3], 'pad_c': pc[:, 1] - low, 'ext': xs.max() if s == 'L' else xs.min()}
    og.early_release(planned, kb, {s: H[s]['off'] for s in 'LR'}, og.pedal_down_fn([]))
    sn, sch = mk_sch()
    vel = {n['id']: n['velocity'] for n in sn}
    W = {}
    for s in 'LR':
        ry, wy = og.rest_height(kb, H[s]['off'], H[s]['pad_c'])
        SP = og.choose_spots(sch, kb, s, H[s]['off'])
        W[s], _, _ = og.plan_wrist(sch, kb, s, H[s]['off'], wy, times, SP, vel=vel)
        H[s]['ry'] = ry; H[s]['wy'] = wy; H[s]['SP'] = SP
    W['L'], W['R'], _ = og.separate(W['L'], W['R'], H['L']['ext'], H['R']['ext'])
    for s in 'LR':
        _, _, w = og.choreograph(sch, kb, s, H[s]['off'], H[s]['pad_c'], times, W[s], H[s]['ry'], H[s]['wy'], H[s]['SP'], vel)
        assert w < 0.002, (s, w)

    # (c) Unresolvable 7-note overlap within < 20 ms / same frame 61 must report conflict explicitly
    adv_unres = []
    unres_t = [(60, 0.980), (62, 1.000), (64, 1.002), (65, 1.004), (67, 1.006), (71, 1.016), (72, 1.018)]
    unres = [dict(pitch=p, start=t_p, end=1.4, velocity=80, lockedHand='R') for p, t_p in unres_t]
    _, warns_unres, _ = og.finger_notes(unres, advisories=adv_unres)
    assert warns_unres and any(a['code'] == 'SAME_FINGER_FRAME_CONFLICT' for a in adv_unres), (warns_unres, adv_unres)


def _plan_dev_window(rel_midi, t0, t1):
    """Plan a time-shifted MIDI window and verify zero warnings plus exact note count and audio boundaries."""
    from pathlib import Path
    import midi_io

    mid = Path(__file__).resolve().parents[2] / rel_midi
    raw, _, _ = midi_io.read_midi(str(mid))
    sub = [dict(n, on=n['on'] - t0, off=n['off'] - t0) for n in raw if t0 <= n['on'] <= t1]
    in_notes = og.source_notes(midi_io.trim_restrikes(sub))
    planned, warns, _ = og.finger_notes([dict(n) for n in in_notes])
    assert not warns, (rel_midi, warns)
    assert len(planned) == len(in_notes), (len(planned), len(in_notes))
    for inp, outp in zip(in_notes, planned):
        assert inp['pitch'] == outp['pitch']
        assert abs(inp['soundStart'] - outp['soundStart']) < 1e-6
        assert abs(inp['soundEnd'] - outp['soundEnd']) < 1e-6
    return planned


def test_hand_share_bach_39s_and_schubert_166s():
    # Bach 39.000s (20-st span L40+L60): move inferred MIDI 60 -> RH and leave L5=40 unrolled
    bach = _plan_dev_window('external/corpus/dev/dev02_bach_fugue846_score.mid', 37.5, 41.0)
    b60 = [n for n in bach if n['pitch'] == 60 and abs(n['soundStart'] - 1.500) < 0.02]
    b40 = [n for n in bach if n['pitch'] == 40 and abs(n['soundStart'] - 1.500) < 0.02]
    assert len(b60) == 1 and b60[0]['hand'] == 'R', b60
    assert len(b40) == 1 and b40[0]['hand'] == 'L' and abs(b40[0]['press'] - b40[0]['soundStart']) < 1e-6, b40

    # Schubert 152.598s & 166.785s rapid broken leaps (33 -> 51): move unlocked MIDI 51 -> RH
    for t0, t_51, t_33 in ((151.5, 1.1445, 1.0977), (165.5, 1.3333, 1.2852)):
        sch = _plan_dev_window('external/corpus/dev/dev04_schubert_impromptu90_3_perf.mid', t0, t0 + 2.5 if t0 < 160 else 168.5)
        s51 = [n for n in sch if n['pitch'] == 51 and abs(n['soundStart'] - t_51) < 0.02]
        s33 = [n for n in sch if n['pitch'] == 33 and abs(n['soundStart'] - t_33) < 0.02]
        assert len(s51) == 1 and s51[0]['hand'] == 'R', (t0, s51)
        assert len(s33) == 1 and s33[0]['hand'] == 'L', (t0, s33)

    # Explicit user hand lock must NEVER be auto-moved on a rapid broken leap
    locked_leap = [
        dict(pitch=33, start=1.000, end=1.400, soundStart=1.000, soundEnd=1.400, velocity=80, lockedHand='L', handLockSource='explicit'),
        dict(pitch=51, start=1.048, end=1.200, soundStart=1.048, soundEnd=1.200, velocity=80, lockedHand='L', handLockSource='explicit'),
    ]
    pl_lk, _, _ = og.finger_notes(locked_leap)
    assert [n['hand'] for n in pl_lk] == ['L', 'L'], pl_lk


def test_chopin_0439_travel_time_prevents_r2_teleport():
    # Chopin 279.17-279.22s: p=74 and p=84 must not teleport with the same finger (nor R2 on 84)
    chop = _plan_dev_window('external/corpus/dev/dev01_chopin_ballade1_perf.mid', 277.0, 281.0)
    rh_win = [n for n in chop if n['hand'] == 'R' and 2.16 <= n['soundStart'] <= 2.24]
    p74 = [n for n in rh_win if n['pitch'] == 74]
    p84 = [n for n in rh_win if n['pitch'] == 84]
    assert len(p74) == 1 and len(p84) == 1, rh_win
    assert p84[0]['finger'] != p74[0]['finger'] and p84[0]['finger'] != 2, (p74[0], p84[0])

    rh_band = sorted([n for n in chop if n['hand'] == 'R' and 2.0 <= n['press'] <= 2.5], key=lambda n: n['press'])
    last_by_f = {}
    for n in rh_band:
        fg = n['finger']
        if fg in last_by_f:
            prev = last_by_f[fg]
            if abs(n['pitch'] - prev['pitch']) >= 5:
                assert n['press'] - prev['release'] >= 0.020, (prev, n)
        last_by_f[fg] = n


def test_debussy_127s_l5_and_135s_r34_separated():
    # Sub-test A: Debussy 127.051s keeps staggered top dyad [47, 48] together as L2+L1 and trims L5(35) before strike
    deb_a = _plan_dev_window('external/corpus/dev/dev03_debussy_reflets_perf.mid', 126.0, 128.5)
    l35 = [n for n in deb_a if n['hand'] == 'L' and n['pitch'] == 35 and abs(n['soundStart'] - 1.0508) < 0.02][0]
    l47 = [n for n in deb_a if n['hand'] == 'L' and n['pitch'] == 47 and abs(n['soundStart'] - 1.0729) < 0.02][0]
    l48 = [n for n in deb_a if n['hand'] == 'L' and n['pitch'] == 48 and abs(n['soundStart'] - 1.0742) < 0.02][0]
    assert abs(l47['press'] - l48['press']) < 1e-4, (l47, l48)
    assert l47['finger'] > l48['finger'], (l47, l48)
    assert l35['release'] <= l47['press'] - 0.010, (l35, l47)

    # Sub-test B: Debussy 135.600s has zero non-thumb crossing over a held RH note in [0.9, 1.5]
    deb_b = _plan_dev_window('external/corpus/dev/dev03_debussy_reflets_perf.mid', 134.5, 137.0)
    rh = sorted([n for n in deb_b if n['hand'] == 'R' and 0.8 <= n['press'] <= 1.6], key=lambda n: n['press'])
    for b in rh:
        if not (0.9 <= b['press'] <= 1.5):
            continue
        for a in rh:
            if a is b or not (a['press'] <= b['press'] < a['release'] - 0.010):
                continue
            fa, fb = a['finger'], b['finger']
            if 1 not in (fa, fb):
                assert (a['pitch'] - b['pitch']) * (fa - fb) >= 0, (a, b)


def test_wide_dyad_releases_thumb_blocking_hold():
    # Lingering C#4 hold (1.425 s) must release before D#4+B4 and D#4+C#5 so RH uses thumb+pinky (1, 5), not (2, 5)
    seq = [
        dict(pitch=61, start=1.000, end=2.425, soundStart=1.000, soundEnd=2.425, velocity=80, lockedHand='R'),
        dict(pitch=68, start=1.000, end=1.475, soundStart=1.000, soundEnd=1.475, velocity=80, lockedHand='R'),
        dict(pitch=63, start=1.500, end=1.975, soundStart=1.500, soundEnd=1.975, velocity=80, lockedHand='R'),
        dict(pitch=71, start=1.500, end=1.975, soundStart=1.500, soundEnd=1.975, velocity=80, lockedHand='R'),
        dict(pitch=63, start=2.000, end=2.475, soundStart=2.000, soundEnd=2.475, velocity=80, lockedHand='R'),
        dict(pitch=73, start=2.000, end=2.475, soundStart=2.000, soundEnd=2.475, velocity=80, lockedHand='R'),
    ]
    planned, warns, _ = og.finger_notes(seq)
    assert not warns, warns
    f15 = sorted([(n['pitch'], n['finger']) for n in planned if abs(n['soundStart'] - 1.500) < 0.02])
    f20 = sorted([(n['pitch'], n['finger']) for n in planned if abs(n['soundStart'] - 2.000) < 0.02])
    assert f15 == [(63, 1), (71, 5)], f15
    assert f20 == [(63, 1), (73, 5)], f20


def test_no_impossible_octave_finger_pair_on_held_note():
    # Sparkle 332.77s / 82.89s pattern: LH plays an octave followed by a higher single note while the upper
    # octave note is still held in the MIDI. The planner must use (5, 1) on the octave and release thumb cleanly,
    # NEVER dislocating (5, 4) or (5, 2) across 12 semitones.
    seq = [
        dict(pitch=49, start=0.874, end=1.072, soundStart=0.874, soundEnd=1.072, velocity=80, lockedHand='L'),
        dict(pitch=25, start=1.269, end=1.861, soundStart=1.269, soundEnd=1.861, velocity=80, lockedHand='L'),
        dict(pitch=37, start=1.269, end=1.861, soundStart=1.269, soundEnd=1.861, velocity=80, lockedHand='L'),
        dict(pitch=49, start=1.466, end=1.664, soundStart=1.466, soundEnd=1.664, velocity=80, lockedHand='L'),
    ]
    planned, warns, _ = og.finger_notes(seq)
    assert not warns, warns
    oct_f = sorted([(n['pitch'], n['finger']) for n in planned if abs(n['soundStart'] - 1.269) < 0.02])
    assert oct_f == [(25, 5), (37, 1)], oct_f


def test_no_cramped_adjacent_dyad_and_baked_sustain_release():
    # (a) Conan 42.81s pattern: F5+G#5 (3 st) must not cramp onto R3+R4 when R3+R5 (or wider) is free.
    conan_seq = [
        dict(pitch=72, start=0.58, end=0.81, soundStart=0.58, soundEnd=0.81, velocity=80, lockedHand='R'),
        dict(pitch=79, start=0.58, end=0.80, soundStart=0.58, soundEnd=0.80, velocity=80, lockedHand='R'),
        dict(pitch=77, start=0.81, end=1.27, soundStart=0.81, soundEnd=1.27, velocity=80, lockedHand='R'),
        dict(pitch=80, start=0.81, end=1.27, soundStart=0.81, soundEnd=1.27, velocity=80, lockedHand='R'),
        dict(pitch=77, start=1.27, end=1.93, soundStart=1.27, soundEnd=1.93, velocity=80, lockedHand='R'),
    ]
    pl_c, warns_c, _ = og.finger_notes(conan_seq)
    assert not warns_c, warns_c
    dyad_c = sorted([(n['pitch'], n['finger']) for n in pl_c if abs(n['soundStart'] - 0.81) < 0.02])
    assert dyad_c[1][1] - dyad_c[0][1] >= 2, dyad_c

    # (b) Fujii 130.21..132.38s pattern: stale baked-sustain A5 (held across A#5+D6) must release cleanly so
    # A#5+D6 uses R3+R5 (never cramped R4+R5), and melodic descent D5->A#4->C5->D5 avoids repeated R1 thumb-hops.
    fujii_seq = [
        dict(pitch=77, start=0.21, end=0.43, soundStart=0.21, soundEnd=0.43, velocity=80, lockedHand='R'),
        dict(pitch=81, start=0.21, end=1.08, soundStart=0.21, soundEnd=1.08, velocity=80, lockedHand='R'),
        dict(pitch=79, start=0.43, end=0.86, soundStart=0.43, soundEnd=0.86, velocity=80, lockedHand='R'),
        dict(pitch=82, start=0.43, end=0.64, soundStart=0.43, soundEnd=0.64, velocity=80, lockedHand='R'),
        dict(pitch=82, start=0.64, end=0.86, soundStart=0.64, soundEnd=0.86, velocity=80, lockedHand='R'),
        dict(pitch=86, start=0.64, end=0.86, soundStart=0.64, soundEnd=0.86, velocity=80, lockedHand='R'),
        dict(pitch=77, start=1.51, end=1.73, soundStart=1.51, soundEnd=1.73, velocity=80, lockedHand='R'),
        dict(pitch=81, start=1.51, end=3.50, soundStart=1.51, soundEnd=3.50, velocity=80, lockedHand='R'),
        dict(pitch=74, start=1.73, end=2.38, soundStart=1.73, soundEnd=2.38, velocity=80, lockedHand='R'),
        dict(pitch=70, start=1.95, end=2.16, soundStart=1.95, soundEnd=2.16, velocity=80, lockedHand='R'),
        dict(pitch=72, start=2.16, end=2.38, soundStart=2.16, soundEnd=2.38, velocity=80, lockedHand='R'),
        dict(pitch=74, start=2.38, end=3.20, soundStart=2.38, soundEnd=3.20, velocity=80, lockedHand='R'),
    ]
    pl_f, warns_f, _ = og.finger_notes(fujii_seq)
    assert not warns_f, warns_f
    dyad_f = sorted([(n['pitch'], n['finger']) for n in pl_f if abs(n['soundStart'] - 0.64) < 0.02])
    assert dyad_f[1][1] - dyad_f[0][1] >= 2, dyad_f
    turn = [n['finger'] for n in pl_f if 1.90 <= n['soundStart'] <= 2.45]
    assert not (turn[0] == turn[1] == turn[2] == 1), turn
    # Audio soundEnd must be preserved untouched on baked-sustain notes.
    a5_hold = [n for n in pl_f if n['pitch'] == 81 and abs(n['soundStart'] - 1.51) < 0.02][0]
    assert abs(a5_hold['soundEnd'] - 3.50) < 1e-6, a5_hold

    # (c) early_release lifts a slot-trapped inner finger (R2 on G5) before a lateral hand shift to D6,
    # keeping audio soundEnd untouched.
    import numpy as np
    from keyboard import Keyboard
    kb = Keyboard()
    offs = {'L': np.zeros((5, 3)), 'R': np.array([[-0.055, 0, 0.04], [-0.022, 0, 0], [0.0, 0, -0.006], [0.022, 0, 0], [0.046, 0, 0.015]])}
    slot_notes = [
        dict(pitch=79, hand='R', finger=2, start=0.56, end=2.29, release=2.29, soundStart=0.56, soundEnd=2.29, channel=0),
        dict(pitch=86, hand='R', finger=5, start=0.77, end=1.21, release=1.21, soundStart=0.77, soundEnd=1.21, channel=0),
        dict(pitch=87, hand='R', finger=5, start=1.21, end=1.43, release=1.43, soundStart=1.21, soundEnd=1.43, channel=0),
    ]
    og.early_release(slot_notes, kb, offs, og.pedal_down_fn([(0.0, 64, 127, 0), (3.0, 64, 0, 0)]))
    assert slot_notes[0]['release'] < 0.72 and abs(slot_notes[0]['soundEnd'] - 2.29) < 1e-6, slot_notes[0]


def test_unpedalled_playable_holds_are_never_cut_early():
    from pathlib import Path
    import numpy as np
    import midi_io
    from keyboard import Keyboard

    kb = Keyboard()
    offs = {'L': np.zeros((5, 3)), 'R': np.array([[-0.055, 0, 0.04], [-0.022, 0, 0], [0.0, 0, -0.006], [0.022, 0, 0], [0.046, 0, 0.015]])}

    # (a) 3-note unpedalled sequence with free fingers (C4-E4-G4 triad): G4 must stay held 2.000 s (never 0.445 s).
    three = [
        dict(pitch=67, start=0.0, end=2.0, soundStart=0.0, soundEnd=2.0, velocity=80, lockedHand='R'),
        dict(pitch=64, start=0.5, end=0.8, soundStart=0.5, soundEnd=0.8, velocity=80, lockedHand='R'),
        dict(pitch=60, start=1.0, end=1.3, soundStart=1.0, soundEnd=1.3, velocity=80, lockedHand='R'),
    ]
    pl3, w3, _ = og.finger_notes([dict(n) for n in three])
    assert not w3, w3
    assert [n['finger'] for n in pl3] == [5, 3, 1], pl3
    assert abs(pl3[0]['release'] - 2.0) < 1e-6, pl3[0]
    og.early_release(pl3, kb, offs, og.pedal_down_fn([]))
    assert abs(pl3[0]['release'] - 2.0) < 1e-6 and abs(pl3[0]['soundEnd'] - 2.0) < 1e-6, pl3[0]

    # (b) Long inner/slot-finger hold: stays held without pedal and when pedal lifts partway; releases only when pedal covers tail.
    def make_slot():
        return [
            dict(pitch=79, hand='R', finger=2, start=0.56, end=2.29, release=2.29, soundStart=0.56, soundEnd=2.29, channel=0),
            dict(pitch=86, hand='R', finger=5, start=0.77, end=1.21, release=1.21, soundStart=0.77, soundEnd=1.21, channel=0),
            dict(pitch=87, hand='R', finger=5, start=1.21, end=1.43, release=1.43, soundStart=1.21, soundEnd=1.43, channel=0),
        ]
    dry = make_slot()
    og.early_release(dry, kb, offs, og.pedal_down_fn([]))
    assert abs(dry[0]['release'] - 2.29) < 1e-6, dry[0]
    partial = make_slot()
    og.early_release(partial, kb, offs, og.pedal_down_fn([(0.0, 64, 127, 0), (1.10, 64, 0, 0)]))
    assert abs(partial[0]['release'] - 2.29) < 1e-6, partial[0]
    wet = make_slot()
    og.early_release(wet, kb, offs, og.pedal_down_fn([(0.0, 64, 127, 0), (3.00, 64, 0, 0)]))
    assert wet[0]['release'] < 0.72 and abs(wet[0]['soundEnd'] - 2.29) < 1e-6, wet[0]

    # (c) Sustained block chord before a reachable single note: stays held dry, lifts together when pedalled.
    def make_chord():
        return [
            dict(pitch=64, hand='R', finger=3, start=0.0, end=1.2, release=1.2, soundStart=0.0, soundEnd=1.2, channel=0),
            dict(pitch=67, hand='R', finger=5, start=0.0, end=1.2, release=1.2, soundStart=0.0, soundEnd=1.2, channel=0),
            dict(pitch=60, hand='R', finger=1, start=0.5, end=0.8, release=0.8, soundStart=0.5, soundEnd=0.8, channel=0),
        ]
    ch_dry = make_chord()
    og.early_release(ch_dry, kb, offs, og.pedal_down_fn([]))
    assert abs(ch_dry[0]['release'] - 1.2) < 1e-6 and abs(ch_dry[1]['release'] - 1.2) < 1e-6, ch_dry
    ch_wet = make_chord()
    og.early_release(ch_wet, kb, offs, og.pedal_down_fn([(0.0, 64, 127, 0), (1.5, 64, 0, 0)]))
    assert ch_wet[0]['release'] < 0.42 and ch_wet[1]['release'] < 0.42, ch_wet
    assert abs(ch_wet[0]['soundEnd'] - 1.2) < 1e-6 and abs(ch_wet[1]['soundEnd'] - 1.2) < 1e-6

    # (d) Conservative baked-sustain detection & explicit opt-in trimming.
    assert not og.detect_baked_sustain(three, [])
    baked_syn = [dict(pitch=48 + i, start=i * 0.05, end=4.0) for i in range(24)]
    assert og.detect_baked_sustain(baked_syn, [])
    assert not og.detect_baked_sustain(baked_syn, [[0.0, 64, 127, 0]])
    with patch.object(motion_profile, 'BAKED_SUSTAIN_MODE', 'off'):
        assert not og.detect_baked_sustain(baked_syn, [])
    with patch.object(motion_profile, 'BAKED_SUSTAIN_MODE', 'on'):
        assert og.detect_baked_sustain(three, [])
    pl3_baked, _, _ = og.finger_notes([dict(n) for n in three], baked_sustain=True)
    assert pl3_baked[0]['release'] < 0.5 and abs(pl3_baked[0]['soundEnd'] - 2.0) < 1e-6, pl3_baked[0]

    root = Path(__file__).resolve().parents[2]
    for rel, expect in (
        ('external/runs/studio-edits/_src/fujii.mid', True),
        ('external/corpus/dev/dev02_bach_fugue846_score.mid', False),
        ('external/corpus/dev/dev01_chopin_ballade1_perf.mid', False),
    ):
        mid = root / rel
        if mid.exists():
            raw, ps, _ = midi_io.read_midi(str(mid))
            assert og.detect_baked_sustain(raw, ps) is expect, (rel, expect)


def test_rest_weights_continuous_across_thresholds():
    import numpy as np
    import rest_pose as rp

    assert rp.REST_V2, 'expected V2 default profile'
    gaps = [round(1.40 + 0.01 * k, 2) for k in range(281)]
    pullbacks = []
    full_masks = []
    for g in gaps:
        gt = np.array([0.0, 1.0 + g / 2.0, 2.0 + g])
        ww, wf, ps = rp.rest_weights(gt, [[0.0, 1.0], [1.0 + g, 2.0 + g]])
        pb = float(ww[1] * ps[1] * rp.BACK_M * 1000.0)
        fm = float(np.clip((ps[1] - 0.85) / 0.15, 0.0, 1.0)) if ww[1] > 1e-6 else 0.0
        assert 0.0 <= wf[1] <= ww[1] + 1e-9
        pullbacks.append(pb)
        full_masks.append(fm)
    by_g = dict(zip(gaps, pullbacks))
    assert by_g[1.49] == 0.0 and by_g[1.50] == 0.0
    assert abs(by_g[4.00] - rp.BACK_M * 1000.0) < 1e-6
    for i in range(1, len(gaps)):
        diff = pullbacks[i] - pullbacks[i - 1]
        assert -1e-6 <= diff < 0.85, (gaps[i - 1], gaps[i], pullbacks[i - 1], pullbacks[i])
        fm_diff = full_masks[i] - full_masks[i - 1]
        assert -1e-6 <= fm_diff < 0.05, (gaps[i - 1], gaps[i], full_masks[i - 1], full_masks[i])
    for a, b in ((1.49, 1.50), (1.50, 1.51), (3.99, 4.00), (4.00, 4.01)):
        assert abs(by_g[b] - by_g[a]) < 0.05, (a, b, by_g[a], by_g[b])


def test_ulnar_dev_bounds_caps_v2_and_widens_classic():
    import numpy as np
    import forearm_pass as fp

    lo20, hi20 = np.radians(-20.0), np.radians(20.0)
    r_lo, r_hi = fp.ulnar_dev_bounds(lo20, hi20, 'R', cap=True)
    l_lo, l_hi = fp.ulnar_dev_bounds(lo20, hi20, 'L', cap=True)
    assert abs(np.degrees(r_lo) + 20.0) < 1e-6 and abs(np.degrees(r_hi) - 19.0) < 1e-6, (r_lo, r_hi)
    assert abs(np.degrees(l_lo) + 19.0) < 1e-6 and abs(np.degrees(l_hi) - 20.0) < 1e-6, (l_lo, l_hi)
    # Tighter rig bound stays intact (V2 cap never widens).
    r15_lo, r15_hi = fp.ulnar_dev_bounds(np.radians(-15.0), np.radians(15.0), 'R', cap=True)
    assert abs(np.degrees(r15_hi) - 15.0) < 1e-6
    # Classic widens to 32 deg (main behavior).
    rc_lo, rc_hi = fp.ulnar_dev_bounds(lo20, hi20, 'R', cap=False)
    lc_lo, lc_hi = fp.ulnar_dev_bounds(lo20, hi20, 'L', cap=False)
    assert abs(np.degrees(rc_hi) - 32.0) < 1e-6 and abs(np.degrees(lc_lo) + 32.0) < 1e-6


def test_engine_profile_isolates_classic_from_v2():
    import json
    import os
    from pathlib import Path
    import subprocess
    import sys

    v2_keys = (
        'IS_V2', 'PLAY_V2', 'ROTATE_V2', 'TOUCH_V2', 'VARY_V2', 'WRIST_LEAD_V2',
        'SPLAY_CAP_V2', 'SLOT_SAFE', 'REST_V2', 'TORSO_SWAY', 'ULNAR_CAP_V2',
    )
    cl = motion_profile.load_profile({'KEYTYR_HAND_ENGINE': 'classic'})
    assert cl['ENGINE'] == 'classic' and not cl['LOOKAHEAD'] and cl['BAKED_SUSTAIN_MODE'] == 'off'
    assert all(cl[k] is False for k in v2_keys), {k: cl[k] for k in v2_keys}
    assert cl['BIOMECH'] and cl['RESTPOSE'] and cl['ARMANGLE'] and cl['LETGO']

    v2 = motion_profile.load_profile({'KEYTYR_HAND_ENGINE': 'v2'})
    assert v2['ENGINE'] == 'v2' and not v2['LOOKAHEAD'] and v2['BAKED_SUSTAIN_MODE'] == 'auto'
    assert all(v2[k] is True for k in v2_keys), {k: v2[k] for k in v2_keys}

    la = motion_profile.load_profile({'KEYTYR_HAND_ENGINE': 'lookahead'})
    assert la['ENGINE'] == 'lookahead' and la['LOOKAHEAD'] and la['BAKED_SUSTAIN_MODE'] == 'off'
    assert all(la[k] is False for k in v2_keys)

    ov = motion_profile.load_profile({'KEYTYR_HAND_ENGINE': 'classic', 'KEYTYR_EXP': 'restv2,torsosway'})
    assert ov['REST_V2'] and ov['TORSO_SWAY'] and not ov['PLAY_V2']
    off = motion_profile.load_profile({'KEYTYR_HAND_ENGINE': 'v2', 'KEYTYR_EXP': 'noplayv2,restv1,nobakedsustain'})
    assert not off['PLAY_V2'] and not off['SLOT_SAFE'] and not off['REST_V2'] and off['BAKED_SUSTAIN_MODE'] == 'off'

    try:
        motion_profile.load_profile({'KEYTYR_HAND_ENGINE': 'invalid-engine'})
        raise AssertionError('expected ValueError for unknown engine')
    except ValueError:
        pass

    solver_dir = str(Path(__file__).resolve().parent)
    code = (
        'import json, sys; sys.path.insert(0, ' + repr(solver_dir) + '); '
        'import motion_profile as mp, own_gen as og, gpu_refine as gr, rest_pose as rp, '
        'forearm_pass as fp, travel_shape as ts, midi_note_plan as mnp; '
        'three = [{"pitch": 67, "start": 0.0, "end": 2.0, "soundStart": 0.0, "soundEnd": 2.0, "velocity": 80, "lockedHand": "R"}, '
        '{"pitch": 64, "start": 0.5, "end": 0.8, "soundStart": 0.5, "soundEnd": 0.8, "velocity": 80, "lockedHand": "R"}, '
        '{"pitch": 60, "start": 1.0, "end": 1.3, "soundStart": 1.0, "soundEnd": 1.3, "velocity": 80, "lockedHand": "R"}]; '
        'pl, _, _ = mnp.finger_notes(three, baked_sustain=True); '
        'print(json.dumps({'
        '"engine": mp.ENGINE, "og_v2": og.PLAY_V2, "gr_v2": gr.PLAY_V2, "gr_splay": gr.SPLAY_CAP_V2, '
        '"rp_v2": rp.REST_V2, "rp_back": rp.BACK_M, "rp_f2": list(rp.REST_FLEX_DEG[2]), '
        '"fp_sway": fp.TORSO_SWAY, "fp_ulnar": fp.ULNAR_DEV_DEG, "ts_slot": ts.SLOT_SAFE, '
        '"rel0": pl[0]["release"]}))'
    )
    env = {k: v for k, v in os.environ.items() if k not in ('KEYTYR_HAND_ENGINE', 'KEYTYR_EXP', 'KEYTYR_TOUCH')}
    env['KEYTYR_HAND_ENGINE'] = 'classic'
    res = subprocess.run([sys.executable, '-c', code], env=env, capture_output=True, text=True, check=True)
    snap = json.loads(res.stdout.strip().splitlines()[-1])
    assert snap == {
        'engine': 'classic', 'og_v2': False, 'gr_v2': False, 'gr_splay': False,
        'rp_v2': False, 'rp_back': 0.055, 'rp_f2': [16.0, 26.0, 10.0],
        'fp_sway': False, 'fp_ulnar': 32.0, 'ts_slot': False,
        'rel0': 2.0,
    }, snap


def test_v3_profile_flags_and_isolation():
    import json
    import os
    from pathlib import Path
    import subprocess
    import sys

    v3_keys = (
        'IS_V3', 'PLAY_V3', 'CONTACT_AWARE_V3', 'WEIGHT_TRANSFER_V3',
        'INDEPENDENCE_V3', 'STIFFNESS_V3', 'PREP_V3', 'CONTINUITY_V3',
    )
    for eng in ('classic', 'v2', 'lookahead'):
        prof = motion_profile.load_profile({'KEYTYR_HAND_ENGINE': eng})
        assert all(prof[k] is False for k in v3_keys), (eng, {k: prof[k] for k in v3_keys})
    v3 = motion_profile.load_profile({'KEYTYR_HAND_ENGINE': 'v3'})
    assert v3['ENGINE'] == 'v3' and v3['IS_V2'] and v3['PLAY_V2'] and not v3['LOOKAHEAD']
    assert all(v3[k] is True for k in v3_keys), {k: v3[k] for k in v3_keys}
    off_all = motion_profile.load_profile({'KEYTYR_HAND_ENGINE': 'v3', 'KEYTYR_EXP': 'noplayv3'})
    assert off_all['PLAY_V2'] and not off_all['PLAY_V3'] and all(not off_all[k] for k in v3_keys[1:])
    off_one = motion_profile.load_profile({'KEYTYR_HAND_ENGINE': 'v3', 'KEYTYR_EXP': 'noweighttransfer,nostiffness'})
    assert off_one['PLAY_V3'] and not off_one['WEIGHT_TRANSFER_V3'] and not off_one['STIFFNESS_V3'] and off_one['PREP_V3']
    opt_in = motion_profile.load_profile({'KEYTYR_HAND_ENGINE': 'v2', 'KEYTYR_EXP': 'playv3'})
    assert opt_in['PLAY_V3'] and opt_in['CONTINUITY_V3']

    solver_dir = str(Path(__file__).resolve().parent)
    code = (
        'import json, sys; sys.path.insert(0, ' + repr(solver_dir) + '); '
        'import motion_profile as mp, own_gen as og, gpu_refine as gr, travel_shape as ts; '
        'print(json.dumps({"eng": mp.ENGINE, "og3": og.PLAY_V3, "gr3": gr.PLAY_V3, '
        '"prep3": ts.PREP_V3, "cont3": ts.CONTINUITY_V3, "k_v3": gr.TOGETHER_K == gr.TOGETHER_K_V3}))'
    )
    for eng, expect in (('v2', False), ('v3', True)):
        env = {k: v for k, v in os.environ.items() if k not in ('KEYTYR_HAND_ENGINE', 'KEYTYR_EXP', 'KEYTYR_TOUCH')}
        env['KEYTYR_HAND_ENGINE'] = eng
        res = subprocess.run([sys.executable, '-c', code], env=env, capture_output=True, text=True, check=True)
        snap = json.loads(res.stdout.strip().splitlines()[-1])
        assert snap == {'eng': eng, 'og3': expect, 'gr3': expect, 'prep3': expect, 'cont3': expect, 'k_v3': expect}, snap


def test_v3_contact_aware_weight_transfer_independence_stiffness():
    import numpy as np
    import gpu_refine as gr

    # 1. Contact-aware attenuation.
    hs = np.linspace(0.0, 1.0, 21)
    qs = og.contact_quiet_scale(hs)
    assert abs(qs[0] - 1.0) < 1e-9 and qs[-1] <= 0.30 + 1e-9
    assert np.all(np.diff(qs) <= 1e-9)
    assert float(og.contact_quiet_scale(1.0, 1.0)) < float(og.contact_quiet_scale(1.0, 0.0))

    # 2. Weight transfer (legato active, mirror-symmetric, zero on detached gap).
    times = np.arange(0.0, 2.0, 1.0 / 60.0)
    g_up = [{'t': 0.5, 'max_off': 1.0, 'x': 0.0, 'e_rel': 0.7, 'n': 1, 'span': 0.0},
            {'t': 1.0, 'max_off': 1.5, 'x': 0.05, 'e_rel': 0.7, 'n': 1, 'span': 0.0}]
    sx, sy, sz, rl = og.compute_weight_transfer(times, g_up)
    idx_b = int(round(1.0 * 60))
    idx_r = int(round(1.032 * 60))
    assert sx[idx_b] > 0.001 and sy[idx_b] < -0.001 and sz[idx_b] < -0.0005 and rl[idx_r] < -0.01
    assert np.all(np.abs(sx) <= 0.0055 + 1e-9) and np.all(np.abs(rl) <= 5.5 * og.DEG + 1e-9)
    g_dn = [dict(g_up[0], x=0.05), dict(g_up[1], x=0.0)]
    sx_d, sy_d, sz_d, rl_d = og.compute_weight_transfer(times, g_dn)
    assert np.allclose(sx_d, -sx, atol=1e-9) and np.allclose(rl_d, -rl, atol=1e-9) and np.allclose(sy_d, sy, atol=1e-9)
    g_det = [dict(g_up[0], max_off=0.70), dict(g_up[1])]
    assert all(np.allclose(a, 0.0) for a in og.compute_weight_transfer(times, g_det))
    # C^2 continuity under worst-case asymmetry (sig_pre=0.036 vs sig_post=0.115):
    # value, velocity, and acceleration step jumps must all shrink monotonically as h -> 0.
    g_asym = [
        {'t': 0.92, 'max_off': 1.02, 'x': 0.0, 'e_rel': 1.0, 'n': 1, 'span': 0.0},
        {'t': 1.00, 'max_off': 1.80, 'x': 0.12, 'e_rel': 1.0, 'n': 1, 'span': 0.0},
        {'t': 1.80, 'max_off': 2.00, 'x': 0.12, 'e_rel': 1.0, 'n': 1, 'span': 0.0},
    ]
    def _max_jumps(h):
        tf = np.arange(0.85, 1.20, h)
        _, sy_f, _, rl_f = og.compute_weight_transfer(tf, g_asym)
        deg = np.rad2deg(rl_f)
        v = np.diff(deg) / h
        a = np.diff(deg, n=2) / (h * h)
        return float(np.max(np.abs(np.diff(deg)))), float(np.max(np.abs(np.diff(v)))), float(np.max(np.abs(np.diff(a)))), float(np.max(np.abs(np.diff(sy_f))))
    j_coarse = _max_jumps(0.002)
    j_fine = _max_jumps(0.00025)
    assert j_fine[0] < 0.05 and j_fine[0] < 0.2 * j_coarse[0], (j_coarse, j_fine)
    assert j_fine[1] < 0.2 * j_coarse[1], (j_coarse, j_fine)
    assert j_fine[2] < 0.2 * j_coarse[2], (j_coarse, j_fine)
    assert j_fine[3] < 0.2 * j_coarse[3], (j_coarse, j_fine)

    # 3. Finger independence hierarchy (index & pinky freer than ring; 2-3 > 4-5 > 3-4).
    k3 = np.asarray(gr.TOGETHER_K_V3)
    assert k3[0].sum() < k3[2].sum() and k3[3].sum() < k3[2].sum()
    lim = np.asarray(gr.COUPLE_LIM_V3_DEG)
    assert np.all(lim[0] > lim[2]) and np.all(lim[2] > lim[1])

    # 4. Dynamic stiffness profile.
    nf = 120
    own_easy = np.full((nf, 5), -1); own_easy[:, 1] = 40
    own_hard = np.full((nf, 5), -1); own_hard[:, [0, 2, 4]] = [40, 47, 52]
    wide_step = np.zeros(nf); wide_step[60:] = 1.0
    wx_still = np.zeros(nf)
    wx_fast = np.linspace(0.0, 0.9, nf)
    s_easy = gr.compute_stiffness_profile(own_easy, np.zeros(nf), wx_still, 60.0)
    s_hard = gr.compute_stiffness_profile(own_hard, np.ones(nf), wx_fast, 60.0)
    assert float(s_easy.mean()) < float(s_hard.mean()) - 0.5
    s_step = gr.compute_stiffness_profile(own_easy, wide_step, wx_still, 60.0)
    assert s_step.min() >= 0.0 and s_step.max() <= 1.0 and np.abs(np.diff(s_step)).max() < 0.08


if __name__ == '__main__':
    test_classic_does_not_advance_octaves()
    test_soft_restrike_keeps_its_dynamics()
    test_linked_octaves_preserve_audio_and_locks()
    test_octave_restrikes_keep_each_audio_event()
    test_preview_reach_uses_future_groups_and_rest()
    test_wrist_lead_respects_release()
    test_pedal_and_travel(); test_split_keeps_hands_apart(); test_wide_chord_is_rolled()
    test_wide_chord_roll_never_reverses_next_note()
    test_explicit_locked_hand_never_auto_moved()
    test_inferred_two_track_auto_shares_wide_chord()
    test_restrike_preserves_sound_end_titanic()
    test_chopin_0449_no_same_finger_same_frame()
    test_hand_share_bach_39s_and_schubert_166s()
    test_chopin_0439_travel_time_prevents_r2_teleport()
    test_debussy_127s_l5_and_135s_r34_separated()
    test_wide_dyad_releases_thumb_blocking_hold()
    test_no_impossible_octave_finger_pair_on_held_note()
    test_no_cramped_adjacent_dyad_and_baked_sustain_release()
    test_unpedalled_playable_holds_are_never_cut_early()
    test_rest_weights_continuous_across_thresholds()
    test_ulnar_dev_bounds_caps_v2_and_widens_classic()
    test_engine_profile_isolates_classic_from_v2()
    test_v3_profile_flags_and_isolation()
    test_v3_contact_aware_weight_transfer_independence_stiffness()
    print('own_gen travel ok')
