"""Notes -> piano audio (16 kHz mono WAV) for PianoMotion10M, which takes audio, not MIDI.

  python render_audio.py <export.json with notes> <out.wav> [seconds]

Real piano samples from the project's Salamander bank (handoff-bundle/piano-audio, CC BY 3.0, Alexander Holm): nearest
sampled root and velocity layer, repitched by resampling, 0.25 s release fade at the note end.
shortcut: no pedal and no string resonance; upgrade if the model reacts badly to dry audio.
"""
import json
import os
import sys

import numpy as np
import soundfile as sf

HERE = os.path.dirname(os.path.abspath(__file__))
BANK = os.path.join(HERE, '..', '..', 'piano-audio')
SR = 16000
RELEASE_S = 0.25


def render(notes, seconds):
    """notes: [dict(pitch, start, end, velocity 0..127)], times in seconds from 0."""
    bank = json.load(open(os.path.join(BANK, 'bank.json')))['samples']
    cache = {}
    out = np.zeros(int((seconds + 2.0) * SR), np.float32)
    for n in notes:
        if n['start'] >= seconds:
            continue
        v = n['velocity'] / 127
        s = min(bank, key=lambda b: (abs(b['root'] - n['pitch']), abs(b['velocity'] - v)))
        if s['file'] not in cache:
            a, sr = sf.read(os.path.join(BANK, s['file']), dtype='float32')
            cache[s['file']] = (a.mean(1) if a.ndim > 1 else a, sr)
        a, sr = cache[s['file']]
        dur = max(n['end'] - n['start'], 0.05) + RELEASE_S
        ratio = 2 ** ((n['pitch'] - s['root']) / 12) * sr / SR          # source samples per output sample
        m = min(int(dur * SR), int((len(a) - 1) / ratio))
        seg = np.interp(np.arange(m) * ratio, np.arange(len(a)), a).astype(np.float32)
        rel = int(RELEASE_S * SR)
        seg[-rel:] *= np.linspace(1, 0, min(rel, m))[-rel:] if m >= rel else np.linspace(1, 0, m)
        i0 = int(n['start'] * SR)
        out[i0:i0 + m] += seg * (0.3 + 0.7 * v)
    return out / max(1.0, np.abs(out).max() / 0.9)


if __name__ == '__main__':
    d = json.load(open(sys.argv[1]))
    seconds = float(sys.argv[3]) if len(sys.argv) > 3 else d['frames'] / d['fps']
    notes = [dict(pitch=n['pitch'], start=n['start'] - d['t0'], end=n['end'] - d['t0'], velocity=n['velocity']) for n in d['notes']]
    a = render(notes, seconds)
    assert np.isfinite(a).all() and np.abs(a).max() > 0.05, 'silent or broken audio'
    sf.write(sys.argv[2], a, SR)
    print(f'wrote {sys.argv[2]}: {len(a) / SR:.1f} s, {sum(n["start"] < seconds for n in notes)} notes, peak {np.abs(a).max():.2f}')
