"""Short MIDI-like fixtures with stable note IDs. Times in seconds, velocity 0..1."""


def n(fid, i, pitch, on, dur, vel=0.7, **kw):
    return {'id': f'{fid}-{i:02d}', 'pitch': pitch, 'on': round(on, 6), 'off': round(on + dur, 6), 'velocity': vel, 'channel': 0, **kw}


def seq(fid, pitches, start, step, dur, vel=0.7, offset=0, **kw):
    return [n(fid, offset + i, p, start + i * step, dur, vel, **kw) for i, p in enumerate(pitches)]


def fixtures():
    F = {}
    F['white-single'] = {'notes': [n('ws', 0, 60, 0.5, 0.6)], 'expect': 'one white key, right hand'}
    F['black-single'] = {'notes': [n('bs', 0, 66, 0.5, 0.6)], 'expect': 'one black key'}
    F['repeated'] = {'notes': seq('rp', [64] * 4, 0.5, 0.22, 0.17), 'expect': 'same key four times; key must rise between strikes'}
    F['chord-white'] = {'notes': [n('cw', i, p, 0.5, 0.8) for i, p in enumerate([60, 64, 67, 72])], 'expect': 'C major with octave, 1-2-3-5'}
    F['chord-mixed'] = {'notes': [n('cm', i, p, 0.5, 0.5) for i, p in enumerate([62, 66, 69])]
                        + [n('cm', 3 + i, p, 1.2, 0.5) for i, p in enumerate([63, 67, 70])], 'expect': 'mixed black/white chords'}
    F['scale-thumb-under'] = {'notes': seq('sc', [60, 62, 64, 65, 67, 69, 71, 72, 71, 69, 67, 65, 64, 62, 60], 0.5, 0.2, 0.18),
                              'expect': 'C major up/down, thumb passes under and fingers cross over'}
    F['octave'] = {'notes': [n('oc', 2 * i + k, p + 12 * k, 0.5 + 0.5 * i, 0.4) for i, p in enumerate([60, 62, 64]) for k in (0, 1)],
                   'expect': 'octaves 1-5'}
    F['jump'] = {'notes': [n('jp', 0, 60, 0.5, 0.25), n('jp', 1, 84, 0.9, 0.3)], 'expect': 'two-octave jump in 0.4 s'}
    F['long-over-short'] = {'notes': [n('ls', 0, 60, 0.5, 1.6)] + seq('ls', [64, 65, 67, 65, 64], 0.75, 0.25, 0.22, offset=1),
                            'expect': 'thumb holds C while other fingers play'}
    F['unreachable'] = {'notes': [n('ur', 0, 60, 0.5, 0.6, lockedHand='R'), n('ur', 1, 79, 0.5, 0.6, lockedHand='R')],
                        'expect': 'C4+G5 (19 semitones) in one hand must be reported, not stretched or dropped'}
    F['locked-finger'] = {'notes': seq('lf', [60, 62, 64, 65, 67], 0.5, 0.25, 0.2)[:2]
                          + [n('lf', 2, 64, 1.0, 0.2, lockedHand='R', lockedFinger=2)] + seq('lf', [65, 67], 1.25, 0.25, 0.2, offset=3),
                          'expect': 'E4 locked to finger 2 is kept'}
    F['left-hand'] = {'notes': [n('lh', i, p, 0.5, 0.6) for i, p in enumerate([48, 52, 55])] + seq('lh', [55, 53, 52, 50, 48], 1.3, 0.22, 0.2, offset=3),
                      'expect': 'left-hand chord then descending run (mirror check)'}
    F['two-hands-pedal'] = {'notes': [n('tp', 0, 36, 0.5, 0.3)] + seq('tp', [72, 74, 76, 77], 0.5, 0.3, 0.25, offset=1),
                            'pedals': [{'t': 0.4, 'channel': 0, 'controller': 64, 'value': 127}, {'t': 1.9, 'channel': 0, 'controller': 64, 'value': 0}],
                            'expect': 'pedal extends sound to 1.9 s; key/finger release stays at note-off'}
    # labelled block chords, 0.8 s apart; expected fingers = common teaching fingering (thumb side first)
    shapes = [([60, 64, 67], [1, 3, 5], 'C'), ([62, 66, 69], [1, 3, 5], 'D'), ([63, 67, 70], [1, 3, 5], 'Eb'),
              ([66, 69, 73], [1, 3, 5], 'F#m'), ([64, 67, 72], [1, 2, 5], 'C/E'), ([67, 72, 76], [1, 3, 5], 'C/G'),
              ([60, 64, 67, 70], [1, 2, 3, 5], 'C7')]
    notes = []
    for i, (ps, fs, _) in enumerate(shapes):
        notes += [n('ch', 10 * i + j, p, 0.5 + 0.8 * i, 0.5, expectFinger=f) for j, (p, f) in enumerate(zip(ps, fs))]
    notes += [n('ch', 90 + j, p, 0.5 + 0.8 * len(shapes), 0.5, expectFinger=f) for j, (p, f) in enumerate(zip([48, 52, 55], [5, 3, 1]))]
    F['chord-shapes'] = {'notes': notes, 'expect': 'C D Eb F#m C/E C/G C7 (right) and C (left) with standard fingering'}
    F.update(stretch_fixtures())
    F.update(hard_fixtures())
    return F


