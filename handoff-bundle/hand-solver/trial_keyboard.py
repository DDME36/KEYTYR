"""Trial keyboard for the solver only: black keys moved to standard offsets. Does not touch the shared layout.

Shared layout centres every black key on a white-key boundary, leaving 10.2 mm between C# and D#.
Pianos split the back of C-E into 5 equal slots and F-B into 7, so black keys sit off-boundary.
Only black-key X moves; widths, heights, hinges and contact regions are copied unchanged.

  .venv-model/Scripts/python.exe handoff-bundle/hand-solver/trial_keyboard.py
  then run with:  $env:HAND_SOLVER_LAYOUT='handoff-bundle/hand-solver/trial-keyboard-layout.json'
"""

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE.parent / 'hand-workshop' / 'keyboard-layout.json'
OUT = HERE / 'trial-keyboard-layout.json'
W = 0.0235
# offset from the white-key boundary, per pitch class (C-E slot 3W/5, F-B slot 4W/7)
OFFSET = {1: 1.5 * 3 * W / 5 - W, 3: 3.5 * 3 * W / 5 - 2 * W,
          6: 1.5 * 4 * W / 7 - W, 8: 3.5 * 4 * W / 7 - 2 * W, 10: 5.5 * 4 * W / 7 - 3 * W}


def build():
    d = json.loads(SRC.read_text())
    d['revision'] = d['revision'] + '+trial-black-offsets'
    d['provenance'] += ' Trial variant written by hand-solver/trial_keyboard.py: black keys at standard offsets.'
    for k in d['keys']:
        if k['white']:
            continue
        dx = OFFSET[k['pitch'] % 12]
        k['restPositionM'][0] += dx
        k['restMatrix'][12] += dx
        k['fullyDepressedMatrix'][12] += dx
    keys = {k['pitch']: k for k in d['keys']}
    gap = lambda a, b: (keys[b]['restPositionM'][0] - keys[a]['restPositionM'][0]) - keys[a]['geometry']['sizeM'][0]
    g = {'C#-D#': gap(61, 63), 'F#-G#': gap(66, 68), 'G#-A#': gap(68, 70)}
    # black keys must still clear their white neighbours' fronts and stay ordered low to high
    xs = [k['restPositionM'][0] for k in d['keys']]
    assert xs == sorted(xs) and all(v > 0.013 for v in g.values()), g
    OUT.write_text(json.dumps(d, indent=1) + '\n', encoding='utf-8')
    print('trial layout', OUT.name, {k: round(v * 1000, 1) for k, v in g.items()}, 'mm gaps')


if __name__ == '__main__':
    build()
