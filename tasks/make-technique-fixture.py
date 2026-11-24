"""Write tasks/technique-fixture.json: a 17 s test piece made of the passages the user said look unnatural (2026-11-23):
repeated and running octaves, a fast two-octave scale, left-hand octave leaps under block chords, and a black-key passage.
Notes only, our own composition, used to compare engine variants (tasks/technique-measure.py).

  python tasks/make-technique-fixture.py
"""
import json
from pathlib import Path

notes = []


def add(pitch, start, dur, vel=90):
    notes.append({'pitch': pitch, 'start': round(start, 3), 'end': round(start + dur, 3), 'velocity': vel})


# A 0-4 s: right-hand repeated octaves moving C -> E -> G -> C, left hand holds
t = 0.2
for lo in (60, 64, 67, 72):
    for _ in range(4):
        add(lo, t, 0.2, 96); add(lo + 12, t, 0.2, 96); t += 0.24
add(48, 0.2, 1.9, 70); add(43, 2.1, 1.9, 70)
# B 4.2-6.2 s: two-octave C major scale up and down at 0.12 s, Alberti bass
scale = [60, 62, 64, 65, 67, 69, 71, 72, 74, 76, 77, 79, 81, 83, 84]
t = 4.2
for p in scale + scale[-2::-1]:
    add(p, t, 0.11, 80); t += 0.12
for i, p in enumerate([48, 55, 52, 55] * 2):
    add(p, 4.2 + i * 0.24, 0.22, 60)
# C 8-12 s: left-hand octave leaps under right-hand block chords
for i, lo in enumerate((36, 43, 33, 41, 36, 43, 33, 41)):
    add(lo, 8.0 + i * 0.5, 0.42, 92); add(lo + 12, 8.0 + i * 0.5, 0.42, 92)
for i, ch in enumerate(((60, 64, 67), (65, 69, 72), (67, 71, 74), (72, 76, 79))):
    for p in ch:
        add(p, 8.0 + i * 1.0, 0.9, 78)
# D 12.2-14.6 s: black-key passage (E-flat major), left hand held
line = [63, 67, 70, 75, 74, 70, 67, 63, 65, 68, 72, 77]
for i, p in enumerate(line):
    add(p, 12.2 + i * 0.2, 0.18, 84)
add(39, 12.2, 1.2, 65); add(44, 13.4, 1.2, 65)
# E 14.9-16.4 s: running octaves down from C6
for i, p in enumerate((84, 83, 81, 79, 77, 76, 74, 72)):
    add(p, 14.9 + i * 0.18, 0.16, 100); add(p - 12, 14.9 + i * 0.18, 0.16, 100)

out = Path(__file__).with_name('technique-fixture.json')
out.write_text(json.dumps({'t0': 0.0, 'fps': 60.0, 'frames': 60 * 18, 'notes': notes, 'pedals': []}, indent=0))
assert len(notes) == (32 + 2) + (29 + 8) + (16 + 12) + (12 + 2) + 16, len(notes)   # sections A..E
print(out, len(notes), 'notes')