def hard_fixtures():
    """Passages real songs contain that the short fixtures above do not (2026-11-15): fast, far, repeated, crossing."""
    up = [60, 62, 64, 65, 67, 69, 71]
    run2 = [p + 12 * o for o in range(2) for p in up] + [84]                      # C4..C6, 15 notes
    arp = [p + 12 * o for o in range(3) for p in (48, 52, 55)] + [84]               # C3..C6 broken chord, left then right
    return {
        'fast-scale-2oct': {'notes': seq('fs', run2 + run2[-2::-1], 0.5, 0.09, 0.08),
                            'expect': 'C major two octaves up and down at 11 notes/s (sixteenths at ~170 bpm)'},
        'trill': {'notes': seq('tr', [64, 65] * 8, 0.5, 0.07, 0.06), 'expect': 'E-F trill, 14 notes/s, fingers 2-3 or 3-4'},
        'fast-repeat': {'notes': seq('fr', [67] * 8, 0.5, 0.1, 0.07), 'expect': 'same key 10 times/s; key must rise between strikes (or alternate fingers)'},
        'arpeggio-wide': {'notes': seq('ar', arp, 0.5, 0.11, 0.2), 'expect': 'C major broken chord over three octaves, passing between hands'},
        'octave-run': {'notes': [n('or', 2 * i + k, p + 12 * k, 0.5 + 0.18 * i, 0.15, lockedHand='R') for i, p in enumerate([60, 62, 64, 65, 67, 65, 64, 62, 60]) for k in (0, 1)],
                       'expect': 'right-hand octaves stepping at 5.5/s'},
        'hand-cross': {'notes': [n('hc', 0, 48, 0.5, 0.6, lockedHand='L')] + seq('hc', [72, 76, 79], 0.5, 0.25, 0.2, offset=1, lockedHand='R')
                       + [n('hc', 4, 81, 1.3, 0.3, lockedHand='L')],
                       'expect': 'left hand crosses over the right hand to play A5 (hand-hand collision must be avoided)'},
    }


def stretch_fixtures():
    """User's own reach (2026-11-14): C-C octave is comfortable, C-D (a ninth) is the maximum and needs the shallow front of the keys."""
    return {
        'stretch-octave': {'notes': [n('so', 0, 60, 0.5, 0.8, lockedHand='R'), n('so', 1, 72, 0.5, 0.8, lockedHand='R'), n('so', 2, 62, 1.5, 0.8, lockedHand='R'), n('so', 3, 74, 1.5, 0.8, lockedHand='R')],
                           'expect': 'C4+C5 then D4+D5, thumb and little finger (comfortable octave)'},
        'stretch-ninth': {'notes': [n('sn', 0, 60, 0.5, 0.8, lockedHand='R'), n('sn', 1, 74, 0.5, 0.8, lockedHand='R')],
                          'expect': 'C4+D5 (14 semitones): the maximum stretch of the user hand; should be reachable at the front of the keys'},
    }
