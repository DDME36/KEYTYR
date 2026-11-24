"""Report MASTER-PLAN section 6 against saved fixture artifacts."""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np

from fixtures import fixtures


def motion_hash(motion):
    # Wall-clock telemetry varies across identical solves.
    payload = {k: v for k, v in motion.items() if k != 'timing'}
    payload['hands'] = {
        side: {k: v for k, v in hand.items() if k != 'solveInfo'}
        for side, hand in motion['hands'].items()
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def inspect(folder, name, repeat):
    path = folder / f'{name}.motion.json'
    motion = json.loads(path.read_bytes())
    report = json.loads((folder / f'{name}.report.json').read_bytes())
    angles = [np.rad2deg(np.asarray(hand['dofs'])[:, 3:]) for hand in motion['hands'].values()]
    smoothness = report['smoothness'].values()
    mesh = report.get('mesh', {})
    digest = motion_hash(motion)
    second = repeat / path.name if repeat else None
    deterministic = motion_hash(json.loads(second.read_bytes())) == digest if second and second.is_file() else None
    return {
        'contact': (report['contactErrorMm']['max'], 1.5),
        'slip': (report['holdSlipMm'], 1.5),
        'timing': (None if report['noteOnTimingMs']['neverReached'] else report['noteOnTimingMs']['maxAbs'], 8.4),
        'mesh': (mesh.get('collision', {}).get('depthMm'), 1.0),
        'compression': (mesh.get('contactCompression', {}).get('depthMm'), 2.0),
        'joint step': (max(float(np.abs(np.diff(a, axis=0)).max()) for a in angles), 8.0),
        'jerk p95': (max(s['angJerkDegS3']['p95'] for s in smoothness), 100000),
        'wrist accel': (max(s['wristAccMS2']['max'] for s in smoothness), 90 if name == 'jump' else 30),
        'limits': (sum(h['violations'] for h in report['jointLimits'].values()), 0),
        'ms/note': (1000 * report['solveWallS'] / report['notes'], 40),
    }, deterministic, digest, report['infeasibleNotes']


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    parser.add_argument('--repeat', type=Path, help='results from an independent repeat')
    args = parser.parse_args()
    print('| Fixture | Failed checks | Unverified | Infeasible notes | Motion SHA-256 |')
    print('|---|---|---|---|---|')
    complete = True
    for name in fixtures():
        try:
            checks, deterministic, digest, notes = inspect(args.folder, name, args.repeat)
        except FileNotFoundError:
            print(f'| {name} | | missing report or motion | | |')
            complete = False
            continue
        failed = [k for k, (value, limit) in checks.items() if value is not None and not value <= limit]
        unknown = [k for k, (value, _) in checks.items() if value is None]
        if deterministic is False:
            failed.append('deterministic')
        elif deterministic is None:
            unknown.append('deterministic')
        complete &= not (failed or unknown)
        print(f"| {name} | {', '.join(failed)} | {', '.join(unknown)} | {', '.join(notes)} | {digest} |")
    return 0 if complete else 1


if __name__ == '__main__':
    raise SystemExit(main())

