"""Restore the original two-channel score after retargeting a complete Hand-thesia export."""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'handoff-bundle/hand-solver'))
from midi_io import read_midi
from motion import sound_ends


def restore(motion, midi):
    notes, pedals, info = read_midi(midi)
    by_pitch = defaultdict(list)
    strikes = {c['noteId'] for c in motion['contacts']}
    for n in motion['notes']:
        if n['id'] in strikes:
            by_pitch[n['pitch']].append(n)
    groups = defaultdict(list)
    for n in notes:
        closest = min(by_pitch[n['pitch']], key=lambda s: abs(s['on'] - n['on']), default=None)
        # Hand-thesia merges same-key onsets within 5 ms, then rounds to 4 decimal places.
        if closest is None or abs(closest['on'] - n['on']) > .005051:
            raise ValueError(f"No corresponding key strike for MIDI event {n['id']}")
        groups[closest['id']].append(n)
    if set(groups) != strikes or any(n['off'] > motion['t0'] + (motion['frameCount']-1)*motion['step'] for n in notes):
        raise ValueError('The baked contacts and original MIDI must cover the same complete performance')
    shared = {}
    for strike, group in groups.items():
        group[0]['id'] = strike
        for n in group[1:]:
            shared[n['id']] = strike
    assert len({n['id'] for n in notes}) == len(notes)
    motion.update(notes=notes, pedals=pedals, soundEnd=sound_ends(notes, pedals))
    motion['metadata']['midiScore'] = dict(file=midi.name, sha256=hashlib.sha256(midi.read_bytes()).hexdigest(),
                                         sharedStrikes=shared, **info)
    return dict(notes=len(notes), strikes=len(strikes), shared=len(shared), pedals=len(pedals))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('midi', type=Path)
    parser.add_argument('motion', type=Path)
    args = parser.parse_args()
    motion = json.loads(args.motion.read_bytes())
    print(restore(motion, args.midi))
    tmp = args.motion.with_suffix('.score.tmp')
    tmp.write_text(json.dumps(motion, separators=(',', ':')), encoding='utf-8')
    tmp.replace(args.motion)
