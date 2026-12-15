"""Minimal Standard MIDI File reader (no dependencies): notes and sustain pedal in seconds.

  notes, pedals, info = read_midi(path)
  notes:  [{'id', 'pitch', 'on', 'off', 'velocity' (0..1), 'channel', 'track'}]
  piano_only (default): in a file that has a piano part (General MIDI programs 0-7) and other instruments (strings, pads,
  flutes...), only the piano part is kept, as the app's MIDI analyzer does (a Titanic file fed its strings and pan flute to
  the hands: 84 notes in 12 s instead of the piano's 51). info['droppedNonPiano'] counts what was left out.
  pedals: [{'t', 'channel', 'controller': 64, 'value'}]
"""

import struct
from pathlib import Path


def _vlq(data, i):
    v = 0
    while True:
        b = data[i]; i += 1
        v = (v << 7) | (b & 0x7F)
        if not b & 0x80:
            return v, i


def read_midi(path, drop_drums=True, piano_only=True):
    data = Path(path).read_bytes()
    if data[:4] != b'MThd':
        raise ValueError('not a Standard MIDI File')
    hlen, fmt, ntrk, div = struct.unpack('>IHHH', data[4:14])
    if div & 0x8000:
        raise ValueError('SMPTE time division is not supported')
    i = 8 + hlen
    events = []                                   # (tick, order, kind, track, payload)
    hand_tracks = {}
    for tr in range(ntrk):
        if data[i:i + 4] != b'MTrk':
            raise ValueError(f'track {tr}: bad chunk')
        tlen = struct.unpack('>I', data[i + 4:i + 8])[0]
        j, end, tick, status = i + 8, i + 8 + tlen, 0, 0
        while j < end:
            d, j = _vlq(data, j); tick += d
            b = data[j]
            if b == 0xFF:                          # meta
                typ = data[j + 1]; ln, j = _vlq(data, j + 2)
                if typ == 0x03:
                    name = data[j:j + ln].strip().lower()
                    if name in (b'left hand', b'right hand'):
                        hand_tracks[tr] = 'L' if name == b'left hand' else 'R'
                if typ == 0x51:
                    events.append((tick, 0, 'tempo', tr, int.from_bytes(data[j:j + 3], 'big')))
                j += ln
                continue
            if b in (0xF0, 0xF7):                  # sysex
                ln, j = _vlq(data, j + 1); j += ln
                continue
            if b & 0x80:
                status = b; j += 1
            hi, ch = status & 0xF0, status & 0x0F
            n = 1 if hi in (0xC0, 0xD0) else 2
            a, c = data[j], (data[j + 1] if n == 2 else 0)
            j += n
            if hi == 0x90 and c > 0:
                events.append((tick, 2, 'on', tr, (ch, a, c)))
            elif hi == 0x80 or (hi == 0x90 and c == 0):
                events.append((tick, 1, 'off', tr, (ch, a)))
            elif hi == 0xB0 and a == 64:
                events.append((tick, 1, 'pedal', tr, (ch, c)))
            elif hi == 0xC0:
                events.append((tick, 0, 'program', tr, (ch, a)))
        i = end
    events.sort(key=lambda e: (e[0], e[1]))
    # ticks -> seconds through the tempo map
    us_per_q, last_tick, sec = 500000, 0, 0.0
    open_notes, notes, pedals, program = {}, [], [], {}
    for tick, _, kind, tr, p in events:
        sec += (tick - last_tick) * us_per_q / 1e6 / div; last_tick = tick
        if kind == 'tempo':
            us_per_q = p
        elif kind == 'program':
            program[p[0]] = p[1]
        elif kind == 'on':
            ch, pitch, vel = p
            if drop_drums and ch == 9:
                continue
            open_notes.setdefault((ch, pitch), []).append((sec, vel, tr, program.get(ch, 0)))
        elif kind == 'off':
            ch, pitch = p
            stack = open_notes.get((ch, pitch))
            if stack:
                pos = next((i for i, entry in enumerate(stack) if entry[2] == tr), 0)
                on, vel, t, prog = stack.pop(pos)
                notes.append({'pitch': pitch, 'on': round(on, 6), 'off': round(max(sec, on + 0.02), 6), 'velocity': round(vel / 127, 4), 'channel': ch, 'track': t, 'program': prog})
        elif kind == 'pedal':
            pedals.append({'t': round(sec, 6), 'channel': p[0], 'controller': 64, 'value': p[1]})
    for (ch, pitch), stack in open_notes.items():      # never released: end at the last event
        for on, vel, t, prog in stack:
            notes.append({'pitch': pitch, 'on': round(on, 6), 'off': round(max(sec, on + 0.1), 6), 'velocity': round(vel / 127, 4), 'channel': ch, 'track': t, 'program': prog})
    dropped = 0
    if piano_only and any(n['program'] < 8 for n in notes) and any(n['program'] >= 8 for n in notes):
        kept = [n for n in notes if n['program'] < 8]
        dropped, notes = len(notes) - len(kept), kept
    notes.sort(key=lambda n: (n['on'], n['pitch']))
    for k, n in enumerate(notes):
        n['id'] = f'm{k:05d}'
        if n['track'] in hand_tracks:
            n['lockedHand'] = hand_tracks[n['track']]
    return notes, pedals, {'format': fmt, 'tracks': ntrk, 'division': div, 'durationS': round(sec, 3), 'droppedNonPiano': dropped}


def piano_strikes(notes):
    """Collapse stacked note-ons within one MIDI voice before planning.

    Keep the first source ID, strongest attack and longest release. Match exact
    source times only, before pitch folding, editor rounding or restrike trims.
    Independent tracks, channels, instruments and real re-attacks stay separate.
    """
    strikes = {}
    for n in notes:
        key = (n.get('track', 0), n.get('channel', 0), n.get('program', 0),
               n['pitch'], n['on'])
        if key not in strikes:
            strikes[key] = dict(n)
        else:
            strike = strikes[key]
            strike['off'] = max(strike['off'], n['off'])
            strike['velocity'] = max(strike['velocity'], n['velocity'])
    return list(strikes.values())


def trim_restrikes(notes):
    """Prepare piano notes: fit pitches onto 88 keys, restore ends and clip against surviving strikes."""
    result = [dict(n, off=n.get('sourceOff', n['off'])) for n in notes]
    previous = {}
    for n in sorted(result, key=lambda note: note['on']):
        n['pitch'] = piano_pitch(n['pitch'])
        voice = n.get('channel', 0), n['pitch']
        prev = previous.get(voice)
        if prev and prev['off'] > n['on']:
            prev.setdefault('sourceOff', prev['off'])
            prev['off'] = max(prev['on'] + .02, n['on'])
        previous[voice] = n
    return result


def piano_pitch(pitch):
    while pitch < 21:
        pitch += 12
    while pitch > 108:
        pitch -= 12
    return pitch


if __name__ == '__main__':
    import sys
    ns, ps, info = read_midi(sys.argv[1])
    print(info, len(ns), 'notes', len(ps), 'pedal events', 'pitch range', min(n['pitch'] for n in ns), max(n['pitch'] for n in ns))
