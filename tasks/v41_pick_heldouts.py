"""Pure MIDI inspection (zero solver runs) to select 3 untouched 6s held-out windows + SHA256 hashes."""
import hashlib, json, sys
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'handoff-bundle/hand-solver'))
import own_gen

CANDS = [
    ('rach',      ROOT / 'external/corpus/heldout/heldout01_rachmaninoff_op23_4_perf.mid', 'slow legato'),
    ('beethoven', ROOT / 'external/corpus/heldout/heldout04_beethoven_sonata14_3_perf.mid', 'fast / repeated / staccato'),
    ('chopin',    ROOT / 'external/corpus/dev/dev01_chopin_ballade1_perf.mid',             'wide chords / leaps'),
    ('brahms',    ROOT / 'external/corpus/heldout/heldout02_brahms_op118_2_score.mid',     'flat-score chords'),
]

for tag, path, desc in CANDS:
    sha = hashlib.sha256(path.read_bytes()).hexdigest()[:16]
    src = own_gen.load_source(str(path))
    notes = src['notes']
    peds = src.get('pedals', [])
    dur = max(n['end'] for n in notes) if notes else 0.0
    print(f'\n=== {tag} ({desc}) sha={sha} totalNotes={len(notes)} pedals={len(peds)} dur={dur:.1f}s ===')
    # Scan 6s candidate windows
    for t0 in (10.0, 20.0, 30.0, 45.0, 60.0, 75.0, 90.0):
        t1 = t0 + 6.0
        if t1 > dur - 1.0:
            continue
        wn = [n for n in notes if t0 <= n['start'] < t1]
        if len(wn) < 15:
            continue
        ps = [n['pitch'] for n in wn]
        vs = [n['velocity'] for n in wn]
        durs = [n['end'] - n['start'] for n in wn]
        # Count chords (onsets within 0.03s) and repeated pitches
        wn_s = sorted(wn, key=lambda x: (x['start'], x['pitch']))
        grps = []
        for n in wn_s:
            if not grps or n['start'] - grps[-1][0]['start'] > 0.03:
                grps.append([n])
            else:
                grps[-1].append(n)
        max_chord = max(len(g) for g in grps)
        wide_chords = sum(1 for g in grps if len(g) >= 2 and (max(x['pitch'] for x in g) - min(x['pitch'] for x in g)) >= 10)
        reps = sum(1 for a, b in zip(wn_s, wn_s[1:]) if a['pitch'] == b['pitch'] and b['start'] - a['start'] < 0.35)
        print(f'  [{t0:4.0f}-{t1:4.0f}s] n={len(wn):3d} pitch=[{min(ps):2d},{max(ps):2d}] vel=[{min(vs):2d},{max(vs):3d}] '
              f'medDur={np.median(durs):.2f}s maxChord={max_chord} wide>=10st={wide_chords} reps={reps}')
