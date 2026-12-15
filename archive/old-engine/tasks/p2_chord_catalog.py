"""Precompute transposable chord fingerings, then rank them at each P2 strike."""
import itertools
import json
import re
import sys
from collections import defaultdict
from pathlib import Path
from time import perf_counter

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'handoff-bundle/hand-solver'))
from calibrate import load_overlay
from keyboard import Keyboard
from rig import load_hands
if __package__:
    from .p2_key_releases import plan_releases
else:
    from p2_key_releases import plan_releases


def build_catalog():
    source = (ROOT / 'external/concert-creator-ai/src/core/fingering/costs.ts').read_text()
    spans = {}
    for a, b, lo, hi, limit in re.findall(
            r"'(\d),(\d)':\s*\{ min: -?\d+, lo: (\d+), hi: (\d+), max: (\d+)", source):
        spans[int(a), int(b)] = tuple(map(int, (lo, hi, limit)))
    assert len(spans) == 10
    catalog = {}
    for size in range(1, 6):
        for offsets in itertools.combinations(range(1, max(v[2] for v in spans.values()) + 1), size - 1):
            shape = (0,) + offsets
            options = []
            for fingers in itertools.combinations(range(1, 6), size):
                penalty = 0
                for i, j in itertools.combinations(range(size), 2):
                    lo, hi, limit = spans[fingers[i], fingers[j]]
                    distance = shape[j] - shape[i]
                    if distance > limit:
                        break
                    penalty += max(lo - distance, distance - hi, 0) ** 2
                else:
                    options.append((fingers, penalty))
            catalog[shape] = options
    return catalog


def candidates(catalog, pitches, side):
    ordered = sorted(pitches, reverse=side == 'L')
    shape = tuple(abs(p - ordered[0]) for p in ordered)
    return [(f if side == 'R' else f[::-1], cost) for f, cost in catalog.get(shape, ())]


def rank_song(motion, catalog, kb, hands, reserve_source=True):
    rows = []
    for side, hand in hands.items():
        strikes = defaultdict(list)
        for c in motion['contacts']:
            if c['hand'] == side:
                strikes[c['phases']['hold'][0]].append(c)
        held = []
        for t, hits in sorted(strikes.items()):
            held = [c for c in held if c['phases']['release'][1] > min(h['phases']['press'][0] for h in hits)]
            pitch = lambda c: int(c['keyId'][3:])
            pitches = sorted(set(map(pitch, hits + held)))
            frame = round((t - .085 - motion['t0']) / motion['step'])
            pose = motion['hands'][side]['dofs'][max(0, min(frame, motion['frameCount'] - 1))]
            fk = hand.fk(np.asarray(pose))
            pads = [fk['p'][i, 2] + cloud @ fk['R'][i, 2].T for i, cloud in enumerate(hand.calib['tips'])]
            distances = []
            for p in pitches:
                key = p - kb.pitch0
                gaps = []
                for cloud in pads:
                    local = cloud - kb.rest_pos[key]
                    gaps.append(min(np.linalg.norm(local - np.clip(local, lo[key], hi[key]), axis=1).min()
                                    for lo, hi in ((kb.region_lo, kb.region_hi), (kb.region2_lo, kb.region2_hi))))
                distances.append(np.array(gaps) * 1000)
            ranked = []
            for fingers, stretch in candidates(catalog, pitches, side):
                if reserve_source and any(fingers[pitches.index(pitch(c))] != c['finger'] for c in held):
                    continue
                if len(pitches) != len(held) + len(hits):
                    continue
                travel = sum(distances[pitches.index(pitch(c))][fingers[pitches.index(pitch(c))]-1] for c in hits)
                ranked.append((round(float(travel + 3 * stretch), 3), fingers))
            rows.append(dict(t=t, hand=side, pitches=pitches, attacks=[c['noteId'] for c in hits],
                             held=[c['noteId'] for c in held], ranked=sorted(ranked)))
            held.extend(hits)
    return sorted(rows, key=lambda r: (r['t'], r['hand']))


if __name__ == '__main__':
    start = perf_counter()
    catalog = build_catalog()
    build = perf_counter() - start
    for base in (21, 63, 96):
        options = dict(candidates(catalog, [base, base+3, base+12], 'R'))
        assert (1, 2, 5) in options and (1, 3, 5) not in options
        assert (5, 2, 1) in dict(candidates(catalog, [base, base+9, base+12], 'L'))
    assert not candidates(catalog, [21, 108], 'R')
    assert len(candidates(catalog, [108], 'L')) == 5
    out = Path(__file__).parent
    (out/'p2-chord-catalog.json').write_text(json.dumps(
        {','.join(map(str, k)): v for k, v in catalog.items()}, separators=(',', ':')))
    path = ROOT/'handoff-bundle/hand-solver/runs-generator/out-hthesia/yang-noi-bigass-full-p2.motion.json'
    motion = json.loads(path.read_bytes())
    kb = Keyboard()
    hands, *_ = load_hands(kb.layout, 'v8')
    load_overlay(hands)
    plan_releases(motion['contacts'], motion['t0'], motion['t0'] + (motion['frameCount']-1)*motion['step'])
    start = perf_counter()
    rows = rank_song(motion, catalog, kb, hands)
    elapsed = perf_counter() - start
    assert sorted(n for row in rows for n in row['attacks']) == sorted(c['noteId'] for c in motion['contacts'])
    stats = dict(shapes=len(catalog), admitted=sum(bool(v) for v in catalog.values()), groups=len(rows),
                 withCandidates=sum(bool(r['ranked']) for r in rows), contacts=len(motion['contacts']),
                 buildSeconds=round(build, 3), rankSeconds=round(elapsed, 3))
    (out/'bigass-p2-chord-options.json').write_text(json.dumps(dict(stats=stats, groups=rows), separators=(',', ':')))
    print(stats)
    print([r for r in rows if r['hand']=='R' and abs(r['t']-194.286)<.02])

