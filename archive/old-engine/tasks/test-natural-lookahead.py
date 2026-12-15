"""Regression: an identical opening can need different fingers depending on what follows.

Run with the same pretty-midi and pygame environment as the Natural exporter.
"""
from pathlib import Path
import argparse
import json
import sys
from tempfile import TemporaryDirectory

import pretty_midi

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'external/3D-piano-animator'))
from export3d import Export


def write_phrase(path, continuation):
    midi = pretty_midi.PrettyMIDI()
    right = pretty_midi.Instrument(0, name='Right Hand')
    left = pretty_midi.Instrument(0, name='Left Hand')
    for i, pitch in enumerate((60, 62, 64, *continuation)):
        start = .5 + i*.24
        right.notes.append(pretty_midi.Note(78, pitch, start, start+.18))
    left.notes.append(pretty_midi.Note(62, 41, .5, 2.36))
    midi.instruments = [right, left]
    midi.write(str(path))


def test_lookahead():
    openings = []
    with TemporaryDirectory() as temp:
        # Same path, tracks, bass, velocity, articulation, clock and first three melody notes.
        path = Path(temp) / 'phrase.mid'
        for tail in ((65, 67, 69, 71, 72), (67, 72, 76, 79, 84)):
            write_phrase(path, tail)
            performance = Export(str(path))
            animator = performance.hands['R']
            notes = sorted((note for _, _, note in animator.performance), key=lambda n: n.start)
            assert [n.pitch for n in notes] == [60, 62, 64, *tail]
            assert len(performance.hands['L'].performance) == 1
            assert all(animator.finger_for(n) in range(1, 6) for n in notes)
            openings.append([(n.pitch, n.start, n.end, n.velocity, animator.finger_for(n)) for n in notes[:3]])
    first, second = openings
    assert [n[:-1] for n in first] == [n[:-1] for n in second]
    assert [n[-1] for n in first] != [n[-1] for n in second], 'Planner ignored the upcoming leap'
    print('Opening fingers for stepwise and leaping continuations:', *[[n[-1] for n in p] for p in openings])
    return openings


def check_bakes(paths, openings):
    final = []
    for path, opening in zip(paths, openings):
        motion = json.loads(path.read_bytes())
        assert motion['metadata']['rigRevision'] == 'blender-hands-v8'
        notes = {n['id']: n for n in motion['notes']}
        assert len(notes) == len(motion['contacts']) == 9
        assert set(notes) == {c['noteId'] for c in motion['contacts']}
        contacts = sorted((c for c in motion['contacts'] if c['hand'] == 'R'),
                          key=lambda c: notes[c['noteId']]['on'])
        assert len(contacts) == 8
        fingers = []
        for contact, (pitch, on, off, velocity, _) in zip(contacts[:3], opening):
            n = notes[contact['noteId']]
            assert n['pitch'] == pitch and contact['keyId'] == f'Key{pitch}'
            assert abs(n['on']-on)<1e-5 and abs(n['off']-off)<1e-5
            assert round(n['velocity']*127)==velocity
            fingers.append(contact['finger'])
        final.append(fingers)
    assert final[0] != final[1], 'The final Natural take lost the context-dependent opening'
    print('Baked v8 opening fingers:', *final)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baked', nargs=2, type=Path, metavar=('STEP', 'LEAP'),
                        help='Also verify the two final motion files produced by bake-natural-midi.ps1')
    args = parser.parse_args()
    openings = test_lookahead()
    if args.baked:
        check_bakes(args.baked, openings)
