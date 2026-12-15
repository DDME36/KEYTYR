"""Find a consistent path through overlapping chord shapes with dynamic programming."""
import hashlib
import json
from time import perf_counter

from p2_chord_catalog import ROOT, Keyboard, build_catalog, load_hands, load_overlay, plan_releases, rank_song


def solve(rows, contacts):
    # Paths with identical live finger assignments have identical future options.
    paths = {(): ((0, 0, 0.), None)}
    for i, row in enumerate(rows):
        ids = row['attacks'] + row['held']
        key_order = sorted(ids, key=lambda n: int(contacts[n]['keyId'][3:]))
        live = sorted(row['held'])
        future = sorted(rows[i+1]['held']) if i+1 < len(rows) else []
        options = [(dict(zip(key_order, fingers)), cost) for cost, fingers in row['ranked']]
        next_paths = {}
        for state, (score, back) in paths.items():
            pinned = dict(zip(live, state))
            fallback = {n: contacts[n]['finger'] for n in row['attacks']}
            fallback.update(pinned)
            for mapping, cost in options + [(fallback, None)]:
                if any(mapping[n] != f for n, f in pinned.items()):
                    continue
                changes = {n: mapping[n] for n in row['attacks'] if mapping[n] != contacts[n]['finger']}
                value = (score[0]+int(cost is None), score[1]+len(changes), score[2]+(cost or 0))
                tail = tuple(mapping[n] for n in future)
                if tail not in next_paths or value < next_paths[tail][0]:
                    next_paths[tail] = value, (back, changes, cost is not None)
        paths = next_paths
    _, node = min(paths.values(), key=lambda item: item[0])
    chosen = []
    while node:
        node, changes, ok = node
        chosen.append((changes, ok))
    return chosen[::-1]


if __name__ == '__main__':
    source = ROOT/'handoff-bundle/hand-solver/runs-generator/out-hthesia/yang-noi-bigass-full-p2.motion.json'
    data = source.read_bytes()
    motion = json.loads(data)
    kb = Keyboard()
    hands, *_ = load_hands(kb.layout, 'v8')
    overlay = load_overlay(hands)
    contacts = {c['noteId']: c for c in motion['contacts']}
    plan_releases(contacts.values(), motion['t0'], motion['t0']+(motion['frameCount']-1)*motion['step'])
    start = perf_counter()
    rows = rank_song(motion, build_catalog(), kb, hands, reserve_source=False)
    old = json.loads((ROOT/'tasks/bigass-p2-chord-options.json').read_text())['groups']
    changes, groups = [], []
    for side in hands:
        subset = [r for r in rows if r['hand'] == side]
        reference = [r for r in old if r['hand'] == side]
        assigned = {n: c['finger'] for n,c in contacts.items()}
        for row, baseline, (edit, ok) in zip(subset, reference, solve(subset, contacts), strict=True):
            assert row['attacks'] == baseline['attacks'] and row['held'] == baseline['held']
            assigned.update(edit)
            ids = sorted(row['held']+row['attacks'], key=lambda n: int(contacts[n]['keyId'][3:]))
            accepted = [f for _, f in row['ranked']]
            assert ok == (tuple(assigned[n] for n in ids) in accepted)
            for n, f in edit.items():
                changes.append(dict(note=n, key=contacts[n]['keyId'], old=contacts[n]['finger'], new=f, time=row['t'], hand=side))
            groups.append(dict(t=row['t'], hand=side, baseline=bool(baseline['ranked']), accepted=ok))
    stats = dict(recovered=sum(g['accepted'] and not g['baseline'] for g in groups),
                 lost=sum(g['baseline'] and not g['accepted'] for g in groups),
                 unresolved=sum(not g['accepted'] for g in groups), changes=len(changes), seconds=round(perf_counter()-start,3))
    report = dict(sourceSha256=hashlib.sha256(data).hexdigest(), calibration=overlay['sources'],
                  changes=changes, groups=groups, stats=stats)
    (ROOT/'tasks/bigass-p2-sequence-plan.json').write_text(json.dumps(report, indent=2))
    print(stats)
    print([g for g in groups if g['accepted'] and not g['baseline']][:4])
